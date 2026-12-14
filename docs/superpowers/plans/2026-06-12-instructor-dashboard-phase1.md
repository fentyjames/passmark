# Instructor Teaching Workspace (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the `/teach/` instructor workspace — dashboard, course manager, curriculum builder, grading queue, students roster — plus the backend endpoints they need.

**Architecture:** Five new Django template pages (Alpine.js + Tailwind, same pattern as `templates/dashboard/index.html`) over DRF APIs. Backend work = new actions on existing viewsets (`mine`, `teaching_summary`, `unpublish`, `duplicate`, `return_for_revision`), teacher-scoped querysets, and routing the existing-but-unrouted `ModuleViewSet`/nested `LessonViewSet`.

**Tech Stack:** Django 5, DRF, pytest(-django), Alpine.js, Tailwind CDN, Playwright (smoke scripts).

**Spec:** `docs/superpowers/specs/2026-06-12-instructor-dashboard-phase1-design.md`

## Environment notes (read first)

- **Not a git repository** — there are no commit steps. Each task ends with a verification checkpoint instead.
- Python: `venv\Scripts\python.exe` from repo root `E:\passmark`. Run tests with `venv\Scripts\python.exe -m pytest <file> -q`.
- Dev server for smoke scripts: `venv\Scripts\python.exe manage.py runserver 8001` (page_sweep.py and friends hardcode `http://127.0.0.1:8001`). **Kill orphan servers first**: `Get-NetTCPConnection -LocalPort 8001 -State Listen | % { Stop-Process -Id $_.OwningProcess -Force }` — orphans serve stale templates.
- Admin smoke login: `admintest@passmark.test / AdminTest1234!` (role admin ≥ teacher). Student: `uitest@passmark.test / UiTest1234!`. Both exist after `manage.py seed_demo_accounts` / prior seeding.
- Roles: `guest < student < parent < teacher < admin < superadmin`; check with `user.has_role_or_above('teacher')`.
- Frontend auth: `Auth.getUser()`, `Auth.apiFetch(url)` (adds Bearer token) are globals from `base.html`. Toasts: `window.dispatchEvent(new CustomEvent('al:toast', {detail:{message: '...'}}))`.

## File map

| File | Action | Purpose |
|---|---|---|
| `config/api_router.py` | modify | route module + nested lesson authoring endpoints |
| `apps/modules/views.py` | modify | ownership guard on module writes |
| `apps/lessons/views.py` | modify | ownership guard on nested lesson writes |
| `apps/courses/views.py` | modify | `mine`, `teaching_summary`, `unpublish`, `duplicate`; Enrollment teacher scoping + guards |
| `apps/assignments/models.py` | modify | `STATUS_RETURNED` choice (+ migration) |
| `apps/assignments/views.py` | modify | teacher scoping, `pending` filter, `return_for_revision`, guard `grade` |
| `apps/assignments/serializers.py` | modify | add `course_slug`, `course_title`, `max_score` to submission serializer |
| `apps/quizzes/views.py` | modify | teacher scoping + guard `grade` on QuizAttemptViewSet |
| `apps/quizzes/serializers.py` | modify | add `course_title`/`course_slug` to QuizAttemptSerializer |
| `tests/test_teach_authoring.py` | create | module/lesson authoring API tests |
| `tests/test_teach_enrollments.py` | create | enrollment visibility/guard tests |
| `tests/test_teach_grading.py` | create | submission scoping + return_for_revision tests |
| `tests/test_teach_courses.py` | create | mine/unpublish/duplicate tests |
| `tests/test_teach_summary.py` | create | teaching_summary tests |
| `config/urls.py` | modify | 5 new `/teach/` page routes |
| `templates/base.html` | modify | role-gated "Teaching" nav section |
| `templates/dashboard/index.html` | modify | teacher banner linking to /teach/ |
| `templates/teach/index.html` | create | instructor dashboard |
| `templates/teach/courses.html` | create | course manager |
| `templates/teach/builder.html` | create | curriculum builder |
| `templates/teach/grading.html` | create | grading queue |
| `templates/teach/students.html` | create | students roster |
| `teach_verify.py` | create | Playwright smoke suite |
| `page_sweep.py` | modify | add `/teach/` to the sweep |

---

### Task 1: Route module + lesson authoring APIs with ownership guards

The viewsets exist (`apps/modules/views.py`, `apps/lessons/views.py` `LessonViewSet`) but no URL reaches them, and their write permission is any-teacher rather than course-owner.

**Files:**
- Test: `tests/test_teach_authoring.py` (create)
- Modify: `config/api_router.py`, `apps/modules/views.py`, `apps/lessons/views.py`

- [ ] **Step 1.1: Write the failing tests**

Create `tests/test_teach_authoring.py`:

```python
"""Module/lesson authoring API tests (nested under courses)."""
import pytest
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.courses.models import Course
from apps.modules.models import Module
from apps.lessons.models import Lesson

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher():
    return User.objects.create_user(
        email='owner@passmark.online', password='pw12345!', role='teacher',
        first_name='Owner', last_name='Teacher')


@pytest.fixture
def other_teacher():
    return User.objects.create_user(
        email='other@passmark.online', password='pw12345!', role='teacher',
        first_name='Other', last_name='Teacher')


@pytest.fixture
def student():
    return User.objects.create_user(
        email='stud@passmark.online', password='pw12345!', role='student',
        first_name='Stu', last_name='Dent')


@pytest.fixture
def course(teacher):
    return Course.objects.create(
        title='Owned Course', slug='owned-course', description='d',
        instructor=teacher, status='published', level='beginner')


@pytest.fixture
def module(course):
    return Module.objects.create(course=course, title='Mod 1', slug='mod-1', order=0)


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


class TestModuleAuthoring:
    def test_owner_creates_module(self, teacher, course):
        res = client_for(teacher).post(
            f'/api/v1/courses/{course.slug}/modules/',
            {'title': 'New Module', 'order': 1}, format='json')
        assert res.status_code == 201
        assert Module.objects.filter(course=course, title='New Module').exists()

    def test_other_teacher_cannot_create(self, other_teacher, course):
        res = client_for(other_teacher).post(
            f'/api/v1/courses/{course.slug}/modules/',
            {'title': 'Hijack'}, format='json')
        assert res.status_code == 403

    def test_student_cannot_create(self, student, course):
        res = client_for(student).post(
            f'/api/v1/courses/{course.slug}/modules/',
            {'title': 'Nope'}, format='json')
        assert res.status_code == 403

    def test_owner_updates_and_deletes(self, teacher, course, module):
        c = client_for(teacher)
        res = c.patch(f'/api/v1/courses/{course.slug}/modules/{module.id}/',
                      {'title': 'Renamed'}, format='json')
        assert res.status_code == 200
        res = c.delete(f'/api/v1/courses/{course.slug}/modules/{module.id}/')
        assert res.status_code == 204

    def test_student_can_list(self, student, course, module):
        res = client_for(student).get(f'/api/v1/courses/{course.slug}/modules/')
        assert res.status_code == 200


class TestLessonAuthoring:
    def test_owner_creates_lesson(self, teacher, course, module):
        res = client_for(teacher).post(
            f'/api/v1/courses/{course.slug}/modules/{module.id}/lessons/',
            {'title': 'Lesson 1', 'content_type': 'text', 'content': 'Hello',
             'order': 0, 'is_published': True}, format='json')
        assert res.status_code == 201
        assert Lesson.objects.filter(module=module, title='Lesson 1').exists()

    def test_other_teacher_cannot_create_lesson(self, other_teacher, course, module):
        res = client_for(other_teacher).post(
            f'/api/v1/courses/{course.slug}/modules/{module.id}/lessons/',
            {'title': 'Nope', 'content_type': 'text'}, format='json')
        assert res.status_code == 403

    def test_owner_toggles_publish(self, teacher, course, module):
        lesson = Lesson.objects.create(module=module, title='L', content_type='text', order=0)
        res = client_for(teacher).patch(
            f'/api/v1/courses/{course.slug}/modules/{module.id}/lessons/{lesson.id}/',
            {'is_published': True}, format='json')
        assert res.status_code == 200
        lesson.refresh_from_db()
        assert lesson.is_published is True
```

- [ ] **Step 1.2: Run tests to verify they fail**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_authoring.py -q`
Expected: FAIL — 404s (routes don't exist), e.g. `assert 404 == 201`.

- [ ] **Step 1.3: Add ownership guard to ModuleViewSet**

In `apps/modules/views.py`, add after the imports:

```python
from rest_framework.exceptions import PermissionDenied


def check_course_manager(user, course):
    """Raise 403 unless user is the course instructor or admin+."""
    if not (user.has_role_or_above('admin') or course.instructor_id == user.id):
        raise PermissionDenied('You do not manage this course.')
```

In `ModuleViewSet`, replace `perform_create` and add `perform_update`/`perform_destroy`:

```python
    def perform_create(self, serializer):
        course = get_object_or_404(Course, slug=self.kwargs.get('course_slug'))
        check_course_manager(self.request.user, course)
        serializer.save(course=course)

    def perform_update(self, serializer):
        check_course_manager(self.request.user, serializer.instance.course)
        serializer.save()

    def perform_destroy(self, instance):
        check_course_manager(self.request.user, instance.course)
        instance.delete()
```

- [ ] **Step 1.4: Add ownership guard to nested LessonViewSet**

In `apps/lessons/views.py`, import the helper at the top with the other imports:

```python
from apps.modules.views import check_course_manager
```

In `LessonViewSet` (the nested one, NOT `FlatLessonViewSet`), replace `perform_create` and add `perform_update`/`perform_destroy`:

```python
    def perform_create(self, serializer):
        course_slug = self.kwargs.get('course_slug')
        module_id = self.kwargs.get('module_id')
        course = get_object_or_404(Course, slug=course_slug)
        check_course_manager(self.request.user, course)
        module = get_object_or_404(Module, id=module_id, course=course)
        serializer.save(module=module)

    def perform_update(self, serializer):
        check_course_manager(self.request.user, serializer.instance.module.course)
        serializer.save()

    def perform_destroy(self, instance):
        check_course_manager(self.request.user, instance.module.course)
        instance.delete()
```

- [ ] **Step 1.5: Register the nested routes**

In `config/api_router.py`, add imports:

```python
from apps.modules.views import ModuleViewSet
from apps.lessons.views import LessonViewSet
```

Replace the final `urlpatterns` block with:

```python
module_list = ModuleViewSet.as_view({'get': 'list', 'post': 'create'})
module_detail = ModuleViewSet.as_view({
    'get': 'retrieve', 'put': 'update', 'patch': 'partial_update', 'delete': 'destroy'})
nested_lesson_list = LessonViewSet.as_view({'get': 'list', 'post': 'create'})
nested_lesson_detail = LessonViewSet.as_view({
    'get': 'retrieve', 'put': 'update', 'patch': 'partial_update', 'delete': 'destroy'})

urlpatterns = router.urls + [
    path('auth/register/', RegisterView.as_view(), name='register'),
    path('courses/<slug:course_slug>/modules/', module_list, name='course-module-list'),
    path('courses/<slug:course_slug>/modules/<uuid:pk>/', module_detail, name='course-module-detail'),
    path('courses/<slug:course_slug>/modules/<uuid:module_id>/lessons/',
         nested_lesson_list, name='course-lesson-list'),
    path('courses/<slug:course_slug>/modules/<uuid:module_id>/lessons/<uuid:pk>/',
         nested_lesson_detail, name='course-lesson-detail'),
]
```

- [ ] **Step 1.6: Run tests to verify they pass**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_authoring.py -q`
Expected: all PASS.

- [ ] **Step 1.7: Checkpoint — full suite still green**

Run: `venv\Scripts\python.exe -m pytest tests/ -q`
Expected: no new failures (baseline: 186 passing).

---
### Task 2: Enrollment teacher visibility + guarded approve/suspend

Today `EnrollmentViewSet.get_queryset` shows admins everything and everyone else only their own rows — a teacher cannot see their course roster. Worse, `approve`/`suspend` have no role check at all (any authenticated user who can reach the object can call them).

**Files:**
- Test: `tests/test_teach_enrollments.py` (create)
- Modify: `apps/courses/views.py` (`EnrollmentViewSet`)

- [ ] **Step 2.1: Write the failing tests**

Create `tests/test_teach_enrollments.py`:

```python
"""Teacher visibility + guards on the enrollments API."""
import pytest
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.courses.models import Course, Enrollment

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher():
    return User.objects.create_user(email='t1@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def other_teacher():
    return User.objects.create_user(email='t2@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def student():
    return User.objects.create_user(email='s1@passmark.online', password='pw12345!', role='student')


@pytest.fixture
def course(teacher):
    return Course.objects.create(title='C', slug='c-course', description='d',
                                 instructor=teacher, status='published', level='beginner')


@pytest.fixture
def enrollment(course, student):
    return Enrollment.objects.create(course=course, student=student, status='pending')


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def test_teacher_sees_own_course_enrollments(teacher, enrollment):
    res = client_for(teacher).get('/api/v1/enrollments/')
    assert res.status_code == 200
    ids = [e['id'] for e in (res.data.get('results') or res.data)]
    assert str(enrollment.id) in [str(i) for i in ids]


def test_other_teacher_does_not_see_them(other_teacher, enrollment):
    res = client_for(other_teacher).get('/api/v1/enrollments/')
    ids = [str(e['id']) for e in (res.data.get('results') or res.data)]
    assert str(enrollment.id) not in ids


def test_owner_teacher_approves(teacher, enrollment):
    res = client_for(teacher).post(f'/api/v1/enrollments/{enrollment.id}/approve/')
    assert res.status_code == 200
    enrollment.refresh_from_db()
    assert enrollment.status == 'active'


def test_other_teacher_cannot_approve(other_teacher, enrollment):
    res = client_for(other_teacher).post(f'/api/v1/enrollments/{enrollment.id}/approve/')
    assert res.status_code in (403, 404)   # 404 acceptable: object not in their queryset
    enrollment.refresh_from_db()
    assert enrollment.status == 'pending'


def test_student_cannot_approve_own(student, enrollment):
    res = client_for(student).post(f'/api/v1/enrollments/{enrollment.id}/approve/')
    assert res.status_code == 403
    enrollment.refresh_from_db()
    assert enrollment.status == 'pending'
```

