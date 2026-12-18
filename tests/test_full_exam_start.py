"""Starting a full exam: paper 1 opens on one grant use, never on the free trial."""
import uuid
from datetime import timedelta

import pytest
from django.urls import resolve
from django.utils import timezone
from rest_framework.test import APIClient

from apps.exambank.models import (ExamAccessGrant, ExamSession, FullExam, FullExamAttempt,
                                  InstitutionExamPolicy)
from apps.exambank.services import entitlements, full_exams, sessions

from .exambank_helpers import user
from .full_exam_helpers import (biology_full_exam, code_grant, school_a, school_student,  # noqa: F401 (fixtures)
                                solo_student)

pytestmark = pytest.mark.django_db

API = '/api/v1/exam-bank/full-exams/'


def _client(u=None):
    c = APIClient()
    if u is not None:
        c.force_authenticate(u)
    return c


def _free_trial_user():
    """An org-less student whose free exam is still unused (contact verified)."""
    return user('free@x.test', 'student', phone='+23276000444', phone_verified_at=timezone.now())


def test_start_with_code_consumes_one_attempt(biology_full_exam, solo_student):
    g = code_grant(solo_student, attempts=1)
    attempt, s, resumed = full_exams.start(solo_student, biology_full_exam)
    assert resumed is False
    g.refresh_from_db()
    assert g.attempts_used == 1
    assert s.position == 1 and s.kind == ExamSession.KIND_PAPER
    assert s.full_exam_attempt_id == attempt.pk and s.mode == ExamSession.MODE_EXAM
    assert s.paper_id == biology_full_exam.papers.get(position=1).paper_id
    assert s.grant_id == g.pk and s.entitlement_source == 'code'
    assert attempt.grant_id == g.pk and attempt.entitlement_source == 'code'
    assert attempt.status == FullExamAttempt.STATUS_IN_PROGRESS and attempt.current_position == 1
    assert attempt.window_ends_at == attempt.started_at + timedelta(days=14)


def test_free_trial_user_refused_with_unlock_options(biology_full_exam):
    u = _free_trial_user()
    assert entitlements.decide(u, None, sessions.SessionSpec('WASSCE', 'Biology'), 'exam').source == 'free'
    before = entitlements.user_free_used(u)
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start(u, biology_full_exam)
    assert exc.value.code == 'full_exam_needs_access' and exc.value.status == 403
    assert 'code' in exc.value.extra['unlock_options']
    r = _client(u).post(f'{API}{biology_full_exam.pk}/start/')
    assert r.status_code == 403
    body = r.json()
    assert body['error_type'] == 'full_exam_needs_access' and 'code' in body['unlock_options']
    assert ExamSession.objects.filter(user=u).count() == 0
    assert FullExamAttempt.objects.filter(user=u).count() == 0
    assert entitlements.user_free_used(u) == before


def test_used_free_allowance_is_also_refused_as_needs_access(biology_full_exam, solo_student):
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start(solo_student, biology_full_exam)      # unverified contact: no free exam either
    assert exc.value.code == 'full_exam_needs_access'
    assert 'verify_contact' not in exc.value.extra['unlock_options']


def test_visitor_cannot_start(biology_full_exam):
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start(None, biology_full_exam)
    assert exc.value.code == 'sign_in_required' and exc.value.status == 401
    r = _client().post(f'{API}{biology_full_exam.pk}/start/')
    assert r.status_code == 401 and r.json()['error_type'] == 'sign_in_required'
    assert not FullExamAttempt.objects.exists() and not ExamSession.objects.exists()


def test_start_twice_concurrently_charges_once(biology_full_exam, solo_student):
    g = code_grant(solo_student, attempts=5)
    first, s1, r1 = full_exams.start(solo_student, biology_full_exam)
    second, s2, r2 = full_exams.start(solo_student, biology_full_exam)
    assert (r1, r2) == (False, True)
    assert second.pk == first.pk and s2.pk == s1.pk
    g.refresh_from_db()
    assert g.attempts_used == 1


def test_lost_race_on_attempt_constraint_returns_existing_as_resumed(biology_full_exam, solo_student,
                                                                     monkeypatch):
    g = code_grant(solo_student, attempts=5)
    first, s1, _r = full_exams.start(solo_student, biology_full_exam)
    # Simulate the other request winning between our pre-checks and our insert:
    # the first look finds nothing, later looks (after the IntegrityError) see the winner.
    real_running, real_active = full_exams._running_attempt, sessions.active_exam_for
    calls = {'running': 0, 'active': 0}

    def running_once_blind(user, fe):
        calls['running'] += 1
        return None if calls['running'] == 1 else real_running(user, fe)

    def active_once_blind(user=None, **kw):
        calls['active'] += 1
        return None if calls['active'] == 1 else real_active(user, **kw)

    monkeypatch.setattr(full_exams, '_running_attempt', running_once_blind)
    monkeypatch.setattr(sessions, 'active_exam_for', active_once_blind)
    again, s2, resumed = full_exams.start(solo_student, biology_full_exam)
    assert resumed is True and again.pk == first.pk and s2.pk == s1.pk
    g.refresh_from_db()
    assert g.attempts_used == 1
    assert FullExamAttempt.objects.filter(user=solo_student).count() == 1


