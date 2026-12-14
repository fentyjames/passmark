# MFA / TOTP Authentication — Design

**Status:** approved (brainstorm 2026-09-10)
**Base:** `feat/ui-slice-2-buttons-forms` @ `ce33a7f` · **Branch:** `feat/mfa-totp`
**Integration target:** `main` (after Slice 2's PR merges — this branch depends on the
`.al-btn` / `.al-field` primitives from Slice 2, which are not yet on `main`).
**Gap-analysis item:** "MFA (blueprint §20) — confirmed still absent" (memory `whats-left`).

---

## 1. Goal

Add production-quality **TOTP-based multi-factor authentication** to `apps/accounts`,
covering both authentication paths the project actually uses:

1. **App login** — the JWT token-issuance boundary (`/api/v1/auth/login/`) that every
   end user goes through via the server-rendered `/login/` page.
2. **Django admin** (`/admin/`) — the separate `django.contrib.auth` session login used
   by staff.

RFC 6238 crypto comes from `pyotp` (mature, MIT, pure-Python). No cryptographic
primitive is hand-rolled. The flow, storage, replay-guard, throttle, and UX are
project code built on top.

## 2. Scope

**In:**

- `pyotp` dependency (new) + explicit `cryptography` pin (already installed transitively,
  now imported directly for at-rest secret encryption).
- Two models: `UserMFA` (OneToOne with `User`) and `MFARecoveryCode`. One migration
  (`accounts/0005`).
- `apps/accounts/mfa.py` — verification/enrollment/recovery service wrapping `pyotp`.
- DRF endpoints for enrollment, activation, status, disable, recovery-code regeneration,
  and the login MFA-challenge verify step.
- `MFATokenObtainPairView` replacing `rest_framework_simplejwt`'s `TokenObtainPairView`
  at `/api/v1/auth/login/`.
- `AdminMFAMiddleware` + a session challenge view/template for `/admin/`.
- Server-rendered UX: enrollment panel in `profile.html`, login-challenge screen,
  admin-challenge screen — all on existing `.al-btn` / `.al-field` primitives, i18n-wrapped,
  RTL-safe, keyboard-accessible.
- `tests/test_mfa.py` — enrollment, login, recovery, disable, security, admin path.
- `docs/mfa.md` + `CLAUDE.md` §0 entry + memory-index line.
- Locale catalog regeneration for the new strings.

**Out (explicitly not this task):**

- Forums, certificates/blockchain, UI Slice 4, `sync_engine` deletion, `production.py`
  fix, Labs infra, MinIO, monitoring, CI/CD, livestream infra.
- SMS / email OTP, WebAuthn / passkeys, push-based MFA.
- Per-organization MFA enforcement policy ("all teachers must enable MFA") — the model
  supports a later policy layer but no enforcement is built now.
- Trusted-device / "remember this browser for 30 days" — every login is challenged.
- MFA on the WebSocket (`?token=`) path — it consumes an already-issued access token, so
  it inherits the gate transitively; no separate work.
- Rotating/re-encrypting stored secrets on `SECRET_KEY` rotation (documented as an
  operational caveat).

## 3. Global constraints

- Server-rendered Django + Alpine + `fetch()`; no React/Vue/SPA, no new frontend framework.
- **No new Tailwind utility classes**, no `tailwind.css` rebuild, no `?v=` bump, no CDN.
  The UI is built entirely from existing `.al-btn*`, `.al-field*`, `--t-*` tokens.
- No privileged fields (`role`, `is_staff`, `is_superuser`, `status`) accepted from
  request bodies anywhere in the new code.
- No secret / recovery code in logs, URLs, `AuditLog` rows, serializer output, or client
  JS beyond the single unavoidable setup response to the enrolling authenticated user.
- All user-facing strings wrapped (`{% trans %}` / `gettext()` / `i18n_script` island).
  New JS strings via the island pattern already used by `profile.html`. Logical
  properties for RTL. `fr` machine-translated + `#, fuzzy`; `ar` / `kri` English-fallback
  (project convention).
