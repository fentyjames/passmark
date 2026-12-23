"""Logos and headers for generated PassMark Online PDFs (reports, receipts, printouts)."""
import functools
import io
import logging
import math
import os

from django.conf import settings

logger = logging.getLogger(__name__)

_MARK = os.path.join(str(settings.BASE_DIR), 'static', 'icons', 'icon-512.png')


def builtin_logo_path():
    """Built-in PassMark Online mark ('' if absent)."""
    return _MARK if os.path.isfile(_MARK) else ''


def passmark_logo_path():
    """The platform logo for PDFs: the one uploaded on /admin-tools/hero-images/
    (``apps.core.branding``), else the built-in mark ('' if neither exists)."""
    try:
        from apps.core.branding import logo_path
        uploaded = logo_path()
    except Exception:
        uploaded = ''
    return uploaded or builtin_logo_path()


def institution_logo_path(org):
    logo = getattr(org, 'logo', None) if org is not None else None
    if not logo:
        return ''
    try:
        path = logo.path
    except Exception:
        return ''
    return path if os.path.isfile(path) else ''


# Logos are embedded at about this resolution at their printed size. A 1024 px
# uploaded logo drawn 34 mm wide used to go in whole, which made a one-page
# result PDF 2.3 MB; scaled to its printed size it is a few kB.
LOGO_DPI = 300


@functools.lru_cache(maxsize=32)
def _scaled_png(path, mtime_ns, px_w, px_h):
    """PNG bytes of the logo at most px_w x px_h pixels (never enlarged)."""
    from PIL import Image
    with Image.open(path) as im:
        im.load()
        if im.mode not in ('RGB', 'RGBA', 'L', 'LA'):
            im = im.convert('RGBA')
        if im.width > px_w or im.height > px_h:
            im.thumbnail((px_w, px_h), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, format='PNG', optimize=True)
    return out.getvalue()


def _scaled(path, max_w, max_h):
    """(PNG bytes, draw width, draw height) of the logo fitted in max_w x max_h
    points, or None when there is no readable logo."""
    if not path:
        return None
    try:
        from PIL import Image
        with Image.open(path) as im:
            iw, ih = im.size
        if not iw or not ih:
            return None
        scale = min(max_w / iw, max_h / ih)
        w, h = iw * scale, ih * scale
        px_w = max(1, math.ceil(w / 72 * LOGO_DPI))
        px_h = max(1, math.ceil(h / 72 * LOGO_DPI))
        data = _scaled_png(path, os.stat(path).st_mtime_ns, px_w, px_h)
    except Exception:
        logger.warning('PDF logo unreadable: %s', os.path.basename(path))
        return None
    return data, w, h


def _fit(path, max_w, max_h):
    scaled = _scaled(path, max_w, max_h)
    if not scaled:
        return None
    from reportlab.lib.utils import ImageReader
    data, w, h = scaled
    return ImageReader(io.BytesIO(data)), w, h


def logo_image(path, max_w, max_h):
    scaled = _scaled(path, max_w, max_h)
    if not scaled:
        return None
    from reportlab.platypus import Image
    data, w, h = scaled
    try:
        return Image(io.BytesIO(data), width=w, height=h)
    except Exception:
        return None


def logo_header(org=None, center=None, *, width, height=None, logo_w=None):
    from reportlab.lib.units import mm
    from reportlab.platypus import Spacer, Table, TableStyle

    height = height or 16 * mm
    logo_w = logo_w or 34 * mm
    left = logo_image(passmark_logo_path(), logo_w, height) or Spacer(1, 1)
    right = logo_image(institution_logo_path(org), logo_w, height) or Spacer(1, 1)
    # Each logo column is as wide as its logo, so the title sits next to it.
    gap = 4 * mm
    left_w = left.drawWidth + gap if hasattr(left, 'drawWidth') else 0
    right_w = right.drawWidth + gap if hasattr(right, 'drawWidth') else 0
    table = Table(
        [[left, center if center is not None else Spacer(1, 1), right]],
        colWidths=[left_w, width - left_w - right_w, right_w],
    )
    table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (0, 0), (0, 0), 'LEFT'),
        ('ALIGN', (-1, 0), (-1, 0), 'RIGHT'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    return table


def draw_logo(c, path, x, y, max_w, max_h, align='left'):
    fitted = _fit(path, max_w, max_h)
    if not fitted:
        return 0
    reader, w, h = fitted
    if align == 'right':
        dx = x + max_w - w
    elif align == 'center':
        dx = x + (max_w - w) / 2
    else:
        dx = x
    try:
        c.drawImage(reader, dx, y + (max_h - h) / 2, width=w, height=h, mask='auto')
    except Exception:
        return 0
    return w


def draw_logos(c, org, *, left_x, right_x, y, max_w, max_h):
    lw = draw_logo(c, passmark_logo_path(), left_x, y, max_w, max_h, 'left')
    rw = draw_logo(c, institution_logo_path(org), right_x - max_w, y, max_w, max_h, 'right')
    return lw, rw