- [ ] **Step 2.2: Run tests to verify they fail**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_enrollments.py -q`
Expected: FAIL — teacher list empty, student approve returns 200 (the bug).

- [ ] **Step 2.3: Implement scoping + guards**

In `apps/courses/views.py`, `EnrollmentViewSet` — replace `get_queryset`, `approve`, and `suspend` with:

```python
    def get_queryset(self):
        user = self.request.user
        if user.has_role_or_above('admin'):
            return Enrollment.objects.all()
        if user.has_role_or_above('teacher'):
            return Enrollment.objects.filter(
                Q(student=user) | Q(course__instructor=user)
            ).distinct()
        return Enrollment.objects.filter(student=user)

    def _can_manage(self, enrollment):
        user = self.request.user
        return (user.has_role_or_above('admin')
                or enrollment.course.instructor_id == user.id)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        """Approve a pending enrollment (course instructor or admin only)."""
        enrollment = self.get_object()
        if not self._can_manage(enrollment):
            return Response({"detail": "Only the course instructor can do this."},
                            status=status.HTTP_403_FORBIDDEN)
        enrollment.status = 'active'
        enrollment.save()
        return Response({"detail": "Enrollment approved."})

    @action(detail=True, methods=['post'])
    def suspend(self, request, pk=None):
        """Suspend an enrollment (course instructor or admin only)."""
        enrollment = self.get_object()
        if not self._can_manage(enrollment):
            return Response({"detail": "Only the course instructor can do this."},
                            status=status.HTTP_403_FORBIDDEN)
        enrollment.status = 'suspended'
        enrollment.save()
        return Response({"detail": "Enrollment suspended."})
```

(`Q` is already imported at the top of the file: `from django.db.models import Q, Avg, Count`.)

- [ ] **Step 2.4: Run tests to verify they pass**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_enrollments.py -q`
Expected: all PASS.

- [ ] **Step 2.5: Checkpoint — full suite**

Run: `venv\Scripts\python.exe -m pytest tests/ -q`
Expected: no new failures. (If an existing test asserted that any student could approve, that test encoded the bug — update it to authenticate as the instructor.)

---

### Task 3: Grading backend — submission scoping, `return_for_revision`, quiz-attempt scoping

**Files:**
- Test: `tests/test_teach_grading.py` (create)
- Modify: `apps/assignments/models.py`, `apps/assignments/views.py`, `apps/assignments/serializers.py`, `apps/quizzes/views.py`
- Generate: migration via `makemigrations assignments`

- [ ] **Step 3.1: Write the failing tests**

Create `tests/test_teach_grading.py`:

```python
"""Grading workflow API tests: scoping, grading guard, return_for_revision."""
import pytest
from django.utils import timezone
from datetime import timedelta
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.courses.models import Course
from apps.assignments.models import Assignment, AssignmentSubmission

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher():
    return User.objects.create_user(email='gt1@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def other_teacher():
    return User.objects.create_user(email='gt2@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def student():
    return User.objects.create_user(email='gs1@passmark.online', password='pw12345!', role='student')


@pytest.fixture
def course(teacher):
    return Course.objects.create(title='G', slug='g-course', description='d',
                                 instructor=teacher, status='published', level='beginner')


@pytest.fixture
def assignment(course):
    return Assignment.objects.create(
        course=course, title='HW 1', description='d',
        due_date=timezone.now() + timedelta(days=7), is_published=True)


@pytest.fixture
def submission(assignment, student):
    return AssignmentSubmission.objects.create(
        assignment=assignment, student=student, text_submission='my work')


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def test_owner_teacher_sees_submission(teacher, submission):
    res = client_for(teacher).get('/api/v1/assignment-submissions/?pending=true')
    ids = [str(s['id']) for s in (res.data.get('results') or res.data)]
    assert str(submission.id) in ids


def test_other_teacher_does_not_see_submission(other_teacher, submission):
    res = client_for(other_teacher).get('/api/v1/assignment-submissions/')
    ids = [str(s['id']) for s in (res.data.get('results') or res.data)]
    assert str(submission.id) not in ids


def test_owner_grades(teacher, submission):
    res = client_for(teacher).post(
        f'/api/v1/assignment-submissions/{submission.id}/grade/',
        {'score': 88, 'feedback': 'Good'}, format='json')
    assert res.status_code == 200
    submission.refresh_from_db()
    assert submission.status == 'graded'
    assert float(submission.score) == 88


def test_other_teacher_cannot_grade(other_teacher, submission):
    res = client_for(other_teacher).post(
        f'/api/v1/assignment-submissions/{submission.id}/grade/',
        {'score': 1}, format='json')
    assert res.status_code in (403, 404)


def test_return_for_revision(teacher, submission):
    res = client_for(teacher).post(
        f'/api/v1/assignment-submissions/{submission.id}/return_for_revision/',
        {'feedback': 'Please redo section 2'}, format='json')
    assert res.status_code == 200
    submission.refresh_from_db()
    assert submission.status == 'returned'
    assert submission.feedback == 'Please redo section 2'


def test_student_cannot_return(student, submission):
    res = client_for(student).post(
        f'/api/v1/assignment-submissions/{submission.id}/return_for_revision/',
        {'feedback': 'x'}, format='json')
    assert res.status_code == 403
```

- [ ] **Step 3.2: Run tests to verify they fail**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_grading.py -q`
Expected: FAIL — `return_for_revision` 404 (no such route), other-teacher visibility test fails (teachers currently see ALL submissions).

- [ ] **Step 3.3: Add the `returned` status**

In `apps/assignments/models.py`, `AssignmentSubmission` — extend the status constants/choices:

```python
    STATUS_SUBMITTED = 'submitted'
    STATUS_GRADING = 'grading'
    STATUS_GRADED = 'graded'
    STATUS_LATE = 'late'
    STATUS_RESUBMITTED = 'resubmitted'
    STATUS_RETURNED = 'returned'

    STATUS_CHOICES = [
        (STATUS_SUBMITTED, 'Submitted'),
        (STATUS_GRADING, 'Grading'),
        (STATUS_GRADED, 'Graded'),
        (STATUS_LATE, 'Late'),
        (STATUS_RESUBMITTED, 'Resubmitted'),
        (STATUS_RETURNED, 'Returned for revision'),
    ]
```

- [ ] **Step 3.4: Generate the migration**

Run: `venv\Scripts\python.exe manage.py makemigrations assignments`
Expected output: `Alter field status on assignmentsubmission`.
Then: `venv\Scripts\python.exe manage.py migrate assignments`

- [ ] **Step 3.5: Scope + guard the submission viewset**

In `apps/assignments/views.py` — add `Q` import at top:

```python
from django.db.models import Q
```

In `AssignmentSubmissionViewSet`, replace `get_queryset` and the `grade` action, and add `return_for_revision`:

```python
    PENDING_STATUSES = ['submitted', 'late', 'resubmitted']

    def get_queryset(self):
        user = self.request.user
        if user.has_role_or_above('admin'):
            qs = AssignmentSubmission.objects.all()
        elif user.has_role_or_above('teacher'):
            qs = AssignmentSubmission.objects.filter(
                Q(student=user) | Q(assignment__course__instructor=user)
            ).distinct()
        else:
            qs = AssignmentSubmission.objects.filter(student=user)
        if self.request.query_params.get('pending') == 'true':
            qs = qs.filter(status__in=self.PENDING_STATUSES)
        return qs.select_related('assignment', 'assignment__course', 'student')

    def _can_grade(self, submission):
        user = self.request.user
        return (user.has_role_or_above('admin')
                or submission.assignment.course.instructor_id == user.id)

    @action(detail=True, methods=['post'])
    def grade(self, request, pk=None):
        """Grade an assignment submission (course instructor or admin)."""
        submission = self.get_object()
        if not self._can_grade(submission):
            return Response({"detail": "Only the course instructor can grade this."},
                            status=status.HTTP_403_FORBIDDEN)
        serializer = AssignmentGradeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        submission.score = serializer.validated_data['score']
        submission.rubric_scores = serializer.validated_data.get('rubric_scores', {})
        submission.feedback = serializer.validated_data.get('feedback', '')
        submission.graded_by = request.user
        submission.graded_at = timezone.now()
        submission.status = AssignmentSubmission.STATUS_GRADED
        submission.calculate_grade()

        return Response(AssignmentSubmissionSerializer(submission).data)

    @action(detail=True, methods=['post'])
    def return_for_revision(self, request, pk=None):
        """Send a submission back to the student with feedback."""
        submission = self.get_object()
        if not self._can_grade(submission):
            return Response({"detail": "Only the course instructor can do this."},
                            status=status.HTTP_403_FORBIDDEN)
        submission.feedback = request.data.get('feedback', '')
        submission.status = AssignmentSubmission.STATUS_RETURNED
        submission.graded_by = request.user
        submission.save(update_fields=['feedback', 'status', 'graded_by'])
        return Response(AssignmentSubmissionSerializer(submission).data)
```

Also extend `filterset_fields` on the class so the grading page can filter by course:

```python
    filterset_fields = ['assignment', 'status', 'is_late', 'assignment__course']
```

And in `get_permissions`, route the new action through the teacher check:

```python
        elif self.action in ['grade', 'return_for_revision']:
            return [IsTeacherOrAbove()]
```

- [ ] **Step 3.6: Add course fields to the submission serializer**

In `apps/assignments/serializers.py`, `AssignmentSubmissionSerializer` — add three declared fields below `graded_by_name`:

```python
    course_title = serializers.CharField(source='assignment.course.title', read_only=True)
    course_slug = serializers.CharField(source='assignment.course.slug', read_only=True)
    max_score = serializers.DecimalField(source='assignment.max_score', max_digits=5,
                                         decimal_places=2, read_only=True)
```

and add `'course_title', 'course_slug', 'max_score',` to `Meta.fields` (after `'assignment_title',`).

Also in `apps/quizzes/serializers.py`, `QuizAttemptSerializer` — add two declared fields below `student_name` (the grading page's course filter needs them on quiz rows too):

```python
    course_title = serializers.CharField(source='quiz.course.title', read_only=True)
    course_slug = serializers.CharField(source='quiz.course.slug', read_only=True)
```

and add `'course_title', 'course_slug',` to its `Meta.fields` (after `'quiz_title',`).

- [ ] **Step 3.7: Scope quiz attempts the same way**

In `apps/quizzes/views.py`, `QuizAttemptViewSet` — replace `get_queryset` and guard `grade`:

```python
    def get_queryset(self):
        user = self.request.user
        if user.has_role_or_above('admin'):
            return QuizAttempt.objects.all()
        if user.has_role_or_above('teacher'):
            from django.db.models import Q
            return QuizAttempt.objects.filter(
                Q(student=user) | Q(quiz__course__instructor=user)
            ).distinct()
        return QuizAttempt.objects.filter(student=user)
```

At the top of the `grade` action body (before the serializer line), insert:

```python
        user = request.user
        if not (user.has_role_or_above('admin')
                or attempt.quiz.course.instructor_id == user.id):
            return Response({"detail": "Only the course instructor can grade this."},
                            status=status.HTTP_403_FORBIDDEN)
```

(`attempt = self.get_object()` stays as the first line; the guard goes right after it. Add `from rest_framework import status` to imports if not present.)

- [ ] **Step 3.8: Run tests to verify they pass**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_grading.py -q`
Expected: all PASS.

- [ ] **Step 3.9: Checkpoint — full suite**

Run: `venv\Scripts\python.exe -m pytest tests/ -q`
Expected: no new failures. (Existing tests that relied on any-teacher seeing all submissions/attempts encode the old leak — re-point them at the owning instructor.)

---
### Task 4: Course actions — `mine`, `unpublish`, `duplicate`

**Files:**
- Test: `tests/test_teach_courses.py` (create)
- Modify: `apps/courses/views.py` (`CourseViewSet`)

- [ ] **Step 4.1: Write the failing tests**

Create `tests/test_teach_courses.py`:

```python
"""Teacher course-management API tests: mine, unpublish, duplicate."""
import pytest
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.courses.models import Course
from apps.modules.models import Module
from apps.lessons.models import Lesson

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher():
    return User.objects.create_user(email='ct1@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def other_teacher():
    return User.objects.create_user(email='ct2@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def student():
    return User.objects.create_user(email='cs1@passmark.online', password='pw12345!', role='student')


@pytest.fixture
def draft_course(teacher):
    return Course.objects.create(title='Draft C', slug='draft-c', description='d',
                                 instructor=teacher, status='draft', level='beginner')


@pytest.fixture
def published_course(teacher):
    c = Course.objects.create(title='Pub C', slug='pub-c', description='d',
                              instructor=teacher, status='published', level='beginner')
    m = Module.objects.create(course=c, title='M1', slug='m1', order=0)
    Lesson.objects.create(module=m, title='L1', content_type='text', order=0)
    return c


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def test_mine_includes_drafts(teacher, draft_course, published_course):
    res = client_for(teacher).get('/api/v1/courses/mine/')
    assert res.status_code == 200
    slugs = [c['slug'] for c in res.data]
    assert 'draft-c' in slugs and 'pub-c' in slugs


def test_mine_excludes_other_teachers_courses(other_teacher, draft_course):
    res = client_for(other_teacher).get('/api/v1/courses/mine/')
    assert 'draft-c' not in [c['slug'] for c in res.data]


def test_mine_forbidden_for_students(student):
    res = client_for(student).get('/api/v1/courses/mine/')
    assert res.status_code == 403


def test_unpublish(teacher, published_course):
    res = client_for(teacher).post(f'/api/v1/courses/{published_course.slug}/unpublish/')
    assert res.status_code == 200
    published_course.refresh_from_db()
    assert published_course.status == 'draft'


def test_unpublish_requires_ownership(other_teacher, published_course):
    res = client_for(other_teacher).post(f'/api/v1/courses/{published_course.slug}/unpublish/')
    assert res.status_code == 403


def test_duplicate_copies_curriculum(teacher, published_course):
    res = client_for(teacher).post(f'/api/v1/courses/{published_course.slug}/duplicate/')
    assert res.status_code == 201
    new_slug = res.data['slug']
    assert new_slug.startswith('pub-c-copy')
    copy = Course.objects.get(slug=new_slug)
    assert copy.status == 'draft'
    assert copy.instructor == teacher
    assert copy.modules.count() == 1
    assert copy.modules.first().lessons.count() == 1
    # original untouched
    published_course.refresh_from_db()
    assert published_course.modules.count() == 1


def test_duplicate_twice_gets_unique_slugs(teacher, published_course):
    c = client_for(teacher)
    first = c.post(f'/api/v1/courses/{published_course.slug}/duplicate/')
    second = c.post(f'/api/v1/courses/{published_course.slug}/duplicate/')
    assert first.data['slug'] != second.data['slug']
```

