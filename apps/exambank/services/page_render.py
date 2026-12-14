"""Render pages of a stored paper, and crop diagrams out of them.

Reviewers see the original page next to each question (provenance; checking
a diagram or an answer), and can cut the figure a question needs out of the
page instead of showing students the whole scanned page.
Rendering reads the private file directly (PyMuPDF for PDF, Pillow for
images); nothing is written except a cropped diagram the reviewer saves.
"""
import io
from typing import Optional, Sequence

VIEW_DPI = 110
CROP_DPI = 200
MAX_RENDER_SIDE = 2400
IMAGE_EXTS = ('png', 'jpg', 'jpeg', 'webp')


def _pdf_page_png(path: str, number: int, dpi: int) -> Optional[bytes]:
    import fitz
    try:
        with fitz.open(path) as doc:
            if doc.needs_pass or not 1 <= number <= doc.page_count:
                return None
            page = doc[number - 1]
            zoom = dpi / 72
            longest = max(page.rect.width, page.rect.height) * zoom
            if longest > MAX_RENDER_SIDE:
                zoom *= MAX_RENDER_SIDE / longest
            return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes('png')
    except Exception:
        return None


def _image_png(path: str) -> Optional[bytes]:
    from PIL import Image
    try:
        with Image.open(path) as im:
            im.load()
            if im.mode not in ('RGB', 'L', 'RGBA'):
                im = im.convert('RGB')
            im.thumbnail((MAX_RENDER_SIDE, MAX_RENDER_SIDE))
            out = io.BytesIO()
            im.save(out, format='PNG')
            return out.getvalue()
    except Exception:
        return None


def render_page(paper, number: int, dpi: int = VIEW_DPI) -> Optional[bytes]:
    if not paper.file or number < 1:
        return None
    try:
        path = paper.file.path
    except (NotImplementedError, ValueError):
        return None
    ext = (paper.file_ext or '').lower()
    if ext == 'pdf':
        return _pdf_page_png(path, number, dpi)
    if ext in IMAGE_EXTS and number == 1:
        return _image_png(path)
    return None


def crop_page(paper, number: int, box: Sequence[float]) -> Optional[bytes]:
    """box = [x0, y0, x1, y1] as fractions (0–1) of the page. Returns PNG bytes."""
    from PIL import Image
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    x0, x1 = sorted((max(0.0, min(1.0, x0)), max(0.0, min(1.0, x1))))
    y0, y1 = sorted((max(0.0, min(1.0, y0)), max(0.0, min(1.0, y1))))
    if x1 - x0 < 0.03 or y1 - y0 < 0.03:
        return None
    png = render_page(paper, number, dpi=CROP_DPI)
    if png is None:
        return None
    with Image.open(io.BytesIO(png)) as im:
        w, h = im.size
        part = im.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
        out = io.BytesIO()
        part.save(out, format='PNG')
        return out.getvalue()
