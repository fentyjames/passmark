"""Session & device administration — who may see which sign-in records and
who may end them. Thin views (session_admin_views.py) call only this.

Builds on user_admin: the viewer's organisation scope and the base
view/export/view_sensitive capabilities come from there. Ending sessions or
deactivating devices needs `accounts.sessionadmin_revoke` (grantable to
auditors/admins; superadmins have it by role), and only ever applies to
strictly lower roles (any role for superadmins) and never to yourself.

Never put refresh_jtis, fingerprint_hash, email_hash or tokens in a row.
"""
import ipaddress
import uuid
from datetime import datetime, timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import sessions, ua, user_admin
from .models import Device, LoginAttempt, LoginSession, User

CAP_VIEW = 'view'
CAP_EXPORT = 'export'
CAP_VIEW_SENSITIVE = 'view_sensitive'
CAP_REVOKE = 'revoke'
REVOKE_PERM = 'accounts.sessionadmin_revoke'
EXPORT_MAX = 50000
_REVOKE_GRANTABLE_ROLES = (User.ROLE_ADMIN, User.ROLE_AUDITOR)


# ── Capabilities & guard ────────────────────────────────────────────────────

def capabilities(user):
    base = user_admin.capabilities(user)
    if user_admin.CAP_VIEW not in base:
        return frozenset()
    caps = {CAP_VIEW}
    if user_admin.CAP_EXPORT in base:
        caps.add(CAP_EXPORT)
    if user_admin.CAP_VIEW_SENSITIVE in base:
        caps.add(CAP_VIEW_SENSITIVE)
    if user_admin.is_superadmin(user) or (
            user.role in _REVOKE_GRANTABLE_ROLES and user.has_perm(REVOKE_PERM)):
        caps.add(CAP_REVOKE)
    return frozenset(caps)


def require(user, cap):
    if cap not in capabilities(user):
        raise user_admin.AdminActionDenied('You do not have permission to perform this action.')


def can_act_on(actor, target, caps=None):
    caps = capabilities(actor) if caps is None else caps
    if CAP_REVOKE not in caps or target.pk == actor.pk:
        return False
    return user_admin.is_superadmin(actor) or target.role_hierarchy_level < actor.role_hierarchy_level


def check_can_act(actor, target):
    require(actor, CAP_REVOKE)
    if target.pk == actor.pk:
        raise user_admin.AdminActionDenied('You cannot perform this action on your own account.')
    if not can_act_on(actor, target):
        raise user_admin.AdminActionDenied('You cannot manage an account with an equal or higher role.')
    if not user_admin.scoped_users(actor).filter(pk=target.pk).exists():
        raise user_admin.AdminActionDenied('This account is outside your organisation.')


def clean_reason(data):
    reason = data.get('reason') if isinstance(data.get('reason'), str) else ''
    reason = reason.strip()
    if len(reason) < 3:
        raise ValidationError({'reason': 'A reason is required for this action.'})
    if data.get('confirm') is not True:
        raise ValidationError({'confirm': 'Confirm this action.'})
    return reason[:500]


# ── Scope ───────────────────────────────────────────────────────────────────

def _user_ids(viewer):
    return user_admin.scoped_users(viewer).values('id')


def _platform_level(viewer):
    return user_admin.is_superadmin(viewer) or not viewer.organization_id


def _live_q_prefixed(prefix, now=None):
    now = now or timezone.now()
    idle = timedelta(hours=int(sessions.policy()['idle_timeout_hours']))
    return Q(**{f'{prefix}status': LoginSession.STATUS_ACTIVE,
                f'{prefix}expires_at__gt': now,
                f'{prefix}last_activity_at__gt': now - idle})


def live_q(now=None):
    """The one definition of a live session (the purge may not have run yet)."""
    return _live_q_prefixed('', now)


def effective_status(s, now=None):
    if s.status == LoginSession.STATUS_ACTIVE and sessions._is_stale(
            s, now or timezone.now(), sessions.policy()):
        return LoginSession.STATUS_EXPIRED
    return s.status


def _ip_prefix_q(field, ip):
    return Q(**{f'{field}__startswith': ip}) | Q(**{f'{field}__startswith': '::ffff:' + ip})


def scoped_sessions(viewer):
    return (LoginSession.objects.filter(user_id__in=_user_ids(viewer))
            .select_related('user', 'user__organization', 'device', 'revoked_by'))


def scoped_devices(viewer):
    return (Device.objects.filter(user_id__in=_user_ids(viewer))
            .select_related('user', 'user__organization', 'deactivated_by')
            .annotate(active_sessions=Count(
                'login_sessions', filter=_live_q_prefixed('login_sessions__'))))


def scoped_attempts(viewer):
    cond = Q(user_id__in=_user_ids(viewer))
    if _platform_level(viewer):
        cond |= Q(user__isnull=True)
    return LoginAttempt.objects.filter(cond).select_related('user', 'user__organization')


# ── Filters (junk values are ignored, never an error) ───────────────────────

def _uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return None


