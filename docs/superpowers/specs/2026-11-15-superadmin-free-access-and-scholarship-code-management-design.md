# Superadmin Free Examination Access Code & Course Scholarship Code Management Design

**Date:** 2026-11-15  
**Target Pages:** `/admin-tools/exam-access-codes/`, `/exams/free/`, `/courses/<slug>/`  
**Target Roles:** Superadmin (`user.is_superuser` or `user.role == 'superadmin'`)

---

## 1. Overview & Architecture Goals

This system provides a dedicated, enterprise-grade management console in PassMark Online for Superadmins to create, track, manage, export, and audit:
1. **Free Examination Access Codes**: Unlocking standard and practice exams (WASSCE, BECE, NPSE) with customizable restrictions, unlimited attempts, or limited attempts.
2. **Course & Professional Course Scholarship Codes**: Granting students 100% free enrollment waivers for paid and professional courses, instantly activating enrollments and ledger scholarship awards.

The architecture directly reuses and extends `ExamAccessCode`, `ExamAccessGrant`, and `apps.finance.models.ScholarshipAward`, preserving 100% backward compatibility with existing practice exam systems, the `/exams/free/` wizard, and the finance ledger.

---

## 2. Data Model Extensions (`apps/exambank`)

### `ExamAccessCode`
Add fields to `apps/exambank/models.py` (Migration: `0009_access_code_management`):
- `code_category`: `CharField(max_length=20, choices=[('exam', 'Examination'), ('course_scholarship', 'Course Scholarship')], default='exam')`
- `code_type`: `CharField(max_length=20, choices=[('unlimited_shared', 'Unlimited Shared'), ('unlimited_single', 'Unlimited Single-User'), ('limited', 'Limited Use')], default='limited')`
- `code_plain`: `CharField(max_length=32, blank=True, null=True, help_text='Plain code for Superadmin voucher printing, copying, and exporting')`
- `max_redemptions`: Alter to `PositiveIntegerField(null=True, blank=True, help_text='Null = unlimited redemptions')`
- `starts_at`: `DateTimeField(null=True, blank=True, help_text='Activation date/time; cannot be used before this time')`
- `deactivated_at`: `DateTimeField(null=True, blank=True)`
- `deactivated_by`: `ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')`
- `deactivate_reason`: `CharField(max_length=300, blank=True)`
- `applies_to_courses`: `CharField(max_length=20, choices=[('all', 'All Courses'), ('professional_only', 'Professional Courses Only'), ('specific', 'Specific Courses')], default='all')`
- `target_courses`: `ManyToManyField('courses.Course', blank=True, related_name='access_codes')`

### Code Status State Machine
- `revoked`: `revoked_at is not None` (Permanent cessation; grants optionally revoked).
- `deactivated`: `is_active is False and revoked_at is None` (Temporarily paused; can be reactivated if not expired).
- `expired`: `expires_at is not None and expires_at <= timezone.now()`.
- `pending_activation`: `starts_at is not None and starts_at > timezone.now()`.
- `used_up`: `max_redemptions is not None and redemptions >= max_redemptions`.
- `active`: Usable for new redemptions.

Historical redemptions in `ExamAccessGrant` and `ScholarshipAward` are append-only and never deleted.

---

## 3. Backend Services & Workflows

### 3.1 Code Generation Engine (`apps/exambank/services/access_codes.py`)
- Cryptographically secure generation using `JOIN_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'` (10 chars, formatted `XXXXX-XXXXX`).
- Generates single codes or bulk batches (up to 500 codes per operation) with duplicate collision protection.
- Supports:
  - **Unlimited Shared-Use**: `max_redemptions = None`, unlimited redemptions across different students.
  - **Unlimited Single-User**: `max_redemptions = 1`, unlimited examination attempts (`attempts_per_redemption = None`).
  - **Limited-Use**: Configurable `max_redemptions` and `attempts_per_redemption`.
  - Configurable `starts_at` and `expires_at`.
  - Examination category (`exam_types`) and subject restrictions.
  - Course targets (`all`, `professional_only`, `specific`).
- Audited using `record_admin_action('EXAM_CODE_CREATE' or 'SCHOLARSHIP_CODE_CREATE')`.

