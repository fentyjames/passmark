"""Upload malware scanning with ClamAV (clamd), fail closed.

A dependency-free clamd client (INSTREAM/VERSION over TCP or a Unix socket)
behind a backend switch: 'clamd' (deployment), 'disabled' (dev/CI) and
'eicar' (tests). A super admin can turn scanning on or off from
/admin-tools/security/; that choice (a SystemConfig row) overrides
UPLOAD_SCAN_BACKEND, see effective_backend(). See docs/superpowers/specs/2026-10-20-clamav-upload-
scanning-design.md §4 and docs/clamav.md."""
import asyncio
import concurrent.futures
import logging
import re
import socket
import struct
from dataclasses import dataclass
from datetime import datetime, timezone as dt_tz

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import SynchronousOnlyOperation

logger = logging.getLogger(__name__)

CLEAN, INFECTED, UNAVAILABLE = 'clean', 'infected', 'unavailable'
CHUNK = 64 * 1024
VERSION_CACHE_KEY = 'upload_scan:version'
_OK_TTL, _ERROR_TTL = 300, 30
SETTING_KEY = 'security.upload_scanning'
OVERRIDE_CACHE_KEY = 'upload_scan:override'
_OVERRIDE_TTL = 15
PROBE_TIMEOUT_SECONDS = 5

# The EICAR antivirus test string, kept in two halves so no source file
# contains it contiguously (real AV on dev machines would quarantine it).
EICAR_HEAD = b'X5O!P%@AP[4\\PZX54(P^)7CC)7}$'
EICAR_TAIL = b'EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*'


def eicar_bytes():
    return EICAR_HEAD + EICAR_TAIL


@dataclass(frozen=True)
class Verdict:
    status: str
    signature: str = ''
    reason: str = ''

    @property
    def clean(self):
        return self.status == CLEAN


def parse_scan_reply(reply):
    text = reply.decode('utf-8', 'replace').rstrip('\0').strip()
    if text == 'stream: OK':
        return Verdict(CLEAN)
    m = re.match(r'^stream: (.+) FOUND$', text)
    if m:
        return Verdict(INFECTED, signature=m.group(1).strip())
    return Verdict(UNAVAILABLE, reason='clamd error')


def parse_version(text):
    """'ClamAV 1.3.1/27432/Mon Oct 19 08:24:01 2026' -> ('ClamAV 1.3.1', aware UTC datetime)."""
    parts = text.strip().rstrip('\0').split('/')
    version = parts[0].strip()
    if len(parts) < 3:
        return version, None
    try:
        date = datetime.strptime(parts[2].strip(), '%a %b %d %H:%M:%S %Y').replace(tzinfo=dt_tz.utc)
    except ValueError:
        return version, None
    return version, date


def _read_reply(sock):
    buf = b''
    while not buf.endswith(b'\0') and len(buf) < 4096:
        part = sock.recv(4096)
        if not part:
            break
        buf += part
    return buf


class ClamdBackend:
    name = 'clamd'

    def _connect(self, timeout=None):
        timeout = timeout or settings.UPLOAD_SCAN_TIMEOUT_SECONDS
        path = settings.UPLOAD_SCAN_CLAMD_SOCKET
        if path:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect(path)
            return sock
        sock = socket.create_connection(
            (settings.UPLOAD_SCAN_CLAMD_HOST, settings.UPLOAD_SCAN_CLAMD_PORT), timeout=timeout)
        sock.settimeout(timeout)
        return sock

    def version(self, timeout=None):
        with self._connect(timeout) as sock:
            sock.sendall(b'zVERSION\0')
            return _read_reply(sock).decode('utf-8', 'replace')

    def scan(self, f):
        try:
            with self._connect() as sock:
                sock.sendall(b'zINSTREAM\0')
                for chunk in iter(lambda: f.read(CHUNK), b''):
                    sock.sendall(struct.pack('!L', len(chunk)) + chunk)
                sock.sendall(struct.pack('!L', 0))
                return parse_scan_reply(_read_reply(sock))
        except socket.timeout:
            return Verdict(UNAVAILABLE, reason='timeout')
        except OSError:
            return Verdict(UNAVAILABLE, reason='unreachable')


