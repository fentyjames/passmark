# Course Visibility — Slice 1 (Visibility core) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Courses get a `visibility` (`institution`/`public`/`professional`/`private`/`class_only`) enforced by one shared rule across every course-content endpoint, plus private invite links and a Professional catalogue tab.

**Architecture:** New `apps/courses/visibility.py` owns "who can see which course". Every read path that today scopes course-dependent rows with `scope_for_user(..., org_field='…course__organization')` or `get_scoped_course_or_404` switches to it. A data migration maps today's behaviour exactly (org-less → `public`, others → `institution`). Approval workflows are slice 2; in this slice only platform staff and org-less teachers may pick `public`/`professional`.

**Tech Stack:** Django 5 / DRF, pytest-django (SQLite), Alpine.js templates, Tailwind (committed build).

**Spec:** `docs/superpowers/specs/2026-11-06-course-visibility-classes-portfolio-design.md` (§4.1, §5 slice 1)

## Global Constraints

- Run Python as `venv/Scripts/python.exe`; tests `venv/Scripts/python.exe -m pytest -q`.
- UUID PKs; SQLite + LocMem in tests; never assume Postgres.
- `makemigrations --check --dry-run` must be clean after each migration task.
- Every user-facing string wrapped (`{% trans %}`, `gettext`, `_`); run `al_makemessages` + `bootstrap_translations --compile-only` when strings change.
- Templates use `--t-*` token utilities; if utility classes change: `npm run build:css`, bump `tailwind.css?v=N` in `templates/base.html` **and** `templates/accounts/auth_base.html`, commit the CSS.
- Error responses keep `{detail, status_code, error_type, field_errors?}`; new refusal codes go in a `code` key like `enroll` already does.
- Superadmin and org-less admins keep seeing every course; an institution admin sees all of their organisation's courses (any visibility).
- A live enrolment (status not `dropped`, `admission_status` not `rejected`) always keeps visibility of its course.
- Finance reports/staff scopes (`apps/finance/reports.py`, `apps/finance/views.py:79`) and `apps/courses/admissions.py` reviewer scope are **not** changed.
- Commits: Conventional Commits with scope, ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Rows with **no course** (courseless calendar events, standalone polls/meetings, attendance without course) must stay visible exactly as today — the old `course__organization__isnull` filter let them through. → test in Task 4 (`test_courseless_rows_unchanged`).
2. An outsider enrolled in a public course must reach **lessons, discussions, quizzes, assignments, live streams** — not just the course page. → parametrised test in Task 4.
3. Narrowing a course to `institution` after an outsider enrolled must not strand them. → Task 2 `test_enrolled_outsider_keeps_access_after_narrowing`.
4. `duplicate` must not copy `invite_code` (two courses sharing one invite). → Task 5 `test_duplicate_clears_invite_code`.
5. Anonymous catalogue: sees only published public/professional courses, never `private`/`class_only`/`institution`. → Task 2 `test_anonymous_sees_only_open`.

---

### Task 1: Model fields + data migration

**Files:**
- Modify: `apps/courses/models.py` (Course)
- Create: `apps/courses/migrations/0009_course_visibility.py`
- Test: `tests/test_course_visibility_model.py`

**Interfaces:**
- Produces: `Course.VISIBILITY_INSTITUTION='institution'`, `VISIBILITY_PUBLIC='public'`, `VISIBILITY_PROFESSIONAL='professional'`, `VISIBILITY_PRIVATE='private'`, `VISIBILITY_CLASS_ONLY='class_only'`, `Course.VISIBILITY_CHOICES`, `Course.OPEN_VISIBILITIES = ('public', 'professional')`; fields `visibility = CharField(max_length=20, choices=…, default='institution', db_index=True)`, `invite_code = CharField(max_length=8, blank=True, default='', db_index=True)`.

- [ ] **Step 1: Write failing tests**
  - `test_default_visibility_is_institution`: new Course with an organisation → `visibility == 'institution'`, `invite_code == ''`.
  - `test_migration_maps_orgless_to_public`: use `django.db.migrations.executor.MigrationExecutor` to migrate `courses` to `0008`, create one course with org and one without via the historical model, migrate to `0009`, assert org-less → `public`, with-org → `institution`.
