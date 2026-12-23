"""How long an exam sitting lasts, and how honestly we can say so.

resolve(exam_type, subject, paper_label, question_count, whole_paper=False)
-> Duration(seconds, basis, label, is_complete_paper)

Order (only rows that are active and approved; an `official` row also
needs a non-empty `source`):
1. official row for this exact paper, then the subject's any-paper row;
2. recommended row, exact paper then any paper;
3. `estimated` = recommended seconds per question (System configuration,
   `exams`) x number of questions, never below `min_minutes`.

A row with `question_count` is pro-rated when the sitting has a different
number of questions, and the label says the paper was shortened. A row
without `question_count` cannot be pro-rated, so it only applies to a whole
paper. `is_complete_paper` is true only for a whole past paper whose
question count equals the row's `question_count`.

No official WAEC time is ever seeded or guessed here: an official time only
exists once a person enters it with its source and someone approves it.
"""
from dataclasses import dataclass
from typing import Optional

from django.utils.translation import gettext as _

from ..models import ExamDuration

MAX_SECONDS = 6 * 3600

BASIS_OFFICIAL = ExamDuration.BASIS_OFFICIAL
BASIS_RECOMMENDED = ExamDuration.BASIS_RECOMMENDED
BASIS_ESTIMATED = 'estimated'


@dataclass(frozen=True)
class Duration:
    seconds: int
    basis: str
    label: str
    is_complete_paper: bool = False
    row_id: Optional[str] = None

    @property
    def minutes(self):
        return round(self.seconds / 60)


def _approved_rows(exam_type, subject):
    qs = (ExamDuration.objects.filter(exam_type=exam_type, subject__iexact=subject or '', is_active=True,
                                      approved_at__isnull=False))
    return [r for r in qs if r.is_approved]


def approved_rows_for(pairs) -> dict:
    """Approved rows of many (exam_type, subject) pairs in one query, for list views:
    {(exam_type, lower-case subject): [rows]}, one of which goes to resolve(rows=...)."""
    out = {(t, (s or '').lower()): [] for t, s in pairs}
    for r in ExamDuration.objects.filter(exam_type__in={t for t, _s in out}, is_active=True,
                                         approved_at__isnull=False):
        key = (r.exam_type, (r.subject or '').lower())
        if key in out and r.is_approved:
            out[key].append(r)
    return out


def _pick(rows, basis, paper_label):
    label = (paper_label or '').strip().lower()
    of_basis = [r for r in rows if r.basis == basis]
    if label:
        exact = [r for r in of_basis if (r.paper_label or '').strip().lower() == label]
        if exact:
            return exact[0]
    anyp = [r for r in of_basis if not (r.paper_label or '').strip()]
    return anyp[0] if anyp else None


def _min_seconds():
    from apps.core import runtime_config
    return int(runtime_config.exams()['min_minutes']) * 60


def estimated(exam_type, question_count) -> Duration:
    from apps.core import runtime_config
    cfg = runtime_config.exams()
    per_q = cfg['recommended_seconds_per_question'].get(exam_type, 60)
    n = max(int(question_count or 0), 1)
    seconds = min(max(per_q * n, int(cfg['min_minutes']) * 60), MAX_SECONDS)
    return Duration(seconds=seconds, basis=BASIS_ESTIMATED,
                    label=_('Estimated from the number of questions (%(n)s questions). Not an official exam time.')
                    % {'n': n})


def from_row(row: ExamDuration, question_count, whole_paper=False) -> Optional[Duration]:
    """The time a row gives this sitting, or None when it cannot apply
    (not approved, or no question_count to pro-rate a partial sitting)."""
    if row is None or not row.is_approved:
        return None
    n = int(question_count or 0)
    full = row.minutes * 60
    exam = row.exam_type
    official = row.basis == BASIS_OFFICIAL
    if row.question_count:
        if n == row.question_count:
            complete = bool(whole_paper)
            if official:
                label = _('Official %(exam)s time for this paper.') % {'exam': exam}
            else:
                label = _('Recommended time (not an official %(exam)s time).') % {'exam': exam}
            return Duration(full, row.basis, label, complete, str(row.pk))
        seconds = round(full * n / row.question_count) if n else full
        seconds = min(max(seconds, min(_min_seconds(), full)), MAX_SECONDS)
        args = {'exam': exam, 'n': n, 'total': row.question_count}
        if official:
            label = _('Official %(exam)s time, pro-rated for %(n)s of %(total)s questions. '
                      'Not the complete paper.') % args
        else:
            label = _('Recommended time, pro-rated for %(n)s of %(total)s questions '
                      '(not an official %(exam)s time).') % args
        return Duration(seconds, row.basis, label, False, str(row.pk))
    if not whole_paper:
        return None
    if official:
        label = _('Official %(exam)s time for this paper.') % {'exam': exam}
    else:
        label = _('Recommended time (not an official %(exam)s time).') % {'exam': exam}
    return Duration(min(full, MAX_SECONDS), row.basis, label, False, str(row.pk))


def resolve(exam_type, subject, paper_label='', question_count=0, whole_paper=False, rows=None) -> Duration:
    if rows is None:
        rows = _approved_rows(exam_type, subject)
    for basis in (BASIS_OFFICIAL, BASIS_RECOMMENDED):
        found = from_row(_pick(rows, basis, paper_label), question_count, whole_paper)
        if found:
            return found
    return estimated(exam_type, question_count)
