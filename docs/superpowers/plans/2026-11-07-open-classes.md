# Classes for Everyone Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Teachers without an institution can run classes (through a personal workspace organisation). Any classroom teacher can create a class from the class page. People who already have an account can ask to join a class with its code.

**Architecture:**
- A new `apps/curriculum/workspace.py` gives an independent teacher a personal organisation (`institution_type='independent'`), with a current academic year, the first time they create a class. Every existing organisation-scoped check therefore keeps working unchanged.
- Courses in such an organisation follow the org-less rules: they start private and need platform approval to go public, so your earlier decision carries over.
- A signed-in `POST /api/v1/join/member/` puts an existing account on the class's waiting list, through `class_enrolment.place_in_class`.

**Tech Stack:** Django 5 / DRF, Alpine.js templates, pytest (SQLite).

**Spec:** `docs/superpowers/specs/2026-11-06-course-visibility-classes-portfolio-design.md` §4.4, slice 4 in §5. Constraints are in §3.

## Global Constraints

- No nullable `ClassArm.organization`. An independent teacher's classes live in their workspace organisation (spec §4.4).
- Workspace organisation: `institution_type='independent'`, name `"<teacher full name> (independent)"`, `code=None`, plus its own current `AcademicYear`. The teacher's `organization` is set to it. The teacher's existing org-less courses move into it **with their visibility unchanged**, so nothing they offered disappears.
- `runtime_config.courses()['independent_classes']` (default on) gates **creating** classes in an independent organisation, the first one included. When it is off, existing classes keep working (roster, join codes, acceptance).
- Class authority stays in `class_access.py` (`class_for_actor_or_404`). Placement stays in `class_enrolment.place_in_class`. Audit goes only through `record_admin_action`.
- Member join keeps the same IP failed-lookup throttle (`join._join_gate`) and the same per-class pending cap (`join.MAX_PENDING` = 60) as `JoinView`. The learner's own `organization` never changes.
- A class teacher sees only `display_identifier`, name and in-class data for members from another organisation. `can_reset_pin` and roster rules are unchanged.
- Never accept `organization`, `role`, `status`, `class_teacher` (for non-admins) or `is_staff` from request bodies.
- i18n for every string, `--t-*` token utilities only, Tailwind rebuild + `?v=` bump only if new utilities appear (`tailwind_build_verify.py`). `makemigrations --check` must pass.
- Run Python as `E:/passmark/venv/Scripts/python.exe` from `E:/passmark-approvals`. Preserve each file's line endings (CLAUDE.md is mixed CRLF/LF: edit it byte-wise).

## Calls this plan makes (beyond the spec)

1. **Workspace courses follow the org-less rules.** A course in an independent organisation starts `private` unless its creator may make it public directly. Its `institution_admin` approval level escalates to `platform`. Its visibility choices are the org-less list (no `institution`).
2. **Directory exclusion.** Workspace organisations are hidden from the public institutions directory and from the registration institution search, because they aren't schools anyone can join.
3. **No PIN children in member join.** A PIN child (`pin_login`) can't use member join (400). They join through their teacher or the child flow.
4. **Join link moves.** The "Join a class" quick link goes to a new signed-in page, `/classes/join/`, so a signed-in learner never accidentally creates a second, PIN account on `/join/`. Teachers get the link too.
5. **Class page leak (existing bug, fixed here).** `class_arms_management_view` shows **every** class and student to a user with no organisation. That's now limited to platform staff (superadmin / org-less admin). Others see only their organisation.

## Review Focus

1. **Two first-class requests at once from the same independent teacher** must create exactly one workspace organisation. Test: `test_ensure_workspace_is_idempotent_under_repeat` (Task 1).
2. **A member from another organisation accepted into a workspace class** is enrolled in its class courses and can open their lessons. Their own organisation is unchanged, and the class teacher can't reset their password. Test: `test_cross_org_member_accepted_gets_class_courses` (Task 3).
3. **An org teacher picks an academic year from another organisation** (any year id passes today) → 400. Test: `test_create_class_refuses_other_org_year` (Task 2).
4. **Rejecting a regular account's join request** must not deactivate it. That's already guarded for non-PIN accounts; pin it with `test_reject_member_keeps_account_active` (Task 3).
5. **An org-less user (non-staff) on `/teach/class-arms/`** sees no other organisation's classes or students. Test: `test_class_page_orgless_teacher_sees_nothing_foreign` (Task 2).

---

### Task 1: Workspace organisation and its course rules

