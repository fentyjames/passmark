"""Paper intake and question creation for the exam bank.

create_paper(...)      validates, virus-scans and stores an upload (or the
                       bytes fetched by the URL importer) and queues it.
process_paper(paper)   extraction -> parse -> categorise -> dedupe -> drafts.
reparse_paper(paper, text)
                       same, from text a reviewer pasted (scanned papers
                       without OCR, or a fix-up of bad extraction).
add_question(...)      the one path every source (parser, AI, JSON import,
                       manual) uses to create a question, so duplicate rules
                       and categorisation are identical everywhere.
"""
import hashlib
import logging
import os
import re
import uuid
from typing import Dict, Optional

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.core.scanning import INFECTED, UNAVAILABLE, scan_file

from ..models import ExamPaper, ExamPaperAsset, ExamQuestion
from . import categorize as cat
from . import dedupe
from .extraction import Extraction, ExtractionError, clean_text, extract, normalize_image, sniff_matches
from .parser import parse_paper

logger = logging.getLogger(__name__)

_DIAGRAM_WORDS = ('diagram', 'figure', 'fig.', 'graph', 'shown', 'below', 'above', 'sketch', 'table')


class IntakeError(Exception):
    """A refused upload. `code` goes to the API; `paper` is set for duplicates."""

    def __init__(self, code, paper=None):
        super().__init__(code)
        self.code = code
        self.paper = paper


def _ext(name: str) -> str:
    return name.rsplit('.', 1)[-1].lower() if '.' in (name or '') else ''


def create_paper(*, fileobj, filename: str, user, organization, meta: Dict,
                 source_kind=ExamPaper.SOURCE_UPLOAD) -> ExamPaper:
    """Validate + scan + store; returns a queued ExamPaper. Raises IntakeError."""
    ext = _ext(filename)
    if ext not in settings.EXAMBANK_UPLOAD_EXTENSIONS:
        raise IntakeError('unsupported_type')
    size = getattr(fileobj, 'size', None)
    if size is None:
        fileobj.seek(0, os.SEEK_END)
        size = fileobj.tell()
    if size <= 0:
        raise IntakeError('empty_file')
    if size > settings.EXAMBANK_UPLOAD_MAX_MB * 1024 * 1024:
        raise IntakeError('too_large')

    fileobj.seek(0)
    head = fileobj.read(16)
    if not sniff_matches(head, ext):
        raise IntakeError('content_mismatch')

    verdict = scan_file(fileobj)
    if verdict.status == INFECTED:
        logger.warning('Exam paper upload refused: infected (%s)', verdict.reason)
        raise IntakeError('infected')
    if verdict.status == UNAVAILABLE:
        raise IntakeError('scanner_unavailable')

    digest = hashlib.sha256()
    fileobj.seek(0)
    for chunk in iter(lambda: fileobj.read(1024 * 1024), b''):
        digest.update(chunk)
    sha = digest.hexdigest()
    org_id = organization.id if organization else None
    existing = ExamPaper.objects.filter(file_sha256=sha, organization_id=org_id).first()
    if existing:
        raise IntakeError('duplicate_paper', paper=existing)

    fileobj.seek(0)
    paper = ExamPaper(
        organization=organization,
        uploaded_by=user,
        source_kind=source_kind,
        original_filename=os.path.basename(filename)[:255],
        file_ext=ext,
        file_size=size,
        file_sha256=sha,
        status=ExamPaper.STATUS_QUEUED,
    )
    for key in ('title', 'exam_type', 'subject', 'year', 'paper_label', 'sitting',
                'source_url', 'source_attribution', 'rights_note', 'rights_confirmed'):
        if meta.get(key) not in (None, ''):
            setattr(paper, key, meta[key])
    if paper.subject:
        paper.subject = cat.canonical_subject(paper.subject)
    paper.file.save(f'{paper.id}.{ext}', ContentFile(fileobj.read()), save=False)
    paper.save()
    return paper


