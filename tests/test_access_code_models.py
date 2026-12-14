import pytest
from decimal import Decimal
from django.utils import timezone
from apps.billing.models import ExamPlan
from apps.exambank.models import ExamAccessCode


@pytest.mark.django_db
def test_exam_access_code_extended_fields():
    plan = ExamPlan.objects.create(
        code='sl-termly-sub',
        name='Sierra Leone Termly Pass',
        plan_kind=ExamPlan.KIND_SUBSCRIPTION,
        billing_interval=ExamPlan.INTERVAL_TERMLY,
        valid_days=90,
        price=Decimal('300.00'),
        currency='SLE',
        country_focus='SL',
    )
    code = ExamAccessCode.objects.create(
        code_hash='test_hash_1234567890123456789012345678901234567890123456789012345678901234',
        code_hint='678',
        code_category='subscription',
        code_type='unlimited_shared',
        plan=plan,
        max_redemptions=None,
        starts_at=timezone.now(),
    )
    assert code.code_category == 'subscription'
    assert code.code_type == 'unlimited_shared'
    assert code.plan == plan
    assert code.max_redemptions is None
    assert not hasattr(code, 'code_plain')