- [ ] **Step 2:** Run `venv/Scripts/python.exe -m pytest tests/test_course_visibility_model.py -q` → FAIL.
- [ ] **Step 3:** Add constants/fields; write migration `0009` = AddField ×2 + `RunPython(forward, migrations.RunPython.noop)` where forward does `Course.objects.filter(organization__isnull=True).update(visibility='public')`.
- [ ] **Step 4:** Tests PASS; `manage.py makemigrations --check --dry-run` clean.
- [ ] **Step 5:** Commit `feat(courses): add course visibility and invite code fields`.

### Task 2: The visibility rule (`apps/courses/visibility.py`)

**Files:**
- Create: `apps/courses/visibility.py`
- Test: `tests/test_course_visibility_rule.py`

**Interfaces:**
- Consumes: Task 1 constants; `apps.accounts.org_scoping` (`is_platform_wide`-style check: superuser / role superadmin / admin with no organisation — reuse the existing helper if `apps/livestreams/access.is_platform_wide` can be imported without a cycle, else inline the same three conditions).
- Produces:
  - `visible_courses_q(user) -> Q | None` — `None` means unrestricted.
  - `visible_courses(user, base=None) -> QuerySet[Course]` (base defaults to `Course.objects.all()`; no status filtering here).
  - `can_see_course(user, course) -> bool`.
  - `scope_by_course(qs, user, course_field='course', keep_courseless=True, instructor_field=None) -> QuerySet` — filters `qs` to rows whose `course_field` is in `visible_courses(user)`; when `keep_courseless`, rows with `<course_field>__isnull=True` stay; `instructor_field` OR's in rows whose instructor is the user.

Rule (in this order):
- platform-wide → `None`.
- anonymous → `visibility__in=OPEN_VISIBILITIES`.
- otherwise OR of: `visibility__in=OPEN_VISIBILITIES`; `instructor=user`; `visibility='institution', organization_id=user.organization_id` (only when the user has an org); `id__in` user's live enrolments (status ≠ `dropped`, admission_status ≠ `rejected`); `visibility='class_only', id__in` `ClassArmCourse.course_id` where the class has a `ClassArmStudent` row for the user with status in (`enrolled`, `repeated`); for `role == 'admin'` with an org: `organization_id=user.organization_id` (any visibility).

- [ ] **Step 1: Write failing tests** (build orgs A/B, users inline like `tests/test_institution_isolation.py`):
  - `test_institution_course_visible_to_same_org_only`
  - `test_public_and_professional_visible_cross_org`
  - `test_anonymous_sees_only_open`
  - `test_private_visible_to_instructor_and_enrolled_only`
  - `test_class_only_visible_to_accepted_class_members_not_pending`
  - `test_institution_admin_sees_all_own_org_courses_not_other_org_private`
  - `test_platform_admin_and_superadmin_unrestricted` (`visible_courses_q` is `None`)
  - `test_enrolled_outsider_keeps_access_after_narrowing` (enrol B-user in public A course, switch to `institution`, still visible; mark enrolment `dropped` → hidden)
  - `test_scope_by_course_keeps_courseless_rows` (use `CalendarEvent` with `course=None`)
- [ ] **Step 2:** Run → FAIL (module missing).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests PASS.
- [ ] **Step 5:** Commit `feat(courses): one visibility rule for courses`.

### Task 3: Courses-app read paths use the rule

**Files:**
- Modify: `apps/courses/views.py:67-74` (`_my_visible_courses`), `:161` (`CourseViewSet.get_queryset`), `apps/courses/org_scoping.py` (`get_scoped_course_or_404`), `apps/courses/recommendations.py:59`, `apps/gamification/views.py:51`, `ai_tutor/views.py:766-768` (`recommend_courses`)
- Modify: `CourseViewSet.filterset_fields` add `'visibility'`.
- Test: `tests/test_course_visibility_courses_api.py`

**Interfaces:**
- Consumes: `visible_courses`, `can_see_course` (Task 2).
- Produces: `GET /api/v1/courses/?visibility=professional` filter.

`get_scoped_course_or_404(user, slug)` keeps its name/signature (callers in lessons, modules, finance) and becomes `get_object_or_404(visible_courses(user), slug=slug)`. Published-only filtering for non-teachers in `get_queryset` stays as is.

