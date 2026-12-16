"""Missed-question notebook, spaced review and bookmarks (ReviewCard).

* ``ingest_attempt(attempt_id)`` runs after every submitted sitting (both
  ``practice.record_attempt`` and ``sessions.submit``) on commit. Bank
  questions answered wrong -- or left blank in a timed exam -- enter review
  (box 0, due now). A right answer to a card that is due (or any right
  answer inside a review sitting) promotes it one Leitner box; past the
  last box it is mastered. A wrong answer sends it back to box 0.
  Idempotent: a card remembers the last attempt it took in.
* ``review_items(user, exam_type, subject, count)`` builds the frozen items
  of a ``kind='review'`` practice sitting from the cards due now (oldest
  first), only questions the student can still see (published, in scope).
* Answer keys: the notebook shows a card's correct answer only once the
  student has been scored on it (times_missed + times_correct > 0), so a
  bookmark made inside a running timed exam never reveals that answer.
"""
from datetime import timedelta
from typing import Dict, List, Optional

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from ..models import ExamAttemptItem, ExamPracticeAttempt, ExamQuestion, ExamSession, ReviewCard
from .practice import student_scope_q

# Days until the next review after a right answer in box N (index = box after promotion - 1).
REVIEW_INTERVAL_DAYS = (1, 3, 7, 21)
MAX_REVIEW_COUNT = 50


def _visible_questions(user):
    return ExamQuestion.objects.filter(student_scope_q(user), status=ExamQuestion.STATUS_PUBLISHED)


def _promote(card: ReviewCard, now) -> None:
    card.box += 1
    if card.box > len(REVIEW_INTERVAL_DAYS):
        card.in_review = False
        card.due_at = None
        card.mastered_at = now
        card.box = len(REVIEW_INTERVAL_DAYS)
    else:
        card.due_at = now + timedelta(days=REVIEW_INTERVAL_DAYS[card.box - 1])


def _is_review_attempt(attempt: ExamPracticeAttempt) -> bool:
    return bool((attempt.filters or {}).get('review'))


def ingest_attempt(attempt_id) -> int:
    """Update the student's cards from one stored attempt. Returns cards touched."""
    attempt = ExamPracticeAttempt.objects.filter(pk=attempt_id).first()
    if attempt is None:
        return 0
    review_sitting = _is_review_attempt(attempt)
    timed = attempt.mode == ExamSession.MODE_EXAM
    items = list(ExamAttemptItem.objects.filter(attempt=attempt, question__isnull=False)
                 .select_related('question'))
    if not items:
        return 0
    now = timezone.now()
    touched = 0
    with transaction.atomic():
        cards = {c.question_id: c for c in ReviewCard.objects.select_for_update().filter(
            user_id=attempt.student_id, question_id__in=[i.question_id for i in items])}
        for it in items:
            missed = (it.answered and not it.is_correct) or (timed and not it.answered)
            right = it.answered and it.is_correct
            card = cards.get(it.question_id)
            if card is not None and card.last_attempt_id == attempt.pk:
                continue
            if missed:
                if card is None:
                    q = it.question
                    card = ReviewCard(user_id=attempt.student_id, question=q, exam_type=q.exam_type or attempt.exam_type,
                                      subject=(q.subject or attempt.subject)[:100], topic=(q.topic or it.topic)[:150])
                    cards[it.question_id] = card
                card.in_review = True
                card.box = 0
                card.due_at = now
                card.mastered_at = None
                card.times_missed += 1
                card.last_result = 'wrong'
                card.last_chosen_answer = it.chosen_answer[:2000]
            elif right and card is not None:
                card.times_correct += 1
                card.last_result = 'right'
                card.last_chosen_answer = it.chosen_answer[:2000]
                if card.in_review and (review_sitting or (card.due_at and card.due_at <= now)):
                    _promote(card, now)
            else:
                continue
            card.last_seen_at = now
            card.last_attempt_id = attempt.pk
            card.save()
            touched += 1
    return touched


def ingest_on_commit(attempt) -> None:
    """Schedule ingest after the surrounding transaction commits. Never raises:
    a review-list failure must not fail a submission."""
    aid = str(attempt.pk)

    def _run():
        try:
            ingest_attempt(aid)
        except Exception:  # pragma: no cover - logged, never blocks a result
            import logging
            logging.getLogger(__name__).exception('review ingest failed for attempt %s', aid)
    transaction.on_commit(_run)


# ── Review sittings ─────────────────────────────────────────────────────

def due_qs(user, now=None):
    now = now or timezone.now()
    return ReviewCard.objects.filter(user=user, in_review=True, due_at__lte=now,
                                     question_id__in=_visible_questions(user).values('id'))


def review_items(user, exam_type: str, subject: str, count: int) -> List[Dict]:
    """Frozen items (sessions._bank_item shape) for the cards due now."""
    from .sessions import _bank_item
    count = max(1, min(int(count or 20), MAX_REVIEW_COUNT))
    cards = (due_qs(user).filter(exam_type=exam_type, subject__iexact=subject)
             .select_related('question', 'question__diagram').order_by('due_at', 'box', 'id')[:count])
    items = []
    for c in cards:
        it = _bank_item(c.question)
        if it:
            items.append(it)
    return items


