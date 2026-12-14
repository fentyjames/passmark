# Course Approvals & Teacher Pricing — Slice 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Teachers may ask to make a course public/professional or paid; a configurable policy decides whether that needs approval and by whom; approvers decide in a queue.

**Architecture:** Policy = new `runtime_config` section `courses` (System configuration page). A `CourseChangeRequest` row holds requested fields; the course's live values change only on approval, through `apps/courses/approvals.py` (row lock, 409 on decided rows, chained audit, in-app notification). The course serializer routes approval-needing changes into a request instead of refusing them.

**Tech Stack:** Django 5 / DRF, pytest-django (SQLite), Alpine.js templates.

**Spec:** `docs/superpowers/specs/2026-11-06-course-visibility-classes-portfolio-design.md` §4.2, §5 slice 2. Slice 1 (visibility core) is on main.

## Global Constraints

- Python `venv/Scripts/python.exe`; tests `-m pytest -q <files>`; never the full suite inside a task.
- UUID PKs; SQLite in tests; `makemigrations --check --dry-run` clean after migrations.
- Strings wrapped (`gettext`/`{% trans %}`); catalogs regenerated once in Task 5 (`al_makemessages`, `bootstrap_translations --compile-only`).
- Templates use `--t-*` token utilities; if utilities change: `npm run build:css`, bump `tailwind.css?v=` in `templates/base.html` **and** `templates/accounts/auth_base.html`, commit the CSS.
- Error shape `{detail, status_code, error_type, field_errors?}`; extra codes in `code`.
- Policy changed only through `runtime_config.set_overrides()`; decisions audited only via `apps/accounts/audit_chain.record_admin_action`.
- Approval levels: `none` | `institution_admin` (admin of the course's organisation, or platform staff) | `platform` (superadmin or org-less admin = `visibility._is_platform_wide`). An org-less course asked at `institution_admin` uses `platform`. Nobody decides their own request.
- Defaults: `approval_public='platform'`, `approval_professional='platform'`, `approval_paid='platform'`, `teacher_pricing=True`, `independent_classes=True`.
- `teacher_pricing=False` ⇒ today's rule exactly (`_check_pricing_authority` refuses non-superadmin price changes).
- Narrowing visibility (to institution/private/class_only) and making a course free never need approval. Platform staff (and today's `can_manage_pricing` holders for price) act immediately, no request.
- Keep files' existing line endings; check `git diff --stat` for whole-file churn.
- Commits: Conventional Commits with scope, ending `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A teacher PATCHing the full edit form (unchanged values re-sent) must not create a request — only real changes do. → Task 3 `test_resave_unchanged_creates_no_request`.
2. Approving a stale request after the teacher changed the course in between must apply only the requested fields, not revert others. → Task 2 `test_approve_applies_only_requested_fields`.
3. Institution admin of org B must not see or decide org A's requests. → Task 4 `test_other_org_admin_cannot_see_or_decide`.
4. SLL prices in a request are stored as SLE (÷1000) like direct pricing. → Task 3 `test_requested_sll_price_stored_as_sle`.
5. Double-decide race → second gets 409. → Task 2 `test_decide_twice_conflicts`.

---

### Task 1: Policy section `courses`

**Files:** Modify `apps/core/runtime_config.py` (new `SECTIONS['courses']`, key `'platform.courses'`, add to `SYSTEM_CONFIG_SECTIONS`, helper `courses() -> dict`); Modify `templates/admin_tools/system_config.html` (new "Courses" card with three selects + two switches using the page's existing `save(section)`/`dirty`/`hint` pattern and `SECTIONS` JS array). Test: `tests/test_course_policy_config.py`.

**Interfaces — Produces:** `runtime_config.courses()` → `{'approval_public': str, 'approval_professional': str, 'approval_paid': str, 'teacher_pricing': bool, 'independent_classes': bool}`; level choices `('none','institution_admin','platform')`.

- [ ] Step 1: failing tests — defaults as in Global Constraints; `set_overrides(superadmin,'courses',{'approval_public':'none'})` changes `courses()` and writes a `SERVICE_SETTINGS_CHANGED` audit row; invalid level → `ValidationError`; `PUT /api/v1/platform-config/courses/` works for superadmin, 403 for an institution admin; the system-config page HTML contains the Courses card field names.
- [ ] Step 2: run → FAIL. Step 3: implement. Step 4: PASS + `pytest -q tests/test_platform_config.py`.
- [ ] Step 5: commit `feat(courses): course approval policy settings`.

### Task 2: Request model + approvals service

**Files:** Modify `apps/courses/models.py` (`CourseChangeRequest`); Create migration `apps/courses/migrations/0010_course_change_request.py`; Create `apps/courses/approvals.py`. Test: `tests/test_course_approvals_service.py`.

**Model:** `id` UUID; `course` FK Course CASCADE `related_name='change_requests'`; `requested_by` FK user SET_NULL null; `visibility` CharField(20, blank); `is_free` BooleanField(null=True); `price` Decimal(10,2, null); `currency` CharField(3, blank); `status` choices `pending/approved/rejected/withdrawn` default pending; `reviewed_by` FK user SET_NULL null `related_name='+'`; `reviewed_at` null; `reason` TextField blank; `created_at` auto. `UniqueConstraint(fields=['course'], condition=Q(status='pending'), name='one_pending_change_per_course')`. `db_table='course_change_requests'`, ordering `-created_at`.

**Interfaces — Produces (`apps/courses/approvals.py`):**
- `ApprovalError(Exception)` with `.code` (`'not_pending'` → views map to 409, `'forbidden'` → 403).
- `required_level(course, change: dict) -> str` — max of: `visibility` in `OPEN_VISIBILITIES` and different from current → policy level for that value; paid change (`is_free is False` while course free, or a different `price`/`currency` on a paid result) → `approval_paid`. Level order none < institution_admin < platform; org-less course turns `institution_admin` into `platform`.
- `can_decide(user, course, level) -> bool`.
- `submit(user, course, change: dict, request=None) -> CourseChangeRequest | None` — strips fields equal to current values; if nothing left → None; if `required_level == 'none'` or `can_decide(user, course, level)` → apply immediately (see `apply`) and return None; else withdraw any pending request for the course and create a new pending one; notify approvers is **not** required (queue page is the surface).
- `apply(course, change: dict)` — sets only the given fields and `save(update_fields=[...] + ['updated_at'])`.
- `decide(user, request_id, approve: bool, reason='', http_request=None) -> CourseChangeRequest` — `select_for_update`; not pending → `ApprovalError('not_pending')`; `not can_decide(user, course, required level of the stored change)` or user is requester → `ApprovalError('forbidden')`; approve → `apply`; set status/reviewer/time/reason; `record_admin_action(user, 'COURSE_CHANGE_APPROVE'|'COURSE_CHANGE_REJECT', 'course', str(course.id), after={...requested fields}, reason=reason, request=http_request)`; notify requester via `Notification` (type system, `action_url='/teach/courses/'`, translated title in the requester's language — follow `apps/accounts/session_notify._send` incl. swallow-and-log).
- `withdraw(user, request_id)` — requester only, pending only.
- `decidable_requests(user) -> QuerySet` — pending+recent requests whose course the user can decide (platform: all; org admin: course org == theirs and level ≠ platform); never own.

- [ ] Step 1: failing tests: `required_level` matrix (public/professional/paid/narrowing/free/org-less escalation, policy `none`); submit creates pending for org teacher, applies directly for platform admin, replaces earlier pending (old → withdrawn); `test_approve_applies_only_requested_fields`; reject leaves course unchanged and stores reason; `test_decide_twice_conflicts`; requester can't decide own; org-B admin `forbidden`; audit row written without price-irrelevant data leakage; requester gets a Notification.
- [ ] Step 2: FAIL. Step 3: implement + migration. Step 4: PASS; `makemigrations --check` clean.
- [ ] Step 5: commit `feat(courses): course change requests and approval service`.

### Task 3: Course create/update route through approvals

**Files:** Modify `apps/courses/visibility.py` (`visibility_choices_for`: org teacher/admin now also gets `public`,`professional`); Modify `apps/courses/serializers.py` (`CourseCreateUpdateSerializer`: `validate_visibility` no longer refuses open values for org teachers; `_check_pricing_authority` refuses only when `runtime_config.courses()['teacher_pricing']` is False; collect approval-needing fields into `self.deferred_change` after currency normalisation and restore live values in `attrs`; `CourseDetailSerializer.to_representation` for managers adds `pending_change` (latest pending/rejected request: id, status, visibility, is_free, price, currency, reason, created_at) and `needs_approval: {public, professional, paid}` booleans for the requesting user); Modify `apps/courses/views.py` (`perform_create`/`perform_update` call `approvals.submit(user, course, serializer.deferred_change, request)` after save; new `GET /api/v1/courses/approval-policy/` → `needs_approval` for a new course in the user's organisation). Test: `tests/test_course_approvals_api.py`.

**Interfaces — Consumes:** Task 2 `submit`, `required_level`, `can_decide`; Task 1 `courses()`.

- [ ] Step 1: failing tests: org teacher PATCH `visibility='public'` → 200, course still `institution`, one pending request, detail shows `pending_change.visibility=='public'`; with policy `approval_public='none'` it applies at once; `test_resave_unchanged_creates_no_request`; teacher sets paid price (teacher_pricing on) → 200, course stays free, request holds price; `teacher_pricing=False` → 400 exactly as before (existing pricing tests unchanged); `test_requested_sll_price_stored_as_sle`; superadmin price change applies immediately (no request); create with `visibility='professional'` → course created with default visibility + pending request; `approval-policy/` returns booleans.
- [ ] Step 2: FAIL. Step 3: implement. Step 4: PASS + `pytest -q tests/test_course_visibility_settings.py tests/test_teach_courses.py tests/test_courses.py tests/test_finance.py tests/test_leone_redenomination_fx.py` (update `test_org_teacher_cannot_set_public` to the new rule and say so in the commit body).
- [ ] Step 5: commit `feat(courses): teachers request public, professional and paid courses`.

### Task 4: Requests API

**Files:** Modify `apps/courses/views.py` (or new `apps/courses/approval_views.py`): `CourseChangeRequestViewSet` (read-only list/retrieve + actions `approve`, `reject` (reason required), `withdraw`); register `course-change-requests` in `config/api_router.py` with explicit basename. Serializer with course title/slug, requester display name (`display_identifier`), requested fields, current live values, status, reason, `can_decide`. Test: `tests/test_course_approvals_api.py` (extend).

**Rules:** list `?scope=mine` → requester's own; `?scope=review` (default for admins) → `decidable_requests(user)`; filter `status`; pagination `StandardPagination`. `ApprovalError('not_pending')` → 409, `'forbidden'` → 403. Teachers without org can still list their own.

- [ ] Step 1: failing tests: platform admin approves → course updated, 200; second approve → 409; reject without reason → 400; `test_other_org_admin_cannot_see_or_decide` (404 on retrieve/approve); same-org admin decides under `institution_admin` policy but not under `platform`; requester withdraw → status withdrawn; student → empty/403.
- [ ] Step 2–4: FAIL → implement → PASS.
- [ ] Step 5: commit `feat(courses): course change request API`.

### Task 5: UI

**Files:** Create `templates/admin_tools/course_approvals.html` (queue: one-row filter bar (status), table → cards on phones, per row course, requester, requested vs current, Approve / Reject (reason via `AlDialog` prompt-style form) with `AlDialog.apiError` on failure); route `admin-tools/course-approvals/` in `config/urls.py` next to the other admin-tools pages; sidebar "Admin tools" link visible to admins (same gating as neighbouring admin-tools links in `templates/base.html`); Modify `templates/teach/courses.html` (show all `allowed_visibilities`, label options that `needs_approval` with "(needs approval)", banner in the modal for `pending_change` (pending: "Waiting for approval: …", Withdraw button; rejected: reason), price fields enabled when the server allows teacher pricing (use `approval-policy`/`needs_approval.paid` plus a `teacher_pricing` flag you add to that endpoint)). Run `al_makemessages` + `bootstrap_translations --compile-only`; Tailwind rebuild if needed. Test: `tests/test_course_approvals_pages.py` (page 200 for admin, 403/redirect for teacher, nav link presence for admin, modal contains pending banner markup).

- [ ] Steps: failing page tests → implement → PASS + `pytest -q tests/test_alpine_single_init.py tests/test_teach_courses.py` → commit `feat(ui): course approval queue and request status`.

### Task 6: Docs + verification

- [ ] CLAUDE.md §0: extend the "Course visibility" bullet (or add "Course approvals") with policy section, `approvals.py` as the only apply path for requested changes, levels, audit actions, tests.
- [ ] `makemigrations --check --dry-run` clean; commit `docs(courses): course approvals in CLAUDE.md`.
