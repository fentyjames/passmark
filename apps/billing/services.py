"""Checkout, webhook fulfillment, manual verification, receipt generation, and refund services."""
import io
import logging
import uuid
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.audit_chain import record_admin_action
from apps.exambank.models import ExamAccessGrant
from . import gateway_config
from .gateways import base as gw_base, registry
from .gateways.base import GatewayError
from .models import BillingReceipt, ExamOrder, ExamPlan, PaymentWebhookEvent

logger = logging.getLogger(__name__)

ALLOWED_EVIDENCE_MAGIC = (
    (b'%PDF-', 'pdf'),
    (b'\x89PNG\r\n\x1a\n', 'png'),
    (b'\xff\xd8\xff', 'jpg'),
    (b'RIFF', 'webp'),
)
EVIDENCE_CONTENT_TYPES = {'pdf': 'application/pdf', 'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp'}


def evidence_kind(head: bytes) -> str:
    """The evidence type read from the file's first bytes ('' if it is not an allowed type).
    The uploader's filename and declared content type are never trusted."""
    for sig, kind in ALLOWED_EVIDENCE_MAGIC:
        if head.startswith(sig):
            if kind == 'webp' and head[8:12] != b'WEBP':
                return ''
            return kind
    return ''


def can_verify_orders(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and (getattr(user, 'role', '') in ('admin', 'superadmin') or user.is_superuser)
        and getattr(user, 'organization_id', None) is None
    )


def _issue_receipt(order: ExamOrder) -> BillingReceipt:
    existing = BillingReceipt.objects.filter(order=order).first()
    if existing:
        return existing
    year = timezone.now().year
    for _ in range(5):
        suffix = uuid.uuid4().hex[:6].upper()
        number = f'PMK-RCP-{year}-{suffix}'
        try:
            return BillingReceipt.objects.create(order=order, receipt_number=number)
        except IntegrityError:
            existing = BillingReceipt.objects.filter(order=order).first()
            if existing:
                return existing
    raise RuntimeError('Could not allocate unique receipt number.')


def start_checkout(*, user, plan: ExamPlan, gateway_key: str, request=None, base_url='', beneficiary=None,
                   promo_code=''):
    """Create an ExamOrder and initiate online checkout or return manual instructions.

    `beneficiary` lets a parent/guardian pay for a linked child: the order is
    the payer's, the grant goes to the child. Only a child with an APPROVED
    GuardianLink to the payer is accepted.
    """
    if not user or not user.is_authenticated:
        raise PermissionDenied('Sign in to purchase a subscription or exam pack.')
    if not plan.is_active or plan.price <= Decimal('0'):
        raise ValidationError('This plan is not currently open for purchase.')
    if beneficiary is not None and beneficiary.pk == user.pk:
        beneficiary = None
    if beneficiary is not None:
        from apps.accounts import guardians
        if not guardians.is_guardian_of(user, beneficiary):
            raise ValidationError('You can only pay for a child whose account is linked to yours and approved.')

    gw = registry.get(gateway_key)
    is_super = getattr(user, 'role', '') == 'superadmin' or user.is_superuser
    mode = gateway_config.offered_mode(gateway_key, superadmin=is_super)
    if not mode:
        raise ValidationError('This payment method is not currently enabled.')

    supported = gateway_config.currencies_for(gateway_key, mode)
    if plan.currency.upper() not in supported:
        raise ValidationError(f'{gw.public_title} does not accept {plan.currency}.')

    from . import promos
    with transaction.atomic():
        # The promo row is locked while its usage is counted, so two buyers
        # cannot both take its last redemption.
        try:
            q = promos.quote(user, plan, promo_code, lock=True)
        except promos.PromoError as exc:
            raise ValidationError(promos.message(exc.code), code=exc.code)
        order = ExamOrder.objects.create(
            user=user,
            beneficiary=beneficiary,
            organization=getattr(beneficiary or user, 'organization', None),
            plan=plan,
            amount=q.amount,
            list_price=q.list_price,
            discount_amount=q.discount,
            promo_code=q.promo,
            currency=plan.currency.upper(),
            gateway=gateway_key,
            gateway_mode=mode,
            is_test=(mode == 'sandbox'),
        )

    if gw.kind == 'manual':
        creds = gateway_config.credentials(gateway_key, mode)
        info = {
            'kind': 'manual',
            'order_id': str(order.pk),
            'reference': order.reference,
            'amount': str(order.amount),
            'currency': order.currency,
            'gateway': gateway_key,
            'title': gw.public_title,
            'details': gw.public_details(creds),
        }
        return order, info

    creds = gateway_config.credentials(gateway_key, mode)
    return_url, cancel_url = gateway_config.return_urls(order, request=request, base_url=base_url)
    checkout = gw.create_checkout(order, creds, mode, return_url=return_url, cancel_url=cancel_url)
    order.provider_checkout_id = checkout.checkout_id
    if checkout.subscription_id:
        order.provider_subscription_id = checkout.subscription_id
    order.save(update_fields=['provider_checkout_id', 'provider_subscription_id', 'updated_at'])

    return order, {
        'kind': 'online',
        'order_id': str(order.pk),
        'reference': order.reference,
        'redirect_url': checkout.redirect_url,
        'checkout_id': checkout.checkout_id,
    }


