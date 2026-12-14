# Session Reports (Slice C) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the six spec reports to the session console: active sessions, concurrent logins, failed sign-ins, suspicious access, new devices and login history. Each is exportable, the suspicious-access rules come with human-readable reasons, and a "Suspicious (24 h)" summary tile appears on the page. Also close two UI items moved from Slice B: user avatars, and a collapsible filter bar on phones.

**Architecture:** A new service module, `apps/accounts/session_reports.py`, builds every report from `session_admin`'s scoped querysets. Results are computed when a report is requested; the spec says "computed by query at report time — no new table". Each builder returns `(summary, rows, row_fn)`, so the API and the exports share one path. The existing page gets a fourth tab, **Reports**, with a report picker, a date window and export buttons. Task 1 first fixes three `session_admin` details the reports rely on.

**Tech Stack:** Django 5, DRF, Alpine.js 3, the committed Tailwind build, pytest-django (SQLite + LocMem).

**Spec:** `docs/superpowers/specs/2026-10-23-session-device-monitoring-design.md` (§6 reports table + "Suspicious rules", §7, §9, §10). Slices A (`3e6095d`) and B (`a8d5f0a`) are merged. Slice D comes later: the policy UI, notifications, rules 2–3 evaluated at sign-in, and "Where you're signed in".

## Global Constraints

- Python: `E:/passmark/venv/Scripts/python.exe`, run from the worktree root `E:/passmark-session-core` (branch `feat/session-reports`, already created off `main` @ `a8d5f0a`). The worktree has no venv and no `node_modules`. Build Tailwind with `E:/passmark/node_modules/.bin/tailwindcss` (`-c tailwind.config.js -i static/css/tailwind.src.css -o <tmp> --minify`).
- Never use `git stash`. Always `git add` explicit paths. Keep each file's existing line endings. Never commit `static/css/tailwind.css`. The committed file already drifts one line from a fresh build on `main`; that predates this work.
- Commits: Conventional Commits with a scope, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Authorization:** the existing `session_admin` capabilities, unchanged. Reports need `view`; report exports need `export`. Every report starts from `session_admin.scoped_sessions` / `scoped_devices` / `scoped_attempts` / `user_admin.scoped_users`, so org-bound viewers only ever see their own organisation. Unknown-account attempts are visible only to platform-level viewers, exactly as in Slice B.
- **Never** put `refresh_jtis`, `fingerprint_hash`, `email_hash` or tokens in a row, an export or a flag. IPs go through `session_admin.mask_ip(ip, sensitive)`.
- **Report kinds** (exact slugs): `active`, `concurrent`, `failed`, `suspicious`, `new-devices`, `history`. An unknown kind → **404**.
- **Window:** `?from=YYYY-MM-DD&to=YYYY-MM-DD` (inclusive, in local time), with junk ignored. Default spans: `failed` and `suspicious` 24 h; `new-devices` 7 days; `history` 30 days. `active` and `concurrent` are "now" and ignore the window. The maximum span is **92 days**: a longer request is clamped to the last 92 days of the range.
- **Suspicious rules** (spec §6), with rule codes:
  - `failed_burst_account`: ≥ 5 failed attempts for one account within any 15 min.
  - `failed_burst_ip`: ≥ 5 failed attempts from one IP within any 15 min.
  - `success_after_failures`: a successful sign-in within 15 min after ≥ 3 failures for that account.
  - `new_country`: a sign-in from a country never seen before for a user who has earlier sign-ins (only when GeoIP labels exist).
  - `over_limit`: a session ended with reason `concurrent_limit`, meaning the limit was exceeded at sign-in.
  - `many_ips`: one user signing in from ≥ 3 distinct IPs within 1 h.

  Each flag carries a translated, human-readable `reason` string built on the server with `gettext`/`ngettext`.
- Per-report row caps: report computations read at most **20 000** source rows per rule (newest first), and say so in `summary.truncated: true` when the cap was hit.
- Exports: `?file=csv|xlsx`, via `user_admin_views._export`, capped at `session_admin.EXPORT_MAX`, with audit action `SESSION_REPORT_EXPORT` and `extra={'kind', 'filters', 'count', 'file', 'sensitive'}`.
- UI rules (same as Slice B): `--t-*` tokens; `.al-btn` hierarchy; `.al-field` with `<label for>`; `.al-table-cards` and `.al-col-lo`; status shown as icon + text; aria-labels contain the visible text; ≥ 44 px targets; no `x-html`; no `x-init="init()"`; `Auth`, never `window.Auth`; no new Tailwind utilities (a scoped `<style>` with tokens instead); every string through `{% trans %}` and the page's i18n island; logical properties for RTL. Avatars use `AlAvatar.colorFor()` / `AlAvatar.initials()` with `.al-avatar .al-avatar-sm`.

## Review Focus

1. **An org-bound viewer opening any report**, including the computed `suspicious` and `failed` ones, sees nothing from another organisation: no rows, no counts, no IP burst made of another school's attempts. Pinned in Task 3 (`test_reports_are_org_scoped`).
2. **A burst sitting exactly on a rule threshold** (5 failures in 15:00 min; 3 failures then a success at +15:00; 3 IPs in 60:00 min) is flagged, and one below it is not. Pinned in Task 2 (`test_*_threshold_*` tests).
3. **A user's very first sign-in** is not flagged `new_country`; a later sign-in from a different country is. Pinned in Task 2 (`test_new_country_*`).
4. **A huge or junk window** (`from=1990-01-01`, `to=` before `from`, garbage) → clamped or defaulted, never a 500 and never an unbounded scan. Pinned in Task 2 (`test_window_*`) and Task 3 (`test_report_junk_params_never_500`).
5. **Viewers without `view_sensitive`** see masked IPs in IP-burst flags and exports, and the server's `reason` text never embeds a full IP. Pinned in Task 2 (`test_flags_mask_ip_and_reason_has_no_ip`) and Task 3 (`test_report_export_masks_ip`).

## File Structure

| File | Responsibility |
|---|---|
| `apps/accounts/session_admin.py` | Task 1: IPv4-mapped masking + IP filter, effective "expired" status, `user_ref.avatar` |
| `apps/accounts/session_reports.py` (new) | window parsing, the six report builders, the suspicious rules, export headers and rows |
| `apps/accounts/session_admin_views.py` | Task 3: `SessionAdminReportViewSet` (`reports/<kind>/`, `reports/<kind>/export/`); `stats` gains `suspicious_24h` |
| `config/api_router.py` | register `session-admin/reports` |
| `templates/admin_tools/sessions.html` | Task 4: Reports tab, Suspicious KPI tile, avatars, phone filter disclosure |
| `templates/admin_tools/user_detail.html` | no change |
| `locale/**`, `CLAUDE.md` | Task 5 |
| `tests/test_session_admin_service.py` (append), `tests/test_session_reports.py` (new), `tests/test_session_admin_api.py` (append), `tests/test_session_admin_pages.py` (append) | tests |

---

### Task 1: `session_admin` details the reports rely on

These are Slice B deferred items that would make the reports wrong if left. A dual-stack server stores IPv4 clients as `::ffff:a.b.c.d`. An idle or over-age session stays `status='active'` until the hourly purge, so the lists, the KPI tiles and the device counts disagree about what "active" means. The UI also wants avatars.

**Files:**
- Modify: `apps/accounts/session_admin.py` (`mask_ip`, `filter_sessions`, `filter_attempts`, `scoped_devices`, `user_ref`, `session_row`, `stats`; add `live_q`, `effective_status`)
- Test: `tests/test_session_admin_service.py` (append)

**Interfaces:**
- Consumes: `sessions.policy()`, `sessions._is_stale(session, now, pol)` (Slice A), `LoginSession.STATUS_*`.
- Produces:
  - `live_q(now=None) -> Q`, the single definition of "live": `status='active'` AND `expires_at > now` AND `last_activity_at > now - idle_timeout`
  - `effective_status(s, now=None) -> str`, which returns `'expired'` for an active-but-stale row and `s.status` otherwise
  - `user_ref(user)` gains `'avatar': url | None`
  - `session_row(...)['status']` is now the effective status, so `actions.revoke` is false for stale rows
  - `filter_sessions(status='active')` uses `live_q`; `status='expired'` also matches active-but-stale rows
  - `scoped_devices(...)` annotates `active_sessions` with live sessions only
  - `stats()['active_sessions']` and `users_with_concurrent_sessions` use `live_q`
  - `mask_ip` unwraps IPv4-mapped IPv6 (`::ffff:41.77.12.9` → `41.77.x.x`)
  - the `ip` filters also match the mapped form

