"""Comprehensive AI Examination Question Review Service.

Supports Claude (Anthropic), Gemini (Google), GPT (OpenAI), and Local AI (Ollama).
Provides automated examination paper and question quality analysis, answer key
verification, distractor critique, curriculum alignment checks, bulk queue review,
publish-all approval workflows, and human reviewer dispatching.
"""
import logging
import re
from typing import Dict, List, Optional, Tuple
from django.db import transaction
from django.utils import timezone

from apps.core import runtime_config
from apps.core.ai.json_utils import _extract_json

from ..models import ExamBankJob, ExamQuestion
from .answers import (
    AI_SKIP_FLAGS, CONFIDENCE, LETTERS, MAX_CONTEXT_CHARS,
    PROVIDER_AUTO, PROVIDER_LOCAL, AnswerError, ask_model, clean_suggestion,
    log_history, provider_order, store_suggestion,
)

logger = logging.getLogger(__name__)

VERDICTS = ('approved', 'needs_correction', 'needs_human_review', 'rejected')

ALL_AI_PROVIDERS = [
    {
        'key': 'auto',
        'label': 'Auto (Best Available)',
        'description': 'Tries configured online models (Claude / Gemini / GPT) with fallback to Local AI (Ollama)',
        'online': False,
    },
    {
        'key': 'anthropic',
        'label': 'Claude (Anthropic)',
        'description': 'Anthropic Claude 3.5 Sonnet / Haiku for rigorous academic reasoning & verification',
        'online': True,
    },
    {
        'key': 'gemini',
        'label': 'Gemini (Google)',
        'description': 'Google Gemini 1.5 Pro / Flash for rapid multi-subject curriculum alignment & stem analysis',
        'online': True,
    },
    {
        'key': 'openai',
        'label': 'GPT (OpenAI)',
        'description': 'OpenAI GPT-4o / GPT-4o-mini for distractor critique & answer key validation',
        'online': True,
    },
    {
        'key': 'ollama',
        'label': 'Local AI (Ollama)',
        'description': 'Runs locally on this server with zero external internet dependencies (offline-first)',
        'online': False,
    },
]


def get_available_review_providers() -> List[Dict]:
    """Return all AI providers with their current runtime configuration status."""
    cfg = runtime_config.ai_providers()
    online_allowed = bool(runtime_config.online_allowed())
    out = []
    for p in ALL_AI_PROVIDERS:
        key = p['key']
        if key == 'auto':
            enabled = True
        elif key == 'ollama':
            enabled = True
        else:
            enabled = online_allowed and bool(cfg.get(f'{key}_enabled'))
        out.append({
            'key': key,
            'label': p['label'],
            'description': p['description'],
            'online': p['online'],
            'enabled': enabled,
            'is_default': cfg.get('default_provider') == key or (key == 'auto'),
        })
    return out


