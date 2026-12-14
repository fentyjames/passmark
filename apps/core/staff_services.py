import hashlib
import os
from io import BytesIO
from urllib.parse import urlparse
from PIL import Image
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from apps.core.models import AboutUsConfig, StaffMember

MAX_PHOTO_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
MIN_PHOTO_WIDTH = 100
MIN_PHOTO_HEIGHT = 100
ALLOWED_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
ALLOWED_FORMATS = {'PNG', 'JPEG', 'WEBP'}

CACHE_KEY_HOMEPAGE_STAFF = 'staff_homepage_v1'
CACHE_KEY_ALL_ACTIVE_STAFF = 'staff_all_active_v1'
CACHE_KEY_ABOUT_CONFIG = 'about_config_v1'
CACHE_TTL_SECONDS = 3600


def validate_staff_photo(photo_file):
    """Validate uploaded staff profile photo or About Us banner image:
    1. Size capped at 5 MB.
    2. Extension must be in ALLOWED_EXTENSIONS. SVG is explicitly blocked to defend against stored XSS.
    3. Pillow integrity check to ensure image is not corrupt or spoofed.
    4. Dimensions must be at least 100x100 px.

    Returns:
        (file_size, width, height, checksum_sha256)
    """
    if not photo_file:
        raise ValidationError(_("No photo image provided."))

    filename = getattr(photo_file, 'name', '') or ''
    ext = os.path.splitext(filename)[1].lower()
    content_type = (getattr(photo_file, 'content_type', '') or '').lower()

    if ext == '.svg' or content_type == 'image/svg+xml':
        raise ValidationError(
            _("Invalid image file format: SVG files are not permitted for security reasons. Please upload PNG, JPEG, or WEBP.")
        )

    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            _("Invalid image file format '%(ext)s'. Allowed formats: PNG, JPEG, WEBP.") % {'ext': ext}
        )

    file_size = getattr(photo_file, 'size', 0)
    if not file_size:
        try:
            photo_file.seek(0, os.SEEK_END)
            file_size = photo_file.tell()
            photo_file.seek(0)
        except Exception:
            file_size = 0

    if file_size > MAX_PHOTO_SIZE_BYTES:
        raise ValidationError(
            _("Image file too large (%(size).1f MB). Maximum allowed size is 5 MB.") % {
                'size': file_size / (1024 * 1024),
            }
        )

    try:
        photo_file.seek(0)
        file_bytes = photo_file.read()
        photo_file.seek(0)
    except Exception as exc:
        raise ValidationError(_("Unable to read uploaded file: %(err)s") % {'err': str(exc)})

    if not file_bytes:
        raise ValidationError(_("Uploaded file is empty."))

    if not file_size:
        file_size = len(file_bytes)

    checksum = hashlib.sha256(file_bytes).hexdigest()

    try:
        img = Image.open(BytesIO(file_bytes))
        img.verify()

        # Re-open to inspect dimensions because verify() closes/exhausts the image
        img = Image.open(BytesIO(file_bytes))
        width, height = img.size
        img_format = (img.format or '').upper()
        if img_format not in ALLOWED_FORMATS:
            raise ValidationError(
                _("Invalid image file format '%(fmt)s'. Allowed formats: PNG, JPEG, WEBP.") % {'fmt': img_format}
            )
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(_("Invalid image file format or corrupted image: %(err)s") % {'err': str(exc)})

    if width < MIN_PHOTO_WIDTH or height < MIN_PHOTO_HEIGHT:
        raise ValidationError(
            _("Image does not meet minimum dimensions of %(min_w)dx%(min_h)d pixels (got %(w)dx%(h)d).") % {
                'min_w': MIN_PHOTO_WIDTH,
                'min_h': MIN_PHOTO_HEIGHT,
                'w': width,
                'h': height,
            }
        )

    return file_size, width, height, checksum


MAX_PHOTO_EDGE = 1600
_FORMAT_EXT = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}


def clean_staff_photo(photo_file):
    """Validate an upload with validate_staff_photo(), then re-encode it so
    the file we publish carries no metadata (EXIF/GPS from phone cameras,
    comments, embedded profiles) and cannot double as another file type.
    EXIF orientation is applied first; the longest edge is capped.

    Returns:
        (ContentFile, file_size, width, height, checksum_sha256) of the cleaned image.
    """
    from django.core.files.base import ContentFile
    from PIL import ImageOps

    validate_staff_photo(photo_file)
    photo_file.seek(0)
    try:
        img = Image.open(photo_file)
        fmt = (img.format or '').upper()
        img.load()
        img = ImageOps.exif_transpose(img)
    except Exception:
        raise ValidationError(_("Invalid image file format or corrupted image."))
    if max(img.size) > MAX_PHOTO_EDGE:
        img.thumbnail((MAX_PHOTO_EDGE, MAX_PHOTO_EDGE))

    out = BytesIO()
    if fmt == 'JPEG':
        img.convert('RGB').save(out, format='JPEG', quality=88, optimize=True)
    elif fmt == 'WEBP':
        img.save(out, format='WEBP', quality=88)
    else:
        fmt = 'PNG'
        if img.mode not in ('RGB', 'RGBA', 'L', 'LA', 'P'):
            img = img.convert('RGBA')
        img.save(out, format='PNG', optimize=True)
    data = out.getvalue()
    width, height = img.size
    return (ContentFile(data, name='photo' + _FORMAT_EXT[fmt]), len(data), width, height,
            hashlib.sha256(data).hexdigest())


def clean_staff_url(url_string):
    """Normalize and validate staff profile social URL:
    - Strips whitespace.
    - Allows empty string.
    - Only allows http:// or https:// schemes.
    - Rejects javascript:, data:, vbscript:, etc.
    """
    if not url_string:
        return ''

    cleaned = str(url_string).strip()
    if not cleaned:
        return ''

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()

    if scheme not in ('http', 'https'):
        raise ValidationError(
            _("Invalid URL scheme '%(scheme)s'. Only http:// and https:// links are permitted.") % {'scheme': scheme}
        )

    if not parsed.netloc:
        raise ValidationError(_("Invalid URL. A domain or host name is required."))

    return cleaned


def get_homepage_staff():
    """Return active staff members flagged for homepage display, cached."""
    cached = cache.get(CACHE_KEY_HOMEPAGE_STAFF)
    if cached is not None:
        return cached

    staff = list(StaffMember.objects.homepage())
    cache.set(CACHE_KEY_HOMEPAGE_STAFF, staff, CACHE_TTL_SECONDS)
    return staff


def get_all_active_staff():
    """Return all active, non-deleted staff members, cached."""
    cached = cache.get(CACHE_KEY_ALL_ACTIVE_STAFF)
    if cached is not None:
        return cached

    staff = list(StaffMember.objects.active())
    cache.set(CACHE_KEY_ALL_ACTIVE_STAFF, staff, CACHE_TTL_SECONDS)
    return staff


def get_about_config():
    """Return the singleton AboutUsConfig instance, cached."""
    cached = cache.get(CACHE_KEY_ABOUT_CONFIG)
    if cached is not None:
        return cached

    config = AboutUsConfig.get_solo()
    cache.set(CACHE_KEY_ABOUT_CONFIG, config, CACHE_TTL_SECONDS)
    return config


def invalidate_staff_caches():
    """Clear homepage staff, all-active staff, and About Us config cache entries."""
    cache.delete(CACHE_KEY_HOMEPAGE_STAFF)
    cache.delete(CACHE_KEY_ALL_ACTIVE_STAFF)
    cache.delete(CACHE_KEY_ABOUT_CONFIG)
