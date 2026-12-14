# Session Policies, Notifications & Self-Service (Slice D) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish the session monitoring feature in three parts:
- **Notifications.** Users get in-app security notifications: a sign-in from a new device, being signed out by an administrator, a deactivated device, being signed out because of the device limit, and suspicious sign-ins (spec rules 2 and 3, checked at sign-in).
- **Self-service.** Users see and end their own sessions under "Where you're signed in" on `/settings/`.
- **Policy settings.** Super admins set the session policy (per-role limits, idle and maximum lifetime, new-device step-up, suspicious alerts) in Security settings.

**Architecture:**
- A new `apps/accounts/session_notify.py` builds and sends the notifications. It persists a `Notification` and pushes it over the personal WebSocket channel, using `apps.chat.services.ws_send_user` the way `notify_user` already does. It never raises, so signing in and revoking can't be broken by a notification failure. `sessions.py` calls it at the right moments.
- A small self-service API, `my_sessions_views.py`, at `/api/v1/sessions/mine/`, reuses Slice A's `revoke` / `revoke_all_for_user` / `logout`.
- The policy card adds a `sessions` section to the security page's existing `serviceSettings()` loader. The backend (`runtime_config` section `sessions` plus `ServiceSettingsView`) already exists and is audited.

**Tech Stack:** Django 5, DRF, Channels, Alpine.js 3, the committed Tailwind build, pytest-django (SQLite + LocMem + in-memory channel layer).

**Spec:** `docs/superpowers/specs/2026-10-23-session-device-monitoring-design.md`: §3 decision 2 (step-up) and decision 3 (limits); §4 "Settings — security.sessions"; §6 (rules 2 and 3 "also evaluated at login to drive the alert"); §7 "`/settings/` — Where you're signed in"; §8 Notifications; §9. Slices A–C are merged (`9f771cd`).

## Global Constraints

- Python: `E:/passmark/venv/Scripts/python.exe`, run from the worktree root `E:/passmark-session-core` (branch `feat/session-policies`, already created off `main` @ `9f771cd`). The worktree has no venv and no `node_modules`. Build Tailwind with `E:/passmark/node_modules/.bin/tailwindcss -c tailwind.config.js -i static/css/tailwind.src.css -o <tmp> --minify`; it must be byte-identical with and without the template changes. Never commit `static/css/tailwind.css`.
- Never use `git stash`. Always `git add` explicit paths. Keep each file's existing line endings. Commits use Conventional Commits with a scope and end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Notifications** (spec §8):
  - **Channel:** in-app only, `Notification(notification_type='system', is_important=True, related_object_type='security', action_url='/settings/#sessions')`, plus a WebSocket push. No email: offline deployments use a dummy email backend, and the spec makes email optional.
  - **Language:** written in the recipient's language (`translation.override(user.language)`).
  - **Content:** an admin's typed reason is **never** shown to the user ("an administrator"), and an IP is never shown in full; the most a notification includes is city/country or "School network".
  - **Failure:** sending must never raise into the caller; failures are logged at `warning`.
- **Which events notify whom:**
  - new-device sign-in → the user;
  - session ended by an admin (`REASON_ADMIN`) → the user;
  - sign-out everywhere by an admin (`REASON_ADMIN_ALL`, n > 0) → the user;
  - device deactivated → the device's user;
  - concurrent-limit eviction → the user;
  - suspicious sign-in → the user, only when `runtime_config.sessions()['suspicious_alerts']` is on;
  - **no** notification for the user's own sign-outs, password-change revocations, suspensions or logouts.
- **Rules at sign-in** (spec §6, same thresholds as `session_reports`):
  - `success_after_failures`: at least `session_reports.SUCCESS_AFTER` (3) failed attempts for this user within `session_reports.BURST_WINDOW` (15 min) before this sign-in.
  - `new_country`: this session has a country, the user has an earlier labelled session, and none of the earlier sessions has this country.
  - Import the thresholds from `session_reports`; never duplicate the numbers.
- **Self-service API** (`/api/v1/sessions/mine/`): own sessions only, so another user's session is a **404**. `IsActiveUser`. The current session is `request.login_session_id` (JWT path).
  - **Ending the current session** = logout.
  - **Ending another own session** = `sessions.revoke(user, s, reason=REASON_OTHER_DEVICES, audit=True)`.
  - **"Sign out everywhere else"** = `revoke_all_for_user(user, user, reason=REASON_OTHER_DEVICES, keep_sid=current, audit=True)`; it needs a current sid, otherwise **400**.
  - An already-ended session → **409**.
  - IPs are shown through `session_admin.mask_ip(ip, False)`.
- **Policy card:** the existing `GET/PUT /api/v1/security/services/sessions/` (superadmin-only, validated by `runtime_config`, hash-chain audited). Fields and bounds: `limit_guest|student|parent|auditor|teacher|admin|superadmin` 0–50 (0 = unlimited), `idle_timeout_hours` 1–720, `max_lifetime_days` 1–90, `new_device_stepup` bool, `suspicious_alerts` bool.
- UI rules (as in Slices B and C):
  - `--t-*` tokens, `.al-btn` hierarchy, and `.al-field` with `<label for>`;
  - `.al-switch` for booleans (as the security page already uses);
  - confirmations through `AlDialog.confirm({danger: true, returnFocus})`;
  - status shown as icon + text, aria-labels that contain the visible text, ≥ 44 px targets;
  - no `x-html`, no `x-init="init()"`, `Auth`, never `window.Auth`, no new Tailwind utilities;
  - every string through `{% trans %}` / the i18n island, and logical properties.
  - The self-service actions are online-only and say so while offline.

## Review Focus

