# Complimentary-Card Voucher Generator, QR Print, Sales Role & SLE 2.00+ Sales Ledger Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a complimentary-card-sized (`85 mm × 55 mm`) examination voucher generator with visible 10-character redeem codes, scannable QR redemption links, single-card and multi-card A4 PDF prints, direct code sharing, a new `sales` account role (alongside `admin` and `superadmin`), Sierra Leone Leone (`SLE 2.00+`) sales recording, and automatic deactivation upon code use.

**Architecture:** Extends `User` (`apps.accounts`) with `ROLE_SALES = 'sales'` at non-academic hierarchy level `2` and extends `ExamAccessCode` (`apps.exambank`) with first-class sales ledger columns (`sale_status`, `sale_price`, `sale_currency`, `payment_method`, buyer details, `sold_by`, `sold_at`) while preserving salted-HMAC-only code storage. Adds a dedicated ReportLab `canvas` vector + `qrcode` complimentary-card PDF engine supporting exact `85 mm × 55 mm` single-card pages and `2 × 4` A4 cut-out sheets, backed by role-scoped DRF endpoints and an Alpine.js POS/print/share console at `/admin-tools/exam-access-codes/`.

**Tech Stack:** Django 5.2, Django REST Framework, ReportLab (`reportlab.pdfgen.canvas`), `qrcode` + Pillow, Alpine.js 3, Tailwind CSS v3, pytest + pytest-django.

**Spec:** `docs/superpowers/specs/2026-12-14-voucher-card-sales-print-design.md`

## Global Constraints

- `LOCAL_APPS` in `config/settings/base.py` consists strictly of 7 apps (`apps.core`, `apps.accounts`, `apps.exambank`, `apps.quizzes`, `apps.billing`, `apps.notifications`, `apps.analytics`) — zero new Django apps or retired imports (`tests/test_lean_architecture.py`).
- Full plaintext access codes (`XXXXX-XXXXX`) must **never** be persisted in the database or written to `AuditLog`; only `code_hash` (salted HMAC-SHA256) and `code_hint` (last 3 chars) are stored (`tests/test_access_code_hash_only.py`).
- Privileged mutations (`EXAM_CODE_CREATE`, `EXAM_CODE_BULK_CREATE`, `EXAM_CODE_SALE_RECORDED`, `EXAM_CODE_PRINT`, `EXAM_CODE_REDEEM`) must record tamper-evident audit rows via `apps.accounts.audit_chain.record_admin_action(...)`.
- Standard shell pages must use `<header class="al-page-head">` and `<h1 class="al-page-head__title">` (`tests/test_shell_chrome.py`) and `--t-*` CSS custom properties without raw hex colors in component CSS (`CLAUDE.md` §0.4–0.5).
- Zero `afrilumen` (case-insensitive) or `Offline-First` copy leaks anywhere (`tests/test_passmark_pages.py`).
- Any `sold` or `unsold` code priced in `SLE` (Sierra Leonean Leone) must enforce `sale_price >= Decimal('2.00')`.
- Any `unsold` code must be refused at redemption until recorded as `sold`, and any code reaching `max_redemptions` must atomically set `is_active = False` in the same DB transaction.

## Review Focus

1. **String / non-numeric / NaN / negative `sale_price` payloads (e.g. `"abc"`, `"-5"`, `"1.999"`):** Must be parsed via `Decimal` quantized to 2 decimal places (`ROUND_HALF_UP` rejected or exact 2-dp check) and return `400` (`invalid_sale_price` or `price_below_minimum_sle`) rather than raising an unhandled `500 InvalidOperation`. (Pinned in Task 2 tests.)
2. **Concurrent double-sale or double-redemption race on a single card:** Calling `record_sale` twice on the same `unsold` code must return `409 already_sold` without overwriting the original `sold_by` / `sold_at`, and redeeming a single-use code must atomically flip `is_active = False` so a subsequent `reactivate` attempt is refused with `409 code_used_up`. (Pinned in Task 2 & Task 4 tests.)
3. **`sales` privilege escalation via API body parameters:** A `sales` user passing `sale_status="complimentary"`, `sale_status="unsold"`, `code_type="unlimited_shared"`, or another organization's UUID in `POST /api/v1/exam-bank/codes/` or `bulk-create/` must be rejected (`400`/`403`) or forced to their own organization and `sale_status="sold"`. (Pinned in Task 4 tests.)
4. **Cross-agent data leakage in `print-new`, `list`, `analytics`, and `export`:** One `sales` agent holding or guessing another `sales` agent's `sold` code must receive `404` on `print-new` and must never see the other agent's sold codes or revenue in `GET /codes/` or `/codes/analytics/`. (Pinned in Task 4 tests.)
5. **QR redemption URL with lowercase / unhyphenated / whitespace-padded `?code=` parameter on `/redeem/` and `/pricing/`:** Scanning or pasting `?code=  abcde23456 ` must normalize cleanly and pre-populate the voucher input without losing the code across `/login/?next=...` redirects. (Pinned in Task 4 tests.)

---

## File Map

- **Modify:** `apps/accounts/models.py` — Add `ROLE_SALES = 'sales'` to `User.ROLE_CHOICES`, `role_hierarchy_level` (`2`), and `has_role_or_above` (`2`).
- **Create:** `apps/accounts/migrations/000X_add_sales_user_role.py` — Auto-generated migration updating `User.role` choices.
- **Modify:** `seed_role_accounts.py` — Add `sales.demo@passmark.test` (`Sales@12345`).
- **Modify:** `apps/exambank/models.py` — Add `SALE_COMPLIMENTARY`, `SALE_UNSOLD`, `SALE_SOLD`, `PAYMENT_METHOD_CHOICES`, and sales ledger fields (`sale_status`, `sale_price`, `sale_currency`, `payment_method`, `buyer_name`, `buyer_phone`, `sale_reference`, `sold_by`, `sold_at`) to `ExamAccessCode`.
- **Create:** `apps/exambank/migrations/000X_examaccesscode_sales_fields.py` — Auto-generated migration adding sales columns to `exam_access_codes`.
- **Modify:** `apps/billing/services.py` — Add `sl-single-exam-2sle` (`SLE 2.00`, 1 timed exam sitting, 30 days) to `seed_default_plans()`.
- **Modify:** `apps/exambank/services/access_codes.py` — Add `MIN_SLE_SALE_PRICE = Decimal('2.00')`, `clean_sale_fields(...)`, `record_sale(...)`, update `create(...)` & `bulk_create(...)` for sales fields, update `status_of(...)` (`unsold`, `used_up`), update `redeem(...)` to block `unsold` and atomically set `is_active = False` when `redemptions >= max_redemptions`, and guard `reactivate(...)` against `used_up` codes.
- **Modify:** `apps/exambank/services/exam_admin.py` — Add `is_sales(user)`, `can_manage_access_codes(user)`, and `code_scope(qs, user)`.
- **Modify:** `apps/exambank/services/code_exports.py` — Add `CARD_W = 85 * mm`, `CARD_H = 55 * mm`, `build_redeem_url(...)`, `qr_png_bytes(...)`, `qr_data_uri(...)`, ReportLab vector `_draw_complimentary_card(...)`, `codes_to_pdf(..., card_layout='sheet'|'single', base_url=...)`, and sales columns in CSV/XLSX/report exports.
- **Modify:** `apps/exambank/access_views.py` — Add `CanManageAccessCodes`, widen `CodeViewSet` actions appropriately for `sales`/`admin`/`superadmin`, expose sales fields in `CodeSerializer`, add `record_sale` detail action and `bulk-action` `record_sale`, add `card_layout` & `inline` support to `print_new`, and return scoped `revenue_by_currency` in `analytics`.
- **Modify:** `apps/exambank/views.py` & `config/urls.py` — Widen `access_codes_admin_page` to `can_manage_access_codes(request.user)` (passing `user_role`, `is_sales_only`, `min_sle_price`), and add `/redeem/` (`redeem_code_redirect_view`) redirecting to `/pricing/?code=<normalised>`.
- **Modify:** `templates/billing/pricing.html` — Pre-fill `voucherCode` from `?code=` query string and scroll/focus `#voucher-redeem-box`.
- **Modify:** `templates/admin_tools/exam_access_codes.html` — Upgrade header to `al-page-head`, add POS Sale (`SLE 2.00+`) / Unsold Stock / Complimentary creation workflow with `ExamPlan` presets, Record Sale modal, visual complimentary-card preview with QR + Single-Card PDF (`85×55 mm`) + A4 Sheet PDF + `AlPdf` preview + Web Share / WhatsApp / SMS / Copy sharing.
- **Modify:** `templates/base.html`, `apps/core/views.py`, `apps/core/quick_links.py`, `templates/dashboard/index.html` — Add `sales` sidebar role gate, `AL_ENUMS` label, quick links, and sales dashboard KPI banner; update `tests/test_shell_chrome.py` and `tests/test_nav_and_children_theme.py`.
- **Create:** `tests/test_voucher_card_sales.py` — End-to-end unit, API, PDF dimension/QR, and page tests across all tasks.

