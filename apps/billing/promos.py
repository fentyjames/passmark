"""Promo codes and referrals at checkout.

* ``quote(user, plan, code)`` -> Quote(promo, list_price, discount, amount),
  or raises PromoError with a stable code. ``start_checkout`` calls it
  inside a transaction with the promo row locked, so two buyers cannot both
  take the last redemption.
* Usage limits count orders that are paid or awaiting manual verification,
  plus pending orders younger than PENDING_HOLD (an abandoned checkout stops
  holding its use after that).
* A discount never makes an order free: percent codes are capped at
  MAX_PERCENT and every discount leaves at least MIN_PAYABLE_FRACTION of the
  list price. Free access is what vouchers are for; every paid grant still
  comes from a verified payment (CLAUDE.md §0.6).
* Referrals: each user's personal code (``referral_code_for``) gives a
  friend ``referral_discount_percent`` off their FIRST purchase (never the
  owner's own). When that order is paid, ``reward_referrer`` gives the owner
  ``referral_reward_days`` of unlimited access (ExamAccessGrant
  source='referral'), once per referred friend. Refunding the friend's
  order revokes the reward (``revoke_reward``).
"""
import secrets
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from django.db.models import Q
from django.utils import timezone

from .models import ExamOrder, ExamPlan, PromoCode, ReferralReward

MAX_PERCENT = Decimal('90')
MIN_PAYABLE_FRACTION = Decimal('0.10')
PENDING_HOLD = timedelta(hours=2)
CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'   # no 0/O/1/I/L
CENT = Decimal('0.01')


class PromoError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


MESSAGES = {
    'promo_not_found': 'That promo code is not valid.',
    'promo_inactive': 'That promo code is no longer active.',
    'promo_not_started': 'That promo code is not active yet.',
    'promo_expired': 'That promo code has expired.',
    'promo_exhausted': 'That promo code has been fully used.',
    'promo_used': 'You have already used this promo code.',
    'promo_wrong_plan': 'That promo code does not apply to this plan.',
    'promo_wrong_currency': 'That promo code does not apply to this currency.',
    'promo_first_purchase': 'That code is for a first purchase only.',
    'promo_own_referral': 'You cannot use your own referral code.',
    'referrals_off': 'Referral codes are not accepted at the moment.',
}


def message(code: str) -> str:
    from django.utils.translation import gettext as _
    return _(MESSAGES.get(code, code))


def normalize(code) -> str:
    return ''.join(ch for ch in str(code or '').upper() if ch.isalnum() or ch == '-')[:24]


def _referral_settings():
    from apps.core import runtime_config
    ex = runtime_config.exams()
    return (bool(ex.get('referral_enabled', True)), int(ex.get('referral_discount_percent', 10)),
            int(ex.get('referral_reward_days', 7)))


def _held(qs, now):
    return qs.filter(Q(status__in=[ExamOrder.STATUS_PAID, ExamOrder.STATUS_AWAITING_VERIFICATION])
                     | Q(status=ExamOrder.STATUS_PENDING, created_at__gte=now - PENDING_HOLD))


def has_paid_before(user) -> bool:
    return ExamOrder.objects.filter(user=user, status__in=[ExamOrder.STATUS_PAID, ExamOrder.STATUS_REFUNDED]).exists()


@dataclass
class Quote:
    promo: Optional[PromoCode]
    list_price: Decimal
    discount: Decimal
    amount: Decimal


def _discount_for(promo: PromoCode, price: Decimal, percent_override: Optional[int] = None) -> Decimal:
    if percent_override is not None:
        pct = Decimal(percent_override)
        raw = price * pct / Decimal(100)
    elif promo.kind == PromoCode.KIND_PERCENT:
        pct = min(Decimal(promo.value), MAX_PERCENT)
        raw = price * pct / Decimal(100)
    else:
        raw = Decimal(promo.value)
    cap = (price * (Decimal(1) - MIN_PAYABLE_FRACTION))
    return max(Decimal('0'), min(raw, cap)).quantize(CENT, rounding=ROUND_HALF_UP)


def quote(user, plan: ExamPlan, code, *, lock: bool = False, now=None) -> Quote:
    """Price `plan` for `user` with `code` ('' = no code). `lock=True` locks the promo row
    (call inside transaction.atomic, as start_checkout does)."""
    price = Decimal(plan.price).quantize(CENT)
    code = normalize(code)
    if not code:
        return Quote(None, price, Decimal('0.00'), price)
    now = now or timezone.now()
    qs = PromoCode.objects.select_for_update() if lock else PromoCode.objects
    promo = qs.filter(code=code).first()
    if promo is None:
        raise PromoError('promo_not_found')
    if not promo.is_active:
        raise PromoError('promo_inactive')
    if promo.starts_at and now < promo.starts_at:
        raise PromoError('promo_not_started')
    if promo.ends_at and now > promo.ends_at:
        raise PromoError('promo_expired')
    percent_override = None
    if promo.referral_owner_id:
        enabled, pct, _days = _referral_settings()
        if not enabled or pct <= 0:
            raise PromoError('referrals_off')
        if promo.referral_owner_id == user.pk:
            raise PromoError('promo_own_referral')
        if has_paid_before(user):
            raise PromoError('promo_first_purchase')
        percent_override = pct
    else:
        if promo.plans.exists() and not promo.plans.filter(pk=plan.pk).exists():
            raise PromoError('promo_wrong_plan')
        if promo.kind == PromoCode.KIND_FIXED and promo.currency and promo.currency.upper() != plan.currency.upper():
            raise PromoError('promo_wrong_currency')
        if promo.first_purchase_only and has_paid_before(user):
            raise PromoError('promo_first_purchase')
        if promo.max_redemptions is not None and \
                _held(promo.orders.all(), now).count() >= promo.max_redemptions:
            raise PromoError('promo_exhausted')
    if promo.max_per_user and _held(promo.orders.filter(user=user), now).count() >= promo.max_per_user:
        raise PromoError('promo_used')
    discount = _discount_for(promo, price, percent_override)
    return Quote(promo, price, discount, (price - discount).quantize(CENT))


