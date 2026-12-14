# Student Dashboard Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Fix the student dashboard's progress-calculation bug, add access-expiry
infrastructure, and replace the 6 parallel client fetches on `/dashboard/` with one
aggregate endpoint that drives a real Continue Learning / My Courses UI with correct
Begin/Resume/View routing.

**Architecture:** Django/DRF backend changes in `apps/courses` (a model bug fix, one new
nullable field + property, one new service function, one new `@action` on the existing
`EnrollmentViewSet`), plus a template/Alpine.js frontend change in `templates/dashboard/`
that calls the new endpoint instead of the old fetches. No new apps, no new models, no
new JS dependency.

**Tech Stack:** Django 5, Django REST Framework, pytest-django, Alpine.js 3, Tailwind
(compiled, committed CSS — no new utility classes expected).

**Spec:** `docs/superpowers/specs/2026-09-19-student-dashboard-foundation-design.md`

## Global Constraints

- Every new query must be scoped to `request.user` (reuse `EnrollmentViewSet.get_queryset()`
  — never write a new unscoped queryset).
- No N+1 relative to the number of *lessons* in a course: `resolve_next_lesson()` must
  compile to one query (the `completed_ids` queryset is passed into `.exclude(id__in=...)`
  unevaluated, as a subquery — never call `list()`/`len()`/iterate it separately first).
- Each dashboard "card" (one per enrollment) costs a small, fixed number of queries — never
  compute the same card twice (an enrollment with progress > 0 appears in both
  `continue_learning` and `my_courses`; build the card list once, then derive both from it).
- No new JS dependency, no new CDN, no Tailwind CDN.
- New/changed user-facing strings wrapped in `{% trans %}` (Django templates) or added as
  keys to the existing `dash-student-i18n` `{% i18n_script %}` block (JS-side).
- Run `venv/Scripts/python.exe manage.py makemigrations --check --dry-run` before calling
  any task involving a model change done — it's a CI gate.
- Windows dev environment: use `venv/Scripts/python.exe` for every Python command below
  (not bare `python`).

---

## Task 1: Fix `Enrollment.update_progress()` — exclude inactive lessons

**Files:**
- Modify: `apps/courses/models.py:296-318`
- Test: Create `tests/test_dashboard_student.py`

**Interfaces:**
- Produces: `Enrollment.update_progress()` (existing method, behavior fixed — no
  signature change). Later tasks reuse `Enrollment`, `Course`, `CourseCategory` fixtures
  defined in this task's test file.

- [x] **Step 1: Write the failing test**

Create `tests/test_dashboard_student.py`:

```python
"""Student dashboard foundation: progress fix, access state, next-lesson
resolution, and the /api/v1/enrollments/student_summary/ aggregate endpoint."""
import pytest
from datetime import timedelta
from django.utils import timezone
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.courses.models import Course, Enrollment
from apps.modules.models import Module
from apps.lessons.models import Lesson
from apps.progress.models import LessonProgress

pytestmark = pytest.mark.django_db


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.fixture
def teacher():
    return User.objects.create_user(email='dash-teacher@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def student():
    return User.objects.create_user(email='dash-student@passmark.online', password='pw12345!', role='student')


@pytest.fixture
def course(teacher):
    return Course.objects.create(
        title='Dash Course', slug='dash-course', description='d',
        instructor=teacher, status='published', level='beginner',
    )


def make_course(teacher, n):
    return Course.objects.create(
        title=f'Dash Course {n}', slug=f'dash-course-{n}', description='d',
        instructor=teacher, status='published', level='beginner',
    )


class TestUpdateProgressExcludesInactiveLessons:
    def test_update_progress_excludes_inactive_lessons(self, student, course):
        module = Module.objects.create(course=course, title='M1', order=1)
        l1 = Lesson.objects.create(module=module, title='L1', content_type='text',
                                    order=1, is_active=True, is_published=True)
        l2 = Lesson.objects.create(module=module, title='L2', content_type='text',
                                    order=2, is_active=True, is_published=True)
        # Archived lesson must not count toward total_lessons or completed_lessons.
        Lesson.objects.create(module=module, title='L3 (archived)', content_type='text',
                               order=3, is_active=False, is_published=True)

        LessonProgress.objects.create(student=student, lesson=l1, is_completed=True,
                                       completion_percentage=100)
        LessonProgress.objects.create(student=student, lesson=l2, is_completed=True,
                                       completion_percentage=100)

        enrollment = Enrollment.objects.create(student=student, course=course, status='active')
        enrollment.update_progress()

        assert enrollment.total_lessons == 2
        assert enrollment.completed_lessons == 2
        assert float(enrollment.progress_percentage) == 100.0
        assert enrollment.status == Enrollment.STATUS_COMPLETED
```

- [x] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: FAIL — `total_lessons == 3` (or `progress_percentage == 66.67`), not the
asserted `2` / `100.0`, because the archived lesson is currently counted.

- [x] **Step 3: Fix `update_progress()`**

In `apps/courses/models.py`, replace lines 296-318:

