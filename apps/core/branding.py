"""Platform logo: validation, storage and the cached public read.

The logo is uploaded on ``/admin-tools/hero-images/`` ("Platform logo") and
stored as a re-encoded PNG (metadata stripped, at most ``MAX_SIDE`` px, alpha
kept) so every consumer can use it as is: the page templates through the
``platform_logo_url`` context variable, printed pages through
``{% print_brand %}`` and ReportLab PDFs through ``apps.core.pdf_branding``.

``logo_url()`` / ``logo_path()`` return ``''`` when no logo is set or its
file is missing, and callers then fall back to the built-in mark. The value is
cached; every save/delete of ``PlatformBrandingConfig`` clears it.
"""
import hashlib
import logging
import os
from io import BytesIO

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.utils.translation import gettext as _
from PIL import Image, ImageOps

from apps.core.models import PlatformBrandingConfig

logger = logging.getLogger(__name__)

MAX_BYTES = 2 * 1024 * 1024  # 2 MB
MIN_SIDE = 64                # smaller logos blur in the header and in PDFs
MAX_SIDE = 1024              # stored copy is scaled down to this
ALLOWED_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
ALLOWED_FORMATS = {'PNG', 'JPEG', 'WEBP'}

CACHE_KEY = 'platform_branding_v1'
CACHE_TTL = 300


def validate_logo(file_obj):
    """Check one upload. Returns ``(file_size, width, height, checksum)``.

    Extension, size, then a Pillow decode (a renamed file of another type is
    refused). SVG is never accepted: it can carry script and ReportLab cannot
    draw it.
    """
    if not file_obj:
        raise ValidationError(_("Choose a logo file."))
    ext = os.path.splitext(getattr(file_obj, 'name', '') or '')[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(_("Use a PNG, JPEG or WEBP logo."))
    if (getattr(file_obj, 'size', 0) or 0) > MAX_BYTES:
        raise ValidationError(_("This logo is larger than 2 MB."))
    file_obj.seek(0)
    data = file_obj.read()
    file_obj.seek(0)
    if not data:
        raise ValidationError(_("The file is empty."))
    try:
        Image.open(BytesIO(data)).verify()
        img = Image.open(BytesIO(data))
        fmt = (img.format or '').upper()
        width, height = img.size
    except Exception:
        raise ValidationError(_("This file is not a readable picture."))
    if fmt not in ALLOWED_FORMATS:
        raise ValidationError(_("Use a PNG, JPEG or WEBP logo."))
    if min(width, height) < MIN_SIDE:
        raise ValidationError(_("This logo is too small (%(w)s × %(h)s px). Use one at least %(min)s px on each side.")
                              % {'w': width, 'h': height, 'min': MIN_SIDE})
    return len(data), width, height, hashlib.sha256(data).hexdigest()


def _normalised_png(file_obj):
    """Re-encode as PNG (alpha kept, EXIF orientation applied, metadata dropped)."""
    file_obj.seek(0)
    img = ImageOps.exif_transpose(Image.open(file_obj))
    if img.mode not in ('RGB', 'RGBA'):
        img = img.convert('RGBA' if 'A' in img.getbands() or img.mode == 'P' else 'RGB')
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    out = BytesIO()
    img.save(out, 'PNG', optimize=True)
    return ContentFile(out.getvalue(), name='logo.png'), img.size


def apply_logo(cfg, file_obj, meta):
    """Store the validated ``file_obj`` on ``cfg`` (not saved). Returns old file names to delete."""
    _size, _w, _h, checksum = meta
    old = [cfg.logo.name] if cfg.logo else []
    content, (width, height) = _normalised_png(file_obj)
    cfg.logo.save('logo.png', content, save=False)
    cfg.width, cfg.height = width, height
    cfg.file_size = content.size
    cfg.checksum = checksum
    return old


def delete_files(names):
    from django.core.files.storage import default_storage
    for name in names:
        try:
            default_storage.delete(name)
        except Exception:
            pass


def _load():
    try:
        cfg = PlatformBrandingConfig.objects.filter(pk=1).first()
    except Exception:  # table missing before migrate
        return {'url': '', 'path': ''}
    if cfg is None or not cfg.logo:
        return {'url': '', 'path': ''}
    try:
        path = cfg.logo.path
    except Exception:
        path = ''
    if path and not os.path.isfile(path):
        logger.warning('Platform logo file is missing: %s', cfg.logo.name)
        return {'url': '', 'path': ''}
    try:
        url = cfg.logo.url
    except Exception:
        url = ''
    if url and cfg.checksum:
        url = f'{url}?v={cfg.checksum[:10]}'  # new upload → new URL, no stale browser cache
    return {'url': url, 'path': path}


def _state():
    try:
        state = cache.get(CACHE_KEY)
    except Exception:
        state = None
    if state is None:
        state = _load()
        try:
            cache.set(CACHE_KEY, state, CACHE_TTL)
        except Exception:
            pass
    return state


def logo_url():
    """Public URL of the uploaded platform logo ('' when none)."""
    return _state().get('url', '')


def logo_path():
    """Filesystem path of the uploaded platform logo ('' when none or missing)."""
    return _state().get('path', '')


def clear_cache():
    try:
        cache.delete(CACHE_KEY)
    except Exception:
        pass


def payload(cfg):
    has = bool(cfg.logo)
    return {
        'has_logo': has,
        'url': logo_url() if has else '',
        'width': cfg.width if has else 0,
        'height': cfg.height if has else 0,
        'file_size': cfg.file_size if has else 0,
        'updated_at': cfg.updated_at.isoformat() if has and cfg.updated_at else '',
    }


@receiver(post_save, sender=PlatformBrandingConfig)
@receiver(post_delete, sender=PlatformBrandingConfig)
def _branding_changed(sender, **kwargs):
    clear_cache()
