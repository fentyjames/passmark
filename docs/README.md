# PassMark Online — Documentation Index

Technical and operational guides for **PassMark Online** (`passmark.online`). Start with the root guides for overall architecture and UI standards:

- **[../README.md](../README.md)** — Platform overview, 7-app summary, quick start, and cloud deployment checklist
- **[../CLAUDE.md](../CLAUDE.md)** — Engineering invariants, architecture map, entitlements, URL/API routes, and verification commands
- **[../DEPLOYMENT.md](../DEPLOYMENT.md)** — Production environment variables, payment webhook setup, Docker Compose, legacy DB table pruning, and backups
- **[../DESIGN_SYSTEM.md](../DESIGN_SYSTEM.md)** & **[../THEME.md](../THEME.md)** — `--t-*` design tokens, 5 switchable themes, accessibility modes, component primitives, and Tailwind CSS build

---

## 1. Examinations, Quizzes & Billing

| Document | Scope |
|----------|-------|
| **[exam_bank.md](exam_bank.md)** | Past-paper ingestion (PDF/DOCX/CSV/XLSX/JSON/ZIP), editorial review & publishing workflow, AI drafting/auditing, timed CBT simulator, guest trials, 10-character voucher codes, and unified reporting (`apps.exambank`) |
| **[full_exams.md](full_exams.md)** | Full exams: several papers of one examination in one attempt, written answers and marking, combined result PDF |
| **[paper_viewer.md](paper_viewer.md)** | View-only, watermarked original past papers opened from submitted results, and who may see them |
| **[quizzes.md](quizzes.md)** | Course-independent standalone quizzes, 7 question types, `free` vs `premium` entitlement tiers, 1-click import from `ExamQuestion`, and teacher grading (`apps.quizzes`) |
| **[billing.md](billing.md)** | Time subscriptions & attempt packs (`ExamPlan`), checkout orders (`ExamOrder`), 8 online & manual payment gateways (`Monime`, `Paystack`, `Flutterwave`, `Stripe`, `PayPal`, Mobile Money, Bank Transfer), HMAC webhooks, encrypted gateway secrets, and PDF receipts (`apps.billing`) |
| **[pdf_branding.md](pdf_branding.md)** | Shared PDF design and font (`apps/core/pdf_theme.py`), dual PassMark Online + institution logo headers (`apps/core/pdf_branding.py`) and printable HTML views (`{% print_brand %}`) |

---

## 2. Accounts, Authentication & Institutional Governance

| Document | Scope |
|----------|-------|
| **[registration.md](registration.md)** | Candidate/staff onboarding, contact verification, organization admissions, guardian links, and transactional SMS (`apps.accounts`, `apps.notifications`) |
| **[sign_in_cookies.md](sign_in_cookies.md)** | HttpOnly sign-in cookies, "remember me" on shared computers, what the browser may store, and what API clients receive |
| **[social_sign_in.md](social_sign_in.md)** | Google and Apple sign-in: getting the IDs, admin settings, account-matching rules (`apps.accounts`) |
| **[mfa.md](mfa.md)** | TOTP Multi-Factor Authentication setup, backup codes, and Django admin / JWT MFA challenge enforcement |
| **[pin_signin.md](pin_signin.md)** | Email-free username + 6-digit PIN accounts for younger candidates (`NPSE` / `BECE`) and cohort join codes |
| **[institutional_administration.md](institutional_administration.md)** | School/organization scoping, multi-campus governance, cohort groups, and institution dashboards |
| **[institution_isolation_audit.md](institution_isolation_audit.md)** | Tenant data-isolation rules ensuring institution admins and teachers only view/mutate records within their organization |

---

## 3. Platform Configuration, Security & Operations

| Document | Scope |
|----------|-------|
| **[platform_config.md](platform_config.md)** | Superadmin runtime configuration (`/admin-tools/system-config/`), Fernet-encrypted `secrets_store`, key rotation, SSRF outbound fencing, and AI provider routing |
| **[secret_keys.md](secret_keys.md)** | `SECRET_KEY` and `DATA_SECRET_KEY`: what each protects and how to change them |
| **[policies_and_refunds.md](policies_and_refunds.md)** | Privacy, terms and refund pages, refund requests, and personal data download/delete |
| **[hero_carousel.md](hero_carousel.md)** | Platform-admin & superadmin homepage hero carousel, WebP photo uploads, captions, and WCAG-checked background colours (`/admin-tools/hero-images/`) |
| **[guardian_portal.md](guardian_portal.md)** | Parent/guardian portal: consent-based child linking (`/family/`), read-only child reports, dashboard *My children* card, and paying for a linked child's access (`ExamOrder.beneficiary`) |
| **[install_app.md](install_app.md)** | Installing PassMark as an app (`/install/`): one-tap install, per-device guides, where install links appear, and the service-worker limit on Chrome's install prompt |
| **[question_reports.md](question_reports.md)** | Candidate "Report a problem with this question" flow and the reviewer triage queue (`/admin-tools/exam-question-reports/`): fixed, dismissed, or unpublish to draft |
| **[backup_restore.md](backup_restore.md)** | Checksum-verified `passmark_backup_*.tar.gz` archives (`backup_platform`) and safe verified restores (`restore_platform`) |
| **[clamav.md](clamav.md)** | ClamAV virus scanning on uploaded past papers, diagrams, and payment evidence |
| **[lan_network.md](lan_network.md)** | Optional school/hub LAN hostname (`passmark.internal` / `passmark.local`) DNS responder & address watcher |
| **[service_control.md](service_control.md)** | Optional host service management (`/admin-tools/security/`) gated behind `SERVICE_CONTROL_ENABLED` |

---

## 4. UI, Accessibility & Internationalization

| Document | Scope |
|----------|-------|
| **[accessibility_font_size.md](accessibility_font_size.md)** | 8-step `--al-font-size` scaling (`12px`–`28px`), reading width, readability, reading-assist, and senior display preferences |
| **[responsive_tables.md](responsive_tables.md)** | Responsive admin/report tables, `.al-col-lo` column priority, and mobile card adaptations |
| **[mobile_qa_2026-12-23.md](mobile_qa_2026-12-23.md)** | Mobile device review of 23 December 2026: errors found and fixed |
| **[a11y_cwv_audit_2026-09-02.md](a11y_cwv_audit_2026-09-02.md)**, **[ui_consistency_audit_2026-09-05.md](ui_consistency_audit_2026-09-05.md)** | Earlier accessibility, page-speed and UI consistency audits (historical) |
| **[i18n_translation_review.md](i18n_translation_review.md)** | `al_makemessages`, `bootstrap_translations`, `.po`/`.mo` catalog compilation (`fr`, `kri`, `xx`), and human review workflow |
| **[rtl_guide.md](rtl_guide.md)** | Logical CSS/Tailwind properties (`ps-*`, `pe-*`, `ms-*`, `me-*`, `start-*`, `end-*`) and `static/css/rtl.css` rules |
