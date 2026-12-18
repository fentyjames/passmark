"""Multi-channel assessment alerts & study recommendation dispatcher for PassMark Online.

Delivers In-App notifications, transactional emails, and queued SMS alerts
for CBT exams, practice papers, standalone quizzes, closing deadlines,
teacher manual grading, guardian summaries, and periodic weak-topic study nudges.

Safety rules:
* Every top-level entry point runs through `_safe(...)` and isolates DB writes
  in its own `transaction.atomic()` savepoint -- an email/SMS/DB hiccup never
  rolls back or fails an exam, practice, or quiz submission.
* Deterministic `idempotency_key` deduplication guarantees retries and
  scheduled sweeps never double-notify a recipient.
"""
import logging
from datetime import timedelta
from typing import Dict, List, Optional

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from apps.accounts.permissions import organization_suspended
from apps.core import mailer

from . import sms
from .models import Notification, NotificationPreference

logger = logging.getLogger(__name__)


def _lang(user):
    code = getattr(user, 'language', None) or settings.LANGUAGE_CODE
    return translation.override(code)


def _safe(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception:
        logger.warning('Assessment alert handler %s failed', getattr(fn, '__name__', fn), exc_info=True)
        return None


def _display_name(user) -> str:
    full = (user.get_full_name() or '').strip()
    return full or getattr(user, 'username', '') or getattr(user, 'email', '') or _('Candidate')


def _public_url(path: str) -> str:
    if not path:
        return ''
    if path.startswith(('http://', 'https://')):
        return path
    base = getattr(settings, 'PASSMARK_PUBLIC_BASE_URL', 'https://passmark.online').rstrip('/')
    return f"{base}/{path.lstrip('/')}"


def _deliver_email_now(notification_id: str, recipient_email: str, subject: str, body: str) -> bool:
    if not recipient_email or str(recipient_email).lower().endswith('@pin.invalid'):
        return False
    if not mailer.is_enabled():
        return False
    try:
        sent = mailer.send(subject[:200], body, [recipient_email], fail_silently=False)
        if sent:
            if notification_id:
                Notification.objects.filter(pk=notification_id).update(delivered_via_email=True)
            return True
    except Exception:
        logger.warning('Assessment email delivery failed for notification %s', notification_id, exc_info=True)
    return False


def _queue_or_send_email(note: Optional[Notification], recipient_email: str, subject: str, body: str) -> None:
    nid = str(note.pk) if note is not None else ''
    backend = mailer.backend_path()
    inline_fast = (
        getattr(settings, 'TESTING', False)
        or getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False)
        or backend.endswith(('console.EmailBackend', 'locmem.EmailBackend', 'dummy.EmailBackend'))
    )
    if inline_fast:
        _deliver_email_now(nid, recipient_email, subject, body)
        return
    try:
        from utils.task_queue import enqueue

        from .tasks import send_notification_email_task

        enqueue(send_notification_email_task, nid, recipient_email, subject, body)
    except Exception:   # no broker: send it off the request thread
        from utils.task_queue import run_soon
        run_soon(_deliver_email_now, nid, recipient_email, subject, body)


