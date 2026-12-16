"""Outgoing SMS: a provider-neutral queue with honest delivery states.

Business code calls `queue_sms()` (an exact number) or `notify_user()` (the
user's preferred, consented contact number). Nothing is sent inline: rows
wait in `SmsMessage` (status `queued`) and `dispatch_due()` -- the Celery
beat task `dispatch_sms_queue_task`, or `manage.py send_queued_sms` -- hands
them to the configured backend. That is also the offline story: when the
server has no internet, messages stay queued and go out when it returns
(verification codes expire with their code instead of arriving late).

Rules kept here and nowhere else:
* gateway settings come from `runtime_config.sms()` (settings/.env, with
  System configuration overrides on top) and the API key from
  `secrets_store` (env first, else the encrypted saved key) -- never from a
  request; no provider assumptions in callers;
* the text is encrypted at rest and wiped once final; `body_preview` never
  contains a verification code; logs carry masked numbers only;
* "accepted by the provider" is never reported as "delivered" -- only a
  delivery report (`apply_delivery_report`) sets delivered;
* per-recipient and global hourly caps stop runaway cost;
* `idempotency_key` makes a retried caller queue one message, not two.
"""
import base64
import json
import logging
from dataclasses import dataclass
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.phone import mask_phone

from .models import SmsMessage

logger = logging.getLogger(__name__)

STALE_SENDING = timedelta(minutes=10)
DEFAULT_MAX_AGE = timedelta(hours=72)
FAILED_TEXT_RETENTION = timedelta(days=7)


