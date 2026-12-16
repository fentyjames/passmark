"""Web Push without a third-party push library: VAPID (RFC 8292) + aes128gcm (RFC 8291).

* The VAPID key pair is created on first use. Its private key is stored
  Fernet-encrypted in a SystemSecret row (`push.vapid_private_key`, with
  apps.core.secrets_store's key ring) or comes from the env var
  PUSH_VAPID_PRIVATE_KEY (raw 32-byte key, base64url). It never leaves the
  server; the public key is served to browsers for `pushManager.subscribe`.
* A browser subscription's endpoint must be HTTPS on a known push service
  (PUSH_SERVICE_HOSTS): a forged subscription cannot make the server call an
  arbitrary URL. Sending also goes through apps.core.outbound.safe_request
  (DNS pinned, private addresses refused, no redirects).
* 404/410 from the push service = the subscription is gone: deactivated.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Optional, Tuple
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings

logger = logging.getLogger(__name__)

SECRET_KEY_NAME = 'push.vapid_private_key'
ENV_VAR = 'PUSH_VAPID_PRIVATE_KEY'
RECORD_SIZE = 4096
TTL_SECONDS = 24 * 3600
PUSH_SERVICE_HOSTS = (
    'fcm.googleapis.com', 'android.googleapis.com',           # Chrome, Edge (Android), Samsung, Opera
    'updates.push.services.mozilla.com',                      # Firefox
    'web.push.apple.com',                                     # Safari / iOS home-screen apps
    '.notify.windows.com',                                    # Edge on Windows (WNS)
    'push.services.mozilla.com',
)


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def b64u_decode(s: str) -> bytes:
    s = str(s or '').strip()
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def endpoint_allowed(endpoint: str) -> bool:
    try:
        parts = urlsplit(str(endpoint or ''))
    except ValueError:
        return False
    host = (parts.hostname or '').lower()
    if parts.scheme != 'https' or not host or parts.username or parts.password:
        return False
    extra = tuple(h.lower() for h in getattr(settings, 'PUSH_EXTRA_SERVICE_HOSTS', ()) or ())
    for allowed in PUSH_SERVICE_HOSTS + extra:
        if allowed.startswith('.') and host.endswith(allowed):
            return True
        if host == allowed:
            return True
    return False


# ── VAPID keys ──────────────────────────────────────────────────────────

def _private_from_raw(raw: bytes) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(raw, 'big'), ec.SECP256R1())


def _raw_private(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_numbers().private_value.to_bytes(32, 'big')


def public_raw(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


_cache = {}


def vapid_private_key() -> ec.EllipticCurvePrivateKey:
    env = (getattr(settings, ENV_VAR, '') or os.environ.get(ENV_VAR, '') or '').strip()
    if env:
        return _private_from_raw(b64u_decode(env))
    if 'key' in _cache:
        return _cache['key']
    from apps.analytics.models import SystemSecret
    from apps.core.secrets_store import _fernet
    row = SystemSecret.objects.filter(key=SECRET_KEY_NAME).first()
    if row is not None:
        try:
            key = _private_from_raw(b64u_decode(_fernet().decrypt(bytes(row.ciphertext)).decode()))
            _cache['key'] = key
            return key
        except Exception:
            logger.warning('Stored VAPID key unreadable; generating a new one (old subscriptions stop working)')
    key = ec.generate_private_key(ec.SECP256R1())
    token = _fernet().encrypt(b64u(_raw_private(key)).encode())
    SystemSecret.objects.update_or_create(key=SECRET_KEY_NAME, defaults={'ciphertext': token, 'hint': ''})
    _cache['key'] = key
    return key


def public_key_b64() -> str:
    return b64u(public_raw(vapid_private_key()))


def _subject() -> str:
    sub = getattr(settings, 'PUSH_VAPID_SUBJECT', '') or os.environ.get('PUSH_VAPID_SUBJECT', '') or ''
    if sub:
        return sub
    base = (getattr(settings, 'PASSMARK_PUBLIC_BASE_URL', '') or 'https://passmark.online').rstrip('/')
    return base if base.startswith('https://') else 'https://passmark.online'


def vapid_header(endpoint: str, key=None, now=None) -> str:
    key = key or vapid_private_key()
    parts = urlsplit(endpoint)
    claims = {'aud': f'{parts.scheme}://{parts.netloc}', 'exp': int((now or time.time()) + 12 * 3600),
              'sub': _subject()}
    head = b64u(json.dumps({'typ': 'JWT', 'alg': 'ES256'}, separators=(',', ':')).encode())
    body = b64u(json.dumps(claims, separators=(',', ':')).encode())
    signing_input = f'{head}.{body}'.encode()
    from cryptography.hazmat.primitives import hashes
    r, s = decode_dss_signature(key.sign(signing_input, ec.ECDSA(hashes.SHA256())))
    sig = r.to_bytes(32, 'big') + s.to_bytes(32, 'big')
    return f'vapid t={head}.{body}.{b64u(sig)}, k={b64u(public_raw(key))}'


# ── RFC 8291 payload encryption ─────────────────────────────────────────

def _hkdf_expand_one(prk: bytes, info: bytes, length: int) -> bytes:
    return hmac.new(prk, info + b'\x01', hashlib.sha256).digest()[:length]


def encrypt(payload: bytes, ua_public_b64: str, auth_b64: str, *, salt: Optional[bytes] = None,
            as_private: Optional[ec.EllipticCurvePrivateKey] = None) -> bytes:
    ua_public = b64u_decode(ua_public_b64)
    auth = b64u_decode(auth_b64)
    if len(ua_public) != 65 or ua_public[0] != 4 or len(auth) != 16:
        raise ValueError('bad subscription keys')
    if len(payload) > RECORD_SIZE - 17 - 86:
        raise ValueError('payload too large')
    salt = salt or os.urandom(16)
    as_private = as_private or ec.generate_private_key(ec.SECP256R1())
    as_public = public_raw(as_private)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    ecdh = as_private.exchange(ec.ECDH(), ua_key)
    prk_key = hmac.new(auth, ecdh, hashlib.sha256).digest()
    ikm = _hkdf_expand_one(prk_key, b'WebPush: info\x00' + ua_public + as_public, 32)
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    cek = _hkdf_expand_one(prk, b'Content-Encoding: aes128gcm\x00', 16)
    nonce = _hkdf_expand_one(prk, b'Content-Encoding: nonce\x00', 12)
    ciphertext = AESGCM(cek).encrypt(nonce, payload + b'\x02', None)
    header = salt + RECORD_SIZE.to_bytes(4, 'big') + bytes([len(as_public)]) + as_public
    return header + ciphertext


def send(sub, data: dict) -> Tuple[bool, int]:
    """Send one push. Returns (ok, http_status); deactivates gone subscriptions."""
    from apps.core import outbound
    from django.utils import timezone
    if not endpoint_allowed(sub.endpoint):
        sub.is_active = False
        sub.save(update_fields=['is_active'])
        return False, 0
    body = encrypt(json.dumps(data, separators=(',', ':')).encode(), sub.p256dh, sub.auth)
    headers = {'TTL': str(TTL_SECONDS), 'Content-Encoding': 'aes128gcm', 'Content-Type': 'application/octet-stream',
               'Urgency': 'normal', 'Authorization': vapid_header(sub.endpoint)}
    try:
        resp = outbound.safe_request('POST', sub.endpoint, data=body, headers=headers, timeout=10)
        code = resp.status_code
    except Exception as exc:  # network / blocked: count a failure, keep the row
        logger.info('push send failed: %s', type(exc).__name__)
        code = 0
    if code in (404, 410):
        sub.is_active = False
        sub.save(update_fields=['is_active'])
        return False, code
    if 200 <= code < 300:
        sub.last_success_at = timezone.now()
        sub.failure_count = 0
        sub.save(update_fields=['last_success_at', 'failure_count'])
        return True, code
    sub.failure_count += 1
    if sub.failure_count >= 10:
        sub.is_active = False
    sub.save(update_fields=['failure_count', 'is_active'])
    return False, code
