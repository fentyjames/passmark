# Institution Data Isolation — Phase 2a Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close 7 apps' organization-isolation gaps (`schedule`, `attendance`, `polls`, `assignments`, `quizzes`, `modules`, `lessons`) using Phase 1's existing `scope_to_organization` helper, plus fix `attendance.records`' missing manager check found in the same files.

**Architecture:** Every fix reuses `apps/accounts/org_scoping.py::scope_to_organization` exactly as Phase 1 built it — no changes to that file. One new small Course-specific helper, `apps/courses/org_scoping.py::get_scoped_course_or_404`, replaces the raw `get_object_or_404(Course, slug=...)` lookups in `modules`/`lessons`.

**Tech Stack:** Django 5 / DRF, existing `apps.accounts.org_scoping`, pytest-django.

**Spec:** `docs/superpowers/specs/2026-09-12-institution-isolation-phase2a-design.md`

## Global Constraints

- `admin`/`superadmin` visibility must be provably unchanged by every task (asserted, not just assumed).
- No privileged field is ever accepted from a request body (unaffected — no serializer changes in this plan).
- Every fix reuses `scope_to_organization`/`get_scoped_course_or_404` — no parallel scoping logic invented per app.
- New tests live in `tests/test_course_scoping_helper.py` (Task 1) and `tests/test_institution_isolation_phase2.py` (Tasks 2-8, one shared file, one shared `two_orgs` fixture created in Task 2 and reused by Tasks 3-8 — do not redefine it).
- `pytest -q` full suite stays green; `manage.py makemigrations --check --dry-run` stays clean (no model changes anywhere in this plan).
- Commit messages: Conventional Commits, scope `feat(institution-isolation): …` / `test(institution-isolation): …`, ending with the session's attribution trailer.

---

### Task 1: `get_scoped_course_or_404` shared helper

**Files:**
- Create: `apps/courses/org_scoping.py`
- Test: `tests/test_course_scoping_helper.py`

**Interfaces:**
- Produces: `get_scoped_course_or_404(user, slug) -> Course` (raises `Http404`) — Tasks 7-8 (`modules`, `lessons`) call this exact signature.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_course_scoping_helper.py
import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import Http404

from apps.accounts.models import Organization, User
from apps.courses.models import Course, CourseCategory
from apps.courses.org_scoping import get_scoped_course_or_404


@pytest.mark.django_db
class TestGetScopedCourseOr404:
    def _make_course(self, organization, instructor, slug):
        category = CourseCategory.objects.create(name='Helper Tests', slug=f'helper-tests-{slug}')
        return Course.objects.create(
            title='Helper Test Course', slug=slug, description='x',
            instructor=instructor, category=category, organization=organization,
            status='published', level='beginner',
        )

    def test_teacher_can_fetch_own_orgs_course(self):
        org_a = Organization.objects.create(name='Helper Org A', slug='helper-org-a')
        teacher_a = User.objects.create_user(
            email='helper.teacher.a@test', password='pw12345',
            first_name='Teacher', last_name='A', role='teacher', organization=org_a,
        )
        course = self._make_course(org_a, teacher_a, 'helper-course-a')
        result = get_scoped_course_or_404(teacher_a, 'helper-course-a')
        assert result.id == course.id

    def test_teacher_cannot_fetch_another_orgs_course(self):
        org_a = Organization.objects.create(name='Helper Org A2', slug='helper-org-a2')
        org_b = Organization.objects.create(name='Helper Org B2', slug='helper-org-b2')
        teacher_a = User.objects.create_user(
            email='helper.teacher.a2@test', password='pw12345',
            first_name='Teacher', last_name='A2', role='teacher', organization=org_a,
        )
        teacher_b = User.objects.create_user(
            email='helper.teacher.b2@test', password='pw12345',
            first_name='Teacher', last_name='B2', role='teacher', organization=org_b,
        )
        self._make_course(org_b, teacher_b, 'helper-course-b2')
        with pytest.raises(Http404):
            get_scoped_course_or_404(teacher_a, 'helper-course-b2')

    def test_global_course_is_fetchable_by_anyone(self):
        org_a = Organization.objects.create(name='Helper Org A3', slug='helper-org-a3')
        teacher_a = User.objects.create_user(
            email='helper.teacher.a3@test', password='pw12345',
            first_name='Teacher', last_name='A3', role='teacher', organization=org_a,
        )
        course = self._make_course(None, teacher_a, 'helper-course-global')
        result = get_scoped_course_or_404(AnonymousUser(), 'helper-course-global')
        assert result.id == course.id

    def test_admin_can_fetch_any_orgs_course(self):
        org_b = Organization.objects.create(name='Helper Org B4', slug='helper-org-b4')
        teacher_b = User.objects.create_user(
            email='helper.teacher.b4@test', password='pw12345',
            first_name='Teacher', last_name='B4', role='teacher', organization=org_b,
        )
        admin = User.objects.create_user(
            email='helper.admin4@test', password='pw12345',
            first_name='Admin', last_name='Four', role='admin',
        )
        course = self._make_course(org_b, teacher_b, 'helper-course-b4')
        result = get_scoped_course_or_404(admin, 'helper-course-b4')
        assert result.id == course.id
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_scoping_helper.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'apps.courses.org_scoping'`.

- [ ] **Step 3: Write the implementation**

```python
# apps/courses/org_scoping.py
"""Course-specific org-scoping helper for nested routes that resolve a course
by slug (modules, lessons). See
docs/superpowers/specs/2026-09-12-institution-isolation-phase2a-design.md.
"""
from django.shortcuts import get_object_or_404

