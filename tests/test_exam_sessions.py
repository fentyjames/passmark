"""Server-side exam sittings (apps/exambank/services/sessions.py), the exam
catalogue, durations, the `exams` settings section and honest answer labels.
Clock: sessions._now is monkeypatched; nothing here trusts a client time."""
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.core import runtime_config
from apps.exambank.models import (ExamAttemptItem, ExamDuration, ExamPaper, ExamPracticeAttempt, ExamQuestion,
                                  ExamSession)
from apps.exambank.services import catalog, durations, practice, sessions

from .exambank_helpers import bank_question, exam_env, org, user  # noqa: F401 (fixture)

API = '/api/v1/exam-bank/'
T0 = timezone.now().replace(microsecond=0)


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def clock(monkeypatch):
    c = SimpleNamespace(now=T0)
    monkeypatch.setattr(sessions, '_now', lambda: c.now)
    return c


def paper_q(paper, n, *, organization=None, status=ExamQuestion.STATUS_PUBLISHED, answer_status='unverified',
            year=2019, label='Paper 1', subject='Mathematics'):
    q = bank_question(f'Paper item {n} {organization or ""} {year}', organization=organization, status=status,
                      year=year, subject=subject)
    ExamQuestion.objects.filter(pk=q.pk).update(paper=paper, question_number=n, paper_label=label,
                                                answer_status=answer_status)
    q.refresh_from_db()
    return q


@pytest.fixture
def world(db):
    a, b = org('School A'), org('School B')
    paper = ExamPaper.objects.create(exam_type='WASSCE', subject='Mathematics', year=2019, paper_label='Paper 1')
    qs = [paper_q(paper, n, answer_status='verified' if n == 1 else 'unverified') for n in (3, 1, 5, 2, 4)]
    paper_q(paper, 6, status=ExamQuestion.STATUS_DRAFT)
    b_paper = ExamPaper.objects.create(organization=b, exam_type='WASSCE', subject='Mathematics', year=2020,
                                       paper_label='Paper 1')
    paper_q(b_paper, 1, organization=b, year=2020)
    bank_question('Draft only zoology', subject='Zoology Test', status=ExamQuestion.STATUS_DRAFT)
    return SimpleNamespace(a=a, b=b, paper=paper, qs=sorted(qs, key=lambda q: q.question_number),
                           student=user('s@a.test', 'student', a), classmate=user('c@a.test', 'student', a),
                           outsider=user('s@b.test', 'student', b), teacher=user('t@a.test', 'teacher', a))


def api(u=None):
    c = APIClient()
    if u is not None:
        c.force_authenticate(u)
    return c


def start(u, **body):
    data = {'mode': 'exam', 'kind': 'paper', 'exam_type': 'WASSCE', 'subject': 'Mathematics', 'year': 2019,
            'paper_label': 'Paper 1'}
    data.update(body)
    return api(u).post(API + 'sessions/', data, format='json')


def right_index(q):
    return next(i for i, o in enumerate(q.options) if o['is_correct'])


def shown_index(d, q, right=True):
    """Index of q's right (or a wrong) option as this sitting shows it: every
    sitting has its own option order (security hardening 2026-11-13)."""
    opts = next(i['options'] for i in d['items'] if i['key'] == f'xb-{q.pk}')
    good = opts.index(q.options[right_index(q)]['text'])
    return good if right else (good + 1) % len(opts)


# ── Catalogue ──────────────────────────────────────────────────────────

def _subject(cat, exam_type, name):
    for e in cat:
        if e['exam_type'] == exam_type:
            return next((s for s in e['subjects'] if s['subject'] == name), None)
    return None


