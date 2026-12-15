"""Regression tests for the high-severity review findings (2026-12-15).

1. Institution admins may only see their own organisation's exam sittings on
   the admin exam-results console (page, export, session detail) — never other
   tenants' candidates nor guest visitors.
2. Short-answer / fill-blank questions with a blank key never award points.
3. Quiz time limits are enforced server-side on submit, and the countdown a
   client receives is server-computed (resume cannot reset it).
4. Container entrypoints never fall back to a repo-published superuser password.
"""
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Organization
from apps.exambank.models import ExamSession, ExamVisitor
from apps.quizzes.models import Question, Quiz, QuizAttempt

User = get_user_model()
ROOT = Path(__file__).resolve().parent.parent


def _session(**kw):
    base = dict(
        mode=ExamSession.MODE_EXAM, kind=ExamSession.KIND_SET, exam_type='WASSCE',
        items=[], answers={}, started_at=timezone.now(),
        status=ExamSession.STATUS_SUBMITTED, percentage=60, total=10, answered=10, correct=6,
    )
    base.update(kw)
    return ExamSession.objects.create(**base)


@pytest.fixture
def tenants(db):
    org_a = Organization.objects.create(name='School A', slug='school-a')
    org_b = Organization.objects.create(name='School B', slug='school-b')
    stu_a = User.objects.create_user(email='a.stu@passmark.test', password='pw-12345-secure',
                                     role='student', organization=org_a, first_name='Aminata')
    stu_b = User.objects.create_user(email='b.stu@passmark.test', password='pw-12345-secure',
                                     role='student', organization=org_b, first_name='Brima')
    visitor = ExamVisitor.objects.create(full_name='Guest Visitor', contact_kind='phone',
                                         contact_hash='hash-guest-1', contact_masked='+232 *** 01',
                                         verified_at=timezone.now())
    s_a = _session(user=stu_a, organization=org_a, subject='SubjectAlpha')
    s_b = _session(user=stu_b, organization=org_b, subject='SubjectBravo')
    s_v = _session(visitor=visitor, subject='SubjectVisitor', entitlement_source='free')
    org_admin = User.objects.create_user(email='a.admin@passmark.test', password='pw-12345-secure',
                                         role='admin', organization=org_a)
    platform_admin = User.objects.create_user(email='p.admin@passmark.test', password='pw-12345-secure',
                                              role='admin')
    return dict(s_a=s_a, s_b=s_b, s_v=s_v, org_admin=org_admin, platform_admin=platform_admin)


def test_org_admin_results_page_is_scoped_to_own_org(tenants):
    c = Client()
    c.force_login(tenants['org_admin'])
    html = c.get('/admin-tools/exam-results/').content.decode()
    assert 'SubjectAlpha' in html
    assert 'SubjectBravo' not in html
    assert 'SubjectVisitor' not in html
    assert 'Guest Visitor' not in html


def test_org_admin_export_is_scoped_to_own_org(tenants):
    c = Client()
    c.force_login(tenants['org_admin'])
    for fmt in ('csv', 'xlsx'):
        r = c.get(f'/admin-tools/exam-results/export/?file={fmt}')
        assert r.status_code == 200
    body = c.get('/admin-tools/exam-results/export/?file=csv').content.decode()
    assert 'SubjectAlpha' in body
    assert 'SubjectBravo' not in body
    assert 'Guest Visitor' not in body


def test_org_admin_cannot_open_other_tenant_session_detail(tenants):
    c = Client()
    c.force_login(tenants['org_admin'])
    assert c.get(f'/admin-tools/exam-results/{tenants["s_a"].pk}/').status_code == 200
    assert c.get(f'/admin-tools/exam-results/{tenants["s_b"].pk}/').status_code == 404
    assert c.get(f'/admin-tools/exam-results/{tenants["s_v"].pk}/').status_code == 404


def test_platform_admin_still_sees_everything(tenants):
    c = Client()
    c.force_login(tenants['platform_admin'])
    html = c.get('/admin-tools/exam-results/').content.decode()
    for subj in ('SubjectAlpha', 'SubjectBravo', 'SubjectVisitor'):
        assert subj in html
    assert c.get(f'/admin-tools/exam-results/{tenants["s_b"].pk}/').status_code == 200


# ── Quizzes ────────────────────────────────────────────────────────────────

@pytest.fixture
def quiz_setup(db):
    teacher = User.objects.create_user(email='t@passmark.test', password='pw-12345-secure', role='teacher')
    student = User.objects.create_user(email='s@passmark.test', password='pw-12345-secure', role='student')
    quiz = Quiz.objects.create(title='Timed quiz', exam_type='WASSCE', subject='Physics',
                               quiz_type=Quiz.TYPE_GRADED, created_by=teacher,
                               is_active=True, is_published=True, time_limit_minutes=10)
    mcq = Question.objects.create(quiz=quiz, question_text='Unit of force?',
                                  question_type=Question.TYPE_MULTIPLE_CHOICE,
                                  options=[{'text': 'N', 'is_correct': True}, {'text': 'kg', 'is_correct': False}],
                                  points=2, order=1)
    api = APIClient()
    api.force_authenticate(user=student)
    return dict(quiz=quiz, mcq=mcq, student=student, api=api)


