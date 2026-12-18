"""Subscribe / unsubscribe devices and fan a Notification out as Web Push (webpush.py).

dispatch_alert() calls ``queue_for_notification(note, category)`` after the
in-app row is saved; the Celery task (or inline in tests / eager mode) sends
one push per active device. The push carries only the title, a short body
and a same-origin URL; it never carries an answer key or a score detail
beyond what the in-app notification already shows.
"""
import logging
from typing import Dict

from django.conf import settings
from django.db import transaction

from .models import Notification, NotificationPreference, PushSubscription
from . import webpush

logger = logging.getLogger(__name__)
MAX_DEVICES = 10


class PushError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def subscribe(user, data, user_agent='') -> PushSubscription:
    endpoint = str(data.get('endpoint') or '').strip()[:1000]
    keys = data.get('keys') if isinstance(data.get('keys'), dict) else {}
    p256dh, auth = str(keys.get('p256dh') or '').strip(), str(keys.get('auth') or '').strip()
    if not webpush.endpoint_allowed(endpoint):
        raise PushError('push_endpoint_not_allowed')
    try:
        ok = len(webpush.b64u_decode(p256dh)) == 65 and len(webpush.b64u_decode(auth)) == 16
    except (ValueError, TypeError):
        ok = False
    if not ok:
        raise PushError('push_bad_keys')
    with transaction.atomic():
        sub, _created = PushSubscription.objects.update_or_create(endpoint=endpoint, defaults={
            'user': user, 'p256dh': p256dh[:200], 'auth': auth[:64], 'user_agent': str(user_agent or '')[:300],
            'is_active': True, 'failure_count': 0})
        extra = list(PushSubscription.objects.filter(user=user, is_active=True)
                     .order_by('-created_at').values_list('pk', flat=True)[MAX_DEVICES:])
        if extra:
            PushSubscription.objects.filter(pk__in=extra).update(is_active=False)
    return sub


def unsubscribe(user, endpoint) -> int:
    return PushSubscription.objects.filter(user=user, endpoint=str(endpoint or '')[:1000]).update(is_active=False)


def _wants(user, category: str) -> bool:
    pref = NotificationPreference.objects.filter(user=user).first()
    if pref is None:
        return True
    return pref.push_study_recommendations if category == 'study' else pref.push_exam_alerts


def payload_for(note: Notification) -> Dict:
    url = note.action_url if (note.action_url or '').startswith('/') else '/notifications/'
    return {'title': (note.title or 'PassMark Online')[:120], 'body': (note.message or '')[:240],
            'url': url[:500], 'tag': f'pm-{note.pk}'}


def send_for_notification(notification_id: str, category: str = 'exam') -> int:
    note = Notification.objects.filter(pk=notification_id).select_related('recipient').first()
    if note is None or not _wants(note.recipient, category):
        return 0
    data = payload_for(note)
    sent = 0
    for sub in PushSubscription.objects.filter(user=note.recipient, is_active=True)[:MAX_DEVICES]:
        try:
            ok, _code = webpush.send(sub, data)
            sent += ok
        except Exception:
            logger.warning('push to one device failed', exc_info=True)
    return sent


def queue_for_notification(note, category='exam') -> None:
    if note is None or not getattr(settings, 'WEB_PUSH_ENABLED', True):
        return
    if not PushSubscription.objects.filter(user_id=note.recipient_id, is_active=True).exists():
        return
    nid = str(note.pk)

    def _go():
        if getattr(settings, 'TESTING', False) or getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
            send_for_notification(nid, category)
            return
        try:
            from utils.task_queue import enqueue

            from .tasks import send_push_task
            enqueue(send_push_task, nid, category)
        except Exception:   # no broker: push off the request thread
            from utils.task_queue import run_soon
            run_soon(send_for_notification, nid, category)
    transaction.on_commit(_go)
