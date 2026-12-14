"""Session & sign-in reports for the admin console (spec §6, Slice C).

Everything here starts from session_admin's scoped querysets, so an
organisation-bound viewer only ever sees their own organisation. Reports are
computed at request time (no stored report table). Suspicious-access flags
carry a translated, human-readable reason that never contains an IP; IPs in
rows go through session_admin.mask_ip.
"""
import bisect
import hashlib
import ipaddress
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Callable

from django.core.cache import cache
from django.db.models import Count, Exists, Max, Min, OuterRef, Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from . import session_admin as sa
from . import sessions as session_service
from .geo import _CGNAT
from .models import LoginAttempt, LoginSession, User

KINDS = ('active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history')
DEFAULT_SPAN = {'failed': timedelta(hours=24), 'suspicious': timedelta(hours=24),
                'new-devices': timedelta(days=7), 'history': timedelta(days=30)}
MAX_SPAN = timedelta(days=92)
SOURCE_CAP = 20000
BURST_WINDOW = timedelta(minutes=15)
BURST_FAILURES = 5
SUCCESS_AFTER = 3
IP_WINDOW = timedelta(hours=1)
IP_COUNT = 3
FLAG_CACHE_SECONDS = 60
LAN = 'lan'

CONCURRENT_HEADER = ['User ID', 'Name', 'Email', 'Role', 'Organisation', 'Active sessions',
                     'Limit', 'Devices', 'Last activity']
FAILED_HEADER = ['User ID', 'Name', 'Email', 'Organisation', 'Failures', 'Wrong password',
                 'Locked', 'Inactive', 'Wrong code', 'First', 'Last']
SUSPICIOUS_HEADER = ['Rule', 'Reason', 'User ID', 'Name', 'Email', 'Organisation', 'IP',
                     'Count', 'Time']


class UnknownReport(LookupError):
    pass


@dataclass
class Report:
    kind: str
    start: Any
    end: Any
    summary: dict
    rows: Any
    row: Callable
    header: list
    export_row: Callable


# ── Window ──────────────────────────────────────────────────────────────────

def window(kind, params, now=None):
    now = now or timezone.now()
    span = DEFAULT_SPAN.get(kind, timedelta(0))
    tz = timezone.get_current_timezone()
    start_d, end_d = sa._date(params.get('from')), sa._date(params.get('to'))
    end = timezone.make_aware(datetime.combine(end_d, time.max), tz) if end_d else now
    end = min(end, now)
    start = timezone.make_aware(datetime.combine(start_d, time.min), tz) if start_d else end - span
    if start >= end:
        start = end - span
    if end - start > MAX_SPAN:
        start = end - MAX_SPAN
    return start, end


def _flat(params):
    flat = params.dict() if hasattr(params, 'dict') else dict(params)
    flat.pop('from', None)
    flat.pop('to', None)
    return flat


def _users(ids):
    return {u.id: u for u in User.objects.filter(id__in=[i for i in ids if i]).select_related('organization')}


def _iso(dt):
    return dt.isoformat() if dt else None


# ── Suspicious rules ────────────────────────────────────────────────────────

def address_key(ip):
    """What counts as "one address" for the IP rules.

    None for empty/invalid/loopback (skipped: a misconfigured proxy collapses
    everyone to 127.0.0.1); 'lan' for the school network (private, link-local,
    CGNAT, ULA), where every lab PC has its own address; a global IPv6
    address's /64 (privacy addresses rotate inside it); a public IPv4 as is.
    """
    if not ip:
        return None
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if addr.is_loopback or addr.is_unspecified:
        return None
    if addr.is_private or addr.is_link_local or (addr.version == 4 and addr in _CGNAT):
        return LAN
    if addr.version == 6:
        return str(ipaddress.ip_network(f'{addr}/64', strict=False))
    return str(addr)


def _burst(times, need, span, start):
    """(count, time, index) of the largest burst of `times` (ascending) inside any
    `span`, ending in-window; index is the burst's last event."""
    best, i = None, 0
    for j, t in enumerate(times):
        while t - times[i] > span:
            i += 1
        n = j - i + 1
        if n >= need and t >= start and (best is None or n > best[0]):
            best = (n, t, j)
    return best