- [ ] **Step 1: Append the failing tests** to `tests/test_session_admin_service.py`:

```python
class TestSliceCDetails:
    def test_ipv4_mapped_addresses_mask_and_filter_like_ipv4(self):
        assert sa.mask_ip('::ffff:41.77.12.9', False) == '41.77.x.x'
        assert sa.mask_ip('::ffff:41.77.12.9', True) == '41.77.12.9'
        s = sign_in(mk('amina@x.t', 'student'), ip='::ffff:41.77.1.2')
        qs = sa.scoped_sessions(mk('root@x.t', 'superadmin'))
        assert list(sa.filter_sessions(qs, {'ip': '41.77'}, sensitive=True)) == [s]

    def test_stale_active_rows_count_as_expired_everywhere(self):
        root = mk('root@x.t', 'superadmin')
        student = mk('amina@x.t', 'student')
        live = sign_in(student, 'a')
        stale = sign_in(student, 'b')
        LoginSession.objects.filter(pk=stale.pk).update(
            last_activity_at=timezone.now() - timedelta(days=8))
        stale.refresh_from_db()
        caps = sa.capabilities(root)
        assert sa.effective_status(stale) == 'expired'
        row = sa.session_row(stale, root, caps)
        assert row['status'] == 'expired' and row['actions'] == {'revoke': False}
        qs = sa.scoped_sessions(root)
        assert list(sa.filter_sessions(qs, {'status': 'active'}, sensitive=True)) == [live]
        assert list(sa.filter_sessions(qs, {'status': 'expired'}, sensitive=True)) == [stale]
        assert sa.stats(root)['active_sessions'] == 1
        assert sa.stats(root)['users_with_concurrent_sessions'] == 0
        dev = sa.scoped_devices(root).get(pk=stale.device_id)
        assert dev.active_sessions == 0

    def test_user_ref_has_avatar_key(self):
        u = mk('amina@x.t', 'student')
        assert sa.user_ref(u)['avatar'] is None
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_service.py -q -p no:cacheprovider -k SliceCDetails`
Expected: 3 FAIL (`::/48` mask, `AttributeError: effective_status`, `KeyError: 'avatar'`).

- [ ] **Step 3: Implement** in `apps/accounts/session_admin.py`:

`mask_ip`: right after `addr = ipaddress.ip_address(ip)` succeeds, add:

```python
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped          # dual-stack servers store IPv4 clients this way
```

Add below the scope helpers:

```python
def live_q(now=None):
    """The one definition of a live session (the purge may not have run yet)."""
    now = now or timezone.now()
    idle = timedelta(hours=int(sessions.policy()['idle_timeout_hours']))
    return Q(status=LoginSession.STATUS_ACTIVE, expires_at__gt=now,
             last_activity_at__gt=now - idle)


def effective_status(s, now=None):
    if s.status == LoginSession.STATUS_ACTIVE and sessions._is_stale(
            s, now or timezone.now(), sessions.policy()):
        return LoginSession.STATUS_EXPIRED
    return s.status


def _ip_prefix_q(field, ip):
    return Q(**{f'{field}__startswith': ip}) | Q(**{f'{field}__startswith': '::ffff:' + ip})
```

In `filter_sessions` replace the `ip` filter line with `qs = qs.filter(_ip_prefix_q('ip_address', ip))`. Replace the `status` block with:

```python
    status = _text(params, 'status')
    if status == LoginSession.STATUS_ACTIVE:
        qs = qs.filter(live_q())
    elif status == LoginSession.STATUS_EXPIRED:
        qs = qs.filter(Q(status=LoginSession.STATUS_EXPIRED)
                       | (Q(status=LoginSession.STATUS_ACTIVE) & ~live_q()))
    elif status in dict(LoginSession.STATUS_CHOICES):
        qs = qs.filter(status=status)
```

In `filter_attempts` make the same `ip` line change.

In `scoped_devices` change the annotation filter to count live sessions only. Prefix `live_q`'s lookups with `login_sessions__`:

```python
def _live_q_prefixed(prefix, now=None):
    now = now or timezone.now()
    idle = timedelta(hours=int(sessions.policy()['idle_timeout_hours']))
    return Q(**{f'{prefix}status': LoginSession.STATUS_ACTIVE,
                f'{prefix}expires_at__gt': now,
                f'{prefix}last_activity_at__gt': now - idle})
```

Have `live_q(now)` return `_live_q_prefixed('', now)` so there is one definition, and use `_live_q_prefixed('login_sessions__')` in the annotation.

`user_ref`: add `'avatar': user.avatar.url if user.avatar else None`.

`session_row`: compute `status = effective_status(s)` once. Use it for `'status'` and for the `actions.revoke` condition (`status == LoginSession.STATUS_ACTIVE and can_act_on(...)`).

`stats`: replace the `live = …` queryset with `LoginSession.objects.filter(user_id__in=_user_ids(viewer)).filter(live_q(now))`.

Check nothing in `session_admin_views.py` reads `s.status` directly to decide a UI action; `revoke` uses `sessions.revoke`'s own DB check, which is correct.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_service.py tests/test_session_admin_api.py -q -p no:cacheprovider`
Expected: all PASS. Existing tests that assert `status == 'active'` for fresh sessions still pass: a fresh session is live.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/session_admin.py tests/test_session_admin_service.py
git commit -m "fix(security): one definition of a live session; mapped IPv4 masking; avatars in rows

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: The reports service (`apps/accounts/session_reports.py`)

**Files:**
- Create: `apps/accounts/session_reports.py`
- Test: `tests/test_session_reports.py` (new)

**Interfaces:**
- Consumes (`session_admin`, Task 1 and Slice B): `capabilities`, `CAP_VIEW_SENSITIVE`, `can_act_on`, `scoped_sessions`, `scoped_devices`, `scoped_attempts`, `filter_sessions`, `filter_devices`, `filter_attempts`, `live_q`, `mask_ip`, `user_ref`, `session_row`, `device_row`, `session_export_row`, `device_export_row`, `SESSION_HEADER`, `DEVICE_HEADER`, `_date`, `_org`, `_text`. From `sessions`: `limit_for(user)`. Models `LoginSession`, `LoginAttempt`, `User`.
- Produces (Tasks 3–4 rely on these exact names):
  - `KINDS` tuple; `class UnknownReport(LookupError)`
  - `window(kind, params, now=None) -> (start, end)` (aware datetimes)
  - `@dataclass Report(kind, start, end, summary: dict, rows, row: callable, header: list, export_row: callable)`; `rows` is a QuerySet or a list, `row(obj)` gives the API dict, and `export_row(obj)` gives the CSV list
  - `build(kind, viewer, params, now=None) -> Report` (raises `UnknownReport`)
  - `suspicious_flags(viewer, start, end, *, sensitive, params=None) -> (flags: list[dict], truncated: bool)`
  - `suspicious_count_24h(viewer, now=None) -> int`
  - constants `MAX_SPAN`, `SOURCE_CAP=20000`, `BURST_WINDOW`, `BURST_FAILURES=5`, `SUCCESS_AFTER=3`, `IP_WINDOW`, `IP_COUNT=3`
- Flag dict: `{rule, reason, user: user_ref|None, ip: masked|None, count, at: iso, actions: {revoke_all: bool}}`. `reason` is translated text that never contains an IP.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_reports.py`:

```python
"""session_reports: windows, the six reports, the suspicious rules."""
from datetime import datetime, timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts import session_reports as sr
from apps.accounts import sessions
from apps.accounts.models import LoginAttempt, LoginSession, Organization, User

pytestmark = pytest.mark.django_db
rf = RequestFactory()
NOW = timezone.now()


def mk(email, role='student', org=None):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name=email.split('@')[0],
                                    last_name='T', role=role, organization=org)


