"""Exam bank: previewing a stored paper file and the reviewer's simulation
test (a dry-run mock exam built from one paper's extracted questions)."""
import json

import pytest

from apps.exambank.models import ExamPaper, ExamPracticeAttempt, ExamQuestion

from .exambank_helpers import (SAMPLE_PAGE_1, SAMPLE_PAGE_2, exam_env, make_docx, make_pdf, make_png,  # noqa: F401
                               user)
from .test_exambank_api import API, _upload, client, people  # noqa: F401


def _uploaded(c, **kw):
    r = _upload(c, **kw)
    assert r.status_code == 201, r.content
    return r.json()


def _body(resp):
    return b''.join(resp.streaming_content) if getattr(resp, 'streaming', False) else resp.content


# ── File preview ───────────────────────────────────────────────────────

@pytest.mark.django_db
def test_stored_pdf_is_served_inline_to_managers(people, exam_env):
    c = client(people.admin_a)
    pdf = make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])
    paper = _uploaded(c, data=pdf)
    r = c.get(API + f"papers/{paper['id']}/file/")
    assert r.status_code == 200
    assert r['Content-Type'] == 'application/pdf'
    assert r['X-Content-Type-Options'] == 'nosniff'
    assert 'no-store' in r['Cache-Control']
    assert r['Content-Disposition'].startswith('inline')
    assert _body(r) == pdf

    dl = c.get(API + f"papers/{paper['id']}/file/", {'download': '1'})
    assert dl['Content-Disposition'].startswith('attachment')


