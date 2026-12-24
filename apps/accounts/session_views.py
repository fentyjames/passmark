"""Refresh and logout that keep LoginSessions in step with the JWTs."""
from django.contrib.auth import get_user_model
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenBlacklistSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView

from . import sessions
from .authentication import SessionEnded


class SessionTokenRefreshSerializer(TokenRefreshSerializer):
    # Two tabs refreshing with the same token at once is normal; a rotated
    # token replayed after this many seconds means two parties hold it.
    REUSE_GRACE_SECONDS = 30

    def validate(self, attrs):
        try:
            token = self.token_class(attrs['refresh'])  # TokenError if expired/blacklisted -> 401
        except TokenError:
            self._end_session_on_reuse(attrs['refresh'])
            raise
        sid = token.get(sessions.SID_CLAIM)
        if sid is None:
            return self._migrate_legacy(token)
        if not sessions.is_active(sid):
            raise SessionEnded()
        data = super().validate(attrs)                  # rotates + blacklists the old token
        if 'refresh' in data:
            sessions.record_rotation(sid, RefreshToken(data['refresh'])['jti'])
        sessions.touch(sid)
        return data

    def _end_session_on_reuse(self, raw):
        """Refresh-token reuse detection (theft signal).

        With rotation + blacklist-after-rotation, a genuine client never sends
        an already-rotated token again. If one comes back (well past the
        concurrent-refresh grace window) either the client or a thief holds a
        stale copy, and we can't tell which: end the whole session so the
        thief's newer token dies too. The signature and expiry are verified
        first, so a forged `sid` can't be used to sign someone else out.
        """
        try:
            # get_token_backend() is an instance method; an empty token gives
            # us one. decode(verify=True) checks signature and expiry, skipping
            # only the blacklist check (the very case being detected here).
            payload = self.token_class().get_token_backend().decode(raw, verify=True)
        except Exception:
            return
        if payload.get(api_settings.TOKEN_TYPE_CLAIM) != self.token_class.token_type:
            return
        sid = payload.get(sessions.SID_CLAIM)
        jti = payload.get(api_settings.JTI_CLAIM)
        if not sid or not jti:
            return
        from datetime import timedelta

        from django.utils import timezone
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

        cutoff = timezone.now() - timedelta(seconds=self.REUSE_GRACE_SECONDS)
        if BlacklistedToken.objects.filter(token__jti=jti, blacklisted_at__lt=cutoff).exists():
            sessions.end_on_token_reuse(sid)

    def _migrate_legacy(self, token):
        """A refresh token minted before sessions existed: retire it and open a
        real session. Its holder already passed MFA if MFA is on now, because
        the old login never handed MFA users a token without the code."""
        user = get_user_model().objects.filter(
            **{api_settings.USER_ID_FIELD: token.get(api_settings.USER_ID_CLAIM)}).first()
        if user is None or not api_settings.USER_AUTHENTICATION_RULE(user):
            raise AuthenticationFailed(self.error_messages['no_active_account'], 'no_active_account')
        token.blacklist()
        request = self.context['request']
        mfa = getattr(user, 'mfa', None)
        refresh, _ = sessions.open_session(
            user, request, mfa_used=bool(mfa and mfa.is_enabled),
            device_hash=sessions.hash_device_token(request.data.get('device_token')))
        return {'access': str(refresh.access_token), 'refresh': str(refresh)}


def _with_cookie_refresh(request):
    """The request data, with the refresh token taken from the HttpOnly
    al_refresh cookie when the body does not carry one (browser clients)."""
    from .auth_cookies import REFRESH_COOKIE
    data = request.data
    body_token = data.get('refresh') if hasattr(data, 'get') else None
    cookie_token = request.COOKIES.get(REFRESH_COOKIE)
    if body_token or not cookie_token:
        return data
    merged = {k: data.get(k) for k in data} if hasattr(data, 'keys') else {}
    merged['refresh'] = cookie_token
    return merged


class SessionTokenRefreshView(TokenRefreshView):
    serializer_class = SessionTokenRefreshSerializer

    def post(self, request, *args, **kwargs):
        from rest_framework import status as http_status
        from rest_framework.response import Response
        from rest_framework_simplejwt.exceptions import InvalidToken
        from .auth_cookies import set_auth_cookies, token_body
        payload = _with_cookie_refresh(request)
        serializer = self.get_serializer(data=payload)
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as e:
            raise InvalidToken(e.args[0])
        data = serializer.validated_data
        resp = Response(token_body(request, data, from_cookie=payload is not request.data),
                        status=http_status.HTTP_200_OK)
        # A failed refresh leaves the cookies alone: another tab may have just
        # rotated them, and clearing here would sign that tab out too.
        return set_auth_cookies(resp, request, data['access'], data.get('refresh'))


class SessionLogoutSerializer(TokenBlacklistSerializer):
    def validate(self, attrs):
        token = self.token_class(attrs['refresh'])
        token.blacklist()
        sessions.logout(token.get(sessions.SID_CLAIM))
        return {}


class SessionLogoutView(TokenBlacklistView):
    """Ends the LoginSession and also this browser's Django session, so the
    session cookie cannot keep the user signed in to pages or the API."""
    serializer_class = SessionLogoutSerializer

    def post(self, request, *args, **kwargs):
        from django.contrib.auth import logout as django_logout
        from rest_framework.response import Response
        from .auth_cookies import clear_auth_cookies
        explicit = request.data.get('refresh') if hasattr(request.data, 'get') else None
        serializer = self.get_serializer(data=_with_cookie_refresh(request))
        try:
            serializer.is_valid(raise_exception=True)
        except Exception:
            # An API client that sent a bad token still gets the error. A browser
            # (token from its cookie, or none) asked to sign out: an expired
            # token has nothing left to blacklist, so sign it out regardless.
            if explicit:
                raise
        django_logout(request._request)
        return clear_auth_cookies(Response({}, status=200))
