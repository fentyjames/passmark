"""JSON extraction and question-item normalization helpers for AI exam question generation & review."""
import json
import re
from typing import Any, Dict, Optional

GENERATABLE_TYPES = ('multiple_choice', 'true_false', 'short_answer', 'fill_blank', 'essay')


def _clean_text(value: Any, limit: int = 2000) -> str:
    return str(value or '').strip()[:limit]


def _extract_json(text: str) -> Optional[Any]:
    text = (text or '').strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', text)
    if match:
        try:
            return json.loads(match.group(1))
        except Exception:
            pass
    start_brace = text.find('{')
    start_bracket = text.find('[')
    if start_brace != -1 and (start_bracket == -1 or start_brace < start_bracket):
        end_brace = text.rfind('}')
        if end_brace > start_brace:
            try:
                return json.loads(text[start_brace:end_brace + 1])
            except Exception:
                pass
    elif start_bracket != -1:
        end_bracket = text.rfind(']')
        if end_bracket > start_bracket:
            try:
                return json.loads(text[start_bracket:end_bracket + 1])
            except Exception:
                pass
    return None


_THINK_RE = re.compile(r'<think>.*?</think>', re.S)


def parse_reply_json(text: str) -> Optional[Any]:
    """JSON from a model reply: drops <think> blocks, then _extract_json.
    A non-empty list yields its first item (models sometimes wrap the
    object in a list)."""
    parsed = _extract_json(_THINK_RE.sub('', text or ''))
    if isinstance(parsed, list) and parsed:
        parsed = parsed[0]
    return parsed


def _normalize_item(item: Any, expected_type: str = 'multiple_choice') -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    text = _clean_text(item.get('question_text') or item.get('stem'))
    if not text:
        return None
    qtype = item.get('question_type')
    if qtype not in GENERATABLE_TYPES:
        qtype = expected_type
    explanation = _clean_text(item.get('explanation'))
    answer = _clean_text(item.get('correct_answer'), 1000)

    if qtype == 'multiple_choice':
        options = []
        for opt in item.get('options') or []:
            if isinstance(opt, dict) and _clean_text(opt.get('text')):
                options.append({'text': _clean_text(opt['text'], 500), 'is_correct': bool(opt.get('is_correct'))})
            elif isinstance(opt, str) and opt.strip():
                options.append({'text': opt.strip()[:500], 'is_correct': False})
        if len(options) < 2:
            return None
        if sum(o['is_correct'] for o in options) != 1:
            matches = [o for o in options if answer and o['text'].lower() == answer.lower()]
            if len(matches) != 1:
                return None
            for o in options:
                o['is_correct'] = o is matches[0]
        return {
            'question_type': qtype,
            'question_text': text,
            'options': options,
            'correct_answer': '',
            'explanation': explanation,
        }

    if qtype == 'true_false':
        raw = item.get('correct_answer')
        if isinstance(raw, bool):
            truth = raw
        elif str(raw).strip().lower() in ('true', 'false'):
            truth = str(raw).strip().lower() == 'true'
        else:
            opts = [o for o in (item.get('options') or []) if isinstance(o, dict) and o.get('is_correct')]
            if len(opts) != 1 or str(opts[0].get('text', '')).strip().lower() not in ('true', 'false'):
                return None
            truth = str(opts[0]['text']).strip().lower() == 'true'
        return {
            'question_type': qtype,
            'question_text': text,
            'options': [{'text': 'True', 'is_correct': truth}, {'text': 'False', 'is_correct': not truth}],
            'correct_answer': 'True' if truth else 'False',
            'explanation': explanation,
        }

    if not answer:
        return None
    return {
        'question_type': qtype,
        'question_text': text,
        'options': [],
        'correct_answer': answer,
        'explanation': explanation,
    }