@transaction.atomic
def fulfill_paid_order(order: ExamOrder, *, transaction_id='', subscription_id='', actor=None, request=None) -> ExamAccessGrant:
    """Idempotently mark an order PAID, mint its ExamAccessGrant (stacking active subscriptions), and issue a receipt."""
    locked = ExamOrder.objects.select_for_update().select_related('plan', 'user', 'beneficiary', 'grant').get(pk=order.pk)
    if locked.grant_id and locked.status == ExamOrder.STATUS_PAID:
        _issue_receipt(locked)
        return locked.grant
    if locked.status == ExamOrder.STATUS_REFUNDED:
        # A provider can still report a refunded checkout as paid; never re-open it.
        raise ValidationError('This order was refunded and cannot be paid again.')

    now = timezone.now()
    plan = locked.plan
    recipient = locked.recipient  # the child for a guardian's gift, else the payer
    plan_types = list(plan.exam_types or [])
    plan_subjects = list(plan.subjects or [])

    if plan.plan_kind == ExamPlan.KIND_SUBSCRIPTION:
        attempts_allowed = None
        # Serialise fulfilments per user: two renewals settling at once (two
        # orders, or a webhook racing a return-page refresh) must not both
        # read the same subscription end and lose one renewal's days.
        type(recipient).objects.select_for_update().filter(pk=recipient.pk).first()
        # Stack renewal onto any currently active unlimited subscription with
        # the same scope (exam types AND subjects, order-insensitive).
        same_types = {str(t).upper() for t in plan_types}
        same_subjects = {str(s).strip().lower() for s in plan_subjects}
        active_subs = ExamAccessGrant.objects.filter(
            user=recipient,
            attempts_allowed__isnull=True,
            revoked_at__isnull=True,
            expires_at__gt=now,
        )
        matching_ends = [
            g.expires_at
            for g in active_subs
            if g.expires_at
            and {str(t).upper() for t in (g.exam_types or [])} == same_types
            and {str(s).strip().lower() for s in (g.subjects or [])} == same_subjects
        ]
        starts_at = max([now, *matching_ends])
        expires_at = starts_at + timedelta(days=int(plan.valid_days or 30))
    else:
        attempts_allowed = int(plan.attempts_count or 1)
        starts_at = now
        expires_at = now + timedelta(days=int(plan.valid_days or 90))

    grant = locked.grant
    if grant is None:
        grant = ExamAccessGrant.objects.create(
            user=recipient,
            source=ExamAccessGrant.SOURCE_PAYMENT,
            attempts_allowed=attempts_allowed,
            exam_types=plan_types,
            subjects=plan_subjects,
            starts_at=starts_at,
            expires_at=expires_at,
            granted_by=actor if getattr(actor, 'pk', None) else None,
        )
        from apps.exambank.services.access_codes import audit_grant
        audit_grant(actor if getattr(actor, 'pk', None) else None, grant, request=request)

    locked.grant = grant
    locked.status = ExamOrder.STATUS_PAID
    locked.paid_at = locked.paid_at or now
    if transaction_id:
        locked.provider_transaction_id = transaction_id[:160]
    if subscription_id:
        locked.provider_subscription_id = subscription_id[:160]
    if actor and getattr(actor, 'pk', None):
        locked.verified_by = actor
        locked.verified_at = now
    locked.save()

    _issue_receipt(locked)
    if locked.promo_code_id:
        from . import promos
        promos.reward_referrer(locked, request=request)
    record_admin_action(
        actor if getattr(actor, 'pk', None) else None,
        'BILLING_ORDER_PAID',
        'exam_order',
        str(locked.pk),
        after={
            'reference': locked.reference,
            'plan': plan.code,
            'amount': str(locked.amount),
            'currency': locked.currency,
            'promo_code': locked.promo_code.code if locked.promo_code_id else None,
            'discount': str(locked.discount_amount),
            'grant_id': str(grant.pk),
            'beneficiary_id': str(locked.beneficiary_id) if locked.beneficiary_id else None,
        },
        request=request,
    )
    return grant


