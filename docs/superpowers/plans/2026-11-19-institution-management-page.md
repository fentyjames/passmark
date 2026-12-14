# Institution & Organization Management Portal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create a production-ready Institution & Organization Management Portal at `/admin-tools/institutions/` with full CRUD, quota management, KPI summaries, and seamless cross-links to `/admin-tools/registrations/?tab=institutions`.

**Architecture:** Extend DRF `OrganizationViewSet` and `OrganizationSerializer` with all institutional metadata, UUID/slug hybrid lookup, auto-slugification, and a `/summary/` KPI endpoint. Build a responsive, accessible Alpine.js and Tailwind CSS management hub at `templates/admin_tools/institutions.html` with real-time search, filters, modals for institution creation/editing, and bidirectional navigation to the registration review queue.

**Tech Stack:** Django 5, Django Rest Framework (DRF), Alpine.js, Tailwind CSS, Python `pytest`/`pytest-django`.

**Spec:** [docs/superpowers/specs/2026-11-19-institution-management-page-design.md](file:///E:/passmark/docs/superpowers/specs/2026-11-19-institution-management-page-design.md)

## Global Constraints
- Only Superadmins and Platform Staff (`is_platform_staff(user) == True`) may access the portal or mutate organization quotas (`max_users`, `max_storage_gb`) and status (`is_active`).
- Responsive layout adhering to PassMark design tokens (`al-page`, `al-card`, `al-field`, `al-btn`, `bg-surface`, `border-border`).
- Slugs must be unique and automatically generated from `name` if not provided during creation.
- Zero breaking changes to existing endpoints or database migrations (uses existing `Organization` and `InstitutionApplication` models).

## Review Focus
1. **Hybrid UUID vs Slug Lookup**: Fetching or patching an organization by its UUID must succeed even though DRF `lookup_field` default was `slug`.
2. **Quota Tampering Prevention**: Non-platform staff must never be able to alter `max_users`, `max_storage_gb`, or `is_active` via API calls.
3. **Auto-Slug Duplicate Collision**: Creating two institutions with the same name (e.g. "St. Joseph Secondary School") must generate unique slugs (e.g. `st-joseph-secondary-school-2`) rather than throwing an unhandled 500 error.
4. **Code Uniqueness Validation**: Attempting to create or edit an organization with an existing school code must return a 400 Bad Request with a clear validation error on the `code` field.
5. **Pending Application Badge Accuracy**: The pending applications chip must accurately reflect only open institution registration requests (`OPEN_STATUSES`).

---

### Task 1: Backend API Enhancements (`OrganizationSerializer` & `OrganizationViewSet`)

**Files:**
- Modify: `apps/accounts/serializers.py:359-373`
- Modify: `apps/accounts/views.py:474-505`
- Test: `apps/accounts/tests.py`

**Interfaces:**
- Consumes: `Organization` model (`apps/accounts/models.py`), `InstitutionApplication` model (`apps/registrations/models.py`), `OPEN_STATUSES`.
- Produces: 
  - `GET /api/v1/organizations/summary/` -> `{ total, active, suspended, total_members, pending_applications }`
  - `GET /api/v1/organizations/` -> extended with `code`, `institution_type`, `district`, `campuses_count`, `courses_count`
  - `GET / PATCH / DELETE /api/v1/organizations/<id_or_slug>/`

- [x] **Step 1: Write the failing tests for OrganizationViewSet summary and hybrid lookup**

```python
# In apps/accounts/tests.py or a new test method
def test_organization_summary_and_extended_fields(client, superadmin_user, sample_organization):
    client.force_login(superadmin_user)
    # Summary endpoint
    res = client.get('/api/v1/organizations/summary/')
    assert res.status_code == 200
    data = res.json()
    assert 'total' in data
    assert 'active' in data
    assert 'suspended' in data
    assert 'total_members' in data
    assert 'pending_applications' in data

    # Hybrid UUID lookup
    res_uuid = client.get(f'/api/v1/organizations/{sample_organization.id}/')
    assert res_uuid.status_code == 200
    assert res_uuid.json()['name'] == sample_organization.name

    # Check extended serializer fields
    assert 'code' in res_uuid.json()
    assert 'institution_type' in res_uuid.json()
    assert 'campuses_count' in res_uuid.json()
```

- [x] **Step 2: Run test to verify it fails**

Run: `pytest apps/accounts/tests.py -k "test_organization_summary" -v`
Expected: FAIL (404 or action not found)

- [x] **Step 3: Implement OrganizationSerializer and OrganizationViewSet enhancements**

1. In `apps/accounts/serializers.py`:
   - Add `campuses_count = serializers.IntegerField(source='campuses.count', read_only=True)`
   - Add `courses_count = serializers.IntegerField(source='courses.count', read_only=True)`
   - Include fields: `id`, `name`, `slug`, `code`, `description`, `logo`, `institution_type`, `district`, `city`, `country`, `address`, `email`, `phone`, `website`, `max_users`, `max_storage_gb`, `is_active`, `member_count`, `campuses_count`, `courses_count`, `created_at`, `updated_at`.
   - Mark `slug` as optional (`required=False`, `allow_blank=True`).

2. In `apps/accounts/views.py`:
   - Override `get_object()` in `OrganizationViewSet` to check whether `lookup_value` is a valid UUID or slug:
     ```python
     def get_object(self):
         lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
         val = self.kwargs[lookup_url_kwarg]
         queryset = self.filter_queryset(self.get_queryset())
         try:
             import uuid
             uuid_val = uuid.UUID(str(val))
             obj = queryset.filter(id=uuid_val).first()
             if obj:
                 self.check_object_permissions(self.request, obj)
                 return obj
         except (ValueError, TypeError):
             pass
         return super().get_object()
     ```
   - Update `search_fields = ['name', 'code', 'email', 'country', 'city', 'district']`
   - Update `filterset_fields = ['is_active', 'institution_type', 'district']`
   - Update `perform_create`:
     ```python
     def perform_create(self, serializer):
         if not _is_platform_staff(self.request.user):
             raise PermissionDenied(_('Only platform administrators can create organisations.'))
         name = serializer.validated_data.get('name', '')
         slug = serializer.validated_data.get('slug')
         if not slug and name:
             from django.utils.text import slugify
             base_slug = slugify(name) or 'org'
             slug = base_slug
             counter = 1
             while Organization.objects.filter(slug=slug).exists():
                 slug = f"{base_slug}-{counter}"
                 counter += 1
             serializer.save(slug=slug)
         else:
             serializer.save()
     ```
   - Add `@action(detail=False, methods=['get']) def summary(self, request)`:
     ```python
     @action(detail=False, methods=['get'])
     def summary(self, request):
         from apps.registrations.models import InstitutionApplication, OPEN_STATUSES
         qs = self.get_queryset()
         total = qs.count()
         active = qs.filter(is_active=True).count()
         suspended = qs.filter(is_active=False).count()
         total_members = User.objects.filter(organization__in=qs, is_active=True).count()
         pending = InstitutionApplication.objects.filter(status__in=OPEN_STATUSES).count()
         return Response({
             'total': total,
             'active': active,
             'suspended': suspended,
             'total_members': total_members,
             'pending_applications': pending,
         })
     ```

- [x] **Step 4: Run test to verify it passes**

Run: `pytest apps/accounts/tests.py -k "test_organization_summary" -v`
Expected: PASS

- [x] **Step 5: Commit**

```bash
git add apps/accounts/serializers.py apps/accounts/views.py apps/accounts/tests.py
git commit -m "feat(api): enhance OrganizationViewSet with summary endpoint, auto-slug, and hybrid lookup"
```

---

### Task 2: Route Registration, URL Wiring & Navigation

**Files:**
- Modify: `config/urls.py:393-397`
- Modify: `templates/base.html:2187-2200, 2896-2910`
- Modify: `apps/core/quick_links.py:120-130`
- Test: `apps/accounts/tests.py`

**Interfaces:**
- Consumes: Django URL resolver, `base.html` template.
- Produces: Route `/admin-tools/institutions/` (`name='admin-institutions'`) accessible in browser.

- [x] **Step 1: Write test for /admin-tools/institutions/ URL accessibility**

```python
def test_admin_institutions_page_access(client, superadmin_user, student_user):
    # Superadmin should succeed
    client.force_login(superadmin_user)
    res = client.get('/admin-tools/institutions/')
    assert res.status_code == 200

    # Unauthenticated should redirect to login
    client.logout()
    res_anon = client.get('/admin-tools/institutions/')
    assert res_anon.status_code in (302, 401, 403)
```

- [x] **Step 2: Run test to verify it fails**

Run: `pytest apps/accounts/tests.py -k "test_admin_institutions_page_access" -v`
Expected: FAIL (404)

- [x] **Step 3: Wire URL route and navigation links**

1. In `config/urls.py`:
   Add:
   ```python
   path('admin-tools/institutions/', page('admin_tools/institutions.html'), name='admin-institutions'),
   ```
2. In `templates/base.html`:
   Add the "Institutions & Orgs" navigation item under Institutional Admin sidebar and mobile drawer:
   ```html
   <a href="/admin-tools/institutions/" class="flex items-center gap-2 px-3 py-1.5 text-xs text-muted2 hover:text-text hover:bg-surf2 transition-colors">
     <svg class="w-3.5 h-3.5 text-sky shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8"><path stroke-linecap="round" stroke-linejoin="round" d="M12 21v-8.25M15.75 21v-8.25M8.25 21v-8.25M3 9l9-6 9 6m-1.5 12V10.332A48.36 48.36 0 0012 9.75c-2.551 0-5.056.2-7.5.582V21M3 21h18M12 6.75h.008v.008H12V6.75z"/></svg>
     {% trans "Institutions & Orgs" %}
   </a>
   ```
3. In `apps/core/quick_links.py`:
   Add:
   ```python
   {'href': '/admin-tools/institutions/', 'icon': 'building', 'label': _('Institutions & Orgs'), 'roles': ('superadmin',)},
   ```

- [x] **Step 4: Create placeholder template `templates/admin_tools/institutions.html` and verify test passes**

Run: `pytest apps/accounts/tests.py -k "test_admin_institutions_page_access" -v`
Expected: PASS

- [x] **Step 5: Commit**

```bash
git add config/urls.py templates/base.html apps/core/quick_links.py templates/admin_tools/institutions.html apps/accounts/tests.py
git commit -m "feat(nav): register /admin-tools/institutions/ route and navigation entry"
```

---

### Task 3: Institution Management Hub Frontend (`templates/admin_tools/institutions.html`)

**Files:**
- Create/Implement: `templates/admin_tools/institutions.html`

**Interfaces:**
- Consumes: `/api/v1/organizations/summary/`, `/api/v1/organizations/`, `/admin-tools/institution/?org=<id>`, `/admin-tools/campuses/?org=<id>`.
- Produces: Full interactive web UI with:
  - KPI Summary Cards
  - Pending applications warning chip
  - Real-time search & filters
  - Responsive Cards / Table Directory
  - Create Institution Modal with validation
  - Edit Institution Modal with quota controls
  - Suspend / Activate confirmation modal

- [x] **Step 1: Implement template structure with Alpine.js component**

Write `templates/admin_tools/institutions.html` extending `base.html` with:
- Top breadcrumbs & Pending Applications warning chip linking to `/admin-tools/registrations/?tab=institutions`.
- KPI grid (Total Institutions, Active, Suspended, Total Members).
- Search bar, type filter dropdown (primary, secondary, university, vocational, ngo, government, other), status filter dropdown (all, active, suspended), and Clear button.
- Dual format toggle: Cards Grid view vs Table view with localStorage persistence.
- Responsive grid of cards / table with institution logo, name, code, type badge, location, member/campus counts, and action buttons.
- Create Modal with fields: `name`, `code`, `institution_type`, `district`, `city`, `address`, `country`, `email`, `phone`, `website`, `max_users`, `max_storage_gb`, `is_active`.
- Edit Modal pre-populated with selected institution values, updating via `PATCH /api/v1/organizations/<id>/`.
- Suspend / Activate toggle dialog.
- Alpine.js `institutionsAdmin()` store with `init()`, `loadSummary()`, `loadOrganizations()`, `saveInstitution()`, `toggleStatus()`.

- [x] **Step 2: Verify in browser / automated template check**

Verify template syntax renders cleanly without Django template errors.
Run: `python manage.py check --templates`
Expected: System check identified no issues.

- [x] **Step 3: Commit**

```bash
git add templates/admin_tools/institutions.html
git commit -m "feat(ui): implement superadmin institutions management portal"
```

---

### Task 4: Bidirectional Cross-Links in Registrations Console

**Files:**
- Modify: `templates/admin_tools/registrations.html`

**Interfaces:**
- Consumes: `/admin-tools/institutions/`
- Produces: Visual cues and direct buttons in `/admin-tools/registrations/` allowing reviewers to jump to management.

- [x] **Step 1: Add header action button and tab links in registrations.html**

1. In the page header of `templates/admin_tools/registrations.html`:
   Add a quick-jump button in the top action bar:
   ```html
   <a href="/admin-tools/institutions/" class="al-btn al-btn-secondary al-btn-sm inline-flex items-center gap-1.5">
     <span>🏛️</span>
     <span>{% trans "Manage All Institutions" %}</span>
     <svg class="w-3.5 h-3.5 opacity-60" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-width="2" d="M14 5l7 7m0 0l-7 7m7-7H3"/></svg>
   </a>
   ```
2. In the `organizations` tab ("Approved institutions"):
   Add a direct action button on each row:
   ```html
   <a :href="'/admin-tools/institutions/?q=' + encodeURIComponent(r.code || r.name)" class="al-btn al-btn-ghost al-btn-sm" title="{% trans 'Manage in Hub' %}">
     {% trans "Manage" %}
   </a>
   ```

- [x] **Step 2: Test template compilation**

Run: `python manage.py check --templates`
Expected: Clean pass with 0 errors.

- [x] **Step 3: Commit**

```bash
git add templates/admin_tools/registrations.html
git commit -m "feat(registrations): add cross-links to institution management hub"
```

---

### Task 5: Comprehensive Verification & Audit

**Files:**
- Test: `apps/accounts/tests.py`

- [x] **Step 1: Run complete test suite for accounts and registrations**

Run: `pytest apps/accounts/tests.py apps/registrations/tests.py -v`
Expected: All tests pass.

- [x] **Step 2: Run verification script to test API endpoints & status codes**

Run a verification script that tests:
- `GET /api/v1/organizations/summary/`
- `POST /api/v1/organizations/` (creates institution and verifies auto-slug)
- `PATCH /api/v1/organizations/<id>/` (updates quota and metadata)
- `GET /admin-tools/institutions/` (returns 200 with all components)
- `GET /admin-tools/registrations/?tab=institutions` (returns 200 with cross-link)

- [x] **Step 3: Final Commit**

```bash
git commit --allow-empty -m "chore: verify superadmin institution management page integration"
```
