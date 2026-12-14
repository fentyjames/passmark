# Superadmin Free Examination Access Code & Course Scholarship Code Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create a dedicated, enterprise-grade Free Examination Access Code and Course Scholarship Code Management page for the Superadmin in PassMark Online, supporting single/bulk generation, unlimited/limited usage, activation/expiration dates, usage history, bulk operations, analytics, Excel/CSV/PDF exports with PassMark branding, and seamless redemption for free exams and courses.

**Architecture:** Extend `ExamAccessCode` in `apps/exambank` to support both exam and course scholarship categories, unlimited shared redemptions, plain code viewing/exporting, activation dates (`starts_at`), and reversible deactivation. Implement dedicated Superadmin API endpoints, ReportLab PDF / Excel exports, finance ledger integration for instant course scholarships, and an Alpine.js responsive dashboard at `/admin-tools/exam-access-codes/`.

**Tech Stack:** Django 5.2, Django REST Framework, ReportLab, Alpine.js, Tailwind CSS, openpyxl / xlsx_response, Pytest.

**Spec:** `docs/superpowers/specs/2026-11-15-superadmin-free-access-and-scholarship-code-management-design.md`

## Global Constraints
- Target page: `/admin-tools/exam-access-codes/`
- Permissions: Strictly restricted to Superadmin (`user.is_superuser or user.role == 'superadmin'`)
- Code alphabet: `JOIN_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'` (10 chars, formatted `XXXXX-XXXXX`)
- Existing exams and redemption endpoints must not break (`/exams/free/`, `/api/v1/exam-bank/access/redeem/`)
- Historical redemption records in `ExamAccessGrant` and `ScholarshipAward` must never be deleted
- Rate-limiting enforced on redemptions per IP

## Review Focus
1. **Unlimited shared-use codes concurrent redemption**: Must handle multiple concurrent redemptions without race conditions or index errors when `max_redemptions` is null.
2. **Deactivated vs Revoked vs Expired state transitions**: Deactivated codes must immediately stop granting access; reactivating an expired code must be blocked unless its expiration date is also extended.
3. **Course Scholarship eligibility enforcement**: Professional courses (`visibility='professional'`) and specific course restrictions must be strictly validated during scholarship code redemption.
4. **Superadmin permission gating**: Non-superadmins (teachers, students, school admins, anonymous users) must receive 403 Forbidden on all management endpoints.
5. **ReportLab PDF generation with missing platform logo**: PDF generation must fall back gracefully to standard PassMark crest styling if no custom logo is uploaded in `PlatformBranding`.

---

### Task 1: Database Model Extensions and Migration (`apps/exambank`)

**Files:**
- Modify: `apps/exambank/models.py`
- Create: `apps/exambank/migrations/0009_access_code_management.py`
- Test: `tests/test_access_code_models.py`

**Interfaces:**
- Produces: `ExamAccessCode` with fields `code_category`, `code_type`, `code_plain`, nullable `max_redemptions`, `starts_at`, `deactivated_at`, `deactivated_by`, `deactivate_reason`, `applies_to_courses`, `target_courses`.

- [ ] **Step 1: Write failing test for extended ExamAccessCode fields**

```python
# tests/test_access_code_models.py
import pytest
from django.utils import timezone
from apps.exambank.models import ExamAccessCode
from apps.courses.models import Course

@pytest.mark.django_db
def test_exam_access_code_extended_fields():
    code = ExamAccessCode.objects.create(
        code_hash='test_hash_123',
        code_hint='123',
        code_plain='ABCDE-FGHKM',
        code_category='course_scholarship',
        code_type='unlimited_shared',
        max_redemptions=None,
        starts_at=timezone.now(),
        applies_to_courses='professional_only',
    )
    assert code.code_category == 'course_scholarship'
    assert code.code_type == 'unlimited_shared'
    assert code.max_redemptions is None
    assert code.code_plain == 'ABCDE-FGHKM'
    assert code.applies_to_courses == 'professional_only'
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_access_code_models.py -v`
Expected: FAIL (unexpected keyword arguments)

