# PassMark Online — Architectural Transformation & System Design Specification

- **Date:** 2026-12-12
- **Product Name:** PassMark Online
- **Target Region & Markets:** Sierra Leone (`SL`), Nigeria (`NG`), Ghana (`GH`), and West Africa (`WA` regional WAEC) + International/Diaspora candidates
- **Supported Examinations:** `WASSCE`, `BECE`, `NPSE`, `JAMB` (UTME), `NECO`, and `CUSTOM` (school mocks & standalone quizzes)
- **Architecture Mode:** Online-First Web Application (Django 5 + DRF + Alpine.js + Tailwind CSS + Celery + PostgreSQL/SQLite dev)

---

## 1. Purpose & Product Scope

Transform the repository from an offline-first, 29-app community LMS and K-12 ERP (*PassMark Online*) into **PassMark Online**, a dedicated online examination, quiz, question-bank, reporting, subscription-code, and multi-gateway payment platform.

### 1.1 Retained & Elevated Core Capabilities
1. **Exam Practice & Timed CBT Simulator:** Topic/year/difficulty/country study practice with instant explanation locks, plus server-timed official/recommended mock sittings with frozen item order, per-sitting shuffled options, autosave, and server-authoritative deadlines.
2. **Standalone Exam Quizzes:** Custom and teacher/organization-authored quizzes supporting 7 question types (`mcq`, `true_false`, `short_answer`, `essay`, `matching`, `fill_blank`, `code`), decoupled from courses/lessons and categorized directly by `exam_type`, `country`, `subject`, `topic`, and `organization`.
3. **Exam Question Banks:** Document upload (PDF, DOCX, PNG/JPG/WEBP), OCR & structured parser, JSON/template import, AI question generation & second-opinion answer auditing, duplicate detection, diagram cropping, KaTeX math rendering, and strict draft -> verified -> published workflow (`exam_reviewer` + admins).
4. **Unified Exam, Quiz & Revenue Reporting:** Candidate progress & weak-topic analytics, attempt item-by-item review, class/organization cohort reports, admin platform reports, and PassMark Online–branded PDF (ReportLab), Excel (`.xlsx`), and CSV exports.
5. **Subscriptions, Attempt Packs, Access Codes & Online Payments:**
   - **Time-Based Subscriptions:** Weekly, Monthly, Termly (90-day), and Annual (365-day) unlimited exam & quiz access.
   - **Pay-Per-Exam Attempt Packs:** Bundles of *N* timed exam/quiz sittings with configurable validity days.
   - **Free Trial Tier:** Unlimited/daily-capped study practice for signed-in users + configurable free verified timed mock exam(s) (`ExamVisitor` / verified contact).
   - **Subscription & Scratch Access Codes:** Hashed 10-character voucher codes (single-use, limited batch, or institutional shared) redeemable for either a **Time Subscription Plan** or an **Attempt Pack**.
   - **Online Payment Gateways:** **Monime** (primary Sierra Leone hosted checkout in `SLE`/`USD`), **Paystack** (Nigeria `NGN` & Ghana `GHS` MoMo/cards/bank/USSD), **Flutterwave** (West Africa multi-currency `NGN`/`GHS`/`SLE`/`USD`), **Stripe** & **PayPal** (International `USD`/`GBP`/`EUR`), plus **Manual Orange Money (`*144#`), Afrimoney (`*161#`), and Bank Transfer** reference/slip submission with 1-click admin verification.

### 1.2 Explicitly Decommissioned Subsystems
- **Offline-First & LAN Stack:** `apps.sync`, `sync_engine`, IndexedDB outbox replay (`apiFetchQueued` offline queue), PWA offline cache (`sw.js`, `offline.html`), LAN captive portal (`apps/core/captive.py`), LAN Root CA (`/ca.crt`, `/install-cert/`, `deploy/make_lan_cert.py`, `deploy/serve-lan-https.ps1`), `config/settings/offline.py`, and `config/settings/lan_sqlite.py`.
- **Non-Exam LMS & School ERP Apps:** `apps.courses`, `apps.modules`, `apps.lessons`, `apps.assignments`, `apps.progress`, `apps.certificates`, `apps.library`, `apps.chat`, `apps.meetings` (`docker-jitsi-meet`), `apps.livestreams`, `apps.attendance`, `apps.schedule`, `apps.polls`, `apps.labs` (`jupyter`), `apps.presentations`, `apps.gamification`, `apps.schoolfees`, `apps.donations`, `apps.finance` (replaced by focused `apps.billing`), `apps.curriculum` (simulator & join-code utilities absorbed into `apps.exambank`), `apps.registrations` (trimmed or folded into simple account/organization onboarding), and `ai_tutor` (global RAG lesson chat popout removed; exam-bank AI generation/review stays in `apps.exambank.services`).
- **Non-Exam Account/Core Surfaces:** CR80 Student/Staff National ID card designer & batch PDF printing, Guardian absence/campus-transfer portals, Trusted Partners showcase, Staff directory, and root-directory `*_verify.py` / `*_sweep.py` / `.png` / `.mp4` / temp `.log` artifacts.

