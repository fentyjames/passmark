# CLAUDE.md — PassMark Online Engineering Guide

> **Current Architecture:** Lean 7-App **PassMark Online** core (`apps.core`, `apps.accounts`, `apps.exambank`, `apps.quizzes`, `apps.billing`, `apps.notifications`, `apps.analytics`) on Django 5.2 + DRF + Alpine.js + Tailwind CSS v3 + Celery + ReportLab.

---

## §0. Hard Engineering Invariants (Read Before Touching Code)

1. **File uploads must go through `Auth.apiFetch` or `AlUpload.send`** (`static/js/al-upload.js`, enforced by `tests/test_upload_progress.py`):
   - Never instantiate `new XMLHttpRequest()` outside `static/js/al-upload.js`.
   - Never call raw `fetch(url, { body: formData })` for `FormData` bodies (and avoid naming `URLSearchParams` variables `fd` / `form` / `formData`).
   - `Auth.apiFetch` automatically routes `FormData` carrying a `File`/`Blob` through `AlUpload.send`, providing upload progress, cancel (`status: 499`, `error_type: 'upload_cancelled'`), and automatic 401 JWT refresh. Pass `tray: false` + `onProgress(pct, loaded, total)` to `AlUpload.send` when rendering custom inline progress telemetry.
2. **Component scripts must load BEFORE Alpine.js** (`templates/base.html`, enforced by `tests/test_security_settings.py` & `tests/test_upload_progress.py`):
   - Every `<script defer src="/static/js/...">` registering `Alpine.data(...)` or `window.*` factories must appear **above** `<script defer src="/static/vendor/alpinejs-...">` in `templates/base.html`.
3. **`templates/accounts/auth_base.html` mirrors `templates/base.html` tokens and form/button primitives verbatim** (enforced by `tests/test_ui_primitives.py::test_auth_base_duplicated_blocks_match_base_html`):
   - `auth_base.html` is standalone and embeds exact copies of two CSS blocks from `base.html`:
     1. `:root, [data-theme="light"] {` … `--t-sidebar-bg-workspace:#e8e2d6;`
     2. `/* Button hierarchy — DESIGN_SYSTEM.md §5.` … `.al-field__control[aria-invalid="true"], .al-field__control.field-invalid`
   - Whenever you edit either block in `base.html`, copy the exact block verbatim into `auth_base.html`.
4. **Page headers & `<h1>` scale** (`templates/partials/page_header.html`, enforced by `tests/test_shell_chrome.py`):
   - Standard shell pages use `<header class="al-page-head">` (without utility margin overrides on `<header>`) and `<h1 class="al-page-head__title">` (`font-display font-bold text-2xl`).
5. **Design tokens only — no raw hex in component CSS** (`DESIGN_SYSTEM.md`, `THEME.md`):
   - Use `--t-*` CSS custom properties (`--t-bg`, `--t-surface`, `--t-surf2`, `--t-border`, `--t-border2`, `--t-text`, `--t-muted`, `--t-muted2`, `--t-primary`, `--t-success-bg`, `--t-warning-bg`, `--t-error-bg`, `--t-scrim`) and logical RTL properties (`ps-*`, `pe-*`, `ms-*`, `me-*`, `start-*`, `end-*`, `inset-inline-*`).
6. **Zero return-URL trust in billing** (`apps/billing/`):
   - Never mint an `ExamAccessGrant` from browser query parameters on `/billing/return/<reference>/`. Paid fulfillment happens **only** via:
     - Constant-time HMAC-verified provider webhooks (`hmac.compare_digest`) with `(gateway, event_id)` replay protection in `PaymentWebhookEvent`,
     - Server-to-server `gateway.fetch_state()` verifying `state == 'paid'`, exact `currency == order.currency`, and `amount >= order.amount`,
     - Atomic voucher redemption (`apps/exambank/services/access_codes.py`), or
     - Staff verification of manual payment slips (`Orange Money`, `Afrimoney`, `Bank Transfer`).