```python
    def update_progress(self):
        """Recalculate and update progress."""
        from apps.progress.models import LessonProgress
        from apps.lessons.models import Lesson

        self.total_lessons = Lesson.objects.filter(
            module__course=self.course, is_active=True
        ).count()
        self.completed_lessons = LessonProgress.objects.filter(
            student=self.student,
            lesson__module__course=self.course,
            lesson__is_active=True,
            is_completed=True
        ).count()

        if self.total_lessons > 0:
            self.progress_percentage = round(
                (self.completed_lessons / self.total_lessons) * 100, 2
            )

        if self.progress_percentage >= 100:
            self.status = self.STATUS_COMPLETED
            self.completed_at = timezone.now()

        self.last_accessed_at = timezone.now()
        self.save()
```

(Only the two `.filter(...)` calls changed — added `is_active=True` on the `Lesson`
query and `lesson__is_active=True` on the `LessonProgress` query.)

- [x] **Step 4: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: PASS

- [x] **Step 5: Commit**

```bash
git add apps/courses/models.py tests/test_dashboard_student.py
git commit -m "$(cat <<'EOF'
fix(courses): exclude inactive lessons from Enrollment.update_progress()

total_lessons/completed_lessons previously counted archived lessons,
disagreeing with CourseProgressSummary.recalculate() and certificate
eligibility, both of which already filter is_active=True.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
EOF
)"
```

---

## Task 2: `Enrollment.access_expires_at` + `access_state`

**Files:**
- Modify: `apps/courses/models.py` (imports, `Enrollment` class body)
- Test: `tests/test_dashboard_student.py`
- Create: a new migration under `apps/courses/migrations/` (auto-generated, not
  hand-written)

**Interfaces:**
- Consumes: `Enrollment` from Task 1 (unchanged signature, method body already fixed).
- Produces: `Enrollment.access_expires_at` (nullable `DateTimeField`),
  `Enrollment.access_state` (property, returns one of `Enrollment.STATE_ACTIVE`,
  `Enrollment.STATE_EXPIRING_SOON`, `Enrollment.STATE_EXPIRED` — string values `'active'`,
  `'expiring_soon'`, `'expired'`). Later tasks read `e.access_state` and
  `e.access_expires_at`.

- [x] **Step 1: Write the failing tests**

Append to `tests/test_dashboard_student.py`:

```python
class TestAccessState:
    def test_access_state_active_when_no_expiry(self, student, course):
        e = Enrollment.objects.create(student=student, course=course, status='active')
        assert e.access_state == Enrollment.STATE_ACTIVE

    def test_access_state_expiring_soon_and_expired(self, student, teacher, course):
        soon = Enrollment.objects.create(
            student=student, course=course, status='active',
            access_expires_at=timezone.now() + timedelta(days=3),
        )
        assert soon.access_state == Enrollment.STATE_EXPIRING_SOON

        course2 = make_course(teacher, 2)
        expired = Enrollment.objects.create(
            student=student, course=course2, status='active',
            access_expires_at=timezone.now() - timedelta(days=3),
        )
        assert expired.access_state == Enrollment.STATE_EXPIRED
```

