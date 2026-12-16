# PassMark Online — FAQ System & Front-Page / Shell UI Polish Design

**Date:** 2026-12-15
**Status:** Approved for planning
**Scope:** Admin-managed FAQ subsystem (`/faq/`, homepage preview, `/admin-tools/faq/`) + targeted front-page and system shell UI/UX improvements.

---

## 1. Goals & Constraints

### Goals
1. Provide a fast, searchable, accessible **Frequently Asked Questions** experience for candidates, parents, teachers, schools, and voucher buyers at `/faq/` and as a curated preview on `/`.
2. Give platform administrators (`admin`, `superadmin`) a clean, audited management console at `/admin-tools/faq/` pre-seeded with realistic PassMark Online FAQs.
3. Improve front-page clarity and conversion flow (`templates/index.html`) and system-wide discoverability (`public_header.html`, `public_footer.html`, `base.html`, `command_palette.html`) without breaking any existing theme, accessibility, or test invariants.

### Engineering Constraints (from `CLAUDE.md` & `THEME.md`)
- Stay strictly within the existing 7-app architecture (`apps.core` owns `FAQItem` and its views/service).
- Use `--t-*` design tokens and logical RTL properties (`ps-*`, `pe-*`, `ms-*`, `me-*`, `inset-inline-*`); zero raw hex in new component CSS.
- Preserve the verbatim CSS sync invariant between `templates/base.html` and `templates/accounts/auth_base.html` (`tests/test_ui_primitives.py`).
- Use `<header class="al-page-head">` and `<h1 class="al-page-head__title">` on `/admin-tools/faq/` (`tests/test_shell_chrome.py`).
- Record all admin FAQ mutations via `apps.accounts.audit_chain.record_admin_action(...)`.
- Zero `Afrilumen` or `Offline-First` copy leaks (`tests/test_passmark_pages.py`).
- Render FAQ answers safely as plain text with paragraph/line breaks (no `|safe` raw HTML), preventing stored XSS.
- Support Light, Dark, and High-Contrast themes on public pages, and all 5 themes + reduced-motion (`prefers-reduced-motion: reduce` and `html[data-motion="reduce"]`) in the app shell.

---

## 2. Data Model, Caching & Seed Data (`apps.core`)

### 2.1 `FAQItem` Model (`apps/core/models.py`)
Table: `faq_items`

| Field | Type | Notes |
|-------|------|-------|
| `id` | `UUIDField` | Primary key, default `uuid.uuid4`, `editable=False` |
| `category` | `CharField(max_length=32)` | Indexed choices: `exams`, `vouchers`, `billing`, `accounts`, `technical` |
| `question` | `CharField(max_length=255)` | Required, stripped single-line question |
| `answer` | `TextField` | Required, plain text rendered with `linebreaks` |
| `display_order` | `PositiveIntegerField(default=0)` | Indexed ascending sort key |
| `is_active` | `BooleanField(default=True)` | Indexed visibility toggle |
| `show_on_homepage` | `BooleanField(default=False)` | Indexed pin for homepage `#faq` preview |
| `created_by` | `ForeignKey(User, SET_NULL, null=True, blank=True)` | `related_name='created_faqs'` |
| `updated_by` | `ForeignKey(User, SET_NULL, null=True, blank=True)` | `related_name='updated_faqs'` |
| `created_at` | `DateTimeField(auto_now_add=True)` | Creation timestamp |
| `updated_at` | `DateTimeField(auto_now=True)` | Last update timestamp |

- `Meta.ordering = ['display_order', 'created_at']`
- Composite index: `['is_active', 'show_on_homepage', 'display_order']`
- Category choices:
  - `exams`: `"Exams & CBT Practice"`
  - `vouchers`: `"Vouchers & Vendors"`
  - `billing`: `"Plans & Payments"`
  - `accounts`: `"Accounts & Schools"`
  - `technical`: `"Reports & Technical Help"`

### 2.2 Service & Caching (`apps/core/faq.py`)
- Cache key `faq_public_v1`, TTL `300` seconds.
- `clear_cache()` connected to `post_save` and `post_delete` signals on `FAQItem`.
- `get_public_faqs()` returns a list of serialized dicts `{id, category, category_label, question, answer, display_order, show_on_homepage}` for all `is_active=True` rows, ordered by `display_order, created_at`. Wrapped in defensive `try/except` so database/cache errors never break public pages.
- `get_homepage_faqs(limit=6)` returns up to `limit` items from `get_public_faqs()` where `show_on_homepage=True` (falling back to the first `limit` active items if none are pinned).
- `build_faq_jsonld(items)` returns a JSON-serializable `https://schema.org` `FAQPage` dict embedded via Django's `json_script` (or safe JSON serialization) for search engines.