def dispatch_alert(
    recipient,
    *,
    notification_type: str,
    title: str,
    message: str,
    action_url: str = '',
    action_text: str = '',
    related_object_type: str = '',
    related_object_id: str = '',
    idempotency_key: Optional[str] = None,
    metadata: Optional[Dict] = None,
    is_important: bool = False,
    category: str = 'exam',
    email_subject: str = '',
    email_body: str = '',
    sms_text: str = '',
) -> Optional[Notification]:
    """Create an In-App Notification and fan out to Email and SMS per recipient preferences."""
    if recipient is None or not getattr(recipient, 'is_active', False):
        return None
    if organization_suspended(recipient):
        return None

    if idempotency_key:
        existing = Notification.objects.filter(idempotency_key=idempotency_key).first()
        if existing is not None:
            return existing

    pref, _created = NotificationPreference.objects.get_or_create(user=recipient)
    is_study = category == 'study'
    want_inapp = pref.inapp_study_recommendations if is_study else True
    want_email = pref.email_study_recommendations if is_study else pref.email_exam_alerts
    want_sms = pref.sms_study_recommendations if is_study else pref.sms_exam_alerts
    sms_purpose = 'study_nudge' if is_study else 'exam_alert'

    note = None
    if want_inapp:
        try:
            with transaction.atomic():
                note = Notification.objects.create(
                    recipient=recipient,
                    notification_type=notification_type,
                    title=(title or '')[:255],
                    message=message or '',
                    action_url=(action_url or '')[:500],
                    action_text=(action_text or '')[:100],
                    related_object_type=(related_object_type or '')[:100],
                    related_object_id=str(related_object_id or '')[:255],
                    idempotency_key=idempotency_key or None,
                    metadata=metadata or {},
                    is_important=is_important,
                )
        except IntegrityError:
            return Notification.objects.filter(idempotency_key=idempotency_key).first()
        except Exception:
            logger.warning('Could not save assessment Notification row', exc_info=True)
            return None

    recipient_email = (getattr(recipient, 'email', '') or '').strip()
    email_allowed = (
        want_email
        and bool(recipient_email)
        and not recipient_email.lower().endswith('@pin.invalid')
        and bool(getattr(recipient, 'email_notifications', True))
    )
    if email_allowed:
        subj = (email_subject or f"PassMark Online — {title}")[:200]
        full_body = email_body
        if not full_body:
            lines = [
                _('Hello %(name)s,') % {'name': _display_name(recipient)},
                '',
                message,
            ]
            if action_url:
                lines += ['', f"{action_text or _('Open on PassMark Online')}: {_public_url(action_url)}"]
            lines += ['', '— PassMark Online']
            full_body = '\n'.join(lines)
        _queue_or_send_email(note, recipient_email, subj, full_body)

    if want_sms:
        short_sms = (sms_text or f"PassMark: {title}. {message}")[:160]
        sms_idem = f"sms:{idempotency_key}"[:120] if idempotency_key else None
        queued = sms.notify_user(recipient, short_sms, sms_purpose, idempotency_key=sms_idem)
        if queued is not None and note is not None:
            Notification.objects.filter(pk=note.pk).update(delivered_via_sms=True)
            note.delivered_via_sms = True

    if note is not None:
        try:
            from .push import queue_for_notification
            queue_for_notification(note, 'study' if is_study else 'exam')
        except Exception:
            logger.warning('Could not queue web push', exc_info=True)
        note.refresh_from_db()
    return note


def approved_guardians_for(student) -> List:
    """Active User accounts with an approved GuardianLink to `student`."""
    if student is None:
        return []
    from apps.accounts.models import GuardianLink

    links = (
        GuardianLink.objects.filter(
            student=student,
            status=GuardianLink.STATUS_APPROVED,
            guardian__is_active=True,
        )
        .select_related('guardian')
    )
    return [lnk.guardian for lnk in links if not organization_suspended(lnk.guardian)]


def _recommendation_lines(rec_payload: Dict) -> str:
    summary = rec_payload.get('summary_line') or ''
    recs = rec_payload.get('recommendations') or []
    if not recs:
        return summary
    bullets = []
    for r in recs[:3]:
        subs = ', '.join(r.get('subtopics_to_read') or [])
        if r.get('kind') == 'weak_topic':
            acc = f" ({int(round(r['accuracy_pct']))}%)" if r.get('accuracy_pct') is not None else ''
            line = f"• {r['topic']}{acc}"
            if subs:
                line += f" — {_('Read')}: {subs}"
        else:
            line = f"• {_('Next topic')}: {r['topic']}"
            if subs:
                line += f" ({subs})"
        bullets.append(line)
    return f"{summary}\n" + '\n'.join(bullets) if summary else '\n'.join(bullets)


# ── 1. CBT Exam & Practice Session Submitted ───────────────────────────

def notify_exam_session_submitted(session_id: str) -> List[Notification]:
    return _safe(_notify_exam_session_submitted, session_id) or []