- [x] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: FAIL with `TypeError: 'access_expires_at' is an invalid keyword argument for
this function` (the field doesn't exist yet).

- [x] **Step 3: Add the field, property, and constants**

In `apps/courses/models.py`, add the import at the top of the file (after the existing
`import uuid` line):

```python
import uuid
from datetime import timedelta
```

In the `Enrollment` class, add new state constants right after the existing
`STATUS_CHOICES` list (after line 253, before the `id = models.UUIDField(...)` line):

```python
    STATE_ACTIVE = 'active'
    STATE_EXPIRING_SOON = 'expiring_soon'
    STATE_EXPIRED = 'expired'
```

Add the new field in the "Certificate" block, right after `certificate_issued_at`
(after line 281):

```python
    certificate_issued = models.BooleanField(default=False)
    certificate_issued_at = models.DateTimeField(null=True, blank=True)

    # Access (nullable — nothing sets this until a billing system exists; a
    # course with no expiry set is always 'active').
    access_expires_at = models.DateTimeField(null=True, blank=True)
```

Add the property right after `update_progress()` (after the method added in Task 1,
before `class CourseReview`):

```python
    @property
    def access_state(self):
        """'active' | 'expiring_soon' | 'expired'. Free courses and any course
        with no expiry set (the only case that exists until a billing system
        sets one) are always 'active'."""
        if not self.access_expires_at:
            return self.STATE_ACTIVE
        now = timezone.now()
        if self.access_expires_at < now:
            return self.STATE_EXPIRED
        if self.access_expires_at <= now + timedelta(days=7):
            return self.STATE_EXPIRING_SOON
        return self.STATE_ACTIVE
```

- [x] **Step 4: Generate and apply the migration**

Run: `venv/Scripts/python.exe manage.py makemigrations courses`
Expected output: a new file
`apps/courses/migrations/0006_enrollment_access_expires_at.py` (exact number may differ
if other migrations landed first — use whatever `makemigrations` generates).

Run: `venv/Scripts/python.exe manage.py migrate`
Expected: migration applies cleanly.

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: exits 0 (no missing migrations).

- [x] **Step 5: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: PASS (all tests from Task 1 and Task 2)

- [x] **Step 6: Commit**

```bash
git add apps/courses/models.py apps/courses/migrations/ tests/test_dashboard_student.py
git commit -m "$(cat <<'EOF'
feat(courses): add Enrollment.access_expires_at + access_state

Nullable field, unset by anything today — infrastructure for a future
billing system. access_state derives active/expiring_soon/expired so
the dashboard can render access status without any payment system
existing yet.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
EOF
)"
```

---

## Task 3: `resolve_next_lesson()` service

**Files:**
- Modify: `apps/courses/services.py`
- Test: `tests/test_dashboard_student.py`

**Interfaces:**
- Consumes: `Course`, `Module`, `Lesson`, `LessonProgress` models (unchanged).
- Produces: `apps.courses.services.resolve_next_lesson(student, course)` →
  `dict` shaped `{'id': str, 'title': str, 'url': str}` or `None`. Task 4 imports and
  calls this exact function.

- [x] **Step 1: Write the failing tests**

Append to `tests/test_dashboard_student.py`:

```python
class TestResolveNextLesson:
    def test_resolve_next_lesson_skips_completed_and_inactive(self, student, course):
        from apps.courses.services import resolve_next_lesson

        m1 = Module.objects.create(course=course, title='M1', order=1)
        l1 = Lesson.objects.create(module=m1, title='L1', content_type='text',
                                    order=1, is_active=True, is_published=True)
        Lesson.objects.create(module=m1, title='L2 (inactive)', content_type='text',
                               order=2, is_active=False, is_published=True)
        m2 = Module.objects.create(course=course, title='M2', order=2)
        l3 = Lesson.objects.create(module=m2, title='L3', content_type='text',
                                    order=1, is_active=True, is_published=True)

        LessonProgress.objects.create(student=student, lesson=l1, is_completed=True,
                                       completion_percentage=100)

        result = resolve_next_lesson(student, course)
        assert result == {'id': str(l3.id), 'title': 'L3', 'url': f'/lessons/{l3.id}/'}

    def test_resolve_next_lesson_returns_none_when_all_complete(self, student, course):
        from apps.courses.services import resolve_next_lesson

        m1 = Module.objects.create(course=course, title='M1', order=1)
        l1 = Lesson.objects.create(module=m1, title='L1', content_type='text',
                                    order=1, is_active=True, is_published=True)
        LessonProgress.objects.create(student=student, lesson=l1, is_completed=True,
                                       completion_percentage=100)

        assert resolve_next_lesson(student, course) is None
```

- [x] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: FAIL with `ImportError: cannot import name 'resolve_next_lesson'`.

- [x] **Step 3: Implement `resolve_next_lesson()`**

Add to the end of `apps/courses/services.py`:

```python
def resolve_next_lesson(student, course):
    """First active+published lesson in (module.order, lesson.order) with no
    completed LessonProgress for this student. Returns a dict, or None if the
    course has zero orderable lessons or every lesson is already complete —
    callers fall back to the course page link in that case.
    """
    from apps.lessons.models import Lesson
    from apps.progress.models import LessonProgress

    completed_ids = LessonProgress.objects.filter(
        student=student, is_completed=True
    ).values_list('lesson_id', flat=True)

    lesson = (
        Lesson.objects.filter(
            module__course=course, module__is_active=True, is_active=True,
            is_published=True,
        )
        .exclude(id__in=completed_ids)
        .order_by('module__order', 'order')
        .first()
    )
    if not lesson:
        return None
    return {'id': str(lesson.id), 'title': lesson.title, 'url': f'/lessons/{lesson.id}/'}
```

- [x] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: PASS (all tests so far)

- [x] **Step 5: Commit**

```bash
git add apps/courses/services.py tests/test_dashboard_student.py
git commit -m "$(cat <<'EOF'
feat(courses): add resolve_next_lesson() service

Resolves the first active/published lesson a student hasn't completed
yet, in module/lesson order — used by the dashboard's Resume action so
it links to actual content instead of the course landing page.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
EOF
)"
```

---

## Task 4: `EnrollmentViewSet.student_summary` endpoint

**Files:**
- Modify: `apps/courses/views.py` (add action to `EnrollmentViewSet`, starting after
  line 732's `_can_manage` method, before the existing `@action` for `approve` at line
  734)
- Test: `tests/test_dashboard_student.py`

**Interfaces:**
- Consumes: `Enrollment.access_state` (Task 2), `resolve_next_lesson()` (Task 3),
  `_poster_thumb_url` (already imported at `apps/courses/views.py:23`).
- Produces: `GET /api/v1/enrollments/student_summary/` → `200` with body
  `{"stats": {"enrolled": int, "completed": int, "certificates": int, "hours": float},
  "continue_learning": [card, ...], "my_courses": [card, ...]}` where each `card` is
  `{"id": str, "course_slug": str, "course_title": str, "course_short_description": str,
  "course_poster_thumbnail": str, "category_name": str|None, "instructor_name": str|None,
  "status": str, "progress_percentage": float, "completed_lessons": int,
  "total_lessons": int, "is_free": bool, "price": str, "currency": str,
  "access_state": str, "action": "begin"|"resume", "next_lesson": dict|None}`. Task 5's
  frontend consumes this exact shape.

- [x] **Step 1: Write the failing tests**

Append to `tests/test_dashboard_student.py`:

```python
from django.db import connection
from django.test.utils import CaptureQueriesContext


class TestStudentSummaryEndpoint:
    def test_student_summary_scoped_to_request_user(self, student, teacher, course):
        other = User.objects.create_user(email='dash-other@passmark.online',
                                          password='pw12345!', role='student')
        Enrollment.objects.create(student=student, course=course, status='active')
        other_course = make_course(teacher, 'other')
        Enrollment.objects.create(student=other, course=other_course, status='active')

        res = client_for(student).get('/api/v1/enrollments/student_summary/')
        assert res.status_code == 200
        assert res.data['stats']['enrolled'] == 1
        slugs = [c['course_slug'] for c in res.data['my_courses']]
        assert slugs == [course.slug]

    def test_student_summary_action_labels(self, student, teacher, course):
        Module.objects.create(course=course, title='M1', order=1)
        Enrollment.objects.create(student=student, course=course, status='active')  # zero progress -> begin

        course2 = make_course(teacher, 2)
        module2 = Module.objects.create(course=course2, title='M1', order=1)
        l3 = Lesson.objects.create(module=module2, title='L3', content_type='text',
                                    order=1, is_active=True, is_published=True)
        l4 = Lesson.objects.create(module=module2, title='L4', content_type='text',
                                    order=2, is_active=True, is_published=True)
        LessonProgress.objects.create(student=student, lesson=l3, is_completed=True,
                                       completion_percentage=100)
        e2 = Enrollment.objects.create(student=student, course=course2, status='active')
        e2.update_progress()

        res = client_for(student).get('/api/v1/enrollments/student_summary/')
        by_slug = {c['course_slug']: c for c in res.data['my_courses']}
        assert by_slug[course.slug]['action'] == 'begin'
        assert by_slug[course2.slug]['action'] == 'resume'
        assert by_slug[course2.slug]['next_lesson']['id'] == str(l4.id)

    def test_student_summary_excludes_completed_and_dropped_from_lists(self, student, teacher, course):
        Enrollment.objects.create(student=student, course=course, status='completed')
        course2 = make_course(teacher, 2)
        Enrollment.objects.create(student=student, course=course2, status='dropped')

        res = client_for(student).get('/api/v1/enrollments/student_summary/')
        assert res.data['stats']['enrolled'] == 2
        assert res.data['stats']['completed'] == 1
        assert res.data['continue_learning'] == []
        assert res.data['my_courses'] == []

    def test_student_summary_stats_hours(self, student, course):
        module = Module.objects.create(course=course, title='M1', order=1)
        l1 = Lesson.objects.create(module=module, title='L1', content_type='text',
                                    order=1, is_active=True, is_published=True)
        LessonProgress.objects.create(student=student, lesson=l1, is_completed=True,
                                       completion_percentage=100, time_spent_seconds=5400)
        Enrollment.objects.create(student=student, course=course, status='active')

        res = client_for(student).get('/api/v1/enrollments/student_summary/')
        assert res.data['stats']['hours'] == 1.5

    def test_student_summary_query_count(self, student, teacher, course):
        for i in range(5):
            c = make_course(teacher, f'qc{i}')
            m = Module.objects.create(course=c, title='M', order=1)
            Lesson.objects.create(module=m, title='L', content_type='text',
                                   order=1, is_active=True, is_published=True)
            Enrollment.objects.create(student=student, course=c, status='active')

        with CaptureQueriesContext(connection) as ctx:
            res = client_for(student).get('/api/v1/enrollments/student_summary/')
        assert res.status_code == 200
        # Fixed overhead (auth, permission checks, the 3 stats aggregates) plus
        # ~2 queries per rendered card (resolve_next_lesson + the "started"
        # check) for 5 enrollments — must stay well bounded, not scale with
        # lesson count or blow up unboundedly with enrollment count.
        assert len(ctx.captured_queries) < 30
```

- [x] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: FAIL with a 404 (the `student_summary` action doesn't exist yet).

- [x] **Step 3: Implement the action**

In `apps/courses/views.py`, insert this method into `EnrollmentViewSet`, immediately
after `_can_manage` (line 732) and before the existing `@action` for `approve`
(line 734):

```python
    @action(detail=False, methods=['get'])
    def student_summary(self, request):
        """Aggregate for the student dashboard: stats + Continue Learning + My Courses.
        Replaces what used to be 3 separate enrollment/count fetches."""
        from apps.progress.models import LessonProgress
        from django.db.models import Sum
        from .services import resolve_next_lesson

        qs = self.get_queryset().filter(student=request.user).select_related(
            'course', 'course__category', 'course__instructor'
        )
        # "My Courses"/"Continue Learning" only show courses the student can
        # still act on — a suspended/dropped enrollment isn't a course to
        # resume, so it's excluded from the card lists even though it still
        # counts toward the "Enrolled" stat tile below (unfiltered, matching
        # that tile's existing pre-this-change semantics).
        active = qs.filter(
            status__in=[Enrollment.STATUS_PENDING, Enrollment.STATUS_ACTIVE]
        ).order_by('-last_accessed_at', '-enrolled_at')
        completed_count = qs.filter(status=Enrollment.STATUS_COMPLETED).count()
        cert_count = request.user.certificates.count()
        total_seconds = LessonProgress.objects.filter(
            student=request.user
        ).aggregate(s=Sum('time_spent_seconds'))['s'] or 0

        def card(e):
            # `e` is always pending/active here (never completed — see the
            # `active` queryset above), so there's always a next lesson to
            # resolve and the action is always begin/resume, never view.
            next_lesson = resolve_next_lesson(request.user, e.course)
            started = LessonProgress.objects.filter(
                student=request.user, lesson__module__course=e.course
            ).exists()
            card_action = 'resume' if started else 'begin'
            return {
                'id': str(e.id), 'course_slug': e.course.slug, 'course_title': e.course.title,
                'course_short_description': e.course.short_description,
                'course_poster_thumbnail': _poster_thumb_url(e.course, request),
                'category_name': e.course.category.name if e.course.category_id else None,
                'instructor_name': e.course.instructor.get_full_name() if e.course.instructor_id else None,
                'status': e.status, 'progress_percentage': float(e.progress_percentage),
                'completed_lessons': e.completed_lessons, 'total_lessons': e.total_lessons,
                'is_free': e.course.is_free, 'price': str(e.course.price), 'currency': e.course.currency,
                'access_state': e.access_state,
                'action': card_action, 'next_lesson': next_lesson,
            }

        # Build each card once — an enrollment with progress > 0 appears in
        # both lists below, and card() isn't free, so computing it twice per
        # such enrollment would double those queries for no reason.
        all_cards = [card(e) for e in active[:20]]
        continue_learning = [c for c in all_cards if c['progress_percentage'] > 0][:5]
        my_courses = all_cards

        return Response({
            'stats': {
                'enrolled': qs.count(),
                'completed': completed_count,
                'certificates': cert_count,
                'hours': round(total_seconds / 3600, 1),
            },
            'continue_learning': continue_learning,
            'my_courses': my_courses,
        })
```

- [x] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: PASS (all tests in the file)

- [x] **Step 5: Run the full test suite to check for regressions**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: all tests pass (or the same failures that existed before this plan started —
compare against a baseline run if any pre-existing failures are known).

- [x] **Step 6: Commit**

```bash
git add apps/courses/views.py tests/test_dashboard_student.py
git commit -m "$(cat <<'EOF'
feat(courses): add EnrollmentViewSet.student_summary aggregate endpoint

GET /api/v1/enrollments/student_summary/ returns stats + Continue
Learning + My Courses in one scoped, N+1-safe call, replacing what
the dashboard used to build from 3 separate enrollment/count fetches.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
EOF
)"
```

---

## Task 5: Frontend — Continue Learning / My Courses cards

**Files:**
- Create: `templates/dashboard/_course_card.html`
- Modify: `templates/dashboard/_dash_student.html`
- Modify: `templates/dashboard/index.html` (the `studentDash()` function inside
  `{% block extra_js %}`, lines 135-234)

**Interfaces:**
- Consumes: `GET /api/v1/enrollments/student_summary/` (Task 4's exact response shape).
- Produces: no new interface for other tasks — this is the final task in the slice.

- [x] **Step 1: Create the shared course-card partial**

Create `templates/dashboard/_course_card.html`:

```django
{# Shared "Continue Learning"/"My Courses" card. Expects `enrollment` (one card
   from student_summary's continue_learning/my_courses arrays) and `i18n` in
   the enclosing Alpine scope (both provided by _dash_student.html). #}
<div class="card-hover bg-surface border border-border rounded-2xl p-4 group">
  <div class="flex gap-4">
    <img :src="enrollment.course_poster_thumbnail || '/static/img/course-poster-placeholder.svg'"
         :alt="(enrollment.course_title || i18n.course || 'Course') + (i18n.poster || ' poster')"
         loading="lazy"
         class="w-16 h-16 rounded-xl border border-border object-cover shrink-0"
         @error="$el.src='/static/img/course-poster-placeholder.svg'">
    <div class="flex-1 min-w-0">
      <div class="flex items-start justify-between gap-2 flex-wrap">
        <h3 class="font-semibold text-sm text-text truncate group-hover:text-sky transition-colors"
            x-text="enrollment.course_title || i18n.untitled || 'Untitled'"></h3>
        <span class="shrink-0 text-xs font-mono text-muted" x-text="(enrollment.progress_percentage || 0) + '%'"></span>
      </div>
      <p class="text-xs text-muted mt-0.5 mb-1 line-clamp-2"
         x-text="enrollment.course_short_description || i18n.course_desc || 'Pick up where you left off.'"></p>
      <div class="flex items-center gap-2 mt-1 mb-2 flex-wrap">
        <span class="text-[11px] px-2 py-0.5 rounded-full border"
              :class="enrollment.is_free ? 'text-green border-green/30 bg-green/5' : 'text-amber border-amber/30 bg-amber/5'"
              x-text="enrollment.is_free ? (i18n.free || 'Free') : (i18n.paid || 'Paid')"></span>
        <template x-if="enrollment.access_state === 'expiring_soon'">
          <span class="text-[11px] px-2 py-0.5 rounded-full border text-amber border-amber/30 bg-amber/5"
                x-text="i18n.expiring_soon || 'Expiring soon'"></span>
        </template>
      </div>
      <!-- Progress bar -->
      <div class="h-1.5 rounded-full bg-border overflow-hidden">
        <div class="h-full rounded-full bg-sky transition-all"
             role="progressbar" :aria-valuenow="Math.round(enrollment.progress_percentage || 0)"
             aria-valuemin="0" aria-valuemax="100"
             :aria-label="interpolate(gettext('%s percent completed'), [Math.round(enrollment.progress_percentage || 0)])"
             :style="'width:' + (enrollment.progress_percentage || 0) + '%'"></div>
      </div>
    </div>
  </div>

  <template x-if="enrollment.access_state === 'expired'">
    <div class="mt-3 bg-rose-500/5 border border-rose-500/20 rounded-xl p-3">
      <p class="text-xs text-rose-500 font-medium"
         x-text="i18n.expired_msg || 'Your access to this course has expired.'"></p>
      <a href="#" class="al-btn al-btn-sm al-btn-secondary mt-2" @click.prevent>
        {% trans "Upgrade Now" %}</a>
    </div>
  </template>

  <div class="mt-3 flex items-center justify-between gap-2 flex-wrap">
    <div class="min-w-0">
      <span class="text-xs text-muted" x-text="enrollment.completed_lessons + ' / ' + enrollment.total_lessons + (i18n.lessons || ' lessons')"></span>
      <template x-if="enrollment.next_lesson">
        <p class="text-xs text-muted2 truncate" x-text="(i18n.next_label || 'Next:') + ' ' + enrollment.next_lesson.title"></p>
      </template>
    </div>
    <a :href="enrollment.next_lesson ? enrollment.next_lesson.url : '/courses/' + enrollment.course_slug + '/'"
       class="al-btn al-btn-sm al-btn-primary shrink-0"
       x-text="enrollment.action === 'begin' ? (i18n.begin || 'Begin Course') : (i18n.resume || 'Resume Course')"></a>
  </div>
</div>
```

- [x] **Step 2: Update `_dash_student.html`'s i18n block and course sections**

In `templates/dashboard/_dash_student.html`, replace the header block (lines 1-9):

```django
{# Student / parent dashboard body. Root Alpine component: studentDash(). #}
{% load i18n al_i18n %}
{% trans "Untitled" as t_untitled %}
{% trans "Course" as t_course %}
{% trans " poster" as t_poster %}
{% trans "Pick up where you left off." as t_course_desc %}
{% trans " lessons" as t_lessons %}
{% trans "parent" as t_rel_parent %}
{% trans "Free" as t_free %}
{% trans "Paid" as t_paid %}
{% trans "Expiring soon" as t_expiring_soon %}
{% trans "Your access to this course has expired." as t_expired_msg %}
{% trans "Begin Course" as t_begin %}
{% trans "Resume Course" as t_resume %}
{% trans "Next:" as t_next_label %}
{% i18n_script "dash-student-i18n" untitled=t_untitled course=t_course poster=t_poster course_desc=t_course_desc lessons=t_lessons rel_parent=t_rel_parent free=t_free paid=t_paid expiring_soon=t_expiring_soon expired_msg=t_expired_msg begin=t_begin resume=t_resume next_label=t_next_label %}
```

Replace the "My courses (2/3 width)" block (lines 131-197 — from
`<!-- My courses (2/3 width) -->` through the closing `</div>` of the empty-state,
right before `<!-- Sidebar: -->`) with:

```django
    <!-- My courses (2/3 width) -->
    <div class="lg:col-span-2 min-w-0 space-y-6">

      <!-- Continue Learning -->
      <div class="space-y-4" x-show="continueLearning.length > 0" x-cloak>
        <div class="flex items-center justify-between">
          <h2 class="font-display font-bold text-lg">{% trans "Continue Learning" %}</h2>
        </div>
        <template x-for="enrollment in continueLearning" :key="'cl-' + enrollment.id">
          {% include "dashboard/_course_card.html" %}
        </template>
      </div>

      <!-- My Courses -->
      <div class="space-y-4">
        <div class="flex items-center justify-between">
          <h2 class="font-display font-bold text-lg">{% trans "My Courses" %}</h2>
          <a href="/courses/" class="text-sm text-sky hover:text-sky/80 transition-colors">{% trans "All courses →" %}</a>
        </div>

        <!-- Loading -->
        <div x-show="loadingCourses" class="space-y-3">
          <template x-for="i in 3">
            <div class="bg-surface border border-border rounded-2xl p-4 animate-pulse">
              <div class="flex gap-4">
                <div class="w-16 h-16 rounded-xl bg-border shrink-0"></div>
                <div class="flex-1 space-y-2">
                  <div class="h-4 bg-border rounded w-3/4"></div>
                  <div class="h-3 bg-border rounded w-1/2"></div>
                  <div class="h-2 bg-border rounded w-full mt-2"></div>
                </div>
              </div>
            </div>
          </template>
        </div>

        <template x-for="enrollment in myCourses" :key="'mc-' + enrollment.id">
          {% include "dashboard/_course_card.html" %}
        </template>

        <!-- Empty state -->
        <div x-show="!loadingCourses && myCourses.length === 0" x-cloak
             class="bg-surface border border-border border-dashed rounded-2xl p-10 text-center">
          <div class="w-12 h-12 rounded-2xl bg-sky/10 flex items-center justify-center mx-auto mb-3">
            <svg class="w-6 h-6 text-sky" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.5"><path d="M12 14l9-5-9-5-9 5 9 5z"/></svg>
          </div>
          <h3 class="font-semibold text-text mb-1">{% trans "No courses yet" %}</h3>
          <p class="text-sm text-muted mb-4">{% trans "Explore the catalogue and enrol in your first course" %}</p>
          <a href="/courses/" class="al-btn al-btn-primary">
            {% trans "Browse Courses" %}</a>
        </div>
      </div>
    </div>
```

- [x] **Step 3: Update `studentDash()` in `templates/dashboard/index.html`**

In `templates/dashboard/index.html`, replace lines 134-234 (the `// Student / parent
dashboard.` comment plus the `studentDash()` function it precedes) with:

```javascript
  // Student / parent dashboard.
  function studentDash() {
    return {
      i18n: {},
      stats: { enrolled: '—', completed: '—', certificates: '—', hours: '—' },
      prog: { hours: '—', concepts: '—', lessons: '—', projects: '—' },
      progDays: '30',
      continueLearning: [],
      myCourses: [],
      notifications: [],
      loadingCourses: true,
      loadingNotifs: true,
      fcDue: 0,
      guardianRequests: [],
      formatDate: dashFmtDate,

      async init() {
        await Promise.all([this.loadSummary(), this.loadNotifications(),
                           this.loadProgress(), this.loadFcDue(),
                           this.loadGuardianRequests()]);
      },

      async loadGuardianRequests() {
        try {
          const r = await Auth.apiFetch('/api/v1/guardian-links/pending_for_me/');
          if (r && r.ok) this.guardianRequests = await r.json();
        } catch {}
      },
      async decideGuardian(id, action) {
        try {
          const r = await Auth.apiFetch('/api/v1/guardian-links/' + id + '/' + action + '/', { method: 'POST' });
          if (r && r.ok) this.guardianRequests = this.guardianRequests.filter(g => g.id !== id);
        } catch {}
      },

      async loadProgress() {
        try {
          const res = await Auth.apiFetch('/api/v1/progress/stats/?days=' + this.progDays);
          if (res && res.ok) {
            const d = await res.json();
            this.prog.hours = d.learning_hours;
            this.prog.concepts = d.concepts_completed;
            this.prog.lessons = d.lessons_completed;
            this.prog.projects = d.projects_completed;
          }
        } catch {}
      },

      async loadSummary() {
        this.loadingCourses = true;
        try {
          const res = await Auth.apiFetch('/api/v1/enrollments/student_summary/');
          if (res && res.ok) {
            const d = await res.json();
            this.stats = d.stats;
            this.continueLearning = d.continue_learning;
            this.myCourses = d.my_courses;
          }
        } catch {}
        this.loadingCourses = false;
      },

      async loadNotifications() {
        this.loadingNotifs = true;
        try {
          const res = await Auth.apiFetch('/api/v1/notifications/?page_size=5');
          if (res && res.ok) {
            const d = await res.json();
            this.notifications = (d.results || d).slice(0, 4);
          }
        } catch {}
        this.loadingNotifs = false;
      },

      async loadFcDue() {
        try {
          const r = await Auth.apiFetch('/api/v1/flashcards/due_count/');
          if (r && r.ok) this.fcDue = (await r.json()).count || 0;
        } catch {}
      },
      async goToFirstDue() {
        try {
          const r = await Auth.apiFetch('/api/v1/flashcards/?due=1');
          if (r && r.ok) {
            const d = await r.json(); const list = d.results || d;
            if (list.length) window.location.href = '/lessons/' + list[0].lesson + '/?tab=flashcards';
          }
        } catch {}
      },
    };
  }
```

(Removed: `enrollments` array + `loadEnrollments()` + `loadStats()` — replaced by
`continueLearning`/`myCourses` + `loadSummary()`. Everything else in this function is
unchanged from the current file.)

- [x] **Step 4: Manual verification in a browser**

Run: `venv/Scripts/python.exe manage.py runserver 8001` (restart if already running —
template changes need a fresh process).

Ensure demo data exists: `venv/Scripts/python.exe seed_role_accounts.py` (idempotent).

Open `http://127.0.0.1:8001/dashboard/`, log in as `student.demo@passmark.test` /
`Student@12345`. Verify:
- "Continue Learning" and "My Courses" sections render with real course data (no
  hard-coded content).
- Each card's progress bar percentage matches `completed_lessons`/`total_lessons`.
- The action button reads "Begin Course" for an untouched enrollment or "Resume Course"
  for a partially-completed one, and clicking it opens `/lessons/<id>/` for the correct
  next lesson (not the course landing page).
- Free/Paid badge shows correctly for a free vs. a paid course (use Django admin or
  `manage.py shell` to flip `is_free` on the demo course if only free courses are
  seeded).
- Open DevTools → Network tab, reload: confirm exactly one request to
  `/api/v1/enrollments/student_summary/` and that the old `/api/v1/enrollments/?page_size=5`
  /`?page_size=1` /`?status=completed&page_size=1` requests are gone.
- Resize the browser to a narrow (mobile) width: cards stack, no horizontal scroll, the
  action button stays reachable/tappable.
- Tab through a card with the keyboard: the action button gets a visible focus outline.

- [x] **Step 5: Check for new Tailwind utility classes**

All classes used above (`al-btn-sm`, `bg-rose-500/5`, `border-rose-500/20`,
`text-rose-500`, `text-green`, `border-green/30`, `bg-green/5`) already appear elsewhere
in this codebase (confirmed via `grep -r "rose-500" templates/` during design). If the
page looks unstyled for any class, run `npm run build:css`, bump the `?v=` query on the
`tailwind.css` `<link>` in both `templates/base.html` and
`templates/accounts/auth_base.html`, and run
`venv/Scripts/python.exe tailwind_build_verify.py` before continuing.

- [x] **Step 6: Commit**

```bash
git add templates/dashboard/_course_card.html templates/dashboard/_dash_student.html templates/dashboard/index.html
git commit -m "$(cat <<'EOF'
feat(ui): rebuild student dashboard Continue Learning / My Courses

Replaces the hand-rolled enrollment card and 3 separate enrollment
fetches with the shared _course_card.html partial and the new
student_summary aggregate endpoint. Cards now show free/paid + access
state, and the action button routes to the actual next lesson instead
of always the course landing page.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
EOF
)"
```

---

## Task 6: Full verification pass

**Files:** none (verification only)

- [x] **Step 1: Run the full test suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: all tests pass (compare against any known-preexisting failures from before
this plan started — the spec's audit noted `tests/test_pages.py` had 2 pre-existing
failures unrelated to this work; those are acceptable, nothing new should fail).

- [x] **Step 2: Re-confirm no missing migrations**

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: exits 0.

- [x] **Step 3: Re-run the dashboard-specific tests in isolation**

Run: `venv/Scripts/python.exe -m pytest tests/test_dashboard_student.py -v`
Expected: all pass, showing each test name (progress fix, access state, next-lesson
resolution, endpoint scoping/labels/exclusions/hours/query-count).

- [x] **Step 4: Final manual smoke test**

Repeat Task 5 Step 4's browser check once more end-to-end after all commits, to confirm
nothing regressed between tasks (e.g. re-verify the Network tab shows one summary call,
not stale cached JS from an earlier task).

No commit for this task — it's verification of work already committed in Tasks 1-5. If
any step fails, fix the regression as a new small commit and re-run this task's steps.

---

## Self-Review Notes (completed during plan authoring)

- **Spec coverage:** §4.1 → Task 1. §4.2 → Task 2. §4.3 → Task 3. §4.4 → Task 4
  (including the double-`card()` fix applied to the spec itself before this plan was
  written). §4.5 → Task 5. §5 (testing) → distributed across Tasks 1-4's test steps,
  matching every named test in the spec. §6 (rollout: migration, Tailwind check) → Task
  2 Step 4 and Task 5 Step 5. No spec section lacks a task.
- **Placeholder scan:** no TBD/TODO; every step has literal code, exact file paths, and
  exact commands.
- **Type consistency:** `resolve_next_lesson()` returns
  `{'id', 'title', 'url'}` consistently in Task 3's implementation, Task 3's tests, and
  Task 4's usage (`next_lesson['id']` in the test, `next_lesson.title`/`next_lesson.url`
  in Task 5's template). `access_state` string values (`'active'`/`'expiring_soon'`/
  `'expired'`) match between Task 2's property, Task 4's card dict, and Task 5's
  template `x-if` comparisons. `card_action` values (`'begin'`/`'resume'`) match between
  Task 4's endpoint and Task 5's template.