@pytest.mark.django_db
def test_catalog_lists_only_published_in_scope_entries(world):
    anon = api().get(API + 'catalog/').json()['exam_types']
    maths = _subject(anon, 'WASSCE', 'Mathematics')
    assert maths['published'] == 5 and [y['year'] for y in maths['years']] == [2019]
    assert maths['years'][0]['papers'] == [{'paper_label': 'Paper 1', 'published': 5,
                                            'paper_id': str(world.paper.pk)}]
    assert _subject(anon, 'WASSCE', 'Zoology Test') is None             # drafts only: not listed
    physics = _subject(anon, 'WASSCE', 'Physics')                        # built-in set only
    assert physics and physics['mock_only'] and physics['published'] == 0 and physics['years'] == []

    mine = catalog.catalog(world.student)
    assert [y['year'] for y in _subject(mine, 'WASSCE', 'Mathematics')['years']] == [2019]
    theirs = catalog.catalog(world.outsider)
    m = _subject(theirs, 'WASSCE', 'Mathematics')
    assert [y['year'] for y in m['years']] == [2020, 2019] and m['published'] == 6
    junior = user('j@a.test', 'student', world.a, class_level='JSS1')
    flags = {e['exam_type']: e['allowed'] for e in catalog.catalog(junior)}
    assert flags['WASSCE'] is False and flags['BECE'] is True


# ── Starting, reading, keys ────────────────────────────────────────────

@pytest.mark.django_db
def test_exam_mode_hides_keys_uses_server_time_and_question_order(world, clock):
    r = start(world.student)
    assert r.status_code == 201, r.content
    d = r.json()
    assert [i['key'] for i in d['items']] == [f'xb-{q.pk}' for q in world.qs]     # printed order, no draft
    for item in d['items']:
        assert not {'correct_index', 'explanation', 'answer_basis', 'is_correct'} & set(item)
    assert d['duration_basis'] == 'estimated' and d['duration_seconds'] == 5 * 72
    assert 'Estimated' in d['duration_label'] and d['is_complete_paper'] is False
    assert d['remaining_seconds'] == 360 and d['warn_minutes'] == [30, 10, 5]
    s = ExamSession.objects.get()
    # School A has no exam policy row -> institution_default 'unlimited' (access slice).
    assert s.deadline_at - s.started_at == timedelta(seconds=360) and s.entitlement_source == 'institution'
    assert s.user == world.student and s.organization == world.a and s.paper == world.paper


@pytest.mark.django_db
def test_items_are_frozen_when_the_bank_changes(world, clock):
    sid = start(world.student).json()['id']
    paper_q(world.paper, 7)                                         # published after the start
    ExamQuestion.objects.filter(pk=world.qs[0].pk).update(stem='Edited later')
    d = api(world.student).get(API + f'sessions/{sid}/').json()
    assert len(d['items']) == 5 and d['items'][0]['question'] != 'Edited later'


@pytest.mark.django_db
def test_practice_mode_gives_feedback_only_for_answered_questions(world, clock):
    r = start(world.student, mode='practice', kind='set', source='past', count=5)
    assert r.status_code == 201, r.content
    d = r.json()
    assert d['deadline_at'] is None and d['entitlement_source'] == 'practice'
    key = d['items'][0]['key']
    d = api(world.student).patch(API + f"sessions/{d['id']}/answers/", {'answers': {key: 0}}, format='json').json()
    first, rest = d['items'][0], d['items'][1:]
    assert 'correct_index' in first and first['answer_basis'] and 'is_correct' in first
    assert all('correct_index' not in i for i in rest)


# ── Answers, submission, scoring ───────────────────────────────────────

