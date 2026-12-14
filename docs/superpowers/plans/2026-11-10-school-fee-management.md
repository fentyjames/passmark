# School Fee Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a school switch on its own fee system (fee structure per term and class, billing, verified payments with receipts, discounts and scholarships, parent view, reports, optional report-card hold) without changing course finance.

**Architecture:** A new app `apps/schoolfees` owns settings, fee structure, billing, reductions, the hold, parent/student views and reports. It moves money only through `apps/finance/services.py`, so there is one insert-only ledger, one payment-verification path and one receipt mechanism. `finance.FeeAccount` gains a `kind` (`course`/`school`); every existing finance query is pinned to `course`.

**Tech Stack:** Django 5 + DRF, SQLite in dev/CI, Django templates + Alpine + `Auth.apiFetch`, reportlab PDFs, `utils/xlsx_export.py`, pytest.

**Spec:** `docs/superpowers/specs/2026-11-10-school-fee-management-design.md` (read it first; section numbers below, such as §7.3, refer to it). Also read `CLAUDE.md` §0 "Course finance" and `docs/finance.md`.

## Global Constraints

- Branch `feat/school-fees` off `main` (not `labs-slice-b`, not `feat/certificate-branding`). One PR per task group named in each task's commit step; each PR leaves course finance unchanged.
- `LedgerEntry`, `Receipt`, `FinanceAuditEvent` are insert-only. No balance is stored anywhere; always sum the ledger.
- No currency conversion. Fee amounts pass through `apps/finance/currency.py` (SLL input stored ÷1,000 as SLE). Default currency `SLE`.
- A school account is reachable only by its own organisation, platform staff (superadmin or org-less admin) or an org-scoped auditor. Out of scope → 404.
- Never accept `organization`, `role`, `kind`, `status` or `source` from a request body for an org user.
- Migrations additive; existing `FeeAccount` rows become `kind='course'`. `makemigrations --check` clean. Use the next free migration number in each app.
- `tests/test_finance.py` and `tests/test_leone_redenomination_fx.py` pass unchanged after every task.
- Export query param is `fmt` (`csv|xlsx|pdf`), never `format`. Evidence files under `FINANCE_PRIVATE_ROOT`.
- UI: `--t-*` tokens, `.al-btn`, `.al-field`, `AlDialog` (`AlDialog.apiError` for failed saves), `.al-col-lo`, `.al-table-cards`, no `x-init="init()"`, all strings wrapped for i18n, logical (RTL-safe) utilities. If Tailwind utilities change: `npm run build:css`, bump `?v=` in `base.html` and `accounts/auth_base.html`, commit the CSS.
- Tests build objects inline in the style of `tests/test_finance.py` (`_user(email, role, org)`, `Organization.objects.create(name=…, slug=…)`), use the `_private_root` fixture pattern, and run with `venv/Scripts/python.exe -m pytest`.
- Commits: Conventional Commits with scope `schoolfees` or `finance`, ending with `Co-Authored-By: Claude <noreply@anthropic.com>`.

## Review Focus

1. A child moved to another class in the same year after billing: one account per term, no second set of charges. (Task 4)
2. A term whose schedule yields no applicable lines, or a zero-amount line: billing completes and posts nothing rather than failing on the ledger's zero-entry rule. (Task 4)
3. A parent with children in two schools, one with the module off: sees only the enabled school's fees, no error, no hint the other exists. (Task 8)
4. The school changes currency after a term is billed, or types an amount in SLL: the billed term keeps its currency, a late joiner to that term is billed in the schedule's currency, and SLL is stored as SLE. (Tasks 2, 3, 4)
5. A school with no `code`, or a student later anonymised: receipts, statements and reports still render from snapshots. (Tasks 1, 10)

---

## File structure

```
apps/finance/models.py        modify  FeeAccount.kind/academic_term/class_arm/term_label; Payment.SOURCE_GUARDIAN;
                                      Discount/Scholarship.applies_to + fee_category
apps/finance/services.py      modify  policy_for, schedule_start, receipt_prefix, post_charge, post_reduction
apps/finance/permissions.py   modify  scope_accounts pins kind
apps/finance/{views,reports,profile}.py  modify  pin kind='course' / applies_to='course'
apps/finance/pdf.py           modify  school receipt wording
apps/schoolfees/              create
  models.py        SchoolFeeSettings, SchoolFeeStaff, FeeItem, FeeSchedule, FeeScheduleLine,
                   SchoolFeeCharge, SchoolFeeWaiver, SchoolAwardGrant, SchoolOverdueNotice,
                   ReportCardRelease
  permissions.py   module_enabled, capabilities_for, org_for_request, SchoolFeeCapability
  policy.py        policy_for_account (school settings -> finance Policy)
  structure.py     lines_for, is_frozen, publish, copy_schedule
  billing.py       open_term_account, bill_student, bill_term, bill_on_placement, add_charge, waive, close_account
  reductions.py    base_for, apply_discount, grant_award, revoke_grant, apply_standing
  access.py        guardian_child_or_404, own_or_child (conflict-of-interest check)
  hold.py          report_card_hold, release
  notify.py        billed, payment_verified, payment_rejected, overdue
  reports.py       collection_summary, outstanding, daybook, item_breakdown, reductions, statement
  serializers.py, views.py, urls.py, tasks.py, admin.py, apps.py
templates/schoolfees/         create  _base.html, overview, structure, billing, payments, students,
                                      student, reductions, reports, settings
static/js/schoolfees/         create  one file per page
templates/dashboard (parent) + templates/finance/my_finance.html   modify  Fees section / School fees tab
apps/curriculum/views.py      modify  report-card permission fix + hold
apps/curriculum/class_enrolment.py  modify  bill_on_placement hook
apps/core/runtime_config.py   modify  courses.school_fees
tests/test_schoolfees_*.py    create  one file per task
docs/school_fees.md           create
```

---

### Task 1: Finance groundwork (PR 1)

**Files:**
- Modify: `apps/finance/models.py`, `apps/finance/services.py`, `apps/finance/permissions.py`, `apps/finance/views.py`, `apps/finance/reports.py`, `apps/finance/profile.py`, `apps/finance/pdf.py`
- Create: `apps/finance/migrations/00NN_feeaccount_kind.py`
- Test: `tests/test_schoolfees_finance_groundwork.py`

