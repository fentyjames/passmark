"""Written sittings of a full exam (Essay / Theory, Alternative to Practical).

Rules (docs/superpowers/specs/2026-12-17-full-exam-multi-paper-design.md §5-§8):

* The frozen items are the paper's published ``structured`` parts, one per
  part, ordered by (question number, part label). They never carry the
  model answer or the marking scheme; those are snapshotted onto each
  WrittenAnswer row at start (ensure_answers) so marking survives bank edits,
  and are shown only after the sitting is closed.
* The section rules ("answer 2 of questions 1-4") are frozen in
  ``session.filters['section_rules']``. A section is *limited* when it asks for
  fewer questions than it lists; its parts start unselected and the candidate
  ticks at most N questions (``section_limit``). Every other part always counts.
* Autosave (save) and drawing photos (save_photo) follow the server clock:
  refused with ``deadline_passed`` (409) after deadline + grace; the sitting is
  then submitted with whatever was saved last.
* submit_written closes the sitting without a grade or ExamPracticeAttempt:
  ``total`` is the marks available on the selected parts, ``answered`` the
  selected parts with text or a photo. Text answers wait for the AI pass
  (Celery task queued on commit), photo-only answers for a human, empty
  selected parts are confirmed at 0. Unselected parts are kept but not
  counted (selected=False, ai_status skipped, status confirmed, no marks).
"""
import io
import logging
import uuid
import warnings
from decimal import Decimal

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import F

from ..models import ExamPaper, ExamQuestion, ExamSession, WrittenAnswer
from . import section_rules

logger = logging.getLogger(__name__)

TEXT_MAX = 10000
KEY_PREFIX = 'wa-'
_PNG = b'\x89PNG\r\n\x1a\n'
_JPEG = b'\xff\xd8\xff'
PHOTO_TYPES = {'png': 'image/png', 'jpg': 'image/jpeg'}
# Largest photo decoded (pixels): a phone camera is ~12-50 MP; anything
# bigger is refused as 'bad_image' rather than decompressed.
PHOTO_MAX_PIXELS = 40_000_000


def _sessions():
    from . import sessions   # sessions imports this module lazily; keep the cycle one-way at import
    return sessions


def _error(code, http=400):
    return _sessions().SessionError(code, http)


# ── Items and rules ────────────────────────────────────────────────────

def items_for(paper: ExamPaper) -> list:
    """The frozen item list of a written sitting (no answer key in it)."""
    rows = (ExamQuestion.objects.filter(paper=paper, status=ExamQuestion.STATUS_PUBLISHED,
                                        question_type=ExamQuestion.TYPE_STRUCTURED)
            .select_related('diagram')
            .order_by(F('question_number').asc(nulls_last=True), 'part_label', 'created_at', 'id'))
    return [{
        'key': f'{KEY_PREFIX}{q.id}', 'question_id': str(q.id), 'number': q.question_number,
        'part_label': q.part_label or '', 'parent_stem': q.parent_stem or '', 'stem': q.stem,
        'marks': q.marks or 0, 'answer_format': q.answer_format or ExamQuestion.FORMAT_TEXT,
        'diagram': q.student_diagram_url, 'instructions': (q.instructions or '')[:400],
    } for q in rows]


def paper_rules(paper: ExamPaper, items) -> list:
    """The paper's section rules, normalised; [] (answer all) if they are not valid."""
    try:
        return section_rules.validate(paper.section_rules, {it['number'] for it in items})
    except ValueError:
        logger.warning('Ignoring invalid section rules on paper %s', paper.pk)
        return []


def _rules(s: ExamSession) -> list:
    return list((s.filters or {}).get('section_rules') or [])


def _limited(rules) -> list:
    """Sections where the candidate chooses: answer N of more than N questions."""
    return [r for r in rules if r.get('answer') and r['answer'] < len(r.get('questions') or [])]


def _limited_numbers(rules) -> set:
    return {n for r in _limited(rules) for n in r['questions']}


def ensure_answers(s: ExamSession) -> None:
    """One WrittenAnswer row per item, with the marking snapshots (idempotent)."""
    have = set(WrittenAnswer.objects.filter(session=s).values_list('question_key', flat=True))
    items = [it for it in s.items or [] if it['key'] not in have]
    if not items:
        return
    questions = {str(q.pk): q for q in ExamQuestion.objects.filter(pk__in=[it['question_id'] for it in items])}
    chosen_later = _limited_numbers(_rules(s))
    rows = []
    for it in items:
        q = questions.get(it['question_id'])
        stem = it['stem']
        if it.get('parent_stem'):
            stem = f"{it['parent_stem']}\n\n{stem}"
        rows.append(WrittenAnswer(
            session=s, question=q, question_key=it['key'], question_number=it['number'],
            part_label=it['part_label'][:30], stem_snapshot=stem, max_marks=it['marks'],
            marking_scheme_snapshot=(q.marking_scheme or '') if q else '',
            model_answer_snapshot=(q.correct_answer or '') if q else '',
            answer_format=it['answer_format'], selected=it['number'] not in chosen_later))
    WrittenAnswer.objects.bulk_create(rows)