- [ ] **Step 3: Update ExamAccessCode model and create migration**

Modify `apps/exambank/models.py`:
- Make `max_redemptions = models.PositiveIntegerField(null=True, blank=True, default=1, help_text='Null = unlimited redemptions')`
- Add `code_category = models.CharField(max_length=20, choices=[('exam', 'Examination'), ('course_scholarship', 'Course Scholarship')], default='exam')`
- Add `code_type = models.CharField(max_length=20, choices=[('unlimited_shared', 'Unlimited Shared'), ('unlimited_single', 'Unlimited Single-User'), ('limited', 'Limited Use')], default='limited')`
- Add `code_plain = models.CharField(max_length=32, blank=True, null=True)`
- Add `starts_at = models.DateTimeField(null=True, blank=True)`
- Add `deactivated_at = models.DateTimeField(null=True, blank=True)`
- Add `deactivated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')`
- Add `deactivate_reason = models.CharField(max_length=300, blank=True)`
- Add `applies_to_courses = models.CharField(max_length=20, choices=[('all', 'All Courses'), ('professional_only', 'Professional Courses Only'), ('specific', 'Specific Courses')], default='all')`
- Add `target_courses = models.ManyToManyField('courses.Course', blank=True, related_name='exam_access_codes')`

Run: `python manage.py makemigrations exambank --name access_code_management`
Run: `python manage.py migrate exambank`

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_access_code_models.py -v`
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add apps/exambank/models.py apps/exambank/migrations/ tests/test_access_code_models.py
git commit -m "feat(exambank): extend ExamAccessCode model for scholarships and unlimited usage"
```

---

### Task 2: Code Generation, Lifecycle & Extended Service Layer (`apps/exambank/services/access_codes.py`)

**Files:**
- Modify: `apps/exambank/services/access_codes.py`
- Modify: `apps/exambank/services/entitlements.py`
- Test: `tests/test_access_code_services.py`

**Interfaces:**
- Produces:
  - `status_of(code, now=None) -> str` ('revoked', 'deactivated', 'expired', 'pending_activation', 'used_up', 'active')
  - `create(actor, *, code_category='exam', code_type='limited', ...) -> (ExamAccessCode, str)`
  - `bulk_create(actor, *, count=1, ...) -> List[Tuple[ExamAccessCode, str]]`
  - `deactivate(actor, code, reason, request=None) -> ExamAccessCode`
  - `reactivate(actor, code, request=None) -> ExamAccessCode`
  - `extend_expiration(actor, code, new_expires_at, request=None) -> ExamAccessCode`
  - Updated `redeem(user, visitor, plain, request=None)` with unlimited and `starts_at` handling

- [ ] **Step 1: Write failing tests for code lifecycle and bulk creation**

```python
# tests/test_access_code_services.py
import pytest
from datetime import timedelta
from django.utils import timezone
from apps.exambank.services import access_codes
from apps.exambank.models import ExamAccessCode

@pytest.mark.django_db
def test_access_code_lifecycle_and_bulk(superuser):
    now = timezone.now()
    # Bulk create
    codes = access_codes.bulk_create(superuser, count=5, code_category='exam', code_type='unlimited_shared', max_redemptions=None)
    assert len(codes) == 5
    code_row, plain = codes[0]
    assert code_row.code_plain == plain
    assert access_codes.status_of(code_row) == 'active'

    # Deactivate
    access_codes.deactivate(superuser, code_row, reason="Testing pause")
    code_row.refresh_from_db()
    assert access_codes.status_of(code_row) == 'deactivated'
    assert not code_row.is_active

    # Reactivate
    access_codes.reactivate(superuser, code_row)
    code_row.refresh_from_db()
    assert access_codes.status_of(code_row) == 'active'

    # Extend expiration
    future = now + timedelta(days=30)
    access_codes.extend_expiration(superuser, code_row, future)
    code_row.refresh_from_db()
    assert code_row.expires_at == future
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_access_code_services.py -v`
Expected: FAIL

