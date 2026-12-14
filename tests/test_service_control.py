"""Service control: super admins start/stop ClamAV, Jitsi and MediaMTX from
Security settings (apps/core/service_control.py). Off unless
SERVICE_CONTROL_ENABLED, never inside a container, a fixed command list built
on the server (argv, no shell), audited, and errors as codes only."""
import threading

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.core import service_control

URL = '/api/v1/security/service-control/'


class FakeDocker:
    """Records docker argv lists; answers from a small script."""

    def __init__(self, ready=True, existing=('passmark-clamav', 'passmark-mediamtx'), fail=()):
        self.ready = ready
        self.existing = set(existing)
        self.fail = set(fail)
        self.calls = []

    def __call__(self, args, cwd=None, timeout=None):
        assert isinstance(args, list), 'argv list only, never a shell string'
        cmd = args[1:]
        self.calls.append((cmd, cwd))
        if cmd[0] == 'info':
            return (0, '27.0') if self.ready else (1, 'Cannot connect to the Docker daemon')
        if cmd[:2] == ['container', 'inspect']:
            return (0, '[]') if cmd[2] in self.existing else (1, 'No such container')
        if cmd[0] in self.fail:
            return 1, 'Error response from daemon: secret detail'
        return 0, ''

    def actions(self):
        return [c for c, _ in self.calls if c[0] not in ('info', 'container')]


@pytest.fixture
def docker(monkeypatch, tmp_path):
    fake = FakeDocker()
    monkeypatch.setattr(service_control, '_run', fake)
    monkeypatch.setattr(service_control, '_answers', lambda key: False)
    monkeypatch.setattr(service_control, '_launch_docker_desktop', lambda: False)
    monkeypatch.setattr(service_control, 'in_container', lambda: False)
    jitsi = tmp_path / 'jitsi'
    jitsi.mkdir()
    (jitsi / 'docker-compose.yml').write_text('services: {}\n')
    service_control._jobs.clear()
    with override_settings(SERVICE_CONTROL_ENABLED=True, SERVICE_CONTROL_JITSI_DIR=str(jitsi),
                           UPLOAD_SCAN_CLAMD_PORT=3310):
        yield fake
    service_control._jobs.clear()


@pytest.fixture
def sync_threads(monkeypatch):
    """Run the background job inline so tests see its result."""
    class Inline:
        def __init__(self, target, args=(), **kw):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)
    monkeypatch.setattr(service_control.threading, 'Thread', Inline)


def mk(db, email, role):
    return get_user_model().objects.create_user(
        email=email, password='Str0ng!pass-x', role=role, status='active')


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def root(db):
    return mk(db, 'root@svc.test', 'superadmin')


# ── gating ──────────────────────────────────────────────────────────────────

def test_off_by_default_hides_everything(root, docker):
    c = client_for(root)
    with override_settings(SERVICE_CONTROL_ENABLED=False):
        assert c.get(URL).status_code == 404
        assert c.post(URL + 'clamav/start/').status_code == 404
    assert docker.actions() == []


def test_refused_inside_a_container(root, docker, monkeypatch):
    monkeypatch.setattr(service_control, 'in_container', lambda: True)
    c = client_for(root)
    assert c.get(URL).status_code == 404
    assert c.post(URL + 'clamav/start/').status_code == 404
    with pytest.raises(CommandError):
        call_command('services', 'start')
    assert docker.actions() == []


@pytest.mark.parametrize('role', ['admin', 'teacher', 'auditor', 'student'])
def test_only_superadmins(db, docker, role):
    c = client_for(mk(db, f'{role}@svc.test', role))
    assert c.get(URL).status_code == 403
    assert c.post(URL + 'clamav/start/').status_code == 403
    assert docker.actions() == []


@pytest.mark.parametrize('path', ['nginx/start/', 'clamav/restart/', 'clamav/rm/', '..%2F/start/'])
def test_unknown_service_or_action_is_404(root, docker, path):
    assert client_for(root).post(URL + path).status_code == 404
    assert docker.actions() == []