# ── Reading ────────────────────────────────────────────────────────────

def _filled(row) -> bool:
    return bool((row.text or '').strip() or row.photo)


def state_items(s: ExamSession, closed: bool) -> list:
    """Items for sessions.state: the frozen item plus what was saved."""
    rows = {w.question_key: w for w in WrittenAnswer.objects.filter(session=s)}
    out = []
    for pos, it in enumerate(s.items or []):
        w = rows.get(it['key'])
        d = {'key': it['key'], 'position': pos + 1, 'number': it.get('number'),
             'part_label': it.get('part_label', ''), 'parent_stem': it.get('parent_stem', ''),
             'stem': it.get('stem', ''), 'marks': it.get('marks', 0),
             'answer_format': it.get('answer_format', ExamQuestion.FORMAT_TEXT),
             'diagram': it.get('diagram', ''), 'instructions': it.get('instructions', ''),
             'text': w.text if w else '', 'selected': w.selected if w else True,
             'has_photo': bool(w and w.photo), 'photo_url': None}
        if w and w.photo:
            d['photo_url'] = f'/api/v1/exam-bank/written-answers/{w.pk}/photo/'
        if closed and w:
            d.update(model_answer=w.model_answer_snapshot, marking_scheme=w.marking_scheme_snapshot,
                     status=w.status)
        out.append(d)
    return out


# ── Saving ─────────────────────────────────────────────────────────────

def _closed_error(s: ExamSession):
    return _error('deadline_passed' if s.submit_reason == ExamSession.REASON_TIME_UP else 'session_closed', 409)


def _precheck(s: ExamSession, request=None) -> ExamSession:
    """Outside any transaction: apply the lazy deadline (so a sitting past
    grace is really submitted) and refuse a closed sitting."""
    s = _sessions().expire_if_due(s, request=request)
    if s.status != ExamSession.STATUS_ACTIVE:
        raise _closed_error(s)
    if s.kind != ExamSession.KIND_WRITTEN:
        raise _error('invalid_kind')
    return s


def _lock(s: ExamSession) -> ExamSession:
    """Inside the caller's transaction: lock the sitting and check it again."""
    locked = ExamSession.objects.select_for_update().get(pk=s.pk)
    if locked.status != ExamSession.STATUS_ACTIVE:
        raise _closed_error(locked)
    if _sessions()._past_grace(locked):
        raise _error('deadline_passed', 409)
    return locked


def _write(s: ExamSession, fn, request=None):
    """Run fn(locked) under the sitting's lock. Losing the race with the clock
    closes the sitting (time_up) before 'deadline_passed' is raised."""
    s = _precheck(s, request=request)
    try:
        with transaction.atomic():
            return fn(_lock(s))
    except Exception as exc:
        if getattr(exc, 'code', '') == 'deadline_passed':
            _sessions().expire_if_due(s, request=request)
        raise


def _clean_payload(s: ExamSession, payload):
    if not isinstance(payload, dict):
        raise _error('invalid_answers')
    keys = {it['key'] for it in s.items or []}
    raw = payload.get('answers') or {}
    if not isinstance(raw, dict) or len(raw) > len(keys):
        raise _error('invalid_answers')
    texts = {}
    for key, value in raw.items():
        if key not in keys or not isinstance(value, dict):
            raise _error('invalid_answers')
        text = value.get('text')
        text = '' if text is None else text
        if not isinstance(text, str):
            raise _error('invalid_answers')
        if len(text) > TEXT_MAX:
            raise _error('text_too_long')
        texts[key] = text.replace('\x00', '')
    selected = payload.get('selected')
    if selected is not None:
        numbers = {it['number'] for it in s.items or []}
        if not isinstance(selected, list) or len(selected) > len(numbers):
            raise _error('invalid_answers')
        if any(isinstance(n, bool) or not isinstance(n, int) or n not in numbers for n in selected):
            raise _error('invalid_answers')
        selected = set(selected)
        for rule in _limited(_rules(s)):
            if len(selected & set(rule['questions'])) > rule['answer']:
                raise _error('section_limit')
    return texts, selected


