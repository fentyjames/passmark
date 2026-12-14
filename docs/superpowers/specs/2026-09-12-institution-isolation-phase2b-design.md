# Institution Isolation — Phase 2b Design

**Status:** Approved sections 1-2 in chat; user said "yes, implement" before sections 3-5
were separately walked through. This document specifies all of Phase 2b in full, including
sections 3-5, using the same judgment calls already approved in chat (strict ownership
checks; tighten global-row creation to teacher-or-above). Please review before the plan is
written.

**Precedes:** [2026-09-11 Phase 1](2026-09-11-institution-data-isolation-design.md),
[2026-09-12 Phase 2a](2026-09-12-institution-isolation-phase2a-design.md).
**Reads from:** `docs/institution_isolation_audit.md` (both addenda).

## 1. Goal

Close the remaining institution-data-isolation backlog documented in
`docs/institution_isolation_audit.md`'s two addenda:

- **I3** — create-path write gap: any authenticated user can `POST` a row naming another
  organization's course id into `schedule`/`polls`/`attendance`/`assignments`/`quizzes`.
- **M1** — the admin-bypass + org-scope predicate is hand-duplicated ~11x and already
  drifted once (Phase 2a's Finding I2). Consolidate into one wrapper.
- **M2/M3** — `modules` vs `lessons` draft-visibility asymmetry.
- **M5** — one-directional test coverage (no student-role assertions, no reverse-direction
  global-content checks) across most of Phase 2a's test suite.
- **M6** — `AttendanceSessionViewSet`/`PollViewSet`/`CalendarEventViewSet` have no
  object-level ownership check on `update`/`destroy` at all.
- **The 5 originally-deferred bespoke-access-control gaps** from Phase 1's audit, not
  mechanical enough for Phase 2a's pattern: `lessons.FlatLessonViewSet`,
  `lessons.LessonDiscussionViewSet`, `quizzes.QuestionViewSet`, `gamification.leaderboard`,
  `labs.NotebookCommentViewSet`.

## 2. Scope

**In scope:** all of the above, across `apps/accounts`, `apps/courses`, `apps/certificates`,
`apps/schedule`, `apps/polls`, `apps/attendance`, `apps/assignments`, `apps/quizzes`,
`apps/lessons`, `apps/gamification`, `apps/labs`.

**Out of scope (explicitly, not silently):**
- `Course.organization`'s `on_delete=SET_NULL` behavior (documented Minor from Phase 1,
  matches `apps/library` precedent, not touched here).
- `is_superuser` vs role-based admin-check inconsistency (documented Minor from Phase 1).
- Any new permission class, any change to `apps/labs/grading.py`, any change to who can
  read/write `AuditLog`.
- Rate limiting / throttling changes.

## 3. Global Constraints

- Every existing test must stay green, or be corrected with a stated reason (per the
  established convention from Phase 1 and 2a: fix the test's fixture/assertion to reflect
  correct behavior, never weaken the actual fix to keep an old test passing).
- `admin`/`superadmin` remain platform-wide throughout; this phase does not change that.
- Use `scope_for_user()` (Task 1) in every new/changed call site in this phase — no new
  hand-duplicated admin-bypass block gets added anywhere in this phase's diff.
- Ownership checks added in this phase use the **strict** rule: creator, or the specific
  course's instructor, or admin — not "any teacher/admin in the org" (user's explicit
  choice; this is a deliberate behavior tightening of `attendance._is_manager`, which
  currently uses the looser rule — see Task 3).
- Creating a `CalendarEvent`/`Poll`/`AttendanceSession` with no `course` (a global,
  platform-wide-visible row) now requires `IsTeacherOrAbove` (user's explicit choice —
  this was previously `IsAuthenticated`-only on all three).