7. **Outbound SSRF & secret storage** (`apps/core/outbound.py`, `apps/core/secrets_store.py`):
   - Admin-configurable outbound URLs (SMS gateways, AI endpoints, payment providers) must pass `apps.core.outbound` validation (HTTPS-only, private/loopback/link-local/CGNAT IPs blocked at save time and send time unless listed in `CONFIG_ALLOWED_PRIVATE_HOSTS`, redirects disabled).
   - Runtime API keys and gateway secrets are stored Fernet-encrypted (`SystemSecret` / `PaymentGatewaySecret` via `CONFIG_ENCRYPTION_KEY`) and never serialized back to clients or logs.
8. **Tamper-evident audit chain & Docker service fence**:
   - Privileged administrative mutations must call `apps.accounts.audit_chain.record_admin_action(...)` (HMAC-SHA256 hash chain under `_SALT = 'passmark.accounts.audit_chain'`; verify with `python manage.py verify_audit_chain`).
   - Host Docker operations (`apps/core/service_control.py`) run **only** when `SERVICE_CONTROL_ENABLED=true` and never from inside a container.
9. **Zero `Afrilumen` / `Offline-First` copy leaks** (enforced by `tests/test_passmark_pages.py`):
   - All public, candidate, teacher, and admin pages must render `PassMark Online` branding with zero `afrilumen` (case-insensitive) or `Offline-First` strings.
10. **Browser sign-in tokens live only in HttpOnly cookies** (`apps/accounts/auth_cookies.py`, `docs/sign_in_cookies.md`, enforced by `tests/test_auth_cookies.py` & `tests/test_session_client.py`):
   - Every view that issues tokens calls `auth_cookies.set_auth_cookies(...)` (`al_access` HttpOnly at `/`, `al_refresh` HttpOnly at `/api/v1/auth/`, readable `al_signed_in` hint; all `Secure` over HTTPS). Logout clears them with `clear_auth_cookies`.
   - Page JS never stores a JWT (`localStorage`/`sessionStorage`), never writes `al_access`, never sends `Authorization: Bearer`. Use `Auth.apiFetch` (cookies + `X-CSRFToken`, refresh-and-retry on 401); `Auth.getToken()` returns `null`.
   - Google/Apple sign-in (`apps/accounts/social_auth.py`, `docs/social_sign_in.md`): people match by provider ID (`SocialIdentity`); a matching email never links without the account password. IDs are set on `/admin-tools/system-config/` (`.env` fallback); never store an Apple private key.
   - Tokens never appear in JSON sent to our own pages: a view that issues them answers with `auth_cookies.token_body(request, tokens)`. API clients still get the pair.
   - "Remember me" is read with `sessions.wants_remember(request.data)`. Unticked, every sign-in cookie, `sessionid` included, ends with the browser (12 h at most); pass `browser_session=sessions.is_browser_session(token)` to `bind_django_session`.
   - `CookieJWTAuthentication` enforces CSRF on unsafe methods. Await `Auth.logout()` before navigating to `/login/`.
11. **Leave nothing private on shared computers** (enforced by `tests/test_shared_computer_privacy.py`):
   - Save the signed-in profile only through `Auth.setUser` (`templates/partials/user_cache.html`: id, name, role, photo, school). Never store phone, address, birth date or ID numbers in the browser; call `Auth.me()` instead.
   - Every page with its own `<html>` includes `partials/user_cache.html` near the top of `<head>`, so leftovers are cleared once the sign-in has ended.
   - Free-exam guests (`al_xv`) are forgotten when the browser closes (12 h at most) unless they tick "Remember me" (30 days). Bump `CONSENT_VERSION` in `services/visitors.py` when that privacy notice changes meaning.