@transaction.atomic
def refund_order(order: ExamOrder, *, actor=None, reason='', request=None) -> ExamOrder:
    """Mark a paid order refunded and revoke its ExamAccessGrant."""
    if actor is not None and not can_verify_orders(actor):
        raise PermissionDenied('Only platform finance/admin staff can refund exam orders.')
    locked = ExamOrder.objects.select_for_update().select_related('grant').get(pk=order.pk)
    if locked.status == ExamOrder.STATUS_REFUNDED:
        return locked  # already refunded: no second revoke or audit row
    if locked.status != ExamOrder.STATUS_PAID:
        raise ValidationError('Only a paid order can be refunded.')
    now = timezone.now()
    locked.status = ExamOrder.STATUS_REFUNDED
    if reason:
        locked.rejection_reason = reason[:300]
    locked.save(update_fields=['status', 'rejection_reason', 'updated_at'])

    if locked.grant_id:
        ExamAccessGrant.objects.filter(pk=locked.grant_id, revoked_at__isnull=True).update(
            revoked_at=now,
            attempts_allowed=F('attempts_used'),
            updated_at=now,
        )
        record_admin_action(
            actor if getattr(actor, 'pk', None) else None,
            'EXAM_ACCESS_REVOKE',
            'exam_access_grant',
            str(locked.grant_id),
            reason=reason or 'order refunded',
            after={'order': locked.reference},
            request=request,
        )

    from . import promos, refunds
    promos.revoke_reward(locked, actor=actor, request=request)
    refunds.close_for_refunded_order(locked, actor=actor, reason=reason)
    record_admin_action(
        actor if getattr(actor, 'pk', None) else None,
        'BILLING_ORDER_REFUNDED',
        'exam_order',
        str(locked.pk),
        reason=reason or 'order refunded',
        after={'reference': locked.reference, 'status': locked.status},
        request=request,
    )
    return locked


def _locate_order(ev) -> ExamOrder | None:
    if ev.checkout_id:
        found = ExamOrder.objects.filter(provider_checkout_id=ev.checkout_id).first()
        if found:
            return found
    if ev.reference:
        found = ExamOrder.objects.filter(reference=ev.reference).first()
        if found:
            return found
    for tid in ev.transaction_ids or ():
        if tid:
            found = ExamOrder.objects.filter(provider_transaction_id=tid).first()
            if found:
                return found
    return None


def _amounts_match(order: ExamOrder, state) -> bool:
    if state.currency and state.currency.upper() != order.currency.upper():
        return False
    if state.amount is None:
        return False
    return Decimal(str(state.amount)) >= order.amount


# Outcomes that must NOT consume the event id: the provider's retry of the same
# event (e.g. after the order row commits, or once a pending payment settles)
# has to be processed again rather than dropped as a duplicate.
RETRYABLE_WEBHOOK_OUTCOMES = frozenset({
    'order_not_found', 'no_state', 'processing', gw_base.PENDING,
})


def _record_event_outcome(provider_key, mode, ev, order, outcome):
    """Record an outcome for an event that never reached the locked processing
    step (kept for auditing). Replaces only a retryable row, never a terminal
    outcome a concurrent delivery may have written.
    """
    fields = {'mode': mode, 'event_type': ev.event_type, 'order': order, 'outcome': outcome}
    updated = PaymentWebhookEvent.objects.filter(
        provider=provider_key, event_id=ev.event_id, outcome__in=RETRYABLE_WEBHOOK_OUTCOMES,
    ).update(**fields)
    if updated:
        return
    try:
        with transaction.atomic():
            PaymentWebhookEvent.objects.create(provider=provider_key, event_id=ev.event_id, **fields)
    except IntegrityError:
        pass  # a row exists already (terminal, or created concurrently)