def fail(user=None, email='ghost@x.t', ip='41.77.1.2', at=NOW, success=False):
    return LoginAttempt.objects.create(
        user=user, email_hash=sessions.hash_email(user.email if user else email), ip_address=ip,
        success=success, failure_reason='' if success else 'bad_credentials', created_at=at)


def sign_in(user, device='d', ip='41.77.1.2', at=None, country=''):
    s = sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip),
                              device_hash=sessions.hash_device_token(device))[1]
    fields = {'geo_country': country}
    if at:
        fields.update(created_at=at, last_activity_at=at)
    LoginSession.objects.filter(pk=s.pk).update(**fields)
    s.refresh_from_db()
    return s


def rules(viewer, start=None, end=None, sensitive=True):
    flags, _ = sr.suspicious_flags(viewer, start or NOW - timedelta(hours=24), end or NOW + timedelta(minutes=1),
                                   sensitive=sensitive)
    return flags


@pytest.fixture
def root():
    return mk('root@x.t', 'superadmin')


class TestWindow:
    def test_defaults(self):
        s, e = sr.window('suspicious', {}, now=NOW)
        assert e == NOW and e - s == timedelta(hours=24)
        s, e = sr.window('new-devices', {}, now=NOW)
        assert e - s == timedelta(days=7)
        s, e = sr.window('history', {}, now=NOW)
        assert e - s == timedelta(days=30)

    def test_window_explicit_and_junk(self):
        d = (NOW - timedelta(days=3)).date().isoformat()
        s, e = sr.window('history', {'from': d, 'to': d}, now=NOW)
        assert s.date().isoformat() == d and s < e
        s2, e2 = sr.window('history', {'from': 'junk', 'to': 'also-junk'}, now=NOW)
        assert e2 == NOW and e2 - s2 == timedelta(days=30)

    def test_window_reversed_and_huge_are_bounded(self):
        s, e = sr.window('history', {'from': '2026-10-20', 'to': '2026-10-01'}, now=NOW)
        assert s < e
        s, e = sr.window('history', {'from': '1990-01-01'}, now=NOW)
        assert e - s == sr.MAX_SPAN
        s, e = sr.window('history', {'to': '2999-01-01'}, now=NOW)
        assert e == NOW

    def test_unknown_kind(self, root):
        with pytest.raises(sr.UnknownReport):
            sr.build('nope', root, {})


class TestFailedBursts:
    def test_failed_burst_account_threshold_exact(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, at=NOW - timedelta(minutes=15) + timedelta(minutes=15 * i / 4))
        flags = [f for f in rules(root) if f['rule'] == 'failed_burst_account']
        assert len(flags) == 1 and flags[0]['count'] == 5 and flags[0]['user']['email'] == 'amina@x.t'

    def test_failed_burst_account_threshold_below(self, root):
        u = mk('amina@x.t')
        for i in range(4):
            fail(u, at=NOW - timedelta(minutes=i))
        times = [NOW - timedelta(minutes=30), NOW - timedelta(minutes=14, seconds=59)]
        for t in times:
            fail(mk(f'x{t.minute}@x.t'), at=t)
        assert not [f for f in rules(root) if f['rule'] == 'failed_burst_account']

    def test_spread_over_more_than_15_minutes_is_not_a_burst(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, at=NOW - timedelta(minutes=4 * i, seconds=1))     # spans 16 min + 4 s
        assert not [f for f in rules(root) if f['rule'] == 'failed_burst_account']

    def test_failed_burst_ip_threshold_and_masking(self, root):
        for i in range(5):
            fail(email=f'ghost{i}@x.t', ip='41.77.9.9', at=NOW - timedelta(minutes=i))
        flags = [f for f in rules(root, sensitive=False) if f['rule'] == 'failed_burst_ip']
        assert len(flags) == 1 and flags[0]['ip'] == '41.77.x.x' and flags[0]['user'] is None

    def test_flags_mask_ip_and_reason_has_no_ip(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, ip='41.77.9.9', at=NOW - timedelta(minutes=i))
        for f in rules(root, sensitive=False):
            assert '41.77' not in f['reason'] and f['ip'] in (None, '41.77.x.x')


class TestSuccessAfterFailures:
    def test_threshold_exact(self, root):
        u = mk('amina@x.t')
        for i in range(3):
            fail(u, at=NOW - timedelta(minutes=15) + timedelta(seconds=i))
        fail(u, at=NOW, success=True)
        assert [f['count'] for f in rules(root) if f['rule'] == 'success_after_failures'] == [3]

    def test_threshold_below_and_too_late(self, root):
        u = mk('amina@x.t')
        fail(u, at=NOW - timedelta(minutes=5))
        fail(u, at=NOW - timedelta(minutes=4))
        fail(u, at=NOW, success=True)
        v = mk('bob@x.t')
        for i in range(3):
            fail(v, at=NOW - timedelta(minutes=17, seconds=i))
        fail(v, at=NOW, success=True)
        assert not [f for f in rules(root) if f['rule'] == 'success_after_failures']


class TestNewCountry:
    def test_new_country_first_sign_in_is_not_flagged(self, root):
        u = mk('amina@x.t')
        sign_in(u, 'a', country='SL', at=NOW - timedelta(hours=1))
        assert not [f for f in rules(root) if f['rule'] == 'new_country']

    def test_new_country_later_different_country_is_flagged(self, root):
        u = mk('amina@x.t')
        sign_in(u, 'a', country='SL', at=NOW - timedelta(days=10))
        sign_in(u, 'b', country='SL', at=NOW - timedelta(hours=2))
        sign_in(u, 'c', country='GH', at=NOW - timedelta(hours=1))
        flags = [f for f in rules(root) if f['rule'] == 'new_country']
        assert len(flags) == 1 and 'GH' in flags[0]['reason']


class TestOverLimitAndManyIps:
    def test_over_limit(self, root, monkeypatch):
        base = sessions.policy()
        monkeypatch.setattr(sessions, 'policy', lambda: {**base, 'limit_student': 1})
        u = mk('amina@x.t')
        sign_in(u, 'a')
        sign_in(u, 'b')
        flags = [f for f in rules(root) if f['rule'] == 'over_limit']
        assert len(flags) == 1 and flags[0]['count'] == 1

    def test_many_ips_threshold(self, root):
        u = mk('amina@x.t')
        for i, ip in enumerate(['41.77.1.1', '41.77.1.2', '41.77.1.3']):
            sign_in(u, f'd{i}', ip=ip, at=NOW - timedelta(minutes=60) + timedelta(minutes=30 * i))
        v = mk('bob@x.t')
        for i, ip in enumerate(['10.0.0.1', '10.0.0.2', '10.0.0.1']):
            sign_in(v, f'e{i}', ip=ip, at=NOW - timedelta(minutes=10 * i))
        flags = [f for f in rules(root) if f['rule'] == 'many_ips']
        assert [f['user']['email'] for f in flags] == ['amina@x.t'] and flags[0]['count'] == 3


class TestScopeAndCaps:
    def test_suspicious_is_org_scoped(self, root):
        a, b = Organization.objects.create(name='A', slug='a'), Organization.objects.create(name='B', slug='b')
        sb = mk('s@b.t', org=b)
        for i in range(5):
            fail(sb, ip='41.77.9.9', at=NOW - timedelta(minutes=i))
        admin_a = mk('ad@a.t', 'admin', a)
        assert rules(admin_a) == []
        assert rules(mk('ad@b.t', 'admin', b))

    def test_truncation_is_reported(self, root, monkeypatch):
        monkeypatch.setattr(sr, 'SOURCE_CAP', 2)
        u = mk('amina@x.t')
        for i in range(3):
            fail(u, at=NOW - timedelta(minutes=i))
        _, truncated = sr.suspicious_flags(root, NOW - timedelta(hours=1), NOW + timedelta(minutes=1),
                                           sensitive=True)
        assert truncated is True

    def test_suspicious_count_24h(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, at=NOW - timedelta(minutes=i))
        assert sr.suspicious_count_24h(root) >= 1