@pytest.mark.django_db
@pytest.mark.parametrize('name,maker,ctype', [
    ('paper.docx', lambda: make_docx(['1. Simplify 2x + 3x.', 'A. 5x', 'B. 6x']),
     'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
    ('scan.png', make_png, 'image/png'),
])
def test_word_and_image_papers_get_their_own_content_type(people, exam_env, name, maker, ctype):
    c = client(people.admin_a)
    data = maker()
    paper = _uploaded(c, data=data, name=name, exam_type='WASSCE', subject='Mathematics')
    r = c.get(API + f"papers/{paper['id']}/file/")
    assert r.status_code == 200 and r['Content-Type'] == ctype and _body(r) == data


@pytest.mark.django_db
def test_paper_file_is_scoped_to_the_managers_institution(people, exam_env):
    paper = _uploaded(client(people.admin_a))
    assert client(people.admin_b).get(API + f"papers/{paper['id']}/file/").status_code == 404
    assert client(people.student_a).get(API + f"papers/{paper['id']}/file/").status_code == 403
    assert client(people.teacher_a).get(API + f"papers/{paper['id']}/file/").status_code == 403


@pytest.mark.django_db
def test_paper_without_a_stored_file_answers_404(people):
    p = ExamPaper.objects.create(organization=people.a, source_kind=ExamPaper.SOURCE_JSON, status='extracted')
    r = client(people.admin_a).get(API + f'papers/{p.id}/file/')
    assert r.status_code == 404 and r.json()['error_type'] == 'no_file'


# ── Simulation test ────────────────────────────────────────────────────

@pytest.mark.django_db
def test_simulation_paper_hides_the_answers(people, exam_env):
    c = client(people.admin_a)
    paper = _uploaded(c)
    r = c.get(API + f"papers/{paper['id']}/simulate/")
    assert r.status_code == 200
    d = r.json()
    assert [i['number'] for i in d['items']] == [1, 2, 3, 4]
    assert d['items'][0]['options'] == ['5x', '6x', '5x²', 'x']
    assert d['minutes'] >= 1 and d['excluded'] == []
    raw = json.dumps(d)
    assert 'is_correct' not in raw and 'explanation' not in raw


@pytest.mark.django_db
def test_simulation_is_graded_on_the_server_and_not_recorded(people, exam_env):
    c = client(people.admin_a)
    paper = _uploaded(c)
    items = c.get(API + f"papers/{paper['id']}/simulate/").json()['items']
    # Answer key: 1 A, 2 A, 3 C, 4 B. Get 1 and 3 right, 2 wrong, leave 4 blank.
    answers = [{'id': items[0]['id'], 'choice': 0}, {'id': items[1]['id'], 'choice': 3},
               {'id': items[2]['id'], 'choice': 2}]
    r = c.post(API + f"papers/{paper['id']}/simulate/", {'answers': answers, 'elapsed': 95}, format='json')
    assert r.status_code == 200
    d = r.json()
    assert (d['total'], d['correct'], d['answered']) == (4, 2, 3)
    assert d['percentage'] == 50.0 and d['grade']
    by_n = {x['number']: x for x in d['results']}
    assert by_n[1]['is_correct'] and by_n[3]['is_correct']
    assert not by_n[2]['is_correct'] and by_n[2]['chosen'] == 3 and by_n[2]['correct'] == 0
    assert by_n[4]['chosen'] is None and by_n[4]['correct'] == 1
    assert ExamPracticeAttempt.objects.count() == 0


@pytest.mark.django_db
def test_simulation_lists_questions_students_could_not_practise(people, exam_env):
    c = client(people.admin_a)
    paper = _uploaded(c)
    qs = list(ExamQuestion.objects.filter(paper_id=paper['id']).order_by('question_number'))
    qs[0].options = [{'text': 'a', 'is_correct': False}, {'text': 'b', 'is_correct': False}]
    qs[0].save()
    qs[1].question_type = ExamQuestion.TYPE_SHORT
    qs[1].save()
    qs[2].status = ExamQuestion.STATUS_REJECTED
    qs[2].save()
    d = c.get(API + f"papers/{paper['id']}/simulate/").json()
    assert [i['number'] for i in d['items']] == [4]
    reasons = {x['number']: x['reason'] for x in d['excluded']}
    assert reasons == {1: 'needs_one_correct_option', 2: 'not_auto_marked'}


@pytest.mark.django_db
def test_simulation_can_be_limited_to_published_questions(people, exam_env):
    c = client(people.admin_a)
    paper = _uploaded(c)
    first = ExamQuestion.objects.filter(paper_id=paper['id'], question_number=1).get()
    first.status = ExamQuestion.STATUS_PUBLISHED
    first.save()
    d = c.get(API + f"papers/{paper['id']}/simulate/", {'published': '1'}).json()
    assert [i['number'] for i in d['items']] == [1]


@pytest.mark.django_db
def test_simulation_is_scoped_and_refuses_an_empty_paper(people, exam_env):
    paper = _uploaded(client(people.admin_a))
    assert client(people.admin_b).get(API + f"papers/{paper['id']}/simulate/").status_code == 404
    assert client(people.student_a).post(API + f"papers/{paper['id']}/simulate/", {}, format='json').status_code == 403
    empty = ExamPaper.objects.create(organization=people.a, source_kind=ExamPaper.SOURCE_MANUAL, status='extracted')
    r = client(people.admin_a).get(API + f'papers/{empty.id}/simulate/')
    assert r.status_code == 400 and r.json()['error_type'] == 'empty_paper'


@pytest.mark.django_db
def test_simulation_explains_when_no_question_can_be_marked(people, exam_env):
    c = client(people.admin_a)
    paper = _uploaded(c)
    ExamQuestion.objects.filter(paper_id=paper['id']).update(question_type=ExamQuestion.TYPE_STRUCTURED)
    r = c.get(API + f"papers/{paper['id']}/simulate/")
    assert r.status_code == 400 and r.json()['error_type'] == 'nothing_to_simulate'
    assert len(r.json()['excluded']) == 4
    assert c.post(API + f"papers/{paper['id']}/simulate/", {'answers': []}, format='json').status_code == 400


@pytest.mark.django_db
def test_exam_bank_page_ships_preview_and_simulation(people):
    c = client(people.admin_a)
    c.force_login(people.admin_a)
    html = c.get('/admin-tools/exam-bank/').content.decode()
    assert '/static/js/exambank/preview.js' in html
    assert 'startSimulation' in html and 'previewPaper' in html
    assert 'multiple' in html.split('id="xb-workstation-file-input"', 1)[1].split('>', 1)[0]