- [ ] **Step 1: Failing tests:** outsider (org B student) — list includes A's public course, excludes A's institution course; `GET /api/v1/courses/<a-public>/` 200, `<a-institution>/` 404; `?visibility=professional` returns only professional; anonymous list returns only published open courses; dashboard `student_summary` lists an outsider's enrolled public course.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Replace the six call sites.
- [ ] **Step 4:** New tests PASS **and** `pytest -q tests/test_institution_isolation.py tests/test_institution_isolation_phase2.py tests/test_course_scoping_helper.py tests/test_courses.py tests/test_course_recommendations.py tests/test_org_scoping.py` PASS (fix only tests whose premise was "org-less course = global", rewriting them to `visibility='public'`; note each in the commit body).
- [ ] **Step 5:** Commit `feat(courses): catalogue and course lookups follow visibility`.

### Task 4: Content apps use the rule

**Files:**
- Modify: `apps/lessons/views.py:258` (`course_field='module__course'`, `instructor_field='module__course__instructor'`), `:571` (`course_field='lesson__module__course'`), `apps/assignments/views.py:64,118`, `apps/quizzes/views.py:85,199`, `apps/attendance/views.py:44`, `apps/certificates/views.py:62`, `apps/schedule/views.py:23,40,59,85`, `apps/polls/views.py:26-45` (replace `course_ok` with `Q(course__in=visible_courses(user))`; standalone branch unchanged), `apps/livestreams/access.py:55,62` and `_meeting_org_q` course branch (`course_q = Q(course__isnull=False, course__in=visible_courses(user))`; standalone/host branches unchanged).
- Test: `tests/test_course_visibility_content_access.py`

**Interfaces:**
- Consumes: `scope_by_course`, `visible_courses` (Task 2). Each replaced `scope_for_user(qs, user, org_field=X__organization, instructor_field=Y)` becomes `scope_by_course(qs, user, course_field=X, instructor_field=Y)`; admins keep their org behaviour because the rule includes it.

- [ ] **Step 1: Failing tests:**
  - `test_outsider_enrolled_in_public_course_reaches_content` — parametrised over: lesson list `/api/v1/lessons/?course=<slug>` (or the flat lesson endpoint the player uses), lesson detail, lesson discussions list, quiz list, assignment list, live stream list (`streams_visible_to`), calendar events; each returns the A-course row for the enrolled B-student.
  - `test_outsider_not_enrolled_blocked_from_institution_course_content` — same endpoints, A institution course rows absent / 404.
  - `test_class_only_member_reaches_content_nonmember_does_not`.
  - `test_courseless_rows_unchanged` — a courseless `CalendarEvent`, a standalone `Poll` and a standalone `Meeting` are visible to exactly the same users as before (assert against the pre-change expectations from `tests/test_institution_isolation_phase2.py`).
  - Paid lesson lock still applies: B-student enrolled in a paid public course with pending payment gets the lesson-locked response from `check_lesson_access`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Replace the call sites listed above.
- [ ] **Step 4:** New tests PASS **and** `pytest -q -k "isolation or lesson or quiz or assignment or attendance or schedule or poll or live or certificate or gamification"` PASS.
- [ ] **Step 5:** Commit `feat(courses): course content access follows course visibility`.

### Task 5: Setting visibility + enrol rules

**Files:**
- Modify: `apps/courses/serializers.py` (`CourseListSerializer`, `CourseDetailSerializer`: add read-only `visibility`; detail adds `invite_code` only when `request.user` manages the course — `check_course_manager`-equivalent boolean, else omitted; `CourseCreateUpdateSerializer`: writable `visibility` + `validate_visibility`)
- Modify: `apps/courses/views.py` `perform_create` (default visibility), `enroll` (refusals), `duplicate` (reset)
- Test: `tests/test_course_visibility_settings.py`