- Dev + CI stay green on SQLite + LocMem + no AuditLog/RateLimit middleware + throttling
  off. Per-account lockout (model fields) is the brute-force guard that runs in dev/CI
  and that tests exercise; DRF scoped throttles are the prod-only outer layer.
- UUID PKs on user-facing models. `settings.AUTH_USER_MODEL` / `get_user_model()`, never a
  direct `User` import across apps (inside `apps.accounts` the local import is fine).
- Commit trailer on every commit:
  `Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>` +
  `Claude-Session: https://claude.ai/code/session_01F4gBd1CGFz1t6BfQSVrbpE`.
- Never stage the `docker-jitsi-meet` submodule.

## 4. Architecture

### 4.1 Two enforcement paths, one core

| Path | Gate location | Mechanism |
|---|---|---|
| App login (all users) | `POST /api/v1/auth/login/` | `MFATokenObtainPairView`: correct password **and** MFA enabled → return `200 {"mfa_required": true, "mfa_token": "<signed>"}` and **no** `access`/`refresh`. Client then calls `POST /api/v1/auth/mfa/verify/` with `mfa_token` + `otp` (or `recovery_code`) → real `{access, refresh}`. |
| Django admin | `AdminMFAMiddleware` (after `AuthenticationMiddleware`, `path.startswith('/admin/')`) | Staff user with `mfa.is_enabled` but no fresh `session['mfa_verified_at']` → redirect to `/admin/mfa-challenge/`. Valid code sets the session key. `login`/`logout` clear it. |

Shared core: `apps/accounts/mfa.py`. Both paths call it. No DRF imports in `mfa.py`.

### 4.2 `mfa_token`

`django.core.signing.TimestampSigner(salt="accounts.mfa.login")` over a JSON payload
`{"uid": "<user uuid str>", "purpose": "mfa_login"}`. Verified with
`max_age=settings.MFA_CHALLENGE_TTL_SECONDS` (default 300).
It is **not** a JWT, carries no auth, and is accepted **only** by `/auth/mfa/verify/`.
No `access`/`refresh` exists until a code is verified, so there is nothing to "skip
ahead" with — visiting `/dashboard/` directly still bounces to `/login/` because
`base.html`'s guard checks `localStorage.access_token`, which was never set.

## 5. Data model — `apps/accounts/models.py`, migration `accounts/0005`

```python
class UserMFA(models.Model):
    id             = UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user           = OneToOneField(settings.AUTH_USER_MODEL, on_delete=CASCADE,
                                   related_name='mfa')
    is_enabled     = BooleanField(default=False)      # True only after confirmed enrollment
    secret_enc     = BinaryField()                    # Fernet(secret_key_derived)(base32 ascii)
    confirmed_at   = DateTimeField(null=True, blank=True)
    last_used_at   = DateTimeField(null=True, blank=True)
    last_used_step = BigIntegerField(default=0)       # TOTP timestep counter — replay guard
    failure_count  = PositiveIntegerField(default=0)
    locked_until   = DateTimeField(null=True, blank=True)
    created_at     = DateTimeField(auto_now_add=True)
    updated_at     = DateTimeField(auto_now=True)

    class Meta:
        db_table = 'user_mfa'

    @property
    def is_locked(self):
        return bool(self.locked_until and self.locked_until > timezone.now())


class MFARecoveryCode(models.Model):
    id         = UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user       = ForeignKey(settings.AUTH_USER_MODEL, on_delete=CASCADE,
                            related_name='mfa_recovery_codes')
    code_hash  = CharField(max_length=64)             # sha256(secret_key + code) hex
    batch_id   = UUIDField()                          # regenerate → new batch
    used_at    = DateTimeField(null=True, blank=True)
    created_at = DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'mfa_recovery_codes'
        indexes  = [models.Index(fields=['user', 'used_at'])]
```

**States**

- No `UserMFA` row → MFA never set up.
- Row with `is_enabled=False`, `confirmed_at=None` → **pending enrollment** (secret stored,
  not active). `setup` (re)creates this; a new `setup` overwrites the pending secret.
- Row with `is_enabled=True`, `confirmed_at` set → **active**.
- `disable` deletes the `UserMFA` row and all `MFARecoveryCode` rows for the user.