### 2.3 Migrations
1. `apps/core/migrations/0008_faqitem.py` — creates `faq_items` table and indexes.
2. `apps/core/migrations/0009_seed_faq_items.py` — idempotent data migration (`if FAQItem.objects.exists(): return`) seeding 12 PassMark Online FAQs across all 5 categories, with 6 pinned to the homepage (`show_on_homepage=True`):
   - **Exams & CBT Practice:** Supported national exams (WASSCE, BECE, NPSE, JAMB/UTME, NECO) *(homepage)*; Study Practice vs. Timed CBT Exam Mode *(homepage)*; Free verified mock sitting before paying.
   - **Vouchers & Vendors:** How to redeem a 10-character voucher/scratch code *(homepage)*; Where to buy voucher cards from approved vendors *(homepage)*.
   - **Plans & Payments:** Supported currencies (SLE, NGN, GHS, USD) & payment channels (Monime, Paystack, Flutterwave, Stripe, PayPal, Orange Money, Afrimoney) *(homepage)*; Time Subscriptions vs. Attempt Packs; Manual payment slip verification timeline.
   - **Accounts & Schools:** Registering schools, teachers, and class cohorts *(homepage)*; Parent/guardian progress monitoring.
   - **Reports & Technical Help:** Downloading/printing PDF & Excel readiness transcripts and QR-verifiable receipts; Mobile phone & low-bandwidth compatibility.

---

## 3. Public `/faq/` Page & Admin Console (`/admin-tools/faq/`)

### 3.1 Public Route & Template
- **URL:** `path('faq/', faq_views.public_faq_page, name='faq')` in `config/urls.py`.
- **Template:** `templates/faq.html` (standalone public page using `partials/public_head.html`, `partials/public_header.html`, `partials/public_footer.html`).
- **UX & Accessibility:**
  - Compact hero header with title, short description, and live search input (`aria-label="Search frequently asked questions"`).
  - Category filter pills (`All` + each category that has active items, showing live counts).
  - "Expand all" / "Collapse all" toggle button.
  - Native `<details class="pm-faq-item"><summary>...</summary><div class="pm-faq-answer">...</div></details>` accordions — fully keyboard navigable, screen-reader friendly, and functional with JavaScript disabled.
  - Empty-search state with "Clear filters" button.
  - Bottom "Still need help?" support band linking to `/exams/free/`, `/vendors/`, `/pricing/`, and contact details.
  - Safe `FAQPage` JSON-LD block for SEO.

### 3.2 Admin Console Route & Template
- **URLs in `config/urls.py`:**
  - `path('admin-tools/faq/', faq_views.admin_faq_page, name='admin-faq')`
  - `path('admin-tools/faq/save/', faq_views.admin_faq_save, name='admin-faq-save')`
  - `path('admin-tools/faq/<uuid:pk>/toggle/', faq_views.admin_faq_toggle, name='admin-faq-toggle')`
  - `path('admin-tools/faq/<uuid:pk>/delete/', faq_views.admin_faq_delete, name='admin-faq-delete')`
- **Authorization:** `resolve_request_user(request)` — anonymous redirects to login; authenticated users whose role is not in `('admin', 'superadmin')` (and not `is_superuser`) receive `403 PermissionDenied`.
- **Audit Logging:** Every create, update, toggle (`active` / `homepage`), and delete calls `record_admin_action(actor=user, action='FAQ_ITEM_SAVED' | 'FAQ_ITEM_TOGGLED' | 'FAQ_ITEM_DELETED', target=..., details=..., request=request)`.
- **Template:** `templates/admin_tools/faq.html` extending `base.html`:
  - Standard `<header class="al-page-head">` with `<h1 class="al-page-head__title">` and a "View public FAQ" secondary link opening `/faq/`.
  - Two-column desktop layout (stacked on mobile):
    - Left/top card: Create / Edit FAQ form (populates when `?edit=<uuid>` is selected or clicked) using `.al-field` and `.al-btn` primitives.
    - Right/main card: Category filter bar + FAQ list showing category badge, active/hidden status chip, homepage-pinned chip, display order, and quick POST action buttons (Pin/Unpin Homepage, Hide/Show, Edit, Delete).

---

## 4. Front-Page & System UI/UX Improvements

