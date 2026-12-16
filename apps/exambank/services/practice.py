"""Student-facing side of the exam bank.

* bank_items()     published, auto-markable questions shaped for the
                   /exams/practice/ paper builder (exam_simulator.py).
* record_attempt() grades a submitted paper on the server by rebuilding it
                   from the same seed and filters — a client-reported score
                   is never stored.
* progress()       per-subject trend, topic mastery, weak topics and
                   recommended practice for /exams/progress/.

Visibility: national rows (organization NULL) for everyone, plus the
viewer's own organisation's rows. Only status=published is ever served.
"""
import math
from decimal import Decimal
from typing import Dict, List, Optional
from urllib.parse import urlencode

from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Max, Q

from ..models import ExamAttemptItem, ExamPracticeAttempt, ExamQuestion

SOURCES = ('all', 'past', 'ai')
WEAK_MIN_ANSWERS = 3
WEAK_THRESHOLD = 60.0
BANK_SAMPLE_CAP = 600
# A paper can only be finished by hand once this share of it is answered.
# A timed paper that runs out is still accepted (the clock submits it).
MIN_ANSWERED_FRACTION = 0.2


def answer_basis(q) -> str:
    """One line telling the student where the answer key comes from.

    Only `answer_status='verified'` keys are described as verified/checked.
    Any other published key says plainly that it is not yet verified by a
    subject specialist. Keys are never presented as an official WAEC answer,
    and AI-generated questions always say so."""
    from django.utils.translation import gettext as _
    verified = q.answer_status == ExamQuestion.ANSWER_VERIFIED
    if q.origin == ExamQuestion.ORIGIN_AI:
        if verified:
            return _('AI-generated practice question. Verified answer: checked by a reviewer.')
        return _('AI-generated practice question. Answer key not yet verified by a subject specialist.')
    if q.answer_source == ExamQuestion.SOURCE_PAPER_KEY:
        if verified:
            return _('Verified answer: from the key printed in the source document, checked by a reviewer. '
                     'Not an official WAEC answer.')
        return _('Answer from the key printed in the source document, not yet verified by a subject specialist. '
                 'Not an official WAEC answer.')
    if q.is_authentic:
        if verified:
            return _('Verified answer: checked by a reviewer. Not an official WAEC answer.')
        return _('Answer key not yet verified by a subject specialist. Not an official WAEC answer.')
    if verified:
        return _('Verified answer: checked by a reviewer.')
    return _('Answer key not yet verified by a subject specialist.')


def min_answers(total: int) -> int:
    return max(1, math.ceil(total * MIN_ANSWERED_FRACTION)) if total else 0


def student_scope_q(user) -> Q:
    q = Q(organization__isnull=True)
    org_id = getattr(user, 'organization_id', None) if getattr(user, 'is_authenticated', False) else None
    if org_id:
        q |= Q(organization_id=org_id)
    return q


def published_qs(user, exam_type: str, subject: Optional[str] = None, country: str = ''):
    qs = ExamQuestion.objects.filter(student_scope_q(user), status=ExamQuestion.STATUS_PUBLISHED,
                                     exam_type=exam_type, question_type__in=ExamQuestion.AUTO_MARKED)
    if country:
        qs = qs.filter(country__in=[country.upper(), 'WA'])
    if subject:
        qs = qs.filter(subject__iexact=subject)
    return qs


def bank_subjects(user, exam_type: str, country: str = '') -> List[str]:
    return list(published_qs(user, exam_type, country=country).order_by('subject')
                .values_list('subject', flat=True).distinct()[:50])


def filter_choices(user, exam_type: str, subject: str, national_strands=()) -> Dict:
    qs = published_qs(user, exam_type, subject)
    topics = set(t for t in qs.exclude(topic='').values_list('topic', flat=True).distinct()[:100])
    topics.update(s for s in national_strands if s)
    years = sorted({y for y in qs.exclude(year__isnull=True).values_list('year', flat=True).distinct()},
                   reverse=True)
    return {'topics': sorted(topics), 'years': years}


def _origin_tag(q: ExamQuestion) -> str:
    return 'ai' if q.origin == ExamQuestion.ORIGIN_AI else ('past' if q.is_authentic else 'teacher')