---

## 2. Target Module Architecture (Lean 7-App Core)

`INSTALLED_APPS` (`LOCAL_APPS` in `config/settings/base.py`) is consolidated to 7 local apps:

| App | Responsibility | Key Models |
|---|---|---|
| `apps.core` | PassMark Online branding, runtime config (`exams`, `billing`, `sms`, `email`, `ai_providers`), encrypted `secrets_store`, security headers, outbound HTTPS/SSRF validator | *(uses `analytics.SystemConfig` + `core` config helpers)* |
| `apps.accounts` | Custom `User` (`student`, `teacher`, `exam_reviewer`, `admin`, `auditor`, `superadmin`), `Organization` (school / coaching center), `Group` (cohort / class group for assigned mocks & quizzes), JWT cookie + API auth, MFA, hash-chained `AuditLog` | `User`, `Organization`, `Group`, `GroupMember`, `AuditLog`, `UserPreference` |
| `apps.exambank` | Past papers, OCR/parser, question bank, West African exam taxonomy, CBT simulator & question generators, timed `ExamSession`, `ExamMock`, `ExamDuration`, `ExamVisitor`, `ExamAccessCode`, `ExamAccessGrant`, `InstitutionExamPolicy`, reports | `ExamPaper`, `ExamPaperAsset`, `ExamQuestion`, `ExamBankJob`, `ExamDuration`, `ExamMock`, `ExamSession`, `ExamPracticeAttempt`, `ExamAttemptItem`, `ExamVisitor`, `ExamVisitorCode`, `ExamAccessCode`, `ExamAccessGrant`, `InstitutionExamPolicy` |
| `apps.quizzes` | Standalone exam quizzes & topic tests (7 question types), reusable `QuestionBank` & `QuestionTag`, server-graded + teacher-graded `QuizAttempt` & `QuizResponse` | `Quiz`, `Question`, `QuestionOption`, `QuestionBank`, `QuestionTag`, `QuizAttempt`, `QuizResponse` |
| `apps.billing` | Subscription plans & attempt packs, checkout orders, modular payment gateway registry (Monime, Paystack, Flutterwave, Stripe, PayPal, Manual Mobile Money/Bank), signed webhooks, receipts, admin verification & revenue reports | `ExamPlan`, `ExamOrder`, `PaymentWebhookEvent`, `BillingReceipt` |
| `apps.notifications` | Transactional notifications, SMS (`SmsMessage`) & email OTP/receipt delivery | `Notification`, `NotificationPreference`, `SmsMessage` |
| `apps.analytics` | Platform `SystemConfig`, daily exam/quiz/subscription KPIs | `SystemConfig`, `DailyAnalytics` |

---

## 3. Data Model Changes & Migration Strategy

### 3.1 West Africa Exam Taxonomy (`apps.exambank`)
- Expand `EXAM_TYPE_CHOICES`:
  - `WASSCE` — WAEC / WASSCE (West Africa Senior School Certificate)
  - `BECE` — Basic Education Certificate Examination (SL / GH / NG)
  - `NPSE` — National Primary School Examination (Sierra Leone)
  - `JAMB` — JAMB / UTME (Nigeria)
  - `NECO` — NECO SSCE (Nigeria)
  - `CUSTOM` — Custom / Institutional Mock & Quiz
- Add `COUNTRY_CHOICES`:
  - `WA` (West Africa / Regional WAEC — default for shared WASSCE papers)
  - `SL` (Sierra Leone)
  - `NG` (Nigeria)
  - `GH` (Ghana)
  - `INTL` (International / General)
