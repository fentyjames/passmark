"""Full exam assembly: publish checklist, publish/unpublish audit, admin API and page."""
from decimal import Decimal

import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamPaper, ExamQuestion, FullExam
from apps.exambank.services import full_exams

from .exambank_helpers import user
from .full_exam_helpers import (biology_full_exam, reviewer, school_a, school_student,  # noqa: F401 (fixtures)
                                solo_student, teacher_same_school)

pytestmark = pytest.mark.django_db

API = '/api/v1/exam-bank/full-exams/'


def _draft(fe):
    FullExam.objects.filter(pk=fe.pk).update(is_published=False)
    return FullExam.objects.get(pk=fe.pk)


def _admin():
    return user('root@x.test', 'superadmin')


def _client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _break(fe):
    prac = fe.papers.get(position=3).paper
    ExamPaper.objects.filter(pk=prac.pk).update(rights_confirmed=False)
    q = ExamQuestion.objects.filter(paper__full_exam_links__full_exam=fe, paper__paper_role='theory').first()
    ExamQuestion.objects.filter(pk=q.pk).update(marks=None)
    return q


def test_clean_exam_has_no_problems(biology_full_exam):
    assert full_exams.publish_problems(biology_full_exam) == []


def test_checklist_lists_each_problem(biology_full_exam):
    fe = _draft(biology_full_exam)
    q = _break(fe)
    problems = full_exams.publish_problems(fe)
    assert 'paper_rights_not_confirmed:3' in problems
    assert f'part_missing_marks:{q.pk}' in problems
    r = _client(_admin()).get(f'{API}{fe.pk}/checklist/')
    assert r.status_code == 200
    assert set(r.data['problems']) == set(problems)
    assert len(r.data['messages']) == len(problems)
    assert all(':' not in m or ' ' in m for m in r.data['messages'])


def test_other_problem_codes(biology_full_exam):
    fe = _draft(biology_full_exam)
    p1, p2, p3 = (fe.papers.get(position=i).paper for i in (1, 2, 3))
    ExamQuestion.objects.filter(paper=p1).update(status=ExamQuestion.STATUS_DRAFT)
    ExamQuestion.objects.filter(paper=p2, part_label='(a)', question_number=2).update(marking_scheme='')
    from apps.exambank.models import ExamDuration
    ExamDuration.objects.filter(paper_label=p3.paper_label).delete()
    ExamPaper.objects.filter(pk=p2.pk).update(section_rules=[{'label': 'A', 'questions': [99], 'answer': 1}])
    missing = ExamQuestion.objects.get(paper=p2, part_label='(a)', question_number=2)
    problems = full_exams.publish_problems(fe)
    assert 'paper_has_no_questions:1' in problems
    assert 'paper_no_duration:3' in problems
    assert 'bad_section_rules:2' in problems
    assert f'part_missing_scheme:{missing.pk}' in problems
    fe.papers.filter(position=1).update(role='theory')
    assert 'first_not_objective' in full_exams.publish_problems(fe)


def test_publish_refused_until_clean(biology_full_exam):
    fe = _draft(biology_full_exam)
    _break(fe)
    c = _client(_admin())
    r = c.post(f'{API}{fe.pk}/publish/')
    assert r.status_code == 400
    assert r.data['error_type'] == 'not_ready'
    assert r.data['errors']['problems']
    assert not FullExam.objects.get(pk=fe.pk).is_published


def test_publish_writes_audit_row_and_unpublish(biology_full_exam):
    fe = _draft(biology_full_exam)
    c = _client(_admin())
    r = c.post(f'{API}{fe.pk}/publish/')
    assert r.status_code == 200 and r.data['is_published'] is True
    assert AuditLog.objects.filter(action='FULL_EXAM_PUBLISH', resource_id=str(fe.pk)).count() == 1
    r = c.post(f'{API}{fe.pk}/unpublish/')
    assert r.status_code == 200 and r.data['is_published'] is False
    assert AuditLog.objects.filter(action='FULL_EXAM_UNPUBLISH', resource_id=str(fe.pk)).count() == 1