from apps.accounts.org_scoping import scope_to_organization
from .models import Course


def get_scoped_course_or_404(user, slug):
    """Look up a Course by slug, 404ing if it's outside `user`'s organization
    scope. admin/superadmin see every course; global courses (organization is
    None) are visible to everyone, including anonymous requests."""
    qs = Course.objects.all()
    if not (user.is_authenticated and user.has_role_or_above('admin')):
        qs = scope_to_organization(qs, user)
    return get_object_or_404(qs, slug=slug)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_scoping_helper.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/courses/org_scoping.py tests/test_course_scoping_helper.py
git commit -m "feat(institution-isolation): add get_scoped_course_or_404 helper for nested course routes

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 2: `apps/schedule` — scope events, meetings, and assignment due dates

**Files:**
- Modify: `apps/schedule/views.py:1-14` (imports), `:16-68` (`_collect_feed`), `:71-91` (`CalendarEventViewSet`), `:102-131` (`ical_feed`)
- Create: `tests/test_institution_isolation_phase2.py`

**Interfaces:**
- Consumes: `scope_to_organization` (Task 1's plan sibling, already on `main` from Phase 1 — not this task's own dependency, just reused).
- Produces: `two_orgs` pytest fixture in `tests/test_institution_isolation_phase2.py` (`org_a`, `org_b`, `teacher_a`, `student_a`, `teacher_b`, `student_b`, `admin`, `category`, `course_a`, `course_b`, `global_course`) — Tasks 3-8 import/extend this same fixture, do not duplicate it.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_institution_isolation_phase2.py
from types import SimpleNamespace

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status

from apps.accounts.models import Organization, User
from apps.courses.models import Course, CourseCategory
from apps.schedule.models import CalendarEvent


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def two_orgs(db):
    org_a = Organization.objects.create(name='Phase2 Org A', slug='phase2-org-a')
    org_b = Organization.objects.create(name='Phase2 Org B', slug='phase2-org-b')
    teacher_a = User.objects.create_user(
        email='teacher.a@phase2.test', password='pw12345',
        first_name='Teacher', last_name='A', role='teacher', organization=org_a,
    )
    student_a = User.objects.create_user(
        email='student.a@phase2.test', password='pw12345',
        first_name='Student', last_name='A', role='student', organization=org_a,
    )
    teacher_b = User.objects.create_user(
        email='teacher.b@phase2.test', password='pw12345',
        first_name='Teacher', last_name='B', role='teacher', organization=org_b,
    )
    student_b = User.objects.create_user(
        email='student.b@phase2.test', password='pw12345',
        first_name='Student', last_name='B', role='student', organization=org_b,
    )
    admin = User.objects.create_user(
        email='admin@phase2.test', password='pw12345',
        first_name='Admin', last_name='Phase2', role='admin',
    )
    category = CourseCategory.objects.create(name='Phase2 Isolation Tests', slug='phase2-isolation-tests')
    course_a = Course.objects.create(
        title='Org A Course', slug='phase2-org-a-course', description='x',
        instructor=teacher_a, category=category, organization=org_a,
        status='published', level='beginner',
    )
    course_b = Course.objects.create(
        title='Org B Course', slug='phase2-org-b-course', description='x',
        instructor=teacher_b, category=category, organization=org_b,
        status='published', level='beginner',
    )
    global_course = Course.objects.create(
        title='Global Course', slug='phase2-global-course', description='x',
        instructor=teacher_a, category=category, organization=None,
        status='published', level='beginner',
    )
    return SimpleNamespace(
        org_a=org_a, org_b=org_b, teacher_a=teacher_a, student_a=student_a,
        teacher_b=teacher_b, student_b=student_b, admin=admin, category=category,
        course_a=course_a, course_b=course_b, global_course=global_course,
    )


class TestScheduleOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_event(self, api_client, two_orgs):
        event_b = CalendarEvent.objects.create(
            title='Org B Event', start=timezone.now(), course=two_orgs.course_b,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('calendar-event-list'))
        ids = [e['id'] for e in res.data['results']]
        assert str(event_b.id) not in ids

    def test_teacher_cannot_fetch_another_orgs_event_by_id(self, api_client, two_orgs):
        event_b = CalendarEvent.objects.create(
            title='Org B Event 2', start=timezone.now(), course=two_orgs.course_b,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('calendar-event-detail', kwargs={'pk': event_b.pk}))
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_global_event_visible_to_both_orgs(self, api_client, two_orgs):
        global_event = CalendarEvent.objects.create(
            title='Global Event', start=timezone.now(), course=two_orgs.global_course,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('calendar-event-list'))
        ids = [e['id'] for e in res.data['results']]
        assert str(global_event.id) in ids

    def test_admin_lists_every_orgs_events_unaffected(self, api_client, two_orgs):
        event_a = CalendarEvent.objects.create(
            title='Org A Event', start=timezone.now(), course=two_orgs.course_a,
        )
        event_b = CalendarEvent.objects.create(
            title='Org B Event 3', start=timezone.now(), course=two_orgs.course_b,
        )
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('calendar-event-list'))
        ids = [e['id'] for e in res.data['results']]
        assert str(event_a.id) in ids
        assert str(event_b.id) in ids

    def test_ical_feed_excludes_another_orgs_event(self, api_client, two_orgs):
        CalendarEvent.objects.create(
            title='Secret Org B Meeting', start=timezone.now(), course=two_orgs.course_b,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('calendar-ical'))
        assert res.status_code == status.HTTP_200_OK
        assert b'Secret Org B Meeting' not in res.content
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: `test_teacher_cannot_list_another_orgs_event`, `test_teacher_cannot_fetch_another_orgs_event_by_id`, and `test_ical_feed_excludes_another_orgs_event` FAIL (unscoped today). `test_global_event_visible_to_both_orgs` and `test_admin_lists_every_orgs_events_unaffected` already PASS against the unscoped code — expected, not a problem.

- [ ] **Step 3: Implement the fix**

In `apps/schedule/views.py`, add this import after the existing imports (after line 13's `from .serializers import CalendarEventSerializer`):

```python
from apps.accounts.org_scoping import scope_to_organization
```

Replace `_collect_feed` (currently lines 16-68) with:

```python
def _collect_feed(user, start=None, end=None, course=None):
    """Merge explicit events + scheduled meetings + assignment due dates."""
    items = []

    events = CalendarEvent.objects.all()
    if not (user.is_authenticated and user.has_role_or_above('admin')):
        events = scope_to_organization(events, user, org_field='course__organization')
    if course:
        events = events.filter(course_id=course)
    if start:
        events = events.filter(start__gte=start)
    if end:
        events = events.filter(start__lte=end)
    for e in events.select_related('course'):
        items.append({
            'id': str(e.id), 'title': e.title, 'type': e.event_type,
            'start': e.start, 'end': e.end,
            'course_title': e.course.title if e.course_id else None,
            'url': e.url or None,
        })

    from apps.meetings.models import Meeting
    meetings = Meeting.objects.filter(scheduled_at__isnull=False, is_active=True)
    if not (user.is_authenticated and user.has_role_or_above('admin')):
        meetings = scope_to_organization(meetings, user, org_field='course__organization')
    if course:
        meetings = meetings.filter(course_id=course)
    if start:
        meetings = meetings.filter(scheduled_at__gte=start)
    if end:
        meetings = meetings.filter(scheduled_at__lte=end)
    for m in meetings.select_related('course'):
        items.append({
            'id': f'meeting-{m.id}', 'title': m.title, 'type': 'meeting',
            'start': m.scheduled_at, 'end': None,
            'course_title': m.course.title if m.course_id else None,
            'url': '/conference/',
        })

    from apps.assignments.models import Assignment
    assignments = Assignment.objects.all()
    if not (user.is_authenticated and user.has_role_or_above('admin')):
        assignments = scope_to_organization(assignments, user, org_field='course__organization')
    if course:
        assignments = assignments.filter(course_id=course)
    if start:
        assignments = assignments.filter(due_date__gte=start)
    if end:
        assignments = assignments.filter(due_date__lte=end)
    for a in assignments.select_related('course'):
        items.append({
            'id': f'assignment-{a.id}', 'title': f'Due: {a.title}', 'type': 'assignment',
            'start': a.due_date, 'end': None,
            'course_title': a.course.title if a.course_id else None,
            'url': None,
        })

    items.sort(key=lambda x: x['start'])
    return items
```

Replace `CalendarEventViewSet.get_queryset` (currently lines 75-80) with:

```python
    def get_queryset(self):
        qs = CalendarEvent.objects.all()
        user = self.request.user
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            qs = scope_to_organization(qs, user, org_field='course__organization')
        course = self.request.query_params.get('course')
        if course:
            qs = qs.filter(course_id=course)
        return qs
```

Update the `feed` action (currently lines 85-91) to pass `request.user`:

```python
    @action(detail=False, methods=['get'])
    def feed(self, request):
        """Unified feed: events + meetings + assignment deadlines in a date range."""
        start = parse_datetime(request.query_params.get('start', '') or '')
        end = parse_datetime(request.query_params.get('end', '') or '')
        course = request.query_params.get('course')
        return Response(_collect_feed(request.user, start=start, end=end, course=course))
```

Update `ical_feed` (currently lines 102-131) to pass `request.user` — change only this one line (the `for item in _collect_feed():` call, currently line 113):

```python
    for item in _collect_feed(request.user):
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: 5 passed.

- [ ] **Step 5: Run the existing schedule suite to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest apps/schedule/tests.py -v`
Expected: all pass, same count as before this task.

- [ ] **Step 6: Commit**

```bash
git add apps/schedule/views.py tests/test_institution_isolation_phase2.py
git commit -m "feat(institution-isolation): scope schedule events/meetings/assignments to organization

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 3: `apps/attendance` — scope sessions, fix `records`' missing manager check

**Files:**
- Modify: `apps/attendance/views.py:1-11` (imports unaffected — no new import needed, `_is_manager` already local), `:27-32` (`get_queryset`), `:84-88` (`records`)
- Modify: `tests/test_institution_isolation_phase2.py` (append)

**Interfaces:**
- Consumes: `two_orgs` fixture (Task 2, same file — do not redefine it).

- [ ] **Step 1: Write the failing tests**

Add this import near the top of `tests/test_institution_isolation_phase2.py` (alongside the existing ones):

```python
from apps.attendance.models import AttendanceSession
```

```python
class TestAttendanceOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_session(self, api_client, two_orgs):
        session_b = AttendanceSession.objects.create(
            title='Org B Session', course=two_orgs.course_b, created_by=two_orgs.teacher_b,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('attendance-session-list'))
        ids = [s['id'] for s in res.data['results']]
        assert str(session_b.id) not in ids

    def test_teacher_cannot_fetch_another_orgs_session_by_id(self, api_client, two_orgs):
        session_b = AttendanceSession.objects.create(
            title='Org B Session 2', course=two_orgs.course_b, created_by=two_orgs.teacher_b,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('attendance-session-detail', kwargs={'pk': session_b.pk}))
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_global_session_visible_to_both_orgs(self, api_client, two_orgs):
        global_session = AttendanceSession.objects.create(
            title='Global Session', course=two_orgs.global_course, created_by=two_orgs.teacher_a,
        )
        api_client.force_authenticate(user=two_orgs.teacher_b)
        res = api_client.get(reverse('attendance-session-list'))
        ids = [s['id'] for s in res.data['results']]
        assert str(global_session.id) in ids

    def test_admin_lists_every_orgs_sessions_unaffected(self, api_client, two_orgs):
        session_a = AttendanceSession.objects.create(
            title='Org A Session', course=two_orgs.course_a, created_by=two_orgs.teacher_a,
        )
        session_b = AttendanceSession.objects.create(
            title='Org B Session 3', course=two_orgs.course_b, created_by=two_orgs.teacher_b,
        )
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('attendance-session-list'))
        ids = [s['id'] for s in res.data['results']]
        assert str(session_a.id) in ids
        assert str(session_b.id) in ids

    def test_records_denies_a_non_manager_non_owner(self, api_client, two_orgs):
        session_a = AttendanceSession.objects.create(
            title='Org A Session 2', course=two_orgs.course_a, created_by=two_orgs.teacher_a,
        )
        api_client.force_authenticate(user=two_orgs.student_a)
        res = api_client.get(reverse('attendance-session-records', kwargs={'pk': session_a.pk}))
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_records_allows_the_session_owner(self, api_client, two_orgs):
        session_a = AttendanceSession.objects.create(
            title='Org A Session 3', course=two_orgs.course_a, created_by=two_orgs.teacher_a,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('attendance-session-records', kwargs={'pk': session_a.pk}))
        assert res.status_code == status.HTTP_200_OK
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: `test_teacher_cannot_list_another_orgs_session`, `test_teacher_cannot_fetch_another_orgs_session_by_id`, and `test_records_denies_a_non_manager_non_owner` FAIL. The other three (global-visible, admin-unaffected, records-allows-owner) already PASS against the current code — expected.

