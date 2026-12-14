"""Duplicate detection for exam bank questions.

* Exact: SHA-256 of the normalised stem + sorted normalised option texts.
  The same question with options in another order, different spacing,
  punctuation, case or numbering is the same hash.
* Near: difflib ratio >= NEAR_THRESHOLD between normalised stems of
  questions in the same exam type and subject, pre-filtered by shared word
  shingles so the comparison stays cheap on a large bank.
"""
import hashlib
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Iterable, Optional

from django.db.models import Q

from ..models import ExamQuestion

NEAR_THRESHOLD = 0.9
NEAR_CANDIDATE_CAP = 400

_LEAD_NUM = re.compile(r'^\s*(?:q(?:uestion)?\s*)?\d{1,3}\s*[.):-]\s*', re.I)
_LEAD_LETTER = re.compile(r'^\s*\(?[a-e]\)?\s*[.)]\s*', re.I)
_NON_WORD = re.compile(r'[^\w\s²³√π%]+', re.U)
_SPACES = re.compile(r'\s+')


def normalize(text: str, *, option: bool = False) -> str:
    t = unicodedata.normalize('NFKC', str(text or '')).lower()
    t = (_LEAD_LETTER if option else _LEAD_NUM).sub('', t)
    t = _NON_WORD.sub(' ', t)
    return _SPACES.sub(' ', t).strip()


def content_hash(stem: str, options: Optional[Iterable] = None) -> str:
    opts = sorted(normalize(o.get('text', '') if isinstance(o, dict) else o, option=True)
                  for o in (options or []))
    payload = normalize(stem) + '\x1f' + '\x1e'.join(opts)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _shingles(text: str):
    words = text.split()
    return {' '.join(words[i:i + 3]) for i in range(max(1, len(words) - 2))}


def scope_q(organization_id) -> Q:
    """Rows a question in this scope must not duplicate: national rows plus
    the same organisation's rows (an org's copy of a national item is a dup)."""
    q = Q(organization__isnull=True)
    if organization_id:
        q |= Q(organization_id=organization_id)
    return q


def find_exact(chash: str, organization_id, exclude_id=None) -> Optional[ExamQuestion]:
    qs = ExamQuestion.objects.filter(scope_q(organization_id), content_hash=chash)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    return qs.exclude(status=ExamQuestion.STATUS_REJECTED).first()


def _option_set(options) -> set:
    # Case kept: stress items ('HU-mi-li-ty' / 'hu-MI-li-ty') differ only in capitals.
    return {' '.join(str((o.get('text', '') if isinstance(o, dict) else o) or '').split())
            for o in (options or [])} - {''}


def options_differ(a, b) -> bool:
    """Same stem, different question: both have options and they share less
    than half of the smaller set. WAEC objective papers reuse one stem for a
    whole run of items ("Choose the word that has the same vowel sound as…")
    where only the options change."""
    sa, sb = _option_set(a), _option_set(b)
    if len(sa) < 2 or len(sb) < 2:
        return False
    return len(sa & sb) / min(len(sa), len(sb)) < OPTION_OVERLAP_MIN


OPTION_OVERLAP_MIN = 0.5


def find_near(stem: str, exam_type: str, subject: str, organization_id,
              exclude_id=None, options=None) -> Optional[ExamQuestion]:
    """Most similar earlier question (ratio >= NEAR_THRESHOLD), or None.
    With `options`, a candidate whose options are clearly different is not a
    duplicate even when the stem matches."""
    target = normalize(stem)
    if len(target) < 12:
        return None
    sh = _shingles(target)
    qs = (ExamQuestion.objects.filter(scope_q(organization_id), exam_type=exam_type, subject=subject)
          .exclude(status=ExamQuestion.STATUS_REJECTED).only('id', 'stem', 'options'))
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    # Cheap pre-filter: same opening word narrows the set before difflib.
    first = target.split()[0]
    qs = qs.filter(stem__icontains=first)[:NEAR_CANDIDATE_CAP]
    best, best_ratio = None, 0.0
    for cand in qs:
        other = normalize(cand.stem)
        if not sh & _shingles(other):
            continue
        ratio = SequenceMatcher(None, target, other).ratio()
        if ratio > best_ratio and options is not None and options_differ(options, cand.options):
            continue
        if ratio > best_ratio:
            best, best_ratio = cand, ratio
    return best if best_ratio >= NEAR_THRESHOLD else None
