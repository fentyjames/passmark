# Staff Management, About Us Configuration & Navigation Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Consolidate public header navigation links (Professional courses, Free courses, All courses, Institutions) into a "Courses" dropdown menu, add an "About Us" dropdown menu linking to About Us and Staff, build a Staff management subsystem modeled on Trusted Partners with photo upload & info, and provide an admin-configurable About Us page.

**Architecture:** 
- Add `StaffMember` and `AboutUsConfig` models to `apps/core/models.py`.
- Add photo validation and URL sanitization in `apps/core/staff_services.py`.
- Add superadmin CRUD controllers and AJAX handlers in `apps/core/staff_views.py`.
- Build the superadmin workspace UI in `templates/admin_tools/staff.html` matching `templates/admin_tools/partners.html`.
- Add public views and templates for `/about/` (`templates/about/index.html`) and `/staff/` (`templates/staff/index.html`).
- Redesign `templates/partials/public_header.html` and `templates/partials/public_head.html` to provide accessible dropdown menus for Courses and About Us with mobile drawer support.

**Tech Stack:** Django 5.2, Python 3.12, SQLite (dev) / PostgreSQL (prod), Pillow, Alpine.js, Tailwind CSS, Vanilla CSS/HTML.

**Spec:** `docs/superpowers/specs/2026-11-27-staff-and-about-navigation-design.md`

## Global Constraints
- Python 3.12, Django 5.2 compatibility.
- Follow existing project standards: `@superadmin_required`, `record_admin_action` audit logs, soft-deletion via `is_deleted=True`.
- Re-use styling and interaction patterns from `templates/admin_tools/partners.html`.
- All user-facing strings wrapped in `_()` or `{% trans %}` for i18n.
- Responsive mobile drawer support for dropdowns without JavaScript breakages.

## Review Focus
1. Photo validation rejection: uploading non-image or corrupt file must raise ValidationError / return user-friendly error without saving record.
2. Malformed or script URLs: `javascript:...` or invalid protocols rejected by `clean_staff_url`.
3. Anonymous or non-superadmin access to `/admin-tools/staff/*`: must return 403 or redirect to login.
4. Empty directory states: when no active staff exist, `/about/` and `/staff/` must render an accessible placeholder without server errors.
5. Dropdown keyboard & click accessibility: desktop dropdowns toggle on click/focus, close on Escape or outside click, and mobile drawer items expand cleanly.

---

### Task 1: Data Models & Migrations for `StaffMember` and `AboutUsConfig`

**Files:**
- Modify: `apps/core/models.py`
- Test: `apps/core/tests/test_staff_models.py`

**Interfaces:**
- `StaffMember`:
  - `name`: `CharField(max_length=255)`
  - `role`: `CharField(max_length=255)`
  - `photo`: `ImageField(upload_to=staff_photo_upload_path)`
  - `bio`: `TextField(blank=True, default='')`
  - `email`: `EmailField(blank=True, default='')`
  - `linkedin_url`: `URLField(max_length=500, blank=True, default='')`
  - `twitter_url`: `URLField(max_length=500, blank=True, default='')`
  - `display_order`: `PositiveIntegerField(default=0, db_index=True)`
  - `is_active`: `BooleanField(default=True, db_index=True)`
  - `show_on_homepage`: `BooleanField(default=True, db_index=True)`
  - `is_deleted`: `BooleanField(default=False, db_index=True)`
  - `file_size`, `width`, `height`, `checksum`
  - `created_by`, `created_at`, `updated_at`
  - Methods: `soft_delete()`, `@property photo_url`
  - Queryset/Manager methods: `active()`, `homepage()`
- `AboutUsConfig`:
  - `title`, `headline`, `story`, `mission`, `vision`, `banner_image`, `updated_at`
  - Class method: `get_solo()`

- [x] **Step 1: Write the failing test for `StaffMember` and `AboutUsConfig`**