# ── Notebook ────────────────────────────────────────────────────────────

def summary(user) -> Dict:
    now = timezone.now()
    visible = _visible_questions(user).values('id')
    base = ReviewCard.objects.filter(user=user, question_id__in=visible)
    groups = (base.filter(in_review=True).values('exam_type', 'subject')
              .annotate(in_review=Count('id'), due=Count('id', filter=Q(due_at__lte=now)))
              .order_by('-due', 'exam_type', 'subject'))
    return {
        'due_total': base.filter(in_review=True, due_at__lte=now).count(),
        'in_review_total': base.filter(in_review=True).count(),
        'bookmarked_total': base.filter(is_bookmarked=True).count(),
        'mastered_total': base.filter(in_review=False, mastered_at__isnull=False).count(),
        'next_due_at': base.filter(in_review=True, due_at__gt=now).order_by('due_at')
                           .values_list('due_at', flat=True).first(),
        'groups': list(groups),
    }


def _correct_text(q: ExamQuestion) -> str:
    return next((str(o.get('text', '')) for o in (q.options or []) if o.get('is_correct')), '')


def card_rows(user, *, tab: str = 'due', exam_type: str = '', subject: str = '', limit: int = 200) -> List[Dict]:
    now = timezone.now()
    visible = _visible_questions(user).values('id')
    qs = ReviewCard.objects.filter(user=user, question_id__in=visible).select_related('question')
    if tab == 'bookmarked':
        qs = qs.filter(is_bookmarked=True).order_by('-bookmarked_at', 'id')
    elif tab == 'all':
        qs = qs.filter(in_review=True).order_by('due_at', 'id')
    elif tab == 'mastered':
        qs = qs.filter(in_review=False, mastered_at__isnull=False).order_by('-mastered_at', 'id')
    else:
        qs = qs.filter(in_review=True, due_at__lte=now).order_by('due_at', 'id')
    if exam_type:
        qs = qs.filter(exam_type=exam_type)
    if subject:
        qs = qs.filter(subject__iexact=subject)
    out = []
    for c in qs[:max(1, min(limit, 500))]:
        q = c.question
        scored = (c.times_missed + c.times_correct) > 0
        out.append({
            'question_id': str(q.id), 'key': f'xb-{q.id}', 'exam_type': c.exam_type, 'subject': c.subject,
            'topic': c.topic, 'stem': (q.stem or '')[:600], 'year': q.year,
            'in_review': c.in_review, 'box': c.box, 'boxes': len(REVIEW_INTERVAL_DAYS), 'due_at': c.due_at,
            'is_due': bool(c.in_review and c.due_at and c.due_at <= now),
            'is_bookmarked': c.is_bookmarked, 'times_missed': c.times_missed, 'times_correct': c.times_correct,
            'last_chosen_answer': c.last_chosen_answer if scored else '',
            'correct_answer': _correct_text(q) if scored else '',
            'explanation': (q.explanation or '')[:1500] if scored else '',
        })
    return out


class ReviewError(Exception):
    def __init__(self, code, http=400):
        super().__init__(code)
        self.code = code
        self.http = http


def _question_from(user, data) -> ExamQuestion:
    raw = str(data.get('question_id') or data.get('key') or '').strip()
    if raw.startswith('xb-'):
        raw = raw[3:]
    import uuid
    try:
        qid = uuid.UUID(raw)
    except (TypeError, ValueError):
        raise ReviewError('invalid_question')
    q = _visible_questions(user).filter(pk=qid).first()
    if q is None:
        raise ReviewError('not_found', 404)
    return q


def set_bookmark(user, data) -> ReviewCard:
    q = _question_from(user, data)
    on = data.get('bookmarked')
    on = True if on is None else (on in (True, 'true', '1', 1, 'on'))
    card, _created = ReviewCard.objects.get_or_create(
        user=user, question=q,
        defaults={'exam_type': q.exam_type, 'subject': (q.subject or '')[:100], 'topic': (q.topic or '')[:150]})
    card.is_bookmarked = on
    card.bookmarked_at = timezone.now() if on else None
    card.save(update_fields=['is_bookmarked', 'bookmarked_at', 'updated_at'])
    return card


def bookmarked_keys(user, keys) -> List[str]:
    ids = [k[3:] for k in keys if isinstance(k, str) and k.startswith('xb-')]
    import uuid
    clean = []
    for i in ids[:200]:
        try:
            clean.append(uuid.UUID(i))
        except ValueError:
            continue
    return [f'xb-{qid}' for qid in ReviewCard.objects.filter(user=user, is_bookmarked=True, question_id__in=clean)
            .values_list('question_id', flat=True)]


def dismiss(user, data) -> Optional[ReviewCard]:
    """'I know this now': take a card out of review (kept as mastered)."""
    q = _question_from(user, data)
    card = ReviewCard.objects.filter(user=user, question=q).first()
    if card is None:
        raise ReviewError('not_found', 404)
    card.in_review = False
    card.due_at = None
    card.mastered_at = timezone.now()
    card.save(update_fields=['in_review', 'due_at', 'mastered_at', 'updated_at'])
    return card
