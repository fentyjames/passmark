"""Visitors: people who are not signed in and confirm one phone number or
email to sit a free exam (docs/exam_bank.md "Exam access").

* begin(full_name, contact, consent, request) sends a 6-digit code (SMS via
  notifications.sms.queue_sms, or email via core.mailer). The answer is the
  same whether the contact is new or already known (enumeration-safe).
  Limits: 60 s between codes and 3 codes an hour per contact, 10 code sends
  an hour per IP (cache counter), 5 wrong tries per code, 10 min lifetime.
* confirm(contact, code, request) -> (visitor, token). The visitor row is
  keyed on an HMAC of the normalised contact, so clearing cookies or using
  another browser and verifying the same contact lands on the same row (and
  its free allowance). A new random browser token is issued on every
  confirmation (cookie `al_xv`, HttpOnly, SameSite=Lax, Secure on HTTPS);
  only its HMAC is stored, so the previous browser's token stops working.
  Unless the guest asks to be remembered (30 days), the cookie ends with the
  browser and the token after 12 hours: guests often use shared computers.
* National ID is never collected. The exam records keep only the HMAC and a
  masked form of the contact. A phone number also stays in the platform's
  outgoing SMS log (notifications.SmsMessage.phone, for delivery records);
  the message text there is encrypted and wiped once final. Codes, tokens
  and plain contacts are never logged or audited.
* Emails are hashed in canonical form (canonical_email): '+tag' dropped,
  Gmail dots dropped, so one mailbox is one free exam.
* confirm_for_user(): a signed-in account with no verified contact confirms
  one the same way before its free exam counts (entitlements 'verify_contact').
"""
import hmac
import logging
import re
import secrets
import unicodedata
from datetime import timedelta

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext as _

from apps.core.keys import data_key
from ..models import ExamVisitor, ExamVisitorCode

logger = logging.getLogger(__name__)

COOKIE_NAME = 'al_xv'
CONSENT_VERSION = '2026-12-24'
CODE_TTL_SECONDS = 600
RESEND_SECONDS = 60
MAX_CODES_PER_HOUR = 3
MAX_WRONG_TRIES = 5
IP_MAX_CODES_PER_HOUR = 10
# Limits that survive re-issuing a code: total wrong guesses per contact, and
# failed confirm attempts per IP, in a rolling hour.
MAX_WRONG_PER_CONTACT_PER_HOUR = 10
IP_MAX_CONFIRMS_PER_HOUR = 30
TOKEN_DAYS = 30
BROWSER_TOKEN_HOURS = 12          # not remembered; the prefix marks such a token (part of what is hashed)
BROWSER_TOKEN_PREFIX = 'b.'
_EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,253}\.[A-Za-z]{2,}$')


class VisitorError(Exception):
    def __init__(self, code, http=400):
        super().__init__(code)
        self.code = code
        self.http = http


def _now():
    return timezone.now()


def _hmac(purpose, value) -> str:
    return salted_hmac(f'passmark.exambank.{purpose}', value, secret=data_key(), algorithm='sha256').hexdigest()


def contact_hash(kind, normalised) -> str:
    return _hmac('visitor_contact', f'{kind}:{normalised}')


def token_hash(token) -> str:
    return _hmac('visitor_token', str(token or ''))


def ip_hash(request) -> str:
    from apps.accounts.net import client_ip
    ip = client_ip(request) if request is not None else None
    return _hmac('ip', ip) if ip else ''


def mask_email(email) -> str:
    local, _at, domain = str(email or '').partition('@')
    if not domain:
        return ''
    return f'{local[:1]}•••@{domain}'


_GMAIL_DOMAINS = ('gmail.com', 'googlemail.com')


def _clean_email(raw) -> str:
    return unicodedata.normalize('NFKC', str(raw or '')).strip().lower()


def canonical_email(raw) -> str:
    """The form an email is hashed in, so one mailbox is one contact:
    NFKC + lower-case + trimmed; '+tag' dropped for every domain; for Gmail
    the dots are dropped and googlemail.com is gmail.com. (No production
    visitor rows existed when this form changed on 2026-11-13.)"""
    email = _clean_email(raw)
    local, at, domain = email.rpartition('@')
    if not at:
        return email
    local = local.split('+', 1)[0]
    if domain in _GMAIL_DOMAINS:
        local, domain = local.replace('.', ''), 'gmail.com'
    return f'{local}@{domain}'


