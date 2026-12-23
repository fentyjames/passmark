"""Google and Apple ID tokens: configuration, nonces and verification.

The browser receives a JWT signed by the provider. We check its RS256
signature against the provider's published keys (cached), the audience (our
public client ID), the issuer, the expiry and a nonce we issued to this same
browser. Nothing here trusts the browser: the only input is the signed token.

The nonce is random, signed by us, held in an HttpOnly cookie and accepted
once, so a stolen or replayed token is useless in another browser.
"""
import hashlib
import ipaddress
import secrets
from urllib.parse import urlsplit

import jwt
from django.conf import settings
from django.core.cache import cache
from django.core.signing import BadSignature, TimestampSigner
from django.utils.crypto import constant_time_compare

from apps.core import runtime_config

PROVIDERS = {
    'google': {
        'label': 'Google',
        'keys_url': 'https://www.googleapis.com/oauth2/v3/certs',
        'issuers': ('accounts.google.com', 'https://accounts.google.com'),
        'id_field': 'google_client_id',
    },
    'apple': {
        'label': 'Apple',
        'keys_url': 'https://appleid.apple.com/auth/keys',
        'issuers': ('https://appleid.apple.com',),
        'id_field': 'apple_services_id',
    },
}
MAX_TOKEN_LENGTH = 4096
NONCE_COOKIE = 'al_social_nonce'
NONCE_MAX_AGE = 30 * 60         # accepted for this long
NONCE_REUSE_AGE = 10 * 60       # a second tab gets the same nonce while it is this fresh
_NONCE_SIGNER = TimestampSigner(salt='accounts.social.nonce')
_clients = {}


class SocialTokenError(Exception):
    """`code` is the API error_type: '<provider>_<reason>'."""
    def __init__(self, provider, reason):
        self.provider, self.reason = provider, reason
        self.code = f'{provider}_{reason}'
        super().__init__(self.code)


# ── configuration ───────────────────────────────────────────────────────
def client_id(provider):
    """The public ID when the provider is switched on, else ''."""
    cfg = runtime_config.social_login()
    return cfg[PROVIDERS[provider]['id_field']] if cfg[f'{provider}_enabled'] else ''


def is_public_domain(host):
    """Apple accepts neither localhost nor IP addresses; local names never match."""
    host = (host or '').strip('[]').lower()
    if '.' not in host or host.endswith(('.local', '.internal', '.lan', '.localhost')):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return True
    return False


def return_url():
    """The Return URL to register with Apple."""
    base = (getattr(settings, 'PASSMARK_PUBLIC_BASE_URL', '') or 'https://passmark.online').rstrip('/')
    return f'{base}/login/'


def _apple_redirect(request):
    """Apple posts its answer to this URL's origin, so it must be the page's own."""
    public = urlsplit(return_url())
    if request.get_host() == public.netloc and public.scheme == 'https' and is_public_domain(public.hostname):
        return return_url()
    here = urlsplit(request.build_absolute_uri('/login/'))
    return here.geturl() if here.scheme == 'https' and is_public_domain(here.hostname) else ''


def page_config(request):
    """For templates: the public ID of each button to show ('' hides it), Apple's
    redirect URL, and what the signed-in person has or can still connect."""
    redirect = _apple_redirect(request)
    config = {'google': client_id('google'), 'apple': client_id('apple') if redirect else '',
              'apple_redirect': redirect, 'connected': {}}
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        config['connected'] = dict(user.social_identities.values_list('provider', 'email'))
    config['connectable'] = {p: config[p] for p in PROVIDERS if config[p] and p not in config['connected']}
    return config


# ── nonces ──────────────────────────────────────────────────────────────
def _used_key(nonce):
    return 'social_nonce_used:' + hashlib.sha256(nonce.encode()).hexdigest()


def _nonce_ok(nonce, max_age):
    try:
        _NONCE_SIGNER.unsign(nonce, max_age=max_age)
    except BadSignature:        # SignatureExpired is a BadSignature
        return False
    return True


def issue_nonce(current=''):
    """A nonce for this browser: its present one while fresh and unused."""
    if current and _nonce_ok(current, NONCE_REUSE_AGE) and cache.get(_used_key(current)) is None:
        return current
    return _NONCE_SIGNER.sign(secrets.token_urlsafe(24))


def _consume_nonce(provider, claimed, cookie):
    if not cookie or not isinstance(claimed, str) or not constant_time_compare(claimed, cookie) \
            or not _nonce_ok(cookie, NONCE_MAX_AGE):
        raise SocialTokenError(provider, 'expired')
    # add() is atomic: only the first request carrying this nonce succeeds.
    if not cache.add(_used_key(cookie), 1, NONCE_MAX_AGE + 60):
        raise SocialTokenError(provider, 'expired')


# ── tokens ──────────────────────────────────────────────────────────────
def _jwks_client(provider):
    if provider not in _clients:
        _clients[provider] = jwt.PyJWKClient(PROVIDERS[provider]['keys_url'], cache_keys=True,
                                             lifespan=3600, timeout=10)
    return _clients[provider]


def keys_reachable(provider):
    """Can the server fetch the provider's signing keys? (the admin setup check)"""
    try:
        return bool(_jwks_client(provider).get_signing_keys(refresh=True))
    except jwt.PyJWTError:
        return False


def verify_id_token(provider, credential, nonce):
    """-> {'subject', 'email', 'first_name', 'last_name'}, or SocialTokenError.
    `email` is '' unless the provider states that it verified the address.
    Uses up the nonce."""
    audience = client_id(provider)
    if not audience:
        raise SocialTokenError(provider, 'not_configured')
    if not isinstance(credential, str) or not credential or len(credential) > MAX_TOKEN_LENGTH:
        raise SocialTokenError(provider, 'token_invalid')
    try:
        key = _jwks_client(provider).get_signing_key_from_jwt(credential).key
    except jwt.PyJWKClientConnectionError:
        raise SocialTokenError(provider, 'unreachable')
    except jwt.PyJWTError:
        raise SocialTokenError(provider, 'token_invalid')
    try:
        claims = jwt.decode(credential, key, algorithms=['RS256'], audience=audience, leeway=60,
                            options={'require': ['exp', 'iat', 'iss', 'sub', 'aud']})
    except jwt.PyJWTError:
        raise SocialTokenError(provider, 'token_invalid')
    subject = claims['sub']
    if claims['iss'] not in PROVIDERS[provider]['issuers'] or not isinstance(subject, str) \
            or not 0 < len(subject) <= 255:
        raise SocialTokenError(provider, 'token_invalid')
    _consume_nonce(provider, claims.get('nonce'), nonce)
    email = claims.get('email')
    # Apple has sent email_verified both as a boolean and as a string.
    verified = isinstance(email, str) and claims.get('email_verified') in (True, 'true')
    return {
        'subject': subject,
        'email': email.strip().lower() if verified else '',
        'first_name': str(claims.get('given_name') or ''),
        'last_name': str(claims.get('family_name') or ''),
    }