**Files:**
- Create: `apps/curriculum/workspace.py`
- Modify: `apps/accounts/models.py` (`Organization.TYPE_CHOICES` ~line 348, add `('independent', _('Independent teacher'))` and the constant `Organization.TYPE_INDEPENDENT = 'independent'`)
- Create: the migration `accounts/00xx_org_type_independent` (choices only, via `makemigrations accounts -n org_type_independent`)
- Modify: `apps/courses/approvals.py` (`_escalate` ~line 69), `apps/courses/visibility.py` (`visibility_choices_for`, `default_visibility_for` ~177-200)
- Modify: `apps/registrations/views.py` (`InstitutionSearchView` ~69, routed at `/api/v1/registrations/institutions/search/`), `apps/accounts/views.py` (`organizations_directory_view` ~853: its queryset ~859 and its count ~872)
- Test: `tests/test_open_classes_workspace.py` (create)

**Interfaces:**
- Produces:
  - `workspace.is_independent_org(org_or_id) -> bool`. Accepts an `Organization`, an id or `None` (`None` → False). One cached-free query when given an id.
  - `workspace.classes_allowed(user) -> bool`. False when the user's organisation is independent (or they have none) **and** `independent_classes` is off. True for every other organisation.
  - `workspace.ensure_workspace(teacher) -> Organization`.
    - If the teacher already has an organisation, return it.
    - Otherwise, inside `transaction.atomic()` with `select_for_update()` on the teacher row (re-read after locking): create the org, a current `AcademicYear` (`start_date=today`, `end_date=today+364d`, name `f"{y}/{y+1}"`, `is_current=True`), set `teacher.organization`, move `Course.objects.filter(instructor=teacher, organization__isnull=True)` to it with `.update(organization=org)` (visibility untouched), and audit `record_admin_action(teacher, 'WORKSPACE_CREATE', 'organization', str(org.pk), extra={'courses_moved': n})`.
    - Slug: `slugify(name)` plus a numeric suffix until unique.
    - Raises `PermissionDenied` (DRF) when `teacher.role != 'teacher'`.
  - `approvals._escalate` and `visibility.default_visibility_for` / `visibility_choices_for` treat `is_independent_org(course_org_id)` exactly like org-less. In `default_visibility_for`, build the draft as `Course(organization_id=course_org_id, visibility='private')`, so `needs_approval` escalates through the same rule.

- [ ] **Step 1: Write the failing tests:**
  - `test_ensure_workspace_creates_org_year_and_moves_courses`: an org-less teacher with one org-less `public` and one `private` course → org created with `institution_type == 'independent'` and `code is None`. Its name ends with `"(independent)"`. One current year exists. The teacher's `organization` is the org. Both courses now have `organization == org` and their **original** visibility. One `AuditLog` row with action `WORKSPACE_CREATE`.
  - `test_ensure_workspace_is_idempotent_under_repeat`: two calls (the second with a stale in-memory user object loaded before the first call) → `Organization.objects.filter(institution_type='independent').count() == 1`.
  - `test_ensure_workspace_refuses_non_teacher`: a student → `PermissionDenied`.
  - `test_classes_allowed_policy`: org-less teacher → True. With `set_overrides(root, 'courses', {'independent_classes': False})`: org-less teacher → False, workspace teacher → False, a teacher of a normal org → True.
  - `test_workspace_course_rules_match_orgless`: a teacher in a workspace org → `default_visibility_for(t, org.id) == 'private'`. `'institution' not in visibility_choices_for(t, org.id)`. `approvals.required_level(course_in_workspace, {'visibility': 'public'}) == 'platform'`. With `approval_public='none'`, the default becomes `'public'`.
  - `test_workspace_hidden_from_directory_and_search`: GET the page routed to `organizations_directory_view` (look it up with `reverse` on its URL name in `config/urls.py`) and `/api/v1/registrations/institutions/search/?q=<name>` → the workspace name is absent, and a normal org with the same search term is present.

- [ ] **Step 2: Run to verify they fail.** Run `python -m pytest -q tests/test_open_classes_workspace.py`. Expected: ImportError on `apps.curriculum.workspace`.

- [ ] **Step 3: Implement.** Add the choice, constant and migration. Write `workspace.py`, then the approvals/visibility changes (lazy import of `workspace` inside the functions, which avoids a courses↔curriculum import cycle). Add the directory/search `.exclude(institution_type='independent')`.

- [ ] **Step 4: Run** `python -m pytest -q tests/test_open_classes_workspace.py tests/test_course_approvals_api.py tests/test_course_visibility_settings.py`, then `python manage.py makemigrations --check --dry-run`. Expected: all pass, "No changes detected".

