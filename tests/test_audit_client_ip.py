"""Explicit audit rows written by export/revoke/delete views must take the client
IP from apps.accounts.net.client_ip, not the first X-Forwarded-For entry (which
the client controls)."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, User

SPOOFED = '6.6.6.6'
PROXY_SEEN = '10.0.0.5'


@pytest.fixture
def superadmin():
    return User.objects.create_user(
        email='sa-ip@passmark.online', password='x-Pass-12345',
        first_name='Super', last_name='Admin', role='superadmin',
    )


@pytest.fixture
def api(superadmin):
    client = APIClient()
    client.force_authenticate(superadmin)
    return client


EXPORTS = [
    ('/api/v1/audit-logs/export/', 'audit_log'),
]


def _export_row(api, url, resource_type, **meta):
    response = api.get(url, REMOTE_ADDR='127.0.0.1', **meta)
    assert response.status_code == 200, response.content[:200]
    if hasattr(response, 'streaming_content'):
        b''.join(response.streaming_content)
    return AuditLog.objects.filter(action='EXPORT', resource_type=resource_type).latest('created_at')


@pytest.mark.django_db
@pytest.mark.parametrize('url,resource_type', EXPORTS)
def test_spoofed_forwarded_for_is_ignored_without_trusted_proxy(api, settings, url, resource_type):
    settings.TRUSTED_PROXY_COUNT = 0
    row = _export_row(api, url, resource_type, HTTP_X_FORWARDED_FOR=SPOOFED)
    assert row.ip_address == '127.0.0.1'


@pytest.mark.django_db
@pytest.mark.parametrize('url,resource_type', EXPORTS)
def test_trusted_proxy_hop_is_used_not_client_prepended_entry(api, settings, url, resource_type):
    settings.TRUSTED_PROXY_COUNT = 1
    row = _export_row(api, url, resource_type,
                      HTTP_X_FORWARDED_FOR=f'{SPOOFED}, {PROXY_SEEN}')
    assert row.ip_address == PROXY_SEEN