### 4.1 Front Page (`templates/index.html` & `apps/core/views.py`)
1. **Per-Exam Live Question Counts:** Compute `exam_cards` in `home_view` from `exam_counts` (adding `JAMB` + `NECO` for the combined Nigeria card) so WASSCE, BECE, NPSE, and JAMB/NECO cards display their live published question count pill when `> 0`.
2. **How PassMark Works (3-Step Strip):** Add a compact, scannable 3-step section (`#how-it-works`) between the exam selector and vendors/pricing:
   - *01 — Choose Your Exam & Mode* (Study Practice, Timed CBT, or Topic Quizzes)
   - *02 — Practise Under Real Exam Timing* (Official WAEC/JAMB durations & worked explanations)
   - *03 — Track Readiness & Export Reports* (Weak-topic breakdown + PDF/Excel transcripts)
3. **Currency Filter Empty State (`#pricing-preview`):** Compute active plan counts per currency in Alpine (`countsByCurrency`) or render a clean empty-state card when a selected currency tab (`SLE`, `NGN`, `GHS`, `USD`) has zero matching plans, with a button to view all currencies or visit `/pricing/`.
4. **Homepage FAQ Preview (`#faq`):** Render up to 6 pinned FAQs from `get_homepage_faqs()` using the same `<details>`/`<summary>` accordion styling, with a "View all FAQs →" button to `/faq/`.
5. **Support / Need Help Band (`#help`):** Add a clean `#help` CTA section directly above the footer (also fixing the existing `/contact/` → `/#help` redirect in `config/urls.py`) with quick links to `/faq/`, `/vendors/`, and `/exams/free/`.
6. **CSS Hygiene:** Consolidate repeated inline styles on exam and plan cards into semantic `.pm-*` classes using `--t-*` tokens and logical RTL spacing.

### 4.2 Public Header & Footer (`templates/partials/public_header.html`, `public_footer.html`, `public_head.html`)
1. Add **FAQ** (`/faq/`) to both desktop `.nav-links` and `.mobile-nav`.
2. Add active-page state (`aria-current="page"` and `.is-active` styling using `--t-primary` and `--t-info-bg`) on public navbar links based on `request.path`.
3. Group footer links cleanly into semantic rows/columns (*Exams & Practice*, *Plans & Vouchers*, *Help & Schools*) and include `/faq/` and `/vendors/`, keeping the existing admin-managed contact details block, social links, and language switcher intact.

### 4.3 System Shell (`templates/base.html` & `templates/partials/command_palette.html`)
1. **Sidebar (all roles):** Add a `FAQ & Help` link (`/faq/`) with a question-circle icon at the bottom of the *Plans & Billing* section so every signed-in role can reach `/faq/` in one click.
2. **Sidebar (Admin `Security & System` group):** Add `FAQ management` (`/admin-tools/faq/`) visible to `admin` and `superadmin` (alongside `Homepage pictures`), and include `'/admin-tools/faq/' in request.path` in the group's `is-open has-active` condition.
3. **Command Palette (`Ctrl+K`):** Add `FAQ & Help` (`/faq/`) to the static pages list (and `Manage FAQs` for admins) using `i18n_script` translations.

---

## 5. Verification Plan

1. **New Tests (`tests/test_faq.py`):**
   - Seeded FAQs exist after migrations and render on `/faq/` with HTTP 200 and zero `afrilumen`/`Offline-First` leaks.
   - `/faq/` emits valid `FAQPage` JSON-LD matching active items.
   - `/` renders pinned homepage FAQs (`#faq`), `#how-it-works`, and `#help`; `/contact/` redirects to `/#help`.
   - `/admin-tools/faq/` enforces RBAC (anonymous → login redirect, `student`/`teacher` → 403, `admin`/`superadmin` → 200).
   - Admin POST flows: create FAQ, edit FAQ, toggle active, toggle homepage pin, delete FAQ — verifying DB state, cache invalidation (public `/faq/` reflects changes immediately), and `AuditLog` entries.
   - XSS safety: HTML tags in FAQ answer are escaped, not rendered raw.
2. **Existing Regression Suites:**
   - `pytest tests/test_faq.py tests/test_passmark_pages.py tests/test_shell_chrome.py tests/test_ui_primitives.py tests/test_lean_architecture.py -q`
   - `python manage.py check`
   - `python manage.py makemigrations --check --dry-run`
   - Rebuild Tailwind CSS (`npm run build:css`) if any new utility classes are introduced in `templates/admin_tools/faq.html` or `templates/base.html`, and bump `?v=` on `tailwind.css` if rebuilt.
