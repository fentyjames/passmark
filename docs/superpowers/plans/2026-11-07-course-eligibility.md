# Course Eligibility by Class Level Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A course can be targeted at a range of class levels (`min_level`/`max_level`). Learners outside the range see the course with a "For …" badge but can't self-enrol.

**Architecture:** Level logic stays in `apps/accounts/levels.py`. A new range helper is shared by quizzes and courses, plus one `course_eligibility()` function that both the serializers and `CourseViewSet._enroll` call. The server computes eligibility for each viewer. The UI only shows the result and never recomputes level rules in JS.

**Tech Stack:** Django 5 / DRF, Alpine.js templates, pytest (SQLite).

**Spec:** `docs/superpowers/specs/2026-11-06-course-visibility-classes-portfolio-design.md` §4.3, slice 3 in §5.

## Global Constraints

- Same codes and semantics as quizzes: `levels.CLASS_LEVELS` (P1–P6, JSS1–3, SSS1–3, COLLEGE, UNI). Blank = open on that side.
- Only `student`/`guest` with a known effective level are restricted (`levels.effective_level(user)['restricted']`). Adults with no level, teachers, parents, auditors and admins are never restricted. This is targeting, not a security boundary: it does **not** affect visibility or lesson access.
- Enforced only in self-service enrolment (`CourseViewSet._enroll`, so both `enroll` and `redeem-invite`) → HTTP 400 `{"detail": …, "code": "level_not_eligible"}`.
- Class placement (`class_enrolment.place_in_class`) and staff enrolment paths ignore it.
- A live enrolment (not dropped, not admission-rejected) is never refused or removed because of level. Rejoining after a drop, or reapplying after a rejection, is a new decision and *is* checked.
- Catalogue: show the course, with a "For <levels>" badge. On the detail page an ineligible learner gets a disabled Enrol button and the reason.
- Migration `courses/0011_course_level_range`, choices-only CharFields `max_length=8, blank=True, choices=CLASS_LEVEL_CHOICES` (same as `quizzes.Quiz`).
- i18n for every new string (`{% trans %}` / `gettext` / `i18n_script`). `--t-*` token utilities only. If any new utility class is introduced: `npm run build:css` + bump `?v=` in `base.html` and `accounts/auth_base.html`.
- Run Python as `E:/passmark/venv/Scripts/python.exe` from the worktree `E:/passmark-approvals` (the worktree has no venv). Preserve each file's existing line endings (CLAUDE.md is mixed CRLF/LF: edit it byte-wise).

## Review Focus

1. **A learner promoted out of range after enrolling** (e.g. JSS3 → SSS1 on a JSS course): the enrolment and lesson access stay. Re-POSTing `enroll` returns the existing "Already enrolled" answer, not `level_not_eligible`. Test: `test_live_enrolment_survives_level_change` (Task 3).
2. **A student with no known level** (no roster row, no profile class, no DOB, or age ≥ 18): eligible everywhere, badge still shown. Test: `test_unknown_level_is_eligible` (Task 1).
3. **One-sided ranges** (`min_level` only, or `max_level` only): correct gating and wording ("P4 and up" / "Up to JSS2"). Tests: `test_range_label_*` and `test_one_sided_ranges` (Task 1).
4. **Editing only one bound so that it crosses the stored other bound** (PATCH `max_level='P3'` on a course stored `min_level='P5'`): 400 on `max_level`. Test: `test_patch_one_bound_below_stored_other` (Task 2).
5. **Catalogue list query count**: `effective_level` (a roster query) runs once per request, not once per course. Test: `test_list_eligibility_query_count_constant` (Task 2).

---

### Task 1: Level range helpers

**Files:**
- Modify: `apps/accounts/levels.py` (next to `quiz_level_q`, line ~149)
- Test: `tests/test_course_eligibility.py` (create)

**Interfaces:**
- Produces:
  - `level_range_q(user, level: Optional[Dict] = None, prefix: str = '') -> Optional[Q]`. Same Q as today's `quiz_level_q`, with fields `f'{prefix}min_level'` / `f'{prefix}max_level'`; `None` = unrestricted. `quiz_level_q` becomes a one-line delegate (keep the name, since `QuizViewSet` and tests use it).
  - `in_level_range(code: str, lo: str, hi: str) -> bool`. Blank `lo`/`hi` = open. Blank `code` → `True`.
  - `level_range_label(lo: str, hi: str) -> str`. `''` when both blank. Otherwise uses `level_label()` and translated templates via `gettext` + `%`-interpolation (never concatenation): both → `"For %(lo)s – %(hi)s"` (and `"For %(lo)s"` when `lo == hi`), `lo` only → `"For %(lo)s and up"`, `hi` only → `"For up to %(hi)s"`.
  - `course_eligibility(user, course, level: Optional[Dict] = None) -> Dict` → `{'eligible': bool, 'label': str, 'your_level': str}`. `label` = `level_range_label(course.min_level, course.max_level)`. `your_level` = the viewer's level label, set **only** when ineligible (empty otherwise). Anonymous / unrestricted users → eligible. Pass `level` to skip `effective_level`.

