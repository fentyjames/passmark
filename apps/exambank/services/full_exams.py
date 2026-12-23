"""Full exams (objective + essay/theory + alternative to practical under one
code): assembly, publish checklist and marks maths.

Problem codes are stable machine strings (``paper_has_no_questions:2``);
``problem_message`` turns one into text for the admin screen.
"""
import logging
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as _noop

from apps.accounts.audit_chain import record_admin_action

from ..models import (EXAM_TYPES, ExamAccessGrant, ExamPaper, ExamQuestion, ExamSession, FullExam,
                      FullExamAttempt, FullExamPaper, WrittenAnswer)
from . import durations, entitlements, section_rules, sessions, written_marking

logger = logging.getLogger(__name__)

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


def _published_rows(paper) -> list:
    """The paper's published questions, from preload() when a list view ran it."""
    rows = getattr(paper, '_published_rows', None)
    return rows if rows is not None else list(_published(paper).order_by('question_number', 'part_label'))


def preload(exams) -> None:
    """Load the questions and durations of many exams in two queries. For
    read-only lists of exams with `papers__paper` prefetched: the rows stay on
    these instances, and questions hold only the fields the marks maths and the
    publish checklist read."""
    exams = list(exams)
    durations_by_key = durations.approved_rows_for((fe.exam_type, fe.subject) for fe in exams)
    for fe in exams:
        fe._duration_rows = durations_by_key[(fe.exam_type, (fe.subject or '').lower())]
    papers = [fp.paper for fe in exams for fp in fe.papers.all()]
    by_paper = defaultdict(list)
    for q in (ExamQuestion.objects.filter(paper__in={p.pk for p in papers}, status=ExamQuestion.STATUS_PUBLISHED)
              .only('paper_id', 'question_type', 'question_number', 'part_label', 'marks', 'marking_scheme')
              .order_by('question_number', 'part_label')):
        by_paper[q.paper_id].append(q)
    for p in papers:
        p._published_rows = by_paper[p.pk]


def _is_auto(question):
    return question.question_type in ExamQuestion.AUTO_MARKED


def paper_max_marks(fe_paper: FullExamPaper) -> Decimal:
    """Most marks a candidate can score on this paper.

    Objective: one mark per published auto-marked question. Written: the sum
    of part marks per main question; in a section "answer N of M" only the N
    largest question totals count, and questions outside any section count in
    full."""
    paper = fe_paper.paper
    questions = _published_rows(paper)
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
    numbers = {q.question_number for q in _published_rows(paper) if q.question_number is not None}
    try:
        section_rules.validate(paper.section_rules, numbers)
    except ValueError as exc:
        return str(exc)
    return ''


def _same_exam(fe: FullExam, paper: ExamPaper) -> bool:
    """The paper is from this exam: same exam type, subject (any case) and year."""
    return (paper.exam_type == fe.exam_type and (paper.subject or '').strip().casefold()
            == (fe.subject or '').strip().casefold() and paper.year == fe.year)


def exam_paper_rows(fe: FullExam) -> list:
    """The exam's papers in order, using prefetched rows when there are any."""
    if 'papers' in getattr(fe, '_prefetched_objects_cache', {}):
        return sorted(fe.papers.all(), key=lambda r: r.position)
    return list(fe.papers.select_related('paper').order_by('position'))


def publish_problems(fe: FullExam) -> list:
    """Everything that stops this exam being published (empty = ready)."""
    rows = exam_paper_rows(fe)
    problems = []
    if not rows or rows[0].role != ExamPaper.ROLE_OBJECTIVE:
        problems.append('first_not_objective')
    for row in rows:
        pos, paper = row.position, row.paper
        questions = _published_rows(paper)
        if not questions:
            problems.append(f'paper_has_no_questions:{pos}')
        if durations.resolve(fe.exam_type, fe.subject, paper.paper_label, len(questions),
                             whole_paper=True, rows=getattr(fe, '_duration_rows', None)).basis == durations.BASIS_ESTIMATED:
            problems.append(f'paper_no_duration:{pos}')
        if not paper.rights_confirmed:
            problems.append(f'paper_rights_not_confirmed:{pos}')
        if not _same_exam(fe, paper):
            problems.append(f'paper_mismatch:{pos}')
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