- No PII beyond what's already serialized. No new AI call paths. No Tailwind/frontend
  changes are anticipated in this phase (pure backend, like Phase 1/2a's core work) —
  if a task discovers a template consumer that breaks (the way Phase 2a's attendance `403`
  broke `templates/attendance/index.html`), fix it the same way: explicit, minimal, in the
  same fix wave.

## 4. Approach

### Task 1 — Foundation: `scope_for_user()` + relocate `check_course_manager`

**New helper**, `apps/accounts/org_scoping.py`:

```python
def scope_for_user(queryset, user, org_field='organization', instructor_field=None):
    """Admin/superadmin bypass + org-scope + optional instructor carve-out,
    in one call. `instructor_field` is a lookup path to the row's instructor
    (e.g. 'instructor' for Course, 'course__instructor' for a course-linked
    model) -- pass it to guarantee a teacher never loses a row they teach,
    matching CourseViewSet's existing carve-out. Omit it where no such
    carve-out applies (e.g. Certificate)."""
    if user.is_authenticated and user.has_role_or_above('admin'):
        return queryset
    scoped = scope_to_organization(queryset, user, org_field=org_field)
    if instructor_field and user.is_authenticated:
        scoped = (scoped | queryset.filter(**{instructor_field: user})).distinct()
    return scoped
```

Refactor these existing call sites to use it (behavior-preserving — each gets a before/after
test run):

| File | Call site | `instructor_field` |
|---|---|---|
| `apps/courses/views.py` | `CourseViewSet.get_queryset` | `'instructor'` |
| `apps/courses/org_scoping.py` | `get_scoped_course_or_404` | `'instructor'` |
| `apps/certificates/views.py` | `CertificateViewSet.get_queryset` | none |
| `apps/schedule/views.py` | `_collect_feed` (events), `_collect_feed` (meetings), `_collect_feed` (assignments), `CalendarEventViewSet.get_queryset` | none |
| `apps/attendance/views.py` | `AttendanceSessionViewSet.get_queryset` | none |
| `apps/polls/views.py` | `PollViewSet.get_queryset` | none |
| `apps/assignments/views.py` | `AssignmentViewSet.get_queryset` | none |
| `apps/quizzes/views.py` | `QuizViewSet.get_queryset` | none |

**Relocate** `check_course_manager` from `apps/modules/views.py` to `apps/accounts/permissions.py`
(unchanged body):

```python
def check_course_manager(user, course):
    """Raise 403 unless user is the course instructor or admin+."""
    if not (user.has_role_or_above('admin') or course.instructor_id == user.id):
        raise PermissionDenied('You do not manage this course.')
```

`apps/modules/views.py` and `apps/lessons/views.py` update their one import line each
(`from apps.accounts.permissions import check_course_manager`) — no behavior change.

### Task 2 — I3: create-path ownership checks (batched, 5 files, same shape)

For `schedule.CalendarEventViewSet`, `polls.PollViewSet`, `attendance.AttendanceSessionViewSet`:
add `get_permissions()` gating `create`/`update`/`partial_update`/`destroy` to
`IsTeacherOrAbove` (currently just `IsAuthenticated` on all three — this is the approved
global-row tightening), and extend the existing `perform_create` to check ownership when a
course is named:

```python
def get_permissions(self):
    if self.action in ['create', 'update', 'partial_update', 'destroy']:
        return [IsTeacherOrAbove()]
    return [IsAuthenticated()]

def perform_create(self, serializer):
    course = serializer.validated_data.get('course')
    if course is not None:
        check_course_manager(self.request.user, course)
    serializer.save(created_by=self.request.user)
```

For `assignments.AssignmentViewSet`, `quizzes.QuizViewSet`: `get_permissions()` already
gates `create`/`update`/`partial_update`/`destroy` to `IsTeacherOrAbove` — only add a new
`perform_create` (neither currently overrides it; `course` is required, not nullable, on
both models):

```python
def perform_create(self, serializer):
    check_course_manager(self.request.user, serializer.validated_data['course'])
    serializer.save()
```

**Known test fixture fix required:** `apps/polls/tests.py::PollAPITests.setUp` creates
`self.user = User.objects.create_user(...)` with no `role=` (defaults to `student`) and
`test_create_poll_with_options` posts as that user with no `course` in the body — this will
start getting `403` after the permission tightening. Change `self.user`'s role to `teacher`
in `setUp` (matching `attendance.tests.py`'s existing pattern, which already uses a
`role='teacher'` actor for session creation) — a legitimate test correction, not a
weakening of the fix, per the Global Constraints convention.

### Task 3 — M6: object-level update/destroy gating (batched, 3 files, same shape)

Generalize attendance's existing `_is_manager(session, user)` into a shared, **stricter**
helper — creator, or the *specific* row's course instructor, or admin (currently:
creator, or *any* teacher/admin role — this is the approved behavior tightening). New
function in `apps/accounts/permissions.py`, next to `check_course_manager`:

```python
def check_row_manager(user, row):
    """Raise 403 unless user created `row`, teaches `row.course`, or is admin+.
    `row` must have `created_by_id` and an optional `course` (nullable FK)."""
    if user.has_role_or_above('admin'):
        return
    if row.created_by_id and row.created_by_id == user.id:
        return
    if row.course_id and row.course.instructor_id == user.id:
        return
    raise PermissionDenied('You do not manage this row.')
```

Apply to `CalendarEventViewSet`, `PollViewSet`, `AttendanceSessionViewSet` via
`perform_update`/`perform_destroy` overrides:

```python
def perform_update(self, serializer):
    check_row_manager(self.request.user, serializer.instance)
    serializer.save()

def perform_destroy(self, instance):
    check_row_manager(self.request.user, instance)
    instance.delete()
```

`attendance._is_manager` (used by `mark`/`toggle`/`records`, all detail actions, not
`update`/`destroy`) is replaced by calling `check_row_manager(request.user, session)` at
each of its 3 call sites — same behavior change (strict, not role-only), applied
consistently rather than leaving the old helper as a second, looser standard living next to
the new one.

**Response-shape note:** `_is_manager`'s call sites currently return a manual
`Response({'error': ...}, status=403)`; `check_row_manager` raises `PermissionDenied`
instead, which DRF's `custom_exception_handler` turns into `{detail, status_code,
error_type}` (the project-wide error shape per CLAUDE.md §7) — a different body, same
status code. `templates/attendance/index.html`'s existing 403 handling (added in Phase 2a's
fix wave) only branches on `res.status === 403`, not the body, so it stays compatible
without a template change. Any test asserting the literal `{'error': ...}` body on `mark`/
`toggle`/`records` needs updating to assert on status code only, or on the new body shape.

**Known test fixture check:** `attendance.tests.py::test_toggle_open_close` already uses
`self.teacher` who is also `created_by` on the session it toggles — passes unchanged under
the stricter rule. No other existing test in `attendance`/`polls`/`schedule` exercises
`update`/`destroy`/`mark`/`toggle` from a *different* teacher account, so no other fixture
changes are anticipated — the task's own tests are what exercise the new 403 case.

### Task 4 — `lessons.FlatLessonViewSet`

Currently a static `queryset = Lesson.objects.filter(is_active=True)` with zero scoping —
every action (`complete`, `track`, `slides`, `deliver`, `generate_flashcards`, `variants`)
calls `self.get_object()` against it. Convert to `get_queryset()`:

```python
def get_queryset(self):
    qs = Lesson.objects.filter(is_active=True).select_related('module__course')
    user = self.request.user
    if not (user.is_authenticated and user.has_role_or_above('teacher')):
        qs = qs.filter(is_published=True)
    qs = scope_for_user(qs, user, org_field='module__course__organization',
                         instructor_field='module__course__instructor')
    return qs