**Interfaces — Produces:**
- `FeeAccount.KIND_COURSE = 'course'`, `FeeAccount.KIND_SCHOOL = 'school'`; fields `kind` (default course, indexed), `academic_term` (FK `curriculum.AcademicTerm`, `SET_NULL`, null, `related_name='fee_accounts'`), `class_arm` (FK `curriculum.ClassArm`, `SET_NULL`, null, `related_name='+'`), `term_label` (CharField 160, blank).
- Constraint `finance_one_open_school_account_per_term`: unique `(student, academic_term)` where `status='open'` and `kind='school'`.
- `Payment.SOURCE_GUARDIAN = 'guardian_report'` (label "Reported by parent / guardian").
- `services.policy_for(account) -> Policy`: course account → `get_policy(account.course)`; school account → `apps.schoolfees.policy.policy_for_account(account)` (lazy import; until Task 2 exists return `DEFAULT_POLICY`).
- `services.schedule_start(account) -> date`: school account with a term → `academic_term.start_date`; otherwise local date of `opened_at`.
- `services.receipt_prefix(account) -> str`: course → `'RCT'`; school → `'SFR-' + (organization.code or str(organization_id)[:6]).upper()`; school with no organisation → `'SFR'`.
- `services.post_charge(account, amount, actor, memo) -> LedgerEntry` and `services.post_reduction(account, entry_type, amount, actor, memo, **links) -> LedgerEntry` (`entry_type` ∈ discount/scholarship; amount positive, capped at `_reducible(account)`, `FinanceError(code='nothing_to_reduce')` if the cap is zero). Both refuse a non-open account (`account_closed`) and a non-positive amount (`amount_invalid`).
- `permissions.scope_accounts(queryset, user, prefix='', kind=FeeAccount.KIND_COURSE)`: adds `<prefix>kind=kind`.

- [x] **Step 1: Write failing tests** in `tests/test_schoolfees_finance_groundwork.py`. Helper `_school_account(org, student, term)` creates a `FeeAccount(kind='school', course=None, academic_term=term, currency='SLE', list_price=0, …)` directly.

```python
def test_existing_rows_default_to_course(account):            # a normal paid-course account
    assert account.kind == FeeAccount.KIND_COURSE

def test_one_open_school_account_per_student_and_term(org, student, term):
    _school_account(org, student, term)
    with pytest.raises(IntegrityError), transaction.atomic():
        _school_account(org, student, term)

def test_course_finance_never_lists_school_accounts(bursar, org, student, term):
    acct = _school_account(org, student, term)
    services.post_charge(acct, D('500'), bursar, 'Tuition')
    c = _client(bursar)
    ids = [r['id'] for r in c.get('/api/v1/finance/accounts/').data['results']]
    assert str(acct.pk) not in ids
    assert c.get(f'/api/v1/finance/accounts/{acct.pk}/').status_code == 404
    assert reports.summary(bursar, reports.Filters())  == <same dict as before the school account existed>
    assert all(a['id'] != str(acct.pk) for a in student_profile(student)['accounts'])
    assert acct.pk not in {a.pk for a in reports.filtered_accounts(bursar, reports.Filters())[0]}

def test_instalments_and_access_work_without_a_course(org, student, term, bursar):
    acct = _school_account(org, student, term); services.post_charge(acct, D('300'), bursar, 'Tuition')
    rows = services.instalment_schedule(acct)
    assert sum(r['amount'] for r in rows) == D('300.00')
    assert rows[0]['due_date'] >= term.start_date
    assert services.access_requirement_met(acct) is True

def test_school_receipt_series_is_per_school(two schools with codes 'FTC' and 'BOI', verified payments):
    assert r1.number == f'SFR-FTC-{year}-000001' and r2.number == f'SFR-BOI-{year}-000001'
    assert r1.snapshot['kind'] == 'school' and r1.snapshot['term_label']

def test_school_receipt_prefix_without_code(org without code):
    assert services.receipt_prefix(acct).startswith('SFR-') and len(services.receipt_prefix(acct)) == 10

def test_course_receipts_still_use_rct(verified course payment):
    assert receipt.number.startswith('RCT-')

def test_course_audit_log_excludes_school_events(bursar, school payment verified):
    actions = {e['object_id'] for e in _client(bursar).get('/api/v1/finance/audit/').data['results']}
    assert str(payment.pk) not in actions and str(acct.pk) not in actions

def test_course_finance_reports_unchanged_by_school_rows():
    # exceptions(), ledger_integrity(), export_outstanding/payments/transactions/refunds,
    # reconcile_statement candidates: none contains the school account or its payment

def test_school_receipt_lists_fee_items(): r.snapshot['items'] == [{'memo': 'Tuition', 'amount': '500.00'}]

def test_post_reduction_is_capped_and_refuses_zero(acct with 100 charged):
    assert services.post_reduction(acct, 'discount', D('250'), bursar, 'x').amount == D('-100.00')
    with pytest.raises(services.FinanceError): services.post_reduction(acct, 'discount', D('10'), bursar, 'x')
```

- [x] **Step 2: Run** `venv/Scripts/python.exe -m pytest tests/test_schoolfees_finance_groundwork.py -q` — expect failures (missing fields/functions).
- [x] **Step 3: Implement.** Add the fields, constraint and migration. Replace every `get_policy(account.course)` / `get_policy(payment.account.course)` in `services.py` (`instalment_schedule`, `access_requirement_met`, `apply_discount`, `apply_award`, **`request_refund`** — the refund window must come from the school's `refund_window_days`) with `policy_for(account)`; `instalment_schedule` starts from `schedule_start(account)`. `policy_for` decides with `django.apps.apps.is_installed('apps.schoolfees')`, not by catching `ImportError` (which would hide a real import bug). `issue_receipt` uses `next_number(receipt_prefix(account))` and adds `kind`, `term_label`, `class_name` and, for a school account, `items` (the live `CHARGE` entries' memo and amount, so the PDF lists fee items as spec §7.4 requires) to the snapshot. Add `FinanceAuditEvent.domain` (`course` default | `school`, indexed, additive); `services.audit` sets it from the object's account kind (`obj.kind`, `obj.account.kind`, or an explicit `domain=` argument for schoolfees-only objects), and `FinanceAuditViewSet` filters `domain='course'` — otherwise every school payment/verification/refund event shows in the course-finance audit log. `pdf.receipt_pdf` titles a `kind == 'school'` snapshot "School fee receipt" and prints class and term instead of course. Pin `kind='course'` at every `FeeAccount` query in `views.py`, `reports.py`, `profile.py` that does not already go through `scope_accounts` (grep `FeeAccount.objects` and `fee_accounts`; `MyFinanceViewSet` lookups and `student_profile` are the ones outside it). `sync_enrollment_access` already returns early when `course is None`; leave it.
- [x] **Step 4: Run** the new file plus `tests/test_finance.py tests/test_leone_redenomination_fx.py` and `manage.py makemigrations --check --dry-run` — all pass, no pending migrations.
- [x] **Step 5: Commit** `feat(finance): fee account kinds and school-safe ledger helpers`.

---

### Task 2: App, settings, permissions, fee staff (PR 2)

**Files:**
- Create: `apps/schoolfees/{__init__,apps,models,permissions,policy,serializers,views,urls,admin}.py`, `apps/schoolfees/migrations/0001_initial.py`
- Modify: `config/settings/base.py` (INSTALLED_APPS), `config/urls.py` (`path('api/v1/school-fees/', include('apps.schoolfees.urls'))`), `apps/core/runtime_config.py`
- Test: `tests/test_schoolfees_settings_permissions.py`

