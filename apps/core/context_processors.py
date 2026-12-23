"""Template context processors for PassMark Online."""
import json

from django.core.cache import cache
from django.utils.translation import gettext_lazy as _

_PREFIXES = (
    ('/teach/', ('teach', _('Teaching workspace'))),
    ('/admin-tools/', ('admin', _('Administration'))),
)


def platform_branding(request):
    """``platform_logo_url``: the uploaded platform logo ('' keeps the built-in "P" mark)."""
    try:
        from apps.core.branding import logo_url
        return {'platform_logo_url': logo_url()}
    except Exception:
        return {'platform_logo_url': ''}


def social_login(request):
    """``SOCIAL_LOGIN``: which Google/Apple buttons this page may show, with
    their public IDs. Lazy, so other pages never pay for it."""
    from django.utils.functional import SimpleLazyObject
    from apps.accounts import social_auth
    return {'SOCIAL_LOGIN': SimpleLazyObject(lambda: social_auth.page_config(request))}


def workspace(request):
    path = request.path or '/'
    for prefix, (key, label) in _PREFIXES:
        if path.startswith(prefix):
            return {'workspace': key, 'workspace_label': label}
    return {'workspace': '', 'workspace_label': ''}


def accessibility(request):
    from apps.analytics.accessibility_defaults import get_accessibility_defaults
    try:
        defaults = cache.get_or_set('accessibility.defaults', get_accessibility_defaults, 300)
    except Exception:
        defaults = get_accessibility_defaults()
    pref = None
    if request.user.is_authenticated:
        from apps.accounts.models import UserPreference
        pref = getattr(request.user, 'preferences', None)
        if pref is None:
            pref, _created = UserPreference.objects.get_or_create(user=request.user)
    pref_data = {
        'font_size': pref.font_size if pref else defaults['default_font_size'],
        'width_mode': pref.width_mode if pref else defaults['default_width_mode'],
        'high_readability': pref.high_readability if pref else defaults['default_high_readability'],
        'reading_assistance': pref.reading_assistance if pref else defaults['default_reading_assistance'],
        'senior_friendly': pref.senior_friendly if pref else defaults['default_senior_friendly'],
    }
    return {
        'user_preference': pref_data,
        'accessibility_defaults': defaults,
        'accessibility_defaults_json': json.dumps(defaults),
        'user_preference_json': json.dumps(pref_data),
    }


def ai_status(request):
    from . import runtime_config
    return {'ai_enabled': runtime_config.ai_enabled()}


def social_media(request):
    from . import runtime_config
    return {'social_media_links': runtime_config.social_media()}


def contact_details(request):
    from .contact_box import get_footer_contact
    return {'footer_contact': get_footer_contact()}


def countries(request):
    from .countries import DEFAULT_COUNTRY, get_country_list
    return {
        'all_countries': get_country_list(),
        'default_country': DEFAULT_COUNTRY,
    }