- [ ] **Step 4.2: Run tests to verify they fail**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_courses.py -q`
Expected: FAIL — 404 on `/mine/`, `/unpublish/`, `/duplicate/`.

- [ ] **Step 4.3: Implement the actions**

In `apps/courses/views.py`. First add `uuid` to the imports at the top of the file:

```python
import uuid as uuid_lib
import itertools
```

In `CourseViewSet.get_permissions`, extend the publish branch:

```python
        elif self.action in ['publish', 'archive', 'unpublish', 'duplicate']:
            return [CanManageCourse()]
```

and add a branch for the new list actions (before the final `return [AllowAny()]`):

```python
        elif self.action in ['mine', 'teaching_summary']:
            return [IsTeacherOrAbove()]
```

Add the actions to `CourseViewSet` (next to `publish`/`archive`):

```python
    @action(detail=False, methods=['get'])
    def mine(self, request):
        """Courses I teach (all statuses) with management stats."""
        user = request.user
        if user.has_role_or_above('admin'):
            qs = Course.objects.all()
        else:
            qs = Course.objects.filter(instructor=user)
        qs = qs.select_related('category').order_by('-updated_at')

        from apps.assignments.models import AssignmentSubmission
        data = []
        for c in qs:
            enr = c.enrollments
            data.append({
                'id': str(c.id),
                'title': c.title,
                'slug': c.slug,
                'status': c.status,
                'level': c.level,
                'thumbnail': c.thumbnail.url if c.thumbnail else None,
                'category_name': c.category.name if c.category_id else None,
                'updated_at': c.updated_at,
                'students_active': enr.filter(status='active').count(),
                'students_pending': enr.filter(status='pending').count(),
                'avg_progress': round(float(
                    enr.aggregate(a=Avg('progress_percentage'))['a'] or 0), 1),
                'module_count': c.modules.count(),
                'pending_submissions': AssignmentSubmission.objects.filter(
                    assignment__course=c,
                    status__in=['submitted', 'late', 'resubmitted']).count(),
            })
        return Response(data)

    @action(detail=True, methods=['post'])
    def unpublish(self, request, slug=None):
        """Send a published course back to draft."""
        course = self.get_object()
        course.status = Course.STATUS_DRAFT
        course.save()
        return Response({"detail": "Course unpublished."})

    @action(detail=True, methods=['post'])
    def duplicate(self, request, slug=None):
        """Deep-copy a course (modules + lessons) as a new draft owned by the caller."""
        course = self.get_object()

        base_slug = f"{course.slug}-copy"
        new_slug = base_slug
        for n in itertools.count(2):
            if not Course.objects.filter(slug=new_slug).exists():
                break
            new_slug = f"{base_slug}-{n}"

        old_modules = list(course.modules.all().order_by('order'))

        new_course = Course.objects.get(pk=course.pk)   # fresh instance to mutate
        new_course.pk = uuid_lib.uuid4()
        new_course._state.adding = True
        new_course.title = f"{course.title} (Copy)"
        new_course.slug = new_slug
        new_course.status = Course.STATUS_DRAFT
        new_course.instructor = request.user
        new_course.published_at = None
        new_course.total_students = 0
        new_course.save(force_insert=True)

        for m in old_modules:
            old_lessons = list(m.lessons.all().order_by('order'))
            m.pk = uuid_lib.uuid4()
            m._state.adding = True
            m.course = new_course
            m.save(force_insert=True)
            for lesson in old_lessons:
                lesson.pk = uuid_lib.uuid4()
                lesson._state.adding = True
                lesson.module = m
                lesson.save(force_insert=True)

        return Response(CourseDetailSerializer(new_course, context={'request': request}).data,
                        status=status.HTTP_201_CREATED)
```

Notes for the implementer:
- The UUID PKs get defaults in `__init__`, not at save, so `pk = None` would INSERT a NULL id — that's why each copy assigns `uuid_lib.uuid4()` explicitly and uses `force_insert=True`.
- FileFields (thumbnail, lesson videos/PDFs) are copied by reference (same storage path) — intentional per the spec.
- `mine` does a few count queries per course; teacher course counts are small, fine for SQLite dev.

- [ ] **Step 4.4: Run tests to verify they pass**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_courses.py -q`
Expected: all PASS.

- [ ] **Step 4.5: Checkpoint — full suite**

Run: `venv\Scripts\python.exe -m pytest tests/ -q`

---

### Task 5: `teaching_summary` dashboard endpoint

One aggregate call powering the `/teach/` dashboard: cards, grading-queue preview, recent activity, upcoming sessions.

**Files:**
- Test: `tests/test_teach_summary.py` (create)
- Modify: `apps/courses/views.py` (`CourseViewSet`) — permissions branch was already added in Task 4.

- [ ] **Step 5.1: Write the failing tests**

Create `tests/test_teach_summary.py`:

```python
"""teaching_summary endpoint tests."""
import pytest
from datetime import timedelta
from django.utils import timezone
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.courses.models import Course, Enrollment
from apps.assignments.models import Assignment, AssignmentSubmission
from apps.livestreams.models import LiveStream

pytestmark = pytest.mark.django_db


@pytest.fixture
def teacher():
    return User.objects.create_user(email='ts1@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def student():
    return User.objects.create_user(email='ts-s@passmark.online', password='pw12345!', role='student')


@pytest.fixture
def course(teacher):
    return Course.objects.create(title='S', slug='s-course', description='d',
                                 instructor=teacher, status='published', level='beginner')


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def test_summary_counts(teacher, student, course):
    Enrollment.objects.create(course=course, student=student, status='active')
    a = Assignment.objects.create(course=course, title='HW', description='d',
                                  due_date=timezone.now() + timedelta(days=3),
                                  is_published=True)
    AssignmentSubmission.objects.create(assignment=a, student=student, text_submission='x')
    LiveStream.objects.create(course=course, instructor=teacher, title='Live 1',
                              scheduled_at=timezone.now() + timedelta(days=1))

    res = client_for(teacher).get('/api/v1/courses/teaching_summary/')
    assert res.status_code == 200
    cards = res.data['cards']
    assert cards['active_courses'] == 1
    assert cards['total_students'] == 1
    assert cards['pending_grading'] == 1
    assert cards['upcoming_sessions'] >= 1
    assert len(res.data['grading_queue']) == 1
    assert res.data['grading_queue'][0]['kind'] == 'assignment'
    assert any(i['type'] == 'enrollment' for i in res.data['recent_activity'])
    assert any(i['type'] == 'submission' for i in res.data['recent_activity'])


def test_summary_excludes_other_teachers_data(course, student):
    other = User.objects.create_user(email='ts2@passmark.online', password='pw12345!', role='teacher')
    Enrollment.objects.create(course=course, student=student, status='active')
    res = client_for(other).get('/api/v1/courses/teaching_summary/')
    assert res.status_code == 200
    assert res.data['cards']['total_students'] == 0


def test_summary_forbidden_for_students(student):
    res = client_for(student).get('/api/v1/courses/teaching_summary/')
    assert res.status_code == 403
```

- [ ] **Step 5.2: Run tests to verify they fail**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_summary.py -q`
Expected: FAIL — 404 (action doesn't exist).

- [ ] **Step 5.3: Implement `teaching_summary`**

In `apps/courses/views.py` add to the imports at the top:

```python
from datetime import timedelta
```

Add to `CourseViewSet`:

```python
    @action(detail=False, methods=['get'])
    def teaching_summary(self, request):
        """Aggregate for the instructor dashboard: cards, grading queue,
        recent activity, upcoming sessions (next 7 days)."""
        from apps.assignments.models import AssignmentSubmission
        from apps.quizzes.models import QuizAttempt
        from apps.lessons.models import LessonDiscussion
        from apps.livestreams.models import LiveStream
        from apps.schedule.models import CalendarEvent

        user = request.user
        if user.has_role_or_above('admin'):
            my_courses = Course.objects.all()
        else:
            my_courses = Course.objects.filter(instructor=user)
        course_ids = list(my_courses.values_list('id', flat=True))

        enrollments = Enrollment.objects.filter(course_id__in=course_ids)
        pending_subs = AssignmentSubmission.objects.filter(
            assignment__course_id__in=course_ids,
            status__in=['submitted', 'late', 'resubmitted'],
        ).select_related('student', 'assignment', 'assignment__course')
        pending_quiz = QuizAttempt.objects.filter(
            quiz__course_id__in=course_ids, status='completed',
        ).select_related('student', 'quiz', 'quiz__course')

        # ── Upcoming (7 days) ─────────────────────────────────
        now = timezone.now()
        week = now + timedelta(days=7)
        upcoming = []
        for s in LiveStream.objects.filter(
                course_id__in=course_ids, status='scheduled',
                scheduled_at__gte=now, scheduled_at__lte=week,
        ).select_related('course').order_by('scheduled_at')[:10]:
            upcoming.append({'kind': 'livestream', 'title': s.title,
                             'course': s.course.title, 'start': s.scheduled_at,
                             'url': '/live/host/'})
        for e in CalendarEvent.objects.filter(
                course_id__in=course_ids, start__gte=now, start__lte=week,
        ).select_related('course').order_by('start')[:10]:
            upcoming.append({'kind': 'event', 'title': e.title,
                             'course': e.course.title if e.course_id else None,
                             'start': e.start, 'url': e.url or '/calendar/'})
        upcoming.sort(key=lambda x: x['start'])
        upcoming = upcoming[:10]

        # ── Grading queue preview (5 oldest) ──────────────────
        queue = []
        for s in pending_subs.order_by('submitted_at')[:5]:
            queue.append({'id': str(s.id), 'kind': 'assignment',
                          'student': s.student.get_full_name() or s.student.email,
                          'title': s.assignment.title,
                          'course': s.assignment.course.title,
                          'submitted_at': s.submitted_at})
        for a in pending_quiz.order_by('submitted_at')[:5]:
            queue.append({'id': str(a.id), 'kind': 'quiz',
                          'student': a.student.get_full_name() or a.student.email,
                          'title': a.quiz.title,
                          'course': a.quiz.course.title,
                          'submitted_at': a.submitted_at})
        queue.sort(key=lambda x: (x['submitted_at'] is None, x['submitted_at']))
        queue = queue[:5]

        # ── Recent activity (10 newest) ───────────────────────
        activity = []
        for e in enrollments.select_related('student', 'course').order_by('-enrolled_at')[:5]:
            activity.append({'type': 'enrollment', 'at': e.enrolled_at,
                             'who': e.student.get_full_name() or e.student.email,
                             'what': f'enrolled in {e.course.title}',
                             'url': f'/teach/courses/{e.course.slug}/students/'})
        for s in AssignmentSubmission.objects.filter(
                assignment__course_id__in=course_ids,
        ).select_related('student', 'assignment').order_by('-submitted_at')[:5]:
            activity.append({'type': 'submission', 'at': s.submitted_at,
                             'who': s.student.get_full_name() or s.student.email,
                             'what': f'submitted {s.assignment.title}',
                             'url': '/teach/grading/'})
        for d in LessonDiscussion.objects.filter(
                lesson__module__course_id__in=course_ids,
        ).select_related('author', 'lesson').order_by('-created_at')[:5]:
            activity.append({'type': 'discussion', 'at': d.created_at,
                             'who': d.author.get_full_name() or d.author.email,
                             'what': f'posted on {d.lesson.title}',
                             'url': f'/lessons/{d.lesson_id}/'})
        activity.sort(key=lambda x: x['at'] or now, reverse=True)
        activity = activity[:10]

        return Response({
            'cards': {
                'active_courses': my_courses.filter(status='published').count(),
                'total_courses': my_courses.count(),
                'total_students': enrollments.filter(status='active')
                                             .values('student').distinct().count(),
                'pending_enrollments': enrollments.filter(status='pending').count(),
                'pending_grading': pending_subs.count() + pending_quiz.count(),
                'upcoming_sessions': len(upcoming),
            },
            'grading_queue': queue,
            'recent_activity': activity,
            'upcoming': upcoming,
        })
```

- [ ] **Step 5.4: Run tests to verify they pass**

Run: `venv\Scripts\python.exe -m pytest tests/test_teach_summary.py -q`
Expected: all PASS.

- [ ] **Step 5.5: Checkpoint — full suite**

Run: `venv\Scripts\python.exe -m pytest tests/ -q`
Expected: no new failures. Backend is done at this point.

---
### Task 6: Page routes, role-gated nav, dashboard banner

**Files:**
- Modify: `config/urls.py`, `templates/base.html`, `templates/dashboard/index.html`

- [ ] **Step 6.1: Add the page routes**

In `config/urls.py`, after the `path('attendance/', ...)` line in the frontend-pages block, add:

```python
    path('teach/',          page('teach/index.html'),    name='teach'),
    path('teach/courses/',  page('teach/courses.html'),  name='teach-courses'),
    path('teach/courses/<slug:slug>/builder/',  page('teach/builder.html'),  name='teach-builder'),
    path('teach/courses/<slug:slug>/students/', page('teach/students.html'), name='teach-students'),
    path('teach/grading/',  page('teach/grading.html'),  name='teach-grading'),
```

(The `page()` helper already accepts `**kwargs`, so the slug routes work unchanged.)

- [ ] **Step 6.2: Add the role-gated nav section**

In `templates/base.html`, directly after the Notifications `</a>` (the link ending around line 777, before `<!-- Learning -->`), insert:

```html
    <!-- Teaching (teachers and admins only) -->
    <template x-if="['teacher','admin','superadmin'].includes(userRole)">
      <div>
        <div class="al-section-label transition-all">Teaching</div>
        <a href="/teach/" data-tip="Teaching"
           class="al-nav-link {% block nav_teach %}{% endblock %}">
          <svg class="al-nav-icon w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8"><path d="M12 14l9-5-9-5-9 5 9 5z"/><path d="M12 14v7m-7-4.5v-5l7 3.5 7-3.5v5"/></svg>
          <span class="al-nav-text transition-all">Teaching</span>
        </a>
      </div>
    </template>
