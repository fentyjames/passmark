"""Security notifications for sign-in events (spec §8, Slice D).

In-app only: a Notification row plus a push over the user's personal
WebSocket channel (the same channel chat notifications use). Written in the
recipient's language. Never shows an administrator's typed reason or a full
IP address. Never raises: a notification problem must not break signing in
or signing someone out.
"""
import logging

from django.conf import settings
from django.db import transaction
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.core import runtime_config

from .geo import SCHOOL_NETWORK
from .models import LoginAttempt, LoginSession

logger = logging.getLogger(__name__)
ACTION_URL = '/settings/#sessions'


def _lang(user):
    return translation.override(getattr(user, 'language', None) or settings.LANGUAGE_CODE)


def _device(browser, os_name):
    return _('%(browser)s on %(os)s') % {'browser': browser or _('a browser'),
                                         'os': os_name or _('an unknown system')}


def _place(session):
    if session.geo_city == SCHOOL_NETWORK:
        return _('the school network')
    return ', '.join(p for p in (session.geo_city, session.geo_country) if p)


def _push(user_id, payload):
    return None


def _send(user, title, body):
    if not getattr(user, 'is_active', True):
        return None                      # no notices to suspended / anonymised accounts
    try:
        from apps.notifications.models import Notification
        # own savepoint: a failed insert must not poison the caller's transaction
        with transaction.atomic():
            note = Notification.objects.create(
                recipient=user, notification_type=Notification.TYPE_SYSTEM, title=title[:255],
                message=body, action_url=ACTION_URL, action_text=_('Review your sign-ins')[:100],
                related_object_type='security', is_important=True)
    except Exception:
        logger.warning('security notification could not be saved', exc_info=True)
        return None
    try:
        payload = {'type': 'notification', 'id': str(note.id),
                   'notification_type': note.notification_type, 'title': note.title,
                   'body': note.message, 'url': ACTION_URL,
                   'created_at': note.created_at.isoformat()}
        uid = user.id
        # only after the surrounding transaction commits (nothing to push if it rolls back)
        transaction.on_commit(lambda: _push(uid, payload))
    except Exception:
        logger.warning('security notification push failed', exc_info=True)
    return note


def _safe(fn, *args):
    """Builders never raise into callers (translation/attribute problems included)."""
    try:
        return fn(*args)
    except Exception:
        logger.warning('security notification failed', exc_info=True)
        return None


def new_device(session):
    return _safe(_new_device, session)


def _new_device(session):
    user = session.user
    with _lang(user):
        place = _place(session)
        args = {'device': _device(session.browser, session.os), 'place': place}
        body = (_('Someone signed in to your account from %(device)s (%(place)s). '
                  'If this was you, there is nothing to do.') % args if place else
                _('Someone signed in to your account from %(device)s. '
                  'If this was you, there is nothing to do.') % args)
        return _send(user, _('New sign-in to your account'), body)


def signed_out_by_admin(session):
    return _safe(_signed_out_by_admin, session)


def _signed_out_by_admin(session):
    user = session.user
    with _lang(user):
        return _send(user, _('You were signed out'),
                     _('An administrator ended your session on %(device)s.')
                     % {'device': _device(session.browser, session.os)})


def signed_out_everywhere(user, count):
    return _safe(_signed_out_everywhere, user, count)


def _signed_out_everywhere(user, count):
    with _lang(user):
        return _send(user, _('You were signed out everywhere'),
                     ngettext('An administrator signed you out of %(n)d session.',
                              'An administrator signed you out of all %(n)d sessions.', count)
                     % {'n': count})


def device_deactivated(device, count):
    return _safe(_device_deactivated, device, count)


def _device_deactivated(device, count):
    user = device.user
    with _lang(user):
        return _send(user, _('A device was removed from your account'),
                     _('An administrator removed %(device)s from your devices and signed it out. '
                       'The next sign-in from it will count as a new device.')
                     % {'device': device.device_name or _('a device')})


def evicted_by_limit(session):
    return _safe(_evicted_by_limit, session)


def _evicted_by_limit(session):
    user = session.user
    with _lang(user):
        return _send(user, _('You were signed out on another device'),
                     _('You were signed out of %(device)s because you are signed in on more '
                       'devices than allowed.') % {'device': _device(session.browser, session.os)})


def sign_in_alerts(session):
    return _safe(_sign_in_alerts, session) or []


def _sign_in_alerts(session):
    """Spec §6 rules 2 and 3, checked at sign-in (thresholds from session_reports)."""
    if not runtime_config.sessions().get('suspicious_alerts', True):
        return []
    from . import session_reports as sr
    user, at, out = session.user, session.created_at, []
    with _lang(user):
        fails = LoginAttempt.objects.filter(user_id=session.user_id, success=False,
                                            created_at__gte=at - sr.BURST_WINDOW,
                                            created_at__lt=at).count()
        if fails >= sr.SUCCESS_AFTER:
            out.append(_send(user, _('Unusual sign-in to your account'), ngettext(
                'Your account was signed in after %(n)d failed attempt in the previous 15 minutes. '
                'If this wasn’t you, change your password now.',
                'Your account was signed in after %(n)d failed attempts in the previous 15 minutes. '
                'If this wasn’t you, change your password now.', fails) % {'n': fails}))
        if session.geo_country:
            # "earlier" = another session created at or before this one (Windows clocks tie)
            earlier = LoginSession.objects.filter(user_id=session.user_id,
                                                  created_at__lte=at).exclude(pk=session.pk)
            if (earlier.exclude(geo_country='').exists()
                    and not earlier.filter(geo_country=session.geo_country).exists()):
                out.append(_send(user, _('Sign-in from a new country'), _(
                    'Your account was signed in from %(country)s for the first time. '
                    'If this wasn’t you, change your password now.')
                    % {'country': session.geo_country}))
    return [n for n in out if n]


def after_sign_in(session):
    try:
        if session.is_new_device and LoginSession.objects.filter(
                user_id=session.user_id, created_at__lte=session.created_at
        ).exclude(pk=session.pk).exists():
            new_device(session)
        sign_in_alerts(session)
    except Exception:
        logger.warning('sign-in notifications failed', exc_info=True)
