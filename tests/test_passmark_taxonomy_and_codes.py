"""TDD tests for PassMark Online West Africa exam taxonomy, self-contained simulator, and plan-linked subscription codes."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model

User = get_user_model()


@pytest.mark.django_db
def test_west_africa_taxonomy_jamb_neco_and_country_filtering():
    from apps.exambank.models import EXAM_TYPES, ExamPaper, ExamQuestion
    from apps.exambank.services.simulator import get_simulator_questions

    assert 'JAMB' in EXAM_TYPES
    assert 'NECO' in EXAM_TYPES
    assert 'WASSCE' in EXAM_TYPES
    assert 'BECE' in EXAM_TYPES
    assert 'NPSE' in EXAM_TYPES

    paper = ExamPaper.objects.create(
        title='JAMB UTME 2025 Mathematics',
        exam_type='JAMB',
        country='NG',
        subject='Mathematics',
        year=2025,
        rights_confirmed=True,
        rights_note='Licensed PassMark Online Nigeria question set',
        status=ExamPaper.STATUS_EXTRACTED,
    )
    q_ng = ExamQuestion.objects.create(
        paper=paper,
        exam_type='JAMB',
        country='NG',
        subject='Mathematics',
        topic='Algebra',
        year=2025,
        stem='Solve for x if 3x - 7 = 14.',
        options=[
            {'text': '5', 'is_correct': False},
            {'text': '7', 'is_correct': True},
            {'text': '9', 'is_correct': False},
            {'text': '21', 'is_correct': False},
        ],
        answer_status=ExamQuestion.ANSWER_VERIFIED,
        status=ExamQuestion.STATUS_PUBLISHED,
        content_hash='jamb_ng_math_001',
    )
    q_gh = ExamQuestion.objects.create(
        exam_type='WASSCE',
        country='GH',
        subject='Mathematics',
        topic='Algebra',
        year=2024,
        stem='Factorise x^2 - 9.',
        options=[
            {'text': '(x-3)(x+3)', 'is_correct': True},
            {'text': '(x-9)(x+1)', 'is_correct': False},
        ],
        answer_status=ExamQuestion.ANSWER_VERIFIED,
        status=ExamQuestion.STATUS_PUBLISHED,
        content_hash='wassce_gh_math_001',
    )

    candidate = User.objects.create_user(email='ng.student@passmark.test', password='Password@123', role='student')
    items = get_simulator_questions(
        exam_tier='JAMB',
        subject='Mathematics',
        count=5,
        user=candidate,
        source='past',
        country='NG',
    )
    assert any(it['id'] == f'xb-{q_ng.id}' for it in items)
    assert not any(it['id'] == f'xb-{q_gh.id}' for it in items)


@pytest.mark.django_db
def test_plan_linked_subscription_and_pack_access_codes():
    from apps.billing.models import ExamPlan
    from apps.exambank.services import access_codes, entitlements

    admin = User.objects.create_user(
        email='code.admin@passmark.test',
        password='Password@123',
        role='superadmin',
        is_staff=True,
        is_superuser=True,
    )
    student = User.objects.create_user(
        email='code.student@passmark.test',
        password='Password@123',
        role='student',
    )

    sub_plan = ExamPlan.objects.create(
        code='ng-jamb-monthly',
        name='Nigeria JAMB Monthly Unlimited',
        plan_kind=ExamPlan.KIND_SUBSCRIPTION,
        billing_interval=ExamPlan.INTERVAL_MONTHLY,
        valid_days=30,
        attempts_count=None,
        price=Decimal('4500.00'),
        currency='NGN',
        country_focus='NG',
        exam_types=['JAMB', 'NECO'],
    )

    code_row, plain = access_codes.create(
        admin,
        label='Scratch Batch NG-01',
        plan=sub_plan,
        max_redemptions=1,
    )
    assert code_row.plan_id == sub_plan.id
    assert code_row.attempts_per_redemption is None
    assert code_row.valid_days == 30

    grant = access_codes.redeem(user=student, visitor=None, raw_code=plain)
    assert grant.attempts_allowed is None  # unlimited time subscription
    assert grant.exam_types == ['JAMB', 'NECO']

    decision = entitlements.decide(student, {'exam_type': 'JAMB', 'subject': 'Mathematics'})
    assert decision.allowed is True
    assert decision.source == 'code'
