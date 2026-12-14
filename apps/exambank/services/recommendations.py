"""Deterministic syllabus & performance recommendation engine for PassMark Online.

Evaluates completed CBT exams, practice papers, standalone quizzes, and
cumulative candidate history to pinpoint weak topics (< 60% accuracy),
surface exact syllabus subtopics/concepts to read from exam_taxonomy.json,
and generate 1-click targeted practice drill and published quiz links.
"""
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from django.db.models import Count, Q
from django.utils.translation import gettext as _

from ..models import ExamAttemptItem, ExamPracticeAttempt
from . import categorize as cat
from .practice import WEAK_MIN_ANSWERS, WEAK_THRESHOLD, _untried_topics, practice_url

HIGH_SCORE_THRESHOLD = 85.0


def _extract_subtopics(subject: str, topic: str, texts: List[str], max_items: int = 3) -> List[str]:
    """Return concrete syllabus subtopics (or core concept terms) to read for missed questions."""
    canon = cat.canonical_subject(subject)
    spec = cat.taxonomy().get(canon) or {}
    topics_map = spec.get('topics') or {}
    tspec = topics_map.get(topic)
    if tspec is None:
        for tname, ts in topics_map.items():
            if tname.lower() == (topic or '').lower():
                tspec = ts
                break
    found: List[str] = []
    if tspec:
        subs = tspec.get('sub') or {}
        scored_subs = []
        combined = ' \n '.join(t for t in texts if t)
        for sub_name, words in subs.items():
            hits = cat._hits(combined, words)
            if hits > 0:
                scored_subs.append((hits, sub_name))
        scored_subs.sort(key=lambda x: (-x[0], x[1]))
        found = [name for _h, name in scored_subs[:max_items]]
        if not found and subs:
            found = list(subs.keys())[:max_items]
        if not found:
            kws = [w for w in (tspec.get('kw') or []) if len(str(w)) >= 3 and str(w).isascii()]
            found = [w.title() for w in kws[:max_items]]
    return found


def _matching_quiz(student, exam_type: str, subject: str, topic: str) -> Tuple[str, str]:
    """Find an active, published standalone Quiz in the student's scope matching subject/topic."""
    if not (student and getattr(student, 'is_authenticated', False)):
        return '', ''
    try:
        from apps.quizzes.views import scoped_quizzes_for

        qs = scoped_quizzes_for(student).filter(is_published=True, is_active=True)
        if subject:
            qs = qs.filter(subject__iexact=subject)
        if topic and topic.lower() != 'general':
            qs = qs.filter(Q(topic__iexact=topic) | Q(title__icontains=topic))
        elif exam_type and exam_type != 'CUSTOM':
            qs = qs.filter(exam_type=exam_type)
        match = qs.order_by('-created_at').first()
        if match is not None:
            return f'/quizzes/{match.pk}/', match.title
    except Exception:
        return '', ''
    return '', ''


def _build_rec_item(
    student,
    *,
    kind: str,
    exam_type: str,
    subject: str,
    topic: str,
    correct: int = 0,
    total: int = 0,
    accuracy_pct: Optional[float] = None,
    missed_texts: Optional[List[str]] = None,
) -> Dict:
    eff_tier = exam_type if exam_type and exam_type != 'CUSTOM' else 'WASSCE'
    eff_subj = subject or 'General'
    subtopics = _extract_subtopics(eff_subj, topic, missed_texts or [])
    quiz_url, quiz_title = _matching_quiz(student, exam_type, eff_subj, topic)
    drill_url = practice_url(eff_tier, eff_subj, topic if topic != 'General' else '')
    return {
        'kind': kind,
        'exam_type': exam_type or eff_tier,
        'subject': eff_subj,
        'topic': topic or 'General',
        'accuracy_pct': round(accuracy_pct, 1) if accuracy_pct is not None else None,
        'correct': int(correct),
        'total': int(total),
        'subtopics_to_read': subtopics,
        'practice_url': drill_url,
        'quiz_url': quiz_url,
        'quiz_title': quiz_title,
    }