---

### Task 1: `sales` User Role, `ExamAccessCode` Sales Ledger Schema & `SLE 2.00` Starter Plan

**Files:**
- Modify: `apps/accounts/models.py`
- Modify: `apps/exambank/models.py`
- Modify: `apps/billing/services.py`
- Modify: `seed_role_accounts.py`
- Create: `apps/accounts/migrations/<auto>.py` & `apps/exambank/migrations/<auto>.py`
- Test: `tests/test_voucher_card_sales.py`

**Interfaces:**
- Produces:
  - `User.ROLE_SALES = 'sales'` (hierarchy level `2` — below `teacher=3` and `admin=4`)
  - `ExamAccessCode.SALE_COMPLIMENTARY = 'complimentary'`, `SALE_UNSOLD = 'unsold'`, `SALE_SOLD = 'sold'`
  - `ExamAccessCode.PAYMENT_CASH = 'cash'`, `PAYMENT_ORANGE_MONEY = 'orange_money'`, `PAYMENT_AFRIMONEY = 'afrimoney'`, `PAYMENT_BANK_TRANSFER = 'bank_transfer'`, `PAYMENT_POS = 'pos'`
  - `ExamAccessCode` fields: `sale_status`, `sale_price`, `sale_currency`, `payment_method`, `buyer_name`, `buyer_phone`, `sale_reference`, `sold_by`, `sold_at`
  - `ExamPlan` seed row `code='sl-single-exam-2sle'` (`price=Decimal('2.00')`, `currency='SLE'`, `attempts_count=1`, `valid_days=30`)

- [ ] **Step 1: Write the failing schema, role hierarchy, and `SLE 2.00` plan seed tests**

Create `tests/test_voucher_card_sales.py`:

```python
"""Tests for Complimentary-Card Voucher Generator, QR Print, Sales Role & SLE 2.00+ Sales Ledger."""
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import ExamPlan
from apps.billing.services import seed_default_plans
from apps.exambank.models import ExamAccessCode


@pytest.mark.django_db
def test_sales_role_exists_below_teacher_and_admin_hierarchy():
    assert User.ROLE_SALES == 'sales'
    assert ('sales', 'Sales') in [(k, str(v)) for k, v in User.ROLE_CHOICES]
    sales_user = User.objects.create_user(
        email='agent1@passmark.test',
        password='Password@123',
        first_name='Sorie',
        last_name='Sales',
        role=User.ROLE_SALES,
    )
    assert sales_user.role == 'sales'
    assert sales_user.role_hierarchy_level == 2
    assert not sales_user.has_role_or_above('teacher')
    assert not sales_user.has_role_or_above('admin')


@pytest.mark.django_db
def test_exam_access_code_sales_ledger_fields_and_defaults():
    seller = User.objects.create_user(
        email='seller@passmark.test',
        password='Password@123',
        first_name='Mariama',
        last_name='Kamara',
        role='sales',
    )
    now = timezone.now()
    row = ExamAccessCode.objects.create(
        code_hash='a' * 64,
        code_hint='XYZ',
        sale_status=ExamAccessCode.SALE_SOLD,
        sale_price=Decimal('2.00'),
        sale_currency='SLE',
        payment_method=ExamAccessCode.PAYMENT_CASH,
        buyer_name='Ibrahim Koroma',
        buyer_phone='+23276123456',
        sale_reference='POS-001',
        sold_by=seller,
        sold_at=now,
    )
    row.refresh_from_db()
    assert row.sale_status == 'sold'
    assert row.sale_price == Decimal('2.00')
    assert row.sale_currency == 'SLE'
    assert row.payment_method == 'cash'
    assert row.buyer_name == 'Ibrahim Koroma'
    assert row.buyer_phone == '+23276123456'
    assert row.sale_reference == 'POS-001'
    assert row.sold_by == seller
    assert row.sold_at == now


@pytest.mark.django_db
def test_seed_default_plans_includes_2_leone_starter_plan():
    seed_default_plans()
    plan = ExamPlan.objects.filter(code='sl-single-exam-2sle').first()
    assert plan is not None
    assert plan.currency == 'SLE'
    assert plan.price == Decimal('2.00')
    assert plan.plan_kind == ExamPlan.KIND_PACK
    assert plan.attempts_count == 1
    assert plan.is_active is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py -q`
Expected: FAIL with `AttributeError: type object 'User' has no attribute 'ROLE_SALES'`.

- [ ] **Step 3: Implement `User.ROLE_SALES`, `ExamAccessCode` sales fields, `seed_default_plans` `SLE 2.00` plan, `seed_role_accounts.py`, and generate migrations**

1. In `apps/accounts/models.py`:
   - Add `ROLE_SALES = 'sales'` under `# Role Choices` and `(ROLE_SALES, _('Sales')),` in `ROLE_CHOICES`.
   - Add `self.ROLE_SALES: 2,` in both `role_hierarchy_level` and `has_role_or_above`.

2. In `apps/exambank/models.py` on `ExamAccessCode`:
   ```python
   SALE_COMPLIMENTARY = 'complimentary'
   SALE_UNSOLD = 'unsold'
   SALE_SOLD = 'sold'
   SALE_STATUS_CHOICES = [
       (SALE_COMPLIMENTARY, 'Complimentary / Scholarship'),
       (SALE_UNSOLD, 'Unsold Stock'),
       (SALE_SOLD, 'Sold'),
   ]

   PAYMENT_CASH = 'cash'
   PAYMENT_ORANGE_MONEY = 'orange_money'
   PAYMENT_AFRIMONEY = 'afrimoney'
   PAYMENT_BANK_TRANSFER = 'bank_transfer'
   PAYMENT_POS = 'pos'
   PAYMENT_METHOD_CHOICES = [
       ('', '—'),
       (PAYMENT_CASH, 'Cash'),
       (PAYMENT_ORANGE_MONEY, 'Orange Money'),
       (PAYMENT_AFRIMONEY, 'Afrimoney'),
       (PAYMENT_BANK_TRANSFER, 'Bank Transfer'),
       (PAYMENT_POS, 'POS / Card'),
   ]
   ```
   And add fields on `ExamAccessCode`:
   ```python
   sale_status = models.CharField(
       max_length=16, choices=SALE_STATUS_CHOICES, default=SALE_COMPLIMENTARY, db_index=True
   )
   sale_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
   sale_currency = models.CharField(max_length=3, default='SLE')
   payment_method = models.CharField(max_length=24, choices=PAYMENT_METHOD_CHOICES, blank=True, default='')
   buyer_name = models.CharField(max_length=150, blank=True, default='')
   buyer_phone = models.CharField(max_length=32, blank=True, default='')
   sale_reference = models.CharField(max_length=80, blank=True, default='')
   sold_by = models.ForeignKey(
       settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
       related_name='sold_access_codes'
   )
   sold_at = models.DateTimeField(null=True, blank=True, db_index=True)
   ```

