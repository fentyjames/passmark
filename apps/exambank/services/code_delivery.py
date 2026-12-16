"""Voucher sale receipts, and sending a sold code to its buyer by SMS / email.

* ``receipt_pdf(code)`` -- a branded A4 receipt for one sale (masked code).
  Every sale gets a receipt number (``access_codes.new_receipt_number``).
* ``send_code(actor, code, phone=, email=)`` -- for buyers who paid some other
  way (mobile money, bank transfer, phone order): the plain code goes out by
  SMS (``notifications.sms.queue_sms``, purpose ``voucher``, encrypted at rest,
  masked preview) and/or email (with the receipt attached). The plain code is
  taken from the sale itself or from the encrypted copy
  (``code_vault``); it is never logged or audited -- the audit row holds the
  hint and masked contacts. At most ``MAX_SENDS`` sends per code.
"""
import io
import logging

from django.core.exceptions import ValidationError
from django.db.models import F
from django.template.loader import render_to_string
from django.utils import timezone

from apps.accounts.phone import mask_phone, normalize_phone

from ..models import ExamAccessCode
from . import code_vault
from .access_codes import CodeError, _clean_email

logger = logging.getLogger(__name__)
MAX_SENDS = 5
METHOD_LABELS = dict(ExamAccessCode.PAYMENT_METHOD_CHOICES)


SMS_LIMIT = 160   # one GSM-7 message; longer texts are sent (and billed) as several


def voucher_sms_text(plain, item, redeem_url, base, receipt):
    """The voucher SMS: the richest wording that still fits one message.

    SMS has no bold, so the code stands out by layout: alone on its own line,
    with nothing before or after it and no dash, so one tap or long-press
    selects all of it for copy and paste (a dash splits the selection). The
    receipt is always there; the item name and the link that fills in the
    code are dropped first when space runs out."""
    from .access_codes import normalise
    code = normalise(plain)
    item = item.encode('ascii', 'ignore').decode()
    head = 'PassMark Online voucher code:\n' + code + '\n'
    rcpt = f'Receipt {receipt}' if receipt else ''
    options = [
        f'{head}Redeem: {redeem_url}\n{item}. {rcpt}',
        f'{head}Redeem: {redeem_url}\n{rcpt}',
        f'{head}Redeem at {base}/billing/\n{item}. {rcpt}',
        f'{head}Redeem at {base}/billing/\n{rcpt}',
        f'{head}{rcpt}',
    ]
    options = [t.strip() for t in options]
    return next((t for t in options if len(t) <= SMS_LIMIT), options[-1])


def _sms_state(msg):
    """sent (the gateway has it) / queued (will be retried) / failed."""
    if msg is None:
        return 'failed'
    if msg.status == msg.STATUS_FAILED and msg.last_error == 'rate_limited':
        return 'rate_limited'
    if msg.status in (msg.STATUS_SUBMITTED, msg.STATUS_ACCEPTED, msg.STATUS_DELIVERED):
        return 'sent'
    return 'queued' if msg.status in (msg.STATUS_QUEUED, msg.STATUS_SENDING) else 'failed'


def _channel_reasons():
    from django.utils.translation import gettext as _
    return {
        ('sms', 'skipped'): _('No buyer phone number, so no SMS was sent.'),
        ('sms', 'disabled'): _('SMS is switched off: no SMS gateway is set up in System configuration.'),
        ('sms', 'failed'): _('The SMS gateway did not accept the message.'),
        ('sms', 'rate_limited'): _('No SMS was sent: this number has reached the hourly SMS limit '
                                   '(System configuration, "per number, per hour"). Try again later.'),
        ('email', 'skipped'): _('No buyer email address, so no email was sent.'),
        ('email', 'disabled'): _('Email is switched off in System configuration.'),
        ('email', 'failed'): _('Email could not be sent: the mail server refused the message or the login. '
                               'Check the SMTP settings and password in System configuration.'),
    }


def delivery_failure_detail(channels):
    """One sentence per channel saying why the code did not go out."""
    from django.utils.translation import gettext as _
    reasons = _channel_reasons()
    parts = [str(reasons[(ch, channels[ch])]) for ch in ('email', 'sms') if (ch, channels.get(ch)) in reasons]
    return ' '.join([str(_('The code was not sent.'))] + parts)


def mask_email(email):
    email = str(email or '')
    if '@' not in email:
        return ''
    name, domain = email.split('@', 1)
    return f'{name[:2]}•••@{domain}'


def _person(u):
    return (u.get_full_name() or getattr(u, 'display_identifier', '') or u.email) if u else ''


def _entitlement(code):
    if code.attempts_per_redemption is None:
        what = 'Unlimited timed exams'
    else:
        what = f'{code.attempts_per_redemption} timed exam sitting(s)'
    if code.valid_days:
        what += f', valid {code.valid_days} days from redemption'
    exams = ', '.join(code.exam_types or []) or 'All examinations'
    return what, exams