def parse_contact(raw, allowed='phone_or_email'):
    """-> (kind, normalised, masked). Emails are canonical_email() (masked from
    what was typed); phones are E.164. Raises VisitorError('invalid_contact')."""
    from apps.accounts.phone import mask_phone, normalize_phone
    value = str(raw or '').strip()
    if not value or len(value) > 254:
        raise VisitorError('invalid_contact')
    if '@' in value:
        if allowed == 'phone':
            raise VisitorError('contact_kind_not_allowed')
        email = _clean_email(value)
        canon = canonical_email(email)
        if not _EMAIL_RE.match(email) or not _EMAIL_RE.match(canon) or email.endswith('@pin.invalid'):
            raise VisitorError('invalid_contact')
        return ExamVisitor.KIND_EMAIL, canon, mask_email(email)
    if allowed == 'email':
        raise VisitorError('contact_kind_not_allowed')
    try:
        phone = normalize_phone(value)
    except ValidationError:
        raise VisitorError('invalid_contact')
    if not phone:
        raise VisitorError('invalid_contact')
    return ExamVisitor.KIND_PHONE, phone, mask_phone(phone)


def _code_hash(row_id, code) -> str:
    return _hmac('visitor_code', f'{row_id}:{code}')


def _ip_key(iph):
    return f'exam-visitor-codes:{iph or "unknown"}'


def _confirm_rate_key(request):
    return f'exam-visitor-confirm-fails:{ip_hash(request) or "unknown"}'


def _check_confirm_rate(request):
    """Refuse once an IP has made too many *wrong* confirms this hour.
    Correct codes don't count: a school or mobile carrier puts many genuine
    users behind one address (NAT/CGNAT)."""
    from django.conf import settings
    if not settings.DEBUG and (cache.get(_confirm_rate_key(request)) or 0) >= IP_MAX_CONFIRMS_PER_HOUR:
        raise VisitorError('rate_limited', 429)


def _count_failed_confirm(request):
    key = _confirm_rate_key(request)
    if cache.add(key, 1, 3600):
        return
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, 3600)


def _check_code_counted(chash, code, request):
    try:
        return _check_code(chash, code)
    except VisitorError as exc:
        if exc.code in ('code_invalid', 'code_locked'):
            _count_failed_confirm(request)
        raise


def _count_ip_send(iph):
    key = _ip_key(iph)
    if cache.add(key, 1, 3600):
        return
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, 3600)


def _deliver(kind, contact, code):
    minutes = CODE_TTL_SECONDS // 60
    text = _('Your PassMark exam code is %(code)s. It expires in %(m)d minutes. Do not share it.') % {
        'code': code, 'm': minutes}
    if kind == ExamVisitor.KIND_PHONE:
        from apps.notifications import sms
        if not sms.is_enabled():
            return
        msg = sms.queue_sms(contact, text, 'verification', preview=_('Exam verification code (hidden)'),
                            expires_at=_now() + timedelta(seconds=CODE_TTL_SECONDS))
        if msg is not None and msg.last_error == 'rate_limited':
            raise VisitorError('rate_limited', 429)
        return
    from apps.core import mailer
    try:
        mailer.send(_('Your PassMark exam code'), text, [contact], fail_silently=False)
    except Exception as exc:   # never echo the SMTP reply (it can contain the address)
        from apps.core.mailer import error_code
        logger.warning('Exam visitor code email failed: %s', error_code(exc))
        raise VisitorError('send_failed', 503)


def channel_available(kind) -> bool:
    if kind == ExamVisitor.KIND_PHONE:
        from apps.notifications import sms
        return sms.is_enabled()
    from apps.core import mailer
    return mailer.is_enabled()


