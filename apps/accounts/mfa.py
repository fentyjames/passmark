"""MFA / TOTP verification core for PassMark Online.

Single source of truth for enrollment, verification, recovery codes and the
failure/lockout accounting. No DRF imports — callable from DRF views, plain
Django views and middleware alike.

Cryptography is not hand-rolled: RFC 6238 comes from `pyotp`; the TOTP secret is
Fernet-encrypted at rest with a key derived from DATA_SECRET_KEY.
"""
import base64
import hashlib
import logging
import re
import secrets
import time
import uuid
from datetime import timedelta
from io import BytesIO

import pyotp
import qrcode
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.utils import timezone

from apps.core.keys import data_key
from .models import MFARecoveryCode, UserMFA

logger = logging.getLogger('apps.accounts.mfa')

TOTP_INTERVAL = 30
RECOVERY_BATCH_SIZE = 10


class MFAError(Exception):
    """Domain error surfaced to the caller as a 400."""


class MFALocked(MFAError):
    """Raised when the account is in an MFA lockout window (surfaced as 429)."""


# ── secret at rest ──────────────────────────────────────────────────────
def _fernet():
    key = HKDF(
        algorithm=hashes.SHA256(), length=32,
        salt=b'accounts.mfa.totp', info=b'fernet-key',
    ).derive(data_key().encode())
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt_secret(plain: str) -> bytes:
    return _fernet().encrypt(plain.encode())


def _decrypt_secret(blob) -> str:
    return _fernet().decrypt(bytes(blob)).decode()


# ── TOTP primitives ─────────────────────────────────────────────────────
def generate_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(
        name=email, issuer_name=settings.MFA_TOTP_ISSUER,
    )


def qr_data_uri(uri: str) -> str:
    buf = BytesIO()
    qrcode.make(uri).save(buf, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def _current_step() -> int:
    return int(time.time()) // TOTP_INTERVAL


# ── recovery codes ──────────────────────────────────────────────────────
def _normalize_code(code: str) -> str:
    return (code or '').replace('-', '').replace(' ', '').strip().lower()


def _hash_code(code: str) -> str:
    return hashlib.sha256(
        (data_key() + _normalize_code(code)).encode()
    ).hexdigest()


def _new_recovery_batch(user) -> list:
    MFARecoveryCode.objects.filter(user=user).delete()
    batch = uuid.uuid4()
    codes, rows = [], []
    for _ in range(RECOVERY_BATCH_SIZE):
        raw = secrets.token_hex(5)          # 10 hex chars
        codes.append(f'{raw[:5]}-{raw[5:]}')
        rows.append(MFARecoveryCode(user=user, code_hash=_hash_code(raw), batch_id=batch))
    MFARecoveryCode.objects.bulk_create(rows)
    return codes


# ── enrollment ──────────────────────────────────────────────────────────
def start_setup(user, *, password: str) -> dict:
    if not user.check_password(password):
        raise MFAError('Password is incorrect.')
    existing = UserMFA.objects.filter(user=user).first()
    if existing and existing.is_enabled:
        raise MFAError('Two-factor authentication is already enabled.')
    secret = generate_secret()
    UserMFA.objects.update_or_create(
        user=user,
        defaults={
            'secret_enc': _encrypt_secret(secret),
            'is_enabled': False,
            'confirmed_at': None,
            'last_used_step': 0,
            'last_used_at': None,
            'failure_count': 0,
            'locked_until': None,
        },
    )
    uri = provisioning_uri(secret, user.email)
    return {
        'secret': secret,
        'otpauth_uri': uri,
        'qr_data_uri': qr_data_uri(uri),
        'manual_key': ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4)),
    }


def activate(user, otp: str) -> list:
    obj = UserMFA.objects.filter(user=user).first()
    if not obj or obj.is_enabled:
        raise MFAError('No pending two-factor setup.')
    secret = _decrypt_secret(obj.secret_enc)
    if not pyotp.TOTP(secret).verify(str(otp), valid_window=1):
        raise MFAError('Invalid authentication code.')
    obj.is_enabled = True
    obj.confirmed_at = timezone.now()
    obj.last_used_step = _current_step()
    obj.failure_count = 0
    obj.locked_until = None
    obj.save(update_fields=['is_enabled', 'confirmed_at', 'last_used_step',
                            'failure_count', 'locked_until', 'updated_at'])
    logger.info('mfa.enabled uid=%s', user.id)
    return _new_recovery_batch(user)