Create `apps/core/tests/__init__.py` (if not existing) and `apps/core/tests/test_staff_models.py`:
```python
import pytest
from django.test import TestCase
from django.contrib.auth import get_user_model
from apps.core.models import StaffMember, AboutUsConfig

User = get_user_model()

class StaffModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='staffadmin', email='staffadmin@example.com', password='password123')

    def test_staff_member_creation_and_defaults(self):
        staff = StaffMember.objects.create(
            name="Dr. Jane Doe",
            role="Director of Learning",
            bio="Educator with 15 years experience.",
            created_by=self.user
        )
        self.assertEqual(staff.name, "Dr. Jane Doe")
        self.assertEqual(staff.role, "Director of Learning")
        self.assertTrue(staff.is_active)
        self.assertTrue(staff.show_on_homepage)
        self.assertFalse(staff.is_deleted)
        self.assertEqual(staff.display_order, 0)
        self.assertEqual(staff.photo_url, "")

    def test_staff_member_soft_delete(self):
        staff = StaffMember.objects.create(
            name="John Smith",
            role="Technologist"
        )
        staff.soft_delete()
        self.assertTrue(staff.is_deleted)
        self.assertNotIn(staff, StaffMember.objects.active())

    def test_about_us_config_get_solo(self):
        config1 = AboutUsConfig.get_solo()
        self.assertIsNotNone(config1.pk)
        self.assertEqual(config1.title, "About PassMark Online")
        
        config2 = AboutUsConfig.get_solo()
        self.assertEqual(config1.pk, config2.pk)
```

- [x] **Step 2: Run test to verify it fails**

Run: `pytest apps/core/tests/test_staff_models.py -v`
Expected: FAIL with `ImportError: cannot import name 'StaffMember' from 'apps.core.models'`

- [x] **Step 3: Implement `StaffMember` and `AboutUsConfig` in `apps/core/models.py` and generate migration**

In `apps/core/models.py`:
Add helper `staff_photo_upload_path(instance, filename)` and `about_banner_upload_path(instance, filename)`:
```python
def staff_photo_upload_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    if not ext or ext not in ('.jpg', '.jpeg', '.png', '.webp'):
        ext = '.jpg'
    return f"staff/{uuid.uuid4().hex}{ext}"

def about_banner_upload_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    if not ext or ext not in ('.jpg', '.jpeg', '.png', '.webp'):
        ext = '.jpg'
    return f"about/{uuid.uuid4().hex}{ext}"
```

Add `StaffMemberQuerySet`, `StaffMemberManager`, `StaffMember`, and `AboutUsConfig` models.
Run:
`python manage.py makemigrations core`
`python manage.py migrate`

- [x] **Step 4: Run test to verify it passes**

Run: `pytest apps/core/tests/test_staff_models.py -v`
Expected: PASS (3 passed)

- [x] **Step 5: Commit changes**

```bash
git add apps/core/models.py apps/core/migrations/ apps/core/tests/test_staff_models.py
git commit -m "feat(core): add StaffMember and AboutUsConfig models and migrations"
```

---

### Task 2: Staff Image Validation & Services (`staff_services.py`)

**Files:**
- Create: `apps/core/staff_services.py`
- Test: `apps/core/tests/test_staff_services.py`

**Interfaces:**
- `validate_staff_photo(photo_file) -> (file_size, width, height, checksum)`
- `clean_staff_url(url_string) -> sanitized_url`
- `invalidate_staff_caches() -> None`

- [x] **Step 1: Write the failing tests for `staff_services.py`**

