"""Server-side exam sittings (ExamSession): practice sets and standard exams.

Rules (docs/exam_bank.md "Exam sessions"):

* start(user, spec, mode) freezes the question list in `session.items` from
  the existing builders: `get_simulator_questions` for practice sets and
  mocks, or -- for kind='paper' -- the published questions of one past paper
  (one ExamPaper, or one year + paper label) in question-number order.
  Publishing or editing in the bank later never changes a started paper.
* Who may start is entitlements.decide()/consume() only (same transaction).
* Signed-in students are still held to levels.allowed_exam_types
  ('tier_not_for_level').
* Time is the server's. A standard exam gets `deadline_at` at start;
  answers are refused after deadline + `grace_seconds` ('time_up') and an
  active exam past that point is submitted with reason 'time_up' -- lazily
  on any read (get_owned / save_answers) and by expire_due() from the beat
  sweep. A client's elapsed time or timed-out flag is never used.
* One active standard exam per signed-in candidate: starting another
  returns the one already running (resumed=True).
* state() never contains an answer key or explanation for an active
  standard exam. Practice sittings show the key only for questions already
  answered (instant feedback). After submission everything is shown.
* submit() is idempotent and scores from the frozen items. For signed-in
  users it writes ExamPracticeAttempt + ExamAttemptItem exactly as
  practice.record_attempt does, so reports and /exams/progress/ keep working.
* Only `answer_status='verified'` keys are called verified (practice.answer_basis).
* kind='written' (a theory / practical paper of a full exam, started by
  start_linked) is handled by services/written.py: structured parts instead
  of options, autosaved text and photos, and submit() hands over to
  written.submit_written (no score, grade or ExamPracticeAttempt; marking
  follows).

Security hardening (2026-11-13, docs/exam_bank.md):

* Practice answers are final once their key is shown: save_answers refuses
  to change an answered practice question ('answer_locked', 409).
* Mocks are exam-only ('mock_exam_only'): practising one would reveal its key.
* Every sitting gets its own server-random option order (stored in the
  frozen items as `option_order`), so a key memorised from one sitting is
  no use in the next; scoring follows the correct option, not its position.
* A client `seed` is honoured only in practice mode; exam mode draws its own.
* With `paper_id` the paper's own exam type / subject / year / label are the
  spec (pin_spec), so a request cannot claim another year to pass a policy.
* At most MAX_ACTIVE_PRACTICE active practice sittings per user; older ones
  become 'abandoned'.
"""
import logging
import random
import re
import secrets
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import (EXAM_TYPES, ExamAttemptItem, ExamMock, ExamPracticeAttempt, ExamQuestion,
                      ExamSession)
from . import durations, entitlements
from .practice import _grade_letter, _origin_tag, answer_basis, min_answers, student_scope_q

logger = logging.getLogger(__name__)

MODES = (ExamSession.MODE_PRACTICE, ExamSession.MODE_EXAM)
KINDS = (ExamSession.KIND_SET, ExamSession.KIND_PAPER, ExamSession.KIND_MOCK, ExamSession.KIND_REVIEW)
MAX_PAPER_ITEMS = 150
PRACTICE_IDLE_DAYS = 30
MAX_ACTIVE_PRACTICE = 20
# Options that refer to each other keep their printed order.
_KEEP_ORDER_RE = re.compile(r'\b(all|none|both|neither)\s+of\s+(the\s+)?(above|these|them)\b'
                            r'|\b[a-e]\s*(and|&|or)\s*[a-e]\b|^\s*(true|false)\s*$', re.I)
_sysrand = random.SystemRandom()


def _now():
    """Single clock for this module (tests monkeypatch it)."""
    return timezone.now()


class SessionError(Exception):
    def __init__(self, code, http=400):
        super().__init__(code)
        self.code = code
        self.http = http


@dataclass
class SessionSpec:
    exam_type: str
    subject: str
    kind: str = ExamSession.KIND_SET
    count: int = 20
    topic: str = ''
    year: Optional[int] = None
    difficulty: str = ''
    source: str = 'all'
    paper_label: str = ''
    paper_id: Optional[str] = None
    mock_id: Optional[str] = None
    seed: Optional[int] = None


def _uuid_or_none(v):
    import uuid
    try:
        return str(uuid.UUID(str(v))) if v else None
    except (TypeError, ValueError, AttributeError):
        return None


def parse_spec(data) -> SessionSpec:
    """Request body -> SessionSpec. Unknown filter values are dropped."""
    from .simulator import MAX_COUNT
    data = data if isinstance(data, dict) or hasattr(data, 'get') else {}
    kind = str(data.get('kind') or ExamSession.KIND_SET).lower()
    if kind not in KINDS:
        raise SessionError('invalid_kind')
    mock_id = _uuid_or_none(data.get('mock_id'))
    if kind == ExamSession.KIND_MOCK:
        if not mock_id:
            raise SessionError('invalid_paper')
        return SessionSpec(exam_type='', subject='', kind=kind, mock_id=mock_id)
    exam_type = str(data.get('exam_type') or data.get('tier') or '').upper()
    if exam_type not in EXAM_TYPES:
        raise SessionError('invalid_tier')
    subject = str(data.get('subject') or '').strip()[:100]
    if not subject:
        raise SessionError('exam_type_and_subject_required')
    try:
        count = int(data.get('count') or 20)
    except (TypeError, ValueError):
        count = 20
    count = max(1, min(count, MAX_COUNT))
    try:
        year = int(data.get('year')) if data.get('year') not in (None, '') else None
    except (TypeError, ValueError):
        year = None
    if year is not None and not 1950 <= year <= 2100:
        year = None
    difficulty = str(data.get('difficulty') or '').lower()
    difficulty = difficulty if difficulty in ('easy', 'medium', 'hard') else ''
    source = str(data.get('source') or 'all').lower()
    source = source if source in ('all', 'past', 'ai') else 'all'
    seed = None
    if data.get('seed') not in (None, ''):
        try:
            seed = int(str(data.get('seed')), 16) & 0xFFFFFFFF
        except (TypeError, ValueError):
            seed = None
    spec = SessionSpec(exam_type=exam_type, subject=subject, kind=kind, count=count,
                       topic=str(data.get('topic') or '').strip()[:150], year=year, difficulty=difficulty,
                       source=source, paper_label=str(data.get('paper_label') or '').strip()[:100],
                       paper_id=_uuid_or_none(data.get('paper_id')), seed=seed)
    if kind == ExamSession.KIND_PAPER and not spec.paper_id and spec.year is None:
        raise SessionError('invalid_paper')
    if kind == ExamSession.KIND_REVIEW:
        # Only exam type, subject and count matter: the due cards are the paper.
        spec = SessionSpec(exam_type=exam_type, subject=subject, kind=kind, count=count, seed=seed)
    return spec