```

(`FlatLessonViewSet` is read-only — `ReadOnlyModelViewSet` — so only the read path needs
fixing; there is no create/update/destroy here.)

### Task 5 — `lessons.LessonDiscussionViewSet` + M2/M3 draft-visibility asymmetry

`LessonDiscussionViewSet.get_queryset` has no course/org join at all. Scope it the same way
as Task 4, joined through `lesson`:

```python
def get_queryset(self):
    qs = LessonDiscussion.objects.select_related('author').prefetch_related(
        'votes', 'replies__author', 'replies__votes'
    )
    qs = scope_for_user(qs, self.request.user,
                         org_field='lesson__module__course__organization',
                         instructor_field='lesson__module__course__instructor')
    lesson_id = self.request.query_params.get('lesson')
    if lesson_id:
        qs = qs.filter(lesson_id=lesson_id)
    if self.action == 'list':
        qs = qs.filter(parent__isnull=True)
    return qs
```

`perform_create` (`apps/lessons/views.py:470-471`) gains a check that the target lesson is
actually visible to the poster, by resolving the lesson's course through
`get_scoped_course_or_404` (mirroring how `labs.NotebookCommentViewSet.perform_create`
already checks `user_can_view_notebook` before allowing a post):

```python
def perform_create(self, serializer):
    lesson = serializer.validated_data['lesson']
    get_scoped_course_or_404(self.request.user, lesson.module.course.slug)
    serializer.save(author=self.request.user)
```

**M2/M3 (draft-visibility asymmetry), same file area:** add the `course.status` check
`ModuleViewSet` already has (Phase 2a's M4 fix) to `LessonViewSet.get_queryset` too, so a
non-teacher can't list a draft course's lessons by already knowing the module id:

```python
def get_queryset(self):
    course_slug = self.kwargs.get('course_slug')
    module_id = self.kwargs.get('module_id')
    course = get_scoped_course_or_404(self.request.user, course_slug)
    module = get_object_or_404(Module, id=module_id, course=course)
    qs = Lesson.objects.filter(module=module, is_active=True)
    user = self.request.user
    if not (user.is_authenticated and user.has_role_or_above('teacher')):
        qs = qs.filter(is_published=True)
        if course.status != Course.STATUS_PUBLISHED:
            qs = qs.none()
    return qs
```

The 200-vs-404 status-code nit (also under M2/M3) is left as documented, not fixed — the
audit explicitly calls it "a status-visibility consistency nit, not a security issue,"
distinct from the actual visibility gap above; fixing response codes project-wide is a
larger, separate concern than this phase's isolation focus.

### Task 6 — `quizzes.QuestionViewSet`

**Correction found while writing the plan:** `QuestionViewSet` is currently unreachable —
`apps/quizzes/urls.py` (which registers it) is never `include()`d in `config/urls.py` (the
include line is commented out); `QuizViewSet`/`QuizAttemptViewSet` are registered
separately, directly in `config/api_router.py`, and `QuizCreateUpdateSerializer` doesn't
nest questions either. So this fix is defensive (correct the dead code so it's right
whenever/if it's ever wired up) rather than closing a live leak today. Per explicit
decision: fix the code only, do not add the missing route — wiring up a previously-dead
endpoint is a separate product decision outside this phase's scope.

Currently trusts a client-supplied `quiz_id` with zero checks — no `is_published`,
ownership, or org check, leaking question content (including correct answers) for any
quiz. Fix by resolving the quiz through the already-scoped `QuizViewSet.get_queryset()`
logic instead of a raw lookup:

```python
def get_queryset(self):
    quiz_id = self.kwargs.get('quiz_id')
    user = self.request.user
    quizzes = Quiz.objects.filter(is_active=True)
    if not (user.is_authenticated and user.has_role_or_above('teacher')):
        quizzes = quizzes.filter(is_published=True)
    quizzes = scope_for_user(quizzes, user, org_field='course__organization')
    quiz = get_object_or_404(quizzes, id=quiz_id)
    return Question.objects.filter(quiz=quiz, is_active=True)
