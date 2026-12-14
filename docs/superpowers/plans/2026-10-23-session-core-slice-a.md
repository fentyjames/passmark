# Session Core (Slice A) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every login creates a server-side `LoginSession` whose ID rides in the JWTs as a `sid` claim, so a session can be revoked and the revocation stops its access token, refresh token and WebSockets on the next request.

**Architecture:** One service module, `apps/accounts/sessions.py`, opens, checks, touches and ends sessions. Login, MFA verify and register mint tokens only through `sessions.open_session()`. `SessionJWTAuthentication` (DRF), the refresh/logout views and the Channels JWT middleware all call `sessions.is_active(sid)`. That check is cached for 60 s and falls back to the database. Failed logins become insert-only `LoginAttempt` rows and drive the existing (until now dead) account lockout. Client IP comes from a single trusted-proxy-aware helper.

**Tech Stack:** Django 5, DRF, djangorestframework-simplejwt 5.5.1 (blacklist app installed), Channels, pytest-django (SQLite + LocMem in dev/CI).

**Spec:** `docs/superpowers/specs/2026-10-23-session-device-monitoring-design.md` (§4, §5, §9, §10). Slices B, C and D get their own plans after this one lands.

## Global Constraints

- Python: `venv/Scripts/python.exe`. Tests: `venv/Scripts/python.exe -m pytest …` (settings = `config.settings.development`).
- Branch: `feat/session-core` off `main`. Do **not** stage the pre-existing unrelated modified files (`deploy/certs/lan.crt`, `deploy/modes/.current`, `static/js/lessons/player.js`, `templates/courses/detail.html`, `templates/dashboard/index.html`, `templates/lessons/_media_stage.html`, `templates/lessons/player.html`). Always `git add` explicit paths.
- Commits: Conventional Commits with a scope (`feat(security): …`), ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Never store, serialise or log tokens, `jti` values outside `LoginSession.refresh_jtis`, device-ID hashes or email hashes in any API output. `refresh_jtis`, `fingerprint_hash` and `email_hash` are server-only.
- Device ID and typed email are stored only as HMACs (`django.utils.crypto.salted_hmac`, sha256).
- Geolocation: country (ISO-2) + city only, optional, never coordinates. `geoip2` is **not** added to `requirements.txt`.
- Session defaults: limits guest 1, student 3, parent 3, auditor 3, teacher 5, admin 3, superadmin 2 (`0` = unlimited); idle timeout 168 h; max lifetime 30 days; new-device step-up on.
- Settings env: `TRUSTED_PROXY_COUNT` (base 0, `local_server` 1), `GEOIP_DB_PATH` (''), `SESSION_STATE_CACHE_SECONDS` (60), `LOGIN_ATTEMPT_RETENTION_DAYS` (180).
- Session state cache keys: `al:sess:<sid>` (`'active'|'dead'`), touch gate `al:sess-touch:<sid>`; touch at most every 60 s.
- Channels group per session: `session.<sid>`; event type `session.revoked`; consumers close with code `4401`.
- Errors keep the `{detail, status_code, error_type}` shape. Revoked/expired session → HTTP 401 with `error_type == 'SessionEnded'`.
- New migrations committed; `manage.py makemigrations --check --dry-run` clean.
- Strings shown to users wrapped in `gettext_lazy as _` (Python) / `gettext()` (JS).

## Review Focus

1. **Junk session claims or device tokens** (non-UUID `sid`, numeric/dict/oversized `device_token`) → treated as no session / no device, never a 500. Pinned in Task 4 (`test_hash_device_token_rejects_junk`, `test_is_active_garbage`) and Task 5 (`test_garbage_sid_is_401_not_500`).
2. **Cache cleared or evicted after a revoke** (Redis restart, LocMem in another worker) → revoked session stays dead via the DB fallback. Pinned in Task 4 (`test_revoke_survives_cache_flush`) and Task 5 (`test_revoked_detected_after_cache_flush`).
3. **A locked-out user who now types the right password** → refused with exactly the same response as a wrong password (no account-existence oracle), and an expired lock resets the counter instead of instantly re-locking. Pinned in Task 6 (`test_lockout_after_five_and_no_oracle`, `test_expired_lock_resets_counter`).
4. **Users signed in before deploy (sid-less tokens), including MFA users** → keep working; their next refresh silently becomes a real session without a forced MFA re-login. Pinned in Task 7 (`test_legacy_refresh_migrates`, `test_legacy_refresh_for_mfa_user_migrates_without_stepup`).
5. **The browser refreshing twice in one sign-in** (rotation blacklists the old refresh token) → the client stores the rotated refresh token, so the second refresh succeeds. Today's `Auth.refresh()` drops it. Pinned in Task 7 (`test_refresh_rotates_and_keeps_sid` asserts the old token is refused) and Task 8 (`test_base_refresh_stores_rotated_token`).

## File Structure

| File | Responsibility |
|---|---|
| `apps/accounts/net.py` (new) | `client_ip(request)` — the only client-IP rule |
| `apps/accounts/ua.py` (new) | `parse(user_agent) -> {browser, os, device_type}` |
| `apps/accounts/geo.py` (new) | `locate(ip) -> (country, city)` with optional GeoLite2 |
| `apps/accounts/models.py` | + `LoginSession`, `LoginAttempt`, `LoginAttemptImmutable`, `Device` fields |
| `apps/accounts/migrations/0008_login_sessions.py` (generated) | schema |
| `apps/core/runtime_config.py` | + `sessions` section and `sessions()` reader |
| `apps/accounts/sessions.py` (new) | open / check / touch / rotate / end / revoke / deactivate / purge |
| `apps/accounts/authentication.py` | + `SessionEnded`, `SessionJWTAuthentication` |
| `apps/accounts/channels_middleware.py` | `resolve_token()` checks the session, puts `login_session_id` in the scope |
| `apps/accounts/consumers_mixin.py` (new) | `SessionBoundConsumerMixin` (join group, close on revoke) |
| `apps/chat/consumers.py` | `ChatConsumer`, `NotificationConsumer` use the mixin |
| `apps/accounts/mfa_views.py` | login / verify go through `open_session`, record attempts, lockout, login throttle |
| `apps/accounts/session_views.py` (new) | `SessionTokenRefreshView`, `SessionLogoutView` |
| `apps/accounts/views.py` | `RegisterView` → `open_session`; `change_password` signs out other sessions |
| `apps/accounts/user_admin.py` | `revoke_sessions()` delegates to `sessions.revoke_all_for_user` |
| `apps/accounts/middleware.py`, `audit_chain.py` | use `net.client_ip` |
| `apps/accounts/tasks.py` (new) | `purge_login_records_task` |
| `config/settings/base.py`, `local_server.py` | new settings, auth class swap, `login` throttle, `NUM_PROXIES`, beat entry |
| `config/urls.py` | refresh/logout routes → new views |
| `templates/base.html`, `templates/accounts/auth_base.html`, `templates/accounts/login.html`, `templates/accounts/register.html` | device token + store rotated refresh |
| `tests/test_session_net_labels.py`, `tests/test_session_core.py`, `tests/test_session_enforcement.py`, `tests/test_session_login.py`, `tests/test_session_tokens.py` | tests |
| `CLAUDE.md` | §0 entry |

---
### Task 1: Trusted-proxy client IP

**Files:**
- Create: `apps/accounts/net.py`
- Modify: `apps/accounts/audit_chain.py` (`client_ip`, ~line 32), `apps/accounts/middleware.py` (`AuditLogMiddleware.process_response` "Get IP" block; `OfflineContextMiddleware.get_client_ip`; `RateLimitMiddleware.get_client_ip`), `config/settings/base.py`, `config/settings/local_server.py`
- Test: `tests/test_session_net_labels.py`

**Interfaces:**
- Produces: `apps.accounts.net.client_ip(request) -> str | None` (validated IP string or `None`). Settings `TRUSTED_PROXY_COUNT`, `GEOIP_DB_PATH`, `SESSION_STATE_CACHE_SECONDS`, `LOGIN_ATTEMPT_RETENTION_DAYS`.

- [ ] **Step 1: Branch**

```bash
git checkout main && git checkout -b feat/session-core
```

- [ ] **Step 2: Write the failing tests** — create `tests/test_session_net_labels.py`:

```python
"""Client IP, user-agent labels and geolocation for login sessions."""
from django.test import RequestFactory, override_settings

from apps.accounts.net import client_ip

rf = RequestFactory()


def req(remote='10.0.0.5', xff=None):
    meta = {'REMOTE_ADDR': remote}
    if xff is not None:
        meta['HTTP_X_FORWARDED_FOR'] = xff
    return rf.get('/', **meta)


class TestClientIp:
    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_no_trusted_proxy_ignores_forwarded_for(self):
        assert client_ip(req(xff='1.2.3.4')) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_one_proxy_takes_rightmost_hop(self):
        # a client can prepend anything; nginx appends the real peer last
        assert client_ip(req(xff='6.6.6.6, 41.77.1.2')) == '41.77.1.2'

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_garbage_forwarded_for_falls_back(self):
        assert client_ip(req(xff='not-an-ip')) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_chain_shorter_than_proxy_count_falls_back(self):
        assert client_ip(req(xff='41.77.1.2')) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_missing_header_uses_remote_addr(self):
        assert client_ip(req()) == '10.0.0.5'

    def test_none_request(self):
        assert client_ip(None) is None

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_audit_chain_uses_the_same_rule(self):
        from apps.accounts.audit_chain import client_ip as audit_ip
        assert audit_ip(req(xff='1.2.3.4')) == '10.0.0.5'

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_middlewares_use_the_same_rule(self):
        from apps.accounts.middleware import OfflineContextMiddleware, RateLimitMiddleware
        r = req(xff='1.2.3.4')
        assert OfflineContextMiddleware(lambda r: None).get_client_ip(r) == '10.0.0.5'
        assert RateLimitMiddleware(lambda r: None).get_client_ip(r) == '10.0.0.5'
```

- [ ] **Step 3: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_net_labels.py -q`
Expected: collection error `ModuleNotFoundError: No module named 'apps.accounts.net'`.

- [ ] **Step 4: Implement** — create `apps/accounts/net.py`:

```python
"""Client IP for audit rows, rate limits and login sessions.

`X-Forwarded-For` is client-controlled except for the hops our own reverse
proxies append. TRUSTED_PROXY_COUNT says how many of those there are (0 =
none, use REMOTE_ADDR; local_server = 1 for nginx), so we read that many
entries from the right and never trust what the client prepended.
"""
import ipaddress

from django.conf import settings


def _valid(value):
    try:
        return str(ipaddress.ip_address((value or '').strip()))
    except ValueError:
        return None


def client_ip(request):
    if request is None:
        return None
    remote = _valid(request.META.get('REMOTE_ADDR'))
    hops = int(getattr(settings, 'TRUSTED_PROXY_COUNT', 0) or 0)
    if hops <= 0:
        return remote
    chain = [p for p in (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',') if p.strip()]
    if len(chain) < hops:
        return remote
    return _valid(chain[-hops]) or remote
```

In `apps/accounts/audit_chain.py` replace the body of `client_ip`:

```python
def client_ip(request):
    """Same rule as every other caller: apps.accounts.net.client_ip."""
    from .net import client_ip as _client_ip
    return _client_ip(request)