def test_body_cannot_change_the_command(root, docker, sync_threads):
    c = client_for(root)
    r = c.post(URL + 'clamav/start/', {'image': 'evil/image', 'args': ['-v', '/:/host']}, format='json')
    assert r.status_code == 202
    assert docker.actions() == [['start', 'passmark-clamav']]


# ── commands ────────────────────────────────────────────────────────────────

def test_start_existing_clamav_container(root, docker, sync_threads):
    r = client_for(root).post(URL + 'clamav/start/')
    assert r.status_code == 202
    assert docker.actions() == [['start', 'passmark-clamav']]
    assert service_control._jobs['clamav'] == {**service_control._jobs['clamav'], 'busy': False, 'error': None}


def test_first_clamav_start_creates_a_loopback_only_container(root, docker, sync_threads):
    docker.existing.discard('passmark-clamav')
    client_for(root).post(URL + 'clamav/start/')
    (cmd,) = docker.actions()
    assert cmd[:2] == ['run', '-d']
    assert '127.0.0.1:3310:3310' in cmd
    assert '--restart' in cmd and 'clamav/clamav:stable' == cmd[-1]
    # Capped, not switched off: memory (no swap past it) and CPU.
    assert cmd[cmd.index('--memory') + 1] == '2560m' == cmd[cmd.index('--memory-swap') + 1]
    assert cmd[cmd.index('--cpus') + 1] == '1.5'


def test_jitsi_uses_compose_in_its_folder(root, docker, sync_threads):
    client_for(root).post(URL + 'jitsi/start/')
    client_for(root).post(URL + 'jitsi/stop/')
    calls = [(c, cwd) for c, cwd in docker.calls if c[0] == 'compose']
    assert [c for c, _ in calls] == [['compose', 'up', '-d'], ['compose', 'stop']]
    assert all(cwd and cwd.endswith('jitsi') for _, cwd in calls)


def test_missing_mediamtx_container_is_not_set_up(root, docker, sync_threads):
    docker.existing.discard('passmark-mediamtx')
    client_for(root).post(URL + 'mediamtx/start/')
    assert docker.actions() == []
    row = next(s for s in client_for(root).get(URL).json()['services'] if s['key'] == 'mediamtx')
    assert row['error'] == 'not_set_up' and row['state'] == 'stopped'


def test_docker_down_and_not_startable(root, docker, sync_threads):
    docker.ready = False
    client_for(root).post(URL + 'clamav/start/')
    body = client_for(root).get(URL).json()
    assert body['docker'] is False
    assert body['services'][0]['error'] == 'docker_unavailable'
    assert docker.actions() == []


def test_docker_desktop_is_launched_then_waited_for(docker, monkeypatch):
    docker.ready = False
    launched = []

    def launch():
        launched.append(1)
        docker.ready = True
        return True
    monkeypatch.setattr(service_control, '_launch_docker_desktop', launch)
    monkeypatch.setattr(service_control.time, 'sleep', lambda s: None)
    assert service_control.run_action('clamav', 'start') is None
    assert launched == [1]


def test_failure_is_a_code_not_command_output(root, docker, sync_threads):
    docker.fail.add('start')
    client_for(root).post(URL + 'clamav/start/')
    body = client_for(root).get(URL).json()
    assert body['services'][0]['error'] == 'command_failed'
    assert 'secret detail' not in str(body)


def test_stop_while_docker_is_off_is_a_no_op(docker):
    docker.ready = False
    assert service_control.run_action('jitsi', 'stop') is None
    assert docker.actions() == []


# ── jobs, status, audit ─────────────────────────────────────────────────────

def test_second_request_while_busy_is_409(root, docker, monkeypatch):
    gate = threading.Event()
    real = service_control.run_action

    def slow(key, action):
        gate.wait(5)
        return real(key, action)
    monkeypatch.setattr(service_control, 'run_action', slow)
    c = client_for(root)
    first = c.post(URL + 'clamav/start/')
    assert first.status_code == 202
    assert next(s for s in first.json()['services'] if s['key'] == 'clamav')['state'] == 'starting'
    assert c.post(URL + 'clamav/stop/').status_code == 409
    gate.set()