class EicarBackend:
    """Test backend: flags the EICAR string anywhere in the file; no network."""
    name = 'eicar'

    def version(self, timeout=None):
        return 'EICAR test backend'

    def scan(self, f):
        if settings.UPLOAD_SCAN_TEST_OUTAGE:
            return Verdict(UNAVAILABLE, reason='test outage')
        data = f.read()
        if eicar_bytes() in data:
            return Verdict(INFECTED, signature='Eicar-Test-Signature')
        return Verdict(CLEAN)


_DISABLED_WARNED = False


class DisabledBackend:
    name = 'disabled'

    def version(self, timeout=None):
        return ''

    def scan(self, f):
        global _DISABLED_WARNED
        if not _DISABLED_WARNED:
            _DISABLED_WARNED = True
            logger.warning('Upload scanning is DISABLED (UPLOAD_SCAN_BACKEND=disabled or '
                           'turned off in Security settings)')
        return Verdict(CLEAN)


_BACKENDS = {'clamd': ClamdBackend, 'eicar': EicarBackend, 'disabled': DisabledBackend}


def _fetch_stored_choice_db():
    from django.db import DatabaseError
    from apps.analytics.models import SystemConfig
    try:
        return (SystemConfig.objects.filter(key=SETTING_KEY, is_active=True)
                .values_list('value', flat=True).first())
    except DatabaseError:   # e.g. before migrations have run
        return None


def _stored_choice():
    """The super admin's on/off choice: True, False, or None when nobody has
    made one (follow UPLOAD_SCAN_BACKEND). Cached briefly per process.

    Safe to call from both synchronous and asynchronous (ASGI/Channels) contexts."""
    cached = cache.get(OVERRIDE_CACHE_KEY)
    if cached is not None:
        return cached['enabled']

    # Detect if we are running in an async context (e.g. ASGIHandler, Channels, coroutine).
    # Direct synchronous ORM queries on a thread with an active asyncio event loop raise SynchronousOnlyOperation.
    try:
        loop = asyncio.get_running_loop()
        is_async = loop is not None and loop.is_running()
    except RuntimeError:
        is_async = False

    if is_async:
        from django.db import connections
        def _in_thread():
            try:
                return _fetch_stored_choice_db()
            finally:
                connections.close_all()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                value = executor.submit(_in_thread).result()
        except Exception:
            value = None
    else:
        try:
            value = _fetch_stored_choice_db()
        except SynchronousOnlyOperation:
            from django.db import connections
            def _in_thread():
                try:
                    return _fetch_stored_choice_db()
                finally:
                    connections.close_all()
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                    value = executor.submit(_in_thread).result()
            except Exception:
                value = None

    enabled = value.get('enabled') if isinstance(value, dict) else None
    if not isinstance(enabled, bool):
        enabled = None
    cache.set(OVERRIDE_CACHE_KEY, {'enabled': enabled}, _OVERRIDE_TTL)
    return enabled


def effective_backend():
    configured = settings.UPLOAD_SCAN_BACKEND
    if configured == 'eicar':   # tests pin their backend; a stored choice must not change it
        return configured
    enabled = _stored_choice()
    if enabled is None:
        return configured
    return 'clamd' if enabled else 'disabled'


def set_scanning_enabled(actor, enabled, request=None):
    """Store the super admin's choice and record it in the chained audit log."""
    from apps.accounts.audit_chain import record_admin_action
    from apps.analytics.models import SystemConfig
    before = effective_backend()
    SystemConfig.objects.update_or_create(
        key=SETTING_KEY,
        defaults={'value': {'enabled': bool(enabled)}, 'is_active': True,
                  'description': 'Upload virus scanning on/off (Security settings).'})
    cache.delete_many([OVERRIDE_CACHE_KEY, VERSION_CACHE_KEY])
    after = effective_backend()
    record_admin_action(actor, 'UPLOAD_SCANNING_ENABLED' if enabled else 'UPLOAD_SCANNING_DISABLED',
                        'system_config', SETTING_KEY,
                        before={'backend': before}, after={'backend': after}, request=request)
    return after