def _date(value):
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _bool(value):
    return {'true': True, '1': True, 'false': False, '0': False}.get(str(value).lower())


def _text(params, key):
    value = params.get(key)
    return value.strip() if isinstance(value, str) else ''


def _org(qs, params, field='user__organization'):
    org = _text(params, 'organization')
    if org == 'none':
        return qs.filter(**{f'{field}__isnull': True})
    if org:
        oid = _uuid(org)
        return qs.filter(**{f'{field}_id': oid}) if oid else qs.none()
    return qs


def _dates(qs, params, field):
    start, end = _date(params.get('from')), _date(params.get('to'))
    if start:
        qs = qs.filter(**{f'{field}__date__gte': start})
    if end:
        qs = qs.filter(**{f'{field}__date__lte': end})
    return qs


def _person(q):
    cond = Q(user__email__icontains=q) | Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q)
    uid = _uuid(q)
    if uid:
        cond |= Q(user_id=uid) | Q(pk=uid)
    return cond


def filter_sessions(qs, params, *, sensitive):
    q = _text(params, 'q')
    if q:
        qs = qs.filter(_person(q))
    qs = _org(qs, params)
    ip = _text(params, 'ip')
    if ip and sensitive:
        qs = qs.filter(_ip_prefix_q('ip_address', ip))
    for field in ('device_type', 'browser', 'os'):
        value = _text(params, field)
        if value:
            qs = qs.filter(**{field: value})
    country = _text(params, 'country')
    if country:
        qs = qs.filter(geo_country__iexact=country[:2])
    city = _text(params, 'city')
    if city:
        qs = qs.filter(geo_city__icontains=city)
    status = _text(params, 'status')
    if status == LoginSession.STATUS_ACTIVE:
        qs = qs.filter(live_q())
    elif status == LoginSession.STATUS_EXPIRED:
        qs = qs.filter(Q(status=LoginSession.STATUS_EXPIRED)
                       | (Q(status=LoginSession.STATUS_ACTIVE) & ~live_q()))
    elif status in dict(LoginSession.STATUS_CHOICES):
        qs = qs.filter(status=status)
    new_device = _bool(params.get('new_device'))
    if new_device is not None:
        qs = qs.filter(is_new_device=new_device)
    return _dates(qs, params, 'created_at').order_by('-created_at', 'id')


def filter_devices(qs, params):
    q = _text(params, 'q')
    if q:
        qs = qs.filter(_person(q) | Q(device_name__icontains=q))
    qs = _org(qs, params)
    device_type = _text(params, 'device_type')
    if device_type:
        qs = qs.filter(device_type=device_type)
    status = _text(params, 'status')
    if status == 'active':
        qs = qs.filter(deactivated_at__isnull=True)
    elif status == 'deactivated':
        qs = qs.filter(deactivated_at__isnull=False)
    return _dates(qs, params, 'created_at').order_by('-updated_at', 'id')


def filter_attempts(qs, params, *, sensitive):
    q = _text(params, 'q')
    if q:
        cond = _person(q)
        if '@' in q:
            cond |= Q(email_hash=sessions.hash_email(q))
        qs = qs.filter(cond)
    qs = _org(qs, params)
    ip = _text(params, 'ip')
    if ip and sensitive:
        qs = qs.filter(_ip_prefix_q('ip_address', ip))
    success = _bool(params.get('success'))
    if success is not None:
        qs = qs.filter(success=success)
    reason = _text(params, 'reason')
    if reason in dict(LoginAttempt.REASON_CHOICES):
        qs = qs.filter(failure_reason=reason)
    return _dates(qs, params, 'created_at').order_by('-created_at', 'id')


# ── Shaping ─────────────────────────────────────────────────────────────────

def mask_ip(ip, sensitive):
    if not ip:
        return None
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped          # dual-stack servers store IPv4 clients this way
    if sensitive:
        return str(addr)
    if addr.version == 4:
        a, b, _, _ = str(addr).split('.')
        return f'{a}.{b}.x.x'
    return str(ipaddress.ip_network(f'{addr}/48', strict=False))


def _iso(dt):
    return dt.isoformat() if dt else None


def _name(user):
    return (user.get_full_name() or user.email) if user else None


def user_ref(user):
    return {'id': str(user.id), 'name': _name(user), 'email': user.email, 'role': user.role,
            'organization': user.organization.name if user.organization_id else None,
            'avatar': user.avatar.url if user.avatar else None}


def session_row(s, viewer, caps):
    status = effective_status(s)
    return {
        'id': str(s.id), 'user': user_ref(s.user),
        'device': {'id': str(s.device_id), 'name': s.device.device_name or s.device.device_id}
        if s.device_id else None,
        'browser': s.browser, 'os': s.os, 'device_type': s.device_type,
        'ip': mask_ip(s.ip_address, CAP_VIEW_SENSITIVE in caps),
        'country': s.geo_country, 'city': s.geo_city,
        'created_at': _iso(s.created_at), 'last_activity_at': _iso(s.last_activity_at),
        'expires_at': _iso(s.expires_at), 'status': status,
        'revoke_reason': s.revoke_reason, 'revoked_at': _iso(s.revoked_at),
        'revoked_by': _name(s.revoked_by), 'is_new_device': s.is_new_device, 'mfa_used': s.mfa_used,
        'actions': {'revoke': status == LoginSession.STATUS_ACTIVE and can_act_on(viewer, s.user, caps)},
    }