In `apps/core/tests/test_staff_services.py`:
```python
import io
import pytest
from PIL import Image
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from apps.core.staff_services import validate_staff_photo, clean_staff_url

class StaffServicesTestCase(TestCase):
    def _create_image_file(self, width=200, height=200, format='PNG'):
        stream = io.BytesIO()
        img = Image.new('RGB', (width, height), color=(50, 100, 150))
        img.save(stream, format=format)
        stream.seek(0)
        return SimpleUploadedFile(f"test.{format.lower()}", stream.read(), content_type=f"image/{format.lower()}")

    def test_valid_photo(self):
        f = self._create_image_file(250, 250, 'PNG')
        size, w, h, checksum = validate_staff_photo(f)
        self.assertGreater(size, 0)
        self.assertEqual(w, 250)
        self.assertEqual(h, 250)
        self.assertEqual(len(checksum), 64)

    def test_invalid_mime_type_fails(self):
        bad_file = SimpleUploadedFile("danger.exe", b"binary content", content_type="application/octet-stream")
        with self.assertRaises(ValidationError) as ctx:
            validate_staff_photo(bad_file)
        self.assertIn("Invalid image file format", str(ctx.exception))

    def test_dimensions_too_small_fails(self):
        tiny_file = self._create_image_file(40, 40, 'JPEG')
        with self.assertRaises(ValidationError) as ctx:
            validate_staff_photo(tiny_file)
        self.assertIn("minimum dimensions", str(ctx.exception).lower())

    def test_clean_staff_url_sanitizes_valid_url(self):
        self.assertEqual(clean_staff_url("https://linkedin.com/in/example"), "https://linkedin.com/in/example")
        self.assertEqual(clean_staff_url(""), "")

    def test_clean_staff_url_rejects_dangerous_protocols(self):
        with self.assertRaises(ValidationError):
            clean_staff_url("javascript:alert(1)")
```

- [x] **Step 2: Run test to verify it fails**

Run: `pytest apps/core/tests/test_staff_services.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'apps.core.staff_services'`

- [x] **Step 3: Implement `apps/core/staff_services.py`**

Create `apps/core/staff_services.py` containing `validate_staff_photo`, `clean_staff_url`, and `invalidate_staff_caches`, using Pillow (`PIL.Image`) and `hashlib.sha256`.

- [x] **Step 4: Run test to verify it passes**

Run: `pytest apps/core/tests/test_staff_services.py -v`
Expected: PASS (5 passed)

- [x] **Step 5: Commit changes**

```bash
git add apps/core/staff_services.py apps/core/tests/test_staff_services.py
git commit -m "feat(core): implement staff photo validation and sanitization service"
```

---

### Task 3: Superadmin Staff Management & About Config Views

**Files:**
- Create: `apps/core/staff_views.py`
- Modify: `config/urls.py`
- Test: `apps/core/tests/test_staff_views.py`

**Interfaces:**
- `admin_staff_list(request)`: lists staff, renders `admin_tools/staff.html`
- `admin_staff_create(request)`: POST handles upload, validation, creation
- `admin_staff_update(request, pk)`: POST updates fields and optional replacement photo
- `admin_staff_toggle(request, pk)`: AJAX POST toggles `is_active` or `show_on_homepage`
- `admin_staff_delete(request, pk)`: POST soft-deletes staff
- `admin_staff_reorder(request)`: AJAX POST updates display orders
- `admin_about_update(request)`: POST updates AboutUsConfig singleton

- [x] **Step 1: Write the failing tests for staff admin views**

In `apps/core/tests/test_staff_views.py`:
```python
import io
import json
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.urls import reverse
from apps.core.models import StaffMember, AboutUsConfig

User = get_user_model()

class StaffAdminViewsTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.superadmin = User.objects.create_superuser(username='superadmin', email='super@example.com', password='adminpassword')
        self.regular_user = User.objects.create_user(username='regular', email='reg@example.com', password='userpassword')

    def _sample_photo(self):
        stream = io.BytesIO()
        img = Image.new('RGB', (200, 200), color=(200, 100, 50))
        img.save(stream, format='JPEG')
        stream.seek(0)
        return SimpleUploadedFile("staff.jpg", stream.read(), content_type="image/jpeg")

    def test_anonymous_redirected_from_admin_staff(self):
        resp = self.client.get(reverse('admin-staff'))
        self.assertEqual(resp.status_code, 302)

    def test_regular_user_forbidden(self):
        self.client.login(username='regular', password='userpassword')
        resp = self.client.get(reverse('admin-staff'))
        self.assertEqual(resp.status_code, 403)

    def test_superadmin_can_access_admin_staff(self):
        self.client.login(username='superadmin', password='adminpassword')
        resp = self.client.get(reverse('admin-staff'))
        self.assertEqual(resp.status_code, 200)

    def test_create_staff_member(self):
        self.client.login(username='superadmin', password='adminpassword')
        resp = self.client.post(reverse('admin-staff-create'), {
            'name': 'Fatu Sesay',
            'role': 'Lead Instructor',
            'bio': 'STEM Education Specialist',
            'photo': self._sample_photo(),
            'display_order': '1',
            'is_active': 'true',
            'show_on_homepage': 'true'
        })
        self.assertEqual(resp.status_code, 302)
        staff = StaffMember.objects.get(name='Fatu Sesay')
        self.assertEqual(staff.role, 'Lead Instructor')
        self.assertTrue(staff.is_active)

    def test_toggle_staff_status(self):
        self.client.login(username='superadmin', password='adminpassword')
        staff = StaffMember.objects.create(name='Mohamed Bangura', role='Instructor')
        resp = self.client.post(
            reverse('admin-staff-toggle', kwargs={'pk': staff.pk}),
            json.dumps({'field': 'is_active', 'value': False}),
            content_type='application/json'
        )
        self.assertEqual(resp.status_code, 200)
        staff.refresh_from_db()
        self.assertFalse(staff.is_active)
```