**Secret at rest**

- Key: `base64.urlsafe_b64encode(HKDF(SHA256, length=32, salt=b"accounts.mfa.totp",
  info=b"fernet-key").derive(settings.SECRET_KEY.encode()))`, wrapped in
  `cryptography.fernet.Fernet`.
- `set_secret(plain_b32)` encrypts → `secret_enc`. `get_secret()` decrypts, only ever
  called inside `mfa.py`. Never serialized.
- `SECRET_KEY` rotation invalidates stored secrets (users re-enroll). Documented.

**Recovery codes**

- 10 per batch. `secrets.token_hex(5)` → 10 hex chars → displayed as `xxxxx-xxxxx`.
- Stored as `sha256((SECRET_KEY + normalized_code).encode()).hexdigest()` only.
  `normalized_code` = lowercased, hyphens/spaces stripped.
- Shown **once**, plaintext, in the `activate` / `regenerate` response.
- Consumption is atomic:
  `MFARecoveryCode.objects.filter(user=u, batch_id=current, code_hash=h,
  used_at__isnull=True).update(used_at=now())` and check `rows == 1`.

## 6. Verification core — `apps/accounts/mfa.py`

Plain module, no DRF. Public surface:

| Function | Behaviour |
|---|---|
| `generate_secret() -> str` | `pyotp.random_base32()` |
| `provisioning_uri(secret, email) -> str` | `pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="PassMark Online")` |
| `qr_data_uri(uri) -> str` | `qrcode.make(uri)` → PNG into `BytesIO` → `data:image/png;base64,…` (mirrors `apps/certificates/services.py:245`) |
| `start_setup(user, *, password) -> dict` | re-check `user.check_password(password)`; **reject with `MFAError` if `UserMFA` already exists with `is_enabled=True`** (user must `disable` first); otherwise create/replace the pending `UserMFA` (`is_enabled=False`) with a fresh encrypted secret; return `{secret, otpauth_uri, qr_data_uri, manual_key}` (`manual_key` = the secret grouped in 4s for manual entry) |
| `activate(user, otp) -> list[str]` | verify `otp` against the **pending** secret with `valid_window=1`; on success set `is_enabled=True`, `confirmed_at=now`, seed `last_used_step`; delete any old recovery codes; create a fresh batch; return the 10 plaintext codes |
| `verify_totp(user_mfa, code) -> bool` | if `user_mfa.is_locked` → `raise MFALocked`; `pyotp.TOTP(secret).verify(code, valid_window=1)`; on success compute `step = int(time.time()) // 30`, reject (return `False`, count as failure) if `step <= last_used_step`, else store `last_used_step=step`, `last_used_at=now`, reset `failure_count`/`locked_until`; on failure `record_failure()` |
| `verify_recovery_code(user, code) -> bool` | always hash + query; atomic single-use consume as in §5; success resets `failure_count` |
| `record_failure(user_mfa)` | `failure_count += 1`; `>= MFA_MAX_ATTEMPTS` (5) → `locked_until = now + MFA_LOCKOUT_SECONDS` (900); `>= 2 * MFA_MAX_ATTEMPTS` (10) → `now + 4 * MFA_LOCKOUT_SECONDS` |
| `disable(user)` | delete `UserMFA` + all `MFARecoveryCode` for the user |
| `regenerate_recovery_codes(user) -> list[str]` | delete old batch, create + return a new one |
| `status(user) -> dict` | `{enabled, confirmed_at, recovery_codes_remaining}` — never the secret |

Exceptions: `MFAError` (base), `MFALocked`, `MFAChallengeInvalid`. Mapped to HTTP by the
views, formatted by the existing `utils.exceptions.custom_exception_handler`.

Logging: `logger.info("mfa.enabled uid=%s", user.id)` / `"mfa.disabled uid=%s"` /
`"mfa.verify_failed uid=%s"` — ids only, never secrets or codes.

## 7. API endpoints

New module `apps/accounts/mfa_views.py` + `apps/accounts/mfa_serializers.py`. Wired in
`config/api_router.py` as explicit `path()` entries next to `auth/register/`. All get
`@extend_schema` for drf-spectacular. Error body shape unchanged
(`{detail, status_code, error_type, field_errors?}`).

