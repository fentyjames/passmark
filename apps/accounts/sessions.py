"""Login sessions — the one place that opens, checks, touches and ends them.

Every sign-in (password, MFA verify, register, legacy-token migration) goes
through open_session(), which creates a LoginSession and puts its id in the
JWTs as the `sid` claim. SessionJWTAuthentication, the refresh/logout views
and the Channels JWT middleware call is_active(sid), so ending a row here
stops its access token, refresh token and sockets on the next request.

Never log or return token strings, device-ID hashes or email hashes.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q as models_q
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core import runtime_config
from apps.core.keys import data_key

from . import geo, session_notify, ua
from .audit_chain import record_admin_action
from .models import Device, LoginAttempt, LoginSession
from .net import client_ip

logger = logging.getLogger(__name__)

SID_CLAIM = 'sid'
# Present (True) when "remember me" was unticked: every cookie of this sign-in is
# a browser-session cookie. Token rotation copies claims, so renewals keep it.
BROWSER_SESSION_CLAIM = 'bs'
CACHE_PREFIX = 'al:sess:'
TOUCH_PREFIX = 'al:sess-touch:'
TOUCH_INTERVAL = 60
_ACTIVE, _DEAD = 'active', 'dead'
_SALT = 'passmark.accounts.sessions'
_MAX_JTIS = 5
_MAX_DEVICE_TOKEN = 200


class StepUpRequired(Exception):
    """A new device must pass MFA before a session can be opened."""


# ── Hashing & policy ────────────────────────────────────────────────────────

def hash_device_token(token):
    if not isinstance(token, str):
        return ''
    token = token.strip()
    if not token or len(token) > _MAX_DEVICE_TOKEN:
        return ''
    return salted_hmac(_SALT + '.device', token, secret=data_key(), algorithm='sha256').hexdigest()


def hash_email(email):
    value = (email if isinstance(email, str) else '').strip().lower()
    return salted_hmac(_SALT + '.email', value, secret=data_key(), algorithm='sha256').hexdigest()


def policy():
    return runtime_config.sessions()


def limit_for(user):
    return int(policy().get(f'limit_{user.role}', 0) or 0)


def session_group(sid):
    return f'session.{sid}'


def _ttl():
    return int(getattr(settings, 'SESSION_STATE_CACHE_SECONDS', 60))


def _user_agent(request):
    return (request.META.get('HTTP_USER_AGENT', '') if request is not None else '')[:500]


def _is_stale(session, now, pol):
    idle = timedelta(hours=int(pol['idle_timeout_hours']))
    return now >= session.expires_at or now - session.last_activity_at >= idle


# ── Attempts ────────────────────────────────────────────────────────────────

def record_attempt(request, *, email, user=None, success, reason=''):
    return LoginAttempt.objects.create(
        user=user, email_hash=hash_email(email), ip_address=client_ip(request),
        user_agent=_user_agent(request), success=success, failure_reason=reason)


# ── Opening ─────────────────────────────────────────────────────────────────

def _resolve_device(user, device_hash, labels, ip, user_agent, now):
    """(device, is_new). No hash = unidentified: (None, False)."""
    if not device_hash:
        return None, False
    device = Device.objects.filter(user=user, fingerprint_hash=device_hash).first()
    if device and device.deactivated_at is None:
        Device.objects.filter(pk=device.pk).update(last_seen_at=now, ip_address=ip, user_agent=user_agent)
        return device, False
    if device:   # deactivated earlier: it comes back as a new device (is_new → MFA step-up applies)
        device.deactivated_at = None
        device.deactivated_by = None
        device.deactivate_reason = ''
        device.is_trusted = True
        device.first_seen_at = now
        device.last_seen_at = now
        device.ip_address = ip
        device.user_agent = user_agent
        device.save()
        return device, True
    try:
        with transaction.atomic():            # savepoint: a lost race must not poison the caller
            device = Device.objects.create(
                user=user, device_id='web:' + device_hash[:16],
                device_name=f"{labels['browser']} · {labels['os']}"[:255],
                device_type=labels['device_type'], platform='web', ip_address=ip,
                user_agent=user_agent, fingerprint_hash=device_hash,
                first_seen_at=now, last_seen_at=now)
    except IntegrityError:                    # same browser signed in twice at once
        device = Device.objects.get(user=user, fingerprint_hash=device_hash)
        return device, False
    return device, True


def _enforce_limit(user, keep, now, pol):
    limit = int(pol.get(f'limit_{user.role}', 0) or 0)
    others = (LoginSession.objects.select_for_update()
              .filter(user=user, status=LoginSession.STATUS_ACTIVE)
              .exclude(pk=keep.pk)
              # never a newer concurrent sign-in; ties on created_at break by pk so
              # exactly one of two same-instant sessions can evict the other
              .filter(models_q(created_at__lt=keep.created_at)
                      | models_q(created_at=keep.created_at, pk__lt=keep.pk))
              .order_by('-last_activity_at'))
    live = []
    for s in others:
        if _is_stale(s, now, pol):
            _end(s, LoginSession.STATUS_EXPIRED, now=now)
        else:
            live.append(s)
    if limit <= 0:
        return
    # a tied pair whose smaller-pk session commits second can briefly sit at limit + 1
    # (neither sees the other as older-and-committed); accepted: it errs towards not evicting
    for s in live[limit - 1:]:
        if _end(s, LoginSession.STATUS_REVOKED, reason=LoginSession.REASON_LIMIT, now=now):
            session_notify.evicted_by_limit(s)


def open_session(user, request, *, mfa_used=False, device_hash='', remember_me=True):
    now = timezone.now()
    pol = policy()
    user_agent = _user_agent(request)
    labels = ua.parse(user_agent)
    ip = client_ip(request)
    country, city = geo.locate(ip)
    lifetime = (
        timedelta(days=int(pol['max_lifetime_days']))
        if remember_me else timedelta(hours=min(int(pol['idle_timeout_hours']), 12))
    )
    with transaction.atomic():
        device, is_new = _resolve_device(user, device_hash, labels, ip, user_agent, now)
        mfa = getattr(user, 'mfa', None)
        if (is_new and not mfa_used and pol['new_device_stepup']
                and mfa is not None and mfa.is_enabled):
            raise StepUpRequired()
        session = LoginSession.objects.create(
            user=user, device=device, user_agent=user_agent, ip_address=ip,
            geo_country=country, geo_city=city, created_at=now, last_activity_at=now,
            expires_at=now + lifetime,
            is_new_device=is_new, mfa_used=mfa_used, **labels)
        refresh = RefreshToken.for_user(user)
        refresh[SID_CLAIM] = str(session.id)
        if not remember_me:
            refresh[BROWSER_SESSION_CLAIM] = True
        # for_user() stored the token before these claims existed; store the real one.
        from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
        OutstandingToken.objects.filter(jti=refresh['jti']).update(token=str(refresh))
        session.refresh_jtis = [refresh['jti']]
        session.save(update_fields=['refresh_jtis'])
        type(user).objects.filter(pk=user.pk).update(failed_login_attempts=0, locked_until=None)
        user.failed_login_attempts, user.locked_until = 0, None
        from . import user_admin
        user_admin.clear_password_reset_request(user, save=True)
        record_attempt(request, email=user.email, user=user, success=True)
    # Outside the sign-in transaction: an eviction must never be rolled back
    # while its 'dead' cache marker and socket close have already gone out.
    with transaction.atomic():
        _enforce_limit(user, session, now, pol)
    # add(), never set(): a fresh id has no stale key, and a concurrent _end()
    # may already have written 'dead' since the commit above.
    cache.add(CACHE_PREFIX + str(session.id), _ACTIVE, _ttl())
    session_notify.after_sign_in(session)
    return refresh, session


# ── Checking ────────────────────────────────────────────────────────────────

def is_active(sid):
    if not sid:
        return False
    key = CACHE_PREFIX + str(sid)
    state = cache.get(key)
    if state is not None:
        return state == _ACTIVE
    try:
        session = LoginSession.objects.get(pk=sid)
    except (LoginSession.DoesNotExist, ValidationError, ValueError):
        cache.set(key, _DEAD, _ttl())
        return False
    if session.status == LoginSession.STATUS_ACTIVE and _is_stale(session, timezone.now(), policy()):
        _end(session, LoginSession.STATUS_EXPIRED)
        session.status = LoginSession.STATUS_EXPIRED
    ok = session.status == LoginSession.STATUS_ACTIVE
    if ok:
        # add(), never set(): a concurrent _end() may have written 'dead' since
        # we loaded the row, and a miss must not turn that back into 'active'.
        cache.add(key, _ACTIVE, _ttl())
    else:
        cache.set(key, _DEAD, _ttl())
    return ok


# ── Django (cookie) sessions bound to a LoginSession ───────────────────────
#
# Sign-in also logs the browser into a Django session (pages, and the DRF
# session-cookie fallback). That session remembers the LoginSession id under
# DJANGO_SESSION_SID_KEY, so ending the LoginSession (sign-out, revoke, PIN
# reset, eviction) ends the cookie session on its next request too. Sessions
# without the key (Django admin logins, sessions minted before it existed)
# behave as they always did.

DJANGO_SESSION_SID_KEY = 'al_sid'


def wants_remember(data, default=True):
    """The "remember me" choice in a request body; ``default`` when it is absent."""
    raw = data.get('remember_me', default)
    return raw if isinstance(raw, bool) else str(raw).lower() not in ('false', '0', 'no')


def is_browser_session(token):
    """True when this sign-in must end with the browser ("remember me" unticked)."""
    return bool(token.get(BROWSER_SESSION_CLAIM))


def bind_django_session(request, user, sid, *, browser_session=False):
    """django.contrib.auth.login() + remember the LoginSession it belongs to.

    ``browser_session`` makes its cookie end with the browser too; otherwise a
    leftover sessionid would keep the person signed in to pages."""
    from django.contrib.auth import login as django_login
    django_login(request, user)
    if sid is not None:
        request.session[DJANGO_SESSION_SID_KEY] = str(sid)
    # Always set: login() keeps the data of an earlier session of the same user.
    request.session.set_expiry(0 if browser_session else None)


def django_session_ended(session):
    """True when this Django session belongs to a LoginSession that has ended."""
    sid = session.get(DJANGO_SESSION_SID_KEY) if session is not None else None
    return bool(sid) and not is_active(sid)


def touch(sid):
    """Bump last_activity_at, at most once a minute per session."""
    if not sid or not cache.add(TOUCH_PREFIX + str(sid), 1, TOUCH_INTERVAL):
        return False
    LoginSession.objects.filter(pk=sid, status=LoginSession.STATUS_ACTIVE).update(
        last_activity_at=timezone.now())
    return True


def record_rotation(sid, jti):
    with transaction.atomic():
        session = LoginSession.objects.select_for_update().filter(pk=sid).first()
        if session is None:
            return
        session.refresh_jtis = (list(session.refresh_jtis or []) + [jti])[-_MAX_JTIS:]
        session.save(update_fields=['refresh_jtis'])


# ── Ending ──────────────────────────────────────────────────────────────────

def _blacklist(jtis=None, user=None, exclude_jtis=()):
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    qs = OutstandingToken.objects.filter(blacklistedtoken__isnull=True,
                                         expires_at__gt=timezone.now())
    qs = qs.filter(jti__in=jtis) if jtis is not None else qs.filter(user=user)
    if exclude_jtis:
        qs = qs.exclude(jti__in=list(exclude_jtis))
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=t) for t in qs.only('id')], ignore_conflicts=True)


def _close_sockets(sid):
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(session_group(sid), {'type': 'session.revoked'})
    except Exception:  # sockets are best-effort; the next connect is still refused
        logger.warning('session socket close failed', exc_info=True)


def _end(session, status, *, reason='', note='', actor=None, now=None):
    """Move an active session to `status`. Returns False if it was already ended."""
    now = now or timezone.now()
    changed = LoginSession.objects.filter(pk=session.pk, status=LoginSession.STATUS_ACTIVE).update(
        status=status, revoked_at=now, revoke_reason=reason, revoke_note=(note or '')[:500],
        revoked_by=actor if getattr(actor, 'pk', None) else None)
    cache.set(CACHE_PREFIX + str(session.pk), _DEAD, _ttl())
    if not changed:
        return False
    jtis = LoginSession.objects.filter(pk=session.pk).values_list('refresh_jtis', flat=True).first()
    _blacklist(jtis=list(jtis or []))
    _close_sockets(session.pk)
    return True


def end_on_token_reuse(sid):
    """A rotated refresh token was replayed: revoke the whole session (and so
    every token minted in it, including one a thief rotated to)."""
    session = LoginSession.objects.filter(pk=sid).first()
    if session is None:
        return False
    ended = _end(session, LoginSession.STATUS_REVOKED, reason=LoginSession.REASON_TOKEN_REUSE,
                 note='Refresh token reused after rotation')
    if ended:
        # _end blacklisted the session's live tokens; older ones were
        # blacklisted when they were rotated.
        logger.warning('Refresh token reuse: session %s of user %s revoked', sid, session.user_id)
    return ended


def revoke(actor, session, *, reason, note='', request=None, audit=True):
    ended = _end(session, LoginSession.STATUS_REVOKED, reason=reason, note=note, actor=actor)
    if ended and audit:
        record_admin_action(actor, 'SESSION_REVOKED', 'login_session', session.pk, reason=note,
                            request=request,
                            extra={'target_user': str(session.user_id), 'revoke_reason': reason})
    if ended and reason == LoginSession.REASON_ADMIN:
        session_notify.signed_out_by_admin(session)
    return ended


def revoke_all_for_user(actor, user, *, reason, note='', request=None, keep_sid=None, audit=True):
    qs = LoginSession.objects.filter(user=user, status=LoginSession.STATUS_ACTIVE)
    if keep_sid:
        qs = qs.exclude(pk=keep_sid)
    now, pol = timezone.now(), policy()
    n = 0
    for s in list(qs):
        # idle / over-age rows are already dead: end them as expired, as _enforce_limit does,
        # so history keeps the real outcome and sessions_revoked counts only live ones
        if _is_stale(s, now, pol):
            _end(s, LoginSession.STATUS_EXPIRED, now=now)
        elif _end(s, LoginSession.STATUS_REVOKED, reason=reason, note=note, actor=actor, now=now):
            n += 1
    keep_jtis = []
    if keep_sid:
        keep_jtis = list(LoginSession.objects.filter(pk=keep_sid)
                         .values_list('refresh_jtis', flat=True).first() or [])
    # also kills tokens minted before sessions existed (no sid, no LoginSession row)
    _blacklist(user=user, exclude_jtis=keep_jtis)
    if audit:
        record_admin_action(actor, 'SESSIONS_REVOKED_ALL', 'user', user.pk, reason=note,
                            request=request,
                            extra={'sessions_revoked': n, 'revoke_reason': reason})
    if reason == LoginSession.REASON_ADMIN_ALL and n:
        session_notify.signed_out_everywhere(user, n)
    return n


def deactivate_device(actor, device, *, note, request=None):
    now = timezone.now()
    Device.objects.filter(pk=device.pk).update(
        deactivated_at=now, is_trusted=False, deactivate_reason=(note or '')[:500],
        deactivated_by=actor if getattr(actor, 'pk', None) else None)
    n = sum(1 for s in list(device.login_sessions.filter(status=LoginSession.STATUS_ACTIVE))
            if _end(s, LoginSession.STATUS_REVOKED, reason=LoginSession.REASON_DEVICE,
                    note=note, actor=actor, now=now))
    record_admin_action(actor, 'DEVICE_DEACTIVATED', 'device', device.pk, reason=note,
                        request=request,
                        extra={'target_user': str(device.user_id), 'sessions_revoked': n})
    session_notify.device_deactivated(device, n)
    return n


def logout(sid):
    session = LoginSession.objects.filter(pk=sid).first() if sid else None
    if session is None:
        return False
    return _end(session, LoginSession.STATUS_LOGGED_OUT, reason=LoginSession.REASON_LOGOUT)


# ── Housekeeping ────────────────────────────────────────────────────────────

def purge_old_records(now=None):
    """Expire idle/over-age sessions, then drop attempts and ended sessions
    older than LOGIN_ATTEMPT_RETENTION_DAYS. Queryset deletes on purpose:
    this is the only path allowed to remove LoginAttempt rows."""
    now = now or timezone.now()
    pol = policy()
    idle_cutoff = now - timedelta(hours=int(pol['idle_timeout_hours']))
    stale = LoginSession.objects.filter(status=LoginSession.STATUS_ACTIVE).filter(
        models_q(expires_at__lte=now) | models_q(last_activity_at__lte=idle_cutoff))
    expired = sum(1 for s in list(stale) if _end(s, LoginSession.STATUS_EXPIRED, now=now))
    cutoff = now - timedelta(days=int(getattr(settings, 'LOGIN_ATTEMPT_RETENTION_DAYS', 180)))
    attempts, _ = LoginAttempt.objects.filter(created_at__lt=cutoff).delete()
    ended, _ = (LoginSession.objects.filter(created_at__lt=cutoff)
                .exclude(status=LoginSession.STATUS_ACTIVE).delete())
    return {'attempts': attempts, 'sessions': ended, 'expired': expired}