1. **A notification failure** (`Notification` insert error, a channel-layer outage) during sign-in or a revoke → the sign-in or revoke still succeeds. Pinned in Task 1 (`test_notification_failure_never_breaks_sign_in`).
2. **A user calling the self-service API on someone else's session id** → 404, and nothing is ended. Pinned in Task 2 (`test_cannot_end_someone_elses_session`).
3. **"Sign out everywhere else" from a cookie-authenticated request** (no current sid) → 400, never "sign out everywhere including here" by accident. Pinned in Task 2 (`test_end_others_needs_a_current_session`).
4. **A suspicious-sign-in notification when alerts are switched off** → none sent; with alerts on, the success-after-3-failures rule fires at exactly 3 failures and not at 2. Pinned in Task 1 (`test_success_after_failures_*`, `test_alerts_off_*`).
5. **A notification text that leaks the admin's reason or a full IP** → never. Pinned in Task 1 (`test_admin_reason_and_ip_never_in_notifications`).

## File Structure

| File | Responsibility |
|---|---|
| `apps/accounts/session_notify.py` (new) | build and send security notifications; rules 2–3 at sign-in |
| `apps/accounts/sessions.py` | call `session_notify` at sign-in, eviction, admin revoke, revoke-all, deactivate |
| `apps/accounts/session_admin_views.py` | drop the redundant `al:susp24` stats cache; allow-list export-audit `filters` |
| `apps/accounts/my_sessions_views.py` (new) | self-service API |
| `config/api_router.py` | register `sessions/mine` |
| `templates/accounts/settings.html` | "Where you're signed in" section (`id="sessions"`) |
| `templates/admin_tools/security.html` | "Sign-in sessions" policy card |
| `locale/**`, `CLAUDE.md` | Task 5 |
| `tests/test_session_notifications.py`, `tests/test_my_sessions.py`, `tests/test_session_policy_pages.py` (new); `tests/test_session_admin_api.py` (adjust) | tests |

---

### Task 1: Security notifications (`apps/accounts/session_notify.py`) and their hooks

**Files:**
- Create: `apps/accounts/session_notify.py`
- Modify: `apps/accounts/sessions.py` (`open_session`, `_enforce_limit`, `revoke`, `revoke_all_for_user`, `deactivate_device`)
- Test: `tests/test_session_notifications.py` (new)

**Interfaces:**
- Consumes: `apps.notifications.models.Notification` (`TYPE_SYSTEM`, fields `recipient`, `notification_type`, `title`, `message`, `action_url`, `action_text`, `related_object_type`, `is_important`); `apps.chat.services.ws_send_user(user_id, payload)`; `apps.core.runtime_config.sessions()`; `session_reports.BURST_WINDOW`, `session_reports.SUCCESS_AFTER`; models `LoginAttempt`, `LoginSession`, `Device`.
- Produces:
  - `ACTION_URL = '/settings/#sessions'`
  - `new_device(session)`, `signed_out_by_admin(session)`, `signed_out_everywhere(user, count)`, `device_deactivated(device, count)`, `evicted_by_limit(session)` → `Notification | None`
  - `sign_in_alerts(session) -> list[Notification]`
  - `after_sign_in(session) -> None` (never raises)
  - every builder writes in the recipient's language and never raises

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_notifications.py`:

```python
"""Security notifications for sign-in events (Slice D)."""
from datetime import timedelta
from unittest import mock

import pytest
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts import session_notify, sessions
from apps.accounts.models import LoginAttempt, LoginSession, User
from apps.core import runtime_config
from apps.notifications.models import Notification

pytestmark = pytest.mark.django_db
rf = RequestFactory()
ANDROID = ('Mozilla/5.0 (Linux; Android 13; SM-A135F) AppleWebKit/537.36 '
           '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36')


def mk(email='amina@x.t', role='student'):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name='Amina',
                                    last_name='T', role=role)


def sign_in(user, device='d', ip='41.77.1.2'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip, HTTP_USER_AGENT=ANDROID),
                                 device_hash=sessions.hash_device_token(device))[1]


def notes(user):
    return list(Notification.objects.filter(recipient=user, related_object_type='security')
                .order_by('created_at'))


@pytest.fixture
def admin():
    return mk('root@x.t', 'superadmin')


class TestNewDevice:
    def test_first_ever_sign_in_is_quiet(self):
        u = mk()
        sign_in(u, 'a')
        assert notes(u) == []

    def test_second_device_notifies_once(self):
        u = mk()
        sign_in(u, 'a')
        sign_in(u, 'b')
        sign_in(u, 'b')
        got = notes(u)
        assert len(got) == 1
        n = got[0]
        assert n.is_important and n.action_url == session_notify.ACTION_URL
        assert 'Chrome on Android' in n.message
        assert '41.77' not in n.message


class TestAdminActions:
    def test_admin_revoke_notifies_without_reason_or_ip(self, admin):
        u = mk()
        s = sign_in(u, 'a')
        sessions.revoke(admin, s, reason=LoginSession.REASON_ADMIN, note='secret reason 123')
        n = notes(u)[-1]
        assert 'secret reason 123' not in n.title + n.message
        assert '41.77' not in n.message

    def test_admin_reason_and_ip_never_in_notifications(self, admin):
        u = mk()
        s = sign_in(u, 'a')
        sign_in(u, 'b')
        sessions.revoke_all_for_user(admin, u, reason=LoginSession.REASON_ADMIN_ALL, note='hidden-why')
        sessions.deactivate_device(admin, s.device, note='hidden-why-2')
        for n in notes(u):
            assert 'hidden-why' not in n.title + n.message and '41.77' not in n.message

    def test_sign_out_everywhere_counts(self, admin):
        u = mk()
        sign_in(u, 'a')
        sign_in(u, 'b')
        before = len(notes(u))
        sessions.revoke_all_for_user(admin, u, reason=LoginSession.REASON_ADMIN_ALL, note='x')
        after = notes(u)
        assert len(after) == before + 1 and '2' in after[-1].message

    def test_nothing_to_sign_out_is_quiet(self, admin):
        u = mk()
        sessions.revoke_all_for_user(admin, u, reason=LoginSession.REASON_ADMIN_ALL, note='x')
        assert notes(u) == []

    def test_device_deactivation_notifies(self, admin):
        u = mk()
        s = sign_in(u, 'a')
        sessions.deactivate_device(admin, s.device, note='x')
        assert len(notes(u)) == 1

    def test_own_actions_are_quiet(self):
        u = mk()
        a = sign_in(u, 'a')
        b = sign_in(u, 'b')
        before = len(notes(u))
        sessions.revoke(u, a, reason=LoginSession.REASON_OTHER_DEVICES, audit=False)
        sessions.logout(b.id)
        sessions.revoke_all_for_user(None, u, reason=LoginSession.REASON_PASSWORD, audit=False)
        sessions.revoke_all_for_user(None, u, reason=LoginSession.REASON_SUSPEND, audit=False)
        assert len(notes(u)) == before


