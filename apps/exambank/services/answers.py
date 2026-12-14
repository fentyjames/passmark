"""Answer keys: AI suggestions, reviewer verification, disputes.

Rules (docs/exam_bank.md "Answer keys"):

* An AI suggestion is stored only in `ExamQuestion.suggested_answer`. It
  never sets `options[].is_correct` or `correct_answer` by itself, so an
  unreviewed AI answer cannot reach students (practice serves only
  published rows with exactly one correct option).
* `accept(...)` is the one path that turns a suggestion into the key; a
  reviewer may accept it as is or choose a different answer. Either way the
  row records who verified it and when (answer_status='verified').
* `dispute(...)` blocks publication and takes a published row off the
  student pool.
* No answer in this bank is an official WAEC answer. Students see that
  (practice.answer_basis).

Suggestions come from an AI model (`ask_model`) or from a reviewed JSON file
(`import_suggestions`, e.g. a school's own marking scheme). The model is the
local Ollama server, or -- only when the server allows online AI
(AI_ONLINE_PROVIDERS_ALLOWED) *and* a super admin switched a provider on in
System configuration -- OpenAI / Anthropic / Gemini, tried first because the
local model is slow on CPU, with Ollama as the fallback. Only the question
text and options are sent: never a student, reviewer or school name.

Review flags (`FLAG_*` on ExamQuestion) keep doubtful items out of the
student pool until a person clears them; `review_history` is the trail shown
to reviewers (the hash-chained AuditLog stays the authority).
"""
import logging
import re
import uuid
from typing import Dict, List, Optional, Tuple

from django.db import transaction
from django.utils import timezone

from apps.core import runtime_config

from ..models import ExamQuestion

logger = logging.getLogger(__name__)

LETTERS = 'ABCDEF'
CONFIDENCE = ('high', 'medium', 'low')
CALL_TIMEOUT = 240
MAX_CONTEXT_CHARS = 6000   # passage/instructions sent with one question
HISTORY_KEEP = 50

FLAGS = tuple(c[0] for c in ExamQuestion.FLAG_CHOICES)
# Stop publishing until a person clears them.
BLOCKING_FLAGS = (ExamQuestion.FLAG_NEEDS_DIAGRAM, ExamQuestion.FLAG_NEEDS_TRANSCRIPTION,
                  ExamQuestion.FLAG_MISSING_MAP, ExamQuestion.FLAG_UNCERTAIN_ANSWER,
                  ExamQuestion.FLAG_NEEDS_HUMAN_REVIEW)
# Also stop accepting an answer: nobody can check it against what's missing.
ACCEPT_BLOCKING_FLAGS = (ExamQuestion.FLAG_NEEDS_DIAGRAM, ExamQuestion.FLAG_NEEDS_TRANSCRIPTION)
# An AI can't see a missing figure, so asking it is pointless.
AI_SKIP_FLAGS = (ExamQuestion.FLAG_NEEDS_DIAGRAM, ExamQuestion.FLAG_NEEDS_TRANSCRIPTION,
                 ExamQuestion.FLAG_MISSING_MAP)

PROVIDER_LOCAL = 'ollama'
PROVIDER_AUTO = 'auto'


class AnswerError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


# ── History and flags ──────────────────────────────────────────────────

def log_history(q: ExamQuestion, user, action: str, **data) -> None:
    """Append one entry to q.review_history (caller saves q)."""
    entry = {'at': timezone.now().isoformat(), 'action': action}
    if user is not None and getattr(user, 'pk', None):
        entry['by'] = str(user.pk)
        entry['by_name'] = (user.get_full_name() if hasattr(user, 'get_full_name') else '') or ''
    entry.update({k: v for k, v in data.items() if v not in (None, '')})
    q.review_history = (list(q.review_history or []) + [entry])[-HISTORY_KEEP:]


def blocking_flags(q: ExamQuestion) -> List[str]:
    return [f for f in (q.review_flags or []) if f in BLOCKING_FLAGS]