@pytest.mark.django_db
def test_save_submit_score_attempt_audit_and_idempotency(world, clock):
    c = api(world.student)
    d0 = start(world.student).json()
    sid = d0['id']
    q1, q2, q3, q4, _q5 = world.qs
    answers = {f'xb-{q1.pk}': shown_index(d0, q1), f'xb-{q2.pk}': shown_index(d0, q2),
               f'xb-{q3.pk}': shown_index(d0, q3), f'xb-{q4.pk}': shown_index(d0, q4, right=False)}
    r = c.patch(API + f'sessions/{sid}/answers/', {'answers': answers}, format='json')
    assert r.status_code == 200 and r.json()['answered'] == 4
    bad = c.patch(API + f'sessions/{sid}/answers/', {'answers': {'xb-forged': 0}}, format='json')
    assert bad.status_code == 400 and bad.json()['error_type'] == 'invalid_answers'
    clock.now = T0 + timedelta(seconds=100)
    d = c.post(API + f'sessions/{sid}/submit/').json()
    assert d['status'] == 'submitted' and d['result']['correct'] == 3 and d['result']['percentage'] == 60.0
    assert d['result']['submit_reason'] == 'candidate' and d['result']['time_used_seconds'] == 100
    by_key = {i['key']: i for i in d['items']}
    assert by_key[f'xb-{q1.pk}']['answer_verified'] and 'Verified answer' in by_key[f'xb-{q1.pk}']['answer_basis']
    assert 'not yet verified' in by_key[f'xb-{q2.pk}']['answer_basis']

    a = ExamPracticeAttempt.objects.get()
    assert (a.student, a.mode, a.total, a.answered, a.correct, a.timed_out) == (world.student, 'exam', 5, 4, 3, False)
    assert a.time_used_seconds == 100 and ExamSession.objects.get().attempt == a
    items = list(ExamAttemptItem.objects.filter(attempt=a))
    assert len(items) == 5 and all(i.question_id for i in items)
    assert items[0].question_text == q1.stem and items[0].chosen_answer == q1.options[right_index(q1)]['text']
    assert AuditLog.objects.filter(action='EXAM_SUBMIT', resource_id=sid).count() == 1

    again = c.post(API + f'sessions/{sid}/submit/')
    assert again.status_code == 200 and again.json()['result']['correct'] == 3
    assert ExamPracticeAttempt.objects.count() == 1 and AuditLog.objects.filter(action='EXAM_SUBMIT').count() == 1
    late = c.patch(API + f'sessions/{sid}/answers/', {'answers': {f'xb-{q1.pk}': 0}}, format='json')
    assert late.status_code == 409 and late.json()['error_type'] == 'session_closed'


@pytest.mark.django_db
def test_candidate_needs_twenty_percent(world, clock):
    sid = start(world.student).json()['id']
    r = api(world.student).post(API + f'sessions/{sid}/submit/')
    assert r.status_code == 400 and r.json()['error_type'] == 'too_few_answers'
    assert ExamSession.objects.get().status == 'active'


# ── Server clock ───────────────────────────────────────────────────────

@pytest.mark.django_db
def test_deadline_is_enforced_by_the_server(world, clock):
    c = api(world.student)
    d0 = start(world.student).json()
    sid = d0['id']
    q = world.qs[0]
    clock.now = T0 + timedelta(seconds=360 + 10)                    # inside the network grace
    assert c.patch(API + f'sessions/{sid}/answers/', {'answers': {f'xb-{q.pk}': shown_index(d0, q)}},
                   format='json').status_code == 200
    clock.now = T0 + timedelta(seconds=360 + 21)                    # past deadline + grace
    r = c.patch(API + f'sessions/{sid}/answers/', {'answers': {f'xb-{q.pk}': 0}}, format='json')
    assert r.status_code == 409 and r.json()['error_type'] == 'time_up'
    assert r.json()['session']['result']['submit_reason'] == 'time_up'
    s = ExamSession.objects.get()
    assert s.status == 'submitted' and s.correct == 1                # the in-grace answer counted
    assert s.attempt.timed_out is True and s.attempt.time_used_seconds == 360


@pytest.mark.django_db
def test_reading_after_the_deadline_submits_with_time_up(world, clock):
    sid = start(world.student).json()['id']
    clock.now = T0 + timedelta(hours=2)
    d = api(world.student).get(API + f'sessions/{sid}/').json()
    assert d['status'] == 'submitted' and d['result']['submit_reason'] == 'time_up' and d['remaining_seconds'] == 0
    assert 'correct_index' in d['items'][0]                          # keys only after submission


