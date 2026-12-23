"""School seat licences: bulk purchase, pro-forma invoice, staff-verified payment, seat assignment.

Flow (docs/billing.md "School seats"):
1. An institution admin requests N seats on an active plan -> SeatLicense
   (status 'invoiced', invoice number INV-<year>-<nnnnn>, due in DUE_DAYS).
   The pro-forma invoice PDF carries the bank-transfer details.
2. The school pays offline. Platform finance staff (services.can_verify_orders)
   mark it paid with the bank reference: this is the staff-verified manual
   payment path of CLAUDE.md §0.6, the only way a licence becomes usable.
   The licence runs from paid_at for plan.valid_days.
3. The institution admin assigns seats to its own active students. Each
   assignment mints one ExamAccessGrant (source='seat'; the plan's exam
   types, subjects and attempts) ending at the licence's expiry.
   Unassigning revokes that grant and frees the seat.
Cancelling a paid licence revokes every grant it minted.
"""
import io
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.audit_chain import record_admin_action
from utils.ids import parse_uuid
from apps.exambank.models import ExamAccessGrant
from .models import ExamPlan, SeatAssignment, SeatLicense

MAX_SEATS = 5000
DUE_DAYS = 14


def can_buy_seats(user) -> bool:
    """An institution's own admin (role admin with an organisation)."""
    return bool(getattr(user, 'is_authenticated', False) and user.is_active
                and getattr(user, 'role', '') == 'admin' and getattr(user, 'organization_id', None))


def can_see_license(user, lic: SeatLicense) -> bool:
    from .services import can_verify_orders
    if can_verify_orders(user):
        return True
    return can_buy_seats(user) and user.organization_id == lic.organization_id


def scoped_licenses(user):
    from .services import can_verify_orders
    qs = SeatLicense.objects.select_related('organization', 'plan')
    if can_verify_orders(user):
        return qs
    if can_buy_seats(user):
        return qs.filter(organization_id=user.organization_id)
    return qs.none()


def _next_invoice_number(now) -> str:
    prefix = f'INV-{now.year}-'
    last = (SeatLicense.objects.filter(invoice_number__startswith=prefix)
            .order_by('-invoice_number').values_list('invoice_number', flat=True).first())
    n = int(last.rsplit('-', 1)[1]) + 1 if last else 1
    return f'{prefix}{n:05d}'


def request_license(user, *, plan_id, seats, billing_contact='', purchase_order='', request=None) -> SeatLicense:
    if not can_buy_seats(user):
        raise PermissionDenied('Only an institution administrator can buy seats for their school.')
    plan_id = parse_uuid(plan_id)
    plan = ExamPlan.objects.filter(pk=plan_id, is_active=True).first() if plan_id else None
    if plan is None or plan.price <= 0:
        raise ValidationError('Choose a plan that is open for purchase.', code='invalid_plan')
    try:
        seats = int(seats)
    except (TypeError, ValueError):
        raise ValidationError('Enter how many seats you need.', code='invalid_seats')
    if not 1 <= seats <= MAX_SEATS:
        raise ValidationError(f'Seats must be between 1 and {MAX_SEATS}.', code='invalid_seats')
    now = timezone.now()
    unit = Decimal(plan.price).quantize(Decimal('0.01'))
    for _attempt in range(5):
        try:
            with transaction.atomic():
                lic = SeatLicense.objects.create(
                    invoice_number=_next_invoice_number(now), organization_id=user.organization_id, plan=plan,
                    seats=seats, unit_price=unit, amount=(unit * seats).quantize(Decimal('0.01')),
                    currency=plan.currency.upper(), billing_contact=str(billing_contact or '')[:200],
                    purchase_order=str(purchase_order or '')[:80],
                    due_date=(now + timedelta(days=DUE_DAYS)).date(), requested_by=user)
            break
        except IntegrityError:
            continue
    else:
        raise ValidationError('Could not number the invoice. Try again.', code='invoice_number')
    record_admin_action(user, 'BILLING_SEATS_REQUEST', 'seat_license', str(lic.pk),
                        after={'invoice': lic.invoice_number, 'plan': plan.code, 'seats': seats,
                               'amount': str(lic.amount), 'currency': lic.currency}, request=request)
    return lic


