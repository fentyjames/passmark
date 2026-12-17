"""View-only original papers for candidates (docs/paper_viewer.md).

A student may look at the original past paper a question came from, but
never receives the file: pages are rendered server-side (page_render) and
stamped with the viewer's name, email and time before they leave. Only papers
whose use rights are confirmed, and that the student has already sat (a
finished attempt holds one of its questions), are shown to students, and
never while they have a timed exam running. Staff who manage the
exam bank see any paper they can list and may download the original through
the existing staff endpoint (papers/<id>/file/?download=1).

Browsers cannot stop OS screenshots or a phone camera; the watermark makes a
leaked page traceable instead.
"""
import io
from typing import Dict, Iterable, Optional, Set

from django.core.cache import cache
from django.db.models import Exists, OuterRef
from django.utils import timezone

from .. import permissions as bank_perms
from ..models import ExamAttemptItem, ExamPaper, ExamSession
from . import page_render
from .practice import student_scope_q

VIEW_EXTS = ('pdf', 'png', 'jpg', 'jpeg', 'webp')
WATERMARK_FILL = (120, 120, 120, 60)
WATERMARK_LINE_GAP = 170        # vertical distance between parallel watermark lines
WATERMARK_COPY_GAP = 60         # space between copies along one line
WATERMARK_ANGLE = 30
WATERMARK_FONT_SIZE = 18
RENDER_CACHE_SECONDS = 24 * 3600      # unstamped page renders, keyed by file hash


def _is_staff(user) -> bool:
    return bank_perms.can_manage(user)


def viewable_qs(user):
    if not getattr(user, 'is_authenticated', False):
        return ExamPaper.objects.none()
    if _is_staff(user):
        qs = ExamPaper.objects.filter(bank_perms.visible_q(user))
    else:
        if ExamSession.objects.filter(user=user, mode=ExamSession.MODE_EXAM,
                                      status=ExamSession.STATUS_ACTIVE).exists():
            return ExamPaper.objects.none()     # no peeking during a timed exam
        sat = ExamAttemptItem.objects.filter(attempt__student=user, question__paper=OuterRef('pk'))
        qs = ExamPaper.objects.filter(student_scope_q(user), Exists(sat), rights_confirmed=True)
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
        'year': paper.year, 'paper_label': paper.paper_label, 'page_count': page_count(paper),
        'can_download': _is_staff(user),
    }


def _file_key(paper) -> str:
    return f'{paper.pk}:{paper.file_sha256 or paper.file.name}'


def page_count(paper) -> int:
    """Pages in the stored file (the row's page_count can be 0 or stale)."""
    ext = (paper.file_ext or '').lower()
    if ext != 'pdf':
        return 1
    key = f'paperview:pages:{_file_key(paper)}'
    n = cache.get(key)
    if n is None:
        try:
            import fitz
            with fitz.open(paper.file.path) as doc:
                n = doc.page_count
        except Exception:
            n = paper.page_count or 1
        cache.set(key, n, RENDER_CACHE_SECONDS)
    return max(1, int(n))


def _rendered(paper, number: int) -> Optional[bytes]:
    """The unstamped page, rendered once per file version and cached."""
    key = f'paperview:png:{_file_key(paper)}:{int(number)}'
    png = cache.get(key)
    if png is None:
        png = page_render.render_page(paper, int(number))
        if png is not None:
            cache.set(key, png, RENDER_CACHE_SECONDS)
    return png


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


def _tile(text: str):
    """The text drawn once and rotated: a small RGBA stamp to repeat."""
    from PIL import Image, ImageDraw
    font = _font()
    box = ImageDraw.Draw(Image.new('RGBA', (1, 1))).textbbox((0, 0), text, font=font)
    tile = Image.new('RGBA', (box[2] - box[0] + 8, box[3] - box[1] + 8), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((4 - box[0], 4 - box[1]), text, font=font, fill=WATERMARK_FILL)
    return tile.rotate(WATERMARK_ANGLE, resample=Image.BICUBIC, expand=True)


def stamp_positions(w: int, h: int, tw: int, th: int):
    """Top-left corners (line, x, y) of rotated text tiles of size tw x th
    covering a w x h page: copies follow the text's own slope end-to-end along
    parallel lines WATERMARK_LINE_GAP apart, so no two copies overlap."""
    dx = tw + WATERMARK_COPY_GAP
    dy = th * dx / tw if tw else 0          # rising along the text direction
    out = []
    lines = int((h + th + w * th / max(tw, 1)) / WATERMARK_LINE_GAP) + 2
    for j in range(lines):
        base_y = j * WATERMARK_LINE_GAP
        for k in range(-1, int(w / dx) + 2):
            x = int(k * dx)
            y = int(base_y - k * dy - th)
            if x < w and y < h and x + tw > 0 and y + th > 0:
                out.append((j, x, y))
    return out


def _stamp(png: bytes, text: str) -> bytes:
    from PIL import Image
    with Image.open(io.BytesIO(png)) as src:
        page = src.convert('RGBA')
    w, h = page.size
    tile = _tile(text)
    tw, th = tile.size
    for _line, x, y in stamp_positions(w, h, tw, th):
        page.alpha_composite(tile, dest=(max(x, 0), max(y, 0)), source=(max(-x, 0), max(-y, 0)))
    out = io.BytesIO()
    page.convert('RGB').save(out, format='PNG', optimize=True)
    return out.getvalue()


def watermarked_page(user, paper, number: int) -> Optional[bytes]:
    png = _rendered(paper, number)
    if png is None:
        return None
    return _stamp(png, watermark_text(user, timezone.now()))