class TestReports:
    def test_active_and_concurrent(self, root):
        u = mk('amina@x.t')
        sign_in(u, 'a')
        sign_in(u, 'b')
        sign_in(mk('bob@x.t'), 'c')
        active = sr.build('active', root, {})
        assert active.summary['count'] == 3 and len(list(active.rows)) == 3
        conc = sr.build('concurrent', root, {})
        rows = [conc.row(r) for r in conc.rows]
        assert [r['user']['email'] for r in rows] == ['amina@x.t']
        assert rows[0]['active_sessions'] == 2 and rows[0]['limit'] == 3
        assert len(conc.export_row(conc.rows[0])) == len(conc.header)

    def test_failed_groups_by_account_without_hashes(self, root):
        u = mk('amina@x.t')
        fail(u, at=NOW - timedelta(minutes=2))
        fail(u, at=NOW - timedelta(minutes=1))
        fail(email='ghost@x.t', at=NOW)
        rep = sr.build('failed', root, {})
        rows = [rep.row(r) for r in rep.rows]
        assert rep.summary == {'failures': 3, 'accounts': 2}
        assert sorted(r['failures'] for r in rows) == [1, 2]
        assert all('email_hash' not in r for r in rows)

    def test_new_devices_and_history_respect_window(self, root):
        u = mk('amina@x.t')
        old = sign_in(u, 'old', at=NOW - timedelta(days=40))
        from apps.accounts.models import Device
        Device.objects.filter(pk=old.device_id).update(first_seen_at=NOW - timedelta(days=40))
        sign_in(u, 'new')
        nd = sr.build('new-devices', root, {})
        assert nd.summary['count'] == 1
        hist = sr.build('history', root, {})
        assert hist.summary['count'] == 1
        hist_all = sr.build('history', root, {'from': (NOW - timedelta(days=60)).date().isoformat()})
        assert hist_all.summary['count'] == 2
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_reports.py -q -p no:cacheprovider`
Expected: `ImportError: cannot import name 'session_reports'`.

- [ ] **Step 3: Implement** — create `apps/accounts/session_reports.py`:

```python
"""Session & sign-in reports for the admin console (spec §6, Slice C).

Everything here starts from session_admin's scoped querysets, so an
organisation-bound viewer only ever sees their own organisation. Reports are
computed at request time (no stored report table). Suspicious-access flags
carry a translated, human-readable reason that never contains an IP; IPs in
rows go through session_admin.mask_ip.
"""
import bisect
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Callable

from django.db.models import Count, Max, Min, Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from . import session_admin as sa
from . import sessions as session_service
from .models import LoginAttempt, LoginSession, User

KINDS = ('active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history')
DEFAULT_SPAN = {'failed': timedelta(hours=24), 'suspicious': timedelta(hours=24),
                'new-devices': timedelta(days=7), 'history': timedelta(days=30)}
MAX_SPAN = timedelta(days=92)
SOURCE_CAP = 20000
BURST_WINDOW = timedelta(minutes=15)
BURST_FAILURES = 5
SUCCESS_AFTER = 3
IP_WINDOW = timedelta(hours=1)
IP_COUNT = 3

CONCURRENT_HEADER = ['User ID', 'Name', 'Email', 'Role', 'Organisation', 'Active sessions',
                     'Limit', 'Devices', 'Last activity']
FAILED_HEADER = ['User ID', 'Name', 'Email', 'Organisation', 'Failures', 'Wrong password',
                 'Locked', 'Inactive', 'Wrong code', 'First', 'Last']
SUSPICIOUS_HEADER = ['Rule', 'Reason', 'User ID', 'Name', 'Email', 'Organisation', 'IP',
                     'Count', 'Time']


class UnknownReport(LookupError):
    pass


@dataclass
class Report:
    kind: str
    start: Any
    end: Any
    summary: dict
    rows: Any
    row: Callable
    header: list
    export_row: Callable


# ── Window ──────────────────────────────────────────────────────────────────

def window(kind, params, now=None):
    now = now or timezone.now()
    span = DEFAULT_SPAN.get(kind, timedelta(0))
    tz = timezone.get_current_timezone()
    start_d, end_d = sa._date(params.get('from')), sa._date(params.get('to'))
    end = timezone.make_aware(datetime.combine(end_d, time.max), tz) if end_d else now
    end = min(end, now)
    start = timezone.make_aware(datetime.combine(start_d, time.min), tz) if start_d else end - span
    if start >= end:
        start = end - span
    if end - start > MAX_SPAN:
        start = end - MAX_SPAN
    return start, end


def _flat(params):
    flat = params.dict() if hasattr(params, 'dict') else dict(params)
    flat.pop('from', None)
    flat.pop('to', None)
    return flat


def _users(ids):
    return {u.id: u for u in User.objects.filter(id__in=[i for i in ids if i]).select_related('organization')}


def _iso(dt):
    return dt.isoformat() if dt else None


# ── Suspicious rules ────────────────────────────────────────────────────────

def _burst(times, need, span, start):
    """Largest count of `times` (ascending) inside any `span`, ending in-window."""
    best, i = None, 0
    for j, t in enumerate(times):
        while t - times[i] > span:
            i += 1
        n = j - i + 1
        if n >= need and t >= start and (best is None or n > best[0]):
            best = (n, t)
    return best


def _reason(rule, n, extra=None):
    if rule == 'failed_burst_account':
        return ngettext('%(n)d failed sign-in for this account within 15 minutes',
                        '%(n)d failed sign-ins for this account within 15 minutes', n) % {'n': n}
    if rule == 'failed_burst_ip':
        return ngettext('%(n)d failed sign-in from one address within 15 minutes',
                        '%(n)d failed sign-ins from one address within 15 minutes', n) % {'n': n}
    if rule == 'success_after_failures':
        return ngettext('Signed in after %(n)d failed attempt in the previous 15 minutes',
                        'Signed in after %(n)d failed attempts in the previous 15 minutes', n) % {'n': n}
    if rule == 'new_country':
        return _('First sign-in from %(country)s') % {'country': (extra or {}).get('country', '?')}
    if rule == 'over_limit':
        return ngettext('Signed in on more devices than allowed (%(n)d time)',
                        'Signed in on more devices than allowed (%(n)d times)', n) % {'n': n}
    if rule == 'many_ips':
        return ngettext('Signed in from %(n)d different address within 1 hour',
                        'Signed in from %(n)d different addresses within 1 hour', n) % {'n': n}
    return rule


