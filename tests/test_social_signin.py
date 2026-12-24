"""Sign in, register and connect with Google or Apple (apps/accounts/social_*.py).

Tokens here are signed with a local key that stands in for the provider's;
everything else (nonce cookie, claims checks, matching, sessions) is real.
"""
import importlib
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.apps import apps as django_apps
from django.core.cache import cache
from django.core.signing import TimestampSigner
from rest_framework.test import APIClient

from apps.accounts import social_auth
from apps.accounts.models import LoginAttempt, SocialIdentity, User
from apps.core import runtime_config

pytestmark = pytest.mark.django_db
IDS = {'google': '1234-test.apps.googleusercontent.com', 'apple': 'online.passmark.signin'}
ISS = {'google': 'https://accounts.google.com', 'apple': 'https://appleid.apple.com'}
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PASSWORD = 'pass12345'
NONCE_URL, LINK_URL = '/api/v1/auth/social/nonce/', '/api/v1/auth/social/link/'
both = pytest.mark.parametrize('provider', ['google', 'apple'])


class _FakeJwks:
    def get_signing_key_from_jwt(self, token):
        return type('Key', (), {'key': KEY.public_key()})


@pytest.fixture(autouse=True)
def configured(settings, monkeypatch):
    cache.clear()
    settings.GOOGLE_OAUTH_CLIENT_ID, settings.APPLE_SERVICES_ID = IDS['google'], IDS['apple']
    settings.PASSMARK_PUBLIC_BASE_URL = 'https://passmark.online'
    settings.ALLOWED_HOSTS = ['*']
    monkeypatch.setattr(social_auth, '_jwks_client', lambda provider: _FakeJwks())
    yield
    cache.clear()


def token(provider, issued_nonce, key=KEY, **over):
    now = int(time.time())
    claims = {'iss': ISS[provider], 'aud': IDS[provider], 'sub': '1099', 'email': 'ada@example.com',
              'email_verified': True, 'iat': now, 'exp': now + 600, 'nonce': issued_nonce}
    if provider == 'google':
        claims.update(given_name='Ada', family_name='Lovelace')
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm='RS256', headers={'kid': 'k1'})


def browser():
    """(client holding the nonce cookie, the nonce)"""
    c = APIClient()
    return c, c.post(NONCE_URL).json()['nonce']


def sign_in(provider, claims=None, key=KEY, **body):
    c, nonce = browser()
    cred = token(provider, nonce, key=key, **(claims or {}))
    return c.post(f'/api/v1/auth/{provider}/', {'credential': cred, **body}, format='json')


def make_user(email='ada@example.com', **kw):
    kw.setdefault('role', 'student')
    return User.objects.create_user(email=email, password=PASSWORD, **kw)


def refused(res, code, status=400):
    assert (res.status_code, res.json()['error_type']) == (status, code), res.content
    assert 'access' not in res.json() and 'al_access' not in res.cookies
    return True


# ── tokens and nonces ───────────────────────────────────────────────────
@both
@pytest.mark.parametrize('claims', [
    {'aud': 'someone.else'}, {'iss': 'https://evil.example'}, {'exp': int(time.time()) - 3600},
    {'sub': None}, {'sub': ''},
])
def test_bad_claims_are_refused(provider, claims):
    assert refused(sign_in(provider, claims), f'{provider}_token_invalid')
    assert not User.objects.exists()


@both
def test_forged_signature_and_garbage_are_refused(provider):
    assert refused(sign_in(provider, key=OTHER_KEY), f'{provider}_token_invalid')
    for junk in (None, '', 'x' * 5000, ['a'], 'a.b.c'):
        c, _nonce = browser()
        res = c.post(f'/api/v1/auth/{provider}/', {'credential': junk}, format='json')
        assert res.status_code == 400