class TestLimitEviction:
    def test_eviction_notifies(self, monkeypatch):
        base = sessions.policy()
        monkeypatch.setattr(sessions, 'policy', lambda: {**base, 'limit_student': 1})
        u = mk()
        sign_in(u, 'a')
        sign_in(u, 'b')
        titles = [n.title for n in notes(u)]
        assert any('signed out' in t.lower() for t in titles)


class TestSignInAlerts:
    def _fail(self, u, minutes_ago):
        LoginAttempt.objects.create(user=u, email_hash=sessions.hash_email(u.email), success=False,
                                    failure_reason='bad_credentials',
                                    created_at=timezone.now() - timedelta(minutes=minutes_ago))

    def test_success_after_failures_threshold(self):
        u = mk()
        sign_in(u, 'a')
        for m in (14, 10, 5):
            self._fail(u, m)
        sign_in(u, 'a')
        assert any('Unusual' in n.title for n in notes(u))

    def test_success_after_failures_below_threshold(self):
        u = mk()
        sign_in(u, 'a')
        for m in (10, 5):
            self._fail(u, m)
        sign_in(u, 'a')
        assert not any('Unusual' in n.title for n in notes(u))

    def test_alerts_off_sends_nothing(self, monkeypatch):
        base = runtime_config.sessions()
        monkeypatch.setattr(runtime_config, 'sessions', lambda: {**base, 'suspicious_alerts': False})
        u = mk()
        sign_in(u, 'a')
        for m in (14, 10, 5):
            self._fail(u, m)
        sign_in(u, 'a')
        assert not any('Unusual' in n.title for n in notes(u))

    def test_new_country_alert(self):
        u = mk()
        first = sign_in(u, 'a')
        LoginSession.objects.filter(pk=first.pk).update(geo_country='SL')
        later = sign_in(u, 'a')
        LoginSession.objects.filter(pk=later.pk).update(geo_country='GH')
        later.refresh_from_db()
        got = session_notify.sign_in_alerts(later)
        assert len(got) == 1 and 'GH' in got[0].message

    def test_same_country_or_first_label_is_quiet(self):
        u = mk()
        first = sign_in(u, 'a')
        LoginSession.objects.filter(pk=first.pk).update(geo_country='SL')
        first.refresh_from_db()
        assert session_notify.sign_in_alerts(first) == []     # first labelled sign-in
        again = sign_in(u, 'a')
        LoginSession.objects.filter(pk=again.pk).update(geo_country='SL')
        again.refresh_from_db()
        assert session_notify.sign_in_alerts(again) == []


class TestFailSoftAndPush:
    def test_notification_failure_never_breaks_sign_in(self):
        u = mk()
        sign_in(u, 'a')
        with mock.patch.object(Notification.objects, 'create', side_effect=RuntimeError('db down')):
            s = sign_in(u, 'b')                     # would notify: new device
            assert sessions.is_active(s.id)
            assert sessions.revoke(mk('root@x.t', 'superadmin'), s,
                                   reason=LoginSession.REASON_ADMIN, note='x') is True

    def test_pushes_over_the_personal_channel(self):
        u = mk()
        sign_in(u, 'a')
        with mock.patch('apps.chat.services.ws_send_user') as push:
            sign_in(u, 'b')
        assert push.called
        payload = push.call_args[0][1]['payload']
        assert payload['url'] == session_notify.ACTION_URL and payload['title']
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_notifications.py -q -p no:cacheprovider`
Expected: `ImportError: cannot import name 'session_notify'`.

- [ ] **Step 3: Implement** — create `apps/accounts/session_notify.py`:

```python
"""Security notifications for sign-in events (spec §8, Slice D).

In-app only: a Notification row plus a push over the user's personal
WebSocket channel (the same channel chat notifications use). Written in the
recipient's language. Never shows an administrator's typed reason or a full
IP address. Never raises: a notification problem must not break signing in
or signing someone out.
"""
import logging

from django.conf import settings
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.core import runtime_config

from .models import LoginAttempt, LoginSession

logger = logging.getLogger(__name__)
ACTION_URL = '/settings/#sessions'
SCHOOL_NETWORK = 'School network'      # the label apps.accounts.geo stores for LAN addresses


def _lang(user):
    return translation.override(getattr(user, 'language', None) or settings.LANGUAGE_CODE)


def _device(browser, os_name):
    return _('%(browser)s on %(os)s') % {'browser': browser or _('a browser'),
                                         'os': os_name or _('an unknown system')}


def _place(session):
    if session.geo_city == SCHOOL_NETWORK:
        return _('the school network')
    return ', '.join(p for p in (session.geo_city, session.geo_country) if p)


