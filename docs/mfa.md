# Multi-Factor Authentication (TOTP)

PassMark Online supports TOTP-based two-factor authentication for every account
type. Codes come from any standard authenticator app (Google Authenticator,
Microsoft Authenticator, Authy, FreeOTP, …). Everything runs locally — no external
service.

## Two enforcement paths

| Path | Where | How |
|---|---|---|
| **App login** (all users) | `POST /api/v1/auth/login/` | On a correct password for an MFA-enabled user the endpoint returns `{"mfa_required": true, "mfa_token": "<signed>"}` and **no** JWT. The client exchanges `mfa_token` + a code at `POST /api/v1/auth/mfa/verify/` for the real `{access, refresh}` pair. The signed `mfa_token` is a `TimestampSigner` blob (salt `accounts.mfa.login`, `MFA_CHALLENGE_TTL_SECONDS`, default 300 s), not a JWT, and is accepted only by the verify endpoint. |
| **Django admin** (`/admin/`) | `apps.accounts.middleware.AdminMFAMiddleware` | After the admin password login, a staff user with MFA enabled is redirected to `/admin/mfa-challenge/` until the session carries a fresh `mfa_verified_at` (valid for `MFA_ADMIN_SESSION_SECONDS`, default = session length). |

Both paths call the single verification core `apps/accounts/mfa.py`.

## Enrollment (Account → Security on the profile page)

1. "Enable two-factor authentication" → reconfirm password.
2. Scan the QR code (or type the manual key) into an authenticator app.
3. Enter the 6-digit code to verify — MFA becomes active only after this step.
4. Ten one-time **recovery codes** are shown once. The user must tick "I have saved
   these codes" to finish.

## Recovery codes

- 10 per batch, formatted `xxxxx-xxxxx`.
- Stored only as `sha256(SECRET_KEY + code)` — never in plaintext after the one-time
  display.
- Single-use (atomic conditional `UPDATE`). Usable at the login challenge and to
  disable MFA.
- "Regenerate recovery codes" (password-confirmed) deletes the old batch immediately.
- If all 10 are used and the authenticator is lost, an admin removes the user's
  `UserMFA` row in the Django admin to reset.

## Security model

- **Secret at rest:** Fernet-encrypted; the key is HKDF-SHA256 over `SECRET_KEY`
  (salt `accounts.mfa.totp`). Decrypted only inside `mfa.py`. Never serialized,
  logged, or placed in a URL. `SECRET_KEY` rotation invalidates stored secrets —
  users must re-enroll.
- **Replay:** each successful verification stores the TOTP timestep counter
  (`last_used_step`); a code from that step or earlier is rejected even within
  `pyotp`'s `valid_window=1` drift tolerance. The step is consumed by one
  conditional `UPDATE … WHERE last_used_step < step`, so of two parallel
  requests carrying the same code only one succeeds.
- **Refresh-token reuse:** refresh tokens rotate and the old one is blacklisted.
  A rotated token presented again more than 30 seconds later (signature checked
  first) is treated as theft: the whole `LoginSession` is revoked with reason
  `refresh_reuse`, which also kills the newer token. Replays inside the 30-second
  window (two tabs refreshing at once) are refused without ending the session.
- **Brute force:** `UserMFA.failure_count` → `locked_until` (5 failures = 15 min,
  10 = 1 h). This runs in every environment. DRF scoped throttles (`mfa_verify`,
  `mfa_setup`, both `10/min`) are the additional prod-only outer layer and need the
  Redis cache in `local_server` to be cross-process; on LocMem they are per-process.
- **Audit:** `AuditLogMiddleware` (base/prod) records the request path + status for
  every MFA call; bodies for `setup` / `activate` / `regenerate` are stored as
  `[redacted: MFA secret material]`. Failed `/auth/mfa/verify/` calls feed the
  auditor dashboard's failed-login count. `mfa.py` emits id-only `logger.info` lines
  (`mfa.enabled` / `mfa.disabled` / `mfa.verify_failed`).

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `MFA_MAX_ATTEMPTS` | 5 | failures before the first lockout |
| `MFA_LOCKOUT_SECONDS` | 900 | first lockout window (×4 after 2×attempts) |
| `MFA_CHALLENGE_TTL_SECONDS` | 300 | `mfa_token` lifetime |
| `MFA_TOTP_ISSUER` | `PassMark Online` | label shown in the authenticator app |
| `MFA_ADMIN_SESSION_SECONDS` | `SESSION_COOKIE_AGE` | how long an admin MFA check lasts |

## Known limitations

- No trusted-device / "remember this browser" — every login is challenged.
- Stored secrets are not re-encrypted on `SECRET_KEY` rotation.
- No org-level "require MFA" policy yet (the model supports adding one later).
- `MFARegenerateRecoveryCodesView` (`/api/v1/users/me/mfa/recovery-codes/regenerate/`)
  requires only the account password, not password + a current code — asymmetric with
  `disable()`, which requires both. This is intentional: it lets a user who has lost their
  recovery codes but still has their password regain a working set even without their
  authenticator device. The practical implication is that a password compromise alone lets
  an attacker mint a fresh recovery-code batch and use it to bypass the second factor going
  forward — the same exposure any password-only compromise already implies elsewhere in the
  app (e.g. password reset). This is a deliberate design tradeoff, not a bug, and is not
  planned to change.
