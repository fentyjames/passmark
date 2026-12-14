# Course Readiness + Publish Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A server-side course-readiness validator that blocks publishing an
incomplete course (empty modules, unconfigured/incomplete lessons per content type,
invalid paid-course pricing), surfaced as a live checklist in the course builder.

**Architecture:** One new pure-computation module (`apps/courses/readiness.py`,
mirroring the existing `apps/courses/analytics.py` pattern — a plain function
returning a dict, no new models/migrations). Two `CourseViewSet` changes: a new
read-only `readiness` action for the live checklist, and the existing `publish`
action gated on the same function. Two template changes: a checklist panel in the
builder, and better error handling on the course list page's existing Publish
button (which is where `publish` is actually invoked from today).

**Tech Stack:** Django 5 / DRF (backend), Alpine.js + `Auth.apiFetch` (frontend, no
new libraries), pytest-django (tests).

**Spec:** `docs/superpowers/specs/2026-09-17-course-readiness-publish-gate-design.md`

## Global Constraints

- No new model fields or migrations — every field this slice reads already exists.
- Response shape for both new/changed endpoints:
  `{"ready": bool, "errors": [{"code", "module", "module_id", "lesson", "lesson_id", "message"}]}`.
  `module`/`lesson` are titles (display); `module_id`/`lesson_id` are UUID strings or
  `null` (stable identifiers for UI navigation, `lesson`/`lesson_id` null on
  module/course-level errors).
- The gate blocks `publish` only. Lesson/quiz/assignment saves are never blocked by
  readiness — a teacher can always save incomplete work as a draft.
- `interactive` and `code` content types are validated exactly like `text`: complete
  when `Lesson.content` is non-blank. No new fields invented for them.
- `readiness` and `publish` share the existing `CanManageCourse` permission class
  (same as `archive`/`duplicate`/`unpublish` already do on `CourseViewSet`).
- `apps/courses/readiness.py` is a plain function module (mirrors
  `apps/courses/analytics.py`'s own doc comment: "All computation lives here (plain
  dicts out), keeping the view thin") — not a class-based rule framework.

---

### Task 1: Readiness validator module

**Files:**
- Create: `apps/courses/readiness.py`
- Test: `tests/test_course_readiness.py`

**Interfaces:**
- Produces: `build_course_readiness(course) -> dict` with shape
  `{"ready": bool, "errors": [{"code": str, "module": str|None, "module_id": str|None, "lesson": str|None, "lesson_id": str|None, "message": str}]}`.
  Tasks 2 and 3 both call this function directly with a `Course` instance.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_course_readiness.py`:

```python
"""
Course readiness validator tests: one per completeness rule, plus the
aggregate ready/errors shape.
"""
import pytest

from apps.accounts.models import User
from apps.courses.models import Course, CourseCategory
from apps.courses.readiness import build_course_readiness
from apps.modules.models import Module
from apps.lessons.models import Lesson


@pytest.fixture
def teacher_user():
    return User.objects.create_user(
        email='rdy_teacher@passmark.online', password='teacher123',
        first_name='Rdy', last_name='Teacher', role='teacher', status='active',
    )


@pytest.fixture
def category():
    return CourseCategory.objects.create(name='Readiness', slug='readiness-cat')


@pytest.fixture
def course(teacher_user, category):
    return Course.objects.create(
        title='Readiness 101', slug='readiness-101', description='x',
        instructor=teacher_user, category=category, status='draft', level='beginner',
    )


@pytest.mark.django_db
class TestEmptyCourse:
    def test_course_with_no_modules_is_ready(self, course):
        """No modules at all is a degenerate-but-valid empty course — nothing
        to be incomplete. (A course with zero content simply has nothing to
        check; this mirrors how build_course_analytics handles an empty
        course by returning zeroed data rather than erroring.)"""
        result = build_course_readiness(course)
        assert result == {'ready': True, 'errors': []}


