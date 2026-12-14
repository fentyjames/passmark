# Trusted Partners Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement admin-managed Trusted Partners with superadmin configuration at `/admin-tools/partners/`, public homepage partner cards strip, dedicated `/partners/` page, caching, and security controls.

**Architecture:** Django model in `apps/core/models.py` with image/URL validation; superadmin views in `apps/core/partner_views.py`; context processor in `apps/core/context_processors.py`; templates in `templates/admin_tools/partners.html`, `templates/partners/index.html`, and `templates/index.html`.

**Tech Stack:** Django 4.2+, Pillow, HTML5/CSS, Alpine.js / Vanilla JS, SQLite / PostgreSQL.

**Spec:** `docs/superpowers/specs/2026-11-26-trusted-partners-design.md`

## Global Constraints
- Configuration access strictly restricted to superadmins (`user.is_superuser or user.role == 'superadmin'`).
- Upload validation must enforce: max 5 MB, extensions whitelist (`.png`, `.jpg`, `.jpeg`, `.webp`), Pillow integrity check, SVGs strictly forbidden.
- Website URLs must be validated and normalized to `http://` or `https://` only; dangerous schemes rejected.
- Public homepage partner cards must render above public footer only when active homepage partners exist (zero layout shift when empty).
- Public queries cached with automatic invalidation on any mutation.

---

## Tasks

### Task 1: PartnerOrganization Model & Migration
**Deliverable:** `PartnerOrganization` model in `apps/core/models.py` with custom manager, fields, upload path helper, and migration.
- [x] Write failing unit test in `tests/test_partner_models.py` verifying model fields, upload path, `active()`, `homepage()`, `logo_url`, and soft-deletion.
- [x] Run `python manage.py test tests.test_partner_models` to confirm failure.
- [x] Implement `partner_logo_upload_path`, `PartnerOrganizationQuerySet`, `PartnerOrganizationManager`, and `PartnerOrganization` in `apps/core/models.py`.
- [x] Run `python manage.py makemigrations apps_core` (or `apps.core`) to generate migration `apps/core/migrations/0001_initial.py`.
- [x] Run migration `python manage.py migrate`.
- [x] Run `python manage.py test tests.test_partner_models` to confirm passing.

### Task 2: Validation, Caching & Audit Helpers
**Deliverable:** Security validation (image integrity & SVG rejection, URL sanitization), cache helpers, and audit logging in `apps/core/partner_services.py`.
- [x] Write unit tests in `tests/test_partner_services.py` testing image validation (valid PNG/JPEG, corrupt file, SVG rejection, size limit), URL cleaning (`https://example.com`, `http://test.org`, `javascript:alert(1)`, empty), and cache key invalidation.
- [x] Run `python manage.py test tests.test_partner_services` to confirm failure.
- [x] Implement `validate_partner_logo(file)`, `clean_partner_url(url)`, `get_homepage_partners()`, `get_all_active_partners()`, and `invalidate_partner_caches()` in `apps/core/partner_services.py`.
- [x] Run `python manage.py test tests.test_partner_services` to confirm passing.

### Task 3: Superadmin Management Views & Routes
**Deliverable:** Superadmin CRUD endpoints at `/admin-tools/partners/` (`list`, `create`, `update`, `toggle`, `delete`, `reorder`) in `apps/core/partner_views.py` and `config/urls.py`.
- [x] Write unit tests in `tests/test_partner_admin_views.py` verifying superadmin permission enforcement (anonymous redirects, student/teacher/regular admin blocked with 403, superadmin permitted), and testing create, update, toggle, soft-delete, and reorder.
- [x] Run `python manage.py test tests.test_partner_admin_views` to confirm failure.
- [x] Implement superadmin views in `apps/core/partner_views.py`.
- [x] Register routes in `config/urls.py` under `/admin-tools/partners/`.
- [x] Run `python manage.py test tests.test_partner_admin_views` to confirm passing.

### Task 4: Superadmin Console UI
**Deliverable:** Management interface at `templates/admin_tools/partners.html` with stats cards, partner table/cards, add/edit modal, live toggles, reordering, and delete confirmation.
- [x] Create `templates/admin_tools/partners.html` extending `base.html`.
- [x] Add navigation entry to Admin Tools sidebar/menu in `templates/base.html` and link from `templates/admin_tools/system_config.html`.
- [x] Verify page renders properly for superadmin with tests in `tests/test_partner_admin_views.py`.

### Task 5: Context Processor & Public Views
**Deliverable:** Context processor `homepage_partners` in `apps/core/context_processors.py`, public listing view at `/partners/`, and footer navigation link.
- [x] Write unit tests in `tests/test_partner_public_views.py` testing `/partners/` and homepage context.
- [x] Add `homepage_partners` context processor in `apps/core/context_processors.py` and register in `config/settings/base.py`.
- [x] Implement `partners_directory_view` in `apps/core/partner_views.py` and register `/partners/` in `config/urls.py`.
- [x] Create `templates/partners/index.html` displaying responsive partner cards with search/filter.
- [x] Add `/partners/` link in `templates/partials/public_footer.html`.
- [x] Run `python manage.py test tests.test_partner_public_views` to confirm passing.

### Task 6: Public Homepage Integration
**Deliverable:** "Our Trusted Partners" strip in `templates/index.html` above the public footer.
- [x] Add the "Our Trusted Partners" section to `templates/index.html` above `templates/partials/public_footer.html`.
- [x] Ensure that if `homepage_partners` is empty, no HTML is rendered.
- [x] When partners exist, display responsive cards with logos, names, descriptions, and external link behavior (`target="_blank" rel="noopener noreferrer"`).
- [x] Run full test suite covering partners features.