def suspicious_flags(viewer, start, end, *, sensitive, params=None):
    params = params or {}
    raw, truncated = [], False

    # Rules 1 and 2 — sign-in attempts (look back one burst window before `start`).
    attempts = sa._org(sa.scoped_attempts(viewer), params).filter(
        created_at__gte=start - BURST_WINDOW, created_at__lte=end)
    rows = list(attempts.order_by('-created_at')
                .values('user_id', 'email_hash', 'ip_address', 'success', 'created_at')[:SOURCE_CAP])
    truncated |= len(rows) >= SOURCE_CAP
    rows.reverse()
    by_account, by_ip, fails_by_user = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in rows:
        if r['success']:
            continue
        by_account[(r['user_id'], r['email_hash'])].append(r)
        if r['ip_address']:
            by_ip[r['ip_address']].append(r)
        if r['user_id']:
            fails_by_user[r['user_id']].append(r['created_at'])
    for (user_id, _hash), items in by_account.items():
        hit = _burst([i['created_at'] for i in items], BURST_FAILURES, BURST_WINDOW, start)
        if hit:
            raw.append(('failed_burst_account', user_id, items[-1]['ip_address'], hit[0], hit[1], None))
    for ip, items in by_ip.items():
        hit = _burst([i['created_at'] for i in items], BURST_FAILURES, BURST_WINDOW, start)
        if hit:
            raw.append(('failed_burst_ip', None, ip, hit[0], hit[1], None))
    for r in rows:
        if not (r['success'] and r['user_id'] and r['created_at'] >= start):
            continue
        times = fails_by_user.get(r['user_id'], [])
        t = r['created_at']
        n = bisect.bisect_left(times, t) - bisect.bisect_left(times, t - BURST_WINDOW)
        if n >= SUCCESS_AFTER:
            raw.append(('success_after_failures', r['user_id'], r['ip_address'], n, t, None))

    sessions_qs = sa._org(sa.scoped_sessions(viewer), params)

    # Rule 3 — first sign-in from a country (for users who signed in before).
    firsts = list(sessions_qs.exclude(geo_country='').order_by()
                  .values('user_id', 'geo_country').annotate(first=Min('created_at'))
                  .filter(first__gte=start, first__lte=end)[:SOURCE_CAP])
    truncated |= len(firsts) >= SOURCE_CAP
    if firsts:
        user_first = dict(LoginSession.objects.filter(user_id__in={f['user_id'] for f in firsts})
                          .order_by().values('user_id').annotate(first=Min('created_at'))
                          .values_list('user_id', 'first'))
        for f in firsts:
            if f['first'] > user_first.get(f['user_id'], f['first']):
                raw.append(('new_country', f['user_id'], None, 1, f['first'],
                            {'country': f['geo_country']}))

    # Rule 4 — evictions by the concurrent-session limit.
    for g in (sessions_qs.filter(revoke_reason=LoginSession.REASON_LIMIT,
                                 revoked_at__gte=start, revoked_at__lte=end)
              .order_by().values('user_id').annotate(n=Count('id'), last=Max('revoked_at'))):
        raw.append(('over_limit', g['user_id'], None, g['n'], g['last'], None))

    # Rule 5 — many distinct addresses for one user within an hour.
    signins = list(sessions_qs.filter(created_at__gte=start - IP_WINDOW, created_at__lte=end)
                   .exclude(ip_address__isnull=True).order_by('-created_at')
                   .values('user_id', 'ip_address', 'created_at')[:SOURCE_CAP])
    truncated |= len(signins) >= SOURCE_CAP
    signins.reverse()
    per_user = defaultdict(list)
    for s in signins:
        per_user[s['user_id']].append((s['created_at'], s['ip_address']))
    for user_id, items in per_user.items():
        best, i, seen = None, 0, Counter()
        for j, (t, ip) in enumerate(items):
            seen[ip] += 1
            while t - items[i][0] > IP_WINDOW:
                seen[items[i][1]] -= 1
                if not seen[items[i][1]]:
                    del seen[items[i][1]]
                i += 1
            n = len(seen)
            if n >= IP_COUNT and t >= start and (best is None or n > best[0]):
                best = (n, t, ip)
        if best:
            raw.append(('many_ips', user_id, best[2], best[0], best[1], None))

    caps = sa.capabilities(viewer)
    users = _users({r[1] for r in raw})
    flags = []
    for rule, user_id, ip, count, at, extra in sorted(raw, key=lambda r: r[4], reverse=True):
        user = users.get(user_id)
        flags.append({
            'rule': rule, 'reason': _reason(rule, count, extra),
            'user': sa.user_ref(user) if user else None,
            'ip': sa.mask_ip(ip, sensitive), 'count': count, 'at': _iso(at),
            'actions': {'revoke_all': bool(user) and sa.can_act_on(viewer, user, caps)},
        })
    return flags, truncated


def suspicious_count_24h(viewer, now=None):
    now = now or timezone.now()
    return len(suspicious_flags(viewer, now - timedelta(hours=24), now, sensitive=False)[0])


# ── Report builders ─────────────────────────────────────────────────────────

def _active(viewer, caps, sensitive, params, start, end, now):
    qs = sa.filter_sessions(sa.scoped_sessions(viewer), {**_flat(params), 'status': 'active'},
                            sensitive=sensitive)
    by_type = {g['device_type'] or 'unknown': g['n'] for g in
               qs.order_by().values('device_type').annotate(n=Count('id'))}
    return Report('active', None, None, {'count': qs.count(), 'by_device_type': by_type}, qs,
                  lambda s: sa.session_row(s, viewer, caps), sa.SESSION_HEADER,
                  lambda s: sa.session_export_row(s, caps))


def _concurrent(viewer, caps, sensitive, params, start, end, now):
    live = sa._org(sa.scoped_sessions(viewer), params).filter(sa.live_q(now))
    groups = list(live.order_by().values('user_id').annotate(n=Count('id'), last=Max('last_activity_at'))
                  .filter(n__gt=1).order_by('-n', '-last')[:SOURCE_CAP])
    users = _users(g['user_id'] for g in groups)
    devices = defaultdict(list)
    for d in live.filter(user_id__in=list(users)).order_by().values('user_id', 'browser', 'os'):
        devices[d['user_id']].append(f"{d['browser']} · {d['os']}")
    rows = []
    for g in groups:
        u = users[g['user_id']]
        limit = session_service.limit_for(u)
        rows.append({'user': sa.user_ref(u), 'active_sessions': g['n'], 'limit': limit,
                     'over_limit': bool(limit) and g['n'] > limit, 'devices': devices[u.id],
                     'last_activity_at': _iso(g['last']),
                     'actions': {'revoke_all': sa.can_act_on(viewer, u, caps)}})

    def export(r):
        u = r['user']
        return [u['id'], u['name'], u['email'], u['role'], u['organization'] or '',
                r['active_sessions'], r['limit'], '; '.join(r['devices']), r['last_activity_at'] or '']
    return Report('concurrent', None, None, {'users': len(rows)}, rows, lambda r: r,
                  CONCURRENT_HEADER, export)


def _failed(viewer, caps, sensitive, params, start, end, now):
    qs = sa.filter_attempts(sa.scoped_attempts(viewer), {**_flat(params), 'success': 'false'},
                            sensitive=sensitive).filter(created_at__gte=start, created_at__lte=end)
    reason = lambda code: Count('id', filter=Q(failure_reason=code))  # noqa: E731
    groups = list(qs.order_by().values('user_id', 'email_hash').annotate(
        failures=Count('id'), first=Min('created_at'), last=Max('created_at'),
        bad=reason(LoginAttempt.REASON_BAD_CREDENTIALS), locked=reason(LoginAttempt.REASON_LOCKED),
        inactive=reason(LoginAttempt.REASON_INACTIVE), mfa=reason(LoginAttempt.REASON_MFA_FAILED),
    ).order_by('-failures', '-last')[:SOURCE_CAP])
    users = _users(g['user_id'] for g in groups)
    rows = [{'user': sa.user_ref(users[g['user_id']]) if g['user_id'] in users else None,
             'failures': g['failures'],
             'reasons': {'bad_credentials': g['bad'], 'locked': g['locked'],
                         'inactive': g['inactive'], 'mfa_failed': g['mfa']},
             'first_at': _iso(g['first']), 'last_at': _iso(g['last'])} for g in groups]

    def export(r):
        u = r['user'] or {}
        x = r['reasons']
        return [u.get('id', ''), u.get('name', ''), u.get('email', ''), u.get('organization') or '',
                r['failures'], x['bad_credentials'], x['locked'], x['inactive'], x['mfa_failed'],
                r['first_at'], r['last_at']]
    return Report('failed', start, end, {'failures': qs.count(), 'accounts': len(rows)}, rows,
                  lambda r: r, FAILED_HEADER, export)


def _suspicious(viewer, caps, sensitive, params, start, end, now):
    flags, truncated = suspicious_flags(viewer, start, end, sensitive=sensitive, params=params)

    def export(f):
        u = f['user'] or {}
        return [f['rule'], f['reason'], u.get('id', ''), u.get('name', ''), u.get('email', ''),
                u.get('organization') or '', f['ip'] or '', f['count'], f['at']]
    return Report('suspicious', start, end,
                  {'count': len(flags), 'by_rule': dict(Counter(f['rule'] for f in flags)),
                   'truncated': truncated},
                  flags, lambda f: f, SUSPICIOUS_HEADER, export)


def _new_devices(viewer, caps, sensitive, params, start, end, now):
    qs = (sa.filter_devices(sa.scoped_devices(viewer), _flat(params)).exclude(fingerprint_hash='')
          .filter(first_seen_at__gte=start, first_seen_at__lte=end).order_by('-first_seen_at', 'id'))
    return Report('new-devices', start, end, {'count': qs.count()}, qs,
                  lambda d: sa.device_row(d, viewer, caps), sa.DEVICE_HEADER,
                  lambda d: sa.device_export_row(d, caps))


def _history(viewer, caps, sensitive, params, start, end, now):
    qs = sa.filter_sessions(sa.scoped_sessions(viewer), _flat(params), sensitive=sensitive).filter(
        created_at__gte=start, created_at__lte=end)
    by_status = {g['status']: g['n'] for g in qs.order_by().values('status').annotate(n=Count('id'))}
    return Report('history', start, end, {'count': qs.count(), 'by_status': by_status}, qs,
                  lambda s: sa.session_row(s, viewer, caps), sa.SESSION_HEADER,
                  lambda s: sa.session_export_row(s, caps))


