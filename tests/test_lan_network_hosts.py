"""The app answers on passmark.internal and on whatever address the server has
now, and advertises the name (QR code, meetings)."""
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.http.request import validate_host
from rest_framework.test import APIClient

from apps.core import lan_hosts, lan_network, runtime_config

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _fresh_cache():
    keys = [runtime_config.CACHE_PREFIX + s for s in runtime_config.SECTIONS] + ['lan:addr']
    cache.delete_many(keys)
    lan_hosts.LanAllowedHosts._cache = (0.0, [])
    yield
    cache.delete_many(keys)
    lan_hosts.LanAllowedHosts._cache = (0.0, [])


@pytest.fixture
def root(db):
    return get_user_model().objects.create_user(
        email='root@hosts.test', password='Str0ng!pass-x', role='superadmin', status='active')


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_allowed_hosts_include_current_ip(monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['10.20.0.5'])
    hosts = lan_hosts.LanAllowedHosts(['passmark.internal'])
    assert '10.20.0.5' in hosts and 'passmark.internal' in list(hosts)
    assert validate_host('10.20.0.5', hosts)
    assert not validate_host('10.20.0.6', hosts)


def test_trusted_origins_cover_port_443():
    origins = lan_hosts.trusted_origins(['passmark.internal', '*', '0.0.0.0'])
    assert origins == ['https://passmark.internal', 'https://passmark.internal:8001',
                       'https://passmark.internal:8443']


def test_settings_have_no_hardcoded_ip():
    for name in ('development.py',):
        src = (ROOT / 'config' / 'settings' / name).read_text(encoding='utf-8')
        assert '192.168.111.' not in src, name


def test_phone_url_is_the_name_when_enabled(root):
    runtime_config.set_overrides(root, 'network', {'enabled': True})
    r = client_for(root).get('/api/v1/security/network/')
    assert r.json()['phone_url'] == 'https://passmark.internal/'


def test_meetings_default_is_the_name_when_enabled(root, settings):
    settings.JITSI_DOMAIN = '192.168.111.3:8443'
    assert runtime_config.meetings()['jitsi_domain'] == '192.168.111.3:8443'
    runtime_config.set_overrides(root, 'network', {'enabled': True})
    cache.delete(runtime_config.CACHE_PREFIX + 'meetings')
    assert runtime_config.meetings()['jitsi_domain'] == 'passmark.internal:8443'


def test_explicit_meetings_override_still_wins(root):
    runtime_config.set_overrides(root, 'network', {'enabled': True})
    runtime_config.set_overrides(root, 'meetings', {'jitsi_domain': 'meet.school.org'})
    assert runtime_config.meetings()['jitsi_domain'] == 'meet.school.org'
