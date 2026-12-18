"""Moving between the papers of a full exam: continue (never charged again),
stop, revoked grants, the attempt window, and linked sittings kept out of
the standard sitting lists and the retake offer."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank import tasks
from apps.exambank.models import ExamAccessGrant, ExamSession, FullExamAttempt, WrittenAnswer
from apps.exambank.services import full_exams, retake, sessions, written

from .exambank_helpers import bank_question
from .full_exam_helpers import biology_full_exam, code_grant, solo_student  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db

API = '/api/v1/exam-bank/'


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    cache.clear()
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', lambda sid: None)
    yield
    cache.clear()


@pytest.fixture
def clock(monkeypatch):
    c = SimpleNamespace(now=timezone.now())
    monkeypatch.setattr(sessions, '_now', lambda: c.now)
    return c


@pytest.fixture
def commit(django_capture_on_commit_callbacks):
    """Run a call and then its on-commit callbacks (the full-exam hook)."""
    def run(fn, *args, **kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            return fn(*args, **kwargs)
    return run


def _client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _refresh(a):
    return FullExamAttempt.objects.get(pk=a.pk)


def _paper1_done(student, fe, commit, attempts=1):
    g = code_grant(student, attempts=attempts)
    attempt, s1, _r = full_exams.start(student, fe)
    commit(sessions.submit, s1, ExamSession.REASON_TIME_UP)
    return g, _refresh(attempt), s1


def _write_something(s):
    key = next(it['key'] for it in s.items if it['number'] == 2)
    written.save(s, {'answers': {key: {'text': 'Osmosis is diffusion of water.'}}})


# ── continue ───────────────────────────────────────────────────────────

def test_next_paper_not_charged_even_if_grant_used_up(biology_full_exam, solo_student, commit):
    g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit, attempts=1)
    g.refresh_from_db()
    assert g.attempts_used == g.attempts_allowed == 1
    ExamAccessGrant.objects.filter(pk=g.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    step = full_exams.next_step(attempt)
    assert step == {'position': 2, 'role': 'theory', 'can_continue': True, 'reason': ''}
    s2 = full_exams.start_next(solo_student, attempt)
    assert s2.position == 2 and s2.kind == ExamSession.KIND_WRITTEN and s2.full_exam_attempt_id == attempt.pk
    assert s2.entitlement_source == 'code'
    g.refresh_from_db()
    assert g.attempts_used == 1
    assert _refresh(attempt).current_position == 2


def test_cannot_start_next_while_previous_active(biology_full_exam, solo_student):
    code_grant(solo_student)
    attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    assert full_exams.next_step(attempt)['reason'] == 'previous_paper_active'
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start_next(solo_student, attempt)
    assert exc.value.code == 'previous_paper_active' and exc.value.status == 409
    r = _client(solo_student).post(f'{API}full-exam-attempts/{attempt.pk}/next/')
    assert r.status_code == 409 and r.json()['error_type'] == 'previous_paper_active'
    assert attempt.sittings.count() == 1


def test_next_refused_while_another_standard_exam_runs(biology_full_exam, solo_student, commit):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit, attempts=5)
    for n in range(3):
        bank_question(f'Standalone item {n}', subject='Biology', year=2024)
    other, _resumed = sessions.start(solo_student, sessions.SessionSpec('WASSCE', 'Biology', count=3), 'exam')
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start_next(solo_student, attempt)
    assert exc.value.code == 'exam_in_progress' and exc.value.status == 409
    assert exc.value.extra['session_id'] == str(other.pk)


def test_last_paper_submitted_finishes_attempt_awaiting_marking(biology_full_exam, solo_student, commit):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    s2 = full_exams.start_next(solo_student, attempt)
    _write_something(s2)
    commit(sessions.submit, s2, ExamSession.REASON_CANDIDATE)
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_IN_PROGRESS      # paper 3 still to come
    s3 = full_exams.start_next(solo_student, attempt)
    assert s3.position == 3 and s3.kind == ExamSession.KIND_WRITTEN
    commit(sessions.submit, s3, ExamSession.REASON_TIME_UP)          # time-up, nothing written
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_AWAITING
    assert attempt.skipped_positions == [] and attempt.finished_at is not None and attempt.papers_taken == 3
    assert full_exams.next_step(attempt)['reason'] == 'attempt_closed'
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start_next(solo_student, attempt)
    assert exc.value.code == 'attempt_closed' and exc.value.status == 409


def test_expire_due_on_last_paper_runs_the_hook(biology_full_exam, solo_student, commit, clock):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    s2 = full_exams.start_next(solo_student, attempt)
    _write_something(s2)
    commit(sessions.submit, s2, ExamSession.REASON_CANDIDATE)
    s3 = full_exams.start_next(solo_student, _refresh(attempt))
    clock.now = s3.deadline_at + timedelta(seconds=sessions._grace() + 5)
    assert commit(sessions.expire_due)['submitted'] == 1
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_AWAITING and attempt.skipped_positions == []


def test_objective_time_up_after_window_closes_the_attempt(biology_full_exam, solo_student, commit, clock):
    code_grant(solo_student)
    attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    clock.now = attempt.window_ends_at + timedelta(minutes=1)
    assert commit(sessions.expire_due)['submitted'] == 1      # objective sitting, via the sweep
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_FINAL and attempt.skipped_positions == [2, 3]


# ── stop ───────────────────────────────────────────────────────────────

def test_stop_after_objective_marks_rest_not_taken_and_final(biology_full_exam, solo_student, commit):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    r = _client(solo_student).post(f'{API}full-exam-attempts/{attempt.pk}/stop/')
    assert r.status_code == 200, r.content
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_FINAL
    assert attempt.skipped_positions == [2, 3] and attempt.finished_at is not None and attempt.papers_taken == 1
    assert r.json()['attempt']['status'] == 'final'
    assert AuditLog.objects.filter(action='FULL_EXAM_STOP', resource_id=str(attempt.pk)).exists()
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.stop(solo_student, attempt)
    assert exc.value.code == 'attempt_closed'


def test_stop_after_written_paper_awaits_marking(biology_full_exam, solo_student, commit):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    s2 = full_exams.start_next(solo_student, attempt)
    _write_something(s2)
    commit(sessions.submit, s2, ExamSession.REASON_CANDIDATE)
    attempt = full_exams.stop(solo_student, _refresh(attempt))
    assert attempt.status == FullExamAttempt.STATUS_AWAITING and attempt.skipped_positions == [3]


def test_stop_refused_while_paper_active(biology_full_exam, solo_student):
    code_grant(solo_student)
    attempt, _s1, _r = full_exams.start(solo_student, biology_full_exam)
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.stop(solo_student, attempt)
    assert exc.value.code == 'previous_paper_active' and exc.value.status == 409
    assert _refresh(attempt).status == FullExamAttempt.STATUS_IN_PROGRESS


def test_unselected_rows_alone_do_not_await_marking(biology_full_exam, solo_student, commit):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    s2 = full_exams.start_next(solo_student, attempt)
    commit(sessions.submit, s2, ExamSession.REASON_TIME_UP)
    WrittenAnswer.objects.filter(session=s2).update(selected=False)
    attempt = full_exams.stop(solo_student, _refresh(attempt))
    assert attempt.status == FullExamAttempt.STATUS_FINAL


# ── revoked grant ───────────────────────────────────────────────────────

def test_revoked_grant_blocks_next_paper(biology_full_exam, solo_student, commit):
    g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    ExamAccessGrant.objects.filter(pk=g.pk).update(revoked_at=timezone.now())
    attempt = _refresh(attempt)
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start_next(solo_student, attempt)
    assert exc.value.code == 'grant_revoked' and exc.value.status == 403
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_FINAL and attempt.skipped_positions == [2, 3]
    assert attempt.finished_at is not None and attempt.sittings.count() == 1


def test_revoked_grant_refuses_resume_and_closes_open_paper(biology_full_exam, solo_student, commit):
    g = code_grant(solo_student, attempts=5)
    attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    ExamAccessGrant.objects.filter(pk=g.pk).update(revoked_at=timezone.now())
    with pytest.raises(full_exams.FullExamError) as exc:
        commit(full_exams.start, solo_student, biology_full_exam)
    assert exc.value.code == 'grant_revoked' and exc.value.status == 403
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_FINAL and attempt.skipped_positions == [2, 3]
    s1.refresh_from_db()
    assert s1.status == ExamSession.STATUS_SUBMITTED


# ── window ──────────────────────────────────────────────────────────────

def test_window_expiry_closes_attempt(biology_full_exam, solo_student, commit, clock):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    assert full_exams.expire_windows() == 0
    clock.now = clock.now + timedelta(days=15)
    assert full_exams.next_step(attempt)['reason'] == 'window_closed'
    assert full_exams.expire_windows() == 1
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_FINAL and attempt.skipped_positions == [2, 3]
    assert attempt.finished_at == clock.now
    assert full_exams.expire_windows() == 0


def test_window_expiry_waits_for_a_running_paper(biology_full_exam, solo_student, commit, clock):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    clock.now = attempt.window_ends_at - timedelta(minutes=10)
    s2 = full_exams.start_next(solo_student, attempt)          # started just in time
    clock.now = attempt.window_ends_at + timedelta(minutes=1)
    assert clock.now < s2.deadline_at
    assert full_exams.next_step(attempt)['reason'] == 'previous_paper_active'
    assert full_exams.expire_windows() == 0                    # paper 2 started in time; let it finish
    _write_something(s2)
    commit(sessions.submit, s2, ExamSession.REASON_CANDIDATE)
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_AWAITING and attempt.skipped_positions == [3]


def test_start_next_after_window_is_refused_and_closes(biology_full_exam, solo_student, commit, clock):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    clock.now = attempt.window_ends_at + timedelta(seconds=1)
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start_next(solo_student, attempt)
    assert exc.value.code == 'window_closed' and exc.value.status == 403
    assert _refresh(attempt).status == FullExamAttempt.STATUS_FINAL


def test_start_after_window_closes_old_attempt_and_charges_again(biology_full_exam, solo_student, commit,
                                                                 clock):
    g, old, _s1 = _paper1_done(solo_student, biology_full_exam, commit, attempts=5)
    clock.now = old.window_ends_at + timedelta(minutes=1)
    new, s, resumed = full_exams.start(solo_student, biology_full_exam)
    assert resumed is False and new.pk != old.pk and s.position == 1
    old = _refresh(old)
    assert old.status == FullExamAttempt.STATUS_FINAL and old.skipped_positions == [2, 3]
    g.refresh_from_db()
    assert g.attempts_used == 2


def test_sweep_task_and_beat_entry(biology_full_exam, solo_student, commit, clock):
    from config.celery import PLATFORM_PERIODIC_TASKS
    task, cron = PLATFORM_PERIODIC_TASKS['sweep-full-exams']
    assert task == 'apps.exambank.tasks.sweep_full_exams_task' and cron == {'minute': '*/15'}
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    clock.now = attempt.window_ends_at + timedelta(minutes=1)
    tasks.sweep_full_exams_task()
    assert _refresh(attempt).status == FullExamAttempt.STATUS_FINAL


# ── API ─────────────────────────────────────────────────────────────────

def test_attempt_detail_and_next_over_api(biology_full_exam, solo_student, commit):
    _g, attempt, s1 = _paper1_done(solo_student, biology_full_exam, commit)
    c = _client(solo_student)
    r = c.get(f'{API}full-exam-attempts/{attempt.pk}/')
    assert r.status_code == 200, r.content
    body = r.json()
    assert body['attempt']['id'] == str(attempt.pk) and body['attempt']['status'] == 'in_progress'
    assert body['next'] == {'position': 2, 'role': 'theory', 'can_continue': True, 'reason': ''}
    assert [p['position'] for p in body['papers']] == [1, 2, 3]
    assert body['papers'][0]['session']['id'] == str(s1.pk) and body['papers'][1]['session'] is None
    r = c.post(f'{API}full-exam-attempts/{attempt.pk}/next/')
    assert r.status_code == 201, r.content
    assert r.json()['session']['position'] == 2 and r.json()['session']['kind'] == 'written'
    assert r.json()['attempt']['current_position'] == 2


def test_attempt_api_is_owner_only(biology_full_exam, solo_student, commit):
    from .exambank_helpers import user
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    other = _client(user('other@x.test', 'student'))
    assert other.get(f'{API}full-exam-attempts/{attempt.pk}/').status_code == 404
    assert other.post(f'{API}full-exam-attempts/{attempt.pk}/next/').status_code == 404
    assert other.post(f'{API}full-exam-attempts/{attempt.pk}/stop/').status_code == 404
    assert APIClient().get(f'{API}full-exam-attempts/{attempt.pk}/').status_code in (401, 403)
    assert _refresh(attempt).status == FullExamAttempt.STATUS_IN_PROGRESS


# ── kept out of the standard lists ──────────────────────────────────────

def test_objective_sitting_in_full_exam_gets_no_retake_offer(biology_full_exam, solo_student, commit):
    _g, _attempt, s1 = _paper1_done(solo_student, biology_full_exam, commit, attempts=5)
    s1.refresh_from_db()
    assert s1.grade == 'F9' and s1.mode == ExamSession.MODE_EXAM
    assert retake.offer(s1) is None


def test_linked_sittings_hidden_from_session_list(biology_full_exam, solo_student):
    code_grant(solo_student)
    _attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    r = _client(solo_student).get(f'{API}sessions/')
    assert r.status_code == 200
    assert str(s1.pk) not in [row['id'] for row in r.json()['results']]


# ── races: a check made before the attempt lock is checked again under it ─

def _paper2_opens_after_check(monkeypatch, student, fe, attempt):
    """Make another tab's "next" commit paper 2 just after the caller's
    next_step check (before _finish takes the lock)."""
    real, opened = full_exams.next_step, []

    def step_then_open(a):
        step = real(a)
        if not opened:
            paper = fe.papers.get(position=2).paper
            opened.append(sessions.start_linked(student, paper, attempt=_refresh(attempt), position=2,
                                                kind=ExamSession.KIND_WRITTEN))
        return step
    monkeypatch.setattr(full_exams, 'next_step', step_then_open)
    return opened


def test_stop_racing_next_keeps_the_new_paper_open(biology_full_exam, solo_student, commit, monkeypatch):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    opened = _paper2_opens_after_check(monkeypatch, solo_student, biology_full_exam, attempt)
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.stop(solo_student, attempt)
    assert exc.value.code == 'previous_paper_active' and exc.value.status == 409
    s2 = ExamSession.objects.get(pk=opened[0].pk)
    assert s2.status == ExamSession.STATUS_ACTIVE
    assert _refresh(attempt).status == FullExamAttempt.STATUS_IN_PROGRESS
    assert not AuditLog.objects.filter(action='FULL_EXAM_STOP').exists()


def test_sweep_racing_next_keeps_the_new_paper_open(biology_full_exam, solo_student, commit, clock,
                                                    monkeypatch):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    clock.now = attempt.window_ends_at + timedelta(seconds=1)
    opened = _paper2_opens_after_check(monkeypatch, solo_student, biology_full_exam, attempt)
    assert full_exams.expire_windows() == 0
    assert ExamSession.objects.get(pk=opened[0].pk).status == ExamSession.STATUS_ACTIVE
    assert _refresh(attempt).status == FullExamAttempt.STATUS_IN_PROGRESS


def test_refund_between_check_and_lock_still_blocks_next(biology_full_exam, solo_student, commit, monkeypatch):
    g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    real = full_exams._settle

    def settle_then_refund(a):
        step = real(a)
        ExamAccessGrant.objects.filter(pk=g.pk).update(revoked_at=timezone.now())
        return step
    monkeypatch.setattr(full_exams, '_settle', settle_then_refund)
    with pytest.raises(full_exams.FullExamError) as exc:
        full_exams.start_next(solo_student, attempt)
    assert exc.value.code == 'grant_revoked' and exc.value.status == 403
    attempt = _refresh(attempt)
    assert attempt.status == FullExamAttempt.STATUS_FINAL and attempt.skipped_positions == [2, 3]
    assert attempt.sittings.count() == 1


def test_stop_after_another_request_ended_it_writes_no_audit(biology_full_exam, solo_student, commit,
                                                             monkeypatch):
    _g, attempt, _s1 = _paper1_done(solo_student, biology_full_exam, commit)
    real = full_exams.next_step

    def step_then_closed_elsewhere(a):
        step = real(a)
        full_exams._finish(_refresh(attempt), 'stop')
        return step
    monkeypatch.setattr(full_exams, 'next_step', step_then_closed_elsewhere)
    done = full_exams.stop(solo_student, attempt)
    assert done.status == FullExamAttempt.STATUS_FINAL
    assert not AuditLog.objects.filter(action='FULL_EXAM_STOP').exists()
