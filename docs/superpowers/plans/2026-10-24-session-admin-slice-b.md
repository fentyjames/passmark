# Session & Device Admin (Slice B) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Super admins and authorised audit admins get `/admin-tools/sessions/`. It lists login sessions, registered devices and login attempts, with filters, pagination and CSV/Excel export. From it they can revoke a session, deactivate a device, or sign a user out everywhere, each with a reason, scoped by organisation and recorded in the audit chain.

**Architecture:** One service module, `apps/accounts/session_admin.py`, owns capabilities, scoping, filtering, IP masking, row shaping and the mutation guard. It reuses `user_admin.capabilities()` / `scoped_users()` and Slice A's `sessions.revoke` / `revoke_all_for_user` / `deactivate_device`. A thin DRF layer (`session_admin_views.py`) exposes it at `/api/v1/session-admin/`. One Alpine page (`templates/admin_tools/sessions.html`) and a panel on the user detail page consume it. Task 1 first closes the Slice A review carry-overs that this slice relies on.

**Tech Stack:** Django 5, DRF, simplejwt, Channels, Alpine.js 3, the committed Tailwind build, pytest-django (SQLite + LocMem).

**Spec:** `docs/superpowers/specs/2026-10-23-session-device-monitoring-design.md` (§3 decision 1, §6, §7 first half, §9, §10). Slice A is merged (`3e6095d`). Slice C (reports, suspicious rules) and Slice D (policy UI, notifications, "Where you're signed in") come later.

## Global Constraints