- [x] **Step 2: Run test to verify it fails**

Run: `pytest apps/core/tests/test_staff_views.py -v`
Expected: FAIL with `NoReverseMatch: Reverse for 'admin-staff' not found`

- [x] **Step 3: Implement `apps/core/staff_views.py` and register routes in `config/urls.py`**

In `apps/core/staff_views.py`:
Implement views decorated with `@superadmin_required`:
- `admin_staff_list`
- `admin_staff_create`
- `admin_staff_update`
- `admin_staff_toggle`
- `admin_staff_delete`
- `admin_staff_reorder`
- `admin_about_update`

In `config/urls.py`:
Add:
```python
path('admin-tools/staff/', staff_views.admin_staff_list, name='admin-staff'),
path('admin-tools/staff/create/', staff_views.admin_staff_create, name='admin-staff-create'),
path('admin-tools/staff/<uuid:pk>/update/', staff_views.admin_staff_update, name='admin-staff-update'),
path('admin-tools/staff/<uuid:pk>/toggle/', staff_views.admin_staff_toggle, name='admin-staff-toggle'),
path('admin-tools/staff/<uuid:pk>/delete/', staff_views.admin_staff_delete, name='admin-staff-delete'),
path('admin-tools/staff/reorder/', staff_views.admin_staff_reorder, name='admin-staff-reorder'),
path('admin-tools/about/update/', staff_views.admin_about_update, name='admin-about-update'),
```

- [x] **Step 4: Run test to verify it passes**

Run: `pytest apps/core/tests/test_staff_views.py -v`
Expected: PASS (5 passed)

- [x] **Step 5: Commit changes**

```bash
git add apps/core/staff_views.py config/urls.py apps/core/tests/test_staff_views.py
git commit -m "feat(admin): add staff and about superadmin views and URL endpoints"
```

---

### Task 4: Superadmin Staff Workspace Template & Sidebar Integration

**Files:**
- Create: `templates/admin_tools/staff.html`
- Modify: `templates/base.html`

- [x] **Step 1: Create `templates/admin_tools/staff.html`**

Build the full workspace template modeled after `templates/admin_tools/partners.html`:
- Top Header with title "Staff & Team Management", "Public Staff Page" button, and "Add Staff Member" modal trigger.
- KPI cards:
  - Total Staff Members
  - Active on Directory (`/staff/`)
  - Featured on Homepage
- Tabs: "Staff Members" and "About Us Settings"
- Staff Members Table:
  - Drag handle / display order
  - Thumbnail photo preview with fallback initials
  - Name, Role, Email
  - Live toggles for `Active` and `Featured on Homepage`
  - Actions dropdown: Edit (opens modal pre-filled), Delete (soft-delete confirmation)
- Add/Edit Modal:
  - Photo file input with live preview and dimension/size guidance
  - Name, Role / Title, Bio / Description
  - Email, LinkedIn URL, Twitter URL
  - Display Order, Active checkbox, Homepage checkbox