3. In `apps/billing/services.py` inside `seed_default_plans()`, prepend:
   ```python
   dict(
       code='sl-single-exam-2sle',
       name='Sierra Leone Single-Exam Quick Pass',
       description='1 official-duration timed CBT mock exam sitting (WASSCE, BECE, or NPSE), valid for 30 days.',
       plan_kind=ExamPlan.KIND_PACK,
       billing_interval=ExamPlan.INTERVAL_ONE_TIME,
       valid_days=30,
       attempts_count=1,
       price=Decimal('2.00'),
       currency='SLE',
       country_focus='SL',
       exam_types=['WASSCE', 'BECE', 'NPSE'],
       is_featured=True,
       sort_order=0,
   ),
   ```

4. In `seed_role_accounts.py`, add to `ACCOUNTS`:
   ```python
   ('sales.demo@passmark.test',      'Sales@12345',    User.ROLE_SALES,         'Sorie', 'Sales',      False, False),
   ```

5. Generate and apply migrations:
   Run: `.\venv\Scripts\python.exe manage.py makemigrations accounts exambank`
   Run: `.\venv\Scripts\python.exe manage.py migrate`

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py -q`
Expected: `3 passed`.

---

### Task 2: Voucher Sales Lifecycle, `SLE >= 2.00` Validation, Unsold Redemption Gate & Auto-Deactivation Service

**Files:**
- Modify: `apps/exambank/services/access_codes.py`
- Modify: `apps/exambank/services/exam_admin.py`
- Test: `tests/test_voucher_card_sales.py`

**Interfaces:**
- Consumes: `User.ROLE_SALES`, `ExamAccessCode` sales fields from Task 1.
- Produces:
  - `access_codes.MIN_SLE_SALE_PRICE = Decimal('2.00')`
  - `access_codes.ALLOWED_SALE_CURRENCIES = ('SLE', 'NGN', 'GHS', 'USD', 'GBP', 'EUR')`
  - `access_codes.clean_sale_fields(actor, *, sale_status=None, sale_price=None, sale_currency='SLE', payment_method='', buyer_name='', buyer_phone='', sale_reference='', plan=None) -> dict`
  - `access_codes.create(actor, *, organization=None, label='', request=None, **rules) -> (ExamAccessCode, str)` (accepts sales kwargs)
  - `access_codes.bulk_create(actor, *, count=1, organization=None, label='', request=None, **rules) -> list[tuple[ExamAccessCode, str]]`
  - `access_codes.record_sale(actor, code, *, sale_price=None, sale_currency=None, payment_method='', buyer_name='', buyer_phone='', sale_reference='', request=None) -> ExamAccessCode`
  - `access_codes.status_of(code, now=None) -> str` (`'revoked' | 'used_up' | 'deactivated' | 'expired' | 'pending_activation' | 'unsold' | 'active'`)
  - `exam_admin.is_sales(user) -> bool`
  - `exam_admin.can_manage_access_codes(user) -> bool`
  - `exam_admin.code_scope(qs, user) -> QuerySet`

- [ ] **Step 1: Write failing service tests covering `SLE 2.00` validation, invalid/NaN price strings, `sales` constraints, `unsold` redemption refusal, `record_sale`, and atomic auto-deactivation on redemption**

Append to `tests/test_voucher_card_sales.py`:

```python
from apps.accounts.models import AuditLog, Organization
from apps.exambank.services import access_codes, exam_admin


@pytest.mark.django_db
@pytest.mark.parametrize('bad_price,expected_err', [
    ('0', 'price_below_minimum_sle'),
    ('1.99', 'price_below_minimum_sle'),
    ('-5', 'price_below_minimum_sle'),
    ('abc', 'invalid_sale_price'),
    ('NaN', 'invalid_sale_price'),
    ('1.999', 'invalid_sale_price'),
])
def test_sle_minimum_2_leone_enforced_on_sold_and_unsold_codes(bad_price, expected_err):
    sales = User.objects.create_user(email='s1@passmark.test', password='x', role='sales', first_name='S', last_name='A')
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.create(
            sales,
            sale_status='sold',
            sale_price=bad_price,
            sale_currency='SLE',
            payment_method='cash',
        )
    assert exc.value.code == expected_err


@pytest.mark.django_db
def test_sales_role_forced_to_paid_single_buyer_pos_codes():
    sales = User.objects.create_user(email='s2@passmark.test', password='x', role='sales', first_name='S', last_name='B')
    # Cannot create complimentary or unsold stock
    for forbidden in ('complimentary', 'unsold'):
        with pytest.raises(access_codes.CodeError) as exc:
            access_codes.create(sales, sale_status=forbidden, sale_price='2.00', sale_currency='SLE', payment_method='cash')
        assert exc.value.code == 'sales_requires_paid_code'
    # Cannot create unlimited_shared codes
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.create(
            sales,
            sale_status='sold',
            code_type='unlimited_shared',
            sale_price='2.00',
            sale_currency='SLE',
            payment_method='cash',
        )
    assert exc.value.code == 'paid_code_single_buyer_only'

    # Valid 2.00 SLE POS sale succeeds
    row, plain = access_codes.create(
        sales,
        sale_price='2.00',
        sale_currency='SLE',
        payment_method='orange_money',
        buyer_name='Fatmata Sesay',
        buyer_phone='+23277000111',
        sale_reference='OM-991',
    )
    assert row.sale_status == 'sold'
    assert row.sale_price == Decimal('2.00')
    assert row.sale_currency == 'SLE'
    assert row.payment_method == 'orange_money'
    assert row.sold_by == sales
    assert row.sold_at is not None
    assert row.max_redemptions == 1
    assert access_codes.status_of(row) == 'active'
    assert len(plain) == 11