@transaction.atomic
def mark_paid(lic: SeatLicense, *, actor, payment_reference, request=None) -> SeatLicense:
    from .services import can_verify_orders
    if not can_verify_orders(actor):
        raise PermissionDenied('Only platform finance staff can confirm a seat payment.')
    lic = SeatLicense.objects.select_for_update().select_related('plan').get(pk=lic.pk)
    if lic.status == SeatLicense.STATUS_PAID:
        return lic
    if lic.status != SeatLicense.STATUS_INVOICED:
        raise ValidationError('Only an invoiced licence can be marked paid.', code='invalid_status')
    ref = str(payment_reference or '').strip()[:120]
    if not ref:
        raise ValidationError('Enter the bank or payment reference.', code='reference_required')
    now = timezone.now()
    lic.status = SeatLicense.STATUS_PAID
    lic.paid_at = now
    lic.expires_at = now + timedelta(days=int(lic.plan.valid_days or 30))
    lic.payment_reference = ref
    lic.verified_by = actor
    lic.save()
    record_admin_action(actor, 'BILLING_SEATS_PAID', 'seat_license', str(lic.pk),
                        after={'invoice': lic.invoice_number, 'reference': ref, 'amount': str(lic.amount),
                               'currency': lic.currency, 'expires_at': lic.expires_at.isoformat()}, request=request)
    return lic


@transaction.atomic
def cancel(lic: SeatLicense, *, actor, reason='', request=None) -> SeatLicense:
    from .services import can_verify_orders
    lic = SeatLicense.objects.select_for_update().get(pk=lic.pk)
    staff = can_verify_orders(actor)
    own_unpaid = can_see_license(actor, lic) and lic.status == SeatLicense.STATUS_INVOICED
    if not (staff or own_unpaid):
        raise PermissionDenied('Only platform finance staff can cancel a paid licence.')
    if lic.status == SeatLicense.STATUS_CANCELLED:
        return lic
    now = timezone.now()
    revoked = 0
    for a in lic.assignments.filter(revoked_at__isnull=True):
        _revoke(a, now)
        revoked += 1
    lic.status = SeatLicense.STATUS_CANCELLED
    lic.cancel_reason = str(reason or '')[:300]
    lic.save(update_fields=['status', 'cancel_reason', 'updated_at'])
    record_admin_action(actor, 'BILLING_SEATS_CANCEL', 'seat_license', str(lic.pk), reason=lic.cancel_reason,
                        after={'invoice': lic.invoice_number, 'grants_revoked': revoked}, request=request)
    return lic


def used_seats(lic: SeatLicense) -> int:
    return lic.assignments.filter(revoked_at__isnull=True).count()


def eligible_students(lic: SeatLicense):
    from apps.accounts.models import User
    taken = lic.assignments.filter(revoked_at__isnull=True).values('student_id')
    return (User.objects.filter(organization_id=lic.organization_id, role='student', is_active=True)
            .exclude(pk__in=taken).order_by('first_name', 'last_name', 'email'))


def assign(lic: SeatLicense, student_ids, *, actor, request=None) -> dict:
    if not (can_buy_seats(actor) and actor.organization_id == lic.organization_id):
        from .services import can_verify_orders
        if not can_verify_orders(actor):
            raise PermissionDenied('You can only assign seats of your own institution.')
    ids = [str(i) for i in (student_ids or [])][:MAX_SEATS]
    with transaction.atomic():
        lic = SeatLicense.objects.select_for_update().select_related('plan').get(pk=lic.pk)
        now = timezone.now()
        if lic.status != SeatLicense.STATUS_PAID:
            raise ValidationError('Seats can be assigned once the invoice is paid.', code='not_paid')
        if lic.expires_at and lic.expires_at <= now:
            raise ValidationError('This licence has expired.', code='expired')
        students = list(eligible_students(lic).filter(pk__in=ids))
        free = lic.seats - used_seats(lic)
        if len(students) > free:
            raise ValidationError(f'Only {free} seat(s) left on this licence.', code='not_enough_seats')
        plan = lic.plan
        attempts = None if plan.plan_kind == ExamPlan.KIND_SUBSCRIPTION else int(plan.attempts_count or 1)
        made = []
        for s in students:
            grant = ExamAccessGrant.objects.create(
                user=s, source=ExamAccessGrant.SOURCE_SEAT, attempts_allowed=attempts,
                exam_types=list(plan.exam_types or []), subjects=list(plan.subjects or []),
                starts_at=now, expires_at=lic.expires_at, granted_by=actor)
            made.append(SeatAssignment.objects.create(license=lic, student=s, grant=grant, assigned_by=actor))
    if made:
        record_admin_action(actor, 'BILLING_SEATS_ASSIGN', 'seat_license', str(lic.pk),
                            after={'invoice': lic.invoice_number, 'students': [str(a.student_id) for a in made]},
                            request=request)
    skipped = len(set(ids)) - len(made)
    return {'assigned': len(made), 'skipped': skipped, 'used': used_seats(lic), 'seats': lic.seats}