def _notify_exam_session_submitted(session_id: str) -> List[Notification]:
    from apps.exambank.models import ExamSession
    from apps.exambank.services.recommendations import analyze_exam_attempt

    s = (
        ExamSession.objects.select_related('user', 'attempt')
        .filter(pk=session_id, status=ExamSession.STATUS_SUBMITTED)
        .first()
    )
    if s is None or not s.user_id or s.user is None:
        return []

    student = s.user
    rec_data = analyze_exam_attempt(s.attempt) if s.attempt_id and s.attempt else {
        'exam_type': s.exam_type,
        'subject': s.subject,
        'percentage': float(s.percentage or 0),
        'grade': s.grade or '',
        'needs_improvement': float(s.percentage or 0) < 60.0,
        'summary_line': '',
        'recommendations': [],
    }
    recs = rec_data.get('recommendations') or []
    first_drill = recs[0]['practice_url'] if recs else ''
    report_url = f"/exams/progress/attempts/{s.attempt_id}/" if s.attempt_id else '/exams/progress/'
    action_url = report_url
    is_exam = s.mode == ExamSession.MODE_EXAM
    ntype = Notification.TYPE_EXAM_RESULT if is_exam else Notification.TYPE_PRACTICE_RESULT
    pct_val = round(float(s.percentage or 0), 1)

    sent: List[Notification] = []
    with _lang(student):
        mode_label = _('Exam') if is_exam else _('Practice')
        timed_note = _(' (time expired)') if s.submit_reason == ExamSession.REASON_TIME_UP else ''
        title = _('%(exam)s %(subject)s %(mode)s: %(pct)s%% (%(grade)s)') % {
            'exam': s.exam_type,
            'subject': s.subject,
            'mode': mode_label,
            'pct': pct_val,
            'grade': s.grade or '-',
        }
        header = _('You answered %(correct)s/%(total)s correctly%(timed)s.') % {
            'correct': s.correct,
            'total': s.total,
            'timed': timed_note,
        }
        rec_block = _recommendation_lines(rec_data)
        body = f"{header}\n{rec_block}".strip()
        short_rec = rec_data.get('summary_line') or ''
        sms_msg = f"PassMark: {s.exam_type} {s.subject} {pct_val}% ({s.grade}). {short_rec}".strip()
        note = dispatch_alert(
            student,
            notification_type=ntype,
            title=title,
            message=body,
            action_url=action_url,
            action_text=_('View Result & Practice Topics'),
            related_object_type='exam_session',
            related_object_id=str(s.pk),
            idempotency_key=f"exam-session:{s.pk}:user:{student.pk}",
            metadata={
                'exam_type': s.exam_type,
                'subject': s.subject,
                'mode': s.mode,
                'percentage': pct_val,
                'grade': s.grade,
                'needs_improvement': rec_data.get('needs_improvement', False),
                'summary_line': rec_data.get('summary_line', ''),
                'recommendations': recs,
                'primary_practice_url': first_drill,
            },
            is_important=is_exam and rec_data.get('needs_improvement', False),
            category='exam',
            sms_text=sms_msg,
        )
        if note:
            sent.append(note)

    if is_exam:
        sname = _display_name(student)
        for guardian in approved_guardians_for(student):
            with _lang(guardian):
                g_title = _('%(student)s — %(exam)s %(subject)s Exam: %(pct)s%% (%(grade)s)') % {
                    'student': sname,
                    'exam': s.exam_type,
                    'subject': s.subject,
                    'pct': pct_val,
                    'grade': s.grade or '-',
                }
                g_intro = _('%(student)s scored %(correct)s/%(total)s (%(pct)s%%, Grade %(grade)s) in %(exam)s %(subject)s.') % {
                    'student': sname,
                    'correct': s.correct,
                    'total': s.total,
                    'pct': pct_val,
                    'grade': s.grade or '-',
                    'exam': s.exam_type,
                    'subject': s.subject,
                }
                g_rec = rec_data.get('summary_line') or ''
                g_body = f"{g_intro} {g_rec}".strip()
                g_sms = f"PassMark: {sname} scored {pct_val}% ({s.grade}) in {s.exam_type} {s.subject}. {g_rec}".strip()
                g_note = dispatch_alert(
                    guardian,
                    notification_type=Notification.TYPE_EXAM_RESULT,
                    title=g_title,
                    message=g_body,
                    action_url='/dashboard/',
                    action_text=_('Open Guardian Dashboard'),
                    related_object_type='exam_session',
                    related_object_id=str(s.pk),
                    idempotency_key=f"exam-session:{s.pk}:guardian:{guardian.pk}",
                    metadata={
                        'student_name': sname,
                        'exam_type': s.exam_type,
                        'subject': s.subject,
                        'percentage': pct_val,
                        'grade': s.grade,
                        'recommendations': recs,
                    },
                    is_important=rec_data.get('needs_improvement', False),
                    category='exam',
                    sms_text=g_sms,
                )
                if g_note:
                    sent.append(g_note)
    return sent


# ── 2. Direct Study Practice Attempt Recorded ──────────────────────────

def notify_practice_attempt_recorded(attempt_id: str) -> Optional[Notification]:
    return _safe(_notify_practice_attempt_recorded, attempt_id)


