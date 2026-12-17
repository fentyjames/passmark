"""Promo-code quote, admin promo management, and the referral page (apps/billing/promos.py).

POST /api/v1/billing/promo/quote/              {plan_id, promo_code} -> {list_price, discount, amount, currency}
GET  /api/v1/billing/admin/promos/             staff list (never referral codes)
POST /api/v1/billing/admin/promos/             create
POST /api/v1/billing/admin/promos/<id>/toggle/ activate / deactivate
GET  /billing/refer/                           my referral code, share link and rewards
"""
import re
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response

from apps.accounts.audit_chain import record_admin_action
from . import promos, services
from .models import ExamOrder, ExamPlan, PromoCode
from utils.ids import parse_uuid
from utils.throttling import CheckoutThrottle

CODE_RE = re.compile(r'^[A-Z0-9][A-Z0-9-]{3,23}$')


class IsBillingAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return services.can_verify_orders(request.user)


def _bad(detail, error_type='validation_error', http=400, errors=None):
    return Response({'detail': detail, 'error_type': error_type, 'status_code': http, 'errors': errors or {}},
                    status=http)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([CheckoutThrottle])
def promo_quote(request):
    plan_id = parse_uuid(request.data.get('plan_id'))
    if plan_id is None:
        raise Http404
    plan = get_object_or_404(ExamPlan, pk=plan_id, is_active=True)
    try:
        q = promos.quote(request.user, plan, request.data.get('promo_code') or '')
    except promos.PromoError as exc:
        return _bad(promos.message(exc.code), exc.code)
    return Response({'code': q.promo.code if q.promo else '', 'currency': plan.currency,
                     'list_price': str(q.list_price), 'discount': str(q.discount), 'amount': str(q.amount)})


def _promo_row(p: PromoCode, now):
    held = promos._held(p.orders.all(), now)
    return {
        'id': str(p.pk), 'code': p.code, 'description': p.description, 'kind': p.kind, 'value': str(p.value),
        'currency': p.currency, 'plans': [str(i) for i in p.plans.values_list('id', flat=True)],
        'starts_at': p.starts_at, 'ends_at': p.ends_at, 'max_redemptions': p.max_redemptions,
        'max_per_user': p.max_per_user, 'first_purchase_only': p.first_purchase_only, 'is_active': p.is_active,
        'used': held.count(), 'paid': p.orders.filter(status=ExamOrder.STATUS_PAID).count(),
        'created_at': p.created_at,
    }


@api_view(['GET', 'POST'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_promos(request):
    now = timezone.now()
    if request.method == 'GET':
        rows = PromoCode.objects.filter(referral_owner__isnull=True).prefetch_related('plans').order_by('-created_at')[:300]
        referral = PromoCode.objects.filter(referral_owner__isnull=False).aggregate(
            codes=Count('id'), paid=Count('orders', filter=Q(orders__status=ExamOrder.STATUS_PAID)))
        return Response({'results': [_promo_row(p, now) for p in rows], 'referrals': referral})

    d = request.data
    errors = {}
    code = promos.normalize(d.get('code'))
    if not CODE_RE.match(code):
        errors['code'] = _('4–24 letters, digits or dashes.')
    elif PromoCode.objects.filter(code=code).exists():
        errors['code'] = _('That code already exists.')
    kind = d.get('kind') if d.get('kind') in (PromoCode.KIND_PERCENT, PromoCode.KIND_FIXED) else None
    if kind is None:
        errors['kind'] = _('Choose percent or fixed.')
    try:
        value = Decimal(str(d.get('value'))).quantize(Decimal('0.01'))
        if value <= 0:
            raise InvalidOperation
        if kind == PromoCode.KIND_PERCENT and value > promos.MAX_PERCENT:
            errors['value'] = _('A percent code can take at most %(n)s%% off.') % {'n': int(promos.MAX_PERCENT)}
    except (InvalidOperation, TypeError, ValueError):
        errors['value'] = _('Enter a positive amount.')
        value = None
    currency = str(d.get('currency') or '').upper()[:3]
    if kind == PromoCode.KIND_FIXED and not re.match(r'^[A-Z]{3}$', currency):
        errors['currency'] = _('A fixed-amount code needs the plan currency, e.g. SLE.')
    starts_at = parse_datetime(str(d.get('starts_at'))) if d.get('starts_at') else None
    ends_at = parse_datetime(str(d.get('ends_at'))) if d.get('ends_at') else None
    if starts_at and timezone.is_naive(starts_at):
        starts_at = timezone.make_aware(starts_at)
    if ends_at and timezone.is_naive(ends_at):
        ends_at = timezone.make_aware(ends_at)
    if starts_at and ends_at and ends_at <= starts_at:
        errors['ends_at'] = _('The end must be after the start.')
    def _int(name, lo, hi, default):
        raw = d.get(name)
        if raw in (None, ''):
            return default
        try:
            v = int(raw)
        except (TypeError, ValueError):
            errors[name] = _('Enter a whole number.')
            return default
        if not lo <= v <= hi:
            errors[name] = _('Out of range.')
        return v
    max_redemptions = _int('max_redemptions', 1, 1_000_000, None)
    max_per_user = _int('max_per_user', 1, 100, 1)
    plan_ids = [str(x) for x in (d.get('plans') or [])][:50]
    plans = list(ExamPlan.objects.filter(pk__in=plan_ids)) if plan_ids else []
    if plan_ids and len(plans) != len(set(plan_ids)):
        errors['plans'] = _('Unknown plan.')
    if errors:
        return _bad(_('Check the highlighted fields.'), errors=errors)
    promo = PromoCode.objects.create(
        code=code, description=str(d.get('description') or '')[:200], kind=kind, value=value,
        currency=currency if kind == PromoCode.KIND_FIXED else '', starts_at=starts_at, ends_at=ends_at,
        max_redemptions=max_redemptions, max_per_user=max_per_user,
        first_purchase_only=str(d.get('first_purchase_only')).lower() in ('1', 'true', 'on'),
        created_by=request.user)
    if plans:
        promo.plans.set(plans)
    record_admin_action(request.user, 'BILLING_PROMO_CREATE', 'promo_code', str(promo.pk),
                        after={'code': code, 'kind': kind, 'value': str(value), 'currency': promo.currency,
                               'max_redemptions': max_redemptions, 'plans': plan_ids}, request=request)
    return Response(_promo_row(promo, timezone.now()), status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_promo_toggle(request, promo_id):
    promo = get_object_or_404(PromoCode, pk=promo_id, referral_owner__isnull=True)
    before = promo.is_active
    promo.is_active = not before if request.data.get('is_active') is None else \
        str(request.data.get('is_active')).lower() in ('1', 'true', 'on')
    promo.save(update_fields=['is_active', 'updated_at'])
    record_admin_action(request.user, 'BILLING_PROMO_TOGGLE', 'promo_code', str(promo.pk),
                        before={'is_active': before}, after={'is_active': promo.is_active}, request=request)
    return Response(_promo_row(promo, timezone.now()))


@login_required
def refer_page(request):
    enabled, pct, days = promos._referral_settings()
    code = promos.referral_code_for(request.user) if enabled else None
    from django.conf import settings
    base = (getattr(settings, 'PASSMARK_PUBLIC_BASE_URL', '') or request.build_absolute_uri('/')).rstrip('/')
    link = f'{base}/pricing/?promo={code.code}' if code else ''
    return render(request, 'billing/refer.html', {
        'enabled': enabled, 'code': code, 'link': link, 'discount_percent': pct, 'reward_days': days,
        'stats': promos.referral_stats(request.user),
    })