@pytest.mark.django_db
class TestModuleLevel:
    def test_module_with_no_lessons_is_not_ready(self, course):
        module = Module.objects.create(course=course, title='Empty Module', order=0)
        result = build_course_readiness(course)
        assert result['ready'] is False
        assert len(result['errors']) == 1
        err = result['errors'][0]
        assert err['code'] == 'EMPTY_MODULE'
        assert err['module'] == 'Empty Module'
        assert err['module_id'] == str(module.id)
        assert err['lesson'] is None
        assert err['lesson_id'] is None

    def test_inactive_module_is_skipped(self, course):
        Module.objects.create(
            course=course, title='Deleted Module', order=0, is_active=False)
        result = build_course_readiness(course)
        assert result == {'ready': True, 'errors': []}


@pytest.mark.django_db
class TestFileBasedContentTypes:
    def _module(self, course):
        return Module.objects.create(course=course, title='M1', order=0)

    def test_video_lesson_with_no_url_or_file_is_not_ready(self, course):
        module = self._module(course)
        lesson = Lesson.objects.create(
            module=module, title='Vid', content_type=Lesson.TYPE_VIDEO, order=0)
        result = build_course_readiness(course)
        assert result['ready'] is False
        err = result['errors'][0]
        assert err['code'] == 'MISSING_VIDEO'
        assert err['lesson'] == 'Vid'
        assert err['lesson_id'] == str(lesson.id)

    def test_video_lesson_with_url_is_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Vid', content_type=Lesson.TYPE_VIDEO, order=0,
            video_url='https://example.com/v.mp4')
        result = build_course_readiness(course)
        assert result == {'ready': True, 'errors': []}

    def test_pdf_lesson_with_no_file_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Doc', content_type=Lesson.TYPE_PDF, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'MISSING_PDF'

    def test_ebook_lesson_with_no_file_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Book', content_type=Lesson.TYPE_EBOOK, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'MISSING_EBOOK'

    def test_doc_lesson_with_no_file_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Word', content_type=Lesson.TYPE_DOC, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'MISSING_DOC'

    def test_slides_lesson_with_no_file_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Deck', content_type=Lesson.TYPE_SLIDES, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'MISSING_SLIDES'

    def test_audio_lesson_with_no_file_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Snd', content_type=Lesson.TYPE_AUDIO, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'MISSING_AUDIO'


@pytest.mark.django_db
class TestTextFallbackContentTypes:
    def _module(self, course):
        return Module.objects.create(course=course, title='M1', order=0)

    def test_text_lesson_with_blank_content_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Txt', content_type=Lesson.TYPE_TEXT, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'EMPTY_TEXT'

    def test_text_lesson_with_content_is_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Txt', content_type=Lesson.TYPE_TEXT, order=0,
            content='Real content here.')
        result = build_course_readiness(course)
        assert result == {'ready': True, 'errors': []}

    def test_interactive_lesson_with_blank_content_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Int', content_type=Lesson.TYPE_INTERACTIVE, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'EMPTY_INTERACTIVE'

    def test_code_lesson_with_blank_content_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Cde', content_type=Lesson.TYPE_CODE, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'EMPTY_CODE'


@pytest.mark.django_db
class TestQuizContentType:
    def _module(self, course):
        return Module.objects.create(course=course, title='M1', order=0)

    def test_quiz_lesson_with_no_quiz_configured_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Qz', content_type=Lesson.TYPE_QUIZ, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'QUIZ_NOT_CONFIGURED'

    def test_quiz_lesson_with_zero_questions_is_not_ready(self, course):
        from apps.quizzes.models import Quiz
        module = self._module(course)
        lesson = Lesson.objects.create(
            module=module, title='Qz', content_type=Lesson.TYPE_QUIZ, order=0)
        Quiz.objects.create(course=course, lesson=lesson, title='Qz')
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'EMPTY_QUIZ'

    def test_quiz_lesson_with_a_question_is_ready(self, course):
        from apps.quizzes.models import Quiz, Question
        module = self._module(course)
        lesson = Lesson.objects.create(
            module=module, title='Qz', content_type=Lesson.TYPE_QUIZ, order=0)
        quiz = Quiz.objects.create(course=course, lesson=lesson, title='Qz')
        Question.objects.create(
            quiz=quiz, question_text='Q?', question_type='short_answer',
            correct_answer='42', points=1, order=0)
        result = build_course_readiness(course)
        assert result == {'ready': True, 'errors': []}