def _format_summary_line(recs: List[Dict], needs_improvement: bool) -> str:
    if not recs:
        return ''
    if needs_improvement:
        weak_parts = [
            f"{r['topic']} ({int(round(r['accuracy_pct']))}%)" if r.get('accuracy_pct') is not None else r['topic']
            for r in recs[:2]
        ]
        read_subs = []
        for r in recs[:2]:
            for s in r.get('subtopics_to_read') or []:
                if s not in read_subs:
                    read_subs.append(s)
        base = _('Focus on %(topics)s.') % {'topics': _(' and ').join(weak_parts)}
        if read_subs:
            base += ' ' + _('Topics to read: %(subs)s.') % {'subs': ', '.join(read_subs[:4])}
        return base
    next_topics = ', '.join(r['topic'] for r in recs[:2])
    return _('Strong performance! Next topics to explore: %(topics)s.') % {'topics': next_topics}


def _untried_for_subject(student, exam_type: str, subject: str, practised_topics: set, limit: int = 3) -> List[str]:
    canon = cat.canonical_subject(subject)
    spec = cat.taxonomy().get(canon) or {}
    candidates = [t for t in (spec.get('topics') or {}).keys() if t not in practised_topics]
    if len(candidates) < limit and exam_type and subject:
        try:
            extra = _untried_topics(student, exam_type, subject, {(exam_type, subject, t) for t in practised_topics})
            for t in extra:
                if t not in candidates:
                    candidates.append(t)
        except Exception:
            pass
    return candidates[:limit]


def _historical_weak_exam_topics(student, exclude_topics: set, exam_type: str = '', subject: str = '') -> List[Dict]:
    if not (student and getattr(student, 'is_authenticated', False)):
        return []
    qs = ExamAttemptItem.objects.filter(attempt__student=student, answered=True).exclude(topic='')
    if exam_type:
        qs = qs.filter(attempt__exam_type=exam_type)
    if subject:
        qs = qs.filter(attempt__subject__iexact=subject)
    out = []
    for row in qs.values('attempt__exam_type', 'attempt__subject', 'topic').annotate(
        n=Count('id'),
        right=Count('id', filter=Q(is_correct=True)),
    ):
        tname = row['topic']
        if tname in exclude_topics or row['n'] < WEAK_MIN_ANSWERS:
            continue
        acc = round(row['right'] * 100.0 / row['n'], 1)
        if acc < WEAK_THRESHOLD:
            out.append({
                'exam_type': row['attempt__exam_type'],
                'subject': row['attempt__subject'],
                'topic': tname,
                'total': row['n'],
                'correct': row['right'],
                'accuracy_pct': acc,
            })
    out.sort(key=lambda r: (r['accuracy_pct'], -r['total']))
    return out