**Interfaces — Produces:**
- `SchoolFeeSettings`: `organization` (OneToOne), `enabled` (False), `currency` ('SLE'), `instalment_count` (1, 1–12), `instalment_interval_days` (30), `first_due_days` (14), `hold_report_cards` (False), `hold_threshold` (Decimal 0), `refund_window_days` (14), `receipt_footer` (CharField 255), `admission_fees_from_term` (FK `curriculum.AcademicTerm`, null, `SET_NULL`, `related_name='+'`; must be a term of this school, else 400 `term_not_in_school`), `updated_by`, `updated_at`. Table `schoolfees_settings`.
- `SchoolFeeStaff`: `user` (OneToOne), `organization` FK, `is_active`, flags `CAPABILITY_FIELDS = ['can_view','can_export','can_bill','can_record_payments','can_verify_payments','can_adjust','can_refund','can_manage_reductions']`, `granted_by`. Table `schoolfees_staff`.
- `permissions.ALL_CAPS = CAPABILITY_FIELDS + ['can_configure','can_manage_staff']`.
- `permissions.module_enabled(org) -> bool`: `runtime_config.courses()['school_fees']` and org active and `institution_type != 'independent'` and settings row `enabled`.
- `permissions.capabilities_for(user, org) -> frozenset[str]` (reuse `apps.accounts.permissions.organization_suspended` and `is_platform_staff`; do not re-implement them):
  - inactive/locked user or suspended org → empty;
  - superadmin, or `admin` with no organisation → `ALL_CAPS`;
  - `admin` whose organisation is `org` → `ALL_CAPS`;
  - `auditor` with no organisation or organisation `org` → `{can_view, can_export}`;
  - `teacher`/`admin` of `org` with an active `SchoolFeeStaff` row for `org` → its flags;
  - everyone else → empty.
- `permissions.org_for_request(request) -> Organization`: org users get their own organisation (any `organization` parameter is ignored); platform staff must pass `?organization=<uuid>` (400 `organization_required` without it, 404 if unknown).
- `permissions.SchoolFeeCapability`: DRF permission; the view sets `required_caps = {action: cap}` (default `can_view`); every cap except `can_configure`/`can_manage_staff` also requires `module_enabled(org)` (403 `school_fees_off`).
- `policy.policy_for_account(account) -> finance.services.Policy` built from the organisation's settings: `access_rule='open'`, instalment fields and `refund_window_days` from settings, `allow_discount_with_scholarship=True`, `scholarship_basis='after_discount'`.
- `runtime_config`: `_course_defaults()` gains `'school_fees': True`; section field `school_fees: _boolean`.
- API: `GET/PUT /api/v1/school-fees/settings/` (`can_configure`), `GET/POST /api/v1/school-fees/staff/`, `PATCH/DELETE /api/v1/school-fees/staff/<id>/` (`can_manage_staff`), `GET /api/v1/school-fees/me/` → `{enabled, capabilities: [...], currency}` for the caller (any signed-in user; all-false outside a school).
- Audit through `finance.services.audit(actor, action, obj, before, after, organization=org)` with actions `SCHOOL_FEES_SETTINGS`, `SCHOOL_FEE_STAFF_GRANT`, `SCHOOL_FEE_STAFF_REVOKE`.

- [x] **Step 1: Write failing tests**
...
- [x] **Step 2: Run** `pytest tests/test_schoolfees_settings_permissions.py -q` — fails.
- [x] **Step 3: Implement** the models, migration, permissions, policy, the three endpoints and the runtime-config field. Currency validation: reuse the normaliser the course serializer uses in `apps/finance/currency.py`. Register read-only admin classes.
- [x] **Step 4: Run** the new file, Task 1's file, `tests/test_course_policy_config.py`, `tests/test_platform_config.py` — pass.
- [x] **Step 5: Commit** `feat(schoolfees): per-school settings, capabilities and fee staff`.

---

### Task 3: Fee structure (PR 2)

**Files:**
- Modify: `apps/schoolfees/{models,serializers,views,urls}.py`; Create: `apps/schoolfees/structure.py`, migration
- Test: `tests/test_schoolfees_structure.py`