```

Notes: `userRole` is already set by the app shell (`this.userRole = u.role`). `<template x-if>` renders nothing until the role check passes, so students never see the section. Django renders the `{% block %}` inside the template tag fine — it's processed server-side before Alpine sees it.

- [ ] **Step 6.3: Add the teacher banner on the student dashboard**

In `templates/dashboard/index.html`, immediately after the closing `</div>` of the header block (line 25, after the Browse/AI buttons div closes), insert:

```html
  <!-- Teacher shortcut -->
  <template x-if="isTeacher">
    <a href="/teach/" class="card-hover flex items-center gap-3 mb-6 p-3.5 rounded-2xl bg-surface border border-border group">
      <div class="w-9 h-9 rounded-xl bg-amber/10 flex items-center justify-center shrink-0">
        <svg class="w-4.5 h-4.5 text-amber w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8"><path d="M12 14l9-5-9-5-9 5 9 5z"/><path d="M12 14v7m-7-4.5v-5l7 3.5 7-3.5v5"/></svg>
      </div>
      <div class="min-w-0 flex-1">
        <p class="text-sm font-semibold text-text group-hover:text-amber transition-colors">Teaching workspace</p>
        <p class="text-xs text-muted">Manage your courses, grading and students</p>
      </div>
      <svg class="w-4 h-4 text-muted shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M9 5l7 7-7 7"/></svg>
    </a>
  </template>
```

In the same file's `dashboard()` component, add the property and set it in `init()`:

```js
      isTeacher: false,
```

and inside `init()` right after `const user = Auth.getUser();`:

```js
        if (user) this.isTeacher = ['teacher', 'admin', 'superadmin'].includes(user.role);
```

(Note `init()` currently reads `Auth.getUser()` *after* the Continuity block — the `if (user)` greeting branch. Add the `isTeacher` line inside that existing `if (user) { ... }`.)

- [ ] **Step 6.4: Verify routes render**

Kill orphans, start the server, and check status codes:

```powershell
Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue | % { Stop-Process -Id $_.OwningProcess -Force }
Start-Process -WindowStyle Hidden venv\Scripts\python.exe -ArgumentList 'manage.py','runserver','8001','--noreload'
Start-Sleep 3
(Invoke-WebRequest http://127.0.0.1:8001/teach/ -UseBasicParsing).StatusCode
```

Expected: `200` (template 404s until Task 7 creates it — run this check after Task 7, or expect `TemplateDoesNotExist` now and move on).

---

### Task 7: `/teach/` dashboard page

**Files:**
- Create: `templates/teach/index.html`

- [ ] **Step 7.1: Create the template**

Create `templates/teach/index.html` with exactly this content:

```html
{% extends "base.html" %}
{% block title %}Teaching — PassMark Online{% endblock %}
{% block nav_teach %}nav-active{% endblock %}

{% block content %}
<div x-data="teachDash()" class="al-page py-8">

  <!-- Header + quick actions -->
  <div class="flex items-start justify-between mb-8 flex-wrap gap-4">
    <div>
      <p class="text-sm text-muted font-mono mb-1">Teaching workspace</p>
      <h1 class="font-display font-bold text-3xl text-text">Instructor Dashboard</h1>
    </div>
    <div class="flex gap-2 flex-wrap" role="group" aria-label="Quick actions">
      <a href="/teach/courses/?new=1" class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 transition-all">+ New Course</a>
      <a href="/live/host/" class="px-4 py-2 bg-surface border border-border rounded-xl text-sm text-muted2 hover:text-text hover:border-border2 transition-all">Start live class</a>
      <a href="/teach/grading/" class="px-4 py-2 bg-surface border border-border rounded-xl text-sm text-muted2 hover:text-text hover:border-border2 transition-all">Grading queue</a>
    </div>
  </div>

  <!-- Summary cards -->
  <div class="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-8">
    <a href="/teach/courses/" class="card-hover block bg-surface border border-border rounded-2xl p-5" aria-label="Active courses">
      <p class="text-xs font-mono text-muted uppercase tracking-widest mb-3">Active courses</p>
      <p class="font-display font-bold text-3xl text-text" x-text="cards.active_courses ?? '—'">—</p>
      <p class="text-xs text-muted mt-0.5"><span x-text="cards.total_courses ?? '—'"></span> total incl. drafts</p>
    </a>
    <div class="card-hover bg-surface border border-border rounded-2xl p-5">
      <p class="text-xs font-mono text-muted uppercase tracking-widest mb-3">Students</p>
      <p class="font-display font-bold text-3xl text-text" x-text="cards.total_students ?? '—'">—</p>
      <p class="text-xs text-muted mt-0.5"><span x-text="cards.pending_enrollments ?? 0"></span> pending approval</p>
    </div>
    <a href="/teach/grading/" class="card-hover block bg-surface border border-border rounded-2xl p-5" aria-label="Pending grading">
      <p class="text-xs font-mono text-muted uppercase tracking-widest mb-3">To grade</p>
      <p class="font-display font-bold text-3xl" :class="(cards.pending_grading||0) > 0 ? 'text-amber' : 'text-text'" x-text="cards.pending_grading ?? '—'">—</p>
      <p class="text-xs text-muted mt-0.5">submissions waiting</p>
    </a>
    <a href="/calendar/" class="card-hover block bg-surface border border-border rounded-2xl p-5" aria-label="Upcoming sessions">
      <p class="text-xs font-mono text-muted uppercase tracking-widest mb-3">Upcoming</p>
      <p class="font-display font-bold text-3xl text-text" x-text="cards.upcoming_sessions ?? '—'">—</p>
      <p class="text-xs text-muted mt-0.5">sessions next 7 days</p>
    </a>
  </div>

  <div class="grid lg:grid-cols-3 gap-6">
    <!-- Left 2/3: courses + grading -->
    <div class="lg:col-span-2 space-y-6">

      <div>
        <div class="flex items-center justify-between mb-3">
          <h2 class="font-display font-bold text-lg">My Courses</h2>
          <a href="/teach/courses/" class="text-sm text-sky hover:text-sky/80 transition-colors">Manage all →</a>
        </div>
        <div x-show="loading" class="space-y-3">
          <template x-for="i in 2"><div class="bg-surface border border-border rounded-2xl h-24 animate-pulse"></div></template>
        </div>
        <div class="space-y-3">
          <template x-for="c in courses.slice(0, 5)" :key="c.id">
            <div class="card-hover bg-surface border border-border rounded-2xl p-4">
              <div class="flex items-start justify-between gap-3 flex-wrap">
                <div class="min-w-0">
                  <div class="flex items-center gap-2">
                    <h3 class="font-semibold text-sm text-text truncate" x-text="c.title"></h3>
                    <span class="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded"
                          :class="{'bg-green/10 text-green': c.status==='published', 'bg-amber/10 text-amber': c.status==='draft', 'bg-border text-muted': c.status==='archived'}"
                          x-text="c.status"></span>
                  </div>
                  <p class="text-xs text-muted mt-1">
                    <span x-text="c.students_active"></span> students ·
                    <span x-text="c.avg_progress + '%'"></span> avg progress ·
                    <span x-text="c.pending_submissions"></span> to grade
                  </p>
                </div>
                <div class="flex gap-1.5 shrink-0">
                  <a :href="'/teach/courses/' + c.slug + '/builder/'" class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Builder</a>
                  <a :href="'/teach/courses/' + c.slug + '/students/'" class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Students</a>
                </div>
              </div>
            </div>
          </template>
        </div>
        <div x-show="!loading && courses.length === 0" x-cloak
             class="bg-surface border border-border border-dashed rounded-2xl p-8 text-center">
          <p class="text-sm text-muted mb-3">You don't teach any courses yet</p>
          <a href="/teach/courses/?new=1" class="inline-block px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 transition-all">Create your first course</a>
        </div>
      </div>

      <div>
        <div class="flex items-center justify-between mb-3">
          <h2 class="font-display font-bold text-lg">Grading Queue</h2>
          <a href="/teach/grading/" class="text-sm text-sky hover:text-sky/80 transition-colors">Open queue →</a>
        </div>
        <div class="bg-surface border border-border rounded-2xl divide-y divide-border">
          <template x-for="g in queue" :key="g.id">
            <a href="/teach/grading/" class="flex items-center gap-3 p-3.5 hover:bg-surf2 transition-colors">
              <span class="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded shrink-0"
                    :class="g.kind === 'quiz' ? 'bg-sky/10 text-sky' : 'bg-amber/10 text-amber'" x-text="g.kind"></span>
              <div class="min-w-0 flex-1">
                <p class="text-sm text-text truncate"><span class="font-medium" x-text="g.student"></span> · <span x-text="g.title"></span></p>
                <p class="text-xs text-muted truncate" x-text="g.course"></p>
              </div>
              <span class="text-xs text-muted shrink-0" x-text="ago(g.submitted_at)"></span>
            </a>
          </template>
          <div x-show="queue.length === 0" x-cloak class="p-5 text-center text-sm text-muted">Nothing waiting — all caught up 🎉</div>
        </div>
      </div>
    </div>

    <!-- Right sidebar -->
    <div class="space-y-5">
      <div class="bg-surface border border-border rounded-2xl p-5">
        <h2 class="font-display font-bold text-sm mb-3">Upcoming Classes</h2>
        <div class="space-y-3">
          <template x-for="(u, i) in upcoming" :key="i">
            <a :href="u.url" class="flex items-start gap-3 group">
              <div class="w-2 h-2 rounded-full mt-1.5 shrink-0" :class="u.kind === 'livestream' ? 'bg-amber' : 'bg-sky'"></div>
              <div class="min-w-0">
                <p class="text-sm text-text leading-snug truncate group-hover:text-sky transition-colors" x-text="u.title"></p>
                <p class="text-xs text-muted mt-0.5"><span x-text="u.course || ''"></span> · <span x-text="fmtDate(u.start)"></span></p>
              </div>
            </a>
          </template>
          <div x-show="upcoming.length === 0" x-cloak class="text-sm text-muted text-center py-1">No sessions scheduled</div>
        </div>
        <a href="/live/host/" class="mt-4 block text-center px-3 py-2 bg-amber/10 border border-amber/20 rounded-xl text-sm text-amber hover:bg-amber/20 transition-all">Schedule / start live class</a>
      </div>

      <div class="bg-surface border border-border rounded-2xl p-5">
        <h2 class="font-display font-bold text-sm mb-3">Recent Activity</h2>
        <div class="space-y-3">
          <template x-for="(a, i) in activity" :key="i">
            <a :href="a.url" class="flex items-start gap-3 group">
              <div class="w-2 h-2 rounded-full mt-1.5 shrink-0"
                   :class="{'bg-green': a.type==='enrollment', 'bg-amber': a.type==='submission', 'bg-sky': a.type==='discussion'}"></div>
              <div class="min-w-0">
                <p class="text-sm text-text leading-snug group-hover:text-sky transition-colors"><span class="font-medium" x-text="a.who"></span> <span x-text="a.what"></span></p>
                <p class="text-xs text-muted mt-0.5" x-text="ago(a.at)"></p>
              </div>
            </a>
          </template>
          <div x-show="activity.length === 0" x-cloak class="text-sm text-muted text-center py-1">No recent activity</div>
        </div>
      </div>

      <div class="bg-surface border border-border rounded-2xl p-5">
        <h2 class="font-display font-bold text-sm mb-3">Teaching Tools</h2>
        <div class="grid grid-cols-2 gap-2">
          <template x-for="t in tools" :key="t.href">
            <a :href="t.href" class="card-hover flex flex-col items-center gap-1.5 p-3 rounded-xl bg-surf2 border border-border/60 text-center">
              <span class="text-lg" x-text="t.icon" aria-hidden="true"></span>
              <span class="text-xs font-medium text-muted2" x-text="t.label"></span>
            </a>
          </template>
        </div>
      </div>
    </div>
  </div>
</div>
{% endblock %}

{% block extra_js %}
<script>
  function teachDash() {
    return {
      cards: {}, courses: [], queue: [], activity: [], upcoming: [],
      loading: true,
      tools: [
        { href: '/live/host/',  icon: '📡', label: 'Live Host' },
        { href: '/chat/',       icon: '💬', label: 'Chat' },
        { href: '/labs/',       icon: '🧪', label: 'Code Labs' },
        { href: '/calendar/',   icon: '📅', label: 'Calendar' },
        { href: '/library/',    icon: '📚', label: 'Library' },
        { href: '/ai-tutor/',   icon: '✨', label: 'AI Tutor' },
        { href: '/attendance/', icon: '✅', label: 'Attendance' },
        { href: '/polls/',      icon: '📊', label: 'Polls' },
      ],

      async init() {
        const u = Auth.getUser();
        if (!u || !['teacher', 'admin', 'superadmin'].includes(u.role)) {
          window.location.href = '/dashboard/';
          return;
        }
        await Promise.all([this.loadSummary(), this.loadCourses()]);
        this.loading = false;
      },

      async loadSummary() {
        try {
          const res = await Auth.apiFetch('/api/v1/courses/teaching_summary/');
          if (res && res.ok) {
            const d = await res.json();
            this.cards = d.cards || {};
            this.queue = d.grading_queue || [];
            this.activity = d.recent_activity || [];
            this.upcoming = d.upcoming || [];
          }
        } catch {}
      },

      async loadCourses() {
        try {
          const res = await Auth.apiFetch('/api/v1/courses/mine/');
          if (res && res.ok) this.courses = await res.json();
        } catch {}
      },

      ago(iso) {
        if (!iso) return '';
        const diff = (Date.now() - new Date(iso)) / 1000;
        if (diff < 60) return 'just now';
        if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
        if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
        return Math.floor(diff / 86400) + 'd ago';
      },

      fmtDate(iso) {
        if (!iso) return '';
        return new Date(iso).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
      },
    };
  }
</script>
{% endblock %}
```

- [ ] **Step 7.2: Verify in browser**

Restart the dev server (orphan-kill first), then:

```powershell
(Invoke-WebRequest http://127.0.0.1:8001/teach/ -UseBasicParsing).StatusCode
```

Expected: `200`. Full behavior (cards populate, student redirect) is covered by `teach_verify.py` in Task 12.

---
### Task 8: `/teach/courses/` course manager

**Files:**
- Create: `templates/teach/courses.html`

- [ ] **Step 8.1: Create the template**

Create `templates/teach/courses.html` with exactly this content:

```html
{% extends "base.html" %}
{% block title %}My Courses — PassMark Online{% endblock %}
{% block nav_teach %}nav-active{% endblock %}

{% block content %}
<div x-data="courseManager()" class="al-page py-8">

  <div class="flex items-start justify-between mb-6 flex-wrap gap-4">
    <div>
      <p class="text-sm text-muted font-mono mb-1"><a href="/teach/" class="hover:text-text">Teaching</a> / Courses</p>
      <h1 class="font-display font-bold text-3xl text-text">My Courses</h1>
    </div>
    <button @click="openCreate()" class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 transition-all">+ New Course</button>
  </div>

  <!-- Filters -->
  <div class="flex gap-2 mb-5 flex-wrap items-center">
    <input type="search" x-model="q" placeholder="Search my courses…" aria-label="Search courses"
           class="bg-surface border border-border rounded-xl px-3.5 py-2 text-sm text-text outline-none focus:border-sky w-64 max-w-full">
    <select x-model="statusFilter" aria-label="Filter by status"
            class="bg-surface border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
      <option value="">All statuses</option>
      <option value="draft">Draft</option>
      <option value="published">Published</option>
      <option value="archived">Archived</option>
    </select>
  </div>

  <div x-show="loading" class="space-y-3">
    <template x-for="i in 3"><div class="bg-surface border border-border rounded-2xl h-20 animate-pulse"></div></template>
  </div>

  <div class="space-y-3">
    <template x-for="c in filtered()" :key="c.id">
      <div class="card-hover bg-surface border border-border rounded-2xl p-4">
        <div class="flex items-start justify-between gap-3 flex-wrap">
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2 flex-wrap">
              <h3 class="font-semibold text-sm text-text" x-text="c.title"></h3>
              <span class="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded"
                    :class="{'bg-green/10 text-green': c.status==='published', 'bg-amber/10 text-amber': c.status==='draft', 'bg-border text-muted': c.status==='archived'}"
                    x-text="c.status"></span>
              <span class="text-xs text-muted" x-text="c.category_name || ''"></span>
            </div>
            <p class="text-xs text-muted mt-1">
              <span x-text="c.module_count"></span> modules ·
              <span x-text="c.students_active"></span> students
              <template x-if="c.students_pending > 0"><span class="text-amber"> · <span x-text="c.students_pending"></span> pending</span></template>
              · <span x-text="c.avg_progress + '%'"></span> avg progress
            </p>
          </div>
          <div class="flex gap-1.5 shrink-0 flex-wrap">
            <a :href="'/teach/courses/' + c.slug + '/builder/'" class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Builder</a>
            <a :href="'/teach/courses/' + c.slug + '/students/'" class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Students</a>
            <button @click="openEdit(c)" class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Edit</button>
            <button x-show="c.status !== 'published'" @click="doAction(c, 'publish')" class="px-2.5 py-1.5 text-xs rounded-lg bg-green/10 border border-green/20 text-green hover:bg-green/20 transition-colors">Publish</button>
            <button x-show="c.status === 'published'" @click="doAction(c, 'unpublish')" class="px-2.5 py-1.5 text-xs rounded-lg bg-amber/10 border border-amber/20 text-amber hover:bg-amber/20 transition-colors">Unpublish</button>
            <button @click="doAction(c, 'duplicate')" class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Duplicate</button>
            <button x-show="c.status !== 'archived'" @click="if (confirm('Archive “' + c.title + '”? Students keep access to past work.')) doAction(c, 'archive')"
                    class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted hover:text-red-500 transition-colors">Archive</button>
          </div>
        </div>
      </div>
    </template>
  </div>

  <div x-show="!loading && filtered().length === 0" x-cloak
       class="bg-surface border border-border border-dashed rounded-2xl p-10 text-center">
    <p class="text-sm text-muted mb-4" x-text="courses.length === 0 ? 'You don\'t teach any courses yet' : 'No courses match your filters'"></p>
    <button x-show="courses.length === 0" @click="openCreate()" class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 transition-all">Create your first course</button>
  </div>

  <!-- Create / Edit modal -->
  <div x-show="modal" x-cloak @keydown.escape.window="modal = false"
       class="fixed inset-0 z-[400] flex items-center justify-center p-4" role="dialog" aria-modal="true" :aria-label="editing ? 'Edit course' : 'New course'">
    <div class="absolute inset-0 bg-black/40" @click="modal = false"></div>
    <div class="relative bg-surface border border-border rounded-2xl w-full max-w-lg max-h-[90vh] overflow-y-auto p-6">
      <h2 class="font-display font-bold text-lg mb-4" x-text="editing ? 'Edit Course' : 'New Course'"></h2>
      <form @submit.prevent="save()" class="space-y-3">
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="cm-title">Title *</label>
          <input id="cm-title" x-model="form.title" required maxlength="255"
                 class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
        </div>
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="cm-short">Short description</label>
          <input id="cm-short" x-model="form.short_description" maxlength="255"
                 class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
        </div>
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="cm-desc">Description *</label>
          <textarea id="cm-desc" x-model="form.description" required rows="4"
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky"></textarea>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="cm-cat">Category</label>
            <select id="cm-cat" x-model="form.category"
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
              <option value="">— none —</option>
              <template x-for="cat in categories" :key="cat.id">
                <option :value="cat.id" x-text="cat.name"></option>
              </template>
            </select>
          </div>
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="cm-level">Level</label>
            <select id="cm-level" x-model="form.level"
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
              <option value="beginner">Beginner</option>
              <option value="intermediate">Intermediate</option>
              <option value="advanced">Advanced</option>
            </select>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="cm-lang">Language</label>
            <input id="cm-lang" x-model="form.language" maxlength="10"
                   class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
          </div>
          <label class="flex items-end gap-2 pb-2 text-sm text-text cursor-pointer">
            <input type="checkbox" x-model="form.is_free" class="accent-current"> Free course
          </label>
        </div>
        <p x-show="error" x-cloak class="text-sm text-red-500" x-text="error" role="alert"></p>
        <div class="flex justify-end gap-2 pt-2">
          <button type="button" @click="modal = false" class="px-4 py-2 bg-surf2 border border-border rounded-xl text-sm text-muted2 hover:text-text transition-colors">Cancel</button>
          <button type="submit" :disabled="saving" class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 disabled:opacity-50 transition-all"
                  x-text="saving ? 'Saving…' : (editing ? 'Save changes' : 'Create course')"></button>
        </div>
      </form>
    </div>
  </div>
</div>
{% endblock %}

{% block extra_js %}
<script>
  function courseManager() {
    return {
      courses: [], categories: [], loading: true,
      q: '', statusFilter: '',
      modal: false, editing: null, saving: false, error: '',
      form: {},

      async init() {
        const u = Auth.getUser();
        if (!u || !['teacher', 'admin', 'superadmin'].includes(u.role)) {
          window.location.href = '/dashboard/';
          return;
        }
        await Promise.all([this.load(), this.loadCategories()]);
        this.loading = false;
        if (new URLSearchParams(location.search).get('new') === '1') this.openCreate();
      },

      async load() {
        try {
          const res = await Auth.apiFetch('/api/v1/courses/mine/');
          if (res && res.ok) this.courses = await res.json();
        } catch {}
      },

      async loadCategories() {
        try {
          const res = await Auth.apiFetch('/api/v1/categories/?page_size=100');
          if (res && res.ok) {
            const d = await res.json();
            this.categories = d.results || d;
          }
        } catch {}
      },

      filtered() {
        const q = this.q.toLowerCase();
        return this.courses.filter(c =>
          (!this.statusFilter || c.status === this.statusFilter) &&
          (!q || c.title.toLowerCase().includes(q)));
      },

      openCreate() {
        this.editing = null;
        this.form = { title: '', short_description: '', description: '', category: '',
                      level: 'beginner', language: 'en', is_free: true };
        this.error = '';
        this.modal = true;
      },

      async openEdit(c) {
        this.editing = c;
        this.error = '';
        // Pull full detail so we edit current values, not list-row stubs
        try {
          const res = await Auth.apiFetch('/api/v1/courses/' + c.slug + '/');
          if (res && res.ok) {
            const d = await res.json();
            this.form = {
              title: d.title, short_description: d.short_description || '',
              description: d.description || '', category: d.category ? d.category.id : '',
              level: d.level || 'beginner', language: d.language || 'en',
              is_free: d.is_free !== false,
            };
            this.modal = true;
          }
        } catch {}
      },

      async save() {
        this.saving = true;
        this.error = '';
        const payload = { ...this.form };
        if (!payload.category) delete payload.category;
        try {
          const url = this.editing ? '/api/v1/courses/' + this.editing.slug + '/' : '/api/v1/courses/';
          const res = await Auth.apiFetch(url, {
            method: this.editing ? 'PATCH' : 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          if (res && res.ok) {
            this.modal = false;
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: this.editing ? 'Course updated' : 'Course created' } }));
            await this.load();
          } else {
            const d = res ? await res.json().catch(() => ({})) : {};
            this.error = Object.entries(d).map(([k, v]) => k + ': ' + (Array.isArray(v) ? v.join(' ') : v)).join(' · ') || 'Save failed';
          }
        } catch { this.error = 'Network error'; }
        this.saving = false;
      },

      async doAction(c, action) {
        const done = { publish: 'published', unpublish: 'unpublished',
                       archive: 'archived', duplicate: 'duplicated' };
        try {
          const res = await Auth.apiFetch('/api/v1/courses/' + c.slug + '/' + action + '/', { method: 'POST' });
          if (res && res.ok) {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: 'Course ' + done[action] } }));
            await this.load();
          } else {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: 'Action failed (' + (res ? res.status : '?') + ')' } }));
          }
        } catch {}
      },
    };
  }
