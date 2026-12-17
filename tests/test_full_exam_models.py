from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.exambank.models import (ExamPracticeAttempt, ExamSession, FullExamAttempt, ResultCertificate,
                                  WrittenAnswer)

from .full_exam_helpers import (biology_full_exam, code_grant, reviewer, school_a,  # noqa: F401 (fixtures)
                                school_student, solo_student, teacher_same_school)


def _attempt(fe, u, status=FullExamAttempt.STATUS_IN_PROGRESS):
    now = timezone.now()
    return FullExamAttempt.objects.create(user=u, full_exam=fe, status=status, started_at=now,
                                          window_ends_at=now + timedelta(days=fe.attempt_window_days))


def _session(u, attempt=None, position=0):
    return ExamSession.objects.create(
        user=u, mode='exam', kind=ExamSession.KIND_WRITTEN, exam_type='WASSCE', subject='Biology',
        started_at=timezone.now(), status=ExamSession.STATUS_SUBMITTED, full_exam_attempt=attempt,
        position=position)


def _written(session, **kw):
    data = dict(session=session, question_key='xb-1', question_number=1, part_label='(a)', max_marks=3)
    data.update(kw)
    return WrittenAnswer.objects.create(**data)


def test_fixture_builds_three_papers(biology_full_exam):
    papers = list(biology_full_exam.papers.all())
    assert [p.role for p in papers] == ['objective', 'theory', 'practical']
    assert papers[1].paper.section_rules[0]['answer'] == 2


def test_written_answer_marks_must_be_within_max(solo_student):
    s = _session(solo_student)
    with pytest.raises(IntegrityError), transaction.atomic():
        _written(s, ai_marks=4, max_marks=3)
    with pytest.raises(IntegrityError), transaction.atomic():
        _written(s, final_marks=4, max_marks=3)
    ok = _written(s, ai_marks=3, final_marks=0, max_marks=3)
    assert ok.status == 'awaiting_ai' and ok.ai_status == 'pending'


def test_written_answer_unique_per_session_key(solo_student):
    s = _session(solo_student)
    _written(s)
    with pytest.raises(IntegrityError), transaction.atomic():
        _written(s)


def test_one_in_progress_attempt_per_user_per_exam(biology_full_exam, solo_student, school_student):
    _attempt(biology_full_exam, solo_student)
    with pytest.raises(IntegrityError), transaction.atomic():
        _attempt(biology_full_exam, solo_student)
    _attempt(biology_full_exam, school_student)  # another user is fine
    done = FullExamAttempt.objects.get(user=solo_student)
    done.status = FullExamAttempt.STATUS_FINAL
    done.save()
    again = _attempt(biology_full_exam, solo_student)  # a finished one frees the slot
    assert again.papers_taken == 0 and again.skipped_positions == []


def test_sittings_link_to_attempt(biology_full_exam, solo_student):
    a = _attempt(biology_full_exam, solo_student)
    s = _session(solo_student, a, position=2)
    assert list(a.sittings.all()) == [s]


def _practice(u):
    return ExamPracticeAttempt.objects.create(
        student=u, client_id='c1', paper_seed='s', exam_type='WASSCE', subject='Biology', total=2, correct=1,
        percentage=Decimal('50.0'))


def _cert_kwargs(u, **kw):
    data = dict(code='ABCD2345', student=u, candidate_name='A B', exam_type='WASSCE', subject='Biology',
                correct=1, total=2, percentage=Decimal('50.0'), sat_at=timezone.now())
    data.update(kw)
    return data


def test_certificate_needs_exactly_one_link(biology_full_exam, solo_student):
    with pytest.raises(IntegrityError), transaction.atomic():
        ResultCertificate.objects.create(**_cert_kwargs(solo_student))
    prac = _practice(solo_student)
    full = _attempt(biology_full_exam, solo_student)
    with pytest.raises(IntegrityError), transaction.atomic():
        ResultCertificate.objects.create(**_cert_kwargs(solo_student, attempt=prac, full_attempt=full))
    cert = ResultCertificate.objects.create(**_cert_kwargs(solo_student, full_attempt=full))
    assert full.certificate == cert and cert.attempt is None


def test_existing_certificate_rows_still_valid(solo_student):
    prac = _practice(solo_student)
    cert = ResultCertificate.objects.create(**_cert_kwargs(solo_student, attempt=prac))
    assert prac.certificate == cert and cert.full_attempt is None


def test_code_grant_helper(solo_student):
    g = code_grant(solo_student, attempts=2)
    assert g.attempts_left == 2 and g.source == 'code'