def analyze_exam_attempt(attempt: ExamPracticeAttempt, limit: int = 3) -> Dict:
    """Analyze a single CBT Exam or Study Practice attempt and return reading/practice recommendations."""
    student = getattr(attempt, 'student', None)
    exam_type = attempt.exam_type or 'WASSCE'
    subject = attempt.subject or 'General'
    pct = float(attempt.percentage or 0.0)

    buckets: Dict[str, Dict] = defaultdict(lambda: {'total': 0, 'correct': 0, 'missed_texts': []})
    practised_topics = set()

    for item in attempt.items.all():
        tname = (item.topic or '').strip()
        qtext = item.question_text or ''
        if (not tname or tname.lower() == 'general') and qtext and subject:
            guessed = cat.categorize(qtext, [], subject)
            if guessed.get('topic'):
                tname = guessed['topic']
        tname = tname or 'General'
        practised_topics.add(tname)
        b = buckets[tname]
        b['total'] += 1
        if item.is_correct:
            b['correct'] += 1
        else:
            if qtext:
                b['missed_texts'].append(qtext)

    weak_rows = []
    for tname, b in buckets.items():
        acc = round(b['correct'] * 100.0 / b['total'], 1) if b['total'] else 0.0
        if acc < WEAK_THRESHOLD:
            weak_rows.append((acc, -b['total'], tname, b))
    weak_rows.sort(key=lambda x: (x[0], x[1], x[2]))

    recs: List[Dict] = []
    seen_topics = set()
    for acc, _neg_total, tname, b in weak_rows[:limit]:
        seen_topics.add(tname)
        recs.append(_build_rec_item(
            student,
            kind='weak_topic',
            exam_type=exam_type,
            subject=subject,
            topic=tname,
            correct=b['correct'],
            total=b['total'],
            accuracy_pct=acc,
            missed_texts=b['missed_texts'],
        ))

    if len(recs) < limit and pct < HIGH_SCORE_THRESHOLD:
        for h in _historical_weak_exam_topics(student, seen_topics, exam_type=exam_type, subject=subject):
            seen_topics.add(h['topic'])
            recs.append(_build_rec_item(
                student,
                kind='weak_topic',
                exam_type=h['exam_type'],
                subject=h['subject'],
                topic=h['topic'],
                correct=h['correct'],
                total=h['total'],
                accuracy_pct=h['accuracy_pct'],
            ))
            if len(recs) >= limit:
                break

    needs_improvement = any(r['kind'] == 'weak_topic' for r in recs) or pct < WEAK_THRESHOLD

    if not recs and needs_improvement and buckets:
        imperfect = sorted(
            (
                (round(b['correct'] * 100.0 / b['total'], 1), -b['total'], tname, b)
                for tname, b in buckets.items()
                if b['total'] > 0 and b['correct'] < b['total']
            ),
            key=lambda x: (x[0], x[1], x[2]),
        )
        for acc, _nt, tname, b in imperfect[:limit]:
            recs.append(_build_rec_item(
                student,
                kind='weak_topic',
                exam_type=exam_type,
                subject=subject,
                topic=tname,
                correct=b['correct'],
                total=b['total'],
                accuracy_pct=acc,
                missed_texts=b['missed_texts'],
            ))

    if not recs and not needs_improvement and pct >= HIGH_SCORE_THRESHOLD:
        for next_t in _untried_for_subject(student, exam_type, subject, practised_topics, limit=limit):
            recs.append(_build_rec_item(
                student,
                kind='next_topic',
                exam_type=exam_type,
                subject=subject,
                topic=next_t,
            ))

    return {
        'exam_type': exam_type,
        'subject': subject,
        'percentage': round(pct, 1),
        'grade': attempt.grade or '',
        'needs_improvement': needs_improvement,
        'summary_line': _format_summary_line(recs, needs_improvement),
        'recommendations': recs[:limit],
    }


def _score_quiz_question(question, answer_data) -> Tuple[bool, Optional[bool]]:
    """Return (is_graded, is_correct) for a Question given student answer_data."""
    from apps.quizzes.models import Question

    qtype = question.question_type
    pts = float(question.points or 1.0)

    if qtype in (Question.TYPE_ESSAY, Question.TYPE_CODE):
        if isinstance(answer_data, dict) and 'score' in answer_data and answer_data['score'] is not None:
            earned = float(answer_data['score'])
            return True, (earned >= pts * 0.6 if pts > 0 else True)
        return False, None

    student_answer = str(answer_data.get('answer', '') if isinstance(answer_data, dict) else (answer_data or ''))
    if qtype in (Question.TYPE_MULTIPLE_CHOICE, Question.TYPE_TRUE_FALSE):
        ok = any(
            opt.get('text') == student_answer and opt.get('is_correct')
            for opt in (question.options or [])
            if isinstance(opt, dict)
        )
        return True, ok
    if qtype in (Question.TYPE_SHORT_ANSWER, Question.TYPE_FILL_BLANK):
        ok = student_answer.strip().lower() == (question.correct_answer or '').strip().lower()
        return True, ok
    if qtype == Question.TYPE_MATCHING:
        expected_pairs = (question.rubric or {}).get('pairs') if isinstance(question.rubric, dict) else None
        given_pairs = answer_data.get('pairs') if isinstance(answer_data, dict) else None
        if isinstance(expected_pairs, dict) and expected_pairs and isinstance(given_pairs, dict):
            norm_exp = {str(k).strip().lower(): str(v).strip().lower() for k, v in expected_pairs.items()}
            norm_giv = {str(k).strip().lower(): str(v).strip().lower() for k, v in given_pairs.items()}
            return True, norm_exp == norm_giv
        return True, False
    return True, False