```

In `apps/accounts/middleware.py`: add `from .net import client_ip` to the imports; in `AuditLogMiddleware.process_response` replace the two "Get IP" lines (`x_forwarded_for = …` and `ip = …`) with `ip = client_ip(request)`; replace the bodies of both `get_client_ip` methods with `return client_ip(request)`.

In `config/settings/base.py`, directly after the `SIMPLE_JWT = {…}` block add:

```python
# ─────────────────────────────────────────────────────────────
# Login sessions (apps.accounts.sessions)
# ─────────────────────────────────────────────────────────────
# Reverse-proxy hops in front of Django that append to X-Forwarded-For.
# 0 = trust REMOTE_ADDR only. Behind nginx (local_server) or a tunnel = 1.
TRUSTED_PROXY_COUNT = env.int('TRUSTED_PROXY_COUNT', default=0)
REST_FRAMEWORK['NUM_PROXIES'] = TRUSTED_PROXY_COUNT   # DRF throttles: same rule
GEOIP_DB_PATH = env('GEOIP_DB_PATH', default='')        # optional GeoLite2-City.mmdb
SESSION_STATE_CACHE_SECONDS = env.int('SESSION_STATE_CACHE_SECONDS', default=60)
LOGIN_ATTEMPT_RETENTION_DAYS = env.int('LOGIN_ATTEMPT_RETENTION_DAYS', default=180)
```

In `config/settings/local_server.py`, after the SECURITY block add:

```python
# nginx sits in front of daphne and appends the real client to X-Forwarded-For.
TRUSTED_PROXY_COUNT = env.int('TRUSTED_PROXY_COUNT', default=1)
REST_FRAMEWORK['NUM_PROXIES'] = TRUSTED_PROXY_COUNT
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_net_labels.py tests/test_user_admin_console.py -q`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add apps/accounts/net.py apps/accounts/audit_chain.py apps/accounts/middleware.py config/settings/base.py config/settings/local_server.py tests/test_session_net_labels.py
git commit -m "fix(security): trusted-proxy-aware client IP instead of first X-Forwarded-For

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: User-agent labels and optional geolocation

**Files:**
- Create: `apps/accounts/ua.py`, `apps/accounts/geo.py`
- Test: `tests/test_session_net_labels.py` (append)

**Interfaces:**
- Produces: `ua.parse(user_agent: str | None) -> dict` with keys `browser` (`Chrome|Edge|Firefox|Safari|Opera|Samsung Internet|Other`), `os` (`Android|iOS|iPadOS|Windows|macOS|Linux|ChromeOS|Other`), `device_type` (`mobile|tablet|desktop|unknown`). `geo.locate(ip: str | None) -> tuple[str, str]` = `(country_iso2, city)`; `geo.SCHOOL_NETWORK = 'School network'`; `geo._reader()` is `lru_cache`d.

- [ ] **Step 1: Append the failing tests** to `tests/test_session_net_labels.py`:

```python
from apps.accounts import geo, ua

ANDROID_CHROME = ('Mozilla/5.0 (Linux; Android 13; SM-A135F) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36')
SAMSUNG = ('Mozilla/5.0 (Linux; Android 13; SM-A135F) AppleWebKit/537.36 (KHTML, like Gecko) '
           'SamsungBrowser/23.0 Chrome/115.0.0.0 Mobile Safari/537.36')
IPHONE = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 '
          '(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')
IPAD = ('Mozilla/5.0 (iPad; CPU OS 16_0 like Mac OS X) AppleWebKit/605.1.15 '
        '(KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1')
ANDROID_TABLET = ('Mozilla/5.0 (Linux; Android 12; SM-X200) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
WIN_EDGE = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0')
LINUX_FF = 'Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0'


class TestUserAgent:
    def test_known_families(self):
        assert ua.parse(ANDROID_CHROME) == {'browser': 'Chrome', 'os': 'Android', 'device_type': 'mobile'}
        assert ua.parse(SAMSUNG)['browser'] == 'Samsung Internet'
        assert ua.parse(IPHONE) == {'browser': 'Safari', 'os': 'iOS', 'device_type': 'mobile'}
        assert ua.parse(IPAD) == {'browser': 'Safari', 'os': 'iPadOS', 'device_type': 'tablet'}
        assert ua.parse(ANDROID_TABLET)['device_type'] == 'tablet'
        assert ua.parse(WIN_EDGE) == {'browser': 'Edge', 'os': 'Windows', 'device_type': 'desktop'}
        assert ua.parse(LINUX_FF) == {'browser': 'Firefox', 'os': 'Linux', 'device_type': 'desktop'}

    def test_unknown_and_empty(self):
        unknown = {'browser': 'Other', 'os': 'Other', 'device_type': 'unknown'}
        assert ua.parse('') == unknown
        assert ua.parse(None) == unknown
        assert ua.parse('python-requests/2.31') == unknown


class TestGeo:
    def test_private_lan_is_school_network(self):
        assert geo.locate('192.168.1.20') == ('', geo.SCHOOL_NETWORK)
        assert geo.locate('127.0.0.1') == ('', geo.SCHOOL_NETWORK)

    def test_cgnat_tailnet_is_school_network(self):
        assert geo.locate('100.101.5.6') == ('', geo.SCHOOL_NETWORK)

    def test_garbage_and_empty(self):
        assert geo.locate('nope') == ('', '')
        assert geo.locate(None) == ('', '')

    def test_public_without_db_is_unknown(self, settings):
        settings.GEOIP_DB_PATH = ''
        geo._reader.cache_clear()
        assert geo.locate('41.77.1.2') == ('', '')

    def test_missing_db_file_fails_soft(self, settings, tmp_path):
        settings.GEOIP_DB_PATH = str(tmp_path / 'missing.mmdb')
        geo._reader.cache_clear()
        try:
            assert geo.locate('41.77.1.2') == ('', '')
        finally:
            geo._reader.cache_clear()

    def test_reader_result_is_country_and_city_only(self, monkeypatch):
        class _Rec:
            class country: iso_code = 'SL'
            class city: name = 'Freetown'
            class location: latitude = 8.48; longitude = -13.23

        class _Reader:
            def city(self, ip):
                return _Rec

        monkeypatch.setattr(geo, '_reader', lambda: _Reader())
        assert geo.locate('41.77.1.2') == ('SL', 'Freetown')
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_net_labels.py -q`
Expected: `ImportError: cannot import name 'geo'`.

- [ ] **Step 3: Implement** — create `apps/accounts/ua.py`:

```python
"""Browser / OS / device-type labels from a User-Agent string.

Reported, not verified: a client can send any User-Agent. Small on purpose
(no dependency); anything unrecognised is "Other" / "unknown".
"""
import re

# Order matters: Edge, Opera and Samsung Internet also say "Chrome".
_BROWSERS = [(name, re.compile(p)) for name, p in (
    ('Edge', r'Edg(?:e|A|iOS)?/'),
    ('Opera', r'OPR/|Opera'),
    ('Samsung Internet', r'SamsungBrowser/'),
    ('Firefox', r'Firefox/|FxiOS/'),
    ('Chrome', r'Chrome/|CriOS/'),
    ('Safari', r'Version/[\d.]+.*Safari/'),
)]
# Order matters: iPhone UAs say "like Mac OS X", Android UAs say "Linux".
_OSES = [(name, re.compile(p)) for name, p in (
    ('iPadOS', r'iPad'),
    ('iOS', r'iPhone|iPod'),
    ('Android', r'Android'),
    ('ChromeOS', r'CrOS'),
    ('Windows', r'Windows'),
    ('macOS', r'Macintosh|Mac OS X'),
    ('Linux', r'Linux'),
)]
_DESKTOP = {'Windows', 'macOS', 'Linux', 'ChromeOS'}


def _first(table, text):
    return next((name for name, rx in table if rx.search(text)), 'Other')


def parse(user_agent):
    text = user_agent or ''
    browser = _first(_BROWSERS, text)
    os_name = _first(_OSES, text)
    if os_name == 'iPadOS' or 'Tablet' in text or (os_name == 'Android' and 'Mobile' not in text):
        device_type = 'tablet'
    elif os_name == 'iOS' or 'Mobi' in text:
        device_type = 'mobile'
    elif os_name in _DESKTOP:
        device_type = 'desktop'
    else:
        device_type = 'unknown'
    return {'browser': browser, 'os': os_name, 'device_type': device_type}
```

Create `apps/accounts/geo.py`:

```python
"""Approximate location for a sign-in: country + city, nothing finer.

Offline-first: there is no lookup unless GEOIP_DB_PATH points at a local
GeoLite2-City database and the optional `geoip2` package is installed.
Private / loopback / CGNAT (Tailscale) addresses are the school network.
"""
import ipaddress
import logging
from functools import lru_cache

from django.conf import settings

logger = logging.getLogger(__name__)

SCHOOL_NETWORK = 'School network'
_CGNAT = ipaddress.ip_network('100.64.0.0/10')


def _is_local(addr):
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or (addr.version == 4 and addr in _CGNAT))


@lru_cache(maxsize=1)
def _reader():
    path = getattr(settings, 'GEOIP_DB_PATH', '')
    if not path:
        return None
    try:
        import geoip2.database
        return geoip2.database.Reader(path)
    except Exception:  # package missing or unreadable file: no location, never an error
        logger.warning('GeoIP database unavailable at GEOIP_DB_PATH; locations will be blank.')
        return None


def locate(ip):
    if not ip:
        return ('', '')
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ('', '')
    if _is_local(addr):
        return ('', SCHOOL_NETWORK)
    reader = _reader()
    if reader is None:
        return ('', '')
    try:
        rec = reader.city(str(addr))
        return ((rec.country.iso_code or '')[:2], (rec.city.name or '')[:100])
    except Exception:
        return ('', '')
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_net_labels.py -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/ua.py apps/accounts/geo.py tests/test_session_net_labels.py
git commit -m "feat(security): user-agent labels and optional offline geolocation for sign-ins

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Models, migration and the `security.sessions` policy

**Files:**
- Modify: `apps/accounts/models.py` (append after `Device`; add fields to `Device`), `apps/core/runtime_config.py`
- Create (generated): `apps/accounts/migrations/0008_login_sessions.py`
- Test: `tests/test_session_core.py`

**Interfaces:**
- Produces:
  - `LoginSession` with constants `STATUS_ACTIVE='active'`, `STATUS_REVOKED='revoked'`, `STATUS_EXPIRED='expired'`, `STATUS_LOGGED_OUT='logged_out'`, and reason constants `REASON_ADMIN='admin'`, `REASON_ADMIN_ALL='admin_all'`, `REASON_DEVICE='device_deactivated'`, `REASON_LIMIT='concurrent_limit'`, `REASON_LOGOUT='user_logout'`, `REASON_OTHER_DEVICES='user_other_devices'`, `REASON_PASSWORD='password_change'`, `REASON_SUSPEND='suspend'`. Related names: `user.login_sessions`, `device.login_sessions`.
  - `LoginAttempt` with `REASON_BAD_CREDENTIALS='bad_credentials'`, `REASON_LOCKED='locked'`, `REASON_INACTIVE='inactive'`, `REASON_MFA_FAILED='mfa_failed'`; `LoginAttemptImmutable` exception.
  - `Device` new fields: `fingerprint_hash`, `is_trusted`, `first_seen_at`, `last_seen_at`, `deactivated_at`, `deactivated_by`, `deactivate_reason`.
  - `runtime_config.sessions() -> dict` with keys `limit_<role>` for the 7 roles, `idle_timeout_hours`, `max_lifetime_days`, `new_device_stepup`, `suspicious_alerts`.

