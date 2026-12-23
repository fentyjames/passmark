"""Exam practice reports: per-paper question detail, a student's full report,
and the class view teachers and admins use.

Who sees what (the only place that decides it):
* a student sees their own papers;
* superadmin / platform admin (admin with no organisation) see every student;
* teachers and institution admins see students of their own organisation;
* a parent/guardian sees, read-only, each child whose GuardianLink is
  APPROVED (apps/accounts/guardians.py) -- never class reports or deletes.
Anything else is out of scope and the views answer 404.

Deleting results (students never can):
* a Study-mode (practice) result: any staff viewer in scope deletes it;
* a Timed (exam) result: a superadmin deletes it; a teacher or admin can
  only *request* it, and a superadmin approves or rejects the request.
Every delete, request and decision writes a hash-chained audit row.
"""
import csv
import html
import io
from typing import Dict, List, Optional

from django.db.models import Avg, Count, Max, Prefetch, Q, prefetch_related_objects
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts import guardians
from apps.accounts.permissions import is_platform_staff, organization_suspended

from ..models import ExamAttemptItem, ExamPracticeAttempt, FullExamAttempt

STAFF_ROLES = ('teacher', 'admin', 'superadmin')


def can_view_class_reports(user) -> bool:
    if not (user and getattr(user, 'is_authenticated', False) and user.is_active):
        return False
    if organization_suspended(user):
        return False
    if is_platform_staff(user):
        return True
    return getattr(user, 'role', '') in STAFF_ROLES and bool(getattr(user, 'organization_id', None))


def is_superadmin(user) -> bool:
    return bool(user and getattr(user, 'is_authenticated', False) and user.is_active
                and (user.is_superuser or getattr(user, 'role', '') == 'superadmin'))


def staff_attempts(viewer):
    """Papers a staff viewer may act on (other people's, in their scope)."""
    if not can_view_class_reports(viewer):
        return ExamPracticeAttempt.objects.none()
    qs = ExamPracticeAttempt.objects.select_related('student', 'delete_requested_by')
    if is_platform_staff(viewer):
        return qs
    return qs.filter(student__organization_id=viewer.organization_id)


def is_exam_result(attempt) -> bool:
    return attempt.mode != 'practice'