def begin(full_name, contact, consent, request=None) -> dict:
    """Send a confirmation code. Same answer for a new or a known contact."""
    from apps.core import runtime_config
    cfg = runtime_config.exams()
    name = ' '.join(str(full_name or '').split())
    if len(name) < 2 or len(name) > 150:
        raise VisitorError('invalid_name')
    if consent is not True and str(consent).lower() not in ('true', '1', 'on', 'yes'):
        raise VisitorError('consent_required')
    kind, value, masked = parse_contact(contact, cfg['visitor_verification'])
    from django.conf import settings
    if not (settings.DEBUG and kind == ExamVisitor.KIND_PHONE) and not channel_available(kind):
        raise VisitorError('sms_unavailable' if kind == ExamVisitor.KIND_PHONE else 'email_unavailable', 503)
    iph = ip_hash(request)
    if not settings.DEBUG and (cache.get(_ip_key(iph)) or 0) >= IP_MAX_CODES_PER_HOUR:
        raise VisitorError('rate_limited', 429)
    chash = contact_hash(kind, value)
    now = _now()
    recent = ExamVisitorCode.objects.filter(contact_hash=chash, sent_at__gte=now - timedelta(hours=1))
    last = recent.order_by('-sent_at').first()
    if not settings.DEBUG:
        if last is not None and (now - last.sent_at).total_seconds() < RESEND_SECONDS:
            raise VisitorError('too_soon', 429)
        if recent.count() >= MAX_CODES_PER_HOUR:
            raise VisitorError('rate_limited', 429)
    code = f'{secrets.randbelow(10 ** 6):06d}'
    with transaction.atomic():
        row = ExamVisitorCode.objects.create(
            contact_hash=chash, contact_kind=kind, contact_masked=masked, full_name=name,
            consent_version=CONSENT_VERSION, code_hash='', sent_at=now,
            expires_at=now + timedelta(seconds=CODE_TTL_SECONDS), ip_hash=iph)
        row.code_hash = _code_hash(row.pk, code)
        row.save(update_fields=['code_hash'])
    _count_ip_send(iph)
    # The code goes to the address as typed; only the hash uses the canonical form.
    _deliver(kind, value if kind == ExamVisitor.KIND_PHONE else _clean_email(contact), code)
    res = {'sent': True, 'contact_kind': kind, 'contact_masked': masked,
           'expires_in': CODE_TTL_SECONDS, 'resend_after': RESEND_SECONDS}
    if settings.DEBUG:
        res['dev_code'] = code
    return res


def confirm(contact, code, request=None, remember=False):
    """-> (visitor, plain_token). Raises VisitorError('code_invalid' | 'code_locked')."""
    from apps.accounts.audit_chain import record_admin_action
    from apps.core import runtime_config
    kind, value, masked = parse_contact(contact, runtime_config.exams()['visitor_verification'])
    _check_confirm_rate(request)
    row = _check_code_counted(contact_hash(kind, value), code, request)
    token = ('' if remember else BROWSER_TOKEN_PREFIX) + secrets.token_urlsafe(32)
    visitor, created = _upsert_visitor(row, kind, value, masked, token=token)
    from . import entitlements
    entitlements.link_visitor_to_user(visitor, kind, value, raw_email=_clean_email(contact))
    record_admin_action(None, 'EXAM_VISITOR_VERIFIED', 'exam_visitor', str(visitor.pk),
                        extra={'contact_kind': kind, 'new_visitor': created}, request=request)
    return visitor, token


def confirm_for_user(user, contact, code, request=None):
    """A signed-in account without a verified contact confirms one (same
    codes and limits as a visitor) before its free exam counts. The visitor
    record of that contact is linked to the account, so the free allowance
    is shared by contact; a contact already linked to another account is
    refused ('contact_in_use'). No browser token is issued."""
    from apps.accounts.audit_chain import record_admin_action
    from apps.core import runtime_config
    kind, value, masked = parse_contact(contact, runtime_config.exams()['visitor_verification'])
    chash = contact_hash(kind, value)
    existing = ExamVisitor.objects.filter(contact_hash=chash).only('linked_user_id').first()
    if existing is not None and existing.linked_user_id and existing.linked_user_id != user.pk:
        raise VisitorError('contact_in_use', 409)
    _check_confirm_rate(request)
    row = _check_code_counted(chash, code, request)
    visitor, created = _upsert_visitor(row, kind, value, masked, token=None)
    ExamVisitor.objects.filter(pk=visitor.pk, linked_user__isnull=True).update(linked_user=user)
    visitor.refresh_from_db(fields=['linked_user'])
    if visitor.linked_user_id != user.pk:
        raise VisitorError('contact_in_use', 409)
    record_admin_action(user, 'EXAM_VISITOR_VERIFIED', 'exam_visitor', str(visitor.pk), request=request,
                        extra={'contact_kind': kind, 'new_visitor': created, 'linked_account': True})
    return visitor


