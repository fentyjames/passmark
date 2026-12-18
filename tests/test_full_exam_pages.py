"""Candidate pages of a full exam: the hall's Full exams section, the attempt
page between papers, and the written answer runner."""
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from rest_framework.test import APIClient

from apps.exambank import tasks
from apps.exambank.models import ExamSession, FullExamAttempt
from apps.exambank.services import full_exams, sessions

from .full_exam_helpers import biology_full_exam, code_grant, solo_student  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db

ROOT = Path(settings.BASE_DIR)
API = '/api/v1/exam-bank/'
STOP_TEXT = "Papers you don't take will show as Not taken and you won't get an overall grade."


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    cache.clear()
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', lambda sid: None)
    yield
    cache.clear()


@pytest.fixture
def commit(django_capture_on_commit_callbacks):
    def run(fn, *args, **kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            return fn(*args, **kwargs)
    return run


def _web(u):
    c = Client()
    c.force_login(u)
    return c


def _api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _html(r):
    return r.content.decode('utf-8')


def _after_objective(student, fe, commit):
    code_grant(student, attempts=1)
    attempt, s1, _r = full_exams.start(student, fe)
    commit(sessions.submit, s1, ExamSession.REASON_TIME_UP)
    return FullExamAttempt.objects.get(pk=attempt.pk), s1


# ── hall ───────────────────────────────────────────────────────────────

def test_hall_lists_published_full_exam_for_paying_student(biology_full_exam, solo_student):
    code_grant(solo_student)
    r = _web(solo_student).get('/exams/practice/')
    assert r.status_code == 200
    html = _html(r)
    assert 'data-testid="xh-full-exams"' in html
    assert biology_full_exam.title in html
    assert 'Objective' in html and 'Alternative to Practical' in html
    cat = _api(solo_student).get(f'{API}full-exams/catalog/').json()['results']
    assert [e['title'] for e in cat] == [biology_full_exam.title]


def test_hall_hides_unpublished_full_exam(biology_full_exam, solo_student):
    biology_full_exam.is_published = False
    biology_full_exam.save(update_fields=['is_published'])
    html = _html(_web(solo_student).get('/exams/practice/'))
    assert biology_full_exam.title not in html


def test_hall_shows_whole_marks_without_decimals(biology_full_exam, solo_student):
    html = _html(_web(solo_student).get('/exams/practice/'))
    assert '24 marks' in html and '4 marks' in html
    assert '.00 marks' not in html


# ── attempt page ───────────────────────────────────────────────────────

def test_attempt_page_shows_continue_and_stop_after_objective(biology_full_exam, solo_student, commit):
    attempt, _s1 = _after_objective(solo_student, biology_full_exam, commit)
    r = _web(solo_student).get(reverse('exam-full-attempt', args=[attempt.pk]))
    assert r.status_code == 200
    html = _html(r)
    assert 'Continue to Paper 2 (Essay / Theory)' in html
    assert 'Stop here' in html
    assert STOP_TEXT in html.replace('&#x27;', "'").replace('&#39;', "'")
    assert '<h1 class="al-page-head__title' in html


def test_attempt_page_is_owner_only_and_needs_login(biology_full_exam, solo_student, commit):
    from .exambank_helpers import user
    attempt, _s1 = _after_objective(solo_student, biology_full_exam, commit)
    url = reverse('exam-full-attempt', args=[attempt.pk])
    other = user('other@x.test', 'student')
    assert _web(other).get(url).status_code == 404
    anon = Client().get(url)
    assert anon.status_code == 302 and '/login' in anon['Location']


def test_written_runner_has_no_marking_scheme_in_html(biology_full_exam, solo_student, commit):
    attempt, _s1 = _after_objective(solo_student, biology_full_exam, commit)
    s2 = full_exams.start_next(solo_student, attempt)
    html = _html(_web(solo_student).get(reverse('exam-full-attempt', args=[attempt.pk])))
    runner = (ROOT / 'templates' / 'exams' / '_written_runner.html').read_text(encoding='utf-8')
    js = (ROOT / 'static' / 'js' / 'exams' / 'full-exam.js').read_text(encoding='utf-8')
    for blob in (html, runner, js):
        assert 'Two points.' not in blob and 'Model answer.' not in blob
        assert 'marking_scheme' not in blob and 'model_answer' not in blob
    assert 'writtenRunner' in html
    assert str(s2.pk) in html


# ── hooks into the existing runner ─────────────────────────────────────

def test_session_state_links_objective_sitting_to_attempt(biology_full_exam, solo_student):
    code_grant(solo_student)
    attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    st = _api(solo_student).get(f'{API}sessions/{s1.pk}/').json()
    assert st['full_exam_attempt_id'] == str(attempt.pk)
    assert st['kind'] == ExamSession.KIND_PAPER


def test_standard_session_state_has_no_attempt(solo_student):
    from .exambank_helpers import bank_question
    code_grant(solo_student)
    for n in range(3):
        bank_question(f'Standalone item {n}', subject='Biology', year=2024)
    s, _r = sessions.start(solo_student, sessions.SessionSpec('WASSCE', 'Biology', count=3), 'exam')
    st = _api(solo_student).get(f'{API}sessions/{s.pk}/').json()
    assert st['full_exam_attempt_id'] is None


def test_written_submit_with_no_answers_says_write_one(biology_full_exam, solo_student, commit):
    attempt, _s1 = _after_objective(solo_student, biology_full_exam, commit)
    s2 = full_exams.start_next(solo_student, attempt)
    r = _api(solo_student).post(f'{API}sessions/{s2.pk}/submit/')
    assert r.status_code == 400
    body = r.json()
    assert body['error_type'] == 'too_few_answers'
    assert body['detail'] == 'Write at least one answer before submitting.'


def test_objective_submit_with_no_answers_keeps_20_percent_message(biology_full_exam, solo_student):
    code_grant(solo_student)
    _attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    r = _api(solo_student).post(f'{API}sessions/{s1.pk}/submit/')
    assert r.status_code == 400
    assert '20%' in r.json()['detail']


# ── front-end rules ────────────────────────────────────────────────────

def test_full_exam_script_loads_before_alpine():
    base = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
    assert base.index('/static/js/exams/full-exam.js?v=') < base.index('/static/vendor/alpinejs-')


def test_no_raw_fetch_formdata_in_full_exam_js():
    js = (ROOT / 'static' / 'js' / 'exams' / 'full-exam.js').read_text(encoding='utf-8')
    assert 'new XMLHttpRequest' not in js
    pattern = re.compile(r'(?<![\w.])fetch\(\s*[^;]*?body:\s*(?:fd|form|formData|this\._body\(\)|new FormData)', re.S)
    assert not pattern.search(js)
    assert 'FormData' in js and 'Auth.apiFetch' in js
    assert 'localStorage' not in js and 'Bearer' not in js


@pytest.mark.parametrize('path', ['/exams/practice/'])
def test_pages_have_no_afrilumen(path, biology_full_exam, solo_student, commit):
    html = _html(_web(solo_student).get(path))
    assert 'afrilumen' not in html.lower() and 'Offline-First' not in html
    attempt, _s1 = _after_objective(solo_student, biology_full_exam, commit)
    html = _html(_web(solo_student).get(reverse('exam-full-attempt', args=[attempt.pk])))
    assert 'afrilumen' not in html.lower() and 'Offline-First' not in html
    for rel in ('templates/exams/full_exam.html', 'templates/exams/_written_runner.html',
                'static/js/exams/full-exam.js'):
        assert 'afrilumen' not in (ROOT / rel).read_text(encoding='utf-8').lower()


def test_submit_refuses_while_answers_are_unsaved():
    """String-level check (there is no JS test runner): a written paper cannot be reopened, so
    doSubmit must stop when a save did not land, and saves must queue, not drop."""
    js = (ROOT / 'static' / 'js' / 'exams' / 'full-exam.js').read_text(encoding='utf-8')
    body = js[js.index('async doSubmit('):]
    assert body.index('await this.flush()') < body.index('if (unsaved())') < body.index("/submit/")
    assert 'flushAgain' not in js and 'flushing' not in js, 'flush must wait for the save in flight'
    assert 'chain = chain.then' in js
    assert "addEventListener('online'" in js and 'setInterval' in js
    assert 'keepalive' in js and 'beforeunload' in js
    t = js[js.index('async timeUp()'):js.index('// ── Writing')]
    assert 'await this.flush()' in t


def test_autosave_retries_only_transient_failures():
    """String-level pins: the timer and `online` retry only when retryOk (set false after a
    refused 4xx save), a refused save is shown once, and text left in an unchosen question
    does not block submit."""
    js = (ROOT / 'static' / 'js' / 'exams' / 'full-exam.js').read_text(encoding='utf-8')
    assert js.count('if (retryOk && anyDirty()') == 2
    assert 'st >= 500 || st === 429' in js
    assert 'warnOnce' in js and 'if (shownErr === code) return;' in js
    assert 'comp.keyChosen(k)' in js
    assert 'opts.body.length < 60000' in js


def test_dashboard_resume_links_to_full_exam_attempt(biology_full_exam, solo_student):
    code_grant(solo_student, attempts=1)
    attempt, s1, _r = full_exams.start(solo_student, biology_full_exam)
    assert s1.status == ExamSession.STATUS_ACTIVE and s1.full_exam_attempt_id == attempt.pk
    html = _html(_web(solo_student).get('/dashboard/'))
    assert f'href="/exams/full/{attempt.pk}/"' in html
    assert '/exams/practice/?tier=' not in html


def test_runner_does_not_call_a_full_exam_paper_a_practice_set():
    """A full exam paper is sat whole; the 'Not the complete paper — practice set'
    warning is for practice sets only, in the header and on the result card."""
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / 'templates/exams/_exam_runner.html').read_text(encoding='utf-8')
    shows = [line for line in html.splitlines() if 'Not the complete paper' in line]
    assert len(shows) == 2
    assert all('!st.full_exam_attempt_id' in line for line in shows)
