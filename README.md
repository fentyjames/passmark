# PassMark Online

> **Online-First West African National Examination Practice, Standalone Quiz, Question-Bank, Subscription-Code & Multi-Gateway Billing Platform**

**PassMark Online** (`passmark.online`) is a lean, cloud-native Django 5 + DRF + Alpine.js + Tailwind CSS assessment platform purpose-built for candidates, teachers, schools, and examiners preparing for **WASSCE**, **BECE**, **NPSE**, **JAMB (UTME)**, **NECO**, and custom institutional mock examinations across **Sierra Leone (`SL`)**, **Nigeria (`NG`)**, **Ghana (`GH`)**, **West Africa (`WA`)**, and **International (`INTL`)** cohorts.

---

## Core Capabilities

- **Timed CBT Examination Simulator & Question Bank (`apps.exambank`)**
  - Authentic Paper 1 (Objective MCQ) and Paper 2 (Theory / Essay with marking rubrics) simulation across `WASSCE`, `BECE`, `NPSE`, `JAMB`, `NECO`, and `CUSTOM`.
  - Dual modes: **Practice Mode** (instant marking & worked explanations) and **Exam Mode** (strict countdown timer, question navigator, flag-for-review, and deferred results).
  - Multi-stage editorial governance workflow (`draft` -> `in_review` -> `approved` -> `published`), PDF/DOCX/CSV/JSON past-paper ingestion, diagram rendering, and optional AI question drafting (`apps/core/ai/`).
  - Free-trial guest access (`/exams/free/`) plus authenticated candidate practice (`/exams/practice/`).

- **Standalone Exam Quizzes & 1-Click Bank Import (`apps.quizzes`)**
  - Course-independent topic drills and timed quizzes supporting 7 question types (`multiple_choice`, `true_false`, `short_answer`, `fill_blank`, `matching`, `essay`, `code`).
  - Tagged directly by `exam_type`, `country`, `subject`, `topic`, `access_tier` (`free` or `premium`), and optional `organization` / `target_group`.
  - 1-click import from published `ExamQuestion` bank items (`POST /api/v1/quizzes/{id}/import-from-exambank/`).

- **Subscriptions, Attempt Packs & 10-Character Access Codes (`apps.billing` + `apps.exambank`)**
  - Flexible `ExamPlan` catalog supporting **time subscriptions** (monthly, quarterly, annual, custom days — with non-truncating renewal stacking from `max(now, active_expires_at)`) and **attempt packs** (fixed number of full CBT simulations).
  - 10-character unambiguous `ExamAccessCode` vouchers (`XXXX-XXXX-XX`, alphabet excluding `0/O/1/I/L`) minting plan-linked or custom `ExamAccessGrant` entitlements for schools, scratch-card resellers, and scholarship cohorts.

- **Multi-Gateway Online & Mobile-Money Billing (`apps.billing`)**
  - **Sierra Leone (`SLE`)**: **Monime** Checkout Sessions (Orange Money SL, Afrimoney SL, local cards) + verified manual **Orange Money (`*144#`)**, **Afrimoney (`*161#`)**, and **Bank Transfer** proof upload with admin verification queue.
  - **Nigeria (`NGN`) & Ghana (`GHS`)**: **Paystack** and **Flutterwave**.
  - **International / Diaspora (`USD`, `GBP`, `EUR`)**: **Stripe** Checkout and **PayPal** Orders v2.
  - **Zero Return-URL Trust**: Paid entitlements are minted strictly on constant-time HMAC-verified webhooks (with `(provider, event_id)` replay protection), server-to-server `fetch_state()` verification checking exact amount and currency, valid voucher code redemption, or admin verification of manual payment slips. Refunds immediately revoke the linked `ExamAccessGrant`.
  - Branded **ReportLab PDF receipts** for every fulfilled order.

- **Unified Candidate & Cohort Reporting**
  - Single `/reports/` hub combining CBT `ExamPracticeAttempt` and standalone `QuizAttempt` scores, accuracy breakdowns by exam/subject, staff class & cohort reports (`/exams/reports/`) with in-page PDF preview (`AlPdf`), and **PassMark Online** PDF, Excel (`.xlsx`), and CSV exports.

---

## Lean 7-App Architecture