def process_webhook(provider_key: str, mode: str, raw_body: bytes, headers: dict, request=None) -> dict:
    """Verify signature, deduplicate by (provider, event_id), validate amount/currency, and apply transition."""
    gw = registry.get(provider_key)
    creds = gateway_config.credentials(provider_key, mode)
    parsed = gw.verify_webhook(raw_body, headers, creds, mode)
    ev = gw.parse_event(parsed)
    if ev is None or not ev.event_id:
        return {'ok': True, 'ignored': True}

    if PaymentWebhookEvent.objects.filter(provider=provider_key, event_id=ev.event_id).exclude(
        outcome__in=RETRYABLE_WEBHOOK_OUTCOMES,
    ).exists():
        return {'ok': True, 'duplicate': True}

    order = _locate_order(ev)
    if order is None:
        _record_event_outcome(provider_key, mode, ev, None, 'order_not_found')
        return {'ok': True, 'outcome': 'order_not_found'}

    if order.gateway != provider_key or (order.gateway_mode or 'live') != mode:
        # A webhook signed for another provider or for the sandbox endpoint must
        # never settle this order (sandbox secrets are weaker and widely shared).
        logger.warning(
            'Webhook %s/%s event %s refused for order %s (gateway=%s mode=%s)',
            provider_key, mode, ev.event_id, order.reference, order.gateway, order.gateway_mode,
        )
        _record_event_outcome(provider_key, mode, ev, order, 'gateway_mismatch')
        return {'ok': True, 'outcome': 'gateway_mismatch'}

    state = gw.fetch_state(order, creds, mode) if ev.refetch else ev.payment
    if state is None:
        _record_event_outcome(provider_key, mode, ev, order, 'no_state')
        return {'ok': True, 'outcome': 'no_state'}

    with transaction.atomic():
        # Lock any earlier (retryable) row for this event so concurrent
        # provider retries serialise; re-check its outcome under the lock.
        hook_row = PaymentWebhookEvent.objects.select_for_update().filter(
            provider=provider_key, event_id=ev.event_id,
        ).first()
        if hook_row is not None:
            if hook_row.outcome not in RETRYABLE_WEBHOOK_OUTCOMES:
                return {'ok': True, 'duplicate': True}
            hook_row.mode = mode
            hook_row.event_type = ev.event_type
            hook_row.order = order
            hook_row.outcome = 'processing'
            hook_row.save(update_fields=['mode', 'event_type', 'order', 'outcome'])
        else:
            try:
                with transaction.atomic():
                    hook_row = PaymentWebhookEvent.objects.create(
                        provider=provider_key,
                        mode=mode,
                        event_id=ev.event_id,
                        event_type=ev.event_type,
                        order=order,
                        outcome='processing',
                    )
            except IntegrityError:
                return {'ok': True, 'duplicate': True}

        if state.state == gw_base.PAID and order.status == ExamOrder.STATUS_REFUNDED:
            hook_row.outcome = 'ignored_refunded'
            hook_row.save(update_fields=['outcome'])
            return {'ok': True, 'outcome': 'ignored_refunded'}

        if state.state == gw_base.PAID:
            if not _amounts_match(order, state):
                hook_row.outcome = 'amount_mismatch'
                hook_row.detail = f'expected {order.currency} {order.amount}, got {state.currency} {state.amount}'[:300]
                hook_row.save(update_fields=['outcome', 'detail'])
                logger.warning('Billing webhook amount mismatch for %s: %s', order.reference, hook_row.detail)
                return {'ok': True, 'outcome': 'amount_mismatch'}

            fulfill_paid_order(
                order,
                transaction_id=state.transaction_id,
                subscription_id=state.subscription_id,
                request=request,
            )
            hook_row.outcome = 'paid'
            hook_row.detail = state.detail[:300]
            hook_row.save(update_fields=['outcome', 'detail'])
            return {'ok': True, 'outcome': 'paid'}

        if state.state == gw_base.REFUNDED:
            if order.status not in (ExamOrder.STATUS_PAID, ExamOrder.STATUS_REFUNDED):
                # Refund seen before (or instead of) the paid event: close the
                # order as refunded so a late PAID delivery can't fulfil it.
                locked = ExamOrder.objects.select_for_update().get(pk=order.pk)
                if locked.status not in (ExamOrder.STATUS_PAID, ExamOrder.STATUS_REFUNDED):
                    locked.status = ExamOrder.STATUS_REFUNDED
                    locked.save(update_fields=['status', 'updated_at'])
                hook_row.outcome = 'ignored_refund_unpaid'
                hook_row.save(update_fields=['outcome'])
                return {'ok': True, 'outcome': 'ignored_refund_unpaid'}
            refund_order(order, actor=None, reason='Provider refund event', request=request)
            hook_row.outcome = 'refunded'
            hook_row.save(update_fields=['outcome'])
            return {'ok': True, 'outcome': 'refunded'}

        if state.state in (gw_base.FAILED, gw_base.CANCELLED) and order.status == ExamOrder.STATUS_PENDING:
            order.status = ExamOrder.STATUS_FAILED if state.state == gw_base.FAILED else ExamOrder.STATUS_CANCELLED
            order.save(update_fields=['status', 'updated_at'])
            hook_row.outcome = order.status
            hook_row.save(update_fields=['outcome'])
            return {'ok': True, 'outcome': order.status}

        hook_row.outcome = state.state
        hook_row.detail = state.detail[:300]
        hook_row.save(update_fields=['outcome', 'detail'])
        return {'ok': True, 'outcome': state.state}


def refresh_order_from_provider(order: ExamOrder, *, params=None, request=None) -> ExamOrder:
    """Server-to-server verification on browser return URL (never trusts query params directly)."""
    if order.status in (ExamOrder.STATUS_PAID, ExamOrder.STATUS_REFUNDED):
        return order
    gw = registry.get(order.gateway)
    if gw.kind != 'online':
        return order
    creds = gateway_config.credentials(order.gateway, order.gateway_mode)
    state = gw.fetch_state(order, creds, order.gateway_mode, params=params)
    if state.state == gw_base.PAID and _amounts_match(order, state):
        fulfill_paid_order(
            order,
            transaction_id=state.transaction_id,
            subscription_id=state.subscription_id,
            request=request,
        )
        order.refresh_from_db()
    elif state.state == gw_base.CANCELLED and order.status == ExamOrder.STATUS_PENDING:
        order.status = ExamOrder.STATUS_CANCELLED
        order.save(update_fields=['status', 'updated_at'])
    return order


