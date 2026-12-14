# Institution Isolation Phase 2b Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the remaining institution-isolation backlog documented in
`docs/institution_isolation_audit.md`'s two addenda: a shared `scope_for_user()` wrapper
(M1), create-path ownership checks (I3), object-level update/destroy gating (M6), 5
bespoke access-control fixes, the `modules`/`lessons` draft-visibility asymmetry (M2/M3),
and test-coverage backfill (M5).

**Architecture:** One new wrapper function folds "admin bypass + org-scope + optional
instructor carve-out" into a single call, replacing ~11 hand-duplicated copies of that
logic across `courses`/`certificates`/`schedule`/`attendance`/`polls`/`assignments`/
`quizzes`. A relocated, shared `check_course_manager` (and a new sibling
`check_row_manager`) close the write-path gaps the read-path scoping never touched. Four
apps get bespoke read-path fixes matching their own access model. The test suite is
extended, not restructured.

**Tech Stack:** Django 5 / DRF, pytest-django, SQLite (dev/CI settings).

**Spec:** `docs/superpowers/specs/2026-09-12-institution-isolation-phase2b-design.md`

## Global Constraints

- Every existing test must stay green, or be corrected with a stated reason (fix the
  test's fixture/assertion to reflect correct behavior — never weaken the actual fix).
- `admin`/`superadmin` remain platform-wide throughout — no task changes that.
- Every new/changed scoping call site in this plan uses `scope_for_user()` (Task 1) — no
  task re-introduces a hand-duplicated admin-bypass block.
- Ownership checks added in this plan use the **strict** rule: creator, or the specific
  course's instructor, or admin — never "any teacher/admin in the org."
- Creating a `CalendarEvent`/`Poll`/`AttendanceSession` with no `course` (a global row)
  requires `IsTeacherOrAbove` (previously `IsAuthenticated`-only on all three).
- `QuestionViewSet` (Task 6) is currently unreachable (`apps/quizzes/urls.py` is never
  `include()`d in `config/urls.py`) — fix the code defensively; do **not** add the missing
  route. Its tests call the ViewSet directly (`APIRequestFactory`), not via `reverse()`.
- Run `venv/Scripts/python.exe -m pytest -q` (full suite) at the end of every task, not
  just the task's own new tests — these changes touch shared scoping code many other
  tests exercise indirectly.

---

### Task 1: `scope_for_user()` wrapper + relocate `check_course_manager`

**Files:**
- Modify: `apps/accounts/org_scoping.py`
- Modify: `apps/accounts/permissions.py`
- Modify: `apps/modules/views.py:1-22`
- Modify: `apps/lessons/views.py:1-27`
- Modify: `apps/courses/views.py:85-117`
- Modify: `apps/courses/org_scoping.py`
- Modify: `apps/certificates/views.py:55-62`
- Modify: `apps/schedule/views.py:17-92`
- Modify: `apps/attendance/views.py:28-36`
- Modify: `apps/polls/views.py:16-24`
- Modify: `apps/assignments/views.py:40-47`
- Modify: `apps/quizzes/views.py:49-56`
- Test: `tests/test_org_scoping.py`

**Interfaces:**
- Produces: `apps.accounts.org_scoping.scope_for_user(queryset, user, org_field='organization', instructor_field=None) -> QuerySet`
- Produces: `apps.accounts.permissions.check_course_manager(user, course) -> None` (raises `rest_framework.exceptions.PermissionDenied`)
- Consumes (unchanged): `apps.accounts.org_scoping.scope_to_organization(queryset, user, org_field='organization')`

- [ ] **Step 1: Write the failing tests for `scope_for_user`**

Append to `tests/test_org_scoping.py`:

```python
from apps.accounts.org_scoping import scope_for_user


@pytest.mark.django_db
class TestScopeForUser:
    def test_admin_sees_every_organization(self):
        org_a = Organization.objects.create(name='Org A4', slug='org-a4-scoping')
        member_a = User.objects.create_user(
            email='member.a4@scoping.test', password='pw12345',
            first_name='Member', last_name='A4', role='student', organization=org_a,
        )
        admin = User.objects.create_user(
            email='admin4@scoping.test', password='pw12345',
            first_name='Admin', last_name='Four', role='admin',
        )
        result = scope_for_user(User.objects.all(), admin)
        assert member_a.id in set(result.values_list('id', flat=True))

    def test_non_admin_scoped_to_own_organization(self):
        org_a = Organization.objects.create(name='Org A5', slug='org-a5-scoping')
        org_b = Organization.objects.create(name='Org B5', slug='org-b5-scoping')
        member_a = User.objects.create_user(
            email='member.a5@scoping.test', password='pw12345',
            first_name='Member', last_name='A5', role='student', organization=org_a,
        )
        member_b = User.objects.create_user(
            email='member.b5@scoping.test', password='pw12345',
            first_name='Member', last_name='B5', role='student', organization=org_b,
        )
        viewer = User.objects.create_user(
            email='viewer5@scoping.test', password='pw12345',
            first_name='Viewer', last_name='A5', role='teacher', organization=org_a,
        )
        result_ids = set(scope_for_user(User.objects.all(), viewer).values_list('id', flat=True))
        assert member_a.id in result_ids
        assert member_b.id not in result_ids

    def test_instructor_field_carve_out_survives_org_mismatch(self):
        from apps.courses.models import Course, CourseCategory

        org_a = Organization.objects.create(name='Org A6', slug='org-a6-scoping')
        org_b = Organization.objects.create(name='Org B6', slug='org-b6-scoping')
        teacher = User.objects.create_user(
            email='teacher6@scoping.test', password='pw12345',
            first_name='Teacher', last_name='Six', role='teacher', organization=org_a,
        )
        category = CourseCategory.objects.create(name='Scoping Cat', slug='scoping-cat-6')
        course = Course.objects.create(
            title='Moved Course', slug='scoping-moved-course-6', description='x',
            instructor=teacher, category=category, organization=org_b,
            status='published', level='beginner',
        )
        result_ids = set(
            scope_for_user(Course.objects.all(), teacher, instructor_field='instructor')
            .values_list('id', flat=True)
        )
        assert course.id in result_ids

    def test_instructor_field_omitted_means_no_carve_out(self):
        from apps.courses.models import Course, CourseCategory

        org_a = Organization.objects.create(name='Org A7', slug='org-a7-scoping')
        org_b = Organization.objects.create(name='Org B7', slug='org-b7-scoping')
        teacher = User.objects.create_user(
            email='teacher7@scoping.test', password='pw12345',
            first_name='Teacher', last_name='Seven', role='teacher', organization=org_a,
        )
        category = CourseCategory.objects.create(name='Scoping Cat 7', slug='scoping-cat-7')
        course = Course.objects.create(
            title='Moved Course 7', slug='scoping-moved-course-7', description='x',
            instructor=teacher, category=category, organization=org_b,
            status='published', level='beginner',
        )
        result_ids = set(
            scope_for_user(Course.objects.all(), teacher).values_list('id', flat=True)
        )
        assert course.id not in result_ids
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_org_scoping.py -v`
Expected: `TestScopeForUser` tests FAIL with `ImportError: cannot import name 'scope_for_user'`

- [ ] **Step 3: Implement `scope_for_user`**

In `apps/accounts/org_scoping.py`, append below the existing `scope_to_organization`:

```python
def scope_for_user(queryset, user, org_field='organization', instructor_field=None):
    """Admin/superadmin bypass + org-scope + optional instructor carve-out, in
    one call. `instructor_field` is a lookup path to the row's instructor
    (e.g. 'instructor' for Course, 'course__instructor' for a course-linked
    model) -- pass it to guarantee a teacher never loses a row they teach,
    matching CourseViewSet's existing carve-out. Omit it where no such
    carve-out applies (e.g. Certificate)."""
    if user.is_authenticated and user.has_role_or_above('admin'):
        return queryset
    scoped = scope_to_organization(queryset, user, org_field=org_field)
    if instructor_field and user.is_authenticated:
        scoped = (scoped | queryset.filter(**{f'{instructor_field}': user})).distinct()
    return scoped
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_org_scoping.py -v`
Expected: PASS (all of `TestScopeToOrganization` and `TestScopeForUser`)

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/org_scoping.py tests/test_org_scoping.py
git commit -m "feat(institution-isolation): add scope_for_user wrapper"
```

- [ ] **Step 6: Relocate `check_course_manager` to `apps/accounts/permissions.py`**

In `apps/accounts/permissions.py`, add near the other role-check helpers (import
`PermissionDenied` at the top if not already imported: `from rest_framework.exceptions
import PermissionDenied`):

```python
def check_course_manager(user, course):
    """Raise 403 unless user is the course instructor or admin+."""
    if not (user.has_role_or_above('admin') or course.instructor_id == user.id):
        raise PermissionDenied('You do not manage this course.')
```

In `apps/modules/views.py`, delete the existing `check_course_manager` function
definition (currently lines 18-21) and its `from rest_framework.exceptions import
PermissionDenied` import if nothing else in the file uses `PermissionDenied` (check with
`grep PermissionDenied apps/modules/views.py` — if only this one use, remove the import
too), then add:

```python
from apps.accounts.permissions import check_course_manager
```

In `apps/lessons/views.py`, change:

```python
from apps.modules.views import check_course_manager
```

to:

```python
from apps.accounts.permissions import check_course_manager
```

- [ ] **Step 7: Run the full suite to confirm the relocation is behavior-preserving**

Run: `venv/Scripts/python.exe -m pytest apps/modules apps/lessons -v`
Expected: PASS, identical to before the move (this is a pure relocation — no logic
changed)

- [ ] **Step 8: Commit**

```bash
git add apps/accounts/permissions.py apps/modules/views.py apps/lessons/views.py
git commit -m "refactor(institution-isolation): relocate check_course_manager to apps.accounts.permissions"
```

- [ ] **Step 9: Refactor `CourseViewSet.get_queryset` to use `scope_for_user`**

In `apps/courses/views.py`, replace:

```python
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            scoped = scope_to_organization(queryset, user)
            if user.is_authenticated:
                scoped = (scoped | queryset.filter(instructor=user)).distinct()
            queryset = scoped
```

with:

```python
        queryset = scope_for_user(queryset, user, instructor_field='instructor')
```

Change the import line from `from apps.accounts.org_scoping import scope_to_organization`
to `from apps.accounts.org_scoping import scope_for_user`.

- [ ] **Step 10: Refactor `get_scoped_course_or_404` to use `scope_for_user`**

Replace the entire body of `apps/courses/org_scoping.py` with:

```python
"""Course-specific org-scoping helper for nested routes that resolve a course
by slug (modules, lessons). See
docs/superpowers/specs/2026-09-12-institution-isolation-phase2a-design.md and
docs/superpowers/specs/2026-09-12-institution-isolation-phase2b-design.md.
"""
from django.shortcuts import get_object_or_404

from apps.accounts.org_scoping import scope_for_user
from .models import Course


def get_scoped_course_or_404(user, slug):
    """Look up a Course by slug, 404ing if it's outside `user`'s organization
    scope. admin/superadmin see every course; global courses (organization is
    None) are visible to everyone, including anonymous requests; a course's
    own instructor can always resolve it regardless of organization, matching
    CourseViewSet.get_queryset's carve-out (so a teacher never loses access to
    a course they teach if they or the course get moved between organizations)."""
    qs = scope_for_user(Course.objects.all(), user, instructor_field='instructor')
    return get_object_or_404(qs, slug=slug)
```

- [ ] **Step 11: Refactor `CertificateViewSet.get_queryset` to use `scope_for_user`**

In `apps/certificates/views.py`, replace:

```python
    def get_queryset(self):
        user = self.request.user
        qs = Certificate.objects.select_related('student', 'course')
        if user.has_role_or_above('admin'):
            return qs
        if user.role == 'teacher':
            return scope_to_organization(qs, user, org_field='course__organization')
        return qs.filter(student=user)
```

with:

```python
    def get_queryset(self):
        user = self.request.user
        qs = Certificate.objects.select_related('student', 'course')
        if user.has_role_or_above('admin'):
            return qs
        if user.role == 'teacher':
            return scope_for_user(qs, user, org_field='course__organization')
        return qs.filter(student=user)
```

Change the import from `scope_to_organization` to `scope_for_user`.

- [ ] **Step 12: Refactor `apps/schedule/views.py`'s four call sites**

Replace each of these four blocks (in `_collect_feed`'s events/meetings/assignments
sections, and `CalendarEventViewSet.get_queryset`):

```python
    if not (user.is_authenticated and user.has_role_or_above('admin')):
        events = scope_to_organization(events, user, org_field='course__organization')
```
```python
    if not (user.is_authenticated and user.has_role_or_above('admin')):
        meetings = scope_to_organization(meetings, user, org_field='course__organization')
```
```python
    if not (user.is_authenticated and user.has_role_or_above('admin')):
        assignments = scope_to_organization(assignments, user, org_field='course__organization')
```
```python
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            qs = scope_to_organization(qs, user, org_field='course__organization')
```

with, respectively:

```python
    events = scope_for_user(events, user, org_field='course__organization')
```
```python
    meetings = scope_for_user(meetings, user, org_field='course__organization')
```
```python
    assignments = scope_for_user(assignments, user, org_field='course__organization')
```
```python
        qs = scope_for_user(qs, user, org_field='course__organization')
```

Change the import from `scope_to_organization` to `scope_for_user`.

- [ ] **Step 13: Refactor `apps/attendance/views.py`, `apps/polls/views.py`, `apps/assignments/views.py`, `apps/quizzes/views.py`**

In each file, replace the two-line admin-bypass block:

```python
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            qs = scope_to_organization(qs, user, org_field='course__organization')
```

(`apps/attendance/views.py`, `apps/polls/views.py` — variable is `qs`) or:

```python
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            queryset = scope_to_organization(queryset, user, org_field='course__organization')
```

(`apps/assignments/views.py`, `apps/quizzes/views.py` — variable is `queryset`) with the
single-line `scope_for_user` call, e.g. for attendance/polls:

```python
        qs = scope_for_user(qs, user, org_field='course__organization')
```

and for assignments/quizzes:

```python
        queryset = scope_for_user(queryset, user, org_field='course__organization')
```

Change each file's import from `scope_to_organization` to `scope_for_user`.

- [ ] **Step 14: Run the full suite to confirm every refactor is behavior-preserving**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: identical pass/fail counts to the pre-Task-1 baseline (this step is pure
refactor — no test should change outcome). If any test fails, the refactor introduced a
behavior change — stop and fix the refactor, not the test.

- [ ] **Step 15: Commit**

```bash
git add apps/courses/views.py apps/courses/org_scoping.py apps/certificates/views.py \
        apps/schedule/views.py apps/attendance/views.py apps/polls/views.py \
        apps/assignments/views.py apps/quizzes/views.py
git commit -m "refactor(institution-isolation): use scope_for_user everywhere scope_to_organization was hand-wrapped with an admin bypass"
```

---

### Task 2: I3 — create-path ownership checks (schedule, polls, attendance, assignments, quizzes)

**Files:**
- Modify: `apps/schedule/views.py:80-95` (`CalendarEventViewSet`)
- Modify: `apps/polls/views.py:12-27` (`PollViewSet`)
- Modify: `apps/attendance/views.py:24-39` (`AttendanceSessionViewSet`)
- Modify: `apps/assignments/views.py:20-47` (`AssignmentViewSet`)
- Modify: `apps/quizzes/views.py:20-56` (`QuizViewSet`)
- Modify: `apps/polls/tests.py:11-15`
- Modify: `apps/schedule/tests.py:16-19` (existing `CalendarAPITests.setUp` fixture)
- Test: `apps/schedule/tests.py`, `apps/attendance/tests.py` (both already exist, append)
- Create: `apps/assignments/tests.py`, `apps/quizzes/tests.py` — **neither file exists
  today** (confirmed: no `apps/assignments/tests.py`, `apps/quizzes/tests.py`,
  `tests/test_assignments.py`, or `tests/test_quizzes.py` anywhere in the repo — these
  two apps currently have zero test coverage). Follow the same structural convention as
  `apps/attendance/tests.py`/`apps/schedule/tests.py`/`apps/polls/tests.py`: a module
  docstring, `from django.contrib.auth import get_user_model`, `User =
  get_user_model()`, `from rest_framework.test import APITestCase`, one
  `APITestCase` subclass per concern.

**Interfaces:**
- Consumes: `apps.accounts.permissions.check_course_manager(user, course)` (Task 1)
- Consumes: `apps.accounts.permissions.IsTeacherOrAbove` (existing)

- [ ] **Step 1: Write the failing tests**

Append to `apps/schedule/tests.py` (check the file's existing imports at the top first —
add any of `User`, `Organization`, `Course`, `CourseCategory` not already imported):

```python
class CalendarEventCreatePermissionTests(APITestCase):
    def setUp(self):
        from apps.accounts.models import Organization, User
        from apps.courses.models import Course, CourseCategory

        self.org = Organization.objects.create(name='Sched Perm Org', slug='sched-perm-org')
        self.teacher = User.objects.create_user(
            email='sched.teacher@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.other_teacher = User.objects.create_user(
            email='sched.other@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.student = User.objects.create_user(
            email='sched.student@perm.test', password='pw12345!',
            role='student', organization=self.org)
        category = CourseCategory.objects.create(name='Sched Perm Cat', slug='sched-perm-cat')
        self.course = Course.objects.create(
            title='Sched Perm Course', slug='sched-perm-course', description='x',
            instructor=self.teacher, category=category, organization=self.org,
            status='published', level='beginner')

    def test_student_cannot_create_event(self):
        self.client.force_authenticate(user=self.student)
        res = self.client.post('/api/v1/calendar-events/',
                                {'title': 'Nope', 'start': '2026-01-01T00:00:00Z'}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_teacher_cannot_create_event_for_course_they_dont_instruct(self):
        self.client.force_authenticate(user=self.other_teacher)
        res = self.client.post('/api/v1/calendar-events/',
                                {'title': 'Nope', 'start': '2026-01-01T00:00:00Z',
                                 'course': str(self.course.id)}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_course_instructor_can_create_event(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.post('/api/v1/calendar-events/',
                                {'title': 'Yes', 'start': '2026-01-01T00:00:00Z',
                                 'course': str(self.course.id)}, format='json')
        self.assertEqual(res.status_code, 201)
```

Append to `apps/attendance/tests.py`:

```python
    def test_student_cannot_create_session(self):
        self.client.force_authenticate(user=self.student)
        res = self.client.post('/api/v1/attendance-sessions/', {'title': 'Nope'}, format='json')
        self.assertEqual(res.status_code, 403)
```

Append to `apps/polls/tests.py`, and change `setUp` to use a teacher (Step 1a below):

```python
    def test_student_cannot_create_poll(self):
        student = User.objects.create_user(
            email='poll.student@perm.test', password='pw12345!', role='student')
        self.client.force_authenticate(user=student)
        res = self.client.post('/api/v1/polls/', {'question': 'Nope?'}, format='json')
        self.assertEqual(res.status_code, 403)
```

- [ ] **Step 0a: Fix the pre-existing `CalendarAPITests.setUp` fixture**

In `apps/schedule/tests.py`, change:

```python
        self.user = User.objects.create_user(email='u@example.com', password='pw12345!')
```

to:

```python
        self.user = User.objects.create_user(
            email='u@example.com', password='pw12345!', role='teacher')
```

`test_create_event_sets_creator` currently creates a global event (no `course`) as a
default-role (`student`) user and expects `201`; after this task's `IsTeacherOrAbove`
gate, that would start failing with a `403` it isn't asserting on. Same fixture-
correction reasoning as Step 1a below, applied here first since this file's existing
test runs into it too.

- [ ] **Step 1a: Fix the pre-existing `PollAPITests.setUp` fixture**

In `apps/polls/tests.py`, change:

```python
        self.user = User.objects.create_user(email='u@example.com', password='pw12345!')
```

to:

```python
        self.user = User.objects.create_user(
            email='u@example.com', password='pw12345!', role='teacher')
```

`test_create_poll_with_options` currently creates a global poll as a default-role
(`student`) user; after Step 3 tightens poll creation to `IsTeacherOrAbove`, this would
start failing with a `403` it isn't asserting on. This is a fixture correction, not a
weakening of the new check — `self.user` was never meant to represent "any random
authenticated user can create polls," it just happened to work because the permission
gate didn't exist yet.

Create `apps/assignments/tests.py` (this file does not exist yet):

```python
"""Tests for the assignments app."""
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from apps.accounts.models import Organization
from apps.courses.models import Course, CourseCategory

User = get_user_model()


class AssignmentCreatePermissionTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Assign Perm Org', slug='assign-perm-org')
        self.owner = User.objects.create_user(
            email='assign.owner@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.other = User.objects.create_user(
            email='assign.other@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        category = CourseCategory.objects.create(name='Assign Perm Cat', slug='assign-perm-cat')
        self.course = Course.objects.create(
            title='Assign Perm Course', slug='assign-perm-course', description='x',
            instructor=self.owner, category=category, organization=self.org,
            status='published', level='beginner')

    def test_teacher_cannot_create_assignment_for_course_they_dont_instruct(self):
        self.client.force_authenticate(user=self.other)
        res = self.client.post('/api/v1/assignments/', {
            'title': 'Nope', 'description': 'x', 'course': str(self.course.id),
            'due_date': '2026-01-01T00:00:00Z',
        }, format='json')
        self.assertEqual(res.status_code, 403)

    def test_course_instructor_can_create_assignment(self):
        self.client.force_authenticate(user=self.owner)
        res = self.client.post('/api/v1/assignments/', {
            'title': 'Yes', 'description': 'x', 'course': str(self.course.id),
            'due_date': '2026-01-01T00:00:00Z',
        }, format='json')
        self.assertEqual(res.status_code, 201)
```

Create `apps/quizzes/tests.py` (this file does not exist yet):

```python
"""Tests for the quizzes app."""
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from apps.accounts.models import Organization
from apps.courses.models import Course, CourseCategory

User = get_user_model()


class QuizCreatePermissionTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Quiz Perm Org', slug='quiz-perm-org')
        self.owner = User.objects.create_user(
            email='quiz.owner@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.other = User.objects.create_user(
            email='quiz.other@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        category = CourseCategory.objects.create(name='Quiz Perm Cat', slug='quiz-perm-cat')
        self.course = Course.objects.create(
            title='Quiz Perm Course', slug='quiz-perm-course', description='x',
            instructor=self.owner, category=category, organization=self.org,
            status='published', level='beginner')

    def test_teacher_cannot_create_quiz_for_course_they_dont_instruct(self):
        self.client.force_authenticate(user=self.other)
        res = self.client.post('/api/v1/quizzes/', {
            'title': 'Nope', 'course': str(self.course.id),
        }, format='json')
        self.assertEqual(res.status_code, 403)

    def test_course_instructor_can_create_quiz(self):
        self.client.force_authenticate(user=self.owner)
        res = self.client.post('/api/v1/quizzes/', {
            'title': 'Yes', 'course': str(self.course.id),
        }, format='json')
        self.assertEqual(res.status_code, 201)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest apps/schedule/tests.py apps/attendance/tests.py apps/polls/tests.py apps/assignments/tests.py apps/quizzes/tests.py -v`
Expected: the new tests FAIL (creates currently succeed with `201` for everyone, or the
new tests reference behavior not yet implemented)

- [ ] **Step 3: Implement the permission + ownership checks**

In `apps/schedule/views.py`, add `IsAuthenticated` stays imported; add
`from rest_framework.permissions import IsAuthenticated` (already present) and
`from apps.accounts.permissions import IsTeacherOrAbove, check_course_manager`. Replace
`CalendarEventViewSet`'s `perform_create`:

```python
    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
```

with:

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

In `apps/attendance/views.py`, add `from apps.accounts.permissions import
IsTeacherOrAbove, check_course_manager` (keep the existing `IsAuthenticated` import).
Replace `AttendanceSessionViewSet`'s `perform_create`:

```python
    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
```

with:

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

In `apps/polls/views.py`, add `from apps.accounts.permissions import IsTeacherOrAbove,
check_course_manager`. Replace `PollViewSet`'s `perform_create`:

```python
    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
```

with:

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

In `apps/assignments/views.py`, add `check_course_manager` to the existing
`apps.accounts.permissions` import line (it already imports `IsTeacherOrAbove`,
`IsActiveUser`, `IsOwnerOrAdmin` — `get_permissions` already gates `create` to
`IsTeacherOrAbove`, so only `perform_create` needs adding, right after
`get_serializer_class`):

```python
    def perform_create(self, serializer):
        check_course_manager(self.request.user, serializer.validated_data['course'])
        serializer.save()
```

In `apps/quizzes/views.py`, add `check_course_manager` to the
`apps.accounts.permissions` import line. `QuizViewSet.get_permissions` already gates
`create` to `IsTeacherOrAbove` — add a new `perform_create` right after
`get_permissions`:

```python
    def perform_create(self, serializer):
        check_course_manager(self.request.user, serializer.validated_data['course'])
        serializer.save()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest apps/schedule/tests.py apps/attendance/tests.py apps/polls/tests.py apps/assignments/tests.py apps/quizzes/tests.py -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS, or any newly-failing test is a pre-existing test that created one of
these 5 models' rows as a non-teacher with no course — fix that test's actor to a
teacher (same reasoning as Step 1a), don't loosen the new check.

- [ ] **Step 6: Commit**

```bash
git add apps/schedule/views.py apps/attendance/views.py apps/polls/views.py \
        apps/assignments/views.py apps/quizzes/views.py apps/polls/tests.py \
        apps/schedule/tests.py apps/attendance/tests.py apps/assignments/tests.py \
        apps/quizzes/tests.py
git commit -m "fix(institution-isolation): require course-manager ownership on create for schedule/polls/attendance/assignments/quizzes"
```

---

### Task 3: M6 — object-level update/destroy gating (schedule, polls, attendance)

**Files:**
- Modify: `apps/accounts/permissions.py`
- Modify: `apps/schedule/views.py` (`CalendarEventViewSet`)
- Modify: `apps/polls/views.py` (`PollViewSet`)
- Modify: `apps/attendance/views.py` (`AttendanceSessionViewSet`, `mark`, `toggle`, `records`)
- Test: `apps/schedule/tests.py`, `apps/polls/tests.py`, `apps/attendance/tests.py`

**Interfaces:**
- Produces: `apps.accounts.permissions.check_row_manager(user, row) -> None` (raises `PermissionDenied`)
- Consumes: `check_row_manager` requires `row.created_by_id` and `row.course` (nullable FK with an `instructor_id` on the related `Course`)

- [ ] **Step 1: Write the failing tests**

Append to `apps/schedule/tests.py`:

```python
class CalendarEventOwnershipTests(APITestCase):
    def setUp(self):
        from apps.accounts.models import Organization, User
        from apps.courses.models import Course, CourseCategory
        from apps.schedule.models import CalendarEvent

        self.org = Organization.objects.create(name='Sched Owner Org', slug='sched-owner-org')
        self.owner = User.objects.create_user(
            email='sched.owner@own.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.other = User.objects.create_user(
            email='sched.other@own.test', password='pw12345!',
            role='teacher', organization=self.org)
        category = CourseCategory.objects.create(name='Sched Owner Cat', slug='sched-owner-cat')
        self.course = Course.objects.create(
            title='Sched Owner Course', slug='sched-owner-course', description='x',
            instructor=self.owner, category=category, organization=self.org,
            status='published', level='beginner')
        self.event = CalendarEvent.objects.create(
            title='Owned Event', start=timezone.now(), course=self.course,
            created_by=self.owner)

    def test_other_teacher_cannot_update_event_for_course_they_dont_instruct(self):
        self.client.force_authenticate(user=self.other)
        res = self.client.patch(
            f'/api/v1/calendar-events/{self.event.pk}/',
            {'title': 'Hijacked'}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_other_teacher_cannot_destroy_event_for_course_they_dont_instruct(self):
        self.client.force_authenticate(user=self.other)
        res = self.client.delete(f'/api/v1/calendar-events/{self.event.pk}/')
        self.assertEqual(res.status_code, 403)

    def test_course_instructor_can_update_event(self):
        self.client.force_authenticate(user=self.owner)
        res = self.client.patch(
            f'/api/v1/calendar-events/{self.event.pk}/',
            {'title': 'Updated'}, format='json')
        self.assertEqual(res.status_code, 200)
```

Append to `apps/polls/tests.py`:

```python
    def test_non_owner_teacher_cannot_delete_poll(self):
        other = User.objects.create_user(
            email='poll.other@perm.test', password='pw12345!', role='teacher')
        poll = Poll.objects.create(question='Owned', created_by=self.user)
        self.client.force_authenticate(user=other)
        res = self.client.delete(f'/api/v1/polls/{poll.id}/')
        self.assertEqual(res.status_code, 403)
```

Append to `apps/attendance/tests.py`:

```python
    def test_non_owner_teacher_cannot_toggle_session(self):
        other = User.objects.create_user(
            email='other.teacher@example.com', password='pw12345!', role='teacher')
        session = AttendanceSession.objects.create(title='Owned', created_by=self.teacher)
        self.client.force_authenticate(user=other)
        res = self.client.post(f'/api/v1/attendance-sessions/{session.id}/toggle/')
        self.assertEqual(res.status_code, 403)

    def test_non_owner_teacher_cannot_view_records(self):
        other = User.objects.create_user(
            email='other2.teacher@example.com', password='pw12345!', role='teacher')
        session = AttendanceSession.objects.create(title='Owned2', created_by=self.teacher)
        self.client.force_authenticate(user=other)
        res = self.client.get(f'/api/v1/attendance-sessions/{session.id}/records/')
        self.assertEqual(res.status_code, 403)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest apps/schedule/tests.py apps/polls/tests.py apps/attendance/tests.py -v`
Expected: the new tests FAIL (currently any teacher/admin role can update/destroy/
toggle/view records, per the pre-existing `_is_manager`-style or no-check-at-all
behavior)

- [ ] **Step 3: Implement `check_row_manager` and apply it**

In `apps/accounts/permissions.py`, add next to `check_course_manager`:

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

In `apps/schedule/views.py`, add `check_row_manager` to the `apps.accounts.permissions`
import line. Add to `CalendarEventViewSet`, right after `perform_create`:

```python
    def perform_update(self, serializer):
        check_row_manager(self.request.user, serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        check_row_manager(self.request.user, instance)
        instance.delete()
```

In `apps/polls/views.py`, add `check_row_manager` to the import line. Add to
`PollViewSet`, right after `perform_create`:

```python
    def perform_update(self, serializer):
        check_row_manager(self.request.user, serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        check_row_manager(self.request.user, instance)
        instance.delete()
```

In `apps/attendance/views.py`, add `check_row_manager` to the
`apps.accounts.permissions` import line. Delete the module-level `_is_manager` function
and the now-unused `_MANAGER_ROLES` set. Add to `AttendanceSessionViewSet`, right after
`perform_create`:

```python
    def perform_update(self, serializer):
        check_row_manager(self.request.user, serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        check_row_manager(self.request.user, instance)
        instance.delete()
```

Replace each of the 3 remaining `_is_manager(session, request.user)` call sites (`mark`,
`records`, `toggle`) — each currently reads:

```python
        if not _is_manager(session, request.user):
            return Response({'error': '...'}, status=status.HTTP_403_FORBIDDEN)
```

Replace with:

```python
        check_row_manager(request.user, session)
```

(drop the `if`/`return Response` wrapper entirely — `check_row_manager` raises
`PermissionDenied`, which DRF turns into a `403` with the project's standard
`{detail, status_code, error_type}` body via `custom_exception_handler`.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest apps/schedule/tests.py apps/polls/tests.py apps/attendance/tests.py -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS, or a pre-existing test asserting the literal `{'error': ...}` response
body on `mark`/`toggle`/`records`/update/destroy for one of these 3 models needs
updating to assert on status code (or the new `{detail, ...}` shape) instead — this is
the documented response-shape change from the spec, not a regression.

- [ ] **Step 6: Commit**

```bash
git add apps/accounts/permissions.py apps/schedule/views.py apps/polls/views.py \
        apps/attendance/views.py apps/schedule/tests.py apps/polls/tests.py \
        apps/attendance/tests.py
git commit -m "fix(institution-isolation): gate update/destroy on CalendarEvent/Poll/AttendanceSession to creator, course instructor, or admin"
```

---

### Task 4: `lessons.FlatLessonViewSet` scoping fix

**Files:**
- Modify: `apps/lessons/views.py:175-180`
- Create: `apps/lessons/tests.py` — **this file does not exist yet** (confirmed: no
  `apps/lessons/tests.py` or `tests/test_lessons.py`; lesson-related coverage today
  lives in `tests/test_lesson_workspace.py`, `tests/test_flashcards.py`, and
  `tests/test_content_variants.py`, none of which cover `FlatLessonViewSet` or
  `LessonDiscussionViewSet`). Follow the `apps/attendance/tests.py` convention: module
  docstring, `from django.contrib.auth import get_user_model`, `User =
  get_user_model()`, `from rest_framework.test import APITestCase`.

**Interfaces:**
- Consumes: `apps.accounts.org_scoping.scope_for_user` (Task 1)

- [ ] **Step 1: Write the failing test**

Create `apps/lessons/tests.py` with this header, then the test class below:

```python
"""Tests for the lessons app."""
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

User = get_user_model()


class FlatLessonScopingTests(APITestCase):
    def setUp(self):
        from apps.accounts.models import Organization, User
        from apps.courses.models import Course, CourseCategory
        from apps.modules.models import Module
        from apps.lessons.models import Lesson

        self.org_a = Organization.objects.create(name='Flat Org A', slug='flat-org-a')
        self.org_b = Organization.objects.create(name='Flat Org B', slug='flat-org-b')
        teacher_b = User.objects.create_user(
            email='flat.teacher.b@test.test', password='pw12345!',
            role='teacher', organization=self.org_b)
        self.student_a = User.objects.create_user(
            email='flat.student.a@test.test', password='pw12345!',
            role='student', organization=self.org_a)
        category = CourseCategory.objects.create(name='Flat Cat', slug='flat-cat')
        course_b = Course.objects.create(
            title='Flat Course B', slug='flat-course-b', description='x',
            instructor=teacher_b, category=category, organization=self.org_b,
            status='published', level='beginner')
        module_b = Module.objects.create(course=course_b, title='Module B', order=1)
        self.lesson_b = Lesson.objects.create(
            module=module_b, title='Lesson B', content_type='text',
            is_published=True, order=1)

    def test_student_cannot_fetch_another_orgs_lesson_via_flat_route(self):
        self.client.force_authenticate(user=self.student_a)
        res = self.client.get(f'/api/v1/lessons/{self.lesson_b.id}/')
        self.assertEqual(res.status_code, 404)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest apps/lessons/tests.py::FlatLessonScopingTests -v`
Expected: FAIL with `200`, not `404` (the flat route currently has zero scoping)

- [ ] **Step 3: Implement the fix**

In `apps/lessons/views.py`, add `from apps.accounts.org_scoping import
scope_for_user` to the imports. Replace `FlatLessonViewSet`'s static queryset attribute
and add a `get_queryset` method:

```python
class FlatLessonViewSet(viewsets.ReadOnlyModelViewSet):
    """Flat lesson endpoint — /api/v1/lessons/<id>/ — no nesting required."""
    serializer_class = LessonDetailSerializer
    permission_classes = [IsAuthenticated]
    lookup_field = 'pk'

    def get_queryset(self):
        qs = Lesson.objects.filter(is_active=True).select_related('module__course')
        user = self.request.user
        if not (user.is_authenticated and user.has_role_or_above('teacher')):
            qs = qs.filter(is_published=True)
        return scope_for_user(qs, user, org_field='module__course__organization',
                               instructor_field='module__course__instructor')
```

(delete the old `queryset = Lesson.objects.filter(is_active=True)
.select_related('module__course')` class attribute — it's replaced by the method above.)

- [ ] **Step 4: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest apps/lessons/tests.py::FlatLessonScopingTests -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS — every existing `FlatLessonViewSet` test (`complete`, `track`, `slides`,
`deliver`, `generate_flashcards`, `variants`) uses a lesson the acting user can already
see (same org or global), so none should newly 404.

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/views.py apps/lessons/tests.py
git commit -m "fix(institution-isolation): scope FlatLessonViewSet by organization"
```

---

### Task 5: `lessons.LessonDiscussionViewSet` fix + draft-visibility asymmetry (M2/M3)

**Files:**
- Modify: `apps/lessons/views.py:48-57` (`LessonViewSet.get_queryset`)
- Modify: `apps/lessons/views.py:459-471` (`LessonDiscussionViewSet`)
- Test: `apps/lessons/tests.py` (created by Task 4 — append below the class Task 4 added)

**Interfaces:**
- Consumes: `apps.accounts.org_scoping.scope_for_user` (Task 1)
- Consumes: `apps.courses.org_scoping.get_scoped_course_or_404` (existing, Phase 2a)

- [ ] **Step 1: Write the failing tests**

Append to `apps/lessons/tests.py`:

```python
class LessonDiscussionScopingTests(APITestCase):
    def setUp(self):
        from apps.accounts.models import Organization, User
        from apps.courses.models import Course, CourseCategory
        from apps.modules.models import Module
        from apps.lessons.models import Lesson, LessonDiscussion

        self.org_a = Organization.objects.create(name='Disc Org A', slug='disc-org-a')
        self.org_b = Organization.objects.create(name='Disc Org B', slug='disc-org-b')
        teacher_a = User.objects.create_user(
            email='disc.teacher.a@test.test', password='pw12345!',
            role='teacher', organization=self.org_a)
        teacher_b = User.objects.create_user(
            email='disc.teacher.b@test.test', password='pw12345!',
            role='teacher', organization=self.org_b)
        self.student_a = User.objects.create_user(
            email='disc.student.a@test.test', password='pw12345!',
            role='student', organization=self.org_a)
        category = CourseCategory.objects.create(name='Disc Cat', slug='disc-cat')
        course_b = Course.objects.create(
            title='Disc Course B', slug='disc-course-b', description='x',
            instructor=teacher_b, category=category, organization=self.org_b,
            status='published', level='beginner')
        module_b = Module.objects.create(course=course_b, title='Disc Module B', order=1)
        self.lesson_b = Lesson.objects.create(
            module=module_b, title='Disc Lesson B', content_type='text',
            is_published=True, order=1)
        self.post_b = LessonDiscussion.objects.create(
            lesson=self.lesson_b, author=teacher_b, body='Org B only')

    def test_student_cannot_list_another_orgs_discussion(self):
        self.client.force_authenticate(user=self.student_a)
        res = self.client.get(f'/api/v1/lesson-discussions/?lesson={self.lesson_b.id}')
        ids = [p['id'] for p in res.data['results']] if 'results' in res.data else \
              [p['id'] for p in res.data]
        self.assertNotIn(str(self.post_b.id), ids)

    def test_student_cannot_post_to_another_orgs_lesson(self):
        self.client.force_authenticate(user=self.student_a)
        res = self.client.post('/api/v1/lesson-discussions/',
                                {'lesson': str(self.lesson_b.id), 'body': 'Sneaking in'},
                                format='json')
        self.assertEqual(res.status_code, 404)


class DraftLessonVisibilityTests(APITestCase):
    def setUp(self):
        from apps.accounts.models import User
        from apps.courses.models import Course, CourseCategory
        from apps.modules.models import Module
        from apps.lessons.models import Lesson

        self.teacher = User.objects.create_user(
            email='draft.teacher@test.test', password='pw12345!', role='teacher')
        self.student = User.objects.create_user(
            email='draft.student@test.test', password='pw12345!', role='student')
        category = CourseCategory.objects.create(name='Draft Cat', slug='draft-cat')
        self.course = Course.objects.create(
            title='Draft Course', slug='draft-course', description='x',
            instructor=self.teacher, category=category, status='draft', level='beginner')
        self.module = Module.objects.create(course=self.course, title='Draft Module', order=1)
        Lesson.objects.create(
            module=self.module, title='Draft Lesson', content_type='text',
            is_published=True, order=1)

    def test_student_sees_no_lessons_in_draft_course_module(self):
        self.client.force_authenticate(user=self.student)
        res = self.client.get(
            f'/api/v1/courses/{self.course.slug}/modules/{self.module.id}/lessons/')
        self.assertEqual(res.status_code, 404)
```

Note: `test_student_sees_no_lessons_in_draft_course_module` expects `404` because
`LessonViewSet.get_queryset` calls `get_scoped_course_or_404`, which already 404s a
non-teacher on a draft course *before* reaching the module/lesson filter — matching how
`ModuleViewSet` behaves for the same case (per the Phase 2a M4 fix). This intentionally
tests the *existing* 404 path stays intact after Step 3's change, since the new
`course.status` check inside `LessonViewSet.get_queryset` is defense-in-depth for a
theoretical caller that reaches this method without that 404 (there isn't one today, but
the fix should not depend on that).

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest apps/lessons/tests.py::LessonDiscussionScopingTests apps/lessons/tests.py::DraftLessonVisibilityTests -v`
Expected: `LessonDiscussionScopingTests` FAILs (no scoping exists yet);
`DraftLessonVisibilityTests` should already PASS today (it exercises the pre-existing
`get_scoped_course_or_404` 404, not the new code) — confirm this before Step 3, so any
regression there is visibly new.

- [ ] **Step 3: Implement the fixes**

In `apps/lessons/views.py`, add `from apps.accounts.org_scoping import
scope_for_user` and `from apps.courses.org_scoping import
get_scoped_course_or_404` to the imports (the latter is likely already imported —
check first).

Replace `LessonViewSet.get_queryset`:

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
        return qs
```

with:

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

Replace `LessonDiscussionViewSet.get_queryset`:

```python
    def get_queryset(self):
        qs = LessonDiscussion.objects.select_related('author').prefetch_related(
            'votes', 'replies__author', 'replies__votes'
        )
        lesson_id = self.request.query_params.get('lesson')
        if lesson_id:
            qs = qs.filter(lesson_id=lesson_id)
        if self.action == 'list':
            qs = qs.filter(parent__isnull=True)
        return qs
```

with:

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

Replace `LessonDiscussionViewSet.perform_create`:

```python
    def perform_create(self, serializer):
        serializer.save(author=self.request.user)
```

with:

```python
    def perform_create(self, serializer):
        lesson = serializer.validated_data['lesson']
        get_scoped_course_or_404(self.request.user, lesson.module.course.slug)
        serializer.save(author=self.request.user)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest apps/lessons/tests.py::LessonDiscussionScopingTests apps/lessons/tests.py::DraftLessonVisibilityTests -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/views.py apps/lessons/tests.py
git commit -m "fix(institution-isolation): scope LessonDiscussionViewSet and close the modules/lessons draft-visibility asymmetry"
```

---

### Task 6: `quizzes.QuestionViewSet` fix (defensive — currently unreachable)

**Files:**
- Modify: `apps/quizzes/views.py:149-169`
- Test: `apps/quizzes/tests.py` (created by Task 2 — append below the class Task 2 added)

**Interfaces:**
- Consumes: `apps.accounts.org_scoping.scope_for_user`, `apps.accounts.permissions.check_course_manager` (Task 1)

**Note:** `QuestionViewSet` has no live URL (see Global Constraints). Its tests
instantiate the ViewSet directly with DRF's `APIRequestFactory` rather than calling
`reverse()` or the test client, since there is no route to resolve.

- [ ] **Step 1: Write the failing tests**

Append to `apps/quizzes/tests.py`:

```python
class QuestionViewSetScopingTests(APITestCase):
    def setUp(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from apps.accounts.models import Organization, User
        from apps.courses.models import Course, CourseCategory
        from apps.quizzes.models import Quiz, Question
        from apps.quizzes.views import QuestionViewSet

        self.factory = APIRequestFactory()
        self.force_authenticate = force_authenticate
        self.org_a = Organization.objects.create(name='Q Org A', slug='q-org-a')
        self.org_b = Organization.objects.create(name='Q Org B', slug='q-org-b')
        self.teacher_a = User.objects.create_user(
            email='q.teacher.a@test.test', password='pw12345!',
            role='teacher', organization=self.org_a)
        self.teacher_b = User.objects.create_user(
            email='q.teacher.b@test.test', password='pw12345!',
            role='teacher', organization=self.org_b)
        self.student_a = User.objects.create_user(
            email='q.student.a@test.test', password='pw12345!',
            role='student', organization=self.org_a)
        category = CourseCategory.objects.create(name='Q Cat', slug='q-cat')
        course_b = Course.objects.create(
            title='Q Course B', slug='q-course-b', description='x',
            instructor=self.teacher_b, category=category, organization=self.org_b,
            status='published', level='beginner')
        self.quiz_b = Quiz.objects.create(
            title='Quiz B', course=course_b, quiz_type='practice',
            is_published=True, is_active=True)
        self.question_b = Question.objects.create(
            quiz=self.quiz_b, question_text='Secret?', question_type='mcq',
            correct_answer='42', points=1, order=1, is_active=True)
        self.QuestionViewSet = QuestionViewSet

    def test_student_in_another_org_cannot_list_questions(self):
        request = self.factory.get('/fake-questions-url/')
        self.force_authenticate(request, user=self.student_a)
        view = self.QuestionViewSet()
        view.request = view.initialize_request(request)
        view.kwargs = {'quiz_id': str(self.quiz_b.id)}
        view.action = 'list'
        with self.assertRaises(Exception):
            list(view.get_queryset())

    def test_teacher_in_same_org_as_course_can_add_question(self):
        request = self.factory.post('/fake-questions-url/', {}, format='json')
        self.force_authenticate(request, user=self.teacher_b)
        view = self.QuestionViewSet()
        view.request = view.initialize_request(request)
        view.kwargs = {'quiz_id': str(self.quiz_b.id)}
        quiz = view._get_scoped_quiz()
        self.assertEqual(quiz.id, self.quiz_b.id)

    def test_teacher_in_different_org_cannot_resolve_quiz(self):
        request = self.factory.get('/fake-questions-url/')
        self.force_authenticate(request, user=self.teacher_a)
        view = self.QuestionViewSet()
        view.request = view.initialize_request(request)
        view.kwargs = {'quiz_id': str(self.quiz_b.id)}
        from django.http import Http404
        with self.assertRaises(Http404):
            view._get_scoped_quiz()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py::QuestionViewSetScopingTests -v`
Expected: FAIL — `_get_scoped_quiz` doesn't exist yet; `get_queryset` doesn't raise for
the cross-org student (it currently returns every question unfiltered by anything but
`quiz_id`)

- [ ] **Step 3: Implement the fix**

In `apps/quizzes/views.py`, add `from django.shortcuts import get_object_or_404` and
`from apps.accounts.org_scoping import scope_for_user` and
`from apps.accounts.permissions import check_course_manager` to the imports. Replace
`QuestionViewSet`'s `get_queryset` and `perform_create`:

```python
    def get_queryset(self):
        quiz_id = self.kwargs.get('quiz_id')
        return Question.objects.filter(quiz__id=quiz_id, is_active=True)

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return QuestionCreateSerializer
        return QuestionSerializer

    def perform_create(self, serializer):
        quiz = Quiz.objects.get(id=self.kwargs.get('quiz_id'))
        serializer.save(quiz=quiz)
```

with:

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

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return QuestionCreateSerializer
        return QuestionSerializer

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

Note: `test_student_in_another_org_cannot_list_questions` calls `get_queryset()`
directly rather than going through DRF's dispatch, so `get_object_or_404` inside
`_get_scoped_quiz` raises `django.http.Http404` (not a `Response`) — the test's
`assertRaises(Exception)` catches this generically since `Http404` is what a bare
method call raises outside DRF's exception-handling middleware; DRF would translate it
to a `404` response if this were reached through an actual request/response cycle.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py::QuestionViewSetScopingTests -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS (no existing test exercises `QuestionViewSet` since it was never
reachable — confirm with `venv/Scripts/python.exe -m pytest -k Question -v` that no
other test file references it in a way that would break)

- [ ] **Step 6: Commit**

```bash
git add apps/quizzes/views.py apps/quizzes/tests.py
git commit -m "fix(institution-isolation): scope QuestionViewSet by organization (defensive -- currently unreachable)"
```

---

### Task 7: `gamification.leaderboard` fix

**Files:**
- Modify: `apps/gamification/views.py:44-59`
- Test: `tests/test_gamification.py` (the real location — **not** `apps/gamification/tests.py`,
  which does not exist; confirm with `git log --follow tests/test_gamification.py` if
  unsure). This file uses plain `@pytest.mark.django_db`-decorated functions and
  fixtures, `APIClient()` instantiated inline (see its existing
  `test_leaderboard_ranks_enrolled_and_respects_opt_out`), not `APITestCase` classes —
  match that style, not the `APITestCase` style used elsewhere in this plan.

**Interfaces:**
- Consumes: `apps.accounts.org_scoping.scope_for_user`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_gamification.py` (the file already has `from
rest_framework.test import APIClient` and `User = get_user_model()` at module level —
don't re-import them):

```python
@pytest.mark.django_db
def test_teacher_in_different_org_cannot_view_leaderboard():
    from apps.accounts.models import Organization
    from apps.courses.models import Course

    org_a = Organization.objects.create(name='Gam Org A', slug='gam-org-a')
    org_b = Organization.objects.create(name='Gam Org B', slug='gam-org-b')
    teacher_a = User.objects.create_user(
        email='gam.teacher.a@test.test', password='Pw123456!',
        role='teacher', organization=org_a)
    teacher_b = User.objects.create_user(
        email='gam.teacher.b@test.test', password='Pw123456!',
        role='teacher', organization=org_b)
    course_b = Course.objects.create(
        title='Gam Course B', slug='gam-course-b', status='published',
        instructor=teacher_b, organization=org_b)

    client = APIClient()
    client.force_authenticate(user=teacher_a)
    r = client.get(f'/api/v1/gamification/leaderboard/?course={course_b.slug}')
    assert r.status_code == 404
```

(status is `404`, not `403` — see the note after Step 3 below for why; this matches
the existing `course_with_lesson` fixture's pattern of creating a `Course` with no
`category`, confirming that field is optional on this model.)

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py::test_teacher_in_different_org_cannot_view_leaderboard -v`
Expected: FAIL with `200` (the current `is_staff = role in (...)` bypass grants any
teacher access regardless of which course they teach)

- [ ] **Step 3: Implement the fix**

In `apps/gamification/views.py`, add `from apps.accounts.org_scoping import
scope_for_user` to the imports. Replace the start of `leaderboard`:

```python
    @action(detail=False, methods=['get'])
    def leaderboard(self, request):
        slug = request.query_params.get('course')
        if not slug:
            return Response({'detail': 'course query param required.'},
                            status=status.HTTP_400_BAD_REQUEST)
        course = Course.objects.filter(slug=slug).first()
        if not course:
            return Response({'detail': 'Course not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Access policy mirrors course-search: enrolled students, or teachers+.
        is_staff = getattr(request.user, 'role', '') in ('teacher', 'admin', 'superadmin')
        enrolled = Enrollment.objects.filter(student=request.user, course=course).exists()
        if not (is_staff or enrolled):
            return Response({'detail': 'Not enrolled in this course.'},
                            status=status.HTTP_403_FORBIDDEN)
```

with:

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
```

(the rest of the method, from the XP-summing block onward, is unchanged)

A cross-org caller now gets `404` (the course isn't in their scoped queryset at all, so
`courses.filter(slug=slug).first()` returns `None` and the existing "Course not found"
branch fires) rather than `403` — this is more correct than `403` would be anyway (`403`
would leak that the course exists in another organization; `404` doesn't), which is why
the Step 1 test already asserts `404` directly.

- [ ] **Step 4: Run the test again to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py::test_teacher_in_different_org_cannot_view_leaderboard -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add apps/gamification/views.py tests/test_gamification.py
git commit -m "fix(institution-isolation): scope gamification leaderboard by organization instead of a blanket role check"
```

---

### Task 8: `labs.NotebookCommentViewSet` fix

**Files:**
- Modify: `apps/labs/views.py:283-293`
- Test: `tests/test_labs_comments.py` (the real location — **not** `apps/labs/tests.py`,
  which does not exist; comment-related labs coverage already lives here, alongside
  `tests/test_lab_assignments.py`/`tests/test_labs_sharing.py`/`tests/test_labs_versions.py`
  for the app's other concerns). This file uses plain pytest fixtures (`owner`,
  `viewer`, `outsider`, `nb`, `client_for`) and a `_post` helper already defined at the
  top — reuse them, don't redefine.

**Interfaces:**
- Consumes: `apps.labs.services.user_member_course_ids` (existing)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_labs_comments.py`, reusing its existing `viewer`/`nb`/`outsider`/
`client_for`/`_post` fixtures (`nb` is a `visibility='course'` notebook shared with
`owner` and `viewer` enrolled in its course; `outsider` is enrolled in neither, so is
not a viewer of `nb` at all):

```python
def test_outsider_cannot_retrieve_comment_by_id(viewer, nb, outsider, client_for):
    top = _post(client_for(viewer), nb).data
    url = f"/api/v1/labs/comments/{top['id']}/"
    assert client_for(outsider).get(url).status_code == 404


def test_viewer_can_retrieve_own_comment(viewer, nb, client_for):
    top = _post(client_for(viewer), nb).data
    url = f"/api/v1/labs/comments/{top['id']}/"
    assert client_for(viewer).get(url).status_code == 200
```

- [ ] **Step 2: Run tests to verify the first one fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_labs_comments.py::test_outsider_cannot_retrieve_comment_by_id tests/test_labs_comments.py::test_viewer_can_retrieve_own_comment -v`
Expected: `test_outsider_cannot_retrieve_comment_by_id` FAILs with `200` (the `retrieve`
action currently hands back any comment via the unfiltered branch); the second test
already passes today (the owner/viewer path already works) — confirm it stays passing
after Step 3, it isn't testing the bug.

- [ ] **Step 3: Implement the fix**

In `apps/labs/views.py`, replace `NotebookCommentViewSet.get_queryset`:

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
        return qs
```

with:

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
        user = self.request.user
        return qs.filter(
            notebook__in=Notebook.objects.filter(
                models.Q(owner=user)
                | models.Q(visibility='public')
                | models.Q(visibility='course',
                           shared_course_id__in=user_member_course_ids(user))
            )
        )
```

This mirrors `NotebookViewSet.get_queryset`'s own visibility expression exactly (same
`models` and `user_member_course_ids` already imported in this file).

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_labs_comments.py -v`
Expected: PASS (all tests in the file, including the pre-existing ones — this confirms
the new visibility expression doesn't regress `test_viewer_creates_and_lists`,
`test_non_viewer_403_on_list_and_create`, `test_reply_inherits_cell_and_cannot_nest`, or
`test_resolve_matrix`)

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add apps/labs/views.py tests/test_labs_comments.py
git commit -m "fix(institution-isolation): apply notebook-viewability check to all NotebookCommentViewSet actions, not just list"
```

---

### Task 9: M5 — test-coverage backfill (student-role + reverse-direction assertions)

**Files:**
- Modify: `tests/test_institution_isolation_phase2.py`

**Interfaces:**
- Consumes: the existing `two_orgs` fixture (already defines `student_b`, currently
  unused by any test in this file)

- [ ] **Step 1: Read the existing `test_global_*_visible_to_both_orgs` tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -k visible_to_both_orgs -v --collect-only`

This lists the exact test names to pair with a reverse-direction assertion (one per
model family: `CalendarEvent`, `AttendanceSession`, `Poll`, `Assignment`, `Quiz`).

- [ ] **Step 2: Write the new tests**

For each `test_global_<model>_visible_to_both_orgs` test found in Step 1, add a sibling
test asserting the same thing from `teacher_b`'s side. Using the schedule one as the
template (adjust the model/URL name per app — reuse each file's own existing global-row
fixture object, e.g. whatever `global_course`-linked row that test already created):

```python
class TestScheduleOrganizationIsolation:
    # ... existing tests unchanged ...

    def test_global_event_visible_to_org_b_teacher_too(self, api_client, two_orgs):
        from apps.schedule.models import CalendarEvent
        event = CalendarEvent.objects.create(
            title='Global Event', start=timezone.now(), course=two_orgs.global_course,
        )
        api_client.force_authenticate(user=two_orgs.teacher_b)
        res = api_client.get(reverse('calendar-event-list'))
        ids = [e['id'] for e in res.data['results']]
        assert str(event.id) in ids
```

These are `pytest`-style free functions inside a plain class (no `unittest.TestCase`
inheritance, matching this file's existing style throughout) — use plain `assert`
statements, never `self.assertIn`/`self.assertEqual`, matching every existing test in
this file.

Do the equivalent for `AttendanceSession`/`Poll`/`Assignment`/`Quiz`'s own
`test_global_*_visible_to_both_orgs` sibling, following each one's existing pattern in
this file for URL name and response shape (some use `res.data['results']`, confirm each
one's actual shape from Step 1's `--collect-only` output and the existing test body
right above it, rather than assuming).

Then add one student-role assertion per app, reusing `student_a`/`student_b`. For
`schedule`, following the existing `TestScheduleOrganizationIsolation` class shape:

```python
    def test_student_cannot_list_another_orgs_event(self, api_client, two_orgs):
        from apps.schedule.models import CalendarEvent
        event_b = CalendarEvent.objects.create(
            title='Org B Student Test Event', start=timezone.now(), course=two_orgs.course_b,
        )
        api_client.force_authenticate(user=two_orgs.student_a)
        res = api_client.get(reverse('calendar-event-list'))
        ids = [e['id'] for e in res.data['results']]
        assert str(event_b.id) not in ids
```

Add the equivalent `test_student_cannot_list_another_orgs_<model>` for
`AttendanceSession`/`Poll`/`Assignment`/`Quiz`, matching each existing test class's own
conventions (URL name, response shape) rather than copy-pasting the schedule shape
verbatim where it doesn't fit.

- [ ] **Step 3: Run the new tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: all PASS (these assert already-correct behavior from Tasks 1-8 plus Phase
2a's existing fixes — this task adds coverage, it doesn't change any production code)

- [ ] **Step 4: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/test_institution_isolation_phase2.py
git commit -m "test(institution-isolation): add student-role and reverse-direction global-content assertions"
```

---

## Final step: whole-branch review

After Task 9, use `superpowers:subagent-driven-development`'s final-review stage (most
capable available model) — dispatch a full-branch code review against this plan and
`docs/superpowers/specs/2026-09-12-institution-isolation-phase2b-design.md` before
handing off to `superpowers:finishing-a-development-branch`. Given this plan touches ~15
files' scoping logic simultaneously, pay particular attention to the seam Phase 1 and
Phase 2a's own final reviews both caught: a fix landing in one task's file that a
sibling task's file needed to mirror but didn't (e.g. does every one of Task 2's 5
`perform_create` overrides actually get exercised by Task 9's new tests; does Task 3's
`check_row_manager` get applied consistently to every one of its 3 target ViewSets and
all 3 of attendance's detail actions, not just 2 of them).
