"""Regression tests for the PassMark final whole-branch review findings."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import Organization
from apps.billing import services
from apps.billing.models import ExamOrder
from apps.quizzes.models import Question, Quiz
from tests.exambank_helpers import exam_pack_plan, pending_order

User = get_user_model()
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _private_root(tmp_path, settings):
    settings.BILLING_PRIVATE_ROOT = str(tmp_path / 'billing')


def _user(email, role, **kw):
    return User.objects.create_user(email=email, password='Password@123', role=role, **kw)


def _api(user=None):
    c = APIClient()
    if user:
        c.force_authenticate(user)
    return c


# --- Critical 1: evidence uploads must never be served as active content -------------
def test_evidence_with_html_extension_is_stored_and_served_as_its_real_type():
    student = _user('s@pm.test', 'student')
    admin = _user('root@pm.test', 'superadmin', is_staff=True, is_superuser=True)
    order = pending_order(student, exam_pack_plan())
    evil = SimpleUploadedFile('slip.html', b'%PDF-1.4 <script>alert(1)</script>', content_type='text/html')
    services.submit_manual_proof(order, user=student, payer_reference='OM-12345', evidence_file=evil)
    order.refresh_from_db()
    assert order.evidence_file.name.endswith('.pdf')
    r = _api(admin).get(f'/api/v1/billing/admin/orders/{order.pk}/evidence/')
    assert r.status_code == 200
    assert r['Content-Type'] == 'application/pdf'
    assert r['Content-Disposition'].startswith('attachment')
    assert 'sandbox' in r['Content-Security-Policy']


# --- Important 4/5: refund guards ------------------------------------------------------
def test_refund_is_refused_unless_the_order_was_paid():
    order = pending_order(_user('s2@pm.test', 'student'), exam_pack_plan())
    with pytest.raises(ValidationError):
        services.refund_order(order, reason='not paid')
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_PENDING


def test_refunded_order_never_flips_back_to_paid():
    order = pending_order(_user('s3@pm.test', 'student'), exam_pack_plan())
    services.fulfill_paid_order(order, transaction_id='tx-1')
    services.refund_order(order, reason='customer asked')
    with pytest.raises(ValidationError):
        services.fulfill_paid_order(order, transaction_id='tx-1')
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_REFUNDED
    assert order.grant.revoked_at is not None


def test_second_refund_is_a_no_op():
    from apps.accounts.models import AuditLog
    order = pending_order(_user('s4@pm.test', 'student'), exam_pack_plan())
    services.fulfill_paid_order(order, transaction_id='tx-2')
    services.refund_order(order, reason='first')
    n = AuditLog.objects.filter(action='BILLING_ORDER_REFUNDED').count()
    services.refund_order(order, reason='again')
    assert AuditLog.objects.filter(action='BILLING_ORDER_REFUNDED').count() == n


# --- Important 2: a teacher cannot move a quiz to another school or platform-wide -------
def test_teacher_cannot_reassign_quiz_organisation():
    a = Organization.objects.create(name='School A', slug='school-a')
    b = Organization.objects.create(name='School B', slug='school-b')
    teacher = _user('t@a.test', 'teacher', organization=a)
    quiz = Quiz.objects.create(title='Mine', organization=a, created_by=teacher)
    c = _api(teacher)
    assert c.patch(f'/api/v1/quizzes/{quiz.pk}/', {'organization': str(b.pk)}, format='json').status_code in (200, 400)
    quiz.refresh_from_db()
    assert quiz.organization_id == a.pk
    c.patch(f'/api/v1/quizzes/{quiz.pk}/', {'organization': None, 'is_published': True}, format='json')
    quiz.refresh_from_db()
    assert quiz.organization_id == a.pk


# --- Important 3: premium question sets are not readable without an attempt -------------
def _premium_quiz():
    quiz = Quiz.objects.create(title='Premium', access_tier=Quiz.TIER_PREMIUM, is_published=True,
                               exam_type='WASSCE', subject='Mathematics')
    Question.objects.create(quiz=quiz, question_text='SECRET STEM', question_type=Question.TYPE_MULTIPLE_CHOICE,
                            options=[{'text': 'a', 'is_correct': True}, {'text': 'b', 'is_correct': False}])
    return quiz


def test_premium_quiz_detail_hides_questions_from_visitors_and_unpaid_students():
    quiz = _premium_quiz()
    for client in (_api(), _api(_user('s5@pm.test', 'student'))):
        r = client.get(f'/api/v1/quizzes/{quiz.pk}/')
        assert r.status_code == 200
        assert 'SECRET STEM' not in r.content.decode()


def test_free_quiz_detail_still_lists_questions():
    quiz = _premium_quiz()
    quiz.access_tier = Quiz.TIER_FREE
    quiz.save()
    assert 'SECRET STEM' in _api().get(f'/api/v1/quizzes/{quiz.pk}/').content.decode()


def test_premium_questions_are_served_during_an_attempt():
    from apps.quizzes.models import QuizAttempt
    quiz = _premium_quiz()
    student = _user('s6@pm.test', 'student')
    QuizAttempt.objects.create(quiz=quiz, student=student, status=QuizAttempt.STATUS_IN_PROGRESS)
    assert 'SECRET STEM' in _api(student).get(f'/api/v1/quizzes/{quiz.pk}/').content.decode()