def bank_items(user, exam_type: str, subject: str, *, topic: str = '', year=None,
               difficulty: str = '', source: str = 'all', rng=None, exclude_authentic=False,
               country: str = '') -> List[Dict]:
    """`exclude_authentic`: leave out real past-paper / imported questions
    (the signed-out study page embeds its keys; the free exam uses them)."""
    qs = published_qs(user, exam_type, subject, country=country)
    if exclude_authentic:
        qs = qs.exclude(origin__in=ExamQuestion.AUTHENTIC_ORIGINS)
    if topic:
        qs = qs.filter(topic__iexact=topic)
    if year:
        qs = qs.filter(year=year)
    if difficulty:
        qs = qs.filter(difficulty=difficulty)
    if source == 'past':
        qs = qs.filter(origin__in=ExamQuestion.AUTHENTIC_ORIGINS)
    elif source == 'ai':
        qs = qs.filter(origin=ExamQuestion.ORIGIN_AI)
    ids = list(qs.order_by('id').values_list('id', flat=True)[:5000])
    if rng is not None:
        rng.shuffle(ids)
    ids = ids[:BANK_SAMPLE_CAP]
    rows = {q.id: q for q in ExamQuestion.objects.filter(id__in=ids).select_related('diagram')}
    items = []
    for qid in ids:
        q = rows.get(qid)
        if q is None:
            continue
        opts = [{'text': str(o.get('text', '')), 'is_correct': bool(o.get('is_correct'))}
                for o in (q.options or []) if str(o.get('text', '')).strip()]
        if len(opts) < 2 or sum(o['is_correct'] for o in opts) != 1:
            continue
        items.append({
            'id': f'xb-{q.id}',
            'question': q.stem,
            'options': opts,
            'explanation': q.explanation,
            'strand': q.topic or 'General',
            'points': 1.0,
            'source': _origin_tag(q),
            'year': q.year,
            'source_label': q.source_label,
            'instructions': q.instructions[:400],
            'diagram': q.student_diagram_url,
            'answer_basis': answer_basis(q),
            'answer_status': q.answer_status,
            'shuffle': q.question_type != ExamQuestion.TYPE_TRUE_FALSE,
        })
    return items


# ── Grading ────────────────────────────────────────────────────────────

def _grade_letter(pct: float) -> str:
    from .simulator import calculate_waec_grade
    return calculate_waec_grade(pct)['grade']