def _revoke(a: SeatAssignment, now):
    a.revoked_at = now
    a.save(update_fields=['revoked_at'])
    if a.grant_id:
        ExamAccessGrant.objects.filter(pk=a.grant_id, revoked_at__isnull=True).update(
            revoked_at=now, attempts_allowed=F('attempts_used'), updated_at=now)


def unassign(a: SeatAssignment, *, actor, request=None) -> None:
    lic = a.license
    if not can_see_license(actor, lic):
        raise PermissionDenied('You can only manage seats of your own institution.')
    with transaction.atomic():
        a = SeatAssignment.objects.select_for_update().get(pk=a.pk)
        if a.revoked_at:
            return
        _revoke(a, timezone.now())
    record_admin_action(actor, 'BILLING_SEATS_UNASSIGN', 'seat_license', str(lic.pk),
                        after={'invoice': lic.invoice_number, 'student': str(a.student_id)}, request=request)


# ── Pro-forma invoice PDF ───────────────────────────────────────────────

def _bank_details():
    try:
        from . import gateway_config
        from .gateways import registry
        mode = gateway_config.offered_mode('bank_transfer', superadmin=False)
        if not mode:
            return {}
        return registry.get('bank_transfer').public_details(gateway_config.credentials('bank_transfer', mode)) or {}
    except Exception:
        return {}


