# Complimentary-Card Voucher Generator, QR Print, Sales Role & SLE 2.00+ Sales Ledger — Design Specification

**Date:** 2026-12-14  
**Status:** Draft — Pending User Review  
**Apps Touched:** `apps.accounts`, `apps.exambank`, `apps.billing`, `apps.core` (strictly within the 7-app PassMark Online core)

---

## 1. Purpose & Success Criteria

Enable PassMark Online (`passmark.online`) to generate, sell, record, share, and print physical/digital examination and subscription voucher cards shaped like a standard complimentary card (`85 mm × 55 mm`), starting from **2 Sierra Leone Leone (`SLE 2.00`)**.

### Core Requirements
1. **Complimentary-Card Print Format (`85 mm × 55 mm`):**
   - Each card displays PassMark Online branding (plus optional institution logo), plan/entitlement summary, price badge (e.g., `SLE 2.00`), the **visible 10-character redeem code** (`XXXXX-XXXXX`), and a **scannable QR code** linking directly to PassMark Online's code redemption flow with the code pre-filled.
   - Supports **Single-Card PDF print** (`85 mm × 55 mm` standalone card page) and **Multi-Card A4 Sheet PDF print** (`2 × 4 = 8` complimentary cards per A4 sheet with dashed cut guides), for either a single generated code or batches up to 500 codes.
   - Supports in-page PDF preview via PassMark's `AlPdf` viewer (`?inline=1`, `X-Frame-Options: SAMEORIGIN`) as well as direct download (`attachment`).
2. **Code Sharing:**
   - Authorized generators (`sales`, `admin`, `superadmin`) can share newly generated codes directly via Web Share API (including the single-card PDF file where supported), WhatsApp, SMS, Copy Redeem Link, or Copy Code.
3. **Role-Based Generation & Access (`sales`, `admin`, `superadmin`):**
   - Introduce a dedicated `sales` user role (`User.ROLE_SALES = 'sales'`).
   - `sales`, `admin`, and `superadmin` accounts can generate single or multiple codes, print single/multi-card PDFs, and share codes.
   - `sales` accounts operate in **Direct POS Sale** mode (`sale_status = 'sold'`, price `>= SLE 2.00` for `SLE`) and view/manage their own generated/sold codes plus mark assigned `unsold` stock as `sold`.
   - `admin` (scoped to their `organization`, or platform-wide when `organization` is `None`) and `superadmin` can generate **Direct POS Sales** (`sold`), **Pre-Printed Unsold Stock** (`unsold`), or **Complimentary Scholarship Codes** (`complimentary`), mark `unsold` stock as `sold`, and oversee sales records in their scope.
4. **Sales Recording & Minimum `SLE 2.00` Pricing:**
   - Every sold voucher records `sale_status = 'sold'`, `sale_price`, `sale_currency` (default `'SLE'`), `payment_method`, optional `buyer_name`, `buyer_phone`, `sale_reference`, `sold_by`, and `sold_at`.
   - Any paid/stock code priced in Sierra Leone currency (`SLE`) enforces `sale_price >= 2.00`.
   - `apps.billing.services.seed_default_plans()` seeds an official **`SLE 2.00` Sierra Leone Single-Exam Quick Pass** (`sl-single-exam-2sle`, `1` timed CBT exam sitting, valid `30` days) alongside existing plans, while also allowing custom price/entitlement configurations (`>= SLE 2.00`).
5. **Pre-Printed Stock Gate & Automatic Deactivation Upon Use:**
   - Codes in `sale_status = 'unsold'` **cannot be redeemed** until their sale is recorded (`sale_status = 'sold'`).
   - Once a code reaches its redemption limit (`redemptions >= max_redemptions`; default `max_redemptions = 1` for `sold` and `unsold` cards), `redeem(...)` atomically sets `is_active = False` (`deactivated_at = now`, `deactivate_reason = 'used_up'`) inside the redemption transaction so a used code is **never active**.

---

## 2. Data Model & Migrations