def _validate_evidence_file(uploaded):
    if uploaded is None:
        return
    if uploaded.size > 10 * 1024 * 1024:
        raise ValidationError('Receipt file must be 10 MB or smaller.')
    head = uploaded.read(16)
    uploaded.seek(0)
    kind = evidence_kind(head)
    if not kind:
        raise ValidationError('Upload a PDF, PNG, JPEG, or WEBP receipt.')
    # Store under the detected type only: a "slip.html" holding PDF magic bytes becomes slip.pdf.
    uploaded.name = f'evidence.{kind}'
    return kind


def _is_manual_gateway(order: ExamOrder) -> bool:
    try:
        return registry.get(order.gateway).kind == 'manual'
    except Exception:
        return False


@transaction.atomic
def submit_manual_proof(
    order: ExamOrder,
    *,
    user,
    payer_reference: str,
    payer_phone: str = '',
    evidence_file=None,
) -> ExamOrder:
    if order.user_id != user.pk:
        raise PermissionDenied('You do not own this order.')
    if not _is_manual_gateway(order):
        raise ValidationError('Payment proof is only accepted for manual payment methods.')
    # Lock: a concurrent verify/reject must not be overwritten by this save.
    order = ExamOrder.objects.select_for_update().get(pk=order.pk)
    if order.status not in (ExamOrder.STATUS_PENDING, ExamOrder.STATUS_AWAITING_VERIFICATION):
        raise ValidationError('This order can no longer accept payment proof.')
    ref = (payer_reference or '').strip()
    if len(ref) < 4:
        raise ValidationError('Enter a valid transaction reference or receipt ID.')
    _validate_evidence_file(evidence_file)

    order.payer_reference = ref[:120]
    order.payer_phone = (payer_phone or '').strip()[:32]
    if evidence_file is not None:
        order.evidence_file = evidence_file
    order.status = ExamOrder.STATUS_AWAITING_VERIFICATION
    order.save(update_fields=['payer_reference', 'payer_phone', 'evidence_file', 'status', 'updated_at'])
    return order


_UNSETTLED_STATUSES = (ExamOrder.STATUS_AWAITING_VERIFICATION, ExamOrder.STATUS_PENDING)


@transaction.atomic
def verify_manual_order(order: ExamOrder, *, actor, request=None) -> ExamAccessGrant:
    if not can_verify_orders(actor):
        raise PermissionDenied('Only platform finance/admin staff can verify manual exam payments.')
    # Lock and re-read: a concurrent reject must not be resurrected into PAID.
    order = ExamOrder.objects.select_for_update().get(pk=order.pk)
    if actor.pk in (order.user_id, order.beneficiary_id) and not actor.is_superuser:
        raise PermissionDenied('Separation of duties: another administrator must verify your own order.')
    if order.status not in _UNSETTLED_STATUSES:
        raise ValidationError('Only pending or awaiting-verification orders can be verified.')
    if not _is_manual_gateway(order):
        # Online orders settle only through verified webhooks / fetch_state.
        raise ValidationError('Online payments are confirmed by the provider, not by staff.')
    return fulfill_paid_order(
        order,
        transaction_id=order.payer_reference or f'MANUAL-{order.reference}',
        actor=actor,
        request=request,
    )


@transaction.atomic
def reject_manual_order(order: ExamOrder, *, actor, reason: str, request=None) -> ExamOrder:
    if not can_verify_orders(actor):
        raise PermissionDenied('Only platform finance/admin staff can reject orders.')
    clean_reason = (reason or '').strip()
    if len(clean_reason) < 4:
        raise ValidationError('Provide a brief rejection reason for the candidate.')
    # Lock and re-check: rejecting a PAID order would orphan its grant/receipt,
    # and rejecting a REFUNDED one would clear the refund guard in
    # fulfill_paid_order so a webhook retry could re-mark it paid.
    order = ExamOrder.objects.select_for_update().get(pk=order.pk)
    if order.status not in _UNSETTLED_STATUSES:
        raise ValidationError('Only pending or awaiting-verification orders can be rejected.')
    order.status = ExamOrder.STATUS_FAILED
    order.rejection_reason = clean_reason[:300]
    order.verified_by = actor
    order.verified_at = timezone.now()
    order.save(update_fields=['status', 'rejection_reason', 'verified_by', 'verified_at', 'updated_at'])
    record_admin_action(
        actor,
        'BILLING_ORDER_REJECTED',
        'exam_order',
        str(order.pk),
        reason=clean_reason,
        after={'reference': order.reference, 'status': order.status},
        request=request,
    )
    return order