def process_batch_upload(files: list, user, organization, meta: Dict) -> dict:
    """Accepts a list of uploaded file objects, safely unpacking ZIP archives or
    creating standalone ExamPaper rows, and dispatches extraction processing."""
    from ..tasks import dispatch_processing
    from .archive import ArchiveError, unpack_zip

    files = list(files or [])
    papers = []
    errors = []

    for file in files:
        fname = getattr(file, 'name', '') or 'unnamed'
        ext = _ext(fname)
        if ext == 'zip':
            try:
                members = unpack_zip(file)
            except ArchiveError as exc:
                errors.append({'filename': fname, 'error': exc.code})
                continue
            except Exception:
                errors.append({'filename': fname, 'error': 'corrupt_zip'})
                continue

            for unpacked in members:
                try:
                    cf = ContentFile(unpacked.data, name=unpacked.filename)
                    paper = create_paper(
                        fileobj=cf,
                        filename=unpacked.filename,
                        user=user,
                        organization=organization,
                        meta=meta,
                    )
                    dispatch_processing(paper)
                    paper.refresh_from_db()
                    papers.append({
                        'filename': unpacked.filename,
                        'paper_id': str(paper.pk),
                        'status': paper.status,
                        'file_ext': paper.file_ext,
                        'file_size': paper.file_size,
                    })
                except IntakeError as exc:
                    errors.append({'filename': unpacked.filename, 'error': exc.code})
        else:
            try:
                paper = create_paper(
                    fileobj=file,
                    filename=fname,
                    user=user,
                    organization=organization,
                    meta=meta,
                )
                dispatch_processing(paper)
                paper.refresh_from_db()
                papers.append({
                    'filename': fname,
                    'paper_id': str(paper.pk),
                    'status': paper.status,
                    'file_ext': paper.file_ext,
                    'file_size': paper.file_size,
                })
            except IntakeError as exc:
                errors.append({'filename': fname, 'error': exc.code})

    return {
        'batch_id': str(uuid.uuid4()),
        'total_submitted': len(files),
        'papers': papers,
        'errors': errors,
    }


def add_question(*, organization, exam_type: str, subject: str, stem: str, options=None,
                 question_type: str = '', correct_answer: str = '', explanation: str = '',
                 instructions: str = '', topic: str = '', subtopic: str = '', year=None,
                 difficulty: str = '', origin=ExamQuestion.ORIGIN_PAST, paper: Optional[ExamPaper] = None,
                 question_number=None, page=None, created_by=None, ai_model: str = '',
                 source_label: str = '') -> Dict:
    """Create one draft question unless it is an exact duplicate.

    Returns {'status': 'created'|'duplicate'|'invalid', 'question': obj|None,
    'duplicate_of': obj|None}.
    """
    stem = (stem or '').strip()
    if not stem or not exam_type or not subject:
        return {'status': 'invalid', 'question': None, 'duplicate_of': None}
    options = [{'text': str(o.get('text', '')).strip()[:500], 'is_correct': bool(o.get('is_correct'))}
               for o in (options or []) if isinstance(o, dict) and str(o.get('text', '')).strip()]
    subject = cat.canonical_subject(subject)
    org_id = organization.id if organization else None
    chash = dedupe.content_hash(stem, options)
    exact = dedupe.find_exact(chash, org_id)
    if exact:
        return {'status': 'duplicate', 'question': None, 'duplicate_of': exact}

    qtype = question_type or cat.detect_question_type(stem, options)
    if not topic:
        guess = cat.categorize(stem, options, subject)
        topic, subtopic, confidence = guess['topic'], guess['subtopic'], guess['confidence']
    else:
        confidence = 1.0
    near = dedupe.find_near(stem, exam_type, subject, org_id, options=options)
    q = ExamQuestion.objects.create(
        organization=organization, paper=paper, exam_type=exam_type, subject=subject,
        topic=topic[:150], subtopic=(subtopic or '')[:150], year=year,
        source_label=(source_label or (paper.source_label if paper else ''))[:255],
        question_number=question_number, page=page, question_type=qtype, stem=stem[:5000],
        options=options, correct_answer=(correct_answer or '')[:5000],
        explanation=(explanation or '')[:5000], instructions=(instructions or '')[:2000],
        difficulty=difficulty or cat.estimate_difficulty(stem, qtype), origin=origin,
        status=ExamQuestion.STATUS_DRAFT, content_hash=chash, duplicate_of=near,
        category_confidence=confidence, created_by=created_by, ai_model=ai_model[:100],
        sitting=(paper.sitting if paper else '') or '', paper_label=((paper.paper_label if paper else '') or '')[:100],
        source_paper_sha256=(paper.file_sha256 if paper else '') or '',
        original_label=original_label_from_stem(stem),
    )
    if q.has_answer:
        # A key that came with the item is recorded but not yet checked by a person.
        q.answer_status = ExamQuestion.ANSWER_UNVERIFIED
        q.answer_source = {ExamQuestion.ORIGIN_AI: ExamQuestion.SOURCE_AI_GENERATED,
                           ExamQuestion.ORIGIN_TEACHER: ExamQuestion.SOURCE_TEACHER}.get(
            origin, ExamQuestion.SOURCE_PAPER_KEY)
        q.save(update_fields=['answer_status', 'answer_source'])
    return {'status': 'created', 'question': q, 'duplicate_of': near}