# ── text at rest ────────────────────────────────────────────────────────
def _fernet():
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b'notifications.sms',
               info=b'fernet-key').derive(settings.SECRET_KEY.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt(text):
    return _fernet().encrypt(text.encode())


def _decrypt(blob):
    try:
        return _fernet().decrypt(bytes(blob)).decode()
    except (InvalidToken, TypeError, ValueError):
        return None


# ── configuration ───────────────────────────────────────────────────────
def _cfg():
    from apps.core import runtime_config
    return runtime_config.sms()


def _api_key():
    from apps.core import secrets_store
    return secrets_store.get_secret('sms.api_key')


def webhook_secret():
    from apps.core import secrets_store
    return secrets_store.get_secret('sms.webhook_secret')


# ── backends ────────────────────────────────────────────────────────────
@dataclass
class SendResult:
    ok: bool
    status: str = SmsMessage.STATUS_SUBMITTED   # submitted | accepted
    provider_message_id: str = ''
    error: str = ''
    transient: bool = False                     # retry later (network down, 5xx)


class DisabledBackend:
    name = 'disabled'
    enabled = False

    def send(self, phone, text, reference):     # pragma: no cover - never called
        return SendResult(ok=False, error='sms_disabled')


class ConsoleBackend:
    """Development: logs that a message would go out -- never its text."""
    name = 'console'
    enabled = True

    def send(self, phone, text, reference):
        logger.info('SMS (console backend) to %s, %d chars, ref %s', mask_phone(phone), len(text), reference)
        return SendResult(ok=True, status=SmsMessage.STATUS_ACCEPTED,
                          provider_message_id=f'console-{reference}')


class HttpJsonBackend:
    """A generic JSON-over-HTTPS gateway: POST {to, from, text, reference}
    to SMS_HTTP_URL with the API key in SMS_HTTP_AUTH_HEADER. A 2xx response
    with an `id` / `message_id` / `messageId` field is `accepted`; a 2xx
    without one is `submitted`. 4xx is a permanent failure; network errors,
    timeouts, 429 and 5xx are retried. Gateways with a different contract get
    their own backend class with the same `send()` signature."""
    name = 'http'
    enabled = True

    def send(self, phone, text, reference):
        import requests
        from apps.core import outbound, runtime_config
        cfg = _cfg()
        url = cfg['http_url']
        if not url:
            return SendResult(ok=False, error='sms_http_url_missing')
        # A URL saved from System configuration is re-resolved, vetted and
        # DNS-pinned for this very connection (no rebinding between check & use).
        overridden = runtime_config.is_overridden('sms', 'http_url')
        headers = {'Content-Type': 'application/json'}
        key = _api_key()
        if key:
            headers[cfg['auth_header']] = key
        payload = {'to': phone, 'from': cfg['sender_id'], 'text': text, 'reference': reference}
        try:
            # no redirects: a 30x could bounce the key to another host
            if overridden:
                resp = outbound.safe_request('POST', url, data=json.dumps(payload), headers=headers,
                                             timeout=cfg['timeout'], allow_redirects=False)
            else:
                resp = requests.post(url, data=json.dumps(payload), headers=headers,
                                     timeout=cfg['timeout'], allow_redirects=False)
        except outbound.OutboundBlocked as exc:
            return SendResult(ok=False, error=f'gateway_{exc.code}', transient=exc.code == 'dns_failed')
        except requests.RequestException as e:
            return SendResult(ok=False, error=f'network:{type(e).__name__}'[:120], transient=True)
        if resp.status_code == 429 or resp.status_code >= 500:
            return SendResult(ok=False, error=f'http_{resp.status_code}', transient=True)
        if resp.status_code >= 300:
            return SendResult(ok=False, error=f'http_{resp.status_code}')
        try:
            body = resp.json()
        except ValueError:
            body = {}
        ref = ''
        if isinstance(body, dict):
            ref = str(body.get('id') or body.get('message_id') or body.get('messageId') or '')[:120]
        return SendResult(ok=True, provider_message_id=ref,
                          status=SmsMessage.STATUS_ACCEPTED if ref else SmsMessage.STATUS_SUBMITTED)


SMSGATE_CLOUD_URL = 'https://api.sms-gate.app/3rdparty/v1/messages'


class SmsGateBackend:
    """SMSGate -- "SMS Gateway for Android" (sms-gate.app). Texts leave from the
    SIM of an Android phone running the SMSGate app. In the app's Cloud server
    mode it shows a username and password: save them as the SMS API key in the
    form ``username:password``. The gateway URL defaults to the SMSGate cloud;
    for a private SMSGate server use ``https://<host>/api/3rdparty/v1/messages``.
    202 + {"id": ...} means the phone has the message (accepted, not delivered)."""
    name = 'smsgate'
    enabled = True

    def send(self, phone, text, reference):
        import requests
        from apps.core import outbound, runtime_config
        cfg = _cfg()
        key = _api_key() or ''
        user, sep, password = key.partition(':')
        if not (sep and user.strip() and password):
            return SendResult(ok=False, error='smsgate_credentials_missing')
        url = cfg['http_url'] or SMSGATE_CLOUD_URL
        overridden = runtime_config.is_overridden('sms', 'http_url') and bool(cfg['http_url'])
        token = base64.b64encode(f'{user.strip()}:{password}'.encode()).decode()
        headers = {'Content-Type': 'application/json', 'Authorization': f'Basic {token}'}
        payload = {'phoneNumbers': [phone], 'textMessage': {'text': text}}
        try:
            if overridden:
                resp = outbound.safe_request('POST', url, data=json.dumps(payload), headers=headers,
                                             timeout=cfg['timeout'], allow_redirects=False)
            else:
                resp = requests.post(url, data=json.dumps(payload), headers=headers,
                                     timeout=cfg['timeout'], allow_redirects=False)
        except outbound.OutboundBlocked as exc:
            return SendResult(ok=False, error=f'gateway_{exc.code}', transient=exc.code == 'dns_failed')
        except requests.RequestException as e:
            return SendResult(ok=False, error=f'network:{type(e).__name__}'[:120], transient=True)
        if resp.status_code == 429 or resp.status_code >= 500:
            return SendResult(ok=False, error=f'http_{resp.status_code}', transient=True)
        if resp.status_code >= 300:
            return SendResult(ok=False, error=f'http_{resp.status_code}')
        try:
            body = resp.json()
        except ValueError:
            body = {}
        ref = str(body.get('id') or '')[:120] if isinstance(body, dict) else ''
        return SendResult(ok=True, provider_message_id=ref,
                          status=SmsMessage.STATUS_ACCEPTED if ref else SmsMessage.STATUS_SUBMITTED)


BACKENDS = {'disabled': DisabledBackend, 'console': ConsoleBackend, 'http': HttpJsonBackend,
            'smsgate': SmsGateBackend}


def get_backend():
    cls = BACKENDS.get(_cfg()['backend'], DisabledBackend)
    return cls()


def is_enabled():
    return get_backend().enabled


def configuration():
    """What the admin page may show: no URL, key or secret."""
    backend = get_backend()
    cfg = _cfg()
    return {
        'backend': backend.name,
        'enabled': backend.enabled,
        'sender_id': cfg['sender_id'],
        'gateway_configured': (bool(cfg['http_url']) if backend.name == 'http'
                               else ':' in (_api_key() or '') if backend.name == 'smsgate' else None),
        'delivery_reports_configured': bool(webhook_secret()),
        'require_verified_numbers': cfg['require_verified'],
        'per_recipient_per_hour': cfg['per_recipient_per_hour'],
        'global_per_hour': cfg['global_per_hour'],
        'max_attempts': cfg['max_attempts'],
    }


# ── queueing ────────────────────────────────────────────────────────────
def _over_limit(phone):
    hour_ago = timezone.now() - timedelta(hours=1)
    recent = SmsMessage.objects.filter(created_at__gte=hour_ago).exclude(last_error='rate_limited')
    cfg = _cfg()
    if recent.filter(phone=phone).count() >= cfg['per_recipient_per_hour']:
        return True
    return recent.count() >= cfg['global_per_hour']


def queue_sms(phone, text, purpose, *, user=None, preview=None, idempotency_key=None,
              expires_at=None, amount=None, currency='', reference=''):
    """Queue one SMS. Returns the SmsMessage (possibly an existing one for the
    same idempotency key), or None when SMS is disabled or `phone` is blank.
    `preview` replaces the stored readable text -- pass it whenever `text`
    contains a secret such as a verification code."""
    if not phone or not is_enabled():
        return None
    if idempotency_key:
        existing = SmsMessage.objects.filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing
    now = timezone.now()
    limited = _over_limit(phone)
    fields = dict(
        recipient=user, phone=phone, purpose=purpose,
        body_preview=(preview if preview is not None else text)[:320],
        idempotency_key=idempotency_key or None,
        expires_at=expires_at or now + DEFAULT_MAX_AGE,
        amount=amount, currency=(currency or '')[:3], reference=(reference or '')[:40],
    )
    if limited:
        fields.update(status=SmsMessage.STATUS_FAILED, last_error='rate_limited', failed_at=now)
    else:
        fields.update(status=SmsMessage.STATUS_QUEUED, body_enc=_encrypt(text), next_attempt_at=now)
    try:
        with transaction.atomic():
            msg = SmsMessage.objects.create(**fields)
    except IntegrityError:
        # A concurrent retry with the same key won the race.
        return SmsMessage.objects.filter(idempotency_key=idempotency_key).first()
    if limited:
        logger.warning('SMS to %s refused: hourly limit reached', mask_phone(phone))
    return msg


def contact_number(user):
    """The number to use for `user`, honouring their preferred contact, or ''.
    With SMS_REQUIRE_VERIFIED only a verified number counts."""
    pref = getattr(user, 'preferred_contact', '') or ('self' if user.phone else 'guardian')
    need_verified = _cfg()['require_verified']
    if pref == 'self' and user.phone and (user.phone_verified_at or not need_verified):
        return user.phone
    if pref == 'guardian' and user.guardian_phone and (user.guardian_phone_verified_at or not need_verified):
        return user.guardian_phone
    return ''


def notify_user(user, text, purpose, *, idempotency_key=None):
    """Queue a non-code SMS to `user` if they opted in and have a usable
    number. Never raises: SMS is an extra channel next to the in-app
    notification, so a problem here must not break the caller."""
    try:
        if user is None or not user.is_active or not getattr(user, 'sms_notifications', False):
            return None
        phone = contact_number(user)
        if not phone:
            return None
        return queue_sms(phone, text, purpose, user=user, idempotency_key=idempotency_key)
    except Exception:
        logger.warning('SMS notification could not be queued', exc_info=True)
        return None


# ── delivery ────────────────────────────────────────────────────────────
def _backoff(attempts):
    return timedelta(seconds=min(60 * (2 ** max(attempts - 1, 0)), 3600))


def _finalize(msg, status, error=''):
    msg.status = status
    # A failed notification keeps its (encrypted) text for an admin retry,
    # until dispatch_due() wipes it; a code is never kept.
    if status != SmsMessage.STATUS_FAILED or msg.purpose == 'verification':
        msg.body_enc = None
    if error:
        msg.last_error = error[:120]
    if status == SmsMessage.STATUS_FAILED:
        msg.failed_at = timezone.now()


def deliver(message_id, backend=None):
    """Send one queued message. Safe to call twice: a message is claimed with
    a conditional UPDATE, so only one caller sends it."""
    now = timezone.now()
    claimed = SmsMessage.objects.filter(
        pk=message_id, status=SmsMessage.STATUS_QUEUED).update(status=SmsMessage.STATUS_SENDING)
    if not claimed:
        return None
    msg = SmsMessage.objects.get(pk=message_id)
    backend = backend or get_backend()
    if msg.expires_at and msg.expires_at < now:
        _finalize(msg, SmsMessage.STATUS_FAILED, 'expired')
        msg.save()
        return msg
    if not backend.enabled:
        msg.status = SmsMessage.STATUS_QUEUED          # wait until SMS is switched on again
        msg.save(update_fields=['status', 'updated_at'])
        return msg
    text = _decrypt(msg.body_enc) if msg.body_enc else None
    if text is None:
        _finalize(msg, SmsMessage.STATUS_FAILED, 'unreadable')   # e.g. SECRET_KEY rotated
        msg.save()
        return msg
    msg.attempts += 1
    msg.provider = backend.name
    try:
        result = backend.send(msg.phone, text, str(msg.pk))
    except Exception as e:   # a backend bug must not leave the row stuck in "sending"
        logger.warning('SMS backend error for %s', mask_phone(msg.phone), exc_info=True)
        result = SendResult(ok=False, error=f'backend:{type(e).__name__}', transient=True)
    if result.ok:
        msg.status = result.status
        msg.provider_message_id = result.provider_message_id
        msg.submitted_at = timezone.now()
        msg.last_error = ''
        msg.body_enc = None
    elif result.transient and msg.attempts < _cfg()['max_attempts']:
        msg.status = SmsMessage.STATUS_QUEUED
        msg.last_error = result.error[:120]
        msg.next_attempt_at = timezone.now() + _backoff(msg.attempts)
    else:
        _finalize(msg, SmsMessage.STATUS_FAILED, result.error or 'failed')
    msg.save()
    return msg


def dispatch_due(limit=100):
    """Send whatever is due; also releases rows stuck in `sending` (a worker
    that died mid-send) and fails rows past their expiry. Returns a count."""
    now = timezone.now()
    SmsMessage.objects.filter(status=SmsMessage.STATUS_SENDING,
                              updated_at__lt=now - STALE_SENDING).update(status=SmsMessage.STATUS_QUEUED)
    SmsMessage.objects.filter(status=SmsMessage.STATUS_QUEUED, expires_at__lt=now).update(
        status=SmsMessage.STATUS_FAILED, last_error='expired', failed_at=now, body_enc=None)
    SmsMessage.objects.filter(status=SmsMessage.STATUS_FAILED, body_enc__isnull=False,
                              failed_at__lt=now - FAILED_TEXT_RETENTION).update(body_enc=None)
    if not is_enabled():
        return 0
    backend = get_backend()
    ids = list(SmsMessage.objects.filter(status=SmsMessage.STATUS_QUEUED, next_attempt_at__lte=now)
               .order_by('next_attempt_at').values_list('pk', flat=True)[:limit])
    sent = 0
    for pk in ids:
        if deliver(pk, backend=backend) is not None:
            sent += 1
    return sent


def retry(msg):
    """Admin retry of a failed message -- only while its text still exists."""
    if msg.status != SmsMessage.STATUS_FAILED or not msg.body_enc:
        return False
    now = timezone.now()
    msg.status = SmsMessage.STATUS_QUEUED
    msg.attempts = 0
    msg.next_attempt_at = now
    msg.last_error = ''
    if msg.expires_at and msg.expires_at < now:
        msg.expires_at = now + DEFAULT_MAX_AGE
    msg.save(update_fields=['status', 'attempts', 'next_attempt_at', 'last_error', 'expires_at',
                            'updated_at'])
    return True


def cancel(msg):
    if msg.status != SmsMessage.STATUS_QUEUED:
        return False
    _finalize(msg, SmsMessage.STATUS_CANCELLED)
    msg.save()
    return True


def apply_delivery_report(provider_message_id, status, error=''):
    """A gateway's delivery report. Only `delivered` / `failed` are final;
    anything else is ignored. A report never moves a message backwards."""
    if not provider_message_id or status not in ('delivered', 'failed'):
        return None
    msg = SmsMessage.objects.filter(provider_message_id=provider_message_id).first()
    if msg is None or msg.status in (SmsMessage.STATUS_DELIVERED, SmsMessage.STATUS_CANCELLED):
        return msg
    if status == 'delivered':
        msg.status = SmsMessage.STATUS_DELIVERED
        msg.delivered_at = timezone.now()
        msg.body_enc = None
    else:
        _finalize(msg, SmsMessage.STATUS_FAILED, f'report:{error}' if error else 'report:failed')
    msg.save()
    return msg
