"""Network diagnostics for super admins: address, name, DNS, devices, access
points, Jitsi and the certificate, each with ok / warn / bad."""
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone as djtz
from rest_framework.test import APIClient

from apps.accounts.models import LoginSession
from apps.core import lan_diagnostics, lan_network, runtime_config

URL = '/api/v1/security/network/diagnostics/'

IPCONFIG = """
Windows IP Configuration

Ethernet adapter Ethernet:

   Media State . . . . . . . . . . . : Media disconnected
   Physical Address. . . . . . . . . : 11-22-33-44-55-66

Wireless LAN adapter Wi-Fi:

   Description . . . . . . . . . . . : Intel(R) Wi-Fi 6
   Physical Address. . . . . . . . . : A0-B1-C2-D3-E4-F5
   IPv4 Address. . . . . . . . . . . : 192.168.111.3(Preferred)
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
"""


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    keys = [runtime_config.CACHE_PREFIX + s for s in runtime_config.SECTIONS] + ['lan:addr', 'lan:continued']
    cache.delete_many(keys)
    monkeypatch.setattr(lan_network, 'STATE_DIR', tmp_path)
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    # nothing here may reach the real network
    monkeypatch.setattr(lan_diagnostics, 'resolve_name', lambda address: address)
    monkeypatch.setattr(lan_diagnostics, 'jitsi_probe',
                        lambda: {'reachable': True, 'websocket_host': 'passmark.internal:8443'})
    monkeypatch.setattr(lan_diagnostics, 'ping', lambda ip: 3.0)
    monkeypatch.setattr(lan_diagnostics, 'server_mac', lambda ip: 'A0-B1-C2-D3-E4-F5')
    yield
    cache.delete_many(keys)


def mk(email, role):
    return get_user_model().objects.create_user(
        email=email, password='Str0ng!pass-x', role=role, status='active')


@pytest.fixture
def root(db):
    return mk('root@diag.test', 'superadmin')


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def _dns_status(updated=None, clients=None):
    lan_network.write_state('lan_dns', {
        'running': True, 'bind': '192.168.111.3', 'port': 53, 'upstream_ok': True,
        'updated_at': (updated or datetime.now(timezone.utc)).isoformat(timespec='seconds'),
        'queries_15m': 4,
        'clients': clients if clients is not None else [
            {'ip': '10.0.0.7', 'first_seen': '2026-11-20T10:00:00+00:00',
             'last_seen': '2026-11-20T10:05:00+00:00', 'queries_15m': 4}]})


def _checks(body):
    return {c['id']: c['level'] for c in body['checks']}


@pytest.mark.parametrize('role', ['admin', 'teacher', 'auditor', 'student'])
def test_diagnostics_superadmin_only(db, role):
    assert client_for(mk(f'{role}@diag.test', role)).get(URL).status_code == 403


def test_devices_join_signed_in_sessions(root):
    _dns_status()
    pupil = mk('pupil@diag.test', 'student')
    now = djtz.now()
    LoginSession.objects.create(user=pupil, ip_address='10.0.0.7', status=LoginSession.STATUS_ACTIVE,
                                expires_at=now + timedelta(hours=8), last_activity_at=now)
    d = client_for(root).get(URL).json()
    assert d['devices'][0]['ip'] == '10.0.0.7'
    assert d['devices'][0]['signed_in'] == [pupil.display_identifier]


def test_no_query_names_in_payload(root):
    _dns_status()
    body = json.dumps(client_for(root).get(URL).json())
    assert 'qname' not in body and 'example.org' not in body


def test_healthy_network_is_all_ok(root, settings):
    _dns_status()
    runtime_config.set_overrides(root, 'network', {'enabled': True})
    lan_network.write_state('lan_address', {'address': '192.168.111.3'})
    (lan_network.STATE_DIR / 'jitsi-lan.env').write_text(
        'PUBLIC_URL=https://passmark.internal:8443\nJVB_ADVERTISE_IPS=192.168.111.3\n')
    d = client_for(root).get(URL).json()
    checks = _checks(d)
    for cid in ('address', 'name', 'dns', 'upstream', 'jitsi', 'jitsi_name', 'jvb', 'cert_name'):
        assert checks[cid] == 'ok', cid
    assert d['router_steps'] == {'address': '192.168.111.3', 'mac': 'A0-B1-C2-D3-E4-F5'}


def test_access_points_reject_public_and_bad(settings):
    settings.LAN_ACCESS_POINTS = ['hall=192.168.111.20', 'bad=8.8.8.8', 'x=notanip', 'noequals']
    assert lan_diagnostics.access_points() == [('hall', '192.168.111.20')]


def test_unreachable_access_point_is_bad(root, settings, monkeypatch):
    _dns_status()
    settings.LAN_ACCESS_POINTS = ['hall=192.168.111.20']
    monkeypatch.setattr(lan_diagnostics, 'ping', lambda ip: None)
    d = client_for(root).get(URL).json()
    assert d['access_points'] == [{'name': 'hall', 'ip': '192.168.111.20', 'ms': None}]
    assert _checks(d)['access_point:hall'] == 'bad'


def test_ping_uses_argv_without_shell(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(argv=argv, kw=kw)
        return subprocess.CompletedProcess(argv, 0, 'Reply from 192.168.111.20: bytes=32 time=4ms TTL=64', '')
    monkeypatch.undo()   # use the real ping()
    monkeypatch.setattr(lan_diagnostics.subprocess, 'run', fake_run)
    assert lan_diagnostics.ping('192.168.111.20') == 4.0
    assert isinstance(seen['argv'], list) and seen['argv'][0] == 'ping'
    assert seen['argv'][-1] == '192.168.111.20' and 'shell' not in seen['kw']


def test_server_mac_from_ipconfig_fixture():
    assert lan_diagnostics.mac_from_ipconfig(IPCONFIG, '192.168.111.3') == 'A0-B1-C2-D3-E4-F5'
    assert lan_diagnostics.mac_from_ipconfig(IPCONFIG, '10.9.9.9') is None


def test_stale_dns_status_is_bad(root):
    _dns_status(updated=datetime.now(timezone.utc) - timedelta(minutes=5))
    assert _checks(client_for(root).get(URL).json())['dns'] == 'bad'


def test_missing_dns_status_is_bad(root):
    assert _checks(client_for(root).get(URL).json())['dns'] == 'bad'


def test_vanished_fixed_address_warns(root, monkeypatch):
    _dns_status()
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3', '192.168.137.1'])
    runtime_config.set_overrides(root, 'network', {'address_mode': 'fixed', 'fixed_address': '192.168.137.1'})
    # the stored value is re-checked on read, so simulate the address vanishing at the store level
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    cache.delete_many(['lan:addr', runtime_config.CACHE_PREFIX + 'network'])
    assert _checks(client_for(root).get(URL).json())['fixed_address_missing'] == 'warn'