Spec deviation, on purpose: the spec listed a `mfa_required` attempt reason. A correct password that is waiting for an MFA code is not a failure, so nothing is recorded at the challenge step. The verify step records success or `mfa_failed`.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_core.py`:

```python
"""Login sessions: models, policy and the apps.accounts.sessions service."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.accounts.models import LoginAttempt, LoginAttemptImmutable, LoginSession
from apps.core import runtime_config

User = get_user_model()
PW = 'Passw0rd!23'


@pytest.fixture
def user(db):
    return User.objects.create_user(email='s@passmark.test', password=PW,
                                    first_name='S', last_name='T', role='student')


@pytest.mark.django_db
class TestModels:
    def test_login_attempt_is_insert_only(self):
        a = LoginAttempt.objects.create(email_hash='x' * 64, success=False,
                                        failure_reason=LoginAttempt.REASON_BAD_CREDENTIALS)
        with pytest.raises(LoginAttemptImmutable):
            a.save()
        with pytest.raises(LoginAttemptImmutable):
            a.delete()

    def test_login_session_defaults(self, user):
        s = LoginSession.objects.create(user=user, expires_at=timezone.now() + timedelta(days=1))
        assert s.status == LoginSession.STATUS_ACTIVE
        assert s.refresh_jtis == [] and s.device is None and not s.is_new_device


class TestPolicy:
    def test_defaults(self):
        cfg = runtime_config.sessions()
        assert (cfg['limit_guest'], cfg['limit_student'], cfg['limit_parent'], cfg['limit_auditor'],
                cfg['limit_teacher'], cfg['limit_admin'], cfg['limit_superadmin']) == (1, 3, 3, 3, 5, 3, 2)
        assert cfg['idle_timeout_hours'] == 168 and cfg['max_lifetime_days'] == 30
        assert cfg['new_device_stepup'] is True and cfg['suspicious_alerts'] is True

    def test_validation_bounds(self):
        with pytest.raises(ValidationError):
            runtime_config.validate('sessions', {'limit_student': 99})
        with pytest.raises(ValidationError):
            runtime_config.validate('sessions', {'idle_timeout_hours': 0})
        assert runtime_config.validate('sessions', {'limit_student': 0}) == {'limit_student': 0}
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_core.py -q`
Expected: `ImportError: cannot import name 'LoginAttempt'`.

- [ ] **Step 3: Add the `Device` fields** — in `apps/accounts/models.py` inside `class Device`, after `is_active = models.BooleanField(default=True)`:

```python
    # Sign-in device (apps.accounts.sessions): HMAC of the browser's random
    # `al-device-id`, never the raw value. Blank for offline-sync-only rows.
    fingerprint_hash = models.CharField(max_length=64, blank=True, db_index=True)
    is_trusted = models.BooleanField(default=True)
    first_seen_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivated_by = models.ForeignKey(
        'User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    deactivate_reason = models.CharField(max_length=500, blank=True)
```

- [ ] **Step 4: Add the new models** — in `apps/accounts/models.py`, directly after `class Device` (before `class AuditLogImmutable`):

```python
class LoginSession(models.Model):
    """One sign-in. Its id is the `sid` claim in that sign-in's JWTs, so
    ending the row ends the tokens (apps.accounts.sessions)."""
    STATUS_ACTIVE = 'active'
    STATUS_REVOKED = 'revoked'
    STATUS_EXPIRED = 'expired'
    STATUS_LOGGED_OUT = 'logged_out'
    STATUS_CHOICES = [
        (STATUS_ACTIVE, _('Active')),
        (STATUS_REVOKED, _('Revoked')),
        (STATUS_EXPIRED, _('Expired')),
        (STATUS_LOGGED_OUT, _('Signed out')),
    ]
    REASON_ADMIN = 'admin'
    REASON_ADMIN_ALL = 'admin_all'
    REASON_DEVICE = 'device_deactivated'
    REASON_LIMIT = 'concurrent_limit'
    REASON_LOGOUT = 'user_logout'
    REASON_OTHER_DEVICES = 'user_other_devices'
    REASON_PASSWORD = 'password_change'
    REASON_SUSPEND = 'suspend'
    REASON_CHOICES = [
        (REASON_ADMIN, _('Revoked by an administrator')),
        (REASON_ADMIN_ALL, _('Signed out everywhere by an administrator')),
        (REASON_DEVICE, _('Device deactivated')),
        (REASON_LIMIT, _('Too many active sessions')),
        (REASON_LOGOUT, _('Signed out')),
        (REASON_OTHER_DEVICES, _('Signed out from another device')),
        (REASON_PASSWORD, _('Password changed')),
        (REASON_SUSPEND, _('Account suspended')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='login_sessions')
    device = models.ForeignKey(Device, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='login_sessions')
    user_agent = models.CharField(max_length=500, blank=True)
    browser = models.CharField(max_length=40, blank=True)
    os = models.CharField(max_length=40, blank=True)
    device_type = models.CharField(max_length=20, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    geo_country = models.CharField(max_length=2, blank=True)
    geo_city = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_activity_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    revoke_reason = models.CharField(max_length=30, choices=REASON_CHOICES, blank=True)
    revoke_note = models.CharField(max_length=500, blank=True)
    is_new_device = models.BooleanField(default=False)
    mfa_used = models.BooleanField(default=False)
    # Server-only: jtis of this session's refresh tokens, so a revoke blacklists
    # exactly those. Never serialise.
    refresh_jtis = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = 'login_sessions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'status']),
            models.Index(fields=['ip_address']),
        ]

    def __str__(self):
        return f'{self.user} · {self.browser or "?"} · {self.status}'


class LoginAttemptImmutable(Exception):
    """Raised on any attempt to edit or delete a LoginAttempt row."""


class LoginAttempt(models.Model):
    """Insert-only record of one sign-in attempt. The typed email is kept
    only as an HMAC so unknown addresses are not stored as PII. The retention
    purge (sessions.purge_old_records) is the only bulk deletion."""
    REASON_BAD_CREDENTIALS = 'bad_credentials'
    REASON_LOCKED = 'locked'
    REASON_INACTIVE = 'inactive'
    REASON_MFA_FAILED = 'mfa_failed'
    REASON_CHOICES = [
        (REASON_BAD_CREDENTIALS, _('Wrong email or password')),
        (REASON_LOCKED, _('Account locked')),
        (REASON_INACTIVE, _('Account inactive')),
        (REASON_MFA_FAILED, _('Wrong verification code')),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='login_attempts')
    email_hash = models.CharField(max_length=64, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True)
    success = models.BooleanField()
    failure_reason = models.CharField(max_length=20, choices=REASON_CHOICES, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = 'login_attempts'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['ip_address', 'created_at'])]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise LoginAttemptImmutable('Login attempts are insert-only.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise LoginAttemptImmutable('Login attempts are insert-only.')
```

(`uuid`, `timezone` and `_` are already imported at the top of `models.py`; confirm with `grep -n "^import uuid\|^from django.utils import timezone\|gettext_lazy" apps/accounts/models.py`.)

- [ ] **Step 5: Add the policy section** — in `apps/core/runtime_config.py`, after `_livestream_defaults()`:

```python
_SESSION_LIMIT_DEFAULTS = {'guest': 1, 'student': 3, 'parent': 3, 'auditor': 3,
                           'teacher': 5, 'admin': 3, 'superadmin': 2}


def _session_defaults():
    values = {f'limit_{role}': n for role, n in _SESSION_LIMIT_DEFAULTS.items()}
    values.update(idle_timeout_hours=168, max_lifetime_days=30,
                  new_device_stepup=True, suspicious_alerts=True)
    return values
```

Add to `SECTIONS` (after `'livestreams'`):

```python
    'sessions': {
        'key': 'security.sessions',
        'description': 'Sign-in session limits, expiry and new-device policy (Security settings).',
        'defaults': _session_defaults,
        'fields': {
            **{f'limit_{role}': _number(int, 0, 50) for role in _SESSION_LIMIT_DEFAULTS},
            'idle_timeout_hours': _number(int, 1, 720),
            'max_lifetime_days': _number(int, 1, 90),
            'new_device_stepup': _boolean,
            'suspicious_alerts': _boolean,
        },
    },
```

Add to the read helpers (after `def livestreams()`):

```python
def sessions():
    return get('sessions')
```

This also exposes `GET/PUT /api/v1/security/services/sessions/` (superadmin-only, validated, hash-chain audited) through the existing `ServiceSettingsView`. Slice D builds its UI on that.

- [ ] **Step 6: Generate the migration**

Run: `venv/Scripts/python.exe manage.py makemigrations accounts --name login_sessions`
Expected: `apps/accounts/migrations/0008_login_sessions.py` with `CreateModel` LoginSession, `CreateModel` LoginAttempt, and 7 `AddField` on device. Then `venv/Scripts/python.exe manage.py makemigrations --check --dry-run` → `No changes detected`.

- [ ] **Step 7: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_core.py tests/test_service_settings.py -q`
Expected: all PASS.

- [ ] **Step 8: Commit**

```bash
git add apps/accounts/models.py apps/accounts/migrations/0008_login_sessions.py apps/core/runtime_config.py tests/test_session_core.py
git commit -m "feat(security): LoginSession, insert-only LoginAttempt, sign-in device fields, session policy

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: The session service (`apps/accounts/sessions.py`)

**Files:**
- Create: `apps/accounts/sessions.py`
- Test: `tests/test_session_core.py` (append)

**Interfaces:**
- Consumes: `net.client_ip`, `ua.parse`, `geo.locate` (Tasks 1–2); models and `runtime_config.sessions()` (Task 3); `audit_chain.record_admin_action(actor, action, resource_type, resource_id='', *, reason='', extra=None, request=None)`.
- Produces (all later tasks rely on these exact names):
  - `SID_CLAIM = 'sid'`, `CACHE_PREFIX = 'al:sess:'`, `TOUCH_PREFIX = 'al:sess-touch:'`
  - `class StepUpRequired(Exception)`
  - `hash_device_token(token) -> str` ('' for junk), `hash_email(email) -> str`
  - `policy() -> dict`, `limit_for(user) -> int`
  - `session_group(sid) -> str` (`'session.<sid>'`)
  - `record_attempt(request, *, email, user=None, success, reason='') -> LoginAttempt`
  - `open_session(user, request, *, mfa_used=False, device_hash='') -> (RefreshToken, LoginSession)` — raises `StepUpRequired`
  - `is_active(sid) -> bool`, `touch(sid) -> bool`, `record_rotation(sid, jti) -> None`
  - `revoke(actor, session, *, reason, note='', request=None, audit=True) -> bool`
  - `revoke_all_for_user(actor, user, *, reason, note='', request=None, keep_sid=None, audit=True) -> int`
  - `deactivate_device(actor, device, *, note, request=None) -> int`
  - `logout(sid) -> bool`
  - `purge_old_records(now=None) -> dict`

Design notes for the implementer:
- `open_session` resets `failed_login_attempts`/`locked_until` and writes the success `LoginAttempt`, so the three login paths don't each repeat that.
- No `device_token` (API clients, old pages) means **unidentified**: `device=None`, `is_new_device=False`. This avoids spamming "new device" alerts for clients that can't say.
- With rotation + `BLACKLIST_AFTER_ROTATION`, only the newest jti is ever live, so `refresh_jtis` keeps the last 5.
- `is_active` caches `'active'`/`'dead'` for `SESSION_STATE_CACHE_SECONDS`. Ending a session writes `'dead'` immediately; the DB is the source of truth when the cache is empty.

- [ ] **Step 1: Append the failing tests** to `tests/test_session_core.py`:

```python
from django.core.cache import cache
from django.test import RequestFactory
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import sessions
from apps.accounts.models import AuditLog, Device, UserMFA

ANDROID = ('Mozilla/5.0 (Linux; Android 13; SM-A135F) AppleWebKit/537.36 '
           '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36')
rf = RequestFactory()


def make_req(ip='192.168.1.20'):
    return rf.post('/api/v1/auth/login/', HTTP_USER_AGENT=ANDROID, REMOTE_ADDR=ip)


def open_(user, device='d1', **kw):
    return sessions.open_session(user, make_req(), device_hash=sessions.hash_device_token(device), **kw)


@pytest.fixture
def admin(db):
    return User.objects.create_user(email='a@passmark.test', password=PW,
                                    first_name='A', last_name='D', role='superadmin')


def with_policy(monkeypatch, **overrides):
    base = runtime_config.sessions()
    monkeypatch.setattr(sessions, 'policy', lambda: {**base, **overrides})


@pytest.mark.django_db
class TestOpenSession:
    def test_creates_row_and_sid_claim(self, user):
        refresh, s = open_(user)
        assert refresh[sessions.SID_CLAIM] == str(s.id)
        assert refresh.access_token[sessions.SID_CLAIM] == str(s.id)
        assert (s.browser, s.os, s.device_type) == ('Chrome', 'Android', 'mobile')
        assert s.ip_address == '192.168.1.20' and s.geo_city == 'School network'
        assert s.refresh_jtis == [refresh['jti']]
        assert s.is_new_device is True
        assert s.device.fingerprint_hash == sessions.hash_device_token('d1')
        assert s.expires_at > timezone.now() + timedelta(days=29)
        assert LoginAttempt.objects.filter(user=user, success=True).count() == 1

    def test_same_device_is_not_new(self, user):
        open_(user)
        _, s2 = open_(user)
        assert s2.is_new_device is False
        assert Device.objects.filter(user=user).count() == 1

    def test_no_device_token_is_unidentified_not_new(self, user):
        _, s = sessions.open_session(user, make_req(), device_hash='')
        assert s.device is None and s.is_new_device is False

    def test_success_resets_failure_counter(self, user):
        user.failed_login_attempts = 3
        user.save(update_fields=['failed_login_attempts'])
        open_(user)
        user.refresh_from_db()
        assert user.failed_login_attempts == 0


class TestHashing:
    def test_hash_device_token_rejects_junk(self):
        for junk in (None, 123, {'a': 1}, ['x'], '', '   ', 'x' * 201):
            assert sessions.hash_device_token(junk) == ''
        h = sessions.hash_device_token('abc')
        assert h == sessions.hash_device_token('abc') and len(h) == 64 and 'abc' not in h

    def test_hash_email_is_case_insensitive_and_opaque(self):
        assert sessions.hash_email('A@X.test') == sessions.hash_email(' a@x.test ')
        assert 'x.test' not in sessions.hash_email('a@x.test')


@pytest.mark.django_db
class TestLimits:
    def test_evicts_least_recently_active(self, user, monkeypatch):
        with_policy(monkeypatch, limit_student=2)
        _, a = open_(user, 'a')
        _, b = open_(user, 'b')
        LoginSession.objects.filter(pk=b.pk).update(last_activity_at=timezone.now() - timedelta(hours=2))
        _, c = open_(user, 'c')
        states = dict(LoginSession.objects.values_list('id', 'status'))
        assert states[a.id] == 'active' and states[c.id] == 'active'
        assert states[b.id] == 'revoked'
        assert LoginSession.objects.get(pk=b.pk).revoke_reason == LoginSession.REASON_LIMIT
        assert not sessions.is_active(b.id)

    def test_zero_is_unlimited(self, user, monkeypatch):
        with_policy(monkeypatch, limit_student=0)
        for d in 'abcdef':
            open_(user, d)
        assert LoginSession.objects.filter(user=user, status='active').count() == 6


@pytest.mark.django_db
class TestStateAndRevoke:
    def test_is_active_garbage(self):
        assert sessions.is_active(None) is False
        assert sessions.is_active('not-a-uuid') is False
        assert sessions.is_active(str(uuid.uuid4())) is False

    def test_revoke_survives_cache_flush(self, user):
        _, s = open_(user)
        assert sessions.is_active(s.id)
        assert sessions.revoke(None, s, reason=LoginSession.REASON_ADMIN, audit=False) is True
        assert not sessions.is_active(s.id)
        cache.clear()
        assert not sessions.is_active(s.id)

    def test_revoke_twice_is_a_no_op(self, user):
        _, s = open_(user)
        sessions.revoke(None, s, reason='admin', audit=False)
        assert sessions.revoke(None, s, reason='admin', audit=False) is False

    def test_revoke_blacklists_refresh(self, user):
        refresh, s = open_(user)
        sessions.revoke(None, s, reason='admin', audit=False)
        with pytest.raises(TokenError):
            RefreshToken(str(refresh))

    def test_revoke_writes_chained_audit_row(self, user, admin):
        _, s = open_(user)
        sessions.revoke(admin, s, reason=LoginSession.REASON_ADMIN, note='lost phone')
        log = AuditLog.objects.get(action='SESSION_REVOKED')
        assert log.request_data['reason'] == 'lost phone'
        assert log.request_data['actor']['id'] == str(admin.id)
        assert log.request_data['target_user'] == str(user.id)
        assert log.chain_seq and log.integrity_hash
        s.refresh_from_db()
        assert s.revoked_by == admin and s.revoke_note == 'lost phone'

    def test_idle_expiry(self, user):
        _, s = open_(user)
        LoginSession.objects.filter(pk=s.pk).update(last_activity_at=timezone.now() - timedelta(hours=169))
        cache.delete(sessions.CACHE_PREFIX + str(s.id))
        assert not sessions.is_active(s.id)
        s.refresh_from_db()
        assert s.status == LoginSession.STATUS_EXPIRED

    def test_absolute_expiry(self, user):
        _, s = open_(user)
        LoginSession.objects.filter(pk=s.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        cache.delete(sessions.CACHE_PREFIX + str(s.id))
        assert not sessions.is_active(s.id)

    def test_touch_is_throttled(self, user):
        _, s = open_(user)
        cache.delete(sessions.TOUCH_PREFIX + str(s.id))
        assert sessions.touch(s.id) is True
        assert sessions.touch(s.id) is False

    def test_record_rotation_keeps_last_five(self, user):
        refresh, s = open_(user)
        for i in range(6):
            sessions.record_rotation(s.id, f'j{i}')
        s.refresh_from_db()
        assert s.refresh_jtis == ['j1', 'j2', 'j3', 'j4', 'j5']

    def test_logout(self, user):
        _, s = open_(user)
        assert sessions.logout(s.id) is True
        s.refresh_from_db()
        assert s.status == LoginSession.STATUS_LOGGED_OUT and s.revoke_reason == LoginSession.REASON_LOGOUT
        assert not sessions.is_active(s.id)

    def test_revoke_pushes_socket_close(self, user, monkeypatch):
        sent = []

        class _Layer:
            async def group_send(self, group, message):
                sent.append((group, message))

        monkeypatch.setattr('channels.layers.get_channel_layer', lambda *a, **k: _Layer())
        _, s = open_(user)
        sessions.revoke(None, s, reason='admin', audit=False)
        assert sent == [(f'session.{s.id}', {'type': 'session.revoked'})]


@pytest.mark.django_db
class TestRevokeAllAndDevices:
    def test_revoke_all_keeps_one_and_kills_legacy(self, user):
        legacy = RefreshToken.for_user(user)          # sid-less, issued before this feature
        r1, s1 = open_(user, 'a')
        r2, s2 = open_(user, 'b')
        n = sessions.revoke_all_for_user(None, user, reason=LoginSession.REASON_OTHER_DEVICES,
                                         keep_sid=s2.id, audit=False)
        assert n == 1
        assert not sessions.is_active(s1.id) and sessions.is_active(s2.id)
        RefreshToken(str(r2))                         # still valid
        for dead in (r1, legacy):
            with pytest.raises(TokenError):
                RefreshToken(str(dead))

    def test_revoke_all_audits_once(self, user, admin):
        open_(user, 'a')
        open_(user, 'b')
        assert sessions.revoke_all_for_user(admin, user, reason=LoginSession.REASON_ADMIN_ALL,
                                            note='compromised') == 2
        log = AuditLog.objects.get(action='SESSIONS_REVOKED_ALL')
        assert log.request_data['sessions_revoked'] == 2 and log.request_data['reason'] == 'compromised'

    def test_deactivate_device_then_login_is_new_again(self, user, admin):
        _, s = open_(user, 'd1')
        device = s.device
        assert sessions.deactivate_device(admin, device, note='stolen') == 1
        device.refresh_from_db()
        assert device.deactivated_at and not device.is_trusted and device.deactivated_by == admin
        s.refresh_from_db()
        assert s.status == 'revoked' and s.revoke_reason == LoginSession.REASON_DEVICE
        assert AuditLog.objects.filter(action='DEVICE_DEACTIVATED').count() == 1
        _, s2 = open_(user, 'd1')
        device.refresh_from_db()
        assert s2.is_new_device is True and s2.device_id == device.id and device.deactivated_at is None


@pytest.mark.django_db
class TestStepUp:
    def _mfa(self, user):
        UserMFA.objects.create(user=user, is_enabled=True, secret_enc=b'x')

    def test_new_device_without_mfa_refused_for_mfa_user(self, user):
        self._mfa(user)
        with pytest.raises(sessions.StepUpRequired):
            open_(user, 'new', mfa_used=False)
        assert not LoginSession.objects.exists() and not Device.objects.exists()

    def test_with_mfa_is_fine(self, user):
        self._mfa(user)
        _, s = open_(user, 'new', mfa_used=True)
        assert s.mfa_used is True

    def test_toggle_off(self, user, monkeypatch):
        self._mfa(user)
        with_policy(monkeypatch, new_device_stepup=False)
        open_(user, 'new', mfa_used=False)


@pytest.mark.django_db
class TestPurge:
    def test_purges_old_attempts_and_ended_sessions_and_expires_stale(self, user, settings):
        settings.LOGIN_ATTEMPT_RETENTION_DAYS = 10
        old = timezone.now() - timedelta(days=11)
        LoginAttempt.objects.create(email_hash='x' * 64, success=False, created_at=old)
        _, ended = open_(user, 'a')
        sessions.logout(ended.id)
        LoginSession.objects.filter(pk=ended.pk).update(created_at=old)
        _, stale = open_(user, 'b')
        LoginSession.objects.filter(pk=stale.pk).update(last_activity_at=timezone.now() - timedelta(hours=200))
        out = sessions.purge_old_records()
        assert out == {'attempts': 1, 'sessions': 1, 'expired': 1}
        assert LoginSession.objects.get(pk=stale.pk).status == 'expired'
```

Also add `import uuid` at the top of the test module.

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_core.py -q`
Expected: `ImportError: cannot import name 'sessions' from 'apps.accounts'`.

- [ ] **Step 3: Implement** — create `apps/accounts/sessions.py`:

```python
"""Login sessions — the one place that opens, checks, touches and ends them.