**Interfaces:**
- Produces: `visibility_choices_for(user, course_org_id) -> list[str]` in `apps/courses/visibility.py` (the UI's options list, also returned as `allowed_visibilities` on the detail serializer for managers).

Rules:
- Platform staff: any value. Teacher/institution admin **with** org: `institution`, `private`, `class_only`; `public`/`professional` → 400 `field_errors.visibility` "Needs administrator approval" (slice 2 turns this into a request). Teacher **without** org: `public`, `professional`, `private`, `class_only` (`institution` invalid — no organisation).
- `perform_create`: when not sent, `institution` if the course gets an organisation, else `public`.
- `enroll`: `class_only` → 400 `code='class_only'` "Join this course through your class."; `private` reached by a non-enrolled user is already 404 via `get_object`.
- `duplicate`: copy keeps visibility unless the new owner may not hold it (fallback to their default), and always `invite_code=''`.

- [ ] **Step 1: Failing tests:** each rule above as its own test, plus `test_duplicate_clears_invite_code` and `test_invite_code_hidden_from_students` (detail as enrolled student has no `invite_code` key).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** PASS + `pytest -q tests/test_teach_courses.py tests/test_courses.py tests/test_class_courses.py`.
- [ ] **Step 5:** Commit `feat(courses): teachers choose course visibility`.

### Task 6: Private invite links

**Files:**
- Modify: `apps/courses/views.py` — refactor the body of `enroll` into `_enroll(self, request, course)` (no behaviour change), add actions; `apps/curriculum/join.py` reuse `join_attempt_allowed(ip)` / `record_failed_lookup(ip)` and the code alphabet.
- Test: `tests/test_course_invites.py`

**Interfaces:**
- Produces:
  - `POST /api/v1/courses/<slug>/invite-code/` (course manager only via `check_course_manager`; course must be `private`, else 400) → `{invite_code}`; generates a fresh 8-char code from the join alphabet, unique among courses (retry loop); audited with `record_admin_action(action='COURSE_INVITE_CODE', …)` — never logs the code value.
  - `POST /api/v1/courses/redeem-invite/` body `{code}` (authenticated, `IsActiveUser`) → finds a published `private` course with that `invite_code` (normalise with `join.normalise_code`), runs `_enroll` and returns its usual payload plus `slug`. Wrong/blank code → 400 one generic message, counts a failed lookup; throttled → 429.
- [ ] **Step 1: Failing tests:** manager generates code; non-manager 403/404; regenerate invalidates old code; redeem enrols (paid private course follows finance initial status; reviewed course goes pending); wrong code 400 generic; 11th failed try from one IP → 429; redeem on a course switched away from `private` → 400 generic.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS + `pytest -q tests/test_courses.py tests/test_finance.py tests/test_admissions.py`.
- [ ] **Step 5:** Commit `feat(courses): private course invite links`.

### Task 7: UI

**Files:**
- Modify: `templates/teach/courses.html` (create/edit modal: "Who can see this course" `<select>` built from `allowed_visibilities`, hint per option; when `private`, an invite panel: code, "Copy link" (`/courses/invite/?code=…`), "New code" via `AlDialog` confirm)
- Modify: `templates/courses/list.html` (tab row All | Professional using `.al-seg`, sets `filters.visibility`; small badge on cards for `professional`)
- Create: `templates/courses/invite.html` + page route in the courses page urls (same place `courses/list.html` is routed) — code field (prefilled from `?code=`), submit → `redeem-invite`, then `location = '/courses/' + slug + '/'`; errors via `AlDialog.apiError`.
- Modify: `static/js/i18n.js` anchors for new JS strings; `locale/*` via `al_makemessages`.
- Test: `tests/test_course_visibility_pages.py` (page 200s, modal contains the select with `aria-label`/`<label for>`, invite page renders for a signed-in user, list page has the Professional tab).

- [ ] **Step 1:** Failing page tests. **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS; `npm run build:css` + bump `?v=` if utilities changed; `al_makemessages` + `bootstrap_translations --compile-only`.
- [ ] **Step 5:** Check in Chrome against the dev server: teacher sets private → copies link → student redeems → lesson opens; outsider sees public course in the Professional tab.
- [ ] **Step 6:** Commit `feat(ui): course visibility controls, professional tab, invite page`.

### Task 8: Docs + verification

**Files:**
- Modify: `CLAUDE.md` §0 — new bullet "Course visibility (`apps/courses/visibility.py`)": the rule, "never scope course content by `course__organization` again — use `scope_by_course`/`visible_courses`", enrolled carve-out, invite codes, tests list.
- [ ] **Step 1:** `venv/Scripts/python.exe -m pytest -q` (full suite; compare failures to the known-failing list in CLAUDE.md header and report any new ones).
- [ ] **Step 2:** `manage.py makemigrations --check --dry-run` clean.
- [ ] **Step 3:** Commit `docs(courses): visibility rule in CLAUDE.md`.