| Method + path | Permission | Request → Response |
|---|---|---|
| `POST /api/v1/auth/login/` (`MFATokenObtainPairView`) | AllowAny | unchanged inputs. MFA off → `{access, refresh}` (unchanged). MFA on → `200 {"mfa_required": true, "mfa_token": "..."}` |
| `POST /api/v1/auth/mfa/verify/` | AllowAny (valid `mfa_token` required) | `{mfa_token, otp}` **or** `{mfa_token, recovery_code}` → `{access, refresh}`; `400 mfa_challenge_invalid` (bad/stale/tampered token); `400 mfa_invalid` (bad code); `429 mfa_locked` (account locked) |
| `GET /api/v1/users/me/mfa/` | IsAuthenticated + IsActiveUser | → `{enabled, confirmed_at, recovery_codes_remaining}` |
| `POST /api/v1/users/me/mfa/setup/` | ″ | `{password}` → `{secret, otpauth_uri, qr_data_uri, manual_key}` |
| `POST /api/v1/users/me/mfa/activate/` | ″ | `{otp}` → `{recovery_codes: [...10]}` (once); `400 mfa_invalid` on bad code (stays disabled) |
| `POST /api/v1/users/me/mfa/disable/` | ″ | `{password, otp}` where `otp` may be a TOTP **or** a recovery code → `{enabled: false}` |
| `POST /api/v1/users/me/mfa/recovery-codes/regenerate/` | ″ | `{password}` → `{recovery_codes: [...10]}` (once) |

The `users/me/mfa/*` actions are added to `UserViewSet` as `@action(detail=False,
url_path='mfa/...')` so they inherit its auth stack and appear under the same router
basename, OR as standalone `APIView`s in `mfa_views.py` mounted via `api_router`
`urlpatterns`. **Decision: standalone `APIView`s** — keeps `UserViewSet` (already 15+
actions) from growing, and MFA gets its own cohesive module. They still use
`permissions.IsActiveUser` and are `request.user`-scoped.

**Throttling** (added to `REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']` in `base.py`; dev
already nulls throttle classes/rates, so these are prod-only):

- `MFAVerifyThrottle(AnonRateThrottle)` `scope='mfa_verify'` — `10/min`, on `/auth/mfa/verify/`.
- `MFASetupThrottle(UserRateThrottle)` `scope='mfa_setup'` — `10/min`, on the `users/me/mfa/*` mutating actions.

Per-account `failure_count` / `locked_until` in `UserMFA` is authoritative and runs in
every environment.

## 8. Session / bypass / edge-case behaviour

| Situation | Behaviour |
|---|---|
| Invalid TOTP | `400 mfa_invalid`; `failure_count += 1`; challenge state retained client-side (user can retry until lock) |
| Expired TOTP (drift > ±1 step) | same as invalid |
| Repeated failures | 5 → 15-min `locked_until`; 10 → 1-hour; `verify` raises `MFALocked` → `429` until it clears; any success resets |
| Missing / malformed / tampered `mfa_token` | `400 mfa_challenge_invalid` |
| Expired `mfa_token` (> 300 s) | `400 mfa_challenge_invalid`; client must restart from `/auth/login/` |
| Lost authenticator | user submits a recovery code at the same challenge screen ("Use a recovery code" toggle) |
| Exhausted recovery codes | `recovery_codes_remaining == 0`; recovery-code login fails; user must use the authenticator or contact an admin (admin can `disable` via Django admin) |
| Disable | requires password + a current code; deletes `UserMFA` + recovery rows; next login is password-only |
| Regenerate | requires password; deletes the old batch (old codes instantly invalid); returns a new batch once |
| Logout during app challenge | no server state was created; client discards `mfa_token` |
| Logout during admin challenge | `logout` clears `session['mfa_verified_at']` |
| Multiple browser sessions | MFA state is per-user in the DB, not per-session; each browser runs its own challenge; `last_used_step` blocks replay of the same code across them within its 30–60 s window |
| Admin session already open when MFA is enabled elsewhere | next `/admin/` request lacks `mfa_verified_at` → challenged |