def _resolve_quiz_question_topic(question, quiz) -> str:
    tags = list(question.tags.all())
    if tags:
        return tags[0].name
    subj = quiz.subject or ''
    if subj and question.question_text:
        guessed = cat.categorize(question.question_text, question.options, subj)
        if guessed.get('topic'):
            return guessed['topic']
    if quiz.topic:
        return quiz.topic
    return 'General'


def analyze_quiz_attempt(quiz_attempt, limit: int = 3) -> Dict:
    """Analyze a standalone QuizAttempt and return syllabus reading/practice recommendations."""
    quiz = quiz_attempt.quiz
    student = quiz_attempt.student
    exam_type = quiz.exam_type or 'CUSTOM'
    subject = quiz.subject or cat.detect_subject(quiz.title)[0] or 'General'
    pct = float(quiz_attempt.percentage or 0.0)
    answers = quiz_attempt.answers or {}

    buckets: Dict[str, Dict] = defaultdict(lambda: {'total': 0, 'correct': 0, 'missed_texts': []})
    practised_topics = set()
    ungraded_manual_count = 0

    questions = quiz.questions.filter(is_active=True).prefetch_related('tags').order_by('order')
    for q in questions:
        ans = answers.get(str(q.id), {})
        is_graded, is_correct = _score_quiz_question(q, ans)
        if not is_graded:
            ungraded_manual_count += 1
            continue
        tname = _resolve_quiz_question_topic(q, quiz)
        practised_topics.add(tname)
        b = buckets[tname]
        b['total'] += 1
        if is_correct:
            b['correct'] += 1
        else:
            b['missed_texts'].append(q.question_text)

    weak_rows = []
    for tname, b in buckets.items():
        acc = round(b['correct'] * 100.0 / b['total'], 1) if b['total'] else 0.0
        if acc < WEAK_THRESHOLD:
            weak_rows.append((acc, -b['total'], tname, b))
    weak_rows.sort(key=lambda x: (x[0], x[1], x[2]))

    recs: List[Dict] = []
    for acc, _neg_total, tname, b in weak_rows[:limit]:
        recs.append(_build_rec_item(
            student,
            kind='weak_topic',
            exam_type=exam_type,
            subject=subject,
            topic=tname,
            correct=b['correct'],
            total=b['total'],
            accuracy_pct=acc,
            missed_texts=b['missed_texts'],
        ))

    needs_improvement = bool(recs) or (pct < float(quiz.passing_score or WEAK_THRESHOLD) and ungraded_manual_count == 0)

    if not recs and needs_improvement and buckets:
        imperfect = sorted(
            (
                (round(b['correct'] * 100.0 / b['total'], 1), -b['total'], tname, b)
                for tname, b in buckets.items()
                if b['total'] > 0 and b['correct'] < b['total']
            ),
            key=lambda x: (x[0], x[1], x[2]),
        )
        for acc, _nt, tname, b in imperfect[:limit]:
            recs.append(_build_rec_item(
                student,
                kind='weak_topic',
                exam_type=exam_type,
                subject=subject,
                topic=tname,
                correct=b['correct'],
                total=b['total'],
                accuracy_pct=acc,
                missed_texts=b['missed_texts'],
            ))

    if not recs and not needs_improvement and ungraded_manual_count == 0 and pct >= HIGH_SCORE_THRESHOLD:
        for next_t in _untried_for_subject(student, exam_type, subject, practised_topics, limit=limit):
            recs.append(_build_rec_item(
                student,
                kind='next_topic',
                exam_type=exam_type,
                subject=subject,
                topic=next_t,
            ))

    return {
        'exam_type': exam_type,
        'subject': subject,
        'percentage': round(pct, 1),
        'is_passed': bool(quiz_attempt.is_passed),
        'ungraded_manual_count': ungraded_manual_count,
        'needs_improvement': needs_improvement,
        'summary_line': _format_summary_line(recs, needs_improvement),
        'recommendations': recs[:limit],
    }


