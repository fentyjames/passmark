"""Phone numbers: normalise to E.164 and mask for display.

Deliberately small (no `phonenumbers` dependency): it checks shape, not
whether a number is allocated. The default country code comes from
settings.PHONE_DEFAULT_COUNTRY_CODE ('232', Sierra Leone) so a number typed
the local way ("076 123456") still normalises, and any number written with
"+" or "00" keeps its own country code -- nothing here is Sierra-Leone-only.
"""
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

_STRIP = re.compile(r'[\s\-\(\)\.]')
_E164 = re.compile(r'^\+[1-9]\d{7,14}$')


def _local_lengths():
    # National significant number lengths for the default country.
    return set(getattr(settings, 'PHONE_LOCAL_NSN_LENGTHS', (8,)))


def normalize_phone(value, country_code=None):
    """Return the E.164 form of `value`, '' for blank input, or raise
    ValidationError for something that cannot be a phone number."""
    raw = _STRIP.sub('', str(value or '').strip())
    if not raw:
        return ''
    cc = str(country_code or getattr(settings, 'PHONE_DEFAULT_COUNTRY_CODE', '232')).lstrip('+')
    if raw.startswith('00'):
        raw = '+' + raw[2:]
    if raw.startswith('+'):
        candidate = raw
    elif not raw.isdigit():
        raise ValidationError(_('Enter a valid phone number.'), code='invalid_phone')
    elif raw.startswith('0'):
        # National trunk prefix: 0XX XXXXXX -> +cc XX XXXXXX
        nsn = raw[1:]
        if _local_lengths() and len(nsn) not in _local_lengths():
            raise ValidationError(_('Enter a valid phone number.'), code='invalid_phone')
        candidate = f'+{cc}{nsn}'
    elif raw.startswith(cc) and len(raw) > len(cc) + 6:
        candidate = '+' + raw
    elif len(raw) in _local_lengths():
        candidate = f'+{cc}{raw}'
    else:
        raise ValidationError(_('Enter a valid phone number.'), code='invalid_phone')
    if not _E164.match(candidate):
        raise ValidationError(_('Enter a valid phone number.'), code='invalid_phone')
    if candidate.startswith(f'+{cc}') and _local_lengths() \
            and len(candidate) - 1 - len(cc) not in _local_lengths():
        raise ValidationError(_('Enter a valid phone number.'), code='invalid_phone')
    return candidate


def mask_phone(value):
    """'+23276123456' -> '+232 •••• 456'. Safe for dashboards and logs."""
    v = str(value or '')
    if len(v) < 6:
        return '••••' if v else ''
    return f'{v[:4]} •••• {v[-3:]}'
