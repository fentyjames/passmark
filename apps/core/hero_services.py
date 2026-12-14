"""Homepage hero background carousel: validation, optimisation, public list.

The public hero (``templates/index.html``) shows the active images from
``get_hero_slides()``. With the carousel switched off or no active image it
returns ``[]`` and the hero keeps its default theme gradient — nothing about
the default changes. The list is cached; every save/delete of a
``HeroBackgroundImage`` or ``HeroCarouselConfig`` clears it (signals below),
including changes made in Django admin or the shell.
"""
import hashlib
import re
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

from apps.core.models import HeroBackgroundImage, HeroCarouselConfig

logger = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_FILES_PER_UPLOAD = 20
ALLOWED_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
ALLOWED_FORMATS = {'JPEG', 'PNG', 'WEBP'}
MIN_WIDTH = 800           # smaller pictures look blurry across a full-width hero
DISPLAY_MAX_WIDTH = 1920  # optimised copy served to visitors
DISPLAY_QUALITY = 78

CACHE_KEY = 'hero_slides_v3'
CACHE_TTL = 300


def validate_hero_image(file_obj):
    """Check one upload. Returns ``(file_size, width, height, checksum)``.

    Extension, size, then a Pillow decode (so a renamed file of another type is
    refused) and a minimum width. SVG is never accepted.
    """
    if not file_obj:
        raise ValidationError(_("No image was provided."))
    name = getattr(file_obj, 'name', '') or ''
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(_("Use a JPEG, PNG or WEBP picture."))
    size = getattr(file_obj, 'size', 0) or 0
    if size > MAX_BYTES:
        raise ValidationError(_("This picture is larger than 10 MB."))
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
        raise ValidationError(_("Use a JPEG, PNG or WEBP picture."))
    if width < MIN_WIDTH:
        raise ValidationError(_("This picture is too small (%(w)s px wide). Use one at least %(min)s px wide.")
                              % {'w': width, 'min': MIN_WIDTH})
    return len(data), width, height, hashlib.sha256(data).hexdigest()


def build_display_copy(file_obj):
    """Return a ``ContentFile`` WebP copy at most ``DISPLAY_MAX_WIDTH`` wide, or None."""
    try:
        file_obj.seek(0)
        img = Image.open(file_obj)
        img = ImageOps.exif_transpose(img)
        if img.mode not in ('RGB', 'RGBA'):
            img = img.convert('RGB')
        if img.width > DISPLAY_MAX_WIDTH:
            img = img.resize((DISPLAY_MAX_WIDTH, round(img.height * DISPLAY_MAX_WIDTH / img.width)),
                             Image.LANCZOS)
        out = BytesIO()
        img.save(out, 'WEBP', quality=DISPLAY_QUALITY, method=4)
        file_obj.seek(0)
        return ContentFile(out.getvalue(), name='display.webp')
    except Exception as exc:  # the original is still served
        logger.warning('Hero image optimisation failed: %s', exc.__class__.__name__)
        try:
            file_obj.seek(0)
        except Exception:
            pass
        return None


def apply_upload(hero, file_obj, meta):
    """Store ``file_obj`` (already validated, ``meta`` from validate) on ``hero``."""
    file_size, width, height, checksum = meta
    old_files = [f.name for f in (hero.image, hero.display_image) if f]
    hero.image = file_obj
    hero.file_size, hero.width, hero.height, hero.checksum = file_size, width, height, checksum
    display = build_display_copy(file_obj)
    if display is not None:
        hero.display_image.save('display.webp', display, save=False)
        hero.display_size = display.size
    else:
        hero.display_image = None
        hero.display_size = 0
    return old_files


def delete_files(names):
    from django.core.files.storage import default_storage
    for name in names:
        try:
            default_storage.delete(name)
        except Exception:
            pass


# ── Hero colour (default / solid / gradient) ─────────────────────────────
# The hero text is white, so every custom colour must keep at least 4.5:1
# contrast with white (WCAG AA for the body-size hero text).
MIN_CONTRAST = 4.5
_HEX = re.compile(r'^#[0-9a-fA-F]{6}$')


