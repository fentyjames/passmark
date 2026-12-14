"""TDD test suite for PassMark Online subscriptions, attempt packs, gateways, and webhooks (apps.billing)."""
import base64
import hashlib
import hmac
import json
import time
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

User = get_user_model()


@pytest.fixture
def candidate(db):
    return User.objects.create_user(
        email='candidate@passmark.test',
        password='Password@123',
        first_name='Aminata',
        last_name='Kamara',
        role='student',
    )


@pytest.fixture
def superadmin(db):
    return User.objects.create_user(
        email='admin@passmark.test',
        password='Password@123',
        first_name='Fenty',
        last_name='Admin',
        role='superadmin',
        is_staff=True,
        is_superuser=True,
    )


@pytest.mark.django_db
def test_monime_checkout_and_signed_webhook_mints_grant_and_receipt(candidate, superadmin):
    from apps.billing import gateway_config, services
    from apps.billing.models import BillingReceipt, ExamOrder, ExamPlan, PaymentGatewayConfig
    from apps.exambank.models import ExamAccessGrant

    plan = ExamPlan.objects.create(
        code='sl-monthly-wassce',
        name='Sierra Leone Monthly Unlimited Pass',
        plan_kind=ExamPlan.KIND_SUBSCRIPTION,
        billing_interval=ExamPlan.INTERVAL_MONTHLY,
        valid_days=30,
        attempts_count=None,
        price=Decimal('150.00'),
        currency='SLE',
        country_focus='SL',
        exam_types=['WASSCE', 'BECE'],
    )

    gateway_config.save(
        superadmin,
        'monime',
        {
            'live': {'space_id': 'spc_sl_live_01'},
            'secrets': {
                'live': {
                    'access_token': 'mon_live_secret_token_123456',
                    'webhook_secret': 'monime_whsec_super_secret_key_123456',
                }
            },
            'mode': 'live',
        },
    )
    PaymentGatewayConfig.objects.filter(provider='monime').update(
        enabled=True,
        last_tests={'live': {'ok': True, 'stale': False}},
    )

    fake_monime_resp = (200, {'result': {'id': 'chk_mon_999', 'redirectUrl': 'https://checkout.monime.io/s/chk_mon_999'}})
    with patch('apps.billing.gateways.monime.call', return_value=fake_monime_resp):
        order, checkout = services.start_checkout(
            user=candidate,
            plan=plan,
            gateway_key='monime',
            base_url='https://passmark.online',
        )

    assert order.status == ExamOrder.STATUS_PENDING
    assert order.provider_checkout_id == 'chk_mon_999'
    assert checkout['redirect_url'] == 'https://checkout.monime.io/s/chk_mon_999'

    # Signed Monime webhook arrives; Monime uses refetch via fetch_state
    raw_body = json.dumps({
        'event': {'id': 'evt_mon_001', 'name': 'checkout_session.completed'},
        'data': {'id': 'chk_mon_999'},
    }).encode()
    ts = str(int(time.time()))
    sig = base64.b64encode(
        hmac.new(b'monime_whsec_super_secret_key_123456', f'{ts}_'.encode() + raw_body, hashlib.sha256).digest()
    ).decode()

    fake_fetch = (
        200,
        {
            'result': {
                'id': 'chk_mon_999',
                'status': 'completed',
                'orderNumber': 'ORD-MON-777',
                'lineItems': [{'quantity': 1, 'price': {'currency': 'SLE', 'value': 15000}}],
            }
        },
    )
    client = APIClient()
    with patch('apps.billing.gateways.monime.call', return_value=fake_fetch):
        resp = client.post(
            '/api/v1/billing/webhooks/monime/live/',
            data=raw_body,
            content_type='application/json',
            HTTP_MONIME_SIGNATURE=f't={ts},v1={sig}',
        )
    assert resp.status_code == 200

    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_PAID
    assert order.provider_transaction_id == 'ORD-MON-777'

    grants = ExamAccessGrant.objects.filter(user=candidate, source=ExamAccessGrant.SOURCE_PAYMENT)
    assert grants.count() == 1
    grant = grants.first()
    assert grant.attempts_allowed is None  # unlimited subscription
    assert grant.exam_types == ['WASSCE', 'BECE']
    assert BillingReceipt.objects.filter(order=order).exists()

    # Replaying the exact same event_id must be idempotent and never create a duplicate grant
    with patch('apps.billing.gateways.monime.call', return_value=fake_fetch):
        replay = client.post(
            '/api/v1/billing/webhooks/monime/live/',
            data=raw_body,
            content_type='application/json',
            HTTP_MONIME_SIGNATURE=f't={ts},v1={sig}',
        )
    assert replay.status_code == 200
    assert ExamAccessGrant.objects.filter(user=candidate).count() == 1