### 2.1 `apps.accounts.models.User`
Add `ROLE_SALES = 'sales'` (`_('Sales')`) to `User.ROLE_CHOICES`:
- **`role_hierarchy_level` / `has_role_or_above`:** Place `ROLE_SALES` at level `2` (same non-academic tier as `ROLE_PARENT` and `ROLE_AUDITOR`, strictly below `ROLE_TEACHER = 3` and `ROLE_ADMIN = 4`). This guarantees `sales` users never pass `IsTeacherOrAbove` or `IsAdminOrAbove` on unrelated endpoints.
- **Demo Account (`seed_role_accounts.py`):** Seed `sales.demo@passmark.test` (`Sales@12345`, `first_name='Sorie'`, `last_name='Sales'`, `role=User.ROLE_SALES`, `is_staff=False`, `is_superuser=False`, `organization=None` by default; `User` admin console also allows assigning an `organization` to an institution-scoped sales agent).

### 2.2 `apps.exambank.models.ExamAccessCode`
Extend `ExamAccessCode` (`db_table = 'exam_access_codes'`) with sales ledger fields:

| Field | Type | Default / Null | Purpose |
|---|---|---|---|
| `sale_status` | `CharField(max_length=16, choices=SALE_STATUS_CHOICES, db_index=True)` | `'complimentary'` | `'complimentary'` (free scholarship), `'unsold'` (pre-printed stock awaiting sale), `'sold'` (paid & recorded) |
| `sale_price` | `DecimalField(max_digits=12, decimal_places=2)` | `null=True, blank=True` | Unit price for this code (required `>= 2.00` when `sale_status in ('sold', 'unsold')` and `sale_currency == 'SLE'`; `> 0` for other currencies) |
| `sale_currency` | `CharField(max_length=3)` | `'SLE'` | ISO currency code (`SLE`, `NGN`, `GHS`, `USD`, `GBP`, `EUR`) |
| `payment_method` | `CharField(max_length=24, choices=PAYMENT_METHOD_CHOICES)` | `blank=True, default=''` | `'cash'`, `'orange_money'`, `'afrimoney'`, `'bank_transfer'`, `'pos'`, or `''` (when `complimentary` or `unsold`) |
| `buyer_name` | `CharField(max_length=150)` | `blank=True, default=''` | Optional customer name recorded at POS |
| `buyer_phone` | `CharField(max_length=32)` | `blank=True, default=''` | Optional customer phone for receipt/SMS reference |
| `sale_reference` | `CharField(max_length=80)` | `blank=True, default=''` | Optional mobile-money / POS / receipt reference |
| `sold_by` | `ForeignKey(settings.AUTH_USER_MODEL, on_delete=SET_NULL, related_name='sold_access_codes')` | `null=True, blank=True` | Staff/sales account that recorded the sale |
| `sold_at` | `DateTimeField(db_index=True)` | `null=True, blank=True` | Timestamp when the code was marked `sold` |

- Backwards compatibility: Existing `ExamAccessCode` rows default cleanly to `sale_status = 'complimentary'`, remaining redeemable without migration disruption.
- Plaintext invariant preserved: `ExamAccessCode` continues to store **only** `code_hash` (salted HMAC-SHA256) and `code_hint` (last 3 chars). Plaintext codes exist solely in the creation HTTP response and client-held memory for immediate printing/sharing.

### 2.3 `apps.billing.services.seed_default_plans`
Add starter plan at `sort_order = 0`:
- `code = 'sl-single-exam-2sle'`
- `name = 'Sierra Leone Single-Exam Quick Pass'`
- `description = '1 official-duration timed CBT mock exam sitting (WASSCE, BECE, or NPSE), valid for 30 days.'`
- `plan_kind = ExamPlan.KIND_PACK`, `billing_interval = ExamPlan.INTERVAL_ONE_TIME`, `valid_days = 30`, `attempts_count = 1`
- `price = Decimal('2.00')`, `currency = 'SLE'`, `country_focus = 'SL'`, `exam_types = ['WASSCE', 'BECE', 'NPSE']`, `is_featured = True`

