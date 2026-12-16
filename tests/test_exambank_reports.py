"""Exam practice: 20% minimum before submitting, per-question snapshot,
student PDF reports, and the organisation-scoped teacher/admin reports."""
import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.services.simulator import get_simulator_questions
from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt
from apps.exambank.services import practice

from .exambank_helpers import bank_question, org, user

CFG = {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 10, 'paper': '0000beef', 'source': 'past'}


@pytest.fixture
def world(db):
    a, b = org('School A'), org('School B')
    for i in range(12):
        bank_question(f'National past {i}', year=2018, topic='Trigonometry')
    return {
        'student': user('s@a.test', 'student', a),
        'classmate': user('c@a.test', 'student', a),
        'outsider': user('s@b.test', 'student', b),
        'teacher': user('t@a.test', 'teacher', a),
        'teacher_b': user('t@b.test', 'teacher', b),
        'admin': user('ad@a.test', 'admin', a),
        'platform': user('p@x.test', 'admin', None),
    }


def _paper(u):
    return get_simulator_questions('WASSCE', 'Mathematics', count=10, seed=0xbeef, user=u, source='past')


def _right(q):
    return next(o['text'] for o in q['options'] if o['is_correct'])


def _wrong(q):
    return next(o['text'] for o in q['options'] if not o['is_correct'])


def _submit(u, answers, client_id='c-1', **extra):
    c = APIClient()
    c.force_authenticate(u)
    body = dict(CFG, client_id=client_id, answers=answers, elapsed=120)
    body.update(extra)
    return c.post('/api/v1/exam-bank/attempts/', body, format='json')


def _sit(u, client_id='c-1'):
    paper = _paper(u)
    answers = [{'id': paper[0]['id'], 'choice': _right(paper[0])},
               {'id': paper[1]['id'], 'choice': _wrong(paper[1])},
               {'id': paper[2]['id'], 'choice': _right(paper[2])}]
    r = _submit(u, answers, client_id)
    assert r.status_code == 201, r.content
    return ExamPracticeAttempt.objects.get(pk=r.json()['id']), paper


# ── 20% rule ───────────────────────────────────────────────────────────

def test_min_answers():
    assert practice.min_answers(10) == 2
    assert practice.min_answers(20) == 4
    assert practice.min_answers(3) == 1
    assert practice.min_answers(0) == 0


@pytest.mark.django_db
def test_submission_below_20_percent_is_refused(world):
    u = world['student']
    paper = _paper(u)
    assert len(paper) == 10
    one = [{'id': paper[0]['id'], 'choice': _right(paper[0])}]
    r = _submit(u, one)
    assert r.status_code == 400 and r.json()['error_type'] == 'too_few_answers'
    assert not ExamPracticeAttempt.objects.exists()
    # A choice that is not one of the question's options does not count.
    bogus = one + [{'id': paper[1]['id'], 'choice': 'not an option'}]
    assert _submit(u, bogus).json()['error_type'] == 'too_few_answers'
    two = one + [{'id': paper[1]['id'], 'choice': _wrong(paper[1])}]
    assert _submit(u, two).status_code == 201


@pytest.mark.django_db
def test_client_timed_out_flag_no_longer_skips_the_minimum(world):
    """The old attempts/ endpoint has no server clock, so a client-reported
    `timed_out` is ignored: it used to let any client skip the 20% rule.
    Timed sittings that run out are now submitted by the server
    (services/sessions.py, tests/test_exam_sessions.py)."""
    r = _submit(world['student'], [], timed_out=True)
    assert r.status_code == 400 and r.json()['error_type'] == 'too_few_answers'
    assert not ExamPracticeAttempt.objects.exists()


@pytest.mark.django_db
def test_simulator_page_shows_the_minimum_rule(world):
    c = Client()
    c.force_login(world['student'])
    html = c.get('/exams/practice/', {'tier': 'WASSCE', 'subject': 'Mathematics'}).content.decode()
    assert 'canFinish' in html and 'cbt-min-hint' in html


# ── Snapshot + student reports ─────────────────────────────────────────