- Add `country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)` to `ExamPaper`, `ExamQuestion`, `ExamMock`, `ExamDuration`, and `ExamSession`. Existing WASSCE/BECE/NPSE rows default cleanly (`NPSE` -> `SL`; existing `WASSCE`/`BECE` -> `SL` or `WA`).
- Update `apps/exambank/data/exam_taxonomy.json` and `runtime_config._exam_defaults()` to include default per-question timings for `JAMB` (45s/question — 180 questions in 120m standard) and `NECO` (60s/question).
- Absorb `apps/curriculum/services/exam_simulator.py`, `exam_generators.py`, and `join.py` (`JOIN_ALPHABET`, `normalise_code`) into `apps/exambank/services/` so `apps.exambank` has zero dependency on `apps.curriculum`.
- Replace `ExamMock.class_arm` (`curriculum.ClassArm`) with `ExamMock.target_group` (`accounts.Group`, nullable) so schools/teachers can still assign mocks to specific student cohorts without needing the K-12 curriculum ERP app.
- Remove `ExamAccessCode.target_courses`, `ExamAccessCode.applies_to_courses`, and `CATEGORY_COURSE_SCHOLARSHIP`. Add `plan = models.ForeignKey('billing.ExamPlan', null=True, blank=True, on_delete=models.SET_NULL)` to `ExamAccessCode` so a voucher code can either grant a named `ExamPlan` (time subscription or attempt pack) or custom inline rules (`attempts_per_redemption`, `valid_days`, `exam_types`, `subjects`).
- Replace `ExamAccessGrant.fee_account` (`finance.FeeAccount`) with `ExamAccessGrant.order = models.OneToOneField('billing.ExamOrder', null=True, blank=True, on_delete=models.SET_NULL, related_name='access_grant')`.

### 3.2 Standalone Exam Quizzes (`apps.quizzes`)
- Remove `Quiz.course`, `Quiz.module`, `Quiz.lesson`, `QuestionBank.grade_level`, and `QuestionBank.subject_strand`.
- Add exam-first classification fields to `Quiz` and `QuestionBank`:
  - `organization = models.ForeignKey('accounts.Organization', null=True, blank=True, on_delete=models.CASCADE)` (`NULL` = platform-wide public/premium quiz)
  - `target_group = models.ForeignKey('accounts.Group', null=True, blank=True, on_delete=models.SET_NULL)` (optional cohort assignment)
  - `created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)`
  - `exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES, default='CUSTOM')`
  - `country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA')`
  - `subject = models.CharField(max_length=100, blank=True)`
  - `topic = models.CharField(max_length=150, blank=True)`
  - `access_tier = models.CharField(max_length=12, choices=[('free', 'Free'), ('premium', 'Subscription / Code Required')], default='free')`
- Add `import_from_exambank(quiz, filters, count)` service so teachers/admins can populate a `Quiz` directly from published `ExamQuestion` rows in 1 click, in addition to authoring custom multi-type questions (`mcq`, `true_false`, `short_answer`, `essay`, `matching`, `fill_blank`, `code`).
- Graded (`quiz_type='graded'` and `access_tier='premium'`) quizzes check `entitlements.decide()` before starting an attempt, sharing the same subscription/pack/code grants as timed CBT exams.

### 3.3 Subscriptions, Packs & Gateways (`apps.billing`)
1. **`ExamPlan`:**
   - `id` (UUID), `code` (slug, unique, e.g. `sl-monthly`, `ng-jamb-pack-10`, `wa-annual`), `name`, `description`
   - `plan_kind`: `'subscription'` (time-based unlimited sittings within validity window) | `'pack'` (fixed `attempts_count` sittings within validity window)
   - `billing_interval`: `'weekly'` (7d) | `'monthly'` (30d) | `'termly'` (90d) | `'annual'` (365d) | `'one_time'` (uses `valid_days`)
   - `valid_days` (PositiveIntegerField, e.g. 7, 30, 90, 365)
   - `attempts_count` (PositiveIntegerField, `NULL` for unlimited time subscriptions; `>= 1` for attempt packs)
   - `price` (`Decimal(12, 2)`), `currency` (`SLE`, `NGN`, `GHS`, `USD`, `GBP`, `EUR`)
   - `country_focus` (`WA`, `SL`, `NG`, `GH`, `INTL`)
   - `exam_types` (JSON list; empty = all exams & premium quizzes), `subjects` (JSON list; empty = all)
   - `is_featured` (bool), `is_active` (bool), `sort_order` (int)
