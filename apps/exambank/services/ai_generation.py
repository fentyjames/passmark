"""AI practice-question generation for the exam bank.

Local model only (Ollama via get_ollama_client, the model chosen in Security
settings → AI tutor). CLAUDE.md §0: question generation must not go to a
hosted provider; the online path is tutor chat only.

Grounding: up to FEW_SHOT published past-paper questions from the same exam,
subject and topic are shown to the model as style examples (question text
only — never student data). Every result is saved as origin=ai_generated,
status=draft: a person reviews and publishes it, and students always see it
labelled as AI practice, never as a past question.

When the model is unreachable nothing is saved (unlike the Lesson Studio's
placeholders, which would pollute a bank students practise from); the
caller gets {'offline': True}.
"""
import logging
from typing import Dict, List

from apps.core import runtime_config
from apps.core.ai.json_utils import _extract_json, _normalize_item
from apps.quizzes.models import Question

from ..models import ExamQuestion
from . import pipeline

logger = logging.getLogger(__name__)

FEW_SHOT = 4
MAX_PER_CALL = 5
CALL_TIMEOUT = 280  # under nginx's 300 s on /api/v1/curriculum/ai-companion/-style routes

# Exam-bank type -> the Lesson Studio normaliser's type.
_TO_QUIZ_TYPE = {
    ExamQuestion.TYPE_MCQ: Question.TYPE_MULTIPLE_CHOICE,
    ExamQuestion.TYPE_TRUE_FALSE: Question.TYPE_TRUE_FALSE,
    ExamQuestion.TYPE_SHORT: Question.TYPE_SHORT_ANSWER,
    ExamQuestion.TYPE_STRUCTURED: Question.TYPE_ESSAY,
}
_FROM_QUIZ_TYPE = {v: k for k, v in _TO_QUIZ_TYPE.items()}

_SHAPES = {
    ExamQuestion.TYPE_MCQ: '{"question_type": "multiple_choice", "question_text": "...", '
                           '"options": [{"text": "...", "is_correct": true}, {"text": "...", "is_correct": false}, '
                           '{"text": "...", "is_correct": false}, {"text": "...", "is_correct": false}], '
                           '"explanation": "..."}',
    ExamQuestion.TYPE_TRUE_FALSE: '{"question_type": "true_false", "question_text": "...", '
                                  '"correct_answer": "True", "explanation": "..."}',
    ExamQuestion.TYPE_SHORT: '{"question_type": "short_answer", "question_text": "...", '
                             '"correct_answer": "...", "explanation": "..."}',
    ExamQuestion.TYPE_STRUCTURED: '{"question_type": "essay", "question_text": "(a) ... (b) ...", '
                                  '"correct_answer": "model answer / marking points", "explanation": "..."}',
}


def _examples(exam_type, subject, topic, scope_q) -> List[str]:
    qs = (ExamQuestion.objects.filter(scope_q, exam_type=exam_type, subject=subject,
                                      status=ExamQuestion.STATUS_PUBLISHED,
                                      origin__in=ExamQuestion.AUTHENTIC_ORIGINS))
    if topic:
        qs = qs.filter(topic=topic)
    return [s[:300] for s in qs.order_by('-year').values_list('stem', flat=True)[:FEW_SHOT]]


def generate(*, user, organization, exam_type: str, subject: str, topic: str = '', subtopic: str = '',
             count: int = 3, difficulty: str = 'medium', question_type: str = ExamQuestion.TYPE_MCQ,
             instructions: str = '', scope_q=None) -> Dict:
    count = max(1, min(int(count or 1), MAX_PER_CALL))
    if question_type not in _TO_QUIZ_TYPE:
        question_type = ExamQuestion.TYPE_MCQ
    model = runtime_config.ai_tutor().get('chat_model') or None
    examples = _examples(exam_type, subject, topic, scope_q) if scope_q is not None else []
    focus = f"topic '{topic}'" + (f", subtopic '{subtopic}'" if subtopic else '') if topic else 'a range of syllabus topics'

    system = ("You are an experienced examiner for Sierra Leone's national examinations (NPSE, BECE, WAEC/WASSCE). "
              "Write accurate, unambiguous, syllabus-aligned questions with a short worked explanation. "
              "Never copy a past question; write new ones in the same style. "
              "Output strictly a JSON array, no other text.")
    prompt = (f"Write {count} new {exam_type} {subject} practice question(s) on {focus}. "
              f"Difficulty: {difficulty}. Every item uses this shape:\n{_SHAPES[question_type]}\n")
    if question_type == ExamQuestion.TYPE_MCQ:
        prompt += 'Exactly one option is correct; do not use "all of the above" or "none of the above".\n'
    if examples:
        prompt += '\nStyle examples from real past papers (do not repeat them):\n' + \
            '\n'.join(f'- {e}' for e in examples) + '\n'
    if instructions:
        prompt += f'\nTeacher instructions: {instructions[:500]}\n'

    items = []
    used_model = ''
    try:
        from apps.core.ai.ollama_client import get_ollama_client
        client = get_ollama_client()
        prev = getattr(client, 'timeout', CALL_TIMEOUT)
        if isinstance(prev, (int, float)):
            client.timeout = min(prev, CALL_TIMEOUT)
        try:
            resp = client.chat(messages=[{'role': 'system', 'content': system},
                                         {'role': 'user', 'content': prompt}],
                               model=model, temperature=0.5)
        finally:
            if isinstance(prev, (int, float)):
                client.timeout = prev
        used_model = getattr(resp, 'model', '') or (model or '')
        parsed = _extract_json(resp.content)
        if isinstance(parsed, dict):
            parsed = parsed.get('questions') or [parsed]
        if isinstance(parsed, list):
            for raw in parsed[:count]:
                norm = _normalize_item(raw, _TO_QUIZ_TYPE[question_type])
                if norm:
                    items.append(norm)
    except Exception as exc:  # fail soft: "model unreachable", never a 500
        logger.warning('Exam bank AI generation unavailable: %s', type(exc).__name__)
        return {'offline': True, 'created': [], 'duplicates': 0, 'rejected': 0}

    created, duplicates = [], 0
    for item in items:
        result = pipeline.add_question(
            organization=organization, exam_type=exam_type, subject=subject, stem=item['question_text'],
            options=item.get('options') or [], question_type=_FROM_QUIZ_TYPE.get(item['question_type'], question_type),
            correct_answer=item.get('correct_answer', ''), explanation=item.get('explanation', ''),
            topic=topic, subtopic=subtopic, difficulty=difficulty, origin=ExamQuestion.ORIGIN_AI,
            created_by=user, ai_model=used_model, source_label='AI practice',
        )
        if result['status'] == 'created':
            created.append(result['question'])
        elif result['status'] == 'duplicate':
            duplicates += 1
    return {'offline': False, 'created': created, 'duplicates': duplicates,
            'rejected': count - len(items), 'model': used_model}