| App | Responsibility |
|-----|----------------|
| `apps.core` | Platform health checks, homepage hero carousel & contact box (`/admin-tools/hero-images/`, `/admin-tools/contact-box/`), encrypted secrets store (`Fernet`), runtime config, AI client adapters (`Ollama`, `OpenAI`, `Anthropic`, `Gemini`), PDF branding |
| `apps.accounts` | Custom `User` (`student`, `teacher`, `parent`, `admin`, `superadmin`, `auditor`), JWT auth, `Organization` (schools/centres), `Group` cohorts, hash-chained `AuditLog` |
| `apps.exambank` | `ExamPaper`, `ExamQuestion`, `ExamPracticeAttempt`, `ExamMock`, `ExamAccessCode`, `ExamAccessGrant`, CBT simulator, past-paper ingestion, unified reports |
| `apps.quizzes` | Standalone `Quiz`, `Question`, `QuestionOption`, `QuestionBank`, `QuizAttempt`, 1-click ExamBank importer |
| `apps.billing` | `ExamPlan`, `ExamOrder`, `PaymentGatewayConfig`, `PaymentGatewaySecret`, `PaymentWebhookEvent`, `BillingReceipt`, 8 online/manual payment adapters |
| `apps.notifications` | Transactional email, SMS queue, and in-app notifications for receipts, voucher fulfillment, and mock exam alerts |
| `apps.analytics` | Candidate, subject, question-difficulty, and revenue KPI aggregation |

---

## Quick Start (Local Development)

```bash
# 1. Create and activate virtual environment
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# Linux / macOS:
source venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
cp .env.example .env

# 4. Run database migrations
python manage.py migrate

# 5. Create a superadmin account
python manage.py createsuperuser

# 6. Start development server
python manage.py runserver
```

Visit `http://127.0.0.1:8000/` for the public landing page, `/pricing/` for plans and voucher redemption, `/exams/practice/` for the CBT simulator, `/quizzes/` for standalone quizzes, and `/admin-tools/billing/` for billing & gateway administration.

---

## Cloud Production Deployment

1. Set `DJANGO_SETTINGS_MODULE=config.settings.production` in your environment.
2. Provide a strong `SECRET_KEY`, `CONFIG_ENCRYPTION_KEY` (Fernet key for encrypted gateway credentials), `PASSMARK_DOMAIN`, `PASSMARK_PUBLIC_BASE_URL`, PostgreSQL `DATABASE_URL`, and `REDIS_URL`.
3. Run migrations and collect static assets:
   ```bash
   python manage.py migrate --noinput
   python manage.py collectstatic --noinput
   python manage.py check --deploy
   ```
4. Configure payment gateways either via environment variables (`PASSMARK_<PROVIDER>_<MODE>_<FIELD>`) or through the encrypted superadmin console at `/admin-tools/billing/gateways/`, run the live connection test, and register the displayed `/api/v1/billing/webhooks/<provider>/<mode>/` webhook URLs with each payment provider.
5. **(Upgrading an existing SQLite/PostgreSQL database from legacy builds):** After verifying your exam bank data (`ExamPaper`, `ExamQuestion`, `ExamPracticeAttempt`), optionally drop orphaned legacy tables with:
   ```bash
   python manage.py passmark_prune_legacy_tables          # dry-run preview
   python manage.py passmark_prune_legacy_tables --confirm # drop retired legacy tables
   ```

---

## API Documentation & Verification

- **OpenAPI / Swagger UI**: `/api/docs/`
- **ReDoc**: `/api/redoc/`
- **Health Check**: `/api/v1/health/`

Run the test suite and Django checks:

```bash
pytest
python manage.py check
python manage.py makemigrations --check --dry-run
```

---

## Documentation

- **[CLAUDE.md](CLAUDE.md)** — Engineering invariants, 7-app architecture, URL/API map, entitlements, and verification commands
- **[PROGRESS.md](PROGRESS.md)** — Session-by-session development progress and verification log
- **[DEPLOYMENT.md](DEPLOYMENT.md)** — Cloud production setup, payment gateway webhooks, Docker Compose, legacy DB pruning, and backups
- **[DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)** & **[THEME.md](THEME.md)** — UI design tokens (`--t-*`), 5 themes, accessibility scaling, button/form primitives, and Tailwind CSS build
- **[docs/README.md](docs/README.md)** — Feature guides (Exam Bank, Standalone Quizzes, Multi-Gateway Billing, PDF Branding, MFA, PIN Sign-In, Security & Operations)

---

## License

MIT License