def _preview_question(q) -> dict:
    return {
        'id': str(q.id), 'number': q.question_number, 'part_label': q.part_label or '',
        'parent_stem': q.parent_stem or '', 'instructions': q.instructions or '', 'stem': q.stem,
        'question_type': q.question_type, 'answer_format': q.answer_format or ExamQuestion.FORMAT_TEXT,
        'options': [{'text': o.get('text', ''), 'is_correct': bool(o.get('is_correct'))}
                    for o in (q.options or []) if isinstance(o, dict)],
        'marks': q.marks, 'marking_scheme': q.marking_scheme or '', 'correct_answer': q.correct_answer or '',
        'diagram': q.student_diagram_url,
    }


def preview(fe: FullExam) -> list:
    """Staff preview of every paper, in sitting order: the published questions a
    candidate will get, with the answer key and marking scheme (never sent to
    candidates; the API action is admin-only)."""
    out = []
    for row in fe.papers.select_related('paper').order_by('position'):
        questions = (_published(row.paper).select_related('diagram')
                     .order_by(F('question_number').asc(nulls_last=True), 'part_label', 'created_at', 'id'))
        out.append({
            'position': row.position, 'role': row.role, 'paper_id': str(row.paper_id),
            'label': row.paper.paper_label or row.paper.title, 'minutes': paper_minutes(fe, row),
            'max_marks': str(paper_max_marks(row)), 'weight': str(effective_weight(row)),
            'section_rules': row.paper.section_rules or [],
            'questions': [_preview_question(q) for q in questions],
        })
    return out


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
    if kind == 'paper_mismatch':
        return _('Paper %(pos)s is not from this exam: its exam, subject or year is different.') % {'pos': arg}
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
    rows = getattr(fe_paper.paper, '_published_rows', None)
    count = len(rows) if rows is not None else _published(fe_paper.paper).count()
    return durations.resolve(fe.exam_type, fe.subject, fe_paper.paper.paper_label, count,
                             whole_paper=True, rows=getattr(fe, '_duration_rows', None)).minutes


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
        reason = _settle(running)['reason']
        if reason == 'grant_revoked':
            raise FullExamError('grant_revoked', 403)
        if reason not in _ENDED or running.status == FullExamAttempt.STATUS_IN_PROGRESS:
            return running, _latest_sitting(running), True   # still open (a paper began meanwhile)
        # The old attempt is over (window passed / nothing left): a fresh start, charged again.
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
            'window_ends_at': attempt.window_ends_at, 'entitlement_source': attempt.entitlement_source,
            'finished_at': attempt.finished_at, 'skipped_positions': list(attempt.skipped_positions or []),
            'papers_taken': attempt.papers_taken}


def catalog(user) -> list:
    """Published full exams for the user's tier, with papers, times and marks."""
    rows = (FullExam.objects.filter(visible_q(user), exam_type__in=list(allowed_types(user)))
            .prefetch_related('papers__paper').order_by('-year', 'subject', 'title', 'pk'))
    running = {}
    if _signed_in(user):
        running = {a.full_exam_id: a for a in FullExamAttempt.objects.filter(
            user=user, status=FullExamAttempt.STATUS_IN_PROGRESS)}
    rows = list(rows)
    preload(rows)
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


# ── Candidates: next paper, stop, window (spec §7 steps 3, 4 and 6) ─────

# next_step reasons that end the attempt when acted on (no paper can follow).
_ENDED = ('grant_revoked', 'window_closed', 'no_more_papers')
_REFUSAL_STATUS = {'attempt_closed': 409, 'previous_paper_active': 409, 'no_more_papers': 409,
                   'window_closed': 403, 'grant_revoked': 403}