class AttemptRejected(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def record_attempt(user, payload: Dict) -> Dict:
    """Grade and store one submitted paper. Idempotent on client_id.

    Kept for back-compat (offline outbox replays of the old anonymous/study
    page). Every row it writes is mode='practice', whatever the payload says:
    this endpoint has no entitlement check, no server clock and a client
    seed, so it must never produce a standard-exam ('exam') result -- those
    come only from services/sessions.py. The client's `elapsed` is stored as
    reported; `timed_out` is never trusted."""
    from .simulator import TIERS, get_simulator_questions

    client_id = str(payload.get('client_id') or '').strip()[:64]
    if not client_id:
        raise AttemptRejected('client_id_required')
    existing = ExamPracticeAttempt.objects.filter(student=user, client_id=client_id).first()
    if existing:
        return {'attempt': existing, 'created': False}

    tier = str(payload.get('tier') or '').upper()
    if tier not in TIERS:
        raise AttemptRejected('invalid_tier')
    from apps.accounts.levels import allowed_exam_types
    if tier not in allowed_exam_types(user):
        raise AttemptRejected('tier_not_for_level')
    subject = str(payload.get('subject') or '')[:100]
    try:
        seed = int(str(payload.get('paper') or ''), 16) & 0xFFFFFFFF
        count = int(payload.get('count') or 0)
    except (TypeError, ValueError):
        raise AttemptRejected('invalid_paper')
    filters = {k: payload.get(k) or '' for k in ('topic', 'year', 'difficulty', 'source')}
    try:
        year = int(filters['year']) if filters['year'] else None
    except (TypeError, ValueError):
        year = None

    paper = get_simulator_questions(exam_tier=tier, subject=subject, count=count, seed=seed, user=user,
                                    topic=filters['topic'], year=year, difficulty=filters['difficulty'],
                                    source=filters['source'] or 'all')
    if not paper:
        raise AttemptRejected('empty_paper')
    by_id = {q['id']: q for q in paper}

    answers = {}
    for a in payload.get('answers') or []:
        if isinstance(a, dict) and a.get('id') in by_id and a.get('choice') is not None:
            answers[a['id']] = str(a['choice'])

    # A choice must be one of the question's own options to count as answered.
    answers = {k: v for k, v in answers.items() if any(o['text'] == v for o in by_id[k]['options'])}
    # A client-reported `timed_out` is ignored: this endpoint has no server
    # clock, so it can no longer skip the 20% minimum. Timed sittings that run
    # out are submitted by the server through services/sessions.py instead.
    if len(answers) < min_answers(len(paper)):
        raise AttemptRejected('too_few_answers')

    items, correct = [], 0
    for pos, q in enumerate(paper):
        choice = answers.get(q['id'])
        right = choice is not None and any(o['is_correct'] and o['text'] == choice for o in q['options'])
        correct += right
        bank_id = q['id'][3:] if q['id'].startswith('xb-') else None
        items.append(ExamAttemptItem(question_id=bank_id, question_key=q['id'][:100],
                                     topic=(q.get('strand') or '')[:150], origin=q.get('source', '')[:16],
                                     answered=choice is not None, is_correct=right, position=pos,
                                     question_text=str(q.get('question') or '')[:4000],
                                     chosen_answer=(choice or '')[:2000],
                                     correct_answer=next((o['text'] for o in q['options'] if o['is_correct']),
                                                         '')[:2000]))
    total = len(paper)
    pct = round(correct * 100.0 / total, 1)
    try:
        elapsed = max(0, min(int(payload.get('elapsed') or 0), 6 * 3600))
    except (TypeError, ValueError):
        elapsed = 0
    try:
        with transaction.atomic():
            attempt = ExamPracticeAttempt.objects.create(
                student=user, client_id=client_id, exam_type=tier, subject=subject,
                filters={k: v for k, v in filters.items() if v}, mode='practice',
                paper_seed=f'{seed:08x}', total=total, answered=len(answers), correct=correct,
                percentage=Decimal(str(pct)), grade=_grade_letter(pct), time_used_seconds=elapsed,
                timed_out=False,
            )
            for it in items:
                it.attempt = attempt
            # Bank rows deleted since the paper was built: keep the key, drop the FK.
            live = set(str(i) for i in ExamQuestion.objects.filter(
                id__in=[it.question_id for it in items if it.question_id]).values_list('id', flat=True))
            for it in items:
                if it.question_id and it.question_id not in live:
                    it.question_id = None
            ExamAttemptItem.objects.bulk_create(items)
            from .review import ingest_on_commit
            ingest_on_commit(attempt)
    except IntegrityError:  # concurrent replay of the same client_id
        return {'attempt': ExamPracticeAttempt.objects.get(student=user, client_id=client_id), 'created': False}
    try:
        from apps.notifications.services import notify_practice_attempt_recorded
        aid = str(attempt.pk)
        transaction.on_commit(lambda: notify_practice_attempt_recorded(aid))
    except Exception:
        pass
    return {'attempt': attempt, 'created': True}


# ── Progress analytics ─────────────────────────────────────────────────

def practice_url(exam_type, subject, topic='', count=10, mode='practice'):
    params = {'tier': exam_type, 'subject': subject, 'count': count, 'mode': mode}
    if topic:
        params['topic'] = topic
    return '/exams/practice/?' + urlencode(params)


def progress(user, recent=10) -> Dict:
    attempts = ExamPracticeAttempt.objects.filter(student=user)
    subjects = []
    for row in (attempts.values('exam_type', 'subject')
                .annotate(n=Count('id'), avg=Avg('percentage'), best=Max('percentage'), last=Max('submitted_at'))
                .order_by('-last')[:20]):
        trend = list(attempts.filter(exam_type=row['exam_type'], subject=row['subject'])
                     .order_by('-submitted_at').values_list('percentage', flat=True)[:recent])[::-1]
        trend = [float(p) for p in trend]
        subjects.append({
            'exam_type': row['exam_type'], 'subject': row['subject'], 'attempts': row['n'],
            'average': round(float(row['avg'] or 0), 1), 'best': float(row['best'] or 0),
            'trend': trend,
            'change': round(trend[-1] - trend[0], 1) if len(trend) >= 2 else None,
            'last': row['last'],
        })

    topics = []
    for row in (ExamAttemptItem.objects.filter(attempt__student=user, answered=True).exclude(topic='')
                .values('attempt__exam_type', 'attempt__subject', 'topic')
                .annotate(n=Count('id'), right=Count('id', filter=Q(is_correct=True)))):
        acc = round(row['right'] * 100.0 / row['n'], 1)
        topics.append({'exam_type': row['attempt__exam_type'], 'subject': row['attempt__subject'],
                       'topic': row['topic'], 'answered': row['n'], 'correct': row['right'], 'accuracy': acc})
    topics.sort(key=lambda t: (t['accuracy'], -t['answered']))
    weak = [t for t in topics if t['answered'] >= WEAK_MIN_ANSWERS and t['accuracy'] < WEAK_THRESHOLD]

    recommendations = []
    for t in weak[:5]:
        recommendations.append(dict(t, kind='weak', url=practice_url(t['exam_type'], t['subject'], t['topic'])))
    if len(recommendations) < 5:
        practised = {(t['exam_type'], t['subject'], t['topic']) for t in topics}
        for s in subjects[:3]:
            for topic in _untried_topics(user, s['exam_type'], s['subject'], practised)[:2]:
                recommendations.append({'kind': 'new', 'exam_type': s['exam_type'], 'subject': s['subject'],
                                        'topic': topic,
                                        'url': practice_url(s['exam_type'], s['subject'], topic)})
                if len(recommendations) >= 5:
                    break
            if len(recommendations) >= 5:
                break

    total = attempts.count()
    return {
        'total_attempts': total,
        'overall_average': round(float(attempts.aggregate(a=Avg('percentage'))['a'] or 0), 1) if total else None,
        'subjects': subjects,
        'topics': topics,
        'weak_topics': weak,
        'recommendations': recommendations,
        'recent': list(attempts.values('id', 'answered', 'exam_type', 'subject', 'percentage', 'grade', 'total', 'correct',
                                       'mode', 'submitted_at')[:recent]),
    }


def _untried_topics(user, exam_type, subject, practised):
    from .simulator import BUILTIN_NATIONAL_QUESTIONS
    names = {it['strand'] for it in BUILTIN_NATIONAL_QUESTIONS.get(exam_type, {}).get(subject, [])}
    names.update(t for t in published_qs(user, exam_type, subject).exclude(topic='')
                 .values_list('topic', flat=True).distinct()[:50])
    return sorted(n for n in names if (exam_type, subject, n) not in practised)