def test_blank_key_short_answer_awards_nothing(quiz_setup):
    quiz, student = quiz_setup['quiz'], quiz_setup['student']
    blank = Question.objects.create(quiz=quiz, question_text='Explain.', question_type=Question.TYPE_SHORT_ANSWER,
                                    correct_answer='', points=5, order=2)
    keyed = Question.objects.create(quiz=quiz, question_text='Symbol of sodium?',
                                    question_type=Question.TYPE_FILL_BLANK, correct_answer='Na', points=3, order=3)
    attempt = QuizAttempt.objects.create(quiz=quiz, student=student, attempt_number=1)
    attempt.answers = {str(keyed.pk): {'answer': '  na '}}  # blank question left unanswered
    attempt.calculate_score()
    assert attempt.score == 3  # keyed answer matches (normalised); blank key earns nothing

    attempt2 = QuizAttempt.objects.create(quiz=quiz, student=student, attempt_number=2)
    attempt2.answers = {str(blank.pk): {'answer': ''}}
    attempt2.calculate_score()
    assert attempt2.score == 0


def test_start_returns_server_countdown_and_resume_does_not_reset(quiz_setup):
    api, quiz = quiz_setup['api'], quiz_setup['quiz']
    r = api.post(f'/api/v1/quizzes/{quiz.pk}/start/', {}, format='json')
    assert r.status_code == 201
    assert 590 <= r.data['seconds_remaining'] <= 600

    QuizAttempt.objects.filter(pk=r.data['id']).update(started_at=timezone.now() - timedelta(minutes=7))
    r2 = api.post(f'/api/v1/quizzes/{quiz.pk}/start/', {}, format='json')
    assert r2.status_code == 200 and r2.data['id'] == r.data['id']
    assert 170 <= r2.data['seconds_remaining'] <= 180


def test_on_time_submit_is_scored(quiz_setup):
    api, quiz, mcq = quiz_setup['api'], quiz_setup['quiz'], quiz_setup['mcq']
    api.post(f'/api/v1/quizzes/{quiz.pk}/start/', {}, format='json')
    r = api.post(f'/api/v1/quizzes/{quiz.pk}/submit/',
                 {'answers': {str(mcq.pk): {'answer': 'N'}}, 'time_spent_seconds': 99999}, format='json')
    assert r.status_code == 200
    assert float(r.data['score']) == 2
    # Client-reported time is capped by the server's elapsed time.
    assert r.data['time_spent_seconds'] < 60


def test_late_submit_is_rejected_and_attempt_closed(quiz_setup):
    api, quiz, mcq = quiz_setup['api'], quiz_setup['quiz'], quiz_setup['mcq']
    r = api.post(f'/api/v1/quizzes/{quiz.pk}/start/', {}, format='json')
    QuizAttempt.objects.filter(pk=r.data['id']).update(started_at=timezone.now() - timedelta(minutes=30))
    late = api.post(f'/api/v1/quizzes/{quiz.pk}/submit/',
                    {'answers': {str(mcq.pk): {'answer': 'N'}}}, format='json')
    assert late.status_code == 400
    assert late.data['error_type'] == 'time_expired'
    attempt = QuizAttempt.objects.get(pk=r.data['id'])
    assert attempt.status == QuizAttempt.STATUS_COMPLETED
    assert float(attempt.score) == 0


def test_submit_within_grace_is_accepted(quiz_setup):
    api, quiz, mcq = quiz_setup['api'], quiz_setup['quiz'], quiz_setup['mcq']
    r = api.post(f'/api/v1/quizzes/{quiz.pk}/start/', {}, format='json')
    QuizAttempt.objects.filter(pk=r.data['id']).update(
        started_at=timezone.now() - timedelta(minutes=10, seconds=20))
    ok = api.post(f'/api/v1/quizzes/{quiz.pk}/submit/',
                  {'answers': {str(mcq.pk): {'answer': 'N'}}}, format='json')
    assert ok.status_code == 200 and float(ok.data['score']) == 2


# ── Deployment ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize('name', ['entrypoint.sh', 'entrypoint.local.sh'])
def test_entrypoints_have_no_default_superuser_password(name):
    src = (ROOT / name).read_text(encoding='utf-8')
    assert "os.getenv('DJANGO_SUPERUSER_PASSWORD', '')" in src
    assert 'PassMark@2026!' not in src and 'PassMark@Local2026!' not in src


def test_compose_and_local_settings_have_no_default_db_password():
    compose = (ROOT / 'docker-compose.yml').read_text(encoding='utf-8')
    assert 'passmark_db_password_2026' not in compose
    assert '${DB_PASSWORD:?' in compose
    assert '127.0.0.1:11434:11434' in compose
    local = (ROOT / 'config' / 'settings' / 'local_server.py').read_text(encoding='utf-8')
    assert 'passmark_db_password_2026' not in local
