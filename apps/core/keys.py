"""The key for data stored at rest, kept apart from SECRET_KEY.

SECRET_KEY signs what expires: sign-in tokens, Django sessions, signed links.
It can be rotated (old value in SECRET_KEY_FALLBACKS) at the cost of one
sign-in. Everything below is stored and looked up later, so it must keep its
key: voucher-code and visitor HMACs, device/e-mail digests, MFA secrets and
recovery codes, System-config secrets, queued SMS, backup manifests, the audit
chain (unless AUDIT_CHAIN_SECRET is set). Those use DATA_SECRET_KEY, which
defaults to SECRET_KEY. Before rotating SECRET_KEY, set DATA_SECRET_KEY to its
current value. See docs/secret_keys.md.
"""
from django.conf import settings


def data_key() -> str:
    return getattr(settings, 'DATA_SECRET_KEY', '') or settings.SECRET_KEY
