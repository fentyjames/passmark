"""Bank fields for structured parts and paper roles (full exams, task 1)."""
import pytest
from rest_framework.test import APIClient

from apps.exambank.models import ExamPaper, ExamQuestion
from apps.exambank.services import section_rules

from .exambank_helpers import bank_question, exam_env, org, user  # noqa: F401

API = '/api/v1/exam-bank/'


def test_new_fields_default_and_existing_rows_valid(db):
    q = bank_question('Existing item')
    q.refresh_from_db()
    assert q.marks is None
    assert q.part_label == ''
    assert q.parent_stem == ''
    assert q.answer_format == ExamQuestion.FORMAT_TEXT == 'text'
    assert ExamQuestion.FORMAT_DRAWING == 'drawing' and ExamQuestion.FORMAT_TABLE == 'table'
    p = ExamPaper.objects.create(title='P')
    assert p.paper_role == ''
    assert p.section_rules == []
    assert {ExamPaper.ROLE_OBJECTIVE, ExamPaper.ROLE_THEORY, ExamPaper.ROLE_PRACTICAL} == {
        'objective', 'theory', 'practical'}


def test_validate_section_rules_normalises():
    rules = [{"label": "Section A", "questions": [1, 2, 3, 4], "answer": 2},
             {"label": "Section B", "questions": [5], "answer": "all"}]
    assert section_rules.validate(rules, {1, 2, 3, 4, 5}) == [
        {"label": "Section A", "questions": [1, 2, 3, 4], "answer": 2},
        {"label": "Section B", "questions": [5], "answer": None}]


@pytest.mark.parametrize("bad,code", [
    ([{"label": "A", "questions": [1, 2], "answer": 3}], "answer_exceeds_questions"),
    ([{"label": "A", "questions": [1]}, {"label": "B", "questions": [1]}], "question_in_two_sections"),
    ([{"label": "A", "questions": [9]}], "unknown_question")])
def test_validate_section_rules_rejects(bad, code):
    with pytest.raises(ValueError) as e:
        section_rules.validate(bad, {1, 2, 3})
    assert e.value.args[0] == code


def test_limit_for():
    assert section_rules.limit_for([], 3) == ('', None)
    rules = [{"label": "Section A", "questions": [1, 2, 3], "answer": 2},
             {"label": "Section B", "questions": [4], "answer": None}]
    assert section_rules.limit_for(rules, 2) == ('Section A', 2)
    assert section_rules.limit_for(rules, 4) == ('Section B', None)
    assert section_rules.limit_for(rules, 99) == ('', None)


@pytest.mark.django_db
def test_staff_can_patch_marks_and_part_label_via_api():
    admin = user('root@x.test', 'superadmin')
    q = bank_question('Structured item')
    c = APIClient()
    c.force_authenticate(admin)
    r = c.patch(API + f'questions/{q.id}/',
                {'marks': 3, 'part_label': '(b)(i)', 'answer_format': 'drawing', 'parent_stem': 'Fig 1'},
                format='json')
    assert r.status_code == 200, r.content
    body = r.json()
    assert body['marks'] == 3 and body['part_label'] == '(b)(i)'
    assert body['answer_format'] == 'drawing' and body['parent_stem'] == 'Fig 1'
    q.refresh_from_db()
    assert q.marks == 3