- [ ] **Step 3: Implement lifecycle methods, bulk generation, and status checks in access_codes.py**

In `apps/exambank/services/access_codes.py`:
- Update `status_of(code, now=None)`:
  - If `code.revoked_at`: return `'revoked'`
  - If `not code.is_active`: return `'deactivated'`
  - If `code.expires_at and code.expires_at <= now`: return `'expired'`
  - If `code.starts_at and code.starts_at > now`: return `'pending_activation'`
  - If `code.max_redemptions is not None and code.redemptions >= code.max_redemptions`: return `'used_up'`
  - Else: return `'active'`
- Update `create()`: save `code_plain=display(plain)`, `code_category`, `code_type`, `starts_at`, `applies_to_courses`, set `target_courses`.
- Implement `bulk_create(actor, count=1, ...)`: Loop up to count (max 500) within atomic transaction, recording batch audit log.
- Implement `deactivate(actor, code, reason, request=None)`.
- Implement `reactivate(actor, code, request=None)`: Block if expired without new date.
- Implement `extend_expiration(actor, code, new_expires_at, request=None)`.
- Update `redeem()`:
  - In conditional update: if `code.max_redemptions is None`, increment redemptions without ceiling check.
  - Reject if `status_of(code)` != `'active'`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_access_code_services.py -v`
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add apps/exambank/services/access_codes.py tests/test_access_code_services.py
git commit -m "feat(exambank): implement code lifecycle, bulk creation, and unlimited shared redemptions"
```

---

### Task 3: Course Scholarship Redemption Engine & Endpoints (`apps/courses/` & `apps/finance/`)

**Files:**
- Create: `apps/courses/scholarship_codes.py`
- Modify: `apps/courses/views.py`
- Modify: `apps/courses/urls.py`
- Test: `tests/test_course_scholarship_redemption.py`

**Interfaces:**
- Produces: `redeem_course_scholarship(user, code_plain, course, request=None) -> dict`
- Endpoints: `POST /api/v1/courses/<slug>/redeem-scholarship/` and support `scholarship_code` in `POST /api/v1/courses/<slug>/enroll/`

- [ ] **Step 1: Write failing test for course scholarship code redemption**

```python
# tests/test_course_scholarship_redemption.py
import pytest
from apps.courses.models import Course, Enrollment
from apps.finance.models import ScholarshipAward, FeeAccount
from apps.exambank.services import access_codes
from apps.courses.scholarship_codes import redeem_course_scholarship

@pytest.mark.django_db
def test_course_scholarship_redemption_grants_immediate_access(student_user, superuser):
    course = Course.objects.create(
        title="Professional Full Stack Development",
        slug="prof-fullstack",
        price=150.00,
        currency="SLE",
        is_free=False,
        visibility=Course.VISIBILITY_PROFESSIONAL,
        status="published"
    )
    # Create scholarship code
    code_row, plain = access_codes.create(
        superuser,
        code_category='course_scholarship',
        code_type='limited',
        max_redemptions=1,
        applies_to_courses='professional_only'
    )
    result = redeem_course_scholarship(student_user, plain, course)
    assert result['success'] is True
    enrollment = Enrollment.objects.get(student=student_user, course=course)
    assert enrollment.status == Enrollment.STATUS_ACTIVE
    award = ScholarshipAward.objects.get(student=student_user, course=course)
    assert award.status == ScholarshipAward.STATUS_APPLIED
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_course_scholarship_redemption.py -v`
Expected: FAIL (module not found)

- [ ] **Step 3: Implement redeem_course_scholarship service and connect endpoints**