# ── Building the frozen item list ──────────────────────────────────────

def _valid_options(raw) -> Optional[Tuple[List[str], int]]:
    opts = [o for o in (raw or []) if isinstance(o, dict) and str(o.get('text', '')).strip()]
    if len(opts) < 2 or sum(bool(o.get('is_correct')) for o in opts) != 1:
        return None
    return [str(o['text']) for o in opts], next(i for i, o in enumerate(opts) if o.get('is_correct'))


def _bank_item(q: ExamQuestion) -> Optional[Dict]:
    valid = _valid_options(q.options)
    if valid is None:
        return None
    texts, correct = valid
    return {
        'key': f'xb-{q.id}', 'question_id': str(q.id), 'question': q.stem, 'options': texts,
        'correct_index': correct, 'explanation': q.explanation or '', 'topic': q.topic or 'General',
        'origin': _origin_tag(q), 'bank_origin': q.origin, 'answer_source': q.answer_source,
        'answer_status': q.answer_status, 'diagram': q.student_diagram_url,
        'instructions': (q.instructions or '')[:400], 'year': q.year, 'source_label': q.source_label,
        'number': q.question_number,
    }


def _paper_items(user, exam_type, subject, *, paper_id=None, year=None, paper_label='') -> List[Dict]:
    qs = ExamQuestion.objects.filter(student_scope_q(user), status=ExamQuestion.STATUS_PUBLISHED,
                                     exam_type=exam_type, question_type__in=ExamQuestion.AUTO_MARKED)
    if subject:
        qs = qs.filter(subject__iexact=subject)
    if paper_id:
        qs = qs.filter(paper_id=paper_id)
    else:
        qs = qs.filter(year=year, paper_label__iexact=paper_label or '')
    rows = qs.select_related('diagram').order_by(F('question_number').asc(nulls_last=True), 'created_at', 'id')
    items = []
    for q in rows[:MAX_PAPER_ITEMS]:
        it = _bank_item(q)
        if it:
            items.append(it)
    return items


def _set_items(user, exam_type, subject, *, count, seed, topic='', year=None, difficulty='',
               source='all') -> List[Dict]:
    from .simulator import get_simulator_questions
    paper = get_simulator_questions(exam_tier=exam_type, subject=subject, count=count, seed=seed, user=user,
                                    topic=topic, year=year, difficulty=difficulty, source=source)
    bank_ids = [q['id'][3:] for q in paper if str(q.get('id', '')).startswith('xb-')]
    meta = {str(r['id']): r for r in ExamQuestion.objects.filter(id__in=bank_ids)
            .values('id', 'origin', 'answer_source', 'answer_status', 'question_number')}
    items = []
    for q in paper:
        valid = _valid_options(q.get('options'))
        if valid is None:
            continue
        texts, correct = valid
        key = str(q['id'])[:100]
        m = meta.get(key[3:]) if key.startswith('xb-') else None
        items.append({
            'key': key, 'question_id': key[3:] if m else None, 'question': str(q.get('question') or ''),
            'options': texts, 'correct_index': correct, 'explanation': str(q.get('explanation') or ''),
            'topic': str(q.get('strand') or 'General')[:150], 'origin': str(q.get('source') or 'national')[:16],
            'bank_origin': m['origin'] if m else '', 'answer_source': m['answer_source'] if m else '',
            'answer_status': m['answer_status'] if m else '', 'diagram': q.get('diagram') or '',
            'instructions': str(q.get('instructions') or '')[:400], 'year': q.get('year'),
            'source_label': q.get('source_label') or '', 'number': m['question_number'] if m else None,
        })
    return items


def _mock_for(user, mock_id) -> ExamMock:
    from apps.accounts.permissions import is_platform_staff
    mock = ExamMock.objects.filter(pk=mock_id, is_active=True).select_related('duration').first()
    if mock is None:
        raise SessionError('not_found', 404)
    now = _now()
    if (mock.opens_at and now < mock.opens_at) or (mock.closes_at and now > mock.closes_at):
        raise SessionError('mock_closed', 409)
    if user is None:
        # Visitors: only public, platform-level mocks that are not tied to a group.
        if not mock.public or mock.organization_id or mock.target_group_id:
            raise SessionError('not_found', 404)
        return mock
    if is_platform_staff(user):
        return mock
    if mock.organization_id and mock.organization_id != getattr(user, 'organization_id', None):
        raise SessionError('not_found', 404)
    if mock.target_group_id:
        from apps.accounts.models import GroupMember
        in_group = GroupMember.objects.filter(group_id=mock.target_group_id, user=user, is_active=True).exists()
        if not in_group and not user.has_role_or_above('teacher'):
            raise SessionError('not_found', 404)
    return mock