@pytest.mark.django_db
def test_forged_webhook_and_underpaid_amount_are_rejected(candidate, superadmin):
    from apps.billing import gateway_config
    from apps.billing.models import ExamOrder, ExamPlan, PaymentGatewayConfig
    from apps.exambank.models import ExamAccessGrant

    plan = ExamPlan.objects.create(
        code='ng-jamb-pack-10',
        name='Nigeria JAMB 10-Exam Pack',
        plan_kind=ExamPlan.KIND_PACK,
        billing_interval=ExamPlan.INTERVAL_ONE_TIME,
        valid_days=90,
        attempts_count=10,
        price=Decimal('5000.00'),
        currency='NGN',
        country_focus='NG',
        exam_types=['JAMB'],
    )

    gateway_config.save(
        superadmin,
        'paystack',
        {
            'live': {},
            'secrets': {'live': {'secret_key': 'sk_live_paystack_secret_key_12345'}},
            'mode': 'live',
        },
    )
    PaymentGatewayConfig.objects.filter(provider='paystack').update(
        enabled=True,
        last_tests={'live': {'ok': True, 'stale': False}},
    )

    order = ExamOrder.objects.create(
        user=candidate,
        plan=plan,
        amount=Decimal('5000.00'),
        currency='NGN',
        gateway='paystack',
        gateway_mode='live',
    )

    client = APIClient()
    # 1. Forged signature -> 400 bad_signature
    payload = json.dumps({
        'event': 'charge.success',
        'data': {
            'id': 881122,
            'reference': order.reference,
            'status': 'success',
            'amount': 500000,
            'currency': 'NGN',
        },
    }).encode()
    forged = client.post(
        '/api/v1/billing/webhooks/paystack/live/',
        data=payload,
        content_type='application/json',
        HTTP_X_PAYSTACK_SIGNATURE='deadbeef',
    )
    assert forged.status_code == 400
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_PENDING
    assert not ExamAccessGrant.objects.filter(user=candidate).exists()

    # 2. Valid signature, but underpaid amount (1000 NGN instead of 5000 NGN) -> must NOT grant access
    underpaid_payload = json.dumps({
        'event': 'charge.success',
        'data': {
            'id': 881123,
            'reference': order.reference,
            'status': 'success',
            'amount': 100000,  # 1,000.00 NGN in kobo
            'currency': 'NGN',
        },
    }).encode()
    valid_sig = hmac.new(b'sk_live_paystack_secret_key_12345', underpaid_payload, hashlib.sha512).hexdigest()
    underpaid_resp = client.post(
        '/api/v1/billing/webhooks/paystack/live/',
        data=underpaid_payload,
        content_type='application/json',
        HTTP_X_PAYSTACK_SIGNATURE=valid_sig,
    )
    assert underpaid_resp.status_code == 200
    order.refresh_from_db()
    assert order.status != ExamOrder.STATUS_PAID
    assert not ExamAccessGrant.objects.filter(user=candidate).exists()

    # 3. Valid signature + exact 5000.00 NGN -> paid + 10-attempt pack grant minted
    good_sig = hmac.new(b'sk_live_paystack_secret_key_12345', payload, hashlib.sha512).hexdigest()
    ok_resp = client.post(
        '/api/v1/billing/webhooks/paystack/live/',
        data=payload,
        content_type='application/json',
        HTTP_X_PAYSTACK_SIGNATURE=good_sig,
    )
    assert ok_resp.status_code == 200
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_PAID
    grant = ExamAccessGrant.objects.get(user=candidate)
    assert grant.attempts_allowed == 10
    assert grant.exam_types == ['JAMB']


