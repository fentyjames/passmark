"""Sign-in cookies for the browser: the JWTs live only in HttpOnly cookies.

Page scripts never see a token, so an XSS bug cannot lift a session:

- ``al_access``  -- the access JWT, HttpOnly, path ``/``, expires with the token.
  Read by JWTCookieAuthenticationMiddleware (pages) and CookieJWTAuthentication
  (API, CSRF enforced).
- ``al_refresh`` -- the refresh JWT, HttpOnly, sent only to ``/api/v1/auth/``
  (refresh + logout), SameSite=Strict.
- ``al_signed_in`` -- a non-secret ``1`` that page scripts *can* read, so the UI
  knows someone is signed in without holding a credential.

When "remember me" was unticked the token carries ``BROWSER_SESSION_CLAIM`` and all
three are sent without an expiry, so the browser drops them when it closes. The
server-side limits (token ``exp``, LoginSession ``expires_at``) still apply.

Every cookie is ``Secure`` on HTTPS requests (and whenever the settings make
session cookies Secure), so it is never sent over plain HTTP there.

API clients (mobile, scripts) that use the ``Authorization: Bearer`` header still
get ``access`` / ``refresh`` in the JSON. A browser on our own pages never does
(``token_body``): a page script could read them there, HttpOnly or not.
"""
import time

from django.conf import settings

ACCESS_COOKIE = 'al_access'
REFRESH_COOKIE = 'al_refresh'
SIGNED_IN_COOKIE = 'al_signed_in'
REFRESH_PATH = '/api/v1/auth/'


def _secure(request):
    return bool(request is not None and request.is_secure()) or bool(
        getattr(settings, 'SESSION_COOKIE_SECURE', False))


def _seconds_left(token, cap=None):
    try:
        left = int(token['exp'] - time.time())
    except (KeyError, TypeError, ValueError):
        left = None
    if cap is not None:
        left = cap if left is None else min(left, cap)
    return max(0, left) if left is not None else None


def _session_seconds_left(refresh):
    """Seconds until the refresh token's LoginSession expires (None if unknown)."""
    from . import sessions
    from .models import LoginSession
    from django.utils import timezone
    try:
        sid = refresh.get(sessions.SID_CLAIM)
    except Exception:
        return None
    if not sid:
        return None
    expires_at = LoginSession.objects.filter(pk=sid).values_list('expires_at', flat=True).first()
    if not expires_at:
        return None
    return max(0, int((expires_at - timezone.now()).total_seconds()))


def set_auth_cookies(response, request, access, refresh=None):
    """Put the JWT pair (token objects or strings) into HttpOnly cookies."""
    from rest_framework_simplejwt.tokens import AccessToken, RefreshToken
    from .sessions import is_browser_session
    if isinstance(access, str):
        access = AccessToken(access, verify=False)
    secure = _secure(request)
    age = None if is_browser_session(access) else _seconds_left(access)
    response.set_cookie(ACCESS_COOKIE, str(access), max_age=age, path='/',
                        secure=secure, httponly=True, samesite='Lax')
    if refresh is not None:
        if isinstance(refresh, str):
            refresh = RefreshToken(refresh, verify=False)
        age = (None if is_browser_session(refresh)
               else _seconds_left(refresh, cap=_session_seconds_left(refresh)))
        response.set_cookie(REFRESH_COOKIE, str(refresh), max_age=age, path=REFRESH_PATH,
                            secure=secure, httponly=True, samesite='Strict')
        response.set_cookie(SIGNED_IN_COOKIE, '1', max_age=age, path='/',
                            secure=secure, httponly=False, samesite='Lax')
    return response


def token_body(request, tokens, *, from_cookie=False):
    """The JSON for a view that issued ``tokens`` ({'access', 'refresh'}).

    Our own pages get ``{'signed_in': True}`` instead of the tokens. They are
    recognised by ``Sec-Fetch-Site``, which browsers set and scripts can neither
    change nor remove. ``from_cookie``: the refresh token came from the HttpOnly
    cookie, so the caller is a browser whatever its headers say."""
    if from_cookie or request.headers.get('Sec-Fetch-Site') == 'same-origin':
        return {'signed_in': True}
    return dict(tokens)


def clear_auth_cookies(response):
    response.delete_cookie(ACCESS_COOKIE, path='/', samesite='Lax')
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH, samesite='Strict')
    response.delete_cookie(SIGNED_IN_COOKIE, path='/', samesite='Lax')
    return response