def _notify_practice_attempt_recorded(attempt_id: str) -> Optional[Notification]:
    from apps.exambank.models import ExamPracticeAttempt
    from apps.exambank.services.recommendations import analyze_exam_attempt

    attempt = ExamPracticeAttempt.objects.select_related('student').filter(pk=attempt_id).first()
    if attempt is None or not attempt.student_id:
        return None
    if str(attempt.client_id or '').startswith('session-'):
        return None

    student = attempt.student
    rec_data = analyze_exam_attempt(attempt)
    recs = rec_data.get('recommendations') or []
    pct_val = round(float(attempt.percentage or 0), 1)
    with _lang(student):
        title = _('%(exam)s %(subject)s Practice: %(pct)s%% (%(grade)s)') % {
            'exam': attempt.exam_type,
            'subject': attempt.subject,
            'pct': pct_val,
            'grade': attempt.grade or '-',
        }
        header = _('You got %(correct)s/%(total)s right.') % {
            'correct': attempt.correct,
            'total': attempt.total,
        }
        body = f"{header}\n{_recommendation_lines(rec_data)}".strip()
        sms_msg = f"PassMark Practice: {attempt.exam_type} {attempt.subject} {pct_val}%. {rec_data.get('summary_line', '')}".strip()
        return dispatch_alert(
            student,
            notification_type=Notification.TYPE_PRACTICE_RESULT,
            title=title,
            message=body,
            action_url=f"/exams/progress/attempts/{attempt.pk}/",
            action_text=_('Review Practice & Topics'),
            related_object_type='exam_attempt',
            related_object_id=str(attempt.pk),
            idempotency_key=f"practice-attempt:{attempt.pk}:user:{student.pk}",
            metadata={
                'exam_type': attempt.exam_type,
                'subject': attempt.subject,
                'mode': 'practice',
                'percentage': pct_val,
                'grade': attempt.grade,
                'needs_improvement': rec_data.get('needs_improvement', False),
                'summary_line': rec_data.get('summary_line', ''),
                'recommendations': recs,
            },
            category='exam',
            sms_text=sms_msg,
        )


# ── 3 & 4. Standalone Quiz Submitted & Manually Graded ─────────────────

def quiz_needs_manual_grading(quiz_attempt) -> bool:
    from apps.quizzes.models import Question

    answers = quiz_attempt.answers or {}
    for q in quiz_attempt.quiz.questions.filter(
        is_active=True,
        question_type__in=[Question.TYPE_ESSAY, Question.TYPE_CODE],
    ):
        entry = answers.get(str(q.id), {})
        if not (isinstance(entry, dict) and 'score' in entry and entry['score'] is not None):
            return True
    return False


def notify_quiz_submitted(quiz_attempt_id: str) -> List[Notification]:
    return _safe(_notify_quiz_submitted, quiz_attempt_id) or []


def _notify_quiz_submitted(quiz_attempt_id: str) -> List[Notification]:
    from apps.exambank.services.recommendations import analyze_quiz_attempt
    from apps.quizzes.models import Quiz, QuizAttempt

    qa = QuizAttempt.objects.select_related('quiz', 'quiz__created_by', 'student').filter(pk=quiz_attempt_id).first()
    if qa is None:
        return []

    quiz = qa.quiz
    student = qa.student
    pending_manual = quiz_needs_manual_grading(qa)
    rec_data = analyze_quiz_attempt(qa)
    recs = rec_data.get('recommendations') or []
    pct_val = round(float(qa.percentage or 0), 1)
    sent: List[Notification] = []

    if pending_manual:
        if quiz.created_by_id and quiz.created_by and quiz.created_by_id != student.pk:
            teacher = quiz.created_by
            sname = _display_name(student)
            with _lang(teacher):
                t_title = _('Grading needed: %(quiz)s — %(student)s') % {
                    'quiz': quiz.title,
                    'student': sname,
                }
                t_body = _('%(student)s submitted "%(quiz)s" with responses awaiting manual grading.') % {
                    'student': sname,
                    'quiz': quiz.title,
                }
                t_note = dispatch_alert(
                    teacher,
                    notification_type=Notification.TYPE_GRADING_NEEDED,
                    title=t_title,
                    message=t_body,
                    action_url='/teach/quizzes/',
                    action_text=_('Grade Submission'),
                    related_object_type='quiz_attempt',
                    related_object_id=str(qa.pk),
                    idempotency_key=f"quiz-grading-needed:{qa.pk}:teacher:{teacher.pk}",
                    metadata={'quiz_id': str(quiz.pk), 'quiz_title': quiz.title, 'student_name': sname},
                    is_important=True,
                    category='exam',
                    sms_text=f"PassMark: {sname} submitted {quiz.title} (manual grading needed).",
                )
                if t_note:
                    sent.append(t_note)

        with _lang(student):
            s_title = _('Submitted: %(quiz)s (Awaiting Teacher Grading)') % {'quiz': quiz.title}
            s_body = _('Your quiz was submitted. Auto-marked score so far: %(score)s/%(max)s. Your teacher will grade the written items.') % {
                'score': qa.score or 0,
                'max': qa.max_score or 0,
            }
            if recs:
                s_body += '\n' + _recommendation_lines(rec_data)
            s_note = dispatch_alert(
                student,
                notification_type=Notification.TYPE_QUIZ_RESULT,
                title=s_title,
                message=s_body,
                action_url='/reports/',
                action_text=_('View Quiz Status'),
                related_object_type='quiz_attempt',
                related_object_id=str(qa.pk),
                idempotency_key=f"quiz-submit:{qa.pk}:user:{student.pk}",
                metadata={
                    'quiz_id': str(quiz.pk),
                    'quiz_title': quiz.title,
                    'percentage': pct_val,
                    'needs_manual_grading': True,
                    'recommendations': recs,
                },
                category='exam',
                sms_text=f"PassMark: {quiz.title} submitted. Auto-score {qa.score or 0}/{qa.max_score or 0}; awaiting teacher grading.",
            )
            if s_note:
                sent.append(s_note)
        return sent

    # Fully auto-graded quiz submission
    with _lang(student):
        status_word = _('Passed') if qa.is_passed else _('Needs Review')
        title = _('Quiz Result: %(quiz)s — %(pct)s%% (%(status)s)') % {
            'quiz': quiz.title,
            'pct': pct_val,
            'status': status_word,
        }
        header = _('Score: %(score)s/%(max)s (%(pct)s%%).') % {
            'score': qa.score or 0,
            'max': qa.max_score or 0,
            'pct': pct_val,
        }
        body = f"{header}\n{_recommendation_lines(rec_data)}".strip()
        sms_msg = f"PassMark Quiz: {quiz.title} {pct_val}% ({status_word}). {rec_data.get('summary_line', '')}".strip()
        s_note = dispatch_alert(
            student,
            notification_type=Notification.TYPE_QUIZ_RESULT,
            title=title,
            message=body,
            action_url='/reports/',
            action_text=_('Review Quiz & Topics'),
            related_object_type='quiz_attempt',
            related_object_id=str(qa.pk),
            idempotency_key=f"quiz-submit:{qa.pk}:user:{student.pk}",
            metadata={
                'quiz_id': str(quiz.pk),
                'quiz_title': quiz.title,
                'exam_type': quiz.exam_type,
                'subject': quiz.subject,
                'percentage': pct_val,
                'is_passed': bool(qa.is_passed),
                'needs_improvement': rec_data.get('needs_improvement', False),
                'summary_line': rec_data.get('summary_line', ''),
                'recommendations': recs,
            },
            is_important=not bool(qa.is_passed),
            category='exam',
            sms_text=sms_msg,
        )
        if s_note:
            sent.append(s_note)

    if quiz.quiz_type == Quiz.TYPE_GRADED:
        sent.extend(_notify_guardians_of_quiz(qa, rec_data))
    return sent


