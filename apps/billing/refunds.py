"""Customer refund requests. The rule here is the one /refund-policy/ states.

* Changed mind: within REFUND_WINDOW_DAYS of payment and before any timed exam
  was started on the grant.
* Charged twice / charged without access: always accepted for review.
* Redeemed vouchers have no ExamOrder, so there is nothing to request here.

PassMark never moves money itself: staff send it back through the provider,
then complete the request with that payment's reference.
Lock order is always ExamOrder, then RefundRequest.
"""
import logging
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.audit_chain import record_admin_action

from .models import ExamOrder, RefundRequest

logger = logging.getLogger(__name__)

REFUND_WINDOW_DAYS = 7


def change_of_mind_open(order, now=None) -> bool:
    if order.status != ExamOrder.STATUS_PAID or not order.paid_at:
        return False
    if (now or timezone.now()) > order.paid_at + timedelta(days=REFUND_WINDOW_DAYS):
        return False
    return order.grant is None or order.grant.attempts_used == 0


def allowed_reasons(order) -> list:
    """Reasons the payer may still choose for this order (empty = no request)."""
    if order.is_test:
        return []
    past = list(order.refund_requests.all())  # prefetched by the list views
    if any(r.status == RefundRequest.STATUS_OPEN for r in past):
        return []
    reasons = []
    if order.status == ExamOrder.STATUS_PAID:
        if change_of_mind_open(order):
            reasons.append(RefundRequest.REASON_CHANGED_MIND)
        reasons.append(RefundRequest.REASON_DUPLICATE)
    elif order.status in (ExamOrder.STATUS_PENDING, ExamOrder.STATUS_FAILED, ExamOrder.STATUS_CANCELLED):
        reasons.append(RefundRequest.REASON_FAILED_CHARGE)
    declined = {r.reason for r in past if r.status == RefundRequest.STATUS_DECLINED}
    return [r for r in reasons if r not in declined]


def _locked_order(pk):
    return ExamOrder.objects.select_for_update(of=('self',)).select_related('grant', 'user').get(pk=pk)


def request_refund(order, *, user, reason, note='', request=None) -> RefundRequest:
    if order.user_id != user.pk:
        raise PermissionDenied('Only the payer can request a refund.')
    try:
        with transaction.atomic():
            locked = _locked_order(order.pk)
            if reason not in allowed_reasons(locked):
                raise ValidationError(_('This order cannot be refunded for that reason. See our Refund Policy.'))
            row = RefundRequest.objects.create(order=locked, reason=reason, note=str(note or '').strip()[:500])
            record_admin_action(user, 'BILLING_REFUND_REQUESTED', 'exam_order', str(locked.pk), reason=reason,
                                after={'reference': locked.reference, 'request': str(row.pk)}, request=request)
            transaction.on_commit(lambda: _notify_staff(row))
            return row
    except IntegrityError:
        raise ValidationError(_('A refund request for this order is already open.'))


def _open_request(pk, actor):
    """Lock the order, then its request; call inside a transaction."""
    from .services import can_verify_orders
    if not can_verify_orders(actor):
        raise PermissionDenied('Only platform finance/admin staff can decide refund requests.')
    order_id = RefundRequest.objects.values_list('order_id', flat=True).get(pk=pk)
    order = _locked_order(order_id)
    row = RefundRequest.objects.select_for_update().get(pk=pk)
    if row.status != RefundRequest.STATUS_OPEN:
        raise ValidationError(_('This refund request has already been decided.'))
    return order, row


def _decide(row, status, actor, *, payout_reference='', note=''):
    row.status = status
    row.payout_reference = payout_reference
    row.decision_note = note
    row.decided_by = actor if getattr(actor, 'pk', None) else None
    row.decided_at = timezone.now()
    row.save(update_fields=['status', 'payout_reference', 'decision_note', 'decided_by', 'decided_at'])
    transaction.on_commit(lambda: _notify_payer(row))


