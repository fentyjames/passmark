"""Admin-configurable accessibility defaults, stored as SystemConfig rows
under the 'accessibility.*' key namespace. Self-corrects against a
misconfigured min/max/default combination so a bad admin edit can't break
font sizing app-wide — see CLAUDE.md §0 on SystemConfig for the reuse
rationale.
"""
from .models import SystemConfig

DEFAULTS = {
    'default_font_size': 16,
    'min_font_size': 12,
    'max_font_size': 28,
    'default_width_mode': 'standard',
    'default_high_readability': False,
    'default_reading_assistance': False,
    'default_senior_friendly': False,
}


def _as_int(value, fallback):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def get_accessibility_defaults():
    values = dict(DEFAULTS)
    rows = SystemConfig.objects.filter(
        key__startswith='accessibility.', is_active=True
    ).values_list('key', 'value')
    for key, value in rows:
        short = key.split('.', 1)[1]
        if short not in values:
            continue
        if short in ('default_font_size', 'min_font_size', 'max_font_size'):
            values[short] = _as_int(value, DEFAULTS[short])
        elif short == 'default_width_mode':
            values[short] = value if value in ('standard', 'wide') else DEFAULTS[short]
        else:
            values[short] = bool(value)

    lo, hi = values['min_font_size'], values['max_font_size']
    if lo > hi:
        lo, hi = hi, lo
    values['min_font_size'], values['max_font_size'] = lo, hi
    values['default_font_size'] = min(max(values['default_font_size'], lo), hi)

    return values