@pytest.mark.django_db
def test_unsold_stock_blocked_until_sold_and_auto_deactivates_upon_use():
    admin = User.objects.create_user(email='adm@passmark.test', password='x', role='admin', first_name='A', last_name='D')
    sales = User.objects.create_user(email='sal@passmark.test', password='x', role='sales', first_name='S', last_name='L')
    student = User.objects.create_user(email='stu@passmark.test', password='x', role='student', first_name='K', last_name='C')
    student2 = User.objects.create_user(email='stu2@passmark.test', password='x', role='student', first_name='M', last_name='B')

    # Admin pre-prints an unsold stock card priced at SLE 5.00
    code_row, plain = access_codes.create(
        admin,
        sale_status='unsold',
        sale_price='5.00',
        sale_currency='SLE',
        label='Batch Card 1',
    )
    assert code_row.sale_status == 'unsold'
    assert access_codes.status_of(code_row) == 'unsold'

    # Redemption while unsold is refused and audited as 'unsold'
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.redeem(student, plain=plain)
    assert exc.value.code == 'code_invalid'
    assert AuditLog.objects.filter(action='EXAM_CODE_REDEEM_REFUSED', reason='unsold').exists()

    # Sales agent records the sale (SLE 5.00 cash)
    sold_row = access_codes.record_sale(
        sales,
        code_row,
        payment_method='cash',
        buyer_name='Kadiatu',
    )
    assert sold_row.sale_status == 'sold'
    assert sold_row.sale_price == Decimal('5.00')
    assert sold_row.sold_by == sales
    assert access_codes.status_of(sold_row) == 'active'
    assert AuditLog.objects.filter(action='EXAM_CODE_SALE_RECORDED', resource_id=str(code_row.pk)).exists()

    # Recording sale a second time fails with 409 already_sold
    with pytest.raises(access_codes.CodeError) as exc2:
        access_codes.record_sale(admin, code_row, payment_method='cash')
    assert exc2.value.code == 'already_sold' and exc2.value.http == 409

    # Student redeems the sold code -> grant minted AND code immediately becomes inactive!
    grant = access_codes.redeem(student, plain=plain)
    assert grant.pk is not None
    code_row.refresh_from_db()
    assert code_row.redemptions == 1
    assert code_row.is_active is False
    assert code_row.deactivated_at is not None
    assert access_codes.status_of(code_row) == 'used_up'

    # Second student cannot redeem, and admin cannot reactivate a used_up code
    with pytest.raises(access_codes.CodeError):
        access_codes.redeem(student2, plain=plain)
    with pytest.raises(access_codes.CodeError) as exc3:
        access_codes.reactivate(admin, code_row)
    assert exc3.value.code == 'code_used_up' and exc3.value.http == 409
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py -q`
Expected: FAIL (`TypeError: clean_rules() got an unexpected keyword argument 'sale_status'`).

- [ ] **Step 3: Implement `exam_admin` sales scoping & `access_codes` sales validation, `record_sale`, unsold gate, and auto-deactivation**

1. In `apps/exambank/services/exam_admin.py`:
   - Import `Q` from `django.db.models` and `organization_suspended` from `apps.accounts.permissions`.
   - Add:
     ```python
     def is_sales(user) -> bool:
         return bool(
             user and getattr(user, 'is_authenticated', False)
             and user.is_active and getattr(user, 'role', '') == 'sales'
             and not organization_suspended(user)
         )


     def can_manage_access_codes(user) -> bool:
         if not user or not getattr(user, 'is_authenticated', False) or not user.is_active:
             return False
         if getattr(user, 'is_locked', False) or getattr(user, 'status', 'active') != 'active':
             return False
         if getattr(user, 'is_superuser', False) or getattr(user, 'role', '') == 'superadmin':
             return True
         if organization_suspended(user):
             return False
         return getattr(user, 'role', '') in ('admin', 'sales')


     def code_scope(qs, user):
         """Rows an access-code operator (`superadmin`, `admin`, `sales`) may see."""
         if is_platform(user):
             return qs
         role = getattr(user, 'role', '')
         org_id = org_id_of(user)
         if role == 'admin':
             return qs.filter(organization_id=org_id) if org_id else qs
         if role == 'sales':
             base = qs.filter(organization_id=org_id) if org_id else qs.filter(organization__isnull=True)
             return base.filter(Q(created_by=user) | Q(sold_by=user) | Q(sale_status='unsold'))
         return qs.none()


     def code_organization_for_write(user, requested):
         """Organization for a newly generated code (`sales`, `admin`, `superadmin`)."""
         if is_platform(user):
             return requested
         org_id = org_id_of(user)
         if getattr(user, 'role', '') == 'sales':
             return user.organization if org_id else None
         if not org_id:
             raise PermissionDenied('Your account is not linked to an institution.')
         return user.organization
     ```

2. In `apps/exambank/services/access_codes.py`:
   - Add constants:
     ```python
     from decimal import Decimal, InvalidOperation

     MIN_SLE_SALE_PRICE = Decimal('2.00')
     ALLOWED_SALE_CURRENCIES = ('SLE', 'NGN', 'GHS', 'USD', 'GBP', 'EUR')
     ALLOWED_PAYMENT_METHODS = {
         ExamAccessCode.PAYMENT_CASH,
         ExamAccessCode.PAYMENT_ORANGE_MONEY,
         ExamAccessCode.PAYMENT_AFRIMONEY,
         ExamAccessCode.PAYMENT_BANK_TRANSFER,
         ExamAccessCode.PAYMENT_POS,
     }
     ```
   - Implement `_parse_price(raw, currency)` (rejecting `NaN`, `Infinity`, non-numeric strings, or >2 decimal places with `CodeError('invalid_sale_price', 400, field='sale_price')`; enforcing `>= Decimal('2.00')` when `currency == 'SLE'` with `CodeError('price_below_minimum_sle', 400, field='sale_price')`, and `> Decimal('0.00')` for non-`SLE` currencies).
   - Implement `clean_sale_fields(actor, *, sale_status=None, sale_price=None, sale_currency=None, payment_method=None, buyer_name='', buyer_phone='', sale_reference='', plan=None, code_type='limited')`:
     - Determine `actor_is_sales = getattr(actor, 'role', '') == 'sales' and not getattr(actor, 'is_superuser', False)`.
     - Default `sale_status`: `'sold'` when `actor_is_sales`, else `'complimentary'` when `sale_status in (None, '')`.
     - If `actor_is_sales` and `sale_status != ExamAccessCode.SALE_SOLD`: raise `CodeError('sales_requires_paid_code', 403, field='sale_status')`.
     - Validate `sale_status in (SALE_COMPLIMENTARY, SALE_UNSOLD, SALE_SOLD)`.
     - If `sale_status == SALE_COMPLIMENTARY`: return zeroed/null sale fields (`sale_price=None, sale_currency='SLE', payment_method='', buyer_name='', buyer_phone='', sale_reference='', sold_by=None, sold_at=None`).
     - If `sale_status in (SALE_UNSOLD, SALE_SOLD)`:
       - Refuse `code_type == TYPE_UNLIMITED_SHARED` with `CodeError('paid_code_single_buyer_only', 400, field='code_type')`.
       - Resolve `currency = str(sale_currency or (plan.currency if plan else 'SLE')).strip().upper()`, checking `currency in ALLOWED_SALE_CURRENCIES`.
       - Resolve `raw_price = sale_price if sale_price not in (None, '') else (plan.price if plan else None)` and validate via `_parse_price(raw_price, currency)`.
       - If `sale_status == SALE_SOLD`, require `pm = str(payment_method or '').strip().lower()` in `ALLOWED_PAYMENT_METHODS` (`CodeError('payment_method_required', 400, field='payment_method')`), set `sold_by = actor if getattr(actor, 'pk', None) else None`, `sold_at = _now()`.
       - If `sale_status == SALE_UNSOLD`, `payment_method = ''`, `sold_by = None`, `sold_at = None`.
   - Update `clean_rules(...)` to also call `clean_sale_fields(...)` (forcing `max_redemptions = 1` when `sale_status in (SALE_SOLD, SALE_UNSOLD)` unless explicitly overridden by a non-sales admin, and always `1` for `sales`), and include the sale fields in the returned dict and `EXAM_CODE_CREATE` audit `after` payload.
   - Update `status_of(code, now=None)`:
     ```python
     def status_of(code, now=None) -> str:
         now = now or _now()
         if code.revoked_at:
             return 'revoked'
         if code.max_redemptions is not None and code.redemptions >= code.max_redemptions:
             return 'used_up'
         if not code.is_active:
             return 'deactivated'
         if code.expires_at and code.expires_at <= now:
             return 'expired'
         if code.starts_at and code.starts_at > now:
             return 'pending_activation'
         if getattr(code, 'sale_status', ExamAccessCode.SALE_COMPLIMENTARY) == ExamAccessCode.SALE_UNSOLD:
             return 'unsold'
         return 'active'
     ```
   - Update `redeem(...)`: when `code.max_redemptions is not None`, after atomic `redemptions = F('redemptions') + 1` and `code.refresh_from_db(fields=['redemptions', 'is_active'])`, if `code.redemptions >= code.max_redemptions`:
     ```python
     ExamAccessCode.objects.filter(pk=code.pk).update(
         is_active=False,
         deactivated_at=now,
         deactivate_reason='Automatically deactivated after redemption',
         updated_at=now,
     )
     ```
   - Update `reactivate(...)`: before checking `if row.is_active:`, check:
     ```python
     if row.max_redemptions is not None and row.redemptions >= row.max_redemptions:
         raise CodeError('code_used_up', 409)
     ```
   - Add `record_sale(actor, code, *, sale_price=None, sale_currency=None, payment_method='', buyer_name='', buyer_phone='', sale_reference='', request=None)`:
     - Lock row with `select_for_update()`, refuse `revoked_at` (`already_revoked`, 409), `status_of == 'used_up'` (`code_used_up`, 409), `expires_at <= now` (`code_expired`, 400), or `sale_status == SALE_SOLD` (`already_sold`, 409).
     - Validate price (inheriting existing `row.sale_price` / `row.sale_currency` or `row.plan` if not overridden) and `payment_method`, update row to `SALE_SOLD`, `sold_by=actor`, `sold_at=now`, and call `record_admin_action(actor, 'EXAM_CODE_SALE_RECORDED', 'exam_access_code', str(row.pk), ...)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py tests/test_exam_access.py tests/test_exam_security.py tests/test_access_code_hash_only.py -q`
Expected: All PASS.

---

### Task 3: ReportLab `85×55 mm` Complimentary-Card PDF Renderer (Single Card & A4 Sheet) + QR Helpers

**Files:**
- Modify: `apps/exambank/services/code_exports.py`
- Test: `tests/test_voucher_card_sales.py`

**Interfaces:**
- Consumes: `ExamAccessCode` sales fields (`sale_status`, `sale_price`, `sale_currency`), `qrcode`, `reportlab`, `apps.core.pdf_branding.passmark_logo_path` / `institution_logo_path`.
- Produces:
  - `code_exports.CARD_W` (`85 * mm`), `code_exports.CARD_H` (`55 * mm`)
  - `code_exports.build_redeem_url(plain_code: str, base_url: str = '') -> str`
  - `code_exports.qr_png_bytes(data: str) -> bytes`
  - `code_exports.qr_data_uri(data: str) -> str`
  - `code_exports.codes_to_pdf(queryset, actor=None, mode='report', plains=None, card_layout='sheet', base_url='') -> bytes`

- [ ] **Step 1: Write failing tests for single complimentary-card PDF (`85×55 mm`), A4 multi-card sheet PDF (`8 cards/page`), visible redeem code, and embedded QR image**

Append to `tests/test_voucher_card_sales.py`:

```python
import fitz  # PyMuPDF (installed in requirements.txt)
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

