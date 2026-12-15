"""Security settings: super admins turn upload virus scanning on/off from
/admin-tools/security/ (apps/core/views.py). The stored choice overrides
UPLOAD_SCAN_BACKEND, is audited in the hash chain, and nobody else can
change it, including through the generic system-config API."""
import io
import socket
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.analytics.models import SystemConfig
from apps.core import scanning

URL = '/api/v1/security/upload-scanning/'
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.delete_many([scanning.OVERRIDE_CACHE_KEY, scanning.VERSION_CACHE_KEY])
    yield
    cache.delete_many([scanning.OVERRIDE_CACHE_KEY, scanning.VERSION_CACHE_KEY])


@pytest.fixture
def closed_port():
    """A localhost port with nothing listening, so clamd is 'unreachable'."""
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    with override_settings(UPLOAD_SCAN_CLAMD_HOST='127.0.0.1', UPLOAD_SCAN_CLAMD_PORT=port,
                           UPLOAD_SCAN_CLAMD_SOCKET=''):
        yield port


def mk(db, email, role):
    return get_user_model().objects.create_user(
        email=email, password='Str0ng!pass-x', role=role, status='active')


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def root(db):
    return mk(db, 'root@sec.test', 'superadmin')


@pytest.mark.parametrize('role', ['admin', 'teacher', 'auditor', 'student'])
def test_only_superadmins_can_read_or_change(db, role):
    c = client_for(mk(db, f'{role}@sec.test', role))
    assert c.get(URL).status_code == 403
    assert c.put(URL, {'enabled': False}, format='json').status_code == 403
    assert c.post(URL + 'test/').status_code == 403
    assert not SystemConfig.objects.filter(key=scanning.SETTING_KEY).exists()


def test_anonymous_is_rejected(db):
    assert APIClient().get(URL).status_code == 401


@override_settings(UPLOAD_SCAN_BACKEND='disabled')
def test_default_follows_server_configuration(root):
    body = client_for(root).get(URL).json()
    assert body['enabled'] is False
    assert body['source'] == 'environment'
    assert body['status']['state'] == 'disabled'


@override_settings(UPLOAD_SCAN_BACKEND='disabled')
def test_turning_on_overrides_configuration_and_is_audited(root, closed_port):
    r = client_for(root).put(URL, {'enabled': True}, format='json')
    assert r.status_code == 200
    body = r.json()
    assert body['enabled'] is True and body['source'] == 'security_settings'
    assert scanning.effective_backend() == 'clamd'
    row = AuditLog.objects.get(action='UPLOAD_SCANNING_ENABLED')
    assert row.chain_seq is not None and row.user == root
    assert row.request_data['before'] == {'backend': 'disabled'}
    assert row.request_data['after'] == {'backend': 'clamd'}


@override_settings(UPLOAD_SCAN_BACKEND='disabled')
def test_turning_on_while_clamav_is_down_fails_closed(root, closed_port):
    body = client_for(root).put(URL, {'enabled': True}, format='json').json()
    assert body['status']['state'] == 'unavailable'
    verdict = scanning.scan_file(io.BytesIO(b'hello'))
    assert verdict.status == scanning.UNAVAILABLE   # refused, never accepted unscanned


@override_settings(UPLOAD_SCAN_BACKEND='clamd')
def test_turning_off_is_audited_and_stops_scanning(root, closed_port):
    r = client_for(root).put(URL, {'enabled': False}, format='json')
    assert r.status_code == 200 and r.json()['enabled'] is False
    assert scanning.effective_backend() == 'disabled'
    assert scanning.scan_file(io.BytesIO(b'hello')).clean
    assert AuditLog.objects.filter(action='UPLOAD_SCANNING_DISABLED', chain_seq__isnull=False).count() == 1


def test_enabled_must_be_a_boolean(root):
    r = client_for(root).put(URL, {'enabled': 'yes'}, format='json')
    assert r.status_code == 400
    assert not SystemConfig.objects.filter(key=scanning.SETTING_KEY).exists()


@override_settings(UPLOAD_SCAN_BACKEND='eicar')
def test_tests_pinned_to_eicar_ignore_a_stored_choice(root):
    client_for(root).put(URL, {'enabled': False}, format='json')
    assert scanning.effective_backend() == 'eicar'


def test_connection_test_reports_unreachable(root, closed_port):
    body = client_for(root).post(URL + 'test/').json()
    assert body['reachable'] is False
    assert body['address'] == f'127.0.0.1:{closed_port}'
    assert body['reason'] == 'unreachable'


def test_admins_cannot_bypass_through_system_config(db, root):
    from django.contrib.auth.models import Permission

    scanning.set_scanning_enabled(root, True)
    # Layer 1: an admin without the platform-config grant is refused outright
    # (same rule as the /admin-tools/system-config/ page).
    plain = client_for(mk(db, 'plain-admin@sec.test', 'admin'))
    assert plain.post('/api/v1/system-config/', {'key': 'security.upload_scanning',
                                                 'value': {'enabled': False}}, format='json').status_code == 403
    assert plain.get('/api/v1/system-config/').status_code == 403
    # Layer 2: even a granted platform admin can't create, read, change or
    # delete security.* keys.
    admin_user = mk(db, 'admin@sec.test', 'admin')
    admin_user.user_permissions.add(Permission.objects.get(
        content_type__app_label='analytics', codename='systemconfig_manage'))
    admin = client_for(get_user_model().objects.get(pk=admin_user.pk))  # fresh perm cache
    r = admin.post('/api/v1/system-config/', {'key': 'security.upload_scanning',
                                             'value': {'enabled': False}}, format='json')
    assert r.status_code == 400
    listed = admin.get('/api/v1/system-config/').json()
    rows = listed['results'] if isinstance(listed, dict) else listed
    assert all(not row['key'].startswith('security.') for row in rows)
    assert admin.get('/api/v1/system-config/security.upload_scanning/').status_code == 404
    assert admin.patch('/api/v1/system-config/security.upload_scanning/',
                       {'value': {'enabled': False}}, format='json').status_code == 404
    assert admin.delete('/api/v1/system-config/security.upload_scanning/').status_code == 404
    assert SystemConfig.objects.get(key=scanning.SETTING_KEY).value == {'enabled': True}


def test_page_and_dialog_assets(client, root):
    client.force_login(root)
    html = client.get('/admin-tools/security/').content.decode()
    assert 'data-scan-switch' in html and 'role="switch"' in html
    base = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
    # component JS must load before Alpine (CLAUDE.md §0)
    assert base.index('/static/js/al-dialog.js') < base.index('/static/vendor/alpinejs-')
    assert '/admin-tools/security/' in base
    js = (ROOT / 'static' / 'js' / 'al-dialog.js').read_text(encoding='utf-8')
    assert 'innerHTML' not in js   # dialog text is textContent only


@pytest.mark.django_db(transaction=True)
def test_stored_choice_callable_from_async_context():
    """Calling _stored_choice / effective_backend inside an asyncio event loop
    must safely fetch SystemConfig in a worker thread and never raise SynchronousOnlyOperation."""
    import asyncio

    SystemConfig.objects.create(
        key=scanning.SETTING_KEY,
        value={'enabled': True},
        is_active=True,
    )
    cache.delete_many([scanning.OVERRIDE_CACHE_KEY, scanning.VERSION_CACHE_KEY])

    async def _async_call():
        backend = scanning.effective_backend()
        stored = scanning._stored_choice()
        return backend, stored

    backend, stored = asyncio.run(_async_call())
    assert stored is True
    assert backend == 'clamd'