def notify_quiz_graded(quiz_attempt_id: str) -> List[Notification]:
    return _safe(_notify_quiz_graded, quiz_attempt_id) or []


def _notify_quiz_graded(quiz_attempt_id: str) -> List[Notification]:
    from apps.exambank.services.recommendations import analyze_quiz_attempt
    from apps.quizzes.models import Quiz, QuizAttempt

    qa = QuizAttempt.objects.select_related('quiz', 'student').filter(pk=quiz_attempt_id).first()
    if qa is None or quiz_needs_manual_grading(qa):
        return []

    quiz = qa.quiz
    student = qa.student
    rec_data = analyze_quiz_attempt(qa)
    recs = rec_data.get('recommendations') or []
    pct_val = round(float(qa.percentage or 0), 1)
    stamp = int(qa.graded_at.timestamp()) if qa.graded_at else 'final'
    sent: List[Notification] = []

    with _lang(student):
        status_word = _('Passed') if qa.is_passed else _('Needs Review')
        title = _('Graded: %(quiz)s — %(pct)s%% (%(status)s)') % {
            'quiz': quiz.title,
            'pct': pct_val,
            'status': status_word,
        }
        parts = [
            _('Your teacher graded "%(quiz)s": %(score)s/%(max)s (%(pct)s%%).') % {
                'quiz': quiz.title,
                'score': qa.score or 0,
                'max': qa.max_score or 0,
                'pct': pct_val,
            }
        ]
        if qa.feedback:
            parts.append(_('Teacher feedback: %(fb)s') % {'fb': qa.feedback[:300]})
        rec_lines = _recommendation_lines(rec_data)
        if rec_lines:
            parts.append(rec_lines)
        body = '\n'.join(parts)
        sms_msg = f"PassMark Graded: {quiz.title} {pct_val}% ({status_word}). {rec_data.get('summary_line', '')}".strip()
        s_note = dispatch_alert(
            student,
            notification_type=Notification.TYPE_QUIZ_RESULT,
            title=title,
            message=body,
            action_url='/reports/',
            action_text=_('View Graded Quiz & Study Plan'),
            related_object_type='quiz_attempt',
            related_object_id=str(qa.pk),
            idempotency_key=f"quiz-graded:{qa.pk}:{stamp}:user:{student.pk}",
            metadata={
                'quiz_id': str(quiz.pk),
                'quiz_title': quiz.title,
                'exam_type': quiz.exam_type,
                'subject': quiz.subject,
                'percentage': pct_val,
                'is_passed': bool(qa.is_passed),
                'feedback': qa.feedback,
                'needs_improvement': rec_data.get('needs_improvement', False),
                'summary_line': rec_data.get('summary_line', ''),
                'recommendations': recs,
            },
            is_important=True,
            category='exam',
            sms_text=sms_msg,
        )
        if s_note:
            sent.append(s_note)

    if quiz.quiz_type == Quiz.TYPE_GRADED:
        sent.extend(_notify_guardians_of_quiz(qa, rec_data, stamp=str(stamp)))
    return sent