_ORIGINAL_LABEL = re.compile(r'^\[((?:Paper(?:\s+\d+)?|Part\s+[IVX]+)\s+No\.\s*\d+[^\]]*)\]')


def original_label_from_stem(stem: str) -> str:
    """'[Paper 2 No. 3] (a) …' → 'Paper 2 No. 3' (the number as printed when
    a combined paper's bank numbering differs from the original)."""
    m = _ORIGINAL_LABEL.match(stem or '')
    return m.group(1)[:60] if m else ''


def _save_assets(paper: ExamPaper, extraction: Extraction):
    by_page = {}
    for img in extraction.images:
        norm = normalize_image(img.data)
        if not norm:
            continue
        png, w, h = norm
        asset = ExamPaperAsset(paper=paper, page=img.page, width=w, height=h,
                               kind=(ExamPaperAsset.KIND_PAGE_SCAN if img.full_page
                                     else ExamPaperAsset.KIND_DIAGRAM))
        asset.image.save(f'{paper.id}-p{img.page}-{len(by_page.get(img.page, []))}.png',
                         ContentFile(png), save=False)
        asset.save()
        by_page.setdefault(img.page, []).append(asset)
    return by_page


def _ingest(paper: ExamPaper, pages, assets_by_page) -> Dict:
    text = clean_text('\n\f\n'.join(pages))
    meta = cat.detect_paper_meta(text, paper.original_filename or paper.title)
    updates = []
    if not paper.exam_type and meta['exam_type']:
        paper.exam_type = meta['exam_type']
        updates.append('exam_type')
    if not paper.subject and meta['subject']:
        paper.subject = meta['subject']
        updates.append('subject')
    if not paper.year and meta['year']:
        paper.year = meta['year']
        updates.append('year')

    parsed = parse_paper(pages)
    stats = {'found': len(parsed['questions']), 'created': 0, 'duplicates': 0,
             'near_duplicates': 0, 'without_answer': 0, 'answer_key': len(parsed['answer_key']),
             'detected': meta}
    if not paper.exam_type or not paper.subject:
        # Without both we can't file the questions; the reviewer sets them and re-runs.
        stats['missing'] = [k for k in ('exam_type', 'subject') if not getattr(paper, k)]
        return stats

    for item in parsed['questions']:
        options = item.options
        diagram = None
        page_assets = [a for a in (assets_by_page.get(item.page) or [])
                       if a.kind == ExamPaperAsset.KIND_DIAGRAM]
        if len(page_assets) == 1 and any(w in item.stem.lower() for w in _DIAGRAM_WORDS):
            diagram = page_assets[0]
        result = add_question(
            organization=paper.organization, exam_type=paper.exam_type, subject=paper.subject,
            stem=item.stem, options=options, instructions=item.instructions, year=paper.year,
            origin=(ExamQuestion.ORIGIN_IMPORTED if paper.source_kind == ExamPaper.SOURCE_JSON
                    else ExamQuestion.ORIGIN_PAST),
            paper=paper, question_number=item.number, page=item.page, created_by=paper.uploaded_by,
        )
        if result['status'] == 'duplicate':
            stats['duplicates'] += 1
            continue
        if result['status'] != 'created':
            continue
        q = result['question']
        stats['created'] += 1
        if result['duplicate_of']:
            stats['near_duplicates'] += 1
        if q.question_type in ExamQuestion.AUTO_MARKED and not any(o['is_correct'] for o in q.options):
            stats['without_answer'] += 1
        if diagram:
            q.diagram = diagram
            q.save(update_fields=['diagram'])
    return stats