def shuffle_options(items, rng=None) -> None:
    """Give each frozen item its own option order (in place). `option_order[i]`
    is the original index of the option now shown at i; `correct_index` follows
    the correct option. Items whose options name each other ('all of the
    above', 'A and B', True/False) keep their printed order."""
    rng = rng or _sysrand
    for it in items:
        opts = list(it.get('options') or [])
        order = list(range(len(opts)))
        if len(opts) > 1 and not any(_KEEP_ORDER_RE.search(str(o)) for o in opts):
            rng.shuffle(order)
        it['options'] = [opts[i] for i in order]
        it['correct_index'] = order.index(it['correct_index'])
        it['option_order'] = order


def pin_spec(user, spec: SessionSpec) -> SessionSpec:
    """A past paper named by `paper_id` is described by the paper itself: its
    exam type, subject, year and label replace whatever the request said
    (they decide entitlements, e.g. an institution policy's years). A paper
    the viewer cannot see is 'not_found'."""
    if spec.kind not in (ExamSession.KIND_PAPER, ExamSession.KIND_WRITTEN) or not spec.paper_id:
        return spec
    from ..models import ExamPaper
    paper = ExamPaper.objects.filter(student_scope_q(user), pk=spec.paper_id).first()
    if paper is None:
        raise SessionError('not_found', 404)
    year = paper.year
    if year is None:
        years = set(ExamQuestion.objects.filter(paper=paper, status=ExamQuestion.STATUS_PUBLISHED)
                    .exclude(year__isnull=True).values_list('year', flat=True).distinct()[:2])
        year = next(iter(years)) if len(years) == 1 else None
    exam_type = paper.exam_type if paper.exam_type in EXAM_TYPES else spec.exam_type
    return replace(spec, exam_type=exam_type, subject=paper.subject or spec.subject, year=year,
                   paper_label=paper.paper_label or spec.paper_label)


def _build_written(spec: SessionSpec):
    """A written paper of a full exam (services/written.py): its structured
    parts, no option shuffling, the paper's section rules frozen in filters."""
    from ..models import ExamPaper
    from . import written
    paper = ExamPaper.objects.filter(pk=spec.paper_id).first() if spec.paper_id else None
    if paper is None:
        raise SessionError('not_found', 404)
    items = written.items_for(paper)
    if not items:
        raise SessionError('empty_paper')
    label = paper.paper_label or spec.paper_label
    year = paper.year or spec.year
    dur = durations.resolve(spec.exam_type, spec.subject, label, len(items), whole_paper=True)
    title = ' '.join(str(p) for p in (spec.exam_type, spec.subject, year or '', label) if p)
    filters = {'title': title[:200], 'section_rules': written.paper_rules(paper, items)}
    fields = dict(kind=ExamSession.KIND_WRITTEN, exam_type=spec.exam_type, subject=spec.subject, year=year,
                  paper_label=label or '', paper_id=paper.pk, mock=None, filters=filters, seed='')
    return items, fields, dur


def _build(user, spec: SessionSpec, mode: Optional[str] = None):
    """-> (items, fields for ExamSession, Duration)."""
    if spec.kind == ExamSession.KIND_WRITTEN:
        return _build_written(spec)
    mock = None
    if spec.kind == ExamSession.KIND_MOCK:
        mock = _mock_for(user, spec.mock_id)
        spec = SessionSpec(exam_type=mock.exam_type, subject=mock.subject, kind=ExamSession.KIND_MOCK,
                           count=mock.question_count, year=mock.year, paper_label=mock.paper_label,
                           paper_id=str(mock.paper_id) if mock.paper_id else None, mock_id=str(mock.pk))
    whole = spec.kind == ExamSession.KIND_PAPER or (mock is not None and mock.paper_id)
    # A client seed is honoured only in practice mode (reload-safe study sets);
    # a standard exam always draws its own, so a practice set can't be
    # replayed as the exam.
    seed = spec.seed if (spec.seed is not None and mode == ExamSession.MODE_PRACTICE) \
        else secrets.randbelow(1 << 32)
    if spec.kind == ExamSession.KIND_REVIEW:
        from .review import review_items
        items = review_items(user, spec.exam_type, spec.subject, spec.count) if user is not None else []
        seed_text = ''
    elif whole:
        items = _paper_items(user, spec.exam_type, spec.subject, paper_id=spec.paper_id, year=spec.year,
                             paper_label=spec.paper_label)
        seed_text = ''
    else:
        items = _set_items(user, spec.exam_type, spec.subject, count=spec.count, seed=seed, topic=spec.topic,
                           year=spec.year, difficulty=spec.difficulty, source=spec.source)
        seed_text = f'{seed:08x}'
    if not items:
        raise SessionError('nothing_due' if spec.kind == ExamSession.KIND_REVIEW else 'empty_paper')
    shuffle_options(items)

    paper_id, year, label = None, spec.year, spec.paper_label
    if whole:
        rows = set(ExamQuestion.objects.filter(id__in=[i['question_id'] for i in items])
                   .values_list('paper_id', 'year', 'paper_label'))
        if len({r[0] for r in rows}) == 1:
            paper_id = next(iter(rows))[0]
        if rows:
            year = year or next(iter(rows))[1]
            label = label or next(iter(rows))[2]
    dur = None
    if mock is not None and mock.duration_id:
        dur = durations.from_row(mock.duration, len(items), whole_paper=bool(whole))
    if dur is None:
        dur = durations.resolve(spec.exam_type, spec.subject, label, len(items), whole_paper=bool(whole))
    if mock is not None:
        title = mock.title
    elif spec.kind == ExamSession.KIND_REVIEW:
        title = _('Review: %(exam)s %(subject)s') % {'exam': spec.exam_type, 'subject': spec.subject}
    elif whole:
        title = ' '.join(str(p) for p in (spec.exam_type, spec.subject, year or '', label) if p)
    else:
        title = f'{spec.exam_type} {spec.subject}'
    filters = {k: v for k, v in (('topic', spec.topic), ('year', spec.year or ''),
                                 ('difficulty', spec.difficulty),
                                 ('source', '' if spec.source == 'all' else spec.source)) if v}
    filters['title'] = title[:200]
    if spec.kind == ExamSession.KIND_REVIEW:
        filters['review'] = 1   # copied onto the attempt: review.ingest_attempt promotes on a right answer
    fields = dict(kind=spec.kind, exam_type=spec.exam_type, subject=spec.subject, year=year,
                  paper_label=label or '', paper_id=paper_id, mock=mock,
                  filters=filters, seed=seed_text)
    return items, fields, dur