Create `apps/courses/scholarship_codes.py`:
- Normalize and look up `ExamAccessCode` where `code_category='course_scholarship'`.
- Validate status: must be `'active'`, `starts_at <= now <= expires_at`.
- Check course scope: if `applies_to_courses == 'professional_only'`, check `course.visibility == Course.VISIBILITY_PROFESSIONAL`. If `'specific'`, check `course in code.target_courses.all()`.
- Atomically increment redemptions and create grant/record.
- Call `Enrollment.objects.get_or_create(student=user, course=course)`.
- Open fee account via `finance.open_account()`, create `ScholarshipAward(coverage_type='full', status=ScholarshipAward.STATUS_APPLIED)`, apply award to account, and call `sync_enrollment_access(account)` to set enrollment to `active`.
- Audit action via `record_admin_action`.

In `apps/courses/views.py`:
- Add action `@action(detail=True, methods=['post'], url_path='redeem-scholarship')`.
- In existing `_enroll()`, check `request.data.get('scholarship_code')`; if provided, execute `redeem_course_scholarship`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_course_scholarship_redemption.py -v`
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add apps/courses/scholarship_codes.py apps/courses/views.py tests/test_course_scholarship_redemption.py
git commit -m "feat(courses): add scholarship code redemption for regular and professional courses"
```

---

### Task 4: Superadmin Code Management API Endpoints & Analytics (`apps/exambank/access_views.py`)

**Files:**
- Modify: `apps/exambank/access_views.py`
- Modify: `apps/exambank/urls.py`
- Test: `tests/test_superadmin_code_apis.py`

**Interfaces:**
- Produces:
  - `GET /api/v1/exam-bank/codes/` (paginated, searchable, filterable)
  - `POST /api/v1/exam-bank/codes/bulk-create/`
  - `POST /api/v1/exam-bank/codes/bulk-action/`
  - `GET /api/v1/exam-bank/codes/analytics/`
  - `POST /api/v1/exam-bank/codes/<id>/deactivate/`
  - `POST /api/v1/exam-bank/codes/<id>/reactivate/`
  - `POST /api/v1/exam-bank/codes/<id>/extend/`
  - `GET /api/v1/exam-bank/codes/<id>/redemptions/`

- [ ] **Step 1: Write failing test for Superadmin management endpoints and permissions**

```python
# tests/test_superadmin_code_apis.py
import pytest
from rest_framework.test import APIClient
from apps.exambank.services import access_codes

@pytest.mark.django_db
def test_superadmin_code_apis_security_and_actions(superuser, student_user, teacher_user):
    c = APIClient()
    
    # Non-superadmin forbidden
    c.force_authenticate(student_user)
    r = c.get('/api/v1/exam-bank/codes/analytics/')
    assert r.status_code == 403

    c.force_authenticate(teacher_user)
    r = c.post('/api/v1/exam-bank/codes/bulk-create/', {'count': 5})
    assert r.status_code == 403

    # Superadmin success
    c.force_authenticate(superuser)
    r = c.get('/api/v1/exam-bank/codes/analytics/')
    assert r.status_code == 200
    assert 'total_codes' in r.data
    assert 'active_codes' in r.data

    # Bulk create
    r = c.post('/api/v1/exam-bank/codes/bulk-create/', {
        'count': 3,
        'code_category': 'exam',
        'code_type': 'unlimited_shared',
        'exam_types': ['WASSCE']
    })
    assert r.status_code == 201
    assert len(r.data['codes']) == 3
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_superadmin_code_apis.py -v`
Expected: FAIL

- [ ] **Step 3: Implement Superadmin permission, CodeSerializer extensions, and CodeViewSet actions**