## 9. UX

All server-rendered, existing primitives, no new CSS.

### 9.1 Enrollment — `templates/accounts/_mfa_panel.html`

Replaces the body of the existing "Security" card in `templates/accounts/profile.html`
(currently a bare link to `/admin/`). Alpine component `mfaPanel()`; strings via an
`i18n_script` island exactly as `profile.html` already does for `profilePage()`.

States:

1. **Disabled** — short explainer + `Enable two-factor authentication`
   (`.al-btn .al-btn-primary`).
2. **Password reconfirm** — one `.al-field` password input → calls `setup/`.
3. **Scan** — `<img>` from `qr_data_uri` (`alt` = "Two-factor QR code"), the `manual_key`
   in a `<code>` block with a copy button, and a 6-digit field
   (`.al-field__control`, `inputmode="numeric"`, `autocomplete="one-time-code"`,
   `maxlength="6"`, `pattern="[0-9]*"`, real `<label for>`). Submit → `activate/`.
4. **Recovery codes** — 10 codes in a monospace grid, a "Copy all" and a "Download .txt"
   affordance, and a **required** checkbox "I have saved these recovery codes" that gates
   the `Done` button (`.al-btn-primary`, `:disabled` until checked).
5. **Enabled** — status line ("Two-factor authentication is on"),
   `recovery_codes_remaining`, `Regenerate recovery codes` (`.al-btn-secondary`) and
   `Turn off two-factor` (`.al-btn-danger`, opens a password + code confirm).

### 9.2 Login challenge — `templates/accounts/mfa_challenge.html`

New template extending `accounts/auth_base.html`. `loginForm()` in `login.html` gains: if
the `/auth/login/` response has `mfa_required`, store `mfa_token` in a component var and
switch the visible panel to the challenge (no navigation). Challenge panel: one 6-digit
field, a "Use a recovery code instead" toggle that swaps the field to a text input,
submit (`.al-btn .al-btn-primary .al-btn-block`), and a "Back to sign in" link that
clears state. On `{access, refresh}` → existing `Auth.setTokens` + `/api/v1/users/me/`
fetch + redirect, byte-identical to today. Error text via the existing `error` binding.

### 9.3 Admin challenge — `templates/accounts/admin_mfa_challenge.html`

Minimal standalone page (does not extend `auth_base.html` to avoid pulling the full app
shell into `/admin/`; uses a small inline `<style>` with `--t-*`-free literal neutrals,
matching the `install-cert` page precedent in `config/urls.py`). A CSRF-protected Django
form (`AdminMFAChallengeForm`, one `code` field), rendered by a plain `View`
(`admin_mfa_challenge`). Valid TOTP or recovery code → set `session['mfa_verified_at']` →
redirect to `?next=` (validated with `url_has_allowed_host_and_scheme`, default
`/admin/`).

## 10. Middleware — `AdminMFAMiddleware`

Added to `MIDDLEWARE` in `config/settings/base.py` **after**
`django.contrib.auth.middleware.AuthenticationMiddleware` and before the custom audit
middleware. Logic:

```
if not request.path.startswith('/admin/'): return
if request.path in EXEMPT (challenge view, admin logout, jsi18n): return
u = request.user
if not (u.is_authenticated and u.is_staff): return
mfa = getattr(u, 'mfa', None)
if not (mfa and mfa.is_enabled): return
ts = request.session.get('mfa_verified_at')
if ts and (now - parse(ts)) < MFA_ADMIN_SESSION_SECONDS: return
redirect to /admin/mfa-challenge/?next=<current>
```

`MFA_ADMIN_SESSION_SECONDS` default `settings` value = `SESSION_COOKIE_AGE` (so the MFA
check lasts as long as the admin session, i.e. one challenge per admin session). Present
in `base.py` so `offline.py` can override.

Route: `path('admin/mfa-challenge/', admin_mfa_challenge, name='admin-mfa-challenge')`
in `config/urls.py`, declared **before** `path('admin/', admin.site.urls)`.

## 11. Audit logging

