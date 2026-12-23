"""POST /api/v1/auth/google/ -- sign in or register with a Google ID token.

Same outcomes as the password login (MFATokenObtainPairView): a JWT pair plus
the `al_access` cookie, or an MFA challenge when the account has two-factor
authentication on. A new email gets a student (or parent) account with no
password; teacher and institution sign-ups keep their approval flow, so they
are sent to the registration form.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.settings import api_settings as jwt_settings

from apps.core.policies import acceptance_metadata

from . import google_auth, sessions
from .auth_cookies import set_auth_cookies
from .mfa_views import _SIGNER, LoginThrottle, _err, _tokens
from .models import LoginAttempt

ERRORS = {
    'google_not_configured': (404, 'Sign in with Google is not available.'),
    'google_token_invalid': (400, 'Google sign-in could not be verified. Please try again.'),
    'google_email_unverified': (400, 'Your Google account email is not verified.'),
    'google_unreachable': (503, 'Google could not be reached. Please try again in a moment.'),
}


def _remember(raw):
    return raw if isinstance(raw, bool) else str(raw).lower() not in ('false', '0', 'no')


class GoogleSignInView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]

    def post(self, request):
        try:
            claims = google_auth.verify_id_token(request.data.get('credential'))
        except google_auth.GoogleTokenError as exc:
            code, msg = ERRORS.get(exc.code, ERRORS['google_token_invalid'])
            return _err(_(msg), code, exc.code)

        email = claims['email'].strip().lower()
        sub = str(claims['sub'])
        device_hash = sessions.hash_device_token(request.data.get('device_token'))
        remember_me = _remember(request.data.get('remember_me', True))
        User = get_user_model()
        user = User.objects.filter(email__iexact=email).first()
        created = False

        if user is None:
            intent = request.data.get('intent') or 'student'
            if intent in ('teacher', 'institution'):
                return _err(_('Teacher and institution accounts need approval. '
                              'Please use the registration form.'), 400, 'google_use_form')
            role = intent if intent in ('student', 'parent') else 'student'
            user = User(
                email=email,
                first_name=(claims.get('given_name') or email.split('@')[0])[:150],
                last_name=(claims.get('family_name') or '')[:150],
                role=role, status='active', is_active=True,
                metadata={'registration_intent': role, 'google_sub': sub, 'signup_method': 'google',
                          **acceptance_metadata()},
            )
            user.set_unusable_password()
            user.save()
            created = True
        else:
            if user.locked_until and not user.is_locked:
                user.unlock_account()
            if getattr(user, 'pin_login', False) or not user.is_active or user.is_locked:
                sessions.record_attempt(
                    request, email=email, user=user, success=False,
                    reason=LoginAttempt.REASON_LOCKED if user.is_locked else LoginAttempt.REASON_INACTIVE)
                return _err(_('This account cannot sign in right now. Contact your administrator.'),
                            status.HTTP_401_UNAUTHORIZED, 'no_active_account')
            meta = dict(user.metadata or {})
            linked = meta.get('google_sub')
            if linked and linked != sub:
                sessions.record_attempt(request, email=email, user=user, success=False,
                                        reason=LoginAttempt.REASON_BAD_CREDENTIALS)
                return _err(_('This account is linked to a different Google account.'),
                            400, 'google_account_mismatch')
            if not linked:
                meta['google_sub'] = sub
                user.metadata = meta
                user.save(update_fields=['metadata'])
            mfa = getattr(user, 'mfa', None)
            if mfa and mfa.is_enabled:
                token = _SIGNER.sign_object({'uid': str(user.id), 'purpose': 'mfa_login',
                                             'dh': device_hash, 'rm': remember_me})
                return Response({'mfa_required': True, 'mfa_token': token, 'created': False})

        refresh, login_session = sessions.open_session(
            user, request, mfa_used=False, device_hash=device_hash, remember_me=remember_me)
        if jwt_settings.UPDATE_LAST_LOGIN:
            update_last_login(None, user)
        try:
            sessions.bind_django_session(request, user, login_session.id)
        except Exception:
            pass
        resp = Response(dict(_tokens(refresh), created=created),
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
        set_auth_cookies(resp, request, refresh.access_token, refresh)
        return resp