Also ensure `ExamPlan` admin creation/editing accepts any positive price starting from `0.01` (with `SLE 2.00` explicitly supported across billing and voucher generation).

---

## 3. Permissions, Scoping & Code Lifecycle Rules

### 3.1 Authorization Matrix (`apps/exambank/services/exam_admin.py` & `apps/exambank/access_views.py`)

Define `can_manage_access_codes(user)` (used by both the `/admin-tools/exam-access-codes/` page gate and `CanManageAccessCodes` DRF permission):
- Must be authenticated, `is_active=True`, `status='active'`, not locked, and not belonging to a suspended `Organization`.
- Allowed roles: `superadmin` (or `is_superuser`), `admin`, `sales`.

**Row & Tenant Scoping (`code_scope(qs, user)`):**
- **Platform staff (`superadmin`, or `admin` with `organization_id=None`):** Sees all `ExamAccessCode` rows across the platform; may optionally set `organization`.
- **Institution `admin` (`role='admin'` with `organization_id != None`):** Sees and creates rows strictly for `user.organization`; cannot create platform-wide rows.
- **`sales` account (`role='sales'`):**
  - If `user.organization_id` is set: scoped to `organization_id = user.organization_id`, and sees codes where `created_by = user` OR `sold_by = user` OR `sale_status = 'unsold'` within that organization (so an institution sales agent can also sell pre-printed unsold stock belonging to their institution).
  - If `user.organization_id` is `None` (platform sales agent): sees platform codes (`organization__isnull=True`) where `created_by = user` OR `sold_by = user` OR `sale_status = 'unsold'`.
  - **Write constraints for `sales`:**
    - On `create` / `bulk_create`: `sale_status` is forced/validated to `'sold'` (cannot mint `'complimentary'` free codes or `'unsold'` stock).
    - `code_type` for `sold`/`unsold` codes cannot be `'unlimited_shared'` (every sold complimentary card is for one buyer: `'limited'` with `max_redemptions = 1` by default, or `'unlimited_single'` with `max_redemptions = 1` and unlimited attempts during `valid_days`).
    - Cannot call `revoke`, `reactivate`, or `extend`; may call `record_sale` on `unsold` codes in their scope and `print_new` / `export` / `analytics` on their scoped queryset.

### 3.2 Pricing & Sale Validation (`apps/exambank/services/access_codes.py`)
- Minimum price constant: `MIN_SLE_SALE_PRICE = Decimal('2.00')`.
- When `sale_status in ('sold', 'unsold')`:
  - If `plan` is provided and `sale_price` is omitted/blank, inherit `sale_price = plan.price` and `sale_currency = plan.currency`.
  - `sale_currency` must be one of `('SLE', 'NGN', 'GHS', 'USD', 'GBP', 'EUR')` (default `'SLE'`).
  - If `sale_currency == 'SLE'` and `sale_price < Decimal('2.00')`: raise `CodeError('price_below_minimum_sle', 400, field='sale_price')`.
  - For non-`SLE` currencies, `sale_price` must be `> Decimal('0.00')`, else `CodeError('invalid_sale_price', 400, field='sale_price')`.
- When `sale_status == 'sold'`:
  - `payment_method` is required (`'cash'`, `'orange_money'`, `'afrimoney'`, `'bank_transfer'`, `'pos'`), else `CodeError('payment_method_required', 400, field='payment_method')`.
  - `sold_by = actor`, `sold_at = now`.
- **`record_sale(actor, code, *, sale_price=None, sale_currency=None, payment_method, buyer_name='', buyer_phone='', sale_reference='', request=None)`:**
  - Locks `ExamAccessCode` with `select_for_update()`.
  - Refuses if `revoked_at` is set (`already_revoked`), `status_of(code) in ('expired', 'used_up')`, or `sale_status == 'sold'` (`already_sold`, HTTP `409`).
  - Applies price validation (`>= 2.00 SLE`), sets `sale_status = 'sold'`, `sold_by = actor`, `sold_at = now`, saves, and writes a tamper-evident `AuditLog` entry (`EXAM_CODE_SALE_RECORDED`).