def set_flags(q: ExamQuestion, user, *, add=(), remove=(), note: str = '') -> ExamQuestion:
    """Add/remove review flags under a row lock and record it."""
    add = [f for f in add if f in FLAGS]
    remove = [f for f in remove if f in FLAGS]
    if not add and not remove:
        raise AnswerError('invalid_flags')
    if remove and not (note or '').strip():
        raise AnswerError('reason_required')
    with transaction.atomic():
        q = ExamQuestion.objects.select_for_update().get(pk=q.pk)
        before = list(q.review_flags or [])
        flags = [f for f in before if f not in remove]
        flags += [f for f in add if f not in flags]
        if flags == before:
            return q
        q.review_flags = flags
        log_history(q, user, 'flags', added=[f for f in add if f not in before] or None,
                    removed=[f for f in remove if f in before] or None, note=(note or '').strip()[:500])
        fields = ['review_flags', 'review_history', 'updated_at']
        if q.status == ExamQuestion.STATUS_PUBLISHED and blocking_flags(q):
            q.status = ExamQuestion.STATUS_DRAFT          # off the student pool
            fields.append('status')
        q.save(update_fields=fields)
    return q


def reopen_for_review(q: ExamQuestion, user, reason: str) -> ExamQuestion:
    """Send a reviewed/published item back to review: off the student pool,
    key kept but no longer counted as checked. Needs a reason."""
    reason = (reason or '').strip()
    if not reason:
        raise AnswerError('reason_required')
    with transaction.atomic():
        q = ExamQuestion.objects.select_for_update().get(pk=q.pk)
        log_history(q, user, 'reopened', from_status=q.status, from_answer=q.answer_status, note=reason[:500])
        if q.status in (ExamQuestion.STATUS_PUBLISHED, ExamQuestion.STATUS_APPROVED):
            q.status = ExamQuestion.STATUS_DRAFT
        if q.answer_status == ExamQuestion.ANSWER_VERIFIED:
            q.answer_status = ExamQuestion.ANSWER_UNVERIFIED if q.has_answer else ExamQuestion.ANSWER_NONE
            q.answer_verified_by = None
            q.answer_verified_at = None
        q.answer_note = reason[:2000]
        q.save()
    return q


# ── Which model answers ────────────────────────────────────────────────

def available_providers() -> List[str]:
    """Online providers switched on (in the admin's order), then Ollama."""
    cfg = runtime_config.ai_providers()
    online = [p for p in ('openai', 'anthropic', 'gemini') if cfg.get(f'{p}_enabled')]
    first = cfg.get('default_provider')
    if first in online:
        online.remove(first)
        online.insert(0, first)
    return online + [PROVIDER_LOCAL]


def provider_order(choice: str = PROVIDER_AUTO) -> List[str]:
    avail = available_providers()
    if choice in (PROVIDER_AUTO, '', None):
        return avail
    if choice == 'online':
        return [p for p in avail if p != PROVIDER_LOCAL]
    return [choice] if choice in avail else []


def ask_model(messages: List[Dict], *, provider: str = PROVIDER_AUTO, model: Optional[str] = None,
              client=None) -> Tuple[str, str, str]:
    """(reply text, model label, provider key). Tries each candidate in
    turn; raises AnswerError('ai_unavailable') when every one failed. Never
    passes a provider's error text on (it can echo the key)."""
    order = provider_order(provider)
    if not order:
        raise AnswerError('provider_unavailable')
    cfg = runtime_config.ai_providers()
    for name in order:
        try:
            if name == PROVIDER_LOCAL:
                return _ask_local(messages, model=model, client=client) + (PROVIDER_LOCAL,)
            from apps.core.ai.providers import get_provider
            p = get_provider(name, cfg)
            text = p.chat([dict(m, content=m['content'].replace(' /no_think', '')) for m in messages],
                          temperature=0.1, max_tokens=900)
            return text or '', f'{name}:{p.model}', name
        except Exception as exc:  # ProviderError codes, timeouts, Ollama down
            logger.warning('Exam bank answer: provider %s unavailable (%s)', name,
                           getattr(exc, 'code', type(exc).__name__))
    raise AnswerError('ai_unavailable')


