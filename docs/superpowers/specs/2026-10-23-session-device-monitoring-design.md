# Device, Login Session & Access Monitoring — Design

**Date:** 2026-10-23 · **Status:** approved in brainstorming, awaiting spec review
**Delivery:** 4 PRs, in order — A (session core) → B (dashboard + actions) → C (reports) → D (policies + notifications)

## 1. Goal

Super admins and authorised audit admins can see who is signed in, from which
registered device and network, and can revoke a session, deactivate a device, or
sign a user out everywhere — with the revocation taking effect on the **next
request**, recorded in the tamper-resistant audit chain, and the user notified.

Success criteria:
- A revoked session's still-unexpired access token gets **401** on its next API
  call and WebSocket connect; its refresh token is refused.
- Every admin mutation writes a hash-chained `AuditLog` row with actor + reason.
- No password, token, `jti`, device-ID hash or MFA secret ever appears in the
  dashboard, API, or exports.
- Organisation-bound viewers never see another organisation's rows.

## 2. Current state (audit, 2026-10-23)

| Area | Today | Gap |
|---|---|---|
| Login | JWT only (`MFATokenObtainPairView`), tokens in `localStorage`; access 1 h, refresh 7 d, rotation + blacklist | No server-side session object |
| Revocation | `user_admin.revoke_sessions()` blacklists refresh tokens | Issued access tokens stay valid ≤ 1 h; `channels_middleware.JWTAuthMiddleware` checks signature only |
| Devices | `accounts.Device` = offline-sync device, created only on `X-Offline-Mode: true`, client-supplied `device_id` | No trust state, no link to logins |
| Failed logins | `User.record_failed_login()` exists | **Never called** — the documented 5-fail/30-min lockout is not live |
| Client IP | `X-Forwarded-For[0]` in `AuditLogMiddleware`, `OfflineContextMiddleware`, `RateLimitMiddleware`, `audit_chain.client_ip` | Spoofable by any client |
| Geolocation | none (offline LAN) | Needs an optional local source |
| Audit | `audit_chain.record_admin_action()` (HMAC chain) | Reused as-is |
| Authorisation | `user_admin.capabilities()` / `scoped_users()` / `check_can_mutate()` | Reused; one new grantable perm |

Token minting sites: `MFATokenObtainPairView.post`, `MFALoginVerifyView.post`,
`RegisterView.post`.

## 3. Decisions

1. **Authorisation.** Superadmin: everything. `auditor`/`admin`: `view` +
   `export`, org-scoped (same as the user console). Revoke / deactivate /
   revoke-all require new grantable `accounts.sessionadmin_revoke` (superadmin
   grants it via Django user permissions). Mutations only on strictly lower
   roles unless superadmin; never on yourself through admin endpoints.
2. **New-device verification:** MFA step-up if the user has MFA; otherwise allow,
   flag `is_new_device`, notify. Super-admin toggle (default **on**).
3. **Concurrent limit:** evict the least-recently-active session
   (`revoke_reason='concurrent_limit'`). Defaults: student 3, parent 3, guest 1,
   teacher 5, admin 3, auditor 3, superadmin 2; `0` = unlimited. Idle timeout
   7 d, absolute max lifetime 30 d.
4. **Enforcement mechanism:** `sid` claim in tokens + `LoginSession` lookup per
   request (cached). Rejected alternatives: short access tokens (revocation lag +
   refresh traffic on slow links), per-user "valid-after" timestamp (cannot
   revoke a single session).

## 4. Data model (`apps/accounts`, one migration per slice that needs it)

### `LoginSession` (new, slice A)
| Field | Notes |
|---|---|
| `id` UUID PK | = `sid` claim |
| `user` FK CASCADE | |
| `device` FK `Device` SET_NULL, null | |
| `user_agent` (≤500), `browser`, `os`, `device_type` | parsed, *reported* values |
| `ip_address` GenericIP null, `geo_country`, `geo_city` | country/city only |
| `created_at`, `last_activity_at`, `expires_at` | `expires_at` = absolute max |
| `status` | `active` / `revoked` / `expired` / `logged_out` |
| `revoked_at`, `revoked_by` FK SET_NULL, `revoke_reason`, `revoke_note` | reason ∈ `admin`, `admin_all`, `device_deactivated`, `concurrent_limit`, `user_logout`, `user_other_devices`, `password_change`, `suspend` |
| `is_new_device`, `mfa_used` bool | |

| `refresh_jtis` JSON list | server-only, **never serialised**; jtis of refresh tokens minted/rotated for this session, so revoke can blacklist exactly those `OutstandingToken` rows |