- `AuditLogMiddleware` (base/prod only) already logs every API request's path + status +
  a 500-char body preview. Add `SENSITIVE_MFA_PATHS` (`/mfa/setup/`, `/mfa/activate/`,
  `/mfa/recovery-codes/regenerate/`) to it: for those, `request_data` / `response_data`
  previews are replaced with `'[redacted: MFA secret material]'`. Path + status still
  recorded.
- The auditor dashboard's `failed_logins` (`AuditLogViewSet.summary`) currently counts
  `path__icontains='auth/login'` with `status_code >= 400`. Extend the filter to
  `Q(path__icontains='auth/login') | Q(path__icontains='auth/mfa/verify')`.
- `mfa.py` structured `logger.info` lines (ids only) as in §6.

## 12. Settings — `config/settings/base.py`

```python
MFA_MAX_ATTEMPTS          = env.int('MFA_MAX_ATTEMPTS', default=5)
MFA_LOCKOUT_SECONDS       = env.int('MFA_LOCKOUT_SECONDS', default=900)
MFA_CHALLENGE_TTL_SECONDS = env.int('MFA_CHALLENGE_TTL_SECONDS', default=300)
MFA_TOTP_ISSUER           = env('MFA_TOTP_ISSUER', default='PassMark Online')
MFA_ADMIN_SESSION_SECONDS = env.int('MFA_ADMIN_SESSION_SECONDS', default=SESSION_COOKIE_AGE)
```

`REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']` gains `'mfa_verify': '10/min'`,
`'mfa_setup': '10/min'`. `MIDDLEWARE` gains `'apps.accounts.middleware.AdminMFAMiddleware'`.
No change to `development.py` (throttling already off; `AdminMFAMiddleware` is harmless in
dev and its admin-path test runs there).

## 13. Dependencies

- **`pyotp>=2.9,<3`** — add under `# Authentication` in `requirements.txt`. MIT,
  pure-Python, no transitive deps, active (2.9.0 released 2024). API verified against
  current docs: `random_base32()`, `TOTP(secret).provisioning_uri(name=, issuer_name=)`,
  `TOTP(secret).verify(code, valid_window=1)`.
- **`cryptography>=42`** — already installed (48.0.0) transitively; add an explicit pin
  under `# Authentication` because `mfa.py` now imports `cryptography.fernet` directly.
- `qrcode>=7.4` — already a dependency (certificate QR codes); reused, no change.
- No paid service, no hosted anything, offline-safe.

## 14. Tests — `tests/test_mfa.py`

pytest-django, `@pytest.mark.django_db`, `APIClient`, inline object creation (no
`conftest.py` / `factories.py` — repo convention). Real TOTP codes generated in-test with
`pyotp.TOTP(secret).now()`.

**Enrollment**

- fresh user: `GET users/me/mfa/` → `enabled False`; no `UserMFA` row.
- `setup/` while MFA is already enabled → `400` (must disable first).
- `setup/` without a valid password → `400`; with password → returns `secret`,
  `otpauth_uri` starting `otpauth://totp/`, non-empty `qr_data_uri` starting
  `data:image/png;base64,`.
- after `setup/`, still `enabled False` (pending).
- `activate/` with a wrong code → `400`, still `enabled False`.
- `activate/` with `pyotp.TOTP(secret).now()` → `200`, 10 codes returned, `enabled True`,
  `confirmed_at` set.
- `GET users/me/mfa/` and every other response: assert the raw secret string never
  appears in the body.

**Login**

- user without MFA: `POST /api/v1/auth/login/` → `200` with `access` + `refresh`
  (unchanged; guards the existing `tests/test_accounts.py::test_user_login` behaviour).
- user with MFA: `POST /api/v1/auth/login/` → `200`, `mfa_required True`, `mfa_token`
  present, **no** `access` / `refresh`.
- `POST /auth/mfa/verify/` with `mfa_token` + valid `otp` → `200` `{access, refresh}`;
  the access token authenticates `GET /api/v1/users/me/`.
- verify with a wrong `otp` → `400 mfa_invalid`, no tokens.
- verify with a tampered / empty / >300 s-old `mfa_token` (monkeypatch signer or
  `freezegun`-free `time` shim) → `400 mfa_challenge_invalid`.