@pytest.mark.django_db
def test_attempt_items_keep_question_and_answers(world):
    a, paper = _sit(world['student'])
    items = list(a.items.all())
    assert [i.position for i in items] == list(range(len(paper)))
    first, second, last = items[0], items[1], items[-1]
    assert first.question_text == paper[0]['question'] and first.chosen_answer == _right(paper[0])
    assert first.is_correct and first.correct_answer == _right(paper[0])
    assert second.chosen_answer == _wrong(paper[1]) and not second.is_correct
    assert not last.answered and last.chosen_answer == '' and last.correct_answer == _right(paper[-1])


@pytest.mark.django_db
def test_student_sees_own_detail_and_pdfs_but_not_others(world):
    a, paper = _sit(world['student'])
    c = Client()
    c.force_login(world['student'])
    html = c.get(f'/exams/progress/attempts/{a.pk}/').content.decode()
    assert paper[0]['question'] in html and 'Your answer' in html and 'Correct answer' in html
    pdf = c.get(f'/exams/progress/attempts/{a.pk}/pdf/')
    assert pdf.status_code == 200 and pdf['Content-Type'] == 'application/pdf' and pdf.content[:4] == b'%PDF'
    full = c.get('/exams/progress/report.pdf')
    assert full.status_code == 200 and full.content[:4] == b'%PDF'
    progress = c.get('/exams/progress/').content.decode()
    assert f'/exams/progress/attempts/{a.pk}/' in progress and '/exams/progress/report.pdf' in progress
    assert '/exams/reports/' not in progress.split('al-page-head')[1][:2000]

    other = Client()
    other.force_login(world['classmate'])
    assert other.get(f'/exams/progress/attempts/{a.pk}/').status_code == 404
    assert other.get(f'/exams/progress/attempts/{a.pk}/pdf/').status_code == 404
    assert other.get('/exams/reports/').status_code == 403
    assert other.get(f"/exams/reports/students/{world['student'].pk}/pdf/").status_code == 404
    assert Client().get(f'/exams/progress/attempts/{a.pk}/').status_code == 302


@pytest.mark.django_db
def test_legacy_attempt_without_snapshot_still_renders(world):
    u = world['student']
    a = ExamPracticeAttempt.objects.create(student=u, client_id='old', exam_type='WASSCE', subject='Mathematics',
                                           paper_seed='1', total=2, answered=1, correct=1, percentage=50, grade='C6')
    ExamAttemptItem.objects.create(attempt=a, question_key='nat-1', topic='Sets', answered=True, is_correct=True)
    ExamAttemptItem.objects.create(attempt=a, question_key='nat-2', topic='Sets')
    c = Client()
    c.force_login(u)
    assert 'not recorded' in c.get(f'/exams/progress/attempts/{a.pk}/').content.decode()
    assert c.get(f'/exams/progress/attempts/{a.pk}/pdf/').content[:4] == b'%PDF'


# ── Teacher / admin reports ────────────────────────────────────────────

@pytest.mark.django_db
def test_teacher_sees_own_organisation_only(world):
    mine, paper = _sit(world['student'])
    _sit(world['outsider'], 'c-2')
    c = Client()
    c.force_login(world['teacher'])
    html = c.get('/exams/reports/').content.decode()
    assert 's@a.test' in html and 's@b.test' not in html
    detail = c.get(f'/exams/progress/attempts/{mine.pk}/').content.decode()
    assert paper[0]['question'] in detail and 'Student answer' in detail
    outsider = ExamPracticeAttempt.objects.get(student=world['outsider'])
    assert c.get(f'/exams/progress/attempts/{outsider.pk}/').status_code == 404
    assert c.get(f"/exams/reports/students/{world['outsider'].pk}/pdf/").status_code == 404
    assert c.get('/exams/reports/', {'student': world['outsider'].pk}).status_code == 404

    page = c.get('/exams/reports/', {'student': world['student'].pk}).content.decode()
    assert 'Student PDF report' in page
    spdf = c.get(f"/exams/reports/students/{world['student'].pk}/pdf/")
    assert spdf.status_code == 200 and spdf.content[:4] == b'%PDF'
    assert AuditLog.objects.filter(action='EXAM_REPORT_EXPORT').exists()