Indexes: `(user, status)`, `(created_at)`, `(ip_address)`. `db_table='login_sessions'`.

### `Device` (existing, slice A adds fields)
`fingerprint_hash` (HMAC-SHA256 of the client device ID with `SECRET_KEY`-derived
key; indexed), `is_trusted` (default True once seen), `first_seen_at`,
`last_seen_at`, `deactivated_at`, `deactivated_by` FK, `deactivate_reason`.
`device_id` stays for the offline-sync path; login-created rows store
`device_id = 'web:' + first 8 chars of the hash` for display only. The existing
offline upsert is unchanged.

### `LoginAttempt` (new, slice A, insert-only — `save()` on existing row / `delete()` raise)
`id`, `user` FK SET_NULL null, `email_hash` (HMAC, so unknown typed emails are
not stored), `ip_address`, `user_agent`, `success`, `failure_reason`
(`bad_credentials`/`locked`/`inactive`/`mfa_failed`; a correct password awaiting an
MFA code is not recorded as a failure),
`created_at`. `db_table='login_attempts'`. Retention purge via a Celery beat task
(default 180 d, `LOGIN_ATTEMPT_RETENTION_DAYS`).

### Settings — `security.sessions` (`runtime_config`, slice D; read path in A)
Fields: `limit_<role>` (int 0–50), `idle_timeout_hours` (1–720, default 168),
`max_lifetime_days` (1–90, default 30), `new_device_stepup` (bool, default true),
`suspicious_alerts` (bool, default true). Read only via
`runtime_config.sessions()`; changed only via `set_overrides()` (validated,
hash-chain audited). Hidden from `/api/v1/system-config/` like other `security.*`.

Env-only: `TRUSTED_PROXY_COUNT` (default 0; `local_server` 1), `GEOIP_DB_PATH`
(optional), `SESSION_STATE_CACHE_SECONDS` (60).

## 5. Request flow (slice A unless noted)

### 5.1 `apps/accounts/sessions.py` — single service
- `open_session(user, request, *, mfa_used, device_token) -> (refresh, session)`:
  resolve/create `Device` by `fingerprint_hash`; create `LoginSession`; enforce
  concurrent limit (evict oldest active by `last_activity_at`); mint
  `RefreshToken.for_user(user)` with `refresh['sid'] = str(session.id)` (access
  inherits claims); record jti; write success `LoginAttempt`; reset
  `failed_login_attempts`; notify if new device (slice D).
- `check(sid) -> state` — cache key `al:sess:<sid>` → `'active'|'dead'`, DB
  fallback; idle/absolute expiry flips row to `expired`.
- `touch(session)` — update `last_activity_at` at most once per 60 s (cache gate).
- `revoke(actor, session, reason, note, request)`, `revoke_all_for_user(...)`,
  `deactivate_device(...)`, `logout(session)`, `revoke_others(user, keep_sid)`:
  set status, blacklist recorded jtis, `cache.delete`, `record_admin_action`
  (admin paths), `group_send('session.<sid>', revoked)`, notify user (slice D).

### 5.2 Login — `MFATokenObtainPairView`
Client sends `device_token` (random UUID in `localStorage['al-device-id']`,
created by `login.html` / `base.html`; not a credential). Flow:
1. Account locked → generic error, `LoginAttempt(locked)`.
2. Bad credentials → `LoginAttempt(bad_credentials)`, `user.record_failed_login()`
   when the email matches a user.
3. MFA enabled → challenge (unchanged); the signed challenge payload carries the
   `device_token` hash so verify can open the session against it.
4. No MFA → `open_session`; a new device is flagged `is_new_device` and the user
   is notified (slice D).

**Step-up, stated honestly:** today every login of an MFA user is already
challenged, so the `new_device_stepup` toggle changes nothing yet. It is the
rule that any future MFA-skipping path (e.g. "remember this device", non-goal
§11) must honour: a device that is new or deactivated never skips MFA. Slice D
adds a test pinning that `open_session(mfa_used=False)` for an MFA-enabled user
on a new device is refused while the toggle is on.
`MFALoginVerifyView`: failure → `LoginAttempt(mfa_failed)`; success →
`open_session(mfa_used=True)`. `RegisterView` → `open_session`.

### 5.3 Refresh — `SessionTokenRefreshView` replaces `TokenRefreshView`
Reject (revoked or expired → 401, `error_type='SessionEnded'`, code `session_ended`;
callers needing the cause read `LoginSession.status`/`revoke_reason`) unless `check(sid)`
is active; then rotate as today, record new jti, `touch`.

