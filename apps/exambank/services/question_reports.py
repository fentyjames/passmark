"""Candidate reports of problems with exam questions, and their triage.

* Filing: a candidate reports a question **from a paper they sat** (an
  ExamAttemptItem of their own attempt). One open report per question per
  candidate; a repeat returns the existing one. A daily cap stops floods.
* Queue: anyone who can manage the bank (permissions.can_manage) sees open
  reports on questions they could edit, grouped by question.
* Resolving closes every open report on the question at once:
    - ``fixed``      -- the reviewer corrected it in the question bank;
    - ``dismissed``  -- nothing wrong (the note is shown to reporters);
    - ``unpublish``  -- the question goes back to draft, off the student pool,
                        and the reports close as fixed.
  Each resolution writes a hash-chained audit row and notifies the reporters.
"""
from collections import OrderedDict
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.audit_chain import record_admin_action
from utils.ids import parse_uuid

from .. import permissions as perms
from ..models import ExamAttemptItem, ExamQuestion, ExamQuestionReport
from . import answers

DAILY_LIMIT = 30
OUTCOMES = ('fixed', 'dismissed', 'unpublish')


class ReportError(Exception):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


def file_report(user, *, item_id, reason, message=''):
    """Returns (report, created)."""
    if reason not in dict(ExamQuestionReport.REASON_CHOICES):
        raise ReportError('invalid_reason')
    message = (message or '').strip()
    if len(message) > 1000:
        raise ReportError('message_too_long')
    try:
        item_id = int(str(item_id).strip())
    except (TypeError, ValueError):
        raise ReportError('not_found', 404)
    item = (ExamAttemptItem.objects.select_related('attempt', 'question')
            .filter(pk=item_id, attempt__student=user, question__isnull=False).first())
    if item is None:
        raise ReportError('not_found', 404)
    existing = ExamQuestionReport.objects.filter(question=item.question, reporter=user,
                                                 status=ExamQuestionReport.STATUS_OPEN).first()
    if existing is not None:
        return existing, False
    since = timezone.now() - timedelta(days=1)
    if ExamQuestionReport.objects.filter(reporter=user, created_at__gte=since).count() >= DAILY_LIMIT:
        raise ReportError('rate_limited', 429)
    try:
        with transaction.atomic():
            rep = ExamQuestionReport.objects.create(
                question=item.question, reporter=user, attempt_item=item, reason=reason,
                message=message, chosen_answer=item.chosen_answer or '')
    except IntegrityError:          # a concurrent duplicate won the race
        return ExamQuestionReport.objects.get(question=item.question, reporter=user,
                                              status=ExamQuestionReport.STATUS_OPEN), False
    return rep, True


def reported_question_ids(user, question_ids):
    return set(ExamQuestionReport.objects.filter(
        reporter=user, status=ExamQuestionReport.STATUS_OPEN, question_id__in=list(question_ids),
    ).values_list('question_id', flat=True))


def queue(viewer, status=ExamQuestionReport.STATUS_OPEN, limit=200):
    """Reports grouped by question, newest activity first."""
    qs = (ExamQuestionReport.objects
          .filter(status=status)
          .select_related('question', 'reporter', 'resolved_by')
          .order_by('-created_at'))
    visible = perms.visible_q(viewer)
    allowed = set(ExamQuestion.objects.filter(visible).filter(
        pk__in=qs.values('question_id')).values_list('pk', flat=True))
    groups = OrderedDict()
    for rep in qs[:2000]:
        if rep.question_id not in allowed or not perms.can_edit_row(viewer, rep.question):
            continue
        g = groups.get(rep.question_id)
        if g is None:
            q = rep.question
            g = groups[rep.question_id] = {
                'question': {
                    'id': str(q.pk), 'stem': q.stem, 'exam_type': q.exam_type, 'subject': q.subject,
                    'topic': q.topic, 'year': q.year, 'status': q.status,
                    'options': [{'text': o.get('text', ''), 'is_correct': bool(o.get('is_correct'))}
                                for o in (q.options or [])],
                },
                'report_count': 0, 'reasons': {}, 'reports': [], 'latest': rep.created_at,
            }
        g['report_count'] += 1
        g['reasons'][rep.reason] = g['reasons'].get(rep.reason, 0) + 1
        g['reports'].append({
            'id': str(rep.pk), 'reason': rep.reason, 'reason_label': rep.get_reason_display(),
            'message': rep.message, 'chosen_answer': rep.chosen_answer,
            'reporter': rep.reporter.get_full_name() or rep.reporter.display_identifier,
            'created_at': rep.created_at.isoformat(),
            'resolution_note': rep.resolution_note,
        })
        if len(groups) >= limit and rep.question_id not in groups:
            break
    return list(groups.values())


@transaction.atomic
def resolve(viewer, *, question_id, outcome, note='', request=None):
    if outcome not in OUTCOMES:
        raise ReportError('invalid_outcome')
    question_id = parse_uuid(question_id)
    q = ExamQuestion.objects.select_for_update().filter(pk=question_id).first() if question_id else None
    if q is None or not perms.can_edit_row(viewer, q):
        raise ReportError('not_found', 404)
    if outcome == 'unpublish' and not perms.can_publish(viewer):
        raise ReportError('publish_forbidden', 403)
    open_reports = list(ExamQuestionReport.objects.select_for_update()
                        .filter(question=q, status=ExamQuestionReport.STATUS_OPEN).select_related('reporter'))
    if not open_reports:
        raise ReportError('nothing_open', 409)
    note = (note or '').strip()[:500]
    before = q.status
    if outcome == 'unpublish' and q.status != ExamQuestion.STATUS_DRAFT:
        q.status = ExamQuestion.STATUS_DRAFT
        answers.log_history(q, viewer, ExamQuestion.STATUS_DRAFT, from_status=before,
                            source='question_report', note=note)
        q.save(update_fields=['status', 'review_history', 'updated_at'])
    final = ExamQuestionReport.STATUS_DISMISSED if outcome == 'dismissed' else ExamQuestionReport.STATUS_FIXED
    now = timezone.now()
    ExamQuestionReport.objects.filter(pk__in=[r.pk for r in open_reports]).update(
        status=final, resolved_by=viewer, resolved_at=now, resolution_note=note)
    record_admin_action(viewer, 'EXAMBANK_QUESTION_REPORT_RESOLVE', 'exam_question', str(q.pk),
                        before={'status': before},
                        after={'status': q.status, 'outcome': outcome, 'reports': len(open_reports)},
                        request=request)
    _notify_reporters(q, open_reports, outcome, note)
    return {'question_id': str(q.pk), 'outcome': outcome, 'closed': len(open_reports), 'question_status': q.status}


def _notify_reporters(q, reports, outcome, note):
    from apps.notifications.models import Notification

    if outcome == 'dismissed':
        title = _('We checked the question you reported')
        body = _('A reviewer checked it and found it correct.')
    else:
        title = _('Thanks — the question you reported was fixed')
        body = _('A reviewer corrected it, or removed it from practice papers while it is fixed.')
    if note:
        body = f'{body} {_("Reviewer note:")} {note}'
    seen = set()
    for rep in reports:
        if rep.reporter_id in seen or not rep.reporter.is_active:
            continue
        seen.add(rep.reporter_id)
        try:
            Notification.objects.create(
                recipient=rep.reporter, notification_type=Notification.TYPE_SYSTEM,
                title=title, message=f'{q.exam_type} {q.subject}: {body}',
                related_object_type='exam_question', related_object_id=str(q.pk),
            )
        except Exception:
            pass