@transaction.atomic
def complete(pk, *, actor, payout_reference, note='', request=None) -> RefundRequest:
    """The money has been sent back: record its reference and end the access."""
    from .services import refund_order
    payout_reference = str(payout_reference or '').strip()[:160]
    if not payout_reference:
        raise ValidationError(_('Send the money back first, then enter the reference of that payment.'))
    order, row = _open_request(pk, actor)
    _decide(row, RefundRequest.STATUS_COMPLETED, actor, payout_reference=payout_reference,
            note=str(note or '').strip()[:300])
    if order.status == ExamOrder.STATUS_PAID:
        refund_order(order, actor=actor, reason=f'{row.get_reason_display()} ({payout_reference})'[:300],
                     request=request)
    elif order.status != ExamOrder.STATUS_REFUNDED:
        # Charged without access: close the order so a late "paid" event cannot fulfil it.
        order.status = ExamOrder.STATUS_REFUNDED
        order.save(update_fields=['status', 'updated_at'])
        record_admin_action(actor, 'BILLING_ORDER_REFUNDED', 'exam_order', str(order.pk), reason=row.reason,
                            after={'reference': order.reference, 'status': order.status,
                                   'payout_reference': payout_reference}, request=request)
    return row


@transaction.atomic
def decline(pk, *, actor, note, request=None) -> RefundRequest:
    note = str(note or '').strip()[:300]
    if not note:
        raise ValidationError(_('Give the customer a reason.'))
    order, row = _open_request(pk, actor)
    _decide(row, RefundRequest.STATUS_DECLINED, actor, note=note)
    record_admin_action(actor, 'BILLING_REFUND_DECLINED', 'exam_order', str(order.pk), reason=note,
                        after={'reference': order.reference, 'request': str(row.pk)}, request=request)
    return row


def close_for_refunded_order(order, *, actor=None, reason=''):
    """The order was refunded another way (provider event, staff button)."""
    for row in RefundRequest.objects.select_for_update().filter(order=order, status=RefundRequest.STATUS_OPEN):
        _decide(row, RefundRequest.STATUS_COMPLETED, actor, note=(reason or '')[:300])


def _notify_payer(row):
    from apps.notifications.models import Notification
    from apps.notifications.services import dispatch_alert
    order = row.order
    if row.status == RefundRequest.STATUS_COMPLETED:
        title = _('Refund sent for order %(ref)s') % {'ref': order.reference}
        message = _('%(currency)s %(amount)s has been sent back. Your bank or mobile money provider decides how '
                    'long it takes to arrive.') % {'currency': order.currency, 'amount': order.amount}
    else:
        title = _('Refund request declined for order %(ref)s') % {'ref': order.reference}
        message = row.decision_note
    try:
        dispatch_alert(order.user, notification_type=Notification.TYPE_SYSTEM, title=title, message=message,
                       action_url='/billing/', action_text=_('View order'), related_object_type='exam_order',
                       related_object_id=str(order.pk), idempotency_key=f'refund:{row.pk}:{row.status}',
                       category='billing')
    except Exception:  # noqa: BLE001 — a failed notice must not undo the decision
        logger.warning('Refund notice failed for %s', order.reference, exc_info=True)


def _notify_staff(row):
    from django.contrib.auth import get_user_model

    from apps.notifications.models import Notification
    order = row.order
    try:
        staff = get_user_model().objects.filter(role__in=['admin', 'superadmin'], organization__isnull=True,
                                                is_active=True)
        Notification.objects.bulk_create([
            Notification(recipient=u, title=_('Refund requested: %(ref)s') % {'ref': order.reference},
                         message=f'{order.currency} {order.amount} · {row.get_reason_display()}',
                         action_url='/admin-tools/billing/#refund-requests', action_text=_('Review'),
                         related_object_type='exam_order', related_object_id=str(order.pk)) for u in staff])
    except Exception:  # noqa: BLE001
        logger.warning('Staff refund notice failed for %s', order.reference, exc_info=True)