def get_backend():
    return _BACKENDS.get(effective_backend(), ClamdBackend)()


def _version_info(fresh=False):
    """clamd VERSION, cached 300 s when reachable and 30 s when not.
    fresh=True (Security settings' "Test connection") skips the cache and
    uses a short timeout."""
    info = None if fresh else cache.get(VERSION_CACHE_KEY)
    if info is not None:
        return info
    try:
        version, date = parse_version(
            ClamdBackend().version(PROBE_TIMEOUT_SECONDS if fresh else None))
        info = {'ok': True, 'version': version,
                'signatures_date': date.isoformat() if date else None, 'reason': ''}
        cache.set(VERSION_CACHE_KEY, info, _OK_TTL)
    except socket.timeout:
        info = {'ok': False, 'version': '', 'signatures_date': None, 'reason': 'timeout'}
        cache.set(VERSION_CACHE_KEY, info, _ERROR_TTL)
    except OSError:
        info = {'ok': False, 'version': '', 'signatures_date': None, 'reason': 'unreachable'}
        cache.set(VERSION_CACHE_KEY, info, _ERROR_TTL)
    return info


def scanner_status():
    max_age = settings.UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS
    warn_age = settings.UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS
    backend = effective_backend()
    status = {'backend': backend, 'state': 'ok', 'version': '', 'signatures_date': None,
              'signatures_age_days': None, 'max_signature_age_days': max_age,
              'warn_signature_age_days': warn_age, 'reason': '',
              'source': 'environment' if _stored_choice() is None else 'security_settings'}
    if backend == 'disabled':
        status['state'] = 'disabled'
        return status
    if backend == 'eicar':
        if settings.UPLOAD_SCAN_TEST_OUTAGE:
            status.update(state='unavailable', reason='test outage')
        return status
    info = _version_info()
    if not info['ok']:
        status.update(state='unavailable', reason=info['reason'])
        return status
    status['version'] = info['version']
    status['signatures_date'] = info['signatures_date']
    if info['signatures_date']:
        age = (datetime.now(dt_tz.utc) - datetime.fromisoformat(info['signatures_date'])).days
        status['signatures_age_days'] = age
        if age > max_age:
            status.update(state='outdated', reason='signatures outdated')
        elif age > warn_age:
            status['state'] = 'stale_warning'
    return status


def clamd_address():
    path = settings.UPLOAD_SCAN_CLAMD_SOCKET
    return path or f'{settings.UPLOAD_SCAN_CLAMD_HOST}:{settings.UPLOAD_SCAN_CLAMD_PORT}'


def probe_clamd():
    """Ask clamd directly (short timeout, bypassing the cache), whether or not
    scanning is turned on, so a super admin can check before enabling it."""
    info = _version_info(fresh=True)
    age = None
    if info['signatures_date']:
        age = (datetime.now(dt_tz.utc) - datetime.fromisoformat(info['signatures_date'])).days
    return {'reachable': info['ok'], 'version': info['version'],
            'signatures_date': info['signatures_date'], 'signatures_age_days': age,
            'reason': info['reason'], 'address': clamd_address()}


def scan_file(f):
    """Scan an open Django File / file-like object. Reads from position 0 and
    restores the original position. Never raises for scanner problems: those
    come back as an UNAVAILABLE verdict."""
    backend = get_backend()
    if backend.name == 'clamd':
        state = scanner_status()['state']
        if state == 'unavailable':
            return Verdict(UNAVAILABLE, reason=_version_info()['reason'] or 'unreachable')
        if state == 'outdated':
            return Verdict(UNAVAILABLE, reason='signatures outdated')
    try:
        pos = f.tell()
    except (AttributeError, OSError, ValueError):
        pos = None
    try:
        f.seek(0)
        return backend.scan(f)
    finally:
        if pos is not None:
            f.seek(pos)
