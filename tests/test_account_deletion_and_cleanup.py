"""Account deletion with order history, expired token cleanup, hot-query indexes."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

User = get_user_model()
PASSWORD = 'Password@123'


def make_user(email, **kw):
    return User.objects.create_user(email=email, password=PASSWORD, first_name='Aminata',
                                    last_name='Kamara', role=kw.pop('role', 'student'), **kw)


def make_order(user, status, **kw):
    from apps.billing.models import ExamOrder, ExamPlan
    plan, _ = ExamPlan.objects.get_or_create(code='del-plan', defaults={
        'name': 'Plan', 'plan_kind': ExamPlan.KIND_SUBSCRIPTION, 'valid_days': 30,
        'price': Decimal('50.00'), 'currency': 'SLE'})
    return ExamOrder.objects.create(user=user, plan=plan, amount=Decimal('50.00'), currency='SLE',
                                    gateway='orange_money', status=status, **kw)


@pytest.mark.django_db
@pytest.mark.parametrize('status', ['pending', 'failed', 'cancelled', 'refunded', 'awaiting_verification'])
def test_user_with_only_unpaid_orders_can_delete_account(status):
    user = make_user('buyer@passmark.test')
    order = make_order(user, status)
    client = APIClient()
    client.force_authenticate(user)
    res = client.post('/api/v1/users/delete-account/', {'password': PASSWORD}, format='json')
    assert res.status_code == 200, res.content
    assert res.json()['status'] == 'anonymised'
    user.refresh_from_db()
    assert user.email.endswith('@deleted.invalid') and not user.is_active
    order.refresh_from_db()  # the financial record stays
    assert order.user_id == user.pk


@pytest.mark.django_db
def test_child_who_received_a_gifted_order_can_delete_account():
    parent, child = make_user('p@passmark.test', role='parent'), make_user('c@passmark.test')
    make_order(parent, 'refunded', beneficiary=child)
    client = APIClient()
    client.force_authenticate(child)
    res = client.post('/api/v1/users/delete-account/', {'password': PASSWORD}, format='json')
    assert res.status_code == 200, res.content
    child.refresh_from_db()
    assert not child.is_active


@pytest.mark.django_db
def test_deletion_erases_the_certificate_name():
    user = make_user('cert@passmark.test')
    user.certificate_name = 'Aminata B. Kamara'
    user.save()
    make_order(user, 'paid')
    client = APIClient()
    client.force_authenticate(user)
    assert client.post('/api/v1/users/delete-account/', {'password': PASSWORD}, format='json').status_code == 200
    user.refresh_from_db()
    assert user.certificate_name == ''


@pytest.mark.django_db
def test_expired_tokens_are_flushed_and_live_ones_kept():
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

    from apps.accounts.tasks import flush_expired_tokens_task
    user, now = make_user('tok@passmark.test'), timezone.now()
    old = OutstandingToken.objects.create(user=user, jti='old', token='x', created_at=now,
                                          expires_at=now - timedelta(days=1))
    BlacklistedToken.objects.create(token=old)
    live = OutstandingToken.objects.create(user=user, jti='live', token='y', created_at=now,
                                           expires_at=now + timedelta(days=1))
    BlacklistedToken.objects.create(token=live)
    flush_expired_tokens_task()
    assert list(OutstandingToken.objects.values_list('jti', flat=True)) == ['live']
    assert BlacklistedToken.objects.count() == 1


def test_token_flush_is_scheduled():
    from config.celery import PLATFORM_PERIODIC_TASKS
    assert PLATFORM_PERIODIC_TASKS['flush-expired-tokens'][0] == 'apps.accounts.tasks.flush_expired_tokens_task'


@pytest.mark.django_db
def test_hot_query_indexes_exist():
    expected = {
        'exam_practice_attempts': {('submitted_at',)},
        'quiz_attempts': {('submitted_at',)},
        'billing_exam_orders': {('status', 'paid_at'), ('status', 'created_at')},
        'exam_access_codes': {('vendor_id', 'sale_status'), ('sold_by_id', 'sold_at'),
                              ('organization_id', 'created_at')},
    }
    with connection.cursor() as cur:
        for table, wanted in expected.items():
            have = {tuple(c['columns']) for c in connection.introspection.get_constraints(cur, table).values()
                    if c['index']}
            assert wanted <= have, f'{table}: missing {wanted - have}'