```

`perform_create` (`apps/quizzes/views.py:167-169`) currently does
`Quiz.objects.get(id=self.kwargs.get('quiz_id'))` — an unscoped lookup on the *write* path,
same class of gap as Phase 1's `certificates.issue`. Fix it to reuse the same scoped
resolution (factor the quiz-scoping into a small local helper both methods call, to avoid
duplicating the block twice in one file) plus a `check_course_manager` ownership check
(only a course's instructor/admin should be able to add questions to its quiz):

```python
def _get_scoped_quiz(self):
    quiz_id = self.kwargs.get('quiz_id')
    user = self.request.user
    quizzes = Quiz.objects.filter(is_active=True)
    if not (user.is_authenticated and user.has_role_or_above('teacher')):
        quizzes = quizzes.filter(is_published=True)
    quizzes = scope_for_user(quizzes, user, org_field='course__organization')
    return get_object_or_404(quizzes, id=quiz_id)

def get_queryset(self):
    return Question.objects.filter(quiz=self._get_scoped_quiz(), is_active=True)

def perform_create(self, serializer):
    quiz = self._get_scoped_quiz()
    check_course_manager(self.request.user, quiz.course)
    serializer.save(quiz=quiz)

def perform_update(self, serializer):
    check_course_manager(self.request.user, serializer.instance.quiz.course)
    serializer.save()

def perform_destroy(self, instance):
    check_course_manager(self.request.user, instance.quiz.course)
    instance.delete()
```

`perform_update`/`perform_destroy` are added for the same reason `create` needs the check —
without them, `IsTeacherOrAbove` alone would let any teacher in the org edit/delete a
different teacher's quiz questions, matching the exact shape of `ModuleViewSet`/
`LessonViewSet`'s existing `check_course_manager` calls on all three actions. This is scoped
tightly to `QuestionViewSet` itself, which this task is already rewriting end-to-end — it
does **not** extend to `AssignmentViewSet`/`QuizViewSet`'s own `update`/`destroy` (Task 2),
which stay exactly as documented in the audit's M6 (limited to `AttendanceSessionViewSet`/
`PollViewSet`/`CalendarEventViewSet`) — a real, similar-shaped gap, but explicitly out of
this phase's scope, same as the other Open Items in §7.

### Task 7 — `gamification.leaderboard`

Replace the blanket `is_staff = role in ('teacher', 'admin', 'superadmin')` bypass with a
real "does this teacher teach *this* course" check, and resolve `course` through
`scope_for_user` instead of a raw `Course.objects.filter(slug=slug).first()`:

```python
@action(detail=False, methods=['get'])
def leaderboard(self, request):
    slug = request.query_params.get('course')
    if not slug:
        return Response({'detail': 'course query param required.'},
                        status=status.HTTP_400_BAD_REQUEST)
    courses = scope_for_user(Course.objects.all(), request.user,
                              instructor_field='instructor')
    course = courses.filter(slug=slug).first()
    if not course:
        return Response({'detail': 'Course not found.'}, status=status.HTTP_404_NOT_FOUND)

    is_manager = (request.user.has_role_or_above('admin')
                  or course.instructor_id == request.user.id)
    enrolled = Enrollment.objects.filter(student=request.user, course=course).exists()
    if not (is_manager or enrolled):
        return Response({'detail': 'Not enrolled in this course.'},
                        status=status.HTTP_403_FORBIDDEN)
    ...  # unchanged below this line