def test_started_but_still_loading_reads_starting(root, docker, sync_threads):
    client_for(root).post(URL + 'clamav/start/')
    row = client_for(root).get(URL).json()['services'][0]
    assert row['state'] == 'starting' and row['busy'] is False


def test_running_when_the_service_answers(root, docker, monkeypatch):
    monkeypatch.setattr(service_control, '_answers', lambda key: key == 'jitsi')
    states = {s['key']: s['state'] for s in client_for(root).get(URL).json()['services']}
    assert states == {'clamav': 'stopped', 'jitsi': 'running', 'mediamtx': 'stopped'}


def test_actions_are_audited(root, docker, sync_threads):
    client_for(root).post(URL + 'mediamtx/stop/')
    row = AuditLog.objects.filter(action='SERVICE_STOP').get()
    assert row.resource_id == 'mediamtx'
    assert row.chain_seq is not None


# ── management command ──────────────────────────────────────────────────────

def test_command_starts_everything(db, docker, capsys):
    call_command('services', 'start')
    assert docker.actions() == [['start', 'passmark-clamav'], ['compose', 'up', '-d'],
                                ['start', 'passmark-mediamtx']]
    assert 'starting' in capsys.readouterr().out


def test_command_works_without_the_page_flag(db, docker):
    with override_settings(SERVICE_CONTROL_ENABLED=False):
        call_command('services', 'stop', 'clamav')
    assert docker.actions() == [['stop', 'passmark-clamav']]


def test_command_fails_loudly_when_docker_is_missing(db, docker):
    docker.ready = False
    with pytest.raises(CommandError):
        call_command('services', 'start')


# ── page ────────────────────────────────────────────────────────────────────

def test_page_has_every_string_the_card_reads(root, client):
    import json
    import re
    client.force_login(root)
    html = client.get('/admin-tools/security/').content.decode()
    island = re.search(r'<script id="service-control-i18n" type="application/json">(.*?)</script>', html, re.S)
    keys = set(json.loads(island.group(1)))
    needed = {*service_control.SERVICES, 'start', 'stop_confirm', 'stop_cancel', 'docker_on', 'docker_off',
              'clamav_loading', 'error_title', 'error_text',
              *(f'state_{s}' for s in ('running', 'stopped', 'starting', 'stopping')),
              *(f'err_{e}' for e in (service_control.DOCKER_UNAVAILABLE, service_control.NOT_SET_UP,
                                     service_control.COMMAND_FAILED, service_control.TIMEOUT)),
              *(f'stop_{s}_{p}' for s in service_control.SERVICES for p in ('title', 'text'))}
    assert needed <= keys, needed - keys
    assert 'function serviceControl()' in html


def test_command_wait_returns_once_clamav_answers(db, docker, capsys, monkeypatch):
    from apps.core import scanning
    answers = iter([False, True])
    monkeypatch.setattr(scanning, 'probe_clamd', lambda: {'reachable': next(answers, True)})
    monkeypatch.setattr('time.sleep', lambda s: None)
    call_command('services', 'start', 'clamav', '--wait', '60')
    assert 'clamav: answering' in capsys.readouterr().out


def test_command_wait_fails_when_clamav_never_answers(db, docker, monkeypatch):
    from apps.core import scanning
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr(scanning, 'probe_clamd', lambda: {'reachable': False})
    monkeypatch.setattr('time.sleep', lambda s: None)
    monkeypatch.setattr('time.monotonic', lambda: next(clock))
    with pytest.raises(CommandError):
        call_command('services', 'start', 'clamav', '--wait', '60')


def test_command_says_whether_uploads_are_scanned(db, docker, capsys, monkeypatch):
    from apps.core import scanning
    monkeypatch.setattr(scanning, 'effective_backend', lambda: 'disabled')
    call_command('services', 'status')
    assert 'Upload scanning: OFF' in capsys.readouterr().out
