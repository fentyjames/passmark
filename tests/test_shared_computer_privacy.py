"""What a shared computer keeps after someone leaves (docs/sign_in_cookies.md)."""
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory
from django.utils import timezone

from apps.exambank.models import ExamVisitor
from apps.exambank.services import visitors

User = get_user_model()
TEMPLATES = Path(__file__).resolve().parent.parent / 'templates'
PASSWORD = 'Password@123'
AUTH = '/api/v1/auth/'
OUR_PAGE = {'HTTP_SEC_FETCH_SITE': 'same-origin'}


def _post(client, url, body, **extra):
    return client.post(url, data=json.dumps(body), content_type='application/json', **extra)


@pytest.fixture
def user(db):
    return User.objects.create_user(email='shared@p.test', password=PASSWORD, first_name='S',
                                    last_name='C', role='student')


def _has_no_token(response):
    body = response.content.decode()
    assert 'eyJ' not in body and 'refresh' not in response.json() and 'access' not in response.json()
    assert response.json()['signed_in'] is True
    assert response.cookies['al_access'].value and response.cookies['al_refresh'].value


# ── the profile kept in localStorage ────────────────────────────────────────

def test_every_page_shell_cleans_up_the_saved_profile():
    for path in TEMPLATES.rglob('*.html'):
        src = path.read_text(encoding='utf-8')
        if '<html' not in src or path.parent.name == 'emails':
            continue
        if path.name in ('admin_mfa_challenge.html', 'install_cert.html'):   # no app scripts or account data
            continue
        assert '{% include "partials/user_cache.html" %}' in src, path


def test_saved_profile_has_no_private_fields():
    src = (TEMPLATES / 'partials/user_cache.html').read_text(encoding='utf-8')
    keep = set(re.findall(r"'(\w+)'", re.search(r'KEEP = \[(.*?)\]', src, re.S)[1]))
    assert keep == {'id', 'role', 'pin_login', 'is_staff', 'first_name', 'last_name', 'avatar',
                    'organization_name', 'id_card_eligible', 'id_card_type'}
    for path in TEMPLATES.rglob('*.html'):
        if path.name != 'user_cache.html':
            assert "localStorage.setItem('user'" not in path.read_text(encoding='utf-8'), path


# ── tokens in JSON ──────────────────────────────────────────────────────────

def test_our_pages_never_receive_tokens(user):
    c = Client()
    _has_no_token(_post(c, AUTH + 'login/', {'email': user.email, 'password': PASSWORD}, **OUR_PAGE))
    _has_no_token(_post(c, AUTH + 'refresh/', {}, **OUR_PAGE))
    _has_no_token(_post(c, AUTH + 'refresh/', {}))        # from the cookie: a browser, whatever it says
    assert c.get('/api/v1/users/me/').status_code == 200


def test_api_clients_still_receive_tokens(user):
    pair = _post(Client(), AUTH + 'login/', {'email': user.email, 'password': PASSWORD}).json()
    again = _post(Client(), AUTH + 'refresh/', {'refresh': pair['refresh']}).json()
    assert again['access'] and again['refresh']


def test_mfa_answer_has_no_tokens_for_our_pages(user, monkeypatch):
    from apps.accounts import mfa as mfa_service
    from apps.accounts.models import UserMFA
    UserMFA.objects.create(user=user, is_enabled=True)
    monkeypatch.setattr(mfa_service, 'verify_totp', lambda mfa, otp: True)
    c = Client()
    challenge = _post(c, AUTH + 'login/', {'email': user.email, 'password': PASSWORD}, **OUR_PAGE).json()
    _has_no_token(_post(c, AUTH + 'mfa/verify/', {'mfa_token': challenge['mfa_token'], 'otp': '123456'}, **OUR_PAGE))


# ── registration ────────────────────────────────────────────────────────────

@pytest.mark.django_db
@pytest.mark.parametrize('choice, lasts', [({'remember_me': False}, False), ({'remember_me': True}, True), ({}, True)])
def test_registration_has_the_remember_me_choice(choice, lasts):
    r = _post(Client(), AUTH + 'register/', {
        'email': 'new@p.test', 'password': 'A-very-long-Passw0rd!', 'first_name': 'N', 'last_name': 'U',
        'accept_terms': True, **choice}, **OUR_PAGE)
    assert r.status_code == 201, r.content
    _has_no_token(r)
    for name in ('al_access', 'al_refresh', 'al_signed_in', 'sessionid'):
        assert bool(r.cookies[name]['max-age']) is lasts, name


def test_register_page_offers_the_choice(client, db):
    html = client.get('/register/').content.decode()
    assert 'id="reg-remember"' in html and 'remember_me: this.rememberMe' in html


# ── free-exam guests ────────────────────────────────────────────────────────

@pytest.fixture
def guest(db, monkeypatch):
    """verify(**body) confirms one guest's contact in a fresh browser."""
    sent = []
    monkeypatch.setattr(visitors, '_deliver', lambda kind, contact, code: sent.append(code))
    monkeypatch.setattr(visitors, 'channel_available', lambda kind: True)

    def verify(**body):
        c = Client()
        api = '/api/v1/exam-bank/visitors/'
        assert _post(c, api + 'start/', {'full_name': 'Guest One', 'contact': '+23276123456',
                                         'consent': True}).status_code == 202
        r = _post(c, api + 'verify/', {'contact': '+23276123456', 'code': sent[-1], **body})
        assert r.status_code == 200, r.content
        return r.cookies['al_xv']
    return verify


def _recognised(cookie, issued_ago):
    ExamVisitor.objects.update(token_issued_at=timezone.now() - issued_ago)
    request = RequestFactory().get('/')
    request.COOKIES['al_xv'] = cookie.value
    return visitors.visitor_from_request(request) is not None


def test_guest_is_forgotten_with_the_browser_by_default(guest):
    cookie = guest()
    assert cookie['max-age'] == '' and cookie['expires'] == '' and cookie['httponly']
    assert _recognised(cookie, timedelta(hours=11))
    assert not _recognised(cookie, timedelta(hours=13))      # a restored cookie doesn't last either


def test_guest_who_asks_is_remembered_for_30_days(guest):
    cookie = guest(remember_me=True)
    assert cookie['max-age'] == 30 * 86400
    assert _recognised(cookie, timedelta(days=29)) and not _recognised(cookie, timedelta(days=31))


def test_shortened_guest_token_cannot_be_upgraded(guest):
    cookie = guest()
    request = RequestFactory().get('/')
    request.COOKIES['al_xv'] = cookie.value.removeprefix(visitors.BROWSER_TOKEN_PREFIX)
    assert visitors.visitor_from_request(request) is None