```

Note this also closes the org-isolation angle for free: `scope_for_user` already 404s a
cross-org course before the `is_manager`/`enrolled` check even runs, and the
`is_manager` check now matches `check_course_manager`'s semantics instead of a blanket role
check.

### Task 8 — `labs.NotebookCommentViewSet`

`get_queryset()` only checks `user_can_view_notebook` on the `list` action; every other
action (`retrieve`, and the `update`/`destroy`/`resolve` overrides, which call
`self.get_object()` against the unfiltered `return qs` branch) bypasses it entirely. Apply
the same check unconditionally, not just for `list`:

```python
def get_queryset(self):
    qs = NotebookComment.objects.select_related('author', 'notebook')
    if self.action == 'list':
        nb_id = self.request.query_params.get('notebook')
        if not nb_id:
            raise ValidationError({'notebook': 'This query parameter is required.'})
        notebook = get_object_or_404(Notebook, id=nb_id)
        if not user_can_view_notebook(self.request.user, notebook):
            self.permission_denied(self.request, message='Not a viewer of this notebook.')
        return qs.filter(notebook=notebook)
    return qs.filter(
        notebook_id__in=Notebook.objects.filter(
            models.Q(owner=self.request.user)
            | models.Q(visibility='public')
            | models.Q(visibility='course',
                       shared_course_id__in=user_member_course_ids(self.request.user))
        ).values('pk')
    )
```

This mirrors `NotebookViewSet.get_queryset`'s own visibility expression exactly (same
`user_member_course_ids` helper already imported in this file) rather than introducing a
second way to compute "notebooks this user can see" — the class of drift Phase 2a's
Finding I2 warned about.

### Task 9 — M5: test-coverage backfill

For each of `schedule`, `attendance`, `polls`, `assignments`, `quizzes` (the models
Phase 2a's `two_orgs` fixture already covers), add to
`tests/test_institution_isolation_phase2.py`:
- one student-role assertion per model family (currently zero — every isolation assertion
  in that file authenticates as a teacher or admin), using the fixture's existing but
  unused `student_b`;
- the reverse-direction check for each `test_global_*_visible_to_both_orgs` test (assert
  from `teacher_b`'s side too, not only `teacher_a`'s).

Plus new tests this phase's own fixes need: create-path cross-org rejection (Task 2),
update/destroy cross-teacher rejection (Task 3), each bespoke fix's positive+negative case
(Tasks 4-8), and one same-org-success / cross-org-403 pair for `scope_for_user` itself
(Task 1, mirroring `tests/test_org_scoping.py`'s existing style for `scope_to_organization`).

## 5. Testing

`pytest -q` full suite must stay green (or have every broken test's fixture corrected with
a stated reason, per Global Constraints). New/changed tests live in:
`tests/test_org_scoping.py` (Task 1), `apps/schedule/tests.py` + `apps/polls/tests.py` +
`apps/attendance/tests.py` + `apps/assignments/tests.py` + `apps/quizzes/tests.py`
(Tasks 2-3, 6), `apps/lessons/tests.py` (Tasks 4-5), `apps/gamification/tests.py` (Task 7),
`apps/labs/tests.py` (Task 8), `tests/test_institution_isolation_phase2.py` (Task 9, plus
incidental additions from every other task that fits the `two_orgs` shape better than a
per-app fixture).

## 6. Rollout note

No migrations. No frontend changes anticipated (flag and fix inline if a task's final
review finds one, per Phase 2a's precedent with the attendance template).

## 7. Open items (documented, not fixed here)

- `Course.organization`'s `SET_NULL` behavior (Phase 1 Minor, still open).
- `is_superuser` vs role-based admin-check inconsistency (Phase 1 Minor, still open).
- The 200-vs-404 status-code consistency nit between `CourseViewSet`/`get_scoped_course_or_404`
  and the nested `modules`/`lessons` routes (M2/M3, still open — separate from the
  visibility fix this phase makes).
- `AssignmentViewSet`/`QuizViewSet` themselves (not their nested `QuestionViewSet`) have no
  object-level ownership check on `update`/`destroy` — the same shape as M6, found while
  scoping Task 6, but not in the audit's original M6 list and not fixed here; a real
  candidate for whichever phase next revisits M6.
