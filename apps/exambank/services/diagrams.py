"""Give an exam question its own diagram.

Two ways in, both producing an ExamPaperAsset(kind='diagram') and linking it:

* upload an image file (same intake rules as paper uploads: extension,
  magic bytes, size, virus scan — fail closed); or
* crop the figure out of the original page ({page, box}) with
  page_render.crop_page.

The image is re-encoded through extraction.normalize_image (PNG, downscaled),
so nothing the client sent is stored byte for byte. The previous diagram
link is replaced, never deleted.
"""
from django.core.files.base import ContentFile

from apps.core.scanning import INFECTED, UNAVAILABLE, scan_file

from ..models import ExamPaperAsset
from . import page_render
from .extraction import normalize_image, sniff_matches

UPLOAD_EXTS = ('png', 'jpg', 'jpeg', 'webp')
MAX_IMAGE_MB = 10


class DiagramError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _from_upload(upload) -> bytes:
    name = getattr(upload, 'name', '') or ''
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in UPLOAD_EXTS:
        raise DiagramError('unsupported_type')
    if not upload.size:
        raise DiagramError('empty_file')
    if upload.size > MAX_IMAGE_MB * 1024 * 1024:
        raise DiagramError('too_large')
    upload.seek(0)
    if not sniff_matches(upload.read(16), ext):
        raise DiagramError('content_mismatch')
    verdict = scan_file(upload)
    if verdict.status == INFECTED:
        raise DiagramError('infected')
    if verdict.status == UNAVAILABLE:
        raise DiagramError('scanner_unavailable')
    upload.seek(0)
    return upload.read()


def attach(question, upload, data) -> ExamPaperAsset:
    if question.paper_id is None:
        raise DiagramError('no_file')
    if upload is not None:
        raw = _from_upload(upload)
        page = question.page or 1
    else:
        try:
            page = int(data.get('page') or question.page or 0)
        except (TypeError, ValueError):
            page = 0
        box = data.get('box')
        if not page or not isinstance(box, (list, tuple)) or len(box) != 4:
            raise DiagramError('diagram_required')
        raw = page_render.crop_page(question.paper, page, box)
        if raw is None:
            raise DiagramError('bad_crop')
    norm = normalize_image(raw)
    if not norm:
        raise DiagramError('bad_crop' if upload is None else 'unreadable_image')
    png, w, h = norm
    asset = ExamPaperAsset(paper=question.paper, page=page, width=w, height=h, kind=ExamPaperAsset.KIND_DIAGRAM)
    asset.image.save(f'{question.paper_id}-q{question.question_number or "x"}-{asset.id.hex[:8]}.png',
                     ContentFile(png), save=False)
    asset.save()
    question.diagram = asset
    question.save(update_fields=['diagram', 'updated_at'])
    return asset
