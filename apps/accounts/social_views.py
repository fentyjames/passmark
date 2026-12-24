"""Sign in, register and connect with Google or Apple.

POST /api/v1/auth/social/nonce/              a one-time nonce for this browser
POST /api/v1/auth/google/ | auth/apple/      sign in or register
POST /api/v1/auth/social/link/               confirm a link with the password
POST|DELETE /api/v1/users/me/sign-in-methods/<provider>/   connect / disconnect

Same outcomes as the password login (MFATokenObtainPairView): a session plus
its cookies, or an MFA challenge. People are found by the provider's own ID
first. A verified email that belongs to an existing account never links by
itself: the owner confirms with their password. A new email gets a student or
parent account; teacher and institution sign-ups use the registration form.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.core.signing import BadSignature, TimestampSigner
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.settings import api_settings as jwt_settings

from apps.core.policies import acceptance_metadata

from . import sessions, social_auth
from .auth_cookies import _secure, set_auth_cookies
from .mfa_views import _SIGNER, LoginThrottle, MFASetupThrottle, _err, _tokens, _TolerantScopeThrottle
from .models import LoginAttempt, SocialIdentity
from .permissions import IsActiveUser

LINK_MAX_AGE = 10 * 60
_LINK_SIGNER = TimestampSigner(salt='accounts.social.link')


class SocialNonceThrottle(_TolerantScopeThrottle, AnonRateThrottle):
    scope = 'social_nonce'


def _token_error(exc):
    label = {'p': social_auth.PROVIDERS[exc.provider]['label']}
    code, detail = {
        'not_configured': (404, _('Sign in with %(p)s is not available.')),
        'unreachable': (503, _('%(p)s could not be reached. Please try again in a moment.')),
        'expired': (400, _('This %(p)s sign-in has expired. Please try again.')),
        'email_unverified': (400, _('Your %(p)s account has no verified email address.')),
    }.get(exc.reason, (400, _('%(p)s sign-in could not be verified. Please try again.')))
    return _err(detail % label, code, exc.code)


def _flag(raw):
    return raw if isinstance(raw, bool) else str(raw).lower() not in ('false', '0', 'no')


def _name(value):
    """Apple's name comes from the browser: plain text, one line, bounded."""
    return ' '.join(str(value).split())[:150] if isinstance(value, str) else ''


def _refuse_if_blocked(request, user, email):
    """A 401 response when the account may not sign in here, else None."""
    if user.locked_until and not user.is_locked:
        user.unlock_account()
    if not (getattr(user, 'pin_login', False) or not user.is_active or user.is_locked):
        return None
    sessions.record_attempt(
        request, email=email, user=user, success=False,
        reason=LoginAttempt.REASON_LOCKED if user.is_locked else LoginAttempt.REASON_INACTIVE)
    return _err(_('This account cannot sign in right now. Contact your administrator.'),
                status.HTTP_401_UNAUTHORIZED, 'no_active_account')