def preview(user, spec: SessionSpec) -> Dict:
    """What `start` would give this spec, without creating anything: the same
    `_build` (so the preview and the real sitting can never disagree)."""
    items, _fields, dur = _build(user, pin_spec(user, spec))
    return {'duration_seconds': dur.seconds, 'minutes': dur.minutes, 'duration_basis': dur.basis,
            'duration_label': dur.label, 'is_complete_paper': dur.is_complete_paper,
            'question_count': len(items)}


# ── Start / read / answer / submit ─────────────────────────────────────

def _grace():
    from apps.core import runtime_config
    return int(runtime_config.exams()['grace_seconds'])


def _past_grace(s: ExamSession, now=None) -> bool:
    return bool(s.mode == ExamSession.MODE_EXAM and s.deadline_at
                and (now or _now()) > s.deadline_at + timedelta(seconds=_grace()))


def expire_if_due(s: ExamSession, request=None) -> ExamSession:
    """Lazy deadline: an active exam past deadline + grace is submitted now."""
    if s.status == ExamSession.STATUS_ACTIVE and _past_grace(s):
        s, _created = submit(s, ExamSession.REASON_TIME_UP, request=request)
    return s


def active_exam_for(user=None, *, visitor=None) -> Optional[ExamSession]:
    """The running standard exam of a user (or, with visitor=, of a visitor)."""
    if user is not None:
        qs = ExamSession.objects.filter(user=user)
    elif visitor is not None:
        qs = ExamSession.objects.filter(visitor=visitor, user__isnull=True)
    else:
        return None
    s = qs.filter(mode=ExamSession.MODE_EXAM, status=ExamSession.STATUS_ACTIVE).first()
    if s is None:
        return None
    s = expire_if_due(s)
    return s if s.status == ExamSession.STATUS_ACTIVE else None


def start(user, spec: SessionSpec, mode: str, *, visitor=None, request=None) -> Tuple[ExamSession, bool]:
    """Start a sitting. Returns (session, resumed)."""
    from apps.accounts.levels import allowed_exam_types
    if mode not in MODES:
        raise SessionError('invalid_mode')
    if spec.kind == ExamSession.KIND_MOCK and mode == ExamSession.MODE_PRACTICE:
        raise SessionError('mock_exam_only')   # practice would reveal the mock's key
    if spec.kind == ExamSession.KIND_REVIEW and mode != ExamSession.MODE_PRACTICE:
        raise SessionError('review_practice_only')
    signed_in = bool(user is not None and getattr(user, 'is_authenticated', False))
    if signed_in:
        visitor = None          # a signed-in user always acts as themselves
    spec = pin_spec(user if signed_in else None, spec)
    allowed = allowed_exam_types(user) if signed_in else EXAM_TYPES
    if spec.kind != ExamSession.KIND_MOCK and spec.exam_type not in allowed:
        raise SessionError('tier_not_for_level', 403)
    owner = dict(user=user) if signed_in else dict(visitor=visitor)
    # A running standard exam is resumed before any entitlement check: it was
    # paid for (free allowance, grant, policy) when it started.
    if mode == ExamSession.MODE_EXAM and (signed_in or visitor is not None):
        running = active_exam_for(**owner)
        if running is not None:
            return running, True
    # Guest accounts: GUEST_DAILY_LIMIT new sittings a day (services/guest_quota.py).
    # Resuming a running exam (above) never counts.
    if signed_in:
        from . import guest_quota
        if guest_quota.applies_to(user) and not guest_quota.user_may_start(user):
            raise SessionError('guest_daily_limit', 429)
    decision = entitlements.decide(user if signed_in else None, visitor, spec, mode)
    if not decision.allowed:
        raise SessionError(decision.reason_code or 'forbidden', 403)

    items, fields, dur = _build(user if signed_in else None, spec, mode)
    if fields['exam_type'] not in allowed:
        raise SessionError('tier_not_for_level', 403)   # a mock of another exam type
    exam = mode == ExamSession.MODE_EXAM
    try:
        with transaction.atomic():
            s = _create_session(user if signed_in else None, None if signed_in else visitor, mode, items, fields,
                                dur, entitlement_source=decision.source, request=request)
            entitlements.consume(decision, s)
            if not exam and signed_in:
                _cap_active_practice(user)
    except IntegrityError:
        running = active_exam_for(**owner) if (signed_in or visitor is not None) else None
        if running is not None:
            return running, True
        raise
    return s, False