@pytest.mark.django_db
def test_sweep_submits_overdue_exams(world, clock):
    start(world.student)
    clock.now = T0 + timedelta(minutes=30)
    assert sessions.expire_due() == {'submitted': 1, 'abandoned': 0}
    assert ExamSession.objects.get().submit_reason == 'time_up'
    assert sessions.expire_due()['submitted'] == 0


# ── Ownership, single active exam, level ───────────────────────────────

@pytest.mark.django_db
def test_other_peoples_sessions_are_404(world, clock):
    sid = start(world.student).json()['id']
    other = api(world.classmate)
    assert other.get(API + f'sessions/{sid}/').status_code == 404
    assert other.patch(API + f'sessions/{sid}/answers/', {'answers': {}}, format='json').status_code == 404
    assert other.post(API + f'sessions/{sid}/submit/').status_code == 404
    assert api().get(API + f'sessions/{sid}/').status_code in (401, 403)
    assert api().post(API + 'sessions/', {'mode': 'exam'}, format='json').status_code in (401, 403)
    assert ExamSession.objects.get().status == 'active'


@pytest.mark.django_db
def test_one_active_exam_per_user_resumes(world, clock):
    first = start(world.student).json()['id']
    again = start(world.student, kind='set', count=10)
    assert again.status_code == 200 and again.json()['resumed'] and again.json()['id'] == first
    practice_run = start(world.student, mode='practice', kind='set', count=5)
    assert practice_run.status_code == 201
    listed = api(world.student).get(API + 'sessions/').json()['results']
    assert {r['mode'] for r in listed} == {'exam', 'practice'}
    with pytest.raises(IntegrityError), transaction.atomic():
        s = ExamSession.objects.get(pk=first)
        s.pk = uuid.uuid4()
        s._state.adding = True
        s.save(force_insert=True)                                    # DB constraint backs the rule


@pytest.mark.django_db
def test_level_rule_still_applies(world, clock):
    junior = user('j@a.test', 'student', world.a, class_level='JSS1')
    r = start(junior)
    assert r.status_code == 403 and r.json()['error_type'] == 'tier_not_for_level'
    assert start(world.teacher).json()['entitlement_source'] == 'staff'


# ── Durations ──────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_duration_resolution_rules(world):
    est = durations.resolve('WASSCE', 'Mathematics', 'Paper 1', 5, whole_paper=True)
    assert (est.basis, est.seconds) == ('estimated', 360)
    assert durations.resolve('WASSCE', 'Mathematics', '', 2).seconds == 300           # min_minutes floor
    with pytest.raises(IntegrityError), transaction.atomic():
        ExamDuration.objects.create(exam_type='WASSCE', subject='Mathematics', minutes=90, basis='official')
    rec = ExamDuration.objects.create(exam_type='WASSCE', subject='Mathematics', minutes=50, question_count=5,
                                      basis='recommended')
    assert durations.resolve('WASSCE', 'Mathematics', 'Paper 1', 5).basis == 'estimated'   # not approved yet
    ExamDuration.objects.filter(pk=rec.pk).update(approved_at=timezone.now())
    d = durations.resolve('WASSCE', 'mathematics', 'Paper 1', 5, whole_paper=True)
    assert (d.basis, d.seconds) == ('recommended', 3000) and 'not an official' in d.label
    ExamDuration.objects.create(exam_type='WASSCE', subject='Mathematics', paper_label='Paper 1', minutes=60,
                                question_count=5, basis='official', source='Rubric printed on the 2019 paper',
                                approved_at=timezone.now())
    full = durations.resolve('WASSCE', 'Mathematics', 'Paper 1', 5, whole_paper=True)
    assert (full.basis, full.seconds, full.is_complete_paper) == ('official', 3600, True)
    assert 'Official WASSCE time' in full.label
    assert durations.resolve('WASSCE', 'Mathematics', 'Paper 1', 5).is_complete_paper is False  # a random set
    short = durations.resolve('WASSCE', 'Mathematics', 'Paper 1', 3, whole_paper=True)
    assert (short.seconds, short.is_complete_paper) == (2160, False) and 'pro-rated' in short.label
    ExamDuration.objects.create(exam_type='BECE', subject='Science', minutes=45, basis='recommended',
                                approved_at=timezone.now())                       # no question_count
    assert durations.resolve('BECE', 'Science', '', 10).basis == 'estimated'
    assert durations.resolve('BECE', 'Science', '', 10, whole_paper=True).seconds == 2700


