"""Logos and headers for generated PassMark Online PDFs (reports, receipts, printouts)."""
import logging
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


def _fit(path, max_w, max_h):
    if not path:
        return None
    try:
        from reportlab.lib.utils import ImageReader
        reader = ImageReader(path)
        iw, ih = reader.getSize()
    except Exception:
        logger.warning('PDF logo unreadable: %s', os.path.basename(path))
        return None
    if not iw or not ih:
        return None
    scale = min(max_w / iw, max_h / ih)
    return reader, iw * scale, ih * scale


def logo_image(path, max_w, max_h):
    fitted = _fit(path, max_w, max_h)
    if not fitted:
        return None
    from reportlab.platypus import Image
    try:
        return Image(path, width=fitted[1], height=fitted[2])
    except Exception:
        return None


def logo_header(org=None, center=None, *, width, height=None, logo_w=None):
    from reportlab.lib.units import mm
    from reportlab.platypus import Spacer, Table, TableStyle

    height = height or 16 * mm
    logo_w = logo_w or 34 * mm
    left = logo_image(passmark_logo_path(), logo_w, height) or Spacer(1, 1)
    right = logo_image(institution_logo_path(org), logo_w, height) or Spacer(1, 1)
    table = Table(
        [[left, center if center is not None else Spacer(1, 1), right]],
        colWidths=[logo_w, width - 2 * logo_w, logo_w],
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
