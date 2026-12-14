# Staff Management, About Us Configuration & Navigation Redesign

## 1. Overview & Requirements
The goal of this feature is twofold:
1. **Top Navigation Consolidation & About Us Menu**:
   - Group existing standalone navigation links on the public/home page ("Professional courses", "Free courses", "All courses", and "Institutions") into a single cohesive dropdown menu labeled **Courses**.
   - Add a new top-level dropdown menu labeled **About Us**, containing sub-links for **About Us** (`/about/`) and **Staff** (`/staff/`).
   - Ensure the mobile navigation drawer provides clear, accessible, and responsive navigation for both menus.
2. **Staff Management System & About Us Configuration ("Similar to Trusted Partner")**:
   - Provide an admin management system modeled after the `PartnerOrganization` and `/admin-tools/partners/` system.
   - Allow platform superusers to upload staff photos, enter staff biographical information (name, role/designation, bio, optional social/contact links), set display ordering, toggle active/public visibility, and toggle homepage featured status.
   - Provide editable configuration for the About Us page (organization title, headline, story, mission, vision, and hero/banner image).
   - Provide public-facing pages:
     - `/about/`: displays organization story, mission, vision, banner, and featured staff members.
     - `/staff/`: displays full staff and team directory with photos, titles, and bios.

---

## 2. Architecture & Data Models

### 2.1 `StaffMember` (`apps/core/models.py`)
Modeled directly after `PartnerOrganization`:
- `id`: `UUIDField(primary_key=True, default=uuid.uuid4, editable=False)`
- `name`: `CharField(max_length=255)`
- `role`: `CharField(max_length=255)` — Job title or organizational designation.
- `photo`: `ImageField(upload_to=staff_photo_upload_path)`
- `bio`: `TextField(blank=True, default='')` — Staff description/biography.
- `email`: `EmailField(blank=True, default='')` — Public contact email.
- `linkedin_url`: `URLField(max_length=500, blank=True, default='')`
- `twitter_url`: `URLField(max_length=500, blank=True, default='')`
- `display_order`: `PositiveIntegerField(default=0, db_index=True)`
- `is_active`: `BooleanField(default=True, db_index=True)`
- `show_on_homepage`: `BooleanField(default=True, db_index=True)`
- `is_deleted`: `BooleanField(default=False, db_index=True)`
- `file_size`: `PositiveIntegerField(default=0)`
- `width`: `PositiveIntegerField(default=0)`
- `height`: `PositiveIntegerField(default=0)`
- `checksum`: `CharField(max_length=64, blank=True, default='', db_index=True)`
- `created_by`: `ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_staff_members')`
- `created_at`: `DateTimeField(auto_now_add=True)`
- `updated_at`: `DateTimeField(auto_now=True)`

Managers and QuerySets:
- `StaffMemberQuerySet.active()`: `filter(is_active=True, is_deleted=False).order_by('display_order', '-created_at')`
- `StaffMemberQuerySet.homepage()`: `filter(is_active=True, is_deleted=False, show_on_homepage=True).order_by('display_order', '-created_at')`
- Methods: `soft_delete()`, `@property photo_url`.

### 2.2 `AboutUsConfig` (`apps/core/models.py`)
Singleton model storing editable About Us page content:
- `title`: `CharField(max_length=255, default="About PassMark Online")`
- `headline`: `CharField(max_length=500, default="Empowering Education Across Sierra Leone")`
- `story`: `TextField(blank=True, default="")`
- `mission`: `TextField(blank=True, default="")`
- `vision`: `TextField(blank=True, default="")`
- `banner_image`: `ImageField(upload_to=about_banner_upload_path, blank=True, null=True)`
- `updated_at`: `DateTimeField(auto_now=True)`

Class method: `AboutUsConfig.get_solo()` ensuring a single record is retrieved or created with sensible defaults.

---

## 3. Services & Validation (`apps/core/staff_services.py`)
Mirroring `apps/core/partner_services.py`:
- `validate_staff_photo(image_file)`:
  - Validates MIME type (JPEG, PNG, WebP).
  - Validates file size (max 5 MB).
  - Validates minimum dimensions (e.g. at least 150x150 pixels).
  - Computes SHA-256 checksum and extracts width and height using Pillow.
- `clean_staff_url(url)`:
  - Validates and normalizes HTTP/HTTPS URLs for social/profile links.
- `invalidate_staff_caches()`:
  - Clears cached staff and about querysets across the application.

---

## 4. Admin Management Workspace (`apps/core/staff_views.py` & `templates/admin_tools/staff.html`)

### 4.1 Endpoints (`config/urls.py`)
- `GET /admin-tools/staff/` (`admin_staff_list`):
  - Renders dashboard with KPI cards: Total Staff, Active on Directory, Featured on Homepage.
  - Lists staff table with thumbnail, name, role, email, display order, active badge, and action dropdown.
  - Form/modal to update About Us configuration (title, headline, story, mission, vision, banner image).