### 3.3 Redemption Gate & Auto-Deactivation (`access_codes.py`)
1. **`status_of(code, now=None)`:**
   - `revoked` if `code.revoked_at`
   - `used_up` if `code.max_redemptions is not None and code.redemptions >= code.max_redemptions` *(checked before `not code.is_active` so used-up codes that were auto-deactivated clearly report `'used_up'` while `code.is_active` is `False`!)*
   - `deactivated` if `not code.is_active`
   - `expired` if `code.expires_at and code.expires_at <= now`
   - `pending_activation` if `code.starts_at and code.starts_at > now`
   - `unsold` if `code.sale_status == ExamAccessCode.SALE_UNSOLD`
   - `active` otherwise.
2. **Inside `redeem(...)` (`transaction.atomic()`):**
   - Because `status_of(code, now)` returns `'unsold'` for `SALE_UNSOLD` stock, `if st != 'active': refusal = (code, st)` automatically blocks redemption of unsold cards, recording `'unsold'` in `EXAM_CODE_REDEEM_REFUSED` audit log while returning generic `'code_invalid'` (`400`) to the caller.
   - When a finite-redemption code (`max_redemptions is not None`) is redeemed, after incrementing `redemptions`:
     - If `code.redemptions >= code.max_redemptions`, immediately update `is_active = False`, `deactivated_at = now`, `deactivate_reason = 'Automatically deactivated after redemption'` in the same transaction.
     - Thus any used single-use card immediately has `is_active == False` and `status == 'used_up'`, and `reactivate(...)` refuses to reactivate a `used_up` code (`CodeError('code_used_up', 409)`).

---

## 4. Complimentary-Card PDF Renderer & QR Redemption

### 4.1 QR Redemption URL & One-Tap Landing
- **Helper `build_redeem_url(plain_code, request=None)`:**
  - Base URL resolved from `settings.PASSMARK_PUBLIC_BASE_URL` (or `request.build_absolute_uri('/')` in local/dev when `PASSMARK_PUBLIC_BASE_URL` is unset or localhost matches request host).
  - Target URL: `<base>/pricing/?code=<XXXXX-XXXXX>` (plus a lightweight `/redeem/` view in `config/urls.py` that redirects `/redeem/?code=XYZ` → `/pricing/?code=XYZ` for short manual/QR links).
- **Frontend `/pricing/` (`templates/billing/pricing.html`):**
  - On `init()`, read `new URLSearchParams(window.location.search).get('code')`.
  - If present, normalize and pre-fill `this.voucherCode`, smoothly scroll/focus `#voucher-redeem-box`, and show a clear prompt so the learner can click **Redeem Access Code** immediately (or if not signed in, clicking Redeem redirects to `/login/?next=/billing/%3Fcode%3D...` where `templates/billing/my_billing.html` already pre-fills `code`).

### 4.2 ReportLab Complimentary-Card Drawing (`apps/exambank/services/code_exports.py`)
Standard ISO complimentary / business card dimensions: **`CARD_W = 85 * mm`, `CARD_H = 55 * mm`**.

Each card draws:
1. **Card Frame:** Rounded border (`#cbd5e1` stroke, `#ffffff` card fill) with an `#0f172a` dark slate header band (`11 * mm` tall).
2. **Header Band:**
   - Left: PassMark Online mark (`draw_logo`, `7 * mm × 7 * mm`) + `"PASSMARK ONLINE"` (`Helvetica-Bold`, `8.5pt`, white) and subtitle (`"EXAM ACCESS CARD"` or `"SUBSCRIPTION PASS"`, `5.5pt`, `#94a3b8`).
   - Right: Price / tier pill (e.g., `"SLE 2.00"` when `sale_price` is set, or `"SCHOLARSHIP"` when complimentary) + optional institution logo (`6.5 * mm`).
