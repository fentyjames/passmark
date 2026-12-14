# Specification: Superadmin Institution & Organization Management Portal

**Date:** 2026-11-19  
**Status:** Implemented & Verified (Merged into main)  
**Target URL:** `/admin-tools/institutions/`  
**Related Route:** `/admin-tools/registrations/?tab=institutions`  

---

## 1. Executive Summary & Purpose

PassMark Online requires a centralized **Institution & Organization Management Portal** accessible to platform superadmins and platform staff. While `/admin-tools/registrations/?tab=institutions` handles the inbound application review queue for prospective schools, superadmins currently lack a dedicated, full-lifecycle management center to browse all active and suspended institutions, provision new institutions directly, edit institutional metadata and platform quotas, inspect branch campuses, and quickly jump into any individual institution's executive dashboard or configuration subsystems.

This specification outlines the hybrid architecture:
1. A dedicated administrative hub at `/admin-tools/institutions/`.
2. Bidirectional cross-links and notification bridges between the application review queue (`/admin-tools/registrations/`) and the new institution management hub.
3. Enhanced REST APIs (`/api/v1/organizations/`) supporting full CRUD, auto-slugification, advanced filtering, and aggregate KPI statistics.

---

## 2. Architecture & Data Flow

```mermaid
flowchart TD
    User["Superadmin Browser"] -->|Navigates| Hub["/admin-tools/institutions/"]
    Hub -->|GET /api/v1/organizations/summary/| SummaryAPI["KPI Summary & Pending Counts"]
    Hub -->|GET /api/v1/organizations/?...| OrgListAPI["Organization List API"]
    Hub -->|POST /api/v1/organizations/| CreateOrg["Provision Institution"]
    Hub -->|PATCH /api/v1/organizations/<id>/| UpdateOrg["Update Metadata / Quotas / Status"]
    
    Hub <-->|Cross-link| RegQueue["/admin-tools/registrations/?tab=institutions"]
    Hub -->|Deep-link ?org=<id>| SingleDashboard["/admin-tools/institution/?org=<id>"]
    Hub -->|Deep-link ?org=<id>| Campuses["/admin-tools/campuses/?org=<id>"]
    Hub -->|Deep-link ?scope=<id>| IDCards["/admin-tools/id-card-settings/?scope=<id>"]
```

### 2.1 Access Control & Permissions
- **Permitted Roles**: `superadmin` and platform staff (`is_platform_staff(user) == True`).
- **Gating**:
  - Web UI: Checks `request.user.role == 'superadmin' or request.user.is_superuser` and redirect/denies if unauthorized.
  - REST API: Enforced in `OrganizationViewSet` with `permission_classes = [IsAdminOrAbove]` and strict platform staff gating (`_is_platform_staff(request.user)`) for creation, deletion, quota modifications, and status changes.
- **Audit Logging**: All write operations (institution creation, quota modifications, suspension/activation) are captured in `AuditLog`.

---

## 3. Backend & API Specifications

### 3.1 Organization Model Reference (`apps/accounts/models.py`)
The existing `Organization` model contains:
- `id`: UUID (Primary Key)
- `name`: `CharField(255)`
- `slug`: `SlugField(unique=True)`
- `code`: `CharField(12, unique=True, null=True, blank=True)`
- `institution_type`: Choices (`primary`, `secondary`, `university`, `vocational`, `ngo`, `government`, `other`, `independent`)
- `district`: `CharField(100, blank=True)`
- `city`: `CharField(100, blank=True)`
- `country`: `CharField(100, default='Sierra Leone')`
- `address`: `TextField(blank=True)`
- `email`: `EmailField(blank=True)`
- `phone`: `CharField(20, blank=True)`
- `website`: `URLField(blank=True)`
- `logo`: `ImageField`
- `description`: `TextField(blank=True)`
- `max_users`: `PositiveIntegerField(default=1000)`
- `max_storage_gb`: `PositiveIntegerField(default=100)`
- `is_active`: `BooleanField(default=True)`
- `created_at` & `updated_at`: Timestamps

### 3.2 Serializer Enhancements (`apps/accounts/serializers.py`)
`OrganizationSerializer` is extended to include all relevant fields:
```python
class OrganizationSerializer(serializers.ModelSerializer):
    member_count = serializers.IntegerField(source='members.count', read_only=True)
    campuses_count = serializers.IntegerField(source='campuses.count', read_only=True)
    courses_count = serializers.IntegerField(source='courses.count', read_only=True)

    class Meta:
        model = Organization
        fields = [
            'id', 'name', 'slug', 'code', 'description', 'logo',
            'institution_type', 'district', 'city', 'country', 'address',
            'email', 'phone', 'website',
            'max_users', 'max_storage_gb', 'is_active',
            'member_count', 'campuses_count', 'courses_count',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'member_count', 'campuses_count', 'courses_count']
```