12. **Validate request input before the ORM; rate-limit public endpoints**:
   - Parse ids from bodies/query strings with `utils.ids.parse_uuid` (malformed → 404, never a 500). The DRF handler maps stray Django `ValidationError`s to 400.
   - Public or costly endpoints get a scoped throttle (`utils/throttling.py`: `register`, `checkout`; plus `login`, `mfa_verify`, `exam_*`), with rates in `DEFAULT_THROTTLE_RATES`.
   - Non-file request bodies are capped at `REQUEST_BODY_MAX_BYTES` (5 MB) by `RequestBodyLimitMiddleware`; only `REQUEST_BODY_LARGE_PATHS` (exam-bank / quiz question authoring) get the full `DATA_UPLOAD_MAX_MEMORY_SIZE` (50 MB). Exam-bank question files: `EXAMBANK_UPLOAD_MAX_MB` (50).

---

## §1. Product Scope & Examination Taxonomy

**PassMark Online** (`passmark.online`) is an online-first West African national examination practice, timed CBT simulator, standalone quiz, question-bank, voucher-code, and multi-gateway subscription platform.

- **Supported Examinations (`EXAM_TYPE_CHOICES`):**
  - `WASSCE` — West African Senior School Certificate Examination
  - `BECE` — Basic Education Certificate Examination
  - `NPSE` — National Primary School Examination (Sierra Leone)
  - `JAMB` — JAMB / UTME (Nigeria, 45s/question default)
  - `NECO` — NECO SSCE (Nigeria, 60s/question default)
  - `CUSTOM` — Custom school/coaching-centre mocks & topic drills
- **Supported Cohorts (`COUNTRY_CHOICES`):**
  - `SL` (Sierra Leone), `NG` (Nigeria), `GH` (Ghana), `WA` (Regional West Africa), `INTL` (International / Diaspora)

---

## §2. Lean 7-App Architecture

`LOCAL_APPS` in `config/settings/base.py` consists strictly of 7 apps (`tests/test_lean_architecture.py` enforces zero imports or URL wiring to retired LMS/ERP apps):

| App | Responsibility | Core Models / Modules |
|-----|----------------|-----------------------|
| `apps.core` | Health checks, homepage/dashboard routing, runtime config (`runtime_config.py`), Fernet `secrets_store.py`, SSRF `outbound.py`, ClamAV upload scanning, PDF/print branding and shared PDF design (`pdf_branding.py`, `pdf_theme.py`, `templatetags/al_print.py`), backup/restore (`backup.py`), optional LAN helpers | `AboutUsConfig`, `ContactBoxConfig`, `HeroCarouselConfig`, `HeroBackgroundImage`, `PartnerOrganization`, `StaffMember` |
| `apps.accounts` | Custom `User` (`student`, `parent`, `teacher`, `exam_reviewer`, `auditor`, `admin`, `superadmin`), `Organization`, `Campus`, `Group` cohorts, HttpOnly JWT cookies + Bearer session tracking (`LoginSession`, `auth_cookies.py`), TOTP MFA (`mfa.py`), PIN child sign-in, hash-chained `AuditLog` | `User`, `Organization`, `Campus`, `Group`, `GuardianLink`, `LoginSession`, `SocialIdentity`, `UserPreference`, `AuditLog` |
| `apps.exambank` | Past-paper upload & extraction (PDF/DOCX/CSV/XLSX/JSON/ZIP/images), editorial workflow (`draft` → `approved` → `published`), AI question drafting & answer auditing, CBT practice & timed `ExamSession`, `ExamMock`, guest free trial (`ExamVisitor`), 10-char `ExamAccessCode` & `ExamAccessGrant`, unified exam + quiz reports | `ExamPaper`, `ExamQuestion`, `ExamBankJob`, `ExamDuration`, `ExamMock`, `ExamSession`, `ExamPracticeAttempt`, `ExamVisitor`, `ExamAccessCode`, `ExamAccessGrant`, `InstitutionExamPolicy` |
| `apps.quizzes` | Course-independent standalone quizzes supporting 7 question types (`multiple_choice`, `true_false`, `short_answer`, `fill_blank`, `matching`, `essay`, `code`), `access_tier` (`free` / `premium`), 1-click import from published `ExamQuestion` rows | `Quiz`, `Question`, `QuestionOption`, `QuestionBank`, `QuestionTag`, `QuizAttempt`, `QuizResponse` |
| `apps.billing` | Time subscriptions & attempt packs (`ExamPlan`), checkout orders (`ExamOrder`), 8 online & manual payment adapters (`gateways/`), encrypted sandbox/live credentials, idempotent HMAC webhooks (`PaymentWebhookEvent`), QR-verifiable ReportLab PDF receipts (`BillingReceipt`) | `ExamPlan`, `ExamOrder`, `PaymentGatewayConfig`, `PaymentGatewaySecret`, `PaymentWebhookEvent`, `BillingReceipt` |
| `apps.notifications` | In-app notifications, transactional SMTP email, and queued HTTP SMS delivery | `Notification`, `NotificationPreference`, `SmsMessage` |
| `apps.analytics` | Platform `SystemConfig` & encrypted `SystemSecret`, daily user/exam/quiz/revenue KPI rollups | `DailyAnalytics`, `SystemConfig`, `SystemSecret` |