def save(s: ExamSession, payload: dict, request=None) -> ExamSession:
    """Autosave: ``{"answers": {"wa-<id>": {"text": str}}, "selected": [int, ...]}``.
    ``selected`` (optional) lists the question numbers chosen in the limited
    sections; it replaces the previous choice there."""
    def apply(locked):
        texts, selected = _clean_payload(locked, payload)
        now = _sessions()._now()
        limited = _limited_numbers(_rules(locked))
        changed = []
        for w in WrittenAnswer.objects.select_for_update().filter(session=locked):
            dirty = False
            if w.question_key in texts and w.text != texts[w.question_key]:
                w.text = texts[w.question_key]
                w.saved_at = now
                dirty = True
            if selected is not None and w.question_number in limited:
                want = w.question_number in selected
                if w.selected != want:
                    w.selected = want
                    dirty = True
            if dirty:
                changed.append(w)
        if changed:
            WrittenAnswer.objects.bulk_update(changed, ['text', 'saved_at', 'selected'])
        locked.last_saved_at = now
        locked.save(update_fields=['last_saved_at', 'updated_at'])
        return locked

    return _write(s, apply, request=request)


def _photo_kind(upload) -> str:
    if upload is None:
        raise _error('bad_image')
    size = getattr(upload, 'size', 0) or 0
    if size <= 0 or size > settings.FULL_EXAM_PHOTO_MAX_MB * 1024 * 1024:
        raise _error('bad_image')
    upload.seek(0)
    head = upload.read(16)
    upload.seek(0)
    if head.startswith(_PNG):
        return 'png'
    if head.startswith(_JPEG):
        return 'jpg'
    raise _error('bad_image')


def _clean_photo(upload, kind) -> bytes:
    """Decode and re-encode the photo: orientation applied, then every
    metadata block (EXIF incl. GPS, XMP, ICC, text chunks) dropped."""
    from PIL import Image, ImageOps
    upload.seek(0)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            img = Image.open(upload)
            w, h = img.size
            if w <= 0 or h <= 0 or w * h > PHOTO_MAX_PIXELS:
                raise _error('bad_image')
            img.load()
            img = ImageOps.exif_transpose(img)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, SyntaxError, ValueError):
        raise _error('bad_image')
    finally:
        upload.seek(0)
    img.info = {}
    out = io.BytesIO()
    if kind == 'jpg':
        if img.mode not in ('RGB', 'L'):
            img = img.convert('RGB')
        img.save(out, format='JPEG', quality=85, optimize=True)
    else:
        img.save(out, format='PNG', optimize=True)
    return out.getvalue()


def _scan(upload) -> None:
    """ClamAV, as the exam-bank paper and diagram uploads do (fail closed)."""
    from apps.core.scanning import INFECTED, UNAVAILABLE, scan_file
    verdict = scan_file(upload)
    if verdict.status == INFECTED:
        logger.warning('Written answer photo refused: infected (%s)', verdict.signature)
        raise _error('infected')
    if verdict.status == UNAVAILABLE:
        raise _error('scanner_unavailable', 503)


def save_photo(s: ExamSession, key: str, upload, request=None) -> WrittenAnswer:
    """Attach a photo (JPEG/PNG) to a drawing/table part, replacing any earlier one."""
    s = _precheck(s, request=request)
    key = str(key or '')[:100]
    w = WrittenAnswer.objects.filter(session=s, question_key=key).first()
    if w is None:
        raise _error('invalid_answers')
    if w.answer_format == ExamQuestion.FORMAT_TEXT:
        raise _error('not_a_drawing_part')
    kind = _photo_kind(upload)
    _scan(upload)   # the original bytes, as received
    data = _clean_photo(upload, kind)

    def apply(locked):
        row = WrittenAnswer.objects.select_for_update().get(pk=w.pk)
        old = row.photo.name if row.photo else ''
        row.photo.save(f'{uuid.uuid4().hex}.{kind}', ContentFile(data), save=False)
        new = row.photo.name
        storage = row.photo.storage
        # The file is written before the row: drop it again if the row is rolled back.
        transaction.on_commit(lambda: old and storage.delete(old))
        try:
            row.saved_at = _sessions()._now()
            row.save(update_fields=['photo', 'saved_at'])
            locked.last_saved_at = row.saved_at
            locked.save(update_fields=['last_saved_at', 'updated_at'])
        except Exception:
            storage.delete(new)
            raise
        return row

    return _write(s, apply, request=request)


def photo_content_type(answer: WrittenAnswer) -> str:
    ext = (answer.photo.name or '').rsplit('.', 1)[-1].lower()
    return PHOTO_TYPES.get(ext, 'application/octet-stream')