def _create_session(user, visitor, mode, items, fields, dur, *, entitlement_source, request=None,
                    **extra) -> ExamSession:
    """Save a new active sitting from `_build`'s output (the caller holds the
    transaction and charges the entitlement)."""
    now = _now()
    return ExamSession.objects.create(
        user=user, visitor=visitor, mode=mode, items=items, answers={},
        is_complete_paper=dur.is_complete_paper, duration_seconds=dur.seconds, duration_basis=dur.basis,
        duration_label=dur.label[:255], started_at=now,
        deadline_at=now + timedelta(seconds=dur.seconds) if mode == ExamSession.MODE_EXAM else None,
        status=ExamSession.STATUS_ACTIVE, entitlement_source=entitlement_source,
        organization_id=getattr(user, 'organization_id', None) if user is not None else None,
        client_ip_hash=_ip_hash(request), **fields, **extra)


def start_linked(user, paper, *, attempt, position, kind, decision=None, request=None) -> ExamSession:
    """A standard-exam sitting of one paper of a full exam, linked to `attempt`.

    Charges `decision` (entitlements.consume) only when one is given: paper 1
    of a full exam is the one paid sitting, later papers ride on it. The
    caller checks who may sit; the paper must still be visible to `user`.
    Raises IntegrityError when `user` already has an active standard exam."""
    if kind not in (ExamSession.KIND_PAPER, ExamSession.KIND_WRITTEN):
        raise SessionError('invalid_kind')
    spec = pin_spec(user, SessionSpec(exam_type=paper.exam_type, subject=paper.subject,
                                      kind=kind, paper_id=str(paper.pk)))
    items, fields, dur = _build(user, spec, ExamSession.MODE_EXAM)
    source = decision.source if decision is not None else attempt.entitlement_source
    with transaction.atomic():
        s = _create_session(user, None, ExamSession.MODE_EXAM, items, fields, dur, entitlement_source=source,
                            request=request, full_exam_attempt=attempt, position=position)
        if kind == ExamSession.KIND_WRITTEN:
            from . import written
            written.ensure_answers(s)   # rows + marking snapshots, frozen at start
        if decision is not None:
            entitlements.consume(decision, s)
    return s


def _cap_active_practice(user) -> None:
    """Keep at most MAX_ACTIVE_PRACTICE active practice sittings per user: the
    oldest beyond that become 'abandoned' (no result is written for them)."""
    extra = list(ExamSession.objects.filter(user=user, mode=ExamSession.MODE_PRACTICE,
                                            status=ExamSession.STATUS_ACTIVE)
                 .order_by('-started_at', '-created_at').values_list('pk', flat=True)[MAX_ACTIVE_PRACTICE:])
    if extra:
        ExamSession.objects.filter(pk__in=extra).update(status=ExamSession.STATUS_ABANDONED)


def _ip_hash(request) -> str:
    if request is None:
        return ''
    from .visitors import ip_hash
    return ip_hash(request)


def owned_qs(user=None, visitor=None):
    """Sessions the caller owns: a signed-in user's, else a verified visitor's."""
    if user is not None and getattr(user, 'is_authenticated', False):
        return ExamSession.objects.filter(user=user)
    if visitor is not None:
        return ExamSession.objects.filter(visitor=visitor, user__isnull=True)
    return ExamSession.objects.none()


def get_owned(user, session_id, request=None, *, visitor=None) -> ExamSession:
    """The caller's session (404 for anyone else's), with the lazy deadline applied.
    A visitor (not signed in) reaches only sessions whose `visitor` is theirs."""
    sid = _uuid_or_none(session_id)
    if not sid:
        raise SessionError('not_found', 404)
    s = owned_qs(user, visitor).filter(pk=sid).first()
    if s is None:
        raise SessionError('not_found', 404)
    return expire_if_due(s, request=request)


def _basis(item) -> str:
    if item.get('bank_origin'):
        q = SimpleNamespace(origin=item['bank_origin'], answer_source=item.get('answer_source', ''),
                            answer_status=item.get('answer_status', ''),
                            is_authentic=item['bank_origin'] in ExamQuestion.AUTHENTIC_ORIGINS)
        return answer_basis(q)
    origin = item.get('origin')
    if origin == 'generated':
        return _('Generated practice question (not from a past paper).')
    if origin == 'school':
        return _("Practice question from your school's question bank.")
    return _('Practice question from the built-in national set (not from a past paper).')


def is_session_enrolled_or_paid(s: ExamSession) -> bool:
    """True if sitting owner holds a PassMark subscription, paid pack, access code, or school membership."""
    if not s.user_id:
        return False
    if s.entitlement_source in ('institution', 'payment', 'code', 'purchase', 'grant', 'staff'):
        return True
    u = s.user
    if not u:
        return False
    if getattr(u, 'is_superuser', False) or getattr(u, 'is_staff', False):
        return True
    if getattr(u, 'organization_id', None) is not None:
        return True
    try:
        from apps.billing.models import ExamOrder
        if ExamOrder.objects.filter(user=u, status=ExamOrder.STATUS_PAID).exists():
            return True
    except Exception:
        pass
    return False


def _attach_paper_ids(s: ExamSession, out_items: List[Dict]) -> None:
    """Closed sittings only: the original paper each question came from, when
    the candidate may view it (services/paper_viewer.py; rights confirmed)."""
    from .paper_viewer import viewable_ids
    qid_by_key = {it['key']: it.get('question_id') for it in s.items or [] if it.get('question_id')}
    if not qid_by_key:
        return
    paper_by_q = {str(q): str(p) for q, p in ExamQuestion.objects.filter(pk__in=set(qid_by_key.values()))
                  .exclude(paper__isnull=True).values_list('pk', 'paper_id')}
    allowed = viewable_ids(s.user, paper_by_q.values())
    for d in out_items:
        pid = paper_by_q.get(str(qid_by_key.get(d['key'])))
        d['paper_id'] = pid if pid in allowed else None