def test_a_google_token_is_not_an_apple_token():
    c, nonce = browser()
    res = c.post('/api/v1/auth/apple/', {'credential': token('google', nonce)}, format='json')
    assert refused(res, 'apple_token_invalid')


@both
def test_replayed_token_is_refused(provider):
    c, nonce = browser()
    cred = token(provider, nonce)
    assert c.post(f'/api/v1/auth/{provider}/', {'credential': cred}, format='json').status_code == 201
    assert refused(c.post(f'/api/v1/auth/{provider}/', {'credential': cred}, format='json'), f'{provider}_expired')


@both
def test_token_from_another_browser_is_refused(provider):
    _victim, nonce = browser()
    thief, _other = browser()
    res = thief.post(f'/api/v1/auth/{provider}/', {'credential': token(provider, nonce)}, format='json')
    assert refused(res, f'{provider}_expired')
    res = APIClient().post(f'/api/v1/auth/{provider}/', {'credential': token(provider, nonce)}, format='json')
    assert refused(res, f'{provider}_expired')


def test_missing_invented_and_old_nonces_are_refused(monkeypatch):
    assert refused(sign_in('google', {'nonce': None}), 'google_expired')
    c = APIClient()
    c.cookies[social_auth.NONCE_COOKIE] = 'invented'
    res = c.post('/api/v1/auth/google/', {'credential': token('google', 'invented')}, format='json')
    assert refused(res, 'google_expired')
    real = TimestampSigner.timestamp
    c = APIClient()
    monkeypatch.setattr(TimestampSigner, 'timestamp', lambda self: _b62(int(time.time()) - 31 * 60))
    nonce = c.post(NONCE_URL).json()['nonce']
    monkeypatch.setattr(TimestampSigner, 'timestamp', real)
    res = c.post('/api/v1/auth/google/', {'credential': token('google', nonce)}, format='json')
    assert refused(res, 'google_expired')


def _b62(n):
    from django.core.signing import b62_encode
    return b62_encode(n)


def test_nonce_cookie_is_private_and_two_tabs_share_it():
    c = APIClient()
    first = c.post(NONCE_URL)
    cookie = first.cookies[social_auth.NONCE_COOKIE]
    assert cookie['httponly'] and cookie['samesite'] == 'Strict'
    nonce = first.json()['nonce']
    assert c.post(NONCE_URL).json()['nonce'] == nonce
    c.post('/api/v1/auth/google/', {'credential': token('google', nonce)}, format='json')
    assert c.post(NONCE_URL).json()['nonce'] != nonce      # used: a new one


# ── registering ─────────────────────────────────────────────────────────
@both
def test_new_person_gets_a_student_account(provider):
    res = sign_in(provider, first_name=' Ada\n', last_name='Lovelace', device_token='dev-1')
    assert res.status_code == 201 and res.json()['created'] is True and 'al_access' in res.cookies
    user = User.objects.get(email='ada@example.com')
    assert (user.role, user.first_name, user.last_name) == ('student', 'Ada', 'Lovelace')
    assert not user.has_usable_password() and user.metadata['signup_method'] == provider
    assert user.metadata['terms_version']
    assert user.social_identities.get().subject == '1099'


def test_apple_without_a_name_uses_the_email():
    assert sign_in('apple', first_name={'x': 1}).status_code == 201
    assert User.objects.get().first_name == 'ada'


@both
def test_parent_and_staff_intents(provider):
    assert sign_in(provider, intent='parent').status_code == 201
    assert User.objects.get().role == 'parent'
    assert refused(sign_in(provider, {'sub': '2', 'email': 'tutor@example.com'}, intent='teacher'),
                   f'{provider}_use_form')
    assert User.objects.count() == 1


@both
@pytest.mark.parametrize('claims', [{'email_verified': False}, {'email_verified': 'false'},
                                    {'email_verified': None}, {'email': None}])
def test_unverified_or_missing_email_cannot_register(provider, claims):
    assert refused(sign_in(provider, claims), f'{provider}_email_unverified')
    assert not User.objects.exists()


