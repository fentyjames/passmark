# Phase 6 Implementation Plan: Academic Early-Warning & Student Intervention Console

Following the approved PassMark Online architectural roadmap, Phase 6 exposes actionable learning analytics to instructors, counselors, and academic heads so struggling students are identified before dropout or examination failure occurs.

## Initiatives

### 1. Early-Warning & Student Intervention Dashboard (`/teach/early-warnings/`)
- **Template:** `templates/teach/early_warnings.html`:
  - Visual summary cards:
    - Total Students at Academic Risk
    - Attendance Risk (< 75% attendance)
    - Low Assessment Average (< 45% or WAEC F9 range)
    - Inactive Learners (> 14 days without lesson progress)
  - Student Intervention Table:
    - Student Name & Photo/Initials
    - Course & Class Arm
    - Risk Factor Tags (`Low Attendance`, `Poor Quiz Scores`, `Inactivity`)
    - One-click Actions:
      - **"Message Guardian"** (opens guardian chat thread with pre-filled academic notice)
      - **"Export Academic Notice (PDF)"**
      - **"Mark Intervention Underway"**
  - Instant Celery Dispatch Trigger:
    - Button to run early warning scan and dispatch automated alerts to student & guardian inboxes immediately.

### 2. Backend Service & API Endpoint
- Service: `apps/curriculum/services/intervention.py`:
  - Aggregates at-risk learners across enrollments, paper assessment marks, and attendance records.
- Views & Endpoints:
  - `GET /api/v1/curriculum/early-warnings/`
  - `POST /api/v1/curriculum/early-warnings/dispatch/` (triggers `dispatch_early_warning_alerts()`)
  - Server-rendered console at `/teach/early-warnings/`

### 3. Navigation
- Added under **Teaching** in `templates/base.html`.

---

## Test Plan
- `tests/test_early_warning_dashboard.py`:
  - Test calculation of at-risk student list.
  - Test API endpoint permissions (Teacher & Admin only).
  - Test dispatch action.
  - Test `/teach/early-warnings/` UI template rendering.
