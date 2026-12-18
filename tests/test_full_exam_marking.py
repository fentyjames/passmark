"""Human marking queue for written papers (full exams, spec §8 "Human pass")."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, User
from apps.exambank import tasks
from apps.exambank.models import ExamSession, FullExamAttempt, WrittenAnswer
from apps.exambank.services import full_exams, sessions, written, written_marking
from apps.notifications.models import Notification

from .exambank_helpers import make_png, org, user
from .full_exam_helpers import (biology_full_exam, code_grant, exam_env, reviewer, school_a,  # noqa: F401
                                school_student, solo_student, teacher_same_school)

pytestmark = pytest.mark.django_db

API = '/api/v1/exam-bank/'


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    cache.clear()
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', lambda sid: None)
    monkeypatch.setattr(written_marking, 'ai_enabled', lambda: False)
    yield
    cache.clear()


def _keys(s):
    return {(it['number'], it['part_label']): it['key'] for it in s.items}


def _script(student, fe, *, ai=Decimal('1'), stop=True, photo=False):
    """Theory paper (position 2) answered and submitted, AI pass done (each
    answered row gets `ai` marks), then the attempt stopped (paper 3 not taken)."""
    code_grant(student)
    attempt, s1, _resumed = full_exams.start(student, fe)
    sessions.submit(s1, ExamSession.REASON_TIME_UP)
    pos = 3 if photo else 2
    paper = fe.papers.get(position=pos).paper
    s = sessions.start_linked(student, paper, attempt=attempt, position=pos, kind=ExamSession.KIND_WRITTEN)
    k = _keys(s)
    if photo:
        written.save(s, {'answers': {k[(1, '(a)')]: {'text': 'A labelled drawing.'},
                                     k[(1, '(b)')]: {'text': 'Seed dispersal.'}}})
        written.save_photo(s, k[(1, '(a)')], SimpleUploadedFile('d.png', make_png()))
    else:
        written.save(s, {'answers': {k[(1, '(a)')]: {'text': 'Cell wall.'}, k[(1, '(b)(i)')]: {'text': 'Nucleus.'},
                                     k[(2, '(a)')]: {'text': 'Osmosis.'}, k[(5, '(a)')]: {'text': 'Food chain.'}},
                         'selected': [1, 2]})
    s = written.submit_written(s, ExamSession.REASON_CANDIDATE)
    written_marking.mark_session(str(s.pk))   # AI off: rows go to people with ai_status skipped
    if ai is not None:
        rows = WrittenAnswer.objects.filter(session=s, selected=True, status=WrittenAnswer.STATUS_AWAITING_HUMAN)
        if photo:   # the drawing part (text + photo) gets no AI mark
            rows = rows.filter(question_key=k[(1, '(b)')])
        rows.update(ai_marks=ai, ai_status=WrittenAnswer.AI_DONE)
    if stop:
        full_exams.stop(student, attempt)
    return FullExamAttempt.objects.get(pk=attempt.pk), ExamSession.objects.get(pk=s.pk)


def _ids(qs):
    return [str(s.pk) for s in qs]


def _api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _web(u):
    c = Client()
    c.force_login(u)
    return c


def _pending_rows(s):
    return list(WrittenAnswer.objects.filter(session=s, selected=True).exclude(
        status=WrittenAnswer.STATUS_CONFIRMED).order_by('question_number', 'part_label'))


# ── Who sees which script ──────────────────────────────────────────────

def test_teacher_sees_own_school_script_only(biology_full_exam, school_student, solo_student,
                                             teacher_same_school):
    _a1, school_s = _script(school_student, biology_full_exam)
    _a2, _solo_s = _script(solo_student, biology_full_exam)
    assert _ids(written_marking.markable_sessions(teacher_same_school)) == [str(school_s.pk)]
    other = user('teacher@b.test', 'teacher', org('School B'))
    assert _ids(written_marking.markable_sessions(other)) == []
    assert _ids(written_marking.markable_sessions(school_student)) == []   # students never mark


def test_reviewer_sees_solo_candidates_and_overdue_school_scripts(biology_full_exam, school_student, solo_student,
                                                                  reviewer, settings):
    settings.FULL_EXAM_SCHOOL_MARKING_DAYS = 7
    _a1, school_s = _script(school_student, biology_full_exam)
    _a2, solo_s = _script(solo_student, biology_full_exam)
    ExamSession.objects.filter(pk=solo_s.pk).update(submitted_at=school_s.submitted_at + timedelta(seconds=5))
    assert _ids(written_marking.markable_sessions(reviewer)) == [str(solo_s.pk)]
    later = timezone.now() + timedelta(days=8)
    assert _ids(written_marking.markable_sessions(reviewer, now=later)) == [str(school_s.pk), str(solo_s.pk)]
    staff = user('root@x.test', 'superadmin')
    assert _ids(written_marking.markable_sessions(staff, now=later)) == [str(school_s.pk), str(solo_s.pk)]
    # An institution admin is a school marker, never a platform reviewer.
    school_admin = user('admin@b.test', 'admin', org('School B'))
    assert _ids(written_marking.markable_sessions(school_admin, now=later)) == []


def test_script_moves_to_reviewers_when_candidate_leaves_school(biology_full_exam, school_student,
                                                                teacher_same_school, reviewer):
    _a, s = _script(school_student, biology_full_exam)
    assert _ids(written_marking.markable_sessions(reviewer)) == []
    User.objects.filter(pk=school_student.pk).update(organization=None)
    assert _ids(written_marking.markable_sessions(teacher_same_school)) == []
    assert _ids(written_marking.markable_sessions(reviewer)) == [str(s.pk)]
    row = _pending_rows(s)[0]
    with pytest.raises(written_marking.MarkingError) as e:
        written_marking.confirm(teacher_same_school, row)
    assert e.value.status == 404


def test_fully_confirmed_and_unstarted_scripts_are_not_listed(biology_full_exam, solo_student, reviewer):
    code_grant(solo_student)
    attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    sessions.submit(s1, ExamSession.REASON_TIME_UP)
    paper = biology_full_exam.papers.get(position=2).paper
    s = sessions.start_linked(solo_student, paper, attempt=attempt, position=2, kind=ExamSession.KIND_WRITTEN)
    assert _ids(written_marking.markable_sessions(reviewer)) == []   # still being sat
    k = _keys(s)
    written.save(s, {'answers': {k[(1, '(a)')]: {'text': 'x'}}})
    s = written.submit_written(s, ExamSession.REASON_CANDIDATE)
    written_marking.mark_session(str(s.pk))
    assert _ids(written_marking.markable_sessions(reviewer)) == [str(s.pk)]
    for row in _pending_rows(s):
        written_marking.confirm(reviewer, row, marks=1)
    assert _ids(written_marking.markable_sessions(reviewer)) == []


def test_marker_cannot_mark_own_attempt(biology_full_exam):
    rev = user('rev-cand@x.test', 'exam_reviewer')
    _a, s = _script(rev, biology_full_exam)
    assert _ids(written_marking.markable_sessions(rev)) == []
    row = _pending_rows(s)[0]
    with pytest.raises(written_marking.MarkingError) as e:
        written_marking.confirm(rev, row)
    assert e.value.status == 404
    r = _api(rev).post(f'{API}marking/answers/{row.pk}/confirm/', {}, format='json')
    assert r.status_code == 404
    assert _api(rev).get(f'{API}marking/{s.pk}/').status_code == 404
    other = user('rev2@x.test', 'exam_reviewer')
    assert _ids(written_marking.markable_sessions(other)) == [str(s.pk)]


# ── Confirming ─────────────────────────────────────────────────────────

def test_changing_mark_needs_comment_and_is_audited(biology_full_exam, school_student, teacher_same_school):
    _a, s = _script(school_student, biology_full_exam)
    row = _pending_rows(s)[0]   # Q1 (a), 2 marks, AI gave 1
    with pytest.raises(written_marking.MarkingError) as e:
        written_marking.confirm(teacher_same_school, row, marks=2)
    assert e.value.code == 'comment_required'
    with pytest.raises(written_marking.MarkingError) as e:
        written_marking.confirm(teacher_same_school, row, marks=2, comment='   ')
    assert e.value.code == 'comment_required'
    for bad, code in ((3, 'marks_out_of_range'), (-1, 'marks_out_of_range'), ('1.25', 'bad_marks'),
                      ('abc', 'bad_marks'), (True, 'bad_marks')):
        with pytest.raises(written_marking.MarkingError) as e:
            written_marking.confirm(teacher_same_school, row, marks=bad, comment='x')
        assert e.value.code == code, bad
    row = written_marking.confirm(teacher_same_school, row, marks=Decimal('1.5'), comment='Partly right.')
    assert row.final_marks == Decimal('1.5') and row.status == WrittenAnswer.STATUS_CONFIRMED
    assert row.marked_by_id == teacher_same_school.pk and row.marked_at is not None
    assert row.marker_comment == 'Partly right.'
    log = AuditLog.objects.get(action='WRITTEN_MARK_CONFIRM', resource_id=str(row.pk))
    assert log.user_id == teacher_same_school.pk
    assert log.request_data['before']['final_marks'] is None
    assert log.request_data['after']['final_marks'] == '1.50'
    assert log.request_data['before']['ai_marks'] == '1.00'
    # Accepting the AI mark needs no comment.
    row2 = written_marking.confirm(teacher_same_school, _pending_rows(s)[0])
    assert row2.final_marks == Decimal('1') and row2.marker_comment == ''


def test_confirm_without_ai_mark_needs_marks(biology_full_exam, solo_student, reviewer):
    _a, s = _script(solo_student, biology_full_exam, ai=None)
    row = _pending_rows(s)[0]
    with pytest.raises(written_marking.MarkingError) as e:
        written_marking.confirm(reviewer, row)
    assert e.value.code == 'no_ai_mark'
    row = written_marking.confirm(reviewer, row, marks=2)   # no AI mark to differ from: no comment needed
    assert row.final_marks == Decimal('2')


def test_ai_never_overwrites_a_human_mark(biology_full_exam, solo_student, reviewer):
    _a, s = _script(solo_student, biology_full_exam, ai=None, stop=False)
    row = _pending_rows(s)[0]
    WrittenAnswer.objects.filter(pk=row.pk).update(status=WrittenAnswer.STATUS_AWAITING_AI,
                                                   ai_status=WrittenAnswer.AI_PENDING)
    written_marking.confirm(reviewer, WrittenAnswer.objects.get(pk=row.pk), marks=1)
    stale = WrittenAnswer.objects.get(pk=row.pk)
    stale.status, stale.ai_status = WrittenAnswer.STATUS_AWAITING_AI, WrittenAnswer.AI_PENDING   # an in-flight AI run
    assert written_marking._to_human(stale, WrittenAnswer.AI_DONE, ai_marks=Decimal('2')) is False
    fresh = WrittenAnswer.objects.get(pk=row.pk)
    assert fresh.final_marks == Decimal('1') and fresh.status == WrittenAnswer.STATUS_CONFIRMED


def test_all_confirmed_makes_attempt_final_and_notifies_once(biology_full_exam, school_student,
                                                            teacher_same_school,
                                                            django_capture_on_commit_callbacks):
    attempt, s = _script(school_student, biology_full_exam)
    assert attempt.status == FullExamAttempt.STATUS_PROVISIONAL
    first = _pending_rows(s)[0]
    with django_capture_on_commit_callbacks(execute=True):
        written_marking.confirm(teacher_same_school, first)
    assert FullExamAttempt.objects.get(pk=attempt.pk).status == FullExamAttempt.STATUS_PROVISIONAL
    assert not Notification.objects.filter(recipient=school_student).exists()
    with django_capture_on_commit_callbacks(execute=True):
        n = written_marking.confirm_all_ai(teacher_same_school, s)
    assert n == 3
    assert set(WrittenAnswer.objects.filter(session=s, selected=True).values_list('marked_by', flat=True)) == \
        {teacher_same_school.pk}
    attempt.refresh_from_db()
    assert attempt.status == FullExamAttempt.STATUS_FINAL
    notes = Notification.objects.filter(recipient=school_student, notification_type='exam_result')
    assert notes.count() == 1
    assert notes.get().action_url == f'/exams/full/{attempt.pk}/'
    assert 'have been marked' in notes.get().message
    with pytest.raises(written_marking.MarkingError) as e:
        written_marking.confirm(teacher_same_school, first, marks=0, comment='late change')
    assert e.value.code == 'already_final' and e.value.status == 409
    with django_capture_on_commit_callbacks(execute=True):
        written_marking.refresh_attempt_status(attempt)
        written_marking.notify_final(attempt.pk)
    assert notes.count() == 1


def test_confirm_before_final_can_change_a_confirmed_row(biology_full_exam, solo_student, reviewer):
    _a, s = _script(solo_student, biology_full_exam)
    row = _pending_rows(s)[0]
    written_marking.confirm(reviewer, row)
    row = written_marking.confirm(reviewer, WrittenAnswer.objects.get(pk=row.pk), marks=2, comment='Full credit.')
    assert row.final_marks == Decimal('2')


# ── API, page and photo ────────────────────────────────────────────────

def test_marking_api_list_script_confirm(biology_full_exam, school_student, teacher_same_school):
    _a, s = _script(school_student, biology_full_exam)
    c = _api(teacher_same_school)
    r = c.get(f'{API}marking/')
    assert r.status_code == 200
    assert [x['id'] for x in r.json()['results']] == [str(s.pk)]
    assert r.json()['results'][0]['pending'] == 4
    r = c.get(f'{API}marking/{s.pk}/')
    assert r.status_code == 200
    body = r.json()
    rows = body['answers']
    assert len(rows) == 4   # unselected parts are not marking work
    first = rows[0]
    assert first['marking_scheme'] == 'Two points.' and first['model_answer'] == 'Model answer.'
    assert first['text'] == 'Cell wall.' and first['ai_marks'] == '1.00'
    r = c.post(f'{API}marking/answers/{first["id"]}/confirm/', {'marks': 2}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'comment_required'
    r = c.post(f'{API}marking/answers/{first["id"]}/confirm/', {'marks': 2, 'comment': 'Both points.'},
               format='json')
    assert r.status_code == 200 and r.json()['final_marks'] == '2.00'
    r = c.post(f'{API}marking/{s.pk}/confirm-all/', {}, format='json')
    assert r.status_code == 200 and r.json()['confirmed'] == 3
    assert c.get(f'{API}marking/').json()['results'] == []
    assert c.post(f'{API}marking/answers/not-a-uuid/confirm/', {}, format='json').status_code == 404
    other = _api(user('teacher@b.test', 'teacher', org('School B')))
    assert other.get(f'{API}marking/{s.pk}/').status_code == 404
    assert other.post(f'{API}marking/answers/{first["id"]}/confirm/', {}, format='json').status_code == 404
    assert _api(school_student).get(f'{API}marking/').status_code == 403
    assert APIClient().get(f'{API}marking/').status_code in (401, 403)


def test_script_flags_photo_with_text_and_missing_ai(biology_full_exam, solo_student, reviewer):
    _a, s = _script(solo_student, biology_full_exam, photo=True)
    rows = {r['part_label']: r for r in _api(reviewer).get(f'{API}marking/{s.pk}/').json()['answers']}
    a, b = rows['(a)'], rows['(b)']
    assert a['photo_url'] and a['photo_with_text'] is True and a['no_ai_suggestion'] is True
    assert b['photo_url'] is None and b['photo_with_text'] is False and b['no_ai_suggestion'] is False
    html = _web(reviewer).get(f'/exams/marking/?script={s.pk}').content.decode()
    assert 'Photo attached' in html and 'No AI suggestion' in html


def test_marking_page_renders_for_teacher_and_403_for_student(biology_full_exam, school_student,
                                                             teacher_same_school):
    _script(school_student, biology_full_exam)
    r = _web(teacher_same_school).get('/exams/marking/')
    assert r.status_code == 200
    html = r.content.decode()
    assert 'al-page-head' in html and 'markingQueue' in html
    assert _web(school_student).get('/exams/marking/').status_code == 403
    assert Client().get('/exams/marking/').status_code == 302


def test_photo_visible_only_to_owner_markers_and_staff(biology_full_exam, school_student, teacher_same_school,
                                                       reviewer):
    _a, s = _script(school_student, biology_full_exam, photo=True)
    row = WrittenAnswer.objects.get(session=s, part_label='(a)')
    assert written.can_view_photo(school_student, row)
    assert written.can_view_photo(teacher_same_school, row)
    assert written.can_view_photo(user('root@x.test', 'superadmin'), row)
    assert not written.can_view_photo(reviewer, row)   # a school script, not overdue
    assert written.can_view_photo(user('admin@a.test', 'admin', school_student.organization), row)
    assert not written.can_view_photo(user('teacher@b.test', 'teacher', org('School B')), row)
    assert not written.can_view_photo(user('peer@a.test', 'student', school_student.organization), row)
    # Fully marked: still visible to the teacher who marked it, not to another one.
    written_marking.confirm_all_ai(teacher_same_school, s)
    written_marking.confirm(teacher_same_school, row, marks=1)
    row = WrittenAnswer.objects.get(pk=row.pk)
    assert written.can_view_photo(teacher_same_school, row)
    assert not written.can_view_photo(user('teacher2@a.test', 'teacher', school_student.organization), row)
    # Photo access follows script access: once out of the marker's scope, both go.
    User.objects.filter(pk=school_student.pk).update(organization=None)
    teacher = User.objects.get(pk=teacher_same_school.pk)
    assert not written.can_view_photo(teacher, row)
    assert not written_marking.can_mark(teacher, s)


# ── Stuck AI sweep ─────────────────────────────────────────────────────

def test_sweep_marks_sessions_left_pending(biology_full_exam, solo_student, monkeypatch):
    _a, s = _script(solo_student, biology_full_exam, ai=None, stop=False)
    WrittenAnswer.objects.filter(session=s, selected=True, status=WrittenAnswer.STATUS_AWAITING_HUMAN).update(
        status=WrittenAnswer.STATUS_AWAITING_AI, ai_status=WrittenAnswer.AI_PENDING)
    seen = []
    # Eager queue: the task runs at once (as CELERY_TASK_ALWAYS_EAGER would).
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay',
                        lambda sid: seen.append(str(sid)) or tasks.mark_written_session_task(sid))
    tasks.sweep_full_exams_task()
    assert seen == []   # submitted just now: the queued task may still be running
    ExamSession.objects.filter(pk=s.pk).update(submitted_at=timezone.now() - timedelta(minutes=11))
    tasks.sweep_full_exams_task()
    assert seen == [str(s.pk)]
    assert not WrittenAnswer.objects.filter(session=s, ai_status=WrittenAnswer.AI_PENDING).exists()


def test_sweep_runs_inline_when_queue_is_down(biology_full_exam, solo_student, monkeypatch):
    _a, s = _script(solo_student, biology_full_exam, ai=None, stop=False)
    WrittenAnswer.objects.filter(session=s, selected=True, status=WrittenAnswer.STATUS_AWAITING_HUMAN).update(
        status=WrittenAnswer.STATUS_AWAITING_AI, ai_status=WrittenAnswer.AI_PENDING)
    ExamSession.objects.filter(pk=s.pk).update(submitted_at=timezone.now() - timedelta(minutes=11))

    def down(sid):
        raise ConnectionError('no broker')
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', down)
    assert written_marking.sweep_stuck_ai() == 1
    assert not WrittenAnswer.objects.filter(session=s, ai_status=WrittenAnswer.AI_PENDING).exists()


def test_attempt_final_at_finish_notifies(biology_full_exam, solo_student, django_capture_on_commit_callbacks):
    code_grant(solo_student)
    attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    sessions.submit(s1, ExamSession.REASON_TIME_UP)
    with django_capture_on_commit_callbacks(execute=True):
        attempt = full_exams.stop(solo_student, attempt)
    assert attempt.status == FullExamAttempt.STATUS_FINAL   # no written paper taken: nothing to mark
    notes = Notification.objects.filter(recipient=solo_student, notification_type='exam_result')
    assert notes.count() == 1
    assert 'have been marked' not in notes.get().message
    assert 'Your full exam result for' in notes.get().message and 'is ready' in notes.get().message


def test_reviewer_candidate_label_is_translated(biology_full_exam, solo_student, reviewer, monkeypatch):
    import django.utils.translation as tr
    attempt, s = _script(solo_student, biology_full_exam)
    code = str(s.pk)[:8].upper()
    assert written_marking.candidate_label(s, written_marking.TIER_REVIEWER) == f'Candidate {code}'
    monkeypatch.setattr(tr, 'gettext', lambda msg: msg.replace('Candidate', 'Kandidet'))
    assert written_marking.candidate_label(s, written_marking.TIER_REVIEWER) == f'Kandidet {code}'


@pytest.mark.parametrize('who, shown', [('orgless_teacher', False), ('school_teacher', True),
                                        ('reviewer', True), ('student', False)])
def test_mark_written_nav_only_for_markers(who, shown, school_a):
    people = {'orgless_teacher': lambda: user('t0@x.test', 'teacher'),
              'school_teacher': lambda: user('t1@a.test', 'teacher', school_a),
              'reviewer': lambda: user('r1@x.test', 'exam_reviewer'),
              'student': lambda: user('s1@a.test', 'student', school_a)}
    c = Client()
    c.force_login(people[who]())
    html = c.get('/dashboard/').content.decode()
    assert ('href="/exams/marking/"' in html) is shown



def test_marking_settings_and_throttle():
    from pathlib import Path

    from django.conf import settings as dj

    from utils.throttling import MarkingThrottle
    assert dj.FULL_EXAM_SCHOOL_MARKING_DAYS == 7
    # dev/test settings empty the rates dict, so read production's from base.py itself
    base = (Path(dj.BASE_DIR) / 'config' / 'settings' / 'base.py').read_text(encoding='utf-8')
    assert f"'{MarkingThrottle.scope}': '120/min'" in base
    assert "FULL_EXAM_SCHOOL_MARKING_DAYS = env.int('FULL_EXAM_SCHOOL_MARKING_DAYS', default=7)" in base


def test_independent_workspace_without_policy_is_not_a_school(biology_full_exam, reviewer):
    from apps.accounts.models import Organization
    ws = Organization.objects.create(name='Tutor workspace', slug='tutor-ws', institution_type='independent')
    cand = user('pupil@ws.test', 'student', ws)
    tutor = user('tutor@ws.test', 'teacher', ws)
    _a, s = _script(cand, biology_full_exam)
    assert _ids(written_marking.markable_sessions(reviewer)) == [str(s.pk)]
    assert _ids(written_marking.markable_sessions(tutor)) == []


# ── Review fixes ───────────────────────────────────────────────────────

def test_marker_sitting_the_same_exam_cannot_open_its_scripts(biology_full_exam, school_student,
                                                             teacher_same_school):
    _a, s = _script(school_student, biology_full_exam)
    row = _pending_rows(s)[0]
    code_grant(teacher_same_school)
    t_attempt, t_s1, _r = full_exams.start(teacher_same_school, biology_full_exam)   # paper 1 running
    assert _ids(written_marking.markable_sessions(teacher_same_school)) == []
    c = _api(teacher_same_school)
    assert c.get(f'{API}marking/{s.pk}/').status_code == 404
    assert [x['id'] for x in c.get(f'{API}marking/').json()['results']] == []
    assert c.post(f'{API}marking/answers/{row.pk}/confirm/', {}, format='json').status_code == 404
    assert c.post(f'{API}marking/{s.pk}/confirm-all/', {}, format='json').status_code == 404
    assert _web(teacher_same_school).get(f'/exams/marking/?script={s.pk}').status_code == 404
    sessions.submit(t_s1, ExamSession.REASON_TIME_UP)
    assert c.get(f'{API}marking/{s.pk}/').status_code == 404   # paper 2 not yet sat: attempt still running
    full_exams.stop(teacher_same_school, FullExamAttempt.objects.get(pk=t_attempt.pk))
    assert _ids(written_marking.markable_sessions(teacher_same_school)) == [str(s.pk)]
    assert c.get(f'{API}marking/{s.pk}/').status_code == 200


def test_marker_with_open_sitting_on_the_paper_cannot_see_it(biology_full_exam, solo_student, reviewer):
    _a, s = _script(solo_student, biology_full_exam)
    own = ExamSession.objects.create(user=reviewer, mode='exam', kind=ExamSession.KIND_WRITTEN,
                                     exam_type='WASSCE', subject='Biology', paper=s.paper,
                                     started_at=timezone.now(), status=ExamSession.STATUS_ACTIVE)
    assert _ids(written_marking.markable_sessions(reviewer)) == []
    ExamSession.objects.filter(pk=own.pk).update(status=ExamSession.STATUS_SUBMITTED)
    assert _ids(written_marking.markable_sessions(reviewer)) == [str(s.pk)]


def test_reviewer_cannot_browse_finished_scripts(biology_full_exam, solo_student, reviewer):
    _a, s = _script(solo_student, biology_full_exam)
    written_marking.confirm_all_ai(reviewer, s)
    other = user('rev3@x.test', 'exam_reviewer')
    assert _api(other).get(f'{API}marking/{s.pk}/').status_code == 404
    assert _api(reviewer).get(f'{API}marking/{s.pk}/').status_code == 200   # marked it


def test_changing_a_human_mark_needs_a_new_comment(biology_full_exam, solo_student, reviewer):
    _a, s = _script(solo_student, biology_full_exam)
    row = _pending_rows(s)[0]   # AI 1 of 2
    row = written_marking.confirm(reviewer, row, marks=2, comment='Both points made.')
    with pytest.raises(written_marking.MarkingError) as e:
        written_marking.confirm(reviewer, row, marks=Decimal('1.5'))
    assert e.value.code == 'comment_required'
    with pytest.raises(written_marking.MarkingError) as e:   # back to the AI mark is still a change
        written_marking.confirm(reviewer, row)
    assert e.value.code == 'comment_required'
    row = written_marking.confirm(reviewer, row, marks=2)   # same mark again: earlier reason kept
    assert row.marker_comment == 'Both points made.'
    row = written_marking.confirm(reviewer, row, marks=Decimal('1.5'), comment='Second point vague.')
    log = AuditLog.objects.filter(action='WRITTEN_MARK_CONFIRM', resource_id=str(row.pk)).order_by('-chain_seq')[0]
    assert log.request_data['before']['comment'] == 'Both points made.'
    assert log.request_data['after']['comment'] == 'Second point vague.'


def test_reviewer_json_has_no_candidate_name_or_email(biology_full_exam, solo_student, reviewer):
    User.objects.filter(pk=solo_student.pk).update(first_name='Aminata', last_name='Kamara')
    _a, s = _script(solo_student, biology_full_exam)
    c = _api(reviewer)
    for r in (c.get(f'{API}marking/'), c.get(f'{API}marking/{s.pk}/')):
        text = r.content.decode()
        assert r.status_code == 200
        assert 'Aminata' not in text and 'Kamara' not in text and solo_student.email not in text


def test_confirm_all_by_other_school_and_unselected_row_are_404(biology_full_exam, school_student,
                                                               teacher_same_school):
    _a, s = _script(school_student, biology_full_exam)
    other = _api(user('teacher@b.test', 'teacher', org('School B')))
    assert other.post(f'{API}marking/{s.pk}/confirm-all/', {}, format='json').status_code == 404
    unselected = WrittenAnswer.objects.filter(session=s, selected=False).first()
    r = _api(teacher_same_school).post(f'{API}marking/answers/{unselected.pk}/confirm/', {'marks': 1},
                                       format='json')
    assert r.status_code == 404
    r = _api(teacher_same_school).post(f'{API}marking/{s.pk}/confirm-all/', {}, format='json')
    assert r.status_code == 200 and r['Cache-Control'] == 'private, no-store'