def _receipt_rows(order: ExamOrder, receipt: BillingReceipt):
    recipient = order.recipient
    rows = [
        ('Candidate', recipient.get_full_name() or recipient.display_identifier),
        ('Account', recipient.display_identifier),
    ]
    org = getattr(recipient, 'organization', None)
    if org is not None:
        rows.append(('Institution', org.name))
    if order.beneficiary_id:
        rows.append(('Paid by', f'{order.user.get_full_name() or order.user.email} ({order.user.email})'))
    rows += [
        ('Plan / package', order.plan.name),
        ('Plan type', order.plan.get_plan_kind_display()),
    ]
    if order.discount_amount and order.list_price:
        rows += [
            ('List price', f'{order.currency} {order.list_price:,.2f}'),
            ('Discount', f'-{order.currency} {order.discount_amount:,.2f}'
                         + (f' (code {order.promo_code.code})' if order.promo_code_id else '')),
        ]
    rows += [
        ('Payment method', order.gateway.replace('_', ' ').title()),
        ('Transaction ID', order.provider_transaction_id or order.payer_reference or order.reference),
        ('Paid at', (order.paid_at or receipt.issued_at).strftime('%d %b %Y, %H:%M UTC')),
    ]
    if order.grant:
        rows.append(('Entitlement', 'Unlimited timed exams & quizzes' if order.grant.attempts_allowed is None
                     else f'{order.grant.attempts_allowed} timed exam sitting(s)'))
        if order.grant.starts_at:
            rows.append(('Valid from', order.grant.starts_at.strftime('%d %b %Y, %H:%M UTC')))
        if order.grant.expires_at:
            rows.append(('Valid until', order.grant.expires_at.strftime('%d %b %Y, %H:%M UTC')))
    return rows