def test_apple_relay_address_and_string_booleans_are_valid():
    relay = 'abc123@privaterelay.appleid.com'
    assert sign_in('apple', {'email': relay, 'email_verified': 'true', 'is_private_email': 'true'}).status_code == 201
    assert User.objects.get().email == relay


# ── coming back: the provider ID decides, not the email ─────────────────
@both
def test_linked_person_signs_in_whatever_the_email_says(provider):
    user = make_user('old@example.com')
    SocialIdentity.objects.create(user=user, provider=provider, subject='1099')
    make_user('ada@example.com')
    for claims in ({}, {'email': None}, {'email_verified': False}):
        res = sign_in(provider, claims)
        assert res.status_code == 200 and res.json()['created'] is False
    assert LoginAttempt.objects.filter(user=user, success=True).count() == 3
    assert SocialIdentity.objects.count() == 1


# ── a matching email never links by itself ──────────────────────────────
@both
def test_matching_email_needs_the_password(provider):
    user = make_user('Ada@Example.com')
    res = sign_in(provider)
    body = res.json()
    assert res.status_code == 200 and body['link_required'] is True
    assert 'access' not in body and 'al_access' not in res.cookies and not SocialIdentity.objects.exists()

    c = APIClient()
    wrong = c.post(LINK_URL, {'link_token': body['link_token'], 'password': 'nope'}, format='json')
    assert refused(wrong, 'password_incorrect') and not SocialIdentity.objects.exists()
    user.refresh_from_db()
    assert user.failed_login_attempts == 1

    ok = c.post(LINK_URL, {'link_token': body['link_token'], 'password': PASSWORD}, format='json')
    assert ok.status_code == 200 and ok.json()['access'] and 'al_access' in ok.cookies
    assert user.social_identities.get().provider == provider
    assert sign_in(provider).json()['access']               # next time: straight in


def test_wrong_link_passwords_lock_the_account():
    user = make_user()
    link = sign_in('google').json()['link_token']
    for _ in range(5):
        APIClient().post(LINK_URL, {'link_token': link, 'password': 'nope'}, format='json')
    res = APIClient().post(LINK_URL, {'link_token': link, 'password': PASSWORD}, format='json')
    assert refused(res, 'no_active_account', 401) and not user.social_identities.exists()


@pytest.mark.parametrize('bad', ['', 'x:y:z', None, 7])
def test_invented_link_tokens_are_refused(bad):
    res = APIClient().post(LINK_URL, {'link_token': bad, 'password': PASSWORD}, format='json')
    assert refused(res, 'social_link_expired')


def test_link_step_stops_when_provider_is_off_or_email_changed(settings):
    user = make_user()
    link = sign_in('google').json()['link_token']
    User.objects.filter(pk=user.pk).update(email='moved@example.com')
    body = {'link_token': link, 'password': PASSWORD}
    assert refused(APIClient().post(LINK_URL, body, format='json'), 'social_link_expired')
    User.objects.filter(pk=user.pk).update(email='ada@example.com')
    settings.GOOGLE_OAUTH_CLIENT_ID = ''
    assert refused(APIClient().post(LINK_URL, body, format='json'), 'social_link_expired')


def test_account_without_a_password_connects_from_the_profile():
    assert sign_in('google').status_code == 201
    assert refused(sign_in('apple'), 'social_connect_from_profile', 409)
    assert SocialIdentity.objects.count() == 1


@both
def test_account_linked_to_another_identity_is_refused(provider):
    SocialIdentity.objects.create(user=make_user(), provider=provider, subject='777')
    assert refused(sign_in(provider), f'{provider}_account_mismatch')


# ── existing rules still apply ──────────────────────────────────────────
def _with_mfa(monkeypatch):
    monkeypatch.setattr(User, 'mfa', property(lambda self: type('M', (), {'is_enabled': True})()), raising=False)