- [ ] **Step 5: Commit** `feat(curriculum): workspace organisation for independent teachers`.

### Task 2: Create classes (subject, gates, year check) and close the class-page leak

**Files:**
- Modify: `apps/curriculum/models.py` (`ClassArm`, add `subject = models.CharField(max_length=100, blank=True)`)
- Create: the curriculum migration (`makemigrations curriculum -n classarm_subject`)
- Modify: `apps/curriculum/serializers.py` (`ClassArmSerializer.Meta.fields` add `'subject'`; `academic_year` becomes `required=False`)
- Modify: `apps/curriculum/views.py`: `ClassArmViewSet.perform_create` (~112) and `class_arms_management_view` (~1184)
- Test: `tests/test_open_classes_create.py` (create)

**Interfaces:**
- Consumes: `workspace.ensure_workspace`, `workspace.classes_allowed`, `workspace.is_independent_org`.
- Produces: `POST /api/v1/curriculum/class-arms/` with `{name, grade_level, subject?, academic_year?, room_number?}`.
  - Org-less teacher: `ensure_workspace`, then the year defaults to the workspace's current year.
  - Org teacher/admin: `academic_year` is required and must belong to the caller's organisation (400 `{'academic_year': …}` otherwise). When it's omitted, the org's `is_current` year is used if there is one, else 400 with "Ask your administrator to set up the school year."
  - `classes_allowed(user)` False → 403 `{"detail": …, "code": "independent_classes_off"}`, checked **before** `ensure_workspace`.
  - The class teacher for non-admins is still forced to the caller.
  - `GET /api/v1/curriculum/class-arms/mine/` (list action on `ClassArmViewSet`) → `{"teaches": <count of arms with class_teacher=caller>, "can_create": classes_allowed(caller) and caller is teacher+}`.

- [ ] **Step 1: Write the failing tests** (`GradeLevel` built inline as in `tests/test_class_arm_crud_hardening.py`; teacher and org-less teacher via `create_user`):
  - `test_orgless_teacher_creates_first_class`: POST `{name:'Maths club', grade_level:<id>, subject:'Mathematics'}` → 201. The arm's organisation is independent, its year is the workspace's current year, `class_teacher` is the teacher, and `subject == 'Mathematics'`.
  - `test_orgless_teacher_second_class_reuses_workspace`: two POSTs → one independent org, two arms.
  - `test_independent_classes_off_refuses`: policy off → org-less teacher POST → 403 `code == 'independent_classes_off'` and no org created. A workspace teacher's POST → 403. That teacher's existing class still answers GET `.../roster/` 200.
  - `test_org_teacher_uses_current_year_or_asks`: an org with a current year → POST without `academic_year` → 201 using it. An org with no years → 400.
  - `test_create_class_refuses_other_org_year`: org teacher POSTs another org's year id → 400 on `academic_year`.
  - `test_body_cannot_set_org_or_teacher`: a teacher POSTs `organization=<other org>, class_teacher=<other teacher>` → saved with their own org and themselves.
  - `test_mine_summary`: an org-less teacher with no class → `{'teaches': 0, 'can_create': True}`. After creating one → `teaches == 1`. Policy off → `can_create False`.
  - `test_class_page_orgless_teacher_sees_nothing_foreign`: a class and a student exist in org A. An org-less teacher GETs `/teach/class-arms/` → 200, and neither the class name nor the student's email is in the HTML. A superadmin GET → the class name is present.

- [ ] **Step 2: Run to verify they fail.** `python -m pytest -q tests/test_open_classes_create.py`.

- [ ] **Step 3: Implement** the field, migration, serializer and `perform_create` per the Interfaces block. In `class_arms_management_view`, compute `platform = is_superadmin(user) or (user.has_role_or_above('admin') and not user.organization_id)`. Only `platform` users keep the "all classes / all students / all years" branch. Other org-less users get empty querysets.

- [ ] **Step 4: Run** `python -m pytest -q tests/test_open_classes_create.py tests/test_class_arm_crud_hardening.py tests/test_teach_class_children_page.py` and `makemigrations --check --dry-run`. Expected: pass, "No changes detected".

- [ ] **Step 5: Commit** `feat(curriculum): teachers create classes; independent teachers get a workspace`.

### Task 3: Existing accounts join by code