def _candidate(s: ExamSession) -> Tuple[str, str, str]:
    """(name, contact, contact kind) of the sitting's owner."""
    if s.visitor_id and s.visitor:
        return s.visitor.full_name or '', s.visitor.contact_masked or '', s.visitor.contact_kind or ''
    if s.user_id and s.user:
        u = s.user
        return (u.get_full_name() or u.username or '', u.phone or u.email or '',
                'phone' if u.phone else ('email' if u.email else ''))
    return '', '', ''


def _written_state(s: ExamSession, now, closed: bool) -> Dict:
    """state() of a written sitting (services/written.py): parts with what was
    saved; the model answer and marking scheme only once it is closed."""
    from apps.core import runtime_config
    from . import written
    out_items = written.state_items(s, closed)
    remaining = None
    if s.deadline_at:
        remaining = 0 if closed else max(0, int((s.deadline_at - now).total_seconds()))
    cand_name, cand_contact, cand_kind = _candidate(s)
    out = {
        'id': str(s.pk), 'mode': s.mode, 'kind': s.kind, 'status': s.status,
        'title': (s.filters or {}).get('title', ''), 'exam_type': s.exam_type, 'subject': s.subject,
        'year': s.year, 'year_label': s.year, 'paper_label': s.paper_label, 'filters': {},
        'section_rules': (s.filters or {}).get('section_rules') or [],
        'full_exam_attempt_id': str(s.full_exam_attempt_id) if s.full_exam_attempt_id else None,
        'position': s.position, 'now': now, 'started_at': s.started_at, 'deadline_at': s.deadline_at,
        'remaining_seconds': remaining, 'duration_seconds': s.duration_seconds,
        'duration_basis': s.duration_basis, 'duration_label': s.duration_label,
        'is_complete_paper': s.is_complete_paper,
        'warn_minutes': runtime_config.exams()['warn_minutes_list'],
        'total': len(out_items), 'answered': sum(1 for d in out_items if d['text'].strip() or d['has_photo']),
        'min_answers': 1, 'answers': {}, 'last_saved_at': s.last_saved_at,
        'entitlement_source': s.entitlement_source, 'candidate_name': cand_name,
        'candidate_contact': cand_contact, 'candidate_kind': cand_kind, 'is_free': False,
        'can_download_pdf': False, 'items': out_items, 'result': None, 'years': [s.year] if s.year else [],
    }
    if closed:
        out['result'] = {'total': s.total, 'answered': s.answered, 'submitted_at': s.submitted_at,
                         'submit_reason': s.submit_reason, 'awaiting_marking': True,
                         'candidate_name': cand_name, 'candidate_contact': cand_contact,
                         'candidate_kind': cand_kind}
    return out


def state(s: ExamSession, now=None) -> Dict:
    from apps.core import runtime_config
    now = now or _now()
    closed = s.status != ExamSession.STATUS_ACTIVE
    practice = s.mode == ExamSession.MODE_PRACTICE
    if s.kind == ExamSession.KIND_WRITTEN:
        return _written_state(s, now, closed)
    answers = {k: v for k, v in (s.answers or {}).items() if isinstance(v, int)}
    out_items = []
    for pos, it in enumerate(s.items or []):
        chosen = answers.get(it['key'])
        d = {'key': it['key'], 'position': pos + 1, 'question': it['question'], 'options': it['options'],
             'topic': it.get('topic', ''), 'origin': it.get('origin', ''), 'diagram': it.get('diagram', ''),
             'instructions': it.get('instructions', ''), 'year': it.get('year'),
             'source_label': it.get('source_label', ''), 'number': it.get('number'), 'paper_id': None}
        if closed or (practice and chosen is not None):
            d.update(correct_index=it['correct_index'], explanation=it.get('explanation', ''),
                     answer_basis=_basis(it), answer_verified=it.get('answer_status') == ExamQuestion.ANSWER_VERIFIED,
                     is_correct=chosen is not None and chosen == it['correct_index'])
        out_items.append(d)
    if closed and s.user_id and out_items:
        _attach_paper_ids(s, out_items)
    if s.user_id and out_items:
        from .review import bookmarked_keys
        marked = set(bookmarked_keys(s.user, [d['key'] for d in out_items]))
        for d in out_items:
            d['bookmarked'] = d['key'] in marked
    remaining = None
    if s.deadline_at:
        remaining = 0 if closed else max(0, int((s.deadline_at - now).total_seconds()))
    total = len(s.items or [])

    cand_name, cand_contact, cand_kind = _candidate(s)

    is_free = bool(s.visitor_id or s.entitlement_source == 'free')
    can_pdf = is_session_enrolled_or_paid(s)

    out = {
        'id': str(s.pk), 'mode': s.mode, 'kind': s.kind, 'status': s.status, 'title': (s.filters or {}).get('title', ''),
        'exam_type': s.exam_type, 'subject': s.subject, 'year': s.year, 'paper_label': s.paper_label,
        'filters': {k: v for k, v in (s.filters or {}).items() if k != 'title'},
        'full_exam_attempt_id': str(s.full_exam_attempt_id) if s.full_exam_attempt_id else None,
        'now': now, 'started_at': s.started_at, 'deadline_at': s.deadline_at, 'remaining_seconds': remaining,
        'duration_seconds': s.duration_seconds, 'duration_basis': s.duration_basis,
        'duration_label': s.duration_label, 'is_complete_paper': s.is_complete_paper,
        'warn_minutes': runtime_config.exams()['warn_minutes_list'] if s.mode == ExamSession.MODE_EXAM else [],
        'total': total, 'answered': len(answers), 'min_answers': min_answers(total),
        'answers': answers, 'last_saved_at': s.last_saved_at, 'entitlement_source': s.entitlement_source,
        'candidate_name': cand_name, 'candidate_contact': cand_contact, 'candidate_kind': cand_kind,
        'is_free': is_free, 'can_download_pdf': can_pdf,
        'items': out_items, 'result': None,
        'years': sorted({it['year'] for it in out_items if isinstance(it.get('year'), int)}),
    }
    # One year for the whole sitting ("WASSCE Mathematics 2009"); None when mixed.
    out['year_label'] = s.year or (out['years'][0] if len(out['years']) == 1 else None)
    if closed:
        rec_list = []
        rec_summary = ''
        if s.attempt_id and s.attempt:
            try:
                from .recommendations import analyze_exam_attempt
                rec_payload = analyze_exam_attempt(s.attempt)
                rec_list = rec_payload.get('recommendations', [])
                rec_summary = rec_payload.get('summary_line', '')
            except Exception:
                logger.warning('Could not compute session recommendations for %s', s.pk, exc_info=True)
        out['result'] = {'total': s.total, 'answered': s.answered, 'correct': s.correct,
                         'percentage': float(s.percentage), 'grade': s.grade, 'submitted_at': s.submitted_at,
                         'submit_reason': s.submit_reason,
                         'time_used_seconds': s.attempt.time_used_seconds if s.attempt_id else None,
                         'attempt_id': str(s.attempt_id) if s.attempt_id else None,
                         'candidate_name': cand_name, 'candidate_contact': cand_contact,
                         'candidate_kind': cand_kind, 'is_free': is_free, 'can_download_pdf': can_pdf,
                         'recommendations': rec_list, 'improvement_summary': rec_summary}
        from .retake import offer as retake_offer
        out['result']['retake'] = retake_offer(s)
    return out


