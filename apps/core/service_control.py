"""Start and stop this machine's helper services from Security settings:
ClamAV (upload scanning), Jitsi (meetings) and MediaMTX (live streams).

For a machine that runs Django natively next to Docker Desktop (the Windows
dev/LAN host, deploy/serve-lan-https.ps1). Docker access is root-equivalent,
so this is:
  - off unless SERVICE_CONTROL_ENABLED=true in .env, and always off inside a
    container (the docker-compose LAN server must never be given the socket);
  - a fixed list of services and commands built here from env settings — the
    browser only ever sends a service key from SERVICES and 'start' / 'stop';
  - argv lists, never a shell.
Errors reach the page as codes only; command output goes to the server log.
Docs: docs/service_control.md. Tests: tests/test_service_control.py.
"""
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from django.conf import settings

from . import scanning

logger = logging.getLogger(__name__)

SERVICES = ('clamav', 'jitsi', 'mediamtx')
ACTIONS = ('start', 'stop')

COMMAND_TIMEOUT = 180          # docker run may pull the ClamAV image on first use
DOCKER_BOOT_TIMEOUT = 150      # Docker Desktop takes a minute or two to come up
SETTLE_SECONDS = 600           # ClamAV loads its definitions for a few minutes

# Error codes the page translates.
DOCKER_UNAVAILABLE = 'docker_unavailable'
NOT_SET_UP = 'not_set_up'
COMMAND_FAILED = 'command_failed'
TIMEOUT = 'timeout'

_lock = threading.Lock()
_jobs = {}   # key -> {'action', 'busy', 'error', 'finished'}


class Busy(Exception):
    pass


def in_container():
    return os.path.exists('/.dockerenv') or os.path.exists('/run/.containerenv')


def enabled():
    return bool(settings.SERVICE_CONTROL_ENABLED) and not in_container()


# ── commands ────────────────────────────────────────────────────────────────

def _run(args, cwd=None, timeout=COMMAND_TIMEOUT):
    """Run one argv list; returns (returncode, output). Never a shell."""
    kwargs = {}
    if sys.platform == 'win32':
        kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, **kwargs)
    except FileNotFoundError:
        return 127, 'not found: ' + args[0]
    except subprocess.TimeoutExpired:
        return -1, 'timed out: ' + ' '.join(args[:3])
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def _docker(*args, cwd=None, timeout=COMMAND_TIMEOUT):
    return _run([settings.SERVICE_CONTROL_DOCKER_BIN, *args], cwd=cwd, timeout=timeout)


def docker_ready():
    return _docker('info', '--format', '{{.ServerVersion}}', timeout=15)[0] == 0