def _drop_unused_assets(paper: ExamPaper) -> None:
    """Before reading a paper again: images from the earlier read that no
    question uses (a diagram a reviewer linked or cut out is kept)."""
    for asset in list(paper.assets.filter(questions__isnull=True)):
        storage, name = asset.image.storage, asset.image.name
        asset.delete()
        if name:   # the file goes only once the new read is committed
            transaction.on_commit(lambda s=storage, n=name: s.delete(n))


def process_paper(paper: ExamPaper, progress=None, raise_cancel=False) -> ExamPaper:
    """Run extraction for a queued paper. Never raises (except a job's
    cancellation when raise_cancel); the outcome is in paper.status /
    paper.error_code / paper.stats.

    progress(done=, total=, phase=) reports pages read ('reading' / 'ocr'),
    then 'saving'. Inside the saving transaction nothing is reported: on
    SQLite a write there would be invisible (and block the cancel button)
    until commit."""
    from .jobs import JobCancelled
    paper.status = ExamPaper.STATUS_PROCESSING
    paper.error_code = ''
    paper.save(update_fields=['status', 'error_code', 'updated_at'])
    on_page = None
    if progress:
        def on_page(n, total, ocr):
            progress(done=n, total=total, phase='ocr' if ocr else 'reading')
    try:
        extraction = extract(paper.file.path, paper.file_ext, on_page=on_page)
        if progress:
            progress(phase='saving', force=True)
        with transaction.atomic():
            _drop_unused_assets(paper)
            assets = _save_assets(paper, extraction)
            stats = _ingest(paper, extraction.pages, assets)
            stats.update({'ocr_pages': extraction.ocr_pages, 'needs_ocr_pages': extraction.needs_ocr,
                          'images': sum(len(v) for v in assets.values())})
            paper.page_count = len(extraction.pages)
            paper.extracted_text = clean_text('\n\f\n'.join(extraction.pages))[:500_000]
            paper.stats = stats
            if extraction.needs_ocr and not stats['found']:
                paper.status = ExamPaper.STATUS_NEEDS_OCR
            else:
                paper.status = ExamPaper.STATUS_EXTRACTED
            paper.processed_at = timezone.now()
            paper.save()
    except ExtractionError as exc:
        paper.status = ExamPaper.STATUS_FAILED
        paper.error_code = exc.code
        paper.processed_at = timezone.now()
        paper.save(update_fields=['status', 'error_code', 'processed_at', 'updated_at'])
    except JobCancelled:
        if raise_cancel:
            raise
        paper.status = ExamPaper.STATUS_EXTRACTED if paper.extracted_text else ExamPaper.STATUS_QUEUED
        paper.save(update_fields=['status', 'updated_at'])
    except Exception:
        logger.exception('Exam paper %s: extraction crashed', paper.pk)
        paper.status = ExamPaper.STATUS_FAILED
        paper.error_code = 'internal_error'
        paper.processed_at = timezone.now()
        paper.save(update_fields=['status', 'error_code', 'processed_at', 'updated_at'])
    return paper


def reparse_paper(paper: ExamPaper, text: str) -> ExamPaper:
    """Parse reviewer-supplied text (form feeds split pages). Existing draft
    questions from this paper are kept; exact duplicates are skipped."""
    pages = [p for p in clean_text(text or '').split('\f')] or ['']
    assets = {}
    for a in paper.assets.all():
        assets.setdefault(a.page, []).append(a)
    with transaction.atomic():
        stats = _ingest(paper, pages, assets)
        stats['reparsed'] = True
        paper.extracted_text = clean_text(text)[:500_000]
        paper.page_count = paper.page_count or len(pages)
        paper.stats = stats
        paper.status = ExamPaper.STATUS_EXTRACTED
        paper.error_code = ''
        paper.processed_at = timezone.now()
        paper.save()
    return paper