def _grant_revoked(attempt) -> bool:
    return bool(attempt.grant_id and attempt.grant is not None and attempt.grant.revoked_at)


def _next_paper(attempt):
    """The paper after the furthest one started, or None."""
    started = attempt.sittings.order_by('-position').values_list('position', flat=True).first() or 0
    return (attempt.full_exam.papers.select_related('paper').filter(position__gt=started)
            .order_by('position').first())


def _active_sitting(attempt):
    """The attempt's running sitting (lazily closed when past deadline + grace)."""
    s = attempt.sittings.filter(status=ExamSession.STATUS_ACTIVE).order_by('-position').first()
    if s is None:
        return None
    s = sessions.expire_if_due(s)
    return s if s.status == ExamSession.STATUS_ACTIVE else None


def next_step(attempt) -> dict:
    """What the candidate can do next: {'position', 'role', 'can_continue', 'reason'}.

    reason: '' (may continue), 'attempt_closed', 'grant_revoked' (refunded),
    'previous_paper_active', 'no_more_papers' or 'window_closed'. A paper
    started before the window ended may still be finished."""
    if attempt.status != FullExamAttempt.STATUS_IN_PROGRESS:
        return {'position': None, 'role': '', 'can_continue': False, 'reason': 'attempt_closed'}
    nxt = _next_paper(attempt)
    pos, role = (nxt.position, nxt.role) if nxt is not None else (None, '')
    if _grant_revoked(attempt):
        reason = 'grant_revoked'
    elif _active_sitting(attempt) is not None:
        reason = 'previous_paper_active'
    elif nxt is None:
        reason = 'no_more_papers'
    elif sessions._now() >= attempt.window_ends_at:
        reason = 'window_closed'
    else:
        reason = ''
    return {'position': pos, 'role': role, 'can_continue': not reason, 'reason': reason}


def _latest_sittings(attempt) -> dict:
    """position -> the latest sitting of that paper."""
    out = {}
    for s in attempt.sittings.order_by('position', 'started_at'):
        out[s.position] = s
    return out


def _taken(sitting) -> bool:
    return sitting is not None and sitting.status == ExamSession.STATUS_SUBMITTED


def row_marks(row) -> Decimal:
    """Marks of one selected written row: the confirmed mark, else the AI
    mark (provisional), else 0."""
    if row.status == WrittenAnswer.STATUS_CONFIRMED and row.final_marks is not None:
        return row.final_marks
    if row.ai_marks is not None:
        return row.ai_marks
    return ZERO


def _counted_rows(sitting):
    # Only chosen questions count; unchosen ones are confirmed with no mark.
    return WrittenAnswer.objects.filter(session=sitting, selected=True)


def snapshot_papers(attempt) -> list:
    """The exam's papers as they stand now, for FullExamAttempt.paper_snapshot."""
    return [{'position': fp.position, 'paper_id': str(fp.paper_id), 'paper_label': fp.paper.paper_label,
             'title': fp.paper.title, 'role': fp.role, 'max': str(paper_max_marks(fp)),
             'weight': str(effective_weight(fp))}
            for fp in attempt.full_exam.papers.select_related('paper').order_by('position')]


def _paper_rows(attempt) -> list:
    """Per paper {position, paper_label, title, role, max, weight}: from the
    snapshot taken when the attempt ended, else (still running) the live
    papers."""
    snap = attempt.paper_snapshot or []
    if not snap:
        snap = snapshot_papers(attempt)
    return [dict(row, max=Decimal(row['max']), weight=Decimal(row['weight'])) for row in snap]