def _clean_answers(s: ExamSession, raw) -> Dict[str, Optional[int]]:
    if not isinstance(raw, dict) or len(raw) > max(len(s.items or []), 1):
        raise SessionError('invalid_answers')
    sizes = {it['key']: len(it['options']) for it in s.items or []}
    out = {}
    for key, value in raw.items():
        if key not in sizes:
            raise SessionError('invalid_answers')
        if value is None:
            out[key] = None
            continue
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < sizes[key]:
            raise SessionError('invalid_answers')
        out[key] = value
    return out


def save_answers(s: ExamSession, raw, request=None) -> ExamSession:
    """Merge {key: option_index | null} into the sitting. Refused once the
    sitting is closed, or ('time_up') after deadline + grace. Written
    sittings have no option answers ('invalid_kind'; they autosave through
    services/written.py)."""
    if s.kind == ExamSession.KIND_WRITTEN:
        raise SessionError('invalid_kind')
    s = expire_if_due(s, request=request)
    if s.status != ExamSession.STATUS_ACTIVE:
        raise SessionError('time_up' if s.submit_reason == ExamSession.REASON_TIME_UP else 'session_closed', 409)
    cleaned = _clean_answers(s, raw)
    with transaction.atomic():
        locked = ExamSession.objects.select_for_update().get(pk=s.pk)
        if locked.status != ExamSession.STATUS_ACTIVE:
            raise SessionError('time_up' if locked.submit_reason == ExamSession.REASON_TIME_UP
                               else 'session_closed', 409)
        if _past_grace(locked):
            raise SessionError('time_up', 409)
        if locked.mode == ExamSession.MODE_PRACTICE:
            # The key of an answered practice question is already on screen:
            # that answer is final (resending the same value is fine).
            before = locked.answers or {}
            if any(isinstance(before.get(k), int) and before[k] != v for k, v in cleaned.items()):
                raise SessionError('answer_locked', 409)
        answers = dict(locked.answers or {})
        for k, v in cleaned.items():
            if v is None:
                answers.pop(k, None)
            else:
                answers[k] = v
        locked.answers = answers
        locked.last_saved_at = _now()
        locked.save(update_fields=['answers', 'last_saved_at', 'updated_at'])
    if _past_grace(locked):   # lost a race with the clock: close it now
        locked = expire_if_due(locked, request=request)
    return locked


def _write_attempt(s: ExamSession, items_scored, time_used, timed_out) -> ExamPracticeAttempt:
    """The same rows practice.record_attempt writes, so reports keep working."""
    client_id = f'session-{s.pk}'[:64]
    existing = ExamPracticeAttempt.objects.filter(student_id=s.user_id, client_id=client_id).first()
    if existing:
        return existing
    pct = s.percentage
    attempt = ExamPracticeAttempt.objects.create(
        student_id=s.user_id, client_id=client_id, exam_type=s.exam_type, subject=s.subject,
        filters={k: v for k, v in (s.filters or {}).items() if k != 'title'}, mode=s.mode,
        paper_seed=(s.seed or s.kind)[:16], total=s.total, answered=s.answered, correct=s.correct,
        percentage=pct, grade=s.grade, time_used_seconds=time_used, timed_out=timed_out)
    live = set(str(i) for i in ExamQuestion.objects.filter(
        id__in=[it['question_id'] for it, _c, _r in items_scored if it.get('question_id')]).values_list('id', flat=True))
    rows = []
    for pos, (it, chosen, right) in enumerate(items_scored):
        opts = it['options']
        rows.append(ExamAttemptItem(
            attempt=attempt, question_id=it['question_id'] if it.get('question_id') in live else None,
            question_key=it['key'][:100], topic=(it.get('topic') or '')[:150], origin=(it.get('origin') or '')[:16],
            answered=chosen is not None, is_correct=right, position=pos,
            question_text=str(it.get('question') or '')[:4000],
            chosen_answer=(opts[chosen] if chosen is not None and 0 <= chosen < len(opts) else '')[:2000],
            correct_answer=str(opts[it['correct_index']])[:2000]))
    ExamAttemptItem.objects.bulk_create(rows)
    if s.user_id:
        from .review import ingest_on_commit
        ingest_on_commit(attempt)
    return attempt