def _ask_local(messages, *, model=None, client=None) -> Tuple[str, str]:
    model = model or runtime_config.ai_tutor().get('chat_model') or None
    if client is None:
        from apps.core.ai.ollama_client import get_ollama_client
        client = get_ollama_client()
    prev = getattr(client, 'timeout', CALL_TIMEOUT)
    if isinstance(prev, (int, float)):
        client.timeout = max(prev, CALL_TIMEOUT)
    try:
        resp = client.chat(messages=messages, model=model, temperature=0.1)
    finally:
        if isinstance(prev, (int, float)):
            client.timeout = prev
    return resp.content or '', getattr(resp, 'model', '') or (model or '')


# ── Suggestions ────────────────────────────────────────────────────────

def clean_suggestion(q: ExamQuestion, raw: Dict, *, model: str = '', source: str = 'ai') -> Optional[Dict]:
    """Validate one suggestion against the question. Returns the stored dict
    or None when it doesn't fit (unknown letter, empty answer…)."""
    if not isinstance(raw, dict):
        return None
    out = {'model': str(model or raw.get('model') or '')[:100], 'source': source,
           'generated_at': timezone.now().isoformat()}
    conf = str(raw.get('confidence') or '').lower()
    out['confidence'] = conf if conf in CONFIDENCE else ''
    out['explanation'] = str(raw.get('explanation') or '').strip()[:3000]
    if q.question_type in ExamQuestion.AUTO_MARKED:
        letter = str(raw.get('letter') or raw.get('answer') or '').strip().upper()[:1]
        idx = raw.get('option_index')
        if isinstance(idx, int) and 0 <= idx < len(q.options or []):
            letter = LETTERS[idx]
        if not letter or letter not in LETTERS[:len(q.options or [])]:
            return None
        i = LETTERS.index(letter)
        out.update({'letter': letter, 'option_index': i, 'answer': str(q.options[i].get('text', ''))[:500]})
    else:
        answer = str(raw.get('answer') or raw.get('model_answer') or '').strip()[:5000]
        scheme = str(raw.get('marking_scheme') or '').strip()[:8000]
        if not answer and not scheme:
            return None
        out.update({'answer': answer, 'marking_scheme': scheme})
    return out


def store_suggestion(q: ExamQuestion, suggestion: Dict, *, overwrite: bool = False) -> bool:
    """Save a cleaned suggestion. A verified key is never touched; an existing
    suggestion is replaced only with overwrite=True."""
    if q.answer_status == ExamQuestion.ANSWER_VERIFIED:
        return False
    if q.suggested_answer and not overwrite:
        return False
    q.suggested_answer = suggestion
    fields = ['suggested_answer', 'review_history', 'updated_at']
    if q.answer_status in (ExamQuestion.ANSWER_NONE, '') and not q.has_answer:
        q.answer_status = ExamQuestion.ANSWER_SUGGESTED
        fields.append('answer_status')
    q.save(update_fields=fields)
    return True


def _context(q: ExamQuestion) -> str:
    ctx = (q.instructions or '').strip()
    return ctx[-MAX_CONTEXT_CHARS:] if len(ctx) > MAX_CONTEXT_CHARS else ctx