# ── Referral codes ──────────────────────────────────────────────────────

def _new_code() -> str:
    return 'REF-' + ''.join(secrets.choice(CODE_ALPHABET) for _ in range(6))


def referral_code_for(user) -> PromoCode:
    existing = PromoCode.objects.filter(referral_owner=user).first()
    if existing:
        return existing
    from django.db import IntegrityError, transaction
    for _attempt in range(8):
        try:
            with transaction.atomic():
                return PromoCode.objects.create(code=_new_code(), kind=PromoCode.KIND_PERCENT, value=Decimal('10'),
                                                referral_owner=user, max_per_user=1, first_purchase_only=True,
                                                description='Referral code')
        except IntegrityError:
            existing = PromoCode.objects.filter(referral_owner=user).first()
            if existing:
                return existing
    raise RuntimeError('could not allocate a referral code')


def referral_stats(user) -> dict:
    rewards = ReferralReward.objects.filter(referrer=user)
    return {'friends_joined': rewards.filter(revoked_at__isnull=True).count(),
            'days_earned': sum(r.reward_days for r in rewards.filter(revoked_at__isnull=True))}


def reward_referrer(order: ExamOrder, *, request=None) -> Optional[ReferralReward]:
    """Called inside fulfill_paid_order's transaction once the order is PAID."""
    promo = order.promo_code
    if promo is None or not promo.referral_owner_id or promo.referral_owner_id == order.user_id:
        return None
    if ReferralReward.objects.filter(referee_id=order.user_id).exists():
        return None
    enabled, _pct, days = _referral_settings()
    if not enabled or days <= 0:
        return None
    referrer = promo.referral_owner
    if not referrer.is_active:
        return None
    from apps.exambank.models import ExamAccessGrant
    now = timezone.now()
    grant = ExamAccessGrant.objects.create(user=referrer, source=ExamAccessGrant.SOURCE_REFERRAL,
                                           attempts_allowed=None, exam_types=[], subjects=[],
                                           starts_at=now, expires_at=now + timedelta(days=days))
    reward = ReferralReward.objects.create(referrer=referrer, referee_id=order.user_id, order=order, grant=grant,
                                           reward_days=days)
    from apps.accounts.audit_chain import record_admin_action
    record_admin_action(None, 'BILLING_REFERRAL_REWARD', 'referral_reward', str(reward.pk),
                        after={'referrer': str(referrer.pk), 'order': order.reference, 'days': days,
                               'grant_id': str(grant.pk)}, request=request)

    def _notify():
        try:
            from django.utils.translation import gettext as _
            from apps.notifications.models import Notification
            from apps.notifications.services import dispatch_alert
            dispatch_alert(referrer, notification_type=Notification.TYPE_SYSTEM,
                           title=_('A friend joined with your code'),
                           message=_('You earned %(n)s days of unlimited exam access. Thank you for sharing PassMark.')
                           % {'n': days}, action_url='/billing/refer/', action_text=_('See my referrals'),
                           idempotency_key=f'referral-reward-{reward.pk}', category='exam')
        except Exception:  # never fail a payment over a notification
            import logging
            logging.getLogger(__name__).warning('referral notification failed', exc_info=True)
    from django.db import transaction
    transaction.on_commit(_notify)
    return reward


def revoke_reward(order: ExamOrder, *, actor=None, request=None) -> None:
    reward = ReferralReward.objects.filter(order=order, revoked_at__isnull=True).select_related('grant').first()
    if reward is None:
        return
    now = timezone.now()
    reward.revoked_at = now
    reward.save(update_fields=['revoked_at'])
    if reward.grant_id:
        from apps.exambank.models import ExamAccessGrant
        ExamAccessGrant.objects.filter(pk=reward.grant_id, revoked_at__isnull=True).update(revoked_at=now, updated_at=now)
    from apps.accounts.audit_chain import record_admin_action
    record_admin_action(actor if getattr(actor, 'pk', None) else None, 'BILLING_REFERRAL_REVOKED',
                        'referral_reward', str(reward.pk), reason='referred order refunded',
                        after={'order': order.reference}, request=request)