---

## §3. Settings Modules & Environment Variables

- `config.settings.development` — Default for `manage.py` and `pytest` (`pytest.ini`). Uses SQLite (`db.sqlite3`), local memory/Redis fallback, console email backend.
- `config.settings.production` — Cloud production (`PASSMARK_DOMAIN`, `PASSMARK_PUBLIC_BASE_URL`, PostgreSQL via `DATABASE_URL`, Redis cache/Celery, `SECURE_SSL_REDIRECT=True`, HSTS, secure cookies).
- `config.settings.local_server` — Containerized single-server / LAN deployment (`docker-compose.yml` / `docker-compose.local.yml`).
- `config.settings.lan_https` — Hardened HTTPS on this Windows PC / school LAN, started by `deploy/serve-lan-https.ps1 -Hardened` (DEBUG off, every cookie `Secure`, LAN hosts only, `http://` → `https://` redirect by daphne). Needs a real `SECRET_KEY` (50+ chars). PassMark serves only its own port (default **8447**); 80/443/8001/8443 belong to the other server on the PC (afrilumen) and are refused unless `-StandardPorts` (`docs/service_control.md`).

Key environment variables (see `.env.example`):
- `SECRET_KEY` (sign-ins, sessions, signed links; old values in `SECRET_KEY_FALLBACKS`), `DATA_SECRET_KEY` (stored data: voucher/visitor HMACs, MFA, saved secrets, SMS, backups, audit chain; empty = `SECRET_KEY`; keep stable, `docs/secret_keys.md`; new code that hashes or encrypts stored data uses `apps.core.keys.data_key()`, never `SECRET_KEY`), `CONFIG_ENCRYPTION_KEY` (comma-separated Fernet keys supported for zero-downtime key rotation via `manage.py reencrypt_config_secrets`)
- `PASSMARK_DOMAIN` (default `passmark.online`), `PASSMARK_PUBLIC_BASE_URL` (default `https://passmark.online`)
- `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`
- Payment gateway secrets: `PASSMARK_<PROVIDER>_<SANDBOX|LIVE>_<FIELD>` (`MONIME`, `PAYSTACK`, `FLUTTERWAVE`, `STRIPE`, `PAYPAL`)

---

## §4. Entitlements, Vouchers & Payment Gateways

`apps/exambank/services/entitlements.py` (`decide(...)`) governs access to timed CBT exams and `access_tier='premium'` graded quizzes:
1. **Institution policy (`InstitutionExamPolicy`)** — Active school/organization exam allowance covering the student's cohort.
2. **Active user grants (`ExamAccessGrant`)** — Minted from paid `ExamOrder` fulfillment (`source='payment'`) or 10-character voucher redemption (`source='code'`):
   - **Time Subscriptions (`plan_kind='subscription'`):** Unlimited attempts (`attempts_allowed=None`) within `[starts_at, expires_at]`. Renewals stack cleanly from `max(now, active_subscription_end)` without truncating remaining days.
   - **Attempt Packs (`plan_kind='pack'`):** Fixed `attempts_allowed` consumed atomically when starting a timed sitting.