class DeleteRejected(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _snapshot(a):
    return {'student_id': str(a.student_id), 'student_email': a.student.email, 'exam_type': a.exam_type,
            'subject': a.subject, 'mode': a.mode, 'percentage': float(a.percentage), 'grade': a.grade,
            'total': a.total, 'correct': a.correct, 'submitted_at': a.submitted_at.isoformat()}


def request_or_delete(viewer, attempt_id, reason: str = '', request=None) -> str:
    """Delete a result now, or file a deletion request for a superadmin.
    Returns 'deleted' or 'requested'; raises DeleteRejected."""
    from django.db import transaction

    from apps.accounts.audit_chain import record_admin_action
    reason = (reason or '').strip()[:300]
    with transaction.atomic():
        a = staff_attempts(viewer).select_for_update(of=('self',)).filter(pk=attempt_id).first()
        if a is None:
            raise DeleteRejected('not_found')
        if is_exam_result(a) and not is_superadmin(viewer):
            if a.delete_requested_at:
                raise DeleteRejected('already_requested')
            if not reason:
                raise DeleteRejected('reason_required')
            a.delete_requested_by, a.delete_requested_at, a.delete_reason = viewer, timezone.now(), reason
            a.save(update_fields=['delete_requested_by', 'delete_requested_at', 'delete_reason'])
            record_admin_action(viewer, 'EXAM_RESULT_DELETE_REQUEST', 'exam_attempt', str(a.pk),
                                before=_snapshot(a), reason=reason, request=request)
            return 'requested'
        before = _snapshot(a)
        pk = str(a.pk)
        a.delete()
        record_admin_action(viewer, 'EXAM_RESULT_DELETE', 'exam_attempt', pk, before=before, reason=reason,
                            request=request)
        return 'deleted'


def decide_delete(viewer, attempt_id, approve: bool, request=None) -> str:
    """Superadmin decision on a pending exam-result deletion."""
    from django.db import transaction

    from apps.accounts.audit_chain import record_admin_action
    if not is_superadmin(viewer):
        raise DeleteRejected('forbidden')
    with transaction.atomic():
        a = (staff_attempts(viewer).select_for_update(of=('self',))
             .filter(pk=attempt_id, delete_requested_at__isnull=False).first())
        if a is None:
            raise DeleteRejected('not_pending')
        before = dict(_snapshot(a), requested_by=str(a.delete_requested_by_id or ''), request_reason=a.delete_reason)
        pk = str(a.pk)
        if approve:
            a.delete()
            record_admin_action(viewer, 'EXAM_RESULT_DELETE_APPROVE', 'exam_attempt', pk, before=before,
                                request=request)
            return 'approved'
        a.delete_requested_by, a.delete_requested_at, a.delete_reason = None, None, ''
        a.save(update_fields=['delete_requested_by', 'delete_requested_at', 'delete_reason'])
        record_admin_action(viewer, 'EXAM_RESULT_DELETE_REJECT', 'exam_attempt', pk, before=before,
                            request=request)
        return 'rejected'


def pending_deletions(viewer):
    if not is_superadmin(viewer):
        return ExamPracticeAttempt.objects.none()
    return staff_attempts(viewer).filter(delete_requested_at__isnull=False).order_by('delete_requested_at')


def attempts_in_scope(viewer):
    """Papers the viewer may open: their own plus, for staff, their students'."""
    qs = ExamPracticeAttempt.objects.select_related('student')
    if can_view_class_reports(viewer) and is_platform_staff(viewer):
        return qs
    q = Q(student=viewer)
    if can_view_class_reports(viewer):
        q |= Q(student__organization_id=viewer.organization_id)
    if guardians.is_guardian_role(viewer):
        q |= Q(student_id__in=guardians.child_ids_of(viewer))
    return qs.filter(q)


def can_view_student(viewer, student) -> bool:
    if student.pk == viewer.pk:
        return True
    if guardians.is_guardian_role(viewer) and guardians.is_guardian_of(viewer, student):
        return True
    if not can_view_class_reports(viewer):
        return False
    return is_platform_staff(viewer) or (student.organization_id == viewer.organization_id)


def student_name(u) -> str:
    return (u.get_full_name() or '').strip() or u.email


def student_identity(u, school_code=None) -> Dict:
    """National ID (masked -- the full number never leaves in a report),
    class level and age for report headers and exports."""
    from apps.accounts.levels import effective_level, mask_identifier
    lv = effective_level(u, school_code)
    return {'national_id': mask_identifier(getattr(u, 'national_id_number', '')),
            'class_level': lv['label'], 'age': lv['age']}


def identities_for(student_ids) -> Dict:
    """student_id -> student_identity(), in two queries for any number."""
    from types import SimpleNamespace
    from django.contrib.auth import get_user_model
    from apps.accounts.levels import school_levels
    ids = list(student_ids)
    school = school_levels(ids)
    out = {}
    for row in get_user_model().objects.filter(pk__in=ids).values(
            'id', 'national_id_number', 'date_of_birth', 'class_level', 'role'):
        u = SimpleNamespace(pk=row['id'], **{k: row[k] for k in row if k != 'id'})
        out[row['id']] = student_identity(u, school.get(row['id'], ''))
    return out


def identity_text(ident) -> str:
    parts = []
    if ident.get('national_id'):
        parts.append(_('National ID: %(id)s') % {'id': ident['national_id']})
    if ident.get('class_level'):
        parts.append(_('Class: %(level)s') % {'level': ident['class_level']})
    if ident.get('age') is not None:
        parts.append(_('Age: %(age)s') % {'age': ident['age']})
    return '  ·  '.join(parts)


# ── Data ───────────────────────────────────────────────────────────────

def _attempt_item_qs(attempt):
    # Use a prefetched set when the caller batch-loaded items (student_sheets).
    if 'items' in getattr(attempt, '_prefetched_objects_cache', {}):
        return attempt.items.all()
    return attempt.items.select_related('question').all()


def attempt_items(attempt, viewer=None) -> List[Dict]:
    """`viewer`: who is looking (default the candidate); decides the
    View original paper links (services/paper_viewer.py)."""
    items = list(_attempt_item_qs(attempt))
    # Open "problem with this question" reports by the candidate who sat it
    # (services/question_reports.py); only they see the Report button.
    from .question_reports import reported_question_ids
    reported = reported_question_ids(attempt.student, {it.question_id for it in items if it.question_id})
    # Original paper each question came from, when the candidate may view it
    # (services/paper_viewer.py: rights confirmed, in their scope).
    from .paper_viewer import viewable_ids
    paper_of = {it.pk: str(it.question.paper_id) for it in items if it.question_id and it.question.paper_id}
    allowed = viewable_ids(viewer or attempt.student, paper_of.values())
    rows = []
    for i, it in enumerate(items):
        text = it.question_text or (it.question.stem if it.question_id and it.question else '')
        rows.append({
            'number': i + 1, 'topic': it.topic, 'question': text,
            'chosen': it.chosen_answer, 'correct_answer': it.correct_answer,
            'answered': it.answered, 'is_correct': it.is_correct,
            'status': 'correct' if it.is_correct else ('wrong' if it.answered else 'skipped'),
            'snapshot': bool(it.question_text),
            'item_id': it.pk, 'reportable': bool(it.question_id), 'reported': it.question_id in reported,
            'year': it.question.year if it.question_id else None,
            'question_number': it.question.question_number if it.question_id else None,
            'paper_id': paper_of.get(it.pk) if paper_of.get(it.pk) in allowed else None,
        })
    return rows


def attempt_topics(attempt) -> List[Dict]:
    out = []
    for r in (attempt.items.exclude(topic='').values('topic')
              .annotate(n=Count('id'), right=Count('id', filter=Q(is_correct=True))).order_by('topic')):
        out.append({'topic': r['topic'], 'total': r['n'], 'correct': r['right'],
                    'pct': round(r['right'] * 100.0 / r['n'], 1) if r['n'] else 0})
    return out


def student_summary(student) -> Dict:
    attempts = ExamPracticeAttempt.objects.filter(student=student)
    agg = attempts.aggregate(n=Count('id'), avg=Avg('percentage'), best=Max('percentage'))
    subjects = []
    for r in (attempts.values('exam_type', 'subject')
              .annotate(n=Count('id'), avg=Avg('percentage'), best=Max('percentage'))
              .order_by('exam_type', 'subject')):
        subjects.append({'exam_type': r['exam_type'], 'subject': r['subject'], 'attempts': r['n'],
                         'average': round(float(r['avg'] or 0), 1), 'best': float(r['best'] or 0)})
    items = ExamAttemptItem.objects.filter(attempt__student=student)
    totals = items.aggregate(q=Count('id'), answered=Count('id', filter=Q(answered=True)),
                             right=Count('id', filter=Q(is_correct=True)))
    quiz_attempts_list = []
    quiz_agg = {'n': 0, 'avg': None, 'best': None}
    try:
        from apps.quizzes.models import QuizAttempt
        q_qs = QuizAttempt.objects.filter(
            student=student,
            status__in=[QuizAttempt.STATUS_COMPLETED, QuizAttempt.STATUS_GRADED],
        ).select_related('quiz').order_by('-submitted_at', '-started_at')
        quiz_agg = q_qs.aggregate(n=Count('id'), avg=Avg('percentage'), best=Max('percentage'))
        quiz_attempts_list = list(q_qs[:100])
    except Exception:
        pass
    return {
        'student': student, 'name': student_name(student),
        'attempts': list(attempts), 'count': agg['n'] or 0,
        'average': round(float(agg['avg'] or 0), 1) if agg['n'] else None,
        'best': float(agg['best'] or 0) if agg['n'] else None,
        'subjects': subjects,
        'questions_seen': totals['q'], 'questions_answered': totals['answered'],
        'questions_correct': totals['right'],
        'quiz_attempts': quiz_attempts_list,
        'quiz_count': quiz_agg['n'] or 0,
        'quiz_average': round(float(quiz_agg['avg'] or 0), 1) if quiz_agg['n'] else None,
        'quiz_best': float(quiz_agg['best'] or 0) if quiz_agg['n'] else None,
    }


def class_rows(viewer, *, q: str = '', exam_type: str = '', subject: str = '', student_id: Optional[str] = None):
    if not can_view_class_reports(viewer):
        return ExamPracticeAttempt.objects.none()
    qs = attempts_in_scope(viewer)
    if not is_platform_staff(viewer):
        # Staff page: students of the organisation, not the viewer's own practice.
        qs = qs.filter(student__organization_id=viewer.organization_id)
    if q:
        qs = qs.filter(Q(student__email__icontains=q) | Q(student__first_name__icontains=q)
                       | Q(student__last_name__icontains=q))
    if exam_type:
        qs = qs.filter(exam_type=exam_type)
    if subject:
        qs = qs.filter(subject__iexact=subject)
    if student_id:
        qs = qs.filter(student_id=student_id)
    return qs.order_by('-submitted_at')


def class_quiz_rows(viewer, *, q: str = '', exam_type: str = '', subject: str = '', student_id: Optional[str] = None):
    """Completed/graded standalone QuizAttempts in the staff viewer's scope."""
    from apps.quizzes.models import QuizAttempt

    if not can_view_class_reports(viewer):
        return QuizAttempt.objects.none()
    qs = QuizAttempt.objects.filter(
        status__in=[QuizAttempt.STATUS_COMPLETED, QuizAttempt.STATUS_GRADED],
    ).select_related('quiz', 'student')
    if not is_platform_staff(viewer):
        qs = qs.filter(student__organization_id=viewer.organization_id)
    if q:
        qs = qs.filter(
            Q(student__email__icontains=q)
            | Q(student__first_name__icontains=q)
            | Q(student__last_name__icontains=q)
        )
    if exam_type:
        qs = qs.filter(quiz__exam_type=exam_type)
    if subject:
        qs = qs.filter(quiz__subject__iexact=subject)
    if student_id:
        qs = qs.filter(student_id=student_id)
    return qs.order_by('-submitted_at', '-started_at')


# ── Full exams: one row per attempt (written sittings have no ExamPracticeAttempt) ──

def full_status_label(status) -> str:
    return str({FullExamAttempt.STATUS_IN_PROGRESS: _('In progress'),
                FullExamAttempt.STATUS_AWAITING: _('Awaiting marking'),
                FullExamAttempt.STATUS_PROVISIONAL: _('Provisional'),
                FullExamAttempt.STATUS_FINAL: _('Final'),
                FullExamAttempt.STATUS_ABANDONED: _('Abandoned')}.get(status, status))


def _finished_full(qs):
    return (qs.exclude(status=FullExamAttempt.STATUS_IN_PROGRESS)
            .select_related('full_exam', 'user').order_by('-finished_at', '-started_at'))


def student_full_attempts(student):
    """A student's finished full exams (their own report, or an approved
    guardian's -- the caller has already checked can_view_student)."""
    return _finished_full(FullExamAttempt.objects.filter(user=student))


def class_full_rows(viewer, *, q: str = '', exam_type: str = '', subject: str = '',
                    student_id: Optional[str] = None):
    """Finished full exams in a staff viewer's scope (same rules as class_rows)."""
    if not can_view_class_reports(viewer):
        return FullExamAttempt.objects.none()
    qs = FullExamAttempt.objects.all()
    if not is_platform_staff(viewer):
        qs = qs.filter(user__organization_id=viewer.organization_id)
    if q:
        qs = qs.filter(Q(user__email__icontains=q) | Q(user__first_name__icontains=q)
                       | Q(user__last_name__icontains=q))
    if exam_type:
        qs = qs.filter(full_exam__exam_type=exam_type)
    if subject:
        qs = qs.filter(full_exam__subject__iexact=subject)
    if student_id:
        qs = qs.filter(user_id=student_id)
    return _finished_full(qs)


def full_rows(attempt_qs, limit=200) -> List[Dict]:
    """Display rows: title, status, percentage, grade (or '—')."""
    out = []
    for a in attempt_qs[:limit]:
        out.append({'id': a.pk, 'student': a.user, 'student_id': a.user_id, 'title': a.full_exam.title,
                    'exam_type': a.full_exam.exam_type, 'subject': a.full_exam.subject, 'status': a.status,
                    'status_label': full_status_label(a.status), 'percentage': a.percentage,
                    'grade': a.grade or '—', 'papers_taken': a.papers_taken,
                    'finished_at': a.finished_at or a.started_at})
    return out


def full_header() -> List[str]:
    return [_('Student'), _('Email'), _('Finished'), _('Exam'), _('Subject'), _('Full exam'), _('Papers taken'),
            _('Status'), _('Score %'), _('Grade')]


def full_cells(row) -> List:
    """One full_rows() row as export cells (CSV, Excel, PDF)."""
    return [student_name(row['student']), row['student'].email,
            timezone.localtime(row['finished_at']).strftime('%Y-%m-%d %H:%M'), row['exam_type'], row['subject'],
            row['title'], row['papers_taken'], row['status_label'], float(row['percentage']), row['grade']]


def per_student(attempt_qs) -> List[Dict]:
    out = []
    for r in (attempt_qs.order_by().values('student_id', 'student__email', 'student__first_name',
                                           'student__last_name')
              .annotate(n=Count('id'), avg=Avg('percentage'), best=Max('percentage'),
                        last=Max('submitted_at'))
              .order_by('student__last_name', 'student__first_name', 'student__email')):
        name = f"{r['student__first_name'] or ''} {r['student__last_name'] or ''}".strip() or r['student__email']
        out.append({'id': r['student_id'], 'name': name, 'email': r['student__email'], 'attempts': r['n'],
                    'average': round(float(r['avg'] or 0), 1), 'best': float(r['best'] or 0),
                    'last': r['last']})
    idents = identities_for(x['id'] for x in out)
    for x in out:
        x.update(idents.get(x['id']) or {'national_id': '', 'class_level': '', 'age': None})
    return out


# ── CSV ────────────────────────────────────────────────────────────────

def _cell(v):
    """Neutralise spreadsheet formulas (CSV injection)."""
    s = '' if v is None else str(v)
    return "'" + s if s[:1] in ('=', '+', '-', '@', '\t', '\r') else s


def class_csv(attempt_qs, limit=20000, full_qs=None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([_('Student'), _('Email'), _('National ID'), _('Class'), _('Exam'), _('Subject'), _('Mode'),
                _('Questions'), _('Answered'), _('Correct'), _('Score %'), _('Grade'), _('Time used (min)'),
                _('Submitted')])
    rows = list(attempt_qs[:limit])
    idents = identities_for({a.student_id for a in rows})
    for a in rows:
        ident = idents.get(a.student_id, {})
        w.writerow([_cell(student_name(a.student)), _cell(a.student.email), _cell(ident.get('national_id')),
                    _cell(ident.get('class_level')), a.exam_type, _cell(a.subject),
                    a.mode, a.total, a.answered, a.correct, float(a.percentage), a.grade,
                    round(a.time_used_seconds / 60, 1),
                    timezone.localtime(a.submitted_at).strftime('%Y-%m-%d %H:%M')])
    if full_qs is not None:
        fulls = full_rows(full_qs, limit=limit)
        if fulls:
            w.writerow([])
            w.writerow([_('Full exams')])
            w.writerow(full_header())
            for r in fulls:
                w.writerow([_cell(c) if isinstance(c, str) else c for c in full_cells(r)])
    return buf.getvalue()


# ── Excel (stdlib writer in utils/xlsx_export.py) ─────────────────────

def _when(dt):
    return timezone.localtime(dt).strftime('%Y-%m-%d %H:%M')


def _mode(a):
    return _('Study') if a.mode == 'practice' else _('Timed')


def _paper_header():
    return [_('Submitted'), _('Exam'), _('Subject'), _('Mode'), _('Questions'), _('Answered'), _('Correct'),
            _('Wrong'), _('Score %'), _('Grade'), _('Time used (min)')]


def _paper_row(a):
    return [_when(a.submitted_at), a.exam_type, a.subject, _mode(a), a.total, a.answered, a.correct,
            a.answered - a.correct, float(a.percentage), a.grade, round(a.time_used_seconds / 60, 1)]


def _question_header():
    return [_('Submitted'), _('Exam'), _('Subject'), '#', _('Topic'), _('Question'), _('Student answer'),
            _('Correct answer'), _('Result')]


def _question_rows(a):
    return [[_when(a.submitted_at), a.exam_type, a.subject, r['number'], r['topic'], r['question'], r['chosen'],
             r['correct_answer'], _status_label(r)] for r in attempt_items(a)]


def _ident_header():
    return [_('National ID'), _('Class'), _('Age')]


def _ident_row(ident):
    return [ident.get('national_id') or '', ident.get('class_level') or '',
            '' if ident.get('age') is None else ident['age']]


def attempt_sheets(attempt):
    topics = [[t['topic'], t['total'], t['correct'], t['pct']] for t in attempt_topics(attempt)]
    return [
        (_('Summary'), [_('Student'), _('Email')] + _ident_header() + _paper_header(),
         [[student_name(attempt.student), attempt.student.email]
          + _ident_row(student_identity(attempt.student)) + _paper_row(attempt)]),
        (_('Topics'), [_('Topic'), _('Questions'), _('Correct'), _('Score %')], topics),
        (_('Questions'), _question_header(), _question_rows(attempt)),
    ]


def _full_sheet(rows, with_student=True) -> list:
    """A "Full exams" sheet, only when there are full exam rows."""
    if not rows:
        return []
    cut = 0 if with_student else 2
    return [(_('Full exams'), full_header()[cut:], [full_cells(r)[cut:] for r in rows])]


def student_sheets(student, question_cap=5000):
    s = student_summary(student)
    papers = [_paper_row(a) for a in s['attempts']]
    subjects = [[x['exam_type'], x['subject'], x['attempts'], x['average'], x['best']] for x in s['subjects']]
    questions = []
    attempts = list(s['attempts'])
    # Batch-prefetch items (one query per 50 attempts, not one per attempt),
    # stopping as soon as the question cap is reached.
    for start in range(0, len(attempts), 50):
        if len(questions) >= question_cap:
            break
        batch = attempts[start:start + 50]
        prefetch_related_objects(batch, Prefetch(
            'items', queryset=ExamAttemptItem.objects.select_related('question')))
        for a in batch:
            if len(questions) >= question_cap:
                break
            questions += _question_rows(a)
    quizzes_rows = [
        [
            _when(qa.submitted_at or qa.started_at),
            getattr(qa.quiz, 'exam_type', 'CUSTOM'),
            getattr(qa.quiz, 'subject', '') or 'General',
            qa.quiz.title,
            float(qa.score or 0),
            float(qa.max_score or 0),
            float(qa.percentage or 0),
            _('Passed') if qa.is_passed else _('Needs Review'),
        ]
        for qa in s.get('quiz_attempts', [])
    ]
    student_row = [[student_name(student), student.email] + _ident_row(student_identity(student))]
    return [
        (_('Student'), [_('Student'), _('Email')] + _ident_header(), student_row),
        (_('Papers'), _paper_header(), papers),
        (_('Quizzes'), [_('Submitted'), _('Exam'), _('Subject'), _('Quiz'), _('Score'), _('Max'), _('Score %'), _('Status')], quizzes_rows),
        (_('Subjects'), [_('Exam'), _('Subject'), _('Papers'), _('Average %'), _('Best %')], subjects),
        (_('Questions'), _question_header(), questions[:question_cap]),
    ] + _full_sheet(full_rows(student_full_attempts(student)), with_student=False)


def class_sheets(attempt_qs, limit=20000, quiz_qs=None, full_qs=None):
    students = [[x['name'], x['email']] + _ident_row(x) + [x['attempts'], x['average'], x['best']]
                for x in per_student(attempt_qs)]
    papers = [[student_name(a.student), a.student.email] + _paper_row(a) for a in attempt_qs[:limit]]
    sheets = [
        (_('Students'), [_('Student'), _('Email')] + _ident_header()
         + [_('Papers'), _('Average %'), _('Best %')], students),
        (_('Papers'), [_('Student'), _('Email')] + _paper_header(), papers),
    ]
    if quiz_qs is not None:
        quiz_rows = [
            [
                student_name(qa.student),
                qa.student.email,
                _when(qa.submitted_at or qa.started_at),
                getattr(qa.quiz, 'exam_type', 'CUSTOM'),
                getattr(qa.quiz, 'subject', '') or 'General',
                qa.quiz.title,
                float(qa.score or 0),
                float(qa.max_score or 0),
                float(qa.percentage or 0),
                _('Passed') if qa.is_passed else _('Needs Review'),
            ]
            for qa in quiz_qs[:limit]
        ]
        sheets.append((
            _('Quizzes'),
            [_('Student'), _('Email'), _('Submitted'), _('Exam'), _('Subject'), _('Quiz'),
             _('Score'), _('Max'), _('Score %'), _('Status')],
            quiz_rows,
        ))
    if full_qs is not None:
        sheets += _full_sheet(full_rows(full_qs, limit=limit))
    return sheets


# ── PDF (layout from apps/core/pdf_theme.py) ─────────────────────

def _styles():
    from apps.core import pdf_theme as theme
    return {'base': theme.BASE, 'small': theme.SMALL, 'bold': theme.BOLD, 'head': theme.HEAD,
            'good': theme.GOOD, 'poor': theme.POOR, 'quiet': theme.QUIET}


def _p(text, style):
    from apps.core import pdf_theme as theme
    return theme.para(text, style)


def _table(rows, widths_mm):
    from reportlab.lib.units import mm
    from apps.core import pdf_theme as theme
    return theme.data_table(rows, [w * mm for w in widths_mm])


def _section(title):
    from apps.core import pdf_theme as theme
    return theme.section(title)


def _stats(items, per_row=4):
    from apps.core import pdf_theme as theme
    return theme.stat_grid(items, per_row=per_row)


def _build(story, title) -> bytes:
    from apps.core import pdf_theme as theme
    return theme.build_report(story, title=title)


def _header(st, title, student, generated_by):
    from apps.core import pdf_theme as theme
    org = getattr(student, 'organization', None) if student is not None else None
    if org is None:
        org = getattr(generated_by, 'organization', None)
    lines = []
    if student is not None:
        lines = [(_('Student: %(name)s (%(email)s)') % {'name': student_name(student), 'email': student.email},
                  st['bold']),
                 (identity_text(student_identity(student)) or '', st['base'])]
    lines.append(_('Generated %(when)s by %(who)s') % {
        'when': timezone.localtime().strftime('%d %b %Y %H:%M'), 'who': student_name(generated_by)})
    return theme.report_header(org, title, [x for x in lines if not isinstance(x, tuple) or x[0]])


def _full_pdf_table(st, rows, with_student=True):
    """Full exams section for a PDF from full_rows() rows (same cells as the exports)."""
    head = full_header()
    keep = [0, 2, 5, 7, 8, 9] if with_student else [2, 5, 7, 8, 9]
    widths = ([36, 28, 54, 24, 18, 20] if with_student else [30, 80, 30, 20, 20])
    table = [[_p(head[i], st['head']) for i in keep]]
    for r in rows:
        cells = full_cells(r)
        cells[8] = f'{cells[8]}%'
        table.append([_p(cells[i], st['base']) for i in keep])
    return _table(table, widths)


def _status_label(row):
    return {'correct': _('Correct'), 'wrong': _('Wrong'), 'skipped': _('Not answered')}[row['status']]


_STATUS_STYLE = {'correct': 'good', 'wrong': 'poor', 'skipped': 'quiet'}


def attempt_pdf(attempt, generated_by) -> bytes:
    st = _styles()
    title = _('PassMark Online — Exam Practice Report: %(exam)s %(subject)s') % {
        'exam': attempt.exam_type, 'subject': attempt.subject
    }
    el = _header(st, title, attempt.student, generated_by)
    when = timezone.localtime(attempt.submitted_at).strftime('%d %b %Y %H:%M')
    el.append(_stats([
        (_('Score'), f'{attempt.percentage}%  ({attempt.grade})' if attempt.grade else f'{attempt.percentage}%'),
        (_('Correct'), attempt.correct), (_('Wrong'), attempt.answered - attempt.correct),
        (_('Answered'), f'{attempt.answered}/{attempt.total}'),
        (_('Submitted'), when), (_('Mode'), _('Study') if attempt.mode == 'practice' else _('Timed')),
        (_('Time used'), _('%s min') % round(attempt.time_used_seconds / 60, 1)),
        (_('Questions'), attempt.total)]))
    topics = attempt_topics(attempt)
    if topics:
        el += _section(_('By topic'))
        rows = [[_p(_('Topic'), st['head']), _p(_('Correct'), st['head']), _p(_('Score %'), st['head'])]]
        rows += [[_p(t['topic'], st['base']), _p(f"{t['correct']}/{t['total']}", st['base']),
                  _p(f"{t['pct']}%", st['base'])] for t in topics]
        el.append(_table(rows, [110, 35, 35]))
    el += _section(_('Questions'))
    rows = [[_p('#', st['head']), _p(_('Question'), st['head']), _p(_('Student answer'), st['head']),
             _p(_('Correct answer'), st['head']), _p(_('Result'), st['head'])]]
    for r in attempt_items(attempt):
        rows.append([_p(r['number'], st['base']), _p(r['question'] or _('(question text not recorded)'), st['base']),
                     _p(r['chosen'], st['base']), _p(r['correct_answer'], st['base']),
                     _p(_status_label(r), st[_STATUS_STYLE[r['status']]])])
    el.append(_table(rows, [11, 77, 34, 34, 24]))
    return _build(el, title)


def student_pdf(student, generated_by) -> bytes:
    st = _styles()
    s = student_summary(student)
    title = _('PassMark Online — Exam & Quiz Performance Report')
    el = _header(st, title, student, generated_by)
    avg = f"{s['average']}%" if s['average'] is not None else '-'
    best = f"{s['best']}%" if s['best'] is not None else '-'
    el.append(_stats([
        (_('Papers finished'), s['count']), (_('Average score'), avg), (_('Best score'), best),
        (_('Questions answered'), f"{s['questions_answered']}/{s['questions_seen']}"),
        (_('Questions right'), s['questions_correct'])], per_row=5))
    if s['subjects']:
        el += _section(_('By subject'))
        rows = [[_p(_('Exam'), st['head']), _p(_('Subject'), st['head']), _p(_('Papers'), st['head']),
                 _p(_('Average'), st['head']), _p(_('Best'), st['head'])]]
        rows += [[_p(x['exam_type'], st['base']), _p(x['subject'], st['base']), _p(x['attempts'], st['base']),
                  _p(f"{x['average']}%", st['base']), _p(f"{x['best']}%", st['base'])] for x in s['subjects']]
        el.append(_table(rows, [25, 70, 25, 30, 30]))
    el += _section(_('Papers completed'))
    rows = [[_p(_('Submitted'), st['head']), _p(_('Exam'), st['head']), _p(_('Subject'), st['head']),
             _p(_('Answered'), st['head']), _p(_('Correct'), st['head']), _p(_('Score %'), st['head']),
             _p(_('Grade'), st['head'])]]
    for a in s['attempts'][:500]:
        rows.append([_p(timezone.localtime(a.submitted_at).strftime('%d %b %Y %H:%M'), st['base']),
                     _p(a.exam_type, st['base']), _p(a.subject, st['base']),
                     _p(f'{a.answered}/{a.total}', st['base']), _p(a.correct, st['base']),
                     _p(f'{a.percentage}%', st['bold']), _p(a.grade, st['base'])])
    el.append(_table(rows, [32, 20, 48, 22, 18, 22, 18]))
    if s.get('quiz_attempts'):
        el += _section(_('Exam quizzes completed'))
        qrows = [[_p(_('Submitted'), st['head']), _p(_('Exam'), st['head']), _p(_('Quiz'), st['head']),
                  _p(_('Score'), st['head']), _p(_('Score %'), st['head']), _p(_('Status'), st['head'])]]
        for qa in s['quiz_attempts'][:200]:
            dt = qa.submitted_at or qa.started_at
            qrows.append([
                _p(timezone.localtime(dt).strftime('%d %b %Y %H:%M'), st['base']),
                _p(getattr(qa.quiz, 'exam_type', 'CUSTOM'), st['base']),
                _p(qa.quiz.title, st['base']),
                _p(f'{qa.score or 0}/{qa.max_score or 0}', st['base']),
                _p(f'{qa.percentage or 0}%', st['bold']),
                _p(_('Passed') if qa.is_passed else _('Review'), st['base']),
            ])
        el.append(_table(qrows, [32, 22, 64, 22, 20, 20]))
    fulls = full_rows(student_full_attempts(student))
    if fulls:
        el += _section(_('Full exams')) + [_full_pdf_table(st, fulls, with_student=False)]
    return _build(el, title)


def class_pdf(attempt_qs, generated_by, limit=2000, quiz_qs=None, full_qs=None) -> bytes:
    st = _styles()
    title = _('PassMark Online — Class Exam & Quiz Report')
    el = _header(st, title, None, generated_by)
    students = per_student(attempt_qs)
    el += _section(_('By student'))
    rows = [[_p(_('Student'), st['head']), _p(_('Papers'), st['head']), _p(_('Average'), st['head']),
             _p(_('Best'), st['head'])]]
    rows += [[_p('\n'.join(filter(None, [f"{x['name']} ({x['email']})", identity_text(x)])), st['base']),
              _p(x['attempts'], st['base']),
              _p(f"{x['average']}%", st['base']), _p(f"{x['best']}%", st['base'])] for x in students]
    el.append(_table(rows, [100, 25, 27, 28]))
    el += _section(_('Papers completed'))
    rows = [[_p(_('Student'), st['head']), _p(_('Submitted'), st['head']), _p(_('Exam'), st['head']),
             _p(_('Subject'), st['head']), _p(_('Answered'), st['head']), _p(_('Score %'), st['head']),
             _p(_('Grade'), st['head'])]]
    for a in attempt_qs[:limit]:
        rows.append([_p(student_name(a.student), st['base']),
                     _p(timezone.localtime(a.submitted_at).strftime('%d %b %Y %H:%M'), st['base']),
                     _p(a.exam_type, st['base']), _p(a.subject, st['base']),
                     _p(f'{a.answered}/{a.total}', st['base']), _p(f'{a.percentage}%', st['bold']),
                     _p(a.grade, st['base'])])
    el.append(_table(rows, [42, 30, 18, 36, 20, 18, 16]))
    if quiz_qs is not None:
        quiz_list = list(quiz_qs[:limit])
        if quiz_list:
            el += _section(_('Exam quizzes completed'))
            qrows = [[_p(_('Student'), st['head']), _p(_('Submitted'), st['head']), _p(_('Exam'), st['head']),
                      _p(_('Quiz'), st['head']), _p(_('Score %'), st['head']), _p(_('Status'), st['head'])]]
            for qa in quiz_list:
                dt = qa.submitted_at or qa.started_at
                qrows.append([
                    _p(student_name(qa.student), st['base']),
                    _p(timezone.localtime(dt).strftime('%d %b %Y %H:%M'), st['base']),
                    _p(getattr(qa.quiz, 'exam_type', 'CUSTOM'), st['base']),
                    _p(qa.quiz.title, st['base']),
                    _p(f'{qa.percentage or 0}%', st['bold']),
                    _p(_('Passed') if qa.is_passed else _('Review'), st['base']),
                ])
            el.append(_table(qrows, [42, 30, 18, 52, 20, 18]))
    if full_qs is not None:
        fulls = full_rows(full_qs, limit=limit)
        if fulls:
            el += _section(_('Full exams')) + [_full_pdf_table(st, fulls)]
    return _build(el, title)


def _num(d) -> str:
    """18.00 -> '18', 9.50 -> '9.5'."""
    text = f'{d:.2f}'
    return text.rstrip('0').rstrip('.') if '.' in text else text


def full_exam_pdf(attempt, papers, generated_by) -> bytes:
    """A full exam result (spec §9): the combined score and each paper's
    marks, with the written parts. `papers` is full_exam_views.result_papers
    (services/full_exams.result_detail with labels)."""
    st = _styles()
    fe = attempt.full_exam
    title = _('PassMark Online — Full Exam Result: %(title)s') % {'title': fe.title}
    el = _header(st, title, attempt.user, generated_by)
    when = timezone.localtime(attempt.finished_at or attempt.started_at).strftime('%d %b %Y %H:%M')
    complete = all(p['taken'] for p in papers) and not attempt.skipped_positions
    if attempt.grade:
        grade = attempt.grade
    elif not complete:
        grade = _('No overall grade — not all papers taken')
    else:
        grade = _('Provisional — awaiting marker confirmation')
    el.append(_stats([
        (_('Score'), f'{attempt.percentage}%'), (_('Marks'), f'{_num(attempt.total_marks)} / {_num(attempt.max_marks)}'),
        (_('Papers taken'), f'{attempt.papers_taken} / {len(papers)}'),
        (_('Grade'), grade), (_('Status'), full_status_label(attempt.status)), (_('Finished'), when)], per_row=3))
    el += _section(_('Papers'))
    rows = [[_p(_('Paper'), st['head']), _p(_('Marks'), st['head']), _p(_('Weight'), st['head']),
             _p(_('Status'), st['head'])]]
    for p in papers:
        label = _('Paper %(n)s: %(role)s') % {'n': p['position'], 'role': p['role_label']}
        marks = f"{_num(p['marks'])} / {_num(p['max'])}" if p['taken'] else '—'
        rows.append([_p(label, st['base']), _p(marks, st['base']), _p(_num(p['weight']), st['base']),
                     _p(p['status_label'], st['base'])])
    el.append(_table(rows, [80, 35, 25, 40]))
    for p in papers:
        if not p['parts']:
            continue
        el += _section(_('Paper %(n)s: %(role)s') % {'n': p['position'], 'role': p['role_label']})
        rows = [[_p(_('Question'), st['head']), _p(_('Marks'), st['head']), _p(_('Feedback'), st['head'])]]
        for part in p['parts']:
            if part['state'] == 'awaiting':
                marks = _('Awaiting marker')
            else:
                marks = f"{_num(part['marks'])} / {part['max']}"
                if part['state'] == 'ai':
                    marks = f"{marks} ({_('AI mark, awaiting marker')})"
            notes = '\n'.join(x for x in (part['marker_comment'], part['ai_feedback']) if x)
            rows.append([_p(f"{part['number'] or ''}{part['part_label']}", st['base']), _p(marks, st['base']),
                         _p(notes, st['base'])])
        el.append(_table(rows, [25, 45, 110]))
    return _build(el, title)