**Files:**
- Modify: `apps/curriculum/views.py` (new `MemberJoinView` next to `JoinView` ~427; the `waiting` action ~246 adds `'identifier': r.student.display_identifier`)
- Modify: `config/urls.py` (`path('api/v1/join/member/', MemberJoinView.as_view(), name='class-join-member')` **above** `api/v1/join/`)
- Test: `tests/test_open_classes_member_join.py` (create)

**Interfaces:**
- Consumes: `_join_gate(request)`, `join.MAX_PENDING`, `class_enrolment.place_in_class`.
- Produces: `POST /api/v1/join/member/` `{code}`. `permission_classes = [IsActiveUser]` (normal authentication classes, unlike `JoinView`).
  - 201 `{class_name, school_name, status: 'pending'}` on a new request.
  - 200 `{…, status: <existing>}` when the caller already has a row in that class: it is never downgraded, and a `rejected` row stays rejected.
  - 400 `code='pin_account'` for `pin_login` users.
  - Generic 400 / 429 from `_join_gate`.
  - Pending cap 400, same message as `JoinView`.
  - The waiting list now carries `identifier`.

- [ ] **Step 1: Write the failing tests** (an org A class with `join_enabled=True` and a code from `join.new_join_code()`; `cache.clear()` autouse fixture like `test_class_arm_crud_hardening.py`):
  - `test_member_join_creates_pending_row`: a student of org B POSTs the code → 201, a `pending` row exists, and the student's `organization` is still org B.
  - `test_member_join_wrong_code_is_generic_and_counted`: 10 wrong codes → the 11th answer is 429.
  - `test_member_join_existing_row_not_changed`: an `enrolled` member POSTs again → 200 `status == 'enrolled'`. A `rejected` member → 200 `status == 'rejected'`, row unchanged.
  - `test_member_join_refuses_pin_child`: a PIN child → 400 `code == 'pin_account'`.
  - `test_member_join_needs_sign_in`: anonymous → 401/403.
  - `test_member_join_pending_cap`: 60 pending rows → 400.
  - `test_waiting_list_shows_identifier`: the class teacher's GET `waiting/` row for the org-B student has `identifier == student.email`.
  - `test_cross_org_member_accepted_gets_class_courses`: the class links a published `class_only` course of org A. The class teacher accepts the org-B student (`waiting/<id>/accept`) → an active `Enrollment` exists, and the student GETs a published lesson of the course with 200. `class_access.can_reset_pin(teacher, student) is False`, and the student's `organization` is unchanged.
  - `test_reject_member_keeps_account_active`: reject → the row is `rejected`, and the student's `is_active` is True with `status == 'active'`.
  - `test_teacher_may_join_as_member`: a teacher of org B → 201.

- [ ] **Step 2: Run to verify they fail.**

- [ ] **Step 3: Implement** `MemberJoinView.post`:
  - Run `_join_gate`, then refuse `pin_login` users.
  - In `transaction.atomic()` with the same `select_for_update` on the arm: return an existing row's status if there is one. Otherwise check the cap, then `place_in_class(None, arm, request.user, status=PENDING)`.
  - Audit nothing (the same as `JoinView`; the accept/reject decision is audited).
  - Add `identifier` to the waiting rows.

- [ ] **Step 4: Run** `python -m pytest -q tests/test_open_classes_member_join.py tests/test_pin_waiting_gate.py tests/test_class_*.py`. Expected: pass.

- [ ] **Step 5: Commit** `feat(curriculum): existing accounts ask to join a class by code`.

### Task 4: Screens, catalogs and docs