3. **Left Body (`x = 4 * mm` to `55 * mm`):**
   - Plan / Label line (`Helvetica-Bold`, `7.5pt`, `#0f172a`, truncated cleanly to 1 line, e.g., `Sierra Leone Single-Exam Quick Pass`).
   - Dashed highlight box (`50 * mm × 13 * mm`, fill `#f8fafc`, stroke `#1e40af`) containing:
     - Micro-label `"REDEEM CODE"` (`5pt`, `#475569`)
     - Visible code **`XXXXX-XXXXX`** (`Courier-Bold`, `13pt`, `#1e3a8a`, letter-spaced for effortless reading).
   - Metadata lines (`6pt`, `#475569`):
     - Scope & allowance: e.g., `WASSCE, BECE, NPSE · 1 Timed Exam` (or `Unlimited · 30 Days`).
     - Validity: `Valid: 30 days` / `Expires: YYYY-MM-DD` (or `No expiry`).
4. **Right Body (`x = 57 * mm` to `82 * mm`):**
   - High-contrast PNG QR code (`23 * mm × 23 * mm`, `qrcode.constants.ERROR_CORRECT_M`, `box_size=8`, `border=1`) encoding `build_redeem_url(plain_code, request=request)`.
   - Caption beneath QR: `"SCAN TO REDEEM"` (`Helvetica-Bold`, `5.5pt`, `#0f172a`, centered).
5. **Footer Strip (`4.5 * mm` at bottom):**
   - Left: Human-readable redeem instructions (`"Redeem at passmark.online/pricing"`).
   - Right: Reference hint (`#<code_hint>`).

### 4.3 Two PDF Print Layouts (`codes_to_pdf(..., mode='vouchers', card_layout='sheet'|'single')`)
1. **`card_layout == 'single'` (Single Complimentary Card PDF):**
   - `canvas.Canvas(buf, pagesize=(85 * mm, 55 * mm))` — exact complimentary-card page size!
   - Each code in `queryset` gets its own `85 mm × 55 mm` page (`1` page for a single code, `N` pages if printing multiple individual cards on a card/thermal printer or sharing a single card PDF).
2. **`card_layout == 'sheet'` (A4 Multi-Card Sheet PDF):**
   - `canvas.Canvas(buf, pagesize=A4)` (`210 mm × 297 mm`).
   - Compact top sheet header (`14 mm` tall): PassMark logo, `"PassMark Online — Printable Access Cards"`, actor, timestamp, page number.
   - **`2 × 4` grid (`8` exact `85 mm × 55 mm` complimentary cards per A4 page):**
     - Horizontal margins: `15 mm` left/right, `10 mm` column gap (`15 + 85 + 10 + 85 + 15 = 210 mm`).
     - Vertical spacing: `4` rows × `55 mm` + `6 mm` row gaps, with light dashed crop/scissor trim marks around each `85 × 55 mm` card boundary.

---

## 5. REST API & Console UI Flows