def test_institution_counter_ignores_later_papers(biology_full_exam, school_student, school_a):
    policy = InstitutionExamPolicy.objects.create(organization=school_a, mode='limited', attempts_per_period=5,
                                                  period='total')
    attempt, s, _r = full_exams.start(school_student, biology_full_exam)
    assert attempt.entitlement_source == 'institution'
    ExamSession.objects.filter(pk=s.pk).update(status=ExamSession.STATUS_SUBMITTED)
    later = ExamSession.objects.get(pk=s.pk)
    later.pk = uuid.uuid4()
    later._state.adding = True
    later.position = 2
    later.save(force_insert=True)
    assert entitlements.institution_used(school_student, policy) == 1


def test_unpublished_exam_is_404(biology_full_exam, solo_student):
    code_grant(solo_student)
    FullExam.objects.filter(pk=biology_full_exam.pk).update(is_published=False)
    fe = FullExam.objects.get(pk=biology_full_exam.pk)
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start(solo_student, fe)
    assert exc.value.status == 404
    assert _client(solo_student).post(f'{API}{fe.pk}/start/').status_code == 404
    assert _client(solo_student).post(f'{API}{uuid.uuid4()}/start/').status_code == 404


def test_other_schools_exam_is_404(biology_full_exam, solo_student):
    from .exambank_helpers import org
    code_grant(solo_student)
    FullExam.objects.filter(pk=biology_full_exam.pk).update(organization=org('Other School'))
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start(solo_student, FullExam.objects.get(pk=biology_full_exam.pk))
    assert exc.value.status == 404


def test_tier_not_for_level(biology_full_exam, school_a):
    junior = user('j@a.test', 'student', school_a, class_level='JSS1')
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start(junior, biology_full_exam)
    assert exc.value.code == 'tier_not_for_level' and exc.value.status == 403
    assert not FullExamAttempt.objects.exists()


def test_policy_refusal_keeps_its_reason(biology_full_exam, school_student, school_a):
    InstitutionExamPolicy.objects.create(organization=school_a, mode='none')
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start(school_student, biology_full_exam)
    assert exc.value.code == 'policy_none' and exc.value.status == 403
    assert 'code' in exc.value.extra['unlock_options']


def test_other_active_exam_gives_clean_conflict(biology_full_exam, solo_student):
    from .exambank_helpers import bank_question
    for n in range(3):
        bank_question(f'Standalone item {n}', subject='Biology', year=2024)
    g = code_grant(solo_student, attempts=5)
    other, _resumed = sessions.start(solo_student, sessions.SessionSpec('WASSCE', 'Biology', count=3), 'exam')
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start(solo_student, biology_full_exam)
    assert exc.value.code == 'exam_in_progress' and exc.value.status == 409
    assert exc.value.extra['session_id'] == str(other.pk)
    r = _client(solo_student).post(f'{API}{biology_full_exam.pk}/start/')
    assert r.status_code == 409 and r.json()['error_type'] == 'exam_in_progress'
    g.refresh_from_db()
    assert g.attempts_used == 1          # only the standalone sitting
    assert not FullExamAttempt.objects.exists()


def test_start_linked_written_and_unknown_kind(biology_full_exam, solo_student):
    attempt = FullExamAttempt.objects.create(user=solo_student, full_exam=biology_full_exam,
                                             started_at=timezone.now(),
                                             window_ends_at=timezone.now() + timedelta(days=14))
    paper = biology_full_exam.papers.get(position=2).paper
    with pytest.raises(sessions.SessionError) as exc:
        sessions.start_linked(solo_student, paper, attempt=attempt, position=2, kind=ExamSession.KIND_SET)
    assert exc.value.code == 'invalid_kind'
    s = sessions.start_linked(solo_student, paper, attempt=attempt, position=2, kind=ExamSession.KIND_WRITTEN)
    assert s.kind == ExamSession.KIND_WRITTEN and s.written_answers.count() == len(s.items) == 6


