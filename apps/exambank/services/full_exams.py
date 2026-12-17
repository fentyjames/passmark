"""Full exams (objective + essay/theory + alternative to practical under one
code): assembly, publish checklist and marks maths.

Problem codes are stable machine strings (``paper_has_no_questions:2``);
``problem_message`` turns one into text for the admin screen.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as _noop

from apps.accounts.audit_chain import record_admin_action

from ..models import EXAM_TYPES, ExamPaper, ExamQuestion, ExamSession, FullExam, FullExamAttempt, FullExamPaper
from . import durations, entitlements, section_rules, sessions

ZERO = Decimal('0')

SECTION_RULE_REASONS = {
    'rules_not_list': _noop('The section rules must be a list.'),
    'rule_not_object': _noop('Each section rule must have a label, questions and an answer count.'),
    'rule_needs_questions': _noop('Each section rule needs a list of question numbers.'),
    'unknown_question': _noop('A section rule names a question number that is not on this paper.'),
    'question_in_two_sections': _noop('A question is listed in two sections.'),
    'bad_answer_count': _noop('The number of questions to answer must be 1 or more.'),
    'answer_exceeds_questions': _noop('A section asks for more answers than it has questions.'),
}


class FullExamError(Exception):
    def __init__(self, code, status=400, **extra):
        super().__init__(code)
        self.code = code
        self.status = status
        self.extra = extra


def _published(paper):
    return ExamQuestion.objects.filter(paper=paper, status=ExamQuestion.STATUS_PUBLISHED)


def _is_auto(question):
    return question.question_type in ExamQuestion.AUTO_MARKED


def paper_max_marks(fe_paper: FullExamPaper) -> Decimal:
    """Most marks a candidate can score on this paper.

    Objective: one mark per published auto-marked question. Written: the sum
    of part marks per main question; in a section "answer N of M" only the N
    largest question totals count, and questions outside any section count in
    full."""
    paper = fe_paper.paper
    questions = list(_published(paper))
    if fe_paper.role == ExamPaper.ROLE_OBJECTIVE:
        return Decimal(sum(1 for q in questions if _is_auto(q)))
    totals = defaultdict(lambda: ZERO)
    for q in questions:
        if _is_auto(q):
            continue
        totals[q.question_number] += Decimal(q.marks or 0)
    in_section = set()
    result = ZERO
    for rule in paper.section_rules or []:
        nums = [int(n) for n in rule.get('questions', [])]
        in_section.update(nums)
        values = sorted((totals.get(n, ZERO) for n in nums), reverse=True)
        take = rule.get('answer')
        result += sum(values[:take] if take else values, ZERO)
    result += sum((t for n, t in totals.items() if n not in in_section), ZERO)
    return result


def effective_weight(fe_paper: FullExamPaper) -> Decimal:
    return fe_paper.weight if fe_paper.weight is not None else paper_max_marks(fe_paper)


def _section_rule_reason(paper):
    numbers = {q.question_number for q in _published(paper) if q.question_number is not None}
    try:
        section_rules.validate(paper.section_rules, numbers)
    except ValueError as exc:
        return str(exc)
    return ''


def publish_problems(fe: FullExam) -> list:
    """Everything that stops this exam being published (empty = ready)."""
    rows = list(fe.papers.select_related('paper').order_by('position'))
    problems = []
    if not rows or rows[0].role != ExamPaper.ROLE_OBJECTIVE:
        problems.append('first_not_objective')
    for row in rows:
        pos, paper = row.position, row.paper
        questions = list(_published(paper).order_by('question_number', 'part_label'))
        if not questions:
            problems.append(f'paper_has_no_questions:{pos}')
        if durations.resolve(fe.exam_type, fe.subject, paper.paper_label, len(questions),
                             whole_paper=True).basis == durations.BASIS_ESTIMATED:
            problems.append(f'paper_no_duration:{pos}')
        if not paper.rights_confirmed:
            problems.append(f'paper_rights_not_confirmed:{pos}')
        if row.role != ExamPaper.ROLE_OBJECTIVE:
            for q in questions:
                if _is_auto(q):
                    continue
                if q.marks is None:
                    problems.append(f'part_missing_marks:{q.pk}')
                if not (q.marking_scheme or '').strip():
                    problems.append(f'part_missing_scheme:{q.pk}')
            if _section_rule_reason(paper):
                problems.append(f'bad_section_rules:{pos}')
    return problems


def problem_message(code: str) -> str:
    kind, _sep, arg = code.partition(':')
    if kind == 'first_not_objective':
        return _('The first paper must be the Objective paper.')
    if kind == 'paper_has_no_questions':
        return _('Paper %(pos)s has no published questions.') % {'pos': arg}
    if kind == 'paper_no_duration':
        return _('Paper %(pos)s has no approved exam time. Add one in Exam settings.') % {'pos': arg}
    if kind == 'paper_rights_not_confirmed':
        return _('Paper %(pos)s: confirm that we may use this paper.') % {'pos': arg}
    if kind == 'part_missing_marks':
        return _('A part of a written question (id %(id)s) has no marks.') % {'id': arg}
    if kind == 'part_missing_scheme':
        return _('A part of a written question (id %(id)s) has no marking scheme.') % {'id': arg}
    if kind == 'bad_section_rules':
        return _('Paper %(pos)s has invalid section rules.') % {'pos': arg}
    return code


def problem_messages(fe: FullExam, problems) -> list:
    out = []
    papers = {r.position: r.paper for r in fe.papers.select_related('paper')}
    for code in problems:
        kind, _sep, arg = code.partition(':')
        if kind == 'bad_section_rules' and arg.isdigit() and int(arg) in papers:
            reason = _section_rule_reason(papers[int(arg)])
            text = _('Paper %(pos)s has invalid section rules.') % {'pos': arg}
            if reason in SECTION_RULE_REASONS:
                text = f'{text} {_(SECTION_RULE_REASONS[reason])}'
            out.append(text)
        else:
            out.append(problem_message(code))
    return out


def _snapshot(fe):
    return {'title': fe.title, 'is_published': fe.is_published}


def publish(fe: FullExam, actor, request=None) -> FullExam:
    problems = publish_problems(fe)
    if problems:
        raise FullExamError('not_ready', problems=problems, messages=problem_messages(fe, problems))
    with transaction.atomic():
        before = _snapshot(fe)
        fe.is_published = True
        fe.save(update_fields=['is_published', 'updated_at'])
        record_admin_action(actor, 'FULL_EXAM_PUBLISH', fe._meta.db_table, str(fe.pk), before=before,
                            after=_snapshot(fe), request=request)
    return fe


def unpublish(fe: FullExam, actor, request=None) -> FullExam:
    with transaction.atomic():
        before = _snapshot(fe)
        fe.is_published = False
        fe.save(update_fields=['is_published', 'updated_at'])
        record_admin_action(actor, 'FULL_EXAM_UNPUBLISH', fe._meta.db_table, str(fe.pk), before=before,
                            after=_snapshot(fe), request=request)
    return fe


# ── Candidates: catalog and start (paper 1, charged once) ──────────────

# Refusals that only mean "no paid access": a full exam is never on the free trial.
_NEEDS_ACCESS = ('free_used', 'verify_contact')


def _signed_in(user) -> bool:
    return bool(user is not None and getattr(user, 'is_authenticated', False))


def visible_q(user) -> Q:
    """Published full exams this user may see: platform-wide ones, plus their
    own school's."""
    q = Q(is_published=True, organization__isnull=True)
    org_id = getattr(user, 'organization_id', None) if _signed_in(user) else None
    if org_id:
        q |= Q(is_published=True, organization_id=org_id)
    return q