from apps.exambank.services import code_exports


@pytest.mark.django_db
def test_complimentary_card_single_pdf_dimensions_visible_code_and_qr():
    sales = User.objects.create_user(email='pdfsales@passmark.test', password='x', role='sales', first_name='P', last_name='S')
    row, plain = access_codes.create(
        sales,
        sale_price='2.00',
        sale_currency='SLE',
        payment_method='cash',
        label='Sierra Leone Single-Exam Quick Pass',
        exam_types=['WASSCE', 'BECE'],
        valid_days=30,
    )
    qs = ExamAccessCode.objects.filter(pk=row.pk)
    pdf_bytes = code_exports.codes_to_pdf(
        qs,
        actor=sales,
        mode='vouchers',
        plains={row.pk: plain},
        card_layout='single',
        base_url='https://passmark.online',
    )
    assert pdf_bytes.startswith(b'%PDF-')
    doc = fitz.open(stream=pdf_bytes, filetype='pdf')
    assert doc.page_count == 1
    page = doc[0]
    # Verify exact complimentary card dimensions: 85mm x 55mm (within 1pt rounding)
    assert abs(page.rect.width - (85 * mm)) < 1.0
    assert abs(page.rect.height - (55 * mm)) < 1.0
    text = page.get_text()
    assert plain in text
    assert 'SLE 2.00' in text
    assert 'SCAN TO REDEEM' in text
    # Verify embedded QR code raster image exists on the card
    assert len(page.get_images()) >= 1


@pytest.mark.django_db
def test_complimentary_card_a4_sheet_pdf_paginates_8_cards_per_page():
    admin = User.objects.create_user(email='pdfadm@passmark.test', password='x', role='admin', first_name='A', last_name='P')
    results = access_codes.bulk_create(
        admin,
        count=10,
        sale_status='unsold',
        sale_price='2.00',
        sale_currency='SLE',
        label='School Voucher Pack',
    )
    plains = {r.pk: p for r, p in results}
    qs = ExamAccessCode.objects.filter(pk__in=list(plains))
    pdf_bytes = code_exports.codes_to_pdf(
        qs,
        actor=admin,
        mode='vouchers',
        plains=plains,
        card_layout='sheet',
        base_url='https://passmark.online',
    )
    doc = fitz.open(stream=pdf_bytes, filetype='pdf')
    # 8 complimentary cards (2x4) on page 1 + 2 cards on page 2 = 2 A4 pages
    assert doc.page_count == 2
    assert abs(doc[0].rect.width - A4[0]) < 1.0
    assert abs(doc[0].rect.height - A4[1]) < 1.0
    full_text = doc[0].get_text() + '\n' + doc[1].get_text()
    for plain in plains.values():
        assert plain in full_text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py -k "complimentary_card" -q`
Expected: FAIL (`TypeError: codes_to_pdf() got an unexpected keyword argument 'card_layout'`).

- [ ] **Step 3: Implement QR helpers and ReportLab `85×55 mm` complimentary-card renderer (`single` and `sheet` layouts) + updated CSV/XLSX/report sales columns**

In `apps/exambank/services/code_exports.py`:
1. Add `build_redeem_url(plain_code, base_url='')`:
   - Reads `base_url` or `getattr(settings, 'PASSMARK_PUBLIC_BASE_URL', 'https://passmark.online')`, strips trailing slash, and returns `f"{base}/pricing/?code={quote(str(plain_code).strip())}"`.
2. Add `qr_png_bytes(data: str) -> bytes` & `qr_data_uri(data: str) -> str` using `qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=1)`.
3. Implement `_draw_complimentary_card(c, x, y, code_obj, plain, *, org=None, base_url='', show_cut_marks=False)` drawing inside `(x, y, 85 * mm, 55 * mm)`:
   - Rounded card outline (`radius=2.5 * mm`), top `#0f172a` header strip (`11 * mm`), PassMark logo (`draw_logo`), `"PASSMARK ONLINE"`, category subtitle (`"EXAM ACCESS CARD"` / `"SUBSCRIPTION PASS"`), price badge (`f"{code_obj.sale_currency} {code_obj.sale_price:.2f}"` when `sale_price` is set else `"SCHOLARSHIP"`), and optional institution logo.
   - Left column (`51 * mm` wide): truncated plan/label heading, dashed highlight redeem-code box displaying `"REDEEM CODE"` and bold `Courier-Bold` `13pt` `plain`, exam scope + attempts summary, and validity/expiration line.
   - Right column (`25 * mm` wide): `22 * mm × 22 * mm` scannable QR image via `ImageReader(io.BytesIO(qr_png_bytes(redeem_url)))` + `"SCAN TO REDEEM"` caption.
   - Footer strip: clean host/path label (e.g. `passmark.online/pricing`) + `#<code_hint>`, with zero `localhost` hardcoding.
   - Optional dashed scissor trim marks at card corners when `show_cut_marks=True` on A4 sheets.