### 3.3 ViewSet Enhancements (`apps/accounts/views.py`)
Update `OrganizationViewSet`:
1. **Lookup by UUID or Slug**:
   Support lookup by both UUID (`id`) and `slug` so client calls can use `id` without ambiguity.
2. **Search & Filters**:
   - `search_fields = ['name', 'code', 'email', 'country', 'city', 'district']`
   - `filterset_fields = ['is_active', 'institution_type', 'district']`
3. **Automatic Slug Generation**:
   In `perform_create`, if `slug` is not supplied, auto-slugify the institution name with uniqueness suffix handling.
4. **Summary Action (`/api/v1/organizations/summary/`)**:
   Returns:
   ```json
   {
     "total": 42,
     "active": 39,
     "suspended": 3,
     "total_members": 15420,
     "pending_applications": 5
   }
   ```
   where `pending_applications` counts `InstitutionApplication.objects.filter(status__in=OPEN_STATUSES)`.

---

## 4. Frontend & User Interface (`templates/admin_tools/institutions.html`)

### 4.1 Page Structure
1. **Header & Context Bar**:
   - Breadcrumb: `Dashboard / Institutional Admin / Institutions & Organizations`
   - Pending Applications Chip (visible when `pending_applications > 0`): *"5 pending institution applications awaiting review"*, linking directly to `/admin-tools/registrations/?tab=institutions`.
   - Primary Action: **"+ New Institution"** button.

2. **KPI Overview Cards**:
   - Total Institutions
   - Active Institutions
   - Suspended Institutions
   - Total Enrolled Members

3. **Filter & Search Bar**:
   - Instant search input (name, code, district, city, email).
   - Type filter dropdown (`All Types`, `Primary`, `Secondary`, `University`, `Vocational`, `NGO`, `Government`, `Other`).
   - Status filter dropdown (`All Statuses`, `Active`, `Suspended`).
   - Clear Filters action button.
   - **View Switcher Toggle**: Instant toggle between Cards Grid (🔲) and Compact Table List (📋) with `localStorage ('inst_view_mode')` persistence.

4. **Institutions Directory (Responsive Cards & Compact Table)**:
   - Logo / Crest with colored uppercase fallback initials.
   - Institution Name and Monospace Code badge.
   - Type pill and geographical location (`[District, City]`).
   - Member & Campus count badges.
   - Status badge (Active: Emerald / Suspended: Red).
   - Action Suite:
     - 🏛️ **Dashboard**: Links to `/admin-tools/institution/?org=<id>`.
     - ✏️ **Edit**: Opens slide-out/modal to update institution metadata and quotas.
     - 🏢 **Campuses**: Links to `/admin-tools/campuses/?org=<id>`.
     - 🪪 **ID Cards**: Links to `/admin-tools/id-card-settings/?scope=<id>`.
     - ⏸️/▶️ **Suspend / Activate**: Confirmation dialog to toggle `is_active`.

5. **Modals**:
   - **Create Institution Modal**:
     - Fields: Name, Code (e.g. SL-SCH-001), Institution Type, District, City, Address, Email, Phone, Website, Max Users, Max Storage GB, Is Active.
     - Field-level validation error parsing and display.
   - **Edit Institution Modal**:
     - Pre-populated with selected institution values, handles PATCH submission and reactive UI update.
   - **Confirmation Modal**:
     - Confirmation for Suspend / Activate actions.

---

## 5. Bidirectional Registrations Cross-Links

1. In `templates/admin_tools/registrations.html`:
   - Add a prominent header button: *"🏛️ Manage All Institutions"* pointing to `/admin-tools/institutions/`.
   - On the `organizations` tab ("Approved institutions"), add a direct link on each row to open its management view in the new portal.
2. In `templates/base.html` & `apps/core/quick_links.py`:
   - Add `/admin-tools/institutions/` under the "Institutional Admin" navigation menu and admin quick links.

---

## 6. Verification & Testing Plan

1. **Automated Backend Tests (`apps/accounts/tests.py`)**:
   - Test `GET /api/v1/organizations/summary/` returns correct metrics and pending application counts.
   - Test `GET /api/v1/organizations/` filtering by status and search keywords.
   - Test `POST /api/v1/organizations/` creates organization with auto-generated slug.
   - Test `PATCH /api/v1/organizations/<id>/` updates profile and quotas for superadmins.
   - Test permission boundaries: non-superadmin cannot create or update quotas.
   - Test template rendering: `GET /admin-tools/institutions/` returns HTTP 200 for superadmins and 403/redirect for unauthenticated/unauthorized users.
2. **Interactive UI Verification**:
   - Verify KPI cards load live numbers.
   - Verify search and filter reactively filter the cards/table.
   - Verify "+ New Institution" modal creates a valid institution.
   - Verify "Edit Institution" updates metadata and quotas.
   - Verify Suspend/Activate toggles status with live badge updates.
   - Verify cross-links between registrations review queue and institution management work smoothly.
