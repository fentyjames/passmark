# School Fee Management — design

Date: 2026-11-10. Status: awaiting owner approval. Author: Claude, from a conversation with Fenty.

Lines marked **(my call)** were decided by the author, not the owner. Everything else is the
owner's request or a fact read from the code.

## 1. Intent

Schools in Sierra Leone that run PassMark need to bill and collect their own school fees:
per academic year, term and class, with a balance parents can follow. Today the finance app
only knows "one student owes for one paid online course" (`FeeAccount` = student + course).
Schools therefore keep fees in exercise books, and parents have no view of what is owed.

This is the first of three projects the owner raised. The other two, joined-up school
admission/enrolment and a fuller level model (pre-primary, SSS streams, tertiary years), get
their own designs later. This design must not block them.

## 2. Goals

1. A school can switch school fees on for itself. A school that leaves it off sees no new
   screens, nav entries or behaviour.
2. A school defines fee items (admission, tuition, examination, any extra charge) and prices
   them per academic year, term and class level, with per-class and per-student exceptions.
3. Each student has one fee balance per term. Full payments, part payments and instalments
   reduce it. Discounts and scholarships reduce it. The outstanding balance is always visible.
4. Every payment is verified by a second person before it counts, and a numbered PDF receipt
   is issued on verification.
5. A parent with an approved guardian link sees, for each child: charges, payments, receipts
   and balance, and can report a payment for the school to verify.
6. School administrators get reports and exports: collection per term and class, outstanding
   balances, payments day book, fee-item breakdown, scholarships and discounts.
7. A school may hold back term report cards from students and parents while fees are unpaid.
   Nothing else is ever held back.
8. School fees stay separate from paid-course payments: separate screens, reports, receipt
   numbers and permissions.
9. Each school sees only its own fee data.
10. Sierra Leonean Leone (SLE) by default; the school can choose another currency.

## 3. Non-goals

- No online payment gateway (Orange Money, Afrimoney, cards). Money is collected outside the
  system; staff or parents record it with a reference and a second person verifies it
  **(my call**: the hub often has no internet, and this is how course payments already work).
- No general ledger, payroll, expenses or budgeting. This is fees receivable only.
- No currency conversion on the ledger. `ExchangeRate` stays display-only.
- No changes to the admission/enrolment flow or the level model (later projects).
- No holding back of lessons, exam practice, quizzes or transcripts for unpaid school fees.
- No SMS fee reminders in this project; in-app notices only **(my call)**. The SMS queue
  exists, so it can be added later without redesign.

## 4. Anti-goals

- Any course-finance screen, report, export or total changing because school accounts exist.
- A school's staff seeing another school's balances, payments or student names.
- A balance stored anywhere. It is always summed from `LedgerEntry`.
- A child locked out of learning because a parent owes money.
- A second, parallel payment/receipt/ledger implementation.

## 5. What exists and is reused (from the code audit)

| Need | Existing piece | Reuse |
|---|---|---|
| Money record | `finance.LedgerEntry` (insert-only), `services._post/_reverse`, `account_totals`, `payment_status` | As is. |
| Payments | `Payment`, `record_payment` (pending, duplicate check, overpayment check, `client_id` idempotency), `verify_payment` (separate verifier), `reject_payment`, `reverse_payment` | As is. |
| Receipts | `Receipt` (immutable), `issue_receipt`, `pdf.receipt_pdf`, `next_number` (gap-free) | Reuse; school receipts get their own number series and wording. |
| Refunds | `Refund`, request / decide / complete | As is. |
| Reductions | `Discount`, `Scholarship`, `ScholarshipAward`, `apply_discount`, `apply_award` | Reuse the models; both are course-coupled today and need a school mode (§7.5). |
| Instalments | `instalment_schedule(account)` reads `CourseFinancePolicy` | Generalise the policy lookup (§7.4). |
| Invoices, reminders | `Invoice`, `issue_invoice`, `send_reminder` | As is, with school wording. |
| Audit | `FinanceAuditEvent` (immutable), `services.audit` | As is. |
| Evidence files | `FINANCE_PRIVATE_ROOT`, upload scanning | As is. |
| Exports | `utils/xlsx_export.py`, CSV, PDF helpers, `fmt` query param | As is. |
| Academic structure | `curriculum.AcademicYear`, `AcademicTerm` (3 terms), `GradeLevel`, `ClassArm`, `ClassArmStudent` | Fee schedules and bills hang off these. |
| Parents | `accounts.GuardianLink` (approved, re-checked on every call), `/parent/` dashboard | Parent fee view uses the same check. |
| Currency | `finance/currency.py` (SLL input stored ÷1,000 as SLE) | Fee amounts go through it. |
| Report cards | `curriculum.views.download_term_report_card` | Gains the fee hold (§7.7). |

Facts that shape the design:

- `FeeAccount` is used only inside `apps/finance` (24 query sites). Pinning course code to
  course accounts is therefore a contained change.