- [ ] **Step 1: Write the failing tests** in `tests/test_course_eligibility.py`. Build users inline (`User.objects.create_user(..., role=..., class_level=...)`). Use plain `Course(min_level=…, max_level=…)` instances, no DB save needed, for `course_eligibility`:
  - `test_in_level_range_bounds`: `in_level_range('JSS2','P4','SSS1')` True; `('P3','P4','')` False; `('UNI','','SSS3')` False; `('', 'P4','P6')` True.
  - `test_one_sided_ranges`: a student with `class_level='P5'`: `min_level='P4'` → eligible; `max_level='P4'` → not eligible.
  - `test_range_label_both_lo_only_hi_only_same`: labels contain `level_label('P4')` etc. in the four shapes above; `level_range_label('', '') == ''`.
  - `test_unknown_level_is_eligible`: student, no class_level/DOB, course `P4–P6` → `eligible True`, `label` non-empty, `your_level == ''`.
  - `test_unrestricted_roles_eligible`: teacher/parent/admin with `class_level='P1'`, course `SSS1–SSS3` → eligible.
  - `test_ineligible_reports_your_level`: student `JSS1`, course `SSS1–SSS3` → `{'eligible': False, 'your_level': level_label('JSS1')}`.
  - `test_anonymous_eligible`: `AnonymousUser()` → eligible.
  - `test_quiz_level_q_unchanged`: `quiz_level_q(u) == level_range_q(u)` for a restricted student. The existing `tests/test_student_age_level.py` keeps passing.

- [ ] **Step 2: Run to verify they fail.** `python -m pytest -q tests/test_course_eligibility.py`. Expected: ImportError / AttributeError on the new names.

- [ ] **Step 3: Implement the four functions** in `apps/accounts/levels.py` and make `quiz_level_q` delegate. `course_eligibility` reads `getattr(user, 'is_authenticated', False)` first, and calls `effective_level` only for authenticated users.

- [ ] **Step 4: Run** `python -m pytest -q tests/test_course_eligibility.py tests/test_student_age_level.py`. Expected: all pass.

- [ ] **Step 5: Commit** `feat(accounts): level range helpers and course eligibility`.

### Task 2: Course fields, validation and serialized eligibility

**Files:**
- Modify: `apps/courses/models.py` (`Course`, next to the Visibility block ~line 162)
- Create: `apps/courses/migrations/0011_course_level_range.py` (via `makemigrations courses -n course_level_range`)
- Modify: `apps/courses/serializers.py`: `CourseListSerializer` (~49), `CourseDetailSerializer` (~166), `CourseCreateUpdateSerializer` (~266)
- Test: `tests/test_course_eligibility_api.py` (create)

**Interfaces:**
- Consumes: `levels.course_eligibility`, `levels.effective_level`, `levels.RANK`.
- Produces:
  - `Course.min_level`, `Course.max_level`.
  - API fields on list + detail: `min_level`, `max_level`, `eligibility` (the `course_eligibility` dict).
  - Writable `min_level`/`max_level` on create/update.

- [ ] **Step 1: Write the failing tests** (an org `a`, a published `institution` course in it, users in `a`; use the `mk`/`client` fixture style of `tests/test_course_approvals_api.py`):
  - `test_teacher_sets_level_range`: teacher POSTs a course with `min_level='JSS1', max_level='JSS3'` → 201, stored. The detail GET returns both fields and `eligibility.label` non-empty.
  - `test_min_above_max_refused`: POST `min_level='SSS1', max_level='JSS1'` → 400 with `max_level` in `field_errors` (or in the body).
  - `test_patch_one_bound_below_stored_other`: course stored `min_level='P5'`. PATCH `{'max_level':'P3'}` → 400. PATCH `{'max_level':'P6'}` → 200.
  - `test_detail_eligibility_for_student`: student `class_level='P2'`, course `JSS1–JSS3` → detail `eligibility == {'eligible': False, 'label': <non-empty>, 'your_level': level_label('P2')}`.
  - `test_list_includes_eligibility`: same student lists `/api/v1/courses/` → the course row has `eligibility.eligible is False`. A course with no range in the same list → `eligible True`, `label ''`.
  - `test_list_eligibility_query_count_constant`: with `django_assert_max_num_queries` (or `CaptureQueriesContext`), listing 2 courses vs 6 courses (each with a range) costs the same number of queries.
  - `test_duplicate_keeps_level_range`: teacher duplicates the course → the copy has the same `min_level`/`max_level`.

