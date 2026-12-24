# PassMark Online — Development Progress

> **Stack:** Django 5.2 · DRF · PostgreSQL / SQLite (dev) · Alpine.js 3 · Tailwind CSS v3 · Celery · ReportLab  
> **Server:** `.\venv\Scripts\python.exe manage.py runserver`  
> **Demo Accounts:** `admin.demo@passmark.test` (`Admin@12345`), `superadmin.demo@passmark.test` (`Super@12345`)  
> **Last updated:** 2026-12-24

---

## Sessions

### Session 4 — 2026-12-24
**Goal:** Safer row actions, one design for every PDF, and nothing private left behind on shared computers.

| Feature / Fix | Main files | Status |
|---|---|---|
| Role revokes ask for confirmation; admin row actions tidied (PR #30) | `templates/admin_tools/` | ✅ Live |
| One design for every PDF, with a bundled font that prints ₦, Krio letters and subscripts; question text is escaped so `<` no longer breaks an export (PR #31) | `apps/core/pdf_theme.py`, `apps/core/fonts/`, `docs/pdf_branding.md` | ✅ Live |
| Closing the browser signs people out when "remember me" is unticked (PR #32) | `apps/accounts/sessions.py`, `apps/accounts/auth_cookies.py`, `docs/sign_in_cookies.md` | ✅ Live |
| Browser keeps only a short profile; no tokens in JSON to our own pages; "stay signed in" choice at registration; free-exam guests forgotten with the browser (PR #33) | `templates/partials/user_cache.html`, `apps/accounts/`, `apps/exambank/services/visitors.py` | ✅ Live |

Full test suite: **2,119 passed, 0 failed**.

**Still open**
- Two-step sign-in is optional for administrators. Suggested: a reminder first, then required after a set date.
- French and Krio text for the wording added in PRs #30, #31 and #33.
- Google/Apple sign-up has not been tried with real accounts since PR #33.

### 2026-12-15 to 2026-12-24 — PRs #1 to #29
Not logged session by session here. Each pull request describes its own work: `gh pr list --state merged --limit 40`.

### Session 3 — 2026-12-14
**Goal:** In-Page PDF Preview (`AlPdf`) and Accessible Action Icons on Class & Cohort Exam Practice Reports (`/exams/reports/`).

| Feature / Fix | Files | Status |
|---|---|---|
| Inline PDF Export Headers (`?inline=1`): Enabled `Content-Disposition: inline` on `/exams/reports/export/?file=pdf&inline=1` (matching student and attempt PDF endpoints) and added `X-Frame-Options: SAMEORIGIN` to `_pdf(...)` while keeping `attachment` downloads as the default | `apps/exambank/views.py` | ✅ |
| Global `AlPdf` Preview Link Interception (`[data-pdf-preview]`): Extended `static/js/pdf_viewer.js` (`?v=5`) to open `[data-pdf-preview]` links via `AlPdf.openAuth` with session-cookie + JWT fallback, login-redirect and `Content-Type` guards, double-click `aria-busy` protection, and server `Content-Disposition` filename preservation; exempted `[data-pdf-preview]` from PWA standalone capture navigation | `static/js/pdf_viewer.js`, `static/js/al-pwa-install.js`, `templates/base.html` | ✅ |
| `/exams/reports/` Preview PDF Actions & Icons: Added **Preview PDF** actions and accessible SVG icons (`aria-hidden="true"`) across the page header (**All Practice Results**, **Export CSV**, **Export Excel**, **Preview PDF**, **Export PDF**), filter controls (**Apply**, **Clear**), single-student summary card, **By student** table rows, and **Papers** table rows | `templates/exams/class_reports.html` | ✅ |
| Automated Regression Coverage: Added tests verifying `inline` vs `attachment` headers, `X-Frame-Options: SAMEORIGIN`, and `[data-pdf-preview]` rendering across class and student report views | `tests/test_exambank_reports.py` | ✅ |

### Session 2 — 2026-12-13
**Goal:** Homepage Hero Background Carousel, Background Colour & Caption Configuration Console (`/admin-tools/hero-images/`) for Platform Administrators & Superadministrators, Public Landing Page Carousel Integration (`/`), Navigation Wiring, Documentation, and Full Regression Verification.

| Feature / Fix | Files | Status |
|---|---|---|
| Platform-Admin & Superadmin Access Gate (`is_platform_staff`): Widened `/admin-tools/hero-images/` and all mutation endpoints (`upload/`, `reorder/`, `settings/`, `<uuid:pk>/update/`, `<uuid:pk>/toggle/`, `<uuid:pk>/delete/`) from superadmin-only to `is_platform_staff(user)` so both superadmins and platform-wide admins (`role == 'admin'` with no institution) can manage homepage hero photos and settings while institution-scoped admins, teachers, and students remain blocked with `403 Forbidden` | `apps/core/hero_views.py`, `apps/accounts/permissions.py`, `config/urls.py` | ✅ |
| Hero Carousel & Background Management Console (`/admin-tools/hero-images/`): Restored and adapted the `heroImagesAdmin()` Alpine console for PassMark Online featuring multi-file drag-and-drop upload via `Auth.apiFetch` / `AlUpload` (JPEG/PNG/WEBP `>= 800px` wide, `<= 10 MB`, Pillow verification, SHA-256 deduplication, automatic `<= 1920px` WebP derivative), master on/off switch, slide interval selector (`4/6/8/10/15s`), Default / Solid / Gradient background styles with live WCAG `>= 4.5:1` contrast badge & presets, captions switch & per-photo caption editor (`<= 120` chars), live hero preview, drag-and-drop + arrow reordering, List/Cards toggle, replace/edit dialog, soft delete, and chained `AuditLog` tracking | `templates/admin_tools/hero_images.html`, `apps/core/hero_services.py`, `apps/core/models.py` | ✅ |
| Public Homepage Hero Carousel (`/`): Connected `home_view` to cached `get_hero_slides()` (`hero_slides_v3`, signal-busted on save/delete) and integrated `.hero--carousel` / `.hero--custom` / `.hero--animated` markup in `templates/index.html` with eager first-slide `src`, deferred post-load `data-src` slides, theme-aware readability scrim, synchronized `#heroCaptions` pill, dots + Pause/Play toggle (`#heroCarouselToggle`), spacing clearance above `.pm-stat-strip`, and Data-Saver / `prefers-reduced-motion` safeguards. Leaves default `<section class="hero" id="hero">` untouched when no active slides or custom colours are configured | `apps/core/views.py`, `templates/index.html`, `templates/partials/public_head.html`, `static/js/hero-carousel.js` | ✅ |
| Shell Navigation, Quick Links & Tailwind CSS Build: Added **Homepage pictures** (`/admin-tools/hero-images/`) to the *Admin tools → Security & System* sidebar group, topbar *Platform Admin* menu, and dashboard quick links (hidden for institution-scoped admins), and rebuilt `static/css/tailwind.css` (`?v=33`) | `templates/base.html`, `templates/accounts/auth_base.html`, `apps/core/quick_links.py`, `static/css/tailwind.css` | ✅ |
| Documentation & Full Test Suite Verification: Restored and updated `docs/hero_carousel.md`, indexed it in `docs/README.md` and `CLAUDE.md`, added 34 unit/integration tests in `apps/core/tests/test_hero_images.py`, updated page & sidebar navigation test registries, and verified `manage.py check`, `makemigrations --check --dry-run`, and full `pytest -q` (**1,252 passed, 0 failed**) | `docs/hero_carousel.md`, `docs/README.md`, `CLAUDE.md`, `README.md`, `apps/core/tests/test_hero_images.py`, `tests/test_passmark_pages.py`, `tests/test_nav_and_children_theme.py` | ✅ |

### Session 1 — 2026-12-12
**Goal:** Architectural Transformation to **PassMark Online** — Lean 7-App Core (`apps.core`, `apps.accounts`, `apps.exambank`, `apps.quizzes`, `apps.billing`, `apps.notifications`, `apps.analytics`), West African Examination Taxonomy (`WASSCE`, `BECE`, `NPSE`, `JAMB`, `NECO`, `CUSTOM`), Standalone Quizzes with 1-Click ExamBank Import, Time Subscriptions & Attempt Packs, 8 Online & Manual Payment Gateways (`Monime`, `Paystack`, `Flutterwave`, `Stripe`, `PayPal`, `Orange Money`, `Afrimoney`, `Bank Transfer`), 10-Character Access Vouchers, Unified Candidate/Cohort Reporting, and 1,217-Test Baseline Verification.

| Feature / Fix | Files | Status |
|---|---|---|
| Lean 7-App Architecture & Legacy Pruning: Consolidated platform to 7 core apps, added `passmark_prune_legacy_tables` management command, and enforced zero legacy imports/routes via `tests/test_lean_architecture.py` | `config/settings/base.py`, `config/urls.py`, `apps/core/`, `tests/test_lean_architecture.py` | ✅ |
| Subscriptions, Attempt Packs, Vouchers & 8 Payment Gateways: Implemented `ExamPlan`, `ExamOrder`, encrypted `PaymentGatewaySecret`, constant-time HMAC webhook fulfillment + replay protection, manual mobile-money/bank proof verification, QR-verifiable ReportLab PDF receipts, and stacked subscription/pack `ExamAccessGrant` entitlements | `apps/billing/`, `apps/exambank/services/`, `templates/billing/`, `templates/admin_tools/billing*.html`, `docs/billing.md` | ✅ |
| West Africa CBT Simulator, Standalone Quizzes & Unified Reports: Expanded exam taxonomy across `SL`, `NG`, `GH`, `WA`, `INTL`; decoupled course-independent `Quiz` authoring & 1-click `ExamQuestion` import; unified CBT + Quiz analytics & PDF/XLSX transcripts at `/reports/` | `apps/exambank/`, `apps/quizzes/`, `templates/exams/`, `templates/quizzes/`, `docs/exam_bank.md`, `docs/quizzes.md` | ✅ |