@pytest.mark.parametrize('role', ['student', 'teacher', 'parent'])
def test_non_staff_gets_403(biology_full_exam, role):
    r = _client(user(f'{role}@x.test', role)).get(API)
    assert r.status_code == 403
    assert _client(user(f'{role}2@x.test', role)).post(f'{API}{biology_full_exam.pk}/publish/').status_code == 403


def test_create_with_nested_papers_and_effective_weight(biology_full_exam):
    papers = [biology_full_exam.papers.get(position=i).paper for i in (1, 2, 3)]
    body = {'exam_type': 'WASSCE', 'country': 'WA', 'subject': 'Biology', 'year': 2025, 'sitting': 'may_june',
            'title': 'Copy', 'papers': [{'paper_id': str(papers[0].pk), 'position': 1},
                                         {'paper_id': str(papers[1].pk), 'position': 2, 'weight': '40'},
                                         {'paper_id': str(papers[2].pk), 'position': 3}]}
    r = _client(_admin()).post(API, body, format='json')
    assert r.status_code == 201, r.data
    rows = {p['position']: p for p in r.data['papers']}
    assert rows[1]['role'] == 'objective' and rows[1]['max_marks'] == '4.00' and rows[1]['effective_weight'] == '4.00'
    assert rows[2]['effective_weight'] == '40.00' and rows[3]['effective_weight'] == '5.00'
    assert r.data['is_published'] is False
    assert AuditLog.objects.filter(action='FULL_EXAM_CREATE').exists()


def test_create_rejects_bad_papers(biology_full_exam):
    p = biology_full_exam.papers.get(position=1).paper
    base = {'exam_type': 'WASSCE', 'subject': 'Biology', 'title': 'X'}
    c = _client(_admin())
    dup = c.post(API, dict(base, papers=[{'paper_id': str(p.pk), 'position': 1},
                                         {'paper_id': str(p.pk), 'position': 1}]), format='json')
    assert dup.status_code == 400
    bad = c.post(API, dict(base, papers=[{'paper_id': 'nope', 'position': 1}]), format='json')
    assert bad.status_code == 400
    ExamPaper.objects.filter(pk=p.pk).update(paper_role='')
    norole = c.post(API, dict(base, papers=[{'paper_id': str(p.pk), 'position': 1}]), format='json')
    assert norole.status_code == 400


def test_published_exam_papers_locked(biology_full_exam):
    r = _client(_admin()).patch(f'{API}{biology_full_exam.pk}/', {'papers': []}, format='json')
    assert r.status_code == 400 and r.data['error_type'] == 'published_locked'


def test_institution_admin_sees_only_own_exams(biology_full_exam, school_a):
    FullExam.objects.filter(pk=biology_full_exam.pk).update(organization=school_a)
    mine = _client(user('adm@a.test', 'admin', school_a)).get(API)
    assert mine.data['count'] == 1
    from .exambank_helpers import org
    stranger = _client(user('adm@b.test', 'admin', org('School B')))
    assert stranger.get(API).data['count'] == 0
    assert stranger.get(f'{API}{biology_full_exam.pk}/').status_code == 404


def test_delete_with_attempts_refused(biology_full_exam, school_student):
    from django.utils import timezone

    from apps.exambank.models import FullExamAttempt
    FullExamAttempt.objects.create(user=school_student, full_exam=biology_full_exam, started_at=timezone.now(),
                                   window_ends_at=timezone.now())
    r = _client(_admin()).delete(f'{API}{biology_full_exam.pk}/')
    assert r.status_code == 400 and r.data['error_type'] == 'has_attempts'