Every sign-in (password, MFA verify, register, legacy-token migration) goes
through open_session(), which creates a LoginSession and puts its id in the
JWTs as the `sid` claim. SessionJWTAuthentication, the refresh/logout views
and the Channels JWT middleware call is_active(sid), so ending a row here
stops its access token, refresh token and sockets on the next request.

Never log or return token strings, device-ID hashes or email hashes.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core import runtime_config

from . import geo, ua
from .audit_chain import record_admin_action
from .models import Device, LoginAttempt, LoginSession
from .net import client_ip

logger = logging.getLogger(__name__)

SID_CLAIM = 'sid'
CACHE_PREFIX = 'al:sess:'
TOUCH_PREFIX = 'al:sess-touch:'
TOUCH_INTERVAL = 60
_ACTIVE, _DEAD = 'active', 'dead'
_SALT = 'passmark.accounts.sessions'
_MAX_JTIS = 5
_MAX_DEVICE_TOKEN = 200


class StepUpRequired(Exception):
    """A new device must pass MFA before a session can be opened."""


# ── Hashing & policy ────────────────────────────────────────────────────────

def hash_device_token(token):
    if not isinstance(token, str):
        return ''
    token = token.strip()
    if not token or len(token) > _MAX_DEVICE_TOKEN:
        return ''
    return salted_hmac(_SALT + '.device', token, algorithm='sha256').hexdigest()


def hash_email(email):
    value = (email if isinstance(email, str) else '').strip().lower()
    return salted_hmac(_SALT + '.email', value, algorithm='sha256').hexdigest()


def policy():
    return runtime_config.sessions()


def limit_for(user):
    return int(policy().get(f'limit_{user.role}', 0) or 0)


def session_group(sid):
    return f'session.{sid}'


def _ttl():
    return int(getattr(settings, 'SESSION_STATE_CACHE_SECONDS', 60))


def _user_agent(request):
    return (request.META.get('HTTP_USER_AGENT', '') if request is not None else '')[:500]


def _is_stale(session, now, pol):
    idle = timedelta(hours=int(pol['idle_timeout_hours']))
    return now >= session.expires_at or now - session.last_activity_at >= idle


# ── Attempts ────────────────────────────────────────────────────────────────

def record_attempt(request, *, email, user=None, success, reason=''):
    return LoginAttempt.objects.create(
        user=user, email_hash=hash_email(email), ip_address=client_ip(request),
        user_agent=_user_agent(request), success=success, failure_reason=reason)


# ── Opening ─────────────────────────────────────────────────────────────────

def _resolve_device(user, device_hash, labels, ip, user_agent, now):
    """(device, is_new). No hash = unidentified: (None, False)."""
    if not device_hash:
        return None, False
    device = Device.objects.filter(user=user, fingerprint_hash=device_hash).first()
    if device and device.deactivated_at is None:
        Device.objects.filter(pk=device.pk).update(last_seen_at=now, ip_address=ip, user_agent=user_agent)
        return device, False
    if device:   # deactivated earlier: it comes back as a new, untrusted-until-seen device
        device.deactivated_at = None
        device.deactivated_by = None
        device.deactivate_reason = ''
        device.is_trusted = True
        device.first_seen_at = now
        device.last_seen_at = now
        device.ip_address = ip
        device.user_agent = user_agent
        device.save()
        return device, True
    device = Device.objects.create(
        user=user, device_id='web:' + device_hash[:16],
        device_name=f"{labels['browser']} · {labels['os']}"[:255],
        device_type=labels['device_type'], platform='web', ip_address=ip,
        user_agent=user_agent, fingerprint_hash=device_hash,
        first_seen_at=now, last_seen_at=now)
    return device, True


def _enforce_limit(user, keep, now, pol):
    limit = int(pol.get(f'limit_{user.role}', 0) or 0)
    others = (LoginSession.objects.select_for_update()
              .filter(user=user, status=LoginSession.STATUS_ACTIVE)
              .exclude(pk=keep.pk).order_by('-last_activity_at'))
    live = []
    for s in others:
        if _is_stale(s, now, pol):
            _end(s, LoginSession.STATUS_EXPIRED, now=now)
        else:
            live.append(s)
    if limit <= 0:
        return
    for s in live[limit - 1:]:
        _end(s, LoginSession.STATUS_REVOKED, reason=LoginSession.REASON_LIMIT, now=now)