### 3.2 Code Actions & Lifecycle
- **View / Copy**: Plain code retrieved from `code_plain` (gated strictly to Superadmin).
- **Edit**: Updates label, subject/exam restrictions, target courses, or valid days.
- **Activate / Deactivate / Reactivate**: Reversible pause/unpause. Deactivated codes immediately block redemptions. Reactivation checks that the code has not expired.
- **Extend Expiration**: Updates `expires_at` to a new future datetime.
- **Revoke**: Permanent revocation with mandatory reason and optional cascade to active grants.

### 3.3 Course Scholarship Redemption Workflow
- Endpoint: `POST /api/v1/courses/<slug>/redeem-scholarship/` and integrated parameter `scholarship_code` in `POST /api/v1/courses/<slug>/enroll/`.
- Redemption Steps:
  1. Validates code existence, category (`course_scholarship`), active status, dates (`starts_at` <= now <= `expires_at`), and redemption limits.
  2. Verifies course compatibility (checks `visibility == 'professional'` if `professional_only`, or course ID match).
  3. Increments code redemption counter conditionally in a database transaction (`select_for_update`).
  4. Enrolls user via `Enrollment.objects.get_or_create`.
  5. Opens or retrieves `FeeAccount`, applies a 100% full `ScholarshipAward`, and posts ledger entry.
  6. Automatically sets `Enrollment.status = 'active'`, giving immediate access to the course and lessons.
  7. Records tamper-evident audit row via `record_admin_action`.

### 3.4 Export & Printing Service (`apps/exambank/services/code_exports.py`)
- **Excel (.xlsx)**: Generates structured spreadsheets using `xlsx_response` with code details, status, redemption metrics, and restrictions.
- **CSV**: UTF-8 encoded with BOM.
- **ReportLab PDF**: Professionally designed PDF reports including:
  - Official PassMark Online logo from `apps.certificates.branding.platform_logo_path()`.
  - Summary metrics header.
  - Formatted tabular data with status badges.
  - Optional printable voucher cards/slips layout (6 per A4 sheet) for physical distribution.

---

## 4. Frontend Design (`templates/admin_tools/exam_access_codes.html`)

- **Role Gate**: Superadmin only (`request.user.is_superuser or request.user.role == 'superadmin'`).
- **Dashboard KPI Cards**:
  - Total Generated Codes
  - Active Codes
  - Expired Codes
  - Deactivated / Paused Codes
  - Total Redemptions
  - Codes Expiring Soon (< 7 days)
- **Interactive Controls**:
  - Search input (searches label, code hint, code text, organization).
  - Filter pills/dropdowns: Category (Exam vs Scholarship), Status (Active, Expired, Deactivated, Revoked), Code Type (Unlimited Shared, Single, Limited).
  - Bulk Action Toolbar: Select all / select individual rows, with actions: Activate, Deactivate, Extend Expiration, Export (Excel, CSV, PDF), Print, Revoke.
- **Modals & Drawers**:
  - **Generator Modal**: Tabs for Single Code vs Bulk Generation; options for Exam Code vs Course Scholarship Code; unlimited toggles; date pickers; course/subject pickers.
  - **Code Details & Edit Modal**: Edit metadata, view complete audit log, extend validity.
  - **Usage History Drawer**: Displays redemption table with candidate name, contact, redemption timestamp, exam categories, attempt counts, or enrolled course.
  - **Print Voucher View**: Clean print CSS stylesheet for vouchers and summary tables.

---

## 5. Security & Integrity

1. **Superadmin-Only Permission**: All management endpoints enforce `IsSuperadminUser` (`request.user.is_superuser or request.user.role == 'superadmin'`).
2. **Redemption Rate Limiting**: IP-based rate limiting via `ExamCodeThrottle` and cache counter `_attempt_key(ip)` prevents brute force attempts.
3. **Cryptographic Generation**: `secrets.choice` ensures non-guessable random tokens.
4. **Tamper-Evident Hash-Chained Audit Trail**: All creations, updates, state changes, and redemptions logged in `AuditLog` via `record_admin_action`.