_BUILDERS = {'active': _active, 'concurrent': _concurrent, 'failed': _failed,
             'suspicious': _suspicious, 'new-devices': _new_devices, 'history': _history}


def build(kind, viewer, params, now=None):
    if kind not in _BUILDERS:
        raise UnknownReport(kind)
    now = now or timezone.now()
    caps = sa.capabilities(viewer)
    start, end = window(kind, params, now)
    return _BUILDERS[kind](viewer, caps, sa.CAP_VIEW_SENSITIVE in caps, params, start, end, now)
```

Notes for the implementer:
- `sa._org(qs, params)` reads `params.get('organization')`, so it works with both a `QueryDict` and a plain dict.
- In `test_failed_burst_account_threshold_exact`, the five failures are evenly spaced across exactly 15:00 min. `_burst` keeps `t - times[i] <= 15 min` inclusive, so they count as a burst.
- `test_threshold_exact` (success-after-failures) places three failures at −15:00, −14:59 and −14:58 before the success. `bisect_left(times, t - 15 min)` includes the one at exactly −15:00.
- If a test turns out to be wrong against this code (and not just inconvenient), fix the test minimally, keep its intent, and report it as a deviation. Do not loosen a rule threshold to make a test pass.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_reports.py tests/test_session_admin_service.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/session_reports.py tests/test_session_reports.py
git commit -m "feat(security): session reports and suspicious-access rules

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Reports API + Suspicious KPI

**Files:**
- Modify: `apps/accounts/session_admin_views.py` (new `SessionAdminReportViewSet`; `SessionAdminMetaViewSet.stats` adds `suspicious_24h`)
- Modify: `config/api_router.py`
- Test: `tests/test_session_admin_api.py` (append)

**Interfaces:**
- Consumes: `session_reports.build(kind, viewer, params) -> Report`, `KINDS`, `UnknownReport`, `suspicious_count_24h(viewer)` (Task 2); `_SessionAdminBase` (`caps`, `sensitive`, `paginate_queryset`, `get_paginated_response`); `sa.require`, `sa.CAP_EXPORT`, `sa.EXPORT_MAX`; `user_admin_views._export`, `_file_kind`; `audit_chain.record_admin_action`.
- Produces:
  - `GET /api/v1/session-admin/reports/` → `{kinds: [...]}`
  - `GET /api/v1/session-admin/reports/<kind>/` → the paginated envelope plus `kind`, `window: {from, to}` (ISO or null) and `summary`. `results` holds `report.row(obj)` for the page.
  - `GET /api/v1/session-admin/reports/<kind>/export/?file=csv|xlsx` → a file named `session_report_<kind>_<date>.<ext>`, with audit action `SESSION_REPORT_EXPORT` and `extra={'kind', 'filters', 'count', 'file', 'sensitive'}`
  - an unknown `<kind>` → 404
  - `GET /api/v1/session-admin/stats/` gains `suspicious_24h: int`

Routing: register `router.register(r'session-admin/reports', SessionAdminReportViewSet, basename='session-admin-report')` **before** the meta ViewSet line. The ViewSet uses `lookup_field = 'kind'` and `lookup_value_regex = '[a-z-]+'`, with `retrieve` for the report and a `detail=True` `export` action, so the routes are `reports/<kind>/` and `reports/<kind>/export/`.

- [ ] **Step 1: Append the failing tests** to `tests/test_session_admin_api.py`:

```python
from datetime import timedelta as _td

from django.utils import timezone as _tz

from apps.accounts.models import LoginAttempt as _Attempt


def _burst(user, ip='41.77.9.9'):
    now = _tz.now()
    for i in range(5):
        _Attempt.objects.create(user=user, email_hash=sessions.hash_email(user.email), ip_address=ip,
                                success=False, failure_reason='bad_credentials',
                                created_at=now - _td(minutes=i))


class TestReports:
    def test_lists_kinds(self, world):
        d = client_for(world['root']).get(BASE + 'reports/').data
        assert d['kinds'] == ['active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history']

    def test_each_kind_returns_the_envelope(self, world):
        c = client_for(world['root'])
        for kind in ('active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history'):
            r = c.get(f'{BASE}reports/{kind}/')
            assert r.status_code == 200, kind
            assert {'kind', 'window', 'summary', 'count', 'results', 'page', 'pages'} <= set(r.data), kind

    def test_unknown_kind_is_404(self, world):
        assert client_for(world['root']).get(BASE + 'reports/bogus/').status_code == 404

    def test_reports_are_org_scoped(self, world):
        _burst(world['student_b'])
        c = client_for(world['admin_a'])
        susp = c.get(BASE + 'reports/suspicious/').data
        assert susp['count'] == 0
        failed = c.get(BASE + 'reports/failed/').data
        assert failed['summary']['failures'] == 0
        hist = c.get(BASE + 'reports/history/').data
        assert {r['user']['email'] for r in hist['results']} == {'s@a.t'}
        root = client_for(world['root']).get(BASE + 'reports/suspicious/').data
        assert root['count'] >= 1

    def test_report_junk_params_never_500(self, world):
        c = client_for(world['root'])
        for kind in ('failed', 'suspicious', 'history', 'new-devices'):
            for params in ({'from': '1990-01-01'}, {'from': 'x', 'to': 'y'}, {'to': '2026-01-01', 'from': '2026-12-31'},
                           {'page': 'abc'}, {'organization': 'garbage'}):
                assert c.get(f'{BASE}reports/{kind}/', params).status_code < 500, (kind, params)

    def test_suspicious_rows_have_reason_and_masked_ip(self, world):
        _burst(world['student_a'])
        rows = client_for(world['admin_a']).get(BASE + 'reports/suspicious/').data['results']
        assert rows and all(r['reason'] for r in rows)
        assert {r['ip'] for r in rows if r['ip']} == {'41.77.x.x'}

    def test_report_export_masks_ip_and_audits(self, world):
        _burst(world['student_a'])
        r = client_for(world['admin_a']).get(BASE + 'reports/suspicious/export/', {'file': 'csv'})
        assert r.status_code == 200 and 'session_report_suspicious_' in r['Content-Disposition']
        body = b''.join(r.streaming_content).decode('utf-8-sig')
        assert '41.77.9.9' not in body and '41.77.x.x' in body
        log = AuditLog.objects.get(action='SESSION_REPORT_EXPORT')
        assert log.request_data['kind'] == 'suspicious' and log.request_data['sensitive'] is False

    def test_report_export_xlsx_for_every_kind(self, world):
        c = client_for(world['root'])
        for kind in ('active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history'):
            r = c.get(f'{BASE}reports/{kind}/export/', {'file': 'xlsx'})
            assert r.status_code == 200, kind

    def test_reports_forbidden_for_non_admins(self, world):
        assert client_for(world['teacher_a']).get(BASE + 'reports/active/').status_code == 403

    def test_stats_has_suspicious_tile(self, world):
        _burst(world['student_a'])
        d = client_for(world['admin_a']).get(BASE + 'stats/').data
        assert d['suspicious_24h'] >= 1
```

`AuditLog`, `sessions`, `world`, `client_for` and `BASE` are already imported or defined in this file from Slice B. Put the new imports at the top with the others; the `_`-prefixed aliases avoid clashing with existing names, so rename them freely if nothing clashes.

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_api.py -q -p no:cacheprovider -k "Reports or suspicious_tile"`
Expected: FAIL (404s; `KeyError: 'suspicious_24h'`).

- [ ] **Step 3: Implement** — in `apps/accounts/session_admin_views.py`, import the module with `from . import session_reports as reports`, then:

```python
class SessionAdminReportViewSet(_SessionAdminBase):
    lookup_field = 'kind'
    lookup_value_regex = '[a-z-]+'

    def _build(self, kind):
        try:
            return reports.build(kind, self.request.user, self.request.query_params)
        except reports.UnknownReport:
            raise Http404

    def list(self, request):
        return Response({'kinds': list(reports.KINDS)})

    def retrieve(self, request, kind=None):
        rep = self._build(kind)
        page = self.paginate_queryset(rep.rows)
        resp = self.get_paginated_response([rep.row(obj) for obj in page])
        resp.data.update({
            'kind': rep.kind, 'summary': rep.summary,
            'window': {'from': rep.start.isoformat() if rep.start else None,
                       'to': rep.end.isoformat() if rep.end else None},
        })
        return resp

    @action(detail=True, methods=['get'])
    def export(self, request, kind=None):
        sa.require(request.user, sa.CAP_EXPORT)
        rep = self._build(kind)
        rows = rep.rows[:sa.EXPORT_MAX]
        count = rows.count() if hasattr(rows, 'count') and not isinstance(rows, list) else len(rows)
        file_kind = _file_kind(request)
        record_admin_action(request.user, 'SESSION_REPORT_EXPORT', 'session_report', kind,
                            request=request,
                            extra={'kind': kind, 'filters': dict(request.query_params),
                                   'count': count, 'file': file_kind, 'sensitive': self.sensitive})
        it = rows.iterator(chunk_size=500) if hasattr(rows, 'iterator') else iter(rows)
        return _export(f'session_report_{kind}', rep.header, (rep.export_row(o) for o in it),
                       file_kind, 'Report')
```

In `SessionAdminMetaViewSet.stats` return `{**sa.stats(request.user), 'suspicious_24h': reports.suspicious_count_24h(request.user)}`.

In `config/api_router.py` import `SessionAdminReportViewSet` with the others and register it before the meta line.

DRF's paginator accepts a list as well as a QuerySet, so `paginate_queryset(rep.rows)` works for the list-based kinds (`concurrent`, `failed`, `suspicious`).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_api.py tests/test_session_reports.py -q -p no:cacheprovider`
Expected: all PASS. Also confirm the routes resolve: `E:/passmark/venv/Scripts/python.exe -c "import django,os;os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development');django.setup();from django.urls import resolve;print(resolve('/api/v1/session-admin/reports/new-devices/export/').func)"`

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/session_admin_views.py config/api_router.py tests/test_session_admin_api.py
git commit -m "feat(security): session report endpoints, exports and the suspicious KPI

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Reports tab, Suspicious tile, avatars, phone filter bar (`sessions.html`)

**Files:**
- Modify: `templates/admin_tools/sessions.html`
- Test: `tests/test_session_admin_pages.py` (append)

**Interfaces:**
- Consumes: `GET reports/<kind>/` → `{kind, window, summary, count, page, pages, results}`, and `reports/<kind>/export/` (Task 3). Row shapes: `active` and `history` return session rows; `new-devices` returns device rows; `concurrent` returns `{user, active_sessions, limit, over_limit, devices[], last_activity_at, actions}`; `failed` returns `{user|null, failures, reasons{bad_credentials,locked,inactive,mfa_failed}, first_at, last_at}`; `suspicious` returns `{rule, reason, user|null, ip, count, at, actions}`. `stats/` adds `suspicious_24h`. `user_ref` has `avatar` (Task 1). `AlAvatar.colorFor(name)` / `AlAvatar.initials(name)` are global (`static/js/avatar.js`, already loaded by `base.html`).
- Produces: the component state `rep = {kind, summary, window}`, `TABS` including `'reports'`, and the helpers `ruleLabel(code)`, `summaryText()` and `avatarStyle(u)`.

This page already went through one review round that found real bugs, so keep these invariants intact:
- **One `<template x-if>` per table.** Only the table matching `tab` (and, on the Reports tab, `rep.kind`) is ever rendered, so a row is never evaluated by the wrong table.
- `selectTab` **and** a report-kind change clear `rows` and `pageInfo` before loading.
- `load()` captures `tab` (and now `kind`) before the `await` and drops the response if either changed.
- aria-labels contain the visible text, and status is shown as icon + text.

- [ ] **Step 1: Append the failing tests** to `tests/test_session_admin_pages.py`:

```python
def test_reports_tab_contract():
    src = read('admin_tools/sessions.html')
    assert "'reports'" in src and 'reports/' in src
    for kind in ('active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history'):
        assert f"'{kind}'" in src, kind
    for rule in ('failed_burst_account', 'failed_burst_ip', 'success_after_failures',
                 'new_country', 'over_limit', 'many_ips'):
        assert rule in src, rule
    assert 'suspicious_24h' in src and 'ruleLabel(' in src
    # every table still lives in its own x-if
    assert src.count('<template x-if=') >= 6
    assert 'kind !== this.rep.kind' in src or 'kind === this.rep.kind' in src


def test_avatars_and_phone_filter_disclosure():
    src = read('admin_tools/sessions.html')
    assert 'al-avatar' in src and 'AlAvatar.initials(' in src and 'AlAvatar.colorFor(' in src
    assert 'aria-expanded' in src and 'filtersOpen' in src
    assert '@media (max-width: 640px)' in src or '@media (max-width:640px)' in src
    assert 'x-html' not in src
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_pages.py -q -p no:cacheprovider -k "reports_tab or avatars"`
Expected: 2 FAIL.

- [ ] **Step 3: Implement** — edit `templates/admin_tools/sessions.html`. Read the whole file first and keep every existing behaviour.

**3a. Strings.** Add `{% trans … as … %}` lines and island keys for:
- the tab: "Reports";
- the KPI tile: "Suspicious (24 h)";
- the report picker: label "Report", options "Active sessions", "Signed in on several devices", "Failed sign-ins", "Suspicious access", "New devices", "Sign-in history";
- the rule labels: "Repeated failed sign-ins (account)", "Repeated failed sign-ins (address)", "Signed in after failures", "First sign-in from a new country", "More devices than allowed", "Many different addresses";
- the columns: "Rule", "Details", "Count", "Failures", "Limit", "Devices", "First", "Last", "View user";
- the summary line: "{n} records · {from} – {to}" and "Results are incomplete — the time window had more activity than a report reads at once. Narrow the dates.";
- the toggle: "Filters";
- the failed-reason column header: "Reasons".

**3b. KPI tiles.** Replace the `<dl class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3 mb-6" …>` classes with a scoped `class="sa-kpis"`, and add this to the page `<style>`:

```css
  .sa-kpis { display: grid; gap: .75rem; grid-template-columns: repeat(auto-fit, minmax(9.5rem, 1fr)); margin-bottom: 1.5rem; }
```

Append a sixth tile: `<div class="sa-kpi"><dt>{{ t_k_suspicious }}</dt><dd x-text="fmt(stats.suspicious_24h)">—</dd></div>`.

**3c. Tabs and state.** Set `TABS: ['sessions', 'devices', 'attempts', 'reports']`, add `reports` to `tabLabel()`, and add state `rep: { kind: 'suspicious', summary: {}, window: {} }` and `filtersOpen: false`. In `init()`, accept `?tab=reports&kind=<kind>` (validate `kind` against the six slugs). Add:

```js
    REPORTS: ['active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history'],
    WINDOWED: ['failed', 'suspicious', 'new-devices', 'history'],
    selectReport(kind) {
      if (this.rep.kind === kind) return;
      this.rep = { kind, summary: {}, window: {} };
      this.rows = []; this.pageInfo = { count: 0, page: 1, pages: 1 };
      this.load(1);
    },
    ruleLabel(code) { return ({ failed_burst_account: I.ruleAccount, failed_burst_ip: I.ruleIp,
      success_after_failures: I.ruleSuccess, new_country: I.ruleCountry, over_limit: I.ruleLimit,
      many_ips: I.ruleIps })[code] || code; },
    summaryText() {
      const w = this.rep.window || {};
      return I.summary.replace('{n}', this.fmt(this.pageInfo.count))
        .replace('{from}', w.from ? this.fmtTime(w.from) : '—').replace('{to}', w.to ? this.fmtTime(w.to) : '—');
    },
    avatarStyle(u) { return u && u.avatar ? '' : 'background:' + AlAvatar.colorFor((u && u.name) || '?'); },
```