2. **`ExamOrder`:**
   - `id` (UUID), `reference` (unique human-readable `PMK-YYYYMMDD-XXXXXX`), `user` (FK `accounts.User`, `PROTECT`), `organization` (FK nullable, for school/bulk orders), `plan` (FK `ExamPlan`, `PROTECT`)
   - `amount` (`Decimal(12, 2)`), `currency` (3-char ISO)
   - `gateway` (`monime`, `paystack`, `flutterwave`, `stripe`, `paypal`, `orange_money`, `afrimoney`, `bank_transfer`)
   - `status`: `'pending'` | `'awaiting_verification'` (manual slip/ref submitted) | `'paid'` | `'failed'` | `'cancelled'` | `'refunded'`
   - `provider_checkout_id` (indexed), `provider_transaction_id`, `provider_subscription_id`
   - `payer_phone`, `payer_reference` (mobile money / bank transaction ID), `evidence_file` (private storage outside `MEDIA_ROOT`, magic-byte validated)
   - `verified_by` (FK nullable), `verified_at`, `rejection_reason`
   - `paid_at`, `created_at`, `updated_at`
3. **`PaymentWebhookEvent`:**
   - `id` (UUID), `gateway`, `event_id` (unique per `(gateway, event_id)` for strict idempotency), `event_type`, `order` (FK nullable), `processed_at`, `status`, `detail`
4. **`BillingReceipt`:**
   - `id` (UUID), `receipt_number` (gap-free sequence `PMK-RCP-YYYY-NNNNNN`), `order` (OneToOne `ExamOrder`), `issued_at`, `verification_token` (HMAC/signed token for QR receipt verification & ReportLab PDF download)

### 3.4 Zero-Data-Loss Migration Decoupling Procedure
To preserve all existing `db.sqlite3` data (including the 1,521+ verified/published `ExamQuestion` items, `ExamPaper` assets, and user accounts) while allowing clean `manage.py migrate` on empty test/production databases after dropping 20 apps:
1. Apply decoupling migrations in `exambank` and `quizzes` removing FKs/M2Ms to `courses`, `modules`, `lessons`, `curriculum`, and `finance`, and adding the new `country`, `ExamPlan`, `ExamOrder`, and standalone `Quiz` fields.
2. Clean the 5 historical cross-app migration references in kept apps (`accounts/0015`, `exambank/0007..0009`, `quizzes/0001`, `quizzes/0003`) so none depend on removed apps, while keeping table/column states identical to the live schema.
3. Drop removed apps from `INSTALLED_APPS`, purge orphaned `django_migrations` rows and retired tables via a dedicated management command (`manage.py passmark_prune_legacy_tables --confirm`), and verify both `pytest` (fresh test DB) and `manage.py check --deploy` pass cleanly.

---

## 4. Payment Gateways & Entitlement Flow

### 4.1 Gateway Registry (`apps/billing/gateways/`)
Promotes and adapts the proven provider interface (`Gateway`, `Checkout`, `PaymentState`, `WebhookEvent`, encrypted sandbox/live credentials, and connection tests):
- **`MonimeGateway` (`monime`):** Primary Sierra Leone gateway (`https://api.monime.io`, version `caph.2025-08-23`), supporting `SLE` and `USD` hosted checkout sessions (Orange Money, Afrimoney, local cards, bank) + `Monime-Signature` (`t=<ts>,v1=<base64_hmac>`) webhook verification and server-to-server `fetch_state()` fallback.
- **`PaystackGateway` (`paystack`):** Nigeria (`NGN`) and Ghana (`GHS`, Mobile Money + cards) + `USD`. Uses `POST https://api.paystack.co/transaction/initialize`, `GET /transaction/verify/<reference>`, and `X-Paystack-Signature` (HMAC-SHA512 over raw body) webhook verification.
- **`FlutterwaveGateway` (`flutterwave`):** West Africa (`NGN`, `GHS`, `SLE`, `USD`) hosted standard checkout (`POST https://api.flutterwave.com/v3/payments`), server verification (`GET /v3/transactions/<id>/verify` checking exact `amount` and `currency`), and `verif-hash` / HMAC signature verification.
- **`StripeGateway` (`stripe`) & `PayPalGateway` (`paypal`):** International cards & wallets (`USD`, `GBP`, `EUR`) with signed webhook verification.
- **`OrangeMoneyGateway`, `AfrimoneyGateway`, `BankTransferGateway` (`manual`):** Displays configurable merchant code / USSD instructions (`*144#` / `*161#`) / bank account details; learner submits transaction reference + optional private receipt image -> status becomes `awaiting_verification` -> finance/admin clicks **Verify** -> mints `ExamAccessGrant` + `BillingReceipt`.

