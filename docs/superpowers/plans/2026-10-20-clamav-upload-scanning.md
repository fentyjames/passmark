# ClamAV Upload Scanning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every user upload is scanned by ClamAV before it can be stored. Infected files are rejected (400), and uploads pause (503) whenever the scanner is unreachable or its signatures are too old.

**Architecture:**
- **Upload handlers.** Scanning subclasses of Django's two default upload handlers scan each completed file. Every multipart upload goes through them: Django forms, the admin, plain views, and DRF POST/PUT/PATCH.
- **Scanner client.** A dependency-free clamd client (`INSTREAM`/`VERSION`) sits behind a backend switch: `clamd`, `disabled` for dev/CI, and `eicar` for tests.
- **Errors.** Rejections are an `APIException` that DRF formats itself. A small middleware formats them for non-DRF views and the admin.
- **Status.** Scanner health is added to the existing admin `system_health` endpoint.

**Tech Stack:** Django 5 / DRF, Python `socket`, clamd via Docker (`clamav/clamav:stable`), Alpine.js, pytest + pytest-django (SQLite).

**Spec:** `docs/superpowers/specs/2026-10-20-clamav-upload-scanning-design.md`

## Global Constraints

- **Python and tests:** use `venv/Scripts/python.exe`, and run tests with `-p no:cacheprovider`.
- **Commits:**
  - end every commit message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - run `git diff --check` before each commit, **excluding** `locale/` and `tests/test_pages.py`, which are CRLF throughout in git;
  - never rewrite a file's existing line endings: new files are LF, and an edit keeps the file's current style.
- **No new pip dependencies.** The clamd client is the standard library's `socket`/`struct`. No `clamd`/`pyclamd` package.
- **Fail closed.** `infected` gives a 400. `unavailable` (unreachable, timeout, clamd error, signatures older than `UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS`) gives a 503. Neither stores anything.
- **Privacy:**
  - file **content** is never logged, echoed, stored in `AuditLog`, or kept anywhere;
  - filenames in messages and audit rows are truncated to 100 characters.
- **Response shape:**
  - errors are `{detail, status_code, error_type}` with `error_type` `UploadBlocked` (400) or `ScanUnavailable` (503);
  - non-`/api/` paths get the same text as `text/plain; charset=utf-8`.
- **Defaults per settings module:**
  - `UPLOAD_SCAN_BACKEND`: `clamd` in `base.py`, `local_server.py` and `offline.py`; `disabled` in `development.py` (and so in pytest);
  - scanning tests opt in with `override_settings(UPLOAD_SCAN_BACKEND='eicar')`.
- **EICAR test data:**
  - never write the 68-byte EICAR string contiguously into any repo file; build it as `EICAR_HEAD + EICAR_TAIL` at runtime;
  - test uploads prefix it with `b'passmark-test '`, so Windows Defender (which matches files that *start* with EICAR) leaves them alone while the `eicar` backend still matches.
- **No scope creep:**
  - no migrations (`makemigrations --check` must say `No changes detected`);
  - don't touch `config/settings/production.py`, the `docker-jitsi-meet` submodule, or port 8002;
  - Alpine stays last in `<body>`.
- **Translation:** strings are wrapped (`gettext`/`{% trans %}`), and catalogs are regenerated with `al_makemessages` + `bootstrap_translations --compile-only`.
- **Git:** don't push. The branch is `feat/clamav-upload-scanning`.

## Review Focus

1. **Admin with CSRF enforced.** An EICAR upload through the Django admin with CSRF checks **enforced** (the production shape) returns a 400 text response, not a 500 out of `CsrfViewMiddleware`. Test in Task 2.
2. **Large uploads on disk.** An upload above `FILE_UPLOAD_MAX_MEMORY_SIZE` (the `TemporaryFileUploadHandler` path) is scanned too, and when blocked its temp file is removed. Test in Task 2.
3. **One bad file among several.** If one request carries several files and the *second* is infected, the whole request is rejected and the first, clean file is not stored. Test in Task 2.
4. **clamd hangs up mid-stream.** When clamd drops the connection mid-`INSTREAM` (size limit or crash), the verdict is `unavailable`, never an unhandled exception. Test in Task 1.
5. **Recovery after an outage.** A scanner back from an outage is picked up within the 30 s error cache, while a healthy result is cached for 300 s. Test in Task 1.

---

### Task 1: Scanner core (`apps/core/scanning.py`)

**Files:**
- Create: `apps/core/scanning.py`
- Modify: `config/settings/base.py` (scan settings block), `config/settings/development.py` (backend default)
- Test: `tests/test_upload_scanning.py` (new)

**Interfaces:**
- Produces:
  - constants `CLEAN`, `INFECTED`, `UNAVAILABLE`;
  - `EICAR_HEAD: bytes`, `EICAR_TAIL: bytes`, and `eicar_bytes() -> bytes` (the joined 68-byte string);
  - the frozen dataclass `Verdict(status, signature='', reason='')` with the property `.clean`;
  - `parse_scan_reply(reply: bytes) -> Verdict` and `parse_version(text: str) -> tuple[str, datetime | None]`;
  - the backend classes `ClamdBackend`, `EicarBackend` and `DisabledBackend`, each with `.scan(f) -> Verdict` and `.version() -> str`;
  - `get_backend()`;
  - `scan_file(django_file) -> Verdict`;
  - `scanner_status() -> dict` with keys `backend, state, version, signatures_date, signatures_age_days, max_signature_age_days, warn_signature_age_days, reason`;
  - `VERSION_CACHE_KEY = 'upload_scan:version'`.

- [ ] **Step 1: Add the settings**

In `config/settings/base.py`, directly after the line `MAX_UPLOAD_SIZE = 52428800  # 50MB`, add:

```python

# ── Upload malware scanning (ClamAV). Fail closed: see docs/clamav.md ──────
UPLOAD_SCAN_BACKEND = env('UPLOAD_SCAN_BACKEND', default='clamd')   # clamd | disabled | eicar
UPLOAD_SCAN_CLAMD_HOST = env('UPLOAD_SCAN_CLAMD_HOST', default='127.0.0.1')
UPLOAD_SCAN_CLAMD_PORT = env.int('UPLOAD_SCAN_CLAMD_PORT', default=3310)
UPLOAD_SCAN_CLAMD_SOCKET = env('UPLOAD_SCAN_CLAMD_SOCKET', default='')   # wins over host/port
UPLOAD_SCAN_TIMEOUT_SECONDS = env.int('UPLOAD_SCAN_TIMEOUT_SECONDS', default=60)
UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS = env.int('UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS', default=30)
UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS = env.int('UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS', default=7)
UPLOAD_SCAN_TEST_OUTAGE = False   # eicar backend only: simulate an outage in tests
```

In `config/settings/development.py`, after `CELERY_TASK_ALWAYS_EAGER = ...` (line 20), add:

```python
# No ClamAV on dev machines / CI: uploads pass unscanned (logged once per process).
UPLOAD_SCAN_BACKEND = env('UPLOAD_SCAN_BACKEND', default='disabled')
```

- [ ] **Step 2: Write the failing scanner tests**

Create `tests/test_upload_scanning.py`:

```python
"""ClamAV upload scanning. See docs/superpowers/specs/2026-10-20-clamav-upload-
scanning-design.md. EICAR is never written contiguously in this file: it's
built at runtime (Windows Defender quarantines files that contain it)."""
import io
import socket
import socketserver
import struct
import threading
from datetime import datetime, timedelta, timezone as dt_tz
from unittest import mock

import pytest
from django.core.cache import cache
from django.test import override_settings

from apps.core import scanning
from apps.core.scanning import (
    CLEAN, INFECTED, UNAVAILABLE, Verdict, eicar_bytes, parse_scan_reply, parse_version,
    scan_file, scanner_status,
)

PREFIX = b'passmark-test '


def infected_payload():
    return PREFIX + eicar_bytes()


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.delete(scanning.VERSION_CACHE_KEY)
    yield
    cache.delete(scanning.VERSION_CACHE_KEY)


class FakeClamd:
    """A tiny clamd speaking INSTREAM/VERSION on 127.0.0.1:<random port>.
    `mode`: 'clean' | 'infected' | 'error' | 'garbage' | 'hang' | 'drop'."""

    def __init__(self, mode='clean', version=None):
        self.mode = mode
        self.version_reply = version or 'ClamAV 1.3.1/27432/' + datetime.now(dt_tz.utc).strftime('%a %b %d %H:%M:%S %Y')
        self.frames = []
        self.commands = []
        outer = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                sock = self.request
                cmd = b''
                while not cmd.endswith(b'\0'):
                    b = sock.recv(1)
                    if not b:
                        return
                    cmd += b
                outer.commands.append(cmd)
                if cmd == b'zVERSION\0':
                    sock.sendall(outer.version_reply.encode() + b'\0')
                    return
                if outer.mode == 'drop':
                    sock.recv(4)
                    sock.close()
                    return
                while True:
                    hdr = b''
                    while len(hdr) < 4:
                        part = sock.recv(4 - len(hdr))
                        if not part:
                            return
                        hdr += part
                    (n,) = struct.unpack('!L', hdr)
                    outer.frames.append(n)
                    if n == 0:
                        break
                    left = n
                    while left:
                        left -= len(sock.recv(min(left, 65536)))
                if outer.mode == 'hang':
                    threading.Event().wait(5)
                    return
                reply = {'clean': b'stream: OK', 'infected': b'stream: Eicar-Test-Signature FOUND',
                         'error': b'INSTREAM size limit exceeded. ERROR',
                         'garbage': b'???'}[outer.mode]
                sock.sendall(reply + b'\0')

        self.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def clamd():
    servers = []

    def make(mode='clean', version=None):
        s = FakeClamd(mode, version)
        servers.append(s)
        return s

    yield make
    for s in servers:
        s.close()


def clamd_settings(port, **kw):
    return override_settings(UPLOAD_SCAN_BACKEND='clamd', UPLOAD_SCAN_CLAMD_HOST='127.0.0.1',
                             UPLOAD_SCAN_CLAMD_PORT=port, UPLOAD_SCAN_CLAMD_SOCKET='',
                             UPLOAD_SCAN_TIMEOUT_SECONDS=kw.pop('timeout', 5), **kw)


class TestEicar:
    def test_eicar_is_the_standard_68_bytes_and_not_in_this_file(self):
        e = eicar_bytes()
        assert len(e) == 68 and e.startswith(b'X5O!P%@AP')
        assert e not in open(__file__, 'rb').read()


class TestParsing:
    @pytest.mark.parametrize('reply,expected', [
        (b'stream: OK\0', Verdict(CLEAN)),
        (b'stream: Eicar-Test-Signature FOUND\0', Verdict(INFECTED, signature='Eicar-Test-Signature')),
        (b'INSTREAM size limit exceeded. ERROR\0', Verdict(UNAVAILABLE, reason='clamd error')),
        (b'', Verdict(UNAVAILABLE, reason='clamd error')),
    ])
    def test_parse_scan_reply(self, reply, expected):
        assert parse_scan_reply(reply) == expected

    def test_parse_version_with_date(self):
        ver, date = parse_version('ClamAV 1.3.1/27432/Mon Oct 19 08:24:01 2026')
        assert ver == 'ClamAV 1.3.1'
        assert date == datetime(2026, 10, 19, 8, 24, 1, tzinfo=dt_tz.utc)

    def test_parse_version_without_date(self):
        assert parse_version('ClamAV 1.3.1') == ('ClamAV 1.3.1', None)


class TestClamdBackend:
    def test_clean_and_chunked_frames_and_position_restored(self, clamd):
        srv = clamd('clean')
        f = io.BytesIO(b'a' * (64 * 1024 * 2 + 10))
        f.seek(5)
        with clamd_settings(srv.port):
            assert scan_file(f) == Verdict(CLEAN)
        assert f.tell() == 5
        assert srv.frames == [65536, 65536, 10, 0]
        assert srv.commands[-1] == b'zINSTREAM\0'

    def test_infected(self, clamd):
        srv = clamd('infected')
        with clamd_settings(srv.port):
            assert scan_file(io.BytesIO(b'x')) == Verdict(INFECTED, signature='Eicar-Test-Signature')

    @pytest.mark.parametrize('mode', ['error', 'garbage'])
    def test_error_replies_are_unavailable(self, clamd, mode):
        srv = clamd(mode)
        with clamd_settings(srv.port):
            assert scan_file(io.BytesIO(b'x')).status == UNAVAILABLE

    def test_connection_dropped_mid_stream_is_unavailable(self, clamd):
        # Review Focus 4
        srv = clamd('drop')
        with clamd_settings(srv.port):
            v = scan_file(io.BytesIO(b'z' * (64 * 1024 * 8)))
        assert v.status == UNAVAILABLE

    def test_refused_is_unreachable(self):
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()
        with clamd_settings(port):
            assert scan_file(io.BytesIO(b'x')) == Verdict(UNAVAILABLE, reason='unreachable')

    def test_timeout(self, clamd):
        srv = clamd('hang')
        with clamd_settings(srv.port, timeout=1):
            assert scan_file(io.BytesIO(b'x')) == Verdict(UNAVAILABLE, reason='timeout')

    def test_outdated_signatures_block_without_scanning(self, clamd):
        old = (datetime.now(dt_tz.utc) - timedelta(days=45)).strftime('%a %b %d %H:%M:%S %Y')
        srv = clamd('clean', version=f'ClamAV 1.3.1/27000/{old}')
        with clamd_settings(srv.port):
            assert scan_file(io.BytesIO(b'x')) == Verdict(UNAVAILABLE, reason='signatures outdated')
        assert b'zINSTREAM\0' not in srv.commands

    def test_version_is_cached(self, clamd):
        srv = clamd('clean')
        with clamd_settings(srv.port):
            scan_file(io.BytesIO(b'x'))
            scan_file(io.BytesIO(b'y'))
        assert srv.commands.count(b'zVERSION\0') == 1

    def test_cache_ttls_ok_300_error_30(self, clamd):
        # Review Focus 5
        srv = clamd('clean')
        with clamd_settings(srv.port), mock.patch.object(scanning.cache, 'set', wraps=cache.set) as spy:
            scanner_status()
        assert spy.call_args.args[2] == 300
        cache.delete(scanning.VERSION_CACHE_KEY)
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()
        with clamd_settings(port), mock.patch.object(scanning.cache, 'set', wraps=cache.set) as spy:
            assert scanner_status()['state'] == 'unavailable'
        assert spy.call_args.args[2] == 30


class TestStatus:
    def test_states_by_signature_age(self, clamd):
        for days, state in [(1, 'ok'), (10, 'stale_warning'), (40, 'outdated')]:
            cache.delete(scanning.VERSION_CACHE_KEY)
            d = (datetime.now(dt_tz.utc) - timedelta(days=days)).strftime('%a %b %d %H:%M:%S %Y')
            srv = clamd('clean', version=f'ClamAV 1.3.1/1/{d}')
            with clamd_settings(srv.port):
                st = scanner_status()
            assert st['state'] == state, days
            assert st['signatures_age_days'] == days
            assert st['version'] == 'ClamAV 1.3.1'
            assert set(st) == {'backend', 'state', 'version', 'signatures_date', 'signatures_age_days',
                               'max_signature_age_days', 'warn_signature_age_days', 'reason'}

    def test_unknown_age_still_ok(self, clamd):
        srv = clamd('clean', version='ClamAV 1.3.1')
        with clamd_settings(srv.port):
            st = scanner_status()
        assert st['state'] == 'ok' and st['signatures_age_days'] is None

    def test_disabled(self):
        with override_settings(UPLOAD_SCAN_BACKEND='disabled'):
            assert scanner_status()['state'] == 'disabled'

    def test_eicar_backend_states(self):
        with override_settings(UPLOAD_SCAN_BACKEND='eicar'):
            assert scanner_status()['state'] == 'ok'
        with override_settings(UPLOAD_SCAN_BACKEND='eicar', UPLOAD_SCAN_TEST_OUTAGE=True):
            assert scanner_status()['state'] == 'unavailable'


class TestOtherBackends:
    def test_disabled_is_clean_and_warns_once(self):
        # The project's 'apps' logger doesn't propagate, so caplog can't see it: patch the logger.
        scanning._DISABLED_WARNED = False
        with override_settings(UPLOAD_SCAN_BACKEND='disabled'),                 mock.patch.object(scanning.logger, 'warning') as warn:
            assert scan_file(io.BytesIO(infected_payload())) == Verdict(CLEAN)
            scan_file(io.BytesIO(b'x'))
        assert warn.call_count == 1
        assert 'DISABLED' in warn.call_args.args[0]

    def test_eicar_backend(self):
        with override_settings(UPLOAD_SCAN_BACKEND='eicar'):
            assert scan_file(io.BytesIO(infected_payload())) == Verdict(INFECTED, signature='Eicar-Test-Signature')
            assert scan_file(io.BytesIO(b'hello')) == Verdict(CLEAN)
        with override_settings(UPLOAD_SCAN_BACKEND='eicar', UPLOAD_SCAN_TEST_OUTAGE=True):
            assert scan_file(io.BytesIO(b'hello')) == Verdict(UNAVAILABLE, reason='test outage')
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_upload_scanning.py`
Expected: collection error, `ModuleNotFoundError: No module named 'apps.core.scanning'`.