def open_session(user, request, *, mfa_used=False, device_hash=''):
    now = timezone.now()
    pol = policy()
    user_agent = _user_agent(request)
    labels = ua.parse(user_agent)
    ip = client_ip(request)
    country, city = geo.locate(ip)
    with transaction.atomic():
        device, is_new = _resolve_device(user, device_hash, labels, ip, user_agent, now)
        mfa = getattr(user, 'mfa', None)
        if (is_new and not mfa_used and pol['new_device_stepup']
                and mfa is not None and mfa.is_enabled):
            raise StepUpRequired()
        session = LoginSession.objects.create(
            user=user, device=device, user_agent=user_agent, ip_address=ip,
            geo_country=country, geo_city=city, created_at=now, last_activity_at=now,
            expires_at=now + timedelta(days=int(pol['max_lifetime_days'])),
            is_new_device=is_new, mfa_used=mfa_used, **labels)
        _enforce_limit(user, session, now, pol)
        refresh = RefreshToken.for_user(user)
        refresh[SID_CLAIM] = str(session.id)
        session.refresh_jtis = [refresh['jti']]
        session.save(update_fields=['refresh_jtis'])
        if user.failed_login_attempts or user.locked_until:
            user.failed_login_attempts = 0
            user.locked_until = None
            user.save(update_fields=['failed_login_attempts', 'locked_until'])
        record_attempt(request, email=user.email, user=user, success=True)
    cache.set(CACHE_PREFIX + str(session.id), _ACTIVE, _ttl())
    return refresh, session


# ── Checking ────────────────────────────────────────────────────────────────

def is_active(sid):
    if not sid:
        return False
    key = CACHE_PREFIX + str(sid)
    state = cache.get(key)
    if state is not None:
        return state == _ACTIVE
    try:
        session = LoginSession.objects.get(pk=sid)
    except (LoginSession.DoesNotExist, ValidationError, ValueError):
        cache.set(key, _DEAD, _ttl())
        return False
    if session.status == LoginSession.STATUS_ACTIVE and _is_stale(session, timezone.now(), policy()):
        _end(session, LoginSession.STATUS_EXPIRED)
        session.status = LoginSession.STATUS_EXPIRED
    ok = session.status == LoginSession.STATUS_ACTIVE
    cache.set(key, _ACTIVE if ok else _DEAD, _ttl())
    return ok


def touch(sid):
    """Bump last_activity_at, at most once a minute per session."""
    if not sid or not cache.add(TOUCH_PREFIX + str(sid), 1, TOUCH_INTERVAL):
        return False
    LoginSession.objects.filter(pk=sid, status=LoginSession.STATUS_ACTIVE).update(
        last_activity_at=timezone.now())
    return True


def record_rotation(sid, jti):
    with transaction.atomic():
        session = LoginSession.objects.select_for_update().filter(pk=sid).first()
        if session is None:
            return
        session.refresh_jtis = (list(session.refresh_jtis or []) + [jti])[-_MAX_JTIS:]
        session.save(update_fields=['refresh_jtis'])


# ── Ending ──────────────────────────────────────────────────────────────────

def _blacklist(jtis=None, user=None, exclude_jtis=()):
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    qs = OutstandingToken.objects.filter(blacklistedtoken__isnull=True)
    qs = qs.filter(jti__in=jtis) if jtis is not None else qs.filter(user=user)
    if exclude_jtis:
        qs = qs.exclude(jti__in=list(exclude_jtis))
    for token in qs:
        BlacklistedToken.objects.get_or_create(token=token)


def _close_sockets(sid):
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(session_group(sid), {'type': 'session.revoked'})
    except Exception:  # sockets are best-effort; the next connect is still refused
        logger.debug('session socket close failed', exc_info=True)


def _end(session, status, *, reason='', note='', actor=None, now=None):
    """Move an active session to `status`. Returns False if it was already ended."""
    now = now or timezone.now()
    changed = LoginSession.objects.filter(pk=session.pk, status=LoginSession.STATUS_ACTIVE).update(
        status=status, revoked_at=now, revoke_reason=reason, revoke_note=(note or '')[:500],
        revoked_by=actor if getattr(actor, 'pk', None) else None)
    cache.set(CACHE_PREFIX + str(session.pk), _DEAD, _ttl())
    if not changed:
        return False
    jtis = LoginSession.objects.filter(pk=session.pk).values_list('refresh_jtis', flat=True).first()
    _blacklist(jtis=list(jtis or []))
    _close_sockets(session.pk)
    return True


def revoke(actor, session, *, reason, note='', request=None, audit=True):
    ended = _end(session, LoginSession.STATUS_REVOKED, reason=reason, note=note, actor=actor)
    if ended and audit:
        record_admin_action(actor, 'SESSION_REVOKED', 'login_session', session.pk, reason=note,
                            request=request,
                            extra={'target_user': str(session.user_id), 'revoke_reason': reason})
    return ended


def revoke_all_for_user(actor, user, *, reason, note='', request=None, keep_sid=None, audit=True):
    keep_jtis = []
    qs = LoginSession.objects.filter(user=user, status=LoginSession.STATUS_ACTIVE)
    if keep_sid:
        keep_jtis = list(LoginSession.objects.filter(pk=keep_sid)
                         .values_list('refresh_jtis', flat=True).first() or [])
        qs = qs.exclude(pk=keep_sid)
    n = sum(1 for s in list(qs) if _end(s, LoginSession.STATUS_REVOKED, reason=reason,
                                         note=note, actor=actor))
    # also kills tokens minted before sessions existed (no sid, no LoginSession row)
    _blacklist(user=user, exclude_jtis=keep_jtis)
    if audit:
        record_admin_action(actor, 'SESSIONS_REVOKED_ALL', 'user', user.pk, reason=note,
                            request=request,
                            extra={'sessions_revoked': n, 'revoke_reason': reason})
    return n


def deactivate_device(actor, device, *, note, request=None):
    now = timezone.now()
    Device.objects.filter(pk=device.pk).update(
        deactivated_at=now, is_trusted=False, deactivate_reason=(note or '')[:500],
        deactivated_by=actor if getattr(actor, 'pk', None) else None)
    n = sum(1 for s in list(device.login_sessions.filter(status=LoginSession.STATUS_ACTIVE))
            if _end(s, LoginSession.STATUS_REVOKED, reason=LoginSession.REASON_DEVICE,
                    note=note, actor=actor, now=now))
    record_admin_action(actor, 'DEVICE_DEACTIVATED', 'device', device.pk, reason=note,
                        request=request,
                        extra={'target_user': str(device.user_id), 'sessions_revoked': n})
    return n


def logout(sid):
    session = LoginSession.objects.filter(pk=sid).first() if sid else None
    if session is None:
        return False
    return _end(session, LoginSession.STATUS_LOGGED_OUT, reason=LoginSession.REASON_LOGOUT)


# ── Housekeeping ────────────────────────────────────────────────────────────

def purge_old_records(now=None):
    """Expire idle/over-age sessions, then drop attempts and ended sessions
    older than LOGIN_ATTEMPT_RETENTION_DAYS. Queryset deletes on purpose:
    this is the only path allowed to remove LoginAttempt rows."""
    now = now or timezone.now()
    pol = policy()
    idle_cutoff = now - timedelta(hours=int(pol['idle_timeout_hours']))
    stale = LoginSession.objects.filter(status=LoginSession.STATUS_ACTIVE).filter(
        models_q(expires_at__lte=now) | models_q(last_activity_at__lte=idle_cutoff))
    expired = sum(1 for s in list(stale) if _end(s, LoginSession.STATUS_EXPIRED, now=now))
    cutoff = now - timedelta(days=int(getattr(settings, 'LOGIN_ATTEMPT_RETENTION_DAYS', 180)))
    attempts, _ = LoginAttempt.objects.filter(created_at__lt=cutoff).delete()
    ended, _ = (LoginSession.objects.filter(created_at__lt=cutoff)
                .exclude(status=LoginSession.STATUS_ACTIVE).delete())
    return {'attempts': attempts, 'sessions': ended, 'expired': expired}
```

Add `from django.db.models import Q as models_q` to the imports. `QuerySet.delete()` does not call `LoginAttempt.delete()`, so the purge works while single-row deletes still raise. The purge test expects `'expired': 1`: the `ended` session is logged out (not active) and `stale` is the only one past the idle cutoff.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_core.py -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/sessions.py tests/test_session_core.py
git commit -m "feat(security): session service - open, check, revoke, device deactivation, purge

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Enforce the session on every API request and WebSocket

**Files:**
- Modify: `apps/accounts/authentication.py`, `config/settings/base.py` (`DEFAULT_AUTHENTICATION_CLASSES`), `apps/accounts/channels_middleware.py`, `apps/chat/consumers.py` (`ChatConsumer`, `NotificationConsumer`)
- Create: `apps/accounts/consumers_mixin.py`
- Test: `tests/test_session_enforcement.py`

**Interfaces:**
- Consumes: `sessions.SID_CLAIM`, `sessions.is_active`, `sessions.touch`, `sessions.session_group`, `sessions.open_session`, `sessions.revoke`.
- Produces: `authentication.SessionEnded` (an `AuthenticationFailed`, 401; `error_type` renders as `'SessionEnded'` through `utils.exceptions`); `authentication.SessionJWTAuthentication`; the DRF request gets `login_session_id` (str or `None`). `channels_middleware.resolve_token(token) -> (user, sid)` (sync); `scope['login_session_id']`. `consumers_mixin.SessionBoundConsumerMixin` with `join_session_group()`, `leave_session_group()`, `session_revoked(event)` (closes with 4401).

Legacy rule: an access token **without** `sid` is accepted until its own `exp` (≤ 1 h). Only tokens minted before this deploy (or by tests calling `RefreshToken.for_user`) lack it. An access token **with** a `sid` that isn't active gets 401.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_enforcement.py`:

```python
"""A revoked or expired LoginSession stops its tokens and sockets."""
from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import sessions
from apps.accounts.models import LoginSession

User = get_user_model()
PW = 'Passw0rd!23'
ME = '/api/v1/users/me/'
rf = RequestFactory()


@pytest.fixture
def user(db):
    return User.objects.create_user(email='s@passmark.test', password=PW,
                                    first_name='S', last_name='T', role='student')


def open_(user):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR='192.168.1.20'),
                                 device_hash=sessions.hash_device_token('d1'))


def bearer(access):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
    return c


@pytest.mark.django_db
class TestHttp:
    def test_active_session_works(self, user):
        refresh, _ = open_(user)
        assert bearer(refresh.access_token).get(ME).status_code == 200

    def test_revoked_session_is_401_on_next_request(self, user):
        refresh, s = open_(user)
        c = bearer(refresh.access_token)
        assert c.get(ME).status_code == 200
        sessions.revoke(None, s, reason='admin', audit=False)
        r = c.get(ME)
        assert r.status_code == 401
        assert r.data['error_type'] == 'SessionEnded'

    def test_revoked_detected_after_cache_flush(self, user):
        refresh, s = open_(user)
        sessions.revoke(None, s, reason='admin', audit=False)
        cache.clear()
        assert bearer(refresh.access_token).get(ME).status_code == 401

    def test_idle_session_is_401(self, user):
        refresh, s = open_(user)
        LoginSession.objects.filter(pk=s.pk).update(last_activity_at=timezone.now() - timedelta(days=8))
        cache.delete(sessions.CACHE_PREFIX + str(s.id))
        assert bearer(refresh.access_token).get(ME).status_code == 401

    def test_legacy_sidless_access_token_still_works(self, user):
        assert bearer(RefreshToken.for_user(user).access_token).get(ME).status_code == 200

    def test_garbage_sid_is_401_not_500(self, user):
        rt = RefreshToken.for_user(user)
        rt[sessions.SID_CLAIM] = 'zzz'
        assert bearer(rt.access_token).get(ME).status_code == 401

    def test_request_touches_last_activity(self, user):
        refresh, s = open_(user)
        old = timezone.now() - timedelta(minutes=10)
        LoginSession.objects.filter(pk=s.pk).update(last_activity_at=old)
        cache.delete(sessions.TOUCH_PREFIX + str(s.id))
        bearer(refresh.access_token).get(ME)
        s.refresh_from_db()
        assert s.last_activity_at > old


@pytest.mark.django_db
class TestWebSocket:
    def test_resolve_token_returns_user_and_sid(self, user):
        from apps.accounts.channels_middleware import resolve_token
        refresh, s = open_(user)
        u, sid = resolve_token(str(refresh.access_token))
        assert u == user and sid == str(s.id)

    def test_resolve_token_rejects_revoked_session(self, user):
        from apps.accounts.channels_middleware import resolve_token
        refresh, s = open_(user)
        sessions.revoke(None, s, reason='admin', audit=False)
        u, sid = resolve_token(str(refresh.access_token))
        assert isinstance(u, AnonymousUser) and sid is None

    def test_resolve_token_garbage(self):
        from apps.accounts.channels_middleware import resolve_token
        u, sid = resolve_token('not-a-jwt')
        assert isinstance(u, AnonymousUser) and sid is None

    def test_revoked_event_closes_socket(self):
        from apps.accounts.consumers_mixin import SessionBoundConsumerMixin

        class _Dummy(SessionBoundConsumerMixin):
            closed = None

            async def close(self, code=None):
                self.closed = code

        d = _Dummy()
        async_to_sync(d.session_revoked)({'type': 'session.revoked'})
        assert d.closed == 4401

    def test_chat_consumers_are_session_bound(self):
        from apps.accounts.consumers_mixin import SessionBoundConsumerMixin
        from apps.chat.consumers import ChatConsumer, NotificationConsumer
        assert issubclass(ChatConsumer, SessionBoundConsumerMixin)
        assert issubclass(NotificationConsumer, SessionBoundConsumerMixin)
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_enforcement.py -q`
Expected: `test_revoked_session_is_401_on_next_request` FAILS (200 != 401); WebSocket tests fail with `ImportError` (`resolve_token`, `consumers_mixin`).