# ── verification + lockout ──────────────────────────────────────────────
def record_failure(user_mfa) -> None:
    user_mfa.failure_count = (user_mfa.failure_count or 0) + 1
    n = user_mfa.failure_count
    if n >= 2 * settings.MFA_MAX_ATTEMPTS:
        user_mfa.locked_until = timezone.now() + timedelta(seconds=4 * settings.MFA_LOCKOUT_SECONDS)
    elif n >= settings.MFA_MAX_ATTEMPTS:
        user_mfa.locked_until = timezone.now() + timedelta(seconds=settings.MFA_LOCKOUT_SECONDS)
    user_mfa.save(update_fields=['failure_count', 'locked_until', 'updated_at'])


def _reset_failures(user_mfa) -> None:
    if user_mfa.failure_count or user_mfa.locked_until:
        user_mfa.failure_count = 0
        user_mfa.locked_until = None
        user_mfa.save(update_fields=['failure_count', 'locked_until', 'updated_at'])


def verify_totp(user_mfa, code: str) -> bool:
    if user_mfa.is_locked:
        raise MFALocked()
    secret = _decrypt_secret(user_mfa.secret_enc)
    if not pyotp.TOTP(secret).verify(str(code), valid_window=1):
        record_failure(user_mfa)
        logger.info('mfa.verify_failed uid=%s', user_mfa.user_id)
        return False
    step = _current_step()
    now = timezone.now()
    # Consume the time step atomically: of two parallel requests carrying the
    # same code, only the one whose UPDATE matches wins (no read-then-save race).
    consumed = UserMFA.objects.filter(pk=user_mfa.pk, last_used_step__lt=step).update(
        last_used_step=step, last_used_at=now, failure_count=0, locked_until=None, updated_at=now,
    )
    if not consumed:                              # replay of an already-consumed code
        record_failure(user_mfa)
        return False
    user_mfa.last_used_step = step
    user_mfa.last_used_at = now
    user_mfa.failure_count = 0
    user_mfa.locked_until = None
    return True


def verify_recovery_code(user, code: str) -> bool:
    obj = getattr(user, 'mfa', None)
    if obj and obj.is_locked:
        raise MFALocked()
    updated = MFARecoveryCode.objects.filter(
        user=user, code_hash=_hash_code(code), used_at__isnull=True,
    ).update(used_at=timezone.now())
    if updated:
        if obj:
            _reset_failures(obj)
        return True
    if obj:
        record_failure(obj)
    return False


_TOTP_SHAPE_RE = re.compile(r'^\d{6}$')


def verify_code(user, user_mfa, code: str) -> bool:
    """Verify a user-supplied code as either a TOTP or a recovery code,
    branching on its shape so a single wrong code only ever increments the
    failure counter once (verify_totp/verify_recovery_code each call
    record_failure on failure; trying both on every attempt would double-count)."""
    if _TOTP_SHAPE_RE.fullmatch(_normalize_code(code)):
        return verify_totp(user_mfa, code)
    return verify_recovery_code(user, code)


def disable(user) -> None:
    UserMFA.objects.filter(user=user).delete()
    MFARecoveryCode.objects.filter(user=user).delete()
    logger.info('mfa.disabled uid=%s', user.id)


def regenerate_recovery_codes(user) -> list:
    if not UserMFA.objects.filter(user=user, is_enabled=True).exists():
        raise MFAError('Two-factor authentication is not enabled.')
    return _new_recovery_batch(user)


def session_mfa_is_fresh(request) -> bool:
    """True if this session's MFA challenge (admin login or API session
    auth) is still within its freshness window (MFA_ADMIN_SESSION_SECONDS)."""
    ts = request.session.get('mfa_verified_at')
    if not ts:
        return False
    try:
        return time.time() - float(ts) < settings.MFA_ADMIN_SESSION_SECONDS
    except (TypeError, ValueError):
        return False


def status(user) -> dict:
    obj = getattr(user, 'mfa', None)
    if not obj:
        return {'enabled': False, 'confirmed_at': None, 'recovery_codes_remaining': 0}
    remaining = (
        MFARecoveryCode.objects.filter(user=user, used_at__isnull=True).count()
        if obj.is_enabled else 0
    )
    return {
        'enabled': obj.is_enabled,
        'confirmed_at': obj.confirmed_at.isoformat() if obj.confirmed_at else None,
        'recovery_codes_remaining': remaining,
    }