</script>
{% endblock %}
```

Implementation notes:
- `Auth.apiFetch(url, opts)` — check its signature in `base.html` before assuming it merges `headers`; every other page passes options the same way (see `templates/chat/index.html` for POST examples). If it doesn't merge custom options, fall back to raw `fetch` with `Authorization: 'Bearer ' + localStorage.getItem('access_token')`.
- The `?new=1` query param auto-opens the create modal (the `/teach/` dashboard's "+ New Course" buttons link to it).

- [ ] **Step 8.2: Verify**

```powershell
(Invoke-WebRequest http://127.0.0.1:8001/teach/courses/ -UseBasicParsing).StatusCode
```

Expected: `200` (after server restart).

---
### Task 9: `/teach/courses/<slug>/builder/` curriculum builder

**Files:**
- Create: `templates/teach/builder.html`

- [ ] **Step 9.1: Create the template**

Create `templates/teach/builder.html` with exactly this content:

```html
{% extends "base.html" %}
{% block title %}Course Builder — PassMark Online{% endblock %}
{% block nav_teach %}nav-active{% endblock %}

{% block content %}
<div x-data="builder()" class="al-page py-8">

  <div class="flex items-start justify-between mb-6 flex-wrap gap-4">
    <div class="min-w-0">
      <p class="text-sm text-muted font-mono mb-1">
        <a href="/teach/" class="hover:text-text">Teaching</a> /
        <a href="/teach/courses/" class="hover:text-text">Courses</a> / Builder
      </p>
      <h1 class="font-display font-bold text-3xl text-text truncate" x-text="course.title || 'Course Builder'"></h1>
      <p class="text-sm text-muted mt-1"><span x-text="modules.length"></span> modules ·
        <span class="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded align-middle"
              :class="course.status==='published' ? 'bg-green/10 text-green' : 'bg-amber/10 text-amber'" x-text="course.status"></span></p>
    </div>
    <div class="flex gap-2">
      <a :href="'/courses/' + slug + '/'" target="_blank" class="px-4 py-2 bg-surface border border-border rounded-xl text-sm text-muted2 hover:text-text transition-all">View as student ↗</a>
      <button @click="openModuleModal()" class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 transition-all">+ Add Module</button>
    </div>
  </div>

  <div x-show="loading" class="space-y-3">
    <template x-for="i in 3"><div class="bg-surface border border-border rounded-2xl h-28 animate-pulse"></div></template>
  </div>

  <!-- Modules -->
  <div class="space-y-4">
    <template x-for="(m, mi) in modules" :key="m.id">
      <div class="bg-surface border border-border rounded-2xl">
        <div class="flex items-center gap-3 p-4 border-b border-border">
          <div class="flex flex-col gap-0.5">
            <button @click="moveModule(mi, -1)" :disabled="mi === 0" class="text-muted hover:text-text disabled:opacity-25" aria-label="Move module up">▲</button>
            <button @click="moveModule(mi, 1)" :disabled="mi === modules.length - 1" class="text-muted hover:text-text disabled:opacity-25" aria-label="Move module down">▼</button>
          </div>
          <div class="min-w-0 flex-1">
            <h2 class="font-semibold text-sm text-text" x-text="(mi + 1) + '. ' + m.title"></h2>
            <p class="text-xs text-muted" x-text="(m.lessons || []).length + ' lessons'"></p>
          </div>
          <div class="flex gap-1.5 shrink-0">
            <button @click="openLessonModal(m)" class="px-2.5 py-1.5 text-xs rounded-lg bg-sky/10 border border-sky/20 text-sky hover:bg-sky/20 transition-colors">+ Lesson</button>
            <button @click="openModuleModal(m)" class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Edit</button>
            <button @click="if (confirm('Delete module “' + m.title + '” and all its lessons?')) deleteModule(m)"
                    class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted hover:text-red-500 transition-colors">Delete</button>
          </div>
        </div>
        <div class="divide-y divide-border/60">
          <template x-for="(l, li) in (m.lessons || [])" :key="l.id">
            <div class="flex items-center gap-3 px-4 py-2.5">
              <div class="flex flex-col gap-0.5">
                <button @click="moveLesson(m, li, -1)" :disabled="li === 0" class="text-muted hover:text-text disabled:opacity-25 text-xs" aria-label="Move lesson up">▲</button>
                <button @click="moveLesson(m, li, 1)" :disabled="li === m.lessons.length - 1" class="text-muted hover:text-text disabled:opacity-25 text-xs" aria-label="Move lesson down">▼</button>
              </div>
              <span class="text-base shrink-0" x-text="typeIcon(l.content_type)" aria-hidden="true"></span>
              <div class="min-w-0 flex-1">
                <p class="text-sm text-text truncate" x-text="l.title"></p>
                <p class="text-xs text-muted"><span x-text="l.content_type"></span><template x-if="l.duration_minutes"><span> · <span x-text="l.duration_minutes"></span> min</span></template></p>
              </div>
              <span class="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded shrink-0"
                    :class="l.is_published ? 'bg-green/10 text-green' : 'bg-amber/10 text-amber'"
                    x-text="l.is_published ? 'live' : 'draft'"></span>
              <div class="flex gap-1.5 shrink-0">
                <a :href="'/lessons/' + l.id + '/'" target="_blank" class="px-2 py-1 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Preview</a>
                <button @click="openLessonModal(m, l)" class="px-2 py-1 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Edit</button>
                <button @click="togglePublish(m, l)" class="px-2 py-1 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors"
                        x-text="l.is_published ? 'Unpublish' : 'Publish'"></button>
                <button @click="if (confirm('Delete lesson “' + l.title + '”?')) deleteLesson(m, l)"
                        class="px-2 py-1 text-xs rounded-lg bg-surf2 border border-border text-muted hover:text-red-500 transition-colors">Del</button>
              </div>
            </div>
          </template>
          <div x-show="(m.lessons || []).length === 0" class="px-4 py-3 text-sm text-muted">No lessons yet — add the first one.</div>
        </div>
      </div>
    </template>
  </div>

  <div x-show="!loading && modules.length === 0" x-cloak
       class="bg-surface border border-border border-dashed rounded-2xl p-10 text-center">
    <p class="text-sm text-muted mb-4">No modules yet — structure your course by adding the first module.</p>
    <button @click="openModuleModal()" class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 transition-all">+ Add Module</button>
  </div>

  <!-- Module modal -->
  <div x-show="moduleModal" x-cloak @keydown.escape.window="moduleModal = false"
       class="fixed inset-0 z-[400] flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="Module editor">
    <div class="absolute inset-0 bg-black/40" @click="moduleModal = false"></div>
    <div class="relative bg-surface border border-border rounded-2xl w-full max-w-md p-6">
      <h2 class="font-display font-bold text-lg mb-4" x-text="editModule ? 'Edit Module' : 'New Module'"></h2>
      <form @submit.prevent="saveModule()" class="space-y-3">
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="bm-title">Title *</label>
          <input id="bm-title" x-model="moduleForm.title" required maxlength="255"
                 class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
        </div>
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="bm-desc">Description</label>
          <textarea id="bm-desc" x-model="moduleForm.description" rows="3"
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky"></textarea>
        </div>
        <p x-show="error" x-cloak class="text-sm text-red-500" x-text="error" role="alert"></p>
        <div class="flex justify-end gap-2 pt-1">
          <button type="button" @click="moduleModal = false" class="px-4 py-2 bg-surf2 border border-border rounded-xl text-sm text-muted2 hover:text-text transition-colors">Cancel</button>
          <button type="submit" :disabled="saving" class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 disabled:opacity-50 transition-all"
                  x-text="saving ? 'Saving…' : 'Save module'"></button>
        </div>
      </form>
    </div>
  </div>

  <!-- Lesson modal -->
  <div x-show="lessonModal" x-cloak @keydown.escape.window="lessonModal = false"
       class="fixed inset-0 z-[400] flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="Lesson editor">
    <div class="absolute inset-0 bg-black/40" @click="lessonModal = false"></div>
    <div class="relative bg-surface border border-border rounded-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto p-6">
      <h2 class="font-display font-bold text-lg mb-4" x-text="editLesson ? 'Edit Lesson' : 'New Lesson'"></h2>
      <form @submit.prevent="saveLesson()" class="space-y-3">
        <div class="grid sm:grid-cols-2 gap-3">
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="bl-title">Title *</label>
            <input id="bl-title" x-model="lessonForm.title" required maxlength="255"
                   class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
          </div>
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="bl-type">Type *</label>
            <select id="bl-type" x-model="lessonForm.content_type"
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
              <template x-for="t in types" :key="t"><option :value="t" x-text="t"></option></template>
            </select>
          </div>
        </div>

        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="bl-content">Content (rich text / markdown)</label>
          <textarea id="bl-content" x-model="lessonForm.content" rows="6"
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky font-mono"></textarea>
        </div>

        <!-- Type-specific file inputs -->
        <div x-show="lessonForm.content_type === 'video'" class="grid sm:grid-cols-2 gap-3">
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="bl-vurl">Video URL (or upload)</label>
            <input id="bl-vurl" x-model="lessonForm.video_url" type="url"
                   class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
          </div>
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="bl-vfile">Video file</label>
            <input id="bl-vfile" type="file" accept="video/*" @change="files.video_file = $event.target.files[0]"
                   class="w-full text-xs text-muted file:mr-2 file:px-3 file:py-1.5 file:rounded-lg file:border file:border-border file:bg-surf2 file:text-muted2 file:text-xs">
          </div>
        </div>
        <div x-show="lessonForm.content_type === 'pdf'">
          <label class="block text-xs font-medium text-muted2 mb-1" for="bl-pfile">PDF file</label>
          <input id="bl-pfile" type="file" accept="application/pdf" @change="files.pdf_file = $event.target.files[0]"
                 class="w-full text-xs text-muted file:mr-2 file:px-3 file:py-1.5 file:rounded-lg file:border file:border-border file:bg-surf2 file:text-muted2 file:text-xs">
        </div>
        <div x-show="lessonForm.content_type === 'ebook'">
          <label class="block text-xs font-medium text-muted2 mb-1" for="bl-efile">EPUB file</label>
          <input id="bl-efile" type="file" accept=".epub" @change="files.epub_file = $event.target.files[0]"
                 class="w-full text-xs text-muted file:mr-2 file:px-3 file:py-1.5 file:rounded-lg file:border file:border-border file:bg-surf2 file:text-muted2 file:text-xs">
        </div>
        <div x-show="lessonForm.content_type === 'audio'">
          <label class="block text-xs font-medium text-muted2 mb-1" for="bl-afile">Audio file</label>
          <input id="bl-afile" type="file" accept="audio/*" @change="files.audio_file = $event.target.files[0]"
                 class="w-full text-xs text-muted file:mr-2 file:px-3 file:py-1.5 file:rounded-lg file:border file:border-border file:bg-surf2 file:text-muted2 file:text-xs">
        </div>

        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="bl-transcript">Transcript</label>
          <textarea id="bl-transcript" x-model="lessonForm.transcript" rows="3"
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky"></textarea>
        </div>
        <div class="grid sm:grid-cols-3 gap-3 items-end">
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="bl-summary">Summary</label>
            <input id="bl-summary" x-model="lessonForm.summary"
                   class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
          </div>
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="bl-dur">Duration (min)</label>
            <input id="bl-dur" x-model.number="lessonForm.duration_minutes" type="number" min="0"
                   class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
          </div>
          <label class="flex items-center gap-2 pb-2 text-sm text-text cursor-pointer">
            <input type="checkbox" x-model="lessonForm.is_published" class="accent-current"> Published
          </label>
        </div>
        <div x-show="uploadPct !== null" class="h-1.5 rounded-full bg-border overflow-hidden">
          <div class="h-full rounded-full bg-sky transition-all" :style="'width:' + uploadPct + '%'"></div>
        </div>
        <p x-show="error" x-cloak class="text-sm text-red-500" x-text="error" role="alert"></p>
        <div class="flex justify-end gap-2 pt-1">
          <button type="button" @click="lessonModal = false" class="px-4 py-2 bg-surf2 border border-border rounded-xl text-sm text-muted2 hover:text-text transition-colors">Cancel</button>
          <button type="submit" :disabled="saving" class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 disabled:opacity-50 transition-all"
                  x-text="saving ? 'Saving…' : 'Save lesson'"></button>
        </div>
      </form>
    </div>
  </div>
</div>
{% endblock %}

{% block extra_js %}
<script>
  function builder() {
    return {
      slug: location.pathname.split('/')[3],
      course: {}, modules: [], loading: true,
      types: ['video', 'text', 'quiz', 'assignment', 'interactive', 'code', 'pdf', 'audio', 'ebook'],
      moduleModal: false, editModule: null, moduleForm: {},
      lessonModal: false, editLesson: null, lessonModule: null, lessonForm: {}, files: {},
      saving: false, error: '', uploadPct: null,

      async init() {
        const u = Auth.getUser();
        if (!u || !['teacher', 'admin', 'superadmin'].includes(u.role)) {
          window.location.href = '/dashboard/';
          return;
        }
        await this.load();
        this.loading = false;
      },

      async load() {
        try {
          const res = await Auth.apiFetch('/api/v1/courses/' + this.slug + '/');
          if (res && res.ok) {
            const d = await res.json();
            this.course = d;
            this.modules = (d.modules || []).slice().sort((a, b) => a.order - b.order);
            this.modules.forEach(m => m.lessons = (m.lessons || []).slice().sort((a, b) => a.order - b.order));
          }
        } catch {}
      },

      typeIcon(t) {
        return { video: '🎬', text: '📄', quiz: '❓', assignment: '📝', interactive: '🧩',
                 code: '💻', pdf: '📕', audio: '🎧', ebook: '📚' }[t] || '📄';
      },

      // ── Modules ────────────────────────────────────────────
      openModuleModal(m = null) {
        this.editModule = m;
        this.moduleForm = m ? { title: m.title, description: m.description || '' }
                            : { title: '', description: '' };
        this.error = '';
        this.moduleModal = true;
      },

      async saveModule() {
        this.saving = true; this.error = '';
        const url = this.editModule
          ? `/api/v1/courses/${this.slug}/modules/${this.editModule.id}/`
          : `/api/v1/courses/${this.slug}/modules/`;
        const payload = { ...this.moduleForm };
        if (!this.editModule) payload.order = this.modules.length;
        try {
          const res = await Auth.apiFetch(url, {
            method: this.editModule ? 'PATCH' : 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          if (res && res.ok) { this.moduleModal = false; await this.load(); }
          else this.error = 'Save failed (' + (res ? res.status : '?') + ')';
        } catch { this.error = 'Network error'; }
        this.saving = false;
      },

      async deleteModule(m) {
        const res = await Auth.apiFetch(`/api/v1/courses/${this.slug}/modules/${m.id}/`, { method: 'DELETE' });
        if (res && (res.ok || res.status === 204)) await this.load();
      },

      async moveModule(mi, dir) {
        const a = this.modules[mi], b = this.modules[mi + dir];
        if (!b) return;
        await Promise.all([
          Auth.apiFetch(`/api/v1/courses/${this.slug}/modules/${a.id}/`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ order: mi + dir }) }),
          Auth.apiFetch(`/api/v1/courses/${this.slug}/modules/${b.id}/`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ order: mi }) }),
        ]);
        await this.load();
      },

      // ── Lessons ────────────────────────────────────────────
      openLessonModal(m, l = null) {
        this.lessonModule = m;
        this.editLesson = l;
        this.files = {};
        this.uploadPct = null;
        this.error = '';
        if (l) {
          // fetch full detail (list rows may omit content/transcript)
          Auth.apiFetch(`/api/v1/courses/${this.slug}/modules/${m.id}/lessons/${l.id}/`)
            .then(r => r && r.ok ? r.json() : null)
            .then(d => {
              const src = d || l;
              this.lessonForm = {
                title: src.title || '', content_type: src.content_type || 'text',
                content: src.content || '', video_url: src.video_url || '',
                transcript: src.transcript || '', summary: src.summary || '',
                duration_minutes: src.duration_minutes || 0,
                is_published: !!src.is_published,
              };
            });
        } else {
          this.lessonForm = { title: '', content_type: 'text', content: '', video_url: '',
                              transcript: '', summary: '', duration_minutes: 0, is_published: false };
        }
        this.lessonModal = true;
      },

      async saveLesson() {
        this.saving = true; this.error = '';
        const m = this.lessonModule;
        const base = `/api/v1/courses/${this.slug}/modules/${m.id}/lessons/`;
        const url = this.editLesson ? base + this.editLesson.id + '/' : base;
        const method = this.editLesson ? 'PATCH' : 'POST';
        const hasFiles = Object.values(this.files).some(Boolean);
        try {
          let ok = false, statusCode = 0;
          if (hasFiles) {
            const fd = new FormData();
            Object.entries(this.lessonForm).forEach(([k, v]) => fd.append(k, v));
            if (!this.editLesson) fd.set('order', (m.lessons || []).length);
            Object.entries(this.files).forEach(([k, f]) => { if (f) fd.append(k, f); });
            const r = await this.uploadForm(url, method, fd);
            ok = r.ok; statusCode = r.status;
          } else {
            const payload = { ...this.lessonForm };
            if (!this.editLesson) payload.order = (m.lessons || []).length;
            const res = await Auth.apiFetch(url, {
              method, headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload),
            });
            ok = !!(res && res.ok); statusCode = res ? res.status : 0;
          }
          if (ok) { this.lessonModal = false; await this.load(); }
          else this.error = 'Save failed (' + statusCode + ')';
        } catch { this.error = 'Network error'; }
        this.saving = false;
        this.uploadPct = null;
      },

      uploadForm(url, method, fd) {
        // XHR for upload progress; Authorization from the same storage Auth uses
        return new Promise(resolve => {
          const xhr = new XMLHttpRequest();
          xhr.open(method, url);
          xhr.setRequestHeader('Authorization', 'Bearer ' + localStorage.getItem('access_token'));
          xhr.upload.onprogress = e => { if (e.lengthComputable) this.uploadPct = Math.round(e.loaded / e.total * 100); };
          xhr.onload = () => resolve({ ok: xhr.status >= 200 && xhr.status < 300, status: xhr.status });
          xhr.onerror = () => resolve({ ok: false, status: 0 });
          xhr.send(fd);
        });
      },

      async togglePublish(m, l) {
        await Auth.apiFetch(`/api/v1/courses/${this.slug}/modules/${m.id}/lessons/${l.id}/`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ is_published: !l.is_published }),
        });
        await this.load();
      },

      async deleteLesson(m, l) {
        const res = await Auth.apiFetch(`/api/v1/courses/${this.slug}/modules/${m.id}/lessons/${l.id}/`, { method: 'DELETE' });
        if (res && (res.ok || res.status === 204)) await this.load();
      },

      async moveLesson(m, li, dir) {
        const a = m.lessons[li], b = m.lessons[li + dir];
        if (!b) return;
        const base = `/api/v1/courses/${this.slug}/modules/${m.id}/lessons/`;
        await Promise.all([
          Auth.apiFetch(base + a.id + '/', { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ order: li + dir }) }),
          Auth.apiFetch(base + b.id + '/', { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ order: li }) }),
        ]);
        await this.load();
      },
    };
  }