### 5.1 API Changes (`apps/exambank/access_views.py`)
- **`CodeSerializer`:** Expose `sale_status`, `sale_price`, `sale_currency`, `payment_method`, `buyer_name`, `buyer_phone`, `sale_reference`, `sold_by`, `sold_by_name`, `sold_at`, `created_by_name`.
- **`CodeViewSet` (`permission_classes = [IsAuthenticated, CanManageAccessCodes]`):**
  - `GET /api/v1/exam-bank/codes/` — adds filters `?sale_status=sold|unsold|complimentary`, `?payment_method=...`, and `?status=unsold` (while ensuring `?status=active` excludes `sale_status='unsold'` and `?status=deactivated` excludes `used_up` rows where `max_redemptions` is reached, matching `status_of()` identically); scoped via `exam_admin.code_scope(...)`.
  - `POST /api/v1/exam-bank/codes/` — single code creation (`sales`, `admin`, `superadmin`) accepting `plan`, `sale_status`, `sale_price`, `sale_currency`, `payment_method`, `buyer_name`, `buyer_phone`, `sale_reference`, plus existing entitlement rules. Response includes ephemeral `code`, `redeem_url`, and `qr_data_uri` (base64 PNG via `qrcode`, never stored in DB) for instant on-screen card preview and sharing without external JS dependencies.
  - `POST /api/v1/exam-bank/codes/bulk-create/` — widened from `IsSuperadminOnly` to `CanManageAccessCodes` (`1..500` codes; enforces `sales` POS rules when caller is `sales`), returning `code` and `redeem_url` on each item (plus `qr_data_uri` for batches `<= 25` and on-demand `/print-new/` PDF for all batches up to `500`).
  - `POST /api/v1/exam-bank/codes/<id>/record-sale/` — records sale of an `unsold` code (`sale_price >= 2.00 SLE`, `payment_method`, buyer fields).
  - `POST /api/v1/exam-bank/codes/bulk-action/` — `record_sale` allowed for `CanManageAccessCodes` on scoped `unsold` codes; `activate`, `deactivate`, `extend`, `revoke` require `admin` or `superadmin` (`IsAdminOrAbove` scoped to org/platform).
  - `POST /api/v1/exam-bank/codes/print-new/` — accepts `{codes: [...], format: 'pdf'|'csv'|'xlsx', card_layout: 'single'|'sheet', inline: true|false}`. When `format == 'pdf'`:
    - `Content-Disposition: inline` if `inline` is truthy, else `attachment`,
    - `X-Frame-Options: SAMEORIGIN` so `AlPdf` can preview it inline.
  - `GET /api/v1/exam-bank/codes/analytics/` — widened to `CanManageAccessCodes` (scoped via `code_scope`), adding `sold_codes_count`, `unsold_codes_count`, `used_up_codes_count`, and `revenue_by_currency` (e.g., `[{'currency': 'SLE', 'total': '240.00', 'count': 45}]`).
  - `GET /api/v1/exam-bank/codes/export/` — widened to `CanManageAccessCodes` (scoped via `code_scope`), exporting tabular reports (`pdf`, `xlsx`, `csv`) including sales columns (`Sale Status`, `Price`, `Currency`, `Payment Method`, `Buyer`, `Sold By`, `Sold At`).

### 5.2 Console & Navigation UI
1. **Navigation & Dashboard (`templates/base.html`, `apps/core/views.py`, `apps/core/quick_links.py`):**
   - Show **Voucher Codes & Sales** (`/admin-tools/exam-access-codes/`) in the sidebar and quick links for `sales`, `admin`, and `superadmin`.
   - On `/dashboard/`, `sales` users land on a clean role-aware sales home or redirect/quick-action card pointing directly to `/admin-tools/exam-access-codes/`.
   - Allow `admin` / `superadmin` in `/admin-tools/users/` (`apps/accounts/user_admin.py`) to create and assign users with `role = 'sales'`.
2. **Code Generator, Print & Share Console (`templates/admin_tools/exam_access_codes.html`):**
   - Uses standard `<header class="al-page-head">` & `<h1 class="al-page-head__title">` and `--t-*` design tokens (`CLAUDE.md` §0 Invariants 4 & 5), and routes all API calls through `Auth.apiFetch`.
   - **KPI Cards:** Total Codes, Sold Revenue (`SLE` primary + secondary currencies), Active Ready Codes, Unsold Stock, Used / Inactive Codes, Total Redemptions.
   - **Generate / Sell Modal (`#xc-gen-modal`):**
     - **Sale Mode:** `Sell Now (POS)` (default; locked for `sales`), `Pre-Print Unsold Stock` (`admin`/`superadmin`), `Complimentary Free` (`admin`/`superadmin`).
     - **Plan Preset Picker:** Lists active `ExamPlan` items (highlighting `Sierra Leone Single-Exam Quick Pass — SLE 2.00`), auto-filling price, currency, category, attempts, valid days, and exam types; allows customizing price (`min="2.00"` when `SLE`) and entitlement fields.
     - **Quantity:** `1` (Single Code) up to `500` (Multiple Codes).
     - **POS Payment Details (when `Sell Now`):** Currency (`SLE` default), Unit Price (`>= 2.00`), Live Total Display (`count × unit_price`), Payment Method (`Cash`, `Orange Money`, `Afrimoney`, `Bank Transfer`, `POS`), Buyer Name, Buyer Phone, Payment Reference.
   - **Generated Complimentary Cards Modal (`#xc-new-modal`):**
     - Visual complimentary-card preview for generated code(s) showing the visible `XXXXX-XXXXX` code, `SLE` price pill, and client-rendered QR / redeem URL.
     - **Print & Preview Controls:**
       - *Print Single Card PDF (`85×55 mm`)* + *Preview Card (`AlPdf`)*
       - *Print Multi-Card Sheet PDF (`A4 · 8 cards/page`)* + *Preview Sheet (`AlPdf`)*
       - *Download Excel / CSV* & *Copy All*
     - **Per-Code Row Actions:** *Single Card PDF*, *Share* (Web Share API with PDF file fallback to text/URL, WhatsApp, SMS, Copy Link), *Copy Code*.
   - **Record Sale Modal (`#xc-sale-modal`):**
     - Triggered from any `unsold` row (or bulk selection of `unsold` rows) to record payment (`>= SLE 2.00`) and activate the card for buyer redemption.