@pytest.mark.django_db
class TestAssignmentContentType:
    def _module(self, course):
        return Module.objects.create(course=course, title='M1', order=0)

    def test_assignment_lesson_with_no_assignment_configured_is_not_ready(self, course):
        module = self._module(course)
        Lesson.objects.create(
            module=module, title='Asg', content_type=Lesson.TYPE_ASSIGNMENT, order=0)
        result = build_course_readiness(course)
        assert result['errors'][0]['code'] == 'ASSIGNMENT_NOT_CONFIGURED'

    def test_assignment_lesson_with_assignment_configured_is_ready(self, course):
        from apps.assignments.models import Assignment
        module = self._module(course)
        lesson = Lesson.objects.create(
            module=module, title='Asg', content_type=Lesson.TYPE_ASSIGNMENT, order=0)
        Assignment.objects.create(
            course=course, lesson=lesson, title='Asg', description='x',
            due_date='2026-01-01T00:00:00Z')
        result = build_course_readiness(course)
        assert result == {'ready': True, 'errors': []}


@pytest.mark.django_db
class TestCourseLevel:
    def test_paid_course_without_price_is_not_ready(self, teacher_user, category):
        course = Course.objects.create(
            title='Paid', slug='rdy-paid', description='x', instructor=teacher_user,
            category=category, status='draft', level='beginner',
            is_free=False, price=0)
        result = build_course_readiness(course)
        assert result['ready'] is False
        err = next(e for e in result['errors'] if e['code'] == 'INVALID_PRICE')
        assert err['module'] is None and err['lesson'] is None

    def test_paid_course_with_price_is_ready(self, teacher_user, category):
        course = Course.objects.create(
            title='Paid', slug='rdy-paid2', description='x', instructor=teacher_user,
            category=category, status='draft', level='beginner',
            is_free=False, price=9.99)
        result = build_course_readiness(course)
        assert result == {'ready': True, 'errors': []}


@pytest.mark.django_db
class TestMultipleErrors:
    def test_errors_accumulate_across_multiple_problems(self, course):
        """Two broken lessons in two modules both show up, not just the first."""
        m1 = Module.objects.create(course=course, title='M1', order=0)
        m2 = Module.objects.create(course=course, title='M2', order=1)
        Lesson.objects.create(
            module=m1, title='Vid', content_type=Lesson.TYPE_VIDEO, order=0)
        Lesson.objects.create(
            module=m2, title='Txt', content_type=Lesson.TYPE_TEXT, order=0)
        result = build_course_readiness(course)
        assert result['ready'] is False
        assert len(result['errors']) == 2
        codes = {e['code'] for e in result['errors']}
        assert codes == {'MISSING_VIDEO', 'EMPTY_TEXT'}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_readiness.py -v`
Expected: FAIL / ERROR on every test — `apps.courses.readiness` module does not
exist yet (`ModuleNotFoundError`).

- [ ] **Step 3: Write the implementation**

Create `apps/courses/readiness.py`:

```python
"""
Course publish-readiness computation.
All computation lives here (plain dict out), keeping the view thin — same
pattern as apps/courses/analytics.py. No new models; reads existing fields only.
"""

_FILE_FIELD_TYPES = {
    'pdf': 'pdf_file',
    'ebook': 'epub_file',
    'doc': 'doc_file',
    'slides': 'slides_file',
    'audio': 'audio_file',
}
_TEXT_FALLBACK_TYPES = ('text', 'interactive', 'code')


def _lesson_error(code, module, lesson, message):
    return {
        'code': code, 'module': module.title, 'module_id': str(module.id),
        'lesson': lesson.title, 'lesson_id': str(lesson.id), 'message': message,
    }