@pytest.mark.django_db
def test_class_exports_csv_and_pdf(world):
    _sit(world['student'])
    _sit(world['classmate'], 'c-3')
    _sit(world['outsider'], 'c-4')
    c = Client()
    c.force_login(world['admin'])
    r = c.get('/exams/reports/export/', {'file': 'csv'})
    body = r.content.decode('utf-8-sig')
    assert r.status_code == 200 and 's@a.test' in body and 'c@a.test' in body and 's@b.test' not in body
    assert len(body.strip().splitlines()) == 3
    only = c.get('/exams/reports/export/', {'file': 'csv', 'q': 'c@a'}).content.decode('utf-8-sig')
    assert 'c@a.test' in only and 's@a.test' not in only
    pdf = c.get('/exams/reports/export/', {'file': 'pdf'})
    assert pdf.status_code == 200 and pdf.content[:4] == b'%PDF'
    assert pdf['Content-Disposition'].startswith('attachment;')
    inline_pdf = c.get('/exams/reports/export/', {'file': 'pdf', 'inline': '1'})
    assert inline_pdf.status_code == 200 and inline_pdf.content[:4] == b'%PDF'
    assert inline_pdf['Content-Disposition'].startswith('inline;')
    assert inline_pdf['X-Frame-Options'] == 'SAMEORIGIN'

    reports_html = c.get('/exams/reports/').content.decode()
    assert 'data-pdf-preview' in reports_html
    assert '/exams/reports/export/?file=pdf&amp;inline=1' in reports_html
    assert f"/exams/reports/students/{world['student'].pk}/pdf/?inline=1" in reports_html
    student_html = c.get('/exams/reports/', {'student': world['student'].pk}).content.decode()
    assert 'Preview PDF' in student_html and 'data-pdf-preview' in student_html
    student_inline = c.get(f"/exams/reports/students/{world['student'].pk}/pdf/", {'inline': '1'})
    assert student_inline.status_code == 200 and student_inline['Content-Disposition'].startswith('inline;')

    p = Client()
    p.force_login(world['platform'])
    everyone = p.get('/exams/reports/export/', {'file': 'csv'}).content.decode('utf-8-sig')
    assert 's@b.test' in everyone and 's@a.test' in everyone

    tb = Client()
    tb.force_login(world['teacher_b'])
    theirs = tb.get('/exams/reports/export/', {'file': 'csv'}).content.decode('utf-8-sig')
    assert 's@b.test' in theirs and 's@a.test' not in theirs

    s = Client()
    s.force_login(world['student'])
    assert s.get('/exams/reports/export/', {'file': 'csv'}).status_code == 403


# ── Excel ──────────────────────────────────────────────────────────────

def _xlsx_sheets(content):
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(content))
    return z, [n for n in z.namelist() if n.startswith('xl/worksheets/')]


@pytest.mark.django_db
def test_excel_downloads_for_student_and_staff(world):
    a, paper = _sit(world['student'])
    c = Client()
    c.force_login(world['student'])
    for url in ('/exams/progress/report.xlsx', f'/exams/progress/attempts/{a.pk}/xlsx/'):
        r = c.get(url)
        assert r.status_code == 200 and r['Content-Type'].startswith('application/vnd.openxmlformats'), url
        z, sheets = _xlsx_sheets(r.content)
        assert len(sheets) == (5 if url.endswith('report.xlsx') else 3)  # + Student & Quizzes sheets
        assert paper[0]['question'] in ''.join(z.read(n).decode() for n in sheets)
    assert '/exams/progress/report.xlsx' in c.get('/exams/progress/').content.decode()
    other = Client()
    other.force_login(world['classmate'])
    assert other.get(f'/exams/progress/attempts/{a.pk}/xlsx/').status_code == 404

    t = Client()
    t.force_login(world['teacher'])
    assert t.get(f"/exams/reports/students/{world['student'].pk}/xlsx/").status_code == 200
    r = t.get('/exams/reports/export/', {'file': 'xlsx'})
    z, sheets = _xlsx_sheets(r.content)
    body = ''.join(z.read(n).decode() for n in sheets)
    assert 's@a.test' in body and 's@b.test' not in body


# ── Deleting results ───────────────────────────────────────────────────

def _post(u, url, **data):
    c = Client()
    c.force_login(u)
    return c.post(url, data)