In `apps/exambank/access_views.py`:
- Define `IsSuperadminOnly` permission: `request.user.is_authenticated and (request.user.is_superuser or getattr(request.user, 'role', '') == 'superadmin')`.
- In `CodeSerializer`: add `code_plain`, `code_category`, `code_type`, `starts_at`, `deactivated_at`, `applies_to_courses`, `target_courses`. Return `code_plain` only for Superadmin.
- In `CodeViewSet`:
  - Enhance `get_queryset()`: search by `q` (label, code_hint, code_plain), filter by `category`, `type`, `status`, `organization`.
  - Add `@action(detail=False, methods=['post'], url_path='bulk-create')`
  - Add `@action(detail=False, methods=['post'], url_path='bulk-action')`
  - Add `@action(detail=False, methods=['get'], url_path='analytics')`
  - Add `@action(detail=True, methods=['post']) def deactivate(self, request, pk=None)`
  - Add `@action(detail=True, methods=['post']) def reactivate(self, request, pk=None)`
  - Add `@action(detail=True, methods=['post']) def extend(self, request, pk=None)`
  - Enhance `redemptions` action to return enrolled course info for scholarship codes.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_superadmin_code_apis.py -v`
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add apps/exambank/access_views.py apps/exambank/urls.py tests/test_superadmin_code_apis.py
git commit -m "feat(exambank): add superadmin code management, bulk operations, and analytics APIs"
```

---

### Task 5: Export (Excel, CSV) and Branded PDF Generation (`apps/exambank/services/code_exports.py`)

**Files:**
- Create: `apps/exambank/services/code_exports.py`
- Modify: `apps/exambank/access_views.py`
- Test: `tests/test_code_exports.py`

**Interfaces:**
- Produces:
  - `codes_to_csv(queryset) -> str`
  - `codes_to_xlsx(queryset) -> bytes`
  - `codes_to_pdf(queryset, actor, format='report'|'vouchers') -> bytes`
  - Endpoint: `GET /api/v1/exam-bank/codes/export/?format=csv|xlsx|pdf&view=report|vouchers`

- [ ] **Step 1: Write failing test for CSV, XLSX, and PDF report/voucher export**

```python
# tests/test_code_exports.py
import pytest
from apps.exambank.models import ExamAccessCode
from apps.exambank.services import access_codes, code_exports

@pytest.mark.django_db
def test_code_exports_generate_valid_files(superuser):
    access_codes.create(superuser, label="Test Exam Code", code_category="exam", code_type="unlimited_shared")
    access_codes.create(superuser, label="Test Course Code", code_category="course_scholarship", code_type="limited")
    qs = ExamAccessCode.objects.all()

    # CSV
    csv_data = code_exports.codes_to_csv(qs)
    assert "Test Exam Code" in csv_data
    assert "Test Course Code" in csv_data

    # XLSX
    xlsx_bytes = code_exports.codes_to_xlsx(qs)
    assert len(xlsx_bytes) > 0

    # PDF Report
    pdf_report = code_exports.codes_to_pdf(qs, superuser, mode='report')
    assert pdf_report.startswith(b'%PDF-')

    # PDF Vouchers
    pdf_vouchers = code_exports.codes_to_pdf(qs, superuser, mode='vouchers')
    assert pdf_vouchers.startswith(b'%PDF-')
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_code_exports.py -v`
Expected: FAIL

- [ ] **Step 3: Implement code_exports.py with ReportLab, branding, and openpyxl**

Create `apps/exambank/services/code_exports.py`:
- `codes_to_csv`: standard CSV writer with utf-8-sig.
- `codes_to_xlsx`: uses `openpyxl` or `utils.xlsx_export.xlsx_response`.
- `codes_to_pdf`:
  - Retrieves `platform_logo_path()` from `apps.certificates.branding`.
  - In `mode='report'`: A4 table layout, title header, PassMark branding logo, KPI summary, and code details.
  - In `mode='vouchers'`: Printable grid (e.g. 6 cut-out vouchers per page) with code, category, restrictions, PassMark logo, and instructions.
- Add `export` action in `CodeViewSet` returning appropriate `HttpResponse` and headers (`Content-Disposition: attachment; filename=...`).

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_code_exports.py -v`
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add apps/exambank/services/code_exports.py apps/exambank/access_views.py tests/test_code_exports.py
git commit -m "feat(exambank): implement Excel, CSV, and branded ReportLab PDF exports and vouchers"
```

---

### Task 6: Dedicated Superadmin Frontend Page & Navigation (`templates/admin_tools/exam_access_codes.html`)

