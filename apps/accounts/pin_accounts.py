"""Email-free child accounts that sign in with a username and a 6-digit PIN.

The PIN is stored only through ``set_password``; it is never logged or audited.
"""
import re
import secrets
import unicodedata

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from .models import User

PIN_EMAIL_DOMAIN = 'pin.invalid'
PIN_LENGTH = 6
_WEAK_PINS = {'123456', '654321'}


def placeholder_email(username):
    return f'{username}@{PIN_EMAIL_DOMAIN}'


def is_placeholder_email(email):
    return (email or '').strip().lower().endswith('@' + PIN_EMAIL_DOMAIN)


def _ascii_letters(text):
    folded = unicodedata.normalize('NFKD', text or '')
    return re.sub(r'[^a-z0-9]', '', folded.encode('ascii', 'ignore').decode().lower())


def _taken(candidate):
    return User.objects.filter(username__iexact=candidate).exists()


def generate_username(first_name, last_name):
    words = (first_name or '').split()
    first = _ascii_letters(words[0]) if words else ''
    last = _ascii_letters(last_name)
    base = ''
    if first:
        base = f'{first}.{last[0]}' if last else first
        base = base[:26]
        if len(base) < 3:
            base = (base + 'xx')[:3]
    if not base:
        while True:
            candidate = f'student{secrets.randbelow(10000):04d}'
            if not _taken(candidate):
                return candidate
    candidate, n = base, 1
    while _taken(candidate):
        n += 1
        candidate = f'{base}{n}'
    return candidate


def generate_pin():
    while True:
        pin = ''.join(str(secrets.randbelow(10)) for _i in range(PIN_LENGTH))
        try:
            validate_child_pin(pin)
        except ValidationError:
            continue
        return pin


def validate_child_pin(pin):
    pin = pin or ''
    if len(pin) != PIN_LENGTH or not (pin.isascii() and pin.isdigit()):
        raise ValidationError(_('The PIN must be exactly 6 digits.'))
    if len(set(pin)) == 1 or pin in _WEAK_PINS:
        raise ValidationError(_('That PIN is too easy to guess. Choose another.'))


def create_pin_child(*, first_name, last_name, organization, pin=None):
    if pin is None:
        pin = generate_pin()
    else:
        validate_child_pin(pin)
    username = generate_username(first_name, last_name)
    user = User(
        email=placeholder_email(username), username=username,
        first_name=(first_name or '').strip(), last_name=(last_name or '').strip(),
        role=User.ROLE_STUDENT, status=User.STATUS_ACTIVE, pin_login=True,
        organization=organization,
    )
    user.set_password(pin)
    user.save()
    return user, pin


def set_new_pin(child):
    """New PIN for a child; unlocks the account. Caller audits and revokes sessions."""
    pin = generate_pin()
    child.set_password(pin)
    child.save(update_fields=['password'])
    child.unlock_account()
    return pin


def reset_pin(actor, child, *, request=None):
    """New PIN for `child` (unlocked), all their sign-ins ended, one audit row without the PIN.
    Returns the plain PIN for the one-time reveal. Caller checks permission."""
    from django.db import transaction

    from . import sessions
    from .audit_chain import record_admin_action
    from .models import LoginSession

    with transaction.atomic():
        pin = set_new_pin(child)
        sessions.revoke_all_for_user(actor, child, reason=LoginSession.REASON_ADMIN,
                                     request=request, audit=False)
        record_admin_action(actor, 'PIN_RESET', 'user', str(child.pk), request=request,
                            extra={'username': child.username})
    return pin