@pytest.mark.django_db
def test_complete_paper_flag_on_a_session(world, clock):
    ExamDuration.objects.create(exam_type='WASSCE', subject='Mathematics', paper_label='Paper 1', minutes=60,
                                question_count=5, basis='official', source='Paper rubric',
                                approved_at=timezone.now())
    d = start(world.student).json()
    assert d['is_complete_paper'] is True and d['duration_basis'] == 'official' and d['duration_seconds'] == 3600


# ── Settings, labels, old endpoint ─────────────────────────────────────

@pytest.mark.django_db
def test_exams_settings_section():
    cfg = runtime_config.exams()
    assert cfg['visitor_free_exams'] == 1 and cfg['warn_minutes_list'] == [30, 10, 5]
    assert cfg['recommended_seconds_per_question'] == {
        'WASSCE': 72, 'BECE': 60, 'NPSE': 60, 'JAMB': 45, 'NECO': 60, 'CUSTOM': 60,
    }
    assert 'exams' in runtime_config.SYSTEM_CONFIG_SECTIONS
    cleaned = runtime_config.validate('exams', {'warn_minutes': '5, 30,10', 'exam_price': '12.5',
                                                'exam_currency': 'sle'})
    assert cleaned == {'warn_minutes': '30,10,5', 'exam_price': '12.50', 'exam_currency': 'SLE'}
    for bad in ({'exam_price': '-1'}, {'exam_price': '1.234'}, {'warn_minutes': 'soon'},
                {'grace_seconds': 999}, {'visitor_verification': 'fax'}):
        with pytest.raises(ValidationError):
            runtime_config.validate('exams', bad)


def test_answer_basis_is_honest_about_verification():
    def q(origin='past_paper', status='unverified', source=''):
        return SimpleNamespace(origin=origin, answer_status=status, answer_source=source,
                               is_authentic=origin in ExamQuestion.AUTHENTIC_ORIGINS)
    assert 'not yet verified by a subject specialist' in practice.answer_basis(q())
    assert 'checked' not in practice.answer_basis(q())
    assert practice.answer_basis(q(status='verified')).startswith('Verified answer')
    assert 'not yet verified' in practice.answer_basis(q(source='paper_key'))
    ai = practice.answer_basis(q(origin='ai_generated'))
    assert ai.startswith('AI-generated') and 'not yet verified' in ai
    assert 'Not an official WAEC answer' in practice.answer_basis(q(status='verified'))