def test_paper_max_marks_theory_applies_choice_rules(biology_full_exam):
    fp = {p.position: p for p in biology_full_exam.papers.all()}
    assert full_exams.paper_max_marks(fp[1]) == Decimal('4')
    # Q1=5 (2+3), Q2-4=5 each, answer 2 of 4 -> 10; Section B (Q5) -> 5
    assert full_exams.paper_max_marks(fp[2]) == Decimal('15')
    assert full_exams.paper_max_marks(fp[3]) == Decimal('5')


def test_paper_max_marks_takes_largest_and_counts_unsectioned_fully(biology_full_exam):
    fp = biology_full_exam.papers.get(position=2)
    ExamQuestion.objects.filter(paper=fp.paper, question_number=4).update(marks=1)
    ExamPaper.objects.filter(pk=fp.paper_id).update(section_rules=[{'label': 'A', 'questions': [1, 4], 'answer': 1}])
    fp = biology_full_exam.papers.get(position=2)
    # Q1=5 (chosen over Q4=1) + Q2 5 + Q3 5 + Q5 5 unsectioned
    assert full_exams.paper_max_marks(fp) == Decimal('20')


def test_admin_page_renders_page_head():
    c = Client()
    c.force_login(_admin())
    r = c.get('/admin-tools/full-exams/')
    html = r.content.decode()
    assert r.status_code == 200
    assert 'al-page-head__title' in html and 'afrilumen' not in html.lower()
    assert 'fullExamAdmin()' in html


def test_admin_page_refuses_non_admin():
    c = Client()
    c.force_login(user('t@x.test', 'teacher'))
    assert c.get('/admin-tools/full-exams/').status_code == 403


def _with_attempt(fe, student):
    from django.utils import timezone

    from apps.exambank.models import FullExamAttempt
    FullExamAttempt.objects.create(user=student, full_exam=fe, started_at=timezone.now(),
                                   window_ends_at=timezone.now(), status=FullExamAttempt.STATUS_ABANDONED)


def _links(fe):
    return [(str(fp.paper_id), fp.position, fp.weight) for fp in fe.papers.order_by('position')]


def test_papers_locked_once_exam_has_attempts(biology_full_exam, school_student):
    fe = _draft(biology_full_exam)
    _with_attempt(fe, school_student)
    before = _links(fe)
    c = _client(_admin())
    swapped = [{'paper_id': str(fp.paper_id), 'position': 4 - fp.position, 'weight': None}
               for fp in fe.papers.all()]
    r = c.patch(f'{API}{fe.pk}/', {'papers': swapped}, format='json')
    assert r.status_code == 409 and r.data['error_type'] == 'has_attempts'
    assert 'new full exam' in r.data['detail']
    assert _links(fe) == before
    reweighted = [{'paper_id': str(fp.paper_id), 'position': fp.position, 'weight': '10'} for fp in fe.papers.all()]
    assert c.patch(f'{API}{fe.pk}/', {'papers': reweighted}, format='json').status_code == 409
    for field, value in (('subject', 'Chemistry'), ('year', 2024), ('exam_type', 'BECE')):
        r = c.patch(f'{API}{fe.pk}/', {field: value}, format='json')
        assert r.status_code == 409, field
    fe.refresh_from_db()
    assert (fe.subject, fe.year, fe.exam_type) == ('Biology', 2025, 'WASSCE')
    assert _links(fe) == before


def test_title_and_window_still_editable_with_attempts(biology_full_exam, school_student):
    fe = _draft(biology_full_exam)
    _with_attempt(fe, school_student)
    same = [{'paper_id': str(fp.paper_id), 'position': fp.position, 'weight': fp.weight}
            for fp in fe.papers.all()]
    r = _client(_admin()).patch(f'{API}{fe.pk}/', {'title': 'Renamed', 'attempt_window_days': 30, 'subject': 'Biology',
                                                   'year': 2025, 'exam_type': 'WASSCE', 'papers': same},
                                format='json')
    assert r.status_code == 200, r.content
    fe.refresh_from_db()
    assert fe.title == 'Renamed' and fe.attempt_window_days == 30