def can_view_photo(user, answer: WrittenAnswer) -> bool:
    """Who may see a candidate's photo: the candidate, platform staff, and
    markers who may open the script (written_marking.can_mark: in their
    scope, with marking left or marked by them)."""
    from apps.accounts.permissions import is_platform_staff

    from . import written_marking
    if user is None or not getattr(user, 'is_authenticated', False) or not user.is_active:
        return False
    s = answer.session
    if s.user_id and s.user_id == user.pk:
        return True
    if is_platform_staff(user):
        return True
    return written_marking.can_mark(user, s)


# ── Submitting ─────────────────────────────────────────────────────────

def _fill_selection(rows, rules) -> None:
    """In each limited section choose exactly N questions: the candidate's
    ticks, then questions with an answer, then the lowest numbers (so the
    marks available never drop below what the paper asks for)."""
    by_number = {}
    for w in rows:
        by_number.setdefault(w.question_number, []).append(w)
    for rule in _limited(rules):
        nums = [n for n in rule['questions'] if n in by_number]
        chosen = [n for n in nums if any(w.selected for w in by_number[n])]
        for n in [n for n in nums if any(_filled(w) for w in by_number[n])] + nums:
            if len(chosen) >= rule['answer']:
                break
            if n not in chosen:
                chosen.append(n)
        for n in nums:
            for w in by_number[n]:
                w.selected = n in chosen


def _submit(s: ExamSession, reason: str, request=None):
    """-> (session, created). Idempotent like sessions.submit."""
    sm = _sessions()
    if reason not in (ExamSession.REASON_CANDIDATE, ExamSession.REASON_TIME_UP):
        reason = ExamSession.REASON_CANDIDATE
    with transaction.atomic():
        s = ExamSession.objects.select_for_update().get(pk=s.pk)
        if s.status != ExamSession.STATUS_ACTIVE:
            return s, False
        now = sm._now()
        if reason == ExamSession.REASON_CANDIDATE and sm._past_grace(s, now):
            reason = ExamSession.REASON_TIME_UP
        ensure_answers(s)
        rows = list(WrittenAnswer.objects.select_for_update().filter(session=s))
        if reason == ExamSession.REASON_CANDIDATE and not any(_filled(w) for w in rows):
            raise _error('too_few_answers')
        _fill_selection(rows, _rules(s))
        total, answered = 0, 0
        for w in rows:
            if not w.selected:
                w.ai_status, w.status, w.final_marks = WrittenAnswer.AI_SKIPPED, WrittenAnswer.STATUS_CONFIRMED, None
                continue
            total += w.max_marks
            if (w.text or '').strip():
                answered += 1
                w.ai_status, w.status = WrittenAnswer.AI_PENDING, WrittenAnswer.STATUS_AWAITING_AI
            elif w.photo:
                answered += 1
                w.ai_status, w.status = WrittenAnswer.AI_SKIPPED, WrittenAnswer.STATUS_AWAITING_HUMAN
            else:
                w.ai_status, w.status = WrittenAnswer.AI_SKIPPED, WrittenAnswer.STATUS_CONFIRMED
                w.final_marks, w.marked_at = Decimal('0'), now
        WrittenAnswer.objects.bulk_update(rows, ['selected', 'ai_status', 'status', 'final_marks', 'marked_at'])
        s.total, s.answered, s.correct = total, answered, 0
        s.percentage, s.grade = Decimal('0'), ''
        s.status = ExamSession.STATUS_SUBMITTED
        s.submitted_at = now
        s.submit_reason = reason
        s.save()
        sid = str(s.pk)
        transaction.on_commit(lambda: _queue_marking(sid))
    try:
        from apps.accounts.audit_chain import record_admin_action
        record_admin_action(s.user if s.user_id else None, 'EXAM_SUBMIT', 'exam_session', str(s.pk),
                            extra={'exam_type': s.exam_type, 'subject': s.subject, 'kind': s.kind,
                                   'reason': reason, 'total': s.total, 'answered': s.answered,
                                   'correct': s.correct, 'percentage': float(s.percentage),
                                   'entitlement_source': s.entitlement_source},
                            request=request)
    except Exception:   # never lose a submitted sitting over the audit row
        logger.exception('EXAM_SUBMIT audit row failed for session %s', s.pk)
    return s, True


def _queue_marking(session_id: str) -> None:
    try:
        from utils.task_queue import enqueue

        from ..tasks import mark_written_session_task
        enqueue(mark_written_session_task, session_id)
    except Exception:   # sweep_full_exams_task (written_marking.sweep_stuck_ai) retries it after 10 minutes
        logger.warning('Could not queue AI marking for written session %s', session_id)


def submit_written(s: ExamSession, reason: str, request=None) -> ExamSession:
    """Close a written sitting (see the module docstring). A candidate needs at
    least one non-empty answer ('too_few_answers'); time-up has no minimum."""
    return _sessions().submit(s, reason, request=request)[0]   # dispatches back to _submit, then the full-exam hook