@pytest.mark.django_db
def test_old_attempts_endpoint_ignores_client_timed_out(world):
    body = {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 5, 'paper': '0000beef', 'source': 'past',
            'client_id': 'old-1', 'answers': [], 'timed_out': True, 'elapsed': 9}
    r = api(world.student).post(API + 'attempts/', body, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'too_few_answers'


# ── Duration preview and catalogue topics (UI support) ─────────────────

@pytest.mark.django_db
def test_duration_preview_matches_what_start_gives(world, clock):
    ExamDuration.objects.create(exam_type='WASSCE', subject='Mathematics', paper_label='Paper 1', minutes=90,
                                question_count=5, basis='recommended', approved_at=T0, is_active=True)
    q = {'kind': 'paper', 'exam_type': 'WASSCE', 'subject': 'Mathematics', 'year': 2019, 'paper_label': 'Paper 1'}
    p = api().get(API + 'durations/preview/', q)          # anonymous is allowed
    assert p.status_code == 200, p.content
    body = p.json()
    assert set(body) >= {'duration_seconds', 'minutes', 'duration_basis', 'duration_label', 'is_complete_paper'}
    real = start(world.student).json()
    assert body['duration_seconds'] == real['duration_seconds'] == 90 * 60
    assert body['duration_basis'] == real['duration_basis'] == 'recommended'
    assert body['is_complete_paper'] is real['is_complete_paper'] is True
    assert body['minutes'] == 90 and body['question_count'] == 5


@pytest.mark.django_db
def test_duration_preview_estimates_a_practice_set_and_rejects_nonsense(world):
    r = api().get(API + 'durations/preview/', {'exam_type': 'WASSCE', 'subject': 'Mathematics', 'count': 10})
    assert r.status_code == 200 and r.json()['duration_basis'] == 'estimated'
    assert r.json()['is_complete_paper'] is False
    assert api().get(API + 'durations/preview/', {'exam_type': 'XXX', 'subject': 'Mathematics'}).status_code == 400
    assert api().get(API + 'durations/preview/', {'kind': 'paper', 'exam_type': 'WASSCE',
                                                  'subject': 'Mathematics'}).status_code == 400


@pytest.mark.django_db
def test_catalog_subjects_carry_topic_names(world):
    maths = _subject(api().get(API + 'catalog/').json()['exam_types'], 'WASSCE', 'Mathematics')
    assert 'Algebraic Processes' in maths['topics']
    assert maths['topics'] == sorted(maths['topics'], key=str.lower)
    physics = _subject(catalog.catalog(None), 'WASSCE', 'Physics')
    assert isinstance(physics['topics'], list)


# ── Original paper links on closed sittings (services/paper_viewer.py) ──

@pytest.fixture
def viewable(world, exam_env):
    from django.core.files.base import ContentFile

    from .exambank_helpers import make_pdf
    p = world.paper
    p.rights_confirmed, p.file_ext, p.page_count = True, 'pdf', 1
    p.file.save('p.pdf', ContentFile(make_pdf(['Paper one'])), save=True)
    return world


def _submitted(w):
    c = api(w.student)
    d0 = start(w.student).json()
    q1 = w.qs[0]
    c.patch(API + f"sessions/{d0['id']}/answers/", {'answers': {f'xb-{q1.pk}': shown_index(d0, q1)}}, format='json')
    return d0, c.post(API + f"sessions/{d0['id']}/submit/").json()


def test_paper_id_hidden_while_active(viewable, clock):
    d0 = start(viewable.student).json()
    assert d0['items'] and all(i['paper_id'] is None for i in d0['items'])


def test_paper_id_after_submit(viewable, clock):
    _d0, d = _submitted(viewable)
    assert d['status'] == 'submitted'
    assert {i['paper_id'] for i in d['items']} == {str(viewable.paper.pk)}


def test_paper_id_none_without_rights(viewable, clock):
    ExamPaper.objects.filter(pk=viewable.paper.pk).update(rights_confirmed=False)
    _d0, d = _submitted(viewable)
    assert all(i['paper_id'] is None for i in d['items'])


def test_item_without_question_has_no_paper(viewable, clock):
    d0, _d = _submitted(viewable)
    s = ExamSession.objects.get(pk=d0['id'])
    s.items[0]['question_id'] = None
    s.save(update_fields=['items'])
    out = sessions.state(s)
    assert out['items'][0]['paper_id'] is None
    assert out['items'][1]['paper_id'] == str(viewable.paper.pk)


def test_years_listed(viewable, clock):
    _d0, d = _submitted(viewable)
    assert d['years'] == [2019]


def test_year_label_single_year(viewable, clock):
    _d0, d = _submitted(viewable)
    assert d['year_label'] == 2019


def test_year_label_none_for_mixed_years(viewable, clock):
    d0, _d = _submitted(viewable)
    s = ExamSession.objects.get(pk=d0['id'])
    s.year = None
    s.items[0]['year'] = 2015
    s.save(update_fields=['year', 'items'])
    assert sessions.state(s)['year_label'] is None