- [ ] **Step 3: Implement the fix**

In `apps/attendance/views.py`, add this import after the existing imports (after line 10's `from .serializers import ...`):

```python
from apps.accounts.org_scoping import scope_to_organization
```

Replace `get_queryset` (currently lines 27-32) with:

```python
    def get_queryset(self):
        qs = AttendanceSession.objects.all()
        user = self.request.user
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            qs = scope_to_organization(qs, user, org_field='course__organization')
        course = self.request.query_params.get('course')
        if course:
            qs = qs.filter(course_id=course)
        return qs
```

Replace `records` (currently lines 84-88) with:

```python
    @action(detail=True, methods=['get'])
    def records(self, request, pk=None):
        session = self.get_object()
        if not _is_manager(session, request.user):
            return Response({'error': 'Only the session owner or staff can view attendance records.'},
                            status=status.HTTP_403_FORBIDDEN)
        qs = session.records.select_related('student')
        return Response(AttendanceRecordSerializer(qs, many=True).data)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: 11 passed (5 from Task 2 + 6 from this task).

- [ ] **Step 5: Run the existing attendance suite to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest apps/attendance/tests.py -v`
Expected: all pass, same count as before this task.

- [ ] **Step 6: Commit**

```bash
git add apps/attendance/views.py tests/test_institution_isolation_phase2.py
git commit -m "feat(institution-isolation): scope attendance sessions to organization; require manager check on records

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 4: `apps/polls` — scope poll listing/detail

**Files:**
- Modify: `apps/polls/views.py:1-8` (imports), `:15-20` (`get_queryset`)
- Modify: `tests/test_institution_isolation_phase2.py` (append)

**Interfaces:**
- Consumes: `two_orgs` fixture (Task 2, same file).

- [ ] **Step 1: Write the failing tests**

Add this import near the top of `tests/test_institution_isolation_phase2.py`:

```python
from apps.polls.models import Poll
```

```python
class TestPollOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_poll(self, api_client, two_orgs):
        poll_b = Poll.objects.create(
            question='Org B Poll?', course=two_orgs.course_b, created_by=two_orgs.teacher_b,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('poll-list'))
        ids = [p['id'] for p in res.data['results']]
        assert str(poll_b.id) not in ids

    def test_teacher_cannot_fetch_another_orgs_poll_by_id(self, api_client, two_orgs):
        poll_b = Poll.objects.create(
            question='Org B Poll 2?', course=two_orgs.course_b, created_by=two_orgs.teacher_b,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('poll-detail', kwargs={'pk': poll_b.pk}))
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_global_poll_visible_to_both_orgs(self, api_client, two_orgs):
        global_poll = Poll.objects.create(
            question='Global Poll?', course=two_orgs.global_course, created_by=two_orgs.teacher_a,
        )
        api_client.force_authenticate(user=two_orgs.teacher_b)
        res = api_client.get(reverse('poll-list'))
        ids = [p['id'] for p in res.data['results']]
        assert str(global_poll.id) in ids

    def test_admin_lists_every_orgs_polls_unaffected(self, api_client, two_orgs):
        poll_a = Poll.objects.create(
            question='Org A Poll?', course=two_orgs.course_a, created_by=two_orgs.teacher_a,
        )
        poll_b = Poll.objects.create(
            question='Org B Poll 3?', course=two_orgs.course_b, created_by=two_orgs.teacher_b,
        )
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('poll-list'))
        ids = [p['id'] for p in res.data['results']]
        assert str(poll_a.id) in ids
        assert str(poll_b.id) in ids
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: `test_teacher_cannot_list_another_orgs_poll` and `test_teacher_cannot_fetch_another_orgs_poll_by_id` FAIL. The other two already PASS — expected.