**Files:**
- Create: `templates/admin_tools/exam_access_codes.html`
- Modify: `apps/exambank/views.py`
- Modify: `config/urls.py`
- Modify: `templates/base.html`
- Modify: `apps/core/quick_links.py`
- Test: `tests/test_superadmin_access_code_page.py`

**Interfaces:**
- Produces: Route `/admin-tools/exam-access-codes/` gated to Superadmin.

- [ ] **Step 1: Write failing test for page rendering and superadmin authorization**

```python
# tests/test_superadmin_access_code_page.py
import pytest
from django.test import Client

@pytest.mark.django_db
def test_superadmin_access_code_page_authorization(superuser, student_user, teacher_user):
    c = Client()
    # Anonymous redirects or 403
    r = c.get('/admin-tools/exam-access-codes/')
    assert r.status_code in (302, 403)

    # Student forbidden
    c.force_login(student_user)
    r = c.get('/admin-tools/exam-access-codes/')
    assert r.status_code == 403

    # Teacher forbidden
    c.force_login(teacher_user)
    r = c.get('/admin-tools/exam-access-codes/')
    assert r.status_code == 403

    # Superadmin success
    c.force_login(superuser)
    r = c.get('/admin-tools/exam-access-codes/')
    assert r.status_code == 200
    assert b'Free Access &amp; Scholarship Code Management' in r.content or b'Free Examination Access Code Management' in r.content
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_superadmin_access_code_page.py -v`
Expected: FAIL (404 not found)

- [ ] **Step 3: Create view, template, navigation links, and wire URL**

1. In `apps/exambank/views.py`:
   - Create `access_codes_admin_page(request)` with permission check `if not (request.user.is_superuser or getattr(request.user, 'role', '') == 'superadmin'): raise PermissionDenied`.
   - Pass available categories, courses, and exam types in context.
2. In `config/urls.py`:
   - Add `path('admin-tools/exam-access-codes/', exambank_views.access_codes_admin_page, name='admin-exam-access-codes')`.
3. In `templates/base.html` & `apps/core/quick_links.py`:
   - Add link `/admin-tools/exam-access-codes/` under the Superadmin admin tools dropdown.
4. In `templates/admin_tools/exam_access_codes.html`:
   - Alpine.js `accessCodeManager()` component.
   - Dashboard KPI stat cards.
   - Search & multi-filter controls (Category, Type, Status, School).
   - Bulk actions toolbar.
   - Rich interactive table with copy-to-clipboard, view details, status badges, and action dropdown.
   - Single & Bulk Code Generation modal.
   - Usage History drawer.
   - Export & Print dialogs.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_superadmin_access_code_page.py -v`
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add apps/exambank/views.py config/urls.py templates/base.html apps/core/quick_links.py templates/admin_tools/exam_access_codes.html tests/test_superadmin_access_code_page.py
git commit -m "feat(ui): add dedicated superadmin access code and scholarship management page"
```

---

### Task 7: Course Detail Page Scholarship Code Input UI (`templates/courses/detail.html`)

**Files:**
- Modify: `templates/courses/detail.html`
- Test: `tests/test_course_scholarship_ui.py`

**Interfaces:**
- Produces: Expandable "Have a scholarship code?" input and submission handler on `/courses/<slug>/`.

- [ ] **Step 1: Write failing test verifying course page exposes scholarship code interaction**

```python
# tests/test_course_scholarship_ui.py
import pytest
from django.test import Client
from apps.courses.models import Course

@pytest.mark.django_db
def test_course_detail_page_includes_scholarship_code_ui(student_user):
    c = Course.objects.create(
        title="Advanced AI Systems",
        slug="advanced-ai",
        price=200.00,
        currency="SLE",
        is_free=False,
        visibility=Course.VISIBILITY_PROFESSIONAL,
        status="published"
    )
    client = Client()
    client.force_login(student_user)
    r = client.get(f'/courses/{c.slug}/')
    assert r.status_code == 200
    content = r.content.decode()
    assert 'scholarship' in content.lower() or 'redeem-scholarship' in content
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_course_scholarship_ui.py -v`
Expected: FAIL

