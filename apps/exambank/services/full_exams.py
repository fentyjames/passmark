"""Full exams (objective + essay/theory + alternative to practical under one
code): assembly, publish checklist and marks maths.

Problem codes are stable machine strings (``paper_has_no_questions:2``);
``problem_message`` turns one into text for the admin screen.
"""
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as _noop

from apps.accounts.audit_chain import record_admin_action

from ..models import ExamPaper, ExamQuestion, FullExam, FullExamPaper
from . import durations, section_rules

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
