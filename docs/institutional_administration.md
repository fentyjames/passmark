# Institutional Administration, Multi-Campus Governance & Student 360° Guide

`apps.accounts`, `apps.curriculum`, `apps.attendance`, and `apps.schedule` provide complete enterprise-grade institutional administration, multi-campus partitioning, attribute-based access control (ABAC), centralized Student 360° synthesis, intelligent timetable scheduling, comprehensive attendance with offline outbox synchronization, executive decision support, and safeguarded guardian oversight for PassMark Online.

---

## 1. Architecture & Design Principles

1. **Multi-Campus Awareness & Tenancy Scoping:**
   - Institutions (`Organization`) can span multiple operational campuses (`Campus`) and belong to multi-school boards or trusts (`OrganizationGroup`).
   - All student enrollments, attendance registers, and timetable scheduling are partitioned by `CampusMembership` while preserving historical records upon transfer (`CampusTransfer`).

2. **Attribute-Based & Scoped Role Access Control (ABAC):**
   - Fine-grained permission assignments (`UserRoleAssignment`) are bound to explicit scopes (`institution`, `campus`, `class_arm`).
   - Time-limited delegations (`TemporaryPermission`) automatically expire.
   - Explicit denials (`RolePermissionDenial`) override any inherited role grant.
   - Dual-authorization escalation requests (`PermissionEscalationRequest`) enforce strict duty segregation.

3. **Student 360° Unified Synthesis:**
   - Synthesizes 12 academic and administrative domains into a single timeline and profile console (`/students/<id>/360/`): demographics, class enrollment, continuous assessments, national exam practice history, fee ledgers, certificates, attendance reliability, disciplinary records, and pastoral notes.

4. **Offline-First Resilience with Idempotent Outbox Synchronization:**
   - Class roll calls and attendance marks can be executed completely disconnected.
   - Local roster and session data are cached in `localStorage`.
   - Outbox queueing with client-side timestamps prevents last-write-wins overwrites when reconnected.

---

## 2. Multi-Campus Hierarchy & School Groups

### Data Models (`apps/accounts/models.py`)

- **`OrganizationGroup`**: Educational conglomerate, district trust, or national school board (e.g. Western Area Secondary Schools Trust).
- **`Campus`**: Physical or regional branch of an institution (e.g. Main Campus, North Branch). Holds its own administrator, physical location, and facilities.
- **`CampusMembership`**: Links students and staff to specific campuses with a designated primary branch.
- **`CampusTransfer`**: State machine (`pending` → `approved` → `completed` / `rejected`) governing student movement between campuses while preserving transcripts and attendance continuity.

### Scoping Helpers (`apps/accounts/org_scoping.py`)

- `scope_to_campus(qs, campus)`: Restricts records to a specific campus branch.
- `scope_for_user(qs, user)`: Filters records based on user's active campus memberships and institutional role assignments.