### 5.4 Every request — `SessionJWTAuthentication`
Subclass of `JWTAuthentication`, replaces it first in
`DEFAULT_AUTHENTICATION_CLASSES`. After validating the token: no `sid` → legacy
rule (§5.6); dead → `AuthenticationFailed` (401, `session_revoked`); active →
`touch`, set `request.login_session_id`. `MFASessionAuthentication` (Django admin
cookie) unchanged. `channels_middleware._get_user_from_token` applies the same
check and adds the socket to group `session.<sid>`; chat consumers
close on `session.revoked`; the ai_tutor WebSocket consumer (known-broken, the UI
uses SSE) is excluded but is still refused at connect by the middleware.

### 5.5 Logout — `SessionLogoutView` replaces `TokenBlacklistView`
Blacklists the presented refresh token (as today) and marks the session
`logged_out`. Same URL; client unchanged.

### 5.6 Legacy tokens (issued before deploy, no `sid`)
No cutover timestamp needed. A sid-less **access** token is accepted until its
own `exp` (≤ 1 h). Refreshing a sid-less, non-blacklisted **refresh** token
blacklists it and mints a fresh pair through `open_session` (existing users
migrate silently; labels from the refresh request's UA). After one refresh
lifetime (7 d) no legacy token can exist. `revoke_all_for_user` additionally
blacklists **all** of the user's `OutstandingToken` rows (today's behaviour), so
sign-out-everywhere also kills legacy tokens' refresh path; a legacy access
token then dies at its `exp` — the one documented ≤ 1 h gap, only during the
first week after deploy.

### 5.7 Client IP — `apps/accounts/net.py: client_ip(request)`
`TRUSTED_PROXY_COUNT = n`: if `n == 0` use `REMOTE_ADDR`; else take
`X-Forwarded-For` split, pick the `n`-th from the right (fallback `REMOTE_ADDR`),
validate with `ipaddress`. Replaces the 4 ad-hoc copies (`audit_chain.client_ip`
delegates to it).

### 5.8 Labels
`apps/accounts/ua.py`: regex parser → browser (Chrome, Edge, Firefox, Safari,
Opera, Samsung Internet, Other), OS (Android, iOS, iPadOS, Windows, macOS, Linux,
ChromeOS, Other), device_type (mobile/tablet/desktop/unknown). No new
dependency. GeoIP: if `GEOIP_DB_PATH` set and `geoip2` importable, look up
country + city; private/loopback/CGNAT/tailnet → `geo_country=''`,
`geo_city='School network'`; otherwise blank ("Unknown"). Never coordinates.
`geoip2` is **not** added to `requirements.txt`.

## 6. Admin API (slice B; reports slice C)

`apps/accounts/session_admin.py` (service: capability `can_view/can_export/can_revoke`,
scoping) + `session_admin_views.py`, `session_admin_serializers.py`; routed at
`/api/v1/session-admin/` in `config/api_router.py`.

| Method / path | Cap |
|---|---|
| `GET stats/` (KPI tiles) | view |
| `GET sessions/`, `sessions/{id}/` | view |
| `GET devices/`, `devices/{id}/` (incl. its sessions) | view |
| `GET attempts/` | view |
| `GET reports/{active,concurrent,failed,suspicious,new-devices,history}/` (C) | view |
| `GET <any list>/export/?file=csv\|xlsx` | export |
| `POST sessions/{id}/revoke/` `{reason, confirm:true}` | revoke |
| `POST devices/{id}/deactivate/` `{reason, confirm:true}` | revoke |
| `POST users/{id}/revoke-all/` `{reason, confirm:true}` | revoke |

- Querysets derive from `user_admin.scoped_users(viewer)` → out of scope = 404.
- Mutations call `user_admin.check_can_mutate(actor, target, …)`-equivalent:
  not self, strictly lower role unless superadmin. `reason` required (3–500 chars).
- Filters: `q` (name/email/user UUID/session UUID), `organization`, `ip`
  (exact or prefix), `device_type`, `browser`, `os`, `country`, `city`,
  `from`/`to` (login date), `status`, `new_device`. `StandardPagination`.
- Serialisers whitelist fields; `refresh_jtis`, `fingerprint_hash`,
  `email_hash` are never serialised. IP masked to `a.b.x.x` / IPv6 `/48` unless
  viewer has `useradmin_view_sensitive` (existing cap).
- Exports reuse `user_admin_views._export` / `utils.xlsx_export` (CSV-injection
  guard), apply the same filters, cap 50 000 rows, and log
  `record_admin_action('EXPORT', 'login_session', …)`.