3. **Free trial (`ExamVisitor` / free quota)** — Configurable guest & candidate trial allowance.

### Payment Adapters (`apps/billing/gateways/`)
- **Online Hosted Checkout:** `monime` (`SLE`, `USD` — Orange Money SL, Afrimoney SL, cards), `paystack` (`NGN`, `GHS`, `USD`), `flutterwave` (`NGN`, `GHS`, `SLE`, `USD`), `stripe` (`USD`, `GBP`, `EUR`), `paypal` (`USD`, `GBP`, `EUR`).
- **Manual Proof Verification:** `orange_money` (`*144#`), `afrimoney` (`*161#`), `bank_transfer` — stores evidence in `BILLING_PRIVATE_ROOT` (outside `MEDIA_ROOT`, magic-byte validated) and queues for admin verification at `/admin-tools/billing/`.
- **Webhooks:** `POST /api/v1/billing/webhooks/<provider>/<mode>/` (`mode` in `sandbox` | `live`).
- **Refund requests:** One rule in `apps/billing/refunds.py` (7 days, no timed exam started; duplicate/failed charges always) drives both `/refund-policy/` and the request form. Staff send the money through the provider, then complete the request with its reference.
- **Refunds:** Marking an order `refunded` immediately revokes its linked `ExamAccessGrant` (`revoked_at=now`) and records a chained `AuditLog` entry.

---

## §5. Key Web & API Routes (`config/urls.py`)

### Public & Candidate Web Pages
- `/` — PassMark Online landing page (exam selector, live bank counts, pricing & voucher redemption)
- `/login/`, `/register/`, `/reset-password/<uidb64>/<token>/` — Auth surfaces (`templates/accounts/auth_base.html`)
- `/dashboard/` — Role-aware home (Candidate, Parent, Teacher, Exam Reviewer, Institution Admin, Auditor, Superadmin)
- `/exams/practice/` — CBT Exam & Practice Hall (Study Practice + Timed Exam Mode); after submit each question links to a view-only, watermarked original paper (`docs/paper_viewer.md`)
- `/exams/free/` — OTP-verified guest trial mock exam (guest forgotten when the browser closes unless they ask to be remembered)
- `/quizzes/`, `/quizzes/<uuid:quiz_id>/` — Standalone quizzes directory & runner
- `/pricing/`, `/billing/`, `/billing/return/<reference>/` — Plans, checkout, voucher redemption, active grants & PDF receipts
- `/reports/` (aliased at `/exams/progress/`) — Unified candidate CBT Exam + Standalone Quiz analytics & PDF/XLSX exports; parents/guardians pick an approved child via `?student=<uuid>` (`docs/guardian_portal.md`)
- `/family/` — Parent ↔ child consent links (request, approve/decline, remove); rules in `apps/accounts/guardians.py`
- `/about/` — Public About PassMark page (`AboutUsConfig` text with built-in defaults, live usage stats from `apps/core/usage_stats.py`, featured `StaffMember` team)
- `/privacy/`, `/terms/`, `/refund-policy/` — Policy pages (`apps/core/policies.py`; bump `POLICY_VERSION` when the meaning changes). Sign-up requires `accept_terms`; `docs/policies_and_refunds.md`
- `/install/` — Public, shareable install-the-app page (one-tap install + Android/iPhone/desktop steps; `docs/install_app.md`)
- `/install-cert/`, `/ca.crt` — LAN only: phone guide and download for the HTTPS root certificate (404 when `deploy/certs/lan-root-ca.crt` is absent)
- `/exams/full/<attempt_id>/` — Full exam (multi-paper) attempt runner, written runner & combined result PDF (`docs/full_exams.md`)
- `/exams/marking/` — Teacher / reviewer marking queue for written papers (AI marks first, a person confirms)
- `/exams/review/` — Missed & bookmarked question review list (Leitner spaced review, `apps/exambank/services/review.py`); review sittings are practice-only
- `/exams/plan/`, `/exams/leaderboard/` — Exam countdown, daily goal & streak (`services/study.py`); opt-in weekly leaderboard (points = distinct questions answered correctly this week)
- `/billing/refer/` — Referral code & share link (`apps/billing/promos.py`); promo codes are entered on `/pricing/` (`?promo=CODE`)
- `/verify/result/<code>/` — Public check of a QR result certificate (`services/certificates.py`); `/exams/certificates/<code>.pdf` is owner/staff only

