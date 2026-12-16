"""Promo codes and referrals (apps/billing/promos.py)."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing import gateway_config, promos, services
from apps.billing.models import ExamOrder, ExamPlan, PaymentGatewayConfig, PromoCode, ReferralReward
from apps.exambank.models import ExamAccessGrant

User = get_user_model()
pytestmark = pytest.mark.django_db


def _user(email, role='student', **kw):
    return User.objects.create_user(email=email, password='Password@123', first_name='A', last_name='B', role=role, **kw)


@pytest.fixture
def superadmin():
    return _user('root@passmark.test', 'superadmin', is_staff=True, is_superuser=True)


@pytest.fixture
def plan():
    return ExamPlan.objects.create(code='sl-pack-5', name='5-Exam Pack', plan_kind=ExamPlan.KIND_PACK,
                                   billing_interval=ExamPlan.INTERVAL_ONE_TIME, valid_days=60, attempts_count=5,
                                   price=Decimal('50.00'), currency='SLE', country_focus='SL')


@pytest.fixture
def orange(superadmin):
    gateway_config.save(superadmin, 'orange_money', {'common': {'account_name': 'PassMark', 'merchant_code': '774411',
                                                                'ussd_code': '*144#'}})
    PaymentGatewayConfig.objects.filter(provider='orange_money').update(
        enabled=True, last_tests={'live': {'ok': True, 'stale': False}})


def _checkout(user, plan, code=''):
    return services.start_checkout(user=user, plan=plan, gateway_key='orange_money',
                                   base_url='https://passmark.online', promo_code=code)


def _pay(order, superadmin):
    services.submit_manual_proof(order, user=order.user, payer_reference='OM-1', payer_phone='+23276123456')
    return services.verify_manual_order(order, actor=superadmin)


def test_percent_and_fixed_quotes_with_caps(plan):
    u = _user('s@p.test')
    PromoCode.objects.create(code='TEN', kind='percent', value=Decimal('10'))
    PromoCode.objects.create(code='HUGE', kind='percent', value=Decimal('100'))
    PromoCode.objects.create(code='FIVE', kind='fixed', value=Decimal('5'), currency='SLE')
    PromoCode.objects.create(code='ALL', kind='fixed', value=Decimal('500'), currency='SLE')
    assert promos.quote(u, plan, 'ten').amount == Decimal('45.00')
    assert promos.quote(u, plan, 'HUGE').amount == Decimal('5.00')       # capped at 90%
    assert promos.quote(u, plan, 'FIVE').amount == Decimal('45.00')
    assert promos.quote(u, plan, 'ALL').amount == Decimal('5.00')        # always leaves 10%
    assert promos.quote(u, plan, '').amount == Decimal('50.00')


@pytest.mark.parametrize('setup,code', [
    (dict(code='OFF', is_active=False), 'promo_inactive'),
    (dict(code='LATE', ends_at=timezone.now() - timedelta(days=1)), 'promo_expired'),
    (dict(code='SOON', starts_at=timezone.now() + timedelta(days=1)), 'promo_not_started'),
    (dict(code='USD5', kind='fixed', currency='USD'), 'promo_wrong_currency'),
])
def test_quote_rejections(plan, setup, code):
    u = _user('s@p.test')
    PromoCode.objects.create(**dict(dict(kind='percent', value=Decimal('10')), **setup))
    with pytest.raises(promos.PromoError) as e:
        promos.quote(u, plan, setup['code'])
    assert e.value.code == code
    with pytest.raises(promos.PromoError) as e:
        promos.quote(u, plan, 'NOSUCH')
    assert e.value.code == 'promo_not_found'


def test_plan_scope(plan):
    other = ExamPlan.objects.create(code='o', name='O', price=Decimal('10'), currency='SLE')
    p = PromoCode.objects.create(code='ONLYO', kind='percent', value=Decimal('10'))
    p.plans.set([other])
    with pytest.raises(promos.PromoError) as e:
        promos.quote(_user('s@p.test'), plan, 'ONLYO')
    assert e.value.code == 'promo_wrong_plan'


def test_checkout_charges_discounted_amount_and_enforces_limits(plan, orange, superadmin):
    a, b = _user('a@p.test'), _user('b@p.test')
    PromoCode.objects.create(code='ONE', kind='percent', value=Decimal('20'), max_redemptions=1)
    order, info = _checkout(a, plan, 'ONE')
    assert (order.amount, order.list_price, order.discount_amount) == (Decimal('40.00'), Decimal('50.00'), Decimal('10.00'))
    assert info['amount'] == '40.00'
    with pytest.raises(ValidationError) as e:
        _checkout(b, plan, 'ONE')                 # held by a's pending order
    assert e.value.code == 'promo_exhausted'
    ExamOrder.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(hours=3))
    order2, _ = _checkout(b, plan, 'ONE')         # an abandoned checkout stops holding the use
    assert order2.amount == Decimal('40.00')
    with pytest.raises(ValidationError) as e:
        _checkout(b, plan, 'ONE')                 # per-user limit
    assert e.value.code in ('promo_used', 'promo_exhausted')
    grant = _pay(order2, superadmin)
    assert grant.attempts_allowed == 5
    pdf = services.generate_receipt_pdf(ExamOrder.objects.get(pk=order2.pk))
    assert pdf.startswith(b'%PDF')


def test_referral_flow_reward_once_and_revoked_on_refund(plan, orange, superadmin):
    referrer, friend = _user('ref@p.test'), _user('friend@p.test')
    code = promos.referral_code_for(referrer)
    assert code.code.startswith('REF-') and promos.referral_code_for(referrer) == code
    with pytest.raises(promos.PromoError) as e:
        promos.quote(referrer, plan, code.code)
    assert e.value.code == 'promo_own_referral'
    order, _ = _checkout(friend, plan, code.code)
    assert order.amount == Decimal('45.00')       # default 10% referral discount
    _pay(order, superadmin)
    reward = ReferralReward.objects.get()
    assert reward.referrer == referrer and reward.reward_days == 7
    g = reward.grant
    assert g.user == referrer and g.source == ExamAccessGrant.SOURCE_REFERRAL and g.attempts_allowed is None
    assert promos.referral_stats(referrer) == {'friends_joined': 1, 'days_earned': 7}
    # The friend has now paid: the code is first-purchase only.
    with pytest.raises(promos.PromoError) as e:
        promos.quote(friend, plan, code.code)
    assert e.value.code == 'promo_first_purchase'
    services.refund_order(ExamOrder.objects.get(pk=order.pk), actor=superadmin, reason='test')
    reward.refresh_from_db()
    g.refresh_from_db()
    assert reward.revoked_at is not None and g.revoked_at is not None


def test_referrals_can_be_switched_off(plan, monkeypatch):
    referrer, friend = _user('ref@p.test'), _user('friend@p.test')
    code = promos.referral_code_for(referrer)
    monkeypatch.setattr(promos, '_referral_settings', lambda: (False, 10, 7))
    with pytest.raises(promos.PromoError) as e:
        promos.quote(friend, plan, code.code)
    assert e.value.code == 'referrals_off'


def test_quote_api_and_checkout_error_type(plan, orange):
    u = _user('s@p.test')
    PromoCode.objects.create(code='TEN', kind='percent', value=Decimal('10'))
    c = APIClient()
    c.force_authenticate(u)
    r = c.post('/api/v1/billing/promo/quote/', {'plan_id': str(plan.pk), 'promo_code': 'TEN'}, format='json')
    assert r.status_code == 200 and r.json()['amount'] == '45.00' and r.json()['discount'] == '5.00'
    r = c.post('/api/v1/billing/promo/quote/', {'plan_id': str(plan.pk), 'promo_code': 'BAD'}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'promo_not_found'
    r = c.post('/api/v1/billing/checkout/', {'plan_id': str(plan.pk), 'gateway': 'orange_money', 'promo_code': 'BAD'},
               format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'promo_not_found'


def test_admin_promo_api_is_staff_only_validates_and_audits(plan, superadmin):
    from apps.accounts.models import AuditLog
    student = _user('s@p.test')
    s = APIClient()
    s.force_authenticate(student)
    assert s.get('/api/v1/billing/admin/promos/').status_code == 403
    c = APIClient()
    c.force_authenticate(superadmin)
    bad = c.post('/api/v1/billing/admin/promos/', {'code': 'x', 'kind': 'percent', 'value': '95'}, format='json')
    assert bad.status_code == 400 and {'code', 'value'} <= set(bad.json()['errors'])
    ok = c.post('/api/v1/billing/admin/promos/', {'code': 'launch-25', 'kind': 'percent', 'value': '25',
                                                  'max_redemptions': 100, 'plans': [str(plan.pk)]}, format='json')
    assert ok.status_code == 201 and ok.json()['code'] == 'LAUNCH-25' and ok.json()['plans'] == [str(plan.pk)]
    assert AuditLog.objects.filter(action='BILLING_PROMO_CREATE').exists()
    pid = ok.json()['id']
    t = c.post(f'/api/v1/billing/admin/promos/{pid}/toggle/', {'is_active': False}, format='json')
    assert t.status_code == 200 and t.json()['is_active'] is False
    listed = c.get('/api/v1/billing/admin/promos/').json()
    assert [p['code'] for p in listed['results']] == ['LAUNCH-25']


def test_refer_page():
    u = _user('s@p.test')
    c = Client()
    c.force_login(u)
    body = c.get('/billing/refer/').content.decode()
    code = PromoCode.objects.get(referral_owner=u).code
    assert code in body and f'/pricing/?promo={code}' in body