@both
@pytest.mark.parametrize('remember_me', [False, True])
def test_remember_me_decides_whether_cookies_outlive_the_browser(provider, remember_me):
    for status in (201, 200):                  # a new account, then the same person again
        res = sign_in(provider, remember_me=remember_me)
        assert res.status_code == status, res.content
        for name in ('al_access', 'al_refresh', 'al_signed_in', 'sessionid'):
            assert bool(res.cookies[name]['max-age']) is remember_me, name


@both
def test_two_step_sign_in_still_applies(provider, monkeypatch):
    SocialIdentity.objects.create(user=make_user(role='admin'), provider=provider, subject='1099')
    _with_mfa(monkeypatch)
    res = sign_in(provider)
    assert res.json()['mfa_required'] is True and 'access' not in res.json() and 'al_access' not in res.cookies


def test_password_alone_cannot_link_a_two_step_account(monkeypatch):
    make_user()
    link = sign_in('google').json()['link_token']
    _with_mfa(monkeypatch)
    res = APIClient().post(LINK_URL, {'link_token': link, 'password': PASSWORD}, format='json')
    assert refused(res, 'social_connect_from_profile', 409) and not SocialIdentity.objects.exists()


@both
@pytest.mark.parametrize('linked', [True, False])
@pytest.mark.parametrize('state', [{'is_active': False}, {'pin_login': True}])
def test_blocked_accounts_cannot_sign_in(provider, linked, state):
    user = make_user()
    User.objects.filter(pk=user.pk).update(**state)
    if linked:
        SocialIdentity.objects.create(user=user, provider=provider, subject='1099')
    assert refused(sign_in(provider), 'no_active_account', 401)


@both
def test_disabled_provider(provider, settings):
    row = runtime_config.SECTIONS['social_login']
    from apps.analytics.models import SystemConfig
    SystemConfig.objects.create(key=row['key'], value={f'{provider}_enabled': False}, is_active=True)
    cache.clear()
    assert refused(sign_in(provider), f'{provider}_not_configured', 404)
    assert SocialIdentity.objects.count() == 0


# ── profile: connect and disconnect ─────────────────────────────────────
def _connect(user, provider, password=PASSWORD, **claims):
    c, nonce = browser()
    c.force_authenticate(user)
    return c.post(f'/api/v1/users/me/sign-in-methods/{provider}/',
                  {'credential': token(provider, nonce, **claims), 'password': password}, format='json')


@both
def test_connect_with_a_different_email_then_disconnect(provider):
    user = make_user('me@school.test')
    assert refused(_connect(user, provider, password='nope'), 'password_incorrect')
    assert _connect(user, provider, email='hidden@privaterelay.appleid.com').status_code == 200
    assert sign_in(provider).json()['access']
    c = APIClient()
    c.force_authenticate(user)
    assert c.delete(f'/api/v1/users/me/sign-in-methods/{provider}/').status_code == 200
    assert not user.social_identities.exists()


def test_connect_refuses_an_identity_someone_else_has():
    SocialIdentity.objects.create(user=make_user('a@x.test'), provider='google', subject='1099')
    assert refused(_connect(make_user('b@x.test'), 'google'), 'google_already_linked', 409)


def test_connect_needs_a_session_and_a_known_provider():
    assert APIClient().post('/api/v1/users/me/sign-in-methods/google/', {}, format='json').status_code == 401
    assert _connect(make_user(), 'google', aud='x').status_code == 400
    c = APIClient()
    c.force_authenticate(User.objects.get())
    assert c.post('/api/v1/users/me/sign-in-methods/github/', {}, format='json').status_code == 404


def test_the_only_way_in_cannot_be_removed():
    sign_in('google')
    user = User.objects.get()
    c = APIClient()
    c.force_authenticate(user)
    assert refused(c.delete('/api/v1/users/me/sign-in-methods/google/'), 'social_last_method')
    assert _connect(user, 'apple', password='', sub='a-1').status_code == 200
    assert c.delete('/api/v1/users/me/sign-in-methods/google/').status_code == 200


