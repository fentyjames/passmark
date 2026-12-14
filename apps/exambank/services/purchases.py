"""Exam purchase bridge for PassMark Online, backed by apps.billing (ExamPlan & ExamOrder)."""
import logging
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

HOW_TO_PAY_URL = '/pricing/'
REPORT_PAYMENT_URL = '/billing/'


class PurchaseError(Exception):
    def __init__(self, code, http=400):
        super().__init__(code)
        self.code = code
        self.http = http


def price():
    """Return (amount: Decimal, currency: str) from active featured billing plan or exams config."""
    try:
        from apps.billing.models import ExamPlan
        featured = ExamPlan.objects.filter(is_active=True, price__gt=0).order_by('sort_order', 'price').first()
        if featured is not None:
            return featured.price, featured.currency
    except Exception:
        pass
    from apps.core import runtime_config
    cfg = runtime_config.exams()
    try:
        amount = Decimal(str(cfg['exam_price']))
    except (InvalidOperation, TypeError, ValueError):
        amount = Decimal('0')
    return amount, cfg['exam_currency']


def repair_for_user(user) -> int:
    """Ensure any paid ExamOrder without a grant has its ExamAccessGrant fulfilled."""
    from apps.billing import services as billing_services
    from apps.billing.models import ExamOrder
    made = 0
    for order in ExamOrder.objects.filter(user=user, status=ExamOrder.STATUS_PAID, grant__isnull=True):
        try:
            billing_services.fulfill_paid_order(order)
            made += 1
        except Exception:
            logger.exception('Could not repair exam grant for order %s', order.pk)
    return made


def open_account(user):
    """Latest pending or awaiting-verification ExamOrder for the user, or None."""
    if not user or not getattr(user, 'is_authenticated', False):
        return None
    from apps.billing.models import ExamOrder
    return (
        ExamOrder.objects.filter(
            user=user,
            status__in=[ExamOrder.STATUS_PENDING, ExamOrder.STATUS_AWAITING_VERIFICATION],
        )
        .select_related('plan')
        .order_by('-created_at')
        .first()
    )


def start_purchase(user, request=None):
    """Redirect-friendly purchase descriptor pointing to PassMark Online /pricing/ checkout."""
    if user is None or not getattr(user, 'is_authenticated', False):
        raise PurchaseError('sign_in_required', 403)
    repair_for_user(user)
    existing = open_account(user)
    if existing is not None:
        return existing, False
    from apps.billing import services as billing_services
    from apps.billing.models import ExamPlan
    if not ExamPlan.objects.exists():
        billing_services.seed_default_plans()
    plan = ExamPlan.objects.filter(is_active=True, price__gt=0).order_by('sort_order', 'price').first()
    if plan is None:
        raise PurchaseError('purchase_off', 409)
    return plan, True


def describe(obj) -> dict:
    from apps.billing.models import ExamOrder, ExamPlan
    if isinstance(obj, ExamOrder):
        return {
            'order_id': str(obj.pk),
            'reference': obj.reference,
            'amount': str(obj.amount),
            'currency': obj.currency,
            'payment_status': obj.status,
            'how_to_pay_url': HOW_TO_PAY_URL,
            'report_payment_url': REPORT_PAYMENT_URL,
        }
    if isinstance(obj, ExamPlan):
        return {
            'plan_id': str(obj.pk),
            'plan_code': obj.code,
            'amount': str(obj.price),
            'currency': obj.currency,
            'payment_status': 'choose_gateway',
            'how_to_pay_url': HOW_TO_PAY_URL,
            'report_payment_url': REPORT_PAYMENT_URL,
        }
    return {'how_to_pay_url': HOW_TO_PAY_URL, 'report_payment_url': REPORT_PAYMENT_URL}