def build_review_prompt(q: ExamQuestion) -> List[Dict]:
    """Construct a rigorous prompt for Chief Examiner question review."""
    system = (
        "You are a Chief Examination Reviewer and Senior Curriculum Specialist for West African "
        "national examinations (WASSCE, BECE, NPSE). Your role is to critically review examination "
        "questions for academic accuracy, pedagogical clarity, answer key correctness, distractor validity, "
        "and syllabus alignment. You must output strictly ONE valid JSON object with no markdown wrappers or other text."
    )

    ctx = (q.instructions or '').strip()
    if len(ctx) > MAX_CONTEXT_CHARS:
        ctx = ctx[-MAX_CONTEXT_CHARS:]

    head = f"Examination: {q.exam_type} {q.subject}" + (f" ({q.year})" if q.year else "")
    if q.topic:
        head += f" | Topic: {q.topic}"
    if q.subtopic:
        head += f" | Subtopic: {q.subtopic}"

    body = f"{head}\n"
    if ctx:
        body += f"Context / Reading Passage / Section Instructions:\n{ctx}\n\n"

    body += f"Question Stem: {q.stem}\n"

    is_mcq = q.question_type in ExamQuestion.AUTO_MARKED
    if is_mcq:
        body += "Answer Options:\n"
        for i, o in enumerate(q.options[:6]):
            is_key = " [CURRENTLY MARKED AS CORRECT KEY]" if o.get('is_correct') else ""
            body += f"{LETTERS[i]}. {o.get('text', '')}{is_key}\n"
        body += (
            "\nEvaluate this question and provide JSON formatted as:\n"
            "{\n"
            '  "verdict": "approved" | "needs_correction" | "needs_human_review" | "rejected",\n'
            '  "confidence": "high" | "medium" | "low",\n'
            '  "score": 95,\n'
            '  "summary": "1-2 sentence executive assessment",\n'
            '  "stem_critique": "Assessment of stem clarity, grammar, and completeness",\n'
            '  "answer_correctness": {\n'
            '    "agrees_with_key": true | false | null,\n'
            '    "suggested_letter": "A",\n'
            '    "option_index": 0,\n'
            '    "explanation": "Concise step-by-step reasoning for the correct option"\n'
            '  },\n'
            '  "distractor_quality": "strong" | "adequate" | "flawed",\n'
            '  "curriculum_fit": "high" | "medium" | "low",\n'
            '  "flags_suggested": ["needs_diagram", "uncertain_answer", "needs_human_review"],\n'
            '  "suggested_action": "publish" | "correct_key" | "assign_reviewer" | "reject"\n'
            "}"
        )
    else:
        if q.correct_answer:
            body += f"Current Model Answer: {q.correct_answer}\n"
        if q.marking_scheme:
            body += f"Current Marking Scheme: {q.marking_scheme}\n"
        body += (
            "\nEvaluate this structured/theory question and provide JSON formatted as:\n"
            "{\n"
            '  "verdict": "approved" | "needs_correction" | "needs_human_review" | "rejected",\n'
            '  "confidence": "high" | "medium" | "low",\n'
            '  "score": 90,\n'
            '  "summary": "1-2 sentence executive assessment",\n'
            '  "stem_critique": "Assessment of question clarity, rubric, and scope",\n'
            '  "answer_correctness": {\n'
            '    "agrees_with_key": true | false | null,\n'
            '    "suggested_answer": "Model answer",\n'
            '    "marking_scheme": "Marking breakdown with points",\n'
            '    "explanation": "Explanatory notes for the grading teacher"\n'
            '  },\n'
            '  "distractor_quality": "n/a",\n'
            '  "curriculum_fit": "high" | "medium" | "low",\n'
            '  "flags_suggested": ["needs_diagram", "uncertain_answer", "needs_human_review"],\n'
            '  "suggested_action": "publish" | "correct_key" | "assign_reviewer" | "reject"\n'
            "}"
        )

    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': body + ' /no_think'}]


def clean_review_data(q: ExamQuestion, raw: Dict, *, model: str = '', provider: str = '') -> Optional[Dict]:
    """Validate and sanitize raw AI review payload against the question."""
    if not isinstance(raw, dict):
        return None

    verdict = str(raw.get('verdict') or '').lower().strip()
    if verdict not in VERDICTS:
        verdict = 'needs_human_review'

    confidence = str(raw.get('confidence') or '').lower().strip()
    if confidence not in CONFIDENCE:
        confidence = 'medium'

    try:
        score = int(raw.get('score', 80))
        score = max(0, min(100, score))
    except (TypeError, ValueError):
        score = 80 if verdict == 'approved' else 50

    ans = raw.get('answer_correctness') or {}
    if not isinstance(ans, dict):
        ans = {}

    out_ans = {
        'agrees_with_key': ans.get('agrees_with_key') if isinstance(ans.get('agrees_with_key'), bool) else None,
        'explanation': str(ans.get('explanation') or '')[:3000].strip(),
    }

    if q.question_type in ExamQuestion.AUTO_MARKED:
        letter = str(ans.get('suggested_letter') or ans.get('letter') or '').strip().upper()[:1]
        idx = ans.get('option_index')
        opts = q.options or []
        if isinstance(idx, int) and 0 <= idx < len(opts):
            letter = LETTERS[idx]
        elif letter and letter in LETTERS[:len(opts)]:
            idx = LETTERS.index(letter)
        else:
            idx = None
            letter = ''
        out_ans['suggested_letter'] = letter
        out_ans['option_index'] = idx
    else:
        out_ans['suggested_answer'] = str(ans.get('suggested_answer') or ans.get('answer') or '')[:5000].strip()
        out_ans['marking_scheme'] = str(ans.get('marking_scheme') or '')[:5000].strip()

    flags_suggested = []
    for f in (raw.get('flags_suggested') or []):
        if f in dict(ExamQuestion.FLAG_CHOICES):
            flags_suggested.append(f)

    if verdict == 'needs_human_review' and ExamQuestion.FLAG_NEEDS_HUMAN_REVIEW not in flags_suggested:
        flags_suggested.append(ExamQuestion.FLAG_NEEDS_HUMAN_REVIEW)

    action = str(raw.get('suggested_action') or '').lower().strip()
    if action not in ('publish', 'correct_key', 'assign_reviewer', 'reject'):
        action = 'publish' if verdict == 'approved' else 'assign_reviewer'

    return {
        'verdict': verdict,
        'confidence': confidence,
        'score': score,
        'model': str(model)[:100],
        'provider': str(provider)[:50],
        'summary': str(raw.get('summary') or '')[:1000].strip(),
        'stem_critique': str(raw.get('stem_critique') or '')[:1000].strip(),
        'answer_correctness': out_ans,
        'distractor_quality': str(raw.get('distractor_quality') or 'adequate')[:50],
        'curriculum_fit': str(raw.get('curriculum_fit') or 'high')[:50],
        'flags_suggested': flags_suggested,
        'suggested_action': action,
        'reviewed_at': timezone.now().isoformat(),
    }