- Python: `E:/passmark/venv/Scripts/python.exe`, run from the worktree root `E:/passmark-session-core` (branch `feat/session-admin`, already created off `main` @ `3e6095d`). The worktree has no venv; `logs/` exists.
- Never use `git stash`. Always `git add` explicit paths. Keep each file's existing line endings.
- Commits: Conventional Commits with a scope (`feat(security): …`), ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Capabilities** (spec §3.1): superadmin has everything. `auditor` and `admin` get `view` + `export` by default (via `user_admin.capabilities`), scoped to their organisation. **Revoke / deactivate / revoke-all** need the new grantable permission `accounts.sessionadmin_revoke`, which only an auditor or admin can hold; superadmins have it by role. Mutations apply only to targets with a **strictly lower** role, unless the actor is a superadmin, and **never** to the actor's own account.
- Out-of-scope targets → **404**; a role or capability refusal → **403**; an already-ended session or already-deactivated device → **409**; a missing or short reason, or `confirm` not true → **400**. Errors keep the `{detail, status_code, error_type}` shape.
- Reason: required, 3–500 chars, stored in the audit row as `reason`.
- Audit actions: `SESSION_REVOKED`, `SESSIONS_REVOKED_ALL`, `DEVICE_DEACTIVATED` (written by Slice A's services); exports write `SESSION_EXPORT` / `DEVICE_EXPORT` / `LOGIN_ATTEMPT_EXPORT` via `record_admin_action`, with `extra={'filters', 'count', 'file', 'sensitive'}`.
- **Never** serialise or export `refresh_jtis`, `fingerprint_hash`, `email_hash`, tokens, passwords or MFA secrets.
- **IP addresses:** shown in full only with capability `view_sensitive` (from `user_admin`'s `CAP_VIEW_SENSITIVE`). Otherwise IPv4 is masked to `a.b.x.x` and IPv6 to its `/48` network (`2001:db8:1::/48`). The `ip` filter is ignored unless the viewer has `view_sensitive`.
- Exports: `?file=csv|xlsx` (never `?format=`), using `user_admin_views._export` (CSV formula escaping is built in), capped at **50 000** rows.
- Pagination: `utils.pagination.StandardPagination` (page size 20, `?page_size=` up to 100). List responses are `{count, next, previous, page, pages, page_size, results}`.
- Device labels are *reported* values. The Devices tab says: "A device is a browser or app install that presented the same device ID — not a verified physical device."
- Admin mutations are **online-only** (no outbox): the UI disables them while `navigator.onLine` is false and says why.
- UI: `--t-*` tokens / mapped utilities, no raw hex; `.al-btn` hierarchy (one primary per view, destructive actions use `al-btn-danger`); `.al-field` controls with real `<label for>`; `.al-table-cards` for tables (≤640px cards) and `.al-col-lo` for low-priority columns (never `hidden md:*`); icon-only buttons get `aria-label`; status shown as icon + text, never colour alone; ≥44px targets; `x-cloak` on anything that would flash. **Never** `x-init="init()"`. Reach `Auth` as `Auth`, never `window.Auth`.
- No new Tailwind utility classes. Use existing classes plus a scoped `<style>` block with `--t-*` tokens, like `users.html`, so no CSS rebuild is needed. If you add one anyway: `npm run build:css`, bump `?v=` in both `base.html` and `accounts/auth_base.html`, and commit the CSS.
- i18n: every user-facing string goes through `{% trans %}` / `{% blocktrans %}` (templates) or `gettext_lazy as _` (Python). JS strings come in through the page's `i18n_script` island, like `users.html`.
- After template edits, restart any running server before checking by hand (template cache).

## Review Focus

1. **An org-bound auditor or admin poking at IDs from another organisation** (session, device or user UUIDs in revoke URLs, `?organization=` for a foreign org) → 404 or an empty list, never a row or a mutation. Pinned in Task 3 (`test_org_admin_cannot_see_other_org`, `test_foreign_org_filter_is_empty`) and Task 5 (`test_revoke_out_of_scope_is_404`).
2. **An admin trying to act on a peer, a superadmin, or themself** → 403, and the server-computed `actions.revoke` flag is false so the UI hides the button. Pinned in Task 2 (`test_can_revoke_matrix`) and Task 5 (`test_admin_cannot_revoke_peer_or_self`).
3. **A viewer without `view_sensitive` trying to learn full IPs** via the list, an export or the `ip` filter → only masked values, and the filter is ignored. Pinned in Task 2 (`test_mask_ip`), Task 3 (`test_ip_masked_and_filter_ignored_without_sensitive`) and Task 4 (`test_export_masks_ip_without_sensitive`).
4. **Double-clicking Revoke, or revoking a session that just ended** → one audit row, then 409, never a 500. Pinned in Task 5 (`test_revoke_ended_session_is_409`).
5. **Junk query parameters** (`?page=abc`, `?from=not-a-date`, `?organization=garbage`, `?status=bogus`) → ignored or an empty result, never a 500. Pinned in Task 3 (`test_junk_filters_never_500`).

## File Structure

| File | Responsibility |
|---|---|
| `apps/accounts/sessions.py` | Task 1: carry-over hardening (on_commit side effects, atomic lockout reset, bulk blacklist, device race) |
| `apps/accounts/models.py` | Task 1: `LoginAttemptQuerySet` guard; Task 2: `sessionadmin_revoke` permission |
| `apps/accounts/migrations/0009_sessionadmin_permission.py` (generated) | permission row |
| `apps/accounts/admin.py` | Task 1: `LoginSessionAdmin.has_delete_permission = False` |
| `templates/base.html` | Task 1: cross-tab check `cur && cur !== r`; Task 6: sidebar links |
| `apps/accounts/session_admin.py` (new) | capabilities, guard, scoping, filters, masking, row shaping, stats |
| `apps/accounts/session_admin_views.py` (new) | DRF ViewSets: meta, sessions, devices, attempts, users |
| `config/api_router.py` | register the ViewSets |
| `templates/admin_tools/sessions.html` (new) | the dashboard page |
| `config/urls.py` | `/admin-tools/sessions/` route |
| `templates/admin_tools/user_detail.html` | Task 7: "Sign-in sessions" panel |
| `locale/**` | Task 8: regenerated catalogs |
| `CLAUDE.md` | Task 8: §0 entry |
| `tests/test_session_hardening.py`, `tests/test_session_admin_service.py`, `tests/test_session_admin_api.py`, `tests/test_session_admin_pages.py` | tests |

---

### Task 1: Slice A carry-over hardening

These are findings from Slice A's reviews that were deferred to this slice. This slice builds admin actions on these code paths, so they get fixed first.

**Files:**
- Modify: `apps/accounts/sessions.py` (`_resolve_device`, `_enforce_limit` call site, the lockout reset in `open_session`, `_blacklist`, `revoke_all_for_user`)
- Modify: `apps/accounts/models.py` (`LoginAttempt` manager), `apps/accounts/admin.py` (`LoginSessionAdmin`), `templates/base.html` (`_doRefresh`, ~line 2522)
- Modify: `tests/test_session_client.py` (`test_base_refresh_tolerates_another_tab_rotating`)
- Test: `tests/test_session_hardening.py` (new)

**Interfaces:**
- Consumes: Slice A's `sessions.open_session`, `revoke`, `revoke_all_for_user`, `hash_device_token`, `LoginSession`, `LoginAttempt`, `Device`.
- Produces: `LoginAttemptQuerySet` (on `LoginAttempt.objects`), whose `.update()` raises `LoginAttemptImmutable` and whose `.delete()` still works for the purge. No public signature changes.

Design notes:
- **Do not use `transaction.on_commit`** for `_end`'s side effects. pytest-django runs each test inside a transaction that never commits, so on-commit callbacks never fire, and Slice A's revoke tests would start failing. Instead, `open_session` commits the new session first and then runs `_enforce_limit` in its own short `transaction.atomic()`. A failure after an eviction can then no longer roll back the eviction's DB change while leaving its `'dead'` cache marker behind.
- The lockout reset becomes an unconditional `filter(pk=...).update(...)`, so it isn't fooled by a stale in-memory counter.
- Device creation races are absorbed with a savepoint plus re-fetch on `IntegrityError` (`unique_together = ['user', 'device_id']`).

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_hardening.py`:

```python
"""Slice A review carry-overs, fixed before the admin console builds on them."""
from unittest import mock

import pytest
from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import sessions
from apps.accounts.admin import LoginSessionAdmin
from apps.accounts.models import Device, LoginAttempt, LoginAttemptImmutable, LoginSession

User = get_user_model()
PW = 'Passw0rd!23'
rf = RequestFactory()


@pytest.fixture
def user(db):
    return User.objects.create_user(email='h@passmark.test', password=PW,
                                    first_name='H', last_name='T', role='student')


def open_(user, device='d1'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR='192.168.1.20'),
                                 device_hash=sessions.hash_device_token(device))


@pytest.mark.django_db
class TestAttemptsStayImmutable:
    def test_queryset_update_is_refused(self):
        LoginAttempt.objects.create(email_hash='x' * 64, success=False)
        with pytest.raises(LoginAttemptImmutable):
            LoginAttempt.objects.all().update(success=True)

    def test_bulk_update_is_refused(self):
        a = LoginAttempt.objects.create(email_hash='x' * 64, success=False)
        a.success = True
        with pytest.raises(LoginAttemptImmutable):
            LoginAttempt.objects.bulk_update([a], ['success'])

    def test_queryset_delete_still_works_for_the_purge(self):
        LoginAttempt.objects.create(email_hash='x' * 64, success=False)
        assert LoginAttempt.objects.all().delete()[0] == 1


@pytest.mark.django_db
class TestOpenSessionHardening:
    def test_lockout_reset_ignores_stale_in_memory_counter(self, user):
        stale = User.objects.get(pk=user.pk)                    # loaded while count is 0
        User.objects.filter(pk=user.pk).update(failed_login_attempts=4)
        sessions.open_session(stale, rf.post('/', REMOTE_ADDR='10.0.0.1'), device_hash='')
        user.refresh_from_db()
        assert user.failed_login_attempts == 0 and user.locked_until is None

    def test_concurrent_first_login_from_same_device_is_absorbed(self, user):
        h = sessions.hash_device_token('race')
        # the "other request" already inserted the row; our lookup ran just before it
        existing = Device.objects.create(user=user, device_id='web:' + h[:16],
                                         fingerprint_hash=h, platform='web')
        real_filter = Device.objects.filter
        calls = {'n': 0}

        def first_lookup_misses(*a, **kw):
            calls['n'] += 1
            return Device.objects.none() if calls['n'] == 1 else real_filter(*a, **kw)

        with mock.patch.object(Device.objects, 'filter', side_effect=first_lookup_misses):
            _, s = sessions.open_session(user, rf.post('/', REMOTE_ADDR='10.0.0.1'), device_hash=h)
        assert Device.objects.filter(user=user, fingerprint_hash=h).count() == 1
        assert s.device_id == existing.id and s.is_new_device is False

    def test_failure_after_eviction_does_not_mark_the_survivor_dead(self, user, monkeypatch):
        base = sessions.policy()
        monkeypatch.setattr(sessions, 'policy', lambda: {**base, 'limit_student': 1})
        _, first = open_(user, 'a')
        with mock.patch.object(sessions, 'record_attempt', side_effect=RuntimeError('boom')):
            with pytest.raises(RuntimeError):
                open_(user, 'b')
        # the failed sign-in left nothing behind and did not evict the live session
        assert sessions.is_active(first.id)
        assert LoginSession.objects.filter(user=user).count() == 1


@pytest.mark.django_db
class TestRevokeAllBulk:
    def test_skips_expired_outstanding_tokens_and_keeps_kept_session(self, user):
        from django.utils import timezone
        from datetime import timedelta
        old = RefreshToken.for_user(user)
        OutstandingToken.objects.filter(jti=old['jti']).update(
            expires_at=timezone.now() - timedelta(days=1))
        r_keep, keep = open_(user, 'keep')
        r_kill, kill = open_(user, 'kill')
        assert sessions.revoke_all_for_user(None, user, reason='user_other_devices',
                                            keep_sid=keep.id, audit=False) == 1
        assert not BlacklistedToken.objects.filter(token__jti=old['jti']).exists()
        assert BlacklistedToken.objects.filter(token__jti=r_kill['jti']).exists()
        assert not BlacklistedToken.objects.filter(token__jti=r_keep['jti']).exists()

    def test_kept_session_rotated_mid_revoke_survives(self, user):
        r_keep, keep = open_(user, 'keep')
        open_(user, 'kill')
        rotated = RefreshToken.for_user(user)               # simulates a rotation landing late
        real_end = sessions._end

        def end_then_rotate(s, *a, **kw):
            out = real_end(s, *a, **kw)
            sessions.record_rotation(keep.id, rotated['jti'])
            return out

        with mock.patch.object(sessions, '_end', side_effect=end_then_rotate):
            sessions.revoke_all_for_user(None, user, reason='user_other_devices',
                                         keep_sid=keep.id, audit=False)
        assert not BlacklistedToken.objects.filter(token__jti=rotated['jti']).exists()


class TestAdmin:
    def test_login_sessions_cannot_be_deleted_from_django_admin(self):
        assert LoginSessionAdmin.has_delete_permission(LoginSessionAdmin, request=None) is False


@pytest.mark.django_db(transaction=True)
def test_revoke_closes_a_live_notification_socket(user):
    from channels.testing import WebsocketCommunicator
    from config.asgi import application

    refresh, s = open_(user)

    async def run():
        comm = WebsocketCommunicator(application, f'/ws/chat-notify/?token={refresh.access_token}')
        connected, _ = await comm.connect()
        assert connected
        await database_sync_to_async(sessions.revoke)(None, s, reason='admin', audit=False)
        out = await comm.receive_output(timeout=5)
        assert out['type'] == 'websocket.close' and out.get('code') == 4401
        await comm.wait()

    async_to_sync(run)()
```

Change `tests/test_session_client.py::test_base_refresh_tolerates_another_tab_rotating` so that its two assertions look for `cur && cur !== r` instead of `localStorage.getItem('refresh_token') !== r`. Add one more assertion that the block contains `const cur = localStorage.getItem('refresh_token')`.

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_hardening.py tests/test_session_client.py -q -p no:cacheprovider`
Expected: the queryset-update, bulk-update, stale-counter, device-race, eviction-rollback, expired-token, mid-revoke-rotation, admin-delete and client tests FAIL. The purge-delete test and the socket test may already pass, which is fine: they pin behaviour this task must not break.

- [ ] **Step 3: Implement**

`apps/accounts/models.py` — directly above `class LoginAttempt`:

```python
class LoginAttemptQuerySet(models.QuerySet):
    """Rows are insert-only: no bulk edits. Queryset delete stays available
    because the retention purge (sessions.purge_old_records) uses it."""
    def update(self, **kwargs):
        raise LoginAttemptImmutable('Login attempts are insert-only.')

    def bulk_update(self, objs, fields, batch_size=None):
        raise LoginAttemptImmutable('Login attempts are insert-only.')
```

Inside `class LoginAttempt`, before `class Meta`, add `objects = LoginAttemptQuerySet.as_manager()`. Move `class LoginAttemptImmutable` above the new queryset if it is currently defined after it. Confirm `makemigrations --check --dry-run` still says "No changes detected": a plain `as_manager()` does not produce a migration.

`apps/accounts/sessions.py`:

1. In `_resolve_device`, replace the final `Device.objects.create(...)` / `return device, True` with:

```python
    try:
        with transaction.atomic():            # savepoint: a lost race must not poison the caller
            device = Device.objects.create(
                user=user, device_id='web:' + device_hash[:16],
                device_name=f"{labels['browser']} · {labels['os']}"[:255],
                device_type=labels['device_type'], platform='web', ip_address=ip,
                user_agent=user_agent, fingerprint_hash=device_hash,
                first_seen_at=now, last_seen_at=now)
    except IntegrityError:                    # same browser signed in twice at once
        device = Device.objects.get(user=user, fingerprint_hash=device_hash)
        return device, False
    return device, True
```

Add `from django.db import IntegrityError` (next to the existing `transaction` import). Also change the reactivation comment `# deactivated earlier: it comes back as a new, untrusted-until-seen device` to `# deactivated earlier: it comes back as a new device (is_new → MFA step-up applies)`.

2. In `open_session`: delete the `_enforce_limit(user, session, now, pol)` line from inside the `with transaction.atomic():` block. Replace the `if user.failed_login_attempts or user.locked_until:` block with:

```python
        type(user).objects.filter(pk=user.pk).update(failed_login_attempts=0, locked_until=None)
        user.failed_login_attempts, user.locked_until = 0, None
```

Directly after the atomic block (before the `cache.set(...)` line) add:

```python
    # Outside the sign-in transaction: an eviction must never be rolled back
    # while its 'dead' cache marker and socket close have already gone out.
    with transaction.atomic():
        _enforce_limit(user, session, now, pol)
```

3. Replace `_blacklist` with:

```python
def _blacklist(jtis=None, user=None, exclude_jtis=()):
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    qs = OutstandingToken.objects.filter(blacklistedtoken__isnull=True,
                                         expires_at__gt=timezone.now())
    qs = qs.filter(jti__in=jtis) if jtis is not None else qs.filter(user=user)
    if exclude_jtis:
        qs = qs.exclude(jti__in=list(exclude_jtis))
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=t) for t in qs.only('id')], ignore_conflicts=True)
```

(An expired token is already refused by its own `exp`, so it doesn't need a blacklist row.)

4. In `revoke_all_for_user`, re-read the kept session's jtis **after** ending the others, so a rotation that lands in between isn't blacklisted:

```python
def revoke_all_for_user(actor, user, *, reason, note='', request=None, keep_sid=None, audit=True):
    qs = LoginSession.objects.filter(user=user, status=LoginSession.STATUS_ACTIVE)
    if keep_sid:
        qs = qs.exclude(pk=keep_sid)
    n = sum(1 for s in list(qs) if _end(s, LoginSession.STATUS_REVOKED, reason=reason,
                                         note=note, actor=actor))
    keep_jtis = []
    if keep_sid:
        keep_jtis = list(LoginSession.objects.filter(pk=keep_sid)
                         .values_list('refresh_jtis', flat=True).first() or [])
    # also kills tokens minted before sessions existed (no sid, no LoginSession row)
    _blacklist(user=user, exclude_jtis=keep_jtis)
    if audit:
        record_admin_action(actor, 'SESSIONS_REVOKED_ALL', 'user', user.pk, reason=note,
                            request=request,
                            extra={'sessions_revoked': n, 'revoke_reason': reason})
    return n
```

`apps/accounts/admin.py` — in `LoginSessionAdmin` add:

```python
    def has_delete_permission(self, request, obj=None):
        return False   # end sessions through sessions.revoke (blacklist + cache + sockets)
```

`templates/base.html` — in `_doRefresh`, replace `if (localStorage.getItem('refresh_token') !== r) return true;` with:

```js
        // another tab already rotated it: retry with the new token (but a
        // removed token means the user signed out — fall through to sign-out)
        const cur = localStorage.getItem('refresh_token');
        if (cur && cur !== r) return true;
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_hardening.py tests/test_session_client.py tests/test_session_core.py tests/test_session_login.py tests/test_session_tokens.py tests/test_session_enforcement.py -q -p no:cacheprovider` and `E:/passmark/venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: all PASS; "No changes detected". If the WebSocket test can't connect, read `config/asgi.py`. The stack is `AuthMiddlewareStack(JWTAuthMiddleware(URLRouter(...)))` with no origin validator, so a connect failure is a real bug to report, not something to code around.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/sessions.py apps/accounts/models.py apps/accounts/admin.py templates/base.html tests/test_session_hardening.py tests/test_session_client.py
git commit -m "fix(security): harden session core before the admin console builds on it

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Capabilities, scoping, masking and row shaping (`session_admin.py`)

**Files:**
- Create: `apps/accounts/session_admin.py`
- Modify: `apps/accounts/models.py` (`User.Meta.permissions`)
- Create (generated): `apps/accounts/migrations/0009_sessionadmin_permission.py`
- Test: `tests/test_session_admin_service.py`

**Interfaces:**
- Consumes: `user_admin.capabilities(user)`, `user_admin.CAP_VIEW|CAP_EXPORT|CAP_VIEW_SENSITIVE`, `user_admin.is_superadmin(user)`, `user_admin.scoped_users(viewer)`, `user_admin.AdminActionDenied` (a DRF `PermissionDenied`, 403); `sessions.hash_email`; `ua.parse`; models `LoginSession`, `LoginAttempt`, `Device`, `User`.
- Produces (Tasks 3–7 rely on these exact names):
  - constants `CAP_VIEW='view'`, `CAP_EXPORT='export'`, `CAP_VIEW_SENSITIVE='view_sensitive'`, `CAP_REVOKE='revoke'`, `REVOKE_PERM='accounts.sessionadmin_revoke'`, `EXPORT_MAX=50000`
  - `capabilities(user) -> frozenset[str]`, `require(user, cap) -> None` (raises `AdminActionDenied`)
  - `can_act_on(actor, target, caps=None) -> bool`, `check_can_act(actor, target) -> None` (raises `AdminActionDenied`)
  - `clean_reason(data) -> str` (raises DRF `ValidationError` with `{'reason': …}` or `{'confirm': …}`)
  - `scoped_sessions(viewer)`, `scoped_devices(viewer)`, `scoped_attempts(viewer)` → querysets
  - `filter_sessions(qs, params, *, sensitive)`, `filter_devices(qs, params)`, `filter_attempts(qs, params, *, sensitive)` → ordered querysets
  - `mask_ip(ip, sensitive) -> str | None`, `user_ref(user) -> {id, name, email, role, organization}`
  - `session_row(s, viewer, caps) -> dict`, `device_row(d, viewer, caps) -> dict`, `attempt_row(a, caps) -> dict`
  - `stats(viewer) -> dict` with keys `active_sessions`, `users_with_concurrent_sessions`, `failed_logins_24h`, `new_devices_7d`, `locked_accounts`
  - `SESSION_HEADER`, `DEVICE_HEADER`, `ATTEMPT_HEADER` (lists) and `session_export_row(s, caps)`, `device_export_row(d, caps)`, `attempt_export_row(a, caps)` → lists

Rules this module encodes:
- **Unknown-account attempts** (`LoginAttempt.user` is NULL) belong to no organisation, so only **platform-level** viewers see them: superadmins, and auditors/admins with no organisation.
- Rows carry a server-computed `actions` dict (`{'revoke': bool}` / `{'deactivate': bool}`), so the UI shows a button only when the server would accept the action.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_admin_service.py`:

```python
"""session_admin: capabilities, guard, scoping, filters, masking, row shape."""
from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts import session_admin as sa
from apps.accounts import sessions
from apps.accounts.models import Device, LoginAttempt, LoginSession, Organization, User

pytestmark = pytest.mark.django_db
rf = RequestFactory()
FORBIDDEN = {'refresh_jtis', 'fingerprint_hash', 'email_hash', 'token', 'password', 'secret_enc'}


def mk(email, role, org=None):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name=email.split('@')[0],
                                    last_name='T', role=role, organization=org)


def grant(user):
    user.user_permissions.add(Permission.objects.get(codename='sessionadmin_revoke',
                                                     content_type__app_label='accounts'))
    return User.objects.get(pk=user.pk)          # fresh instance: has_perm caches


def sign_in(user, device='d', ip='192.168.1.20'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip),
                                 device_hash=sessions.hash_device_token(device))[1]


@pytest.fixture
def org_a():
    return Organization.objects.create(name='Org A', slug='org-a')


@pytest.fixture
def org_b():
    return Organization.objects.create(name='Org B', slug='org-b')


class TestCapabilities:
    def test_matrix(self, org_a):
        assert sa.capabilities(mk('s@x.t', 'student')) == frozenset()
        assert sa.capabilities(mk('t@x.t', 'teacher')) == frozenset()
        assert sa.capabilities(mk('au@x.t', 'auditor', org_a)) == {'view', 'export'}
        assert sa.capabilities(mk('ad@x.t', 'admin', org_a)) == {'view', 'export'}
        assert sa.capabilities(grant(mk('ad2@x.t', 'admin', org_a))) == {'view', 'export', 'revoke'}
        assert sa.capabilities(grant(mk('au2@x.t', 'auditor', org_a))) == {'view', 'export', 'revoke'}
        assert sa.capabilities(grant(mk('t2@x.t', 'teacher'))) == frozenset()
        assert sa.capabilities(mk('root@x.t', 'superadmin')) == {'view', 'export', 'view_sensitive', 'revoke'}

    def test_suspended_viewer_has_nothing(self):
        boss = mk('root@x.t', 'superadmin')
        boss.status = 'suspended'
        boss.save(update_fields=['status'])
        assert sa.capabilities(boss) == frozenset()

    def test_can_revoke_matrix(self, org_a):
        root = mk('root@x.t', 'superadmin')
        root2 = mk('root2@x.t', 'superadmin')
        admin = grant(mk('ad@x.t', 'admin', org_a))
        admin2 = mk('ad2@x.t', 'admin', org_a)
        auditor = grant(mk('au@x.t', 'auditor', org_a))
        teacher = mk('t@x.t', 'teacher', org_a)
        student = mk('s@x.t', 'student', org_a)
        assert sa.can_act_on(root, admin) and sa.can_act_on(root, root2)
        assert not sa.can_act_on(root, root)
        assert sa.can_act_on(admin, student) and sa.can_act_on(admin, teacher)
        assert not sa.can_act_on(admin, admin2) and not sa.can_act_on(admin, root)
        assert not sa.can_act_on(admin, admin)
        assert sa.can_act_on(auditor, student) and not sa.can_act_on(auditor, teacher)
        assert not sa.can_act_on(mk('ad3@x.t', 'admin', org_a), student)    # no grant
        with pytest.raises(sa.user_admin.AdminActionDenied):
            sa.check_can_act(admin, admin2)


class TestReason:
    def test_clean_reason(self):
        assert sa.clean_reason({'reason': '  lost phone ', 'confirm': True}) == 'lost phone'
        for bad in ({'reason': 'x', 'confirm': True}, {'confirm': True}, {'reason': None, 'confirm': True},
                    {'reason': 'lost phone'}, {'reason': 'lost phone', 'confirm': 'yes'}):
            with pytest.raises(sa.ValidationError):
                sa.clean_reason(bad)
        assert len(sa.clean_reason({'reason': 'y' * 900, 'confirm': True})) == 500


class TestMasking:
    def test_mask_ip(self):
        assert sa.mask_ip('41.77.12.9', False) == '41.77.x.x'
        assert sa.mask_ip('41.77.12.9', True) == '41.77.12.9'
        assert sa.mask_ip('2001:db8:1:2::5', False) == '2001:db8:1::/48'
        assert sa.mask_ip(None, False) is None and sa.mask_ip('junk', False) is None


class TestScoping:
    def test_org_admin_sees_only_own_org(self, org_a, org_b):
        a_student, b_student = mk('sa@x.t', 'student', org_a), mk('sb@x.t', 'student', org_b)
        sign_in(a_student)
        sign_in(b_student)
        admin = mk('ad@x.t', 'admin', org_a)
        assert set(sa.scoped_sessions(admin).values_list('user__email', flat=True)) == {'sa@x.t'}
        assert set(sa.scoped_devices(admin).values_list('user__email', flat=True)) == {'sa@x.t'}
        assert sa.scoped_sessions(mk('root@x.t', 'superadmin')).count() == 2

    def test_unknown_account_attempts_only_for_platform_viewers(self, org_a):
        sessions.record_attempt(rf.post('/', REMOTE_ADDR='1.2.3.4'), email='ghost@x.t',
                                success=False, reason='bad_credentials')
        assert sa.scoped_attempts(mk('ad@x.t', 'admin', org_a)).count() == 0
        assert sa.scoped_attempts(mk('ad0@x.t', 'admin')).count() == 1      # no organisation
        assert sa.scoped_attempts(mk('root@x.t', 'superadmin')).count() == 1


class TestFilters:
    def test_session_filters(self, org_a):
        s1 = sign_in(mk('amina@x.t', 'student', org_a), ip='41.77.1.2')
        sign_in(mk('bob@x.t', 'student'), ip='10.0.0.9')
        qs = sa.scoped_sessions(mk('root@x.t', 'superadmin'))
        assert list(sa.filter_sessions(qs, {'q': 'amina'}, sensitive=True)) == [s1]
        assert list(sa.filter_sessions(qs, {'q': str(s1.id)}, sensitive=True)) == [s1]
        assert list(sa.filter_sessions(qs, {'organization': str(org_a.id)}, sensitive=True)) == [s1]
        assert sa.filter_sessions(qs, {'organization': 'none'}, sensitive=True).count() == 1
        assert list(sa.filter_sessions(qs, {'ip': '41.77'}, sensitive=True)) == [s1]
        assert sa.filter_sessions(qs, {'ip': '41.77'}, sensitive=False).count() == 2   # ignored
        assert sa.filter_sessions(qs, {'status': 'revoked'}, sensitive=True).count() == 0
        today = timezone.localdate().isoformat()
        assert sa.filter_sessions(qs, {'from': today, 'to': today}, sensitive=True).count() == 2

    def test_junk_filters_are_ignored_or_empty(self):
        sign_in(mk('amina@x.t', 'student'))
        qs = sa.scoped_sessions(mk('root@x.t', 'superadmin'))
        assert sa.filter_sessions(qs, {'from': 'nope', 'status': 'bogus', 'new_device': 'maybe'},
                                  sensitive=True).count() == 1
        assert sa.filter_sessions(qs, {'organization': 'garbage'}, sensitive=True).count() == 0

    def test_attempt_filter_by_typed_email(self):
        sessions.record_attempt(rf.post('/'), email='ghost@x.t', success=False, reason='bad_credentials')
        qs = sa.scoped_attempts(mk('root@x.t', 'superadmin'))
        assert sa.filter_attempts(qs, {'q': 'GHOST@x.t'}, sensitive=True).count() == 1
        assert sa.filter_attempts(qs, {'success': 'true'}, sensitive=True).count() == 0


class TestRows:
    def test_rows_never_expose_secrets_and_flag_actions(self, org_a):
        root = mk('root@x.t', 'superadmin')
        s = sign_in(mk('amina@x.t', 'student', org_a), ip='41.77.1.2')
        caps = sa.capabilities(root)
        row = sa.session_row(s, root, caps)
        assert FORBIDDEN.isdisjoint(row) and row['actions'] == {'revoke': True}
        assert row['ip'] == '41.77.1.2' and row['user']['email'] == 'amina@x.t'
        d = sa.scoped_devices(root).get()
        drow = sa.device_row(d, root, caps)
        assert FORBIDDEN.isdisjoint(drow) and drow['actions'] == {'deactivate': True}
        assert drow['kind'] == 'sign_in' and drow['active_sessions'] == 1
        a = LoginAttempt.objects.get()
        assert FORBIDDEN.isdisjoint(sa.attempt_row(a, caps))
        assert FORBIDDEN.isdisjoint(sa.SESSION_HEADER + sa.DEVICE_HEADER + sa.ATTEMPT_HEADER)

    def test_ended_session_has_no_revoke_action(self):
        root = mk('root@x.t', 'superadmin')
        s = sign_in(mk('amina@x.t', 'student'))
        sessions.logout(s.id)
        s.refresh_from_db()
        assert sa.session_row(s, root, sa.capabilities(root))['actions'] == {'revoke': False}


class TestStats:
    def test_counts(self, org_a):
        student = mk('amina@x.t', 'student', org_a)
        sign_in(student, 'a')
        sign_in(student, 'b')
        sign_in(mk('bob@x.t', 'student', org_a), 'c')
        sessions.record_attempt(rf.post('/'), email='amina@x.t', user=student,
                                success=False, reason='bad_credentials')
        User.objects.filter(pk=student.pk).update(locked_until=timezone.now() + timedelta(minutes=5))
        out = sa.stats(mk('ad@x.t', 'admin', org_a))
        assert out == {'active_sessions': 3, 'users_with_concurrent_sessions': 1,
                       'failed_logins_24h': 1, 'new_devices_7d': 3, 'locked_accounts': 1}
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_service.py -q -p no:cacheprovider`
Expected: `ImportError: cannot import name 'session_admin'`.

- [ ] **Step 3: Add the permission** — in `apps/accounts/models.py`, `User.Meta.permissions`, append:

```python
            ('sessionadmin_revoke', 'Can revoke sign-in sessions and deactivate devices'),
```

Run `E:/passmark/venv/Scripts/python.exe manage.py makemigrations accounts --name sessionadmin_permission`. Expected: `0009_sessionadmin_permission.py` containing a single `AlterModelOptions` for `user`.

- [ ] **Step 4: Implement** — create `apps/accounts/session_admin.py`:

```python
"""Session & device administration — who may see which sign-in records and
who may end them. Thin views (session_admin_views.py) call only this.

Builds on user_admin: the viewer's organisation scope and the base
view/export/view_sensitive capabilities come from there. Ending sessions or
deactivating devices needs `accounts.sessionadmin_revoke` (grantable to
auditors/admins; superadmins have it by role), and only ever applies to
strictly lower roles (any role for superadmins) and never to yourself.

Never put refresh_jtis, fingerprint_hash, email_hash or tokens in a row.
"""
import ipaddress
import uuid
from datetime import datetime, timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import sessions, ua, user_admin
from .models import Device, LoginAttempt, LoginSession, User

CAP_VIEW = 'view'
CAP_EXPORT = 'export'
CAP_VIEW_SENSITIVE = 'view_sensitive'
CAP_REVOKE = 'revoke'
REVOKE_PERM = 'accounts.sessionadmin_revoke'
EXPORT_MAX = 50000
_REVOKE_GRANTABLE_ROLES = (User.ROLE_ADMIN, User.ROLE_AUDITOR)


# ── Capabilities & guard ────────────────────────────────────────────────────

def capabilities(user):
    base = user_admin.capabilities(user)
    if user_admin.CAP_VIEW not in base:
        return frozenset()
    caps = {CAP_VIEW}
    if user_admin.CAP_EXPORT in base:
        caps.add(CAP_EXPORT)
    if user_admin.CAP_VIEW_SENSITIVE in base:
        caps.add(CAP_VIEW_SENSITIVE)
    if user_admin.is_superadmin(user) or (
            user.role in _REVOKE_GRANTABLE_ROLES and user.has_perm(REVOKE_PERM)):
        caps.add(CAP_REVOKE)
    return frozenset(caps)


def require(user, cap):
    if cap not in capabilities(user):
        raise user_admin.AdminActionDenied('You do not have permission to perform this action.')


def can_act_on(actor, target, caps=None):
    caps = capabilities(actor) if caps is None else caps
    if CAP_REVOKE not in caps or target.pk == actor.pk:
        return False
    return user_admin.is_superadmin(actor) or target.role_hierarchy_level < actor.role_hierarchy_level


def check_can_act(actor, target):
    require(actor, CAP_REVOKE)
    if target.pk == actor.pk:
        raise user_admin.AdminActionDenied('You cannot perform this action on your own account.')
    if not can_act_on(actor, target):
        raise user_admin.AdminActionDenied('You cannot manage an account with an equal or higher role.')
    if not user_admin.scoped_users(actor).filter(pk=target.pk).exists():
        raise user_admin.AdminActionDenied('This account is outside your organisation.')


def clean_reason(data):
    reason = data.get('reason') if isinstance(data.get('reason'), str) else ''
    reason = reason.strip()
    if len(reason) < 3:
        raise ValidationError({'reason': 'A reason is required for this action.'})
    if data.get('confirm') is not True:
        raise ValidationError({'confirm': 'Confirm this action.'})
    return reason[:500]


# ── Scope ───────────────────────────────────────────────────────────────────

def _user_ids(viewer):
    return user_admin.scoped_users(viewer).values('id')


def _platform_level(viewer):
    return user_admin.is_superadmin(viewer) or not viewer.organization_id


def scoped_sessions(viewer):
    return (LoginSession.objects.filter(user_id__in=_user_ids(viewer))
            .select_related('user', 'user__organization', 'device', 'revoked_by'))


def scoped_devices(viewer):
    return (Device.objects.filter(user_id__in=_user_ids(viewer))
            .select_related('user', 'user__organization', 'deactivated_by')
            .annotate(active_sessions=Count(
                'login_sessions', filter=Q(login_sessions__status=LoginSession.STATUS_ACTIVE))))


def scoped_attempts(viewer):
    cond = Q(user_id__in=_user_ids(viewer))
    if _platform_level(viewer):
        cond |= Q(user__isnull=True)
    return LoginAttempt.objects.filter(cond).select_related('user', 'user__organization')


# ── Filters (junk values are ignored, never an error) ───────────────────────

def _uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return None


def _date(value):
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _bool(value):
    return {'true': True, '1': True, 'false': False, '0': False}.get(str(value).lower())


def _text(params, key):
    value = params.get(key)
    return value.strip() if isinstance(value, str) else ''


def _org(qs, params, field='user__organization'):
    org = _text(params, 'organization')
    if org == 'none':
        return qs.filter(**{f'{field}__isnull': True})
    if org:
        oid = _uuid(org)
        return qs.filter(**{f'{field}_id': oid}) if oid else qs.none()
    return qs


def _dates(qs, params, field):
    start, end = _date(params.get('from')), _date(params.get('to'))
    if start:
        qs = qs.filter(**{f'{field}__date__gte': start})
    if end:
        qs = qs.filter(**{f'{field}__date__lte': end})
    return qs


def _person(q):
    cond = Q(user__email__icontains=q) | Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q)
    uid = _uuid(q)
    if uid:
        cond |= Q(user_id=uid) | Q(pk=uid)
    return cond


def filter_sessions(qs, params, *, sensitive):
    q = _text(params, 'q')
    if q:
        qs = qs.filter(_person(q))
    qs = _org(qs, params)
    ip = _text(params, 'ip')
    if ip and sensitive:
        qs = qs.filter(ip_address__startswith=ip)
    for field in ('device_type', 'browser', 'os'):
        value = _text(params, field)
        if value:
            qs = qs.filter(**{field: value})
    country = _text(params, 'country')
    if country:
        qs = qs.filter(geo_country__iexact=country[:2])
    city = _text(params, 'city')
    if city:
        qs = qs.filter(geo_city__icontains=city)
    status = _text(params, 'status')
    if status in dict(LoginSession.STATUS_CHOICES):
        qs = qs.filter(status=status)
    new_device = _bool(params.get('new_device'))
    if new_device is not None:
        qs = qs.filter(is_new_device=new_device)
    return _dates(qs, params, 'created_at').order_by('-created_at', 'id')


def filter_devices(qs, params):
    q = _text(params, 'q')
    if q:
        qs = qs.filter(_person(q) | Q(device_name__icontains=q))
    qs = _org(qs, params)
    device_type = _text(params, 'device_type')
    if device_type:
        qs = qs.filter(device_type=device_type)
    status = _text(params, 'status')
    if status == 'active':
        qs = qs.filter(deactivated_at__isnull=True)
    elif status == 'deactivated':
        qs = qs.filter(deactivated_at__isnull=False)
    return _dates(qs, params, 'created_at').order_by('-updated_at', 'id')


def filter_attempts(qs, params, *, sensitive):
    q = _text(params, 'q')
    if q:
        cond = _person(q)
        if '@' in q:
            cond |= Q(email_hash=sessions.hash_email(q))
        qs = qs.filter(cond)
    qs = _org(qs, params)
    ip = _text(params, 'ip')
    if ip and sensitive:
        qs = qs.filter(ip_address__startswith=ip)
    success = _bool(params.get('success'))
    if success is not None:
        qs = qs.filter(success=success)
    reason = _text(params, 'reason')
    if reason in dict(LoginAttempt.REASON_CHOICES):
        qs = qs.filter(failure_reason=reason)
    return _dates(qs, params, 'created_at').order_by('-created_at', 'id')


# ── Shaping ─────────────────────────────────────────────────────────────────

def mask_ip(ip, sensitive):
    if not ip:
        return None
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if sensitive:
        return str(addr)
    if addr.version == 4:
        a, b, _, _ = str(addr).split('.')
        return f'{a}.{b}.x.x'
    return str(ipaddress.ip_network(f'{addr}/48', strict=False))


def _iso(dt):
    return dt.isoformat() if dt else None


def _name(user):
    return (user.get_full_name() or user.email) if user else None


def user_ref(user):
    return {'id': str(user.id), 'name': _name(user), 'email': user.email, 'role': user.role,
            'organization': user.organization.name if user.organization_id else None}


def session_row(s, viewer, caps):
    return {
        'id': str(s.id), 'user': user_ref(s.user),
        'device': {'id': str(s.device_id), 'name': s.device.device_name or s.device.device_id}
        if s.device_id else None,
        'browser': s.browser, 'os': s.os, 'device_type': s.device_type,
        'ip': mask_ip(s.ip_address, CAP_VIEW_SENSITIVE in caps),
        'country': s.geo_country, 'city': s.geo_city,
        'created_at': _iso(s.created_at), 'last_activity_at': _iso(s.last_activity_at),
        'expires_at': _iso(s.expires_at), 'status': s.status,
        'revoke_reason': s.revoke_reason, 'revoked_at': _iso(s.revoked_at),
        'revoked_by': _name(s.revoked_by), 'is_new_device': s.is_new_device, 'mfa_used': s.mfa_used,
        'actions': {'revoke': s.status == LoginSession.STATUS_ACTIVE and can_act_on(viewer, s.user, caps)},
    }


def device_row(d, viewer, caps):
    return {
        'id': str(d.id), 'user': user_ref(d.user),
        'name': d.device_name or d.device_id, 'device_type': d.device_type, 'platform': d.platform,
        'kind': 'sign_in' if d.fingerprint_hash else 'offline_sync',
        'first_seen_at': _iso(d.first_seen_at or d.created_at),
        'last_seen_at': _iso(d.last_seen_at or d.last_sync_at or d.updated_at),
        'ip': mask_ip(d.ip_address, CAP_VIEW_SENSITIVE in caps),
        'status': 'deactivated' if d.deactivated_at else 'active',
        'deactivated_at': _iso(d.deactivated_at), 'deactivated_by': _name(d.deactivated_by),
        'deactivate_reason': d.deactivate_reason,
        'active_sessions': getattr(d, 'active_sessions', 0),
        'actions': {'deactivate': d.deactivated_at is None and can_act_on(viewer, d.user, caps)},
    }


def attempt_row(a, caps):
    labels = ua.parse(a.user_agent)
    return {
        'id': str(a.id), 'user': user_ref(a.user) if a.user_id else None,
        'success': a.success, 'failure_reason': a.failure_reason,
        'ip': mask_ip(a.ip_address, CAP_VIEW_SENSITIVE in caps),
        'browser': labels['browser'], 'os': labels['os'], 'created_at': _iso(a.created_at),
    }


# ── KPIs ────────────────────────────────────────────────────────────────────

def stats(viewer):
    now = timezone.now()
    live = LoginSession.objects.filter(user_id__in=_user_ids(viewer),
                                       status=LoginSession.STATUS_ACTIVE, expires_at__gt=now)
    return {
        'active_sessions': live.count(),
        'users_with_concurrent_sessions': (live.values('user_id').annotate(n=Count('id'))
                                           .filter(n__gt=1).count()),
        'failed_logins_24h': scoped_attempts(viewer).filter(
            success=False, created_at__gte=now - timedelta(hours=24)).count(),
        'new_devices_7d': Device.objects.filter(user_id__in=_user_ids(viewer)).exclude(
            fingerprint_hash='').filter(first_seen_at__gte=now - timedelta(days=7)).count(),
        'locked_accounts': user_admin.scoped_users(viewer).filter(locked_until__gt=now).count(),
    }


# ── Export rows ─────────────────────────────────────────────────────────────

SESSION_HEADER = ['Session ID', 'User ID', 'Name', 'Email', 'Role', 'Organisation', 'Device',
                  'Browser', 'OS', 'Device type', 'IP', 'Country', 'City', 'Signed in',
                  'Last activity', 'Expires', 'Status', 'Ended reason', 'Ended at', 'Ended by',
                  'New device', 'MFA used']
DEVICE_HEADER = ['Device ID', 'User ID', 'Name', 'Email', 'Organisation', 'Device', 'Type',
                 'Platform', 'Kind', 'First seen', 'Last seen', 'IP', 'Status',
                 'Deactivated at', 'Deactivated by', 'Reason', 'Active sessions']
ATTEMPT_HEADER = ['Attempt ID', 'User ID', 'Name', 'Email', 'Organisation', 'Result', 'Reason',
                  'IP', 'Browser', 'OS', 'Time']


def _yn(flag):
    return 'yes' if flag else 'no'


def session_export_row(s, caps):
    r = session_row(s, s.user, caps)       # viewer only matters for actions, unused here
    u = r['user']
    return [r['id'], u['id'], u['name'], u['email'], u['role'], u['organization'] or '',
            (r['device'] or {}).get('name', ''), r['browser'], r['os'], r['device_type'],
            r['ip'] or '', r['country'], r['city'], r['created_at'], r['last_activity_at'],
            r['expires_at'], r['status'], r['revoke_reason'], r['revoked_at'] or '',
            r['revoked_by'] or '', _yn(r['is_new_device']), _yn(r['mfa_used'])]


def device_export_row(d, caps):
    r = device_row(d, d.user, caps)
    u = r['user']
    return [r['id'], u['id'], u['name'], u['email'], u['organization'] or '', r['name'],
            r['device_type'], r['platform'], r['kind'], r['first_seen_at'] or '',
            r['last_seen_at'] or '', r['ip'] or '', r['status'], r['deactivated_at'] or '',
            r['deactivated_by'] or '', r['deactivate_reason'], r['active_sessions']]


def attempt_export_row(a, caps):
    r = attempt_row(a, caps)
    u = r['user'] or {}
    return [r['id'], u.get('id', ''), u.get('name', ''), u.get('email', ''),
            u.get('organization') or '', 'success' if r['success'] else 'failed',
            r['failure_reason'], r['ip'] or '', r['browser'], r['os'], r['created_at']]
```

(`ValidationError` is imported, so tests can use `sa.ValidationError`.)

- [ ] **Step 5: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_service.py tests/test_user_admin_console.py -q -p no:cacheprovider` and `E:/passmark/venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: all PASS; "No changes detected".

- [ ] **Step 6: Commit**

```bash
git add apps/accounts/session_admin.py apps/accounts/models.py apps/accounts/migrations/0009_sessionadmin_permission.py tests/test_session_admin_service.py
git commit -m "feat(security): session admin service - capabilities, scope, masking, rows

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Read API (`/api/v1/session-admin/…`)

**Files:**
- Create: `apps/accounts/session_admin_views.py`
- Modify: `config/api_router.py` (register next to `user-admin`)
- Test: `tests/test_session_admin_api.py` (new; Tasks 4–5 append to it)

**Interfaces:**
- Consumes: everything `session_admin` produces (Task 2); `apps.accounts.permissions.IsActiveUser`; `user_admin.scoped_users`; `utils.pagination.StandardPagination` (already the project default).
- Produces (routes):
  - `GET /api/v1/session-admin/me/` → `{capabilities: [...], scope: 'platform'|'organization', organization: {id,name}|null}`
  - `GET /api/v1/session-admin/stats/` → `sa.stats(viewer)`
  - `GET /api/v1/session-admin/sessions/` (paginated `session_row`s) and `GET …/sessions/<uuid>/`
  - `GET /api/v1/session-admin/devices/` (paginated `device_row`s) and `GET …/devices/<uuid>/`, which is `device_row` plus `sessions: [session_row, …]` (the latest 20)
  - `GET /api/v1/session-admin/attempts/` (paginated `attempt_row`s)
  - `GET /api/v1/session-admin/users/<uuid>/sessions/` → `{user: {...}, sessions: [latest 20 session_row], devices: [device_row …]}`
  - View classes `SessionAdminMetaViewSet`, `SessionAdminSessionViewSet`, `SessionAdminDeviceViewSet`, `SessionAdminAttemptViewSet`, `SessionAdminUserViewSet`; permission class `HasSessionAdminAccess`; helper mixin `_SessionAdminBase` with `caps`, `sensitive`, `_get_scoped(qs, pk)`.

Routing note: register the four resource ViewSets **before** the meta one. The meta ViewSet has no `list`/`retrieve`, so the router makes no `session-admin/<pk>/` route that could shadow `session-admin/sessions/`. Keep it that way.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_admin_api.py`:

```python
"""/api/v1/session-admin/ — access control, scope, filters, masking, shape."""
import pytest
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from rest_framework.test import APIClient

from apps.accounts import sessions
from apps.accounts.models import LoginSession, Organization, User

pytestmark = pytest.mark.django_db
BASE = '/api/v1/session-admin/'
rf = RequestFactory()
FORBIDDEN = ('refresh_jtis', 'fingerprint_hash', 'email_hash')


def mk(email, role, org=None):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name=email.split('@')[0],
                                    last_name='T', role=role, organization=org)


def grant(user):
    user.user_permissions.add(Permission.objects.get(codename='sessionadmin_revoke',
                                                     content_type__app_label='accounts'))
    return User.objects.get(pk=user.pk)


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def sign_in(user, device='d', ip='41.77.1.2'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip),
                                 device_hash=sessions.hash_device_token(device))[1]


@pytest.fixture
def org_a():
    return Organization.objects.create(name='Org A', slug='org-a')


@pytest.fixture
def org_b():
    return Organization.objects.create(name='Org B', slug='org-b')


@pytest.fixture
def world(org_a, org_b):
    """Two schools, one signed-in student in each, plus the viewers."""
    w = {
        'root': mk('root@x.t', 'superadmin'),
        'admin_a': mk('ad@a.t', 'admin', org_a),
        'auditor_a': mk('au@a.t', 'auditor', org_a),
        'teacher_a': mk('t@a.t', 'teacher', org_a),
        'student_a': mk('s@a.t', 'student', org_a),
        'student_b': mk('s@b.t', 'student', org_b),
    }
    w['sess_a'] = sign_in(w['student_a'], 'da')
    w['sess_b'] = sign_in(w['student_b'], 'db')
    return w


class TestAccess:
    @pytest.mark.parametrize('role', ['student', 'teacher', 'parent', 'guest'])
    def test_non_admin_roles_are_403(self, role):
        c = client_for(mk(f'{role}@x.t', role))
        for path in ('me/', 'stats/', 'sessions/', 'devices/', 'attempts/'):
            assert c.get(BASE + path).status_code == 403, path

    def test_anonymous_is_401(self):
        assert APIClient().get(BASE + 'sessions/').status_code == 401

    def test_auditor_reads(self, world):
        c = client_for(world['auditor_a'])
        me = c.get(BASE + 'me/').data
        assert me['capabilities'] == ['export', 'view'] and me['scope'] == 'organization'
        assert c.get(BASE + 'sessions/').status_code == 200


class TestScope:
    def test_org_admin_cannot_see_other_org(self, world):
        c = client_for(world['admin_a'])
        emails = {r['user']['email'] for r in c.get(BASE + 'sessions/').data['results']}
        assert emails == {'s@a.t'}
        assert c.get(f"{BASE}sessions/{world['sess_b'].id}/").status_code == 404
        dev_b = world['sess_b'].device_id
        assert c.get(f'{BASE}devices/{dev_b}/').status_code == 404
        assert c.get(f"{BASE}users/{world['student_b'].id}/sessions/").status_code == 404

    def test_foreign_org_filter_is_empty(self, world, org_b):
        r = client_for(world['admin_a']).get(BASE + 'sessions/', {'organization': str(org_b.id)})
        assert r.data['count'] == 0

    def test_superadmin_sees_all(self, world):
        assert client_for(world['root']).get(BASE + 'sessions/').data['count'] == 2

    def test_garbage_ids_are_404(self, world):
        c = client_for(world['root'])
        for path in ('sessions/nope/', 'devices/123/', 'users/zzz/sessions/'):
            assert c.get(BASE + path).status_code == 404, path


class TestShape:
    def test_paginated_rows_without_secrets(self, world):
        d = client_for(world['root']).get(BASE + 'sessions/').data
        assert {'count', 'next', 'previous', 'page', 'pages', 'page_size', 'results'} <= set(d)
        row = d['results'][0]
        assert all(k not in row for k in FORBIDDEN) and 'actions' in row

    def test_ip_masked_and_filter_ignored_without_sensitive(self, world):
        c = client_for(world['admin_a'])
        row = c.get(BASE + 'sessions/').data['results'][0]
        assert row['ip'] == '41.77.x.x'
        assert c.get(BASE + 'sessions/', {'ip': '10.'}).data['count'] == 1   # ignored
        full = client_for(world['root']).get(BASE + 'sessions/', {'ip': '41.77.1'}).data
        assert full['count'] == 2 and full['results'][0]['ip'] == '41.77.1.2'

    def test_device_detail_lists_its_sessions(self, world):
        d = client_for(world['root']).get(f"{BASE}devices/{world['sess_a'].device_id}/").data
        assert d['kind'] == 'sign_in' and [s['id'] for s in d['sessions']] == [str(world['sess_a'].id)]

    def test_user_sessions_panel(self, world):
        d = client_for(world['admin_a']).get(f"{BASE}users/{world['student_a'].id}/sessions/").data
        assert d['user']['email'] == 's@a.t' and d['actions'] == {'revoke_all': False}
        assert len(d['sessions']) == 1 and len(d['devices']) == 1

    def test_attempts_hide_unknown_accounts_from_org_admins(self, world):
        sessions.record_attempt(rf.post('/'), email='ghost@x.t', success=False, reason='bad_credentials')
        org_rows = client_for(world['admin_a']).get(BASE + 'attempts/').data['results']
        assert all(r['user'] for r in org_rows)
        root_rows = client_for(world['root']).get(BASE + 'attempts/', {'success': 'false'}).data
        assert root_rows['count'] == 1 and root_rows['results'][0]['user'] is None

    def test_stats(self, world):
        d = client_for(world['admin_a']).get(BASE + 'stats/').data
        assert d['active_sessions'] == 1 and set(d) == {
            'active_sessions', 'users_with_concurrent_sessions', 'failed_logins_24h',
            'new_devices_7d', 'locked_accounts'}

    def test_actions_flag_reflects_the_guard(self, world):
        admin = grant(world['admin_a'])
        rows = client_for(admin).get(BASE + 'sessions/').data['results']
        assert rows[0]['actions'] == {'revoke': True}
        rows = client_for(world['auditor_a']).get(BASE + 'sessions/').data['results']
        assert rows[0]['actions'] == {'revoke': False}          # no grant


class TestRobustness:
    def test_junk_filters_never_500(self, world):
        c = client_for(world['root'])
        for path in ('sessions/', 'devices/', 'attempts/'):
            for params in ({'page': 'abc'}, {'from': 'not-a-date', 'to': '2026-99-99'},
                           {'organization': 'garbage'}, {'status': 'bogus'}, {'success': 'maybe'},
                           {'page_size': '100000'}):
                assert c.get(BASE + path, params).status_code < 500, (path, params)
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_api.py -q -p no:cacheprovider`
Expected: FAIL with 404s (routes don't exist yet).

- [ ] **Step 3: Implement** — create `apps/accounts/session_admin_views.py`:

```python
"""Session & device admin API — /api/v1/session-admin/.

Thin HTTP layer over apps/accounts/session_admin.py (capabilities, scope,
filters, masking, row shape) and apps/accounts/sessions.py (ending sessions).
Out-of-scope or malformed ids are 404. Exports use ?file=csv|xlsx.
"""
import uuid

from django.http import Http404
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import session_admin as sa
from . import user_admin
from .permissions import IsActiveUser

RECENT = 20


class HasSessionAdminAccess(permissions.BasePermission):
    def has_permission(self, request, view):
        return sa.CAP_VIEW in sa.capabilities(request.user)


class _SessionAdminBase(viewsets.GenericViewSet):
    permission_classes = [IsActiveUser, HasSessionAdminAccess]

    @property
    def caps(self):
        if not hasattr(self, '_caps'):
            self._caps = sa.capabilities(self.request.user)
        return self._caps

    @property
    def sensitive(self):
        return sa.CAP_VIEW_SENSITIVE in self.caps

    @staticmethod
    def _get_scoped(qs, pk):
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404
        obj = qs.filter(pk=pk).first()
        if obj is None:
            raise Http404
        return obj


class SessionAdminMetaViewSet(_SessionAdminBase):
    @action(detail=False, methods=['get'])
    def me(self, request):
        u = request.user
        platform = user_admin.is_superadmin(u) or not u.organization_id
        return Response({
            'capabilities': sorted(self.caps),
            'scope': 'platform' if platform else 'organization',
            'organization': ({'id': str(u.organization_id), 'name': u.organization.name}
                             if u.organization_id else None),
        })

    @action(detail=False, methods=['get'])
    def stats(self, request):
        return Response(sa.stats(request.user))


class SessionAdminSessionViewSet(_SessionAdminBase):
    def _qs(self):
        return sa.filter_sessions(sa.scoped_sessions(self.request.user), self.request.query_params,
                                  sensitive=self.sensitive)

    def list(self, request):
        page = self.paginate_queryset(self._qs())
        return self.get_paginated_response([sa.session_row(s, request.user, self.caps) for s in page])

    def retrieve(self, request, pk=None):
        s = self._get_scoped(sa.scoped_sessions(request.user), pk)
        return Response(sa.session_row(s, request.user, self.caps))


class SessionAdminDeviceViewSet(_SessionAdminBase):
    def _qs(self):
        return sa.filter_devices(sa.scoped_devices(self.request.user), self.request.query_params)

    def list(self, request):
        page = self.paginate_queryset(self._qs())
        return self.get_paginated_response([sa.device_row(d, request.user, self.caps) for d in page])

    def retrieve(self, request, pk=None):
        d = self._get_scoped(sa.scoped_devices(request.user), pk)
        row = sa.device_row(d, request.user, self.caps)
        recent = sa.scoped_sessions(request.user).filter(device=d).order_by('-created_at')[:RECENT]
        row['sessions'] = [sa.session_row(s, request.user, self.caps) for s in recent]
        return Response(row)


class SessionAdminAttemptViewSet(_SessionAdminBase):
    def _qs(self):
        return sa.filter_attempts(sa.scoped_attempts(self.request.user), self.request.query_params,
                                  sensitive=self.sensitive)

    def list(self, request):
        page = self.paginate_queryset(self._qs())
        return self.get_paginated_response([sa.attempt_row(a, self.caps) for a in page])


class SessionAdminUserViewSet(_SessionAdminBase):
    def _target(self, pk):
        return self._get_scoped(user_admin.scoped_users(self.request.user), pk)

    @action(detail=True, methods=['get'])
    def sessions(self, request, pk=None):
        target = self._target(pk)
        recent = sa.scoped_sessions(request.user).filter(user=target).order_by('-created_at')[:RECENT]
        devices = sa.scoped_devices(request.user).filter(user=target).order_by('-updated_at')
        return Response({
            'user': sa.user_ref(target),
            'actions': {'revoke_all': sa.can_act_on(request.user, target, self.caps)},
            'sessions': [sa.session_row(s, request.user, self.caps) for s in recent],
            'devices': [sa.device_row(d, request.user, self.caps) for d in devices],
        })
```

In `config/api_router.py`, add the import next to the user-admin one and register after `user-admin`:

```python
from apps.accounts.session_admin_views import (
    SessionAdminAttemptViewSet, SessionAdminDeviceViewSet, SessionAdminMetaViewSet,
    SessionAdminSessionViewSet, SessionAdminUserViewSet,
)
...
router.register(r'session-admin/sessions', SessionAdminSessionViewSet, basename='session-admin-session')
router.register(r'session-admin/devices', SessionAdminDeviceViewSet, basename='session-admin-device')
router.register(r'session-admin/attempts', SessionAdminAttemptViewSet, basename='session-admin-attempt')
router.register(r'session-admin/users', SessionAdminUserViewSet, basename='session-admin-user')
router.register(r'session-admin', SessionAdminMetaViewSet, basename='session-admin')
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_api.py tests/test_session_admin_service.py -q -p no:cacheprovider`
Expected: all PASS. A `?page=abc` request returns DRF's 404 "Invalid page", which counts as `< 500`.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/session_admin_views.py apps/accounts/session_admin.py config/api_router.py tests/test_session_admin_api.py
git commit -m "feat(security): read-only session admin API - sessions, devices, attempts, stats

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: CSV / Excel exports

**Files:**
- Modify: `apps/accounts/session_admin_views.py`
- Test: `tests/test_session_admin_api.py` (append)

**Interfaces:**
- Consumes: `sa.require`, `sa.CAP_EXPORT`, `sa.EXPORT_MAX`, `sa.SESSION_HEADER|DEVICE_HEADER|ATTEMPT_HEADER`, `sa.session_export_row|device_export_row|attempt_export_row` (Task 2); `user_admin_views._export(filename_stem, header, rows, kind, sheet_title)` and `user_admin_views._file_kind(request)`; `audit_chain.record_admin_action`.
- Produces: `GET /api/v1/session-admin/sessions/export/`, `…/devices/export/`, `…/attempts/export/`, each with `?file=csv|xlsx` and the same filters as the matching list. Filenames are `login_sessions_<date>.csv|xlsx`, `devices_<date>…` and `login_attempts_<date>…`. Audit actions are `SESSION_EXPORT`, `DEVICE_EXPORT` and `LOGIN_ATTEMPT_EXPORT`, with `extra={'filters': dict(query_params), 'count': n, 'file': kind, 'sensitive': bool}`.

- [ ] **Step 1: Append the failing tests** to `tests/test_session_admin_api.py`:

```python
import csv
import io
import zipfile

from apps.accounts import session_admin as sa
from apps.accounts.models import AuditLog


def csv_rows(resp):
    body = b''.join(resp.streaming_content) if resp.streaming else resp.content
    return list(csv.reader(io.StringIO(body.decode('utf-8-sig'))))


class TestExports:
    def test_session_csv(self, world):
        r = client_for(world['root']).get(BASE + 'sessions/export/', {'file': 'csv'})
        assert r.status_code == 200 and 'login_sessions_' in r['Content-Disposition']
        rows = csv_rows(r)
        assert rows[0] == sa.SESSION_HEADER and len(rows) == 3
        log = AuditLog.objects.get(action='SESSION_EXPORT')
        assert log.request_data['count'] == 2 and log.request_data['sensitive'] is True

    def test_export_masks_ip_without_sensitive(self, world):
        rows = csv_rows(client_for(world['admin_a']).get(BASE + 'sessions/export/'))
        ip_col = sa.SESSION_HEADER.index('IP')
        assert [r[ip_col] for r in rows[1:]] == ['41.77.x.x']
        assert AuditLog.objects.get(action='SESSION_EXPORT').request_data['sensitive'] is False

    def test_export_applies_filters_and_scope(self, world):
        rows = csv_rows(client_for(world['root']).get(BASE + 'sessions/export/', {'q': 's@b.t'}))
        assert len(rows) == 2 and rows[1][sa.SESSION_HEADER.index('Email')] == 's@b.t'

    def test_export_never_contains_secret_values(self, world):
        s = world['sess_a']
        body = b''.join(client_for(world['root']).get(BASE + 'sessions/export/').streaming_content)
        assert s.refresh_jtis[0].encode() not in body
        assert s.device.fingerprint_hash.encode() not in body
        dev_body = b''.join(client_for(world['root']).get(BASE + 'devices/export/').streaming_content)
        assert s.device.fingerprint_hash.encode() not in dev_body
        att = b''.join(client_for(world['root']).get(BASE + 'attempts/export/').streaming_content)
        from apps.accounts.models import LoginAttempt
        assert LoginAttempt.objects.first().email_hash.encode() not in att

    def test_device_and_attempt_xlsx(self, world):
        c = client_for(world['root'])
        for path, action in (('devices/export/', 'DEVICE_EXPORT'), ('attempts/export/', 'LOGIN_ATTEMPT_EXPORT')):
            r = c.get(BASE + path, {'file': 'xlsx'})
            assert r.status_code == 200 and r['Content-Type'].startswith(
                'application/vnd.openxmlformats-officedocument.spreadsheetml')
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                assert any(n.startswith('xl/worksheets/') for n in z.namelist())
            assert AuditLog.objects.filter(action=action).count() == 1

    def test_export_is_capped(self, world, monkeypatch):
        monkeypatch.setattr(sa, 'EXPORT_MAX', 1)
        rows = csv_rows(client_for(world['root']).get(BASE + 'sessions/export/'))
        assert len(rows) == 2

    def test_export_forbidden_for_non_admins(self, world):
        assert client_for(world['teacher_a']).get(BASE + 'sessions/export/').status_code == 403
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_api.py -q -p no:cacheprovider -k Export`
Expected: FAIL (the routes return 404 / 405).

- [ ] **Step 3: Implement** — in `apps/accounts/session_admin_views.py` add the imports:

```python
from .audit_chain import record_admin_action
from .user_admin_views import _export, _file_kind
```

Add this method to `_SessionAdminBase`:

```python
    def _export_response(self, qs, *, header, row_fn, action_name, resource, stem, title):
        sa.require(self.request.user, sa.CAP_EXPORT)
        qs = qs[:sa.EXPORT_MAX]
        kind = _file_kind(self.request)
        record_admin_action(self.request.user, action_name, resource, request=self.request,
                            extra={'filters': dict(self.request.query_params), 'count': qs.count(),
                                   'file': kind, 'sensitive': self.sensitive})
        rows = (row_fn(obj, self.caps) for obj in qs.iterator(chunk_size=500))
        return _export(stem, header, rows, kind, title)
```

Add one action to each resource ViewSet:

```python
    # SessionAdminSessionViewSet
    @action(detail=False, methods=['get'])
    def export(self, request):
        return self._export_response(self._qs(), header=sa.SESSION_HEADER, row_fn=sa.session_export_row,
                            action_name='SESSION_EXPORT', resource='login_session',
                            stem='login_sessions', title='Sessions')

    # SessionAdminDeviceViewSet
    @action(detail=False, methods=['get'])
    def export(self, request):
        return self._export_response(self._qs(), header=sa.DEVICE_HEADER, row_fn=sa.device_export_row,
                            action_name='DEVICE_EXPORT', resource='device',
                            stem='devices', title='Devices')

    # SessionAdminAttemptViewSet
    @action(detail=False, methods=['get'])
    def export(self, request):
        return self._export_response(self._qs(), header=sa.ATTEMPT_HEADER, row_fn=sa.attempt_export_row,
                            action_name='LOGIN_ATTEMPT_EXPORT', resource='login_attempt',
                            stem='login_attempts', title='Login attempts')
```

Check two things before relying on them. First, that `sa.EXPORT_MAX` is read at call time: it is, since the code says `sa.EXPORT_MAX`, not a module-level copy. Second, that `user_admin_views._export` / `_file_kind` exist under those names (`grep -n "^def _export\|^def _file_kind" apps/accounts/user_admin_views.py`).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_api.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/session_admin_views.py tests/test_session_admin_api.py
git commit -m "feat(security): CSV/Excel exports for sessions, devices and login attempts

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Revoke a session, deactivate a device, sign a user out everywhere

**Files:**
- Modify: `apps/accounts/session_admin_views.py`
- Test: `tests/test_session_admin_api.py` (append)

**Interfaces:**
- Consumes: `sa.check_can_act(actor, target)`, `sa.clean_reason(data)`, `sa.session_row`, `sa.device_row` (Task 2); Slice A's `sessions.revoke(actor, session, *, reason, note, request, audit=True) -> bool`, `sessions.deactivate_device(actor, device, *, note, request) -> int`, `sessions.revoke_all_for_user(actor, user, *, reason, note, request, keep_sid=None, audit=True) -> int`; `LoginSession.REASON_ADMIN|REASON_ADMIN_ALL`; `user_admin.AdminActionConflict` (409).
- Produces:
  - `POST /api/v1/session-admin/sessions/<uuid>/revoke/` with `{reason, confirm: true}` → 200 and the updated `session_row`
  - `POST /api/v1/session-admin/devices/<uuid>/deactivate/` with `{reason, confirm: true}` → 200 and `device_row` plus `sessions_revoked`
  - `POST /api/v1/session-admin/users/<uuid>/revoke-all/` with `{reason, confirm: true}` → 200 and `{sessions_revoked: n}`
  - Check order on every action: scope (404) → capability/role guard (403) → reason/confirm (400) → already ended (409).

- [ ] **Step 1: Append the failing tests** to `tests/test_session_admin_api.py`:

```python
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.audit_chain import verify_chain
from apps.accounts.models import Device

OK = {'reason': 'lost phone', 'confirm': True}


def sign_in_tokens(user, device='dx'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR='41.77.1.2'),
                                 device_hash=sessions.hash_device_token(device))


class TestRevoke:
    def test_revoke_ends_the_session_everywhere(self, world):
        refresh, s = sign_in_tokens(world['student_a'])
        admin = grant(world['admin_a'])
        r = client_for(admin).post(f'{BASE}sessions/{s.id}/revoke/', OK, format='json')
        assert r.status_code == 200 and r.data['status'] == 'revoked'
        assert r.data['actions'] == {'revoke': False}
        assert not sessions.is_active(s.id)
        with pytest.raises(TokenError):
            RefreshToken(str(refresh))
        live = APIClient()
        live.credentials(HTTP_AUTHORIZATION=f'Bearer {refresh.access_token}')
        assert live.get('/api/v1/users/me/').status_code == 401
        log = AuditLog.objects.get(action='SESSION_REVOKED')
        assert log.request_data['reason'] == 'lost phone'
        assert log.request_data['actor']['id'] == str(admin.id)
        assert verify_chain()['ok'] is True

    def test_reason_and_confirm_are_required(self, world):
        c = client_for(grant(world['admin_a']))
        url = f"{BASE}sessions/{world['sess_a'].id}/revoke/"
        for body in ({}, {'reason': 'x', 'confirm': True}, {'reason': 'lost phone'},
                     {'reason': 'lost phone', 'confirm': False}):
            assert c.post(url, body, format='json').status_code == 400, body
        assert sessions.is_active(world['sess_a'].id)
        assert not AuditLog.objects.filter(action='SESSION_REVOKED').exists()

    def test_revoke_ended_session_is_409(self, world):
        c = client_for(grant(world['admin_a']))
        url = f"{BASE}sessions/{world['sess_a'].id}/revoke/"
        assert c.post(url, OK, format='json').status_code == 200
        assert c.post(url, OK, format='json').status_code == 409
        assert AuditLog.objects.filter(action='SESSION_REVOKED').count() == 1

    def test_needs_the_grant(self, world):
        url = f"{BASE}sessions/{world['sess_a'].id}/revoke/"
        assert client_for(world['auditor_a']).post(url, OK, format='json').status_code == 403
        assert client_for(world['admin_a']).post(url, OK, format='json').status_code == 403
        assert client_for(grant(world['auditor_a'])).post(url, OK, format='json').status_code == 200

    def test_admin_cannot_revoke_peer_or_self(self, world, org_a):
        admin = grant(world['admin_a'])
        peer = mk('ad2@a.t', 'admin', org_a)
        own = sign_in(admin, 'own')
        theirs = sign_in(peer, 'peer')
        boss = sign_in(world['root'], 'boss')
        c = client_for(admin)
        for s in (own, theirs, boss):
            assert c.post(f'{BASE}sessions/{s.id}/revoke/', OK, format='json').status_code in (403, 404)
        assert c.post(f'{BASE}sessions/{own.id}/revoke/', OK, format='json').status_code == 403
        assert c.post(f'{BASE}sessions/{theirs.id}/revoke/', OK, format='json').status_code == 403
        assert all(sessions.is_active(s.id) for s in (own, theirs, boss))

    def test_revoke_out_of_scope_is_404(self, world):
        c = client_for(grant(world['admin_a']))
        assert c.post(f"{BASE}sessions/{world['sess_b'].id}/revoke/", OK, format='json').status_code == 404
        assert sessions.is_active(world['sess_b'].id)

    def test_superadmin_may_revoke_another_superadmin(self, world):
        other = mk('root2@x.t', 'superadmin')
        s = sign_in(other, 'r2')
        r = client_for(world['root']).post(f'{BASE}sessions/{s.id}/revoke/', OK, format='json')
        assert r.status_code == 200

    def test_get_is_not_allowed(self, world):
        r = client_for(world['root']).get(f"{BASE}sessions/{world['sess_a'].id}/revoke/")
        assert r.status_code == 405


class TestDeactivateDevice:
    def test_deactivate_revokes_its_sessions_once(self, world):
        c = client_for(world['root'])
        dev = world['sess_a'].device_id
        r = c.post(f'{BASE}devices/{dev}/deactivate/', OK, format='json')
        assert r.status_code == 200 and r.data['status'] == 'deactivated'
        assert r.data['sessions_revoked'] == 1
        assert LoginSession.objects.get(pk=world['sess_a'].pk).revoke_reason == 'device_deactivated'
        assert AuditLog.objects.filter(action='DEVICE_DEACTIVATED').count() == 1
        assert c.post(f'{BASE}devices/{dev}/deactivate/', OK, format='json').status_code == 409
        assert Device.objects.get(pk=dev).deactivate_reason == 'lost phone'

    def test_out_of_scope_and_guard(self, world):
        c = client_for(grant(world['admin_a']))
        assert c.post(f"{BASE}devices/{world['sess_b'].device_id}/deactivate/", OK,
                      format='json').status_code == 404
        assert client_for(world['auditor_a']).post(
            f"{BASE}devices/{world['sess_a'].device_id}/deactivate/", OK, format='json').status_code == 403


class TestRevokeAll:
    def test_signs_the_user_out_everywhere(self, world):
        sign_in(world['student_a'], 'second')
        legacy = RefreshToken.for_user(world['student_a'])
        r = client_for(world['root']).post(f"{BASE}users/{world['student_a'].id}/revoke-all/", OK,
                                           format='json')
        assert r.status_code == 200 and r.data == {'sessions_revoked': 2}
        assert not LoginSession.objects.filter(user=world['student_a'], status='active').exists()
        with pytest.raises(TokenError):
            RefreshToken(str(legacy))
        log = AuditLog.objects.get(action='SESSIONS_REVOKED_ALL')
        assert log.request_data['reason'] == 'lost phone' and log.request_data['sessions_revoked'] == 2

    def test_self_and_scope(self, world):
        root = world['root']
        assert client_for(root).post(f'{BASE}users/{root.id}/revoke-all/', OK,
                                     format='json').status_code == 403
        assert client_for(grant(world['admin_a'])).post(
            f"{BASE}users/{world['student_b'].id}/revoke-all/", OK, format='json').status_code == 404
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_api.py -q -p no:cacheprovider -k "Revoke or Deactivate"`
Expected: FAIL (404/405: the actions don't exist yet).

- [ ] **Step 3: Implement** — in `apps/accounts/session_admin_views.py` add the imports:

```python
from django.db import transaction

from . import sessions
from .models import Device, LoginSession
```

Add to `SessionAdminSessionViewSet`:

```python
    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        s = self._get_scoped(sa.scoped_sessions(request.user), pk)
        sa.check_can_act(request.user, s.user)
        note = sa.clean_reason(request.data)
        if not sessions.revoke(request.user, s, reason=LoginSession.REASON_ADMIN, note=note,
                               request=request):
            raise user_admin.AdminActionConflict({'detail': 'This session has already ended.'})
        s = sa.scoped_sessions(request.user).get(pk=s.pk)
        return Response(sa.session_row(s, request.user, self.caps))
```

Add to `SessionAdminDeviceViewSet`:

```python
    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None):
        d = self._get_scoped(sa.scoped_devices(request.user), pk)
        sa.check_can_act(request.user, d.user)
        note = sa.clean_reason(request.data)
        with transaction.atomic():                  # one deactivation per device, even on double-click
            locked = Device.objects.select_for_update().get(pk=d.pk)
            if locked.deactivated_at is not None:
                raise user_admin.AdminActionConflict({'detail': 'This device is already deactivated.'})
            revoked = sessions.deactivate_device(request.user, locked, note=note, request=request)
        row = sa.device_row(sa.scoped_devices(request.user).get(pk=d.pk), request.user, self.caps)
        row['sessions_revoked'] = revoked
        return Response(row)
```

Add to `SessionAdminUserViewSet`:

```python
    @action(detail=True, methods=['post'], url_path='revoke-all')
    def revoke_all(self, request, pk=None):
        target = self._target(pk)
        sa.check_can_act(request.user, target)
        note = sa.clean_reason(request.data)
        n = sessions.revoke_all_for_user(request.user, target, reason=LoginSession.REASON_ADMIN_ALL,
                                         note=note, request=request)
        return Response({'sessions_revoked': n})
```

The superadmin's own session revoke in `test_self_and_scope` returns 403 from `check_can_act` (self). The session-level self check works the same way, because `check_can_act(actor, s.user)` compares users.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_api.py tests/test_session_admin_service.py tests/test_session_core.py tests/test_session_tokens.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/session_admin_views.py tests/test_session_admin_api.py
git commit -m "feat(security): revoke sessions, deactivate devices, sign users out everywhere

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: The `/admin-tools/sessions/` page, route and sidebar links

**Files:**
- Create: `templates/admin_tools/sessions.html`
- Modify: `config/urls.py` (next to `admin-tools/users/`), `templates/base.html` (sidebar "Admin tools" and "Oversight" sections)
- Test: `tests/test_session_admin_pages.py` (new)

**Interfaces:**
- Consumes: the Task 3–5 API (`me/`, `stats/`, `sessions/`, `devices/`, `attempts/`, `…/export/`, `sessions/<id>/revoke/`, `devices/<id>/deactivate/`); rows carry `actions.revoke` / `actions.deactivate`; `Auth.apiFetch`; the `i18n_script` tag (`{% load al_i18n %}`); `partials/page_header.html`; the existing `.al-btn`, `.al-field`, `.al-table-cards` and `.al-col-lo` classes.
- Produces: a page at `/admin-tools/sessions/` (URL name `admin-sessions`); nav block names `nav_admin_sessions` and `nav_admin_sessions_auditor`; Alpine component `sessionAdminPage()`.

UI rules (from Global Constraints, repeated because this is the UI task):
- Tabs use `role="tablist"` / `role="tab"` / `role="tabpanel"`, with `aria-selected`, roving `tabindex`, and Left/Right arrow keys, the same pattern as `user_detail.html`'s `.ud-tabs`.
- Status is shown as icon + text, never colour alone. Every icon-only button has an `aria-label`. Targets are ≥44px; the `.ud-tab` style already does this.
- **One** confirmation `<dialog>`, a native form like the bulk dialog in `users.html`, used for every mutation. It has a required reason field and a danger confirm button, and returns focus to the trigger on close. (`AlDialog` is text-only and can't collect a reason; `users.html` uses a native dialog for the same reason.)
- While `navigator.onLine` is false, the mutation buttons are disabled and a note reads "You're offline — revoking needs a connection to the server."
- Only Tailwind classes that already appear in `templates/admin_tools/users.html` or `user_detail.html`. Anything else goes in the page's scoped `<style>` with `--t-*` tokens.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_admin_pages.py`:

```python
"""Static + render checks for the session admin page and its nav entries."""
from pathlib import Path

import pytest
from django.test import Client

TEMPLATES = Path(__file__).resolve().parent.parent / 'templates'


def read(rel):
    return (TEMPLATES / rel).read_text(encoding='utf-8')


@pytest.mark.django_db
def test_page_renders():
    r = Client().get('/admin-tools/sessions/')
    assert r.status_code == 200
    html = r.content.decode()
    assert 'x-data="sessionAdminPage()"' in html and 'session-admin-i18n' in html


def test_page_contract():
    src = read('admin_tools/sessions.html')
    assert "'/api/v1/session-admin/'" in src
    assert 'role="tablist"' in src and 'role="tab" ' in src and 'role="tabpanel"' in src
    assert 'al-table-cards' in src and 'al-col-lo' in src
    assert 'x-init="init()"' not in src and 'window.Auth' not in src
    assert 'navigator.onLine' in src
    assert 'not a verified physical device' in src
    for forbidden in ('refresh_jtis', 'fingerprint_hash', 'email_hash'):
        assert forbidden not in src
    assert 'hidden md:' not in src and 'focus:outline-none' not in src


def test_sidebar_links_for_admins_and_auditors():
    base = read('base.html')
    assert base.count('href="/admin-tools/sessions/"') == 2
    assert 'nav_admin_sessions' in base and 'nav_admin_sessions_auditor' in base
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_pages.py -q -p no:cacheprovider`
Expected: FAIL (404 and missing file).

- [ ] **Step 3: Route** — in `config/urls.py`, after the `admin-tools/users/` line:

```python
    path('admin-tools/sessions/', page('admin_tools/sessions.html'), name='admin-sessions'),
```

- [ ] **Step 4: Sidebar** — in `templates/base.html`, in the **Admin tools** section, directly after the `/admin-tools/users/` link, insert:

```django
        <a href="/admin-tools/sessions/" data-tip="{% trans 'Sessions & devices' %}"
           class="al-nav-link {% block nav_admin_sessions %}{% endblock %}">
          <svg class="al-nav-icon w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M9 17.25v1.007a3 3 0 01-.879 2.122L7.5 21h9l-.621-.621A3 3 0 0115 18.257V17.25m6-12V15a2.25 2.25 0 01-2.25 2.25H5.25A2.25 2.25 0 013 15V5.25m18 0A2.25 2.25 0 0018.75 3H5.25A2.25 2.25 0 003 5.25m18 0V12a2.25 2.25 0 01-2.25 2.25H5.25A2.25 2.25 0 013 12V5.25"/></svg>
          <span class="al-nav-text">{% trans "Sessions & devices" %}</span>
        </a>
```

In the **Oversight** (auditor) section, directly after its `/admin-tools/users/` link, insert the same block but with `{% block nav_admin_sessions_auditor %}{% endblock %}`.

- [ ] **Step 5: Create the page** — `templates/admin_tools/sessions.html`:

```django
{% extends "base.html" %}
{% load i18n al_i18n %}
{% block title %}{% trans "Sessions & devices" %} — PassMark Online{% endblock %}
{% block nav_admin_sessions %}nav-active{% endblock %}
{% block nav_admin_sessions_auditor %}nav-active{% endblock %}

{% block content %}
{% trans "Sessions & devices" as t_title %}
{% trans "Who is signed in, from which device, and recent sign-in attempts. Ending a session signs that device out on its next request; every action is recorded in the audit log." as t_desc %}
{% trans "Sessions" as t_tab_sessions %}
{% trans "Devices" as t_tab_devices %}
{% trans "Sign-in attempts" as t_tab_attempts %}
{% trans "Search name, email or ID…" as t_search_ph %}
{% trans "Search" as t_search_label %}
{% trans "Organisation" as t_org %}
{% trans "All organisations" as t_org_all %}
{% trans "No organisation" as t_org_none %}
{% trans "Status" as t_status %}
{% trans "Any status" as t_status_any %}
{% trans "Device type" as t_dtype %}
{% trans "Any device" as t_dtype_any %}
{% trans "IP address starts with" as t_ip %}
{% trans "Country code" as t_country %}
{% trans "City" as t_city %}
{% trans "From" as t_from %}
{% trans "To" as t_to %}
{% trans "New devices only" as t_new_only %}
{% trans "Result" as t_result %}
{% trans "Any result" as t_result_any %}
{% trans "Succeeded" as t_succeeded %}
{% trans "Failed" as t_failed %}
{% trans "Apply" as t_apply %}
{% trans "Clear" as t_clear %}
{% trans "Export CSV" as t_export_csv %}
{% trans "Export Excel" as t_export_xlsx %}
{% trans "User" as t_col_user %}
{% trans "Device" as t_col_device %}
{% trans "Network" as t_col_network %}
{% trans "Signed in" as t_col_signed_in %}
{% trans "Last activity" as t_col_last %}
{% trans "Last seen" as t_col_last_seen %}
{% trans "Active sessions" as t_col_active %}
{% trans "Time" as t_col_time %}
{% trans "Actions" as t_col_actions %}
{% trans "End session" as t_revoke %}
{% trans "Deactivate" as t_deactivate %}
{% trans "Previous" as t_prev %}
{% trans "Next" as t_next %}
{% trans "Access denied" as t_denied_title %}
{% trans "Your account does not have permission to view this page." as t_denied_desc %}
{% trans "Nothing matches these filters." as t_empty %}
{% trans "A device is a browser or app install that presented the same device ID — not a verified physical device. Browser, system and location are reported by the device and can be wrong." as t_device_note %}
{% trans "You're offline — revoking needs a connection to the server." as t_offline %}
{% trans "Active sessions" as t_k_active %}
{% trans "People signed in on more than one device" as t_k_concurrent %}
{% trans "Failed sign-ins (24 h)" as t_k_failed %}
{% trans "New devices (7 days)" as t_k_new %}
{% trans "Locked accounts" as t_k_locked %}
{% trans "Reason (recorded in the audit log)" as t_reason %}
{% trans "Cancel" as t_cancel %}
{% trans "Pagination" as t_pagination %}
{% trans "Page {page} of {pages} · {count} records" as t_p0 %}
{% trans "End this session?" as t_p1 %}
{% trans "{name} will be signed out on {device} at their next request." as t_p2 %}
{% trans "Deactivate this device?" as t_p3 %}
{% trans "{name}'s sessions on {device} end now, and the next sign-in from it counts as a new device." as t_p4 %}
{% trans "Session ended" as t_p5 %}
{% trans "Device deactivated" as t_p6 %}
{% trans "Action failed ({code})" as t_p7 %}
{% trans "Export failed" as t_p8 %}
{% trans "A reason of at least 3 characters is required." as t_p9 %}
{% trans "Unknown account" as t_p10 %}
{% trans "School network" as t_p11 %}
{% trans "Unknown location" as t_p12 %}
{% trans "Active" as t_s_active %}
{% trans "Ended by an administrator" as t_s_revoked %}
{% trans "Expired" as t_s_expired %}
{% trans "Signed out" as t_s_logged_out %}
{% trans "Deactivated" as t_s_deactivated %}
{% trans "New device" as t_new_device %}
{% trans "Offline sync" as t_kind_sync %}
{% trans "Wrong email or password" as t_r_bad %}
{% trans "Account locked" as t_r_locked %}
{% trans "Account inactive" as t_r_inactive %}
{% trans "Wrong verification code" as t_r_mfa %}
{% trans "End {name}'s session" as t_aria_revoke %}
{% trans "Deactivate {device}" as t_aria_deactivate %}
{% i18n_script "session-admin-i18n" pageOf=t_p0 revokeTitle=t_p1 revokeText=t_p2 deactivateTitle=t_p3 deactivateText=t_p4 revoked=t_p5 deactivated=t_p6 actionFailed=t_p7 exportFailed=t_p8 reasonRequired=t_p9 unknownAccount=t_p10 schoolNetwork=t_p11 unknownLocation=t_p12 sActive=t_s_active sRevoked=t_s_revoked sExpired=t_s_expired sLoggedOut=t_s_logged_out sDeactivated=t_s_deactivated rBad=t_r_bad rLocked=t_r_locked rInactive=t_r_inactive rMfa=t_r_mfa ariaRevoke=t_aria_revoke ariaDeactivate=t_aria_deactivate %}

<style>
  .sa-kpi { background: var(--t-surface); border: 1px solid var(--t-border); border-radius: var(--r-card); padding: .75rem .9rem; min-width: 0; }
  .sa-kpi dt { font-size: .75rem; color: var(--t-muted); }
  .sa-kpi dd { font-family: var(--font-mono, ui-monospace, monospace); font-size: 1.25rem; font-weight: 600; color: var(--t-text); }
  .sa-tabs { display: flex; gap: .25rem; overflow-x: auto; border-bottom: 1px solid var(--t-border); margin-bottom: 1rem; }
  .sa-tab { padding: .6rem .9rem; min-height: 44px; font-size: .875rem; color: var(--t-muted2); border-bottom: 2px solid transparent; white-space: nowrap; }
  .sa-tab[aria-selected="true"] { color: var(--t-text); border-bottom-color: #1d4ed8; font-weight: 600; }
  .sa-filters { display: grid; gap: .5rem; grid-template-columns: repeat(auto-fit, minmax(10.5rem, 1fr)); align-items: end; margin-bottom: 1rem; }
  .sa-status { display: inline-flex; align-items: center; gap: .3rem; font-size: .75rem; font-weight: 600; white-space: nowrap; }
  .sa-status--ok { color: var(--t-success); }
  .sa-status--off { color: var(--t-muted2); }
  .sa-status--bad { color: var(--t-error); }
  .sa-note { font-size: .8rem; color: var(--t-muted2); margin-bottom: .75rem; }
  .sa-sub { display: block; font-size: .75rem; color: var(--t-muted); }
  #sa-dialog { border: none; border-radius: var(--r-card); padding: 1.5rem; width: min(520px, 92vw);
    background: var(--t-surface); color: var(--t-text); box-shadow: var(--elev-3); }
  #sa-dialog::backdrop { background: rgba(0, 0, 0, .5); }
</style>

<div x-data="sessionAdminPage()" class="al-page py-8">
  {% include "partials/page_header.html" with title=t_title description=t_desc %}

  <div x-show="denied" x-cloak class="text-center py-20">
    <h2 class="font-display font-semibold text-lg mb-2">{{ t_denied_title }}</h2>
    <p class="text-muted2 text-sm max-w-sm mx-auto">{{ t_denied_desc }}</p>
  </div>

  <div x-show="!denied" x-cloak>
    <dl class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3 mb-6" aria-live="polite">
      <div class="sa-kpi"><dt>{{ t_k_active }}</dt><dd x-text="fmt(stats.active_sessions)">—</dd></div>
      <div class="sa-kpi"><dt>{{ t_k_concurrent }}</dt><dd x-text="fmt(stats.users_with_concurrent_sessions)">—</dd></div>
      <div class="sa-kpi"><dt>{{ t_k_failed }}</dt><dd x-text="fmt(stats.failed_logins_24h)">—</dd></div>
      <div class="sa-kpi"><dt>{{ t_k_new }}</dt><dd x-text="fmt(stats.new_devices_7d)">—</dd></div>
      <div class="sa-kpi"><dt>{{ t_k_locked }}</dt><dd x-text="fmt(stats.locked_accounts)">—</dd></div>
    </dl>

    <p class="sa-note" role="status" x-show="!online" x-cloak>{{ t_offline }}</p>

    <div class="sa-tabs" role="tablist" aria-label="{{ t_title }}"
         @keydown.right.prevent="moveTab(1)" @keydown.left.prevent="moveTab(-1)">
      <template x-for="t in TABS" :key="t">
        <button type="button" role="tab" class="sa-tab" :id="'sa-tab-' + t" :aria-controls="'sa-panel-' + t"
                :aria-selected="tab === t ? 'true' : 'false'" :tabindex="tab === t ? 0 : -1"
                @click="selectTab(t)" x-text="tabLabel(t)"></button>
      </template>
    </div>

    <section role="tabpanel" :id="'sa-panel-' + tab" :aria-labelledby="'sa-tab-' + tab" tabindex="0">
      <form class="sa-filters" @submit.prevent="load(1)">
        <div class="al-field">
          <label for="sa-q" class="al-field__label">{{ t_search_label }}</label>
          <input id="sa-q" type="search" class="al-field__control" x-model="f.q" placeholder="{{ t_search_ph }}">
        </div>
        <div class="al-field">
          <label for="sa-org" class="al-field__label">{{ t_org }}</label>
          <select id="sa-org" class="al-field__control" x-model="f.organization">
            <option value="">{{ t_org_all }}</option>
            <option value="none">{{ t_org_none }}</option>
            <template x-for="o in orgs" :key="o.id"><option :value="o.id" x-text="o.name"></option></template>
          </select>
        </div>
        <div class="al-field" x-show="tab !== 'attempts'">
          <label for="sa-status" class="al-field__label">{{ t_status }}</label>
          <select id="sa-status" class="al-field__control" x-model="f.status">
            <option value="">{{ t_status_any }}</option>
            <template x-for="s in statusOptions()" :key="s"><option :value="s" x-text="statusLabel(s)"></option></template>
          </select>
        </div>
        <div class="al-field" x-show="tab === 'attempts'">
          <label for="sa-success" class="al-field__label">{{ t_result }}</label>
          <select id="sa-success" class="al-field__control" x-model="f.success">
            <option value="">{{ t_result_any }}</option>
            <option value="true">{{ t_succeeded }}</option>
            <option value="false">{{ t_failed }}</option>
          </select>
        </div>
        <div class="al-field" x-show="tab !== 'attempts'">
          <label for="sa-dtype" class="al-field__label">{{ t_dtype }}</label>
          <select id="sa-dtype" class="al-field__control" x-model="f.device_type">
            <option value="">{{ t_dtype_any }}</option>
            <template x-for="d in ['mobile', 'tablet', 'desktop', 'unknown']" :key="d"><option :value="d" x-text="d"></option></template>
          </select>
        </div>
        <div class="al-field" x-show="can('view_sensitive') && tab !== 'devices'">
          <label for="sa-ip" class="al-field__label">{{ t_ip }}</label>
          <input id="sa-ip" type="text" inputmode="decimal" class="al-field__control" x-model="f.ip">
        </div>
        <div class="al-field" x-show="tab === 'sessions'">
          <label for="sa-country" class="al-field__label">{{ t_country }}</label>
          <input id="sa-country" type="text" maxlength="2" class="al-field__control" x-model="f.country">
        </div>
        <div class="al-field" x-show="tab === 'sessions'">
          <label for="sa-city" class="al-field__label">{{ t_city }}</label>
          <input id="sa-city" type="text" class="al-field__control" x-model="f.city">
        </div>
        <div class="al-field">
          <label for="sa-from" class="al-field__label">{{ t_from }}</label>
          <input id="sa-from" type="date" class="al-field__control" x-model="f.from">
        </div>
        <div class="al-field">
          <label for="sa-to" class="al-field__label">{{ t_to }}</label>
          <input id="sa-to" type="date" class="al-field__control" x-model="f.to">
        </div>
        <label class="flex items-center gap-2 text-sm" x-show="tab === 'sessions'">
          <input type="checkbox" x-model="f.new_device"> {{ t_new_only }}
        </label>
        <div class="flex items-center gap-2">
          <button type="submit" class="al-btn al-btn-primary">{{ t_apply }}</button>
          <button type="button" class="al-btn al-btn-secondary" @click="clearFilters()">{{ t_clear }}</button>
        </div>
      </form>

      <div class="flex items-center justify-between gap-2 mb-3" x-show="can('export')">
        <p class="sa-note" x-show="tab === 'devices'">{{ t_device_note }}</p>
        <span class="flex gap-2 ms-auto">
          <button type="button" class="al-btn al-btn-secondary al-btn-sm" @click="download('csv')">{{ t_export_csv }}</button>
          <button type="button" class="al-btn al-btn-secondary al-btn-sm" @click="download('xlsx')">{{ t_export_xlsx }}</button>
        </span>
      </div>
      <p class="sa-note" x-show="tab === 'devices' && !can('export')">{{ t_device_note }}</p>

      <div class="bg-surface border border-border rounded-2xl overflow-x-auto">
        <!-- Sessions -->
        <table class="w-full text-sm al-table-cards" x-show="tab === 'sessions'">
          <thead><tr class="text-start">
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_user }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_device }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start al-col-lo">{{ t_col_network }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_signed_in }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start al-col-lo">{{ t_col_last }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_status }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_actions }}</th>
          </tr></thead>
          <tbody>
            <template x-for="r in rows" :key="r.id">
              <tr class="border-t border-border">
                <td data-label="{{ t_col_user }}" class="px-4 py-3"><span x-text="r.user.name"></span><span class="sa-sub" x-text="r.user.email"></span></td>
                <td data-label="{{ t_col_device }}" class="px-4 py-3">
                  <span x-text="r.browser + ' · ' + r.os"></span>
                  <span class="sa-sub"><span x-text="r.device_type"></span><template x-if="r.is_new_device"><span> · {{ t_new_device }}</span></template></span>
                </td>
                <td data-label="{{ t_col_network }}" class="px-4 py-3 al-col-lo"><span class="font-mono text-xs" x-text="r.ip || '—'"></span><span class="sa-sub" x-text="place(r)"></span></td>
                <td data-label="{{ t_col_signed_in }}" class="px-4 py-3 text-xs text-muted whitespace-nowrap" x-text="fmtTime(r.created_at)"></td>
                <td data-label="{{ t_col_last }}" class="px-4 py-3 text-xs text-muted whitespace-nowrap al-col-lo" x-text="fmtTime(r.last_activity_at)"></td>
                <td data-label="{{ t_status }}" class="px-4 py-3">
                  <span class="sa-status" :class="r.status === 'active' ? 'sa-status--ok' : 'sa-status--off'">
                    <span aria-hidden="true" x-text="r.status === 'active' ? '●' : '○'"></span><span x-text="statusLabel(r.status)"></span>
                  </span>
                </td>
                <td data-label="{{ t_col_actions }}" class="px-4 py-3">
                  <button type="button" class="al-btn al-btn-danger al-btn-sm" x-show="r.actions.revoke"
                          :disabled="!online" :aria-label="aria('ariaRevoke', r.user.name, r.browser)"
                          @click="ask('revoke', r, $event.currentTarget)">{{ t_revoke }}</button>
                </td>
              </tr>
            </template>
          </tbody>
        </table>

        <!-- Devices -->
        <table class="w-full text-sm al-table-cards" x-show="tab === 'devices'">
          <thead><tr>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_user }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_device }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_last_seen }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start al-col-lo">{{ t_col_network }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start al-col-lo">{{ t_col_active }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_status }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_actions }}</th>
          </tr></thead>
          <tbody>
            <template x-for="r in rows" :key="r.id">
              <tr class="border-t border-border">
                <td data-label="{{ t_col_user }}" class="px-4 py-3"><span x-text="r.user.name"></span><span class="sa-sub" x-text="r.user.email"></span></td>
                <td data-label="{{ t_col_device }}" class="px-4 py-3"><span x-text="r.name"></span>
                  <span class="sa-sub"><span x-text="r.device_type || '—'"></span><template x-if="r.kind === 'offline_sync'"><span> · {{ t_kind_sync }}</span></template></span></td>
                <td data-label="{{ t_col_last_seen }}" class="px-4 py-3 text-xs text-muted whitespace-nowrap" x-text="fmtTime(r.last_seen_at)"></td>
                <td data-label="{{ t_col_network }}" class="px-4 py-3 font-mono text-xs al-col-lo" x-text="r.ip || '—'"></td>
                <td data-label="{{ t_col_active }}" class="px-4 py-3 font-mono text-xs al-col-lo" x-text="r.active_sessions"></td>
                <td data-label="{{ t_status }}" class="px-4 py-3">
                  <span class="sa-status" :class="r.status === 'active' ? 'sa-status--ok' : 'sa-status--off'">
                    <span aria-hidden="true" x-text="r.status === 'active' ? '●' : '○'"></span><span x-text="statusLabel(r.status)"></span>
                  </span>
                </td>
                <td data-label="{{ t_col_actions }}" class="px-4 py-3">
                  <button type="button" class="al-btn al-btn-danger al-btn-sm" x-show="r.actions.deactivate"
                          :disabled="!online" :aria-label="aria('ariaDeactivate', r.user.name, r.name)"
                          @click="ask('deactivate', r, $event.currentTarget)">{{ t_deactivate }}</button>
                </td>
              </tr>
            </template>
          </tbody>
        </table>

        <!-- Sign-in attempts -->
        <table class="w-full text-sm al-table-cards" x-show="tab === 'attempts'">
          <thead><tr>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_time }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_col_user }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start">{{ t_result }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start al-col-lo">{{ t_col_network }}</th>
            <th scope="col" class="px-4 py-3 font-semibold text-start al-col-lo">{{ t_col_device }}</th>
          </tr></thead>
          <tbody>
            <template x-for="r in rows" :key="r.id">
              <tr class="border-t border-border">
                <td data-label="{{ t_col_time }}" class="px-4 py-3 text-xs text-muted whitespace-nowrap" x-text="fmtTime(r.created_at)"></td>
                <td data-label="{{ t_col_user }}" class="px-4 py-3" x-text="r.user ? r.user.name : I.unknownAccount"></td>
                <td data-label="{{ t_result }}" class="px-4 py-3">
                  <span class="sa-status" :class="r.success ? 'sa-status--ok' : 'sa-status--bad'">
                    <span aria-hidden="true" x-text="r.success ? '✓' : '✕'"></span>
                    <span x-text="r.success ? '{{ t_succeeded|escapejs }}' : reasonLabel(r.failure_reason)"></span>
                  </span>
                </td>
                <td data-label="{{ t_col_network }}" class="px-4 py-3 font-mono text-xs al-col-lo" x-text="r.ip || '—'"></td>
                <td data-label="{{ t_col_device }}" class="px-4 py-3 al-col-lo" x-text="r.browser + ' · ' + r.os"></td>
              </tr>
            </template>
          </tbody>
        </table>

        <p class="text-center text-sm text-muted2 py-20" x-show="!loading && rows.length === 0">{{ t_empty }}</p>
      </div>

      <nav class="flex items-center justify-between mt-4" x-show="!loading && rows.length > 0" aria-label="{{ t_pagination }}">
        <p class="text-xs text-muted" x-text="pageLabel()"></p>
        <div class="flex items-center gap-2">
          <button type="button" class="al-btn al-btn-secondary al-btn-sm" :disabled="pageInfo.page <= 1" @click="load(pageInfo.page - 1)">{{ t_prev }}</button>
          <button type="button" class="al-btn al-btn-secondary al-btn-sm" :disabled="pageInfo.page >= pageInfo.pages" @click="load(pageInfo.page + 1)">{{ t_next }}</button>
        </div>
      </nav>
    </section>
  </div>

  <dialog id="sa-dialog" x-ref="dialog" @close="onDialogClose()">
    <form method="dialog" @submit.prevent="confirmAction()">
      <h2 class="font-display font-semibold text-lg mb-2" x-text="dlg.title"></h2>
      <p class="text-sm text-muted2 mb-3" x-text="dlg.text"></p>
      <div class="al-field">
        <label for="sa-reason" class="al-field__label">{{ t_reason }} <span class="al-field__req" aria-hidden="true">*</span></label>
        <input id="sa-reason" type="text" class="al-field__control" x-model="dlg.reason" maxlength="500"
               required aria-required="true" minlength="3" x-ref="reason">
      </div>
      <div class="flex justify-end gap-2 mt-4">
        <button type="button" class="al-btn al-btn-secondary" @click="$refs.dialog.close()">{{ t_cancel }}</button>
        <button type="submit" class="al-btn al-btn-danger" :disabled="dlg.busy || !online" x-text="dlg.confirmText"></button>
      </div>
    </form>
  </dialog>
</div>
{% endblock %}

{% block extra_js %}
<script>
function sessionAdminPage() {
  const I = JSON.parse(document.getElementById('session-admin-i18n').textContent);
  const LOCALE = document.documentElement.lang || undefined;
  const API = '/api/v1/session-admin/';
  const toast = (msg) => window.dispatchEvent(new CustomEvent('al:toast', { detail: msg }));
  const EMPTY = () => ({ q: '', organization: '', status: '', success: '', device_type: '', ip: '', country: '', city: '', from: '', to: '', new_device: false });
  const STATUSES = { sessions: ['active', 'revoked', 'expired', 'logged_out'], devices: ['active', 'deactivated'] };
  return {
    I, TABS: ['sessions', 'devices', 'attempts'],
    denied: false, loading: true, online: navigator.onLine,
    me: { capabilities: [] }, stats: {}, orgs: [], tab: 'sessions',
    rows: [], pageInfo: { count: 0, page: 1, pages: 1 }, f: EMPTY(),
    dlg: { kind: '', row: null, title: '', text: '', reason: '', confirmText: '', busy: false, trigger: null },

    async init() {
      if (!Auth.isLoggedIn()) { window.location.href = '/login/'; return; }
      window.addEventListener('online', () => { this.online = true; });
      window.addEventListener('offline', () => { this.online = false; });
      const params = new URLSearchParams(location.search);
      if (this.TABS.includes(params.get('tab'))) this.tab = params.get('tab');
      const res = await Auth.apiFetch(API + 'me/');
      if (!res || !res.ok) { this.denied = true; this.loading = false; return; }
      this.me = await res.json();
      await Promise.all([this.fetchStats(), this.fetchOrgs(), this.load(1)]);
    },

    can(cap) { return (this.me.capabilities || []).includes(cap); },
    tabLabel(t) { return { sessions: '{{ t_tab_sessions|escapejs }}', devices: '{{ t_tab_devices|escapejs }}', attempts: '{{ t_tab_attempts|escapejs }}' }[t]; },
    selectTab(t) {
      if (this.tab === t) return;
      this.tab = t; this.f = EMPTY(); this.load(1);
      this.$nextTick(() => document.getElementById('sa-tab-' + t)?.focus());
    },
    moveTab(d) {
      const i = (this.TABS.indexOf(this.tab) + d + this.TABS.length) % this.TABS.length;
      this.selectTab(this.TABS[i]);
    },
    statusOptions() { return STATUSES[this.tab] || []; },

    async fetchStats() {
      const r = await Auth.apiFetch(API + 'stats/');
      if (r && r.ok) this.stats = await r.json();
    },
    async fetchOrgs() {
      // Reuse the user console's organisation list (same scope rules).
      const r = await Auth.apiFetch('/api/v1/user-admin/organizations/');
      if (r && r.ok) this.orgs = (await r.json()).results || [];
    },

    params() {
      const p = new URLSearchParams();
      for (const [k, v] of Object.entries(this.f)) {
        if (k === 'new_device') { if (v) p.set(k, 'true'); continue; }
        if (v) p.set(k, v);
      }
      return p;
    },
    async load(page) {
      this.loading = true;
      const p = this.params();
      p.set('page', page); p.set('page_size', 20);
      history.replaceState(null, '', '?tab=' + this.tab);
      try {
        const res = await Auth.apiFetch(API + this.tab + '/?' + p.toString());
        if (res && res.ok) {
          const d = await res.json();
          this.rows = d.results || [];
          this.pageInfo = { count: d.count, page: d.page, pages: d.pages };
        } else if (res && res.status === 403) { this.denied = true; }
        else { toast(I.actionFailed.replace('{code}', res ? res.status : '?')); }
      } catch { toast(I.actionFailed.replace('{code}', '?')); }
      this.loading = false;
    },
    clearFilters() { this.f = EMPTY(); this.load(1); },
    pageLabel() {
      return I.pageOf.replace('{page}', this.pageInfo.page).replace('{pages}', this.pageInfo.pages || 1)
        .replace('{count}', this.fmt(this.pageInfo.count));
    },

    ask(kind, row, trigger) {
      const device = kind === 'revoke' ? (row.browser + ' · ' + row.os) : row.name;
      this.dlg = {
        kind, row, trigger, reason: '', busy: false,
        title: kind === 'revoke' ? I.revokeTitle : I.deactivateTitle,
        text: (kind === 'revoke' ? I.revokeText : I.deactivateText)
          .replace('{name}', row.user.name).replace('{device}', device),
        confirmText: kind === 'revoke' ? '{{ t_revoke|escapejs }}' : '{{ t_deactivate|escapejs }}',
      };
      this.$refs.dialog.showModal();
      this.$nextTick(() => this.$refs.reason && this.$refs.reason.focus());
    },
    onDialogClose() {
      if (this.dlg.trigger && document.contains(this.dlg.trigger)) this.dlg.trigger.focus();
      this.dlg.trigger = null;
    },
    async confirmAction() {
      if (this.dlg.reason.trim().length < 3) { toast(I.reasonRequired); return; }
      const { kind, row } = this.dlg;
      const url = kind === 'revoke' ? `${API}sessions/${row.id}/revoke/` : `${API}devices/${row.id}/deactivate/`;
      this.dlg.busy = true;
      try {
        const res = await Auth.apiFetch(url, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ reason: this.dlg.reason.trim(), confirm: true }),
        });
        if (res && res.ok) {
          toast(kind === 'revoke' ? I.revoked : I.deactivated);
          this.$refs.dialog.close();
          await Promise.all([this.load(this.pageInfo.page), this.fetchStats()]);
        } else {
          toast(I.actionFailed.replace('{code}', res ? res.status : '?'));
          if (res && res.status === 409) { this.$refs.dialog.close(); this.load(this.pageInfo.page); }
        }
      } finally { this.dlg.busy = false; }
    },

    async download(kind) {
      const p = this.params(); p.set('file', kind);
      try {
        const res = await Auth.apiFetch(API + this.tab + '/export/?' + p.toString());
        if (!res || !res.ok) { toast(I.exportFailed); return; }
        const blob = await res.blob();
        const m = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '');
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = m ? m[1] : 'export.' + kind;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      } catch { toast(I.exportFailed); }
    },

    statusLabel(s) {
      return { active: I.sActive, revoked: I.sRevoked, expired: I.sExpired, logged_out: I.sLoggedOut, deactivated: I.sDeactivated }[s] || s;
    },
    reasonLabel(r) {
      return { bad_credentials: I.rBad, locked: I.rLocked, inactive: I.rInactive, mfa_failed: I.rMfa }[r] || r || '—';
    },
    place(r) {
      if (r.city === 'School network') return I.schoolNetwork;
      return [r.city, r.country].filter(Boolean).join(', ') || I.unknownLocation;
    },
    aria(key, name, device) { return (I[key] || '').replace('{name}', name).replace('{device}', device); },
    fmt(n) { return (n === undefined || n === null) ? '—' : Number(n).toLocaleString(LOCALE); },
    fmtTime(d) {
      if (!d) return '—';
      try { return new Date(d).toLocaleString(LOCALE, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); }
      catch { return d; }
    },
  };
}
</script>
{% endblock %}
```

Check two things against the real codebase before you rely on them, and adapt if they differ:
- `Auth.isLoggedIn()` exists (it's used by `users.html`).
- `/api/v1/user-admin/organizations/` returns `{results: [{id, name, …}]}` (`users.html` → `fetchOrgs`).

- [ ] **Step 6: Tailwind check.** Run `npm run build:css`, then `git diff --stat static/css/tailwind.css`. If the file changed, the page used a utility the build didn't already include. Replace it with a class from `users.html`, or move it into the scoped `<style>` block, and rebuild until the diff is empty. Never commit a changed `tailwind.css` from this task.

- [ ] **Step 7: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_pages.py tests/test_alpine_single_init.py tests/test_pages.py tests/test_shell_chrome.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 8: Commit**

```bash
git add templates/admin_tools/sessions.html templates/base.html config/urls.py tests/test_session_admin_pages.py
git commit -m "feat(security): Sessions & devices admin page with filters, exports and revoke

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: "Sign-in sessions" panel on the user detail page

**Files:**
- Modify: `templates/admin_tools/user_detail.html`
- Test: `tests/test_session_admin_pages.py` (append)

**Interfaces:**
- Consumes: `GET /api/v1/session-admin/users/<id>/sessions/` → `{user, actions: {revoke_all}, sessions: [session_row], devices: [device_row]}`; `POST …/sessions/<id>/revoke/`; `POST …/users/<id>/revoke-all/` with `{reason, confirm: true}` (Tasks 3 and 5).
- Produces: a self-contained nested Alpine component `userSessionsPanel()` with its own JSON i18n island `user-sessions-i18n` and its own `<dialog id="us-dialog">`. It doesn't touch `userDetailPage()`'s state: the existing page is large, and keeping the panel separate keeps the diff reviewable.

Behaviour:
- The panel sits between the details grid (`<div class="ud-grid mb-6">…</div>`) and the academic-record tabs (`<div class="ud-tabs" role="tablist" …>`).
- If the GET returns anything other than 200 (403: no session capability; 404: out of scope), the panel stays hidden. The page itself already enforces access.
- It lists the 20 most recent sessions (browser · OS, device type, signed in, last activity, status with icon + text). It shows "End session" per row when `actions.revoke` is true, and "Sign out everywhere" (danger) when `actions.revoke_all` is true and at least one session is active.
- It links to `/admin-tools/sessions/?tab=sessions` ("Open Sessions & devices").
- Mutations are disabled while offline. The reason is required (3+ chars). Focus returns to the trigger when the dialog closes.

- [ ] **Step 1: Append the failing test** to `tests/test_session_admin_pages.py`:

```python
def test_user_detail_has_sessions_panel():
    src = read('admin_tools/user_detail.html')
    assert 'x-data="userSessionsPanel()"' in src and 'function userSessionsPanel()' in src
    assert "'/api/v1/session-admin/users/'" in src and 'revoke-all/' in src
    assert 'id="us-dialog"' in src and 'navigator.onLine' in src
    # placed between the details grid and the academic tabs
    assert src.index('userSessionsPanel()') < src.index('class="ud-tabs" role="tablist"')
    assert 'x-init="init()"' not in src
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_pages.py -q -p no:cacheprovider -k sessions_panel`
Expected: FAIL.

- [ ] **Step 3: Implement.** In `templates/admin_tools/user_detail.html`, insert this block immediately **before** the line that opens `<div class="ud-tabs" role="tablist"`. Keep the indentation of the surrounding markup.

```django
      {% trans "Sign-in sessions" as t_us_title %}
      {% trans "Open Sessions & devices" as t_us_open %}
      {% trans "Sign out everywhere" as t_us_all %}
      {% trans "End session" as t_us_revoke %}
      {% trans "No sign-ins recorded yet." as t_us_empty %}
      {% trans "Reason (recorded in the audit log)" as t_us_reason %}
      {% trans "Cancel" as t_us_cancel %}
      {% trans "You're offline — revoking needs a connection to the server." as t_us_offline %}
      {% trans "End this session?" as t_us_q1 %}
      {% trans "Sign this person out everywhere?" as t_us_q2 %}
      {% trans "Every active session ends at its next request, on every device." as t_us_q3 %}
      {% trans "That device is signed out at its next request." as t_us_q4 %}
      {% trans "Done" as t_us_done %}
      {% trans "Action failed ({code})" as t_us_fail %}
      {% trans "A reason of at least 3 characters is required." as t_us_reason_req %}
      {% trans "Active" as t_us_s_active %}
      {% trans "Ended by an administrator" as t_us_s_revoked %}
      {% trans "Expired" as t_us_s_expired %}
      {% trans "Signed out" as t_us_s_out %}
      {% i18n_script "user-sessions-i18n" endTitle=t_us_q1 allTitle=t_us_q2 allText=t_us_q3 endText=t_us_q4 done=t_us_done failed=t_us_fail reasonRequired=t_us_reason_req sActive=t_us_s_active sRevoked=t_us_s_revoked sExpired=t_us_s_expired sLoggedOut=t_us_s_out revokeLabel=t_us_revoke allLabel=t_us_all %}
      <section x-data="userSessionsPanel()" x-show="ready" x-cloak class="ud-card mb-6" aria-labelledby="us-title">
        <div class="flex items-center justify-between gap-2 mb-3">
          <h2 id="us-title" class="font-semibold text-sm">{{ t_us_title }}</h2>
          <span class="flex gap-2">
            <a href="/admin-tools/sessions/?tab=sessions" class="al-btn al-btn-ghost al-btn-sm">{{ t_us_open }}</a>
            <button type="button" class="al-btn al-btn-danger al-btn-sm" x-show="actions.revoke_all && sessions.some(s => s.status === 'active')"
                    :disabled="!online" @click="ask('all', null, $event.currentTarget)">{{ t_us_all }}</button>
          </span>
        </div>
        <p class="text-xs text-muted mb-2" role="status" x-show="!online">{{ t_us_offline }}</p>
        <p class="text-sm text-muted2" x-show="sessions.length === 0">{{ t_us_empty }}</p>
        <ul class="space-y-2" x-show="sessions.length > 0">
          <template x-for="s in sessions" :key="s.id">
            <li class="flex items-center justify-between gap-2 border-t border-border pt-2">
              <span class="min-w-0">
                <span class="text-sm" x-text="s.browser + ' · ' + s.os + ' · ' + s.device_type"></span>
                <span class="block text-xs text-muted" x-text="fmtTime(s.created_at) + ' → ' + fmtTime(s.last_activity_at)"></span>
              </span>
              <span class="flex items-center gap-2 shrink-0">
                <span class="text-xs font-semibold" :style="s.status === 'active' ? 'color:var(--t-success)' : 'color:var(--t-muted2)'">
                  <span aria-hidden="true" x-text="s.status === 'active' ? '●' : '○'"></span>
                  <span x-text="statusLabel(s.status)"></span>
                </span>
                <button type="button" class="al-btn al-btn-secondary al-btn-sm" x-show="s.actions.revoke"
                        :disabled="!online" @click="ask('one', s, $event.currentTarget)"
                        :aria-label="I.revokeLabel + ': ' + s.browser + ' · ' + s.os">{{ t_us_revoke }}</button>
              </span>
            </li>
          </template>
        </ul>
        <dialog id="us-dialog" x-ref="dlg" @close="if (trigger && document.contains(trigger)) trigger.focus(); trigger = null"
                style="border:none;border-radius:var(--r-card);padding:1.5rem;width:min(520px,92vw);background:var(--t-surface);color:var(--t-text);box-shadow:var(--elev-3)">
          <form method="dialog" @submit.prevent="confirm()">
            <h2 class="font-display font-semibold text-lg mb-2" x-text="kind === 'all' ? I.allTitle : I.endTitle"></h2>
            <p class="text-sm text-muted2 mb-3" x-text="kind === 'all' ? I.allText : I.endText"></p>
            <div class="al-field">
              <label for="us-reason" class="al-field__label">{{ t_us_reason }} <span class="al-field__req" aria-hidden="true">*</span></label>
              <input id="us-reason" type="text" class="al-field__control" x-model="reason" maxlength="500" minlength="3" required aria-required="true" x-ref="reason">
            </div>
            <div class="flex justify-end gap-2 mt-4">
              <button type="button" class="al-btn al-btn-secondary" @click="$refs.dlg.close()">{{ t_us_cancel }}</button>
              <button type="submit" class="al-btn al-btn-danger" :disabled="busy || !online" x-text="kind === 'all' ? I.allLabel : I.revokeLabel"></button>
            </div>
          </form>
        </dialog>
      </section>
```

In the `{% block extra_js %}` `<script>`, after `function userDetailPage() { … }`, add:

```js
function userSessionsPanel() {
  const I = JSON.parse(document.getElementById('user-sessions-i18n').textContent);
  const LOCALE = document.documentElement.lang || undefined;
  const ID = (location.pathname.match(/\/admin-tools\/users\/([0-9a-f-]{36})\//i) || [])[1];
  const API = '/api/v1/session-admin/';
  const toast = (msg) => window.dispatchEvent(new CustomEvent('al:toast', { detail: msg }));
  return {
    I, ready: false, online: navigator.onLine, sessions: [], actions: {},
    kind: '', target: null, reason: '', busy: false, trigger: null,
    async init() {
      window.addEventListener('online', () => { this.online = true; });
      window.addEventListener('offline', () => { this.online = false; });
      await this.load();
    },
    async load() {
      if (!ID) return;
      const res = await Auth.apiFetch(API + 'users/' + ID + '/sessions/');
      if (!res || !res.ok) { this.ready = false; return; }
      const d = await res.json();
      this.sessions = d.sessions || [];
      this.actions = d.actions || {};
      this.ready = true;
    },
    ask(kind, s, trigger) {
      this.kind = kind; this.target = s; this.reason = ''; this.trigger = trigger;
      this.$refs.dlg.showModal();
      this.$nextTick(() => this.$refs.reason && this.$refs.reason.focus());
    },
    async confirm() {
      if (this.reason.trim().length < 3) { toast(I.reasonRequired); return; }
      const url = this.kind === 'all' ? `${API}users/${ID}/revoke-all/` : `${API}sessions/${this.target.id}/revoke/`;
      this.busy = true;
      try {
        const res = await Auth.apiFetch(url, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ reason: this.reason.trim(), confirm: true }),
        });
        toast(res && res.ok ? I.done : I.failed.replace('{code}', res ? res.status : '?'));
        if (res && (res.ok || res.status === 409)) { this.$refs.dlg.close(); await this.load(); }
      } finally { this.busy = false; }
    },
    statusLabel(s) { return { active: I.sActive, revoked: I.sRevoked, expired: I.sExpired, logged_out: I.sLoggedOut }[s] || s; },
    fmtTime(d) {
      if (!d) return '—';
      try { return new Date(d).toLocaleString(LOCALE, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); }
      catch { return d; }
    },
  };
}
```

If `user_detail.html` doesn't already `{% load al_i18n %}`, add it to its `{% load %}` line. Then run the Tailwind check from Task 6 Step 6 (`npm run build:css`, and `git diff --stat static/css/tailwind.css` must be empty). Replace any utility that changes the build, e.g. `space-y-2`, `min-w-0` or `shrink-0`, with inline `style=` using `--t-*` tokens or with classes already in the build.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_admin_pages.py tests/test_alpine_single_init.py tests/test_user_admin_console.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add templates/admin_tools/user_detail.html tests/test_session_admin_pages.py
git commit -m "feat(security): sign-in sessions panel and sign-out-everywhere on the user page

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Translation catalogs, CLAUDE.md, full verification

**Files:**
- Modify: `locale/**/django.po` / `django.mo` (regenerated), `CLAUDE.md` (§0)
- Test: none new; this task runs the suites.

**Interfaces:**
- Consumes: everything above.
- Produces: catalogs that contain the new strings; a §0 rule for future agents.

- [ ] **Step 1: Regenerate catalogs.** The host has no gettext binaries, so the repo uses a pure-Python extractor:

```bash
E:/passmark/venv/Scripts/python.exe manage.py al_makemessages
E:/passmark/venv/Scripts/python.exe manage.py bootstrap_translations --compile-only
```

Read `apps/*/management/commands/al_makemessages.py` and `bootstrap_translations.py` `--help` output first and use the flags they actually support. The goal is that new msgids land in `locale/{fr,kri,ar}/LC_MESSAGES/django.po` and the `.mo` files compile. Do **not** hand-translate. English fallback for `ar`/`kri` and fuzzy `fr` are the project's documented state. Check with `git diff --stat locale/` that only catalog files changed.

- [ ] **Step 2: CLAUDE.md.** In §0, directly after the "Login sessions (`apps/accounts/sessions.py`)" bullet, add:

```markdown
- **Session & device admin (`apps/accounts/session_admin.py`, `/api/v1/session-admin/`,
  `/admin-tools/sessions/`)** — the only place that decides who may see or end which
  sign-in records. Capabilities build on `user_admin` (`view`/`export`/`view_sensitive`,
  organisation scope); ending sessions, deactivating devices and sign-out-everywhere need
  `accounts.sessionadmin_revoke` (grantable to auditor/admin; superadmin by role), only on
  strictly lower roles (any role for superadmin), never on yourself. Rows carry a
  server-computed `actions` flag — the UI shows buttons from it, **don't** recompute role
  rules in JS. IPs are masked (`a.b.x.x`, IPv6 /48) without `view_sensitive`, and the `ip`
  filter is ignored then. Unknown-account sign-in attempts are visible only to
  platform-level viewers. Mutations go through `sessions.revoke` /
  `deactivate_device` / `revoke_all_for_user` (they audit); exports use `?file=csv|xlsx`,
  are capped at 50 000 rows and write `*_EXPORT` audit rows. **Never** add
  `refresh_jtis`, `fingerprint_hash` or `email_hash` to a row or export. Admin mutations
  are online-only by design (no outbox). Tests: `tests/test_session_admin_*.py`.
```

- [ ] **Step 3: Verify**, in order:
1. `E:/passmark/venv/Scripts/python.exe manage.py makemigrations --check --dry-run` → "No changes detected".
2. `E:/passmark/venv/Scripts/python.exe manage.py check` → no issues.
3. `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_hardening.py tests/test_session_admin_service.py tests/test_session_admin_api.py tests/test_session_admin_pages.py tests/test_session_core.py tests/test_session_enforcement.py tests/test_session_login.py tests/test_session_tokens.py tests/test_session_client.py tests/test_session_net_labels.py tests/test_user_admin_console.py tests/test_mfa.py tests/test_alpine_single_init.py tests/test_pages.py -q -p no:cacheprovider` → all PASS.
4. Full suite: `E:/passmark/venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -rfE`, with a long timeout, in the background if needed. If the run is killed for memory, run it in two halves (`tests/` files `a*`–`m*`, then `n*`–`z*`, plus `apps/`) and report both. Expected pre-existing failures on `main`: `test_upload_scanning::test_upload_handler_settings`, `test_ui_primitives::test_auth_base_duplicated_blocks_match_base_html`, and the `test_content_variants` / `test_slides` media-fixture failures (this worktree has no `media/` junction). For any **other** failure, decide whether this branch could cause it (does the test touch accounts, admin tools, base.html, sessions or exports?) and report the analysis. Do not fix unrelated tests.
5. `npm run build:css` then `git diff --stat static/css/tailwind.css` → no change.

- [ ] **Step 4: Commit**

```bash
git add locale CLAUDE.md
git commit -m "chore(i18n): session admin strings; docs(claude): session admin rules

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## After this plan

Slice C (reports: active / concurrent / failed / suspicious / new devices / history, with the spec §6 suspicious rules) adds the "Suspicious events (24 h)" KPI tile and a **Reports** tab to `sessions.html` and `reports/<kind>/` routes on top of `session_admin`. Slice D adds the `security.sessions` policy UI in `/admin-tools/security/`, user notifications, and the self-service "Where you're signed in" list on `/settings/`.