def _check_code(chash, code):
    """Consume the newest open code of a contact. Raises 'code_invalid' / 'code_locked'."""
    code = re.sub(r'\s', '', str(code or ''))
    now = _now()
    ok = False
    with transaction.atomic():
        row = (ExamVisitorCode.objects.select_for_update()
               .filter(contact_hash=chash, consumed_at__isnull=True, expires_at__gt=now)
               .order_by('-sent_at').first())
        if row is None:
            raise VisitorError('code_invalid')
        if row.attempts >= MAX_WRONG_TRIES:
            raise VisitorError('code_locked', 429)
        # Requesting a fresh code must not reset the guess budget.
        recent_wrong = (ExamVisitorCode.objects
                        .filter(contact_hash=chash, sent_at__gte=now - timedelta(hours=1),
                                consumed_at__isnull=True)
                        .aggregate(n=Sum('attempts'))['n'] or 0)
        if recent_wrong >= MAX_WRONG_PER_CONTACT_PER_HOUR:
            raise VisitorError('code_locked', 429)
        row.attempts += 1
        ok = len(code) == 6 and code.isdigit() and hmac.compare_digest(row.code_hash, _code_hash(row.pk, code))
        if ok:
            row.consumed_at = now
        row.save(update_fields=['attempts', 'consumed_at'])
    # Raised after the block commits, so a wrong guess still counts.
    if not ok:
        raise VisitorError('code_invalid')
    return row


def _upsert_visitor(row, kind, value, masked, token=None):
    """-> (visitor, created). With `token`, its hash becomes the browser
    credential (the previous browser's stops working)."""
    chash = row.contact_hash
    now = _now()
    created = False
    with transaction.atomic():
        visitor = ExamVisitor.objects.select_for_update().filter(contact_hash=chash).first()
        if visitor is None:
            try:
                with transaction.atomic():
                    visitor = ExamVisitor.objects.create(
                        full_name=row.full_name, contact_kind=kind, contact_hash=chash, contact_masked=masked,
                        created_ip_hash=row.ip_hash)
                    created = True
            except IntegrityError:
                visitor = ExamVisitor.objects.select_for_update().get(contact_hash=chash)
        visitor.full_name = row.full_name
        visitor.contact_masked = masked
        visitor.verified_at = now
        visitor.consent_at = now
        visitor.consent_version = row.consent_version or CONSENT_VERSION
        if token is not None:
            visitor.token_hash = token_hash(token)
            visitor.token_issued_at = now
        visitor.save()
    return visitor, created


def visitor_from_request(request):
    """The verified visitor whose browser token is in the `al_xv` cookie, or None."""
    token = getattr(request, 'COOKIES', {}).get(COOKIE_NAME) if request is not None else None
    if not token or len(token) > 200:
        return None
    lifetime = (timedelta(hours=BROWSER_TOKEN_HOURS) if token.startswith(BROWSER_TOKEN_PREFIX)
                else timedelta(days=TOKEN_DAYS))
    cutoff = _now() - lifetime
    return (ExamVisitor.objects.filter(token_hash=token_hash(token), verified_at__isnull=False,
                                       token_issued_at__gte=cutoff).first())


def set_cookie(response, token, request):
    age = None if token.startswith(BROWSER_TOKEN_PREFIX) else TOKEN_DAYS * 86400
    response.set_cookie(COOKIE_NAME, token, max_age=age, httponly=True, samesite='Lax',
                        secure=bool(request is not None and request.is_secure()), path='/')
    return response


def clear_cookie(response):
    response.delete_cookie(COOKIE_NAME, path='/', samesite='Lax')
    return response


def sign_out(visitor):
    if visitor is not None:
        ExamVisitor.objects.filter(pk=visitor.pk).update(token_hash='', token_issued_at=None)


def describe(visitor) -> dict:
    from . import entitlements
    return {'name': visitor.full_name, 'contact_masked': visitor.contact_masked,
            'contact_kind': visitor.contact_kind, 'verified_at': visitor.verified_at,
            'free_available': entitlements.visitor_free_left(visitor)}
