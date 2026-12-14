import hashlib
import os
from urllib.parse import urlparse
from PIL import Image
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from apps.core.models import PartnerOrganization

MAX_LOGO_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
ALLOWED_FORMATS = {'PNG', 'JPEG', 'WEBP'}

CACHE_KEY_HOMEPAGE_PARTNERS = 'partners_homepage_v1'
CACHE_KEY_ALL_ACTIVE_PARTNERS = 'partners_all_active_v1'
CACHE_TTL_SECONDS = 3600


def validate_partner_logo(file_obj):
    """Validate uploaded partner logo:
    1. Size capped at 5 MB.
    2. Extension must be in ALLOWED_EXTENSIONS. SVG is explicitly blocked to defend against stored XSS.
    3. Pillow integrity check to ensure image is not corrupt or spoofed.
    Returns:
        (file_size, width, height, checksum_sha256)
    """
    if not file_obj:
        raise ValidationError(_("No logo image provided."))

    # Filename & extension check
    filename = getattr(file_obj, 'name', '') or ''
    ext = os.path.splitext(filename)[1].lower()

    if ext == '.svg' or getattr(file_obj, 'content_type', '') == 'image/svg+xml':
        raise ValidationError(_("SVG files are not permitted for security reasons. Please upload PNG, JPEG, or WEBP."))

    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            _("Unsupported image format '%(ext)s'. Allowed formats: PNG, JPEG, WEBP.") % {'ext': ext}
        )

    # Size check
    file_size = getattr(file_obj, 'size', 0)
    if not file_size:
        try:
            file_obj.seek(0, os.SEEK_END)
            file_size = file_obj.tell()
            file_obj.seek(0)
        except Exception:
            file_size = 0

    if file_size > MAX_LOGO_SIZE_BYTES:
        raise ValidationError(_("Image file too large (%(size).1f MB). Maximum allowed size is 5 MB.") % {
            'size': file_size / (1024 * 1024)
        })

    # Read bytes for checksum and Pillow verification
    try:
        file_obj.seek(0)
        file_bytes = file_obj.read()
        file_obj.seek(0)
    except Exception as exc:
        raise ValidationError(_("Unable to read uploaded file: %(err)s") % {'err': str(exc)})

    if not file_bytes:
        raise ValidationError(_("Uploaded file is empty."))

    checksum = hashlib.sha256(file_bytes).hexdigest()

    # Pillow integrity verification
    try:
        from io import BytesIO
        img = Image.open(BytesIO(file_bytes))
        img.verify()

        # Re-open to fetch dimensions because verify() closes the file
        img = Image.open(BytesIO(file_bytes))
        width, height = img.size
        img_format = (img.format or '').upper()
        if img_format not in ALLOWED_FORMATS:
            raise ValidationError(
                _("Detected file format '%(fmt)s' is not supported. Use PNG, JPEG, or WEBP.") % {'fmt': img_format}
            )
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(_("Invalid or corrupted image file: %(err)s") % {'err': str(exc)})

    return file_size, width, height, checksum


def clean_partner_url(url_string):
    """Normalize and validate website URL:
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


def get_homepage_partners():
    """Return active partners flagged for homepage display, cached."""
    cached = cache.get(CACHE_KEY_HOMEPAGE_PARTNERS)
    if cached is not None:
        return cached

    partners = list(PartnerOrganization.objects.homepage())
    cache.set(CACHE_KEY_HOMEPAGE_PARTNERS, partners, CACHE_TTL_SECONDS)
    return partners


def get_all_active_partners():
    """Return all active, non-deleted partners, cached."""
    cached = cache.get(CACHE_KEY_ALL_ACTIVE_PARTNERS)
    if cached is not None:
        return cached

    partners = list(PartnerOrganization.objects.active())
    cache.set(CACHE_KEY_ALL_ACTIVE_PARTNERS, partners, CACHE_TTL_SECONDS)
    return partners


def invalidate_partner_caches():
    """Clear both homepage and all-active partner cache entries."""
    cache.delete(CACHE_KEY_HOMEPAGE_PARTNERS)
    cache.delete(CACHE_KEY_ALL_ACTIVE_PARTNERS)
