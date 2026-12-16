"""Sign in / register with Google (Google Identity Services ID-token flow).

The browser gets a Google-signed ID token; POST /api/v1/auth/google/ verifies
its signature (Google's JWKS), audience (our client ID), issuer, expiry and
that the email is verified, then signs in the matching account or creates a
student/parent account.
"""
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from rest_framework.test import APIClient

from apps.accounts import google_auth
from apps.accounts.models import LoginAttempt, User

pytestmark = pytest.mark.django_db
URL = '/api/v1/auth/google/'
CLIENT_ID = '1234-test.apps.googleusercontent.com'
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _SigningKey:
    key = KEY.public_key()


class _FakeJwks:
    def get_signing_key_from_jwt(self, token):
        return _SigningKey()


def _token(**over):
    now = int(time.time())
    claims = {'iss': 'https://accounts.google.com', 'aud': CLIENT_ID, 'sub': '1099',
              'email': 'ada@gmail.com', 'email_verified': True, 'given_name': 'Ada',
              'family_name': 'Lovelace', 'iat': now, 'exp': now + 600}
    claims.update(over)
    return jwt.encode(claims, KEY, algorithm='RS256', headers={'kid': 'k1'})


@pytest.fixture(autouse=True)
def google(settings, monkeypatch):
    settings.GOOGLE_OAUTH_CLIENT_ID = CLIENT_ID
    monkeypatch.setattr(google_auth, '_jwks_client', lambda: _FakeJwks())


def _post(**data):
    return APIClient().post(URL, data, format='json')


# ── token verification ──────────────────────────────────────────────────
def test_valid_token_is_accepted():
    claims = google_auth.verify_id_token(_token())
    assert claims['email'] == 'ada@gmail.com' and claims['sub'] == '1099'


@pytest.mark.parametrize('over, code', [
    ({'aud': 'someone-else.apps.googleusercontent.com'}, 'google_token_invalid'),
    ({'iss': 'https://evil.example'}, 'google_token_invalid'),
    ({'exp': int(time.time()) - 3600}, 'google_token_invalid'),
    ({'email_verified': False}, 'google_email_unverified'),
])
def test_bad_tokens_are_refused(over, code):
    with pytest.raises(google_auth.GoogleTokenError) as exc:
        google_auth.verify_id_token(_token(**over))
    assert exc.value.code == code


def test_token_signed_by_another_key_is_refused():
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode({'iss': 'accounts.google.com', 'aud': CLIENT_ID, 'sub': '1', 'email': 'x@gmail.com',
                         'email_verified': True, 'iat': int(time.time()), 'exp': int(time.time()) + 600},
                        other, algorithm='RS256')
    with pytest.raises(google_auth.GoogleTokenError):
        google_auth.verify_id_token(forged)


def test_disabled_without_client_id(settings):
    settings.GOOGLE_OAUTH_CLIENT_ID = ''
    res = _post(credential=_token())
    assert res.status_code == 404 and res.json()['error_type'] == 'google_not_configured'


# ── sign up ─────────────────────────────────────────────────────────────
def test_new_google_user_gets_a_student_account_and_tokens():
    res = _post(credential=_token(), device_token='dev-1')
    assert res.status_code == 201, res.content
    body = res.json()
    assert body['created'] is True and body['access'] and body['refresh']
    assert 'al_access' in res.cookies
    user = User.objects.get(email='ada@gmail.com')
    assert user.role == 'student' and user.first_name == 'Ada' and user.last_name == 'Lovelace'
    assert not user.has_usable_password()
    assert user.metadata['google_sub'] == '1099' and user.metadata['signup_method'] == 'google'


def test_parent_intent_and_staff_intents():
    assert _post(credential=_token(), intent='parent').status_code == 201
    assert User.objects.get(email='ada@gmail.com').role == 'parent'
    res = _post(credential=_token(email='tutor@gmail.com', sub='2'), intent='teacher')
    assert res.status_code == 400 and res.json()['error_type'] == 'google_use_form'
    assert not User.objects.filter(email='tutor@gmail.com').exists()


# ── sign in ─────────────────────────────────────────────────────────────
def test_existing_account_signs_in_and_is_linked():
    user = User.objects.create_user(email='Ada@Gmail.com', password='pass12345', role='student')
    res = _post(credential=_token())
    assert res.status_code == 200 and res.json()['created'] is False
    user.refresh_from_db()
    assert user.metadata['google_sub'] == '1099'
    assert LoginAttempt.objects.filter(user=user, success=True).exists()


def test_account_linked_to_another_google_account_is_refused():
    User.objects.create_user(email='ada@gmail.com', password='pass12345', role='student',
                             metadata={'google_sub': '777'})
    res = _post(credential=_token())
    assert res.status_code == 400 and res.json()['error_type'] == 'google_account_mismatch'


def test_mfa_still_applies(monkeypatch):
    user = User.objects.create_user(email='ada@gmail.com', password='pass12345', role='admin')

    class _Mfa:
        is_enabled = True
    monkeypatch.setattr(User, 'mfa', property(lambda self: _Mfa()), raising=False)
    res = _post(credential=_token())
    assert res.status_code == 200
    assert res.json()['mfa_required'] is True and res.json()['mfa_token']
    assert 'access' not in res.json()
    assert user.pk


def test_inactive_account_cannot_sign_in():
    User.objects.create_user(email='ada@gmail.com', password='pass12345', role='student', is_active=False)
    res = _post(credential=_token())
    assert res.status_code == 401
    assert 'access' not in res.json()


# ── pages ───────────────────────────────────────────────────────────────
def test_login_and_register_pages_show_google_button(client, settings):
    for path in ('/login/', '/register/'):
        html = client.get(path).content.decode()
        assert 'accounts.google.com/gsi/client' in html and CLIENT_ID in html
    settings.GOOGLE_OAUTH_CLIENT_ID = ''
    assert 'accounts.google.com/gsi/client' not in client.get('/login/').content.decode()