- [ ] **Step 3: Add the authentication class** — append to `apps/accounts/authentication.py` (add `from rest_framework_simplejwt.authentication import JWTAuthentication` to the imports):

```python
class SessionEnded(AuthenticationFailed):
    default_detail = _('Your session has ended. Please sign in again.')
    default_code = 'session_ended'


class SessionJWTAuthentication(JWTAuthentication):
    """JWTAuthentication + the LoginSession named by the token's `sid` claim
    must still be active (apps.accounts.sessions). Tokens without a `sid`
    were minted before sessions existed and live out their own `exp`."""

    def authenticate(self, request):
        from . import sessions
        result = super().authenticate(request)
        if result is None:
            return None
        user, token = result
        sid = token.get(sessions.SID_CLAIM)
        if sid is not None:
            if not sessions.is_active(sid):
                raise SessionEnded()
            sessions.touch(sid)
        request.login_session_id = str(sid) if sid is not None else None
        return result
```

In `config/settings/base.py` `REST_FRAMEWORK['DEFAULT_AUTHENTICATION_CLASSES']` replace `'rest_framework_simplejwt.authentication.JWTAuthentication'` with `'apps.accounts.authentication.SessionJWTAuthentication'`. (Leave `conference/passmark_backend/…/settings.py` alone; it is a separate, unused project.)

- [ ] **Step 4: Session-aware WebSocket middleware** — replace `_get_user_from_token` and `JWTAuthMiddleware.__call__` in `apps/accounts/channels_middleware.py`:

```python
def resolve_token(token):
    """(user, sid) for a valid access token whose session is still active,
    else (AnonymousUser(), None). Sync so tests can call it directly."""
    from django.contrib.auth import get_user_model
    from rest_framework_simplejwt.exceptions import TokenError
    from rest_framework_simplejwt.tokens import AccessToken

    from . import sessions

    User = get_user_model()
    try:
        access = AccessToken(token)
        sid = access.get(sessions.SID_CLAIM)
        if sid is not None and not sessions.is_active(sid):
            return AnonymousUser(), None
        return User.objects.get(id=access['user_id']), (str(sid) if sid is not None else None)
    except (TokenError, KeyError, User.DoesNotExist):
        return AnonymousUser(), None


_resolve = database_sync_to_async(resolve_token)


class JWTAuthMiddleware(BaseMiddleware):
    """Populate scope['user'] (and scope['login_session_id']) from a JWT
    access token in the query string."""

    async def __call__(self, scope, receive, send):
        query = parse_qs(scope.get('query_string', b'').decode())
        token = query.get('token', [None])[0]
        if token:
            scope['user'], scope['login_session_id'] = await _resolve(token)
        return await super().__call__(scope, receive, send)
```

- [ ] **Step 5: Consumer mixin** — create `apps/accounts/consumers_mixin.py`:

```python
"""Close a WebSocket when its sign-in session is revoked.

sessions.revoke() sends {'type': 'session.revoked'} to group session.<sid>;
consumers that join that group close with 4401 (custom "session ended")."""
from . import sessions

SESSION_ENDED_CLOSE_CODE = 4401


class SessionBoundConsumerMixin:
    async def join_session_group(self):
        sid = self.scope.get('login_session_id')
        if sid:
            self._session_group = sessions.session_group(sid)
            await self.channel_layer.group_add(self._session_group, self.channel_name)

    async def leave_session_group(self):
        group = getattr(self, '_session_group', None)
        if group:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def session_revoked(self, event):
        await self.close(code=SESSION_ENDED_CLOSE_CODE)
```

In `apps/chat/consumers.py`: add `from apps.accounts.consumers_mixin import SessionBoundConsumerMixin`; change both class lines to `class ChatConsumer(SessionBoundConsumerMixin, AsyncWebsocketConsumer):` and `class NotificationConsumer(SessionBoundConsumerMixin, AsyncWebsocketConsumer):`; in each `connect()` add `await self.join_session_group()` immediately after `await self.accept()`; in each `disconnect()` add `await self.leave_session_group()` as the first line. (`ai_tutor/consumers.py` is known-broken and left alone; it still gets the connect-time check through the middleware.)

- [ ] **Step 6: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_enforcement.py tests/test_mfa.py tests/test_user_admin_console.py -q -k "not chat"` then `venv/Scripts/python.exe -m pytest -q -k chat`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add apps/accounts/authentication.py apps/accounts/channels_middleware.py apps/accounts/consumers_mixin.py apps/chat/consumers.py config/settings/base.py tests/test_session_enforcement.py
git commit -m "feat(security): revoked sessions lose API and WebSocket access on the next request

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Login, MFA verify and register open sessions; failed logins and lockout

**Files:**
- Modify: `apps/accounts/mfa_views.py` (`MFATokenObtainPairView`, `MFALoginVerifyView`, new `LoginThrottle`, new `_CredentialsSerializer`), `apps/accounts/views.py` (`RegisterView.post`), `config/settings/base.py` (`DEFAULT_THROTTLE_RATES`)
- Test: `tests/test_session_login.py`

**Interfaces:**
- Consumes: `sessions.open_session`, `sessions.record_attempt`, `sessions.hash_device_token`, `sessions.StepUpRequired`, `LoginAttempt.REASON_*`.
- Produces: the login body accepts an optional `device_token` (string ≤ 200 chars). The MFA challenge payload carries `'dh'` (the device hash). The response shape is unchanged: `{access, refresh}`, or `{mfa_required, mfa_token}`. Throttle scope `login` (`10/min`, base only).

Behaviour:
- **Locked account:** returns the **same** 401 body as a wrong password (no account-existence oracle) and records `locked`.
- **Expired lock:** clears the counter first (`user.unlock_account()`), so one more wrong password doesn't re-lock instantly.
- **Wrong password, known active user:** `record_failed_login()` (locks at 5 for 30 min) plus `bad_credentials`.
- **Wrong password, inactive user:** recorded as `inactive`.
- **Unknown email:** recorded with `user=None` and only the email HMAC.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_login.py`:

```python
"""Sign-in paths open LoginSessions and record attempts."""
import pyotp
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts import sessions
from apps.accounts.models import LoginAttempt, LoginSession

User = get_user_model()
PW = 'Passw0rd!23'


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user(email='s@passmark.test', password=PW,
                                    first_name='S', last_name='T', role='student')


def login(c, email, password, device='dev-1', **extra):
    return c.post(reverse('token_obtain_pair'),
                  {'email': email, 'password': password, 'device_token': device},
                  format='json', **extra)


def enroll(u):
    from apps.accounts import mfa as mfa_service
    data = mfa_service.start_setup(u, password=PW)
    mfa_service.activate(u, pyotp.TOTP(data['secret']).now())
    u.mfa.refresh_from_db()
    u.mfa.last_used_step = 0
    u.mfa.save(update_fields=['last_used_step'])
    return data['secret']


@pytest.mark.django_db
class TestPasswordLogin:
    def test_opens_session(self, api_client, user):
        r = login(api_client, user.email, PW)
        assert r.status_code == 200 and set(r.data) == {'access', 'refresh'}
        s = LoginSession.objects.get(user=user)
        assert AccessToken(r.data['access'])[sessions.SID_CLAIM] == str(s.id)
        assert s.device.fingerprint_hash == sessions.hash_device_token('dev-1')
        assert LoginAttempt.objects.filter(user=user, success=True).count() == 1

    def test_without_device_token_still_works(self, api_client, user):
        r = api_client.post(reverse('token_obtain_pair'), {'email': user.email, 'password': PW},
                            format='json')
        assert r.status_code == 200
        assert LoginSession.objects.get(user=user).device is None

    def test_bad_password_recorded_and_counted(self, api_client, user):
        r = login(api_client, user.email, 'wrong')
        assert r.status_code == 401
        a = LoginAttempt.objects.get()
        assert a.user == user and not a.success and a.failure_reason == 'bad_credentials'
        user.refresh_from_db()
        assert user.failed_login_attempts == 1

    def test_unknown_email_stored_only_as_hash(self, api_client, db):
        login(api_client, 'nobody@x.test', 'wrong')
        a = LoginAttempt.objects.get()
        assert a.user is None and a.email_hash == sessions.hash_email('nobody@x.test')

    def test_lockout_after_five_and_no_oracle(self, api_client, user):
        for _ in range(5):
            wrong = login(api_client, user.email, 'wrong')
        user.refresh_from_db()
        assert user.is_locked
        right = login(api_client, user.email, PW)
        assert right.status_code == wrong.status_code == 401
        assert right.data['detail'] == wrong.data['detail']
        assert LoginAttempt.objects.filter(failure_reason='locked').count() == 1
        assert not LoginSession.objects.exists()

    def test_expired_lock_resets_counter(self, api_client, user):
        user.failed_login_attempts = 5
        user.locked_until = timezone.now() - timedelta(minutes=1)
        user.save(update_fields=['failed_login_attempts', 'locked_until'])
        login(api_client, user.email, 'wrong')
        user.refresh_from_db()
        assert user.failed_login_attempts == 1 and not user.is_locked

    def test_inactive_user_reason(self, api_client, user):
        user.is_active = False
        user.save(update_fields=['is_active'])
        assert login(api_client, user.email, PW).status_code == 401
        assert LoginAttempt.objects.get().failure_reason == 'inactive'

    def test_ip_from_trusted_proxy(self, api_client, user, settings):
        settings.TRUSTED_PROXY_COUNT = 1
        login(api_client, user.email, PW, HTTP_X_FORWARDED_FOR='6.6.6.6, 41.77.1.2')
        assert LoginSession.objects.get(user=user).ip_address == '41.77.1.2'

    def test_non_string_device_token_is_ignored(self, api_client, user):
        r = api_client.post(reverse('token_obtain_pair'),
                            {'email': user.email, 'password': PW, 'device_token': {'x': 1}},
                            format='json')
        assert r.status_code == 200


@pytest.mark.django_db
class TestMfaLogin:
    def test_verify_opens_session_on_the_challenged_device(self, api_client, user):
        secret = enroll(user)
        ch = login(api_client, user.email, PW)
        assert ch.data['mfa_required'] is True and not LoginSession.objects.exists()
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': ch.data['mfa_token'], 'otp': pyotp.TOTP(secret).now()},
                            format='json')
        assert r.status_code == 200
        s = LoginSession.objects.get(user=user)
        assert s.mfa_used is True
        assert s.device.fingerprint_hash == sessions.hash_device_token('dev-1')
        assert AccessToken(r.data['access'])[sessions.SID_CLAIM] == str(s.id)

    def test_wrong_code_recorded(self, api_client, user):
        enroll(user)
        ch = login(api_client, user.email, PW)
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': ch.data['mfa_token'], 'otp': '000000'}, format='json')
        assert r.status_code == 400
        assert LoginAttempt.objects.filter(user=user, failure_reason='mfa_failed').count() == 1


@pytest.mark.django_db
class TestRegister:
    def test_register_opens_session(self, api_client):
        r = api_client.post('/api/v1/auth/register/',
                            {'email': 'new@passmark.test', 'password': 'Sup3r-secret!',
                             'first_name': 'N', 'last_name': 'U', 'device_token': 'dev-9'},
                            format='json')
        assert r.status_code == 201
        u = User.objects.get(email='new@passmark.test')
        s = LoginSession.objects.get(user=u)
        assert AccessToken(r.data['access'])[sessions.SID_CLAIM] == str(s.id)
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_login.py -q`
Expected: FAILS — `LoginSession.DoesNotExist` / no `LoginAttempt` rows.

- [ ] **Step 3: Rewrite the password step** — in `apps/accounts/mfa_views.py` add imports:

```python
from django.contrib.auth.models import update_last_login
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainSerializer
from rest_framework_simplejwt.settings import api_settings as jwt_settings

from . import sessions
from .models import LoginAttempt
```