def _send(user, title, body):
    try:
        from apps.notifications.models import Notification
        note = Notification.objects.create(
            recipient=user, notification_type=Notification.TYPE_SYSTEM, title=title[:255],
            message=body, action_url=ACTION_URL, action_text=_('Review your sign-ins')[:100],
            related_object_type='security', is_important=True)
    except Exception:
        logger.warning('security notification could not be saved', exc_info=True)
        return None
    try:
        from apps.chat.services import ws_send_user
        ws_send_user(user.id, {'type': 'notify', 'payload': {
            'type': 'notification', 'id': str(note.id), 'notification_type': note.notification_type,
            'title': note.title, 'body': note.message, 'url': ACTION_URL,
            'created_at': note.created_at.isoformat()}})
    except Exception:
        logger.warning('security notification push failed', exc_info=True)
    return note


def new_device(session):
    user = session.user
    with _lang(user):
        place = _place(session)
        args = {'device': _device(session.browser, session.os), 'place': place}
        body = (_('Someone signed in to your account from %(device)s (%(place)s). '
                  'If this was you, there is nothing to do.') % args if place else
                _('Someone signed in to your account from %(device)s. '
                  'If this was you, there is nothing to do.') % args)
        return _send(user, _('New sign-in to your account'), body)


def signed_out_by_admin(session):
    user = session.user
    with _lang(user):
        return _send(user, _('You were signed out'),
                     _('An administrator ended your session on %(device)s.')
                     % {'device': _device(session.browser, session.os)})


def signed_out_everywhere(user, count):
    with _lang(user):
        return _send(user, _('You were signed out everywhere'),
                     ngettext('An administrator signed you out of %(n)d session.',
                              'An administrator signed you out of all %(n)d sessions.', count)
                     % {'n': count})


def device_deactivated(device, count):
    user = device.user
    with _lang(user):
        return _send(user, _('A device was removed from your account'),
                     _('An administrator removed %(device)s from your devices and signed it out. '
                       'The next sign-in from it will count as a new device.')
                     % {'device': device.device_name or _('a device')})


def evicted_by_limit(session):
    user = session.user
    with _lang(user):
        return _send(user, _('You were signed out on another device'),
                     _('You were signed out of %(device)s because you are signed in on more '
                       'devices than allowed.') % {'device': _device(session.browser, session.os)})


def sign_in_alerts(session):
    """Spec §6 rules 2 and 3, checked at sign-in (thresholds from session_reports)."""
    if not runtime_config.sessions().get('suspicious_alerts', True):
        return []
    from . import session_reports as sr
    user, at, out = session.user, session.created_at, []
    with _lang(user):
        fails = LoginAttempt.objects.filter(user_id=session.user_id, success=False,
                                            created_at__gte=at - sr.BURST_WINDOW,
                                            created_at__lt=at).count()
        if fails >= sr.SUCCESS_AFTER:
            out.append(_send(user, _('Unusual sign-in to your account'), ngettext(
                'Your account was signed in after %(n)d failed attempt in the previous 15 minutes. '
                'If this wasn’t you, change your password now.',
                'Your account was signed in after %(n)d failed attempts in the previous 15 minutes. '
                'If this wasn’t you, change your password now.', fails) % {'n': fails}))
        if session.geo_country:
            earlier = LoginSession.objects.filter(user_id=session.user_id,
                                                  created_at__lt=at).exclude(pk=session.pk)
            if (earlier.exclude(geo_country='').exists()
                    and not earlier.filter(geo_country=session.geo_country).exists()):
                out.append(_send(user, _('Sign-in from a new country'), _(
                    'Your account was signed in from %(country)s for the first time. '
                    'If this wasn’t you, change your password now.')
                    % {'country': session.geo_country}))
    return [n for n in out if n]


def after_sign_in(session):
    try:
        if session.is_new_device and LoginSession.objects.filter(
                user_id=session.user_id, created_at__lt=session.created_at).exists():
            new_device(session)
        sign_in_alerts(session)
    except Exception:
        logger.warning('sign-in notifications failed', exc_info=True)
```

Then wire it into `apps/accounts/sessions.py` (`from . import session_notify` at module level; `session_notify` imports nothing from `sessions`):
- `open_session`: as the last statement before `return refresh, session`, call `session_notify.after_sign_in(session)`.
- `_enforce_limit`: in the final loop, change it to `if _end(s, …REASON_LIMIT…): session_notify.evicted_by_limit(s)`.
- `revoke`: after the audit block, `if ended and reason == LoginSession.REASON_ADMIN: session_notify.signed_out_by_admin(session)`.
- `revoke_all_for_user`: before `return n`, `if reason == LoginSession.REASON_ADMIN_ALL and n: session_notify.signed_out_everywhere(user, n)`.
- `deactivate_device`: before `return n`, `session_notify.device_deactivated(device, n)`.

The `new_device` "first ever sign-in" check looks for an earlier session, so a brand-new account (registration or first login) gets no "new sign-in" notification.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_notifications.py tests/test_session_core.py tests/test_session_hardening.py tests/test_session_login.py tests/test_session_tokens.py tests/test_session_admin_api.py -q -p no:cacheprovider`
Expected: all PASS. If an existing test asserts an exact `Notification` count for other features, check whether this change legitimately adds a row (e.g. a second-device sign-in in that test) and adjust only with a clear reason in the report.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/session_notify.py apps/accounts/sessions.py tests/test_session_notifications.py
git commit -m "feat(security): in-app security notifications for sign-in events

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Self-service API (`/api/v1/sessions/mine/`) and two console cleanups

**Files:**
- Create: `apps/accounts/my_sessions_views.py`
- Modify: `config/api_router.py`, `apps/accounts/session_admin_views.py`
- Test: `tests/test_my_sessions.py` (new); `tests/test_session_admin_api.py` (adjust the stats-cache test)