def _reason(rule, n, extra=None):
    if rule == 'failed_burst_account':
        return ngettext('%(n)d failed sign-in for this account within 15 minutes',
                        '%(n)d failed sign-ins for this account within 15 minutes', n) % {'n': n}
    if rule == 'failed_burst_ip':
        return ngettext('%(n)d failed sign-in from one address within 15 minutes',
                        '%(n)d failed sign-ins from one address within 15 minutes', n) % {'n': n}
    if rule == 'success_after_failures':
        return ngettext('Signed in after %(n)d failed attempt in the previous 15 minutes',
                        'Signed in after %(n)d failed attempts in the previous 15 minutes', n) % {'n': n}
    if rule == 'new_country':
        return _('First sign-in from %(country)s') % {'country': (extra or {}).get('country', '?')}
    if rule == 'over_limit':
        return ngettext('Signed in on more devices than allowed (%(n)d time)',
                        'Signed in on more devices than allowed (%(n)d times)', n) % {'n': n}
    if rule == 'many_ips':
        return ngettext('Signed in from %(n)d different address within 1 hour',
                        'Signed in from %(n)d different addresses within 1 hour', n) % {'n': n}
    return rule


def suspicious_flags(viewer, start, end, *, sensitive, params=None):
    params = params or {}
    raw, truncated = [], False

    # Rules 1 and 2 — sign-in attempts (look back one burst window before `start`).
    attempts = sa._org(sa.scoped_attempts(viewer), params).filter(
        created_at__gte=start - BURST_WINDOW, created_at__lte=end)
    rows = list(attempts.order_by('-created_at')
                .values('user_id', 'email_hash', 'ip_address', 'success', 'created_at')[:SOURCE_CAP])
    truncated |= len(rows) >= SOURCE_CAP
    rows.reverse()
    by_account, by_ip, fails_by_user = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in rows:
        if r['success']:
            continue
        by_account[(r['user_id'], r['email_hash'])].append(r)
        # school-network addresses don't count: a whole school mistyping is not one
        # attacker; LAN brute force is still caught per account (failed_burst_account)
        key = address_key(r['ip_address'])
        if key and key != LAN:
            by_ip[key].append(r)
        if r['user_id']:
            fails_by_user[r['user_id']].append(r['created_at'])
    for (user_id, _hash), items in by_account.items():
        hit = _burst([i['created_at'] for i in items], BURST_FAILURES, BURST_WINDOW, start)
        if hit:
            raw.append(('failed_burst_account', user_id, items[hit[2]]['ip_address'], hit[0], hit[1], None))
    for key, items in by_ip.items():
        hit = _burst([i['created_at'] for i in items], BURST_FAILURES, BURST_WINDOW, start)
        if hit:
            raw.append(('failed_burst_ip', None, items[hit[2]]['ip_address'], hit[0], hit[1], None))
    for r in rows:
        if not (r['success'] and r['user_id'] and r['created_at'] >= start):
            continue
        times = fails_by_user.get(r['user_id'], [])
        t = r['created_at']
        n = bisect.bisect_left(times, t) - bisect.bisect_left(times, t - BURST_WINDOW)
        if n >= SUCCESS_AFTER:
            raw.append(('success_after_failures', r['user_id'], r['ip_address'], n, t, None))

    sessions_qs = sa._org(sa.scoped_sessions(viewer), params)

    # Rule 3 — first sign-in from a country (for users who signed in before).
    # Only in-window sessions are candidates; the history is probed per row with
    # EXISTS lookups instead of aggregating every retained session.
    earlier = LoginSession.objects.filter(user_id=OuterRef('user_id'), created_at__lt=OuterRef('created_at'))
    candidates = list(
        sessions_qs.filter(geo_country__gt='', created_at__gte=start, created_at__lte=end)
        .filter(~Exists(earlier.filter(geo_country=OuterRef('geo_country'))),
                Exists(earlier.filter(geo_country__gt='')))
        .order_by('-created_at').values('user_id', 'geo_country', 'created_at')[:SOURCE_CAP])
    truncated |= len(candidates) >= SOURCE_CAP
    firsts = {}
    for c in candidates:                  # newest first, so the last write is the earliest
        firsts[(c['user_id'], c['geo_country'])] = c['created_at']
    for (user_id, country), at in firsts.items():
        raw.append(('new_country', user_id, None, 1, at, {'country': country}))

    # Rule 4 — evictions by the concurrent-session limit.
    for g in (sessions_qs.filter(revoke_reason=LoginSession.REASON_LIMIT,
                                 revoked_at__gte=start, revoked_at__lte=end)
              .order_by().values('user_id').annotate(n=Count('id'), last=Max('revoked_at'))):
        raw.append(('over_limit', g['user_id'], None, g['n'], g['last'], None))

    # Rule 5 — many distinct addresses for one user within an hour.
    signins = list(sessions_qs.filter(created_at__gte=start - IP_WINDOW, created_at__lte=end)
                   .exclude(ip_address__isnull=True).order_by('-created_at')
                   .values('user_id', 'ip_address', 'created_at')[:SOURCE_CAP])
    truncated |= len(signins) >= SOURCE_CAP
    signins.reverse()
    per_user = defaultdict(list)
    for s in signins:
        key = address_key(s['ip_address'])
        if key:
            per_user[s['user_id']].append((s['created_at'], key, s['ip_address']))
    for user_id, items in per_user.items():
        best, i, seen = None, 0, Counter()
        for j, (t, key, ip) in enumerate(items):
            seen[key] += 1
            while t - items[i][0] > IP_WINDOW:
                seen[items[i][1]] -= 1
                if not seen[items[i][1]]:
                    del seen[items[i][1]]
                i += 1
            n = len(seen)
            if n >= IP_COUNT and t >= start and (best is None or n > best[0]):
                best = (n, t, ip)
        if best:
            raw.append(('many_ips', user_id, best[2], best[0], best[1], None))

    caps = sa.capabilities(viewer)
    users = _users({r[1] for r in raw})
    flags = []
    for rule, user_id, ip, count, at, extra in sorted(raw, key=lambda r: r[4], reverse=True):
        user = users.get(user_id)
        flags.append({
            'rule': rule, 'reason': _reason(rule, count, extra),
            'user': sa.user_ref(user) if user else None,
            'ip': sa.mask_ip(ip, sensitive), 'count': count, 'at': _iso(at),
            'actions': {'revoke_all': bool(user) and sa.can_act_on(viewer, user, caps)},
        })
    return flags, truncated