- About Us Settings Tab:
  - Form to update About Title, Headline, Story, Mission, Vision, and Banner Image upload with current banner preview.

- [x] **Step 2: Add Staff Navigation item in `templates/base.html`**

In `templates/base.html`:
Under Admin Tools, right after or next to Trusted Partners:
```html
<a href="/admin-tools/staff/" data-tip="{% trans 'Staff & Team' %}"
   class="al-nav-link {% block nav_admin_staff %}{% endblock %}">
  <svg class="al-nav-icon" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8">
    <path stroke-linecap="round" stroke-linejoin="round" d="M15 19.128a9.38 9.38 0 002.625.372 9.337 9.337 0 004.121-.952 4.125 4.125 0 00-7.533-2.493M15 19.128v-.003c0-1.113-.285-2.16-.786-3.07M15 19.128v.106A12.318 12.318 0 018.624 21c-2.331 0-4.512-.645-6.374-1.766l-.001-.109a6.375 6.375 0 0111.964-3.07M12 6.375a3.375 3.375 0 11-6.75 0 3.375 3.375 0 016.75 0zm8.25 2.25a2.625 2.625 0 11-5.25 0 2.625 2.625 0 015.25 0z" />
  </svg>
  <span class="al-nav-text">{% trans "Staff & Team" %}</span>
</a>
```

- [x] **Step 3: Test rendering `admin_staff_list`**

Run: `pytest apps/core/tests/test_staff_views.py::StaffAdminViewsTestCase::test_superadmin_can_access_admin_staff -v`
Expected: PASS with 200 OK and template rendering properly.

- [x] **Step 4: Commit changes**

```bash
git add templates/admin_tools/staff.html templates/base.html
git commit -m "feat(ui): add superadmin staff workspace template and admin nav link"
```

---

### Task 5: Public Pages for `/about/` and `/staff/`

**Files:**
- Create: `templates/about/index.html`
- Create: `templates/staff/index.html`
- Modify: `apps/core/staff_views.py` (add `about_us_view` and `staff_directory_view`)
- Modify: `config/urls.py` (map `/about/` and `/staff/`)
- Test: `apps/core/tests/test_public_views.py`

- [x] **Step 1: Write tests for public `/about/` and `/staff/` endpoints**

In `apps/core/tests/test_public_views.py`:
```python
from django.test import TestCase, Client
from django.urls import reverse
from apps.core.models import StaffMember, AboutUsConfig

class PublicAboutAndStaffViewsTestCase(TestCase):
    def setUp(self):
        self.client = Client()
        self.staff1 = StaffMember.objects.create(
            name="Alice Kamara",
            role="Dean of Curriculum",
            bio="Dedicated curriculum designer.",
            is_active=True,
            show_on_homepage=True
        )
        self.staff_hidden = StaffMember.objects.create(
            name="Hidden Person",
            role="Draft Role",
            is_active=False
        )
        self.about = AboutUsConfig.get_solo()
        self.about.headline = "Leading Digital Learning in West Africa"
        self.about.save()

    def test_staff_directory_view_renders_active_staff_only(self):
        resp = self.client.get(reverse('staff'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Alice Kamara")
        self.assertContains(resp, "Dean of Curriculum")
        self.assertNotContains(resp, "Hidden Person")

    def test_about_us_view_renders_config_and_featured_staff(self):
        resp = self.client.get(reverse('about'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Leading Digital Learning in West Africa")
        self.assertContains(resp, "Alice Kamara")
```

- [x] **Step 2: Run test to verify it fails**

Run: `pytest apps/core/tests/test_public_views.py -v`
Expected: FAIL with `NoReverseMatch: Reverse for 'staff' not found`

- [x] **Step 3: Implement `staff_directory_view` and `about_us_view`**