- direct `GET /api/v1/users/me/` with no Authorization header → `401` (bypass check).

**Recovery codes**

- `activate/` returns exactly 10; `MFARecoveryCode.objects.filter(user=u).count() == 10`.
- login via `recovery_code` at `/auth/mfa/verify/` → `200`; the same code reused → `400`;
  `recovery_codes_remaining` drops by 1 each use.
- invalid recovery code → `400`.
- consume all 10 → `recovery_codes_remaining == 0`; further recovery login → `400`.
- `recovery-codes/regenerate/` with password → new 10; the pre-regeneration code hashes
  are gone (`count` back to 10, all `used_at__isnull=True`, different `batch_id`).

**Disable**

- `disable/` with password + valid `otp` → `200 {enabled: false}`; `UserMFA` and all
  `MFARecoveryCode` rows deleted; subsequent `/auth/login/` → `{access, refresh}`
  directly.
- `disable/` with wrong password → `400`/`403`, MFA still enabled.
- `disable/` with password but wrong code → `400`, MFA still enabled.

**Security**

- `UserMFA.secret_enc` is `bytes` and does **not** contain the plaintext base32 secret.
- after 5 failed `verify` calls → `verify` returns `429`/locked; a valid code within the
  lock window still `429`; advancing past `locked_until` (shim) → valid code works and
  `failure_count` reset.
- `caplog` around enable/activate/verify shows no secret and no recovery-code substring.
- CSRF: the admin challenge view rejects a POST without a CSRF token (Django test client
  with `enforce_csrf_checks=True`).
- authorization: user A cannot read/mutate user B's MFA (endpoints are `request.user`-only
  — assert a second user's `setup/` doesn't touch the first user's row).

**Admin path**

- `Client()` (session), create staff user, enable MFA (via `mfa.activate` directly),
  `client.force_login(staff)`; `GET /admin/` → `302` to `/admin/mfa-challenge/`.
- `POST /admin/mfa-challenge/` with a valid code → `302`; subsequent `GET /admin/` →
  `200`.
- non-staff / MFA-disabled staff → `/admin/` behaves exactly as before (no redirect).

No test depends on Docker, Redis, MinIO, Kubernetes, MediaMTX, or network access.

## 15. Documentation

- **`docs/mfa.md`** (new; matches the repo's per-feature `docs/<feature>.md` convention —
  there is no central `SECURITY.md`). Sections: overview & the two enforcement paths;
  enrollment walkthrough; login challenge; recovery codes; threat model & at-rest
  protection (Fernet secret, hashed codes, replay guard, throttle/lock); settings
  reference (`MFA_*`, throttle scopes); deployment notes (DRF throttles need the Redis
  cache in `local_server` to be cross-process; per-account lock works on LocMem too;
  `SECRET_KEY` rotation forces re-enrollment).
- **`CLAUDE.md` §0** — add an "If you're about to touch MFA" entry: use `apps/accounts/mfa.py`
  as the single verification core; never serialize `secret_enc` or log codes; the app gate
  is `MFATokenObtainPairView` at `/api/v1/auth/login/`, the admin gate is
  `AdminMFAMiddleware`; recovery codes are hashed and single-use.
- **Memory index** — one line in `MEMORY.md` + a topic file for the MFA slice.
- Regenerate locale catalogs: `manage.py al_makemessages` + `manage.py
  bootstrap_translations`; commit `locale/**`.

## 16. File inventory

**New**

- `apps/accounts/mfa.py`
- `apps/accounts/mfa_views.py`
- `apps/accounts/mfa_serializers.py`
- `apps/accounts/migrations/0005_usermfa_mfarecoverycode.py`
- `templates/accounts/_mfa_panel.html`
- `templates/accounts/mfa_challenge.html`
- `templates/accounts/admin_mfa_challenge.html`
- `tests/test_mfa.py`
- `docs/mfa.md`

**Modified**

- `apps/accounts/models.py` — `UserMFA`, `MFARecoveryCode`
- `apps/accounts/middleware.py` — `AdminMFAMiddleware`; `SENSITIVE_MFA_PATHS` redaction in
  `AuditLogMiddleware`
