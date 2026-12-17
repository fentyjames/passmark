"""View-only original papers for candidates (docs/paper_viewer.md).

A student may look at the original past paper a question came from, but
never receives the file: pages are rendered server-side (page_render) and
stamped with the viewer's name, email and time before they leave. Only papers
whose use rights are confirmed are shown to students. Staff who manage the
exam bank see any paper they can list and may download the original through
the existing staff endpoint (papers/<id>/file/?download=1).

Browsers cannot stop OS screenshots or a phone camera; the watermark makes a
leaked page traceable instead.
"""
import io
import math
from typing import Dict, Iterable, Optional, Set

from django.utils import timezone

from .. import permissions as bank_perms
from ..models import ExamPaper
from . import page_render
from .practice import student_scope_q

VIEW_EXTS = ('pdf', 'png', 'jpg', 'jpeg', 'webp')
WATERMARK_FILL = (120, 120, 120, 60)
WATERMARK_STEP = 220
WATERMARK_ANGLE = 30
WATERMARK_FONT_SIZE = 18


def _is_staff(user) -> bool:
    return bank_perms.can_manage(user)


def viewable_qs(user):
    if not getattr(user, 'is_authenticated', False):
        return ExamPaper.objects.none()
    if _is_staff(user):
        qs = ExamPaper.objects.filter(bank_perms.visible_q(user))
    else:
        qs = ExamPaper.objects.filter(student_scope_q(user), rights_confirmed=True)
    return qs.exclude(file='').filter(file_ext__in=VIEW_EXTS)


def _file_present(paper) -> bool:
    try:
        return bool(paper.file) and paper.file.storage.exists(paper.file.name)
    except Exception:
        return False


def get_viewable(user, paper_id) -> Optional[ExamPaper]:
    paper = viewable_qs(user).filter(pk=paper_id).first()
    return paper if paper is not None and _file_present(paper) else None


def viewable_ids(user, paper_ids: Iterable) -> Set[str]:
    ids = {str(i) for i in paper_ids if i}
    if not ids:
        return set()
    return {str(pk) for pk in viewable_qs(user).filter(pk__in=ids).values_list('pk', flat=True)}


def meta(user, paper) -> Dict:
    return {
        'id': str(paper.pk), 'title': str(paper), 'exam_type': paper.exam_type, 'subject': paper.subject,
        'year': paper.year, 'paper_label': paper.paper_label, 'page_count': paper.page_count or 1,
        'can_download': _is_staff(user),
    }


def watermark_text(user, now) -> str:
    name = (user.get_full_name() or '').strip() or getattr(user, 'username', '') or ''
    contact = getattr(user, 'email', '') or getattr(user, 'username', '') or ''
    return f'{name} · {contact} · {now:%Y-%m-%d %H:%M} UTC'


def _font():
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=WATERMARK_FONT_SIZE)
    except TypeError:          # Pillow < 10.1 has no sized default font
        return ImageFont.load_default()


def _stamp(png: bytes, text: str) -> bytes:
    from PIL import Image, ImageDraw
    with Image.open(io.BytesIO(png)) as src:
        page = src.convert('RGBA')
    w, h = page.size
    diag = int(math.hypot(w, h))
    layer = Image.new('RGBA', (diag, diag), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = _font()
    for y in range(0, diag, WATERMARK_STEP // 2):
        offset = (y // (WATERMARK_STEP // 2)) % 2 * (WATERMARK_STEP // 2)
        for x in range(-WATERMARK_STEP, diag, WATERMARK_STEP * 3):
            draw.text((x + offset, y), text, font=font, fill=WATERMARK_FILL)
    layer = layer.rotate(WATERMARK_ANGLE, resample=Image.BICUBIC)
    left, top = (diag - w) // 2, (diag - h) // 2
    page.alpha_composite(layer.crop((left, top, left + w, top + h)))
    out = io.BytesIO()
    page.convert('RGB').save(out, format='PNG', optimize=True)
    return out.getvalue()


def watermarked_page(user, paper, number: int) -> Optional[bytes]:
    png = page_render.render_page(paper, int(number))
    if png is None:
        return None
    return _stamp(png, watermark_text(user, timezone.now()))