### 4.2 Atomic Grant Minting & Security Invariants
- **Never trust browser redirects:** `/billing/return/<reference>/` never marks an order paid on query parameters alone; it calls `gateway.fetch_state()` server-to-server (verifying `state == PAID`, `currency == order.currency`, and `amount >= order.amount`) or waits for the signed webhook.
- **Idempotent Fulfillment (`fulfill_paid_order(order)`):** Runs inside `transaction.atomic()` with `select_for_update()` on `ExamOrder`. Creates exactly one `ExamAccessGrant(source='payment', order=order)`:
  - For `plan.plan_kind == 'subscription'`: `attempts_allowed = None` (unlimited), `starts_at = max(now, current_active_sub_end)` (stacking renewals cleanly!), `expires_at = starts_at + timedelta(days=plan.valid_days)`.
  - For `plan.plan_kind == 'pack'`: `attempts_allowed = plan.attempts_count`, `starts_at = now`, `expires_at = now + timedelta(days=plan.valid_days)`.
- **Refund / Reversal Hook:** Marking an order `refunded` calls `revoke_order_grant(order)`, setting `revoked_at = now` and capping `attempts_allowed = attempts_used`, logged to `AuditLog`.
- **Code Redemption (`access_codes.redeem`):** If `code.plan` is set, mints an `ExamAccessGrant(source='code', code=code)` inheriting `plan.attempts_count`, `plan.valid_days`, `plan.exam_types`, and `plan.subjects` under row-level locks and IP failed-lookup throttling.

---

## 5. Online-First URL Map & User Experience

### 5.1 Public & Candidate Routes
- `/` — **PassMark Online Landing Page:** West Africa exam selector (`WASSCE`, `BECE`, `NPSE`, `JAMB`, `NECO`), live published question bank stats, Free Timed Mock CTA, Pricing & Plans (`SLE` / `NGN` / `GHS` / `USD` currency switcher), and Quick Code Redemption box.
- `/exams/practice/` — **CBT Exam & Practice Hall:** Country & Exam filter -> Subject -> Year / Topic / Source -> Choose **Study Practice** or **Timed Mock Exam**.
- `/exams/free/` — **Free Guest Mock Exam:** OTP-verified email/phone visitor trial sitting.
- `/quizzes/` & `/quizzes/<uuid:quiz_id>/` — **Exam Quizzes Hub & Runner:** Filterable standalone quizzes & topic tests (free & premium), timed or untimed, instant auto-grading + structured/short-answer review.
- `/pricing/` & `/billing/` — **Subscriptions, Packs, Code Redemption & Order History:** Choose a plan/pack, pay via Monime / Paystack / Flutterwave / Stripe / Mobile Money, redeem a 10-character subscription/voucher code, view active entitlements, and download PDF receipts.
- `/reports/` (aliased from `/exams/progress/`) — **Candidate Performance & Reports Center:** Unified analytics across **both** CBT Exams and Quizzes (overall readiness score, subject sparklines, weak-topic drill links, attempt history, item-by-item review, PassMark Online PDF & Excel exports).
- `/dashboard/` — **Role-Aware Home:**
  - *Candidate:* Active subscription/credits banner, Resume active exam, Weak-topic 1-click practice, Recent exam & quiz scores.
  - *Teacher / School Admin:* Assigned mocks & quizzes, cohort average & weak topics, quick link to Question Bank & Class Reports.
  - *Exam Reviewer:* Draft review queue, flagged items, recent paper extraction jobs.
  - *Platform Admin / Superadmin:* Exam sittings today, active subscriptions, pending manual payment verifications, question bank publish velocity.

