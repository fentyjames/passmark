"""SMS alerts to many users at once: a maintenance notice, a public-holiday
message or a short custom text, sent from /admin-tools/sms/.

Every text goes through the normal SMS queue (`sms.queue_sms`, purpose
`announcement`), so it is encrypted at rest, retried, and shows up in the SMS
log under one reference (ALERT-YYYYMMDD-XXXX). Recipients:

* active users with a usable number (`sms.contact_number`: their own or their
  guardian's, verified when System configuration requires it);
* who turned SMS notifications on -- unless the admin marks the text as a
  service notice (maintenance, outage), which everyone with a number gets;
* one text per number, even when several accounts share a phone.
"""
import logging
import secrets
import threading
import time

from django.db import close_old_connections, transaction
from django.utils import timezone

from apps.accounts.models import User

from . import sms
from .models import SmsMessage

logger = logging.getLogger(__name__)

AUDIENCES = ('all', 'candidates', 'customers')
MAX_TEXT = 306           # two SMS parts; a longer alert costs three texts per person

# GSM 03.38 basic alphabet: text using only these fits 160 per SMS (else 70).
_GSM = set('@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !"#¤%&\'()*+,-./0123456789:;<=>?'
           '¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà')
_GSM_EXT = set('^{}\\[~]|€')     # cost two characters each


class BroadcastError(Exception):
    def __init__(self, code, status=400, detail=''):
        super().__init__(code)
        self.code, self.status, self.detail = code, status, detail


def segments(text):
    """How many SMS one copy of `text` is sent (and billed) as."""
    if all(c in _GSM or c in _GSM_EXT for c in text):
        n = sum(2 if c in _GSM_EXT else 1 for c in text)
        return 1 if n <= 160 else -(-n // 153)
    return 1 if len(text) <= 70 else -(-len(text) // 67)


def _users(audience):
    qs = User.objects.filter(is_active=True)
    if audience == 'candidates':
        qs = qs.filter(role=User.ROLE_STUDENT)
    elif audience == 'customers':
        qs = qs.filter(exam_access_grants__isnull=False).distinct()
    return qs.order_by('date_joined', 'pk')


def recipients(audience, service_notice=False):
    """-> ([(user, phone)], stats). Deterministic order; one entry per number."""
    if audience not in AUDIENCES:
        raise BroadcastError('invalid_audience', detail='Choose who should get the text.')
    out, seen = [], set()
    stats = {'users': 0, 'without_number': 0, 'opted_out': 0, 'duplicate_numbers': 0}
    for user in _users(audience).iterator():
        stats['users'] += 1
        phone = sms.contact_number(user)
        if not phone:
            stats['without_number'] += 1
            continue
        if not service_notice and not user.sms_notifications:
            stats['opted_out'] += 1
            continue
        if phone in seen:
            stats['duplicate_numbers'] += 1
            continue
        seen.add(phone)
        out.append((user, phone))
    return out, stats


def _clean_text(text):
    text = ' '.join(str(text or '').replace('\r', '').split(' ')).strip()
    if not text:
        raise BroadcastError('text_required', detail='Write the message to send.')
    if len(text) > MAX_TEXT:
        raise BroadcastError('text_too_long', detail=f'Keep the message to {MAX_TEXT} characters (two texts).')
    return text


def _room_this_hour():
    since = timezone.now() - timezone.timedelta(hours=1)
    used = SmsMessage.objects.filter(created_at__gte=since).exclude(last_error='rate_limited').count()
    return max(sms._cfg()['global_per_hour'] - used, 0)


def preview(audience, text, service_notice=False):
    text = _clean_text(text)
    if not sms.is_enabled():
        raise BroadcastError('sms_disabled', 503, 'SMS sending is off. Turn it on in System configuration.')
    people, stats = recipients(audience, service_notice)
    per = segments(text)
    return {
        'recipients': len(people), 'segments': per, 'texts_total': per * len(people),
        'characters': len(text), 'room_this_hour': _room_this_hour(), **stats,
    }


def send(actor, audience, text, *, service_notice=False, confirm_count=None, request_id='', request=None):
    """Queue the alert for everyone in `audience`; returns a summary. Refuses
    when the audience changed since the admin's preview, or when it would go
    over the hourly SMS limit (it would otherwise be cut off part-way)."""
    from apps.accounts.audit_chain import record_admin_action

    info = preview(audience, text, service_notice)
    text = _clean_text(text)
    rid = ''.join(c for c in str(request_id or '') if c.isalnum() or c == '-')[:40]
    if rid:
        earlier = SmsMessage.objects.filter(idempotency_key__startswith=f'bc:{rid}:').first()
        if earlier is not None:          # a double click: same alert, nobody texted twice
            n = SmsMessage.objects.filter(reference=earlier.reference).count()
            return {'reference': earlier.reference, 'queued': n, 'repeat': True, **info}
    if confirm_count is None or int(confirm_count) != info['recipients']:
        raise BroadcastError('recipients_changed', 409,
                             f'The number of people changed to {info["recipients"]}. Check the preview and send again.')
    if not info['recipients']:
        raise BroadcastError('no_recipients', 409, 'Nobody in this group can get the text.')
    if info['recipients'] > info['room_this_hour']:
        raise BroadcastError(
            'over_hourly_limit', 409,
            f'This would send {info["recipients"]} texts, but only {info["room_this_hour"]} more are allowed '
            f'this hour (System configuration, "All numbers, per hour"). Raise the limit or send to a smaller group.')

    people, _stats = recipients(audience, service_notice)
    ref = f'ALERT-{timezone.localdate():%Y%m%d}-{secrets.token_hex(3).upper()}'
    key = f'bc:{rid or secrets.token_hex(8)}:'
    preview_text = text[:320]
    queued = 0
    with transaction.atomic():
        for user, phone in people:
            msg = sms.queue_sms(phone, text, 'announcement', user=user, preview=preview_text,
                                idempotency_key=key + phone, reference=ref)
            if msg is not None and msg.status == SmsMessage.STATUS_QUEUED:
                queued += 1
        record_admin_action(actor, 'SMS_BROADCAST', 'SmsMessage', ref, request=request,
                            after={'audience': audience, 'service_notice': bool(service_notice),
                                   'recipients': len(people), 'queued': queued,
                                   'segments': info['segments'], 'text': preview_text})
        transaction.on_commit(lambda: _start_sending(ref))
    return {'reference': ref, 'queued': queued, 'repeat': False, **info}


def _start_sending(ref, max_seconds=900):
    """Send the queued alert now instead of waiting for the beat dispatcher
    (which may not run on a single server). Safe next to the dispatcher:
    each message is claimed before it is sent."""
    def run():
        close_old_connections()
        try:
            deadline = time.monotonic() + max_seconds
            while time.monotonic() < deadline:
                left = SmsMessage.objects.filter(reference=ref, status=SmsMessage.STATUS_QUEUED)
                due = list(left.filter(next_attempt_at__lte=timezone.now()).values_list('pk', flat=True)[:50])
                if not due:
                    if not left.exists():
                        return
                    time.sleep(15)       # retries wait for their back-off
                    continue
                backend = sms.get_backend()
                for pk in due:
                    sms.deliver(pk, backend=backend)
        except Exception:
            logger.warning('SMS alert %s: background sending stopped', ref, exc_info=True)
        finally:
            close_old_connections()
    threading.Thread(target=run, name=f'sms-alert-{ref}', daemon=True).start()