def test_list_and_form_flag_exams_that_have_been_sat(biology_full_exam, school_student):
    from pathlib import Path

    from django.conf import settings
    fe = _draft(biology_full_exam)
    c = _client(_admin())
    rows = {r['id']: r for r in c.get(API).data['results']}
    assert rows[str(fe.pk)]['has_attempts'] is False
    _with_attempt(fe, school_student)
    rows = {r['id']: r for r in c.get(API).data['results']}
    assert rows[str(fe.pk)]['has_attempts'] is True
    assert c.get(f'{API}{fe.pk}/').data['has_attempts'] is True
    # a title-only save from the greyed-out form (no exam/subject/year/papers sent) still works
    r = c.patch(f'{API}{fe.pk}/', {'title': 'Renamed', 'sitting': 'may_june', 'attempt_window_days': 21},
                format='json')
    assert r.status_code == 200, r.content
    page = (Path(settings.BASE_DIR) / 'templates' / 'admin_tools' / 'full_exams.html').read_text(encoding='utf-8')
    assert page.count(':disabled="form.sat"') == 3
    js = (Path(settings.BASE_DIR) / 'static' / 'js' / 'exams' / 'full-exam-admin.js').read_text(encoding='utf-8')
    assert 'if (!f.sat)' in js and 'sat: !!r.has_attempts' in js


# ── Paper preview: every paper's questions, in sitting order, with the key ──

def test_preview_lists_papers_in_order_with_questions_and_key(biology_full_exam):
    r = _client(_admin()).get(f'{API}{biology_full_exam.pk}/preview/')
    assert r.status_code == 200
    papers = r.data['papers']
    assert [p['position'] for p in papers] == [1, 2, 3]
    assert [p['role'] for p in papers] == ['objective', 'theory', 'practical']
    obj, theory, prac = papers
    assert len(obj['questions']) == 4
    assert all(sum(o['is_correct'] for o in q['options']) == 1 for q in obj['questions'])
    assert obj['minutes'] == 60 and obj['max_marks'] == '4'
    # written parts in question/part order, with marks and the marking scheme
    assert [(q['number'], q['part_label']) for q in theory['questions']][:2] == [(1, '(a)'), (1, '(b)(i)')]
    assert theory['questions'][0]['parent_stem'] == 'Question 1 lead-in'
    assert theory['questions'][0]['marks'] == 2 and theory['questions'][0]['marking_scheme'] == 'Two points.'
    assert theory['section_rules'][0]['answer'] == 2
    assert prac['questions'][0]['answer_format'] == 'drawing'


def test_preview_skips_unpublished_questions(biology_full_exam):
    paper = biology_full_exam.papers.get(position=1).paper
    q = ExamQuestion.objects.filter(paper=paper).first()
    ExamQuestion.objects.filter(pk=q.pk).update(status=ExamQuestion.STATUS_DRAFT)
    r = _client(_admin()).get(f'{API}{biology_full_exam.pk}/preview/')
    assert str(q.pk) not in {x['id'] for x in r.data['papers'][0]['questions']}
    assert len(r.data['papers'][0]['questions']) == 3


@pytest.mark.parametrize('role', ['student', 'teacher', 'parent'])
def test_preview_refused_to_non_staff(biology_full_exam, role):
    r = _client(user(f'{role}@x.test', role)).get(f'{API}{biology_full_exam.pk}/preview/')
    assert r.status_code == 403


def test_preview_scoped_to_institution(biology_full_exam, school_a):
    FullExam.objects.filter(pk=biology_full_exam.pk).update(organization=school_a)
    from .exambank_helpers import org
    stranger = _client(user('adm@b.test', 'admin', org('School B')))
    assert stranger.get(f'{API}{biology_full_exam.pk}/preview/').status_code == 404


def test_admin_page_has_preview_button():
    c = Client()
    c.force_login(_admin())
    html = c.get('/admin-tools/full-exams/').content.decode()
    assert 'showPreview(r' in html and 'fx-preview-h' in html
