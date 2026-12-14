"""Rule-based categorisation of exam papers and questions.

Deterministic and offline: exam type, year and subject come from the paper's
header text and file name; topic/subtopic from the keyword taxonomy in
data/exam_taxonomy.json. Each guess carries a confidence (0–1) that the
review page shows, so a reviewer knows which categories to check first.
"""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Tuple

from ..models import EXAM_BECE, EXAM_NPSE, EXAM_WASSCE, ExamQuestion

_TAXONOMY_FILE = Path(__file__).resolve().parent.parent / 'data' / 'exam_taxonomy.json'

_EXAM_PATTERNS = [
    (EXAM_WASSCE, re.compile(r'\b(wassce|waec|ssce|senior school certificate|sss\s*3)\b', re.I)),
    (EXAM_BECE, re.compile(r'\b(bece|basic education certificate|jss\s*3|junior secondary)\b', re.I)),
    (EXAM_NPSE, re.compile(r'\b(npse|national primary school|class\s*6|primary\s*6)\b', re.I)),
]
_YEAR_RE = re.compile(r'(?<!\d)(19[89]\d|20[0-4]\d)(?!\d)')


@lru_cache(maxsize=1)
def taxonomy() -> Dict:
    raw = json.loads(_TAXONOMY_FILE.read_text(encoding='utf-8'))
    return {k: v for k, v in raw.items() if not k.startswith('_')}


def _kw_regex(word: str):
    # Whole-word match (a neighbouring letter blocks it, a digit such as the
    # subscript in "log₁₀" does not); symbols such as "√" or "x²" match as
    # plain substrings.
    if re.fullmatch(r"[\w\s'-]+", word):
        return re.compile(r'(?<![^\W\d_])' + re.escape(word) + r'(?![^\W\d_])', re.I)
    return re.compile(re.escape(word), re.I)


def _nfkc(text: str) -> str:
    return unicodedata.normalize('NFKC', text or '')


@lru_cache(maxsize=4096)
def _compiled(word: str):
    return _kw_regex(_nfkc(word))


def _hits(text: str, words) -> int:
    text = _nfkc(text)
    return sum(1 for w in words if _compiled(w).search(text))


def detect_exam_type(text: str) -> Tuple[str, float]:
    head = (text or '')[:4000]
    scores = [(code, len(rx.findall(head))) for code, rx in _EXAM_PATTERNS]
    code, n = max(scores, key=lambda s: s[1])
    if not n:
        return '', 0.0
    total = sum(s[1] for s in scores)
    return code, round(n / total, 2)


def detect_year(text: str) -> Optional[int]:
    """The most frequent plausible year in the header (first 3000 chars)."""
    years = _YEAR_RE.findall((text or '')[:3000])
    if not years:
        return None
    counts = {}
    for y in years:
        counts[y] = counts.get(y, 0) + 1
    return int(max(counts, key=lambda y: (counts[y], y)))


def canonical_subject(name: str) -> str:
    """Map a free-text subject to the taxonomy's spelling, else title-case it."""
    clean = (name or '').strip()
    if not clean:
        return ''
    low = clean.lower()
    for subject, spec in taxonomy().items():
        if low == subject.lower() or low in spec.get('aliases', []):
            return subject
    return clean.title()[:100]


def detect_subject(text: str) -> Tuple[str, float]:
    head = (text or '')[:3000]
    best, best_len = '', 0
    for subject, spec in taxonomy().items():
        for alias in [subject.lower()] + spec.get('aliases', []):
            # Longest matching alias wins ("literature in english" over "english").
            if len(alias) > best_len and _compiled(alias).search(head):
                best, best_len = subject, len(alias)
    return (best, 0.8) if best else ('', 0.0)


def detect_paper_meta(text: str, filename: str = '') -> Dict:
    blob = f'{filename}\n{text or ""}'
    exam_type, exam_conf = detect_exam_type(blob)
    subject, subj_conf = detect_subject(blob)
    return {
        'exam_type': exam_type, 'exam_confidence': exam_conf,
        'subject': subject, 'subject_confidence': subj_conf,
        'year': detect_year(blob),
    }


def categorize(stem: str, options=None, subject: str = '') -> Dict:
    """Topic + subtopic for one question within its subject.

    Returns {'topic', 'subtopic', 'confidence'}; an empty topic means no
    keyword matched and a reviewer should set it.
    """
    spec = taxonomy().get(canonical_subject(subject))
    if not spec:
        return {'topic': '', 'subtopic': '', 'confidence': 0.0}
    text = ' '.join([stem or ''] + [str(o.get('text', '')) if isinstance(o, dict) else str(o)
                                     for o in (options or [])])
    scored = []
    for topic, tspec in spec['topics'].items():
        n = _hits(text, tspec.get('kw', []))
        sub_best, sub_n = '', 0
        for sub, words in (tspec.get('sub') or {}).items():
            k = _hits(text, words)
            if k > sub_n:
                sub_best, sub_n = sub, k
        if n or sub_n:
            scored.append((n + sub_n, topic, sub_best))
    if not scored:
        return {'topic': '', 'subtopic': '', 'confidence': 0.0}
    scored.sort(key=lambda s: -s[0])
    top_score, topic, sub = scored[0]
    runner_up = scored[1][0] if len(scored) > 1 else 0
    confidence = min(1.0, 0.4 + 0.15 * top_score) * (1.0 if top_score > runner_up else 0.6)
    return {'topic': topic, 'subtopic': sub, 'confidence': round(confidence, 2)}


_STRUCTURED_RE = re.compile(r'(^|\s)\((?:a|b|i|ii)\)\s|\b(explain|describe|discuss|state and explain|'
                            r'outline|show that|prove|calculate the|draw|write an essay|account for)\b', re.I)
_TF_RE = re.compile(r'\btrue or false\b', re.I)


def detect_question_type(stem: str, options) -> str:
    texts = [str(o.get('text', '')).strip().lower() for o in (options or []) if isinstance(o, dict)]
    if len(texts) == 2 and set(texts) == {'true', 'false'}:
        return ExamQuestion.TYPE_TRUE_FALSE
    if len(texts) >= 2:
        return ExamQuestion.TYPE_MCQ
    if _TF_RE.search(stem or ''):
        return ExamQuestion.TYPE_TRUE_FALSE
    if _STRUCTURED_RE.search(stem or '') or len(stem or '') > 280:
        return ExamQuestion.TYPE_STRUCTURED
    return ExamQuestion.TYPE_SHORT


def estimate_difficulty(stem: str, question_type: str) -> str:
    """Crude prior until students have answered it: long or multi-step items
    are harder; the review page lets a teacher override it."""
    n = len(stem or '')
    if question_type == ExamQuestion.TYPE_STRUCTURED or n > 240:
        return 'hard'
    if n < 70:
        return 'easy'
    return 'medium'