Add after `MFASetupThrottle`:

```python
class LoginThrottle(_TolerantScopeThrottle, AnonRateThrottle):
    scope = 'login'


class _CredentialsSerializer(TokenObtainSerializer):
    """Checks email + password only; tokens are minted by sessions.open_session."""
    token_class = RefreshToken

    def validate(self, attrs):
        super().validate(attrs)
        return {}


def _tokens(refresh):
    return {'access': str(refresh.access_token), 'refresh': str(refresh)}
```

Replace `MFATokenObtainPairView` with:

```python
class MFATokenObtainPairView(TokenObtainPairView):
    """Password step. When the user has MFA enabled, returns a signed challenge
    token instead of the JWT pair. Every outcome is a LoginAttempt row; five
    wrong passwords lock the account for 30 minutes (User.record_failed_login).
    A locked account gets exactly the wrong-password response (no oracle)."""
    serializer_class = _CredentialsSerializer
    throttle_classes = [LoginThrottle]

    def post(self, request, *args, **kwargs):
        raw_email = request.data.get('email')
        email = raw_email.strip() if isinstance(raw_email, str) else ''
        device_hash = sessions.hash_device_token(request.data.get('device_token'))
        target = get_user_model().objects.filter(email__iexact=email).first() if email else None
        if target and target.locked_until and not target.is_locked:
            target.unlock_account()                 # lock expired: start counting afresh
        if target and target.is_locked:
            sessions.record_attempt(request, email=email, user=target, success=False,
                                    reason=LoginAttempt.REASON_LOCKED)
            raise AuthenticationFailed(TokenObtainSerializer.default_error_messages['no_active_account'],
                                       'no_active_account')
        serializer = self.get_serializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except AuthenticationFailed:
            inactive = bool(target and not target.is_active)
            sessions.record_attempt(
                request, email=email, user=target, success=False,
                reason=LoginAttempt.REASON_INACTIVE if inactive else LoginAttempt.REASON_BAD_CREDENTIALS)
            if target and not inactive:
                target.record_failed_login()
            raise
        except TokenError as e:
            raise InvalidToken(e.args[0])
        user = serializer.user
        mfa = getattr(user, 'mfa', None)
        if mfa and mfa.is_enabled:
            token = _SIGNER.sign_object({'uid': str(user.id), 'purpose': 'mfa_login',
                                         'dh': device_hash})
            return Response({'mfa_required': True, 'mfa_token': token},
                            status=status.HTTP_200_OK)
        refresh, _ = sessions.open_session(user, request, mfa_used=False, device_hash=device_hash)
        if jwt_settings.UPDATE_LAST_LOGIN:
            update_last_login(None, user)
        return Response(_tokens(refresh), status=status.HTTP_200_OK)
```

Check `unlock_account()` saves: `grep -n "def unlock_account" -A6 apps/accounts/models.py`. If it doesn't call `save`, add `target.save(update_fields=['failed_login_attempts', 'locked_until'])` after it.

- [ ] **Step 4: MFA verify** — in `MFALoginVerifyView.post`:
  - In the `except mfa_service.MFALocked:` branch, before returning, add `sessions.record_attempt(request, email=user.email, user=user, success=False, reason=LoginAttempt.REASON_MFA_FAILED)`.
  - In the `if not ok:` branch, before returning, add the same call.
  - Replace the last two lines (`refresh = RefreshToken.for_user(user)` and the `return`) with:

```python
        refresh, _ = sessions.open_session(user, request, mfa_used=True,
                                           device_hash=payload.get('dh') or '')
        if jwt_settings.UPDATE_LAST_LOGIN:
            update_last_login(None, user)
        return Response(_tokens(refresh))
```

`payload['dh']` came from our own signer, so it is already a hash (or ''); never hash it again.

- [ ] **Step 5: Register** — in `apps/accounts/views.py` `RegisterView.post`, replace `refresh = RefreshToken.for_user(user)` with:

```python
        from . import sessions
        refresh, _ = sessions.open_session(
            user, request, device_hash=sessions.hash_device_token(request.data.get('device_token')))
```

(`access = refresh.access_token` and the response stay as they are.)

- [ ] **Step 6: Throttle rate** — in `config/settings/base.py` `DEFAULT_THROTTLE_RATES` add `'login': '10/min',` (development empties the dict; `_TolerantScopeThrottle` then skips throttling).

- [ ] **Step 7: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_login.py tests/test_mfa.py tests/test_session_core.py -q`
Expected: all PASS. If a `test_mfa.py` test asserted the old response came straight from the serializer, it still gets `{access, refresh}`.

- [ ] **Step 8: Commit**

```bash
git add apps/accounts/mfa_views.py apps/accounts/views.py config/settings/base.py tests/test_session_login.py
git commit -m "feat(security): sign-ins open sessions, record attempts and enforce the 5-try lockout

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Session-aware refresh and logout; password change and suspend sign out

**Files:**
- Create: `apps/accounts/session_views.py`
- Modify: `config/urls.py` (lines ~259–260), `apps/accounts/views.py` (`UserViewSet.change_password`), `apps/accounts/user_admin.py` (`revoke_sessions` + its 2 callers), `apps/accounts/user_admin_views.py` (~line 426)
- Test: `tests/test_session_tokens.py`

**Interfaces:**
- Consumes: `sessions.is_active`, `touch`, `record_rotation`, `open_session`, `logout`, `revoke_all_for_user`, `hash_device_token`, `SID_CLAIM`; `authentication.SessionEnded`; `request.login_session_id` (Task 5).
- Produces: `SessionTokenRefreshView` (URL name `token_refresh`, unchanged path `/api/v1/auth/refresh/`) returns `{access, refresh}`; `SessionLogoutView` (URL name `token_blacklist`, `/api/v1/auth/logout/`). `user_admin.revoke_sessions(user, reason=LoginSession.REASON_SUSPEND) -> int`.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_tokens.py`:

```python
"""Refresh, logout, password change and suspend respect LoginSessions."""
import pyotp
import pytest
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import sessions
from apps.accounts.models import LoginSession

User = get_user_model()
PW = 'Passw0rd!23'
ME = '/api/v1/users/me/'


@pytest.fixture
def user(db):
    return User.objects.create_user(email='s@passmark.test', password=PW,
                                    first_name='S', last_name='T', role='student')


def login(user, device='dev-1'):
    r = APIClient().post(reverse('token_obtain_pair'),
                         {'email': user.email, 'password': PW, 'device_token': device}, format='json')
    assert r.status_code == 200, r.data
    return r.data


def bearer(access):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
    return c


def refresh(token, **extra):
    return APIClient().post(reverse('token_refresh'), {'refresh': token, **extra}, format='json')