@pytest.mark.django_db
def test_subscription_renewal_stacks_and_refund_revokes_grant(candidate, superadmin):
    from apps.billing import services
    from apps.billing.models import ExamOrder, ExamPlan

    plan = ExamPlan.objects.create(
        code='gh-monthly',
        name='Ghana Monthly BECE/WASSCE Pass',
        plan_kind=ExamPlan.KIND_SUBSCRIPTION,
        billing_interval=ExamPlan.INTERVAL_MONTHLY,
        valid_days=30,
        attempts_count=None,
        price=Decimal('60.00'),
        currency='GHS',
        country_focus='GH',
    )

    now = timezone.now()
    order1 = ExamOrder.objects.create(user=candidate, plan=plan, amount=plan.price, currency='GHS', gateway='flutterwave')
    grant1 = services.fulfill_paid_order(order1, transaction_id='FLW-001', actor=superadmin)
    assert grant1.expires_at >= now + timedelta(days=29)

    # Renewing before expiry stacks +30 days onto grant1.expires_at
    order2 = ExamOrder.objects.create(user=candidate, plan=plan, amount=plan.price, currency='GHS', gateway='flutterwave')
    grant2 = services.fulfill_paid_order(order2, transaction_id='FLW-002', actor=superadmin)
    assert grant2.starts_at >= grant1.expires_at - timedelta(seconds=5)
    assert grant2.expires_at >= now + timedelta(days=59)

    # Refunding order2 revokes grant2 and caps attempts
    services.refund_order(order2, actor=superadmin, reason='Customer requested refund')
    order2.refresh_from_db()
    grant2.refresh_from_db()
    assert order2.status == ExamOrder.STATUS_REFUNDED
    assert grant2.revoked_at is not None


@pytest.mark.django_db
def test_manual_orange_money_submission_and_admin_verification(candidate, superadmin):
    from django.core.exceptions import PermissionDenied
    from apps.billing import gateway_config, services
    from apps.billing.models import ExamOrder, ExamPlan, PaymentGatewayConfig

    plan = ExamPlan.objects.create(
        code='sl-pack-5',
        name='Sierra Leone 5-Exam Pack',
        plan_kind=ExamPlan.KIND_PACK,
        billing_interval=ExamPlan.INTERVAL_ONE_TIME,
        valid_days=60,
        attempts_count=5,
        price=Decimal('50.00'),
        currency='SLE',
        country_focus='SL',
    )

    gateway_config.save(
        superadmin,
        'orange_money',
        {
            'common': {
                'account_name': 'PassMark Online SL',
                'merchant_code': '774411',
                'ussd_code': '*144#',
            }
        },
    )
    PaymentGatewayConfig.objects.filter(provider='orange_money').update(
        enabled=True,
        last_tests={'live': {'ok': True, 'stale': False}},
    )

    order, checkout = services.start_checkout(
        user=candidate,
        plan=plan,
        gateway_key='orange_money',
        base_url='https://passmark.online',
    )
    assert checkout['kind'] == 'manual'
    assert checkout['details']['merchant_code'] == '774411'

    services.submit_manual_proof(order, user=candidate, payer_reference='OM-TXN-998877', payer_phone='+23276123456')
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_AWAITING_VERIFICATION

    # Candidate cannot self-verify
    with pytest.raises(PermissionDenied):
        services.verify_manual_order(order, actor=candidate)

    grant = services.verify_manual_order(order, actor=superadmin)
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_PAID
    assert grant.attempts_allowed == 5