- `apps/accounts/views.py` — `AuditLogViewSet.summary` failed-login filter extension
- `config/urls.py` — `TokenObtainPairView` → `MFATokenObtainPairView`;
  `admin/mfa-challenge/` route before `admin/`
- `config/api_router.py` — MFA endpoint `path()` entries
- `config/settings/base.py` — `MFA_*` settings, throttle rates, `AdminMFAMiddleware`
- `templates/accounts/login.html` — challenge branch in `loginForm()`
- `templates/accounts/profile.html` — include `_mfa_panel.html`
- `requirements.txt` — `pyotp`, explicit `cryptography`
- `CLAUDE.md` — §0 MFA entry
- `MEMORY.md` + new memory topic file
- `locale/**` — regenerated catalogs

**Not touched**: any other app, `sync_engine`, `config/settings/production.py`,
`static/css/tailwind.css` / `tailwind.config.js` (no new utilities), `templates/base.html`
`Auth` JS, `rest_framework_simplejwt` internals.

## 17. Rollout / rollback

- Additive migration (`0005`); no change to existing columns. Rollback = `migrate
  accounts 0004` + revert. No data loss for non-MFA users; MFA users would need to
  re-enroll if re-applied.
- The only behavioural change for users who never enable MFA is nil — `/auth/login/`
  returns `{access, refresh}` exactly as before (a code path explicitly covered by
  `test_mfa.py` and by the existing `test_accounts.py::test_user_login`).
- `MFATokenObtainPairView` subclasses simplejwt's view and serializer; if it regresses,
  reverting the one `config/urls.py` line restores stock behaviour.
- `AdminMFAMiddleware` is a no-op for every request that is not an authenticated staff
  user with MFA enabled hitting `/admin/`.

## 18. Task breakdown (for the implementation plan)

1. **Deps + settings** — `requirements.txt` (`pyotp`, `cryptography`); `pip install`;
   `MFA_*` settings + throttle rates in `base.py`. Verify `import pyotp` works.
2. **Models + migration** — `UserMFA`, `MFARecoveryCode`; `makemigrations accounts`;
   `migrate`; `makemigrations --check` clean.
3. **Core `mfa.py`** — Fernet key derivation, secret enc/dec, `pyotp` wrappers, recovery
   code gen/hash/consume, `verify_totp` with replay guard, `record_failure`/lock,
   `status`/`disable`/`regenerate`. Unit-level tests for this module first (TDD).
4. **MFA API** — `mfa_serializers.py`, `mfa_views.py` (`APIView`s: status, setup, activate,
   disable, regenerate, `mfa/verify`), `MFATokenObtainPairView` + serializer; wire in
   `config/api_router.py` + `config/urls.py`; `@extend_schema`. Tests: enrollment + login
   + recovery + disable + throttle/lock.
5. **Admin path** — `AdminMFAMiddleware`, `AdminMFAChallengeForm`, `admin_mfa_challenge`
   view + template, route, `MIDDLEWARE` entry. Tests: admin redirect + challenge + pass.
6. **Audit redaction** — `SENSITIVE_MFA_PATHS` in `AuditLogMiddleware`;
   `AuditLogViewSet.summary` filter. Test the redaction + `caplog` no-secret assertions.
7. **Enrollment UX** — `_mfa_panel.html` + `mfaPanel()` + i18n island; include in
   `profile.html`. Manual/`test_pages` smoke.
8. **Login challenge UX** — `mfa_challenge.html`; `loginForm()` challenge branch in
   `login.html`.
9. **i18n + docs** — `al_makemessages` + `bootstrap_translations`, commit `locale/**`;
   `docs/mfa.md`; `CLAUDE.md` §0; `MEMORY.md` + topic file.
10. **Final validation** — targeted `pytest tests/test_mfa.py tests/test_accounts.py`;
    full `pytest -q`; `tailwind_build_verify.py` (must still be 5/5, no CSS touched);
    `makemigrations --check`; `i18n_coverage_verify.py`; `git diff` / `git status`
    review; confirm no Slice 2 WIP lost, no CDN, no unrelated changes.
```