def allowed_types(user):
    from apps.accounts.levels import allowed_exam_types
    return allowed_exam_types(user) if _signed_in(user) else EXAM_TYPES


def paper_minutes(fe: FullExam, fe_paper: FullExamPaper) -> int:
    count = _published(fe_paper.paper).count()
    return durations.resolve(fe.exam_type, fe.subject, fe_paper.paper.paper_label, count,
                             whole_paper=True).minutes


def _running_attempt(user, fe):
    return (FullExamAttempt.objects.filter(user=user, full_exam=fe, status=FullExamAttempt.STATUS_IN_PROGRESS)
            .select_related('grant').first())


def _latest_sitting(attempt):
    return attempt.sittings.order_by('-position', '-started_at').first()


def start(user, fe: FullExam, request=None):
    """Open paper 1 of `fe` for `user`: -> (attempt, paper-1 sitting, resumed).

    One entitlement decision for the whole exam, charged once when paper 1
    starts (entitlements.consume inside the transaction that creates the
    attempt and its first sitting). A running attempt is resumed without a
    new charge. Never on the free trial, never for visitors."""
    if not _signed_in(user):
        raise FullExamError('sign_in_required', 401)
    if not FullExam.objects.filter(visible_q(user), pk=fe.pk).exists():
        raise FullExamError('not_found', 404)
    if fe.exam_type not in allowed_types(user):
        raise FullExamError('tier_not_for_level', 403)
    running = _running_attempt(user, fe)
    if running is not None:
        return running, _latest_sitting(running), True
    first = fe.papers.select_related('paper').order_by('position').first()
    if first is None or first.role != ExamPaper.ROLE_OBJECTIVE:
        raise FullExamError('not_found', 404)
    # One standard exam at a time (uniq_active_exam_session_per_user).
    other = sessions.active_exam_for(user)
    if other is not None:
        raise FullExamError('exam_in_progress', 409, session_id=str(other.pk))
    from . import guest_quota
    if guest_quota.applies_to(user) and not guest_quota.user_may_start(user):
        raise FullExamError('guest_daily_limit', 429)

    spec = sessions.SessionSpec(exam_type=fe.exam_type, subject=fe.subject, kind=ExamSession.KIND_PAPER,
                                year=fe.year, paper_id=str(first.paper_id))
    decision = entitlements.decide(user, None, spec, ExamSession.MODE_EXAM)
    if decision.allowed and decision.source == entitlements.SOURCE_FREE:
        raise FullExamError('full_exam_needs_access', 403, unlock_options=entitlements.unlock_options(user))
    if not decision.allowed:
        if decision.reason_code in _NEEDS_ACCESS:
            raise FullExamError('full_exam_needs_access', 403, unlock_options=entitlements.unlock_options(user))
        raise FullExamError(decision.reason_code or 'forbidden', 403, unlock_options=decision.unlock_options)

    now = sessions._now()
    try:
        with transaction.atomic():
            attempt = FullExamAttempt.objects.create(
                user=user, full_exam=fe, grant=decision.grant, entitlement_source=decision.source,
                organization_id=getattr(user, 'organization_id', None),
                status=FullExamAttempt.STATUS_IN_PROGRESS, current_position=first.position, started_at=now,
                window_ends_at=now + timedelta(days=fe.attempt_window_days))
            s = sessions.start_linked(user, first.paper, attempt=attempt, position=first.position,
                                      kind=ExamSession.KIND_PAPER, decision=decision, request=request)
    except IntegrityError:
        # Lost a race: another request created the attempt (charged once there),
        # or another standard exam started meanwhile.
        running = _running_attempt(user, fe)
        if running is not None:
            return running, _latest_sitting(running), True
        other = sessions.active_exam_for(user)
        if other is not None:
            raise FullExamError('exam_in_progress', 409, session_id=str(other.pk))
        raise
    return attempt, s, False