### Administration UI
- **Campuses & Transfers Console:** [`/admin-tools/campuses/`](http://localhost:8001/admin-tools/campuses/) allows campus administrators to create branches, inspect student distributions, and approve inter-campus relocation requests.

---

## 3. Institutional Roles & Granular ABAC Permissions

### Data Models (`apps/accounts/models.py`)

- **`InstitutionalRole`**: Customizable institutional job titles (e.g., Principal, Vice Principal, Junior Bursar, Registrar, Head of Department, Examination Officer).
- **`RolePermission`**: Granular permission codenames mapped to roles (e.g., `student.view`, `student.edit`, `finance.record_payment`, `attendance.mark`, `timetable.manage`).
- **`UserRoleAssignment`**: Scoped assignment of roles to users, supporting:
  - `scope_type`: `institution`, `campus`, `class_arm`.
  - `scope_id`: UUID of the scoped target entity.
- **`TemporaryPermission`**: Timezone-aware delegations with an explicit `expires_at` timestamp.
- **`RolePermissionDenial`**: Explicit permission blacklist that overrides any role or group grant.
- **`PermissionEscalationRequest`**: Request workflow where users submit justification for temporary privilege elevation. Self-approval is strictly prohibited.

### Permission Evaluation (`apps/accounts/institutional_permissions.py`)

```python
has_institutional_permission(user, permission_code, scope_type='institution', scope_id=None)
```
Evaluation logic follows:
1. Superuser / Superadmin → Granted unconditionally.
2. Explicit `RolePermissionDenial` for `permission_code` → **Denied immediately**.
3. Valid non-expired `TemporaryPermission` in target scope → Granted.
4. Active `UserRoleAssignment` matching target scope with associated `RolePermission` → Granted.
5. Otherwise → Denied.

### Administration UI
- **Roles & ABAC Console:** [`/admin-tools/roles/`](http://localhost:8001/admin-tools/roles/) provides role management, permission assignment, temporary delegation grants, and escalation approvals.

---

## 4. Centralized Student 360° Profile & Timeline

### Service Layer (`apps/curriculum/services/student_360.py`)

Aggregates student records across all domains:
- **Demographics & Identification:** Name, national ID, digital student ID card link (`/profile/id-card/`), emergency contacts, primary campus.
- **Academics & Continuous Assessments:** Class arm placement, WAEC continuous assessment scores (`PaperAssessmentScore`), letter grades (A1 to F9), teacher remarks.
- **National Exam Practice:** CBT simulator attempts, scores, time taken, syllabus strand proficiency.
- **Finance & School Fees:** Dual-mode fee balances, payment transactions, official receipts, fee waiver status.
- **Attendance Standing:** Total sessions, present/late/absent counts, overall attendance percentage, chronic absenteeism risk category.
- **Disciplinary & Pastoral Records:** `StudentDisciplineRecord` entries, incident severity, actions taken, review status.
- **Chronological Unified Timeline:** Reverse-chronological event timeline synthesizing admissions, enrollments, assessment results, attendance warnings, fee receipts, and disciplinary events.

### Student 360° UI
- Accessible via [`/students/<id>/360/`](http://localhost:8001/students/<id>/360/) with quick access from the Guardian Dashboard, Teacher Roster, and Admin Users directory.

---

## 5. Intelligent Timetable & Conflict Engine

### Data Models (`apps/schedule/models.py`)

- **`Classroom`**: Room number/name, campus, capacity, facility tags (e.g. Science Lab, Computer Lab, Lecture Hall).
- **`TeacherAvailability`**: Recurring availability matrix per teacher by day of the week and period numbers.
- **`Timetable`**: Master schedule container for an academic year and term.
- **`TimetableEntry`**: Schedule slot binding `timetable`, `class_arm`, `subject_name`, `teacher`, `classroom`, `day_of_week`, `period_number`, `start_time`, `end_time`.
- **`SubstituteAssignment`**: Temporary cover workflow assigning a substitute instructor to a timetable slot with reason and confirmation tracking.

### Conflict Detection Engine (`apps/schedule/services.py`)

`detect_timetable_conflicts(timetable)` validates four critical constraints:
1. **Teacher Clashes:** A teacher scheduled in two different classrooms or class arms during the same day and period.
2. **Room Double-Bookings:** A classroom assigned to multiple classes simultaneously.
3. **Class Arm Overlaps:** A student class arm scheduled for more than one subject at the same time.
4. **Room Capacity Violations:** Enrolled class arm student count exceeding classroom seating capacity.

### Automated Heuristic Generation

`generate_automated_timetable(timetable, class_arms, subjects, classrooms)` uses constraint satisfaction to assign periods while checking teacher availability and room capacities.

### Timetable UI & Printable PDF Export
- **Master Timetables:** [`/schedule/timetables/`](http://localhost:8001/schedule/timetables/) displays an interactive weekly grid with filter controls by Class Arm, Teacher, or Classroom, conflict alert badges, and a publication-ready ReportLab landscape A4 PDF export.
- **Export Modes:**
  - `GET /api/v1/timetables/<id>/export_pdf/`: Generates a multi-page whole-school Timetable Booklet with a dedicated page per class arm and official sign-off lines.
  - `GET /api/v1/timetables/<id>/export_pdf/?class_arm=<id>`: Generates a single-sheet landscape schedule tailored for a specific class noticeboard.
  - `GET /api/v1/timetables/<id>/export_pdf/?teacher=<id>`: Generates an individual faculty workload schedule.

---

## 6. Comprehensive Attendance & Offline-First Operations

### Data Models (`apps/attendance/models.py`)

- **`AttendanceSession`**: Supports morning, afternoon, daily roll call, subject period, and ad-hoc sessions linked to campus and class arm.
- **`AttendanceRecord`**: Student attendance entry (`present`, `late`, `absent`, `excused`, `early_departure`) with client timestamp.
- **`StaffAttendance`**: Staff clock-in/out records, campus tracking, leave status.
- **`AttendanceCorrectionRequest`**: Administrative correction workflow preserving original status and recording justification.

### Offline-First Architecture

1. **Reactive Connectivity Indicator:** The attendance console (`/attendance/`) features a live status pill monitoring network state and counting pending outbox items via `window.AlOffline.outboxCount()`.
2. **Offline Local Roster & Session Caching:** Active session rosters are cached to `localStorage` (`att_roster_<id>`), allowing teachers to view and mark registers completely offline.
3. **Idempotent Outbox Bulk Attendance:** `markBulk` updates the UI optimistically and queues requests via `Auth.apiFetchQueued` with ISO client timestamps to eliminate network race conditions and last-write-wins data loss.

---

## 7. Institutional Decision Support & Executive Analytics

### Endpoint & Console
- **API Endpoint:** `GET /api/v1/analytics/institutional_decision_support/`
- **Dashboard View:** [`/admin-tools/decision-support/`](http://localhost:8001/admin-tools/decision-support/)

### Features
1. **Multi-Campus Performance Matrix:** Comparative table of student populations, aggregate attendance percentages, and WAEC continuous assessment averages with health status indicators (*Optimal*, *Review*, *Critical Action Required*).
2. **Predictive Absenteeism Risk Tiers:** Stratifies learners into:
   - *Critical Risk (<70% attendance)*: Immediate intervention required.
   - *Moderate Risk (70–80% attendance)*: Pastoral outreach advised.
3. **Prescriptive Action Advisories:** Context-aware recommendations linking directly to administrative tools.
4. **Sister Institution Sharing:** Displays federated sister schools belonging to the same `OrganizationGroup`.
5. **CSV Export & Clean Print View:** Formatted for executive board review and reporting.

---

## 8. Safeguarded Parent & Guardian Experience

### Portal Features ([`/guardian/`](http://localhost:8001/guardian/))
1. **Multi-Child Switcher:** Seamless switching between linked learners.
2. **Weekly Schedule & Master Timetable:** Displays published periods, subjects, teachers, and classrooms.
3. **Absence Explanation Submission & Tracker:** Parents can submit absence explanations with dates and medical reasons; real-time review status pill (🟡 *Pending Review*, 🟢 *Approved*, 🔴 *Rejected*).
4. **Campus Transfer Requests:** Parents can submit relocation requests with status tracking.
5. **Fee Ledger & Payment Reporting:** Transparent fee bills, outstanding balances, payment reporting, and official statement PDF generation.
6. **Safeguarded Teacher Communication:** In-platform messaging and formal Academic Consultation Booking modal allowing parents to schedule consultations while strictly protecting instructors' personal phone numbers and email addresses.

---

## 9. Inter-School Collaboration & Catalog Sharing

### Federated Course Sharing (`apps/courses/visibility.py`)
- Institutions belonging to the same `OrganizationGroup` (e.g., Catholic Education Board, Western Area Trust) can share institutional-scoped courses (`visibility='institution'`) across member schools.
- Private courses remain strictly isolated to the authoring school, and courses outside the trust are not disclosed.

---

## 10. Automated Multi-Channel Notification Triggers

`apps/attendance/notify.py` and `apps/attendance/tasks.py` orchestrate automated alerts across in-app notifications, WebSocket live pushes, transactional emails, and SMS gateways:

1. **Parent-Initiated Academic Consultations:**
   - **Trigger:** Parent books a consultation via [`/guardian/`](http://localhost:8001/guardian/) (`POST /api/v1/academic-consultations/`).
   - **Dispatches:**
     - In-app notification + WebSocket push to the target instructor with direct chat link.
     - Formal email containing student details, preferred date, time window, and topic.
     - SMS notification to instructor (if opted in).
     - Confirmation in-app notification & email to the guardian.
     - Automated consultation request post into an in-platform direct message room (`apps.chat.models.Message`).

2. **Attendance Correction Request Decisions:**
   - **Trigger:** Administrator approves or rejects a teacher's attendance correction request (`POST /api/v1/attendance-corrections/<id>/approve/` or `/reject/`).
   - **Dispatches:**
     - In-app notification to the requesting teacher with decision status and reviewer notes.
     - Formal audit email detailing session, student, and decision record.
     - SMS alert to requesting teacher (if opted in).

3. **Chronic Absenteeism Guardian Alerts (<80% Threshold):**
   - **Trigger:** Automated Celery beat task (`dispatch_chronic_absenteeism_alerts_task`), administrative console trigger button (`POST /api/v1/attendance-sessions/dispatch_alerts/`), or register marking when a student's cumulative attendance drops below the 80% threshold (with >= 3 sessions).
   - **Dispatches:**
     - In-app notification to approved guardians (`GuardianLink`).
     - Official pastoral advisory email with attendance statistics, consequences, and guidance on submitting medical excuse notes or booking consultations.
     - SMS notification to guardians with concise alert text.
     - Logs audit record in `AttendanceAlertLog` with 7-day cooldown prevention against alert fatigue.

---

## 11. Automated Test Suite

All institutional enhancements and workflows are verified under `tests/test_institutional_enhancements.py`:

```bash
venv/Scripts/python.exe -m pytest tests/test_institutional_enhancements.py
```

### Coverage (22/22 Tests Passing - 100%)
- `test_administrative_management_pages`: Verifies HTTP 200 on all admin tool views.
- `test_attendance_session_and_correction_workflow`: Tests daily register roll call and correction workflow.
- `test_campus_transfer_lifecycle`: Tests student transfer between campuses with academic record retention.
- `test_discipline_record_api_and_student_360_integration`: Tests disciplinary incident logging and timeline integration.
- `test_explicit_denial_overrides_grant`: Verifies ABAC denial override behavior.
- `test_institutional_decision_support_api`: Tests multi-campus comparison matrix and predictive risk tiers.
- `test_institutional_role_and_permission_scoping`: Tests ABAC campus-scoped permissions.
- `test_inter_school_federated_course_sharing`: Tests trust-wide course discovery.
- `test_offline_bulk_attendance_marking`: Tests bulk attendance with client timestamps.
- `test_organization_group_and_campus_scoping`: Tests tenancy boundaries.
- `test_organization_group_federation_api`: Tests group management API.
- `test_parent_absence_explanation_and_transfer_request`: Tests parent submission workflows.
- `test_permission_escalation_workflow`: Tests duty separation and escalation approval.
- `test_staff_attendance`: Tests teacher clock-in/out records.
- `test_student_360_profile_synthesis`: Tests complete 360-degree synthesis.
- `test_substitute_assignment_workflow`: Tests substitute teacher cover.
- `test_temporary_permission_expiration`: Tests time-bound delegation expiration.
- `test_timetable_conflict_detection_and_generation`: Tests conflict engine and automated generator.

---

## 12. Institution Administrator Dashboard & Subsystem Configuration Center

Located at `/admin-tools/institution/` (with alias `/institution/dashboard/` and REST API `/api/v1/institution/dashboard/`), this command center provides school executives with immediate situational awareness and direct configuration access across all institutional operations.

### Architectural Highlights
- **Scoping & Tenancy Enforcement:** Institutional administrators (`admin`, `staff` with institutional roles) are strictly isolated to their own organization. System superadministrators can seamlessly switch between institutions using `?org=<uuid>`.
- **Live Quota Telemetry:** Real-time visual progress bars for user capacity (`current_users / max_users`) and storage utilization (`current_storage_mb / max_storage_mb`).
- **Operational Counters:** Instant metric chips for Enrolled Students, Teaching Faculty, Registered Class Arms, Active Courses, Campus Locations, and Verified Certificates.
- **8 Subsystem Configuration Hubs:**
  1. **Digital ID Card Engine:** Configuration status for student horizontal CR80 and staff vertical CR80 templates, watermark opacity, and batch print queue.
  2. **Certificates & Credentials:** Institutional certificate templates, Ed25519 offline QR verification, watermark artifacts, and 3-signature rules.
  3. **School Fee Ledger & Billing:** Double-entry ledger isolation, fee schedule settings, bursar grants, and parent payment receipting.
  4. **Curriculum & Academic Calendar:** Active academic year, terms, class arm groupings, and syllabus tracks.
  5. **Multi-Campus Governance:** Campus branch partitioning, inter-campus transfer approvals, and federation settings.
  6. **Admissions & Enrolment:** Student application pipeline, verification queues, and enrollment quotas.
  7. **Examination & Assessment Bank:** National past paper rights, WAEC/BECE syllabus alignment, and question review queues.
  8. **Security, ABAC & Privacy:** Role delegation rules, dual-authorization escalations, and active login session monitors.

### Automated Verification
Verified under `tests/test_institution_dashboard.py` covering multi-tenant isolation, data synthesis, API responses, permission bounds, and navigation integration.

---

## 13. Superadmin Institution & Organization Management Portal

Located at `/admin-tools/institutions/` (with REST API `/api/v1/organizations/` and summary endpoint `/api/v1/organizations/summary/`), this portal serves as the primary administrative command center for platform superadmins and platform staff to provision, supervise, and configure institutions across the entire platform.

### Key Capabilities
- **Dual Display Formats (Cards vs Table):**
  - **Cards View:** 3-column responsive cards showing logo/crest emblems, code badges, type pills, location, quota usage (`member_count / max_users`), storage allocations, and direct action triggers.
  - **List / Table View:** Compact, high-density data table with quick sort and scan capabilities.
  - **Persistent Selection:** View preference is saved in `localStorage ('inst_view_mode')` so the user's selected mode persists across page reloads.
- **Real-Time Telemetry & KPI Cards:** Instant metrics for Total Institutions, Active Schools, Suspended Organizations, and Aggregate Enrolled Members.
- **Dynamic Pending Applications Alert:** If prospective institutions have applications pending review, an alert chip dynamically displays the count with a 1-click jump to the application review queue (`/admin-tools/registrations/?tab=institutions`).
- **Direct Provisioning & Quota Management:**
  - Superadmins can create and onboard new institutions directly with auto-slug generation (`slugify(name)` with collision handling).
  - Quotas (`max_users`, `max_storage_gb`) and operational status (`is_active`) are editable only by platform staff.
  - Safety-confirmed status suspension and reinstatement with live visual feedback.
- **Subsystem Deep-Linking:**
  - 🏛️ **Dashboard:** Direct jump to `/admin-tools/institution/?org=<id>` for executive single-institution telemetry.
  - 🏢 **Campuses:** Direct link to `/admin-tools/campuses/?org=<id>`.
  - 🪪 **ID Cards:** Direct link to `/admin-tools/id-card-settings/?scope=<id>`.

### Automated Verification
Verified under `tests/test_institution_management.py` (7 passing test cases) covering summary API, hybrid UUID/slug lookup, serializer fields, auto-slugification, permission boundaries, page rendering, and bidirectional cross-links.
