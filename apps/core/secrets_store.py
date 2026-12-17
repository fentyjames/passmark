"""API keys and passwords for System configuration (/admin-tools/system-config/).

A secret comes from one of two places, in this order:
1. its environment variable (settings/.env) -- the preferred home; the page
   then shows it as "set in the server configuration" and can't change it;
2. a `SystemSecret` row, Fernet-encrypted with CONFIG_ENCRYPTION_KEY (or a
   key derived from DATA_SECRET_KEY when that is empty).

Rules kept here and nowhere else:
* a secret's value only leaves this module through `get_secret()`, for the
  server code that sends it to its provider -- never to an API response,
  the audit log, a log line or a template;
* `status()` is all the page sees: set or not, where from, and the last four
  characters of keys long enough that four characters reveal nothing useful;
* every save or removal is a hash-chained audit row naming the secret only;
* `.env` is never written.
"""
import base64
import logging

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DatabaseError

from apps.core.keys import data_key

logger = logging.getLogger(__name__)

# secret name -> the settings/.env variable that overrides it
SECRETS = {
    'sms.api_key': 'SMS_HTTP_API_KEY',
    'sms.webhook_secret': 'SMS_WEBHOOK_SECRET',
    'email.password': 'EMAIL_HOST_PASSWORD',
    'ai.openai.api_key': 'OPENAI_API_KEY',
    'ai.anthropic.api_key': 'ANTHROPIC_API_KEY',
    'ai.gemini.api_key': 'GEMINI_API_KEY',
}

MIN_LENGTH = 8
MAX_LENGTH = 512
HINT_MIN_LENGTH = 20


def _derive(material, salt):
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt,
               info=b'fernet-key').derive(material.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def _fernet():
    """MultiFernet: the first CONFIG_ENCRYPTION_KEY encrypts; every listed key
    and the DATA_SECRET_KEY-derived key decrypt, so a key can be rotated with
    `manage.py reencrypt_config_secrets` without losing saved secrets."""
    keys = [k.strip() for k in (getattr(settings, 'CONFIG_ENCRYPTION_KEY', '') or '').split(',') if k.strip()]
    fernets = []
    for k in keys:
        try:
            fernets.append(Fernet(k.encode()))      # a real Fernet key
        except (ValueError, TypeError):
            fernets.append(_derive(k, b'core.secrets.key'))   # any passphrase
    fernets.append(_derive(data_key(), b'core.secrets'))
    return MultiFernet(fernets)


def _model():
    from apps.analytics.models import SystemSecret
    return SystemSecret


def _known(name):
    if name not in SECRETS:
        raise KeyError(name)


def _env_value(name):
    return getattr(settings, SECRETS[name], '') or ''


def _stored_row(name):
    try:
        return _model().objects.filter(key=name).first()
    except DatabaseError:   # before migrations have run
        return None


def get_secret(name):
    """The value for server-side use only ('' when unset or unreadable)."""
    _known(name)
    env = _env_value(name)
    if env:
        return env
    row = _stored_row(name)
    if row is None:
        return ''
    try:
        return _fernet().decrypt(bytes(row.ciphertext)).decode()
    except (InvalidToken, TypeError, ValueError):
        logger.warning('Saved secret %s cannot be decrypted (encryption key changed?)', name)
        return ''


def status(name):
    """{set, source: env|stored|none, hint, readable} -- safe for the page."""
    _known(name)
    if _env_value(name):
        return {'set': True, 'source': 'env', 'hint': '', 'readable': True,
                'env_var': SECRETS[name]}
    row = _stored_row(name)
    if row is None:
        return {'set': False, 'source': 'none', 'hint': '', 'readable': True,
                'env_var': SECRETS[name]}
    return {'set': True, 'source': 'stored', 'hint': row.hint, 'readable': bool(get_secret(name)),
            'updated_at': row.updated_at, 'env_var': SECRETS[name]}


def all_status():
    return {name: status(name) for name in SECRETS}


def validate(value):
    if not isinstance(value, str):
        raise ValidationError('Paste the key as text.')
    value = value.strip()
    if not MIN_LENGTH <= len(value) <= MAX_LENGTH:
        raise ValidationError(f'A key is {MIN_LENGTH}–{MAX_LENGTH} characters long.')
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValidationError('A key cannot contain spaces or line breaks.')
    return value


def set_secret(actor, name, value, request=None):
    """Save (or rotate) a secret. Refused while the env variable sets it,
    because the saved value would silently never be used."""
    from apps.accounts.audit_chain import record_admin_action
    _known(name)
    if _env_value(name):
        raise ValidationError(f'{SECRETS[name]} is set in the server configuration, which takes '
                              'precedence. Change it there instead.')
    value = validate(value)
    hint = value[-4:] if len(value) >= HINT_MIN_LENGTH else ''
    Model = _model()
    existed = Model.objects.filter(key=name).exists()
    Model.objects.update_or_create(key=name, defaults={
        'ciphertext': _fernet().encrypt(value.encode()), 'hint': hint, 'updated_by': actor})
    record_admin_action(actor, 'CONFIG_SECRET_ROTATED' if existed else 'CONFIG_SECRET_SET',
                        'system_secret', name, after={'secret': name, 'set': True}, request=request)
    return status(name)


def clear_secret(actor, name, request=None):
    from apps.accounts.audit_chain import record_admin_action
    _known(name)
    deleted, _ = _model().objects.filter(key=name).delete()
    if deleted:
        record_admin_action(actor, 'CONFIG_SECRET_REMOVED', 'system_secret', name,
                            before={'secret': name, 'set': True}, after={'set': False},
                            request=request)
    return status(name)


def reencrypt_all():
    """Re-encrypt every saved secret with the current primary key. Returns
    (re-encrypted, unreadable) counts."""
    f = _fernet()
    done = bad = 0
    for row in _model().objects.all():
        try:
            row.ciphertext = f.rotate(bytes(row.ciphertext))
        except InvalidToken:
            bad += 1
            continue
        row.save(update_fields=['ciphertext', 'updated_at'])
        done += 1
    return done, bad