### Staff, Reviewer & Admin Consoles
- `/teach/quizzes/` — Teacher/admin standalone quiz authoring, 1-click ExamBank import (`POST /api/v1/quizzes/<id>/import-from-exambank/`), and manual essay/short-answer grading
- `/exams/reports/` — Class & institution cohort exam/quiz reports with in-page `AlPdf` PDF preview (`?inline=1`, `[data-pdf-preview]`) and CSV/XLSX/PDF exports
- `/admin-tools/exam-bank/` — Past-paper upload workstation, staging preview, OCR/extraction jobs, AI review & publishing
- `/admin-tools/exam-access-codes/` — Batch 10-character voucher generator (`XXXX-XXXX-XX`, unambiguous alphabet without `0/O/1/I/L`) & PDF/XLSX/CSV voucher exports
- `/admin-tools/full-exams/` — Full exam assembly, publish checklist & unpublish
- `/admin-tools/exam-settings/`, `/admin-tools/exam-results/` — Official exam durations, institution policies, mocks, and results audit
- `/admin-tools/about/` — Superadmin editor for the public About page: text, banner and team (`apps/core/staff_views.py`, audited)
- `/admin-tools/billing/`, `/admin-tools/billing/gateways/` — `ExamPlan` manager, order & manual slip verification queue, promo codes, encrypted gateway configuration & live connection tester
- `/admin-tools/seats/` — School seat licences (`apps/billing/seats.py`): school admins request N seats → pro-forma invoice PDF → platform finance marks paid → school assigns seats (each mints a `source='seat'` grant; unassign/cancel revokes)
- `/admin-tools/users/`, `/admin-tools/institutions/`, `/admin-tools/campuses/`, `/admin-tools/sessions/`, `/admin-tools/security/`, `/admin-tools/system-config/`, `/admin-tools/sms/`, `/admin-tools/hero-images/`, `/admin-tools/contact-box/`, `/audit/`

### Core REST API Prefixes
- `/api/v1/auth/` — Login (with TOTP MFA challenge), session refresh, logout
- `/api/v1/exam-bank/` — Papers, upload-batch, stage-preview, commit-staged, questions, jobs, sessions, practice, access-codes, reports
- `/api/v1/quizzes/`, `/api/v1/questions/`, `/api/v1/quiz-attempts/`, `/api/v1/question-banks/`
- `/api/v1/billing/` — Plans, checkout, orders, manual proof upload, admin verification/refund, gateways, webhooks
- `/api/v1/users/`, `/api/v1/organizations/`, `/api/v1/groups/`, `/api/v1/notifications/`, `/api/v1/push/` (VAPID Web Push, `apps/notifications/webpush.py`), `/api/v1/analytics/`, `/api/v1/audit-logs/`
- `/api/docs/` (Swagger UI), `/api/redoc/` (ReDoc), `/api/v1/health/` (Health check)

---

## §6. Frontend Shell, Tailwind Build, i18n & PDF Branding