### Suspicious rules (slice C) — each flag carries a human-readable reason
1. ≥ 5 failed attempts for one account or one IP within 15 min.
2. Successful login within 15 min after ≥ 3 failures for that account.
3. Login from a country never seen for that user (only with GeoIP).
4. Concurrent active sessions > configured limit at any moment (pre-eviction).
5. One user from ≥ 3 distinct IPs within 1 h.
Computed by query at report time (no new table); rule 2/3 also evaluated at login
to drive the alert (slice D).

## 7. UI

### `/admin-tools/sessions/` (slice B, reports tab C)
`templates/admin_tools/sessions.html`; sidebar entry under "Admin tools" shown
when `/session-admin/stats/` is permitted (same gating approach as the users
console). Layout: `page_header` → KPI tiles (active sessions, users with
concurrent logins, failed logins 24 h, suspicious events 24 h, new devices 7 d)
→ `role="tablist"` tabs **Sessions · Devices · Login attempts · Reports** →
filter bar (`.al-field`, collapses into a disclosure on phones) → table with
`.al-table-cards` (≤640px) and `.al-col-lo` on low-priority columns → Prev/Next
pagination → Export CSV / Excel. Devices tab carries a note: "A device is a
browser or app install that presented the same device ID — not a verified
physical device." Actions use `AlDialog` (`danger: true`, `returnFocus`) then a
required reason field. Status = icon + text. Avatars via `AlAvatar`. Admin
mutations are **online-only by design** (no outbox): the page disables them and
says so while offline. Initial load: `stats` + first page (20 rows).
User detail page (`/admin-tools/users/<id>/`) gets "Sessions" panel + "Sign out
everywhere".

### `/settings/` — "Where you're signed in" (slice D)
`GET/POST /api/v1/sessions/mine/` (own sessions only; current one marked):
"Sign out this device", "Sign out everywhere else". Security notifications link
here.

All strings `{% trans %}`/`gettext`; logical properties for RTL; ≥ 44px targets;
no new Tailwind utilities unless needed (if so: build + bump `?v=` in both
bases + commit CSS).

## 8. Notifications (slice D)
Via `apps.notifications.Notification` (in-app; email only if the user has
`email_notifications` and email is configured): new-device sign-in, session
revoked by an administrator (reason not shown to the user, only "an
administrator"), signed out everywhere, concurrent-limit eviction, suspicious
sign-in. Never include IP beyond the masked form or any token.

## 9. Security & privacy
- No secrets in DB columns that are serialised; tokens never stored (jtis only,
  server-side).
- Device ID and typed email are stored only as HMACs.
- Geolocation country/city only, optional, and off without a local DB.
- Every admin read of sensitive (unmasked) IPs is already covered by the
  user-console sensitive-view logging pattern; exports always audit-logged.
- `AuditLogMiddleware` redaction already covers `device_token` (contains "token").
- Rate limiting: login throttle scope `login` (`10/min` per IP, base settings;
  dev tolerant like `_TolerantScopeThrottle`) in addition to account lockout.

## 10. Testing
`tests/test_session_core.py` (A), `tests/test_session_admin.py` (B),
`tests/test_session_reports.py` (C), `tests/test_session_policies.py` (D).
- Revoked session: live access token → 401; refresh → 401; WS connect rejected.
- Concurrent limit evicts oldest; deactivated device kills its sessions and the
  next login is new; new-device flag + notification; lockout after 5 failures;
  `TRUSTED_PROXY_COUNT` resists spoofed XFF; sid-less access token accepted until its `exp`, sid-less
  refresh migrates to a session (§5.6).
- Access: student/teacher/parent 403; org auditor sees own org only, 404
  outside; revoke without grant 403; admin can't revoke peer/superadmin; no
  self-revoke via admin API.
- Exports: CSV + XLSX headers, no `jti`/hash/token columns, masked IP without
  `view_sensitive`, audit row written.
- Audit: revoke/deactivate/revoke-all rows carry actor + reason; `verify_chain` OK.
- Regression: `pytest -q -k "auth or mfa or user_admin or audit or chat"`, then
  full `pytest -q`; `makemigrations --check`.

## 11. Explicit non-goals
- No ML/anomaly scoring; no IP reputation feeds (offline).
- No browser fingerprinting beyond the opt-in random device ID.
- No email OTP new-device verification (option (b) rejected — offline email).
- No "remember this device for MFA" (would be a follow-up that step-up then
  governs).
- Django admin cookie sessions (`/admin/login/`) are not listed as
  `LoginSession`s; they remain gated by `AdminMFAMiddleware`.
