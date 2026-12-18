"""Combined full exam result (spec §9): weighting, Not taken papers,
provisional AI marks, certificates, report rows and the result PDF."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import GuardianLink
from apps.exambank.models import (ExamPaper, ExamPracticeAttempt, ExamSession, FullExamAttempt, ResultCertificate,
                                  WrittenAnswer)
from apps.exambank.services import certificates, full_exams
from apps.exambank.services.simulator import calculate_waec_grade

from .exambank_helpers import org, user
from .full_exam_helpers import (SUBJECT, biology_full_exam, exam_env, school_a, school_student,  # noqa: F401
                                solo_student, teacher_same_school)

pytestmark = pytest.mark.django_db

FINAL = FullExamAttempt.STATUS_FINAL
PROVISIONAL = FullExamAttempt.STATUS_PROVISIONAL


@pytest.fixture
def maxes(monkeypatch):
    """Paper maxima of the weighting example: objective 4 (the fixture's own),
    theory 20, practical 10."""
    real = full_exams.paper_max_marks
    by_role = {ExamPaper.ROLE_THEORY: Decimal('20'), ExamPaper.ROLE_PRACTICAL: Decimal('10')}
    monkeypatch.setattr(full_exams, 'paper_max_marks', lambda fp: by_role.get(fp.role) or real(fp))


def _attempt(student, fe, status=FINAL, skipped=()):
    now = timezone.now()
    return FullExamAttempt.objects.create(
        user=student, full_exam=fe, status=status, started_at=now - timedelta(hours=3),
        window_ends_at=now + timedelta(days=14), finished_at=now, skipped_positions=list(skipped),
        papers_taken=3 - len(skipped))


def _sitting(attempt, pos, *, correct=0, total=0):
    fp = attempt.full_exam.papers.get(position=pos)
    kind = ExamSession.KIND_PAPER if fp.role == ExamPaper.ROLE_OBJECTIVE else ExamSession.KIND_WRITTEN
    now = timezone.now()
    return ExamSession.objects.create(
        user=attempt.user, mode=ExamSession.MODE_EXAM, kind=kind, exam_type='WASSCE', subject=SUBJECT,
        paper=fp.paper, started_at=now - timedelta(hours=1), status=ExamSession.STATUS_SUBMITTED,
        submitted_at=now, correct=correct, total=total, full_exam_attempt=attempt, position=pos)


def _row(s, key, max_marks, *, final=None, ai=None, selected=True, confirmed=True, number=1, photo_only=False):
    return WrittenAnswer.objects.create(
        session=s, question_key=key, question_number=number, part_label='(a)', stem_snapshot=f'Stem {key}',
        max_marks=max_marks, marking_scheme_snapshot=f'Scheme {key}', model_answer_snapshot=f'Model {key}',
        text='' if photo_only else f'Answer {key}', selected=selected, final_marks=final, ai_marks=ai,
        ai_feedback=f'AI says {key}' if ai is not None else '', marker_comment='Well argued.' if confirmed else '',
        ai_status=WrittenAnswer.AI_DONE if ai is not None else WrittenAnswer.AI_SKIPPED,
        status=WrittenAnswer.STATUS_CONFIRMED if confirmed else WrittenAnswer.STATUS_AWAITING_HUMAN)


def _example(student, fe, status=FINAL, skipped=()):
    """Objective 3/4, theory 10, practical 5 (unless skipped)."""
    a = _attempt(student, fe, status=status, skipped=skipped)
    _sitting(a, 1, correct=3, total=4)
    theory = _sitting(a, 2)
    _row(theory, 'q2', 5, final=Decimal('5'), number=2)
    _row(theory, 'q5', 5, final=Decimal('5'), number=5)
    _row(theory, 'q3', 5, selected=False, number=3)   # not chosen: never counts
    if 3 not in skipped:
        prac = _sitting(a, 3)
        _row(prac, 'p1a', 2, final=Decimal('2'))
        _row(prac, 'p1b', 3, final=Decimal('3'), number=2)
    return a


def _named(email, org=None, role='student'):
    return user(email, role, org, first_name='Ama', last_name='Mensah')


def _web(u):
    c = Client()
    c.force_login(u)
    return c


def _set_weights(fe, *weights):
    for pos, w in enumerate(weights, start=1):
        fe.papers.filter(position=pos).update(weight=w)


# ── Weighting ──────────────────────────────────────────────────────────

def test_weighting_default_and_override(biology_full_exam, solo_student, maxes):
    a = full_exams.compute_result(_example(solo_student, biology_full_exam))
    a.refresh_from_db()
    assert a.percentage == Decimal('52.9')          # (3 + 10 + 5) / 34
    assert a.max_marks == Decimal('34') and a.total_marks == Decimal('18')
    assert a.grade == calculate_waec_grade(52.9)['grade'] and a.grade
    scores = full_exams.paper_scores(a)
    assert [(s['position'], s['taken'], s['marks'], s['max'], s['status']) for s in scores] == [
        (1, True, Decimal('3'), Decimal('4'), 'final'), (2, True, Decimal('10'), Decimal('20'), 'final'),
        (3, True, Decimal('5'), Decimal('10'), 'final')]

    _set_weights(biology_full_exam, Decimal('1'), Decimal('1'), Decimal('1'))
    # As if the weights had been set before the attempt ended (its snapshot).
    FullExamAttempt.objects.filter(pk=a.pk).update(paper_snapshot=[])
    a = full_exams.compute_result(FullExamAttempt.objects.get(pk=a.pk))
    a.refresh_from_db()
    assert a.percentage == Decimal('58.3')          # (0.75 + 0.5 + 0.5) / 3
    assert a.max_marks == Decimal('3')


def test_skipped_paper_counts_zero_and_no_grade(biology_full_exam, solo_student, maxes):
    a = full_exams.compute_result(_example(solo_student, biology_full_exam, skipped=[3]))
    a.refresh_from_db()
    practical = full_exams.paper_scores(a)[2]
    assert practical['taken'] is False and practical['status'] == 'not_taken' and practical['marks'] == 0
    assert a.max_marks == Decimal('34')            # weights of all papers
    assert a.percentage == Decimal('38.2')         # (3 + 10) / 34
    assert a.grade == ''


def test_provisional_uses_ai_marks_and_has_no_grade(biology_full_exam, solo_student, maxes):
    a = _attempt(solo_student, biology_full_exam, status=PROVISIONAL)
    _sitting(a, 1, correct=3, total=4)
    theory = _sitting(a, 2)
    _row(theory, 'q2', 5, final=Decimal('5'), number=2)
    _row(theory, 'q5', 5, ai=Decimal('4.5'), confirmed=False, number=5)
    prac = _sitting(a, 3)
    _row(prac, 'p1a', 2, confirmed=False, photo_only=True)     # no AI mark: counts 0 for now
    _row(prac, 'p1b', 3, final=Decimal('3'), number=2)
    a = full_exams.compute_result(a)
    a.refresh_from_db()
    scores = full_exams.paper_scores(a)
    assert scores[1]['marks'] == Decimal('9.5') and scores[1]['status'] == 'provisional'
    assert scores[2]['marks'] == Decimal('3') and scores[2]['status'] == 'provisional'
    assert scores[0]['status'] == 'final'
    assert a.grade == ''
    assert a.percentage == Decimal('45.6')         # (3 + 9.5 + 3) / 34



def test_confirming_a_mark_updates_the_provisional_total(biology_full_exam, solo_student, maxes):
    from apps.exambank.services import written_marking
    a = _attempt(solo_student, biology_full_exam, status=PROVISIONAL)
    _sitting(a, 1, correct=3, total=4)
    theory = _sitting(a, 2)
    first = _row(theory, 'q2', 5, ai=Decimal('1'), confirmed=False, number=2)
    _row(theory, 'q5', 5, ai=Decimal('1'), confirmed=False, number=5)
    _sitting(a, 3)
    a = full_exams.compute_result(a)
    before = a.percentage
    WrittenAnswer.objects.filter(pk=first.pk).update(final_marks=Decimal('5'), status=WrittenAnswer.STATUS_CONFIRMED)
    a = written_marking.refresh_attempt_status(a)   # still provisional: q5 is not confirmed
    assert a.status == PROVISIONAL and a.percentage > before


def test_result_page_badges_and_no_grade_line(biology_full_exam, solo_student, maxes):
    a = _attempt(solo_student, biology_full_exam, status=PROVISIONAL, skipped=[3])
    _sitting(a, 1, correct=3, total=4)
    theory = _sitting(a, 2)
    _row(theory, 'q2', 5, final=Decimal('5'), number=2)
    _row(theory, 'q5', 5, ai=Decimal('4'), confirmed=False, number=5)
    _row(theory, 'q4', 5, confirmed=False, number=4, photo_only=True)
    full_exams.compute_result(a)
    html = _web(solo_student).get(f'/exams/full/{a.pk}/').content.decode()
    assert 'data-testid="full-exam-result"' in html
    assert 'Provisional — awaiting marker confirmation' in html
    assert 'Not taken' in html and 'Final' in html
    assert 'No overall grade — not all papers taken' in html
    assert 'AI says q5' in html and 'Well argued.' in html
    assert 'Scheme q2' in html and 'Model q2' in html
    assert 'Awaiting marker' in html and 'Awaiting teacher' not in html
    other = _web(user('other@x.test', 'student'))
    assert other.get(f'/exams/full/{a.pk}/').status_code == 404


# ── Certificates ───────────────────────────────────────────────────────

def test_certificate_only_for_final_complete_attempt(biology_full_exam, maxes):
    student = _named('ama@x.test')
    provisional = _example(student, biology_full_exam, status=PROVISIONAL)
    full_exams.compute_result(provisional)
    with pytest.raises(ValidationError) as err:
        certificates.issue_full(student, provisional.pk)
    assert err.value.code == 'cert_not_final'
    FullExamAttempt.objects.filter(pk=provisional.pk).update(status=FullExamAttempt.STATUS_ABANDONED)

    skipped = full_exams.compute_result(_example(student, biology_full_exam, skipped=[3]))
    with pytest.raises(ValidationError) as err:
        certificates.issue_full(student, skipped.pk)
    assert err.value.code == 'cert_incomplete'
    with pytest.raises(ValidationError) as err:   # someone else's attempt
        certificates.issue_full(_named('kofi@x.test'), skipped.pk)
    assert err.value.code == 'not_found'

    done = full_exams.compute_result(_example(student, biology_full_exam))
    api = APIClient()
    api.force_authenticate(student)
    r = api.post('/api/v1/exam-bank/certificates/', {'full_attempt_id': str(done.pk)}, format='json')
    assert r.status_code == 201, r.content
    cert = ResultCertificate.objects.get(code=r.json()['code'])
    assert cert.full_attempt_id == done.pk and cert.attempt_id is None
    assert (cert.correct, cert.total, cert.percentage) == (18, 34, Decimal('52.9'))
    assert cert.grade == calculate_waec_grade(52.9)['grade']
    assert certificates.issue_full(student, done.pk).pk == cert.pk     # idempotent
    page = Client().get(f'/verify/result/{cert.code}/').content.decode()
    assert 'Full exam (3 papers)' in page
    pdf = _web(student).get(f'/exams/certificates/{cert.code}.pdf')
    assert pdf.status_code == 200 and pdf.content[:4] == b'%PDF'

    page = _web(student).get(f'/exams/full/{done.pk}/').content.decode()
    assert f'/exams/certificates/{cert.code}.pdf' in page
    certificates.revoke(cert, actor=user('root@x.test', 'superadmin'), reason='Mistaken score')
    page = _web(student).get(f'/exams/full/{done.pk}/').content.decode()
    assert 'data-testid="fx-cert-revoked"' in page
    assert f'/exams/certificates/{cert.code}.pdf' not in page and 'Get a shareable certificate' not in page


def test_objective_paper_of_full_exam_gets_no_standalone_certificate(biology_full_exam):
    from django.core.exceptions import PermissionDenied

    from apps.exambank.services import sessions

    from .full_exam_helpers import code_grant
    student = _named('ama@x.test')
    code_grant(student)
    _attempt_row, s1, _resumed = full_exams.start(student, biology_full_exam)
    sessions.submit(s1, ExamSession.REASON_TIME_UP)
    s1.refresh_from_db()
    assert s1.attempt_id and s1.full_exam_attempt_id   # its practice row is kept (reports, review)
    with pytest.raises(PermissionDenied):
        certificates.issue(student, s1.attempt_id)
    assert not ResultCertificate.objects.exists()


def test_page_load_that_ends_the_attempt_shows_the_computed_result(biology_full_exam, solo_student):
    from apps.exambank.services import sessions

    from .full_exam_helpers import code_grant
    code_grant(solo_student)
    a, s1, _resumed = full_exams.start(solo_student, biology_full_exam)
    sessions.submit(s1, ExamSession.REASON_TIME_UP)          # on-commit hook not run: attempt still open
    ExamSession.objects.filter(pk=s1.pk).update(correct=3, total=4)
    FullExamAttempt.objects.filter(pk=a.pk).update(window_ends_at=timezone.now() - timedelta(minutes=1))
    assert FullExamAttempt.objects.get(pk=a.pk).status == FullExamAttempt.STATUS_IN_PROGRESS
    html = _web(solo_student).get(f'/exams/full/{a.pk}/').content.decode()   # _settle ends it on this load
    done = FullExamAttempt.objects.get(pk=a.pk)
    assert done.percentage == Decimal('12.5')                  # 3/4 x 4 of 4 + 15 + 5
    assert 'data-testid="full-exam-result"' in html and '12.5%' in html


# ── Reports ────────────────────────────────────────────────────────────

def test_report_shows_one_row_per_full_attempt(biology_full_exam, school_student, teacher_same_school, maxes):
    a = full_exams.compute_result(_example(school_student, biology_full_exam))
    title = biology_full_exam.title
    assert not ExamPracticeAttempt.objects.filter(student=school_student).exists()   # written: no rows

    mine = _web(school_student).get('/reports/').content.decode()
    assert mine.count('data-full-exam-row') == 1 and title in mine and '52.9%' in mine

    parent = user('parent@x.test', 'parent')
    GuardianLink.objects.create(guardian=parent, student=school_student, status=GuardianLink.STATUS_APPROVED)
    theirs = _web(parent).get(f'/reports/?student={school_student.pk}').content.decode()
    assert theirs.count('data-full-exam-row') == 1 and '52.9%' in theirs

    cls = _web(teacher_same_school).get('/exams/reports/').content.decode()
    assert cls.count('data-full-exam-row') == 1 and title in cls and a.grade in cls
    other_school = user('t@b.test', 'teacher', org('School B'))
    assert 'data-full-exam-row' not in _web(other_school).get('/exams/reports/').content.decode()

    # Class exports carry the same rows (CSV, Excel, PDF) and the student report too.
    t = _web(teacher_same_school)
    csv_text = t.get('/exams/reports/export/?file=csv').content.decode('utf-8-sig')
    assert 'Full exams' in csv_text and title in csv_text and '52.9' in csv_text
    for kind in ('xlsx', 'pdf'):
        r = t.get(f'/exams/reports/export/?file={kind}')
        assert r.status_code == 200 and len(r.content) > 100
    assert t.get(f'/exams/reports/students/{school_student.pk}/pdf/').status_code == 200
    from apps.exambank.services import reports
    sheets = dict((name, rows) for name, _head, rows in reports.student_sheets(school_student))
    assert [r[3] for r in sheets['Full exams']] == [title]

    # A provisional attempt shows its status and no grade.
    FullExamAttempt.objects.filter(pk=a.pk).update(status=PROVISIONAL, grade='')
    cls = _web(teacher_same_school).get('/exams/reports/').content.decode()
    assert 'Provisional' in cls and '—' in cls


# ── PDF ────────────────────────────────────────────────────────────────

def test_result_pdf_downloads_for_owner_and_404_for_others(biology_full_exam, school_student, teacher_same_school,
                                                           maxes):
    a = full_exams.compute_result(_example(school_student, biology_full_exam, skipped=[3]))
    url = f'/exams/full/{a.pk}/result.pdf'
    r = _web(school_student).get(url)
    assert r.status_code == 200 and r['Content-Type'] == 'application/pdf' and r.content[:4] == b'%PDF'
    assert r['Content-Disposition'].startswith('attachment')
    inline = _web(school_student).get(url + '?inline=1')
    assert inline['Content-Disposition'].startswith('inline')
    assert _web(teacher_same_school).get(url).status_code == 404
    assert _web(user('x@y.test', 'student')).get(url).status_code == 404
    assert Client().get(url).status_code == 302   # sign in first


# ── Publish checklist: papers must belong to the exam ──────────────────

def test_publish_flags_paper_from_another_exam(biology_full_exam):
    fe = biology_full_exam
    assert full_exams.publish_problems(fe) == []
    ExamPaper.objects.filter(pk=fe.papers.get(position=2).paper_id).update(subject='biology')   # case only: fine
    assert full_exams.publish_problems(fe) == []
    ExamPaper.objects.filter(pk=fe.papers.get(position=2).paper_id).update(year=2024)
    ExamPaper.objects.filter(pk=fe.papers.get(position=3).paper_id).update(subject='Chemistry')
    problems = full_exams.publish_problems(fe)
    assert 'paper_mismatch:2' in problems and 'paper_mismatch:3' in problems
    assert 'paper_mismatch:1' not in problems
    assert full_exams.problem_message('paper_mismatch:2') == (
        'Paper 2 is not from this exam: its exam, subject or year is different.')


def test_result_keeps_paper_snapshot_after_bank_edits(biology_full_exam, solo_student, monkeypatch):
    """Max marks and weights are frozen when the attempt ends: editing a
    part's marks (or a weight) afterwards changes neither the stored result
    nor the result page."""
    from .full_exam_helpers import code_grant
    code_grant(solo_student)
    a, s1, _ = full_exams.start(solo_student, biology_full_exam)
    s1.correct, s1.total = 3, 4
    s1.status, s1.submitted_at = ExamSession.STATUS_SUBMITTED, timezone.now()
    s1.save(update_fields=['correct', 'total', 'status', 'submitted_at'])
    a = full_exams.stop(solo_student, a)
    a.refresh_from_db()
    assert [p['position'] for p in a.paper_snapshot] == [1, 2, 3]
    theory_max = Decimal(a.paper_snapshot[1]['max'])
    assert theory_max == Decimal('15') and a.paper_snapshot[1]['paper_label'] == 'Paper 2 (Essay)'
    before = (a.percentage, a.max_marks, a.total_marks)
    page_before = _result_html(solo_student, a)

    theory = biology_full_exam.papers.get(position=2).paper
    from apps.exambank.models import ExamQuestion
    ExamQuestion.objects.filter(paper=theory).update(marks=50)
    _set_weights(biology_full_exam, Decimal('1'), Decimal('7'), Decimal('1'))
    a = full_exams.compute_result(FullExamAttempt.objects.get(pk=a.pk))
    a.refresh_from_db()
    assert (a.percentage, a.max_marks, a.total_marks) == before
    assert [sc['max'] for sc in full_exams.paper_scores(a)][1] == theory_max
    assert _result_html(solo_student, a) == page_before


def _result_html(u, a):
    c = Client()
    c.force_login(u)
    r = c.get(f'/exams/full/{a.pk}/')
    assert r.status_code == 200
    import re
    return re.sub(r'csrfmiddlewaretoken" value="[^"]+"|nonce="[^"]+"', '', r.content.decode())