4. Update `codes_to_pdf(queryset, actor=None, mode='report', plains=None, card_layout='sheet', base_url='')`:
   - When `mode == 'vouchers'` and `card_layout == 'single'`: create `canvas.Canvas(buf, pagesize=(85 * mm, 55 * mm))`, draw one card per `85 × 55 mm` page (`c.showPage()`), and return `buf.getvalue()`.
   - When `mode == 'vouchers'` and `card_layout != 'single'` (default `'sheet'`): create `canvas.Canvas(buf, pagesize=A4)`, draw compact header banner at top of each A4 page, and place up to `8` cards (`2` columns × `4` rows of exact `85 × 55 mm` cards with `show_cut_marks=True`) per page.
5. Add sales columns (`Sale Status`, `Price`, `Currency`, `Payment Method`, `Sold At`) to `HEADERS`, `_code_row`, and the tabular `mode == 'report'` PDF table.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py tests/test_access_code_hash_only.py -q`
Expected: All PASS.

---

### Task 4: Voucher Sales & Print REST APIs + `/redeem/` & `/pricing/?code=` QR Redemption Flow

**Files:**
- Modify: `apps/exambank/access_views.py`
- Modify: `apps/exambank/views.py`
- Modify: `config/urls.py`
- Modify: `templates/billing/pricing.html`
- Test: `tests/test_voucher_card_sales.py`

**Interfaces:**
- Consumes: `access_codes` (`create`, `bulk_create`, `record_sale`), `exam_admin` (`can_manage_access_codes`, `code_scope`, `code_organization_for_write`, `is_sales`), `code_exports` (`codes_to_pdf`, `build_redeem_url`, `qr_data_uri`).
- Produces:
  - `CanManageAccessCodes` DRF permission (`sales`, `admin`, `superadmin`)
  - `POST /api/v1/exam-bank/codes/` & `POST /api/v1/exam-bank/codes/bulk-create/` (accepting sales fields, returning `code`, `redeem_url`, and `qr_data_uri`)
  - `POST /api/v1/exam-bank/codes/<uuid:pk>/record-sale/` & `POST /api/v1/exam-bank/codes/bulk-action/` (`action='record_sale'`)
  - `POST /api/v1/exam-bank/codes/print-new/` (accepting `card_layout: 'single' | 'sheet'` and `inline: true | false` with `X-Frame-Options: SAMEORIGIN`)
  - `GET /api/v1/exam-bank/codes/analytics/` (scoped, returning `sold_codes`, `unsold_codes`, `used_up_codes`, `revenue_by_currency`)
  - `GET /redeem/?code=...` redirecting to `/pricing/?code=<XXXXX-XXXXX>` and `/pricing/` pre-filling `voucherCode`.

- [ ] **Step 1: Write failing API, cross-agent isolation, `print-new` layout/inline header, and QR landing tests**

Append to `tests/test_voucher_card_sales.py`:

```python
from django.test import Client
from rest_framework.test import APIClient


def _api_client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.mark.django_db
def test_sales_and_admin_can_generate_single_and_bulk_codes_and_print_single_or_sheet_pdf():
    sales_a = User.objects.create_user(email='sa@passmark.test', password='x', role='sales', first_name='S', last_name='A')
    sales_b = User.objects.create_user(email='sb@passmark.test', password='x', role='sales', first_name='S', last_name='B')
    admin = User.objects.create_user(email='ad@passmark.test', password='x', role='admin', first_name='A', last_name='D')

    # Sales A creates a single SLE 2.00 POS code
    res = _api_client(sales_a).post('/api/v1/exam-bank/codes/', {
        'code_category': 'exam',
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'cash',
        'buyer_name': 'Aminata',
    }, format='json')
    assert res.status_code == 201, res.content
    data = res.json()
    assert data['sale_status'] == 'sold'
    assert data['sale_price'] == '2.00'
    assert data['code'] in data['redeem_url']
    assert data['qr_data_uri'].startswith('data:image/png;base64,')

    # Sales A cannot create complimentary codes via API
    bad = _api_client(sales_a).post('/api/v1/exam-bank/codes/', {
        'sale_status': 'complimentary',
    }, format='json')
    assert bad.status_code in (400, 403)

    # Sales A bulk-creates 3 SLE 2.00 codes and prints Single-Card inline PDF + Sheet PDF
    bulk = _api_client(sales_a).post('/api/v1/exam-bank/codes/bulk-create/', {
        'count': 3,
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'afrimoney',
    }, format='json')
    assert bulk.status_code == 201
    codes = [c['code'] for c in bulk.json()['codes']]
    assert len(codes) == 3

    single_pdf = _api_client(sales_a).post('/api/v1/exam-bank/codes/print-new/', {
        'codes': [codes[0]],
        'format': 'pdf',
        'card_layout': 'single',
        'inline': True,
    }, format='json')
    assert single_pdf.status_code == 200
    assert single_pdf['Content-Type'] == 'application/pdf'
    assert single_pdf['Content-Disposition'].startswith('inline;')
    assert single_pdf['X-Frame-Options'] == 'SAMEORIGIN'

    # Cross-agent isolation: Sales B cannot see Sales A's sold codes or print them
    assert _api_client(sales_b).get('/api/v1/exam-bank/codes/').json()['count'] == 0
    assert _api_client(sales_b).post('/api/v1/exam-bank/codes/print-new/', {
        'codes': [codes[0]], 'format': 'pdf',
    }, format='json').status_code == 404
    # Sales A analytics reports 4 sold codes = SLE 8.00; Sales B analytics reports 0
    ana_a = _api_client(sales_a).get('/api/v1/exam-bank/codes/analytics/').json()
    assert ana_a['sold_codes'] == 4
    assert any(r['currency'] == 'SLE' and Decimal(str(r['revenue'])) == Decimal('8.00') for r in ana_a['revenue_by_currency'])
    ana_b = _api_client(sales_b).get('/api/v1/exam-bank/codes/analytics/').json()
    assert ana_b['sold_codes'] == 0

    # Sales A cannot revoke a code (admin/superadmin only), while Admin can
    assert _api_client(sales_a).post(f"/api/v1/exam-bank/codes/{data['id']}/revoke/", {'reason': 'x'}, format='json').status_code == 403
    assert _api_client(admin).post(f"/api/v1/exam-bank/codes/{data['id']}/revoke/", {'reason': 'Admin revoke'}, format='json').status_code == 200