def _email_context(code, plain, item, redeem_url):
    """What the voucher email templates show (emails/voucher_code.html / .txt)."""
    from django.utils.translation import gettext as _
    what, exams = _entitlement(code)
    details = [(_('Item'), item), (_('Entitlement'), what), (_('Examinations'), exams)]
    if code.sale_price is not None:
        details.append((_('Amount paid'), f'{code.sale_currency} {code.sale_price:.2f}'))
    if code.expires_at:
        details.append((_('Redeem before'), timezone.localtime(code.expires_at).strftime('%d %b %Y')))
    details.append((_('Receipt number'), code.sale_receipt_number or '—'))
    steps = [
        _('Click "Redeem my code", or open PassMark Online and go to Subscriptions & Codes.'),
        _('Sign in, or create a free account with this email address.'),
        _('Enter your voucher code and press Redeem Code.'),
        _('Open the CBT Exam Hall and start your timed exam.'),
    ]
    return {'code': plain, 'item': item, 'buyer_name': code.buyer_name or '', 'redeem_url': redeem_url,
            'receipt_number': code.sale_receipt_number or '—', 'details': details, 'steps': steps}


def receipt_pdf(code, base_url='') -> bytes:
    """One A4 receipt for a sold voucher code. The code is masked."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    from apps.core.pdf_branding import draw_logos

    from .code_exports import public_base_url

    if code.sale_status != ExamAccessCode.SALE_SOLD:
        raise CodeError('code_not_sold', 400)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f'PassMark Online receipt {code.sale_receipt_number or ""}')
    w, h = A4
    ink, muted, rule = colors.HexColor('#0f172a'), colors.HexColor('#475569'), colors.HexColor('#e2e8f0')

    draw_logos(c, code.organization, left_x=20 * mm, right_x=w - 20 * mm, y=h - 30 * mm,
               max_w=18 * mm, max_h=18 * mm)
    c.setFillColor(ink)
    c.setFont('Helvetica-Bold', 16)
    c.drawString(42 * mm, h - 20 * mm, 'PassMark Online')
    c.setFont('Helvetica', 10)
    c.setFillColor(muted)
    c.drawString(42 * mm, h - 26 * mm, 'Voucher Sale Receipt')
    c.setFillColor(ink)
    c.setFont('Helvetica-Bold', 11)
    c.drawRightString(w - 42 * mm, h - 20 * mm, f'Receipt: {code.sale_receipt_number or "—"}')
    c.setFont('Helvetica', 9)
    sold_at = timezone.localtime(code.sold_at).strftime('%Y-%m-%d %H:%M') if code.sold_at else '—'
    c.drawRightString(w - 42 * mm, h - 26 * mm, f'Date: {sold_at}')
    c.setStrokeColor(ink)
    c.line(20 * mm, h - 36 * mm, w - 20 * mm, h - 36 * mm)

    what, exams = _entitlement(code)
    vendor = code.vendor if code.vendor_id else None
    buyer_contact = ' · '.join(x for x in (code.buyer_phone, code.buyer_email) if x)
    rows = [
        ('Item', code.plan.name if code.plan_id else (code.label or code.get_code_category_display())),
        ('Entitlement', what),
        ('Examinations', exams),
        ('Voucher code', f'•••••-••{code.code_hint}'),
        ('Amount paid', f'{code.sale_currency} {code.sale_price:.2f}' if code.sale_price is not None else '—'),
        ('Payment method', METHOD_LABELS.get(code.payment_method, '') or '—'),
        ('Payment reference', code.sale_reference or '—'),
        ('Buyer', code.buyer_name or '—'),
        ('Buyer contact', buyer_contact or '—'),
        ('Sold by', _person(code.sold_by) or '—'),
    ]
    if vendor is not None:
        rows.append(('Vendor', vendor.name))
        rows.append(('Vendor address', ', '.join(x for x in (vendor.address, vendor.city) if x)))
        rows.append(('Vendor phone', vendor.phone))
    if code.revoked_at:
        rows.append(('Status', 'REVOKED'))

    y = h - 48 * mm
    for label, val in rows:
        c.setFillColor(muted)
        c.setFont('Helvetica-Bold', 10)
        c.drawString(20 * mm, y, label)
        c.setFillColor(ink)
        c.setFont('Helvetica', 10)
        c.drawString(68 * mm, y, str(val)[:85])
        c.setStrokeColor(rule)
        c.line(20 * mm, y - 3 * mm, w - 20 * mm, y - 3 * mm)
        y -= 9 * mm

    c.setFillColor(muted)
    c.setFont('Helvetica', 9)
    base = public_base_url(base_url)
    c.drawString(20 * mm, y - 6 * mm, f'Redeem the code on your card or message at {base}/pricing/')
    c.drawString(20 * mm, y - 11 * mm, 'Keep this receipt as proof of purchase. Quote the receipt number for any query.')
    c.setFont('Helvetica-Oblique', 8)
    c.drawString(20 * mm, 15 * mm, 'PassMark Online — Sierra Leone & West Africa Examination Practice Platform')
    c.showPage()
    c.save()
    return buf.getvalue()


def receipt_filename(code):
    return f'passmark-receipt-{code.sale_receipt_number or code.code_hint}.pdf'


def _plain_for(code, plain=None):
    from . import access_codes
    if plain:
        norm = access_codes.normalise(plain)
        if access_codes.code_hash(norm) == code.code_hash:
            return access_codes.display(norm)
    plains, _skipped = code_vault.reveal_for_print([code])
    return plains.get(code.pk, '')


def send_code(actor, code, *, phone='', email='', plain=None, request=None, base_url=''):
    """Send a sold code to its buyer. -> {'sms': state, 'email': state, 'sent_to': masked}.

    ``phone`` / ``email`` default to the sale's buyer contact; ones given here
    fill a blank buyer contact on the sale. States: queued / sent / failed /
    disabled / skipped. Raises CodeError when nothing can be sent.
    """
    from apps.accounts.audit_chain import record_admin_action
    from apps.core import mailer
    from apps.notifications import sms

    from .code_exports import build_redeem_url

    code = ExamAccessCode.objects.select_related('plan', 'vendor', 'sold_by', 'organization').get(pk=code.pk)
    if code.sale_status != ExamAccessCode.SALE_SOLD:
        raise CodeError('code_not_sold', 400)
    if code.revoked_at:
        raise CodeError('already_revoked', 409)
    if code.code_send_count >= MAX_SENDS:
        raise CodeError('send_limit_reached', 429)
    try:
        phone = normalize_phone(phone or code.buyer_phone)
    except ValidationError:
        raise CodeError('invalid_phone', field='buyer_phone')
    email = _clean_email(email or code.buyer_email)
    if not phone and not email:
        raise CodeError('buyer_contact_required', field='buyer_phone')
    plain = _plain_for(code, plain)
    if not plain:
        raise CodeError('code_not_recoverable', 409)

    redeem_url = build_redeem_url(plain, base_url=base_url)
    item = code.plan.name if code.plan_id else (code.label or 'PassMark Online exam access')
    out = {'sms': 'skipped', 'email': 'skipped'}

    if phone:
        from .code_exports import public_base_url
        text = voucher_sms_text(plain, item, redeem_url, public_base_url(base_url),
                                code.sale_receipt_number or '')
        preview = f'PassMark Online voucher •••••-••{code.code_hint} receipt {code.sale_receipt_number or ""}'
        if not sms.is_enabled():
            out['sms'] = 'disabled'
        else:
            msg = sms.queue_sms(phone, text, 'voucher', preview=preview,
                                amount=code.sale_price,
                                currency=code.sale_currency if code.sale_price is not None else '',
                                reference=code.sale_receipt_number or '')
            if msg is not None and msg.status == msg.STATUS_QUEUED:
                # The buyer is usually waiting at the counter: try once now. A
                # temporary failure leaves it queued for the dispatcher to retry.
                try:
                    msg = sms.deliver(msg.pk) or msg
                except Exception:
                    logger.warning('Voucher SMS to %s: immediate send failed', mask_phone(phone), exc_info=True)
            out['sms'] = _sms_state(msg)

    if email:
        if not mailer.is_enabled():
            out['email'] = 'disabled'
        else:
            ctx = _email_context(code, plain, item, redeem_url)
            try:
                sent = mailer.send_with_attachments(
                    f'Your PassMark Online voucher code — receipt {code.sale_receipt_number or ""}'.strip(),
                    render_to_string('emails/voucher_code.txt', ctx).strip() + '\n', [email],
                    [(receipt_filename(code), receipt_pdf(code, base_url), 'application/pdf')],
                    html=render_to_string('emails/voucher_code.html', ctx))
                out['email'] = 'sent' if sent else 'failed'
            except Exception:
                logger.warning('Voucher email to %s failed', mask_email(email), exc_info=True)
                out['email'] = 'failed'

    if 'queued' not in out.values() and 'sent' not in out.values():
        err = CodeError('delivery_unavailable', 503)
        err.channels = out
        raise err

    sent_to = ', '.join(x for x in (mask_phone(phone) if out['sms'] in ('queued', 'sent') else '',
                                     mask_email(email) if out['email'] == 'sent' else '') if x)
    updates = {'code_send_count': F('code_send_count') + 1, 'code_last_sent_at': timezone.now(),
               'code_last_sent_to': sent_to[:200]}
    if phone and not code.buyer_phone:
        updates['buyer_phone'] = phone
    if email and not code.buyer_email:
        updates['buyer_email'] = email
    ExamAccessCode.objects.filter(pk=code.pk).update(**updates)
    record_admin_action(actor, 'EXAM_CODE_SENT', 'exam_access_code', str(code.pk), request=request,
                        extra={'hint': code.code_hint, 'sms': out['sms'], 'email': out['email'],
                               'to': sent_to, 'receipt': code.sale_receipt_number})
    out['sent_to'] = sent_to
    return out