**Interfaces:**
- Consumes: `sessions.revoke`, `sessions.revoke_all_for_user`, `sessions.logout`, `sessions.open_session`; `session_admin.effective_status`, `session_admin.mask_ip`; `LoginSession.REASON_OTHER_DEVICES`, `STATUS_ACTIVE`; `permissions.IsActiveUser`; `request.login_session_id` (set by `SessionJWTAuthentication`, absent on cookie auth).
- Produces:
  - `GET /api/v1/sessions/mine/` → `{current: <sid>|null, results: [row…]}` (live sessions first, then the most recent ended ones; at most 20). Each row is `{id, browser, os, device_type, place, ip (masked), created_at, last_activity_at, status (effective), current: bool, is_new_device, mfa_used}`.
  - `POST /api/v1/sessions/mine/<uuid>/end/` → `{ended: true, signed_out_here: bool}`. It returns 404 for another user's or an unknown id, and 409 if the session has already ended.
  - `POST /api/v1/sessions/mine/end-others/` → `{sessions_ended: n}`. It returns 400 when the request has no current session.
  - View class `MySessionsViewSet`.

Cleanups in `session_admin_views.py`:
- **Redundant cache.** `stats` wraps `reports.suspicious_count_24h` in its own `al:susp24:<id>` cache, but `session_reports` already caches the flag list for 60 s. Remove the view-level cache so the KPI is at most 60 s old, not 120 s. Change the Slice C test that counted computations so it patches `session_reports.suspicious_flags` (the cached function's inner compute) instead. Keep its intent: two stats calls within 60 s compute once.
- **Audit filters.** Exports store `dict(request.query_params)` unbounded in the append-only audit chain. Add `_audit_filters(params)`: keep only the known filter keys (`q, organization, ip, device_type, browser, os, country, city, from, to, status, new_device, success, reason, kind, file, page_size`), with each value truncated to 200 characters and at most 5 values per key. Use it in `_export_response` and in the report export.

- [ ] **Step 1: Write the failing tests** — create `tests/test_my_sessions.py`:

```python
"""Self-service "Where you're signed in" API (Slice D)."""
import pytest
from django.test import RequestFactory
from rest_framework.test import APIClient

from apps.accounts import sessions
from apps.accounts.models import AuditLog, LoginSession, User

pytestmark = pytest.mark.django_db
rf = RequestFactory()
BASE = '/api/v1/sessions/mine/'


def mk(email='amina@x.t', role='student'):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name='Amina',
                                    last_name='T', role=role)


def sign_in(user, device='d', ip='41.77.1.2'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip),
                                 device_hash=sessions.hash_device_token(device))


def bearer(refresh):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {refresh.access_token}')
    return c


@pytest.fixture
def user():
    return mk()


class TestList:
    def test_lists_only_own_sessions_and_marks_current(self, user):
        here_refresh, here = sign_in(user, 'here')
        _, other = sign_in(user, 'phone')
        sign_in(mk('bob@x.t'), 'bob')
        d = bearer(here_refresh).get(BASE).data
        ids = {r['id'] for r in d['results']}
        assert ids == {str(here.id), str(other.id)}
        assert d['current'] == str(here.id)
        assert [r['current'] for r in d['results'] if r['id'] == str(here.id)] == [True]
        row = d['results'][0]
        assert row['ip'] == '41.77.x.x'
        assert not {'refresh_jtis', 'fingerprint_hash', 'user_agent'} & set(row)

    def test_needs_authentication(self):
        assert APIClient().get(BASE).status_code == 401


class TestEnd:
    def test_end_another_own_session(self, user):
        here_refresh, here = sign_in(user, 'here')
        _, other = sign_in(user, 'phone')
        r = bearer(here_refresh).post(f'{BASE}{other.id}/end/')
        assert r.status_code == 200 and r.data == {'ended': True, 'signed_out_here': False}
        assert not sessions.is_active(other.id) and sessions.is_active(here.id)
        other.refresh_from_db()
        assert other.revoke_reason == LoginSession.REASON_OTHER_DEVICES
        assert AuditLog.objects.filter(action='SESSION_REVOKED').exists()

    def test_end_current_signs_out_here(self, user):
        here_refresh, here = sign_in(user, 'here')
        c = bearer(here_refresh)
        r = c.post(f'{BASE}{here.id}/end/')
        assert r.status_code == 200 and r.data['signed_out_here'] is True
        assert not sessions.is_active(here.id)
        assert c.get(BASE).status_code == 401

    def test_cannot_end_someone_elses_session(self, user):
        here_refresh, _ = sign_in(user, 'here')
        _, bobs = sign_in(mk('bob@x.t'), 'bob')
        assert bearer(here_refresh).post(f'{BASE}{bobs.id}/end/').status_code == 404
        assert sessions.is_active(bobs.id)
        assert bearer(here_refresh).post(f'{BASE}not-a-uuid/end/').status_code == 404

    def test_already_ended_is_409(self, user):
        here_refresh, _ = sign_in(user, 'here')
        _, other = sign_in(user, 'phone')
        sessions.logout(other.id)
        assert bearer(here_refresh).post(f'{BASE}{other.id}/end/').status_code == 409


class TestEndOthers:
    def test_signs_out_everywhere_else(self, user):
        here_refresh, here = sign_in(user, 'here')
        sign_in(user, 'phone')
        sign_in(user, 'lab')
        r = bearer(here_refresh).post(f'{BASE}end-others/')
        assert r.status_code == 200 and r.data == {'sessions_ended': 2}
        assert sessions.is_active(here.id)
        assert LoginSession.objects.filter(user=user, status='active').count() == 1

    def test_end_others_needs_a_current_session(self, user):
        sign_in(user, 'phone')
        c = APIClient()
        c.force_authenticate(user)                       # no JWT → no login_session_id
        assert c.post(f'{BASE}end-others/').status_code == 400
        assert LoginSession.objects.filter(user=user, status='active').count() == 1


class TestAuditFilters:
    def test_export_audit_keeps_only_known_filter_keys(self):
        from apps.accounts.session_admin_views import _audit_filters
        from django.http import QueryDict
        qd = QueryDict(mutable=True)
        qd.setlist('q', ['amina'])
        qd.setlist('junk', ['x' * 10000])
        qd.setlist('from', ['y' * 500])
        out = _audit_filters(qd)
        assert 'junk' not in out and out['q'] == ['amina'] and len(out['from'][0]) == 200
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_my_sessions.py -q -p no:cacheprovider`
Expected: FAIL (404 routes; `ImportError: _audit_filters`).

- [ ] **Step 3: Implement** — create `apps/accounts/my_sessions_views.py`:

```python
"""Self-service sign-in sessions — /api/v1/sessions/mine/ (spec §7, Slice D).

A user sees and ends only their own sessions. The current session is the one
the request's JWT belongs to (request.login_session_id).
"""
import uuid

from django.http import Http404
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import session_admin as sa
from . import sessions
from .models import LoginSession
from .permissions import IsActiveUser
from .user_admin import AdminActionConflict

RECENT = 20


class MySessionsViewSet(viewsets.GenericViewSet):
    permission_classes = [IsActiveUser]
    pagination_class = None

    def _current(self):
        return getattr(self.request, 'login_session_id', None)

    def _own(self, pk):
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404
        s = LoginSession.objects.filter(user=self.request.user, pk=pk).first()
        if s is None:
            raise Http404
        return s

    def _row(self, s, current):
        status = sa.effective_status(s)
        return {
            'id': str(s.id), 'browser': s.browser, 'os': s.os, 'device_type': s.device_type,
            'place': ', '.join(p for p in (s.geo_city, s.geo_country) if p),
            'ip': sa.mask_ip(s.ip_address, False),
            'created_at': s.created_at.isoformat(), 'last_activity_at': s.last_activity_at.isoformat(),
            'status': status, 'current': str(s.id) == current,
            'is_new_device': s.is_new_device, 'mfa_used': s.mfa_used,
        }

    def list(self, request):
        current = self._current()
        recent = list(LoginSession.objects.filter(user=request.user).order_by('-created_at')[:RECENT])
        rows = [self._row(s, current) for s in recent]
        rows.sort(key=lambda r: (r['status'] != LoginSession.STATUS_ACTIVE, not r['current']))
        return Response({'current': current, 'results': rows})

    @action(detail=True, methods=['post'])
    def end(self, request, pk=None):
        s = self._own(pk)
        if sa.effective_status(s) != LoginSession.STATUS_ACTIVE:
            raise AdminActionConflict({'detail': 'This session has already ended.'})
        here = str(s.id) == self._current()
        if here:
            sessions.logout(s.id)
        else:
            sessions.revoke(request.user, s, reason=LoginSession.REASON_OTHER_DEVICES,
                            request=request, audit=True)
        return Response({'ended': True, 'signed_out_here': here})

    @action(detail=False, methods=['post'], url_path='end-others')
    def end_others(self, request):
        current = self._current()
        if not current:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'detail': 'Sign in again on this device to use this.'})
        n = sessions.revoke_all_for_user(request.user, request.user,
                                         reason=LoginSession.REASON_OTHER_DEVICES,
                                         keep_sid=current, request=request, audit=True)
        return Response({'sessions_ended': n})
```

In `config/api_router.py`, `from apps.accounts.my_sessions_views import MySessionsViewSet`, and register `router.register(r'sessions/mine', MySessionsViewSet, basename='my-session')`. Check first that no existing prefix starts with `sessions` (`grep -n "register(r'sessions" config/api_router.py`). If one does, register `my-sessions` instead and update the tests and Task 3's URL to match.

In `apps/accounts/session_admin_views.py`:

```python
_AUDIT_FILTER_KEYS = ('q', 'organization', 'ip', 'device_type', 'browser', 'os', 'country', 'city',
                      'from', 'to', 'status', 'new_device', 'success', 'reason', 'kind', 'file',
                      'page_size')


def _audit_filters(params):
    return {k: [str(v)[:200] for v in params.getlist(k)[:5]]
            for k in _AUDIT_FILTER_KEYS if k in params}
```

Use `_audit_filters(self.request.query_params)` and `_audit_filters(request.query_params)` in place of the two `dict(... .query_params)` calls. In `SessionAdminMetaViewSet.stats`, drop the `al:susp24` cache block and call `reports.suspicious_count_24h(request.user)` directly. Update the Slice C cache test in `tests/test_session_admin_api.py` to patch the inner compute function (`session_reports.suspicious_flags`) with a counting wrapper, and remove its manual `al:susp24` key clearing. Keep its assertion: two stats calls → one compute.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_my_sessions.py tests/test_session_admin_api.py tests/test_session_reports.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/my_sessions_views.py apps/accounts/session_admin_views.py config/api_router.py tests/test_my_sessions.py tests/test_session_admin_api.py
git commit -m "feat(security): self-service session API; bounded export audit filters; one KPI cache

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: "Where you're signed in" on `/settings/`

**Files:**
- Modify: `templates/accounts/settings.html`
- Test: `tests/test_session_policy_pages.py` (new)

**Interfaces:**
- Consumes: `GET /api/v1/sessions/mine/`, `POST /api/v1/sessions/mine/<id>/end/`, `POST /api/v1/sessions/mine/end-others/` (Task 2); `AlDialog.confirm({icon, title, text, confirmText, cancelText, danger, returnFocus}) → {isConfirmed}`; `Auth.apiFetch`, `Auth.clear()`; `{% load al_i18n %}` + `{% i18n_script %}`.
- Produces: a section `<section id="sessions" x-data="mySessions()">` as the **last** section of the page, and a component `mySessions()` defined in this template's `{% block extra_js %}`. Add that block if the template has none; check how `settings.html` currently loads its page JS and follow that pattern.

Behaviour:
- **Section header.** "Where you're signed in", with the sub-line "Sign-ins to your account. End any you don't recognise."
- **Rows.** One row per session: an icon for `device_type` (`aria-hidden`), `browser · os`, the place (or "Unknown location"), the masked IP in `font-mono`, the "Signed in" time, the "Last active" time, and a status shown as icon + text ("Active" / "Ended" / "Expired" / "Signed out"). The current session shows a "This device" badge. Active non-current rows get an "End session" button (`al-btn al-btn-secondary al-btn-sm`, `aria-label` = "End session — {device}"). The current row gets a "Sign out here" button. Ended rows show no button.
- **"Sign out everywhere else."** An `al-btn al-btn-danger` button, shown when there is at least one other active session. It confirms with `AlDialog.confirm({danger: true, returnFocus: $event.currentTarget})`, then POSTs `end-others/`, toasts "Signed out on {n} other devices" (singular/plural pair, chosen by `n === 1`), and reloads the list.
- **Ending a session.** "End session" confirms, then POSTs `end/`. If the response says `signed_out_here: true` (from "Sign out here"), call `Auth.clear()` and go to `/login/`. Otherwise reload the list.
- **Errors.** Toast the server's `detail` when it is a string; otherwise "Something went wrong ({code})".
- **Offline.** All buttons are disabled while `navigator.onLine` is false, with the note "You're offline — ending sessions needs a connection to the server." (`role="status"`).
- **Failed list load.** Show a short "Couldn't load your sign-ins." line with a "Try again" button.
- **Notifications link here.** `/settings/#sessions` must scroll to the section: `id="sessions"` on the section, plus `scroll-margin-top` in a scoped `<style>`.

- [ ] **Step 1: Write the failing tests** — create `tests/test_session_policy_pages.py`:

```python
"""Static + render checks for the Slice D pages."""
from pathlib import Path

import pytest
from django.test import Client

TEMPLATES = Path(__file__).resolve().parent.parent / 'templates'


def read(rel):
    return (TEMPLATES / rel).read_text(encoding='utf-8')


@pytest.mark.django_db
def test_settings_page_renders_with_sessions_section():
    html = Client().get('/settings/').content.decode()
    assert 'id="sessions"' in html and 'mySessions()' in html


def test_my_sessions_contract():
    src = read('accounts/settings.html')
    assert "'/api/v1/sessions/mine/'" in src and 'end-others/' in src
    assert ("end/'" in src) or ('end/`' in src)
    assert 'AlDialog.confirm(' in src and 'danger: true' in src and 'returnFocus' in src
    assert 'navigator.onLine' in src and 'Auth.clear()' in src
    assert 'x-html' not in src and 'x-init="init()"' not in src and 'window.Auth' not in src
    assert 'scroll-margin-top' in src
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_policy_pages.py -q -p no:cacheprovider`
Expected: FAIL.

- [ ] **Step 3: Implement** the section and `mySessions()` as described, following the page's existing markup (`bg-surface border border-border rounded-2xl p-6`, `font-display font-semibold text-sm`) and the session-console patterns (`AlAvatar` isn't needed here). Put every string in `{% trans %}` and the island. Use a `<ul>` with one `<li>` per row, not a table: the page is narrow (`max-w-2xl`).

- [ ] **Step 4: Tailwind check** (byte-identical build with and without the change; utilities already present in `settings.html` or `users.html` only).

- [ ] **Step 5: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_policy_pages.py tests/test_alpine_single_init.py tests/test_pages.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add templates/accounts/settings.html tests/test_session_policy_pages.py
git commit -m "feat(security): \"Where you're signed in\" on the settings page

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: "Sign-in sessions" policy card in Security settings

**Files:**
- Modify: `templates/admin_tools/security.html`
- Test: `tests/test_session_policy_pages.py` (append); `tests/test_service_settings.py` (append one API test)

**Interfaces:**
- Consumes: `GET/PUT /api/v1/security/services/sessions/`. It returns `{field: {value, default, overridden}}`, and a PUT takes a partial `{field: value}`, where `null` resets a field. It is superadmin-only, validated (400 with field errors) and audited. The page's `serviceSettings()` already handles `saved`/`forms`/`errors`/`status`/`busy`/`statusBad` per section, plus `hint(section, field)`, `isOverridden`, `reset`, and `save(section)`.
- Produces: a new card `<section aria-labelledby="sess-title">` in the `serviceSettings()` area, after the "Phones & network" card. `SECTIONS` becomes `['ai_tutor', 'meetings', 'livestreams', 'sessions']`, and the `status`/`statusBad`/`busy` maps gain `sessions`.

Card contents:
- **Title and description.** "Sign-in sessions": "How many devices each role may stay signed in on, how long sessions last, and when people are told about unusual sign-ins. Changes apply to the next sign-in; idle and lifetime limits apply immediately."
- **Session limits.** A `<fieldset>` with a `<legend>` "Devices each person can stay signed in on (0 = no limit)". It holds seven number inputs (`min=0 max=50`), each with a `<label for>`: Students, Teachers, Parents, Auditors, Admins, Super admins, Guests. Use the `x-model.number="forms.sessions.limit_<role>"` / `hint()` / reset / error pattern of the meetings card. Lay them out in a scoped `.al-sess-grid` (CSS grid, `repeat(auto-fit, minmax(9rem, 1fr))`).
- **Lifetimes.**
  - "Sign out after this many hours without activity" (`idle_timeout_hours`, `min=1 max=720`);
  - "Longest a sign-in can last, in days" (`max_lifetime_days`, `min=1 max=90`).
- **Switch** "Ask for the verification code on a new device", bound to `new_device_stepup`. Description: "People who use two-factor sign-in must enter their code when they sign in from a device we haven't seen. (They already enter it at every sign-in today; this keeps it that way if a 'remember this device' option is added later.)"
- **Switch** "Tell people about unusual sign-ins", bound to `suspicious_alerts`. Description: "Sends an in-app notice after a sign-in that follows several failed attempts, or comes from a new country."
- **Save button.** "Save session settings", plus a status line, using the same `al-svc-actions` markup as the other cards.

- [ ] **Step 1: Append the failing tests.** To `tests/test_session_policy_pages.py`:

```python
def test_security_page_has_sessions_policy_card():
    src = read('admin_tools/security.html')
    assert "'sessions'" in src and 'sess-title' in src
    for field in ('limit_student', 'limit_teacher', 'limit_parent', 'limit_auditor', 'limit_admin',
                  'limit_superadmin', 'limit_guest', 'idle_timeout_hours', 'max_lifetime_days',
                  'new_device_stepup', 'suspicious_alerts'):
        assert f'forms.sessions.{field}' in src, field
    assert "save('sessions')" in src
```

To `tests/test_service_settings.py` (it already has the `root` superadmin fixture and `client_for(user)`, plus an autouse fixture that clears the runtime_config cache):

```python
@pytest.mark.django_db
def test_sessions_policy_round_trip_and_bounds(root):
    client = client_for(root)
    r = client.put('/api/v1/security/services/sessions/', {'limit_student': 2}, format='json')
    assert r.status_code == 200 and r.data['limit_student']['value'] == 2
    from apps.core import runtime_config
    assert runtime_config.sessions()['limit_student'] == 2
    assert client.put('/api/v1/security/services/sessions/', {'limit_student': 99},
                      format='json').status_code == 400
    assert client.put('/api/v1/security/services/sessions/', {'limit_student': None},
                      format='json').data['limit_student']['value'] == 3
```

- [ ] **Step 2: Run to verify failure**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_policy_pages.py tests/test_service_settings.py -q -p no:cacheprovider`
Expected: the page test FAILS. The API round-trip test may already pass, because the backend exists; that's fine, since it pins the contract the card relies on.

- [ ] **Step 3: Implement** the card and the `SECTIONS`/maps change. Copy the meetings card's markup patterns exactly: field, hint, reset, error, switch and actions.

- [ ] **Step 4: Tailwind check** (byte-identical).

- [ ] **Step 5: Run the tests to verify they pass**

Run: `E:/passmark/venv/Scripts/python.exe -m pytest tests/test_session_policy_pages.py tests/test_service_settings.py tests/test_security_settings.py tests/test_alpine_single_init.py -q -p no:cacheprovider`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add templates/admin_tools/security.html tests/test_session_policy_pages.py tests/test_service_settings.py
git commit -m "feat(security): sign-in session policy card in Security settings

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Catalogs, CLAUDE.md, full verification

- [ ] **Step 1: Catalogs.** Run `al_makemessages`, then `bootstrap_translations --compile-only`, with no machine translation. Verify against `HEAD` that no msgid and no existing translation was lost, and that the `ngettext` strings from `session_notify.py` have `msgid_plural`.
- [ ] **Step 2: CLAUDE.md.** In §0, directly after the "Session reports" bullet, add:

```markdown
- **Session notifications & self-service (`apps/accounts/session_notify.py`,
  `/api/v1/sessions/mine/`, `/settings/#sessions`, Security settings → Sign-in sessions)**
  — security notices are in-app only (Notification + personal-channel push), written in the
  recipient's language, never include the admin's typed reason or a full IP, and must never
  raise into sign-in/revoke code (`_send` swallows and logs). Events: new device (not a
  first-ever sign-in), admin revoke / sign-out-everywhere / device deactivation, limit
  eviction, and — when `security.sessions.suspicious_alerts` is on — rules 2–3 at sign-in
  (thresholds imported from `session_reports`). A user's own sign-outs never notify.
  Self-service sees only the caller's sessions (404 otherwise); "sign out everywhere else"
  needs a current JWT session (400 on cookie auth). The policy (per-role limits, idle and
  lifetime, step-up, alerts) is `runtime_config` section `sessions` — change it only through
  the Security page / `set_overrides()` (audited). Tests: `tests/test_session_notifications.py`,
  `tests/test_my_sessions.py`.
```

- [ ] **Step 3: Verify.**
  1. `makemigrations --check --dry-run` → no changes.
  2. `manage.py check` → clean.
  3. Every `tests/test_session_*.py`, plus `tests/test_my_sessions.py`, `tests/test_user_admin_console.py`, `tests/test_mfa.py`, `tests/test_service_settings.py`, `tests/test_security_settings.py`, `tests/test_alpine_single_init.py`, `tests/test_pages.py`, `tests/test_shell_chrome.py`, and the chat and notification tests (`-k "chat or notification"`) → all PASS.
  4. The full suite in the background. Expected pre-existing failures: `test_upload_scanning::test_upload_handler_settings`, `test_ui_primitives::test_auth_base_duplicated_blocks_match_base_html`, and the `test_content_variants` / `test_slides` media fixtures. Analyse anything else.
  5. `git diff --stat static/css/tailwind.css` is empty.
- [ ] **Step 4: Commit**

```bash
git add locale CLAUDE.md
git commit -m "chore(i18n): session notification and self-service strings; docs(claude): rules

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## After this plan

This completes the spec's four slices. Open follow-ups are tracked in project memory: the `_client_ip` helpers in other apps, a `(user, created_at)` index for `new_country`, full CLDR plurals through the djangojs catalog, and the product call on "≥ 2 accounts before flagging a public IP".