def _notify_guardians_of_quiz(qa, rec_data: Dict, stamp: str = 'submit') -> List[Notification]:
    quiz = qa.quiz
    student = qa.student
    sname = _display_name(student)
    pct_val = round(float(qa.percentage or 0), 1)
    recs = rec_data.get('recommendations') or []
    out: List[Notification] = []
    for guardian in approved_guardians_for(student):
        with _lang(guardian):
            g_title = _('%(student)s — Quiz Result: %(quiz)s (%(pct)s%%)') % {
                'student': sname,
                'quiz': quiz.title,
                'pct': pct_val,
            }
            g_body = _('%(student)s scored %(score)s/%(max)s (%(pct)s%%) on "%(quiz)s". %(summary)s') % {
                'student': sname,
                'score': qa.score or 0,
                'max': qa.max_score or 0,
                'pct': pct_val,
                'quiz': quiz.title,
                'summary': rec_data.get('summary_line', ''),
            }
            g_sms = f"PassMark: {sname} scored {pct_val}% on {quiz.title}. {rec_data.get('summary_line', '')}".strip()
            note = dispatch_alert(
                guardian,
                notification_type=Notification.TYPE_QUIZ_RESULT,
                title=g_title,
                message=g_body.strip(),
                action_url='/dashboard/',
                action_text=_('Open Guardian Dashboard'),
                related_object_type='quiz_attempt',
                related_object_id=str(qa.pk),
                idempotency_key=f"quiz-guardian:{qa.pk}:{stamp}:guardian:{guardian.pk}",
                metadata={
                    'student_name': sname,
                    'quiz_id': str(quiz.pk),
                    'quiz_title': quiz.title,
                    'percentage': pct_val,
                    'recommendations': recs,
                },
                is_important=not bool(qa.is_passed),
                category='exam',
                sms_text=g_sms,
            )
            if note:
                out.append(note)
    return out


# ── 5. New Assessment Published & Closing-Soon Sweeps ──────────────────

def _target_candidates_for_mock(mock, cap: int = 500):
    from apps.accounts.levels import allowed_exam_types

    User = get_user_model()
    qs = User.objects.filter(is_active=True, role='student')
    if mock.target_group_id:
        qs = qs.filter(group_memberships__group_id=mock.target_group_id, group_memberships__is_active=True)
    elif mock.organization_id:
        qs = qs.filter(organization_id=mock.organization_id)
    out = []
    for u in qs.distinct().order_by('id')[: cap * 3]:
        if not mock.exam_type or mock.exam_type == 'CUSTOM' or mock.exam_type in allowed_exam_types(u):
            out.append(u)
            if len(out) >= cap:
                break
    return out


def _target_candidates_for_quiz(quiz, cap: int = 500):
    from apps.accounts.levels import RANK

    User = get_user_model()
    qs = User.objects.filter(is_active=True, role='student')
    if quiz.target_group_id:
        qs = qs.filter(group_memberships__group_id=quiz.target_group_id, group_memberships__is_active=True)
    elif quiz.organization_id:
        qs = qs.filter(organization_id=quiz.organization_id)
    candidates = list(qs.distinct().order_by('id')[:cap])
    if quiz.min_level or quiz.max_level:
        lo = RANK.get(quiz.min_level, -1) if quiz.min_level else -1
        hi = RANK.get(quiz.max_level, 999) if quiz.max_level else 999
        filtered = []
        for u in candidates:
            lvl = getattr(u, 'class_level', '') or ''
            if not lvl or (lo <= RANK.get(lvl, lo) <= hi):
                filtered.append(u)
        return filtered
    return candidates


def notify_assessment_published(kind: str, object_id: str) -> int:
    res = _safe(_notify_assessment_published, kind, object_id)
    return int(res or 0)