def _flag_cache_key(viewer, params, sensitive):
    norm = {k: str(params.get(k) or '') for k in ('organization', 'from', 'to')}
    norm['sensitive'] = bool(sensitive)
    digest = hashlib.sha1(json.dumps(norm, sort_keys=True).encode()).hexdigest()
    return f'al:susp:{viewer.id}:{digest}'


def cached_flags(viewer, params, start, end, sensitive):
    """suspicious_flags, cached for a minute per viewer and normalised filters
    (organization/from/to); the report and the KPI tile share one computation."""
    key = _flag_cache_key(viewer, params or {}, sensitive)
    hit = cache.get(key)
    if hit is None:
        hit = suspicious_flags(viewer, start, end, sensitive=sensitive, params=params)
        cache.set(key, hit, FLAG_CACHE_SECONDS)
    return hit


def suspicious_count_24h(viewer, now=None):
    start, end = window('suspicious', {}, now)
    sensitive = sa.CAP_VIEW_SENSITIVE in sa.capabilities(viewer)
    return len(cached_flags(viewer, {}, start, end, sensitive)[0])


# ── Report builders ─────────────────────────────────────────────────────────

def _active(viewer, caps, sensitive, params, start, end, now):
    qs = sa.filter_sessions(sa.scoped_sessions(viewer), {**_flat(params), 'status': 'active'},
                            sensitive=sensitive)
    by_type = {g['device_type'] or 'unknown': g['n'] for g in
               qs.order_by().values('device_type').annotate(n=Count('id'))}
    return Report('active', None, None, {'count': qs.count(), 'by_device_type': by_type}, qs,
                  lambda s: sa.session_row(s, viewer, caps), sa.SESSION_HEADER,
                  lambda s: sa.session_export_row(s, caps))


def _concurrent(viewer, caps, sensitive, params, start, end, now):
    live = sa._org(sa.scoped_sessions(viewer), params).filter(sa.live_q(now))
    groups = list(live.order_by().values('user_id').annotate(n=Count('id'), last=Max('last_activity_at'))
                  .filter(n__gt=1).order_by('-n', '-last')[:SOURCE_CAP])
    users = _users(g['user_id'] for g in groups)
    devices = defaultdict(list)
    for d in live.filter(user_id__in=list(users)).order_by().values('user_id', 'browser', 'os'):
        devices[d['user_id']].append(f"{d['browser']} · {d['os']}")
    rows = []
    for g in groups:
        u = users[g['user_id']]
        limit = session_service.limit_for(u)
        rows.append({'user': sa.user_ref(u), 'active_sessions': g['n'], 'limit': limit,
                     'over_limit': bool(limit) and g['n'] > limit, 'devices': devices[u.id],
                     'last_activity_at': _iso(g['last']),
                     'actions': {'revoke_all': sa.can_act_on(viewer, u, caps)}})

    def export(r):
        u = r['user']
        return [u['id'], u['name'], u['email'], u['role'], u['organization'] or '',
                r['active_sessions'], r['limit'], '; '.join(r['devices']), r['last_activity_at'] or '']
    return Report('concurrent', None, None,
                  {'users': len(rows), 'truncated': len(groups) >= SOURCE_CAP}, rows, lambda r: r,
                  CONCURRENT_HEADER, export)