def generate_receipt_pdf(order: ExamOrder) -> bytes:
    """Render the official PassMark Online PDF receipt (ReportLab).

    Carries the platform logo uploaded on /admin-tools/hero-images/ (else the
    built-in mark) and the candidate institution's logo, via
    ``apps.core.pdf_branding``.
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    from apps.core.pdf_branding import draw_logo, institution_logo_path, passmark_logo_path

    ink = colors.HexColor('#0f172a')
    muted = colors.HexColor('#64748b')
    line = colors.HexColor('#e2e8f0')
    zebra = colors.HexColor('#f8fafc')
    brand = colors.HexColor('#1d4ed8')
    ok = colors.HexColor('#15803d')
    ok_bg = colors.HexColor('#dcfce7')

    receipt = _issue_receipt(order)
    recipient = order.recipient
    org = getattr(recipient, 'organization', None)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f'PassMark Online receipt {receipt.receipt_number}')
    c.setAuthor('PassMark Online')
    c.setSubject(f'Payment receipt for order {order.reference}')
    w, h = A4
    left, right = 18 * mm, w - 18 * mm
    content_w = right - left

    # ── Header: platform logo · title · institution logo ──
    top = h - 16 * mm
    logo_h = 18 * mm
    lw = draw_logo(c, passmark_logo_path(), left, top - logo_h, 46 * mm, logo_h, 'left')
    inst_path = institution_logo_path(org)
    rw = draw_logo(c, inst_path, right - 34 * mm, top - logo_h, 34 * mm, logo_h, 'right') if inst_path else 0
    text_x = left + (lw + 5 * mm if lw else 0)
    c.setFillColor(ink)
    c.setFont('Helvetica-Bold', 17)
    c.drawString(text_x, top - 7 * mm, 'PassMark Online')
    c.setFillColor(muted)
    c.setFont('Helvetica', 9.5)
    c.drawString(text_x, top - 12.5 * mm, 'Official payment receipt')
    c.setFont('Helvetica', 8)
    c.drawString(text_x, top - 17 * mm, 'Examination practice, timed CBT & quizzes')
    if not rw:
        c.setFillColor(muted)
        c.setFont('Helvetica', 8)
        c.drawRightString(right, top - 7 * mm, 'passmark.online')

    y = top - logo_h - 5 * mm
    c.setFillColor(brand)
    c.rect(left, y, content_w, 1.2 * mm, stroke=0, fill=1)

    # ── Title row + PAID badge ──
    y -= 13 * mm
    c.setFillColor(ink)
    c.setFont('Helvetica-Bold', 20)
    c.drawString(left, y, 'RECEIPT')
    badge_w, badge_h = 26 * mm, 8 * mm
    c.setFillColor(ok_bg)
    c.setStrokeColor(ok)
    c.setLineWidth(0.8)
    c.roundRect(right - badge_w, y - 1.5 * mm, badge_w, badge_h, 2 * mm, stroke=1, fill=1)
    c.setFillColor(ok)
    c.setFont('Helvetica-Bold', 10)
    c.drawCentredString(right - badge_w / 2, y + 1 * mm, 'PAID')

    # ── Meta boxes: receipt no · order ref · issued ──
    y -= 9 * mm
    box_h = 15 * mm
    gap = 4 * mm
    box_w = (content_w - 2 * gap) / 3
    meta = [
        ('RECEIPT NO.', receipt.receipt_number),
        ('ORDER REFERENCE', order.reference),
        ('ISSUED', receipt.issued_at.strftime('%d %b %Y')),
    ]
    for i, (label, val) in enumerate(meta):
        bx = left + i * (box_w + gap)
        c.setFillColor(zebra)
        c.setStrokeColor(line)
        c.setLineWidth(0.6)
        c.roundRect(bx, y - box_h, box_w, box_h, 1.6 * mm, stroke=1, fill=1)
        c.setFillColor(muted)
        c.setFont('Helvetica-Bold', 7)
        c.drawString(bx + 3.5 * mm, y - 5 * mm, label)
        c.setFillColor(ink)
        c.setFont('Helvetica-Bold', 10)
        text = str(val or '—')
        if c.stringWidth(text, 'Helvetica-Bold', 10) > box_w - 7 * mm:
            while len(text) > 4 and c.stringWidth(text + '…', 'Helvetica-Bold', 10) > box_w - 7 * mm:
                text = text[:-1]
            text += '…'
        c.drawString(bx + 3.5 * mm, y - 11 * mm, text)
    y -= box_h + 10 * mm

    # ── Details table ──
    c.setFillColor(ink)
    c.setFont('Helvetica-Bold', 11)
    c.drawString(left, y, 'Payment details')
    y -= 4 * mm
    label_w = 44 * mm
    val_w = content_w - label_w - 6 * mm
    for idx, (label, val) in enumerate(_receipt_rows(order, receipt)):
        lines = simpleSplit(str(val or '—'), 'Helvetica', 9.5, val_w) or ['—']
        row_h = max(8 * mm, (len(lines) * 4.4 + 3.6) * mm)
        if idx % 2 == 0:
            c.setFillColor(zebra)
            c.rect(left, y - row_h, content_w, row_h, stroke=0, fill=1)
        c.setFillColor(muted)
        c.setFont('Helvetica-Bold', 9)
        c.drawString(left + 3 * mm, y - 5.3 * mm, label)
        c.setFillColor(ink)
        c.setFont('Helvetica', 9.5)
        for j, ln in enumerate(lines):
            c.drawString(left + label_w, y - 5.3 * mm - j * 4.4 * mm, ln)
        y -= row_h
    c.setStrokeColor(line)
    c.setLineWidth(0.6)
    c.line(left, y, right, y)

    # ── Total ──
    y -= 6 * mm
    total_w, total_h = 80 * mm, 17 * mm
    c.setFillColor(ink)
    c.roundRect(right - total_w, y - total_h, total_w, total_h, 2 * mm, stroke=0, fill=1)
    c.setFillColor(colors.HexColor('#cbd5e1'))
    c.setFont('Helvetica-Bold', 8)
    c.drawString(right - total_w + 5 * mm, y - 6.5 * mm, 'TOTAL PAID')
    c.setFillColor(colors.white)
    c.setFont('Helvetica-Bold', 16)
    c.drawRightString(right - 5 * mm, y - 12.5 * mm, f'{order.currency} {order.amount:,.2f}')
    c.setFillColor(muted)
    c.setFont('Helvetica', 8.5)
    note = simpleSplit('Thank you for your payment. Your access was activated automatically when the '
                       'payment was confirmed. Keep this receipt for your records.',
                       'Helvetica', 8.5, content_w - total_w - 8 * mm)
    for j, ln in enumerate(note):
        c.drawString(left, y - 5 * mm - j * 4 * mm, ln)

    # ── Footer: verification + brand line ──
    fy = 36 * mm
    c.setStrokeColor(line)
    c.line(left, fy, right, fy)
    c.setFillColor(muted)
    c.setFont('Helvetica-Bold', 7.5)
    c.drawString(left, fy - 5 * mm, 'VERIFICATION TOKEN')
    c.setFillColor(ink)
    c.setFont('Courier', 8)
    c.drawString(left, fy - 9.5 * mm, receipt.verification_token)
    c.setFillColor(muted)
    c.setFont('Helvetica', 7.5)
    c.drawString(left, fy - 14 * mm, 'Quote the receipt number and token to PassMark Online support to confirm '
                                     'this receipt is genuine.')
    c.setFont('Helvetica-Oblique', 7.5)
    c.drawString(left, 12 * mm, 'PassMark Online — Sierra Leone & West Africa examination practice platform')
    c.drawRightString(right, 12 * mm, f'Generated {timezone.now().strftime("%d %b %Y, %H:%M UTC")}')
    c.showPage()
    c.save()
    return buf.getvalue()


def seed_default_plans():
    """Create starter West Africa plans across Sierra Leone (SLE), Nigeria (NGN), Ghana (GHS), and USD if empty."""
    defaults = [
        dict(
            code='sl-single-exam-2sle',
            name='Sierra Leone Single-Exam Quick Pass',
            description='1 official-duration timed CBT mock exam sitting (WASSCE, BECE, or NPSE), valid for 30 days.',
            plan_kind=ExamPlan.KIND_PACK,
            billing_interval=ExamPlan.INTERVAL_ONE_TIME,
            valid_days=30,
            attempts_count=1,
            price=Decimal('2.00'),
            currency='SLE',
            country_focus='SL',
            exam_types=['WASSCE', 'BECE', 'NPSE'],
            is_featured=True,
            sort_order=0,
        ),
        dict(
            code='sl-monthly-unlimited',
            name='Sierra Leone Monthly Unlimited Pass',
            description='Unlimited WASSCE, BECE & NPSE timed mock exams, practice sets, quizzes, and PDF reports for 30 days.',
            plan_kind=ExamPlan.KIND_SUBSCRIPTION,
            billing_interval=ExamPlan.INTERVAL_MONTHLY,
            valid_days=30,
            attempts_count=None,
            price=Decimal('120.00'),
            currency='SLE',
            country_focus='SL',
            exam_types=['WASSCE', 'BECE', 'NPSE'],
            is_featured=True,
            sort_order=1,
        ),
        dict(
            code='sl-exam-pack-5',
            name='Sierra Leone 5-Exam Attempt Pack',
            description='5 official-duration timed CBT mock exam sittings (WASSCE, BECE, or NPSE), valid for 90 days.',
            plan_kind=ExamPlan.KIND_PACK,
            billing_interval=ExamPlan.INTERVAL_ONE_TIME,
            valid_days=90,
            attempts_count=5,
            price=Decimal('45.00'),
            currency='SLE',
            country_focus='SL',
            exam_types=['WASSCE', 'BECE', 'NPSE'],
            is_featured=False,
            sort_order=2,
        ),
        dict(
            code='ng-monthly-unlimited',
            name='Nigeria Monthly WASSCE / JAMB / NECO Pass',
            description='Unlimited JAMB UTME, WASSCE & NECO timed CBT mocks, topic quizzes, and performance analytics.',
            plan_kind=ExamPlan.KIND_SUBSCRIPTION,
            billing_interval=ExamPlan.INTERVAL_MONTHLY,
            valid_days=30,
            attempts_count=None,
            price=Decimal('4500.00'),
            currency='NGN',
            country_focus='NG',
            exam_types=['WASSCE', 'JAMB', 'NECO', 'BECE'],
            is_featured=True,
            sort_order=3,
        ),
        dict(
            code='ng-jamb-pack-10',
            name='Nigeria JAMB & SSCE 10-Exam Pack',
            description='10 timed CBT mock exams across JAMB UTME, WASSCE & NECO, valid for 90 days.',
            plan_kind=ExamPlan.KIND_PACK,
            billing_interval=ExamPlan.INTERVAL_ONE_TIME,
            valid_days=90,
            attempts_count=10,
            price=Decimal('2500.00'),
            currency='NGN',
            country_focus='NG',
            exam_types=['JAMB', 'WASSCE', 'NECO'],
            is_featured=False,
            sort_order=4,
        ),
        dict(
            code='gh-monthly-unlimited',
            name='Ghana Monthly WASSCE & BECE Pass',
            description='Unlimited Ghana WASSCE & BECE timed mock sittings, quizzes, and weak-topic analytics.',
            plan_kind=ExamPlan.KIND_SUBSCRIPTION,
            billing_interval=ExamPlan.INTERVAL_MONTHLY,
            valid_days=30,
            attempts_count=None,
            price=Decimal('55.00'),
            currency='GHS',
            country_focus='GH',
            exam_types=['WASSCE', 'BECE'],
            is_featured=True,
            sort_order=5,
        ),
        dict(
            code='wa-termly-all-access',
            name='West Africa Termly All-Access Pass (90 Days)',
            description='90 days of unlimited WASSCE, BECE, NPSE, JAMB & NECO mocks, quizzes, and downloadable reports.',
            plan_kind=ExamPlan.KIND_SUBSCRIPTION,
            billing_interval=ExamPlan.INTERVAL_TERMLY,
            valid_days=90,
            attempts_count=None,
            price=Decimal('15.00'),
            currency='USD',
            country_focus='WA',
            exam_types=[],
            is_featured=True,
            sort_order=6,
        ),
    ]
    created = 0
    for item in defaults:
        _, was_created = ExamPlan.objects.get_or_create(code=item['code'], defaults=item)
        created += int(was_created)
    return created