def _launch_docker_desktop():
    path = settings.SERVICE_CONTROL_DOCKER_DESKTOP
    if sys.platform != 'win32' or not path or not Path(path).is_file():
        return False
    subprocess.Popen([path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    return True


def ensure_docker(wait=DOCKER_BOOT_TIMEOUT):
    """True once the Docker engine answers, starting Docker Desktop if needed."""
    if docker_ready():
        return True
    if not _launch_docker_desktop():
        return False
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        time.sleep(3)
        if docker_ready():
            return True
    return False


def _container_exists(name):
    return _docker('container', 'inspect', name, timeout=15)[0] == 0


def _jitsi_dir():
    d = Path(settings.SERVICE_CONTROL_JITSI_DIR)
    return d if (d / 'docker-compose.yml').is_file() else None


def _jitsi_env_files():
    """With the community network name on, deploy/state/jitsi-lan.env (written by
    lan_watch) overrides PUBLIC_URL/JVB_ADVERTISE_IPS; compose reads env files
    in order, later wins. Without it, compose's default .env alone."""
    from . import lan_watch, runtime_config
    path = lan_watch.jitsi_env_path()
    if runtime_config.network()['enabled'] and path.is_file():
        return ['--env-file', '.env', '--env-file', str(path)]
    return []


def _commands(key, action):
    """The argv lists (and cwd) for one action, or raise LookupError(NOT_SET_UP)."""
    if key == 'clamav':
        name = settings.SERVICE_CONTROL_CLAMAV_CONTAINER
        if action == 'stop':
            return [(['stop', name], None)]
        if _container_exists(name):
            return [(['start', name], None)]
        # First use: published on loopback only, where the scanner settings point.
        port = int(settings.UPLOAD_SCAN_CLAMD_PORT)
        mem = str(settings.SERVICE_CONTROL_CLAMAV_MEMORY)
        return [(['run', '-d', '--name', name, '--restart', 'unless-stopped',
                  '--memory', mem, '--memory-swap', mem, '--cpus', str(settings.SERVICE_CONTROL_CLAMAV_CPUS),
                  '-p', f'127.0.0.1:{port}:3310', '-v', 'passmark_clamav_db:/var/lib/clamav',
                  settings.SERVICE_CONTROL_CLAMAV_IMAGE], None)]
    if key == 'mediamtx':
        name = settings.SERVICE_CONTROL_MEDIAMTX_CONTAINER
        if not _container_exists(name):
            raise LookupError(NOT_SET_UP)   # needs TLS + auth-hook config: docs/service_control.md
        return [([action, name], None)]
    if key == 'jitsi':
        d = _jitsi_dir()
        if d is None:
            raise LookupError(NOT_SET_UP)
        if action == 'stop':
            return [(['compose', 'stop'], str(d))]
        return [(['compose', *_jitsi_env_files(), 'up', '-d'], str(d))]
    raise LookupError(NOT_SET_UP)


def run_action(key, action):
    """Do it now (blocking). Returns None on success or an error code."""
    if key not in SERVICES or action not in ACTIONS:
        raise ValueError(key)
    if action == 'start':
        if not ensure_docker():
            return DOCKER_UNAVAILABLE
    elif not docker_ready():
        return None   # Docker is off, so the service is already stopped
    try:
        cmds = _commands(key, action)
    except LookupError as e:
        return str(e)
    for args, cwd in cmds:
        code, out = _docker(*args, cwd=cwd)
        if code != 0:
            logger.warning('service_control %s %s failed (%s): %s', action, key, code, out[-2000:])
            return TIMEOUT if code == -1 else COMMAND_FAILED
    if key == 'clamav':
        # drop the cached "unreachable" so upload scanning notices sooner
        from django.core.cache import cache
        cache.delete(scanning.VERSION_CACHE_KEY)
    return None


# ── background jobs (the page) ──────────────────────────────────────────────

def _job(key, action):
    error = None
    try:
        error = run_action(key, action)
    except Exception:   # never leave the row stuck on "busy"
        logger.exception('service_control %s %s crashed', action, key)
        error = COMMAND_FAILED
    with _lock:
        _jobs[key] = {'action': action, 'busy': False, 'error': error, 'finished': time.monotonic()}


def start_job(key, action):
    """Run the action in a background thread; raise Busy if one is running."""
    if key not in SERVICES or action not in ACTIONS:
        raise ValueError(key)
    with _lock:
        if (_jobs.get(key) or {}).get('busy'):
            raise Busy(key)
        _jobs[key] = {'action': action, 'busy': True, 'error': None, 'finished': None}
    threading.Thread(target=_job, args=(key, action), daemon=True,
                     name=f'service-{action}-{key}').start()


# ── status ──────────────────────────────────────────────────────────────────

def _tcp_open(port, host='127.0.0.1', timeout=1.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _answers(key):
    if key == 'clamav':
        return scanning.probe_clamd()['reachable']
    if key == 'jitsi':
        return _tcp_open(settings.SERVICE_CONTROL_JITSI_PORT)
    return _tcp_open(settings.SERVICE_CONTROL_MEDIAMTX_PORT)


def _state(key, up, job):
    if job.get('busy'):
        return 'starting' if job['action'] == 'start' else 'stopping'
    recent = job.get('finished') is not None and time.monotonic() - job['finished'] < SETTLE_SECONDS
    if up:
        return 'running'
    if recent and job['action'] == 'start' and not job['error']:
        return 'starting'   # container is up, the service inside is still loading
    return 'stopped'


def status():
    with _lock:
        jobs = {k: dict(v) for k, v in _jobs.items()}
    rows = []
    for key in SERVICES:
        job = jobs.get(key) or {}
        up = _answers(key)
        rows.append({'key': key, 'state': _state(key, up, job), 'busy': bool(job.get('busy')),
                     'error': None if job.get('busy') else job.get('error')})
    return {'services': rows, 'docker': docker_ready()}
