# Role-Aware Dashboards, Parent Portal & Auditor — Design

**Date:** 2026-06-21
**Status:** Implemented & verified (brainstormed via Q&A; design written retroactively to match shipped code)
**Stack:** Django 5 templates + Alpine.js + Tailwind CDN + DRF (existing project stack; see `DESIGN_SYSTEM.md`)

## 1. Problem

`/dashboard/` was entirely student-centric: the only role branch was a single `isTeacher`
shortcut. The platform defines roles `guest, student, parent, teacher, admin, superadmin`,
but `parent` was never used in the UI and there was no `auditor` role at all. The Django
`/admin/` link was shown to every authenticated user. Two reference dashboard mock-ups the
user supplied were below the existing design bar; the only idea worth lifting was a sidebar
storage meter + status pill.

## 2. Approach (chosen)

Decomposed into three sub-projects, each its own spec→build→verify cycle, built in order
A → B → C because B and C render inside the role-branching framework A establishes.

- **A — Role-aware dashboard + sidebar footer.** Branch `/dashboard/` content by role.
- **B — Parent role + guardian linking.** Consent-based parent↔student links + read-only child view.
- **C — Auditor role + read-only audit dashboard.** New oversight role over the existing AuditLog.

Plus an access-control follow-up: gate the Django `/admin/` link and add an `/audit/` page for
superadmin/admin monitoring.

### Decisive architectural constraint

`/dashboard/` is served by a stateless `render(request, template)` lambda (`config/urls.py`)
with **no server-side auth** — authentication is entirely client-side (JWT in localStorage via
`Auth`). So **role branching is client-side**, consistent with the existing sidebar
(`x-if="['teacher',...].includes(userRole)"`).

Rejected: one mega-template (unmaintainable); per-role routes/redirects (churns URL space,
breaks the single-dashboard model); server-side per-role includes (impossible — the view can't
read the user).

## 3. Frontend structure

`templates/dashboard/index.html` is a thin shell: shared header (greeting, date, resume bar) +
role resolution (`dashRoot()` maps role → view), then four partials, each wrapped in a role
`x-if` with its own lazily-initialised Alpine component:

```
templates/dashboard/
  index.html          # shell: dashRoot() + <template x-if> includes
  _dash_student.html  # studentDash()  (student + parent fallback removed once B shipped)
  _dash_parent.html   # parentDash()
  _dash_auditor.html  # auditorDash()  (JS in static/js/dashboard/audit.js)
  _dash_teacher.html  # teacherDash()
  _dash_admin.html    # adminDash()
```

Role → view: `teacher→teacher`, `admin|superadmin→admin`, `parent→parent`,
`auditor→auditor`, else `student`.

**Sidebar footer** (`base.html`, all roles): `dashFooter()` — on-device storage meter
(`AlOffline.estimate()`) + sync-status pill (`AlOffline.outboxCount()` + `al:synced` event).

## 4. Sub-project A — role views + endpoints

- **Student** — unchanged existing body (stats, continue-learning, progress, quick access, notifications, downloads).
- **Teacher** — KPI cards + grading queue + recent activity + students-at-risk + my-courses + upcoming.
  Backend: added `at_risk`/`at_risk_students` to existing `CourseViewSet.teaching_summary`
  (`GET /api/v1/courses/teaching_summary/`); also uses `GET /api/v1/courses/mine/`.
- **Admin/superadmin** — platform KPI tiles + growth (14-day signup sparkline) + users-by-role
  bars + system-health panel + moderation queue. Backend: new `AnalyticsViewSet.admin_summary`
  and `system_health` actions (`/api/v1/analytics/admin_summary/`, `/system_health/`), both
  `IsAdminOrAbove`. `system_health` does a real DB round-trip, an Ollama ping, and disk usage.

## 5. Sub-project B — parent role + guardian linking

New model `GuardianLink` (`apps/accounts/models.py`, migration `accounts/0003`): `guardian`
FK, `student` FK, `status` (pending/approved/rejected), `unique(guardian, student)`,
`.approve()/.reject()`.