def paper_scores(attempt) -> list:
    """Per paper of the attempt: {position, role, taken, marks, max, weight,
    status} with status 'final', 'provisional' (some written mark not yet
    confirmed by a person) or 'not_taken'. Objective marks are the sitting's
    correct answers out of its total. Max and weight come from the attempt's
    paper snapshot once it has ended."""
    sittings = _latest_sittings(attempt)
    out = []
    for fp in _paper_rows(attempt):
        s = sittings.get(fp['position'])
        taken = _taken(s) and fp['position'] not in (attempt.skipped_positions or [])
        weight = fp['weight']
        if not taken:
            marks, top, state = ZERO, fp['max'], 'not_taken'
        elif fp['role'] == ExamPaper.ROLE_OBJECTIVE:
            marks = Decimal(s.correct)
            top = Decimal(s.total) if s.total else fp['max']
            state = 'final'
        else:
            rows = list(_counted_rows(s))
            top = fp['max']
            marks = min(sum((row_marks(r) for r in rows), ZERO), top)
            pending = any(r.status != WrittenAnswer.STATUS_CONFIRMED for r in rows)
            state = 'provisional' if pending else 'final'
        out.append({'position': fp['position'], 'role': fp['role'], 'taken': taken, 'marks': marks, 'max': top,
                    'weight': weight, 'status': state, 'paper_label': fp['paper_label'], 'title': fp['title']})
    return out


def compute_result(attempt) -> FullExamAttempt:
    """Combined marks, percentage and grade (spec §9).

    combined = sum over taken papers of marks / max x weight; max_marks = the
    weights of all papers (a "Not taken" paper scores 0 of its weight). A
    letter grade only when every paper was taken and the attempt is final."""
    from .simulator import calculate_waec_grade
    fields = ['total_marks', 'max_marks', 'percentage', 'grade']
    if attempt.status != FullExamAttempt.STATUS_IN_PROGRESS and not attempt.paper_snapshot:
        attempt.paper_snapshot = snapshot_papers(attempt)   # ended before snapshots existed
        fields.append('paper_snapshot')
    scores = paper_scores(attempt)
    combined = sum(((sc['marks'] / sc['max']) * sc['weight'] for sc in scores if sc['taken'] and sc['max'] > 0),
                   ZERO)
    top = sum((sc['weight'] for sc in scores), ZERO)
    pct = (combined / top * 100).quantize(Decimal('0.1'), ROUND_HALF_UP) if top > 0 else Decimal('0.0')
    complete = bool(scores) and all(sc['taken'] for sc in scores) and not attempt.skipped_positions
    attempt.total_marks = combined.quantize(Decimal('0.01'), ROUND_HALF_UP)
    attempt.max_marks = top.quantize(Decimal('0.01'), ROUND_HALF_UP)
    attempt.percentage = pct
    attempt.grade = (calculate_waec_grade(float(pct))['grade']
                     if complete and attempt.status == FullExamAttempt.STATUS_FINAL else '')
    attempt.save(update_fields=fields)
    return attempt


def is_complete(attempt) -> bool:
    """Every paper sat (none "Not taken")."""
    return not attempt.skipped_positions and all(sc['taken'] for sc in paper_scores(attempt))


def result_detail(attempt) -> list:
    """paper_scores plus what the result page and PDF show per paper: the
    objective score, and per written part the marks, AI feedback, marker
    comment, model answer and marking scheme. Schemes and model answers
    only for a submitted sitting (never while a paper is running)."""
    sittings = _latest_sittings(attempt)
    out = []
    for sc in paper_scores(attempt):
        s = sittings.get(sc['position'])
        row = dict(sc, correct=None, total=None, parts=[])
        if sc['taken'] and sc['role'] == ExamPaper.ROLE_OBJECTIVE:
            row['correct'], row['total'] = s.correct, s.total
        elif sc['taken']:
            show = s.status == ExamSession.STATUS_SUBMITTED
            for r in _counted_rows(s).order_by('question_number', 'part_label', 'question_key'):
                if r.status == WrittenAnswer.STATUS_CONFIRMED and r.final_marks is not None:
                    state, marks = 'final', r.final_marks
                elif r.ai_marks is not None:
                    state, marks = 'ai', r.ai_marks
                else:
                    state, marks = 'awaiting', None   # e.g. a photo-only answer: no AI mark
                row['parts'].append({
                    'number': r.question_number, 'part_label': r.part_label, 'stem': r.stem_snapshot,
                    'max': r.max_marks, 'marks': marks, 'state': state, 'text': r.text, 'has_photo': bool(r.photo),
                    'photo_id': str(r.pk), 'ai_feedback': r.ai_feedback if r.ai_marks is not None else '',
                    'marker_comment': r.marker_comment if r.status == WrittenAnswer.STATUS_CONFIRMED else '',
                    'model_answer': r.model_answer_snapshot if show else '',
                    'scheme': r.marking_scheme_snapshot if show else ''})
        out.append(row)
    return out


