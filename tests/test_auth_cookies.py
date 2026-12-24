"""Browser sign-in tokens live only in HttpOnly cookies (apps/accounts/auth_cookies.py)."""
import json

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

User = get_user_model()
pytestmark = pytest.mark.django_db

PASSWORD = 'Password@123'


@pytest.fixture
def user():
    return User.objects.create_user(email='cookie@p.test', password=PASSWORD, first_name='C',
                                    last_name='K', role='student')


def _login(client, user, **extra):
    r = client.post('/api/v1/auth/login/', data=json.dumps({'email': user.email, 'password': PASSWORD}),
                    content_type='application/json', **extra)
    assert r.status_code == 200, r.content
    return r


def test_login_sets_httponly_cookies(user):
    c = Client(enforce_csrf_checks=True)
    r = _login(c, user)
    access, refresh, hint = r.cookies['al_access'], r.cookies['al_refresh'], r.cookies['al_signed_in']
    assert access['httponly'] and refresh['httponly']
    assert not hint['httponly'] and hint.value == '1'
    assert refresh['path'] == '/api/v1/auth/'
    assert refresh['samesite'] == 'Strict' and access['samesite'] == 'Lax'
    assert int(access['max-age']) > 0 and int(refresh['max-age']) > 0
    # API clients still get the pair in the body.
    assert r.json()['access'] and r.json()['refresh']


def test_cookies_are_secure_over_https(user):
    r = _login(Client(), user, secure=True)
    for name in ('al_access', 'al_refresh', 'al_signed_in'):
        assert r.cookies[name]['secure'], name


def test_cookie_alone_authenticates_the_api(user):
    c = Client(enforce_csrf_checks=True)
    _login(c, user)
    c.cookies.pop('sessionid', None)          # prove the JWT cookie does it, not the session
    r = c.get('/api/v1/users/me/')
    assert r.status_code == 200 and r.json()['email'] == user.email


def test_cookie_authenticated_writes_need_csrf(user):
    c = Client(enforce_csrf_checks=True)
    _login(c, user)
    c.cookies.pop('sessionid', None)
    body = json.dumps({'plan_id': 'not-a-uuid'})
    r = c.post('/api/v1/billing/promo/quote/', data=body, content_type='application/json')
    assert r.status_code == 403 and 'CSRF' in r.json()['detail']
    c.get('/login/')                           # issues the csrftoken cookie
    token = c.cookies['csrftoken'].value
    r = c.post('/api/v1/billing/promo/quote/', data=body, content_type='application/json',
               HTTP_X_CSRFTOKEN=token)
    assert r.status_code == 404                # authenticated and past CSRF: bad plan id


def test_refresh_from_cookie_rotates_cookies(user):
    c = Client()
    first = _login(c, user).cookies['al_refresh'].value
    r = c.post('/api/v1/auth/refresh/', data='{}', content_type='application/json')
    assert r.status_code == 200, r.content
    assert r.cookies['al_refresh'].value != first and r.cookies['al_access']['httponly']


def test_failed_refresh_leaves_cookies_alone(user):
    c = Client()
    _login(c, user)
    c.cookies['al_refresh'] = 'garbage'
    r = c.post('/api/v1/auth/refresh/', data='{}', content_type='application/json')
    assert r.status_code == 401
    assert 'al_access' not in r.cookies       # another tab's fresh cookies must survive


def test_logout_from_cookie_clears_everything(user):
    c = Client()
    _login(c, user)
    old_refresh = c.cookies['al_refresh'].value
    r = c.post('/api/v1/auth/logout/', data='{}', content_type='application/json')
    assert r.status_code == 200
    for name in ('al_access', 'al_refresh', 'al_signed_in'):
        assert r.cookies[name].value == '' and int(r.cookies[name]['max-age']) == 0, name
    again = Client().post('/api/v1/auth/refresh/', data=json.dumps({'refresh': old_refresh}),
                          content_type='application/json')
    assert again.status_code == 401            # the refresh token was blacklisted


def test_stale_cookie_does_not_break_public_endpoints():
    c = Client()
    c.cookies['al_access'] = 'not-a-jwt'
    assert c.get('/api/v1/exam-bank/catalog/').status_code == 200


def test_register_sets_httponly_cookies():
    r = Client().post('/api/v1/auth/register/', data=json.dumps({
        'email': 'new@p.test', 'password': 'A-very-long-Passw0rd!', 'first_name': 'N', 'last_name': 'U',
        'accept_terms': True}),
        content_type='application/json')
    assert r.status_code == 201, r.content
    assert r.cookies['al_access']['httponly'] and r.cookies['al_refresh']['httponly']


# ── "Remember me" unticked: every sign-in cookie ends with the browser ──────

SIGN_IN_COOKIES = ('al_access', 'al_refresh', 'al_signed_in', 'sessionid')


def _assert_browser_only(response, names=SIGN_IN_COOKIES):
    for name in names:
        cookie = response.cookies[name]
        assert cookie.value, name
        assert cookie['max-age'] == '' and cookie['expires'] == '', name


def _assert_lasting(response, names=SIGN_IN_COOKIES):
    for name in names:
        assert int(response.cookies[name]['max-age']) > 0, name


def _sign_in(client, user, remember_me):
    r = client.post('/api/v1/auth/login/', data=json.dumps({
        'email': user.email, 'password': PASSWORD, 'remember_me': remember_me}),
        content_type='application/json')
    assert r.status_code == 200, r.content
    return r


def _refresh(client):
    r = client.post('/api/v1/auth/refresh/', data='{}', content_type='application/json')
    assert r.status_code == 200, r.content
    return r


def test_unticked_remember_me_sets_only_session_cookies(user):
    r = _sign_in(Client(), user, False)
    _assert_browser_only(r)
    assert r.cookies['al_access']['httponly'] and r.cookies['al_refresh']['httponly']


def test_ticked_remember_me_keeps_lasting_cookies(user):
    _assert_lasting(_sign_in(Client(), user, True))


def test_refresh_keeps_the_choice(user):
    jwt_cookies = SIGN_IN_COOKIES[:3]
    c = Client()
    _sign_in(c, user, False)
    for _ in range(2):                         # the rotated token must carry it on as well
        _assert_browser_only(_refresh(c), jwt_cookies)
    c = Client()
    _sign_in(c, user, True)
    _assert_lasting(_refresh(c), jwt_cookies)


def test_page_visit_rebuilds_the_django_session_as_browser_only(user):
    c = Client()
    _sign_in(c, user, False)
    del c.cookies['sessionid']
    _assert_browser_only(c.get('/dashboard/'), ['sessionid'])


def test_signing_in_again_ticked_makes_the_cookies_last(user):
    c = Client()
    _sign_in(c, user, False)
    _assert_lasting(_sign_in(c, user, True))
    _assert_browser_only(_sign_in(c, user, False))


@pytest.mark.parametrize('remember_me', [False, True])
def test_mfa_sign_in_honours_the_choice(user, remember_me, monkeypatch):
    from apps.accounts import mfa as mfa_service
    from apps.accounts.models import UserMFA
    UserMFA.objects.create(user=user, is_enabled=True)
    monkeypatch.setattr(mfa_service, 'verify_totp', lambda mfa, otp: True)
    c = Client()
    challenge = _sign_in(c, user, remember_me).json()
    assert challenge['mfa_required']
    r = c.post('/api/v1/auth/mfa/verify/', data=json.dumps({
        'mfa_token': challenge['mfa_token'], 'otp': '123456'}), content_type='application/json')
    assert r.status_code == 200, r.content
    (_assert_lasting if remember_me else _assert_browser_only)(r)