- `POST /admin-tools/staff/create/` (`admin_staff_create`):
  - Validates and uploads photo, saves new staff member, audits action via `record_admin_action`.
- `POST /admin-tools/staff/<uuid:pk>/update/` (`admin_staff_update`):
  - Updates staff details, optionally replacing photo if a new one is uploaded.
- `POST /admin-tools/staff/<uuid:pk>/toggle/` (`admin_staff_toggle`):
  - AJAX endpoint toggling `is_active` or `show_on_homepage`.
- `POST /admin-tools/staff/<uuid:pk>/delete/` (`admin_staff_delete`):
  - Soft-deletes staff member record.
- `POST /admin-tools/staff/reorder/` (`admin_staff_reorder`):
  - AJAX endpoint saving new numeric display orders.
- `POST /admin-tools/about/update/` (`admin_about_update`):
  - Updates About Us singleton fields and banner image.

### 4.2 Superadmin Sidebar Navigation (`templates/base.html`)
- Add "Staff & Team" link in the superadmin sidebar navigation under Admin Tools, placed adjacent to "Trusted Partners".

---

## 5. Public Views & Templates

### 5.1 Public Staff Directory (`/staff/`)
- URL: `/staff/` (`staff_directory_view` in `apps/core/staff_views.py`)
- Template: `templates/staff/index.html`
- Content:
  - Hero header with breadcrumbs and page title.
  - Grid of staff member profile cards:
    - High-resolution circular/rounded photo with fallback initials.
    - Full name and role/title.
    - Biography snippet or expandable full bio.
    - Social links (LinkedIn, Twitter) and optional email link.

### 5.2 Public About Us Page (`/about/`)
- URL: `/about/` (`about_us_view` in `apps/core/staff_views.py`)
- Template: `templates/about/index.html`
- Content:
  - Banner hero with configurable background/image and headline.
  - Organization Story, Mission, and Vision sections.
  - Featured Staff Members section highlighting leadership and educators.
  - Call-to-action to explore courses or partner with PassMark.

### 5.3 Homepage Integration (`templates/index.html`)
- When active staff have `show_on_homepage=True`, display a featured "Meet Our Team" section on the homepage before the footer, linking to `/staff/`.

---

## 6. Top Navigation Redesign (`templates/partials/public_header.html` & `public_head.html`)

### 6.1 Desktop Top Nav Dropdowns
Replace individual flat links with interactive dropdown menus:
1. **Courses Dropdown**:
   - Button trigger: `Courses ▾`
   - Menu items:
     - All Courses (`/courses/`)
     - Professional Courses (`/#professional`)
     - Free Courses (`/#free`)
     - Institutions (`/organizations/`)
2. **About Us Dropdown**:
   - Button trigger: `About Us ▾`
   - Menu items:
     - About PassMark (`/about/`)
     - Our Staff (`/staff/`)
3. Retained standalone items:
   - Who It's For (`/#who`)
   - Donate / Support Us (`/donate/`)
   - Help (`/#help`)

### 6.2 Mobile Navigation Drawer
In `templates/partials/public_header.html`:
- Provide collapsible accordion sections or structured sub-groups for **Courses** and **About Us** with intuitive visual indentation.

### 6.3 Accessibility & Keyboard Interaction
- Follow ARIA patterns (`aria-haspopup="true"`, `aria-expanded="false"`, `role="menu"`).
- Keyboard support: Enter/Space to open, Escape to close, focus management, click outside to dismiss.

---

## 7. Security & Permissions
- All `/admin-tools/staff/*` and `/admin-tools/about/*` endpoints restricted via `@superadmin_required`.
- File uploads sanitized and validated using Pillow and secure hash calculation.
- CSRF protection enforced on all mutation requests.
- Soft-deletion preserves audit history without orphan media hazards.

---

## 8. Verification & Testing Strategy
1. **Unit Tests**:
   - Test `StaffMember` creation, soft deletion, and querysets (`active()`, `homepage()`).
   - Test `AboutUsConfig.get_solo()`.
   - Test photo validation (file types, dimension constraints, max size).
2. **View & Permission Tests**:
   - Superadmin access permitted; anonymous/non-superadmin redirected or denied (403/login).
   - CRUD AJAX requests return valid JSON and update database state.
   - Public views `/about/` and `/staff/` return HTTP 200 with active staff rendered.
3. **UI / Responsive Verification**:
   - Verify desktop navigation dropdowns open/close smoothly and are keyboard accessible.
   - Verify mobile drawer displays grouped course and about items properly.
   - Verify admin staff modal works for upload, preview, and edit.