- **Tailwind CSS (`static/css/tailwind.css`):** Built from `static/css/tailwind.src.css` + `tailwind.config.js` via `npm run build:css` and committed to git (production runs `collectstatic` without Node). Bump `?v=` on `tailwind.css` in `templates/base.html` after rebuilding.
- **Themes & Accessibility (`THEME.md`, `DESIGN_SYSTEM.md`):** 5 themes (`light`, `dark`, `contrast`, `children`, `elderly`) + 8-step `--al-font-size` scaling (`12px`–`28px`) and `data-width`, `data-readability`, `data-reading-assist`, `data-senior` attributes on `<html>`.
- **Translations (`locale/`):** No GNU `gettext` binary is required on Windows. Extract strings with `python manage.py al_makemessages` and translate/compile `.mo` catalogs (including `fr`, `kri`, and debug `xx`) with `python manage.py bootstrap_translations`. The JS catalog URL `/jsi18n/?l=<lang>` carries the active language code for cache isolation.
- **PDF Branding & Inline Preview (`docs/pdf_branding.md`, `static/js/pdf_viewer.js`):** Use `apps.core.pdf_branding.logo_header` / `draw_logos` for all ReportLab PDFs, build the page with `apps.core.pdf_theme` (bundled DejaVu font, never `Helvetica`; escape people's text with `para` / `esc`; enforced by `tests/test_pdf_design.py`), and use `{% load al_print %}{% print_brand %}` (`templates/partials/print_brand.html`) for printable HTML views. In-page PDF previews use the global `window.AlPdf` overlay/pop-out viewer (`templates/partials/pdf_viewer.html`, `AlPdf.openAuth` / `[data-pdf-preview]` links backed by `?inline=1` endpoints).

---

## §7. DRF Error Envelope & Pagination

- **Exception Handler (`utils/exceptions.py`):** Every DRF error returns a flat, predictable JSON envelope:
  ```json
  {
    "detail": "Human-readable message",
    "status_code": 400,
    "error_type": "validation_error",
    "errors": {}
  }
  ```
  Client dialogs (`static/js/al-dialog.js` `AlDialog.apiError`) consume `detail` and `error_type`.
- **Pagination (`utils/pagination.py`):** Every paginated `QuerySet` in a DRF `ViewSet` **must** define deterministic ordering (`.order_by(...)` or `Model.Meta.ordering`) so DRF never emits `UnorderedObjectListWarning`.

---

## §8. Common Commands & Verification Loop

```powershell
# Activate virtual environment (Windows PowerShell)
.\venv\Scripts\Activate.ps1

# Django system & migration checks
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate

# Seed deterministic demo accounts (student/parent/teacher/reviewer/auditor/admin/superadmin @passmark.test)
python seed_role_accounts.py

# Roll DailyAnalytics KPIs (Celery beat runs it nightly at 00:20; see config/celery.py PLATFORM_PERIODIC_TASKS)
python manage.py rollup_daily_analytics --days 30

# Verify tamper-evident audit hash chain
python manage.py verify_audit_chain

# Backup / restore platform archive (passmark_backup_<UTC>_<engine>.tar.gz)
python manage.py backup_platform
python manage.py restore_platform <archive_path> --verify-only

# Prune retired legacy tables when upgrading an older database
python manage.py passmark_prune_legacy_tables          # dry-run preview
python manage.py passmark_prune_legacy_tables --confirm # drop retired tables

# Rebuild Tailwind CSS (after template/JS class changes) & collect static files
npm run build:css
python manage.py collectstatic --noinput

# Serve over HTTPS on this PC (own port 8447; LAN cert deploy/certs, trust lan-root-ca.crt on devices)
.\deploy\serve-lan-https.ps1 -Hardened -NoServices
# ...or start it at every sign-in (scheduled task "PassMark HTTPS server")
.\deploy\install-autostart.ps1 -Hardened -DryRun   # preview
.\deploy\install-autostart.ps1 -Hardened
.\deploy\install-autostart.ps1 -Uninstall

# Run test suite (2,119 tests)
pytest -q
```
