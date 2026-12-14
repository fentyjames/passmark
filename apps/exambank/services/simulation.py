"""Reviewer's simulation test: sit one uploaded paper as a mock exam before
its questions are published.

* build()  the paper's auto-markable questions in paper order, without
           answers or explanations (the reviewer sits it like a student),
           plus the questions a student could not practise and why.
* grade()  rebuilds the same paper and marks the submitted option indexes on
           the server, returning the key and explanations for review.

Nothing is stored: a dry run must not appear in any student's progress or the
bank's analytics. Drafts are included by default (that's the point of testing
before publishing); rejected questions never are.
"""
import math
from typing import Dict, List

from ..models import ExamQuestion
from ..serializers import publish_problems
from .practice import _grade_letter

SECONDS_PER_QUESTION = 72  # WASSCE objective papers: ~50 questions in an hour


def _questions(paper, published_only: bool):
    qs = paper.questions.exclude(status=ExamQuestion.STATUS_REJECTED).select_related('diagram')
    if published_only:
        qs = qs.filter(status=ExamQuestion.STATUS_PUBLISHED)
    return qs.order_by('question_number', 'created_at')


def _split(paper, published_only: bool):
    usable, excluded = [], []
    for q in _questions(paper, published_only):
        if q.question_type not in ExamQuestion.AUTO_MARKED:
            excluded.append({'id': str(q.id), 'number': q.question_number, 'reason': 'not_auto_marked'})
            continue
        problems = publish_problems(q)
        if problems:
            excluded.append({'id': str(q.id), 'number': q.question_number, 'reason': problems[0]})
            continue
        usable.append(q)
    return usable, excluded


def _diagram_url(q):
    return q.student_diagram_url  # the reviewer sits it like a student


def build(paper, *, published_only: bool = False) -> Dict:
    usable, excluded = _split(paper, published_only)
    items = [{
        'id': str(q.id),
        'number': q.question_number,
        'question_type': q.question_type,
        'stem': q.stem,
        'instructions': q.instructions,
        'options': [str(o.get('text', '')) for o in q.options],
        'diagram_url': _diagram_url(q),
        'topic': q.topic,
        'status': q.status,
    } for q in usable]
    minutes = max(1, math.ceil(len(items) * SECONDS_PER_QUESTION / 60))
    return {'items': items, 'excluded': excluded, 'minutes': minutes}


def grade(paper, answers: List, *, published_only: bool = False) -> Dict:
    usable, _excluded = _split(paper, published_only)
    chosen = {}
    for a in answers or []:
        if not isinstance(a, dict):
            continue
        try:
            chosen[str(a.get('id'))] = int(a.get('choice'))
        except (TypeError, ValueError):
            continue

    results, correct, answered = [], 0, 0
    topics: Dict[str, Dict] = {}
    for q in usable:
        key = next(i for i, o in enumerate(q.options) if o.get('is_correct'))
        pick = chosen.get(str(q.id))
        if pick is not None and not 0 <= pick < len(q.options):
            pick = None
        right = pick == key
        answered += pick is not None
        correct += right
        t = topics.setdefault(q.topic or '', {'topic': q.topic or '', 'total': 0, 'correct': 0})
        t['total'] += 1
        t['correct'] += right
        results.append({'id': str(q.id), 'number': q.question_number, 'chosen': pick, 'correct': key,
                        'is_correct': right, 'explanation': q.explanation, 'topic': q.topic})
    total = len(usable)
    pct = round(correct * 100.0 / total, 1) if total else 0.0
    return {'total': total, 'answered': answered, 'correct': correct, 'percentage': pct,
            'grade': _grade_letter(pct) if total else '', 'results': results,
            'topics': sorted(topics.values(), key=lambda t: (t['correct'] / t['total'], t['topic']))}