@pytest.mark.django_db
def test_record_sale_endpoint_and_qr_redeem_redirect_and_pricing_prefill():
    admin = User.objects.create_user(email='ad2@passmark.test', password='x', role='admin', first_name='A', last_name='D')
    sales = User.objects.create_user(email='sa2@passmark.test', password='x', role='sales', first_name='S', last_name='A')

    stock = _api_client(admin).post('/api/v1/exam-bank/codes/', {
        'sale_status': 'unsold',
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'label': 'Preprinted Card',
    }, format='json').json()
    assert stock['status'] == 'unsold'

    sold_res = _api_client(sales).post(f"/api/v1/exam-bank/codes/{stock['id']}/record-sale/", {
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'orange_money',
        'buyer_phone': '+23276000222',
    }, format='json')
    assert sold_res.status_code == 200
    assert sold_res.json()['sale_status'] == 'sold'
    assert sold_res.json()['status'] == 'active'

    # QR /redeem/?code=... normalizes whitespace/lowercase and redirects to /pricing/?code=XXXXX-XXXXX
    web = Client()
    raw_unformatted = '  ' + stock['code'].replace('-', '').lower() + ' '
    redir = web.get(f'/redeem/?code={raw_unformatted}')
    assert redir.status_code == 302
    assert redir['Location'] == f"/pricing/?code={stock['code']}"

    pricing_html = web.get(redir['Location']).content.decode('utf-8')
    assert 'URLSearchParams(window.location.search).get' in pricing_html or "URLSearchParams(location.search).get('code')" in pricing_html
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py -k "sales_and_admin_can_generate or record_sale_endpoint" -q`
Expected: FAIL (`403 Forbidden` for `sales_a` on `/api/v1/exam-bank/codes/`).

- [ ] **Step 3: Implement `CanManageAccessCodes`, `CodeViewSet` sales/print actions, `access_codes_admin_page` gate, `/redeem/` redirect, and `/pricing/?code=` prefill**

1. In `apps/exambank/access_views.py`:
   - Add `CanManageAccessCodes(BasePermission)` delegating to `exam_admin.can_manage_access_codes(request.user)`.
   - Update `CodeSerializer` fields to include `sale_status`, `sale_price`, `sale_currency`, `payment_method`, `buyer_name`, `buyer_phone`, `sale_reference`, `sold_by`, `sold_by_name`, `sold_at`, `created_by_name`.
   - Set `CodeViewSet.permission_classes = [IsAuthenticated, CanManageAccessCodes]`.
   - In `CodeViewSet.get_queryset()`:
     - Use `exam_admin.code_scope(ExamAccessCode.objects.select_related('organization', 'plan', 'sold_by', 'created_by'), self.request.user)`.
     - Support `?sale_status=...`, `?payment_method=...`, and align `?status=active|unsold|used_up|deactivated|expired|revoked|pending_activation` strictly with `access_codes.status_of()`.
   - In `CodeViewSet.create` & `bulk_create` (`permission_classes=[IsAuthenticated, CanManageAccessCodes]`):
     - Use `exam_admin.code_organization_for_write(request.user, requested)` (rejecting cross-org UUIDs from `sales` or org-scoped `admin`).
     - Pass `sale_status`, `sale_price`, `sale_currency`, `payment_method`, `buyer_name`, `buyer_phone`, `sale_reference` to `access_codes.create` / `bulk_create`.
     - Attach `code`, `redeem_url` (`code_exports.build_redeem_url(plain, base_url=_public_base(request))`), and `qr_data_uri` (for single create and batches `<= 25`).
   - Add `@action(detail=True, methods=['post'], url_path='record-sale')` calling `access_codes.record_sale(...)`.
   - Update `bulk_action` (`permission_classes=[IsAuthenticated, CanManageAccessCodes]`):
     - Scope `codes = self.get_queryset().filter(pk__in=code_ids)`.
     - Allow `action == 'record_sale'` for `sales`, `admin`, and `superadmin`; require `IsAdminOrAbove` (`request.user.has_role_or_above('admin') or request.user.is_superuser`) for `activate`, `deactivate`, `extend`, `revoke`.
   - Update `deactivate`, `reactivate`, `extend`, `revoke` detail actions to require `IsAdminOrAbove` (so both `admin` in their scope and `superadmin` can manage lifecycle, while `sales` gets `403`).
   - Update `analytics` & `export` to use `CanManageAccessCodes` and `self.get_queryset()` (scoped!), adding `sold_codes`, `unsold_codes`, `used_up_codes`, and `revenue_by_currency` to `analytics`.
   - Update `print_new`:
     - Scope lookup via `exam_admin.code_scope(ExamAccessCode.objects.select_related('organization', 'plan'), request.user)` — and for `sales`, restrict `print_new` to rows where `created_by=request.user` or `sold_by=request.user` so one sales agent cannot print unsold stock they didn't create/sell unless they created/sold it.
     - Read `card_layout = 'single' if str(request.data.get('card_layout', '')).lower() == 'single' else 'sheet'` and `inline = bool(request.data.get('inline'))`.
     - Pass `card_layout=card_layout, base_url=_public_base(request)` to `code_exports.codes_to_pdf(...)`, set `Content-Disposition: inline` when `inline` else `attachment`, and set `resp['X-Frame-Options'] = 'SAMEORIGIN'`.

2. In `apps/exambank/views.py` & `config/urls.py`:
   - Update `access_codes_admin_page(request)` to check `if not exam_admin.can_manage_access_codes(request.user): raise PermissionDenied`, and pass `'is_sales_only': exam_admin.is_sales(request.user)` and `'min_sle_price': '2.00'` into template context.
   - Add `redeem_code_redirect_view(request)` in `apps/exambank/views.py` normalizing `?code=` (`access_codes.display(norm)` when 10 valid chars, else stripped raw) and redirecting (`302`) to `/pricing/?code=<value>` (or `/pricing/` if empty), wired at `path('redeem/', exambank_views.redeem_code_redirect_view, name='redeem-code')` in `config/urls.py`.

3. In `templates/billing/pricing.html`:
   - Add `id="voucher-redeem-box"` on the voucher redemption section, read `const urlCode = (new URLSearchParams(location.search).get('code') || '').trim().toUpperCase();` on `pricingPage()` init to populate `voucherCode`, and smoothly scroll/focus the voucher input when `urlCode` is present.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py tests/test_superadmin_code_apis.py tests/test_access_code_hash_only.py -q`
Expected: All PASS.

---

### Task 5: Code Generator, Complimentary-Card Preview, Print & Share Console UI + Sidebar/Dashboard Wiring

**Files:**
- Modify: `templates/admin_tools/exam_access_codes.html`
- Modify: `templates/base.html`
- Modify: `templates/dashboard/index.html`
- Modify: `apps/core/views.py`
- Modify: `apps/core/quick_links.py`
- Modify: `tests/test_shell_chrome.py`
- Modify: `tests/test_nav_and_children_theme.py`
- Modify: `tests/test_voucher_card_sales.py`

**Interfaces:**
- Consumes: Task 4 APIs (`/api/v1/exam-bank/codes/`, `bulk-create/`, `<id>/record-sale/`, `print-new/`, `analytics/`, `export/`), `window.AlPdf.openBlob` / `Auth.apiFetch`, `plans` & `is_sales_only` template context.
- Produces: Complete `/admin-tools/exam-access-codes/` POS, Print (Single Complimentary Card `85×55 mm` & Multi-Card A4 Sheet), `AlPdf` preview, and Share console + role-gated navigation and dashboard entry points for `sales`, `admin`, and `superadmin`.

- [ ] **Step 1: Write failing UI, page gate, shell header, and navigation tests**

Append to `tests/test_voucher_card_sales.py`:

