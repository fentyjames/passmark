"""DRF views for MFA enrollment, management and the login challenge."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.utils.translation import gettext_lazy
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenObtainSerializer
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from . import mfa as mfa_service
from . import sessions
from .models import LoginAttempt
from .mfa_serializers import (
    MFAActivateSerializer, MFADisableSerializer, MFALoginVerifySerializer,
    MFARegenerateSerializer, MFASetupSerializer,
)
from .auth_cookies import set_auth_cookies
from .permissions import IsActiveUser

_SIGNER = TimestampSigner(salt='accounts.mfa.login')


def _err(detail, code, kind):
    return Response({'detail': detail, 'status_code': code, 'error_type': kind}, status=code)


class _TolerantScopeThrottle:
    """Return `None` (→ no throttling) when the scope has no configured rate,
    so dev (empty DEFAULT_THROTTLE_RATES) does not raise ImproperlyConfigured."""
    def get_rate(self):
        try:
            return self.THROTTLE_RATES[self.scope]
        except KeyError:
            return None


class MFAVerifyThrottle(_TolerantScopeThrottle, AnonRateThrottle):
    scope = 'mfa_verify'


class MFASetupThrottle(_TolerantScopeThrottle, UserRateThrottle):
    scope = 'mfa_setup'


class LoginThrottle(_TolerantScopeThrottle, AnonRateThrottle):
    scope = 'login'


class _CredentialsSerializer(TokenObtainSerializer):
    """Checks email + password only; tokens are minted by sessions.open_session."""
    token_class = RefreshToken

    def validate(self, attrs):
        super().validate(attrs)
        return {}


def _tokens(refresh):
    return {'access': str(refresh.access_token), 'refresh': str(refresh)}


class MFATokenObtainPairView(TokenObtainPairView):
    """Password step. When the user has MFA enabled, returns a signed challenge
    token instead of the JWT pair. Every outcome is a LoginAttempt row; five
    wrong passwords lock the account for 30 minutes (User.record_failed_login).
    A locked account gets exactly the wrong-password response (no oracle)."""
    serializer_class = _CredentialsSerializer
    throttle_classes = [LoginThrottle]

    def post(self, request, *args, **kwargs):
        raw_email = request.data.get('email')
        email = raw_email.strip() if isinstance(raw_email, str) else ''
        # A username (no '@') is resolved to the account's stored sign-in email; an
        # unknown username falls through unchanged, exactly like an unknown email.
        login_email = email
        username_target = None
        if email and '@' not in email:
            username_target = get_user_model().objects.filter(username__iexact=email).first()
            if username_target:
                login_email = username_target.email
        device_hash = sessions.hash_device_token(request.data.get('device_token'))
        target = username_target or (
            get_user_model().objects.filter(email__iexact=login_email).first() if login_email else None)
        if target and target.locked_until and not target.is_locked:
            target.unlock_account()                 # lock expired: start counting afresh
        if target and target.is_locked:
            # Pay the same password-hash cost as a wrong password (what ModelBackend
            # does for unknown users) so a locked account is not distinguishable by timing.
            raw_pw = request.data.get('password')
            get_user_model()().set_password(raw_pw if isinstance(raw_pw, str) else '')
            sessions.record_attempt(request, email=email, user=target, success=False,
                                    reason=LoginAttempt.REASON_LOCKED)
            raise AuthenticationFailed(TokenObtainSerializer.default_error_messages['no_active_account'],
                                       'no_active_account')
        data = request.data
        if login_email != email:
            data = {key: request.data.get(key) for key in request.data}
            data['email'] = login_email
        serializer = self.get_serializer(data=data)
        try:
            serializer.is_valid(raise_exception=True)
        except AuthenticationFailed:
            inactive = bool(target and not target.is_active)
            sessions.record_attempt(
                request, email=email, user=target, success=False,
                reason=LoginAttempt.REASON_INACTIVE if inactive else LoginAttempt.REASON_BAD_CREDENTIALS)
            if target and not inactive:
                target.record_failed_login()
            raise
        except TokenError as e:
            raise InvalidToken(e.args[0])
        user = serializer.user
        raw_rm = request.data.get('remember_me', True)
        remember_me = raw_rm if isinstance(raw_rm, bool) else str(raw_rm).lower() not in ('false', '0', 'no')
        mfa = getattr(user, 'mfa', None)
        if mfa and mfa.is_enabled:
            token = _SIGNER.sign_object({'uid': str(user.id), 'purpose': 'mfa_login',
                                         'dh': device_hash, 'rm': remember_me})
            return Response({'mfa_required': True, 'mfa_token': token},
                            status=status.HTTP_200_OK)
        refresh, login_session = sessions.open_session(
            user, request, mfa_used=False, device_hash=device_hash, remember_me=remember_me)
        if jwt_settings.UPDATE_LAST_LOGIN:
            update_last_login(None, user)
        try:
            sessions.bind_django_session(
                request, user, login_session.id,
                browser_session=sessions.is_browser_session(refresh))
        except Exception:
            pass
        resp = Response(_tokens(refresh), status=status.HTTP_200_OK)
        set_auth_cookies(resp, request, refresh.access_token, refresh)
        return resp


class MFALoginVerifyView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [MFAVerifyThrottle]

    def post(self, request):
        ser = MFALoginVerifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            payload = _SIGNER.unsign_object(
                ser.validated_data['mfa_token'],
                max_age=settings.MFA_CHALLENGE_TTL_SECONDS,
            )
        except (BadSignature, SignatureExpired):
            return _err('This verification step has expired. Please sign in again.',
                        400, 'mfa_challenge_invalid')
        if payload.get('purpose') != 'mfa_login' or not payload.get('uid'):
            return _err('Invalid verification request.', 400, 'mfa_challenge_invalid')
        user = get_user_model().objects.filter(id=payload['uid']).first()
        mfa = getattr(user, 'mfa', None) if user else None
        if not (user and mfa and mfa.is_enabled):
            return _err('Invalid verification request.', 400, 'mfa_challenge_invalid')
        otp = ser.validated_data['otp']
        rec = ser.validated_data['recovery_code']
        try:
            ok = mfa_service.verify_totp(mfa, otp) if otp \
                else mfa_service.verify_recovery_code(user, rec)
        except mfa_service.MFALocked:
            sessions.record_attempt(request, email=user.email, user=user, success=False,
                                    reason=LoginAttempt.REASON_MFA_FAILED)
            return _err('Too many attempts. Please wait and try again.', 429, 'mfa_locked')
        if not ok:
            sessions.record_attempt(request, email=user.email, user=user, success=False,
                                    reason=LoginAttempt.REASON_MFA_FAILED)
            return _err('Invalid code. Please try again.', 400, 'mfa_invalid')
        refresh, login_session = sessions.open_session(user, request, mfa_used=True,
                                                       device_hash=payload.get('dh') or '',
                                                       remember_me=bool(payload.get('rm', True)))
        if jwt_settings.UPDATE_LAST_LOGIN:
            update_last_login(None, user)
        try:
            sessions.bind_django_session(
                request, user, login_session.id,
                browser_session=sessions.is_browser_session(refresh))
        except Exception:
            pass
        resp = Response(_tokens(refresh))
        set_auth_cookies(resp, request, refresh.access_token, refresh)
        return resp


class MFAStatusView(APIView):
    permission_classes = [IsAuthenticated, IsActiveUser]

    def get(self, request):
        return Response(mfa_service.status(request.user))


class MFASetupView(APIView):
    permission_classes = [IsAuthenticated, IsActiveUser]
    throttle_classes = [MFASetupThrottle]

    def post(self, request):
        ser = MFASetupSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if getattr(request.user, 'pin_login', False):
            return _err(gettext_lazy('Two-factor authentication is not available for this account.'),
                        400, 'mfa_error')
        try:
            data = mfa_service.start_setup(request.user,
                                           password=ser.validated_data['password'])
        except mfa_service.MFAError as e:
            return _err(str(e), 400, 'mfa_error')
        return Response(data)


class MFAActivateView(APIView):
    permission_classes = [IsAuthenticated, IsActiveUser]
    throttle_classes = [MFASetupThrottle]

    def post(self, request):
        ser = MFAActivateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            codes = mfa_service.activate(request.user, ser.validated_data['otp'])
        except mfa_service.MFAError as e:
            return _err(str(e), 400, 'mfa_invalid')
        return Response({'recovery_codes': codes})


class MFADisableView(APIView):
    permission_classes = [IsAuthenticated, IsActiveUser]
    throttle_classes = [MFASetupThrottle]

    def post(self, request):
        ser = MFADisableSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = request.user
        if not user.check_password(ser.validated_data['password']):
            return _err('Password is incorrect.', 400, 'mfa_error')
        mfa = getattr(user, 'mfa', None)
        if not (mfa and mfa.is_enabled):
            return _err('Two-factor authentication is not enabled.', 400, 'mfa_error')
        code = ser.validated_data['otp']
        try:
            ok = mfa_service.verify_code(user, mfa, code)
        except mfa_service.MFALocked:
            return _err('Too many attempts. Try again later.', 429, 'mfa_locked')
        if not ok:
            return _err('Invalid code.', 400, 'mfa_invalid')
        mfa_service.disable(user)
        return Response({'enabled': False})


class MFARegenerateRecoveryCodesView(APIView):
    permission_classes = [IsAuthenticated, IsActiveUser]
    throttle_classes = [MFASetupThrottle]

    def post(self, request):
        ser = MFARegenerateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if not request.user.check_password(ser.validated_data['password']):
            return _err('Password is incorrect.', 400, 'mfa_error')
        try:
            codes = mfa_service.regenerate_recovery_codes(request.user)
        except mfa_service.MFAError as e:
            return _err(str(e), 400, 'mfa_error')
        return Response({'recovery_codes': codes})