def build_prompt(q: ExamQuestion) -> List[Dict]:
    system = ("You are an experienced examiner and teacher for West African school examinations "
              "(WASSCE, BECE, NPSE). Answer the question accurately and explain the reasoning briefly "
              "for a student. If the question depends on a diagram or text you cannot see, say so and "
              "set confidence to low. Output strictly one JSON object, no other text.")
    head = f'Exam: {q.exam_type} {q.subject}' + (f' ({q.year})' if q.year else '')
    ctx = _context(q)
    body = f'{head}\n'
    if ctx:
        body += f'Instructions / passage printed above the question:\n{ctx}\n\n'
    body += f'Question: {q.stem}\n'
    if q.question_type in ExamQuestion.AUTO_MARKED:
        body += ''.join(f'{LETTERS[i]}. {o.get("text", "")}\n' for i, o in enumerate(q.options[:6]))
        body += ('\nReply as {"letter": "A", "explanation": "one to three sentences of working", '
                 '"confidence": "high|medium|low"}')
    else:
        body += ('\nReply as {"answer": "a model answer", "marking_scheme": "numbered marking points with '
                 'marks", "explanation": "short note for the teacher", "confidence": "high|medium|low"}')
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': body + ' /no_think'}]


def _model_answer(q: ExamQuestion, *, provider, model, client):
    """Ask, parse and validate. Returns (suggestion | None, code)."""
    from apps.core.ai.json_utils import _extract_json
    try:
        text, label, used = ask_model(build_prompt(q), provider=provider, model=model, client=client)
    except AnswerError as exc:
        return None, exc.code
    parsed = _extract_json(re.sub(r'<think>.*?</think>', '', text, flags=re.S))
    if isinstance(parsed, list) and parsed:
        parsed = parsed[0]
    sug = clean_suggestion(q, parsed, model=label,
                           source='local_ai' if used == PROVIDER_LOCAL else 'online_ai')
    if not sug:
        return None, 'unusable_reply'
    sug['provider'] = used
    return sug, ''


def suggest(q: ExamQuestion, *, provider: str = PROVIDER_AUTO, model: Optional[str] = None,
            client=None, user=None) -> Dict:
    """Ask a model for one suggestion and store it. Fail-soft: returns
    {'ok': False, 'code': ...} instead of raising."""
    if q.answer_status == ExamQuestion.ANSWER_VERIFIED:
        return {'ok': False, 'code': 'already_verified'}
    flagged = [f for f in (q.review_flags or []) if f in AI_SKIP_FLAGS]
    if flagged:
        return {'ok': False, 'code': flagged[0]}
    sug, code = _model_answer(q, provider=provider, model=model, client=client)
    if not sug:
        return {'ok': False, 'code': code}
    log_history(q, user, 'suggested', model=sug['model'], provider=sug['provider'],
                confidence=sug.get('confidence'), answer=sug.get('letter') or (sug.get('answer') or '')[:120])
    store_suggestion(q, sug, overwrite=True)
    return {'ok': True, 'suggestion': sug}


def suggest_with_local_model(q: ExamQuestion, *, model: Optional[str] = None, client=None) -> Dict:
    """The local model only (manage.py exambank_suggest_answers)."""
    return suggest(q, provider=PROVIDER_LOCAL, model=model, client=client)


def _agrees(q: ExamQuestion, sug: Dict) -> Optional[bool]:
    if q.question_type in ExamQuestion.AUTO_MARKED:
        keyed = [i for i, o in enumerate(q.options or []) if o.get('is_correct')]
        return None if len(keyed) != 1 else sug.get('option_index') == keyed[0]
    return None   # free text can't be compared mechanically; a person reads both