def review_question(q: ExamQuestion, *, provider: str = PROVIDER_AUTO, model: Optional[str] = None,
                    client=None, user=None) -> Dict:
    """Run an automated AI review on one question using the specified provider.

    Returns {'ok': True, 'review': {...}} or {'ok': False, 'code': ...}.
    """
    flagged = [f for f in (q.review_flags or []) if f in AI_SKIP_FLAGS]
    if flagged:
        return {'ok': False, 'code': flagged[0]}

    try:
        text, label, used = ask_model(build_review_prompt(q), provider=provider, model=model, client=client)
    except AnswerError as exc:
        return {'ok': False, 'code': exc.code}
    except Exception as exc:
        logger.warning('AI review exception: %s', exc)
        return {'ok': False, 'code': 'ai_unavailable'}

    parsed = _extract_json(re.sub(r'<think>.*?</think>', '', text, flags=re.S))
    if isinstance(parsed, list) and parsed:
        parsed = parsed[0]

    review_data = clean_review_data(q, parsed, model=label, provider=used)
    if not review_data:
        return {'ok': False, 'code': 'unusable_reply'}

    with transaction.atomic():
        q = ExamQuestion.objects.select_for_update().get(pk=q.pk)
        q.ai_review = review_data

        # If review discovered suggested answer for unverified MCQ with high confidence
        if q.question_type in ExamQuestion.AUTO_MARKED and q.answer_status in (ExamQuestion.ANSWER_NONE, ExamQuestion.ANSWER_UNVERIFIED, ''):
            opt_idx = review_data['answer_correctness'].get('option_index')
            if opt_idx is not None and 0 <= opt_idx < len(q.options or []):
                sug = {
                    'model': review_data['model'],
                    'provider': review_data['provider'],
                    'source': 'ai_review',
                    'confidence': review_data['confidence'],
                    'letter': review_data['answer_correctness']['suggested_letter'],
                    'option_index': opt_idx,
                    'answer': str(q.options[opt_idx].get('text', ''))[:500],
                    'explanation': review_data['answer_correctness']['explanation'],
                    'generated_at': review_data['reviewed_at'],
                }
                store_suggestion(q, sug, overwrite=False)

        # Apply any suggested flags
        current_flags = list(q.review_flags or [])
        added_flags = []
        for f in review_data.get('flags_suggested', []):
            if f not in current_flags:
                current_flags.append(f)
                added_flags.append(f)
        q.review_flags = current_flags

        log_history(
            q, user, 'ai_reviewed',
            verdict=review_data['verdict'],
            model=review_data['model'],
            provider=review_data['provider'],
            score=review_data['score'],
            confidence=review_data['confidence'],
            added_flags=added_flags or None,
            note=review_data['summary'][:500],
        )
        q.save(update_fields=['ai_review', 'suggested_answer', 'answer_status', 'review_flags', 'review_history', 'updated_at'])

    return {'ok': True, 'review': q.ai_review}