def submit(s: ExamSession, reason: str = ExamSession.REASON_CANDIDATE, request=None) -> Tuple[ExamSession, bool]:
    """Close the sitting (_submit_sitting). A sitting of a full exam then
    tells its attempt, on commit (full_exams.on_paper_submitted), so the
    attempt ends when no paper can follow."""
    s, created = _submit_sitting(s, reason, request=request)
    if created and s.full_exam_attempt_id:
        sid = s.pk
        transaction.on_commit(lambda: _full_exam_paper_closed(sid))
    return s, created


def _full_exam_paper_closed(session_id) -> None:
    try:
        from . import full_exams
        s = ExamSession.objects.filter(pk=session_id).first()
        if s is not None:
            full_exams.on_paper_submitted(s)
    except Exception:   # the sitting is saved; the window sweep and the attempt page settle it later
        logger.exception('Full exam hook failed for session %s', session_id)


def _submit_sitting(s: ExamSession, reason: str = ExamSession.REASON_CANDIDATE,
                    request=None) -> Tuple[ExamSession, bool]:
    """Close and score the sitting. Idempotent: a closed sitting is returned
    unchanged with created=False. A candidate must have answered at least
    practice.MIN_ANSWERED_FRACTION ('too_few_answers'); time-up has no minimum."""
    if reason not in (ExamSession.REASON_CANDIDATE, ExamSession.REASON_TIME_UP):
        reason = ExamSession.REASON_CANDIDATE
    # `s` may be a bare ExamSession(pk=...) (expire_due): ask the row its kind.
    if ExamSession.objects.filter(pk=s.pk, kind=ExamSession.KIND_WRITTEN).exists():
        from . import written
        return written._submit(s, reason, request=request)   # no score, grade or ExamPracticeAttempt
    with transaction.atomic():
        s = ExamSession.objects.select_for_update().get(pk=s.pk)
        if s.status != ExamSession.STATUS_ACTIVE:
            return s, False
        now = _now()
        if reason == ExamSession.REASON_CANDIDATE and _past_grace(s, now):
            reason = ExamSession.REASON_TIME_UP
        answers = {k: v for k, v in (s.answers or {}).items() if isinstance(v, int)}
        total = len(s.items or [])
        if reason == ExamSession.REASON_CANDIDATE and len(answers) < min_answers(total):
            raise SessionError('too_few_answers')
        scored, correct = [], 0
        for it in s.items or []:
            chosen = answers.get(it['key'])
            if chosen is not None and not 0 <= chosen < len(it['options']):
                chosen = None
            right = chosen is not None and chosen == it['correct_index']
            correct += right
            scored.append((it, chosen, right))
        pct = round(correct * 100.0 / total, 1) if total else 0.0
        end = now
        if s.deadline_at and end > s.deadline_at:
            end = s.deadline_at
        time_used = max(0, int((end - s.started_at).total_seconds()))
        s.total, s.answered, s.correct = total, sum(1 for _i, c, _r in scored if c is not None), correct
        s.percentage = Decimal(str(pct))
        s.grade = _grade_letter(pct)
        s.status = ExamSession.STATUS_SUBMITTED
        s.submitted_at = now
        s.submit_reason = reason
        if s.user_id:
            s.attempt = _write_attempt(s, scored, time_used, reason == ExamSession.REASON_TIME_UP)
        s.save()
    if s.mode == ExamSession.MODE_EXAM:
        try:
            from apps.accounts.audit_chain import record_admin_action
            record_admin_action(s.user if s.user_id else None, 'EXAM_SUBMIT', 'exam_session', str(s.pk),
                                extra={'exam_type': s.exam_type, 'subject': s.subject, 'kind': s.kind,
                                       'reason': reason, 'total': s.total, 'answered': s.answered,
                                       'correct': s.correct, 'percentage': float(s.percentage),
                                       'entitlement_source': s.entitlement_source},
                                request=request)
        except Exception:   # never lose a submitted result over the audit row
            logger.exception('EXAM_SUBMIT audit row failed for session %s', s.pk)
    if s.user_id:
        try:
            from apps.notifications.services import notify_exam_session_submitted
            sid = str(s.pk)
            transaction.on_commit(lambda: notify_exam_session_submitted(sid))
        except Exception:
            logger.warning('Could not register exam session notification callback for %s', s.pk, exc_info=True)
    return s, True


def expire_due(limit: int = 500) -> Dict[str, int]:
    """Beat sweep (tasks.sweep_queued_exam_papers): submit every active exam
    past deadline + grace with 'time_up', and mark practice sittings idle for
    PRACTICE_IDLE_DAYS as abandoned (no result is written for those)."""
    now = _now()
    cutoff = now - timedelta(seconds=_grace())
    submitted = 0
    for pk in list(ExamSession.objects.filter(status=ExamSession.STATUS_ACTIVE, mode=ExamSession.MODE_EXAM,
                                              deadline_at__lt=cutoff).values_list('pk', flat=True)[:limit]):
        try:
            _s, created = submit(ExamSession(pk=pk), ExamSession.REASON_TIME_UP)
            submitted += int(created)
        except Exception:
            logger.exception('Could not auto-submit exam session %s', pk)
    abandoned = ExamSession.objects.filter(
        status=ExamSession.STATUS_ACTIVE, mode=ExamSession.MODE_PRACTICE,
        updated_at__lt=now - timedelta(days=PRACTICE_IDLE_DAYS)).update(status=ExamSession.STATUS_ABANDONED)
    return {'submitted': submitted, 'abandoned': abandoned}