def _check_lesson(lesson, module):
    """Return an error dict, or None if this lesson is complete."""
    ct = lesson.content_type

    if ct == 'video':
        if not (lesson.video_url or lesson.video_file):
            return _lesson_error(
                'MISSING_VIDEO', module, lesson,
                f'Video lesson "{lesson.title}" has no video URL or uploaded file.')
        return None

    if ct in _FILE_FIELD_TYPES:
        if not getattr(lesson, _FILE_FIELD_TYPES[ct]):
            return _lesson_error(
                f'MISSING_{ct.upper()}', module, lesson,
                f'{ct.capitalize()} lesson "{lesson.title}" has no uploaded file.')
        return None

    if ct in _TEXT_FALLBACK_TYPES:
        if not lesson.content.strip():
            return _lesson_error(
                f'EMPTY_{ct.upper()}', module, lesson,
                f'{ct.capitalize()} lesson "{lesson.title}" has no content.')
        return None

    if ct == 'quiz':
        quiz = getattr(lesson, 'quiz', None)
        if quiz is None:
            return _lesson_error(
                'QUIZ_NOT_CONFIGURED', module, lesson,
                f'Quiz lesson "{lesson.title}" has no quiz configured.')
        if quiz.question_count < 1:
            return _lesson_error(
                'EMPTY_QUIZ', module, lesson,
                f'Quiz "{lesson.title}" must contain at least one question.')
        return None

    if ct == 'assignment':
        assignment = getattr(lesson, 'assignment', None)
        if assignment is None:
            return _lesson_error(
                'ASSIGNMENT_NOT_CONFIGURED', module, lesson,
                f'Assignment lesson "{lesson.title}" has no assignment configured.')
        return None

    return None


def build_course_readiness(course):
    """Full readiness payload for one course. Returns a plain dict."""
    errors = []

    if not course.is_free and course.price <= 0:
        errors.append({
            'code': 'INVALID_PRICE', 'module': None, 'module_id': None,
            'lesson': None, 'lesson_id': None,
            'message': 'Paid course must have a price greater than zero.',
        })

    for module in course.modules.filter(is_active=True):
        lessons = module.lessons.filter(is_active=True)
        if not lessons.exists():
            errors.append({
                'code': 'EMPTY_MODULE', 'module': module.title,
                'module_id': str(module.id), 'lesson': None, 'lesson_id': None,
                'message': f'Module "{module.title}" has no lessons.',
            })
            continue
        for lesson in lessons:
            err = _check_lesson(lesson, module)
            if err:
                errors.append(err)

    return {'ready': len(errors) == 0, 'errors': errors}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_readiness.py -v`
Expected: PASS, all tests.

- [ ] **Step 5: Commit**

```bash
git add apps/courses/readiness.py tests/test_course_readiness.py
git commit -m "feat(courses): add course publish-readiness validator"
```

---

### Task 2: `GET /api/v1/courses/<slug>/readiness/` action

**Files:**
- Modify: `apps/courses/views.py:26` (import), `apps/courses/views.py:83` (permissions), `apps/courses/views.py:228-229` (new action, inserted right after `analytics`)
- Test: `tests/test_course_readiness.py` (extend with an API test class)

**Interfaces:**
- Consumes: `build_course_readiness(course)` from Task 1 (`apps/courses/readiness.py`).
- Produces: nothing new consumed by later tasks — this is a leaf read endpoint.
  Task 4 (builder UI) calls it directly by URL, not by import.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_course_readiness.py`:

```python
from rest_framework.test import APIClient


@pytest.fixture
def api_client():
    return APIClient()


@pytest.mark.django_db
class TestReadinessAPI:
    URL = '/api/v1/courses/readiness-101/readiness/'

    def test_owning_teacher_gets_ready_payload(self, api_client, teacher_user, course):
        api_client.force_authenticate(teacher_user)
        res = api_client.get(self.URL)
        assert res.status_code == 200
        assert res.data == {'ready': True, 'errors': []}

    def test_owning_teacher_gets_not_ready_payload(self, api_client, teacher_user, course):
        Module.objects.create(course=course, title='Empty', order=0)
        api_client.force_authenticate(teacher_user)
        res = api_client.get(self.URL)
        assert res.status_code == 200
        assert res.data['ready'] is False
        assert res.data['errors'][0]['code'] == 'EMPTY_MODULE'

    def test_non_owning_teacher_gets_403(self, api_client, course):
        other = User.objects.create_user(
            email='rdy_other@passmark.online', password='pass1234',
            first_name='Other', last_name='T', role='teacher', status='active')
        api_client.force_authenticate(other)
        res = api_client.get(self.URL)
        assert res.status_code == 403

    def test_student_gets_403(self, api_client, course):
        student = User.objects.create_user(
            email='rdy_student@passmark.online', password='pass1234',
            first_name='S', last_name='T', role='student', status='active')
        api_client.force_authenticate(student)
        res = api_client.get(self.URL)
        assert res.status_code == 403

    def test_admin_gets_200(self, api_client, course):
        admin = User.objects.create_user(
            email='rdy_admin@passmark.online', password='pass1234',
            first_name='A', last_name='D', role='admin', status='active')
        api_client.force_authenticate(admin)
        res = api_client.get(self.URL)
        assert res.status_code == 200

    def test_anonymous_blocked(self, api_client, course):
        res = api_client.get(self.URL)
        assert res.status_code in (401, 403)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_readiness.py::TestReadinessAPI -v`
Expected: FAIL with 404 (no such route) on every test.

- [ ] **Step 3: Write the implementation**

In `apps/courses/views.py`, change the import line (currently line 26):

```python
from .analytics import build_course_analytics
```

to:

```python
from .analytics import build_course_analytics
from .readiness import build_course_readiness
```

Change `get_permissions` (currently line 83):

```python
        elif self.action in ['publish', 'archive', 'unpublish', 'duplicate']:
            return [CanManageCourse()]
```

to:

```python
        elif self.action in ['publish', 'archive', 'unpublish', 'duplicate', 'readiness']:
            return [CanManageCourse()]
```

Add a new action immediately after the existing `analytics` action (which ends at
line 228 with `return Response(build_course_analytics(course))`), before `publish`:

```python
    @action(detail=True, methods=['get'])
    def readiness(self, request, slug=None):
        """Course publish-readiness checklist (course manager or admin only)."""
        course = self.get_object()
        return Response(build_course_readiness(course))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_readiness.py -v`
Expected: PASS, all tests (Task 1's and Task 2's).

- [ ] **Step 5: Commit**

```bash
git add apps/courses/views.py tests/test_course_readiness.py
git commit -m "feat(courses): add readiness checklist API action"
```

---

### Task 3: Gate `publish` on readiness

**Files:**
- Modify: `apps/courses/views.py:230-245` (the `publish` action)
- Test: `tests/test_course_readiness.py` (extend with a publish-gate test class)

**Interfaces:**
- Consumes: `build_course_readiness(course)` (Task 1), already imported in Task 2.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_course_readiness.py`:

```python
@pytest.mark.django_db
class TestPublishGate:
    URL = '/api/v1/courses/readiness-101/publish/'

    def test_publish_blocked_when_not_ready(self, api_client, teacher_user, course):
        Module.objects.create(course=course, title='Empty', order=0)
        api_client.force_authenticate(teacher_user)
        res = api_client.post(self.URL)
        assert res.status_code == 400
        assert res.data['ready'] is False
        assert res.data['errors'][0]['code'] == 'EMPTY_MODULE'
        course.refresh_from_db()
        assert course.status == 'draft'
        assert course.published_at is None

    def test_publish_succeeds_when_ready(self, api_client, teacher_user, course):
        api_client.force_authenticate(teacher_user)
        res = api_client.post(self.URL)
        assert res.status_code == 200
        course.refresh_from_db()
        assert course.status == 'published'
        assert course.published_at is not None

    def test_publish_does_not_write_audit_log_when_blocked(self, api_client, teacher_user, course):
        from apps.accounts.models import AuditLog
        Module.objects.create(course=course, title='Empty', order=0)
        api_client.force_authenticate(teacher_user)
        before = AuditLog.objects.count()
        api_client.post(self.URL)
        assert AuditLog.objects.count() == before

    def test_non_owning_teacher_cannot_publish(self, api_client, course):
        other = User.objects.create_user(
            email='rdy_pub_other@passmark.online', password='pass1234',
            first_name='Other', last_name='T', role='teacher', status='active')
        api_client.force_authenticate(other)
        res = api_client.post(self.URL)
        assert res.status_code == 403
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_readiness.py::TestPublishGate -v`
Expected: `test_publish_blocked_when_not_ready` and
`test_publish_does_not_write_audit_log_when_blocked` FAIL (course publishes anyway,
status 200 not 400) — `publish` doesn't check readiness yet.
`test_publish_succeeds_when_ready` and `test_non_owning_teacher_cannot_publish`
already PASS (existing behavior) — that's expected, they're regression coverage
for behavior this task must not break.

- [ ] **Step 3: Write the implementation**

In `apps/courses/views.py`, change the `publish` action (currently lines 230-245)
from:

```python
    @action(detail=True, methods=['post'])
    def publish(self, request, slug=None):
        """Publish a course."""
        course = self.get_object()
        if course.status != Course.STATUS_PUBLISHED:
```

to:

```python
    @action(detail=True, methods=['post'])
    def publish(self, request, slug=None):
        """Publish a course."""
        course = self.get_object()
        readiness = build_course_readiness(course)
        if not readiness['ready']:
            return Response(readiness, status=status.HTTP_400_BAD_REQUEST)
        if course.status != Course.STATUS_PUBLISHED:
```

(Only those two new lines are inserted right after `course = self.get_object()`;
everything below `if course.status != Course.STATUS_PUBLISHED:` is unchanged.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_readiness.py -v`
Expected: PASS, all tests (Tasks 1, 2, and 3).

- [ ] **Step 5: Run the broader courses test suite to check for regressions**

Run: `venv/Scripts/python.exe -m pytest tests/test_courses.py tests/test_course_analytics.py tests/test_teach_courses.py -v`
Expected: PASS, no regressions. (These exercise `CourseViewSet` broadly, including
any existing `publish` coverage — confirm nothing there assumed the old
unconditional-success behavior for a course this task would now correctly block.)

- [ ] **Step 6: Commit**

```bash
git add apps/courses/views.py tests/test_course_readiness.py
git commit -m "fix(courses): block publish when the course readiness check fails"
```

---

### Task 4: Builder readiness checklist UI

**Files:**
- Modify: `templates/teach/builder.html`

**Interfaces:**
- Consumes: `GET /api/v1/courses/<slug>/readiness/` (Task 2) via `Auth.apiFetch`.

- [ ] **Step 1: Add stable DOM ids to module/lesson rows for scroll-to-target**

In `templates/teach/builder.html`, the module row currently opens at (around
line 115):

```html
      <div class="bg-surface border border-border rounded-2xl">
```

Change to:

```html
      <div :id="'rd-module-' + m.id" class="bg-surface border border-border rounded-2xl">
```

The lesson row currently opens at (around line 134):

```html
            <div class="flex items-center gap-3 px-4 py-2.5">
```

Change to:

```html
            <div :id="'rd-lesson-' + l.id" class="flex items-center gap-3 px-4 py-2.5">
```

- [ ] **Step 2: Add the new i18n strings**

Near the existing string block (after the line
`{% trans "Published" as t_published_label %}`), add:

```django
{% trans "Course readiness" as t_readiness_title %}
{% trans "Publish-ready" as t_readiness_ready %}
{% trans "issues" as t_readiness_issues %}
```