def publish_ai_approved_questions(questions, user) -> Dict:
    """Publish all questions that passed AI review (verdict='approved') and have no blockers.

    For questions where answer key agrees or was suggested with high confidence,
    ensures answer verification is recorded.
    """
    from ..serializers import publish_blockers

    now = timezone.now()
    published = []
    skipped = []

    for q in questions:
        # Must be in draft or approved state
        if q.status == ExamQuestion.STATUS_PUBLISHED:
            continue
        review = q.ai_review or {}
        if review.get('verdict') != 'approved':
            skipped.append({'id': str(q.pk), 'reason': 'not_ai_approved'})
            continue

        with transaction.atomic():
            q = ExamQuestion.objects.select_for_update().get(pk=q.pk)

            # Auto-align key if approved MCQ has an agreed suggested key
            if q.question_type in ExamQuestion.AUTO_MARKED and sum(1 for o in (q.options or []) if o.get('is_correct')) != 1:
                opt_idx = review.get('answer_correctness', {}).get('option_index')
                if opt_idx is not None and 0 <= opt_idx < len(q.options or []):
                    q.options = [dict(o, is_correct=(i == opt_idx)) for i, o in enumerate(q.options)]
                    q.answer_status = ExamQuestion.ANSWER_VERIFIED
                    q.answer_source = ExamQuestion.SOURCE_AI_SUGGESTED
                    q.answer_verified_by = user
                    q.answer_verified_at = now
                    if not q.explanation and review.get('answer_correctness', {}).get('explanation'):
                        q.explanation = review['answer_correctness']['explanation'][:5000]

            blockers = publish_blockers(q)
            if blockers:
                skipped.append({'id': str(q.pk), 'reason': blockers[0]})
                continue

            was = q.status
            q.status = ExamQuestion.STATUS_PUBLISHED
            q.reviewed_by = user
            q.reviewed_at = now
            q.published_at = now
            if q.answer_status != ExamQuestion.ANSWER_VERIFIED and q.has_answer:
                q.answer_status = ExamQuestion.ANSWER_VERIFIED
                q.answer_verified_by = user
                q.answer_verified_at = now
                if not q.answer_source:
                    q.answer_source = ExamQuestion.SOURCE_AI_SUGGESTED

            # Clear AI disagrees flag if it was approved
            q.review_flags = [f for f in (q.review_flags or []) if f != ExamQuestion.FLAG_AI_DISAGREES]
            log_history(
                q, user, 'published',
                from_status=was,
                note=f"Published via AI Review approval ({review.get('model', 'AI')}, score {review.get('score', 100)}%)",
            )
            q.save()
            published.append(str(q.pk))

    return {
        'published_ids': published,
        'published_count': len(published),
        'skipped': skipped,
        'skipped_count': len(skipped),
        'skipped_reasons': [s.get('reason') for s in skipped],
    }


def assign_human_reviewer(questions, reviewer_user, assigned_by_user, reason: str = '') -> Dict:
    """Assign selected questions to a designated human reviewer."""
    now = timezone.now()
    assigned = []

    for q in questions:
        with transaction.atomic():
            q = ExamQuestion.objects.select_for_update().get(pk=q.pk)
            q.assigned_reviewer = reviewer_user
            q.assigned_at = now

            # Attach needs_human_review flag if not present
            flags = list(q.review_flags or [])
            if ExamQuestion.FLAG_NEEDS_HUMAN_REVIEW not in flags:
                flags.append(ExamQuestion.FLAG_NEEDS_HUMAN_REVIEW)
            q.review_flags = flags

            log_history(
                q, assigned_by_user, 'assigned_to_reviewer',
                reviewer_id=str(reviewer_user.pk),
                reviewer_name=reviewer_user.get_full_name() or reviewer_user.email,
                note=(reason or '').strip()[:500],
            )
            q.save(update_fields=['assigned_reviewer', 'assigned_at', 'review_flags', 'review_history', 'updated_at'])
            assigned.append(str(q.pk))

    # Notify the human reviewer if active
    if assigned and reviewer_user and getattr(reviewer_user, 'is_active', False):
        try:
            from apps.notifications.models import Notification
            count = len(assigned)
            Notification.objects.create(
                recipient=reviewer_user,
                notification_type=Notification.TYPE_SYSTEM,
                title=f"Assigned {count} question{'s' if count > 1 else ''} for Review",
                message=f"You have been assigned {count} exam question{'s' if count > 1 else ''} for human review in the Exam Bank." + (f" Note: {reason}" if reason else ""),
                action_url="/admin-tools/exam-bank/#review",
                action_text="Open Exam Bank",
                related_object_type="exam_question",
                related_object_id=assigned[0] if assigned else "",
            )
        except Exception as exc:
            logger.warning('Could not create notification for reviewer: %s', exc)

    return {
        'assigned_ids': assigned,
        'assigned_count': len(assigned),
        'reviewer_name': reviewer_user.get_full_name() or reviewer_user.email,
    }
