"""Contact details: the homepage contact box, the footer contact block and the
superadmin settings page.

Page: ``/admin-tools/contact-box/`` (superadmin only, plain form POST, audited
as ``CONTACT_BOX_SETTINGS``). The homepage reads only ``get_contact_box()`` and
the public footer only ``get_footer_contact()`` (context processor
``contact_details``); both come from one cache entry cleared by the model's
post_save signal. The address is footer-only; ``enabled`` switches only the box.

Visitors can close the box; the browser remembers that per settings version
(``version`` = last-saved timestamp), so the box comes back once after the
details change.
"""
import logging
import re

from django.contrib.auth.views import redirect_to_login
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import _is_superadmin, resolve_request_user
from apps.core.models import ContactBoxConfig

logger = logging.getLogger(__name__)

CACHE_KEY = 'contact_details_v1'
CACHE_TTL = 300
_PHONE_RE = re.compile(r'^\+?[0-9 ()\-./]{3,30}$')
ADDRESS_MAX_LINES = 4

TEXT_FIELDS = ('title', 'intro', 'phone_1_label', 'phone_2_label', 'email_1_label', 'email_2_label',
               'other_1_label', 'other_1', 'other_2_label', 'other_2')
PHONE_FIELDS = ('phone_1', 'phone_2')
EMAIL_FIELDS = ('email_1', 'email_2')
ALL_FIELDS = TEXT_FIELDS + PHONE_FIELDS + EMAIL_FIELDS + ('address',)


def _one_line(value):
    return ' '.join((value or '').split())


def tel_href(phone):
    """``tel:`` target: keep a leading + and the digits only."""
    digits = re.sub(r'\D', '', phone or '')
    return ('+' if (phone or '').strip().startswith('+') else '') + digits


def _payload(cfg):
    return {'enabled': cfg.enabled, **{f: getattr(cfg, f) for f in ALL_FIELDS}}


def _entries(cfg):
    phones = [{'label': getattr(cfg, f'{f}_label'), 'value': getattr(cfg, f), 'href': 'tel:' + tel_href(getattr(cfg, f))}
              for f in PHONE_FIELDS if getattr(cfg, f)]
    emails = [{'label': getattr(cfg, f'{f}_label'), 'value': getattr(cfg, f), 'href': 'mailto:' + getattr(cfg, f)}
              for f in EMAIL_FIELDS if getattr(cfg, f)]
    others = [{'label': getattr(cfg, f'{f}_label'), 'value': getattr(cfg, f)}
              for f in ('other_1', 'other_2') if getattr(cfg, f)]
    return phones, emails, others


def build_box(cfg):
    """Homepage box (no address), or ``None`` when nothing should be shown."""
    if cfg is None or not cfg.enabled:
        return None
    phones, emails, others = _entries(cfg)
    if not (phones or emails or others):
        return None
    return {
        'title': cfg.title or _("Contact us"),
        'intro': cfg.intro,
        'phones': phones,
        'emails': emails,
        'others': others,
        'version': str(int(cfg.updated_at.timestamp())) if cfg.updated_at else '0',
    }


def build_footer(cfg):
    """Footer contact block (everything, address included), or ``None``."""
    if cfg is None:
        return None
    phones, emails, others = _entries(cfg)
    address = [line for line in (cfg.address or '').splitlines() if line.strip()]
    if not (phones or emails or others or address):
        return None
    return {'phones': phones, 'emails': emails, 'others': others, 'address_lines': address}


def _details():
    cached = cache.get(CACHE_KEY)
    if cached is not None:
        return cached
    try:
        cfg = ContactBoxConfig.objects.filter(pk=1).first()
        data = {'box': build_box(cfg), 'footer': build_footer(cfg)}
    except Exception as exc:  # never let this break a public page
        logger.warning('Contact details unavailable: %s', exc.__class__.__name__)
        return {'box': None, 'footer': None}
    cache.set(CACHE_KEY, data, CACHE_TTL)
    return data


def get_contact_box():
    """Cached homepage box; ``None`` = no box. Never raises."""
    return _details()['box']


def get_footer_contact():
    """Cached footer contact block; ``None`` = nothing to show. Never raises."""
    return _details()['footer']


def clear_cache():
    cache.delete(CACHE_KEY)


@receiver(post_save, sender=ContactBoxConfig)
def _bust_cache(sender, **kwargs):
    clear_cache()


def clean_settings(post):
    """Validate a settings POST. Returns ``(values, errors)``; errors are ``{field: message}``."""
    values, errors = {}, {}
    limits = {f.name: f.max_length for f in ContactBoxConfig._meta.fields if getattr(f, 'max_length', None)}
    for field in ALL_FIELDS:
        if field == 'address':
            lines = [_one_line(line) for line in (post.get(field) or '').splitlines()]
            value = '\n'.join(line for line in lines if line)
            if sum(1 for line in lines if line) > ADDRESS_MAX_LINES:
                errors[field] = _("Keep the address to %(n)s lines or fewer.") % {'n': ADDRESS_MAX_LINES}
        else:
            value = _one_line(post.get(field))
        if len(value) > limits[field] and field not in errors:
            errors[field] = _("Keep this to %(n)s characters or fewer.") % {'n': limits[field]}
        values[field] = value
    for field in PHONE_FIELDS:
        if values[field] and field not in errors and (
                not _PHONE_RE.match(values[field]) or len(re.sub(r'\D', '', values[field])) < 3):
            errors[field] = _("Enter a phone number using digits, spaces and an optional leading +.")
    for field in EMAIL_FIELDS:
        if values[field] and field not in errors:
            try:
                validate_email(values[field])
            except ValidationError:
                errors[field] = _("Enter a valid email address.")
    if not values['title']:
        values['title'] = _("Contact us")
    values['enabled'] = str(post.get('enabled', '')).lower() in ('true', '1', 'on')
    return values, errors


def contact_box_settings(request):
    user = resolve_request_user(request)
    if user is None or not getattr(user, 'is_authenticated', False):
        return redirect_to_login(request.get_full_path())
    if not _is_superadmin(user):
        raise PermissionDenied
    cfg = ContactBoxConfig.get_solo()
    errors = {}
    form = _payload(cfg)
    if request.method == 'POST':
        values, errors = clean_settings(request.POST)
        form = values
        if not errors:
            before = _payload(cfg)
            for key, value in values.items():
                setattr(cfg, key, value)
            cfg.save()
            record_admin_action(user, 'CONTACT_BOX_SETTINGS', 'contact_box_config', '1',
                                before=before, after=_payload(cfg), request=request)
            return redirect(request.path + '?saved=1')
    return render(request, 'admin_tools/contact_box.html', {
        'form': form,
        'errors': errors,
        'saved': request.GET.get('saved') == '1' and request.method == 'GET',
        'box': build_box(cfg),
    }, status=400 if errors else 200)