def device_row(d, viewer, caps):
    return {
        'id': str(d.id), 'user': user_ref(d.user),
        'name': d.device_name or d.device_id, 'device_type': d.device_type, 'platform': d.platform,
        'kind': 'sign_in' if d.fingerprint_hash else 'offline_sync',
        'first_seen_at': _iso(d.first_seen_at or d.created_at),
        'last_seen_at': _iso(d.last_seen_at or d.last_sync_at or d.updated_at),
        'ip': mask_ip(d.ip_address, CAP_VIEW_SENSITIVE in caps),
        'status': 'deactivated' if d.deactivated_at else 'active',
        'deactivated_at': _iso(d.deactivated_at), 'deactivated_by': _name(d.deactivated_by),
        'deactivate_reason': d.deactivate_reason,
        'active_sessions': getattr(d, 'active_sessions', 0),
        'actions': {'deactivate': d.deactivated_at is None and can_act_on(viewer, d.user, caps)},
    }


def attempt_row(a, caps):
    labels = ua.parse(a.user_agent)
    return {
        'id': str(a.id), 'user': user_ref(a.user) if a.user_id else None,
        'success': a.success, 'failure_reason': a.failure_reason,
        'ip': mask_ip(a.ip_address, CAP_VIEW_SENSITIVE in caps),
        'browser': labels['browser'], 'os': labels['os'], 'created_at': _iso(a.created_at),
    }


# ── KPIs ────────────────────────────────────────────────────────────────────

def stats(viewer):
    now = timezone.now()
    live = LoginSession.objects.filter(user_id__in=_user_ids(viewer)).filter(live_q(now))
    return {
        'active_sessions': live.count(),
        'users_with_concurrent_sessions': (live.values('user_id').annotate(n=Count('id'))
                                           .filter(n__gt=1).count()),
        'failed_logins_24h': scoped_attempts(viewer).filter(
            success=False, created_at__gte=now - timedelta(hours=24)).count(),
        'new_devices_7d': Device.objects.filter(user_id__in=_user_ids(viewer)).exclude(
            fingerprint_hash='').filter(first_seen_at__gte=now - timedelta(days=7)).count(),
        'locked_accounts': user_admin.scoped_users(viewer).filter(locked_until__gt=now).count(),
    }


# ── Export rows ─────────────────────────────────────────────────────────────

SESSION_HEADER = ['Session ID', 'User ID', 'Name', 'Email', 'Role', 'Organisation', 'Device',
                  'Browser', 'OS', 'Device type', 'IP', 'Country', 'City', 'Signed in',
                  'Last activity', 'Expires', 'Status', 'Ended reason', 'Ended at', 'Ended by',
                  'New device', 'MFA used']
DEVICE_HEADER = ['Device ID', 'User ID', 'Name', 'Email', 'Organisation', 'Device', 'Type',
                 'Platform', 'Kind', 'First seen', 'Last seen', 'IP', 'Status',
                 'Deactivated at', 'Deactivated by', 'Reason', 'Active sessions']
ATTEMPT_HEADER = ['Attempt ID', 'User ID', 'Name', 'Email', 'Organisation', 'Result', 'Reason',
                  'IP', 'Browser', 'OS', 'Time']


def _yn(flag):
    return 'yes' if flag else 'no'


def session_export_row(s, caps):
    r = session_row(s, s.user, caps)       # viewer only matters for actions, unused here
    u = r['user']
    return [r['id'], u['id'], u['name'], u['email'], u['role'], u['organization'] or '',
            (r['device'] or {}).get('name', ''), r['browser'], r['os'], r['device_type'],
            r['ip'] or '', r['country'], r['city'], r['created_at'], r['last_activity_at'],
            r['expires_at'], r['status'], r['revoke_reason'], r['revoked_at'] or '',
            r['revoked_by'] or '', _yn(r['is_new_device']), _yn(r['mfa_used'])]


def device_export_row(d, caps):
    r = device_row(d, d.user, caps)
    u = r['user']
    return [r['id'], u['id'], u['name'], u['email'], u['organization'] or '', r['name'],
            r['device_type'], r['platform'], r['kind'], r['first_seen_at'] or '',
            r['last_seen_at'] or '', r['ip'] or '', r['status'], r['deactivated_at'] or '',
            r['deactivated_by'] or '', r['deactivate_reason'], r['active_sessions']]


def attempt_export_row(a, caps):
    r = attempt_row(a, caps)
    u = r['user'] or {}
    return [r['id'], u.get('id', ''), u.get('name', ''), u.get('email', ''),
            u.get('organization') or '', 'success' if r['success'] else 'failed',
            r['failure_reason'], r['ip'] or '', r['browser'], r['os'], r['created_at']]