def audit_answer(q: ExamQuestion, *, provider: str = PROVIDER_AUTO, model: Optional[str] = None,
                 client=None, user=None) -> Dict:
    """Second opinion on an item that already has a key. The model answers
    on its own (it is not shown the key, so it can't just agree); the result
    goes to q.answer_audit and, when it disagrees, the advisory flag
    ai_disagrees. The key, status and verification are never changed."""
    if not q.has_answer:
        return {'ok': False, 'code': 'no_key_to_audit'}
    flagged = [f for f in (q.review_flags or []) if f in AI_SKIP_FLAGS]
    if flagged:
        return {'ok': False, 'code': flagged[0]}
    sug, code = _model_answer(q, provider=provider, model=model, client=client)
    if not sug:
        return {'ok': False, 'code': code}
    agrees = _agrees(q, sug)
    with transaction.atomic():
        q = ExamQuestion.objects.select_for_update().get(pk=q.pk)
        q.answer_audit = dict(sug, agrees=agrees, checked_at=timezone.now().isoformat())
        flags = [f for f in (q.review_flags or []) if f != ExamQuestion.FLAG_AI_DISAGREES]
        if agrees is False:
            flags.append(ExamQuestion.FLAG_AI_DISAGREES)
        q.review_flags = flags
        log_history(q, user, 'audited', model=sug['model'], provider=sug['provider'],
                    confidence=sug.get('confidence'), agrees=agrees,
                    answer=sug.get('letter') or (sug.get('answer') or '')[:120])
        q.save(update_fields=['answer_audit', 'review_flags', 'review_history', 'updated_at'])
    return {'ok': True, 'audit': q.answer_audit, 'agrees': agrees}


def _is_uuid(v) -> bool:
    try:
        uuid.UUID(str(v))
        return True
    except ValueError:
        return False


def import_suggestions(rows: List[Dict], *, model: str, source: str = 'import',
                       queryset=None, overwrite: bool = False) -> Dict:
    """rows: [{id, letter | answer, explanation, marking_scheme, confidence}].
    Stored as suggestions only (never as the key). Rows the queryset can't see
    are skipped, so scoping stays with the caller."""
    qs = queryset if queryset is not None else ExamQuestion.objects.all()
    by_id = {}
    for r in rows:
        if isinstance(r, dict) and r.get('id'):
            try:
                by_id[str(uuid.UUID(str(r['id'])))] = r
            except ValueError:
                by_id[str(r['id'])] = r       # counted as not found below
    stats = {'stored': 0, 'skipped_verified': 0, 'skipped_existing': 0, 'invalid': 0, 'not_found': 0}
    valid = [k for k in by_id if _is_uuid(k)]
    found = {str(q.pk): q for q in qs.filter(pk__in=valid)}
    stats['not_found'] = len(set(by_id) - set(found))
    with transaction.atomic():
        for qid, q in found.items():
            sug = clean_suggestion(q, by_id[qid], model=model, source=source)
            if not sug:
                stats['invalid'] += 1
            elif q.answer_status == ExamQuestion.ANSWER_VERIFIED:
                stats['skipped_verified'] += 1
            elif store_suggestion(q, sug, overwrite=overwrite):
                stats['stored'] += 1
            else:
                stats['skipped_existing'] += 1
    return stats


# ── Reviewer decisions ─────────────────────────────────────────────────

