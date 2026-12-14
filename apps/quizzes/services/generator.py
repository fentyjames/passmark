"""Dynamic Quiz Generator & ExamQuestion Importer for PassMark Online."""
from decimal import Decimal

from django.db import transaction

from apps.quizzes.models import Question


def generate_quiz_from_bank(
    target_quiz,
    bank=None,
    tags=None,
    difficulty=None,
    count=10,
    randomize=True,
):
    if bank:
        qs = bank.questions.filter(is_active=True)
    else:
        qs = Question.objects.filter(is_active=True, bank__isnull=False)
    if tags:
        qs = qs.filter(tags__in=tags).distinct()
    if difficulty:
        qs = qs.filter(difficulty=difficulty)
    qs = qs.order_by('?' if randomize else 'order')

    candidates = list(qs[:count])
    if not candidates:
        return 0

    current_max_order = target_quiz.questions.count()
    with transaction.atomic():
        cloned_count = 0
        for i, q in enumerate(candidates):
            new_question = Question.objects.create(
                quiz=target_quiz,
                bank=None,
                question_text=q.question_text,
                question_type=q.question_type,
                options=q.options,
                correct_answer=q.correct_answer,
                rubric=q.rubric,
                points=q.points,
                explanation=q.explanation,
                difficulty=q.difficulty,
                order=current_max_order + i + 1,
            )
            if q.tags.exists():
                new_question.tags.set(q.tags.all())
            cloned_count += 1
    return cloned_count


def import_from_exambank(
    target_quiz,
    *,
    user,
    exam_type='',
    country='',
    subject='',
    topic='',
    difficulty='',
    count=10,
    randomize=True,
) -> int:
    """Import published ExamQuestion items from apps.exambank directly into target_quiz."""
    from apps.exambank.models import ExamQuestion
    from apps.exambank.services.practice import student_scope_q

    type_map = {
        ExamQuestion.TYPE_MCQ: Question.TYPE_MULTIPLE_CHOICE,
        ExamQuestion.TYPE_TRUE_FALSE: Question.TYPE_TRUE_FALSE,
        ExamQuestion.TYPE_SHORT: Question.TYPE_SHORT_ANSWER,
        ExamQuestion.TYPE_STRUCTURED: Question.TYPE_ESSAY,
    }

    qs = ExamQuestion.objects.filter(student_scope_q(user), status=ExamQuestion.STATUS_PUBLISHED)
    et = (exam_type or target_quiz.exam_type or '').strip().upper()
    if et and et != 'CUSTOM':
        qs = qs.filter(exam_type=et)
    if country:
        qs = qs.filter(country__in=[country.upper(), 'WA'])
    subj = (subject or target_quiz.subject or '').strip()
    if subj:
        qs = qs.filter(subject__iexact=subj)
    if topic:
        qs = qs.filter(topic__iexact=topic.strip())
    if difficulty:
        qs = qs.filter(difficulty=difficulty.strip().lower())

    qs = qs.order_by('?' if randomize else 'question_number')
    rows = list(qs[: max(1, min(int(count or 10), 100))])
    if not rows:
        return 0

    current_max_order = target_quiz.questions.count()
    existing_texts = set(target_quiz.questions.values_list('question_text', flat=True))
    added = 0
    with transaction.atomic():
        for q in rows:
            if q.stem in existing_texts:
                continue
            existing_texts.add(q.stem)
            added += 1
            Question.objects.create(
                quiz=target_quiz,
                bank=None,
                question_text=q.stem,
                question_type=type_map.get(q.question_type, Question.TYPE_MULTIPLE_CHOICE),
                options=list(q.options or []),
                correct_answer=q.correct_answer or '',
                rubric={'marking_scheme': q.marking_scheme} if q.marking_scheme else {},
                points=Decimal('1.00'),
                explanation=q.explanation or '',
                difficulty=q.difficulty or Question.DIFFICULTY_MEDIUM,
                order=current_max_order + added,
            )
    return added
