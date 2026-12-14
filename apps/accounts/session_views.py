"""Refresh and logout that keep LoginSessions in step with the JWTs."""
from django.contrib.auth import get_user_model
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenBlacklistSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView

from . import sessions
from .authentication import SessionEnded


class SessionTokenRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        token = self.token_class(attrs['refresh'])      # TokenError if expired/blacklisted -> 401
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


class SessionTokenRefreshView(TokenRefreshView):
    serializer_class = SessionTokenRefreshSerializer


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
        response = super().post(request, *args, **kwargs)
        if response.status_code < 400:
            from django.contrib.auth import logout as django_logout
            django_logout(request._request)
            response.delete_cookie('al_access', path='/', samesite='Lax')
        return response