</script>
{% endblock %}
```

Implementation notes:
- The slug parse `location.pathname.split('/')[3]` matches `/teach/courses/<slug>/builder/` → `['', 'teach', 'courses', '<slug>', 'builder', '']`.
- Localstorage token key: confirm it's `access_token` (page_sweep.py sets exactly that key).
- `CourseDetailSerializer` already nests modules→lessons, so one GET paints the whole tree.
- If the auth storage key or `Auth.apiFetch` option-merging differs from assumptions, fix here AND in Task 8/10/11 the same way.

- [ ] **Step 9.2: Verify**

```powershell
(Invoke-WebRequest http://127.0.0.1:8001/teach/courses/anything/builder/ -UseBasicParsing).StatusCode
```

Expected: `200` (page shell renders; data needs login — covered by Task 12).

---
### Task 10: `/teach/grading/` grading queue

**Files:**
- Create: `templates/teach/grading.html`

- [ ] **Step 10.1: Create the template**

Create `templates/teach/grading.html` with exactly this content:

```html
{% extends "base.html" %}
{% block title %}Grading — PassMark Online{% endblock %}
{% block nav_teach %}nav-active{% endblock %}

{% block content %}
<div x-data="grading()" class="al-page py-8">

  <div class="flex items-start justify-between mb-6 flex-wrap gap-4">
    <div>
      <p class="text-sm text-muted font-mono mb-1"><a href="/teach/" class="hover:text-text">Teaching</a> / Grading</p>
      <h1 class="font-display font-bold text-3xl text-text">Grading Queue</h1>
    </div>
    <div class="flex gap-2 items-center flex-wrap">
      <select x-model="courseFilter" aria-label="Filter by course"
              class="bg-surface border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
        <option value="">All courses</option>
        <template x-for="c in courses" :key="c.id"><option :value="c.id" x-text="c.title"></option></template>
      </select>
      <div class="flex rounded-xl border border-border overflow-hidden" role="tablist" aria-label="Submission status">
        <button @click="tab = 'pending'" role="tab" :aria-selected="tab === 'pending'"
                :class="tab === 'pending' ? 'bg-sky text-white' : 'bg-surface text-muted2 hover:text-text'"
                class="px-3.5 py-2 text-sm font-medium transition-colors">Pending <span x-text="'(' + pendingList().length + ')'"></span></button>
        <button @click="tab = 'done'" role="tab" :aria-selected="tab === 'done'"
                :class="tab === 'done' ? 'bg-sky text-white' : 'bg-surface text-muted2 hover:text-text'"
                class="px-3.5 py-2 text-sm font-medium transition-colors">Graded</button>
      </div>
    </div>
  </div>

  <div x-show="loading" class="space-y-3">
    <template x-for="i in 4"><div class="bg-surface border border-border rounded-2xl h-16 animate-pulse"></div></template>
  </div>

  <div class="space-y-3">
    <template x-for="s in shown()" :key="s._key">
      <div class="card-hover bg-surface border border-border rounded-2xl p-4">
        <div class="flex items-center justify-between gap-3 flex-wrap">
          <div class="min-w-0 flex-1 flex items-center gap-3">
            <span class="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded shrink-0"
                  :class="s._kind === 'quiz' ? 'bg-sky/10 text-sky' : 'bg-amber/10 text-amber'" x-text="s._kind"></span>
            <div class="min-w-0">
              <p class="text-sm text-text truncate"><span class="font-semibold" x-text="s.student_name || 'Student'"></span> · <span x-text="s._title"></span></p>
              <p class="text-xs text-muted truncate"><span x-text="s.course_title || s._course || ''"></span> · submitted <span x-text="ago(s.submitted_at)"></span>
                <template x-if="s.is_late"><span class="text-red-500 font-medium"> · LATE</span></template></p>
            </div>
          </div>
          <div class="flex gap-2 items-center shrink-0">
            <template x-if="s.status === 'graded'">
              <span class="text-sm font-semibold text-green" x-text="(s.score ?? '') + ' / ' + (s.max_score ?? s._max ?? '')"></span>
            </template>
            <template x-if="s.status === 'returned'">
              <span class="text-xs font-semibold text-amber">returned</span>
            </template>
            <button @click="open(s)" class="px-3 py-1.5 text-xs rounded-lg font-semibold transition-colors"
                    :class="['submitted','late','resubmitted','completed'].includes(s.status) ? 'bg-sky text-white hover:bg-sky/90' : 'bg-surf2 border border-border text-muted2 hover:text-text'"
                    x-text="['submitted','late','resubmitted','completed'].includes(s.status) ? 'Grade' : 'Review'"></button>
          </div>
        </div>
      </div>
    </template>
  </div>

  <div x-show="!loading && shown().length === 0" x-cloak
       class="bg-surface border border-border border-dashed rounded-2xl p-10 text-center">
    <p class="text-sm text-muted" x-text="tab === 'pending' ? 'Nothing to grade — all caught up 🎉' : 'No graded submissions yet'"></p>
  </div>

  <!-- Grade drawer -->
  <div x-show="drawer" x-cloak @keydown.escape.window="drawer = false"
       class="fixed inset-0 z-[400] flex justify-end" role="dialog" aria-modal="true" aria-label="Grade submission">
    <div class="absolute inset-0 bg-black/40" @click="drawer = false"></div>
    <div class="relative bg-surface border-l border-border w-full max-w-xl h-full overflow-y-auto p-6">
      <template x-if="active">
        <div>
          <div class="flex items-start justify-between mb-1">
            <h2 class="font-display font-bold text-lg" x-text="active._title"></h2>
            <button @click="drawer = false" class="text-muted hover:text-text text-xl leading-none" aria-label="Close">×</button>
          </div>
          <p class="text-sm text-muted mb-4"><span x-text="active.student_name"></span> · <span x-text="active.course_title || active._course || ''"></span></p>

          <!-- Assignment submission content -->
          <template x-if="active._kind === 'assignment'">
            <div class="space-y-4">
              <div x-show="active.text_submission" class="bg-surf2 border border-border rounded-xl p-4">
                <p class="text-xs font-mono text-muted uppercase tracking-widest mb-2">Submission text</p>
                <p class="text-sm text-text whitespace-pre-wrap" x-text="active.text_submission"></p>
              </div>
              <a x-show="active.file" :href="active.file" target="_blank"
                 class="flex items-center gap-2 bg-surf2 border border-border rounded-xl p-3 text-sm text-sky hover:bg-border/40 transition-colors">
                📎 <span x-text="active.file_name || 'Attached file'"></span> ↗
              </a>

              <!-- Rubric -->
              <div x-show="Object.keys(rubric).length" class="bg-surf2 border border-border rounded-xl p-4 space-y-2">
                <p class="text-xs font-mono text-muted uppercase tracking-widest mb-1">Rubric</p>
                <template x-for="[crit, spec] in Object.entries(rubric)" :key="crit">
                  <div class="flex items-center gap-3">
                    <div class="min-w-0 flex-1">
                      <p class="text-sm text-text font-medium" x-text="crit"></p>
                      <p class="text-xs text-muted" x-text="spec.description || ''"></p>
                    </div>
                    <input type="number" min="0" :max="spec.max_points" x-model.number="rubricScores[crit]"
                           :aria-label="'Score for ' + crit"
                           class="w-20 bg-surface border border-border rounded-lg px-2 py-1.5 text-sm text-text outline-none focus:border-sky">
                    <span class="text-xs text-muted shrink-0">/ <span x-text="spec.max_points"></span></span>
                  </div>
                </template>
                <button type="button" @click="score = Object.values(rubricScores).reduce((a, b) => a + (Number(b) || 0), 0)"
                        class="text-xs text-sky hover:text-sky/80">Sum rubric → total score</button>
              </div>

              <div class="grid grid-cols-2 gap-3 items-end">
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="gr-score">Score *</label>
                  <input id="gr-score" type="number" min="0" :max="active.max_score" x-model.number="score" required
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
                <p class="text-sm text-muted pb-2">out of <span x-text="active.max_score"></span></p>
              </div>
              <div>
                <label class="block text-xs font-medium text-muted2 mb-1" for="gr-fb">Feedback</label>
                <textarea id="gr-fb" x-model="feedback" rows="4"
                          class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky"></textarea>
              </div>
              <p x-show="error" x-cloak class="text-sm text-red-500" x-text="error" role="alert"></p>
              <div class="flex gap-2 justify-end flex-wrap">
                <button @click="returnForRevision()" :disabled="saving"
                        class="px-4 py-2 bg-amber/10 border border-amber/20 rounded-xl text-sm text-amber hover:bg-amber/20 disabled:opacity-50 transition-all">Return for revision</button>
                <button @click="submitGrade()" :disabled="saving || score === null || score === ''"
                        class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 disabled:opacity-50 transition-all"
                        x-text="saving ? 'Saving…' : 'Submit grade'"></button>
              </div>
            </div>
          </template>

          <!-- Quiz attempt content -->
          <template x-if="active._kind === 'quiz'">
            <div class="space-y-4">
              <div class="bg-surf2 border border-border rounded-xl p-4">
                <p class="text-xs font-mono text-muted uppercase tracking-widest mb-2">Auto-scored</p>
                <p class="text-sm text-text"><span x-text="active.score"></span> / <span x-text="active.max_score"></span>
                  (<span x-text="active.percentage + '%'"></span>) — review answers and add feedback to finalise.</p>
              </div>
              <div>
                <label class="block text-xs font-medium text-muted2 mb-1" for="gq-fb">Feedback</label>
                <textarea id="gq-fb" x-model="feedback" rows="4"
                          class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky"></textarea>
              </div>
              <p x-show="error" x-cloak class="text-sm text-red-500" x-text="error" role="alert"></p>
              <div class="flex justify-end">
                <button @click="gradeQuiz()" :disabled="saving"
                        class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 disabled:opacity-50 transition-all"
                        x-text="saving ? 'Saving…' : 'Mark graded'"></button>
              </div>
            </div>
          </template>
        </div>
      </template>
    </div>
  </div>
</div>
{% endblock %}

{% block extra_js %}
<script>
  function grading() {
    return {
      subs: [], quizzes: [], courses: [], loading: true,
      tab: 'pending', courseFilter: '',
      drawer: false, active: null, rubric: {}, rubricScores: {},
      score: null, feedback: '', saving: false, error: '',

      async init() {
        const u = Auth.getUser();
        if (!u || !['teacher', 'admin', 'superadmin'].includes(u.role)) {
          window.location.href = '/dashboard/';
          return;
        }
        await this.load();
        this.loading = false;
      },

      async load() {
        try {
          const [sr, qr, cr] = await Promise.all([
            Auth.apiFetch('/api/v1/assignment-submissions/?page_size=200&ordering=submitted_at'),
            Auth.apiFetch('/api/v1/quiz-attempts/?page_size=100&ordering=-started_at'),
            Auth.apiFetch('/api/v1/courses/mine/'),
          ]);
          if (sr && sr.ok) {
            const d = await sr.json();
            this.subs = (d.results || d).map(s => ({
              ...s, _kind: 'assignment', _key: 'a-' + s.id, _title: s.assignment_title }));
          }
          if (qr && qr.ok) {
            const d = await qr.json();
            this.quizzes = (d.results || d)
              .filter(a => ['completed', 'graded'].includes(a.status))
              .map(a => ({ ...a, _kind: 'quiz', _key: 'q-' + a.id, _title: a.quiz_title,
                           status: a.status === 'completed' ? 'completed' : 'graded' }));
          }
          if (cr && cr.ok) this.courses = await cr.json();
        } catch {}
      },

      all() { return [...this.subs, ...this.quizzes]; },

      matchesCourse(s) {
        if (!this.courseFilter) return true;
        const c = this.courses.find(c => c.id === this.courseFilter);
        if (!c) return true;
        // submissions carry course_slug; quiz rows are matched by title fallback
        return (s.course_slug && s.course_slug === c.slug) || (s.course_title === c.title);
      },

      pendingList() {
        return this.all().filter(s =>
          ['submitted', 'late', 'resubmitted', 'completed'].includes(s.status) && this.matchesCourse(s));
      },

      doneList() {
        return this.all().filter(s => ['graded', 'returned'].includes(s.status) && this.matchesCourse(s));
      },

      shown() { return this.tab === 'pending' ? this.pendingList() : this.doneList(); },

      async open(s) {
        this.active = s;
        this.feedback = s.feedback || '';
        this.error = '';
        this.rubric = {};
        this.rubricScores = {};
        this.score = s.score !== null && s.score !== undefined ? Number(s.score) : null;
        if (s._kind === 'assignment' && s.assignment) {
          try {
            const res = await Auth.apiFetch('/api/v1/assignments/' + s.assignment + '/');
            if (res && res.ok) {
              const d = await res.json();
              this.rubric = d.rubric || {};
              Object.keys(this.rubric).forEach(k => {
                this.rubricScores[k] = (s.rubric_scores || {})[k] ?? 0;
              });
            }
          } catch {}
        }
        this.drawer = true;
      },

      async submitGrade() {
        this.saving = true; this.error = '';
        try {
          const res = await Auth.apiFetch('/api/v1/assignment-submissions/' + this.active.id + '/grade/', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ score: this.score, rubric_scores: this.rubricScores, feedback: this.feedback }),
          });
          if (res && res.ok) { this.drawer = false; this.toast('Grade saved'); await this.load(); }
          else this.error = 'Failed (' + (res ? res.status : '?') + ')';
        } catch { this.error = 'Network error'; }
        this.saving = false;
      },

      async returnForRevision() {
        this.saving = true; this.error = '';
        try {
          const res = await Auth.apiFetch('/api/v1/assignment-submissions/' + this.active.id + '/return_for_revision/', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ feedback: this.feedback }),
          });
          if (res && res.ok) { this.drawer = false; this.toast('Returned to student'); await this.load(); }
          else this.error = 'Failed (' + (res ? res.status : '?') + ')';
        } catch { this.error = 'Network error'; }
        this.saving = false;
      },

      async gradeQuiz() {
        this.saving = true; this.error = '';
        try {
          const res = await Auth.apiFetch('/api/v1/quiz-attempts/' + this.active.id + '/grade/', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ question_scores: {}, feedback: this.feedback }),
          });
          if (res && res.ok) { this.drawer = false; this.toast('Quiz attempt graded'); await this.load(); }
          else this.error = 'Failed (' + (res ? res.status : '?') + ')';
        } catch { this.error = 'Network error'; }
        this.saving = false;
      },

      toast(message) {
        window.dispatchEvent(new CustomEvent('al:toast', { detail: { message } }));
      },

      ago(iso) {
        if (!iso) return '';
        const diff = (Date.now() - new Date(iso)) / 1000;
        if (diff < 3600) return Math.floor(diff / 60) + 'm ago';
        if (diff < 86400) return Math.floor(diff / 3600) + 'h ago';
        return Math.floor(diff / 86400) + 'd ago';
      },
    };
  }