def accept(q: ExamQuestion, user, *, option_index=None, answer: Optional[str] = None,
           explanation: Optional[str] = None, marking_scheme: Optional[str] = None) -> ExamQuestion:
    """Make an answer the key and mark it verified by `user`.

    With no override the stored suggestion is accepted. Passing option_index
    (MCQ) or answer (theory) records the reviewer's own answer instead.
    Refused while the item still lacks its diagram or a checked transcription
    (ACCEPT_BLOCKING_FLAGS): nobody can verify an answer against what's missing."""
    own = option_index is not None or answer is not None
    with transaction.atomic():
        # Re-read under the lock: the caller's instance may predate the suggestion.
        q = ExamQuestion.objects.select_for_update().get(pk=q.pk)
        held = [f for f in (q.review_flags or []) if f in ACCEPT_BLOCKING_FLAGS]
        if held:
            raise AnswerError(held[0])
        sug = q.suggested_answer or {}
        before = {'answer_status': q.answer_status}
        if q.question_type in ExamQuestion.AUTO_MARKED:
            idx = option_index if option_index is not None else sug.get('option_index')
            try:
                idx = int(idx)
            except (TypeError, ValueError):
                raise AnswerError('no_answer_to_accept')
            if not 0 <= idx < len(q.options or []):
                raise AnswerError('invalid_option')
            q.options = [dict(o, is_correct=(i == idx)) for i, o in enumerate(q.options)]
            chosen_suggested = sug.get('option_index') == idx
        else:
            text = answer if answer is not None else sug.get('answer', '')
            scheme = marking_scheme if marking_scheme is not None else sug.get('marking_scheme', '')
            if not (text or '').strip() and not (scheme or '').strip():
                raise AnswerError('no_answer_to_accept')
            q.correct_answer = (text or scheme).strip()[:5000]
            q.marking_scheme = (scheme or '').strip()[:8000]
            chosen_suggested = not own
        if explanation is not None:
            q.explanation = explanation.strip()[:5000]
        elif not q.explanation.strip() and chosen_suggested and sug.get('explanation'):
            q.explanation = sug['explanation'][:5000]
        q.answer_source = (ExamQuestion.SOURCE_AI_SUGGESTED if chosen_suggested and sug
                           else ExamQuestion.SOURCE_REVIEWER)
        q.answer_status = ExamQuestion.ANSWER_VERIFIED
        q.answer_verified_by = user
        q.answer_verified_at = timezone.now()
        q.answer_note = ''
        # A person decided; an earlier AI disagreement is answered by that.
        q.review_flags = [f for f in (q.review_flags or []) if f != ExamQuestion.FLAG_AI_DISAGREES]
        log_history(q, user, 'verified', source=q.answer_source, was=before['answer_status'],
                    model=(sug.get('model') if chosen_suggested else None),
                    confidence=(sug.get('confidence') if chosen_suggested else None),
                    answer=(LETTERS[idx] if q.question_type in ExamQuestion.AUTO_MARKED else q.correct_answer[:120]))
        q.save()
    return q


def dispute(q: ExamQuestion, user, note: str) -> ExamQuestion:
    note = (note or '').strip()
    if not note:
        raise AnswerError('reason_required')
    with transaction.atomic():
        q = ExamQuestion.objects.select_for_update().get(pk=q.pk)
        q.answer_status = ExamQuestion.ANSWER_DISPUTED
        q.answer_note = note[:2000]
        q.answer_verified_by = None
        q.answer_verified_at = None
        log_history(q, user, 'disputed', from_status=q.status, note=note[:500])
        if q.status in (ExamQuestion.STATUS_PUBLISHED, ExamQuestion.STATUS_APPROVED):
            q.status = ExamQuestion.STATUS_DRAFT   # off the student pool until resolved
        q.save()
    return q


def mark_reviewed_edit(q: ExamQuestion, before_key) -> None:
    """After a manual edit: if the key changed, it is the reviewer's own,
    not yet verified (publishing or accepting verifies it)."""
    if answer_key(q) == before_key:
        return
    q.answer_source = ExamQuestion.SOURCE_REVIEWER
    q.answer_status = ExamQuestion.ANSWER_UNVERIFIED if q.has_answer else (
        ExamQuestion.ANSWER_SUGGESTED if q.suggested_answer else ExamQuestion.ANSWER_NONE)
    q.answer_verified_by = None
    q.answer_verified_at = None
    q.save(update_fields=['answer_source', 'answer_status', 'answer_verified_by', 'answer_verified_at'])


def answer_key(q: ExamQuestion):
    if q.question_type in ExamQuestion.AUTO_MARKED:
        return tuple(bool(o.get('is_correct')) for o in (q.options or []))
    return (q.correct_answer or '').strip()


def verify_on_publish(q: ExamQuestion, user, now) -> None:
    """Publishing is a person checking the item; an unverified key is recorded
    as verified by the publisher. Suggested/disputed keys never get here
    (publish_problems refuses them)."""
    if q.answer_status != ExamQuestion.ANSWER_VERIFIED and q.has_answer:
        q.answer_status = ExamQuestion.ANSWER_VERIFIED
        q.answer_verified_by = user
        q.answer_verified_at = now
        if not q.answer_source:
            q.answer_source = ExamQuestion.SOURCE_REVIEWER