@pytest.mark.django_db
class TestRefresh:
    def test_refresh_rotates_and_keeps_sid(self, user):
        t = login(user)
        s = LoginSession.objects.get(user=user)
        r = refresh(t['refresh'])
        assert r.status_code == 200 and {'access', 'refresh'} <= set(r.data)
        new = RefreshToken(r.data['refresh'])
        assert new[sessions.SID_CLAIM] == str(s.id)
        s.refresh_from_db()
        assert new['jti'] in s.refresh_jtis
        # the old one was blacklisted by rotation: clients must store the new one
        assert refresh(t['refresh']).status_code == 401
        assert refresh(r.data['refresh']).status_code == 200

    def test_refresh_of_revoked_session_is_401(self, user):
        t = login(user)
        sessions.revoke(None, LoginSession.objects.get(user=user), reason='admin', audit=False)
        assert refresh(t['refresh']).status_code == 401

    def test_refresh_after_absolute_expiry_is_401(self, user):
        t = login(user)
        s = LoginSession.objects.get(user=user)
        LoginSession.objects.filter(pk=s.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        cache.delete(sessions.CACHE_PREFIX + str(s.id))
        assert refresh(t['refresh']).status_code == 401
        s.refresh_from_db()
        assert s.status == 'expired'

    def test_legacy_refresh_migrates(self, user):
        legacy = RefreshToken.for_user(user)
        r = refresh(str(legacy), device_token='dev-9')
        assert r.status_code == 200
        s = LoginSession.objects.get(user=user)
        assert RefreshToken(r.data['refresh'])[sessions.SID_CLAIM] == str(s.id)
        assert s.device.fingerprint_hash == sessions.hash_device_token('dev-9')
        assert refresh(str(legacy)).status_code == 401      # blacklisted on migration

    def test_legacy_refresh_for_mfa_user_migrates_without_stepup(self, user):
        from apps.accounts import mfa as mfa_service
        data = mfa_service.start_setup(user, password=PW)
        mfa_service.activate(user, pyotp.TOTP(data['secret']).now())
        legacy = RefreshToken.for_user(user)
        r = refresh(str(legacy), device_token='brand-new')
        assert r.status_code == 200
        assert LoginSession.objects.get(user=user).mfa_used is True

    def test_legacy_refresh_of_inactive_user_refused(self, user):
        legacy = RefreshToken.for_user(user)
        user.is_active = False
        user.save(update_fields=['is_active'])
        assert refresh(str(legacy)).status_code == 401
        assert not LoginSession.objects.exists()


@pytest.mark.django_db
class TestLogout:
    def test_logout_ends_session(self, user):
        t = login(user)
        c = bearer(t['access'])
        assert c.post(reverse('token_blacklist'), {'refresh': t['refresh']}, format='json').status_code == 200
        s = LoginSession.objects.get(user=user)
        assert s.status == 'logged_out'
        assert c.get(ME).status_code == 401
        assert refresh(t['refresh']).status_code == 401


@pytest.mark.django_db
class TestPasswordAndSuspend:
    def test_change_password_signs_out_other_sessions(self, user):
        login(user, 'a')
        t2 = login(user, 'b')
        r = bearer(t2['access']).post('/api/v1/users/change_password/', {
            'old_password': PW, 'new_password': 'N3w-passw0rd!', 'new_password_confirm': 'N3w-passw0rd!',
        }, format='json')
        assert r.status_code == 200
        by_status = dict(LoginSession.objects.values_list('device__fingerprint_hash', 'status'))
        assert by_status[sessions.hash_device_token('a')] == 'revoked'
        assert by_status[sessions.hash_device_token('b')] == 'active'
        assert LoginSession.objects.get(status='revoked').revoke_reason == 'password_change'
        assert bearer(t2['access']).get(ME).status_code == 200

    def test_admin_suspend_kills_live_access_token(self, user):
        boss = User.objects.create_user(email='boss@passmark.test', password=PW,
                                        first_name='B', last_name='S', role='superadmin')
        t = login(user)
        admin = APIClient()
        admin.force_authenticate(boss)
        r = admin.post(f'/api/v1/user-admin/{user.pk}/suspend/', {'reason': 'abuse'}, format='json')
        assert r.status_code == 200
        assert bearer(t['access']).get(ME).status_code == 401
        assert LoginSession.objects.get(user=user).revoke_reason == 'suspend'
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_tokens.py -q`
Expected: several FAIL (revoked refresh returns 200; legacy refresh creates no session; logout leaves the session active).

- [ ] **Step 3: Implement the views** — create `apps/accounts/session_views.py`:

```python
"""Refresh and logout that keep LoginSessions in step with the JWTs."""
from django.contrib.auth import get_user_model
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenBlacklistSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView

from . import sessions
from .authentication import SessionEnded


class SessionTokenRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        token = self.token_class(attrs['refresh'])      # TokenError if expired/blacklisted -> 401
        sid = token.get(sessions.SID_CLAIM)
        if sid is None:
            return self._migrate_legacy(token)
        if not sessions.is_active(sid):
            raise SessionEnded()
        data = super().validate(attrs)                  # rotates + blacklists the old token
        if 'refresh' in data:
            sessions.record_rotation(sid, RefreshToken(data['refresh'])['jti'])
        sessions.touch(sid)
        return data

    def _migrate_legacy(self, token):
        """A refresh token minted before sessions existed: retire it and open a
        real session. Its holder already passed MFA if MFA is on now, because
        the old login never handed MFA users a token without the code."""
        user = get_user_model().objects.filter(
            **{api_settings.USER_ID_FIELD: token.get(api_settings.USER_ID_CLAIM)}).first()
        if user is None or not api_settings.USER_AUTHENTICATION_RULE(user):
            raise AuthenticationFailed(self.error_messages['no_active_account'], 'no_active_account')
        token.blacklist()
        request = self.context['request']
        mfa = getattr(user, 'mfa', None)
        refresh, _ = sessions.open_session(
            user, request, mfa_used=bool(mfa and mfa.is_enabled),
            device_hash=sessions.hash_device_token(request.data.get('device_token')))
        return {'access': str(refresh.access_token), 'refresh': str(refresh)}


class SessionTokenRefreshView(TokenRefreshView):
    serializer_class = SessionTokenRefreshSerializer


class SessionLogoutSerializer(TokenBlacklistSerializer):
    def validate(self, attrs):
        token = self.token_class(attrs['refresh'])
        token.blacklist()
        sessions.logout(token.get(sessions.SID_CLAIM))
        return {}


class SessionLogoutView(TokenBlacklistView):
    serializer_class = SessionLogoutSerializer
```

In `config/urls.py` replace the two live lines:

```python
    path('api/v1/auth/refresh/', SessionTokenRefreshView.as_view(), name='token_refresh'),
    path('api/v1/auth/logout/', SessionLogoutView.as_view(), name='token_blacklist'),
```

and add `from apps.accounts.session_views import SessionLogoutView, SessionTokenRefreshView` next to the existing `MFATokenObtainPairView` import. Remove the `TokenRefreshView`/`TokenBlacklistView` import only if nothing else in the file uses it (`grep -n "TokenRefreshView\|TokenBlacklistView" config/urls.py`; the commented-out block at the top doesn't count).

- [ ] **Step 4: Password change signs out the other sessions** — in `apps/accounts/views.py` `UserViewSet.change_password`, after `request.user.save()`:

```python
        from . import sessions
        from .models import LoginSession
        sessions.revoke_all_for_user(None, request.user, reason=LoginSession.REASON_PASSWORD,
                                     keep_sid=getattr(request, 'login_session_id', None),
                                     audit=False)
```

- [ ] **Step 5: Admin lifecycle uses the session service** — in `apps/accounts/user_admin.py` replace `revoke_sessions` with:

```python
def revoke_sessions(user, reason=LoginSession.REASON_SUSPEND):
    """End every sign-in session and blacklist every refresh token, so the
    user is signed out on their next request. The caller audits the action."""
    from . import sessions
    return sessions.revoke_all_for_user(None, user, reason=reason, audit=False)
```

Add `LoginSession` to the `from .models import (...)` list. Callers: `suspend_user` keeps `revoke_sessions(target)`; `anonymise_user` becomes `revoke_sessions(target, reason=LoginSession.REASON_ADMIN_ALL)`. In `apps/accounts/user_admin_views.py` (~line 426, password-reset completion) change `svc.revoke_sessions(user)` to `svc.revoke_sessions(user, reason=LoginSession.REASON_PASSWORD)` and import `LoginSession` from `.models`.

The anonymise path deletes `Device` rows right after; `LoginSession.device` is `SET_NULL`, so the session rows survive as history.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_tokens.py tests/test_user_admin_console.py tests/test_mfa.py -q`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add apps/accounts/session_views.py config/urls.py apps/accounts/views.py apps/accounts/user_admin.py apps/accounts/user_admin_views.py tests/test_session_tokens.py
git commit -m "feat(security): session-aware refresh/logout; password change and suspend sign out at once

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Client sends a device token and keeps the rotated refresh token

**Files:**
- Modify: `templates/base.html` (`Auth` object ~line 2397; `Auth.refresh` ~line 2490), `templates/accounts/auth_base.html` (`Auth` object ~line 361), `templates/accounts/login.html` (~line 129), `templates/accounts/register.html` (~line 123)
- Test: `tests/test_session_client.py`

**Interfaces:**
- Produces: `Auth.deviceToken() -> string` in both base templates. It reads or creates `localStorage['al-device-id']` (a random UUID), returns `''` if storage throws, and is **not** cleared by `Auth.clear()` (it identifies the browser, not the user). Login and register bodies include `device_token`. `Auth.refresh()` stores `data.refresh` when present.

Why: with `ROTATE_REFRESH_TOKENS` + `BLACKLIST_AFTER_ROTATION`, today's `Auth.refresh()` keeps only `access`, so its second refresh uses a blacklisted token and the user is silently signed out. That is an existing bug, and fixing it is required for sessions to behave.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_client.py`:

```python
"""Template contracts for session-aware sign-in (cheap static checks, like
tests/test_alpine_single_init.py)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / 'templates'


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def test_both_bases_define_device_token_and_clear_keeps_it():
    for rel in ('base.html', 'accounts/auth_base.html'):
        src = read(rel)
        assert 'deviceToken()' in src and "'al-device-id'" in src, rel
        clear_line = next(l for l in src.splitlines() if 'clear()' in l and 'removeItem' in l)
        assert 'al-device-id' not in clear_line, rel


def test_login_and_register_send_device_token():
    assert 'device_token: Auth.deviceToken()' in read('accounts/login.html')
    assert 'device_token: Auth.deviceToken()' in read('accounts/register.html')


def test_base_refresh_stores_rotated_token():
    src = read('base.html')
    start = src.index("fetch('/api/v1/auth/refresh/'")
    block = src[start:start + 600]
    assert "localStorage.setItem('refresh_token'" in block
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_client.py -q`
Expected: 3 FAIL.

- [ ] **Step 3: Implement**

In `templates/base.html`, inside `const Auth = {`, after the `clear()` line add:

```js
    // Random per-browser id for "new device" detection. Not a credential and
    // not per-user: it survives sign-out so the same browser stays recognised.
    deviceToken() {
      try {
        let d = localStorage.getItem('al-device-id');
        if (!d) {
          d = (crypto.randomUUID ? crypto.randomUUID()
               : Date.now().toString(16) + Math.random().toString(16).slice(2));
          localStorage.setItem('al-device-id', d);
        }
        return d;
      } catch { return ''; }
    },
```

In the same file replace the refresh body (`body: JSON.stringify({refresh:r})` … `localStorage.setItem('access_token', (await res.json()).access);`) with:

```js
        body: JSON.stringify({refresh:r, device_token: this.deviceToken()})
      });
      if (!res.ok) return false;
      const data = await res.json();
      localStorage.setItem('access_token', data.access);
      // refresh tokens rotate: the old one is blacklisted the moment this one is issued
      if (data.refresh) localStorage.setItem('refresh_token', data.refresh);
```

In `templates/accounts/auth_base.html` add the same `deviceToken()` method inside its `Auth` object (after `setTokens`).

In `templates/accounts/login.html` change the login body to `JSON.stringify({ email: this.email, password: this.password, device_token: Auth.deviceToken() })`. The MFA verify body needs no change: the device travels inside the signed `mfa_token`.

In `templates/accounts/register.html`, add `device_token: Auth.deviceToken()` to the object passed to `JSON.stringify` in the `/api/v1/auth/register/` fetch (open the file at ~line 123 and add it as the last property).

No Tailwind classes change, so no CSS rebuild is needed. Restart `runserver` before any manual check (template cache).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_client.py tests/test_alpine_single_init.py tests/test_pages.py -q`
Expected: all PASS (if `test_pages.py` has pre-existing failures, confirm they also fail on `main` and note them; don't fix them here).

- [ ] **Step 5: Commit**

```bash
git add templates/base.html templates/accounts/auth_base.html templates/accounts/login.html templates/accounts/register.html tests/test_session_client.py
git commit -m "fix(auth): keep the rotated refresh token and send a per-browser device id at sign-in

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Housekeeping task, docs, full verification

**Files:**
- Create: `apps/accounts/tasks.py`
- Modify: `config/settings/local_server.py` (`CELERY_BEAT_SCHEDULE`), `CLAUDE.md` (§0), `apps/accounts/admin.py`
- Test: `tests/test_session_core.py` (append)

**Interfaces:**
- Consumes: `sessions.purge_old_records()`.
- Produces: Celery task `apps.accounts.tasks.purge_login_records_task`, beat entry `purge-login-records` (hourly).

- [ ] **Step 1: Append the failing test** to `tests/test_session_core.py`:

```python
@pytest.mark.django_db
def test_purge_task_runs(user):
    from apps.accounts.tasks import purge_login_records_task
    assert purge_login_records_task() == {'attempts': 0, 'sessions': 0, 'expired': 0}
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_session_core.py::test_purge_task_runs -q`
Expected: `ModuleNotFoundError: No module named 'apps.accounts.tasks'`.

- [ ] **Step 3: Implement** — create `apps/accounts/tasks.py`:

```python
from celery import shared_task

from . import sessions


@shared_task
def purge_login_records_task():
    """Hourly: expire idle sessions, drop login history past retention."""
    return sessions.purge_old_records()
```

In `config/settings/local_server.py`, inside `CELERY_BEAT_SCHEDULE`, add:

```python
    # Expire idle sign-in sessions; drop login attempts/history past retention.
    'purge-login-records': {
        'task': 'apps.accounts.tasks.purge_login_records_task',
        'schedule': 3600.0,
    },
```

In `apps/accounts/admin.py` register read-only admins (no secrets shown):

```python
from .models import LoginAttempt, LoginSession


@admin.register(LoginSession)
class LoginSessionAdmin(admin.ModelAdmin):
    list_display = ('user', 'status', 'browser', 'os', 'device_type', 'ip_address',
                    'created_at', 'last_activity_at')
    list_filter = ('status', 'device_type')
    search_fields = ('user__email',)
    exclude = ('refresh_jtis',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(LoginAttempt)
class LoginAttemptAdmin(admin.ModelAdmin):
    list_display = ('user', 'success', 'failure_reason', 'ip_address', 'created_at')
    list_filter = ('success', 'failure_reason')
    exclude = ('email_hash',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
```

Also add `'fingerprint_hash'` to `DeviceAdmin` as `exclude = ('fingerprint_hash',)` (or add it to an existing `exclude`).

In `CLAUDE.md` §0, add this entry after the "MFA / two-factor" bullet:

```markdown
- **Login sessions (`apps/accounts/sessions.py`)** — every sign-in (password,
  MFA verify, register, legacy-token refresh) goes through `open_session()`,
  which creates a `LoginSession` and puts its id in the JWTs as the `sid`
  claim. `SessionJWTAuthentication` (DRF), the refresh/logout views
  (`session_views.py`) and the Channels JWT middleware reject a token whose
  session isn't active (cached 60 s, DB fallback), so a revoke takes effect on
  the next request. **Don't** mint tokens with `RefreshToken.for_user()`
  outside `sessions.py`, and end sessions only through `revoke` /
  `revoke_all_for_user` / `deactivate_device` / `logout` (they blacklist the
  refresh jtis, flip the cache and close sockets). `LoginAttempt` is
  insert-only (only `purge_old_records` deletes). Device IDs and typed emails
  are stored as HMACs; never serialise `refresh_jtis`, `fingerprint_hash` or
  `email_hash`. Client IP comes only from `apps/accounts/net.client_ip`
  (`TRUSTED_PROXY_COUNT`; set it to 1 behind nginx or a Cloudflare/Tailscale
  proxy). Policy (per-role limits, idle/absolute expiry, new-device step-up)
  is `runtime_config.sessions()` / `security.sessions`. Tests:
  `tests/test_session_*.py`.
```

- [ ] **Step 4: Run the full verification**

Run, in order:
1. `venv/Scripts/python.exe manage.py makemigrations --check --dry-run` → `No changes detected`
2. `venv/Scripts/python.exe -m pytest tests/test_session_net_labels.py tests/test_session_core.py tests/test_session_enforcement.py tests/test_session_login.py tests/test_session_tokens.py tests/test_session_client.py -q` → all PASS
3. `venv/Scripts/python.exe -m pytest -q` (full suite). For any failure outside the new test files, re-run that test on a clean `main` worktree (`git worktree add ../passmark-main main`; worktrees need a `media/` junction, see memory) before calling it pre-existing. Don't use `git stash`; the working tree holds unrelated uncommitted changes. Report the pass/fail counts exactly.
4. Manual smoke (dev server, restart first): sign in as a demo student in two browsers; as superadmin, revoke one session via `venv/Scripts/python.exe manage.py shell -c "from apps.accounts import sessions; from apps.accounts.models import LoginSession; s=LoginSession.objects.filter(status='active').first(); sessions.revoke(None, s, reason='admin', audit=False)"`; that browser's next navigation that calls the API must land on `/login/`.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/tasks.py apps/accounts/admin.py config/settings/local_server.py CLAUDE.md tests/test_session_core.py
git commit -m "chore(security): login-record purge task, read-only admin, CLAUDE.md session rules

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## After this plan

Slices B (dashboard + admin actions), C (reports) and D (policies UI, notifications, "Where you're signed in") each get their own plan once this branch is merged. They build on these exact service names: `sessions.revoke`, `revoke_all_for_user`, `deactivate_device`, `LoginSession`, `LoginAttempt`, `Device.fingerprint_hash`/`deactivated_at`, and `runtime_config.sessions()`.