def _finish(attempt, reason) -> tuple:
    """End the attempt -> (attempt, closed). Papers never started become
    "Not taken"; status from the selected written rows
    (written_marking.marking_status): awaiting_marking / provisional while
    any is unconfirmed, else final.

    Re-checked under the attempt lock: a paper still running (e.g. opened by
    "next" in another tab after the caller's check) keeps the attempt open,
    closed=False. Only a revoked grant ends the running paper (submitted as
    time-up). closed=False too when the attempt had already ended."""
    with transaction.atomic():
        a = FullExamAttempt.objects.select_for_update().select_related('full_exam').get(pk=attempt.pk)
        if a.status != FullExamAttempt.STATUS_IN_PROGRESS:
            return a, False
        for s in a.sittings.filter(status=ExamSession.STATUS_ACTIVE):
            if reason == 'grant_revoked':
                sessions.submit(s, ExamSession.REASON_TIME_UP)
            elif sessions.expire_if_due(s).status == ExamSession.STATUS_ACTIVE:
                return a, False
        started = set(a.sittings.values_list('position', flat=True))
        positions = a.full_exam.papers.order_by('position').values_list('position', flat=True)
        a.skipped_positions = [p for p in positions if p not in started]
        a.papers_taken = a.sittings.filter(status=ExamSession.STATUS_SUBMITTED).values('position').distinct().count()
        a.finished_at = sessions._now()
        a.status = written_marking.marking_status(a)   # final when nothing written is left to mark
        a.paper_snapshot = snapshot_papers(a)   # later bank edits leave this result alone
        a.save(update_fields=['skipped_positions', 'papers_taken', 'finished_at', 'status', 'paper_snapshot'])
        a = compute_result(a)
        if a.status == FullExamAttempt.STATUS_FINAL:   # nothing written left to mark
            pk = a.pk
            transaction.on_commit(lambda: written_marking.notify_final(pk))
    return a, True


def _settle(attempt) -> dict:
    """next_step, and end the attempt when no paper can follow (refund,
    window passed, every paper sat). Returns the step; `attempt.status`
    says whether it ended (a paper opened meanwhile keeps it open)."""
    step = next_step(attempt)
    if step['reason'] in _ENDED:
        _settle_from(attempt, _finish(attempt, step['reason'])[0])
    return step


def _settle_from(attempt, done):
    for f in ('status', 'skipped_positions', 'papers_taken', 'finished_at', 'paper_snapshot',
              'total_marks', 'max_marks', 'percentage', 'grade'):
        setattr(attempt, f, getattr(done, f))


class _GrantRevoked(Exception):
    pass


def _owned(user, attempt):
    if not _signed_in(user) or attempt.user_id != user.pk:
        raise FullExamError('not_found', 404)


