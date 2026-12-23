"""TDD tests for Task 5: PassMark Online rebrand & online-first frontend surfaces."""
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

User = get_user_model()


@pytest.fixture
def candidate_client(db):
    user = User.objects.create_user(
        email='page.candidate@passmark.test',
        password='Password@123',
        first_name='Kadiatu',
        last_name='Conteh',
        role='student',
    )
    c = Client()
    c.force_login(user)
    return c, user


@pytest.fixture
def teacher_client(db):
    from apps.accounts.models import Organization

    org = Organization.objects.create(name='Prince of Wales School', slug='pows', code='POWS')
    user = User.objects.create_user(
        email='page.teacher@passmark.test',
        password='Password@123',
        first_name='Sorie',
        last_name='Kamara',
        role='teacher',
        organization=org,
    )
    c = Client()
    c.force_login(user)
    return c, user


@pytest.mark.django_db
@pytest.mark.parametrize(
    'path',
    [
        '/',
        '/login/',
        '/register/',
        '/exams/practice/',
        '/exams/free/',
        '/quizzes/',
        '/pricing/',
        '/privacy/',
        '/terms/',
        '/refund-policy/',
    ],
)
def test_public_pages_render_200_with_passmark_online_branding_and_zero_afrilumen_leaks(path):
    client = Client()
    resp = client.get(path)
    assert resp.status_code == 200, f'{path} returned {resp.status_code}'
    html = resp.content.decode('utf-8')
    assert 'PassMark Online' in html, f'PassMark Online missing on {path}'
    assert 'Afrilumen EduCloud' not in html, f'Afrilumen EduCloud copy leak on {path}'
    assert 'afrilumen' not in html.lower(), f'afrilumen leak on {path}'
    assert 'Offline-First' not in html, f'Offline-First copy leak on {path}'


@pytest.mark.django_db
def test_authenticated_candidate_pages_render_cleanly(candidate_client):
    from apps.billing.models import ExamOrder, ExamPlan
    from apps.quizzes.models import Question, Quiz

    client, user = candidate_client
    quiz = Quiz.objects.create(
        title='WASSCE Core Mathematics Drill',
        exam_type='WASSCE',
        country='SL',
        subject='Mathematics',
        topic='Quadratic Equations',
        access_tier='free',
        is_published=True,
        is_active=True,
    )
    Question.objects.create(
        quiz=quiz,
        question_text='Solve x^2 - 9 = 0',
        question_type='multiple_choice',
        options=[{'text': '3 or -3', 'is_correct': True}, {'text': '9', 'is_correct': False}],
        points=1,
        order=1,
    )

    plan = ExamPlan.objects.create(
        code='sl-monthly-test',
        name='Sierra Leone Monthly Unlimited',
        plan_kind=ExamPlan.KIND_SUBSCRIPTION,
        billing_interval=ExamPlan.INTERVAL_MONTHLY,
        valid_days=30,
        price=Decimal('150.00'),
        currency='SLE',
        country_focus='SL',
    )
    order = ExamOrder.objects.create(
        user=user,
        plan=plan,
        amount=plan.price,
        currency='SLE',
        gateway='monime',
    )

    for path in [
        '/dashboard/',
        '/exams/practice/',
        '/quizzes/',
        f'/quizzes/{quiz.id}/',
        '/pricing/',
        '/privacy/',
        '/terms/',
        '/refund-policy/',
        '/billing/',
        f'/billing/return/{order.reference}/',
        '/reports/',
        '/exams/review/',
    ]:
        resp = client.get(path)
        assert resp.status_code == 200, f'{path} returned {resp.status_code}'
        html = resp.content.decode('utf-8')
        assert 'PassMark Online' in html, f'PassMark Online missing on {path}'
        assert 'Afrilumen EduCloud' not in html, f'Afrilumen EduCloud copy leak on {path}'
        assert 'afrilumen' not in html.lower(), f'afrilumen leak on {path}'


@pytest.mark.django_db
def test_teacher_and_superadmin_consoles_render_200_with_passmark_branding(teacher_client, superadmin_client):
    t_client, _ = teacher_client
    t_resp = t_client.get('/teach/quizzes/')
    assert t_resp.status_code == 200
    t_html = t_resp.content.decode('utf-8')
    assert 'PassMark Online' in t_html
    assert 'Afrilumen EduCloud' not in t_html
    assert 'afrilumen' not in t_html.lower()

    for admin_path in [
        '/dashboard/',
        '/exams/reports/',
        '/admin-tools/exam-bank/',
        '/admin-tools/exam-settings/',
        '/admin-tools/exam-access-codes/',
        '/admin-tools/exam-results/',
        '/admin-tools/billing/',
        '/admin-tools/billing/gateways/',
        '/admin-tools/hero-images/',
    ]:
        resp = superadmin_client.get(admin_path)
        assert resp.status_code == 200, f'{admin_path} returned {resp.status_code}'
        html = resp.content.decode('utf-8')
        assert 'PassMark Online' in html, f'PassMark Online missing on {admin_path}'
        assert 'Afrilumen EduCloud' not in html, f'Afrilumen EduCloud copy leak on {admin_path}'
        assert 'afrilumen' not in html.lower(), f'afrilumen leak on {admin_path}'