Flow (consent-based — chosen over admin-created or student-invited):
1. Parent `POST /api/v1/guardian-links/ {student_email}` → pending (parent-role only, else 403).
2. Student or admin `POST …/<id>/approve/` (or `reject/`).
3. `GET …/pending_for_me/` — the student's approval inbox (renders an approval card on the student dashboard).
4. `GET …/children/` — the guardian's approved children.
5. `GET …/child-summary/?student=<id>` — permission-checked read-only snapshot
   (`apps/accounts/guardian_summary.py:build_child_summary` → progress, attendance, grades,
   certificates, activity).

`GuardianLinkViewSet` registered at `/api/v1/guardian-links/`.

## 6. Sub-project C — auditor role + audit dashboard

New `auditor` role in `ROLE_CHOICES` (migration `accounts/0004`), placed at **hierarchy level 2
(below teacher) on purpose** so it never clears `IsTeacherOrAbove`/`IsAdminOrAbove` write-gates.
New permission `IsAuditorOrAdmin` (`role=='auditor' or has_role_or_above('admin')`) for the
oversight endpoints — needed precisely because the low hierarchy level means `has_role_or_above`
can't grant read access.

Built on the existing `AuditLogMiddleware`, which already writes an `AuditLog` row per API
request. `AuditLogViewSet` (`/api/v1/audit-logs/`, ReadOnly, `IsAuditorOrAdmin`):
- Filterable feed: `action`, `resource_type`, `status_code`, `user`, `search`, `since`/`until`.
- `summary/` action: events by action, 14-day data-change sparkline, security (failed/ok logins,
  locked accounts, 403s), anomalies (4xx/5xx, top users), platform KPIs.

## 7. Access control (follow-up)

- The Django `/admin/` "Administration" link (avatar dropdown + sidebar) is wrapped in
  `x-if="['admin','superadmin'].includes(userRole)"` — hidden from student/parent/teacher/auditor.
  (Server-side was already safe: `/admin/` needs `is_staff`, set only by `create_admin`/`create_superuser`.)
- New standalone **`/audit/` page** (`templates/dashboard/audit.html`, route in `config/urls.py`)
  for superadmin/admin "monitor all", reusing `_dash_auditor.html` with a client-side role guard
  (non auditor/admin/superadmin → redirect to `/dashboard/`).
- New sidebar **"Audit log"** link (`nav_audit`) gated to auditor/admin/superadmin.
- Auditor view JS extracted to `static/js/dashboard/audit.js` (`window.auditorDash`), shared by
  the dashboard and the `/audit/` page.

## 8. Files

New: `templates/dashboard/_dash_{student,parent,auditor,teacher,admin}.html`,
`templates/dashboard/audit.html`, `static/js/dashboard/audit.js`,
`apps/accounts/guardian_summary.py`, migrations `accounts/0003`, `accounts/0004`,
`seed_role_accounts.py`, `dashboard_role_verify.py`, `guardian_verify.py`, `audit_verify.py`,
`access_control_verify.py`.
Changed: `templates/dashboard/index.html`, `templates/base.html`, `config/urls.py`,
`config/api_router.py`, `apps/courses/views.py`, `apps/analytics/views.py`,
`apps/accounts/{models,serializers,views,permissions,managers,middleware}.py`.

## 9. Known limitations

- **Auditor is not globally read-only.** It is read-only on the audit/admin/teacher surfaces and
  cannot reach those endpoints, but on generic `IsActiveUser` endpoints it behaves like a
  low-privilege user (could e.g. self-enrol). True platform-wide read-only can't be enforced in
  middleware because JWT auth resolves in DRF's view layer, so `request.user` is anonymous at
  middleware time. Same reason `AuditLog.user` is null for pure-JWT API calls.
- Parent dashboard surfaces only data the child already has; no parent-specific notifications yet.

## 10. Verification

Smoke suites (urllib API + Playwright page; default `PASSMARK_BASE=http://127.0.0.1:8021`):
`dashboard_role_verify.py` 12/12, `guardian_verify.py` 16/16, `audit_verify.py` 11/11,
`access_control_verify.py` 18/18. Covers role branching, all new endpoints, the full guardian
consent flow, no-privilege-escalation gates, `/admin/` + `/audit/` link gating per role, and the
`/audit/` render-vs-redirect behaviour. `manage.py check` clean; migrations applied.

Demo accounts seeded by `seed_role_accounts.py` (one per role + an approved parent→child link +
an enrolment), e.g. `student.demo@passmark.test / Student@12345`,
`auditor.demo@passmark.test / Auditor@12345`, `superadmin.demo@passmark.test / Super@12345`.