def start_next(user, attempt, request=None) -> ExamSession:
    """Open the next paper of a running attempt. Never charged: paper 1 paid
    for the whole exam, so an expired or used-up grant does not block (a
    revoked one does, and ends the attempt)."""
    _owned(user, attempt)
    step = _settle(attempt)
    if step['reason']:
        raise FullExamError(step['reason'], _REFUSAL_STATUS.get(step['reason'], 409))
    other = sessions.active_exam_for(user)
    if other is not None:
        raise FullExamError('exam_in_progress', 409, session_id=str(other.pk))
    kind = ExamSession.KIND_PAPER if step['role'] == ExamPaper.ROLE_OBJECTIVE else ExamSession.KIND_WRITTEN
    try:
        with transaction.atomic():
            a = FullExamAttempt.objects.select_for_update().get(pk=attempt.pk)
            if a.grant_id and ExamAccessGrant.objects.filter(pk=a.grant_id, revoked_at__isnull=False).exists():
                raise _GrantRevoked   # refunded after _settle looked: leave the atomic block, then end it
            if (a.status != FullExamAttempt.STATUS_IN_PROGRESS
                    or a.sittings.filter(position__gte=step['position']).exists()):
                raise FullExamError('previous_paper_active', 409)   # lost a race with another "next"
            fp = a.full_exam.papers.select_related('paper').get(position=step['position'])
            s = sessions.start_linked(user, fp.paper, attempt=a, position=fp.position, kind=kind,
                                      request=request)
            a.current_position = fp.position
            a.save(update_fields=['current_position'])
    except _GrantRevoked:
        _settle_from(attempt, _finish(attempt, 'grant_revoked')[0])
        raise FullExamError('grant_revoked', 403)
    except IntegrityError:
        other = sessions.active_exam_for(user)
        if other is not None:
            raise FullExamError('exam_in_progress', 409, session_id=str(other.pk))
        raise
    attempt.current_position = s.position
    return s


def stop(user, attempt, request=None) -> FullExamAttempt:
    """Stop here: papers not yet started become "Not taken"."""
    _owned(user, attempt)
    step = _settle(attempt)
    if step['reason'] in ('attempt_closed', 'previous_paper_active'):
        raise FullExamError(step['reason'], 409)
    if attempt.status != FullExamAttempt.STATUS_IN_PROGRESS:
        return attempt   # ended just now by _settle (window / refund / all sat)
    done, closed = _finish(attempt, 'stop')
    _settle_from(attempt, done)
    if not closed:
        if done.status == FullExamAttempt.STATUS_IN_PROGRESS:
            raise FullExamError('previous_paper_active', 409)   # "next" in another tab won the lock
        return done   # ended meanwhile by another request: nothing stopped here, no audit row
    record_admin_action(user, 'FULL_EXAM_STOP', done._meta.db_table, str(done.pk),
                        before={'status': FullExamAttempt.STATUS_IN_PROGRESS},
                        after={'status': done.status, 'skipped_positions': done.skipped_positions},
                        request=request)
    return done


def on_paper_submitted(session) -> None:
    """After a linked sitting closes (sessions.submit, on commit): end the
    attempt when no paper can follow."""
    if not session.full_exam_attempt_id:
        return
    attempt = (FullExamAttempt.objects.select_related('grant', 'full_exam')
               .filter(pk=session.full_exam_attempt_id).first())
    if attempt is None or attempt.status != FullExamAttempt.STATUS_IN_PROGRESS:
        return
    _settle(attempt)


def expire_windows(now=None) -> int:
    """Beat sweep: end running attempts whose window has passed (a paper
    still running waits for its own deadline). -> attempts ended."""
    now = now or sessions._now()
    ended = 0
    for attempt in (FullExamAttempt.objects.select_related('grant', 'full_exam')
                    .filter(status=FullExamAttempt.STATUS_IN_PROGRESS, window_ends_at__lte=now)
                    .order_by('window_ends_at')[:500]):
        try:
            _settle(attempt)
            if attempt.status != FullExamAttempt.STATUS_IN_PROGRESS:
                ended += 1
        except Exception:
            logger.exception('Could not close full exam attempt %s', attempt.pk)
    return ended