**3d. `load()`.** Capture `const tab = this.tab, kind = this.rep.kind;` before the `await`. When `tab === 'reports'`, request `API + 'reports/' + kind + '/?' + params` (send only `organization`, plus `from`/`to` when `WINDOWED.includes(kind)`, `page`, `page_size`), and on success also set `this.rep.summary = d.summary || {}; this.rep.window = d.window || {};`. Drop the response when `tab !== this.tab || kind !== this.rep.kind`. Keep `history.replaceState` building `?tab=…` (and `&kind=…` on the Reports tab, `&q=…` if set). `download()` on the Reports tab calls `API + 'reports/' + kind + '/export/?…'`.

**3e. Filter bar.** On the Reports tab, hide the regular filter fields. Inside the same `<form>`, show:
- a "Report" `<select id="sa-report" x-model="rep.kind" @change="selectReport($event.target.value)">` with the six options;
- the organisation select;
- From / To, only when `WINDOWED.includes(rep.kind)`;
- Apply.

Use `x-show` only for these form controls; that's safe because they don't read row data. Above the form, add a phone-only toggle:

```django
      <button type="button" class="al-btn al-btn-secondary al-btn-sm sa-filter-toggle" :aria-expanded="filtersOpen ? 'true' : 'false'"
              aria-controls="sa-filter-form" @click="filtersOpen = !filtersOpen">{{ t_filters }}</button>
```

Give the form `id="sa-filter-form"` and `:class="{ 'sa-filters--collapsed': !filtersOpen }"`, and add this CSS:

```css
  .sa-filter-toggle { display: none; margin-bottom: .5rem; }
  @media (max-width: 640px) {
    .sa-filter-toggle { display: inline-flex; }
    .sa-filters--collapsed { display: none; }
  }
```

Desktop is unaffected: the form is always visible there.

**3f. Summary and truncation.** On the Reports tab, below the filter bar, show `<p class="sa-note" x-text="summaryText()"></p>` and, when `rep.summary.truncated`, a `<p class="sa-note" role="status">` with the truncation sentence.

**3g. Tables.** Widen the existing `x-if`s:
- sessions table: `x-if="tab === 'sessions' || (tab === 'reports' && ['active', 'history'].includes(rep.kind))"`
- devices table: `x-if="tab === 'devices' || (tab === 'reports' && rep.kind === 'new-devices')"`

Add three new tables, each in its own `<template x-if="tab === 'reports' && rep.kind === '…'">` with exactly one `<table class="w-full text-sm al-table-cards">` root:
- **concurrent:** User · Active sessions (`r.active_sessions`, plus "/ limit" when `r.limit`; ⚠ icon + text when `r.over_limit`) · Devices (`r.devices.join(', ')`, `al-col-lo`) · Last activity · a "View user" link (`/admin-tools/users/<id>/`, `al-btn al-btn-ghost al-btn-sm`).
- **failed:** User (or `I.unknownAccount`) · Failures · Reasons (`al-col-lo`; non-zero `reasonLabel(code) + ' ' + n`, comma-joined) · First (`al-col-lo`) · Last.
- **suspicious:** Time · Rule (`ruleLabel(r.rule)`, with a ⚠ glyph that is `aria-hidden`) · Details (`r.reason` via `x-text`) · User (or `I.unknownAccount`) · Network (`r.ip || '—'`, `al-col-lo`) · a "View user" link when `r.user`.

Every `<td>` gets `data-label`.

**3h. Avatars.** In the user cell of every table that shows a user (sessions, devices, attempts, concurrent, failed, suspicious), wrap the existing name/email in:

```django
<div class="flex items-center gap-2 min-w-0">
  <span class="al-avatar al-avatar-sm" aria-hidden="true" :style="avatarStyle(r.user)">
    <template x-if="r.user && r.user.avatar"><img :src="r.user.avatar" alt="" loading="lazy"></template>
    <template x-if="!(r.user && r.user.avatar)"><span x-text="AlAvatar.initials((r.user && r.user.name) || '?')"></span></template>
  </span>
  <div class="min-w-0">…existing name + email markup…</div>
</div>
```

Use null-safe access (`r.user && …`) for the tables where `user` can be null (attempts, failed, suspicious). The classes above already appear in `templates/admin_tools/users.html`, so they're in the build.

- [ ] **Step 4: Tailwind check.** Build with the main repo binary to a temp file, both with and without your edit (e.g. `git show HEAD:templates/admin_tools/sessions.html` into a temporary copy of the templates tree, or `git archive HEAD | tar -x -C <tmp>`). The two outputs must be byte-identical. If they differ, move the new utility into the scoped `<style>`. Never commit `static/css/tailwind.css`.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_pages.py tests/test_alpine_single_init.py tests/test_pages.py tests/test_shell_chrome.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add templates/admin_tools/sessions.html tests/test_session_admin_pages.py
git commit -m "feat(security): Reports tab, suspicious KPI, avatars and phone filter bar in the session console

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Catalogs, CLAUDE.md, full verification

**Files:**
- Modify: `locale/**/django.po` (regenerated), `CLAUDE.md` (§0)

- [ ] **Step 1: Catalogs.** Run `E:/passmark/venv/Scripts/python.exe manage.py al_makemessages` and then `E:/passmark/venv/Scripts/python.exe manage.py bootstrap_translations --compile-only`, with no machine translation. Check that no msgid was removed and no existing translation was lost. Compare `grep -c '^msgid '` before and after for fr, kri and ar; the count may only grow, apart from strings this slice deliberately removed. Also confirm the new Python `ngettext` strings from `session_reports.py` appear with their plural forms.

- [ ] **Step 2: CLAUDE.md.** In §0, directly after the "Session & device admin" bullet, add:

```markdown
- **Session reports (`apps/accounts/session_reports.py`, `/api/v1/session-admin/reports/<kind>/`)**
  — `active`, `concurrent`, `failed`, `suspicious`, `new-devices`, `history`, computed at
  request time from `session_admin`'s scoped querysets (never from raw `LoginSession`/
  `LoginAttempt` managers — that would leak other organisations). Suspicious rules and their
  thresholds live in that module only (5 failures / 15 min per account or IP; success after
  3 failures in 15 min; first sign-in from a new country for an existing user; a
  `concurrent_limit` eviction; 3 addresses / 1 h); each flag's `reason` is translated text
  that must never contain an IP. Windows are clamped to 92 days and each rule reads at most
  `SOURCE_CAP` rows (`summary.truncated`). "Live" sessions mean `session_admin.live_q()` —
  use it instead of `status='active'`. Exports write `SESSION_REPORT_EXPORT`. Tests:
  `tests/test_session_reports.py`.
```

- [ ] **Step 3: Verify**, in order:
1. `E:/passmark/venv/Scripts/python.exe manage.py makemigrations --check --dry-run` → "No changes detected" (this slice adds no migration).
2. `E:/passmark/venv/Scripts/python.exe manage.py check` → clean.
3. `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_reports.py tests/test_session_admin_service.py tests/test_session_admin_api.py tests/test_session_admin_pages.py tests/test_session_hardening.py tests/test_session_core.py tests/test_session_enforcement.py tests/test_session_login.py tests/test_session_tokens.py tests/test_session_client.py tests/test_session_net_labels.py tests/test_user_admin_console.py tests/test_mfa.py tests/test_alpine_single_init.py tests/test_pages.py tests/test_shell_chrome.py -q -p no:cacheprovider` → all PASS.
4. Full suite: `E:/passmark/venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfE` in the background, with a long timeout. If it's killed for memory, run it in halves. The expected pre-existing failures are `test_upload_scanning::test_upload_handler_settings`, `test_ui_primitives::test_auth_base_duplicated_blocks_match_base_html`, and the `test_content_variants` / `test_slides` media-fixture failures. Analyse anything else.
5. Tailwind: `git diff --stat static/css/tailwind.css` is empty.

- [ ] **Step 4: Commit**

```bash
git add locale CLAUDE.md
git commit -m "chore(i18n): session report strings; docs(claude): session report rules

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## After this plan

Slice D adds:
- the `security.sessions` policy UI in `/admin-tools/security/` (limits, idle and lifetime, new-device step-up, the suspicious-alert toggle);
- user notifications (new device, revoked, signed out everywhere, limit eviction, suspicious sign-in), evaluating rules 2 and 3 at sign-in through `session_reports`' rule helpers;
- the self-service "Where you're signed in" list on `/settings/`.
