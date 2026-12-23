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