- [ ] **Step 4: Create `apps/core/scanning.py`**

```python
"""Upload malware scanning with ClamAV (clamd), fail closed.

A dependency-free clamd client (INSTREAM/VERSION over TCP or a Unix socket)
behind a backend switch: 'clamd' (deployment), 'disabled' (dev/CI) and
'eicar' (tests). See docs/superpowers/specs/2026-10-20-clamav-upload-
scanning-design.md §4 and docs/clamav.md."""
import logging
import re
import socket
import struct
from dataclasses import dataclass
from datetime import datetime, timezone as dt_tz

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

CLEAN, INFECTED, UNAVAILABLE = 'clean', 'infected', 'unavailable'
CHUNK = 64 * 1024
VERSION_CACHE_KEY = 'upload_scan:version'
_OK_TTL, _ERROR_TTL = 300, 30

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

    def _connect(self):
        timeout = settings.UPLOAD_SCAN_TIMEOUT_SECONDS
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

    def version(self):
        with self._connect() as sock:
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

    def version(self):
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

    def version(self):
        return ''

    def scan(self, f):
        global _DISABLED_WARNED
        if not _DISABLED_WARNED:
            _DISABLED_WARNED = True
            logger.warning('Upload scanning is DISABLED (UPLOAD_SCAN_BACKEND=disabled)')
        return Verdict(CLEAN)


_BACKENDS = {'clamd': ClamdBackend, 'eicar': EicarBackend, 'disabled': DisabledBackend}


def get_backend():
    return _BACKENDS.get(settings.UPLOAD_SCAN_BACKEND, ClamdBackend)()


def _version_info():
    """clamd VERSION, cached 300 s when reachable and 30 s when not."""
    info = cache.get(VERSION_CACHE_KEY)
    if info is not None:
        return info
    try:
        version, date = parse_version(ClamdBackend().version())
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
    backend = settings.UPLOAD_SCAN_BACKEND
    status = {'backend': backend, 'state': 'ok', 'version': '', 'signatures_date': None,
              'signatures_age_days': None, 'max_signature_age_days': max_age,
              'warn_signature_age_days': warn_age, 'reason': ''}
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
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_upload_scanning.py`
Expected: all pass. If `test_connection_dropped_mid_stream_is_unavailable` reports a verdict other than `UNAVAILABLE`, the fix belongs in `ClamdBackend.scan`'s exception handling. Never weaken the test.

- [ ] **Step 6: Commit**

```bash
git diff --check
git add apps/core/scanning.py config/settings/base.py config/settings/development.py tests/test_upload_scanning.py
git commit -m "feat(security): ClamAV scanner client and backends

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Upload handlers, rejection responses and audit

**Files:**
- Create: `apps/core/upload_handlers.py`, `apps/core/middleware.py`, `tests/scan_test_urls.py`
- Modify:
  - `config/settings/base.py`: `FILE_UPLOAD_HANDLERS`, and `MIDDLEWARE` (insert before `CsrfViewMiddleware`, line ~97);
  - `utils/exceptions.py` (`custom_exception_handler`);
  - `apps/chat/services.py` (the `validate_upload` docstring only).
- Test: `tests/test_upload_scanning.py` (append)

**Interfaces:**
- Consumes: `scan_file`, `Verdict`, `INFECTED` and `eicar_bytes` (Task 1).
- Produces:
  - `UploadRejected(APIException)` with `.status_code` (400/503), `.error_type` (`'UploadBlocked'`/`'ScanUnavailable'`) and `.verdict`;
  - `ScanningMemoryFileUploadHandler` and `ScanningTemporaryFileUploadHandler`;
  - `apps.core.middleware.UploadRejectedMiddleware` and `rejection_response(request, exc)`.

- [ ] **Step 1: Write the failing tests**

Create `tests/scan_test_urls.py`:

```python
"""URLconf used only by tests/test_upload_scanning.py: plain (non-DRF) Django
views that read request.FILES, plus the real URLs underneath."""
from django.http import HttpResponse
from django.urls import include, path
from django.views.decorators.csrf import csrf_exempt


def plain_upload(request):
    f = request.FILES.get('file')
    return HttpResponse(f'got {f.name if f else "nothing"}')


@csrf_exempt
def plain_upload_exempt(request):
    f = request.FILES.get('file')
    return HttpResponse(f'got {f.name if f else "nothing"}')


urlpatterns = [
    path('scan-test/plain/', plain_upload),
    path('scan-test/api-plain/', csrf_exempt(plain_upload)),
    path('scan-test/exempt/', plain_upload_exempt),
    path('', include('config.urls')),
]
```

Append to `tests/test_upload_scanning.py`:

```python
# ── Upload handlers (Task 2) ─────────────────────────────────────────────
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, User
from apps.chat.models import MessageAttachment

EICAR_ON = override_settings(UPLOAD_SCAN_BACKEND='eicar')


@pytest.fixture
def media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    return tmp_path


def stored_files(root):
    return [p for p in Path(root).rglob('*') if p.is_file()]