- `FeeAccount.course` and `.enrollment` are already nullable, and `profile.account_detail`
  already guards `course_id`. Three places in `services.py` call `get_policy(account.course)`
  and would break on a school account.
- Finance write capabilities today need role `admin` or above plus a `FinanceStaff` grant
  that only a superadmin can give. A school cannot appoint its own bursar.
- `download_term_report_card` lets **any** admin download **any** student's report card (no
  organisation check), and treats any same-organisation `teacher`/`is_staff` user as the
  student's teacher. This is an existing isolation gap, fixed here because the function is
  being changed anyway.

## 6. Shape of the solution

A new app, `apps/schoolfees`, owns everything school-specific: settings, fee items, fee
schedules, billing, the report-card hold, parent views and school reports. It posts money
only through `apps/finance/services.py`, so the ledger rules stay in one place.

`apps/finance` changes as little as possible:

- `FeeAccount` gains `kind` (`course` default, `school`), `academic_term` and `class_arm`
  (both nullable FKs, `SET_NULL`), and a `term_label` snapshot. A partial unique constraint
  allows one open school account per student and term.
- Every existing course-finance queryset is pinned to `kind='course'`.
- Policy lookup becomes `policy_for(account)`, which returns the course policy or the
  school's settings.

## 7. Parts

### 7.1 Switching it on

- Platform switch: `runtime_config` section `courses` gains `school_fees` (default on)
  **(my call)**, so the owner can turn the whole feature off.
- Per school: `SchoolFeeSettings` (one row per organisation): `enabled`, `currency`
  (default `SLE`), `instalment_count`, `instalment_interval_days`, `first_due_days`,
  `hold_report_cards` (default off), `hold_threshold` (amount below which nothing is held,
  default 0), `refund_window_days`, receipt footer text.
- Only real institutions can enable it: never a teacher's personal workspace
  (`institution_type='independent'`) and never an org-less user.
- Changing `currency` affects terms billed afterwards only. A billed term keeps its currency.

### 7.2 Fee structure

- `FeeItem` (per organisation): name, category (`admission`, `tuition`, `examination`,
  `other`), `is_optional`, `new_students_only` (admission fees), active flag.
- `FeeScheduleLine`: organisation, academic term, fee item, amount, and a target: all
  classes, one `GradeLevel`, or one `ClassArm`. The most specific line for an item wins
  (class arm, then grade level, then all).
- A schedule for a term is `draft` until published. Once any student is billed from it, its
  lines are frozen; later changes are new lines or per-student adjustments **(my call)**,
  so a posted charge always matches the line it came from.
- "Copy from last term / last year" to save typing.

### 7.3 Billing a term

- "Bill this term" (one class or the whole school): for every `ClassArmStudent` with status
  `enrolled` or `repeated` in a class of that term's academic year, open the student's
  school account for the term and post one `CHARGE` per applicable fee line.
- Idempotent: a `SchoolFeeCharge` row (account, schedule line, ledger entry) with a unique
  constraint on (account, schedule line) means re-running never double-charges.
- A child accepted into a class after the term was billed is billed automatically at
  placement (`class_enrolment.place_in_class`) **(my call)**; the re-run covers any miss.
- `new_students_only` lines apply to a student with no earlier school account in that school.
- Optional items are not billed in bulk; staff add them per student.
- Per student: add a one-off charge, waive part of a charge (adjustment, reason required),
  cancel the term's account when a child leaves (existing `cancel_account`, without the
  enrolment side-effects).
- A student who is promoted, repeats or transfers keeps earlier terms' accounts and balances.

### 7.4 Paying

- Staff record a payment against a term account; a second person verifies; the receipt is
  issued. All of this is the existing code path.
- Part payments need nothing new: the balance is the ledger sum.
- Instalments: `instalment_schedule` reads the school's settings via `policy_for(account)`.
  Due dates run from the term's start date, not the account's opening date **(my call)**.
- A payment is always against one term's account. Paying arrears from an earlier term means
  recording against that term **(my call**: no automatic spreading across terms; the screen
  shows the oldest unpaid term first).
- School receipts: number series `SFR-<school code>-<year>-<n>`, gap-free per school
  **(my call**: a bursar's receipt book should have no holes caused by other schools). The
  PDF shows school name, student, class, term, fee items, amount, and balance after.

### 7.5 Discounts and scholarships

- `Discount` and `Scholarship` gain `applies_to` (`course` default, `school`). School rows
  ignore the `courses` list and can target a fee category (for example "50% of tuition",
  "sibling discount") or the whole term bill.
- `ScholarshipAward` gains a nullable `academic_year`; a school award covers a student for a
  year and is applied to each term account when that account is billed.
- Existing course discount/scholarship behaviour and screens are untouched; school rows never
  appear there and course rows never appear on school screens.
- Scholarship funding is never cash (existing rule).

### 7.6 Who may do what

- New module `schoolfees/permissions.py`; the existing `finance/permissions.py` stays the
  authority for course finance.
- The school's administrator (`role='admin'` in that organisation) may: switch the module
  on, edit settings and the fee structure, and appoint fee staff.
- Fee staff (a "bursar"): a `SchoolFeeStaff` grant given by the school administrator to a
  `teacher`- or `admin`-role user of the same school, with flags for record payments, verify
  payments, bill, adjust, refunds, discounts/scholarships, reports/export **(my call**: a
  school must be able to appoint its own bursar without a superadmin, and a bursar should
  not need full admin rights).
- Platform staff (superadmin, org-less admin) can see and act for any school. Auditors get
  read and export only.
- Never: recording and verifying the same payment by one person (existing setting), acting
  on your own child's or your own account, or reaching a school account of another
  organisation (404).
- Suspended organisations' admins are refused, as elsewhere.

### 7.7 Report-card hold

- Off by default, per school.
- When on: a student, or their guardian, asking for a term's report card is refused if the
  student's school accounts **in that school, for that term or any earlier term**, have a
  combined outstanding balance above `hold_threshold`. The refusal says how much is owed and
  where to see it. Staff downloads are never held.
- A school administrator can release one student's card for one term (reason required,
  audited), for hardship cases.
