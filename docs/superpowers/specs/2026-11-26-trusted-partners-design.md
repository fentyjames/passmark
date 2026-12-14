# Trusted Partners Feature Design Specification

**Author:** Antigravity  
**Date:** 2026-11-26  
**Status:** Approved  
**Target:** PassMark Online  

---

## 1. Executive Summary

This specification defines the architecture, data models, administrative interface, and public views for the **Trusted Partners** feature in PassMark Online.

The feature enables **superadministrators** to manage official partners, sponsors, and affiliate organizations (upload logos, set external website URLs, write descriptions, reorder display sequence, and toggle active/homepage visibility). 

These partners are displayed:
1. In a responsive **"Our Trusted Partners"** strip above the public footer on the homepage (`/` -> `templates/index.html`), rendered only when active homepage partners exist.
2. On a dedicated public **`/partners/`** directory page (`templates/partners/index.html`) displaying all active partners.
3. In a dedicated management console at **`/admin-tools/partners/`** (`templates/admin_tools/partners.html`), strictly gated to superusers/superadmins (`is_superuser or role == 'superadmin'`).

---

## 2. Architecture & Data Model

### 2.1 Model: `PartnerOrganization` (`apps/core/models.py`)

A UUID-identified, soft-deletable table stored in the core schema:

```python
class PartnerOrganization(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    logo = models.ImageField(upload_to=partner_logo_upload_path)
    website_url = models.URLField(max_length=500, blank=True, default='')
    description = models.TextField(blank=True, default='')
    display_order = models.PositiveIntegerField(default=0, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    show_on_homepage = models.BooleanField(default=True, db_index=True)
    is_deleted = models.BooleanField(default=False, db_index=True)
    
    # Metadata & file verification
    file_size = models.PositiveIntegerField(default=0)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    checksum = models.CharField(max_length=64, blank=True, default='', db_index=True)
    
    # Audit tracking
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_partners'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
```

### 2.2 Upload Path: `partner_logo_upload_path`
- Format: `partners/<timestamp>_<uuid_hex>.<ext>`
- Sanitized filenames prevent directory traversal and colliding overwrites.

### 2.3 Query Helpers / Methods
- `PartnerOrganization.objects.active()` -> `is_active=True, is_deleted=False`, ordered by `display_order`, `-created_at`.
- `PartnerOrganization.objects.homepage()` -> `is_active=True, is_deleted=False, show_on_homepage=True`, ordered by `display_order`, `-created_at`.
- `logo_url` property: returns `self.logo.url` if file exists, else `''`.

---

## 3. Security, Validation & Caching

### 3.1 Upload Security
- **MIME & Pillow Verification**: The uploaded file is inspected with Pillow (`Image.open(file).verify()`), extracting exact image dimensions and format.
- **Allowed Extensions**: Whitelist `.png`, `.jpg`, `.jpeg`, `.webp`.
- **SVG Rejection**: SVGs are strictly forbidden to eliminate stored SVG-based Cross-Site Scripting (XSS).
- **Size Cap**: Maximum file size is 5 MB (`5 * 1024 * 1024` bytes).
- **Integrity**: SHA-256 checksum calculated on file bytes.

### 3.2 URL Sanitization
- Normalized via `_clean_partner_url()`: accepts only `http://` and `https://` schemes. Whitespace stripped.
- Rejects `javascript:`, `data:`, `vbscript:`, and other dangerous schemes.
- All public card links render with `target="_blank" rel="noopener noreferrer"`.

### 3.3 Access Control & Audit
- Gated to superadmins:
  ```python
  def is_superadmin_user(user):
      return bool(user and user.is_authenticated and (user.is_superuser or getattr(user, 'role', '') == 'superadmin'))
  ```
- Any unauthorized access returns 403 Forbidden (or redirects unauthenticated requests to login).
- All admin mutations (`create`, `update`, `toggle`, `delete`, `reorder`) write audit entries via `record_admin_action`.

### 3.4 Caching Strategy
- Keys:
  - `partners_homepage_v1` (cached for 1 hour / 3600 seconds)
  - `partners_all_active_v1` (cached for 1 hour / 3600 seconds)
- Invalidation: Immediately purged via `invalidate_partner_caches()` on every create, update, toggle, delete, or reorder action.

---

## 4. Endpoints & URLs

### 4.1 Superadmin Console (`/admin-tools/partners/`)
- `GET /admin-tools/partners/`: Renders superadmin management dashboard (`templates/admin_tools/partners.html`).
- `POST /admin-tools/partners/create/`: Upload logo, validate metadata, create `PartnerOrganization`.
- `POST /admin-tools/partners/<uuid:pk>/update/`: Update partner details, optionally replace logo.
- `POST /admin-tools/partners/<uuid:pk>/toggle/`: Fast toggle of `is_active` or `show_on_homepage`.
- `POST /admin-tools/partners/<uuid:pk>/delete/`: Soft-delete (`is_deleted = True`).
- `POST /admin-tools/partners/reorder/`: Update `display_order` for ordered list of IDs.

### 4.2 Public Interfaces
- `GET /`: Homepage (`templates/index.html`) renders "Our Trusted Partners" strip above the footer if `homepage_partners` has items.
- `GET /partners/`: Dedicated public page (`templates/partners/index.html`) listing all active partners.
- Footer Link: Added to `templates/partials/public_footer.html` pointing to `/partners/`.

---

## 5. UI & UX Specifications

### 5.1 Homepage Strip (`templates/index.html`)
- Positioned directly above `{% include "partials/public_footer.html" %}`.
- Zero-layout-shift rule: If `homepage_partners` is empty, no container or header is rendered.
- If present, renders:
  - Header: "Our Trusted Partners & Collaborators" + subtitle.
  - Responsive flex/grid of partner cards:
    - Logo with `loading="lazy" decoding="async"` and accessible alt text.
    - Partner name.
    - Description snippet if provided.
    - Clickable card linking to `website_url` in a new tab if configured.
  - "View all partners" CTA button/link directing to `/partners/`.

### 5.2 Dedicated Page (`templates/partners/index.html`)
- Full public page incorporating `public_head.html`, `public_header.html`, and `public_footer.html`.
- Search/filter input for browsing partner organizations.
- Grid of comprehensive partner cards.

### 5.3 Superadmin Console (`templates/admin_tools/partners.html`)
- Extends `base.html` within the administration workspace.
- Summary cards: Total Partners, Active on Platform, Displayed on Homepage.
- "Add Partner" button opening upload modal with drag-and-drop file picker.
- Reorder controls (up/down arrows or drag handles).
- Instant status switch toggles.
- Action buttons for Edit and Delete (with confirmation modal).

---

## 6. Testing Plan
- Test model creation, soft-delete, active/homepage manager querysets, checksum generation.
- Test image validation (reject SVG, reject invalid files, accept valid PNG/JPEG/WEBP, verify dimensions).
- Test URL normalization and XSS injection prevention.
- Test superadmin permission gates (anonymous redirect, teacher/student/admin blocked, superadmin allowed).
- Test public homepage and `/partners/` rendering with cached responses and invalidation upon mutation.