def _failed(viewer, caps, sensitive, params, start, end, now):
    qs = sa.filter_attempts(sa.scoped_attempts(viewer), {**_flat(params), 'success': 'false'},
                            sensitive=sensitive).filter(created_at__gte=start, created_at__lte=end)
    reason = lambda code: Count('id', filter=Q(failure_reason=code))  # noqa: E731
    groups = list(qs.order_by().values('user_id', 'email_hash').annotate(
        failures=Count('id'), first=Min('created_at'), last=Max('created_at'),
        bad=reason(LoginAttempt.REASON_BAD_CREDENTIALS), locked=reason(LoginAttempt.REASON_LOCKED),
        inactive=reason(LoginAttempt.REASON_INACTIVE), mfa=reason(LoginAttempt.REASON_MFA_FAILED),
    ).order_by('-failures', '-last')[:SOURCE_CAP])
    users = _users(g['user_id'] for g in groups)
    rows = [{'user': sa.user_ref(users[g['user_id']]) if g['user_id'] in users else None,
             'failures': g['failures'],
             'reasons': {'bad_credentials': g['bad'], 'locked': g['locked'],
                         'inactive': g['inactive'], 'mfa_failed': g['mfa']},
             'first_at': _iso(g['first']), 'last_at': _iso(g['last'])} for g in groups]

    def export(r):
        u = r['user'] or {}
        x = r['reasons']
        return [u.get('id', ''), u.get('name', ''), u.get('email', ''), u.get('organization') or '',
                r['failures'], x['bad_credentials'], x['locked'], x['inactive'], x['mfa_failed'],
                r['first_at'], r['last_at']]
    return Report('failed', start, end, {'failures': qs.count(), 'accounts': len(rows),
                                          'truncated': len(groups) >= SOURCE_CAP}, rows,
                  lambda r: r, FAILED_HEADER, export)


def _suspicious(viewer, caps, sensitive, params, start, end, now):
    flags, truncated = cached_flags(viewer, params, start, end, sensitive)

    def export(f):
        u = f['user'] or {}
        return [f['rule'], f['reason'], u.get('id', ''), u.get('name', ''), u.get('email', ''),
                u.get('organization') or '', f['ip'] or '', f['count'], f['at']]
    return Report('suspicious', start, end,
                  {'count': len(flags), 'by_rule': dict(Counter(f['rule'] for f in flags)),
                   'truncated': truncated},
                  flags, lambda f: f, SUSPICIOUS_HEADER, export)


def _new_devices(viewer, caps, sensitive, params, start, end, now):
    qs = (sa.filter_devices(sa.scoped_devices(viewer), _flat(params)).exclude(fingerprint_hash='')
          .filter(first_seen_at__gte=start, first_seen_at__lte=end).order_by('-first_seen_at', 'id'))
    return Report('new-devices', start, end, {'count': qs.count()}, qs,
                  lambda d: sa.device_row(d, viewer, caps), sa.DEVICE_HEADER,
                  lambda d: sa.device_export_row(d, caps))


def _history(viewer, caps, sensitive, params, start, end, now):
    qs = sa.filter_sessions(sa.scoped_sessions(viewer), _flat(params), sensitive=sensitive).filter(
        created_at__gte=start, created_at__lte=end)
    by_status = {g['status']: g['n'] for g in qs.order_by().values('status').annotate(n=Count('id'))}
    return Report('history', start, end, {'count': qs.count(), 'by_status': by_status}, qs,
                  lambda s: sa.session_row(s, viewer, caps), sa.SESSION_HEADER,
                  lambda s: sa.session_export_row(s, caps))


_BUILDERS = {'active': _active, 'concurrent': _concurrent, 'failed': _failed,
             'suspicious': _suspicious, 'new-devices': _new_devices, 'history': _history}


def build(kind, viewer, params, now=None):
    if kind not in _BUILDERS:
        raise UnknownReport(kind)
    now = now or timezone.now()
    caps = sa.capabilities(viewer)
    start, end = window(kind, params, now)
    return _BUILDERS[kind](viewer, caps, sa.CAP_VIEW_SENSITIVE in caps, params, start, end, now)