Append `readinessTitle=t_readiness_title readinessReady=t_readiness_ready
readinessIssues=t_readiness_issues` to the end of the existing `{% i18n_script
"builder-i18n" ... %}` call's argument list — append only, do not reorder any
existing argument (a prior slice's fix round established this rule after a
regression: reordering broke a later task's own kwargs).

- [ ] **Step 3: Add the checklist panel markup**

Immediately after the course header `</div>` (the `<div class="flex items-start
justify-between mb-6 flex-wrap gap-4">` block that ends around line 106) and before
`<div x-show="loading" ...>`, add:

```html
  <div x-show="!loading && readiness" x-cloak class="bg-surface border border-border rounded-2xl p-4 mb-6">
    <div class="flex items-center justify-between mb-2">
      <h2 class="text-sm font-semibold text-text" x-text="BUILDER_I18N.readinessTitle"></h2>
      <span class="text-[10px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded"
            :class="readiness && readiness.ready ? 'bg-green/10 text-green' : 'bg-amber/10 text-amber'"
            x-text="readiness && readiness.ready ? BUILDER_I18N.readinessReady : (readiness ? (readiness.errors.length + ' ' + BUILDER_I18N.readinessIssues) : '')"></span>
    </div>
    <ul x-show="readiness && !readiness.ready" class="space-y-1">
      <template x-for="(e, ei) in (readiness ? readiness.errors : [])" :key="ei">
        <li class="text-xs text-muted">
          <button type="button" @click="scrollToReadinessTarget(e)"
                  class="text-left hover:text-text underline decoration-dotted"
                  x-text="e.message"></button>
        </li>
      </template>
    </ul>
  </div>
```

- [ ] **Step 4: Add Alpine state and methods**

In the `builder()` component's state object (near the other top-level state
fields, e.g. right after `saving: false, error: '', uploadPct: null,`), add:

```javascript
      readiness: null,
```

Add a `loadReadiness()` method (near the existing `load()` method):

```javascript
      async loadReadiness() {
        try {
          const res = await Auth.apiFetch('/api/v1/courses/' + this.slug + '/readiness/');
          if (res && res.ok) this.readiness = await res.json();
        } catch {}
      },

      scrollToReadinessTarget(e) {
        const id = e.lesson_id ? 'rd-lesson-' + e.lesson_id
                 : e.module_id ? 'rd-module-' + e.module_id : null;
        if (!id) return;
        const el = document.getElementById(id);
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      },
```

- [ ] **Step 5: Wire the fetch into `init()` and `load()`**

The existing `init()` method calls `await this.load()` then sets `this.loading =
false`. Change it to also fetch readiness:

```javascript
      async init() {
        const u = Auth.getUser();
        if (!u || !['teacher', 'admin', 'superadmin'].includes(u.role)) {
          window.location.href = '/dashboard/';
          return;
        }
        await this.load();
        await this.loadReadiness();
        this.loading = false;
      },
```

The existing `load()` method is already called after every lesson/quiz/assignment
save (`saveLesson`, `saveQuizSettings`, `saveAssignmentSettings`, `deleteLesson`,
`deleteQuestion`, `moveLesson`, `togglePublish`, etc. all `await this.load()`) — add
a readiness refresh at the end of `load()` itself so every one of those call sites
picks it up for free, with no per-call-site changes needed:

```javascript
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
        await this.loadReadiness();
      },
```

(Remove the `await this.loadReadiness();` call added to `init()` in this same step
if you added it there first — `init()` already calls `load()`, which now fetches
readiness itself, so calling it twice on initial load would be redundant. Keep only
the version inside `load()`.)

- [ ] **Step 6: Manual verification**

Run the dev server, open the builder for a course with at least one incomplete
lesson (e.g. an empty text lesson), and confirm:
- The checklist panel appears showing "N issues" and lists the specific problem.
- Clicking an issue scrolls to and highlights (visually centers) the offending
  module or lesson row.
- Saving that lesson with real content and reloading the builder updates the
  checklist to "Publish-ready" once every issue is resolved.

Note what you observed in your task report — this step has no automated test (pure
frontend rendering/scroll behavior), so this manual check is the verification of
record for this task.

- [ ] **Step 7: Commit**

```bash
git add templates/teach/builder.html
git commit -m "feat(teach): show a live readiness checklist in the course builder"
```

---

### Task 5: Course list page — handle the new publish error shape

**Files:**
- Modify: `templates/teach/courses.html`

**Interfaces:**
- Consumes: the `400 {"ready": false, "errors": [...]}` response from the modified
  `publish` action (Task 3).