def clean_hex(value):
    """Return a lower-case ``#rrggbb`` or raise ValidationError. Only this
    exact shape is ever put into the page's ``style`` attribute."""
    v = (value or '').strip()
    if len(v) == 4 and v.startswith('#'):
        v = '#' + ''.join(c * 2 for c in v[1:])
    if not _HEX.match(v):
        raise ValidationError(_("Enter a colour like #1e3a8a."))
    return v.lower()


def contrast_with_white(hex_color):
    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    lum = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
    return 1.05 / (lum + 0.05)


def require_readable(hex_color):
    if contrast_with_white(hex_color) < MIN_CONTRAST:
        raise ValidationError(_("%(c)s is too light: the white homepage text would be hard to read. "
                                "Choose a darker colour.") % {'c': hex_color})
    return hex_color


def hero_background(cfg):
    """``{'mode', 'css', 'animate'}`` for the public hero; css '' = theme default."""
    if cfg is None or cfg.bg_mode == cfg.BG_DEFAULT:
        return {'mode': 'default', 'css': '', 'animate': False}
    try:
        if cfg.bg_mode == cfg.BG_SOLID:
            return {'mode': 'solid', 'css': clean_hex(cfg.solid_color), 'animate': False}
        if cfg.bg_mode == cfg.BG_GRADIENT:
            a, b = clean_hex(cfg.gradient_start), clean_hex(cfg.gradient_end)
            angle = cfg.gradient_angle if cfg.gradient_angle in cfg.ANGLE_CHOICES else 160
            return {'mode': 'gradient', 'css': f'linear-gradient({angle}deg, {a} 0%, {b} 100%)',
                    'animate': bool(cfg.gradient_animate)}
    except ValidationError:
        pass  # a bad stored value falls back to the default
    return {'mode': 'default', 'css': '', 'animate': False}


def get_carousel_config():
    try:
        return HeroCarouselConfig.get_solo()
    except Exception:
        return None


def get_hero_slides():
    """Public slide list ``[{url, title}]`` (cached). ``[]`` = default hero."""
    cached = cache.get(CACHE_KEY)
    if cached is not None:
        return cached
    data = {'slides': [], 'interval': 6, 'bg': hero_background(None)}
    try:
        cfg = HeroCarouselConfig.get_solo()
        data['interval'] = cfg.interval_seconds
        data['bg'] = hero_background(cfg)
        if cfg.enabled:
            show_captions = cfg.show_captions
            data['slides'] = [{'url': h.display_url, 'title': h.title,
                               'caption': h.caption if show_captions else ''}
                              for h in HeroBackgroundImage.active() if h.image]
            data['has_captions'] = any(s['caption'] for s in data['slides'])
    except Exception as exc:  # never let this break the homepage
        logger.warning('Hero slides unavailable: %s', exc.__class__.__name__)
        return {'slides': [], 'interval': 6, 'bg': hero_background(None)}
    cache.set(CACHE_KEY, data, CACHE_TTL)
    return data


def clear_cache():
    cache.delete(CACHE_KEY)


def hero_payload(h):
    """Row shape the management page renders (list and card views)."""
    return {
        'id': str(h.id),
        'title': h.title,
        'description': h.description,
        'caption': h.caption,
        'display_order': h.display_order,
        'is_active': h.is_active,
        'url': h.display_url,
        'original_url': h.image_url,
        'file_size': h.file_size,
        'display_size': h.display_size,
        'width': h.width,
        'height': h.height,
        'created_at': h.created_at.isoformat() if h.created_at else None,
    }


@receiver(post_save, sender=HeroBackgroundImage)
@receiver(post_delete, sender=HeroBackgroundImage)
@receiver(post_save, sender=HeroCarouselConfig)
def _bust_cache(sender, **kwargs):
    clear_cache()
