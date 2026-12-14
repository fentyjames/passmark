# PassMark Online Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transform the offline-first 29-app PassMark LMS into **PassMark Online**, an online-first West African examination practice, quiz, question-bank, reporting, subscription-code, and multi-gateway payment platform.

**Architecture:** Retain and elevate 7 core apps (`apps.core`, `apps.accounts`, `apps.exambank`, `apps.quizzes`, `apps.billing`, `apps.notifications`, `apps.analytics`), absorb essential simulator/AI/branding helpers from retiring apps, migrate out all foreign keys to non-exam apps while preserving the 1,521+ verified exam bank items, and decommission ~20 offline/LAN/LMS/ERP apps plus workspace debug clutter.

**Tech Stack:** Django 5, Django REST Framework, SimpleJWT, Alpine.js, Tailwind CSS, ReportLab (PDF), OpenPyXL/stdlib XLSX, HMAC-verified payment gateways (Monime, Paystack, Flutterwave, Stripe, PayPal, Manual Mobile Money/Bank).

**Spec:** `docs/superpowers/specs/2026-12-12-passmark-online-design.md`

## Global Constraints

- Brand name everywhere is **PassMark Online** (replacing *PassMark Online* and offline-first positioning).
- Supported examinations: `WASSCE`, `BECE`, `NPSE`, `JAMB`, `NECO`, `CUSTOM`; countries: `WA`, `SL`, `NG`, `GH`, `INTL`.
- Server never grants paid access from browser return-URL query parameters; `ExamAccessGrant` is minted only on verified webhook signature, server-to-server `fetch_state()`, valid `ExamAccessCode` redemption, or admin verification of manual proof.
- Existing `ExamQuestion` and `ExamPaper` records in `db.sqlite3` must survive migration decoupling without data loss, and fresh test databases must run `manage.py migrate` cleanly with only the 7 retained apps.

## Review Focus

- Webhook signature forgery or replay (`PaymentWebhookEvent` uniqueness on `(gateway, event_id)` and constant-time HMAC check on raw bytes).
- Amount or currency mismatch between `ExamOrder` and gateway verification payload (`fetch_state` / webhook must reject underpayment or wrong currency).
- Subscription renewal stacking (renewing an active time subscription extends from `max(now, active_expires_at)` rather than truncating remaining days).
- Refunded orders revoking `ExamAccessGrant` (`revoked_at` set, `attempts_allowed` capped at `attempts_used`).
- Fresh test database migration (`pytest`) succeeding with zero `NodeNotFoundError` after removing the ~20 decommissioned apps from `INSTALLED_APPS`.

---

### Task 1: Build `apps.billing` (Subscriptions, Attempt Packs, Gateways & Webhooks)

**Files:**
- Create: `apps/billing/__init__.py`, `apps/billing/apps.py`, `apps/billing/models.py`, `apps/billing/services.py`, `apps/billing/gateway_config.py`, `apps/billing/serializers.py`, `apps/billing/views.py`, `apps/billing/urls.py`, `apps/billing/admin.py`
- Create: `apps/billing/gateways/__init__.py`, `apps/billing/gateways/base.py`, `apps/billing/gateways/http.py`, `apps/billing/gateways/monime.py`, `apps/billing/gateways/paystack.py`, `apps/billing/gateways/flutterwave.py`, `apps/billing/gateways/stripe.py`, `apps/billing/gateways/paypal.py`, `apps/billing/gateways/manual.py`, `apps/billing/gateways/registry.py`
- Test: `tests/test_billing.py`

- [ ] Write `tests/test_billing.py` covering `ExamPlan` (time subscriptions & attempt packs), `ExamOrder` checkout creation, Monime/Paystack/Flutterwave/Stripe webhook HMAC verification & replay idempotency, amount mismatch refusal, manual Orange Money/Afrimoney/Bank verification, subscription stacking, and refund grant revocation.
- [ ] Implement `apps.billing` models, migrations, gateway adapters, fulfillment service (`fulfill_paid_order`, `revoke_order_grant`), PDF receipt generator, and API/web endpoints.
- [ ] Run `pytest tests/test_billing.py -v` and commit.

---

### Task 2: Upgrade `apps.exambank` (West Africa Taxonomy, Simulator Absorption & Plan-Linked Codes)

**Files:**
- Create: `apps/core/ai/__init__.py`, `apps/core/ai/ollama_client.py`, `apps/core/ai/providers.py`
- Create: `apps/exambank/services/simulator.py`, `apps/exambank/services/generators.py`, `apps/exambank/services/code_alphabet.py`
- Modify: `apps/exambank/models.py`, `apps/exambank/services/access_codes.py`, `apps/exambank/services/entitlements.py`, `apps/exambank/services/purchases.py`, `apps/exambank/services/catalog.py`, `apps/exambank/services/practice.py`, `apps/exambank/services/sessions.py`, `apps/exambank/views.py`, `apps/core/runtime_config.py`
- Test: `tests/test_passmark_taxonomy_and_codes.py`

- [ ] Write failing tests for `JAMB` & `NECO` exam types, `country` (`WA`, `SL`, `NG`, `GH`, `INTL`) filtering, self-contained simulator imports (no `apps.curriculum` or `ai_tutor` needed), and `ExamAccessCode` linked to `billing.ExamPlan` minting time-subscription or attempt-pack `ExamAccessGrant` rows.
- [ ] Absorb AI client helpers into `apps/core/ai/` and simulator/generator/code-alphabet modules into `apps/exambank/services/`.
- [ ] Migrate `apps.exambank` models: add `country`, expand `EXAM_TYPE_CHOICES`, replace `ExamMock.class_arm` with `target_group` (`accounts.Group`), drop `ExamAccessCode.target_courses` / `applies_to_courses`, add `ExamAccessCode.plan` (`billing.ExamPlan`), and replace `ExamAccessGrant.fee_account` with `order` (`billing.ExamOrder`).
- [ ] Run `pytest tests/test_passmark_taxonomy_and_codes.py tests/test_exam_sessions.py tests/test_exam_access.py -v` and commit.