- [ ] **Step 3: Update templates/courses/detail.html to support scholarship code input**

In `templates/courses/detail.html`:
- For un-enrolled or pending courses with fees or professional visibility, add a clean Alpine.js disclosure:
  - `<div x-data="{ showScholarship: false, scholarshipCode: '', scholarshipBusy: false, scholarshipErr: '' }">`
  - Toggle: "Have a scholarship code? Enter it here"
  - Input field + "Apply Scholarship" button.
  - Calls `POST /api/v1/courses/<slug>/redeem-scholarship/` with `{ code: scholarshipCode }`.
  - On success: refreshes course state, sets `isEnrolled = true`, displays success toast, and links directly to lessons.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_course_scholarship_ui.py -v`
Expected: PASS

- [ ] **Step 5: Commit changes**

```bash
git add templates/courses/detail.html tests/test_course_scholarship_ui.py
git commit -m "feat(courses): add scholarship code input and instant activation to course detail UI"
```

---

### Task 8: End-to-End Regression, Rate Limiting & System Verification

**Files:**
- Create: `tests/test_access_code_system_e2e.py`
- Test: All access, exam, and course test suites

**Interfaces:**
- Produces: Complete verification report for free exams, practice exams, course scholarships, rate limits, and audit trails.

- [ ] **Step 1: Write comprehensive end-to-end test suite**

```python
# tests/test_access_code_system_e2e.py
import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from apps.exambank.services import access_codes
from apps.courses.models import Course, Enrollment

@pytest.mark.django_db
def test_full_e2e_flow_exam_and_scholarship(superuser, student_user):
    client = APIClient()
    client.force_authenticate(superuser)

    # 1. Superadmin generates unlimited shared exam code
    r = client.post('/api/v1/exam-bank/codes/', {
        'code_category': 'exam',
        'code_type': 'unlimited_shared',
        'label': 'National Exam Outreach',
        'exam_types': ['WASSCE', 'BECE'],
    })
    assert r.status_code == 201
    exam_code_plain = r.data['code']

    # 2. Student redeems exam code at /api/v1/exam-bank/access/redeem/
    student_client = APIClient()
    student_client.force_authenticate(student_user)
    r_redeem = student_client.post('/api/v1/exam-bank/access/redeem/', {'code': exam_code_plain})
    assert r_redeem.status_code == 201

    # 3. Superadmin generates course scholarship code
    course = Course.objects.create(title="Cloud Computing", slug="cloud-comp", price=100.0, is_free=False, status="published")
    r_course = client.post('/api/v1/exam-bank/codes/', {
        'code_category': 'course_scholarship',
        'code_type': 'limited',
        'max_redemptions': 1,
        'applies_to_courses': 'all'
    })
    course_code_plain = r_course.data['code']

    # 4. Student redeems course scholarship code
    r_cs = student_client.post(f'/api/v1/courses/{course.slug}/redeem-scholarship/', {'code': course_code_plain})
    assert r_cs.status_code == 200
    assert Enrollment.objects.get(student=student_user, course=course).status == Enrollment.STATUS_ACTIVE

    # 5. Check Superadmin analytics endpoint updates
    r_analytics = client.get('/api/v1/exam-bank/codes/analytics/')
    assert r_analytics.data['total_redemptions'] >= 2
```

- [ ] **Step 2: Run end-to-end tests**

Run: `pytest tests/test_access_code_system_e2e.py -v`
Expected: PASS

- [ ] **Step 3: Run full regression tests on existing exam access and practice pages**

Run: `pytest tests/test_exam_access.py tests/test_exam_free_page.py -v`
Expected: All existing tests PASS without regression

- [ ] **Step 4: Commit test suite**

```bash
git add tests/test_access_code_system_e2e.py
git commit -m "test: add comprehensive end-to-end verification for access code and scholarship system"
```
