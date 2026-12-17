"""Fixtures shared by the full-exam (multi-paper) tests."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.exambank.models import (ExamAccessGrant, ExamDuration, ExamPaper, ExamQuestion, FullExam,
                                  FullExamPaper)

from .exambank_helpers import bank_question, exam_env, org, user  # noqa: F401 (fixture)

SUBJECT = 'Biology'
YEAR = 2025


def _paper(label, role, rights=True):
    return ExamPaper.objects.create(
        exam_type='WASSCE', subject=SUBJECT, year=YEAR, paper_label=label, paper_role=role, sitting='may_june',
        rights_confirmed=rights, rights_note='Public past paper, no watermark.' if rights else '')


def _q(paper, number, stem, *, part='', marks=None, parent_stem='', fmt=ExamQuestion.FORMAT_TEXT,
       qtype=ExamQuestion.TYPE_STRUCTURED, options=None, scheme='Two points.'):
    q = bank_question(f'{stem} [{paper.paper_label}]', subject=SUBJECT, year=YEAR, question_type=qtype,
                      options=options if options is not None else
                      ([] if qtype == ExamQuestion.TYPE_STRUCTURED else None))   # None: bank_question's A-D
    ExamQuestion.objects.filter(pk=q.pk).update(
        paper=paper, question_number=number, paper_label=paper.paper_label, part_label=part, marks=marks,
        parent_stem=parent_stem, answer_format=fmt, answer_status='verified',
        marking_scheme=scheme if qtype == ExamQuestion.TYPE_STRUCTURED else '',
        correct_answer='Model answer.' if qtype == ExamQuestion.TYPE_STRUCTURED else '')
    return ExamQuestion.objects.get(pk=q.pk)


def _duration(label, minutes):
    return ExamDuration.objects.create(
        exam_type='WASSCE', subject=SUBJECT, paper_label=label, minutes=minutes,
        basis=ExamDuration.BASIS_RECOMMENDED, approved_at=timezone.now())


@pytest.fixture
def biology_full_exam(db):
    obj = _paper('Paper 1 (Objective)', ExamPaper.ROLE_OBJECTIVE)
    for n in range(1, 5):
        _q(obj, n, f'Objective item {n}', qtype=ExamQuestion.TYPE_MCQ)
    theory = _paper('Paper 2 (Essay)', ExamPaper.ROLE_THEORY)
    _q(theory, 1, 'Cells', part='(a)', marks=2, parent_stem='Question 1 lead-in')
    _q(theory, 1, 'Cells', part='(b)(i)', marks=3, parent_stem='Question 1 lead-in')
    for n in range(2, 6):
        _q(theory, n, f'Essay item {n}', part='(a)', marks=5)
    theory.section_rules = [{'label': 'Section A', 'questions': [1, 2, 3, 4], 'answer': 2},
                            {'label': 'Section B', 'questions': [5], 'answer': 1}]
    theory.save(update_fields=['section_rules'])
    prac = _paper('Paper 3 (Alternative to Practical)', ExamPaper.ROLE_PRACTICAL)
    _q(prac, 1, 'Specimen', part='(a)', marks=2, fmt=ExamQuestion.FORMAT_DRAWING)
    _q(prac, 1, 'Specimen', part='(b)', marks=3)
    for p, mins in ((obj, 60), (theory, 90), (prac, 60)):
        _duration(p.paper_label, mins)
    fe = FullExam.objects.create(exam_type='WASSCE', country='WA', subject=SUBJECT, year=YEAR,
                                 sitting='may_june', title='WASSCE Biology 2025 (May/June)', is_published=True)
    for pos, p in enumerate((obj, theory, prac), start=1):
        FullExamPaper.objects.create(full_exam=fe, paper=p, position=pos, role=p.paper_role)
    return fe


@pytest.fixture
def school_a(db):
    return org('School A')


@pytest.fixture
def school_student(school_a):
    return user('student@a.test', 'student', school_a)


@pytest.fixture
def solo_student(db):
    return user('solo@x.test', 'student')


@pytest.fixture
def teacher_same_school(school_a):
    return user('teacher@a.test', 'teacher', school_a)


@pytest.fixture
def reviewer(db):
    return user('reviewer@x.test', 'exam_reviewer')


def code_grant(u, attempts=1):
    now = timezone.now()
    return ExamAccessGrant.objects.create(
        user=u, source=ExamAccessGrant.SOURCE_CODE, attempts_allowed=attempts,
        starts_at=now - timedelta(minutes=1), expires_at=now + timedelta(days=30))


__all__ = ['SimpleNamespace', 'biology_full_exam', 'school_student', 'solo_student', 'teacher_same_school',
           'reviewer', 'code_grant', 'exam_env', 'school_a']
