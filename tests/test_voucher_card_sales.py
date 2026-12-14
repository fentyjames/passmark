"""Tests for Complimentary-Card Voucher Generator, QR Print, Sales Role & SLE 2.00+ Sales Ledger."""
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import ExamPlan
from apps.billing.services import seed_default_plans
from apps.exambank.models import ExamAccessCode


@pytest.mark.django_db
def test_sales_role_exists_below_teacher_and_admin_hierarchy():
    assert User.ROLE_SALES == 'sales'
    assert ('sales', 'Sales') in [(k, str(v)) for k, v in User.ROLE_CHOICES]
    sales_user = User.objects.create_user(
        email='agent1@passmark.test',
        password='Password@123',
        first_name='Sorie',
        last_name='Sales',
        role=User.ROLE_SALES,
    )
    assert sales_user.role == 'sales'
    assert sales_user.role_hierarchy_level == 2
    assert not sales_user.has_role_or_above('teacher')
    assert not sales_user.has_role_or_above('admin')


@pytest.mark.django_db
def test_exam_access_code_sales_ledger_fields_and_defaults():
    seller = User.objects.create_user(
        email='seller@passmark.test',
        password='Password@123',
        first_name='Mariama',
        last_name='Kamara',
        role='sales',
    )
    now = timezone.now()
    row = ExamAccessCode.objects.create(
        code_hash='a' * 64,
        code_hint='XYZ',
        sale_status=ExamAccessCode.SALE_SOLD,
        sale_price=Decimal('2.00'),
        sale_currency='SLE',
        payment_method=ExamAccessCode.PAYMENT_CASH,
        buyer_name='Ibrahim Koroma',
        buyer_phone='+23276123456',
        sale_reference='POS-001',
        sold_by=seller,
        sold_at=now,
    )
    row.refresh_from_db()
    assert row.sale_status == 'sold'
    assert row.sale_price == Decimal('2.00')
    assert row.sale_currency == 'SLE'
    assert row.payment_method == 'cash'
    assert row.buyer_name == 'Ibrahim Koroma'
    assert row.buyer_phone == '+23276123456'
    assert row.sale_reference == 'POS-001'
    assert row.sold_by == seller
    assert row.sold_at == now


@pytest.mark.django_db
def test_seed_default_plans_includes_2_leone_starter_plan():
    seed_default_plans()
    plan = ExamPlan.objects.filter(code='sl-single-exam-2sle').first()
    assert plan is not None
    assert plan.currency == 'SLE'
    assert plan.price == Decimal('2.00')
    assert plan.plan_kind == ExamPlan.KIND_PACK
    assert plan.attempts_count == 1
    assert plan.is_active is True
