"""Address watcher: when the server's address changes, Jitsi and the LAN
certificate follow it without anyone editing .env files."""
import subprocess

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache

from apps.accounts.models import AuditLog
from apps.core import lan_network, lan_watch, runtime_config, service_control


@pytest.fixture(autouse=True)
def _fresh_cache():
    keys = [runtime_config.CACHE_PREFIX + s for s in runtime_config.SECTIONS] + ['lan:addr']
    cache.delete_many(keys)
    yield
    cache.delete_many(keys)


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(lan_network, 'STATE_DIR', tmp_path)
    return tmp_path


@pytest.fixture
def root(db):
    return get_user_model().objects.create_user(
        email='root@watch.test', password='Str0ng!pass-x', role='superadmin', status='active')


@pytest.fixture
def enabled(root, monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    runtime_config.set_overrides(root, 'network', {'enabled': True})
    return root


class Calls:
    def __init__(self):
        self.jitsi, self.argv = [], []


@pytest.fixture
def calls(monkeypatch):
    c = Calls()
    monkeypatch.setattr(service_control, 'run_action', lambda key, action: c.jitsi.append((key, action)))
    monkeypatch.setattr(service_control, 'enabled', lambda: True)
    monkeypatch.setattr(lan_watch, 'cert_covers', lambda address: True)
    monkeypatch.setattr(lan_watch, 'cert_ips', lambda: ['192.168.111.3', '192.168.111.8'])

    def fake_run(argv, **kw):
        assert 'shell' not in kw
        c.argv.append(argv)
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(lan_watch.subprocess, 'run', fake_run)
    monkeypatch.setattr(lan_watch, '_copy_cert_to_jitsi', lambda: True)
    return c


@pytest.fixture
def fake_addr(monkeypatch):
    def set_(addr):
        cache.delete('lan:addr')
        monkeypatch.setattr(lan_network, 'current_address', lambda: addr)
    return set_


def test_change_rewrites_jitsi_env_restarts_and_audits(enabled, state, calls, fake_addr):
    fake_addr('192.168.111.9')
    assert lan_watch.check_once() == {'old': None, 'new': '192.168.111.9'}
    env = (state / 'jitsi-lan.env').read_text()
    assert env == 'PUBLIC_URL=https://passmark.internal:8443\nJVB_ADVERTISE_IPS=192.168.111.9\n'
    assert calls.jitsi == [('jitsi', 'start')]
    assert lan_network.read_state('lan_address')['address'] == '192.168.111.9'
    row = AuditLog.objects.get(action='LAN_ADDRESS_CHANGE')
    assert row.request_data['after'] == {'address': '192.168.111.9'}


def test_same_address_does_nothing(enabled, state, calls, fake_addr):
    fake_addr('192.168.111.9')
    lan_watch.check_once()
    assert lan_watch.check_once() is None
    assert calls.jitsi == [('jitsi', 'start')]
    assert AuditLog.objects.filter(action='LAN_ADDRESS_CHANGE').count() == 1


def test_no_address_never_writes_empty(enabled, state, calls, fake_addr):
    fake_addr(None)
    assert lan_watch.check_once() is None
    assert not (state / 'jitsi-lan.env').exists()
    assert calls.jitsi == []


def test_disabled_does_nothing(db, state, calls, fake_addr):
    fake_addr('192.168.111.9')
    assert lan_watch.check_once() is None
    assert calls.jitsi == [] and not (state / 'jitsi-lan.env').exists()


def test_uncovered_address_reissues_without_new_ca(enabled, state, calls, fake_addr, monkeypatch):
    monkeypatch.setattr(lan_watch, 'cert_covers', lambda address: False)
    fake_addr('10.5.0.2')
    lan_watch.check_once()
    (argv,) = calls.argv
    assert argv[1].endswith('make_lan_cert.py') and argv[2] == '--ip'
    assert argv[3:] == ['192.168.111.3', '192.168.111.8', '10.5.0.2']
    assert '--new-ca' not in argv


def test_covered_address_does_not_reissue(enabled, state, calls, fake_addr):
    fake_addr('192.168.111.3')
    lan_watch.check_once()
    assert calls.argv == []


def test_cert_covers_reads_the_real_san():
    # deploy/certs/lan.crt is committed and names passmark.internal + 192.168.111.3
    assert lan_watch.cert_covers('192.168.111.3')
    assert not lan_watch.cert_covers('203.0.113.9')


def test_jitsi_argv_uses_both_env_files(enabled, state, settings, tmp_path):
    jdir = tmp_path / 'jitsi'
    jdir.mkdir()
    (jdir / 'docker-compose.yml').write_text('services: {}\n')
    settings.SERVICE_CONTROL_JITSI_DIR = str(jdir)
    assert service_control._commands('jitsi', 'start')[0][0] == ['compose', 'up', '-d']
    lan_watch.write_jitsi_env('192.168.111.3')
    argv = service_control._commands('jitsi', 'start')[0][0]
    assert argv == ['compose', '--env-file', '.env', '--env-file',
                    str(state / 'jitsi-lan.env'), 'up', '-d']


def test_jitsi_cert_dir_from_compose_env(settings, tmp_path):
    jdir = tmp_path / 'jitsi'
    jdir.mkdir()
    (jdir / '.env').write_text('# x\nCONFIG=C:/cfg/jitsi\nOTHER=1\n')
    settings.SERVICE_CONTROL_JITSI_DIR = str(jdir)
    settings.LAN_JITSI_CERT_DIR = ''
    assert lan_watch.jitsi_cert_dir().as_posix() == 'C:/cfg/jitsi/web/keys'
    settings.LAN_JITSI_CERT_DIR = str(tmp_path / 'keys')
    assert lan_watch.jitsi_cert_dir() == tmp_path / 'keys'


def test_service_control_off_never_touches_docker(enabled, state, calls, fake_addr, monkeypatch):
    # CLAUDE.md: Docker access only with SERVICE_CONTROL_ENABLED (and never in a container)
    monkeypatch.setattr(service_control, 'enabled', lambda: False)
    fake_addr('192.168.111.9')
    assert lan_watch.check_once() == {'old': None, 'new': '192.168.111.9'}
    assert calls.jitsi == []
    assert 'JVB_ADVERTISE_IPS=192.168.111.9' in (state / 'jitsi-lan.env').read_text()