- [ ] **Step 3: Implement the fix**

In `apps/polls/views.py`, add this import after the existing imports (after line 7's `from .serializers import PollSerializer`):

```python
from apps.accounts.org_scoping import scope_to_organization
```

Replace `get_queryset` (currently lines 15-20) with:

```python
    def get_queryset(self):
        qs = Poll.objects.prefetch_related('options', 'votes')
        user = self.request.user
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            qs = scope_to_organization(qs, user, org_field='course__organization')
        course = self.request.query_params.get('course')
        if course:
            qs = qs.filter(course_id=course)
        return qs
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: 15 passed (11 from Tasks 2-3 + 4 from this task).

- [ ] **Step 5: Run the existing polls suite to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest apps/polls/tests.py -v`
Expected: all pass, same count as before this task.

- [ ] **Step 6: Commit**

```bash
git add apps/polls/views.py tests/test_institution_isolation_phase2.py
git commit -m "feat(institution-isolation): scope poll listing/detail to organization

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 5: `apps/assignments` — scope assignment listing/detail

**Files:**
- Modify: `apps/assignments/views.py` (imports), `:39-44` (`AssignmentViewSet.get_queryset`)
- Modify: `tests/test_institution_isolation_phase2.py` (append)

**Interfaces:**
- Consumes: `two_orgs` fixture (Task 2, same file).

- [ ] **Step 1: Write the failing tests**

Add this import near the top of `tests/test_institution_isolation_phase2.py`:

```python
from apps.assignments.models import Assignment
```

```python
class TestAssignmentOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_assignment(self, api_client, two_orgs):
        assignment_b = Assignment.objects.create(
            title='Org B Assignment', description='x', course=two_orgs.course_b,
            is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('assignment-list'))
        ids = [a['id'] for a in res.data['results']]
        assert str(assignment_b.id) not in ids

    def test_teacher_cannot_fetch_another_orgs_assignment_by_id(self, api_client, two_orgs):
        assignment_b = Assignment.objects.create(
            title='Org B Assignment 2', description='x', course=two_orgs.course_b,
            is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('assignment-detail', kwargs={'pk': assignment_b.pk}))
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_global_assignment_visible_to_both_orgs(self, api_client, two_orgs):
        global_assignment = Assignment.objects.create(
            title='Global Assignment', description='x', course=two_orgs.global_course,
            is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_b)
        res = api_client.get(reverse('assignment-list'))
        ids = [a['id'] for a in res.data['results']]
        assert str(global_assignment.id) in ids

    def test_admin_lists_every_orgs_assignments_unaffected(self, api_client, two_orgs):
        assignment_a = Assignment.objects.create(
            title='Org A Assignment', description='x', course=two_orgs.course_a,
            is_published=True,
        )
        assignment_b = Assignment.objects.create(
            title='Org B Assignment 3', description='x', course=two_orgs.course_b,
            is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('assignment-list'))
        ids = [a['id'] for a in res.data['results']]
        assert str(assignment_a.id) in ids
        assert str(assignment_b.id) in ids
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: `test_teacher_cannot_list_another_orgs_assignment` and `test_teacher_cannot_fetch_another_orgs_assignment_by_id` FAIL. The other two already PASS — expected.

- [ ] **Step 3: Implement the fix**

In `apps/assignments/views.py`, add this import alongside the existing imports at the top of the file:

```python
from apps.accounts.org_scoping import scope_to_organization
```

Replace `AssignmentViewSet.get_queryset` (currently lines 39-44) with:

```python
    def get_queryset(self):
        queryset = Assignment.objects.filter(is_active=True)
        user = self.request.user
        if not user.is_authenticated or not user.has_role_or_above('teacher'):
            queryset = queryset.filter(is_published=True)
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            queryset = scope_to_organization(queryset, user, org_field='course__organization')
        return queryset
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: 19 passed (15 from Tasks 2-4 + 4 from this task).

- [ ] **Step 5: Run the existing assignments-adjacent suites to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v` (courses/certificates tests import `Assignment` indirectly via eligibility checks in some fixtures — confirm nothing there breaks) and `venv/Scripts/python.exe -m pytest -k assignment -v` (repo-wide, catches any other assignment-related test).
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add apps/assignments/views.py tests/test_institution_isolation_phase2.py
git commit -m "feat(institution-isolation): scope assignment listing/detail to organization

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 6: `apps/quizzes` — scope `QuizViewSet` listing/detail

**Files:**
- Modify: `apps/quizzes/views.py` (imports), `:48-53` (`QuizViewSet.get_queryset`)
- Modify: `tests/test_institution_isolation_phase2.py` (append)

**Interfaces:**
- Consumes: `two_orgs` fixture (Task 2, same file).

- [ ] **Step 1: Write the failing tests**

Add this import near the top of `tests/test_institution_isolation_phase2.py`:

```python
from apps.quizzes.models import Quiz
```

```python
class TestQuizOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_quiz(self, api_client, two_orgs):
        quiz_b = Quiz.objects.create(
            title='Org B Quiz', course=two_orgs.course_b, is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('quiz-list'))
        ids = [q['id'] for q in res.data['results']]
        assert str(quiz_b.id) not in ids

    def test_teacher_cannot_fetch_another_orgs_quiz_by_id(self, api_client, two_orgs):
        quiz_b = Quiz.objects.create(
            title='Org B Quiz 2', course=two_orgs.course_b, is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('quiz-detail', kwargs={'pk': quiz_b.pk}))
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_global_quiz_visible_to_both_orgs(self, api_client, two_orgs):
        global_quiz = Quiz.objects.create(
            title='Global Quiz', course=two_orgs.global_course, is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_b)
        res = api_client.get(reverse('quiz-list'))
        ids = [q['id'] for q in res.data['results']]
        assert str(global_quiz.id) in ids

    def test_admin_lists_every_orgs_quizzes_unaffected(self, api_client, two_orgs):
        quiz_a = Quiz.objects.create(
            title='Org A Quiz', course=two_orgs.course_a, is_published=True,
        )
        quiz_b = Quiz.objects.create(
            title='Org B Quiz 3', course=two_orgs.course_b, is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('quiz-list'))
        ids = [q['id'] for q in res.data['results']]
        assert str(quiz_a.id) in ids
        assert str(quiz_b.id) in ids
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: `test_teacher_cannot_list_another_orgs_quiz` and `test_teacher_cannot_fetch_another_orgs_quiz_by_id` FAIL. The other two already PASS — expected.

- [ ] **Step 3: Implement the fix**

In `apps/quizzes/views.py`, add this import alongside the existing imports at the top of the file:

```python
from apps.accounts.org_scoping import scope_to_organization
```

Replace `QuizViewSet.get_queryset` (currently lines 48-53) with:

```python
    def get_queryset(self):
        queryset = Quiz.objects.filter(is_active=True)
        user = self.request.user
        if not user.is_authenticated or not user.has_role_or_above('teacher'):
            queryset = queryset.filter(is_published=True)
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            queryset = scope_to_organization(queryset, user, org_field='course__organization')
        return queryset
```

Do NOT touch `QuestionViewSet.get_queryset` (lines 155-157) or `QuizAttemptViewSet.get_queryset` (lines 177-186) — both are out of scope for this task (the former is a Phase 2b item, the latter is already correctly scoped).

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: 23 passed (19 from Tasks 2-5 + 4 from this task).

- [ ] **Step 5: Run any existing quiz-related tests to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest -k quiz -v`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add apps/quizzes/views.py tests/test_institution_isolation_phase2.py
git commit -m "feat(institution-isolation): scope QuizViewSet listing/detail to organization

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 7: `apps/modules` — swap raw Course lookup for the scoped helper

**Files:**
- Modify: `apps/modules/views.py:1-14` (imports), `:33-36` (`get_queryset`)
- Modify: `tests/test_institution_isolation_phase2.py` (append)

**Interfaces:**
- Consumes: `get_scoped_course_or_404` (Task 1); `two_orgs` fixture (Task 2, same file).

- [ ] **Step 1: Write the failing tests**

Add this import near the top of `tests/test_institution_isolation_phase2.py`:

```python
from apps.modules.models import Module
```

```python
class TestModuleOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_modules(self, api_client, two_orgs):
        module_b = Module.objects.create(
            course=two_orgs.course_b, title='Org B Module', slug='org-b-module',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('course-module-list', kwargs={'course_slug': two_orgs.course_b.slug}))
        assert res.status_code == status.HTTP_404_NOT_FOUND
        assert module_b.id  # sanity: the module really was created

    def test_teacher_can_list_own_orgs_modules(self, api_client, two_orgs):
        module_a = Module.objects.create(
            course=two_orgs.course_a, title='Org A Module', slug='org-a-module',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('course-module-list', kwargs={'course_slug': two_orgs.course_a.slug}))
        assert res.status_code == status.HTTP_200_OK
        ids = [m['id'] for m in res.data['results']] if isinstance(res.data, dict) and 'results' in res.data else [m['id'] for m in res.data]
        assert str(module_a.id) in ids

    def test_teacher_can_list_global_courses_modules(self, api_client, two_orgs):
        module_global = Module.objects.create(
            course=two_orgs.global_course, title='Global Module', slug='global-module',
        )
        api_client.force_authenticate(user=two_orgs.teacher_b)
        res = api_client.get(reverse('course-module-list', kwargs={'course_slug': two_orgs.global_course.slug}))
        assert res.status_code == status.HTTP_200_OK
        ids = [m['id'] for m in res.data['results']] if isinstance(res.data, dict) and 'results' in res.data else [m['id'] for m in res.data]
        assert str(module_global.id) in ids

    def test_admin_can_list_any_orgs_modules(self, api_client, two_orgs):
        module_b = Module.objects.create(
            course=two_orgs.course_b, title='Org B Module 2', slug='org-b-module-2',
        )
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('course-module-list', kwargs={'course_slug': two_orgs.course_b.slug}))
        assert res.status_code == status.HTTP_200_OK
        ids = [m['id'] for m in res.data['results']] if isinstance(res.data, dict) and 'results' in res.data else [m['id'] for m in res.data]
        assert str(module_b.id) in ids
```

Note: `ModuleViewSet` is wired via a manual `.as_view({'get': 'list', ...})` in `config/api_router.py`, not a DRF router — its list response may or may not carry the standard pagination envelope. The tests above handle both shapes defensively (`isinstance(res.data, dict) and 'results' in res.data`); do not remove this defensiveness when implementing, and do not assume one shape without checking the actual response in Step 2's failing-test run output.

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: `test_teacher_cannot_list_another_orgs_modules` FAILS (today it returns 200 with org B's modules, not 404). The other three should already PASS. Note the actual response shape from this run (whether `res.data` is a plain list or a paginated dict) — it should match what the test's defensive check already handles, but confirm before moving on.

- [ ] **Step 3: Implement the fix**

In `apps/modules/views.py`, replace the import block (currently lines 1-14) — add one import and remove the now-unused `get_object_or_404`/`Course` imports if nothing else in the file uses them (check `perform_create`, `check_course_manager`, and any other method in this file before removing either import — `perform_create` at line 44 still calls `get_object_or_404(Course, slug=...)` directly and must keep working exactly as today, since that lookup is intentionally unscoped-but-ownership-checked per this plan's spec §4; do not change `perform_create`). Add this import instead of removing anything:

```python
from apps.courses.org_scoping import get_scoped_course_or_404
```

Replace `get_queryset` (currently lines 33-36) with:

```python
    def get_queryset(self):
        course_slug = self.kwargs.get('course_slug')
        course = get_scoped_course_or_404(self.request.user, course_slug)
        qs = Module.objects.filter(course=course, is_active=True)
        user = self.request.user
        if not user.is_authenticated or not user.has_role_or_above('teacher'):
            qs = qs.filter(course__status='published')
        return qs
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: 27 passed (23 from Tasks 2-6 + 4 from this task).

- [ ] **Step 5: Run any existing module-related tests to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest -k module -v`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add apps/modules/views.py tests/test_institution_isolation_phase2.py
git commit -m "feat(institution-isolation): scope ModuleViewSet to organization via the shared course helper

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 8: `apps/lessons` — swap raw Course lookup for the scoped helper (`LessonViewSet` only)

**Files:**
- Modify: `apps/lessons/views.py:1-27` (imports), `:47-56` (`LessonViewSet.get_queryset`)
- Modify: `tests/test_institution_isolation_phase2.py` (append)

**Interfaces:**
- Consumes: `get_scoped_course_or_404` (Task 1); `two_orgs` fixture (Task 2, same file).

- [ ] **Step 1: Write the failing tests**

Add these imports near the top of `tests/test_institution_isolation_phase2.py`:

```python
from apps.lessons.models import Lesson
from apps.modules.models import Module
```

(If `Module` is already imported from Task 7, do not duplicate the import line — add only `Lesson`.)

```python
class TestLessonOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_lessons(self, api_client, two_orgs):
        module_b = Module.objects.create(
            course=two_orgs.course_b, title='Lessons Org B Module', slug='lessons-org-b-module',
        )
        lesson_b = Lesson.objects.create(
            module=module_b, title='Org B Lesson', is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('course-lesson-list', kwargs={
            'course_slug': two_orgs.course_b.slug, 'module_id': module_b.id,
        }))
        assert res.status_code == status.HTTP_404_NOT_FOUND
        assert lesson_b.id  # sanity: the lesson really was created

    def test_teacher_can_list_own_orgs_lessons(self, api_client, two_orgs):
        module_a = Module.objects.create(
            course=two_orgs.course_a, title='Lessons Org A Module', slug='lessons-org-a-module',
        )
        lesson_a = Lesson.objects.create(
            module=module_a, title='Org A Lesson', is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('course-lesson-list', kwargs={
            'course_slug': two_orgs.course_a.slug, 'module_id': module_a.id,
        }))
        assert res.status_code == status.HTTP_200_OK
        ids = [l['id'] for l in res.data['results']] if isinstance(res.data, dict) and 'results' in res.data else [l['id'] for l in res.data]
        assert str(lesson_a.id) in ids

    def test_teacher_can_list_global_courses_lessons(self, api_client, two_orgs):
        module_global = Module.objects.create(
            course=two_orgs.global_course, title='Lessons Global Module', slug='lessons-global-module',
        )
        lesson_global = Lesson.objects.create(
            module=module_global, title='Global Lesson', is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.teacher_b)
        res = api_client.get(reverse('course-lesson-list', kwargs={
            'course_slug': two_orgs.global_course.slug, 'module_id': module_global.id,
        }))
        assert res.status_code == status.HTTP_200_OK
        ids = [l['id'] for l in res.data['results']] if isinstance(res.data, dict) and 'results' in res.data else [l['id'] for l in res.data]
        assert str(lesson_global.id) in ids

    def test_admin_can_list_any_orgs_lessons(self, api_client, two_orgs):
        module_b = Module.objects.create(
            course=two_orgs.course_b, title='Lessons Org B Module 2', slug='lessons-org-b-module-2',
        )
        lesson_b = Lesson.objects.create(
            module=module_b, title='Org B Lesson 2', is_published=True,
        )
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('course-lesson-list', kwargs={
            'course_slug': two_orgs.course_b.slug, 'module_id': module_b.id,
        }))
        assert res.status_code == status.HTTP_200_OK
        ids = [l['id'] for l in res.data['results']] if isinstance(res.data, dict) and 'results' in res.data else [l['id'] for l in res.data]
        assert str(lesson_b.id) in ids
```

(Same response-shape defensiveness note as Task 7 applies here.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: `test_teacher_cannot_list_another_orgs_lessons` FAILS (today returns 200 with org B's lessons). The other three should already PASS.

- [ ] **Step 3: Implement the fix**

In `apps/lessons/views.py`, add this import alongside the existing imports (after line 26's `from apps.modules.views import check_course_manager`):

```python
from apps.courses.org_scoping import get_scoped_course_or_404
```

Replace `LessonViewSet.get_queryset` (currently lines 47-56) with:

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

(`get_object_or_404` and `Module` remain imported and used exactly as before — only the `Course` lookup line changes. Do not remove the `from django.shortcuts import get_object_or_404` or `from apps.modules.models import Module` imports; both are still used by this method and by `perform_create`, which is unchanged by this task.)

Do NOT touch `FlatLessonViewSet` (lines 174-179) or `LessonDiscussionViewSet.get_queryset` (lines 458-467) — both are Phase 2b items, out of scope here.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation_phase2.py -v`
Expected: 31 passed (27 from Tasks 2-7 + 4 from this task).

- [ ] **Step 5: Run any existing lesson-related tests to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest -k lesson -v`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/views.py tests/test_institution_isolation_phase2.py
git commit -m "feat(institution-isolation): scope LessonViewSet to organization via the shared course helper

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 9: Final verification pass

**Files:** none (verification only, no commit).

- [ ] **Step 1: Full test suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: all pass except the already-confirmed pre-existing/unrelated `test_content_variants` flake (tracked across the two prior slices' ledgers — confirm via `git log` that none of this plan's commits touch `apps/lessons/tests` or `test_content_variants.py` — this plan touches `apps/lessons/views.py` only, not its test infrastructure or `apps/lessons/models.py`).

- [ ] **Step 2: Migrations check**

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: exits 0, "No changes detected" (this plan makes no model changes).

- [ ] **Step 3: Isolated re-run of the new test files**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_scoping_helper.py tests/test_institution_isolation_phase2.py -v`
Expected: 4 + 31 = 35 passed.

- [ ] **Step 4: `git log` sanity check**

Run: `git log --oneline feat/institution-data-isolation-phase2a -10`
Expected: one commit per task above (8 task commits + the spec-doc commit already on the branch = 9 total), all carrying the attribution trailer, none touching files outside `apps/courses/org_scoping.py`, `apps/schedule/views.py`, `apps/attendance/views.py`, `apps/polls/views.py`, `apps/assignments/views.py`, `apps/quizzes/views.py`, `apps/modules/views.py`, `apps/lessons/views.py`, `tests/test_course_scoping_helper.py`, `tests/test_institution_isolation_phase2.py`, and this plan/spec doc.

No commit in this step — it's the final gate before the whole-branch review.