def attempt_summary(attempt) -> dict:
    return {'id': str(attempt.pk), 'full_exam_id': str(attempt.full_exam_id), 'status': attempt.status,
            'current_position': attempt.current_position, 'started_at': attempt.started_at,
            'window_ends_at': attempt.window_ends_at, 'entitlement_source': attempt.entitlement_source}


def catalog(user) -> list:
    """Published full exams for the user's tier, with papers, times and marks."""
    rows = (FullExam.objects.filter(visible_q(user), exam_type__in=list(allowed_types(user)))
            .prefetch_related('papers__paper').order_by('-year', 'subject', 'title', 'pk'))
    running = {}
    if _signed_in(user):
        running = {a.full_exam_id: a for a in FullExamAttempt.objects.filter(
            user=user, status=FullExamAttempt.STATUS_IN_PROGRESS)}
    out = []
    for fe in rows:
        papers, total, minutes = [], ZERO, 0
        for fp in sorted(fe.papers.all(), key=lambda r: r.position):
            mins = paper_minutes(fe, fp)
            weight = effective_weight(fp)
            total += weight
            minutes += mins
            papers.append({'position': fp.position, 'role': fp.role, 'paper_label': fp.paper.paper_label,
                           'title': fp.paper.title, 'minutes': mins,
                           'max_marks': f'{paper_max_marks(fp):.2f}', 'weight': f'{weight:.2f}'})
        attempt = running.get(fe.pk)
        out.append({'id': str(fe.pk), 'title': fe.title, 'exam_type': fe.exam_type, 'country': fe.country,
                    'subject': fe.subject, 'year': fe.year, 'sitting': fe.sitting,
                    'attempt_window_days': fe.attempt_window_days, 'papers': papers,
                    'total_marks': f'{total:.2f}', 'total_minutes': minutes,
                    'attempt': attempt_summary(attempt) if attempt is not None else None})
    return out
