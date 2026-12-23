"""Google/Apple sign-in settings on /admin-tools/system-config/."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts import social_auth
from apps.accounts.models import AuditLog, Organization, User
from apps.core import runtime_config

pytestmark = pytest.mark.django_db
URL = '/api/v1/platform-config/sections/social_login/'
TEST_URL = '/api/v1/platform-config/test/%s-signin/'
GOOGLE, APPLE = '9999-new.apps.googleusercontent.com', 'online.passmark.signin'


@pytest.fixture(autouse=True)
def clean(settings):
    cache.clear()
    settings.GOOGLE_OAUTH_CLIENT_ID = settings.APPLE_SERVICES_ID = ''
    settings.PASSMARK_PUBLIC_BASE_URL = 'https://passmark.online'
    settings.ALLOWED_HOSTS = ['*']
    yield
    cache.clear()


def as_user(role='superadmin', org=None):
    user = User.objects.create_user(email=f'{role}@x.test', password='Str0ng!pass-x', role=role, organization=org)
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_entering_an_id_is_all_it_takes(client):
    page = lambda: client.get('/login/', HTTP_HOST='passmark.online').content.decode()  # noqa: E731
    assert 'data-social-signin' not in page()       # also warms the cache
    res = as_user().put(URL, {'google_client_id': f' {GOOGLE} ', 'apple_services_id': APPLE}, format='json')
    assert res.status_code == 200, res.content
    html = page()                                   # at once: no restart, no waiting
    assert GOOGLE in html and APPLE in html
    assert AuditLog.objects.filter(action='SERVICE_SETTINGS_CHANGED').exists()


def test_env_is_the_fallback_and_the_page_wins(settings):
    settings.GOOGLE_OAUTH_CLIENT_ID = '1111-env.apps.googleusercontent.com'
    assert social_auth.client_id('google') == '1111-env.apps.googleusercontent.com'
    c = as_user()
    c.put(URL, {'google_client_id': GOOGLE}, format='json')
    assert social_auth.client_id('google') == GOOGLE
    c.put(URL, {'google_client_id': ''}, format='json')
    assert social_auth.client_id('google') == '1111-env.apps.googleusercontent.com'
    c.put(URL, {'google_enabled': False}, format='json')
    assert social_auth.client_id('google') == ''


@pytest.mark.parametrize('field, value', [
    ('google_client_id', 'GOCSPX-a-client-secret'), ('google_client_id', '"><script>'),
    ('apple_services_id', 'ABCDE12345'), ('apple_services_id', '-----BEGIN PRIVATE KEY-----'),
    ('apple_services_id', 5), ('google_enabled', 'yes'),
])
def test_wrong_values_are_refused(field, value):
    assert as_user().put(URL, {field: value}, format='json').status_code == 400
    assert runtime_config.social_login()['google_client_id'] == ''


def test_only_platform_administrators():
    org = Organization.objects.create(name='Sch', code='sch')
    for c in (as_user('admin', org), as_user('teacher'), as_user('student')):
        assert c.put(URL, {'google_enabled': False}, format='json').status_code == 403
        assert c.post(TEST_URL % 'google').status_code == 403
    assert APIClient().put(URL, {'google_enabled': False}, format='json').status_code == 401


@pytest.mark.parametrize('provider, field, value', [
    ('google', 'google_client_id', GOOGLE), ('apple', 'apple_services_id', APPLE)])
def test_setup_check(provider, field, value, monkeypatch, settings):
    reachable = []
    monkeypatch.setattr(social_auth, 'keys_reachable', lambda p: reachable.append(p) or len(reachable) > 1)
    c = as_user()
    check = lambda: c.post(TEST_URL % provider).json()      # noqa: E731
    assert check() == {'ok': False, 'error': 'social_no_id'}
    c.put(URL, {field: value}, format='json')
    assert check() == {'ok': False, 'error': 'network'}
    assert check() == {'ok': True, 'error': ''}
    settings.PASSMARK_PUBLIC_BASE_URL = 'https://192.168.1.10'
    assert check() == {'ok': False, 'error': 'social_no_domain'}
    c.put(URL, {f'{provider}_enabled': False}, format='json')
    assert check() == {'ok': False, 'error': 'social_off'}


def test_page_and_payload(client):
    c = as_user()
    body = c.get('/api/v1/platform-config/').json()
    assert body['social_return_url'] == 'https://passmark.online/login/'
    assert set(body['sections']['social_login']) == {
        'google_enabled', 'google_client_id', 'apple_enabled', 'apple_services_id'}
    client.force_login(User.objects.get())
    html = client.get('/admin-tools/system-config/').content.decode()
    assert 'cfg-social-login-title' in html and 'private key is needed' in html