---

### Task 3: Decouple `apps.quizzes` into Standalone Exam Quizzes & Unify Reporting

**Files:**
- Modify: `apps/quizzes/models.py`, `apps/quizzes/serializers.py`, `apps/quizzes/views.py`, `apps/quizzes/urls.py`, `apps/quizzes/services/generator.py`
- Modify: `apps/exambank/services/reports.py`, `apps/core/pdf_branding.py`
- Test: `tests/test_standalone_quizzes_and_reports.py`

- [ ] Write failing tests for standalone `Quiz` (`exam_type`, `country`, `subject`, `topic`, `access_tier`, `organization`, `target_group`), 1-click question import from published `ExamQuestion`, premium quiz entitlement enforcement via `ExamAccessGrant`, and unified candidate/class reports combining CBT `ExamPracticeAttempt` + `QuizAttempt` with PassMark Online PDF/XLSX exports.
- [ ] Migrate `apps.quizzes` removing `course`, `module`, `lesson`, `grade_level`, `subject_strand` FKs and adding exam metadata fields + bank import endpoint + web views (`/quizzes/`, `/quizzes/<uuid:pk>/`, `/teach/quizzes/`).
- [ ] Update `apps/core/pdf_branding.py` and `apps/exambank/services/reports.py` to stamp **PassMark Online** branding and include standalone quiz attempts in candidate & cohort analytics.
- [ ] Run `pytest tests/test_standalone_quizzes_and_reports.py tests/test_exambank_reports.py -v` and commit.

---

### Task 4: Prune Non-Exam & Offline Modules, Clean Historical Migration Headers & Sweep Root Clutter

**Files:**
- Modify: `config/settings/base.py`, `config/settings/development.py`, `config/settings/local_server.py`, `config/settings/production.py`, `config/urls.py`, `config/api_router.py`, `config/asgi.py`
- Modify: `apps/accounts/models.py`, `apps/accounts/storage.py`, `apps/accounts/views.py`, `apps/accounts/serializers.py`, `apps/accounts/permissions.py`, `apps/accounts/levels.py`, `apps/accounts/user_admin.py`, `apps/analytics/views.py`, `apps/core/context_processors.py`, `apps/core/views.py`, `apps/core/config_views.py`
- Modify: historical cross-app migration headers in `accounts/0015`, `exambank/0007..0009`, `quizzes/0001`, `quizzes/0003`
- Remove: ~20 decommissioned app directories, offline/LAN scripts & settings, and root debug clutter (`*_verify.py`, `*_sweep.py`, loose root `.png`/`.mp4`/`.log` artifacts)
- Test: `tests/test_lean_architecture.py`

- [ ] Write `tests/test_lean_architecture.py` asserting `INSTALLED_APPS` contains only the 7 local apps, no offline/captive middlewares remain, `sw.js` serves the self-unregistering cleanup script, and `manage.py check` passes with zero issues.
- [ ] Clean cross-app imports in `accounts`, `analytics`, `core`, `config`, update the 5 historical migration files so fresh DBs migrate cleanly without removed apps, remove decommissioned app directories and root debug clutter, and add `manage.py passmark_prune_legacy_tables`.
- [ ] Run `pytest tests/test_lean_architecture.py -v` and verify existing `db.sqlite3` `ExamQuestion` count is intact, then commit.

---

### Task 5: PassMark Online Rebrand & Online-First Frontend Surfaces

**Files:**
- Modify/Create: `templates/base.html`, `templates/accounts/auth_base.html`, `templates/index.html`, `templates/dashboard/index.html`, `templates/sw.js`
- Create: `templates/billing/pricing.html`, `templates/billing/checkout_status.html`, `templates/billing/my_billing.html`, `templates/admin_tools/billing.html`, `templates/admin_tools/billing_gateways.html`
- Create: `templates/quizzes/list.html`, `templates/quizzes/take.html`, `templates/teach/quizzes.html`
- Modify: `templates/curriculum/exam_simulator.html` (moved to `templates/exams/simulator.html`), `templates/exams/progress.html`, `templates/exams/class_reports.html`, `templates/exams/attempt_report.html`, `README.md`, `.env.example`
- Test: `tests/test_passmark_pages.py`

- [ ] Write `tests/test_passmark_pages.py` testing HTTP 200 rendering, **PassMark Online** branding, zero *PassMark* offline-first copy leaks, and working navigation links across `/`, `/login/`, `/register/`, `/dashboard/`, `/exams/practice/`, `/exams/free/`, `/quizzes/`, `/pricing/`, `/billing/`, `/reports/`, `/admin-tools/exam-bank/`, and `/admin-tools/billing/`.
- [ ] Build/update the templates, navigation shell, currency/country plan selector, quiz runner UI, admin billing/gateway consoles, `README.md`, and `.env.example`.
- [ ] Run `pytest tests/test_passmark_pages.py -v` and commit.

---

### Task 6: Whole-Suite Verification & Code Review Check

- [ ] Run the full active test suite (`pytest`), `manage.py check`, and `manage.py makemigrations --check --dry-run`.
- [ ] Perform fresh whole-branch review against `docs/superpowers/specs/2026-12-12-passmark-online-design.md`, fix any Critical/Important findings with RED->GREEN tests, and present the complete audit & transformation summary.