**Interfaces — Produces:**
- `FeeItem`: `organization`, `name` (120), `category` ∈ `admission|tuition|examination|other`, `is_optional`, `new_students_only`, `is_active`. Unique `(organization, name)`.
- `FeeSchedule`: `organization`, `academic_term` (FK, `PROTECT` — a billed term must not vanish with its schedule; the curriculum year/term delete paths must turn `ProtectedError` into a readable 409, add that to this task), `currency` (copied from settings when the schedule is created; editable only while draft and not frozen), `status` ∈ `draft|published`, `published_at`, `published_by`, `billed_at` (null). Unique `(organization, academic_term)`. Line amounts are in the schedule's currency, never in "whatever the settings say today".
- `FeeScheduleLine`: `schedule`, `fee_item`, `amount` (money, > 0), `grade_level` (FK null), `class_arm` (FK null). Check constraint: not both targets set. One line per `(schedule, fee_item, target)`, enforced in the serializer (NULLs defeat a DB unique).
- `structure.lines_for(schedule, arm) -> list[FeeScheduleLine]`: for each fee item, the most specific line (class arm, else the arm's grade level, else the all-classes line); inactive items excluded.
- `structure.is_frozen(schedule) -> bool` (a `SchoolFeeCharge` references one of its lines; the model arrives in Task 4, so until then return `schedule.billed_at is not None`).
- `structure.publish(schedule, actor)`; `structure.copy_schedule(source_term, target_term, actor) -> FeeSchedule` (draft; 409 `schedule_exists` if the target already has one).
- API (`can_configure` to write, `can_view` to read): `fee-items/` CRUD; `schedules/?term=`; `schedules/<id>/lines/` CRUD; `schedules/<id>/publish/`; `schedules/copy/` `{source_term, target_term}`.

- [x] **Step 1: Write failing tests**
...
- [x] **Step 2: Run** — fails. **Step 3: Implement.** **Step 4: Run** the new file — passes.
- [x] **Step 5: Commit** `feat(schoolfees): fee items and per-term fee schedules`.

---

### Task 4: Billing (PR 3) - COMPLETED

**Files:**
- Create: `apps/schoolfees/billing.py`; Modify: `apps/schoolfees/{models,views,urls,serializers}.py`, `apps/curriculum/class_enrolment.py`, migration
- Test: `tests/test_schoolfees_billing.py`

**Interfaces:**
- Consumes: `finance.services.post_charge`, `post_adjustment(account, amount, actor, reason)`, `cancel_account(account, actor, reason, credit_amount=None, drop_enrollment=False)`; `structure.lines_for`.
- Produces:
  - `SchoolFeeCharge`: `account` (FK `finance.FeeAccount`, PROTECT), `line` (FK null, PROTECT), `fee_item` (PROTECT), `entry` (OneToOne `finance.LedgerEntry`, PROTECT), `amount`, `created_by`, `created_at`. Unique **`(account, fee_item)`** where line is not null — keyed on the item, not the line: a child moved from `JSS1 A` (arm line 175) to `JSS1 B` (grade line 150) resolves to a *different* line for the same item, and an `(account, line)` key would charge tuition twice. Insert-only (subclass `finance.models.ImmutableModel`).
  - `billing.open_term_account(student, term, arm, actor) -> FeeAccount`: get-or-create the open school account for `(student, term)` (catch the partial-unique `IntegrityError` from a concurrent run and re-fetch); `organization=arm.organization`, `currency` from the term's `FeeSchedule.currency`, `list_price=0`, `course_title=term_label='School fees — <term.name> <year.name>'`, `class_arm=arm`, `student_email=student.display_identifier`. An existing account is returned unchanged (class and currency are not rewritten).
  - `billing.bill_student(student, term, arm, actor) -> list[SchoolFeeCharge]`: does nothing (returns `[]`) when the student has a **cancelled** school account for the term and no open one — closing a departed child's account must not be undone by the next bulk run if the roster row was left `enrolled`; staff reopen explicitly with `reopen=True`. Otherwise posts one charge per fee item from `lines_for` not already charged on the account; skips optional items; applies `new_students_only` lines only when `billing.is_new_student(student, org)` is true (below); then calls `reductions.apply_standing(account, actor)` if that module exists (wired in Task 7).
  - `billing.bill_term(term, actor, class_arm=None) -> {'students': int, 'charges': int, 'accounts_opened': int, 'skipped': [...]}`: every student with a `ClassArmStudent` status in `class_enrolment.IN_CLASS` in classes of `term.academic_year` (optionally one class), **deduplicated per student** — `place_in_class` does not retire the old row, so a moved child can be `enrolled` in two arms; bill against the most recently enrolled arm and report the duplicate in `skipped`; sets `schedule.billed_at` on first run. Errors: `schedule_not_published` (400), `school_fees_off` (403).
  - `billing.is_new_student(student, org) -> bool` (owner decision, 2026-11-10: "admission fees apply from term X"): `False` when `settings.admission_fees_from_term` is unset (no admission fee is ever billed automatically until the school picks the term; the billing preview says so). Otherwise the student is **returning** — not charged — if any of these holds: they have an earlier school account in `org` (any status, other than the account being billed); or they have a `ClassArmStudent` row in an arm of `org` (any status except `pending`/`rejected`) whose `enrolled_at` date is before `admission_fees_from_term.start_date`. Everyone else is new.
  - `billing.bill_on_placement(actor, arm, student) -> None`: for each term of `arm.academic_year` whose schedule has `billed_at` and whose `end_date >= today`, call `bill_student`. No-op when the module is off. Runs in a savepoint and never raises (log and continue).
  - `billing.add_charge(account, fee_item, amount, actor, reason) -> SchoolFeeCharge` (`line=None`; reason required).
  - `billing.waive(account, amount, actor, reason, fee_item=None) -> LedgerEntry` → `post_adjustment(account, -amount, …)` plus an insert-only `SchoolFeeWaiver(account, fee_item null, entry OneToOne, amount, created_by)` row in the same transaction; refuses more than the outstanding charge (or, with `fee_item`, more than that item's charges less earlier waivers on it). The ledger adjustment carries no item, so this row is the only place Task 5's per-charge `waived` figure and Task 7's per-category discount base can come from.
  - `billing.close_account(account, actor, reason) -> FeeAccount`.
  - API: `POST billing/run/` `{term, class_arm?}` (`can_bill`); `GET billing/preview/?term=&class_arm=` → per-class student count and amount without posting, plus `admission: {from_term, charged: [{student_id, name, class_name}]}` so the bursar sees exactly who will be charged an admission fee before pressing "Bill this term"; `POST accounts/<id>/charges/`, `/waive/`, `/close/` (`can_adjust`).
  - Audit actions `SCHOOL_TERM_BILLED` (counts), `SCHOOL_CHARGE_ADDED`, `SCHOOL_CHARGE_WAIVED`.

- [ ] **Step 1: Write failing tests**

```python
def test_bill_term_charges_each_enrolled_child_once(3 enrolled, 1 pending, 1 transferred):
    out = billing.bill_term(term, bursar); assert out['students'] == 3
    assert account_totals(acct)['course_price'] == D('175.00')        # tuition 150 + exam 25
def test_billing_twice_is_idempotent(): ledger entry count unchanged after a second bill_term
def test_admission_fee_only_for_new_students(): returning child (account last term) is not charged it
def test_admission_fee_not_billed_until_from_term_is_set(): setting unset -> no admission charge; preview flags it
def test_go_live_does_not_charge_existing_pupils_admission():
    # whole roster placed before from_term.start_date, no earlier accounts -> bill from_term: zero admission charges
def test_child_placed_after_from_term_start_pays_admission(): placed on/after the start date -> charged once
def test_pending_or_rejected_class_row_does_not_make_a_child_returning()
def test_preview_lists_admission_fee_payers()
def test_from_term_must_belong_to_the_school(): PUT settings with another school's term -> 400 'term_not_in_school'
def test_optional_items_are_not_bulk_billed()
def test_unpublished_schedule_refuses(): 400 'schedule_not_published'
def test_no_applicable_lines_posts_nothing_and_succeeds():           # Review Focus 2
    out = billing.bill_term(term_with_only_sss_lines, bursar, class_arm=jss_arm); assert out['charges'] == 0
def test_child_moved_class_same_year_is_not_billed_again():          # Review Focus 1
    place_in_class(admin, arm_b, child); assert child school accounts for term == 1 and charges unchanged
def test_move_between_arms_with_different_tuition_lines_charges_once():
    # arm A has an arm-specific tuition line (175), arm B falls back to the grade line (150)
    bill A; place_in_class(admin, arm_b, child); bill_term(term) again -> exactly one tuition charge (175)
def test_child_enrolled_in_two_arms_is_billed_once_and_reported()
def test_closed_account_is_not_rebilled_by_next_run(): close; bill_term -> no new account; 'skipped' names the child
def test_late_joiner_is_billed_on_placement(term already billed): place_in_class(...) -> account with charges
def test_placement_survives_a_billing_failure(monkeypatch bill_student to raise): place_in_class returns the row
def test_placement_does_nothing_when_module_off(): no FeeAccount(kind='school') created
def test_currency_change_does_not_touch_billed_term():               # Review Focus 4
    bill term 1 in SLE; settings.currency='USD'; create term 2 schedule; bill term 2 -> term1 account 'SLE', term2 account 'USD'
def test_late_joiner_after_currency_change_is_billed_in_the_schedules_currency():
    bill term 1 in SLE; settings.currency='USD'; place a new child -> term 1 account is 'SLE'
def test_add_charge_and_waive_need_a_reason_and_are_audited()
def test_waive_cannot_exceed_what_is_owed()
def test_close_account_keeps_class_and_course_enrolments()
def test_bill_run_endpoint_is_org_scoped(admin_b, term_a): POST billing/run {'term': term_a} -> 404
def test_concurrent_duplicate_charge_is_refused():   # second SchoolFeeCharge(account, line) -> IntegrityError, caught, no ledger row left
```

- [ ] **Step 2: Run** — fails.
- [ ] **Step 3: Implement.** In `place_in_class`, after `enrol_in_class_courses`, lazily import and call `billing.bill_on_placement(actor, arm, student)` only when `row.status in IN_CLASS`. Each charge posts the ledger entry and the `SchoolFeeCharge` row in one `transaction.atomic()` so a unique-constraint failure rolls the entry back.
- [ ] **Step 4: Run** the new file plus `tests/test_class_*.py tests/test_pin_signin_*.py tests/test_open_classes_*.py` — pass.
- [ ] **Step 5: Commit** `feat(schoolfees): term billing, per-student charges and late joiners`.

---

### Task 5: Accounts, payments, receipts, refunds API (PR 4) - COMPLETED

**Files:**
- Modify: `apps/schoolfees/{views,urls,serializers}.py`; Create: `apps/schoolfees/access.py`
- Test: `tests/test_schoolfees_payments.py`

**Interfaces:**
- Consumes: `finance.services.record_payment / verify_payment / reject_payment / reverse_payment / request_refund / decide_refund / complete_refund / issue_invoice`, `finance.profile.account_detail(account, include_staff_fields)`, `finance.pdf.receipt_pdf`.
- Produces:
  - `access.own_or_child(user, account) -> bool`: the user is the account's student or an approved guardian of that student.
  - `views.school_accounts(request) -> QuerySet[FeeAccount]`: `kind='school'`, `organization=org_for_request(request)`. Every staff endpoint starts from it.
  - Endpoints (all org-scoped, 404 outside):
    - `GET accounts/` filters `term`, `grade_level`, `class_arm`, `payment_status`, `q` (name or `display_identifier`); paginated; totals from one grouped ledger query (reuse `finance.reports.bulk_totals`).
    - `GET accounts/<id>/` → `account_detail` plus `charges: [{item, category, amount, waived}]` and `class_name`, `term_label`.
    - `GET students/<student_id>/` → all the student's school accounts in this school, oldest unpaid first.
    - `POST payments/` (`can_record_payments`), `POST payments/<id>/verify/`, `/reject/` (`can_verify_payments`), `/reverse/` (`can_adjust`), `GET payments/<id>/receipt/` (PDF), `GET payments/<id>/evidence/`, `GET payments/?status=pending`.
    - `POST refunds/`, `POST refunds/<id>/decide/`, `/complete/` (`can_refund`).
    - `POST accounts/<id>/invoice/` and `GET invoices/<id>/pdf/` (`can_record_payments`).
  - A staff member for whom `own_or_child(user, account)` is true gets 403 `own_account` on every write.

- [ ] **Step 1: Write failing tests**

```python
def test_part_payment_reduces_balance_only_after_second_person_verifies():
    record 60 of 175 by bursar -> outstanding still 175; bursar verify -> 400 'same_person'; checker verify -> 115
def test_receipt_issued_on_verification_with_school_series(): number startswith 'SFR-'; PDF bytes start b'%PDF'
def test_mobile_money_needs_a_reference(): 400 'reference_required'
def test_overpayment_refused_then_allowed_with_flag()
def test_other_school_gets_404_for_account_payment_receipt_evidence(admin_b)
def test_teacher_without_grant_gets_403()
def test_bursar_cannot_record_or_verify_for_own_child(): 403 'own_account'
def test_reversal_restores_balance_and_keeps_receipt()
def test_refund_flow_returns_credit_after_waiver()
def test_arrears_listed_oldest_term_first(): students/<id>/ returns term 1 before term 2
def test_account_list_query_count_is_constant(django_assert_max_num_queries): 5 vs 50 students, same count
def test_outbox_replay_with_same_client_id_returns_same_payment(): second POST -> 200, one Payment row
def test_school_payment_absent_from_course_payment_queue(): GET /api/v1/finance/payments/ excludes it
```

- [ ] **Step 2: Run** — fails. **Step 3: Implement** thin views that resolve the object from `school_accounts(request)` and delegate to the finance services; convert `FinanceError` the way `finance.views.FinanceViewMixin` does. **Step 4: Run** the new file + `tests/test_finance.py` — pass.
- [ ] **Step 5: Commit** `feat(schoolfees): school accounts, payments, receipts and refunds API`.

---

### Task 6: Staff screens (PR 4)

**Files:**
- Create: `templates/schoolfees/{_base,overview,structure,billing,payments,students,student,settings}.html`, `static/js/schoolfees/*.js`
- Modify: `config/urls.py` (page routes under `/school-fees/`), `templates/base.html` (sidebar entry), `apps/core/context_processors` (flag for the entry), `static/js/i18n.js` anchors, locale catalogs
- Test: `tests/test_schoolfees_pages.py`

**Interfaces — Produces:** pages `/school-fees/` (overview: billed, collected, outstanding, pending verifications for the current term), `/school-fees/structure/`, `/school-fees/billing/`, `/school-fees/payments/`, `/school-fees/students/`, `/school-fees/students/<uuid>/`, `/school-fees/settings/` (settings + fee staff). Context flag `school_fees_nav` (true when the user's school has the module on and the user has any capability, or the user is platform staff).

Decisions:
- Model the shells on `templates/finance/_base.html` and `_tabs.html`; data comes from the Task 2–5 API through `Auth.apiFetch`; buttons are shown from `GET /api/v1/school-fees/me/` capabilities, never from role checks in JS.
- Record-payment form uses `Auth.apiFetchQueued` when no evidence file is attached, with a generated `client_id`; with a file it uses `Auth.apiFetch` (upload tray).
- Billing page shows the preview table first; "Bill this term" is the one primary button and confirms through `AlDialog` with the student count and total.
- Destructive actions (reverse payment, close account, waive) use `AlDialog` with `danger: true` and a required reason field.
- Tables use `.al-table-cards` on phones and `.al-col-lo` for low-priority columns; money shown with `static/js/currency.js`.
- Platform staff get a school picker that sets `?organization=`.

- [x] **Step 1: Write failing tests**

```python
def test_pages_render_for_school_admin(): each route -> 200 and extends the shared chrome
def test_nav_entry_hidden_when_module_off(): '/school-fees/' not in the dashboard HTML
def test_nav_entry_hidden_for_teacher_without_grant_and_shown_with_grant()
def test_no_inline_init_double_call(): 'x-init="init()"' not in any templates/schoolfees file
def test_no_raw_fetch_or_window_auth_in_schoolfees_js(): neither 'window.Auth' nor ' fetch(' in static/js/schoolfees/*.js
def test_strings_are_wrapped(): i18n_coverage_verify-style scan of templates/schoolfees finds no bare text nodes
```

- [x] **Step 2: Run** — fails. **Step 3: Build the pages.** After adding strings run `manage.py al_makemessages` then `bootstrap_translations --compile-only`; rebuild Tailwind and bump `?v=` only if new utilities were introduced.
- [x] **Step 4: Run** the new file, `tests/test_pages.py tests/test_alpine_single_init.py tests/test_upload_progress.py tests/test_tailwind_build.py tests/test_self_hosted_vendor.py`; then open each page in a browser against a dev server as school admin, bursar and teacher-without-grant at phone and desktop widths, in light and dark themes and in Arabic.
- [x] **Step 5: Commit** `feat(schoolfees): staff screens for structure, billing and payments`.

---

### Task 7: Discounts and scholarships (PR 5)

**Files:**
- Modify: `apps/finance/models.py` (+ migration), `apps/finance/services.py`, `apps/finance/views.py`; Create: `apps/schoolfees/reductions.py`; Modify: `apps/schoolfees/{models,views,urls,serializers,billing}.py`, `templates/schoolfees/reductions.html`, `static/js/schoolfees/reductions.js`
- Test: `tests/test_schoolfees_reductions.py`

Refinement of spec §7.5: the year-long award is a `SchoolAwardGrant` in `schoolfees`; each term it produces one ordinary `finance.ScholarshipAward` (course null, account set) so award letters, budget and utilisation reuse the finance code. No `academic_year` column is added to `ScholarshipAward`. Behaviour is as the spec describes.

**Interfaces:**
- Consumes: `finance.services.post_reduction`, `discount_amount`, `scholarship_amount`, `scholarship_utilisation`, `next_number`, `revoke_award`.
- Produces:
  - `Discount.applies_to` and `Scholarship.applies_to` ∈ `course` (default) | `school`; both gain `fee_category` (blank = whole term bill, else one `FeeItem` category).
  - Finance pins: `DiscountViewSet`/`ScholarshipViewSet`/applications/awards querysets filter `applies_to='course'` (awards via `scholarship__applies_to` — `_award_scope` already admits `course__isnull=True` awards of the user's organisation, which is exactly what a school term award looks like); also pin `reports.export_scholarships`, `reports._committed`, `MyFinanceViewSet.scholarships` and `.apply`, `find_self_service_discount`, and the discount lookup in `FeeAccountViewSet.apply_discount`. `validate_discount` and `validate_scholarship_for` raise their existing "does not apply to this course" error for a `school` row.
  - `SchoolAwardGrant`: `scholarship`, `student`, `academic_year`, `organization`, `status` ∈ `active|revoked`, `awarded_by`, `revoked_by`, `revoke_reason`, timestamps. Unique `(scholarship, student, academic_year)` where active.
  - `reductions.base_for(account, category='') -> Decimal`: sum of the account's `SchoolFeeCharge` amounts (one category or all) minus the matching `SchoolFeeWaiver` amounts (item-less waivers count only towards the whole-bill base), excluding reversed entries.
  - `reductions.apply_discount(account, discount, actor, reason='') -> LedgerEntry`: checks active/dates/max uses/same organisation/`applies_to='school'`/not already applied/fixed-amount currency equals account currency, then `post_reduction`.
  - `reductions.grant_award(scholarship, student, academic_year, actor) -> SchoolAwardGrant`: enforces `max_awards` over active grants; applies to the student's already-billed open term accounts of that year.
  - `reductions.apply_standing(account, actor) -> list[LedgerEntry]`: for each active grant of the student for the account's year not yet applied to this account, create the term `ScholarshipAward` and post the scholarship entry. A grant that would exceed `budget_amount` is skipped and recorded as a `FinanceAuditEvent` `SCHOOL_AWARD_SKIPPED_BUDGET`.
  - `reductions.revoke_grant(grant, actor, reason)`: stops future terms; already-applied term awards stay unless staff revoke each one.
  - API (`can_manage_reductions`): `discounts/` CRUD, `scholarships/` CRUD, `accounts/<id>/apply-discount/`, `awards/` (list/create grants), `awards/<id>/revoke/`. Page `/school-fees/reductions/`.

- [x] **Step 1: Write failing tests**

```python
def test_tuition_only_discount_ignores_other_items(): 50% of tuition 150 with exam 25 -> discount 75.00
def test_whole_bill_fixed_discount_capped_at_bill()
def test_same_discount_cannot_be_applied_twice(): 'discount_duplicate'
def test_fixed_discount_in_other_currency_refused(): 'currency_mismatch'
def test_year_award_applies_to_each_term_when_billed(): bill T1, grant, bill T2 -> both have scholarship entries
def test_full_scholarship_makes_term_covered(): payment_status == 'covered'
def test_budget_exhausted_skips_and_audits_without_failing_billing()
def test_revoked_grant_stops_next_term_only()
def test_school_rows_never_appear_on_course_finance(): GET /api/v1/finance/discounts/, /scholarships/, /scholarship-awards/, the scholarships export and /finance/me/scholarships/?course= exclude them
def test_course_rows_never_appear_on_school_screens()
def test_school_discount_cannot_be_used_on_a_course_enrolment(): finance.apply_discount -> FinanceError
def test_other_school_discount_refused(discount of org_b on account of org_a): 404
def test_scholarship_is_never_cash(): totals['cash_collected'] unchanged after an award
```

- [x] **Step 2: Run** — fails. **Step 3: Implement**; wire `apply_standing` at the end of `billing.bill_student`. **Step 4: Run** the new file, Task 4's file, `tests/test_finance.py` — pass.
- [x] **Step 5: Commit** `feat(schoolfees): school discounts and year scholarships`.

---

### Task 8: Parent and student views, notices (PR 6)

**Files:**
- Create: `apps/schoolfees/notify.py`, `apps/schoolfees/tasks.py`; Modify: `apps/schoolfees/{access,views,urls,serializers,billing}.py`, the parent dashboard template rendered by `guardian_dashboard_view`, `templates/finance/my_finance.html`, `static/js/schoolfees/family.js`, `config/settings/local_server.py` (beat entry)
- Test: `tests/test_schoolfees_family.py`

**Interfaces:**
- Consumes: `accounts.GuardianLink` (approved), `finance.profile.account_detail(account, include_staff_fields=False)`, `finance.services.record_payment(..., source=Payment.SOURCE_GUARDIAN, payer_type=Payment.PAYER_GUARDIAN)`.
- Produces:
  - `access.guardian_child_or_404(user, student_id) -> User`: an approved `GuardianLink` checked on every call; 404 otherwise.
  - `access.visible_accounts(student) -> QuerySet[FeeAccount]`: the student's school accounts whose organisation has `module_enabled`.
  - Self-service API (any active signed-in user; rows pinned to the caller or their approved children): `GET my/` (own fees), `GET children/` → `[{student_id, name, class_name, school, currency, outstanding, next_due, report_card_held}]`, `GET children/<student_id>/`, `POST children/<student_id>/payments/` and `POST my/payments/` (`{account, amount, method, transaction_reference, received_at, evidence?}`), `GET …/receipts/<payment_id>/`, `GET …/statement/?fmt=pdf`.
  - Payloads never include staff names, notes, evidence flags, other children, or `national_id_number`; a PIN child is shown by `display_identifier`.
  - `notify.billed(account)`, `notify.payment_verified(payment)`, `notify.payment_rejected(payment)`, `notify.overdue(account, instalment)`: in-app `Notification` (rendered under `translation.override(recipient's language)`), never raising into the caller. Recipients: the student and each approved guardian — **except** `payment_verified`, which goes to guardians only, because `finance.services.verify_payment` already notifies the student (otherwise the student gets two notices per payment).
  - `SchoolOverdueNotice` (`account`, `instalment_number`, `sent_at`; unique `(account, instalment_number)`) in `schoolfees`. `finance.PaymentReminder` has no instalment column, so it cannot enforce "once per instalment".
  - `tasks.send_overdue_notices()` daily beat task: one notice per account per instalment, guarded by `SchoolOverdueNotice`. Skip instalments whose due date passed before the account was opened (a late joiner should not be told on day one that term 1's first instalment is overdue).
  - `views.verify`/`reject` (Task 5) call the notify functions after the finance call.
  - `report_card_held` comes from `hold.report_card_hold` (Task 9); until then `False`.

- [x] **Step 1: Write failing tests**

```python
def test_parent_sees_linked_child_balance_and_items()
def test_pending_or_rejected_link_sees_nothing(): children/ == [] and children/<id>/ -> 404
def test_revoked_link_loses_access_on_next_request()
def test_parent_never_sees_unlinked_sibling_in_same_class()
def test_parent_with_children_in_two_schools_sees_only_enabled_school():      # Review Focus 3
    children/ lists child A only; children/<child_b>/ -> 200 with accounts == [] (no hint, no error)
def test_parent_reported_payment_is_pending_with_guardian_source_and_does_not_change_balance()
def test_parent_cannot_set_fee_amount_overpay_flag_or_source()
def test_parent_cannot_pay_into_another_childs_account(): 404
def test_parent_downloads_receipt_only_for_own_child()
def test_student_sees_own_school_fees_separately_from_course_fees(): /finance/me/ unchanged; my/ lists school accounts
def test_payload_has_no_staff_fields(): 'recorded_by' not in payment rows; 'notes' absent
def test_pin_child_shows_username_not_placeholder_email()
def test_verification_notifies_guardians_in_their_language_and_student_once()
def test_notify_failure_does_not_break_verification(monkeypatch Notification.objects.create to raise)
def test_overdue_notice_sent_once_per_instalment()
def test_evidence_upload_is_scanned_and_stored_under_private_root()
```

- [x] **Step 2: Run** — fails. **Step 3: Implement** the API, notices and the two UI sections (a "Fees" card per child on the parent dashboard; a "School fees" tab on `/my/finance/` shown only when `my/` returns accounts). **Step 4: Run** the new file + `tests/test_guardian_linking.py tests/test_finance.py`; check both screens in a browser on a phone width as a parent and as a student.
- [x] **Step 5: Commit** `feat(schoolfees): parent and student fee views with payment reports`.

---

### Task 9: Report-card hold (PR 7)

**Files:**
- Create: `apps/schoolfees/hold.py`; Modify: `apps/schoolfees/{models,views,urls}.py`, `apps/curriculum/views.py` (`download_term_report_card`), the report-card download UI for the refusal message, `templates/schoolfees/student.html` (release button)
- Test: `tests/test_schoolfees_report_card_hold.py`

**Interfaces — Produces:**
- `ReportCardRelease`: `organization`, `student`, `academic_term`, `released_by`, `reason`, `created_at`. Unique `(student, academic_term)`.
- `hold.report_card_hold(student, term) -> dict | None`: `None` unless the term's school has the module on and `hold_report_cards`; otherwise sums `outstanding` over the student's open school accounts in that school for terms with `start_date <= term.start_date`; returns `{'outstanding': Decimal, 'currency': str}` when above `hold_threshold` and no release exists. Accounts in more than one currency: held if any currency's total is above the threshold; report the largest.
- `hold.release(student, term, actor, reason) -> ReportCardRelease` (`can_configure`; reason required; audited `REPORT_CARD_RELEASED`). `POST students/<student_id>/release-report-card/` `{term, reason}`.
- `download_term_report_card` rules after this task:
  - Caller identification:
    - `is_self = (user.id == student.id)`
    - `is_approved_guardian = GuardianLink.objects.filter(guardian=user, student=student, status=GuardianLink.STATUS_APPROVED).exists()`
    - `is_platform = is_platform_staff(user)`
    - `is_school_admin = bool(student.organization_id and user.organization_id == student.organization_id and getattr(user, 'role', '') in ('admin', 'superadmin'))`
    - `is_student_teacher = False`:
      - User is `class_arm.class_teacher` for an arm the student belongs to in `class_arm.roster_students` (status in `IN_CLASS`); OR
      - User is `instructor` of a published course linked to the student's class arm (`arm.class_courses.filter(course__instructor=user).exists()`).
      - Notice: A generic teacher in the same school without an assigned class/course link to the student, a teacher from another school, and the `user.is_staff` shortcut are **refused** (403).
  - Validation order:
    - 1. Term belongs to student's organisation: `student.organization_id and term.academic_year.organization_id == student.organization_id`, otherwise 404.
    - 2. Caller has at least one valid role (`is_self`, `is_approved_guardian`, `is_platform`, `is_school_admin`, `is_student_teacher`), otherwise 403.
    - 3. Fee hold check: **Whenever** the requester is the student or a guardian (`is_self` or `is_approved_guardian`) — **even if they also hold a staff/teacher role** (prevents staff parents bypassing fee holds on their own children) — evaluate `hold.report_card_hold(student, term)`. If held, raise 403 with `error_type='FeesOutstanding'`, `detail` naming the amount and currency.
    - 4. Non-guardian staff (`is_platform`, `is_school_admin`, or `is_student_teacher` when not self and not guardian) download without fee hold restriction.

- [x] **Step 1: Write failing tests**

```python
def test_no_hold_by_default(owing student): 200
def test_hold_blocks_student_and_guardian_but_not_staff(): student 403 'FeesOutstanding'; guardian 403; class teacher 200; school admin 200
def test_earlier_term_arrears_hold_this_terms_card(): owes T1, paid T2 -> T2 card held
def test_later_term_balance_does_not_hold_an_earlier_card()
def test_pending_payment_does_not_lift_hold_verification_does()
def test_threshold(): owes 5 with threshold 10 -> 200
def test_release_lifts_hold_for_that_term_only_and_is_audited()
def test_release_needs_reason_and_can_configure()
def test_scholarship_covering_the_bill_means_no_hold()
def test_lessons_and_exam_practice_stay_open_while_held(): lesson detail 200; /exams/practice/ 200
def test_transcript_is_not_held()
def test_admin_of_another_school_cannot_download_report_card(): 403     # the existing gap
def test_teacher_without_link_to_child_cannot_download(): 403           # unassigned teacher in same school refused
def test_parent_who_is_also_school_staff_faces_hold_for_own_child(): 403 'FeesOutstanding'
def test_is_staff_flag_alone_grants_nothing(): 403
def test_term_from_another_school_is_404()
```

- [x] **Step 2: Run** — fails. **Step 3: Implement.** **Step 4: Run** the new file plus any existing report-card/transcript tests (`pytest -q -k "report_card or transcript"`) — pass.
- [x] **Step 5: Commit** `feat(schoolfees): optional report-card hold; fix(curriculum): scope report cards to the school`.

---

### Task 10: Reports and exports (PR 8)

**Files:**
- Create: `apps/schoolfees/reports.py`, `templates/schoolfees/reports.html`, `static/js/schoolfees/reports.js`; Modify: `apps/schoolfees/{views,urls}.py`
- Test: `tests/test_schoolfees_reports.py`

**Interfaces:**
- Consumes: `finance.reports.bulk_totals`, `utils/xlsx_export.py`, the PDF table helper `finance.views` uses for `statement_pdf` (`multi_section_pdf_response`).
- Produces (each takes `org` and a filter object with `term`, `academic_year`, `grade_level`, `class_arm`, `date_from`, `date_to`; each returns `{'columns': [...], 'rows': [...], 'totals': {currency: {...}}}`):
  - `collection_summary` — per class: students, billed, discounts, scholarships, collected, outstanding.
  - `outstanding` — one row per student with a balance: class, oldest unpaid term, amount, last payment date, guardian phone (masked with `apps.accounts.phone.mask_phone` unless the caller has `can_export`).
  - `daybook` — verified payments in the date range: receipt number, date, student, class, method, reference, amount; subtotals per method.
  - `item_breakdown` — billed per fee item and category.
  - `reductions` — discounts and scholarships given, by name and funder type.
  - `statement(org, student)` — per-student, all terms.
  - `GET reports/<kind>/` (`can_view`); with `?fmt=csv|xlsx|pdf` requires `can_export` and writes a `FinanceAuditEvent` `SCHOOL_FEE_EXPORT` (kind, filters, row count). Exports capped at 50,000 rows; CSV cells starting with `= + - @` are prefixed with `'`.

- [x] **Step 1: Write failing tests**

```python
def test_collection_summary_matches_ledger(): billed 525, collected 200, outstanding 325 for a 3-child class
def test_reports_never_sum_across_currencies(): totals has separate 'SLE' and 'USD' keys
def test_reports_exclude_other_schools_and_course_accounts()
def test_outstanding_lists_oldest_term_first_and_omits_paid_children()
def test_daybook_counts_only_verified_not_pending_or_reversed()
def test_item_breakdown_adds_up_to_billed()
def test_export_formats(): csv text, xlsx bytes start b'PK', pdf b'%PDF'; 'format=' param is not used
def test_export_needs_can_export_and_is_audited()
def test_csv_injection_is_neutralised(student named '=cmd'): cell starts with "'="
def test_anonymised_student_still_appears_from_snapshot():                 # Review Focus 5
    account.student set to None -> row shows account.student_name, no exception in any report or PDF
def test_query_count_constant_in_students(django_assert_max_num_queries): 5 vs 60 students
def test_auditor_reads_but_bursar_of_other_school_gets_404()
```

- [x] **Step 2: Run** — fails. **Step 3: Implement** with grouped queries only (no per-row queries) and the reports page (filter bar in one row, table, export menu). **Step 4: Run** the new file — passes; check the page in a browser.
- [x] **Step 5: Commit** `feat(schoolfees): collection, outstanding and day-book reports with exports`.

---

### Task 11: Documentation and full regression (PR 9)

**Files:**
- Create: `docs/school_fees.md`; Modify: `CLAUDE.md` (dated update note + a §0 entry), `docs/finance.md` (one paragraph pointing to school fees), `templates/sw.js` only if the app-shell precache list changed (then bump `CACHE`)

- [x] **Step 1: Write `docs/school_fees.md`:** what it is, how a school turns it on, roles and capabilities table, billing rules, the hold, parent access, reports, what is deliberately not included (gateway, SMS, conversion), the go-live checklist (load the class rosters first, then set "admission fees apply from" to the first term to be billed, then check the admission list in the billing preview — a roster loaded *after* that term's start date makes every child look new), and the deploy steps (`migrate`, restart, beat task).
- [x] **Step 2: Add the `CLAUDE.md` §0 entry "School fees (`apps/schoolfees`)"** with the traps: money only through `finance.services`; `FeeAccount.kind` pinning; `capabilities_for(user, org)` is the only authority; `org_for_request`; frozen schedule lines; `bill_on_placement` must never raise; hold applies to students and guardians only; receipts series `SFR-<code>`; tests `tests/test_schoolfees_*.py`.
- [x] **Step 3: Run the checks**

```bash
venv/Scripts/python.exe manage.py makemigrations --check --dry-run
venv/Scripts/python.exe -m pytest -q -k "schoolfees or finance or leone or class_ or guardian or report_card or pages or quick_links"
venv/Scripts/python.exe -m pytest -q          # full suite; compare failures with the known list in CLAUDE.md
venv/Scripts/python.exe i18n_coverage_verify.py
```

Expected: no pending migrations; the subset is green; the full suite shows no failures beyond those already recorded as failing on `main`.
- [x] **Step 4: Walk the spec §10 success checks by hand** on a dev server with two demo schools, a bursar, a checker, a parent and a child; note the result of each in the PR description.
- [x] **Step 5: Commit** `docs(schoolfees): operating guide and CLAUDE.md entry`.

---

## Later projects (not in this plan)

1. **Joined-up school admission and enrolment:** one admission record (admission number, intake year, level, guardian) that places the child in a class and triggers the admission fee; end-of-year rollover with promote/repeat/transfer/graduate; NPSE and BECE transitions.
2. **Fuller level model:** pre-primary (nursery/KG), SSS streams (Arts, Science, Commercial), tertiary and vocational years.

Each needs its own design conversation before a plan.