### 5.2 Staff, Reviewer & Admin Routes
- `/exams/reports/` — **Class & Organization Exam/Quiz Reports** (cohort summary, per-student PDF/XLSX export, quiz & mock breakdowns, result deletion request/approval).
- `/teach/quizzes/` — **Quiz & Mock Authoring Console** (create standalone quizzes, pull questions from `ExamQuestion` bank, assign to organization/group, grade essay/short-answer responses).
- `/admin-tools/exam-bank/` — **Question Bank Console** (upload PDF/DOCX/scans, OCR/parse, AI generate/review, diagram crop, verify & publish).
- `/admin-tools/exam-settings/` & `/admin-tools/exam-access-codes/` — **Durations, Institution Policies, Mocks & Subscription/Voucher Code Batch Generator** (create codes tied to plans/packs, print voucher cards / CSV / XLSX).
- `/admin-tools/exam-results/` — **Platform Exam & Quiz Results Audit & Exports**.
- `/admin-tools/billing/` & `/admin-tools/billing/gateways/` — **Plans Manager, Orders & Manual Verification Queue, Gateway Credentials & Live Connection Tester, and Revenue Reports**.

---

## 6. Error Handling, Security & Online Production Readiness

1. **Standard API Error Envelope:** All API failures return `{detail, error_type, status_code}` with deterministic codes (`subscription_required`, `code_invalid`, `time_up`, `answer_locked`, `bad_signature`, `gateway_unavailable`).
2. **Webhook & Payment Hardening:**
   - Constant-time HMAC verification (`hmac.compare_digest`) on raw request bytes for Monime, Paystack, Flutterwave, and Stripe; timestamp replay window enforced where supported (Monime 5-minute window, Stripe tolerance).
   - Private storage (`BILLING_PRIVATE_ROOT` outside `MEDIA_ROOT`) + magic-byte validation for manual payment slip uploads.
   - Outbound gateway HTTP calls strictly target provider HTTPS endpoints via `apps.core.outbound` with 15s timeouts and redacted error logs (secrets never logged).
3. **Online-First Cleanup:**
   - Remove offline service-worker asset precaching (`sw.js` becomes a clean self-unregistering stub so existing browsers evict old PassMark caches automatically!).
   - Remove `CaptivePortalMiddleware` and `OfflineContextMiddleware` from `MIDDLEWARE`.
   - Update `config/settings/production.py`, `.env.example`, and `README.md` for standard cloud deployment (`PASSMARK_DOMAIN`, PostgreSQL, Redis, Celery, HTTPS/HSTS, Monime/Paystack/Flutterwave/Stripe env & admin gateway config).

---

## 7. Testing & Verification Strategy

1. **Migration & Startup Integrity:** `manage.py check`, `manage.py makemigrations --check --dry-run`, and `manage.py migrate` verified on both existing `db.sqlite3` (confirming existing `ExamQuestion` count is preserved) and fresh test databases.
2. **Unit & Integration Test Suites (`pytest`):**
   - **Exam Bank & West Africa Taxonomy:** Filtering, upload/parsing, review workflow, timed `ExamSession` lifecycle, option shuffling, and JAMB/NECO/WASSCE/BECE/NPSE grading (`tests/test_exambank_*.py`, `tests/test_exam_sessions.py`, `tests/test_exam_security.py`).
   - **Standalone Exam Quizzes:** Decoupled quiz CRUD, importing questions from `ExamQuestion`, premium quiz entitlement checks, taking & grading all question types (`tests/test_quizzes.py`).
   - **Subscriptions, Codes & Gateways (`tests/test_billing.py`):**
     - `ExamPlan` creation (time subscriptions & attempt packs across `SLE`, `NGN`, `GHS`, `USD`).
     - `MonimeGateway`, `PaystackGateway`, `FlutterwaveGateway`, `StripeGateway`, and manual Mobile Money/Bank flows: checkout creation, valid vs forged webhook signatures, replay/duplicate `event_id` idempotency, amount/currency mismatch rejection, subscription renewal stacking, and refund grant revocation.
     - `ExamAccessCode` tied to `ExamPlan`: batch creation, voucher export, redemption into time-based or attempt-pack `ExamAccessGrant`, IP throttling.
   - **Unified Reporting:** Candidate & class reports combining CBT exams + quizzes, plus PassMark Online branded PDF/XLSX/CSV generation (`tests/test_exambank_reports.py`).
3. **End-to-End Smoke Verification:** Render check on `/`, `/login/`, `/dashboard/`, `/exams/practice/`, `/quizzes/`, `/pricing/`, `/reports/`, `/admin-tools/exam-bank/`, and `/admin-tools/billing/` confirming zero 500s, zero dangling template `{% url %}` reversals to removed LMS apps, and complete PassMark Online branding.