# ── pages ───────────────────────────────────────────────────────────────
GOOGLE_JS, APPLE_JS = 'accounts.google.com/gsi/client', 'appleid.cdn-apple.com'


@pytest.mark.parametrize('path', ['/login/', '/register/'])
def test_buttons_show_when_configured(client, settings, path):
    res = client.get(path, HTTP_HOST='passmark.online')
    html = res.content.decode()
    assert GOOGLE_JS in html and IDS['google'] in html and APPLE_JS in html and IDS['apple'] in html
    assert 'data-apple-redirect="https://passmark.online/login/"' in html
    assert res['Cross-Origin-Opener-Policy'] == 'same-origin-allow-popups'
    # Google answers 400 "origin is not allowed" when the page hides its address.
    assert res['Referrer-Policy'] == 'strict-origin-when-cross-origin'
    settings.GOOGLE_OAUTH_CLIENT_ID = settings.APPLE_SERVICES_ID = ''
    html = client.get(path, HTTP_HOST='passmark.online').content.decode()
    assert GOOGLE_JS not in html and APPLE_JS not in html and 'al-social-signin.js' not in html


@pytest.mark.parametrize('host', ['localhost', '192.168.1.10:8447', 'passmark.internal'])
def test_apple_button_is_hidden_where_apple_cannot_work(client, host):
    html = client.get('/login/', HTTP_HOST=host, secure=True).content.decode()
    assert APPLE_JS not in html and GOOGLE_JS in html


def test_other_pages_keep_the_strict_opener_policy(client):
    res = client.get('/about/')
    assert res['Cross-Origin-Opener-Policy'] == res['Referrer-Policy'] == 'same-origin'


def test_profile_lists_connected_accounts(client):
    user = make_user()
    SocialIdentity.objects.create(user=user, provider='apple', subject='1', email='relay@privaterelay.appleid.com')
    client.force_login(user)
    html = client.get('/profile/', HTTP_HOST='passmark.online').content.decode()
    assert 'relay@privaterelay.appleid.com' in html and 'data-social-disconnect="apple"' in html
    assert GOOGLE_JS in html and APPLE_JS not in html       # only what is still to connect


# ── stored links ────────────────────────────────────────────────────────
def test_migration_copies_google_links_once_per_google_account():
    first = make_user('a@x.test', metadata={'google_sub': '55'})
    make_user('b@x.test', metadata={'google_sub': '55'})
    make_user('c@x.test', metadata={})
    importlib.import_module('apps.accounts.migrations.0031_socialidentity').copy_google_links(django_apps, None)
    assert list(SocialIdentity.objects.values_list('user_id', 'provider', 'subject')) == [(first.pk, 'google', '55')]


def test_data_export_and_erasure_cover_links():
    from apps.accounts import data_export
    from apps.accounts.user_admin import anonymise_user
    user = make_user()
    SocialIdentity.objects.create(user=user, provider='apple', subject='1', email='r@x.test')
    row, = data_export.build(user)['social_sign_ins']
    assert row['provider'] == 'apple' and 'subject' not in row
    root = make_user('root@x.test', role='superadmin', is_superuser=True)
    anonymise_user(root, user, 'asked to be removed', user.email)
    assert not SocialIdentity.objects.exists()


def test_french_pages_and_privacy_policy(client):
    client.cookies['django_language'] = 'fr'
    html = client.get('/login/', HTTP_HOST='passmark.online').content.decode()
    assert 'Associer et se connecter' in html and 'gsi/client?hl=fr' in html
    client.cookies['django_language'] = 'en'
    html = client.get('/privacy/').content.decode()
    assert 'Google or Apple sign-in, if you use it' in html and 'Disconnect Google or Apple sign-in' in html