@pytest.mark.django_db
def test_staff_delete_practice_result_directly(world):
    a, _ = _sit(world['student'])
    ExamPracticeAttempt.objects.filter(pk=a.pk).update(mode='practice')
    r = _post(world['teacher'], f'/exams/reports/attempts/{a.pk}/delete/', next='/exams/reports/')
    assert r.status_code == 302 and 'done=deleted' in r['Location']
    assert not ExamPracticeAttempt.objects.filter(pk=a.pk).exists()
    assert not ExamAttemptItem.objects.filter(attempt_id=a.pk).exists()
    assert AuditLog.objects.filter(action='EXAM_RESULT_DELETE').exists()


@pytest.mark.django_db
def test_exam_result_needs_superadmin_approval(world):
    sup = user('su@x.test', 'superadmin', None)
    a, _ = _sit(world['student'])
    # The legacy attempts/ endpoint always stores practice (2026-11-13); exam
    # results come from server sessions, so mark this one as an exam result.
    assert a.mode == 'practice'
    ExamPracticeAttempt.objects.filter(pk=a.pk).update(mode='exam')
    a.refresh_from_db()
    url = f'/exams/reports/attempts/{a.pk}/delete/'
    assert 'done=reason_required' in _post(world['teacher'], url)['Location']
    r = _post(world['teacher'], url, reason='Sat it for the wrong class')
    assert 'done=requested' in r['Location']
    a.refresh_from_db()
    assert a.delete_requested_by == world['teacher'] and a.delete_reason == 'Sat it for the wrong class'
    assert 'done=already_requested' in _post(world['admin'], url, reason='again')['Location']

    decide = f'/exams/reports/attempts/{a.pk}/decide/'
    assert _post(world['teacher'], decide, decision='approve').status_code == 403
    assert _post(world['platform'], decide, decision='approve').status_code == 403   # admin, not superadmin
    c = Client()
    c.force_login(sup)
    page = c.get('/exams/reports/').content.decode()
    assert 'waiting for deletion approval' in page and 'Sat it for the wrong class' in page
    assert 'done=rejected' in c.post(decide, {'decision': 'reject'})['Location']
    a.refresh_from_db()
    assert a.delete_requested_at is None and a.delete_reason == ''

    _post(world['admin'], url, reason='Duplicate sitting')
    assert 'done=approved' in c.post(decide, {'decision': 'approve'})['Location']
    assert not ExamPracticeAttempt.objects.filter(pk=a.pk).exists()
    assert 'done=not_pending' in c.post(decide, {'decision': 'approve'})['Location']
    actions = set(AuditLog.objects.values_list('action', flat=True))
    assert {'EXAM_RESULT_DELETE_REQUEST', 'EXAM_RESULT_DELETE_REJECT', 'EXAM_RESULT_DELETE_APPROVE'} <= actions


@pytest.mark.django_db
def test_superadmin_deletes_exam_result_directly(world):
    sup = user('su@x.test', 'superadmin', None)
    a, _ = _sit(world['student'])
    assert 'done=deleted' in _post(sup, f'/exams/reports/attempts/{a.pk}/delete/')['Location']
    assert not ExamPracticeAttempt.objects.filter(pk=a.pk).exists()


@pytest.mark.django_db
def test_students_and_other_schools_cannot_delete(world):
    a, _ = _sit(world['student'])
    ExamPracticeAttempt.objects.filter(pk=a.pk).update(mode='practice')
    url = f'/exams/reports/attempts/{a.pk}/delete/'
    assert _post(world['student'], url).status_code == 403
    assert 'done=not_found' in _post(world['teacher_b'], url)['Location']
    c = Client()
    c.force_login(world['teacher'])
    assert c.get(url).status_code == 405
    assert ExamPracticeAttempt.objects.filter(pk=a.pk).exists()
    assert 'data-al-del' not in Client().get('/').content.decode()
    s = Client()
    s.force_login(world['student'])
    assert 'data-al-del' not in s.get(f'/exams/progress/attempts/{a.pk}/').content.decode()
    assert 'data-al-del' in c.get(f'/exams/progress/attempts/{a.pk}/').content.decode()


@pytest.mark.django_db
def test_redirect_next_stays_on_site(world):
    a, _ = _sit(world['student'])
    ExamPracticeAttempt.objects.filter(pk=a.pk).update(mode='practice')
    r = _post(world['teacher'], f'/exams/reports/attempts/{a.pk}/delete/', next='https://evil.test/exams/')
    assert r['Location'].startswith('/exams/reports/')
