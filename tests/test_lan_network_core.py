"""Shared community-network core: the fixed name, the current address, state
files and the `network` settings section (docs/lan_network.md)."""
import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.core import lan_network, runtime_config

URL = '/api/v1/security/services/network/'


@pytest.fixture(autouse=True)
def _fresh_cache():
    keys = [runtime_config.CACHE_PREFIX + s for s in runtime_config.SECTIONS] + ['lan:addr']
    cache.delete_many(keys)
    yield
    cache.delete_many(keys)


def mk(email, role):
    return get_user_model().objects.create_user(
        email=email, password='Str0ng!pass-x', role=role, status='active')


@pytest.fixture
def root(db):
    return mk('root@net.test', 'superadmin')


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def test_normalize_host():
    assert lan_network.normalize_host('PassMark.INTERNAL.') == 'passmark.internal'
    assert lan_network.normalize_host('captive.apple.com:80') == 'captive.apple.com'
    assert lan_network.normalize_host('') == ''


def test_check_hosts_have_success_answers():
    assert lan_network.CHECK_HOSTS['connectivitycheck.gstatic.com']['/generate_204'][0] == 204
    assert 'Success' in lan_network.CHECK_HOSTS['captive.apple.com']['/hotspot-detect.html'][2]
    assert 'www.apple.com' not in lan_network.CHECK_HOSTS


def test_current_address_auto_takes_primary(db, monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3', '192.168.137.1'])
    assert lan_network.current_address() == '192.168.111.3'


def test_current_address_none_without_private_ip(db, monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: [])
    assert lan_network.current_address() is None


def test_network_defaults(db):
    cfg = runtime_config.network()
    assert cfg == {'enabled': False, 'name': 'passmark.internal', 'address_mode': 'auto',
                   'fixed_address': '', 'welcome_popup': True, 'welcome_grace_hours': 12}


def test_fixed_address_must_be_local(root, monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    with pytest.raises(ValidationError):
        runtime_config.set_overrides(root, 'network', {'fixed_address': '10.9.9.9'})


def test_fixed_address_is_used(root, monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3', '192.168.137.1'])
    runtime_config.set_overrides(root, 'network', {'address_mode': 'fixed',
                                                   'fixed_address': '192.168.137.1'})
    assert lan_network.current_address() == '192.168.137.1'


def test_fixed_address_that_vanished_falls_back_to_auto(root, monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3', '192.168.137.1'])
    runtime_config.set_overrides(root, 'network', {'address_mode': 'fixed',
                                                   'fixed_address': '192.168.137.1'})
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    cache.delete('lan:addr')
    assert lan_network.current_address() == '192.168.111.3'


def test_grace_hours_bounds(root):
    with pytest.raises(ValidationError):
        runtime_config.set_overrides(root, 'network', {'welcome_grace_hours': 0})
    with pytest.raises(ValidationError):
        runtime_config.set_overrides(root, 'network', {'name': 'evil.example'})


@pytest.mark.parametrize('role', ['admin', 'teacher', 'student'])
def test_network_settings_api_superadmin_only(db, role):
    assert client_for(mk(f'{role}@net.test', role)).get(URL).status_code == 403


def test_network_settings_api_for_superadmin(root):
    r = client_for(root).get(URL)
    assert r.status_code == 200 and 'welcome_popup' in r.json()


def test_state_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(lan_network, 'STATE_DIR', tmp_path)
    lan_network.write_state('x', {'a': 1})
    assert lan_network.read_state('x') == {'a': 1}
    (tmp_path / 'y.json').write_text('{bad')
    assert lan_network.read_state('y') == {}
    assert lan_network.read_state('missing') == {}