**Context for the implementer:** the actual Publish button teachers click lives on
`/teach/courses/` (`templates/teach/courses.html`, `doAction(c, 'publish')`), **not**
in the builder — the builder only shows a read-only status badge. Task 4's checklist
is where a teacher discovers *what's* incomplete; this task is where the actual
publish attempt's failure needs to say something more useful than the current
generic "Action failed (400)" toast.

- [ ] **Step 1: Add an i18n string for the new message**

In `templates/teach/courses.html`, near the existing
`{% trans "Course unpublished" as t_toast_unpublished %}` line, add:

```django
{% trans "Not ready to publish — {n} issue(s). Open the builder to fix them." as t_toast_not_ready %}
```

Append `toastNotReady=t_toast_not_ready` to the existing `{% i18n_script "tcm-i18n"
... %}` call's argument list (append only, matching the same rule as Task 4).

- [ ] **Step 2: Update `doAction` to branch on the publish-specific 400 shape**

The current method (around line 374):

```javascript
      async doAction(c, action) {
        const done = { publish: I.toastPublished, unpublish: I.toastUnpublished,
                       archive: I.toastArchived, duplicate: I.toastDuplicated };
        try {
          const res = await Auth.apiFetch('/api/v1/courses/' + c.slug + '/' + action + '/', { method: 'POST' });
          if (res && res.ok) {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: done[action] } }));
            await this.load();
          } else {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: (I.actionFailed || 'Action failed ({code})').replace('{code}', res ? res.status : '?') } }));
          }
        } catch {}
      },
```

Change to:

```javascript
      async doAction(c, action) {
        const done = { publish: I.toastPublished, unpublish: I.toastUnpublished,
                       archive: I.toastArchived, duplicate: I.toastDuplicated };
        try {
          const res = await Auth.apiFetch('/api/v1/courses/' + c.slug + '/' + action + '/', { method: 'POST' });
          if (res && res.ok) {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: done[action] } }));
            await this.load();
          } else if (action === 'publish' && res && res.status === 400) {
            let n = '?';
            try { n = (await res.json()).errors.length; } catch {}
            window.dispatchEvent(new CustomEvent('al:toast', {
              detail: { message: (I.toastNotReady || 'Not ready to publish — {n} issue(s). Open the builder to fix them.').replace('{n}', n) } }));
          } else {
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: (I.actionFailed || 'Action failed ({code})').replace('{code}', res ? res.status : '?') } }));
          }
        } catch {}
      },
```

- [ ] **Step 3: Manual verification**

Run the dev server, go to `/teach/courses/`, click Publish on a course you know is
incomplete (e.g. one created in Task 4's manual check), and confirm the toast reads
the specific "Not ready to publish — N issue(s)" message rather than the generic
"Action failed (400)". Publish a genuinely complete course and confirm the normal
"Course published" toast still appears. Note both observations in your report.

- [ ] **Step 4: Commit**

```bash
git add templates/teach/courses.html
git commit -m "fix(teach): show a specific message when publish is blocked by readiness"
```

---

### Task 6: Regenerate i18n catalogs and run the full suite

**Files:**
- Modify: `locale/**` (catalogs)

- [ ] **Step 1: Regenerate catalogs**

Run whatever this repo's actual i18n extraction command is (confirm the exact
invocation — CLAUDE.md §19 references `al_makemessages`, a pure-Python extractor,
and `bootstrap_translations` for machine translation; check the repo root for the
exact script/management-command name before running, the same way the prior slice's
Task 9/11 did). Commit the regenerated catalogs.

- [ ] **Step 2: Run the full test suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS (or the same single pre-existing, unrelated
`tests/test_content_variants.py` failure documented in the quiz-assignment-authoring
slice's ledger, if it's still present in this environment — do not attempt to fix
that file as part of this task, it's out of scope). Any *other* failure must be
investigated and fixed before this task is done.

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: "No changes detected."

- [ ] **Step 3: Commit**

```bash
git add locale/
git commit -m "chore(i18n): sync catalogs for the course readiness checklist"
```