```python
@pytest.mark.django_db
@pytest.mark.parametrize('role,expected_status', [
    ('sales', 200),
    ('admin', 200),
    ('superadmin', 200),
    ('student', 403),
    ('teacher', 403),
    ('exam_reviewer', 403),
    ('auditor', 403),
])
def test_access_codes_console_page_gate_and_complimentary_card_ui(role, expected_status):
    u = User.objects.create_user(
        email=f'{role}.ui@passmark.test',
        password='Password@123',
        first_name='Role',
        last_name='Tester',
        role=role,
    )
    c = Client()
    c.force_login(u)
    resp = c.get('/admin-tools/exam-access-codes/')
    assert resp.status_code == expected_status
    if expected_status == 200:
        html = resp.content.decode('utf-8')
        assert '<header class="al-page-head">' in html
        assert 'al-page-head__title' in html
        assert 'accessCodeManager' in html
        assert 'card_layout' in html
        assert 'shareCode' in html
        assert 'record-sale' in html
        assert 'course_scholarship' not in html
        assert 'afrilumen' not in html.lower()

    # Dashboard also renders 200 cleanly for sales role with link to /admin-tools/exam-access-codes/
    if role == 'sales':
        dash = c.get('/dashboard/')
        assert dash.status_code == 200
        assert '/admin-tools/exam-access-codes/' in dash.content.decode('utf-8')
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_voucher_card_sales.py -k "access_codes_console_page_gate" -q`
Expected: FAIL (missing `<header class="al-page-head">`, `card_layout`, `shareCode`, `record-sale`, and `course_scholarship` still present in `exam_access_codes.html`).

- [ ] **Step 3: Implement Console UI, Complimentary-Card Preview/Print/Share Controls, Sidebar Role Gate, Dashboard Sales Banner, and CSS Build**

1. **`templates/base.html`:**
   - Add `html[data-role="sales"] .al-role-gated[data-roles~="sales"],` next to `exam_reviewer` (around line 1501 — outside `auth_base.html`'s mirrored blocks).
   - Add `{% trans "Sales" as t_en_sales %}` and `role_sales=t_en_sales` to `{% i18n_script "al-enums" ... %}`.
   - Right after `<!-- Oversight (auditors) -->` (and **before** `<!-- Admin tools -->` so `Admin tools` remains the final sidebar section), add:
     ```html
     <!-- Voucher Sales (sales) -->
     <div class="al-role-gated" data-roles="sales">
       <div>
         <div class="al-section-label">{% trans "Voucher Sales" %}</div>
         <a href="/admin-tools/exam-access-codes/" data-tip="{% trans 'Generate & sell voucher cards' %}"
            class="al-nav-link {% if request.path == '/admin-tools/exam-access-codes/' %}nav-active{% endif %}">
           <svg class="al-nav-icon w-4 h-4 shrink-0 text-emerald-500" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" d="M15.75 5.25a3 3 0 013 3m3 0a6 6 0 01-7.029 5.912c-.563-.097-1.159.026-1.563.43L10.5 17.25H8.25v2.25H6v2.25H2.25v-2.818c0-.597.237-1.17.659-1.591l6.499-6.499c.404-.404.527-1 .43-1.563A6 6 0 1121.75 8.25z"/></svg>
           <span class="al-nav-text">{% trans "Voucher Codes & Sales" %}</span>
         </a>
       </div>
     </div>
     ```
   - Inside `al-nav-exambank` (around line 2396), remove `{% if user.is_superuser or user.role == 'superadmin' %}` around `/admin-tools/exam-access-codes/` so both `admin` and `superadmin` see **Subscription & voucher codes** in Exam Management.

2. **`apps/core/quick_links.py`, `apps/core/views.py`, `templates/dashboard/index.html`:**
   - Add `'sales'` to `EVERYONE` in `apps/core/quick_links.py`, widen `/admin-tools/exam-access-codes/` in `QUICK_LINKS['admin']` from `('superadmin',)` to `('sales', 'admin', 'superadmin')`, and add a `'sales'` quick-link entry or `sales_kpis` in `apps/core/views.py::dashboard_view` (showing the sales agent's sold cards today, total `SLE` revenue, and a primary CTA button to `/admin-tools/exam-access-codes/` in `templates/dashboard/index.html`).

3. **`templates/admin_tools/exam_access_codes.html`:**
   - Replace legacy `<div class="mb-6">` header with standard `<header class="al-page-head">` & `<h1 class="al-page-head__title font-display font-bold text-2xl ...">` keeping `"Access Code Management"` in the title for backward compatibility, and replace raw hex badge/bar colors in `<style>` with `--t-*` design tokens.
   - Route all API requests through `Auth.apiFetch(...)` so both session-cookie and Bearer-JWT logins work identically.
   - Replace stale `course_scholarship` UI with `exam` (Exam Attempt Pack) and `subscription` (Time Subscription Pass), plus an **ExamPlan Preset selector** (auto-populating `Sierra Leone Single-Exam Quick Pass — SLE 2.00` or any active plan while allowing custom price `>= 2.00` for `SLE`, attempts, valid days, and all 6 supported `EXAM_TYPES`: `WASSCE`, `BECE`, `NPSE`, `JAMB`, `NECO`, `CUSTOM`).
   - Add **Sale Mode** (`Sell Now — POS` default and locked when `is_sales_only`, plus `Pre-Print Unsold Stock` and `Complimentary Scholarship` for `admin`/`superadmin`), currency (`SLE` default), unit price (`min="2.00"` when `SLE`), live total calculation (`count × price`), payment method (`Cash`, `Orange Money`, `Afrimoney`, `Bank Transfer`, `POS`), buyer name, buyer phone, and payment reference.
   - Add **Record Sale Modal (`#xc-sale-modal`)** and row/bulk **"Record Sale"** action for `unsold` stock.
   - Upgrade **Generated Cards Modal (`#xc-new-modal`)** with:
     - Aspect-accurate complimentary-card visual preview cards (`85:55` ratio) showing PassMark Online header, `SLE` price pill, bold `XXXXX-XXXXX` redeem code, and scannable `qr_data_uri` image (or redeem link).
     - Batch print buttons: **Print Single-Card PDF (`85×55 mm`)**, **Preview Single-Card PDF (`AlPdf`)**, **Print Multi-Card Sheet (`A4 · 8/page`)**, **Preview Sheet (`AlPdf`)**, **Excel**, **CSV**, **Copy All**.
     - Per-card actions: **Single Card PDF** (`downloadNew('pdf', 'single', [n.code])`), **Share** (`shareCode(n)` offering native `navigator.share` with single-card PDF file / text fallback + WhatsApp `wa.me` + SMS `sms:` + Copy Redeem Link), and **Copy Code**.
     - Also expose **Print Card** and **Share** buttons directly on table rows while `revealedCodes[c.id]` is held in the current browser session.

4. **Update shell/nav invariant tests & rebuild Tailwind CSS:**
   - Update `tests/test_shell_chrome.py` (`test_role_nav_is_known_at_first_paint`) to include `'sales'` in the expected `gated` list and `html[data-role="sales"]` check.
   - Update `tests/test_nav_and_children_theme.py` (`test_admin_tools_submenus_hold_their_links_with_role_gates`) to exclude `{'sales'}` alongside `{'auditor'}` when counting `Admin tools` submenu copies and assert the standalone `sales` nav link.
   - Run `npm run build:css`, bump `?v=` on `tailwind.css` in `templates/base.html` if `tailwind.css` changed, and run `.\venv\Scripts\python.exe manage.py verify_audit_chain`.

- [ ] **Step 4: Run full verification loop**

Run:
- `.\venv\Scripts\python.exe manage.py check`
- `.\venv\Scripts\python.exe manage.py makemigrations --check --dry-run`
- `.\venv\Scripts\python.exe manage.py verify_audit_chain`
- `.\venv\Scripts\python.exe -m pytest -q`

Expected: Zero system/migration warnings, valid audit hash chain, and 100% of the test suite passing (`1,252+` tests, `0` failed).