def test_start_linked_without_decision_charges_nothing(biology_full_exam, solo_student):
    g = code_grant(solo_student, attempts=1)
    attempt = FullExamAttempt.objects.create(user=solo_student, full_exam=biology_full_exam, grant=g,
                                             entitlement_source='code', started_at=timezone.now(),
                                             window_ends_at=timezone.now() + timedelta(days=14))
    paper = biology_full_exam.papers.get(position=1).paper
    s = sessions.start_linked(solo_student, paper, attempt=attempt, position=1, kind=ExamSession.KIND_PAPER)
    assert s.full_exam_attempt_id == attempt.pk and s.entitlement_source == 'code'
    g.refresh_from_db()
    assert g.attempts_used == 0


def test_api_start_returns_attempt_and_sitting_then_resumes(biology_full_exam, solo_student):
    code_grant(solo_student, attempts=1)
    c = _client(solo_student)
    r = c.post(f'{API}{biology_full_exam.pk}/start/')
    assert r.status_code == 201, r.content
    body = r.json()
    assert body['resumed'] is False
    assert body['attempt']['current_position'] == 1 and body['attempt']['status'] == 'in_progress'
    assert body['session']['id'] and len(body['session']['items']) == 4
    assert all('correct_index' not in it for it in body['session']['items'])
    again = c.post(f'{API}{biology_full_exam.pk}/start/')
    assert again.status_code == 200 and again.json()['resumed'] is True
    assert again.json()['attempt']['id'] == body['attempt']['id']
    assert ExamAccessGrant.objects.get(user=solo_student).attempts_used == 1


def test_catalog_lists_published_exams_for_the_tier(biology_full_exam, solo_student, school_a):
    draft = FullExam.objects.create(exam_type='WASSCE', subject='Chemistry', year=2025, title='Draft chem')
    bece = FullExam.objects.create(exam_type='BECE', subject='Science', year=2025, title='BECE science',
                                   is_published=True)
    r = _client(solo_student).get(f'{API}catalog/')
    assert r.status_code == 200
    ids = [row['id'] for row in r.json()['results']]
    assert str(biology_full_exam.pk) in ids and str(draft.pk) not in ids
    row = next(x for x in r.json()['results'] if x['id'] == str(biology_full_exam.pk))
    assert [p['role'] for p in row['papers']] == ['objective', 'theory', 'practical']
    assert [p['minutes'] for p in row['papers']] == [60, 90, 60]
    assert row['papers'][0]['max_marks'] == '4.00'
    assert row['total_marks'] == '24.00' and row['total_minutes'] == 210
    assert row['attempt'] is None
    junior = user('j@a.test', 'student', school_a, class_level='JSS1')
    junior_ids = [x['id'] for x in _client(junior).get(f'{API}catalog/').json()['results']]
    assert str(biology_full_exam.pk) not in junior_ids and str(bece.pk) in junior_ids


def test_catalog_shows_running_attempt(biology_full_exam, solo_student):
    code_grant(solo_student)
    attempt, _s, _r = full_exams.start(solo_student, biology_full_exam)
    row = _client(solo_student).get(f'{API}catalog/').json()['results'][0]
    assert row['attempt']['id'] == str(attempt.pk) and row['attempt']['current_position'] == 1


def test_candidate_and_admin_routes_both_resolve(biology_full_exam):
    assert resolve(f'{API}catalog/').url_name == 'exambank-full-exam-catalog'
    assert resolve(f'{API}{biology_full_exam.pk}/start/').url_name == 'exambank-full-exam-start'
    assert resolve(f'{API}{biology_full_exam.pk}/').url_name == 'exambank-full-exam-detail'
    assert resolve(f'{API}{biology_full_exam.pk}/publish/').url_name == 'exambank-full-exam-publish'
    assert resolve(API).url_name == 'exambank-full-exam-list'


def test_start_throttle_scope_is_configured():
    from pathlib import Path
    from apps.exambank import full_exam_views
    from utils.throttling import FullExamStartThrottle
    assert FullExamStartThrottle.scope == 'exam_full_start'
    assert FullExamStartThrottle in full_exam_views.full_exam_start.cls.throttle_classes
    # development.py empties DEFAULT_THROTTLE_RATES in place, so read the source.
    src = (Path(__file__).resolve().parents[1] / 'config' / 'settings' / 'base.py').read_text(encoding='utf-8')
    assert "'exam_full_start': '10/min'" in src and "'exam_code': '10/min'" in src


def test_catalog_for_signed_out_visitor_lists_platform_exams_only(biology_full_exam):
    from .exambank_helpers import org
    FullExam.objects.create(exam_type='WASSCE', subject='Physics', year=2025, title='School only',
                            is_published=True, organization=org('Some School'))
    r = _client().get(f'{API}catalog/')
    assert r.status_code == 200
    assert [x['id'] for x in r.json()['results']] == [str(biology_full_exam.pk)]
    assert r.json()['results'][0]['attempt'] is None