def invoice_pdf(lic: SeatLicense) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    from apps.core import pdf_theme as t

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    paid = lic.status == SeatLicense.STATUS_PAID
    cancelled = lic.status == SeatLicense.STATUS_CANCELLED
    title = 'INVOICE' if paid else 'PRO-FORMA INVOICE'
    c.setTitle(f'PassMark Online {title.lower()} {lic.invoice_number}')
    c.setAuthor('PassMark Online')
    badge, tone = (('PAID', (t.OK, t.OK_BG)) if paid else ('CANCELLED', (t.BAD, t.BAD_BG)) if cancelled
                   else ('AWAITING PAYMENT', (t.WARN, t.WARN_BG)))
    y = t.letterhead(c, lic.organization, 'School seat licence', 'Examination practice, timed CBT & quizzes')
    y = t.title_row(c, y, title, badge, tone)
    boxes = [('INVOICE NO.', lic.invoice_number), ('ISSUED', lic.created_at.strftime('%d %b %Y'))]
    if paid:
        boxes.append(('SEATS VALID UNTIL', f'{lic.expires_at:%d %b %Y}'))
    elif lic.due_date and not cancelled:
        boxes.append(('PAYMENT DUE', lic.due_date.strftime('%d %b %Y')))
    y = t.meta_boxes(c, y, boxes)

    rows = [('Bill to', lic.organization.name)]
    if lic.billing_contact:
        rows.append(('Contact', lic.billing_contact))
    if lic.purchase_order:
        rows.append(('Purchase order', lic.purchase_order))
    if paid:
        rows.append(('Paid', f'{lic.paid_at:%d %b %Y} · ref {lic.payment_reference}'))
    y = t.detail_rows(c, y, 'Billing details', rows)

    # Line item: the plan name wraps inside its own column.
    y -= 9 * mm
    pad = 3 * mm
    ends = (t.RIGHT - 72 * mm, t.RIGHT - 38 * mm, t.RIGHT - pad)       # right edges: seats, unit price, amount
    c.setFillColor(t.HEADER_BG)
    c.rect(t.LEFT, y - 8 * mm, t.WIDTH, 8 * mm, stroke=0, fill=1)
    c.setFillColor(t.TEXT)
    c.setFont(t.FONT_BOLD, 8)
    c.drawString(t.LEFT + pad, y - 5.2 * mm, 'DESCRIPTION')
    for x, label in zip(ends, ('SEATS', 'UNIT PRICE', 'AMOUNT')):
        c.drawRightString(x, y - 5.2 * mm, label)
    y -= 8 * mm
    plan = lic.plan
    term = (f'{plan.valid_days} days unlimited' if plan.plan_kind == ExamPlan.KIND_SUBSCRIPTION
            else f'{plan.attempts_count} timed sittings, {plan.valid_days} days')
    desc_w = ends[0] - 16 * mm - (t.LEFT + pad)
    lines = simpleSplit(plan.name, t.FONT_BOLD, 9.5, desc_w)
    c.setFillColor(t.INK)
    c.setFont(t.FONT_BOLD, 9.5)
    base = y - 5.8 * mm
    for i, line in enumerate(lines):
        c.drawString(t.LEFT + pad, base - i * 4.6 * mm, line)
    t.draw_fit(c, ends[0], base, f'{lic.seats:,}', t.FONT, 9.5, 14 * mm, min_size=7, align='right')
    t.draw_fit(c, ends[1], base, f'{lic.currency} {lic.unit_price:,.2f}', t.FONT, 9.5, 31 * mm, min_size=7,
               align='right')
    t.draw_fit(c, ends[2], base, f'{lic.currency} {lic.amount:,.2f}', t.FONT_BOLD, 9.5, 33 * mm, min_size=7,
               align='right')
    c.setFillColor(t.MUTED)
    c.setFont(t.FONT, 8.5)
    c.drawString(t.LEFT + pad, base - len(lines) * 4.6 * mm, term)
    y = base - len(lines) * 4.6 * mm - 4 * mm
    c.setStrokeColor(t.LINE)
    c.line(t.LEFT, y, t.RIGHT, y)
    y = t.total_box(c, y, 'TOTAL PAID' if paid else 'TOTAL DUE', f'{lic.currency} {lic.amount:,.2f}',
                    'Seats are assigned to students by the school administrator once payment is confirmed.')

    if not paid and not cancelled:
        lines = [f'{str(k).replace("_", " ").title()}: {v}'
                 for k, v in _bank_details().items() if v and isinstance(v, (str, int))]
        lines = lines or ['Bank transfer details are sent by PassMark Online finance on request.']
        lines = lines[:9] + [f'Use {lic.invoice_number} as the payment reference.']
        lines = [part for line in lines for part in simpleSplit(line, t.FONT, 9, t.WIDTH - 10 * mm)]
        y -= 9 * mm
        box_h = (len(lines) * 5 + 13) * mm
        c.setFillColor(t.ZEBRA)
        c.setStrokeColor(t.BORDER)
        c.roundRect(t.LEFT, y - box_h, t.WIDTH, box_h, 2 * mm, stroke=1, fill=1)
        c.setFillColor(t.INK)
        c.setFont(t.FONT_BOLD, 11)
        c.drawString(t.LEFT + 5 * mm, y - 7 * mm, 'How to pay')
        c.setFillColor(t.TEXT)
        c.setFont(t.FONT, 9)
        for i, line in enumerate(lines):
            c.drawString(t.LEFT + 5 * mm, y - 13.5 * mm - i * 5 * mm, line)
    t.page_foot(c)
    c.showPage()
    c.save()
    return buf.getvalue()


def dashboard_summary(user):
    """Seat totals for an institution admin's dashboard card (None for anyone else)."""
    if not can_buy_seats(user):
        return None
    from django.db.models import Count, Q, Sum
    from django.utils import timezone
    now = timezone.now()
    base = SeatLicense.objects.filter(organization_id=user.organization_id)
    live = base.filter(status=SeatLicense.STATUS_PAID).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
    seats_total = live.aggregate(n=Sum('seats'))['n'] or 0
    used = SeatAssignment.objects.filter(license__in=live, revoked_at__isnull=True).count()
    return {
        'seats': seats_total, 'used': used, 'free': max(seats_total - used, 0),
        'awaiting_payment': base.filter(status=SeatLicense.STATUS_INVOICED).count(),
        'licences': base.count(),
    }