In `apps/core/staff_views.py`:
```python
def staff_directory_view(request):
    staff_members = StaffMember.objects.active()
    return render(request, 'staff/index.html', {'staff_members': staff_members})

def about_us_view(request):
    about_config = AboutUsConfig.get_solo()
    featured_staff = StaffMember.objects.homepage()
    return render(request, 'about/index.html', {
        'about': about_config,
        'featured_staff': featured_staff,
    })
```

In `config/urls.py`:
Add:
```python
path('about/', staff_views.about_us_view, name='about'),
path('staff/', staff_views.staff_directory_view, name='staff'),
```

- [x] **Step 4: Create `templates/about/index.html` and `templates/staff/index.html`**

- `templates/staff/index.html`:
  - Consistent header and footer (`partials/public_header.html`, `partials/public_footer.html`).
  - Breadcrumb navigation: Home > Staff & Team.
  - Page title: "Our Dedicated Team & Staff".
  - Staff card grid: Profile image with fallback avatar, Full Name, Role / Title badge, Bio excerpt, Contact Email and LinkedIn / Twitter icons.
  - Empty state when no active staff members exist.

- `templates/about/index.html`:
  - Hero header with configurable headline, banner image, and intro paragraph.
  - Story section: PassMark Online mission, story, and vision.
  - Core Pillars & Values grid.
  - "Leadership & Team" section showcasing featured staff members with link to `/staff/`.
  - Call-to-action banner to explore courses or contact PassMark.

- [x] **Step 5: Run test to verify it passes**

Run: `pytest apps/core/tests/test_public_views.py -v`
Expected: PASS (2 passed)

- [x] **Step 6: Commit changes**

```bash
git add templates/about/index.html templates/staff/index.html apps/core/staff_views.py config/urls.py apps/core/tests/test_public_views.py
git commit -m "feat(public): add public about us and staff directory pages"
```

---

### Task 6: Top Navigation & Mobile Menu Redesign

**Files:**
- Modify: `templates/partials/public_header.html`
- Modify: `templates/partials/public_head.html`
- Modify: `templates/partials/public_footer.html`
- Modify: `templates/index.html`
- Test: `apps/core/tests/test_navigation.py`

- [x] **Step 1: Write test verifying navigation structure and links**

In `apps/core/tests/test_navigation.py`:
```python
from django.test import TestCase, Client
from django.urls import reverse

class NavigationRedesignTestCase(TestCase):
    def setUp(self):
        self.client = Client()

    def test_homepage_contains_courses_and_about_dropdowns(self):
        resp = self.client.get(reverse('home'))
        self.assertEqual(resp.status_code, 200)
        # Check Courses Dropdown trigger and sub-links
        self.assertContains(resp, 'data-nav-dropdown="courses"')
        self.assertContains(resp, '/courses/')
        self.assertContains(resp, '/#professional')
        self.assertContains(resp, '/#free')
        self.assertContains(resp, '/organizations/')
        # Check About Us Dropdown trigger and sub-links
        self.assertContains(resp, 'data-nav-dropdown="about"')
        self.assertContains(resp, '/about/')
        self.assertContains(resp, '/staff/')
```

- [x] **Step 2: Run test to verify it fails**

Run: `pytest apps/core/tests/test_navigation.py -v`
Expected: FAIL (assertion on `data-nav-dropdown="courses"` fails)

- [x] **Step 3: Update `templates/partials/public_header.html`**