def _notify_assessment_published(kind: str, object_id: str) -> int:
    now = timezone.now()
    count = 0
    if kind == 'mock':
        from apps.exambank.models import ExamMock

        mock = ExamMock.objects.filter(pk=object_id, is_active=True).first()
        if mock is None:
            return 0
        if mock.opens_at and mock.opens_at > now:
            return 0
        if mock.closes_at and mock.closes_at <= now:
            return 0
        for student in _target_candidates_for_mock(mock):
            with _lang(student):
                title = _('New Mock Exam Available: %(title)s') % {'title': mock.title}
                close_txt = (
                    _(' Closes %(when)s.') % {'when': timezone.localtime(mock.closes_at).strftime('%d %b %H:%M')}
                    if mock.closes_at else ''
                )
                body = _('%(exam)s %(subject)s (%(n)s questions) is now open for sitting.%(close)s') % {
                    'exam': mock.exam_type,
                    'subject': mock.subject,
                    'n': mock.question_count,
                    'close': close_txt,
                }
                note = dispatch_alert(
                    student,
                    notification_type=Notification.TYPE_ASSESSMENT_ALERT,
                    title=title,
                    message=body,
                    action_url='/exams/practice/',
                    action_text=_('Open Exam Hall'),
                    related_object_type='exam_mock',
                    related_object_id=str(mock.pk),
                    idempotency_key=f"published:mock:{mock.pk}:user:{student.pk}",
                    metadata={'exam_type': mock.exam_type, 'subject': mock.subject, 'mock_id': str(mock.pk)},
                    category='exam',
                    sms_text=f"PassMark: New mock exam '{mock.title}' ({mock.exam_type} {mock.subject}) is now open.",
                )
                if note:
                    count += 1
    elif kind == 'quiz':
        from apps.quizzes.models import Quiz

        quiz = Quiz.objects.filter(pk=object_id, is_active=True, is_published=True).first()
        if quiz is None or not quiz.is_available():
            return 0
        for student in _target_candidates_for_quiz(quiz):
            with _lang(student):
                title = _('New Quiz Published: %(title)s') % {'title': quiz.title}
                subj_part = f"{quiz.exam_type} {quiz.subject}".strip()
                body = _('A new quiz "%(title)s" (%(subj)s) is ready for you.') % {
                    'title': quiz.title,
                    'subj': subj_part,
                }
                note = dispatch_alert(
                    student,
                    notification_type=Notification.TYPE_ASSESSMENT_ALERT,
                    title=title,
                    message=body,
                    action_url=f"/quizzes/{quiz.pk}/",
                    action_text=_('Start Quiz'),
                    related_object_type='quiz',
                    related_object_id=str(quiz.pk),
                    idempotency_key=f"published:quiz:{quiz.pk}:user:{student.pk}",
                    metadata={'exam_type': quiz.exam_type, 'subject': quiz.subject, 'quiz_id': str(quiz.pk)},
                    category='exam',
                    sms_text=f"PassMark: New quiz '{quiz.title}' ({subj_part}) is ready to take.",
                )
                if note:
                    count += 1
    return count


def sweep_closing_assessments(hours: int = 24) -> int:
    res = _safe(_sweep_closing_assessments, hours)
    return int(res or 0)