def api(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def chat_room(user):
    res = api(user).post('/api/v1/chat-rooms/', {'name': 'Scan Room'}, format='json')
    assert res.status_code == 201, res.content
    return res.data['slug']


def bad(name='hw.pdf'):
    return SimpleUploadedFile(name, infected_payload(), content_type='application/pdf')


def good(name='hw.pdf'):
    return SimpleUploadedFile(name, b'%PDF-1.4 clean', content_type='application/pdf')


@pytest.mark.django_db
class TestDrfPost:
    def test_infected_chat_attachment_blocked_nothing_stored(self, media):
        u = User.objects.create_user(email='scan-a@passmark.online', password='pw12345!')
        slug = chat_room(u)
        with EICAR_ON:
            res = api(u).post(f'/api/v1/chat-rooms/{slug}/send/', {'files': [bad()]}, format='multipart')
        assert res.status_code == 400
        assert res.json()['error_type'] == 'UploadBlocked'
        assert 'Eicar-Test-Signature' in res.json()['detail']
        assert MessageAttachment.objects.count() == 0
        assert stored_files(media) == []

    def test_clean_chat_attachment_still_saves(self, media):
        u = User.objects.create_user(email='scan-b@passmark.online', password='pw12345!')
        slug = chat_room(u)
        with EICAR_ON:
            res = api(u).post(f'/api/v1/chat-rooms/{slug}/send/', {'files': [good()]}, format='multipart')
        assert res.status_code == 201, res.content
        assert MessageAttachment.objects.count() == 1

    def test_second_of_two_files_infected_rejects_whole_request(self, media):
        # Review Focus 3
        u = User.objects.create_user(email='scan-c@passmark.online', password='pw12345!')
        slug = chat_room(u)
        with EICAR_ON:
            res = api(u).post(f'/api/v1/chat-rooms/{slug}/send/',
                              {'files': [good('a.pdf'), bad('b.pdf')]}, format='multipart')
        assert res.status_code == 400
        assert MessageAttachment.objects.count() == 0
        assert stored_files(media) == []

    def test_outage_is_503_and_nothing_stored(self, media):
        u = User.objects.create_user(email='scan-d@passmark.online', password='pw12345!')
        slug = chat_room(u)
        with override_settings(UPLOAD_SCAN_BACKEND='eicar', UPLOAD_SCAN_TEST_OUTAGE=True):
            res = api(u).post(f'/api/v1/chat-rooms/{slug}/send/', {'files': [good()]}, format='multipart')
        assert res.status_code == 503
        assert res.json()['error_type'] == 'ScanUnavailable'
        assert MessageAttachment.objects.count() == 0
        assert not AuditLog.objects.filter(action='UPLOAD_BLOCKED').exists()

    def test_large_upload_uses_temp_handler_and_is_cleaned_up(self, media, settings, tmp_path_factory):
        # Review Focus 2
        tmpdir = tmp_path_factory.mktemp('uploadtmp')
        settings.FILE_UPLOAD_MAX_MEMORY_SIZE = 1
        settings.FILE_UPLOAD_TEMP_DIR = str(tmpdir)
        u = User.objects.create_user(email='scan-e@passmark.online', password='pw12345!')
        slug = chat_room(u)
        with EICAR_ON:
            res = api(u).post(f'/api/v1/chat-rooms/{slug}/send/', {'files': [bad()]}, format='multipart')
        assert res.status_code == 400
        assert list(Path(tmpdir).iterdir()) == []


@pytest.mark.django_db
class TestDrfPatch:
    def test_infected_avatar_patch_blocked(self, media):
        u = User.objects.create_user(email='scan-f@passmark.online', password='pw12345!')
        with EICAR_ON:
            res = api(u).patch('/api/v1/users/me/',
                               {'avatar': SimpleUploadedFile('me.png', infected_payload(), content_type='image/png')},
                               format='multipart')
        assert res.status_code == 400
        assert res.json()['error_type'] == 'UploadBlocked'
        u.refresh_from_db()
        assert not u.avatar
        assert stored_files(media) == []


@pytest.mark.django_db
@pytest.mark.urls('tests.scan_test_urls')
class TestPlainViews:
    def test_plain_view_blocked_as_text(self, media):
        with EICAR_ON:
            res = Client().post('/scan-test/plain/', {'file': bad()})
        assert res.status_code == 400
        assert res['Content-Type'].startswith('text/plain')
        assert 'Eicar-Test-Signature' in res.content.decode()

    def test_plain_view_clean_passes(self, media):
        with EICAR_ON:
            res = Client().post('/scan-test/plain/', {'file': good()})
        assert res.status_code == 200 and res.content == b'got hw.pdf'

    def test_csrf_exempt_view_blocked_via_process_exception(self, media):
        with EICAR_ON:
            res = Client().post('/scan-test/exempt/', {'file': bad()})
        assert res.status_code == 400
        assert res['Content-Type'].startswith('text/plain')

    def test_outage_on_plain_view_is_503_text(self, media):
        with override_settings(UPLOAD_SCAN_BACKEND='eicar', UPLOAD_SCAN_TEST_OUTAGE=True):
            res = Client().post('/scan-test/plain/', {'file': good()})
        assert res.status_code == 503
        assert 'paused' in res.content.decode()


@pytest.mark.django_db
class TestAdmin:
    def _admin_client(self, enforce_csrf=False):
        su = User.objects.create_superuser(email='scan-admin@passmark.online', password='pw12345!')
        c = Client(enforce_csrf_checks=enforce_csrf)
        c.force_login(su)
        return c

    def test_admin_add_form_blocks_infected(self, media):
        c = self._admin_client()
        with EICAR_ON:
            res = c.post('/admin/library/libraryresource/add/', {'title': 'x', 'file': bad()})
        assert res.status_code == 400
        assert stored_files(media) == []

    def test_admin_with_csrf_enforced_is_400_not_500(self, media):
        # Review Focus 1: CsrfViewMiddleware reads request.POST in production.
        c = self._admin_client(enforce_csrf=True)
        page = c.get('/admin/library/libraryresource/add/')
        assert page.status_code == 200
        token = c.cookies['csrftoken'].value
        with EICAR_ON:
            res = c.post('/admin/library/libraryresource/add/',
                         {'title': 'x', 'file': bad(), 'csrfmiddlewaretoken': token})
        assert res.status_code == 400
        assert res['Content-Type'].startswith('text/plain')


@pytest.mark.django_db
class TestAudit:
    def test_block_writes_one_audit_row_without_content(self, media):
        u = User.objects.create_user(email='scan-g@passmark.online', password='pw12345!')
        slug = chat_room(u)
        long_name = ('n' * 150) + '.pdf'
        with EICAR_ON:
            api(u).post(f'/api/v1/chat-rooms/{slug}/send/', {'files': [bad(long_name)]}, format='multipart')
        rows = AuditLog.objects.filter(action='UPLOAD_BLOCKED')
        assert rows.count() == 1
        row = rows.get()
        assert row.user_id == u.id
        assert row.resource_type == 'upload' and row.status_code == 400 and row.method == 'POST'
        assert row.path == f'/api/v1/chat-rooms/{slug}/send/'
        assert row.request_data['signature'] == 'Eicar-Test-Signature'
        assert row.request_data['size'] == len(infected_payload())
        assert len(row.request_data['filename']) == 100
        assert set(row.request_data) == {'filename', 'signature', 'size'}
        assert 'EICAR' not in str(row.request_data)


def test_upload_handler_settings():
    from django.conf import settings as s
    assert s.FILE_UPLOAD_HANDLERS == [
        'apps.core.upload_handlers.ScanningMemoryFileUploadHandler',
        'apps.core.upload_handlers.ScanningTemporaryFileUploadHandler',
    ]
    mw = s.MIDDLEWARE
    assert mw.index('apps.core.middleware.UploadRejectedMiddleware') == \
        mw.index('django.middleware.csrf.CsrfViewMiddleware') - 1
```

- [ ] **Step 2: Run them to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_upload_scanning.py -k "Drf or Plain or Admin or Audit or handler_settings"`
Expected: failures. The infected uploads return 201/200/302 (nothing scans yet), the plain-view module fails on the missing middleware, and `test_upload_handler_settings` fails its first assertion.

- [ ] **Step 3: Create `apps/core/upload_handlers.py`**

```python
"""Scanning upload handlers. Django's MultiPartParser (forms, admin,
request.FILES in plain views) and DRF's MultiPartParser (POST/PUT/PATCH) both
build uploaded files through settings.FILE_UPLOAD_HANDLERS, so scanning here
covers every upload path. See docs/superpowers/specs/2026-10-20-clamav-
upload-scanning-design.md §5."""
import logging
import time

from django.core.files.uploadhandler import MemoryFileUploadHandler, TemporaryFileUploadHandler
from django.utils.translation import gettext
from rest_framework.exceptions import APIException

from .scanning import INFECTED, scan_file

logger = logging.getLogger(__name__)

_NAME_MAX = 100
_UNAVAILABLE_LOG_EVERY = 60
_last_unavailable_log = 0.0


class UploadRejected(APIException):
    """400 for an infected file, 503 when scanning is unavailable."""

    def __init__(self, verdict, filename):
        name = (filename or '')[:_NAME_MAX]
        self.verdict = verdict
        if verdict.status == INFECTED:
            self.status_code = 400
            self.error_type = 'UploadBlocked'
            detail = gettext('"%(name)s" was blocked because it contains malware (%(signature)s).') % {
                'name': name, 'signature': verdict.signature}
        else:
            self.status_code = 503
            self.error_type = 'ScanUnavailable'
            detail = gettext('File scanning is unavailable, so uploads are paused. Please try again later.')
        super().__init__(detail=detail, code=self.error_type)


def _record_block(request, filename, verdict, size):
    """One AuditLog row per blocked file: names and sizes only, never content."""
    try:
        from apps.accounts.models import AuditLog
        user = getattr(request, 'user', None)
        AuditLog.objects.create(
            user=user if getattr(user, 'is_authenticated', False) else None,
            action='UPLOAD_BLOCKED', resource_type='upload',
            method=(request.method or '')[:10], path=(request.path or '')[:500], status_code=400,
            request_data={'filename': (filename or '')[:_NAME_MAX],
                          'signature': verdict.signature, 'size': size},
        )
    except Exception:
        logger.exception('Could not write the UPLOAD_BLOCKED audit row')


def _log_unavailable(reason):
    global _last_unavailable_log
    now = time.monotonic()
    if now - _last_unavailable_log >= _UNAVAILABLE_LOG_EVERY:
        _last_unavailable_log = now
        logger.error('Upload scanning unavailable: %s', reason)


class _ScanMixin:
    def file_complete(self, file_size):
        f = super().file_complete(file_size)
        if f is None:
            return None
        verdict = scan_file(f)
        if verdict.clean:
            return f
        name = getattr(f, 'name', '') or ''
        try:
            f.close()   # a TemporaryUploadedFile deletes its temp file on close
        except Exception:
            pass
        if verdict.status == INFECTED:
            logger.warning('Upload blocked: %s (%s)', verdict.signature, getattr(self.request, 'path', ''))
            _record_block(self.request, name, verdict, file_size)
        else:
            _log_unavailable(verdict.reason)
        raise UploadRejected(verdict, name)


class ScanningMemoryFileUploadHandler(_ScanMixin, MemoryFileUploadHandler):
    pass


class ScanningTemporaryFileUploadHandler(_ScanMixin, TemporaryFileUploadHandler):
    pass
```

- [ ] **Step 4: Create `apps/core/middleware.py`**

```python
"""Turns UploadRejected into a 400/503 response outside DRF (spec §5.1).

process_view pre-parses multipart POSTs for views that aren't csrf_exempt.
Otherwise CsrfViewMiddleware.process_view would be first to read
request.POST, and a rejection raised there skips every process_exception
and becomes a 500. DRF views are csrf_exempt: they parse inside the view
(after JWT authentication) and format the error themselves."""
from django.http import HttpResponse, JsonResponse

from .upload_handlers import UploadRejected


def rejection_response(request, exc):
    body = {'detail': str(exc.detail), 'status_code': exc.status_code, 'error_type': exc.error_type}
    if request.path.startswith('/api/'):
        return JsonResponse(body, status=exc.status_code)
    return HttpResponse(str(exc.detail), status=exc.status_code,
                        content_type='text/plain; charset=utf-8')


class UploadRejectedMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method != 'POST' or getattr(view_func, 'csrf_exempt', False):
            return None
        if not (request.content_type or '').startswith('multipart/'):
            return None
        try:
            request.FILES   # forces the multipart parse through the scanning handlers
        except UploadRejected as exc:
            return rejection_response(request, exc)
        return None

    def process_exception(self, request, exception):
        if isinstance(exception, UploadRejected):
            return rejection_response(request, exception)
        return None
```

- [ ] **Step 5: Wire up the settings**

In `config/settings/base.py`, insert `'apps.core.middleware.UploadRejectedMiddleware',` on its own line directly **before** `'django.middleware.csrf.CsrfViewMiddleware',`, with a comment line above it:

```python
    # Before CSRF: pre-parses multipart POSTs so a malware/scan-outage rejection is a 400/503, not a 500.
    'apps.core.middleware.UploadRejectedMiddleware',
```

After the `UPLOAD_SCAN_TEST_OUTAGE = False` line from Task 1, add:

```python
FILE_UPLOAD_HANDLERS = [
    'apps.core.upload_handlers.ScanningMemoryFileUploadHandler',
    'apps.core.upload_handlers.ScanningTemporaryFileUploadHandler',
]
```

Then check that no settings module overrides `MIDDLEWARE` wholesale without the new entry: `grep -n "MIDDLEWARE" config/settings/*.py`.
- `development.py` *removes* entries, so the new one is inherited.
- The `django_prometheus` block in `base.py` (~line 682) wraps the existing list, so it's inherited too.
- If any module rebuilds the list from scratch, add the entry there in the same position.

- [ ] **Step 6: Format `UploadRejected` in the DRF exception handler**

In `utils/exceptions.py`, inside `custom_exception_handler`, add this branch immediately before the final `else:` (the `error_data['error_type'] = exc.__class__.__name__` line):

```python
        elif getattr(exc, 'error_type', None) in ('UploadBlocked', 'ScanUnavailable'):
            error_data['error_type'] = exc.error_type
```

This uses attribute duck-typing, so `utils/` gains no import of `apps.core`.

- [ ] **Step 7: Update the chat seam docstring**

In `apps/chat/services.py`, `validate_upload`'s docstring, replace these two lines:

```
    This is the malware-scanning seam: swap in / chain a ClamAV (or similar)
    call here without touching callers.
```

with:

```
    Malware scanning is not done here: every upload is scanned centrally by
    apps.core.upload_handlers before this runs (see docs/clamav.md).
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_upload_scanning.py`
Expected: all pass.

**If `TestAdmin` fails because `/admin/library/libraryresource/add/` isn't routed:**
1. Run `grep -n "admin.register" apps/*/admin.py` and pick another registered model with a `FileField`.
2. Change the URL in both admin tests.
3. Ledger it as a ruling.

**If `test_large_upload_uses_temp_handler_and_is_cleaned_up` leaves a file behind:** check that `_ScanMixin` closes the `TemporaryUploadedFile` before raising.

- [ ] **Step 9: Regression run of every upload area**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/chat apps/library apps/labs apps/presentations apps/assignments apps/lessons apps/accounts tests/test_library.py tests/test_library_manage.py tests/test_mfa.py`
Expected: all pass (backend `disabled` under `development`).

- [ ] **Step 10: Commit**

```bash
git diff --check
git add apps/core/upload_handlers.py apps/core/middleware.py config/settings/base.py utils/exceptions.py apps/chat/services.py tests/test_upload_scanning.py tests/scan_test_urls.py
git commit -m "feat(security): scan every upload in the upload handlers, fail closed

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Admin visibility and the `scanner_status` / `scan_media` commands

**Files:**
- Modify:
  - `apps/analytics/views.py` (`AnalyticsViewSet.system_health`, lines ~125–170);
  - `templates/dashboard/_dash_admin.html` (header strings, plus a banner before `<!-- KPI tiles -->`);
  - `templates/dashboard/index.html` (`adminDash()`, line ~368).
- Create: `apps/core/management/commands/scanner_status.py`, `apps/core/management/commands/scan_media.py`
- Test: `tests/test_upload_scanning.py` (append)

**Interfaces:**
- Consumes: `scanner_status()`, `scan_file()`, the `INFECTED`/`UNAVAILABLE` constants and `eicar_bytes()` (Task 1).
- Produces:
  - `system_health` response key `scanner`, the `scanner_status()` dict, present unless the backend is `disabled`;
  - a `services` entry with key `'scanner'`;
  - `adminDash()` method `scannerMessage()`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_upload_scanning.py`:

```python
# ── Admin visibility and commands (Task 3) ───────────────────────────────
from io import StringIO

from django.core.management import call_command

STATUS = {'backend': 'clamd', 'state': 'ok', 'version': 'ClamAV 1.3.1',
          'signatures_date': '2026-10-19T08:24:01+00:00', 'signatures_age_days': 1,
          'max_signature_age_days': 30, 'warn_signature_age_days': 7, 'reason': ''}


@pytest.mark.django_db
class TestSystemHealth:
    def _get(self, user, status):
        with mock.patch('apps.core.scanning.scanner_status', return_value=status):
            return api(user).get('/api/v1/analytics/system_health/')

    @pytest.mark.parametrize('state,ok', [('ok', True), ('stale_warning', True),
                                          ('outdated', False), ('unavailable', False)])
    def test_scanner_entry_and_object(self, state, ok):
        admin = User.objects.create_user(email='sh-admin@passmark.online', password='pw12345!', role='admin')
        res = self._get(admin, dict(STATUS, state=state))
        assert res.status_code == 200
        body = res.json()
        assert body['scanner']['state'] == state
        entry = [s for s in body['services'] if s['key'] == 'scanner'][0]
        assert entry['ok'] is ok
        if not ok:
            assert body['all_ok'] is False

    def test_disabled_backend_has_no_scanner_entry(self):
        admin = User.objects.create_user(email='sh-admin2@passmark.online', password='pw12345!', role='admin')
        body = self._get(admin, dict(STATUS, backend='disabled', state='disabled')).json()
        assert 'scanner' not in body
        assert all(s['key'] != 'scanner' for s in body['services'])

    @pytest.mark.parametrize('role', ['teacher', 'student'])
    def test_non_admin_forbidden(self, role):
        u = User.objects.create_user(email=f'sh-{role}@passmark.online', password='pw12345!', role=role)
        assert self._get(u, STATUS).status_code == 403


class TestCommands:
    def test_scanner_status_exit_codes(self):
        for state, code in [('ok', 0), ('stale_warning', 0), ('disabled', 0),
                            ('outdated', 1), ('unavailable', 1)]:
            out = StringIO()
            with mock.patch('apps.core.management.commands.scanner_status.scanner_status',
                            return_value=dict(STATUS, state=state)):
                if code:
                    with pytest.raises(SystemExit) as e:
                        call_command('scanner_status', stdout=out)
                    assert e.value.code == code
                else:
                    call_command('scanner_status', stdout=out)
            assert f'"state": "{state}"' in out.getvalue()

    def test_scan_media_reports_without_touching(self, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        (tmp_path / 'a').mkdir()
        bad_file = tmp_path / 'a' / 'bad.bin'
        bad_file.write_bytes(infected_payload())
        (tmp_path / 'ok.txt').write_bytes(b'fine')
        before = sorted((p.name, p.stat().st_size) for p in tmp_path.rglob('*') if p.is_file())
        out = StringIO()
        with override_settings(UPLOAD_SCAN_BACKEND='eicar'):
            call_command('scan_media', stdout=out)
        text = out.getvalue()
        assert 'a/bad.bin: Eicar-Test-Signature' in text.replace('\\', '/')
        assert 'scanned=2 infected=1 unavailable=0' in text
        assert sorted((p.name, p.stat().st_size) for p in tmp_path.rglob('*') if p.is_file()) == before

    def test_scan_media_dry_run_scans_nothing(self, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        (tmp_path / 'x.bin').write_bytes(infected_payload())
        out = StringIO()
        with override_settings(UPLOAD_SCAN_BACKEND='eicar'), \
                mock.patch('apps.core.management.commands.scan_media.scan_file') as spy:
            call_command('scan_media', '--dry-run', stdout=out)
        spy.assert_not_called()
        assert 'x.bin' in out.getvalue() and 'dry run' in out.getvalue()

    def test_scan_media_stops_with_2_when_unavailable(self, settings, tmp_path):
        settings.MEDIA_ROOT = str(tmp_path)
        (tmp_path / 'x.bin').write_bytes(b'x')
        with override_settings(UPLOAD_SCAN_BACKEND='eicar', UPLOAD_SCAN_TEST_OUTAGE=True):
            with pytest.raises(SystemExit) as e:
                call_command('scan_media', stdout=StringIO())
        assert e.value.code == 2


@pytest.mark.django_db
def test_admin_dashboard_has_scanner_banner():
    su = User.objects.create_user(email='banner-admin@passmark.online', password='pw12345!', role='admin')
    c = Client()
    c.force_login(su)
    html = c.get('/dashboard/').content.decode()
    assert 'scannerMessage()' in html
    assert "['stale_warning', 'outdated', 'unavailable'].includes(health.scanner.state)" in html
    assert 'scan_stale' in html and 'scan_outdated' in html and 'scan_unavailable' in html
```

- [ ] **Step 2: Run them to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_upload_scanning.py -k "SystemHealth or Commands or banner"`
Expected: failures. `KeyError: 'scanner'`, `Unknown command: 'scanner_status'`/`'scan_media'`, and the banner assertion.

- [ ] **Step 3: Add the scanner to `system_health`**

In `apps/analytics/views.py`, inside `system_health`, directly before `return Response({`, add:

```python
        # Upload virus scanner (ClamAV). Omitted entirely when scanning is disabled (dev/CI).
        from django.utils.translation import gettext
        from apps.core import scanning
        scanner = scanning.scanner_status()
        if scanner['state'] != 'disabled':
            services.append({'key': 'scanner', 'label': gettext('Virus scanner'),
                             'ok': scanner['state'] in ('ok', 'stale_warning')})
```

Then change the `return Response({...})` dict so it reads:

```python
        body = {
            'all_ok': all(s['ok'] for s in services),
            'services': services,
            'checked_at': timezone.now(),
        }
        if scanner['state'] != 'disabled':
            body['scanner'] = scanner
        return Response(body)
```

The call is `scanning.scanner_status()` (an attribute lookup at call time), so the tests' `mock.patch('apps.core.scanning.scanner_status', ...)` takes effect.

- [ ] **Step 4: Add the banner**

In `templates/dashboard/_dash_admin.html`, replace the two header lines:

```django
{% trans "Down" as t_down %}
{% i18n_script "dash-admin-i18n" ok=t_ok down=t_down %}
```

with:

```django
{% trans "Down" as t_down %}
{% trans "Virus definitions are %(days)s days old. Uploads will pause after %(max)s days. Update them (see docs/clamav.md)." as t_scan_stale %}
{% trans "Virus definitions are out of date, so all uploads are paused. Update them (see docs/clamav.md)." as t_scan_outdated %}
{% trans "The virus scanner isn't responding, so all uploads are paused." as t_scan_unavailable %}
{% i18n_script "dash-admin-i18n" ok=t_ok down=t_down scan_stale=t_scan_stale scan_outdated=t_scan_outdated scan_unavailable=t_scan_unavailable %}
```

Directly before `  <!-- KPI tiles -->`, insert:

```django
  <!-- Upload virus scanner warning (docs/clamav.md) -->
  <div x-show="health.scanner && ['stale_warning', 'outdated', 'unavailable'].includes(health.scanner.state)" x-cloak
       :role="health.scanner && health.scanner.state === 'stale_warning' ? 'status' : 'alert'"
       class="mb-6 rounded-2xl border border-amber/30 bg-amber/5 p-4 text-sm text-text">
    <span x-text="scannerMessage()"></span>
  </div>

```

- [ ] **Step 5: Add `scannerMessage()` to `adminDash()`**

In `templates/dashboard/index.html`, inside `function adminDash()`'s returned object, directly after the `async loadHealth() { ... },` method, add:

```js
      scannerMessage() {
        const s = this.health.scanner;
        if (!s) return '';
        if (s.state === 'stale_warning')
          return interpolate(this.i18n.scan_stale || 'Virus definitions are %(days)s days old. Uploads will pause after %(max)s days. Update them (see docs/clamav.md).',
                             { days: s.signatures_age_days, max: s.max_signature_age_days }, true);
        if (s.state === 'outdated')
          return this.i18n.scan_outdated || 'Virus definitions are out of date, so all uploads are paused. Update them (see docs/clamav.md).';
        if (s.state === 'unavailable')
          return this.i18n.scan_unavailable || "The virus scanner isn't responding, so all uploads are paused.";
        return '';
      },
```

- [ ] **Step 6: Create `apps/core/management/commands/scanner_status.py`**

```python
"""Print the upload virus scanner's status (same dict as the admin
system_health 'scanner' key). Exits 1 when uploads are paused."""
import json
import sys

from django.core.management.base import BaseCommand

from apps.core.scanning import scanner_status


class Command(BaseCommand):
    help = 'Show ClamAV upload-scanner status; exit 1 if uploads are paused.'

    def handle(self, *args, **options):
        status = scanner_status()
        self.stdout.write(json.dumps(status, indent=2, sort_keys=True))
        if status['state'] in ('outdated', 'unavailable'):
            sys.exit(1)
```

- [ ] **Step 7: Create `apps/core/management/commands/scan_media.py`**

```python
"""Scan files already in MEDIA_ROOT and REPORT infections. Never deletes,
moves or modifies anything: an admin decides what to do with the report.

    manage.py scan_media [--path SUBDIR] [--dry-run]
"""
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.scanning import INFECTED, UNAVAILABLE, scan_file


class Command(BaseCommand):
    help = 'Report malware in existing uploaded files (read-only).'

    def add_arguments(self, parser):
        parser.add_argument('--path', default='', help='Subdirectory of MEDIA_ROOT to scan.')
        parser.add_argument('--dry-run', action='store_true', help='List files only; scan nothing.')

    def handle(self, *args, path='', dry_run=False, **options):
        root = Path(settings.MEDIA_ROOT).resolve()
        base = (root / path).resolve() if path else root
        if root != base and root not in base.parents:
            raise CommandError('--path must be inside MEDIA_ROOT.')
        if not base.is_dir():
            raise CommandError(f'No such directory: {base}')
        files = sorted(p for p in base.rglob('*') if p.is_file())
        if dry_run:
            for p in files:
                self.stdout.write(str(p.relative_to(root)))
            self.stdout.write(f'Summary (dry run): {len(files)} file(s) would be scanned')
            return
        scanned = infected = unavailable = 0
        for p in files:
            with open(p, 'rb') as fh:
                verdict = scan_file(fh)
            scanned += 1
            if verdict.status == INFECTED:
                infected += 1
                self.stdout.write(f'{p.relative_to(root)}: {verdict.signature}')
            elif verdict.status == UNAVAILABLE:
                unavailable += 1
                self.stderr.write(f'Scanner unavailable ({verdict.reason}); stopping.')
                self.stdout.write(f'Summary: scanned={scanned} infected={infected} unavailable={unavailable}')
                sys.exit(2)
        self.stdout.write(f'Summary: scanned={scanned} infected={infected} unavailable={unavailable}')
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_upload_scanning.py tests/test_dashboard_student.py tests/test_pages.py`
Expected: all pass. The `scan_media` test's `a/bad.bin` assertion normalises backslashes, so it passes on Windows.

- [ ] **Step 9: Rebuild Tailwind if needed**

Run `npm run build:css`, then `git status --short static/css/tailwind.css`. If the file changed:
- bump `tailwind.css?v=11` to `?v=12` on both lines in **both** `templates/base.html` and `templates/accounts/auth_base.html`;
- bump the pins in `tests/test_pages.py`, preserving its CRLF: edit with a CRLF-preserving method, then check `git diff --numstat -- tests/test_pages.py` shows only the changed lines;
- re-run `tests/test_tailwind_build.py tests/test_pages.py`.

- [ ] **Step 10: Commit**

```bash
git diff --check -- . ':!tests/test_pages.py'
git add apps/analytics/views.py templates/dashboard/_dash_admin.html templates/dashboard/index.html apps/core/management/commands/scanner_status.py apps/core/management/commands/scan_media.py tests/test_upload_scanning.py
git add static/css/tailwind.css templates/base.html templates/accounts/auth_base.html tests/test_pages.py   # only if Step 9 changed them
git commit -m "feat(security): scanner health on the admin dashboard, scanner_status and scan_media

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Deployment: ClamAV service, `local_server` setting, `docs/clamav.md`

**Files:**
- Create: `deploy/clamav/clamd.conf`, `docs/clamav.md`
- Modify: `docker-compose.local.yml` (`x-django-common` anchor, a new `clamav` service, `volumes:`), `config/settings/local_server.py`
- Test: `tests/test_upload_scanning.py` (append)

**Interfaces:**
- Consumes: the setting names from Task 1, and `scanner_status`/`scan_media` (Task 3), for the docs.
- Produces: the compose service `clamav` on `passmark_network` at port 3310 (not published), and the volume `clamav_db`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_upload_scanning.py`:

```python
# ── Deployment (Task 4) ──────────────────────────────────────────────────
REPO = Path(__file__).resolve().parent.parent


def test_compose_has_internal_clamav_service():
    compose = (REPO / 'docker-compose.local.yml').read_text(encoding='utf-8')
    block = compose.split('\n  clamav:\n', 1)[1].split('\n\n  # ', 1)[0]
    assert 'image: clamav/clamav:stable' in block
    assert 'clamav_db:/var/lib/clamav' in block
    assert './deploy/clamav/clamd.conf:/etc/clamav/clamd.conf:ro' in block
    assert 'ports:' not in block                       # never published outside the stack
    assert '- passmark_network' in block
    assert 'UPLOAD_SCAN_CLAMD_HOST: clamav' in compose  # django/celery anchor
    assert '\n  clamav_db:\n' in compose


def test_clamd_conf_limits_cover_largest_upload():
    conf = (REPO / 'deploy' / 'clamav' / 'clamd.conf').read_text(encoding='utf-8')
    for line in ('TCPSocket 3310', 'StreamMaxLength 256M', 'MaxFileSize 256M',
                 'MaxScanSize 512M', 'ReadTimeout 120'):
        assert line in conf


def test_local_server_points_at_compose_service():
    src = (REPO / 'config' / 'settings' / 'local_server.py').read_text(encoding='utf-8')
    assert "UPLOAD_SCAN_CLAMD_HOST = env('UPLOAD_SCAN_CLAMD_HOST', default='clamav')" in src


def test_clamav_doc_covers_offline_updates():
    doc = (REPO / 'docs' / 'clamav.md').read_text(encoding='utf-8')
    for needle in ('docker cp', 'cvdupdate', 'manage.py scanner_status', 'manage.py scan_media',
                   'UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS', 'UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS',
                   'UPLOAD_SCAN_BACKEND'):
        assert needle in doc
```

- [ ] **Step 2: Run them to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_upload_scanning.py -k "compose or clamd_conf or local_server or clamav_doc"`
Expected: four FAILs: `IndexError`/`FileNotFoundError`, and the assertion on `local_server.py`.

- [ ] **Step 3: Create `deploy/clamav/clamd.conf`**

```
# PassMark clamd configuration, mounted read-only at /etc/clamav/clamd.conf
# by docker-compose.local.yml. See docs/clamav.md.
Foreground yes
LogTime yes
DatabaseDirectory /var/lib/clamav
LocalSocket /tmp/clamd.sock
TCPSocket 3310
TCPAddr 0.0.0.0
# Must cover the largest allowed upload (chat admin limit 200 MB; lesson video).
StreamMaxLength 256M
MaxFileSize 256M
MaxScanSize 512M
ReadTimeout 120
# Signature reloads block scanning briefly instead of doubling clamd's RAM.
ConcurrentDatabaseReload no
```

- [ ] **Step 4: Edit `docker-compose.local.yml`**

In the `x-django-common: &django-common` anchor, change `environment:` so it reads:

```yaml
  environment:
    DJANGO_SETTINGS_MODULE: config.settings.local_server
    UPLOAD_SCAN_CLAMD_HOST: clamav
```

In the same anchor's `depends_on:`, add after the `redis:` entry:

```yaml
    clamav:
      condition: service_started
```

**`service_started`, not `service_healthy`:** a fresh offline server with no signatures yet has an unhealthy clamd. Waiting on health would keep the whole site down, when only uploads should pause (fail closed per upload).

Add this service directly before the `  # POSTGRESQL — primary database` banner comment (i.e., after the `celery-beat` service):

```yaml
  # ─────────────────────────────────────────────────────────────
  # CLAMAV — upload virus scanning (clamd). Internal only. See docs/clamav.md
  # ─────────────────────────────────────────────────────────────
  clamav:
    image: clamav/clamav:stable
    volumes:
      - clamav_db:/var/lib/clamav
      - ./deploy/clamav/clamd.conf:/etc/clamav/clamd.conf:ro
    healthcheck:
      test: ["CMD", "clamdcheck.sh"]
      interval: 60s
      timeout: 10s
      retries: 3
      start_period: 300s
    networks:
      - passmark_network
    restart: unless-stopped

```

In the top-level `volumes:` list, add `  clamav_db:` after `  logs:`.

If Docker is installed, validate with `docker compose -f docker-compose.local.yml config --quiet` (expected: no output, exit 0). If it isn't, ledger that compose validation was text-only.

- [ ] **Step 5: Point `local_server` at the service**

In `config/settings/local_server.py`, after the `DATABASES` block (find `'HOST': env('DB_HOST', default='postgres'),` and the closing of that dict), add:

```python

# Upload virus scanning: clamd from docker-compose.local.yml (fail closed; docs/clamav.md).
UPLOAD_SCAN_CLAMD_HOST = env('UPLOAD_SCAN_CLAMD_HOST', default='clamav')
```

- [ ] **Step 6: Create `docs/clamav.md`**

````markdown
# Upload virus scanning (ClamAV)

Every file a user uploads (chat, assignments, library, lesson media, labs, presentations, AI-tutor documents, avatars, logos, posters, quiz images, ID documents) is scanned by **ClamAV** before Django stores it.

The check happens in `apps/core/upload_handlers.py`. Design: `docs/superpowers/specs/2026-10-20-clamav-upload-scanning-design.md`.

**It fails closed:**
- an infected file is rejected with **400** and recorded in the audit log as `UPLOAD_BLOCKED` (filename, signature and size only, never the content);
- if the scanner is unreachable, or its virus definitions are older than `UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS`, **every upload is rejected with 503** until it's fixed. Nothing else on the site is affected.

## Settings (env)

| Setting | Default | Meaning |
|---|---|---|
| `UPLOAD_SCAN_BACKEND` | `clamd` (`disabled` under `config.settings.development`) | `clamd`, `disabled` (dev/CI: uploads are NOT scanned), or `eicar` (tests only) |
| `UPLOAD_SCAN_CLAMD_HOST` / `UPLOAD_SCAN_CLAMD_PORT` | `clamav` on the LAN server / `3310` | clamd over TCP |
| `UPLOAD_SCAN_CLAMD_SOCKET` | empty | clamd Unix socket (wins over host/port) |
| `UPLOAD_SCAN_TIMEOUT_SECONDS` | `60` | per-scan network timeout |
| `UPLOAD_SCAN_WARN_SIGNATURE_AGE_DAYS` | `7` | the admin dashboard warns after this many days |
| `UPLOAD_SCAN_MAX_SIGNATURE_AGE_DAYS` | `30` | **uploads pause** after this many days |

## Running it

`docker-compose.local.yml` starts a `clamav` service (`clamav/clamav:stable`) on the internal network only; no port is published.
- Its config is `deploy/clamav/clamd.conf`. The stream/file limits are 256 MB, which covers the largest allowed upload.
- Signatures live in the `clamav_db` volume.
- **Memory:** clamd needs about **1–1.5 GB of RAM** with full signatures. Size the LAN server for it.
- On first start, clamd loads the signatures, which takes a few minutes. Uploads return 503 until it's ready; the rest of the site works.

Check it:

```bash
docker compose -f docker-compose.local.yml exec django python manage.py scanner_status
```

This prints the version, the signature date and age, and `state`: `ok`, `stale_warning`, `outdated`, `unavailable` or `disabled`. It exits 1 when uploads are paused. Admins also see the state in **System health** on `/dashboard/`, and a warning banner from day 7.

## Updating virus definitions

**With internet:** `freshclam` inside the container updates the definitions automatically.

**Offline (the usual LAN case):** update at least every few weeks; uploads pause at 30 days.

1. On any internet-connected machine with Python:

   ```bash
   pip install cvdupdate
   cvd update            # downloads main.cvd, daily.cvd, bytecode.cvd into ~/.cvdupdate/database
   ```

2. Copy those three files to a USB stick, then onto the LAN server, and into the volume:

   ```bash
   docker cp main.cvd     $(docker compose -f docker-compose.local.yml ps -q clamav):/var/lib/clamav/
   docker cp daily.cvd    $(docker compose -f docker-compose.local.yml ps -q clamav):/var/lib/clamav/
   docker cp bytecode.cvd $(docker compose -f docker-compose.local.yml ps -q clamav):/var/lib/clamav/
   docker compose -f docker-compose.local.yml restart clamav
   ```

3. After about a minute, confirm with `manage.py scanner_status` that the signature age is back near 0.

## Files uploaded before scanning existed

```bash
docker compose -f docker-compose.local.yml exec django python manage.py scan_media            # whole MEDIA_ROOT
docker compose -f docker-compose.local.yml exec django python manage.py scan_media --path chat_attachments
docker compose -f docker-compose.local.yml exec django python manage.py scan_media --dry-run  # list only
```

`scan_media` **only reports** (`path: signature` lines and a summary). It never deletes or moves anything; an admin decides. It stops with exit code 2 if the scanner becomes unavailable.

## Development and tests

- Dev machines and CI have no ClamAV: `config.settings.development` sets `UPLOAD_SCAN_BACKEND=disabled`, and the server logs `Upload scanning is DISABLED` once.
- Tests that exercise scanning use `override_settings(UPLOAD_SCAN_BACKEND='eicar')`. That backend flags the standard EICAR test string with no network access.
- `tests/test_upload_scanning.py` also runs a fake clamd to test the real client.
````

- [ ] **Step 7: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_upload_scanning.py`
Expected: all pass.

- [ ] **Step 8: Commit**

```bash
git diff --check
git add deploy/clamav/clamd.conf docs/clamav.md docker-compose.local.yml config/settings/local_server.py tests/test_upload_scanning.py
git commit -m "feat(deploy): ClamAV service for the LAN stack and offline update guide

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Catalogs, verification gates and hand-off

**Files:**
- Modify: `locale/{fr,ar,kri}/LC_MESSAGES/django.po` (regenerated; these files are CRLF in git, so keep it), and `docs/i18n_translation_review.md` (append a note)

**Interfaces:**
- Consumes: everything above.
- Produces: a branch ready for the finishing-branch menu.

- [ ] **Step 1: Regenerate the catalogs**

```bash
venv/Scripts/python.exe manage.py al_makemessages
venv/Scripts/python.exe manage.py bootstrap_translations --compile-only
grep -c "uploads are paused" locale/fr/LC_MESSAGES/django.po     # expect >= 1
git diff -U0 -- locale | grep '^-msgstr' | grep -v 'msgstr ""' | sort > /tmp/rm.txt
git diff -U0 -- locale | grep '^+msgstr' | grep -v 'msgstr ""' | sort > /tmp/add.txt
comm -23 /tmp/rm.txt /tmp/add.txt          # must print nothing: no translation lost
```

There are no new JS strings, so no `djangojs` sync is needed. All new text comes through the Django catalog and the `dash-admin-i18n` island.

- [ ] **Step 2: Add the translation-QA note**

Append to `docs/i18n_translation_review.md`:

```markdown

## ClamAV upload scanning batch (2026-10-20)

New django msgids, empty in fr/ar/kri (English fallback until reviewed):
"%(name)s" was blocked because it contains malware (%(signature)s).;
"File scanning is unavailable, so uploads are paused. Please try again later.";
"Virus scanner"; and the three admin-dashboard scanner banners
("Virus definitions are %(days)s days old. …", "Virus definitions are out of date, …",
"The virus scanner isn't responding, …").
```

- [ ] **Step 3: Run the i18n guards and commit**

```bash
venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_i18n_enums.py tests/test_i18n_placeholders.py
git diff --check -- . ':!locale'
git add locale docs/i18n_translation_review.md
git commit -m "chore(i18n): regenerate catalogs for upload scanning

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

Expected: the guards pass.

- [ ] **Step 4: Full suite and migrations gate**

```bash
venv/Scripts/python.exe -m pytest -q -p no:cacheprovider 2>&1 | tail -15     # about 37 min
venv/Scripts/python.exe manage.py makemigrations --check --dry-run
```

Expected:
- only `tests/test_content_variants.py::test_deliver_returns_video_variant_not_a_stray_same_tier_audio_row` may fail. It's known-flaky: a same-day stale `media/lesson_variants/<today>/v.mp4` causes it. Move that file aside and re-run that one test to confirm;
- migrations: `No changes detected`.

- [ ] **Step 5: Live checks**

Start `venv/Scripts/python.exe manage.py runserver 8021` on this branch. Run the a11y sweep, the RTL sweep and `tailwind_build_verify.py` as in earlier slices:
- `/dashboard/` (admin) shows no new axe violations;
- RTL has no failures;
- Tailwind verify passes.

The banner only renders when the scanner state isn't `ok`. To check it once by hand, restart the server with `UPLOAD_SCAN_BACKEND=clamd` and no clamd running: the admin dashboard shows the "isn't responding" banner and the System health card shows "Virus scanner: Down". Then restart without it.

Also confirm in that same `clamd`-without-daemon run that a chat upload in the browser shows the 503 message, and that the rest of the site still works.

- [ ] **Step 6: Hand off**

Report back:
- the commit list (`git log --oneline main..HEAD`);
- the results of Steps 3–5;
- whether `docker compose config` validation ran or was text-only.

Don't push or open a PR; branch-finishing goes through `superpowers:finishing-a-development-branch`.