def _finish(request, user, device_hash, remember_me, created=False):
    """The MFA challenge, or an open session with its cookies."""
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
        sessions.bind_django_session(
            request, user, login_session.id,
            browser_session=sessions.is_browser_session(refresh))
    except Exception:
        pass
    resp = Response(dict(_tokens(refresh), created=created),
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
    set_auth_cookies(resp, request, refresh.access_token, refresh)
    return resp


def _link(user, provider, subject, email):
    """Attach the identity. -> None, or the refusal response."""
    label = {'p': social_auth.PROVIDERS[provider]['label']}
    try:
        with transaction.atomic():
            identity, _created = SocialIdentity.objects.get_or_create(
                user=user, provider=provider, defaults={'subject': subject, 'email': email})
    except IntegrityError:
        return _err(_('This %(p)s account is already connected to another PassMark account.') % label,
                    status.HTTP_409_CONFLICT, f'{provider}_already_linked')
    if identity.subject != subject:
        return _err(_('This account is linked to a different %(p)s account.') % label,
                    400, f'{provider}_account_mismatch')
    return None


class SocialNonceView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [SocialNonceThrottle]

    def post(self, request):
        nonce = social_auth.issue_nonce(request.COOKIES.get(social_auth.NONCE_COOKIE, ''))
        resp = Response({'nonce': nonce})
        resp['Cache-Control'] = 'no-store'
        resp.set_cookie(social_auth.NONCE_COOKIE, nonce, max_age=social_auth.NONCE_MAX_AGE, path='/api/v1/',
                        secure=_secure(request), httponly=True, samesite='Strict')
        return resp


def _verify(request, provider):
    return social_auth.verify_id_token(provider, request.data.get('credential'),
                                       request.COOKIES.get(social_auth.NONCE_COOKIE, ''))


class SocialSignInView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]
    provider = None

    def post(self, request):
        provider = self.provider
        try:
            person = _verify(request, provider)
        except social_auth.SocialTokenError as exc:
            return _token_error(exc)
        subject, email = person['subject'], person['email']
        device_hash = sessions.hash_device_token(request.data.get('device_token'))
        remember_me = _flag(request.data.get('remember_me', True))

        identity = (SocialIdentity.objects.select_related('user')
                    .filter(provider=provider, subject=subject).first())
        if identity:
            return (_refuse_if_blocked(request, identity.user, identity.user.email)
                    or _finish(request, identity.user, device_hash, remember_me))
        if not email:
            return _token_error(social_auth.SocialTokenError(provider, 'email_unverified'))

        user = get_user_model().objects.filter(email__iexact=email).first()
        if user:
            return self._existing(request, user, subject, email, device_hash, remember_me)
        return self._register(request, person, device_hash, remember_me)

    def _existing(self, request, user, subject, email, device_hash, remember_me):
        """The email matches, the provider ID is new: ask for proof of ownership."""
        provider = self.provider
        refused = _refuse_if_blocked(request, user, email)
        if refused:
            return refused
        label = {'p': social_auth.PROVIDERS[provider]['label']}
        if user.social_identities.filter(provider=provider).exists():
            sessions.record_attempt(request, email=email, user=user, success=False,
                                    reason=LoginAttempt.REASON_BAD_CREDENTIALS)
            return _err(_('This account is linked to a different %(p)s account.') % label,
                        400, f'{provider}_account_mismatch')
        if not user.has_usable_password():
            return _err(_('You already have a PassMark account with this email. Sign in the way you usually '
                          'do, then connect %(p)s from your profile.') % label,
                        status.HTTP_409_CONFLICT, 'social_connect_from_profile')
        token = _LINK_SIGNER.sign_object({'uid': str(user.pk), 'p': provider, 'sub': subject, 'email': email,
                                          'dh': device_hash, 'rm': remember_me})
        return Response({'link_required': True, 'link_token': token, 'email': email,
                         'provider': provider, 'created': False})

    def _register(self, request, person, device_hash, remember_me):
        provider, email = self.provider, person['email']
        intent = request.data.get('intent') or 'student'
        if intent in ('teacher', 'institution'):
            return _err(_('Teacher and institution accounts need approval. '
                          'Please use the registration form.'), 400, f'{provider}_use_form')
        role = intent if intent in ('student', 'parent') else 'student'
        # Apple gives the name to the page, once, and never in the token.
        first = _name(person['first_name']) or _name(request.data.get('first_name'))
        last = _name(person['last_name']) or _name(request.data.get('last_name'))
        user = get_user_model()(
            email=email, first_name=first or email.split('@')[0][:150], last_name=last,
            role=role, status='active', is_active=True,
            metadata={'registration_intent': role, 'signup_method': provider, **acceptance_metadata()})
        user.set_unusable_password()
        try:
            with transaction.atomic():
                user.save()
                SocialIdentity.objects.create(user=user, provider=provider, subject=person['subject'], email=email)
        except IntegrityError:      # two first sign-ins at once
            return _err(_('Please try again.'), status.HTTP_409_CONFLICT, 'social_try_again')
        return _finish(request, user, device_hash, remember_me, created=True)


class SocialLinkView(APIView):
    """{link_token, password}: the owner of the matching account agrees."""
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]

    def post(self, request):
        expired = _err(_('This step has expired. Please sign in again.'), 400, 'social_link_expired')
        try:
            data = _LINK_SIGNER.unsign_object(str(request.data.get('link_token') or ''), max_age=LINK_MAX_AGE)
        except BadSignature:
            return expired
        user = get_user_model().objects.filter(pk=data['uid']).first()
        # The provider may have been switched off, or the email changed, meanwhile.
        if not user or not social_auth.client_id(data['p']) or user.email.lower() != data['email']:
            return expired
        refused = _refuse_if_blocked(request, user, user.email)
        if refused:
            return refused
        password = request.data.get('password')
        if not isinstance(password, str) or not user.check_password(password):
            sessions.record_attempt(request, email=user.email, user=user, success=False,
                                    reason=LoginAttempt.REASON_BAD_CREDENTIALS)
            user.record_failed_login()
            return _err(_('Password is incorrect.'), 400, 'password_incorrect')
        mfa = getattr(user, 'mfa', None)
        if mfa and mfa.is_enabled:
            # Link only after the second step: a password alone must not add a way in.
            return _err(_('This account uses two-step sign-in. Sign in with your password, then connect '
                          '%(p)s from your profile.') % {'p': social_auth.PROVIDERS[data['p']]['label']},
                        status.HTTP_409_CONFLICT, 'social_connect_from_profile')
        return (_link(user, data['p'], data['sub'], data['email'])
                or _finish(request, user, data['dh'], data['rm']))


class SocialIdentityView(APIView):
    """Connect (POST {credential, password}) or disconnect (DELETE) from the profile."""
    permission_classes = [IsAuthenticated, IsActiveUser]
    throttle_classes = [MFASetupThrottle]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if kwargs['provider'] not in social_auth.PROVIDERS:
            raise Http404

    def post(self, request, provider):
        user = request.user
        if getattr(user, 'pin_login', False):
            return _err(_('This is not available for this account.'), 400, 'social_not_available')
        if user.has_usable_password():
            password = request.data.get('password')
            if not isinstance(password, str) or not user.check_password(password):
                return _err(_('Password is incorrect.'), 400, 'password_incorrect')
        try:
            person = _verify(request, provider)
        except social_auth.SocialTokenError as exc:
            return _token_error(exc)
        return (_link(user, provider, person['subject'], person['email'])
                or Response({'provider': provider, 'connected': True}))

    def delete(self, request, provider):
        user = request.user
        if not user.has_usable_password() and not user.social_identities.exclude(provider=provider).exists():
            return _err(_('This is your only way to sign in. Set a password first, using “Request a password '
                          'reset”.'), 400, 'social_last_method')
        user.social_identities.filter(provider=provider).delete()
        return Response({'provider': provider, 'connected': False})