---

## 6. Testing & Verification Plan

Automated tests in `tests/test_voucher_card_sales.py` (plus existing full suite regression check):
1. **Role & Permission Gates:**
   - `sales`, `admin` (org-scoped & platform), and `superadmin` can access `/admin-tools/exam-access-codes/` and create single + multiple codes; `student`, `teacher`, `exam_reviewer`, `auditor`, `parent` receive `403`.
   - `sales` cannot create `complimentary` or `unsold` codes, cannot set `code_type='unlimited_shared'`, cannot revoke codes, and cannot view another sales agent's sold codes.
2. **`SLE 2.00` Minimum Price Enforcement & Starter Plan:**
   - `SLE 1.99` and `SLE 0.00` on `sold` / `unsold` codes fail with `400` (`price_below_minimum_sle`).
   - `SLE 2.00` succeeds and records `sale_price = 2.00`, `sale_currency = 'SLE'`, `payment_method`, `sold_by`, `sold_at`, and `AuditLog`.
   - `seed_default_plans()` creates `sl-single-exam-2sle` at `SLE 2.00`.
3. **Stock Lifecycle & Automatic Deactivation on Use:**
   - `unsold` code redemption fails with `400` (`code_invalid`) and logs `EXAM_CODE_REDEEM_REFUSED` (`reason='unsold'`).
   - `POST /api/v1/exam-bank/codes/<id>/record-sale/` (`SLE 2.00`, `cash`) marks the code `sold` (`409` if called twice).
   - Redeeming the `sold` code creates `ExamAccessGrant` AND atomically sets `code.is_active = False`, `code.redemptions = 1`, `status_of(code) == 'used_up'`.
   - Second redemption attempt or `reactivate` attempt on a `used_up` code is refused.
4. **Complimentary-Card PDF Dimensions & QR Code Verification:**
   - `print-new` with `card_layout='single'` produces a valid `%PDF-` whose page MediaBox equals `85 mm × 55 mm` (`~240.94 pt × 155.91 pt`, 1 page per code) and embeds the visible plain code string + QR image stream.
   - `print-new` with `card_layout='sheet'` for 10 codes produces a `2`-page A4 PDF (`595.27 pt × 841.89 pt`, 8 cards on page 1 + 2 cards on page 2).
   - `inline=true` returns `Content-Disposition: inline` and `X-Frame-Options: SAMEORIGIN`.
5. **QR Landing & Full Suite Invariants:**
   - `/redeem/?code=XXXXX-XXXXX` redirects to `/pricing/?code=XXXXX-XXXXX`, and `/pricing/` renders `?code=` prefill wiring.
   - `python manage.py check`, `python manage.py makemigrations --check --dry-run`, `python manage.py verify_audit_chain`, and full `pytest -q` pass with zero regressions.