- Unverified (pending) payments do not lift the hold; verification does, immediately.
- Transcripts are not held **(my call)**.
- Same change fixes the organisation gap in the report-card permission check (§5).

### 7.8 Parents and students

- Parent dashboard gains a "Fees" section per linked child: terms, items charged, payments
  with status, receipts to download, balance, next instalment due, and whether a report card
  is being held.
- A parent can report a payment (amount, method, reference, optional photo of the slip). It
  is a pending payment with source "reported by guardian"; staff verify it.
- A parent can download a statement PDF per child.
- Access is re-checked against an approved `GuardianLink` on every request. A parent never
  sees another child, staff-only fields, or anything from a school that has the module off.
- Students see the same view of their own fees, in a "School fees" area separate from course
  payments on `/my/finance/`.
- In-app notices to the student and linked guardians: term billed, payment verified, payment
  rejected (with reason), instalment overdue.

### 7.9 Reports and exports

For a chosen term (or year), filterable by class level and class:

- Collection summary: billed, discounts, scholarships, collected, outstanding, per class.
- Outstanding list: students with a balance, oldest term first.
- Payments day book: every verified payment in a date range, by method.
- Fee-item breakdown: billed per item.
- Scholarships and discounts given.
- Per-student statement.

Each as on-screen table, CSV, Excel and PDF (`?fmt=`), each export audited. Totals are never
summed across currencies. All queries are constant in the number of students (grouped sums,
no query per row).

### 7.10 Screens

- `/school-fees/` (staff): overview, fee structure, billing, payments (record/verify),
  students, discounts and scholarships, reports, settings and fee staff.
- `/parent/` gains the Fees section; `/my/finance/` gains the School fees tab.
- Sidebar entry appears only when the user's school has the module on and the user has a
  capability.
- Server-rendered templates with Alpine and `Auth.apiFetch`, design tokens, `.al-btn`,
  `.al-field`, `AlDialog`, i18n in all four languages, RTL-safe, 44px targets, phone table
  cards, as in the rest of the app.
- API under `/api/v1/school-fees/`.

### 7.11 Offline

- Recording a payment without a file goes through the outbox (`Auth.apiFetchQueued`); the
  existing `client_id` makes the replay safe.
- Verification, billing, refunds and settings are online-only, like other admin actions.
- Payment reports with a photo use the upload path (scanned, not queued).

## 8. Constraints

- Follow `CLAUDE.md` §0 "Course finance": insert-only ledger and receipts, no stored
  balances, no conversion, evidence under `FINANCE_PRIVATE_ROOT`, export param `fmt`.
- Development and CI run on SQLite with LocMem; UUID primary keys.
- Migrations are additive: existing `FeeAccount` rows become `kind='course'` by default.
  No data migration of money.
- Existing finance tests (`tests/test_finance.py`, `tests/test_leone_redenomination_fx.py`)
  pass unchanged.
- New strings wrapped for translation; Tailwind rebuild steps followed if utilities change.

## 9. Left to the builder

- Exact model field names, serializer shapes and URL names.
- Screen layout within the app's design system.
- How the work is cut into pull requests, provided each one leaves `main` working and course
  finance unchanged. A sensible order: (1) finance groundwork and isolation tests,
  (2) settings, permissions, fee structure, (3) billing, (4) payments, receipts and staff
  screens, (5) discounts and scholarships, (6) parent and student views, (7) report-card
  hold, (8) reports and exports, (9) docs and `CLAUDE.md` §0 entry.

## 10. Success checks

- With no school opted in, every existing finance test passes and no finance endpoint
  returns a different payload.
- A course-finance report never includes a school account, and the reverse.
- Staff of school A get 404 for any school B fee object.
- Billing a term twice produces the same ledger.
- A payment recorded by a bursar does nothing to the balance until someone else verifies it.
- A parent with an approved link sees the child's balance; after the link is revoked, the
  next request is refused.
- With the hold on and a balance owed, the student and parent cannot download that term's
  report card, the class teacher can, and lessons still open.