def _sweep_closing_assessments(hours: int = 24) -> int:
    from apps.exambank.models import ExamMock, ExamSession
    from apps.quizzes.models import Quiz, QuizAttempt

    now = timezone.now()
    horizon = now + timedelta(hours=hours)
    sent = 0

    closing_mocks = (
        ExamMock.objects.filter(is_active=True, closes_at__gt=now, closes_at__lte=horizon)
        .filter(Q(opens_at__isnull=True) | Q(opens_at__lte=now))
    )
    for mock in closing_mocks:
        try:
            done_ids = set(
                ExamSession.objects.filter(mock=mock, status=ExamSession.STATUS_SUBMITTED, user__isnull=False)
                .values_list('user_id', flat=True)
            )
            when_str = timezone.localtime(mock.closes_at).strftime('%d %b %H:%M')
            for student in _target_candidates_for_mock(mock):
                if student.pk in done_ids:
                    continue
                with _lang(student):
                    title = _('Closing Soon: %(title)s') % {'title': mock.title}
                    body = _('Your %(exam)s %(subject)s mock exam closes at %(when)s. Complete your sitting before the deadline.') % {
                        'exam': mock.exam_type,
                        'subject': mock.subject,
                        'when': when_str,
                    }
                    note = dispatch_alert(
                        student,
                        notification_type=Notification.TYPE_ASSESSMENT_ALERT,
                        title=title,
                        message=body,
                        action_url='/exams/practice/',
                        action_text=_('Take Mock Now'),
                        related_object_type='exam_mock',
                        related_object_id=str(mock.pk),
                        idempotency_key=f"closing:mock:{mock.pk}:user:{student.pk}",
                        metadata={'exam_type': mock.exam_type, 'subject': mock.subject, 'closes_at': mock.closes_at.isoformat()},
                        is_important=True,
                        category='exam',
                        sms_text=f"PassMark Reminder: '{mock.title}' closes {when_str}. Sit your exam before time runs out.",
                    )
                    if note:
                        sent += 1
        except Exception:
            logger.warning('Closing mock alert sweep failed for mock %s', mock.pk, exc_info=True)

    closing_quizzes = (
        Quiz.objects.filter(is_active=True, is_published=True, available_until__gt=now, available_until__lte=horizon)
        .filter(Q(available_from__isnull=True) | Q(available_from__lte=now))
    )
    for quiz in closing_quizzes:
        try:
            done_ids = set(
                QuizAttempt.objects.filter(
                    quiz=quiz,
                    status__in=[QuizAttempt.STATUS_COMPLETED, QuizAttempt.STATUS_GRADED],
                ).values_list('student_id', flat=True)
            )
            when_str = timezone.localtime(quiz.available_until).strftime('%d %b %H:%M')
            for student in _target_candidates_for_quiz(quiz):
                if student.pk in done_ids:
                    continue
                with _lang(student):
                    title = _('Quiz Closing Soon: %(title)s') % {'title': quiz.title}
                    body = _('The quiz "%(title)s" closes at %(when)s. Submit your attempt before it closes.') % {
                        'title': quiz.title,
                        'when': when_str,
                    }
                    note = dispatch_alert(
                        student,
                        notification_type=Notification.TYPE_ASSESSMENT_ALERT,
                        title=title,
                        message=body,
                        action_url=f"/quizzes/{quiz.pk}/",
                        action_text=_('Take Quiz Now'),
                        related_object_type='quiz',
                        related_object_id=str(quiz.pk),
                        idempotency_key=f"closing:quiz:{quiz.pk}:user:{student.pk}",
                        metadata={'exam_type': quiz.exam_type, 'subject': quiz.subject, 'available_until': quiz.available_until.isoformat()},
                        is_important=True,
                        category='exam',
                        sms_text=f"PassMark Reminder: Quiz '{quiz.title}' closes {when_str}.",
                    )
                    if note:
                        sent += 1
        except Exception:
            logger.warning('Closing quiz alert sweep failed for quiz %s', quiz.pk, exc_info=True)
    return sent


def sweep_study_nudges(limit: int = 300) -> int:
    res = _safe(_sweep_study_nudges, limit)
    return int(res or 0)


def _sweep_study_nudges(limit: int = 300) -> int:
    from apps.exambank.services.recommendations import student_study_plan

    now = timezone.now()
    day_cutoff = now - timedelta(hours=23)
    week_cutoff = now - timedelta(days=7)
    today_bucket = timezone.localdate(now).isoformat()

    due_q = (
        Q(daily_digest=True) & (Q(last_digest_sent_at__isnull=True) | Q(last_digest_sent_at__lte=day_cutoff))
    ) | (
        Q(daily_digest=False, weekly_digest=True)
        & (Q(last_digest_sent_at__isnull=True) | Q(last_digest_sent_at__lte=week_cutoff))
    )

    prefs = (
        NotificationPreference.objects.filter(due_q, user__is_active=True, user__role='student')
        .select_related('user')
        .order_by('last_digest_sent_at', 'id')[:limit]
    )

    sent = 0
    for pref in prefs:
        student = pref.user
        if organization_suspended(student):
            continue
        plan = student_study_plan(student, limit=3)
        recs = plan.get('recommendations') or []
        if not recs:
            continue
        primary_url = recs[0].get('practice_url') or recs[0].get('quiz_url') or '/exams/practice/'
        with _lang(student):
            title = _('Your Study & Topic Improvement Plan')
            body = _recommendation_lines(plan)
            sms_msg = f"PassMark Study Plan: {plan.get('summary_line', '')}".strip()
            dispatch_alert(
                student,
                notification_type=Notification.TYPE_STUDY_RECOMMENDATION,
                title=title,
                message=body,
                action_url=primary_url,
                action_text=_('Practice Recommended Topic'),
                related_object_type='study_plan',
                related_object_id=today_bucket,
                idempotency_key=f"study-nudge:{student.pk}:{today_bucket}",
                metadata={
                    'needs_improvement': True,
                    'summary_line': plan.get('summary_line', ''),
                    'recommendations': recs,
                },
                category='study',
                sms_text=sms_msg,
            )
            pref.last_digest_sent_at = now
            pref.save(update_fields=['last_digest_sent_at', 'updated_at'])
            sent += 1
    return sent