</script>
{% endblock %}
```

- [ ] **Step 10.2: Verify**

```powershell
(Invoke-WebRequest http://127.0.0.1:8001/teach/grading/ -UseBasicParsing).StatusCode
```

Expected: `200`.

---

### Task 11: `/teach/courses/<slug>/students/` roster

**Files:**
- Create: `templates/teach/students.html`

- [ ] **Step 11.1: Create the template**

Create `templates/teach/students.html` with exactly this content:

```html
{% extends "base.html" %}
{% block title %}Students — PassMark Online{% endblock %}
{% block nav_teach %}nav-active{% endblock %}

{% block content %}
<div x-data="roster()" class="al-page py-8">

  <div class="flex items-start justify-between mb-6 flex-wrap gap-4">
    <div class="min-w-0">
      <p class="text-sm text-muted font-mono mb-1">
        <a href="/teach/" class="hover:text-text">Teaching</a> /
        <a href="/teach/courses/" class="hover:text-text">Courses</a> / Students
      </p>
      <h1 class="font-display font-bold text-3xl text-text truncate" x-text="course.title || 'Students'"></h1>
      <p class="text-sm text-muted mt-1"><span x-text="rows.length"></span> enrolled ·
        <span class="text-amber" x-show="pendingCount() > 0" x-cloak><span x-text="pendingCount()"></span> pending approval</span></p>
    </div>
    <div class="flex gap-2">
      <a href="/chat/" class="px-4 py-2 bg-surface border border-border rounded-xl text-sm text-muted2 hover:text-text transition-all">Message students</a>
      <button @click="exportCsv()" class="px-4 py-2 bg-surface border border-border rounded-xl text-sm text-muted2 hover:text-text transition-all">Export CSV</button>
    </div>
  </div>

  <div class="flex gap-2 mb-5 flex-wrap">
    <input type="search" x-model="q" placeholder="Search students…" aria-label="Search students"
           class="bg-surface border border-border rounded-xl px-3.5 py-2 text-sm text-text outline-none focus:border-sky w-64 max-w-full">
    <select x-model="statusFilter" aria-label="Filter by enrollment status"
            class="bg-surface border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
      <option value="">All statuses</option>
      <option value="pending">Pending</option>
      <option value="active">Active</option>
      <option value="completed">Completed</option>
      <option value="suspended">Suspended</option>
      <option value="dropped">Dropped</option>
    </select>
  </div>

  <div x-show="loading" class="bg-surface border border-border rounded-2xl h-48 animate-pulse"></div>

  <div x-show="!loading" class="bg-surface border border-border rounded-2xl overflow-x-auto">
    <table class="w-full text-sm smart-table">
      <thead>
        <tr class="text-left text-xs font-mono text-muted uppercase tracking-widest border-b border-border">
          <th class="px-4 py-3">Student</th>
          <th class="px-4 py-3">Status</th>
          <th class="px-4 py-3">Progress</th>
          <th class="px-4 py-3">Enrolled</th>
          <th class="px-4 py-3">Last active</th>
          <th class="px-4 py-3 text-right">Actions</th>
        </tr>
      </thead>
      <tbody class="divide-y divide-border/60">
        <template x-for="e in filtered()" :key="e.id">
          <tr class="hover:bg-surf2 transition-colors">
            <td class="px-4 py-3">
              <p class="font-medium text-text" x-text="e.student_name || '—'"></p>
              <p class="text-xs text-muted" x-text="e.student_email"></p>
            </td>
            <td class="px-4 py-3">
              <span class="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded"
                    :class="{'bg-green/10 text-green': e.status==='active', 'bg-amber/10 text-amber': e.status==='pending',
                             'bg-sky/10 text-sky': e.status==='completed', 'bg-border text-muted': ['suspended','dropped'].includes(e.status)}"
                    x-text="e.status"></span>
            </td>
            <td class="px-4 py-3 min-w-36">
              <div class="flex items-center gap-2">
                <div class="h-1.5 rounded-full bg-border overflow-hidden flex-1 max-w-28">
                  <div class="h-full rounded-full bg-sky" :style="'width:' + (e.progress_percentage || 0) + '%'"></div>
                </div>
                <span class="text-xs text-muted font-mono" x-text="Math.round(e.progress_percentage || 0) + '%'"></span>
              </div>
              <p class="text-xs text-muted mt-0.5" x-text="(e.completed_lessons || 0) + '/' + (e.total_lessons || 0) + ' lessons'"></p>
            </td>
            <td class="px-4 py-3 text-xs text-muted" x-text="fmt(e.enrolled_at)"></td>
            <td class="px-4 py-3 text-xs text-muted" x-text="e.last_accessed_at ? fmt(e.last_accessed_at) : 'never'"></td>
            <td class="px-4 py-3 text-right whitespace-nowrap">
              <button x-show="e.status === 'pending'" @click="act(e, 'approve')"
                      class="px-2.5 py-1.5 text-xs rounded-lg bg-green/10 border border-green/20 text-green hover:bg-green/20 transition-colors">Approve</button>
              <button x-show="e.status === 'active'" @click="if (confirm('Suspend ' + (e.student_name || 'this student') + '?')) act(e, 'suspend')"
                      class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted hover:text-red-500 transition-colors">Suspend</button>
              <button x-show="e.status === 'suspended'" @click="act(e, 'approve')"
                      class="px-2.5 py-1.5 text-xs rounded-lg bg-surf2 border border-border text-muted2 hover:text-text transition-colors">Reactivate</button>
            </td>
          </tr>
        </template>
      </tbody>
    </table>
    <div x-show="filtered().length === 0" x-cloak class="p-10 text-center text-sm text-muted">
      <span x-text="rows.length === 0 ? 'No students enrolled yet' : 'No students match your filters'"></span>
    </div>
  </div>