def student_study_plan(student, limit: int = 3) -> Dict:
    """Aggregate weak topics across all historical CBT exams, practice papers, and quizzes for study nudges."""
    from apps.quizzes.models import QuizAttempt

    agg: Dict[Tuple[str, str, str], Dict] = defaultdict(
        lambda: {'total': 0, 'correct': 0, 'missed_texts': []}
    )

    for it in (
        ExamAttemptItem.objects.filter(attempt__student=student)
        .select_related('attempt')
        .order_by('-attempt__submitted_at')[:400]
    ):
        exam_type = it.attempt.exam_type or 'WASSCE'
        subject = it.attempt.subject or 'General'
        tname = (it.topic or '').strip()
        if (not tname or tname.lower() == 'general') and it.question_text and subject:
            tname = cat.categorize(it.question_text, [], subject).get('topic') or 'General'
        tname = tname or 'General'
        entry = agg[(exam_type, subject, tname)]
        entry['total'] += 1
        if it.is_correct:
            entry['correct'] += 1
        elif it.question_text and len(entry['missed_texts']) < 10:
            entry['missed_texts'].append(it.question_text)

    quiz_attempts = (
        QuizAttempt.objects.filter(
            student=student,
            status__in=[QuizAttempt.STATUS_COMPLETED, QuizAttempt.STATUS_GRADED],
        )
        .select_related('quiz')
        .order_by('-submitted_at', '-started_at')[:40]
    )
    for qa in quiz_attempts:
        quiz = qa.quiz
        exam_type = quiz.exam_type or 'CUSTOM'
        subject = quiz.subject or cat.detect_subject(quiz.title)[0] or 'General'
        answers = qa.answers or {}
        for q in quiz.questions.filter(is_active=True).prefetch_related('tags'):
            is_graded, is_correct = _score_quiz_question(q, answers.get(str(q.id), {}))
            if not is_graded:
                continue
            tname = _resolve_quiz_question_topic(q, quiz)
            entry = agg[(exam_type, subject, tname)]
            entry['total'] += 1
            if is_correct:
                entry['correct'] += 1
            elif q.question_text and len(entry['missed_texts']) < 10:
                entry['missed_texts'].append(q.question_text)

    weak_candidates = []
    for (exam_type, subject, topic), b in agg.items():
        if b['total'] == 0:
            continue
        acc = round(b['correct'] * 100.0 / b['total'], 1)
        if acc < WEAK_THRESHOLD:
            weak_candidates.append((acc, -b['total'], exam_type, subject, topic, b))
    weak_candidates.sort(key=lambda x: (x[0], x[1], x[4]))

    recs = [
        _build_rec_item(
            student,
            kind='weak_topic',
            exam_type=exam_type,
            subject=subject,
            topic=topic,
            correct=b['correct'],
            total=b['total'],
            accuracy_pct=acc,
            missed_texts=b['missed_texts'],
        )
        for acc, _nt, exam_type, subject, topic, b in weak_candidates[:limit]
    ]
    needs_improvement = bool(recs)
    return {
        'needs_improvement': needs_improvement,
        'summary_line': _format_summary_line(recs, needs_improvement),
        'recommendations': recs,
    }
