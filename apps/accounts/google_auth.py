"""Verify "Sign in with Google" ID tokens (Google Identity Services).

The browser receives a JWT signed by Google; we check its RS256 signature
against Google's published keys (cached), the audience (our client ID), the
issuer, expiry, and that Google has verified the email. Nothing here trusts
the browser: the only input is the signed token.
"""
import jwt
from django.conf import settings

GOOGLE_CERTS_URL = 'https://www.googleapis.com/oauth2/v3/certs'
ISSUERS = ('accounts.google.com', 'https://accounts.google.com')
MAX_TOKEN_LENGTH = 4096

_client = None


class GoogleTokenError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def client_id():
    return (getattr(settings, 'GOOGLE_OAUTH_CLIENT_ID', '') or '').strip()


def is_enabled():
    return bool(client_id())


def _jwks_client():
    global _client
    if _client is None:
        _client = jwt.PyJWKClient(GOOGLE_CERTS_URL, cache_keys=True, lifespan=3600, timeout=10)
    return _client


def verify_id_token(credential):
    """-> the token's claims, or GoogleTokenError(code)."""
    cid = client_id()
    if not cid:
        raise GoogleTokenError('google_not_configured')
    if not isinstance(credential, str) or not credential or len(credential) > MAX_TOKEN_LENGTH:
        raise GoogleTokenError('google_token_invalid')
    try:
        key = _jwks_client().get_signing_key_from_jwt(credential).key
    except jwt.PyJWKClientConnectionError:
        raise GoogleTokenError('google_unreachable')
    except jwt.PyJWTError:
        raise GoogleTokenError('google_token_invalid')
    try:
        claims = jwt.decode(credential, key, algorithms=['RS256'], audience=cid, leeway=60,
                            options={'require': ['exp', 'iat', 'iss', 'sub', 'aud']})
    except jwt.PyJWTError:
        raise GoogleTokenError('google_token_invalid')
    if claims.get('iss') not in ISSUERS:
        raise GoogleTokenError('google_token_invalid')
    if not claims.get('email') or claims.get('email_verified') not in (True, 'true'):
        raise GoogleTokenError('google_email_unverified')
    return claims
