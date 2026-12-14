import pytest
from django.test import Client

from apps.accounts import pin_accounts as pa
from apps.accounts.models import LoginAttempt, LoginSession, User

pytestmark = pytest.mark.django_db

LOGIN = '/api/v1/auth/login/'


def _post(identifier, password, client=None):
    return (client or Client()).post(
        LOGIN, {'email': identifier, 'password': password}, content_type='application/json')


def _child():
    return pa.create_pin_child(first_name='Aminata', last_name='Kamara', organization=None)


def test_pin_child_signs_in_with_username_and_pin():
    user, pin = _child()
    r = _post(user.username, pin)
    assert r.status_code == 200, r.content
    body = r.json()
    assert body['access'] and body['refresh']
    assert LoginSession.objects.filter(user=user).exists()


def test_username_login_ignores_case_and_spaces():
    user, pin = _child()
    r = _post(f'  {user.username.upper()} ', pin)
    assert r.status_code == 200, r.content


def test_wrong_pin_and_unknown_username_get_the_same_error():
    user, pin = _child()
    wrong = '246801' if pin != '246801' else '135792'
    a = _post(user.username, wrong)
    b = _post('nobody.here', wrong)
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_wrong_pin_counts_toward_lockout():
    user, pin = _child()
    wrong = '246801' if pin != '246801' else '135792'
    for _i in range(5):
        assert _post(user.username, wrong).status_code == 401
    assert _post(user.username, pin).status_code == 401


def test_login_attempt_never_stores_username_in_clear():
    user, pin = _child()
    _post(user.username, '246801' if pin != '246801' else '135792')
    _post(user.username, pin)
    rows = LoginAttempt.objects.all()
    assert rows.count() == 2
    for row in rows:
        for field in row._meta.concrete_fields:
            assert user.username not in str(getattr(row, field.attname) or '')


def test_email_login_unchanged():
    User.objects.create_user(email='teacher@example.com', password='Sup3r-secret-pw', role='teacher',
                            status='active')
    r = _post('teacher@example.com', 'Sup3r-secret-pw')
    assert r.status_code == 200, r.content
    assert r.json()['access']


def test_pin_child_cannot_enrol_mfa():
    from django.utils import timezone
    user, pin = _child()
    # accepted into a class, so the waiting gate (GET-only /users/me/) is not what refuses
    type(user).objects.filter(pk=user.pk).update(pin_accepted_at=timezone.now())
    c = Client()
    tokens = _post(user.username, pin, c).json()
    r = c.post('/api/v1/users/me/mfa/setup/', {'password': pin}, content_type='application/json',
               HTTP_AUTHORIZATION='Bearer ' + tokens['access'])
    assert r.status_code == 400, r.content


def test_login_page_says_email_or_username():
    r = Client().get('/login/')
    html = r.content.decode()
    assert 'Email or username' in html
    assert 'autocomplete="username"' in html


def test_forgot_field_accepts_a_username():
    html = Client().get('/login/').content.decode()
    import re
    tag = re.search(r'<input id="forgot-email"[^>]*>', html).group(0)
    assert 'type="text"' in tag and 'type="email"' not in tag