1. Replace standalone links with Courses and About Us dropdown buttons:
```html
<ul class="nav-links">
  <!-- Courses Dropdown -->
  <li class="nav-item-dropdown" data-nav-dropdown="courses">
    <button type="button" class="nav-dropdown-btn" aria-expanded="false" aria-haspopup="true">
      <span>{% trans "Courses" %}</span>
      <svg class="dropdown-chevron" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path stroke-linecap="round" stroke-linejoin="round" d="M19 9l-7 7-7-7"/></svg>
    </button>
    <div class="nav-dropdown-menu" hidden>
      <a href="/courses/" class="dropdown-item">
        <div class="dropdown-item-title">{% trans "All Courses" %}</div>
        <div class="dropdown-item-desc">{% trans "Explore complete catalogue" %}</div>
      </a>
      <a href="/#professional" class="dropdown-item">
        <div class="dropdown-item-title">{% trans "Professional Courses" %}</div>
        <div class="dropdown-item-desc">{% trans "Career & workforce skills" %}</div>
      </a>
      <a href="/#free" class="dropdown-item">
        <div class="dropdown-item-title">{% trans "Free Courses" %}</div>
        <div class="dropdown-item-desc">{% trans "Open access learning for all" %}</div>
      </a>
      <a href="/organizations/" class="dropdown-item">
        <div class="dropdown-item-title">{% trans "Institutions" %}</div>
        <div class="dropdown-item-desc">{% trans "Partner schools & universities" %}</div>
      </a>
    </div>
  </li>

  <!-- About Us Dropdown -->
  <li class="nav-item-dropdown" data-nav-dropdown="about">
    <button type="button" class="nav-dropdown-btn" aria-expanded="false" aria-haspopup="true">
      <span>{% trans "About Us" %}</span>
      <svg class="dropdown-chevron" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path stroke-linecap="round" stroke-linejoin="round" d="M19 9l-7 7-7-7"/></svg>
    </button>
    <div class="nav-dropdown-menu" hidden>
      <a href="/about/" class="dropdown-item">
        <div class="dropdown-item-title">{% trans "About PassMark" %}</div>
        <div class="dropdown-item-desc">{% trans "Our mission, vision & story" %}</div>
      </a>
      <a href="/staff/" class="dropdown-item">
        <div class="dropdown-item-title">{% trans "Our Staff & Team" %}</div>
        <div class="dropdown-item-desc">{% trans "Meet educators & administrators" %}</div>
      </a>
    </div>
  </li>

  <li><a href="/#who">{% trans "Who It's For" %}</a></li>
  <li><a href="/donate/" class="nav-donate-link" style="color:var(--t-primary);font-weight:700;display:inline-flex;align-items:center;gap:4px;">
    <svg width="14" height="14" fill="currentColor" viewBox="0 0 24 24"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/></svg>{% trans "Donate / Support Us" %}
  </a></li>
  <li><a href="/#help">{% trans "Help" %}</a></li>
</ul>
```
2. Update mobile navigation drawer (`#mobile-nav`) to feature accordion / collapsible groupings for Courses and About Us.
3. Add accessible script managing dropdown toggles, outside click dismiss, and Escape key handling.

- [x] **Step 4: Update CSS in `templates/partials/public_head.html`**

Add CSS styles for `.nav-item-dropdown`, `.nav-dropdown-btn`, `.nav-dropdown-menu`, `.dropdown-item`, and hover/focus/active states, ensuring dark/light/contrast theme compatibility.

- [x] **Step 5: Update `templates/partials/public_footer.html` and `templates/index.html`**

- In `templates/partials/public_footer.html`, update links so About points to `/about/` and add link to `/staff/`.
- In `templates/index.html`, pass `homepage_staff` in the homepage view context (or fetch active homepage staff) and render a clean "Meet Our Team" carousel/grid section linking to `/staff/`.

- [x] **Step 6: Run navigation test to verify it passes**

Run: `pytest apps/core/tests/test_navigation.py -v`
Expected: PASS

- [x] **Step 7: Commit changes**

```bash
git add templates/partials/public_header.html templates/partials/public_head.html templates/partials/public_footer.html templates/partials/public_footer.html templates/index.html apps/core/tests/test_navigation.py
git commit -m "feat(nav): group courses & about us into top nav dropdowns on desktop and mobile"
```

---

### Task 7: Full System Verification & Regression Run

**Files:**
- Entire repository

- [x] **Step 1: Run Django system check**
Run: `python manage.py check`
Expected: `System check identified no issues (0 silenced).`

- [x] **Step 2: Run all core and navigation tests**
Run: `pytest apps/core/tests/ -v`
Expected: All tests pass.

- [x] **Step 3: Run full test suite for regression check**
Run: `pytest -k "staff or navigation or donation" -v`
Expected: All pass.

- [x] **Step 4: Final commit and verify git status**
```bash
git status
```
Ensure working tree is clean.