**Files:**
- Modify: `templates/teach/class_arms.html` (a "New class" form and the empty state; the waiting list shows `identifier`)
- Modify: `apps/curriculum/views.py` `class_arms_management_view` context: `can_create_class` (`classes_allowed(user)` and teacher+), `needs_year` (org with no current year), `independent` (`is_independent_org(user.organization_id)` or no org)
- Create: `templates/classes/join.html` (extends `base.html`) plus a `path('classes/join/', ...)` in `config/urls.py`, using the same `page(...)` helper with login required. Follow how `/settings/` is wired (check `config/urls.py`).
- Modify: `apps/core/quick_links.py:48` (href `/classes/join/`, roles `('student', 'guest', 'teacher')`)
- Modify: `templates/teach/index.html` (a "Create your first class" card next to the "Create your first course" empty state ~158-162. The page is a static `page()` Alpine view, so load `GET /api/v1/curriculum/class-arms/mine/` in its component's `init()` and show the card when `teaches === 0 && can_create`; it links to `/teach/class-arms/`)
- Modify: `templates/admin_tools/system_config.html:362` (drop "Takes effect in a later release; the setting is saved now.")
- Modify: `locale/*`, `CLAUDE.md` §0 (a new bullet after "PIN child accounts / class join codes")
- Test: `tests/test_open_classes_pages.py` (create)

**Interfaces:**
- Consumes: the Task 2 POST, the Task 3 POST and waiting `identifier`.

- [ ] **Step 1: Write the failing page tests:**
  - `test_class_page_has_new_class_form`: a teacher with an org that has a current year → `/teach/class-arms/` contains `id="nc-name"`, `id="nc-grade"`, `id="nc-subject"` and `id="nc-year"`. An org-less teacher → contains `id="nc-name"` and not `id="nc-year"`.
  - `test_class_page_policy_off_hides_form`: with `independent_classes` off, an org-less teacher sees no `id="nc-name"` and sees the text "Classes for independent teachers are switched off".
  - `test_member_join_page`: a signed-in student GETs `/classes/join/` → 200 with `id="mj-code"`. Anonymous → redirect to login.
  - `test_quick_link_points_to_member_join`: the quick links for a student contain `/classes/join/` and not `'href': '/join/'`.
  - `test_teach_dashboard_first_class_card`: `/teach/` contains "Create your first class" and the fetch of `/api/v1/curriculum/class-arms/mine/` (the show/hide logic is covered by Task 2's `test_mine_summary`).
  - `test_system_config_hint_no_later_release`: the system-config page HTML lacks "Takes effect in a later release".

- [ ] **Step 2: Run to verify they fail.**

- [ ] **Step 3: Class page.**
  - The form has: name (required), class level (`GradeLevel` options from the existing `grade_levels` context), subject (optional), and academic year (the org's years, current first; hidden when `independent`).
  - Submit with `Auth.apiFetch('/api/v1/curriculum/class-arms/', {method:'POST', …})`, then reload to `?arm=<new id>`. Errors go through `AlDialog.apiError`.
  - Use `.al-field*` classes with real `<label for>` and `.al-btn al-btn-primary`.
  - Independent teachers see the hint "Your classes live in your own workspace. Learners from any school can join with the class code."
  - `needs_year` shows "Ask your administrator to set up the school year" instead of the form.

- [ ] **Step 4: Member join page.**
  - A code field `id="mj-code"` (`.al-field`) posts to `/api/v1/join/member/` through `Auth.apiFetch`.
  - Success shows "Request sent to <class> at <school>. Your teacher will accept you." Status `enrolled` shows "You are already in this class." `pin_account` shows `d.detail`.
  - The page also links the child flow ("Making a new account for a child? Use the class join page") to `/join/`.

- [ ] **Step 5: Dashboard card, quick link, system-config hint.** Then run `python tailwind_build_verify.py`. If it reports new utilities, run `npm run build:css`, bump `?v=` in both base templates and commit the CSS.

- [ ] **Step 6: Run** `python -m pytest -q tests/test_open_classes_pages.py tests/test_teach_class_children_page.py tests/test_nav_and_children_theme.py -k "not slow"`, then `-k "i18n or translation or quick_link"`. Expected: pass.

- [ ] **Step 7: Catalogs + CLAUDE.md.**
  - Run `manage.py al_makemessages`, then `manage.py bootstrap_translations --compile-only`.
  - Add a CLAUDE.md bullet, "Classes for everyone (`apps/curriculum/workspace.py`, `/api/v1/join/member/`, `/classes/join/`)", stating the Global Constraints and Calls 1-5 in about 6 lines. Edit byte-wise.

- [ ] **Step 8: Browser check** on a worktree dev server (`runserver 8031`, after `migrate`):
  - An org-less teacher creates a first class. Check that the workspace label shows, then set a join code.
  - A student of another org joins at `/classes/join/`. The teacher sees the waiting row with the student's email and accepts.
  - Check that the student's dashboard shows the class course.

- [ ] **Step 9: Commit** `feat(ui): create classes, join a class with an existing account, first-class nudge`, then `docs,chore(i18n): classes for everyone rule and catalogs`.

### Task 5: Branch verification

- [ ] Run `python -m pytest -q` (full suite, in the background, redirected to a log). Expected: all pass, apart from known order-dependent flakes that pass alone (`test_library::test_pagination`, `test_session_core::TestLimits::test_evicts_least_recently_active`).
- [ ] Run `python manage.py makemigrations --check --dry-run`. Expected: "No changes detected".
- [ ] Final whole-branch review by a fresh reviewer, then ask the owner before merging.