</div>
{% endblock %}

{% block extra_js %}
<script>
  function roster() {
    return {
      slug: location.pathname.split('/')[3],
      course: {}, rows: [], loading: true,
      q: '', statusFilter: '',

      async init() {
        const u = Auth.getUser();
        if (!u || !['teacher', 'admin', 'superadmin'].includes(u.role)) {
          window.location.href = '/dashboard/';
          return;
        }
        await this.load();
        this.loading = false;
      },

      async load() {
        try {
          const cres = await Auth.apiFetch('/api/v1/courses/' + this.slug + '/');
          if (cres && cres.ok) this.course = await cres.json();
          if (this.course.id) {
            const res = await Auth.apiFetch('/api/v1/enrollments/?course=' + this.course.id + '&page_size=500&ordering=-enrolled_at');
            if (res && res.ok) {
              const d = await res.json();
              this.rows = d.results || d;
            }
          }
        } catch {}
      },

      filtered() {
        const q = this.q.toLowerCase();
        return this.rows.filter(e =>
          (!this.statusFilter || e.status === this.statusFilter) &&
          (!q || (e.student_name || '').toLowerCase().includes(q) || (e.student_email || '').toLowerCase().includes(q)));
      },

      pendingCount() { return this.rows.filter(e => e.status === 'pending').length; },

      async act(e, action) {
        try {
          const res = await Auth.apiFetch('/api/v1/enrollments/' + e.id + '/' + action + '/', { method: 'POST' });
          if (res && res.ok) {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: 'Enrollment ' + (action === 'approve' ? 'approved' : 'suspended') } }));
            await this.load();
          } else {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: 'Action failed (' + (res ? res.status : '?') + ')' } }));
          }
        } catch {}
      },

      exportCsv() {
        const head = ['Name', 'Email', 'Status', 'Progress %', 'Lessons done', 'Total lessons', 'Enrolled', 'Last active'];
        const lines = [head.join(',')];
        this.filtered().forEach(e => lines.push([
          '"' + (e.student_name || '').replace(/"/g, '""') + '"',
          e.student_email || '', e.status, Math.round(e.progress_percentage || 0),
          e.completed_lessons || 0, e.total_lessons || 0,
          (e.enrolled_at || '').slice(0, 10), (e.last_accessed_at || '').slice(0, 10),
        ].join(',')));
        const blob = new Blob([lines.join('\n')], { type: 'text/csv' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = (this.course.slug || 'roster') + '-students.csv';
        a.click();
        URL.revokeObjectURL(a.href);
      },

      fmt(iso) {
        if (!iso) return '';
        return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
      },
    };
  }
</script>
{% endblock %}
```

Implementation note: the enrollments API filters `course` by **course id** (`filterset_fields = ['status', 'course']`), which is why the page fetches course detail first.

- [ ] **Step 11.2: Verify**

```powershell
(Invoke-WebRequest http://127.0.0.1:8001/teach/courses/anything/students/ -UseBasicParsing).StatusCode
```

Expected: `200`.

---
### Task 12: Smoke suite + sweep + final verification

**Files:**
- Create: `teach_verify.py` (repo root, same pattern as `page_sweep.py`)
- Modify: `page_sweep.py`

- [ ] **Step 12.1: Create `teach_verify.py`**

```python
"""Smoke-test the /teach/ instructor workspace end-to-end.

Run with the dev server up on :8001 (kill orphans first):
    venv\\Scripts\\python.exe teach_verify.py
Logs in as the admin demo user (role admin >= teacher) and as a student
to verify the role gate.
"""
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

BASE = os.environ.get('TEACH_BASE', 'http://127.0.0.1:8001')
results = []


def check(name, ok, detail=''):
    results.append((name, ok))
    print(f'{"ok  " if ok else "FAIL"} {name} {detail}')


def login(email, password):
    req = urllib.request.Request(
        BASE + '/api/v1/auth/login/',
        data=json.dumps({'email': email, 'password': password}).encode(),
        headers={'Content-Type': 'application/json'}, method='POST')
    return json.loads(urllib.request.urlopen(req).read())


admin_tokens = login('admintest@passmark.test', 'AdminTest1234!')
student_tokens = login('uitest@passmark.test', 'UiTest1234!')

# A course slug for builder/students pages (admin sees all via mine)
req = urllib.request.Request(BASE + '/api/v1/courses/mine/',
                             headers={'Authorization': 'Bearer ' + admin_tokens['access']})
mine = json.loads(urllib.request.urlopen(req).read())
slug = mine[0]['slug'] if mine else None
check('API /courses/mine/ returns rows', bool(mine), f'({len(mine)} courses)')

os.makedirs('shots/teach', exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # ── Teacher/admin flow ────────────────────────────────────
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(BASE + '/login/')
    page.evaluate(
        f"() => {{ localStorage.setItem('access_token', {admin_tokens['access']!r});"
        f" localStorage.setItem('refresh_token', {admin_tokens['refresh']!r}); }}")

    def visit(url, name, expect_text=None):
        errors.clear()
        page.goto(BASE + url)
        try:
            page.wait_for_load_state('networkidle', timeout=12000)
        except Exception:
            pass
        page.wait_for_timeout(1200)
        body = page.locator('body').inner_text()
        probs = []
        if '/login/' in page.url or '/dashboard/' == page.url.replace(BASE, ''):
            probs.append('redirected away')
        if expect_text and expect_text not in body:
            probs.append(f'missing text {expect_text!r}')
        if errors:
            probs.append('JS: ' + errors[0][:100])
        page.screenshot(path=f'shots/teach/{name}.png')
        check(f'page {url}', not probs, '; '.join(probs))

    visit('/teach/', 'dashboard', expect_text='Instructor Dashboard')
    check('summary cards painted',
          page.locator('text=Active courses').count() > 0)
    check('Teaching nav item visible for admin',
          page.locator('nav >> text=Teaching').count() > 0)

    visit('/teach/courses/', 'courses', expect_text='My Courses')
    # Create-course modal opens
    page.click('text=+ New Course')
    page.wait_for_timeout(400)
    check('create-course modal opens', page.locator('#cm-title').is_visible())
    page.keyboard.press('Escape')

    if slug:
        visit(f'/teach/courses/{slug}/builder/', 'builder')
        check('builder shows modules or empty state',
              page.locator('text=Add Module').count() > 0)
        visit(f'/teach/courses/{slug}/students/', 'students')
        check('roster table renders', page.locator('table').count() > 0)

    visit('/teach/grading/', 'grading', expect_text='Grading Queue')
    page.close()

    # ── Student gate ──────────────────────────────────────────
    spage = browser.new_page(viewport={'width': 1440, 'height': 900})
    spage.goto(BASE + '/login/')
    spage.evaluate(
        f"() => {{ localStorage.setItem('access_token', {student_tokens['access']!r});"
        f" localStorage.setItem('refresh_token', {student_tokens['refresh']!r}); }}")
    spage.goto(BASE + '/teach/')
    spage.wait_for_timeout(2500)
    check('student is redirected off /teach/', '/teach/' not in spage.url)
    spage.goto(BASE + '/dashboard/')
    try:
        spage.wait_for_load_state('networkidle', timeout=12000)
    except Exception:
        pass
    spage.wait_for_timeout(1200)
    check('student sees no Teaching nav item',
          spage.locator('nav >> text=Teaching').count() == 0)
    spage.screenshot(path='shots/teach/student_gate.png')
    browser.close()

passed = sum(1 for _, ok in results if ok)
print(f'\n{passed}/{len(results)} checks passed')
sys.exit(0 if passed == len(results) else 1)
```

- [ ] **Step 12.2: Add `/teach/` to `page_sweep.py`**

In `page_sweep.py`, extend the `AUTHED` list — after `'/admin-tools/demo-accounts/'` add:

```python
          '/teach/',   # uitest is a student → page redirects to /dashboard/ (no errors)
```

And since the sweep flags redirects only to `/login/`, no other change is needed — the student redirect to `/dashboard/` must complete without console errors, which is exactly what we want swept.

- [ ] **Step 12.3: Run the smoke suites**

```powershell
Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue | % { Stop-Process -Id $_.OwningProcess -Force }
Start-Process -WindowStyle Hidden venv\Scripts\python.exe -ArgumentList 'manage.py','runserver','8001','--noreload'
Start-Sleep 4
venv\Scripts\python.exe teach_verify.py
venv\Scripts\python.exe page_sweep.py
```

Expected: `teach_verify.py` all checks pass; `page_sweep.py` 24/24 (was 23/23, +1 for `/teach/`).

- [ ] **Step 12.4: Full backend suite one last time**

```powershell
venv\Scripts\python.exe -m pytest tests/ -q
```

Expected: everything green (186 baseline + ~25 new).

- [ ] **Step 12.5: Update memory/docs**

Append a dated entry to the project memory (auto-memory `project_overview.md`) noting: `/teach/` workspace pages, new endpoints (`mine`, `teaching_summary`, `unpublish`, `duplicate`, `return_for_revision`, nested module/lesson authoring routes), the enrollment/submission scoping fixes, and the new smoke suite.

---

## Deferred (Phase 2+ — do NOT build now)

Gradebook page + grade exports, analytics page (watch/reading stats, at-risk students), content versioning, scheduled release, rubric builder UI, plagiarism, office hours, AI teaching-assistant generators, notebook-assignment review, accreditation reports, learning paths UI, course import/export files.

