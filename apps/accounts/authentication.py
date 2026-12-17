"""Session authentication that also enforces a fresh MFA challenge.

`/admin/login/` is the only route in this project that mints a Django
session, and `SessionAuthentication` accepts that same session cookie for
the whole DRF API (it's 2nd in DEFAULT_AUTHENTICATION_CLASSES). Without
this class, a staff/admin user with MFA enabled — correctly bounced to
/admin/mfa-challenge/ for the admin UI — could still call any /api/v1/
endpoint with full role privileges using that same unchallenged cookie.
JWT auth (the primary auth path, checked first) is unaffected: this only
tightens the session-cookie fallback.
"""
from django.utils.translation import gettext_lazy as _
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

from . import mfa as mfa_service
from . import pin_gate


class MFASessionAuthentication(SessionAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, auth = result
        from . import sessions
        django_request = getattr(request, '_request', request)
        if sessions.django_session_ended(getattr(django_request, 'session', None)):
            # Its LoginSession was signed out / revoked: the cookie is anonymous now.
            from django.contrib.auth import logout as django_logout
            django_logout(django_request)
            return None
        mfa = getattr(user, 'mfa', None)
        if mfa and mfa.is_enabled and not mfa_service.session_mfa_is_fresh(request):
            raise AuthenticationFailed(_('MFA verification required.'))
        pin_gate.enforce_api(request, user)
        return result


class CsrfExemptMFASessionAuthentication(MFASessionAuthentication):
    """MFASessionAuthentication without CSRF token enforcement.
    Used for access code redemption where users may be session-authenticated or visitors."""
    def enforce_csrf(self, request):
        return


class SessionEnded(AuthenticationFailed):
    default_detail = _('Your session has ended. Please sign in again.')
    default_code = 'session_ended'


class SessionJWTAuthentication(JWTAuthentication):
    """JWTAuthentication + the LoginSession named by the token's `sid` claim
    must still be active (apps.accounts.sessions). Tokens without a `sid`
    were minted before sessions existed and live out their own `exp`."""

    def authenticate(self, request):
        from . import sessions
        result = super().authenticate(request)
        if result is None:
            return None
        user, token = result
        sid = token.get(sessions.SID_CLAIM)
        if sid is not None:
            if not sessions.is_active(sid):
                raise SessionEnded()
            sessions.touch(sid)
        request.login_session_id = str(sid) if sid is not None else None
        pin_gate.enforce_api(request, user)
        return result


class CookieJWTAuthentication(SessionJWTAuthentication):
    """The browser's credential: the access JWT in the HttpOnly `al_access`
    cookie (apps.accounts.auth_cookies). Same session checks as the Bearer
    path, plus CSRF on unsafe methods, because a cookie is sent automatically.

    Only consulted when there is no Authorization header. A missing, expired or
    revoked cookie token makes the request anonymous rather than failing it, so
    public endpoints keep working; protected ones then answer 401 and the page
    refreshes its cookies (Auth.refresh) and retries."""

    def authenticate(self, request):
        from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
        from . import sessions
        from .auth_cookies import ACCESS_COOKIE
        if self.get_header(request) is not None:
            return None
        raw = request.COOKIES.get(ACCESS_COOKIE)
        if not raw:
            return None
        try:
            validated = self.get_validated_token(raw.encode())
            user = self.get_user(validated)
        except (InvalidToken, TokenError, AuthenticationFailed):
            return None
        sid = validated.get(sessions.SID_CLAIM)
        if sid is not None:
            if not sessions.is_active(sid):
                return None
            sessions.touch(sid)
        self._enforce_csrf(request)
        request.login_session_id = str(sid) if sid is not None else None
        pin_gate.enforce_api(request, user)
        return user, validated

    @staticmethod
    def _enforce_csrf(request):
        from rest_framework.authentication import CSRFCheck
        from rest_framework.exceptions import PermissionDenied

        def dummy_get_response(_request):  # pragma: no cover - never called
            return None

        check = CSRFCheck(dummy_get_response)
        check.process_request(request)
        reason = check.process_view(request, None, (), {})
        if reason:
            raise PermissionDenied('CSRF Failed: %s' % reason)

    def authenticate_header(self, request):
        return None