- [ ] **Step 2: Run to verify they fail.** `python -m pytest -q tests/test_course_eligibility_api.py`. Expected: FAIL (unknown field / KeyError `eligibility`).

- [ ] **Step 3: Add the fields and migration.** Copy the `Quiz.min_level`/`max_level` definitions (`apps/quizzes/models.py:63-64`) onto `Course`. Run `python manage.py makemigrations courses -n course_level_range`.

- [ ] **Step 4: Serializers.**
  - Add `min_level`, `max_level` to all three `fields` lists. On `CourseCreateUpdateSerializer`, add the ordering check from `QuizSerializer.validate` (`apps/quizzes/serializers.py:172-179`, incoming value falling back to the instance's stored value) to the start of `validate()`, with the same English message.
  - Add `eligibility = SerializerMethodField()` to the list and detail serializers. Compute the viewer's level once per request and cache it in `self.context['_viewer_level']`. On the list serializer this is shared through the parent, like `_course_enrollment_cache`. Then return `course_eligibility(user, obj, level=cached)`.

- [ ] **Step 5: Run** `python -m pytest -q tests/test_course_eligibility_api.py`, then `python manage.py makemigrations --check --dry-run`. Expected: all pass, "No changes detected".

- [ ] **Step 6: Commit** `feat(courses): class level range on courses`.

### Task 3: Enforce in self-service enrolment

**Files:**
- Modify: `apps/courses/views.py` (`CourseViewSet._enroll`, ~line 224)
- Test: `tests/test_course_eligibility_api.py` (extend)

**Interfaces:**
- Consumes: `levels.course_eligibility`.
- Produces: the 400 body `{"detail": _("This course is not for your class (%(yours)s): %(label)s.") % {'yours': e['your_level'], 'label': e['label']}, "code": "level_not_eligible"}`, where `e` is the `course_eligibility` dict.

- [ ] **Step 1: Write the failing tests:**
  - `test_ineligible_student_enrol_refused`: student `P2`, course `JSS1–JSS3` → POST `enroll/` → 400, `code == 'level_not_eligible'`, no `Enrollment` row.
  - `test_eligible_student_enrols`: student `JSS2` → 201.
  - `test_unrestricted_and_unknown_enrol`: a teacher from the org, and a student with no level → 201.
  - `test_live_enrolment_survives_level_change`: the `JSS2` student enrols, then `class_level='SSS1'`. Re-POST → 400 *without* `code == 'level_not_eligible'` (the existing "Already enrolled"). The student can still GET a lesson of the course: create a module + published lesson inline and GET `/api/v1/courses/<slug>/modules/<m>/lessons/<l>/` → 200.
  - `test_rejoin_after_drop_checked`: an enrolment row with `status='dropped'` for a now-ineligible student → POST → 400 `level_not_eligible`, and the row stays `dropped`.
  - `test_invite_redeem_checked`: private course `JSS1–JSS3` with an invite code, `P2` student → `POST /api/v1/courses/redeem-invite/` with that code → 400 `level_not_eligible`.
  - `test_class_placement_ignores_level`: `class_enrolment.place_in_class` of a `P2` child into a class linking the `JSS` course (follow the fixture setup in `tests/test_class_*.py`) → enrolled.

- [ ] **Step 2: Run to verify they fail.**

- [ ] **Step 3: Implement.** In `_enroll`, after the `class_only` check:
  - Look up the caller's existing row for the course.
  - If there is no row, or the row is `dropped`, or `admission_status == rejected`, then compute `course_eligibility(request.user, course)` and return the 400 when it isn't eligible.
  - A live row falls through to the existing "Already enrolled" answer.

- [ ] **Step 4: Run** `python -m pytest -q tests/test_course_eligibility_api.py tests/test_course_invites.py tests/test_admissions.py tests/test_finance.py -k "enrol or invite or admission"`. Expected: all pass.

- [ ] **Step 5: Commit** `feat(courses): self-enrolment respects the course class range`.

### Task 4: UI, catalogs and docs

**Files:**
- Modify: `templates/teach/courses.html` (course modal next to `cm-admission` ~line 305; `form` defaults ~494; edit hydration ~565)
- Modify: `templates/courses/list.html` (grid card badges ~195, list row badges ~263)
- Modify: `templates/courses/detail.html` (enrol block ~392-410, `enroll()` ~669)
- Modify: `locale/*/LC_MESSAGES/django.po|.mo`, `CLAUDE.md` §0 (new bullet after "Course visibility")
- Test: `tests/test_course_eligibility_pages.py` (create)

**Interfaces:**
- Consumes: API fields `min_level`, `max_level`, `eligibility {eligible, label, your_level}`.

- [ ] **Step 1: Write the failing page tests** (Django `Client`, logged-in teacher, GET the page, assert on HTML):
  - `test_course_modal_has_level_selects`: `/teach/courses/` contains `id="cm-min-level"`, `id="cm-max-level"`, `aria-describedby="cm-level-hint"`, and an `<option value="JSS1">`.
  - `test_catalog_renders_eligibility_badge`: `/courses/` contains `eligibility.label` bound in an `x-text` (assert the substring `course.eligibility && course.eligibility.label`).
  - `test_detail_disables_enrol_when_ineligible`: `/courses/<slug>/` contains `:disabled="enrolling || (course.eligibility && !course.eligibility.eligible)"` and an element with `id="cd-level-note"`.

- [ ] **Step 2: Run to verify they fail.**

- [ ] **Step 3: Teach modal.** Add two selects ("For classes from" / "to", first option "Any class") using `{% class_level_groups as level_groups %}` + `{% include "partials/class_level_options.html" %}`, composed with `.al-field*` classes and a real `<label for>`. Add a hint `id="cm-level-hint"`: "Students outside these classes (by their school class, profile class or age) can see the course but can't enrol themselves. Class placement still works." Add `min_level: '', max_level: ''` to the new-course defaults and hydrate them from the detail payload on edit. They are sent with the existing save body.

- [ ] **Step 4: Catalogue badge.** In both card layouts, add `<span x-show="course.eligibility && course.eligibility.label" x-cloak x-text="course.eligibility && course.eligibility.label">`, reusing the existing Professional badge's classes, plus a muted variant when `!course.eligibility.eligible`. Reuse classes already present on the page so no Tailwind rebuild is needed. Check with `python tailwind_build_verify.py`.

- [ ] **Step 5: Detail page.**
  - Show the badge near the price.
  - Bind the Enrol button to `:disabled="enrolling || (course.eligibility && !course.eligibility.eligible)"`.
  - Add `<p id="cd-level-note" role="note" x-show="course.eligibility && !course.eligibility.eligible">` with an `i18n_script` string "{label}. Your class: {yours}." (filled via `.replace` from `eligibility.label` / `eligibility.your_level`) and a second line, "Ask your teacher to add you through your class."
  - In `enroll()`, show `d.detail` for a `level_not_eligible` answer, as it already does.

- [ ] **Step 6: Run** `python -m pytest -q tests/test_course_eligibility_pages.py tests/test_course_visibility_pages.py tests/test_course_approvals_pages.py`. Expected: pass.

- [ ] **Step 7: Catalogs.** Run `python manage.py al_makemessages`, then `python manage.py bootstrap_translations --compile-only`. Run `python -m pytest -q -k "i18n or translation"`. Expected: pass.

- [ ] **Step 8: CLAUDE.md.** Add a §0 bullet, "Course eligibility (`Course.min_level`/`max_level`, `levels.course_eligibility`)", stating the Global Constraints above in 4-6 lines. Edit byte-wise to keep its line endings.

- [ ] **Step 9: Browser check** against a dev server started from the worktree (`manage.py runserver 8031`, worktree `db.sqlite3` after `migrate`):
  - As a teacher, set `JSS1–JSS3` on a course.
  - As a `P2` student, check the catalogue badge, the disabled button and the note on the detail page.
  - As a `JSS2` student, check that Enrol works.

- [ ] **Step 10: Commit** `feat(ui): course class range in the course modal, catalogue and course page`, then `docs,chore(i18n): course eligibility rule and catalogs`.

### Task 5: Branch verification

- [ ] Run `python -m pytest -q` (full suite, in the background; ~35 min). Expected: everything passes except the known order-dependent `test_library::test_pagination`, which passes alone. Record the counts.
- [ ] Run `python manage.py makemigrations --check --dry-run`. Expected: "No changes detected".
- [ ] Ask the owner before merging to `main` / pushing.
