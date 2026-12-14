# Quiz + Assignment Inline Authoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let teachers fully author quiz questions and assignment configuration (rubric,
due date, submission limits) inline in `/teach/courses/<slug>/builder/`, with
server-side validation that can't be bypassed by the client, and a visible
"incomplete" indicator on quiz/assignment lesson cards.

**Architecture:** Pure extension of the existing Django REST Framework + Alpine.js
stack. No new models, no migrations. Adds one missing nested route
(`QuestionViewSet`), adds `validate()` methods to two existing serializers, adds three
read-only computed fields to the Lesson serializers, and extends the existing
`builder()` Alpine component in `templates/teach/builder.html` with quiz/assignment
panels that reuse the file's current raw-Tailwind markup conventions.

**Tech Stack:** Django 5, Django REST Framework, `pytest`/`pytest-django` (SQLite,
`config.settings.development`), Alpine.js 3, vanilla `fetch()` via the existing
`Auth.apiFetch()` helper — no new dependencies.

**Spec:** `docs/superpowers/specs/2026-09-17-quiz-assignment-authoring-design.md`

## Global Constraints

- Venv Python on Windows: `venv/Scripts/python.exe`. Run tests with
  `venv/Scripts/python.exe -m pytest <path> -q`.
- No migrations in this slice — every field used already exists on `Quiz`, `Question`,
  `Assignment`. If a task appears to need a new model field, stop and flag it instead of
  adding one.
- Every new/modified endpoint must keep existing permission/org-scoping behavior
  (`IsTeacherOrAbove`, `check_course_manager`, `scope_for_user`) — do not weaken any of
  it while adding validation.
- Never expose `Question.correct_answer` / `Question.rubric` to a non-teacher or to a
  teacher who doesn't manage the quiz's course.
- Inline question editor supports exactly four question types:
  `multiple_choice`, `true_false`, `short_answer`, `fill_blank`. Do not add UI for
  `essay`/`matching`/`code` in this slice (see spec's "spec-vs-reality" section).
- `templates/teach/builder.html` uses raw Tailwind utility classes directly in its
  forms today (not `.al-field`/`partials/form_field.html`). New markup in this file
  must match that existing pattern, not introduce a second convention.
- Restart `runserver` after any template edit (Django template cache) before manual
  QA.
- Do not touch `.tmp_mfa_diff.txt`, `.tmp_tpl_stat.txt`, or any other untracked
  scratch files already sitting in the working tree — they predate this plan.

---

### Task 1: Wire the missing `QuestionViewSet` nested route

**Files:**
- Modify: `config/api_router.py`
- Test: `apps/quizzes/tests.py`

**Interfaces:**
- Produces: `GET/POST /api/v1/quizzes/<uuid:quiz_id>/questions/` (list/create),
  `GET/PATCH/PUT/DELETE /api/v1/quizzes/<uuid:quiz_id>/questions/<uuid:pk>/`
  (retrieve/update/partial_update/destroy) — real, routable URLs backed by the
  existing `apps.quizzes.views.QuestionViewSet`.

- [ ] **Step 1: Write the failing test**

Add to `apps/quizzes/tests.py` (new class at the end of the file):

```python
class QuestionNestedRouteTests(APITestCase):
    """The question route didn't exist on any live urlconf before this slice —
    apps.quizzes.urls registered it but was never included in config/urls.py, and
    config/api_router.py (the router that IS mounted) never imported the viewset."""

    def setUp(self):
        self.org = Organization.objects.create(name='Q Route Org', slug='q-route-org')
        self.teacher = User.objects.create_user(
            email='qroute.teacher@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        category = CourseCategory.objects.create(name='Q Route Cat', slug='q-route-cat')
        self.course = Course.objects.create(
            title='Q Route Course', slug='q-route-course', description='x',
            instructor=self.teacher, category=category, organization=self.org,
            status='published', level='beginner')
        from apps.quizzes.models import Quiz
        self.quiz = Quiz.objects.create(course=self.course, title='Route Quiz')

    def test_question_list_route_exists_and_is_scoped(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/questions/')
        self.assertEqual(res.status_code, 200)

    def test_question_create_route_persists_a_question(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.post(f'/api/v1/quizzes/{self.quiz.id}/questions/', {
            'question_text': 'What is 2+2?', 'question_type': 'multiple_choice',
            'options': [{'text': '3', 'is_correct': False}, {'text': '4', 'is_correct': True}],
            'points': 1, 'order': 0,
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.quiz.questions.count(), 1)

    def test_question_detail_route_updates_and_deletes(self):
        from apps.quizzes.models import Question
        q = Question.objects.create(
            quiz=self.quiz, question_text='Q?', question_type='short_answer',
            correct_answer='42', points=1, order=0)
        self.client.force_authenticate(user=self.teacher)
        res = self.client.patch(f'/api/v1/quizzes/{self.quiz.id}/questions/{q.id}/',
                                 {'points': 2}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        res = self.client.delete(f'/api/v1/quizzes/{self.quiz.id}/questions/{q.id}/')
        self.assertEqual(res.status_code, 204)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -k QuestionNestedRouteTests -v`
Expected: FAIL with 404 on all three (route doesn't resolve).

- [ ] **Step 3: Add the route**

In `config/api_router.py`, change the import block (line 21-23):

```python
from apps.quizzes.views import (
    QuizViewSet, QuizAttemptViewSet, QuestionViewSet
)
```

Then after the existing nested-lesson block at the bottom (after line 82, before
`urlpatterns = router.urls + [`), add:

```python
question_list = QuestionViewSet.as_view({'get': 'list', 'post': 'create'})
question_detail = QuestionViewSet.as_view({
    'get': 'retrieve', 'put': 'update', 'patch': 'partial_update', 'delete': 'destroy'})
```

And add two entries to the `urlpatterns` list (alongside the existing
`course-lesson-list`/`course-lesson-detail` entries):

```python
    path('quizzes/<uuid:quiz_id>/questions/', question_list, name='quiz-question-list'),
    path('quizzes/<uuid:quiz_id>/questions/<uuid:pk>/', question_detail, name='quiz-question-detail'),
```

- [ ] **Step 4: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -k QuestionNestedRouteTests -v`
Expected: PASS (all three).

- [ ] **Step 5: Run the full quizzes test file to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -v`
Expected: all PASS (including the pre-existing `QuestionViewSetScopingTests`, which
construct the view directly and don't depend on the new route).

- [ ] **Step 6: Commit**

```bash
git add config/api_router.py apps/quizzes/tests.py
git commit -m "fix(quizzes): wire the missing QuestionViewSet nested route"
```

---

### Task 2: Type-aware server-side validation on `QuestionCreateSerializer`

**Files:**
- Modify: `apps/quizzes/serializers.py`
- Test: `apps/quizzes/tests.py`

**Interfaces:**
- Consumes: `Question.TYPE_MULTIPLE_CHOICE`, `TYPE_TRUE_FALSE`, `TYPE_SHORT_ANSWER`,
  `TYPE_FILL_BLANK` (from `apps/quizzes/models.py`, unchanged).
- Produces: `QuestionCreateSerializer.validate(attrs)` and `.validate_points(value)` —
  raises `serializers.ValidationError` with field-keyed messages the existing
  `custom_exception_handler` (`utils/exceptions.py`) already turns into
  `{field_errors: {...}}`, which `builder.html`'s `errorMessageFrom()` already reads.

- [ ] **Step 1: Write the failing tests**

Add to `apps/quizzes/tests.py`:

```python
class QuestionValidationTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Q Valid Org', slug='q-valid-org')
        self.teacher = User.objects.create_user(
            email='qvalid.teacher@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        category = CourseCategory.objects.create(name='Q Valid Cat', slug='q-valid-cat')
        self.course = Course.objects.create(
            title='Q Valid Course', slug='q-valid-course', description='x',
            instructor=self.teacher, category=category, organization=self.org,
            status='published', level='beginner')
        from apps.quizzes.models import Quiz
        self.quiz = Quiz.objects.create(course=self.course, title='Valid Quiz')
        self.client.force_authenticate(user=self.teacher)

    def _post(self, payload):
        return self.client.post(
            f'/api/v1/quizzes/{self.quiz.id}/questions/', payload, format='json')

    def test_multiple_choice_needs_at_least_two_options(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'multiple_choice',
            'options': [{'text': 'only one', 'is_correct': True}],
            'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_multiple_choice_needs_exactly_one_correct_option(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'multiple_choice',
            'options': [{'text': 'a', 'is_correct': True}, {'text': 'b', 'is_correct': True}],
            'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_true_false_needs_exactly_two_options(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'true_false',
            'options': [{'text': 'True', 'is_correct': True}, {'text': 'False', 'is_correct': False},
                        {'text': 'Maybe', 'is_correct': False}],
            'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_short_answer_needs_a_correct_answer(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'short_answer',
            'correct_answer': '', 'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_zero_points_rejected(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'short_answer',
            'correct_answer': 'x', 'points': 0, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_valid_multiple_choice_question_accepted(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'multiple_choice',
            'options': [{'text': 'a', 'is_correct': False}, {'text': 'b', 'is_correct': True}],
            'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 201, res.data)

    def test_partial_update_keeping_type_still_validates_against_existing_options(self):
        from apps.quizzes.models import Question
        q = Question.objects.create(
            quiz=self.quiz, question_text='Q?', question_type='multiple_choice',
            options=[{'text': 'a', 'is_correct': True}, {'text': 'b', 'is_correct': False}],
            points=1, order=0)
        # PATCH only points — must not require re-sending options, and must not fail.
        res = self.client.patch(
            f'/api/v1/quizzes/{self.quiz.id}/questions/{q.id}/', {'points': 3}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -k QuestionValidationTests -v`
Expected: the five rejection tests FAIL (return 201 instead of 400); the two
acceptance tests currently PASS (nothing stops them yet, which is fine — they lock in
behavior the new code must preserve).

- [ ] **Step 3: Implement validation**

In `apps/quizzes/serializers.py`, replace `QuestionCreateSerializer`:

```python
class QuestionCreateSerializer(serializers.ModelSerializer):
    """Question create serializer (includes correct_answer for teachers)."""
    class Meta:
        model = Question
        fields = [
            'question_text', 'question_type', 'options',
            'correct_answer', 'rubric', 'points', 'order',
            'explanation', 'image',
        ]

    def validate_points(self, value):
        if value <= 0:
            raise serializers.ValidationError('Points must be greater than zero.')
        return value

    def validate(self, attrs):
        instance = self.instance
        qtype = attrs.get('question_type', getattr(instance, 'question_type', None))
        options = attrs.get('options', getattr(instance, 'options', None) if instance else None) or []
        correct_answer = attrs.get(
            'correct_answer', getattr(instance, 'correct_answer', '') if instance else '')

        if qtype in (Question.TYPE_MULTIPLE_CHOICE, Question.TYPE_TRUE_FALSE):
            if not isinstance(options, list) or len(options) < 2:
                raise serializers.ValidationError(
                    {'options': 'Provide at least two options.'})
            for opt in options:
                if not isinstance(opt, dict) or not str(opt.get('text', '')).strip():
                    raise serializers.ValidationError(
                        {'options': 'Each option needs non-empty text.'})
            correct_count = sum(1 for opt in options if opt.get('is_correct'))
            if correct_count != 1:
                raise serializers.ValidationError(
                    {'options': 'Exactly one option must be marked correct.'})
            if qtype == Question.TYPE_TRUE_FALSE and len(options) != 2:
                raise serializers.ValidationError(
                    {'options': 'True/False questions need exactly two options.'})
        elif qtype in (Question.TYPE_SHORT_ANSWER, Question.TYPE_FILL_BLANK):
            if not str(correct_answer).strip():
                raise serializers.ValidationError(
                    {'correct_answer': 'Provide the correct answer.'})
        return attrs
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -k QuestionValidationTests -v`
Expected: all seven PASS.

- [ ] **Step 5: Run the full quizzes test file**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -v`
Expected: all PASS, including `QuestionViewSetScopingTests.test_teacher_in_same_org_as_course_can_add_question`
and `test_perform_create_on_courseless_quiz_does_not_crash` — these call `perform_create`
directly with a `QuestionCreateSerializer(data={...})` that already passes the new
validation (multiple_choice test uses `'question_type': 'mcq'`, which isn't
`TYPE_MULTIPLE_CHOICE`/`TYPE_TRUE_FALSE`/`TYPE_SHORT_ANSWER`/`TYPE_FILL_BLANK`, so it
falls through validate() untouched — confirm this stays true; if it doesn't, that test's
fixture predates this slice and its `question_type='mcq'` typo is out of scope to fix).

- [ ] **Step 6: Commit**

```bash
git add apps/quizzes/serializers.py apps/quizzes/tests.py
git commit -m "feat(quizzes): validate question shape server-side by question_type"
```

---

### Task 3: Teacher-only visibility of `correct_answer`/`rubric` on question reads

**Files:**
- Modify: `apps/quizzes/serializers.py`
- Modify: `apps/quizzes/views.py`
- Test: `apps/quizzes/tests.py`

**Interfaces:**
- Produces: `QuestionTeacherReadSerializer` (new) — same fields as `QuestionSerializer`
  plus `correct_answer`, `rubric`.
- Produces: `QuestionViewSet._can_manage_current_quiz()` — bool, used by
  `get_serializer_class`.
- Consumes: `QuestionViewSet._get_scoped_quiz()` (existing, `apps/quizzes/views.py:178`).

- [ ] **Step 1: Write the failing tests**

Add to `apps/quizzes/tests.py`:

```python
class QuestionAnswerVisibilityTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Q Vis Org', slug='q-vis-org')
        self.teacher = User.objects.create_user(
            email='qvis.teacher@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.student = User.objects.create_user(
            email='qvis.student@perm.test', password='pw12345!',
            role='student', organization=self.org)
        category = CourseCategory.objects.create(name='Q Vis Cat', slug='q-vis-cat')
        self.course = Course.objects.create(
            title='Q Vis Course', slug='q-vis-course', description='x',
            instructor=self.teacher, category=category, organization=self.org,
            status='published', level='beginner')
        from apps.quizzes.models import Quiz, Question
        self.quiz = Quiz.objects.create(course=self.course, title='Vis Quiz', is_published=True)
        self.question = Question.objects.create(
            quiz=self.quiz, question_text='2+2?', question_type='short_answer',
            correct_answer='4', points=1, order=0)

    def test_owning_teacher_sees_correct_answer_on_list(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/questions/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data[0]['correct_answer'], '4')

    def test_student_does_not_see_correct_answer_on_list(self):
        self.client.force_authenticate(user=self.student)
        res = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/questions/')
        self.assertEqual(res.status_code, 200)
        self.assertNotIn('correct_answer', res.data[0])

    def test_owning_teacher_sees_correct_answer_on_retrieve(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/questions/{self.question.id}/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['correct_answer'], '4')
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -k QuestionAnswerVisibilityTests -v`
Expected: the two "teacher sees" tests FAIL (`correct_answer` currently absent from
every read, since `QuestionSerializer` never includes it).

- [ ] **Step 3: Implement**

In `apps/quizzes/serializers.py`, add after `QuestionSerializer`:

```python
class QuestionTeacherReadSerializer(serializers.ModelSerializer):
    """Same fields as QuestionSerializer plus the correct answer/rubric — only
    ever returned to a teacher who manages the quiz's course (see
    QuestionViewSet._can_manage_current_quiz). Never served to a student."""
    class Meta:
        model = Question
        fields = [
            'id', 'quiz', 'question_text', 'question_type',
            'options', 'correct_answer', 'rubric', 'points', 'order',
            'explanation', 'image', 'is_active', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']
```

In `apps/quizzes/views.py`, update the imports (line 12-16) to include
`QuestionTeacherReadSerializer`, and change `QuestionViewSet`:

```python
class QuestionViewSet(viewsets.ModelViewSet):
    """Question management ViewSet (nested under quizzes)."""

    def get_permissions(self):
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            return [IsTeacherOrAbove()]
        return [IsActiveUser()]

    def _get_scoped_quiz(self):
        quiz_id = self.kwargs.get('quiz_id')
        user = self.request.user
        quizzes = Quiz.objects.filter(is_active=True)
        if not (user.is_authenticated and user.has_role_or_above('teacher')):
            quizzes = quizzes.filter(is_published=True)
        quizzes = scope_for_user(quizzes, user, org_field='course__organization')
        return get_object_or_404(quizzes, id=quiz_id)

    def _can_manage_current_quiz(self):
        user = self.request.user
        if not (user.is_authenticated and user.has_role_or_above('teacher')):
            return False
        quiz = self._get_scoped_quiz()
        if quiz.course is None:
            return True
        return user.has_role_or_above('admin') or quiz.course.instructor_id == user.id

    def get_queryset(self):
        return Question.objects.filter(quiz=self._get_scoped_quiz(), is_active=True)

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return QuestionCreateSerializer
        if self.action in ['list', 'retrieve'] and self._can_manage_current_quiz():
            return QuestionTeacherReadSerializer
        return QuestionSerializer
```

(Remove the old `serializer_class = QuestionSerializer` class attribute — it's now
fully decided by `get_serializer_class`.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -k QuestionAnswerVisibilityTests -v`
Expected: all three PASS.

- [ ] **Step 5: Run the full quizzes test file**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/tests.py -v`
Expected: all PASS (including `QuestionViewSetScopingTests`, which calls
`view.get_queryset()`/`view._get_scoped_quiz()` directly and is unaffected by
`get_serializer_class`).

- [ ] **Step 6: Commit**

```bash
git add apps/quizzes/serializers.py apps/quizzes/views.py apps/quizzes/tests.py
git commit -m "feat(quizzes): show correct answers on question reads only to the managing teacher"
```

---

### Task 4: Server-side validation on `AssignmentCreateUpdateSerializer`

**Files:**
- Modify: `apps/assignments/serializers.py`
- Test: `apps/assignments/tests.py`

**Interfaces:**
- Produces: `AssignmentCreateUpdateSerializer.validate_rubric`,
  `.validate_allowed_file_types`, `.validate_max_file_size_mb`, `.validate(attrs)`.

- [ ] **Step 1: Write the failing tests**

Add to `apps/assignments/tests.py`:

```python
class AssignmentValidationTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Assign Valid Org', slug='assign-valid-org')
        self.teacher = User.objects.create_user(
            email='avalid.teacher@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        category = CourseCategory.objects.create(name='Assign Valid Cat', slug='assign-valid-cat')
        self.course = Course.objects.create(
            title='Assign Valid Course', slug='assign-valid-course', description='x',
            instructor=self.teacher, category=category, organization=self.org,
            status='published', level='beginner')
        self.client.force_authenticate(user=self.teacher)

    def _post(self, extra=None):
        payload = {
            'title': 'A', 'description': 'x', 'course': str(self.course.id),
            'due_date': '2026-06-01T00:00:00Z',
        }
        payload.update(extra or {})
        return self.client.post('/api/v1/assignments/', payload, format='json')

    def test_rubric_entry_without_description_rejected(self):
        res = self._post({'rubric': {'Clarity': {'max_points': 10}}})
        self.assertEqual(res.status_code, 400)

    def test_rubric_entry_with_non_positive_max_points_rejected(self):
        res = self._post({'rubric': {'Clarity': {'description': 'x', 'max_points': 0}}})
        self.assertEqual(res.status_code, 400)

    def test_valid_rubric_accepted(self):
        res = self._post({'rubric': {'Clarity': {'description': 'Is it clear?', 'max_points': 10}}})
        self.assertEqual(res.status_code, 201, res.data)

    def test_bogus_file_extension_rejected(self):
        res = self._post({'allowed_file_types': ['pdf', 'not a real extension!!']})
        self.assertEqual(res.status_code, 400)

    def test_zero_max_file_size_rejected(self):
        res = self._post({'max_file_size_mb': 0})
        self.assertEqual(res.status_code, 400)

    def test_late_deadline_before_due_date_rejected(self):
        res = self._post({
            'late_submission_allowed': True,
            'due_date': '2026-06-10T00:00:00Z',
            'late_submission_deadline': '2026-06-01T00:00:00Z',
        })
        self.assertEqual(res.status_code, 400)

    def test_late_deadline_after_due_date_accepted(self):
        res = self._post({
            'late_submission_allowed': True,
            'due_date': '2026-06-01T00:00:00Z',
            'late_submission_deadline': '2026-06-10T00:00:00Z',
        })
        self.assertEqual(res.status_code, 201, res.data)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest apps/assignments/tests.py -k AssignmentValidationTests -v`
Expected: the four rejection tests FAIL (201 instead of 400); the two acceptance tests
PASS already.

- [ ] **Step 3: Implement**

In `apps/assignments/serializers.py`, add `import re` at the top, then replace
`AssignmentCreateUpdateSerializer`:

```python
import re

from rest_framework import serializers
from .models import Assignment, AssignmentSubmission

_EXTENSION_RE = re.compile(r'^[a-zA-Z0-9]{1,10}$')


class AssignmentCreateUpdateSerializer(serializers.ModelSerializer):
    """Serializer for creating/updating assignments."""
    class Meta:
        model = Assignment
        fields = [
            'title', 'description', 'instructions',
            'course', 'module', 'lesson',
            'assignment_type', 'max_score', 'passing_score',
            'max_file_size_mb', 'allowed_file_types',
            'rubric', 'due_date', 'late_submission_allowed',
            'late_penalty_percent', 'late_submission_deadline',
            'is_active', 'is_published',
        ]

    def validate_max_file_size_mb(self, value):
        if value < 1:
            raise serializers.ValidationError('Max file size must be at least 1 MB.')
        return value

    def validate_allowed_file_types(self, value):
        for ext in value:
            if not isinstance(ext, str) or not _EXTENSION_RE.match(ext):
                raise serializers.ValidationError(f'"{ext}" is not a valid file extension.')
        return value

    def validate_rubric(self, value):
        for criterion, spec in value.items():
            if not isinstance(spec, dict):
                raise serializers.ValidationError(
                    f'Rubric criterion "{criterion}" must have a description and max_points.')
            description = spec.get('description', '')
            max_points = spec.get('max_points')
            if not str(description).strip():
                raise serializers.ValidationError(
                    f'Rubric criterion "{criterion}" needs a description.')
            if not isinstance(max_points, (int, float)) or max_points <= 0:
                raise serializers.ValidationError(
                    f'Rubric criterion "{criterion}" needs a positive max_points value.')
        return value

    def validate(self, attrs):
        instance = self.instance
        due_date = attrs.get('due_date', getattr(instance, 'due_date', None) if instance else None)
        late_deadline = attrs.get(
            'late_submission_deadline',
            getattr(instance, 'late_submission_deadline', None) if instance else None)
        if late_deadline and due_date and late_deadline <= due_date:
            raise serializers.ValidationError(
                {'late_submission_deadline': 'Late deadline must be after the due date.'})
        return attrs
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest apps/assignments/tests.py -k AssignmentValidationTests -v`
Expected: all seven PASS.

- [ ] **Step 5: Run the full assignments test file**

Run: `venv/Scripts/python.exe -m pytest apps/assignments/tests.py -v`
Expected: all PASS — none of the pre-existing tests set `rubric`/`allowed_file_types`/
`max_file_size_mb`/`late_submission_deadline`, so none exercise the new validators.

- [ ] **Step 6: Commit**

```bash
git add apps/assignments/serializers.py apps/assignments/tests.py
git commit -m "feat(assignments): validate rubric shape, file extensions, and late-deadline ordering"
```

---

### Task 5: Lesson serializers expose quiz/assignment linkage + completeness

**Files:**
- Modify: `apps/lessons/serializers.py`
- Test: `apps/lessons/tests.py` (create if it doesn't already have relevant coverage —
  check first; there is no `conftest.py`, tests build objects inline per CLAUDE.md §5)

**Interfaces:**
- Produces on `LessonListSerializer` and `LessonDetailSerializer`: `quiz_id` (str or
  `None`), `quiz_question_count` (int or `None`), `assignment_id` (str or `None`).
  `None` means "no `Quiz`/`Assignment` row linked yet" — distinct from `0`, which means
  a `Quiz` is linked but has zero questions.

- [ ] **Step 1: Check for existing lesson-serializer test coverage**

Run: `venv/Scripts/python.exe -m pytest apps/lessons/ tests/ -k "lesson and serializer" -v --collect-only`

If a `apps/lessons/tests.py` exists, add the new test class there; otherwise create
`apps/lessons/tests.py` with the imports block below plus the test class.

- [ ] **Step 2: Write the failing tests**

```python
"""Tests for the lessons app."""
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from apps.accounts.models import Organization
from apps.courses.models import Course, CourseCategory
from apps.modules.models import Module
from apps.lessons.models import Lesson

User = get_user_model()


class LessonQuizAssignmentLinkageTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Lesson Link Org', slug='lesson-link-org')
        self.teacher = User.objects.create_user(
            email='llink.teacher@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        category = CourseCategory.objects.create(name='Lesson Link Cat', slug='lesson-link-cat')
        self.course = Course.objects.create(
            title='Lesson Link Course', slug='lesson-link-course', description='x',
            instructor=self.teacher, category=category, organization=self.org,
            status='published', level='beginner')
        self.module = Module.objects.create(course=self.course, title='M1', order=0)
        self.client.force_authenticate(user=self.teacher)

    def _lesson(self, content_type):
        return Lesson.objects.create(
            module=self.module, title='L', content_type=content_type, order=0,
            is_active=True, is_published=False)

    def test_unlinked_quiz_lesson_reports_null_quiz_fields(self):
        lesson = self._lesson(Lesson.TYPE_QUIZ)
        res = self.client.get(
            f'/api/v1/courses/{self.course.slug}/modules/{self.module.id}/lessons/{lesson.id}/')
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.data['quiz_id'])
        self.assertIsNone(res.data['quiz_question_count'])

    def test_empty_quiz_reports_zero_question_count(self):
        from apps.quizzes.models import Quiz
        lesson = self._lesson(Lesson.TYPE_QUIZ)
        quiz = Quiz.objects.create(course=self.course, lesson=lesson, title='L quiz')
        res = self.client.get(
            f'/api/v1/courses/{self.course.slug}/modules/{self.module.id}/lessons/{lesson.id}/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['quiz_id'], str(quiz.id))
        self.assertEqual(res.data['quiz_question_count'], 0)

    def test_quiz_with_questions_reports_correct_count(self):
        from apps.quizzes.models import Quiz, Question
        lesson = self._lesson(Lesson.TYPE_QUIZ)
        quiz = Quiz.objects.create(course=self.course, lesson=lesson, title='L quiz')
        Question.objects.create(quiz=quiz, question_text='Q1', question_type='short_answer',
                                 correct_answer='a', points=1, order=0)
        Question.objects.create(quiz=quiz, question_text='Q2', question_type='short_answer',
                                 correct_answer='b', points=1, order=1)
        res = self.client.get(
            f'/api/v1/courses/{self.course.slug}/modules/{self.module.id}/lessons/{lesson.id}/')
        self.assertEqual(res.data['quiz_question_count'], 2)

    def test_unlinked_assignment_lesson_reports_null_assignment_id(self):
        lesson = self._lesson(Lesson.TYPE_ASSIGNMENT)
        res = self.client.get(
            f'/api/v1/courses/{self.course.slug}/modules/{self.module.id}/lessons/{lesson.id}/')
        self.assertIsNone(res.data['assignment_id'])

    def test_linked_assignment_lesson_reports_assignment_id(self):
        from apps.assignments.models import Assignment
        lesson = self._lesson(Lesson.TYPE_ASSIGNMENT)
        assignment = Assignment.objects.create(
            course=self.course, lesson=lesson, title='A', description='x',
            due_date='2026-06-01T00:00:00Z')
        res = self.client.get(
            f'/api/v1/courses/{self.course.slug}/modules/{self.module.id}/lessons/{lesson.id}/')
        self.assertEqual(res.data['assignment_id'], str(assignment.id))

    def test_module_list_endpoint_also_carries_quiz_question_count(self):
        """The builder loads lessons through ModuleSerializer.get_lessons (which uses
        LessonListSerializer), reached via GET /courses/<slug>/ — confirm the field
        survives that path, not just the nested lesson-detail route."""
        from apps.quizzes.models import Quiz, Question
        lesson = self._lesson(Lesson.TYPE_QUIZ)
        quiz = Quiz.objects.create(course=self.course, lesson=lesson, title='L quiz')
        Question.objects.create(quiz=quiz, question_text='Q1', question_type='short_answer',
                                 correct_answer='a', points=1, order=0)
        res = self.client.get(f'/api/v1/courses/{self.course.slug}/')
        self.assertEqual(res.status_code, 200)
        module = next(m for m in res.data['modules'] if m['id'] == str(self.module.id))
        served_lesson = next(l for l in module['lessons'] if l['id'] == str(lesson.id))
        self.assertEqual(served_lesson['quiz_question_count'], 1)
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest apps/lessons/tests.py -k LessonQuizAssignmentLinkageTests -v`
Expected: FAIL with `KeyError: 'quiz_id'` (field doesn't exist yet).

- [ ] **Step 4: Implement**

In `apps/lessons/serializers.py`, update `LessonListSerializer`:

```python
class LessonListSerializer(serializers.ModelSerializer):
    """Lightweight lesson serializer for lists."""
    is_completed = serializers.SerializerMethodField()
    progress = serializers.SerializerMethodField()
    quiz_id = serializers.SerializerMethodField()
    quiz_question_count = serializers.SerializerMethodField()
    assignment_id = serializers.SerializerMethodField()

    class Meta:
        model = Lesson
        fields = [
            'id', 'title', 'slug', 'content_type',
            'duration_minutes', 'is_free_preview',
            'is_completed', 'progress',
            'quiz_id', 'quiz_question_count', 'assignment_id',
            'order', 'is_active', 'is_published',
        ]

    def get_is_completed(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            from apps.progress.models import LessonProgress
            progress = LessonProgress.objects.filter(
                student=request.user, lesson=obj
            ).first()
            return progress.is_completed if progress else False
        return False

    def get_progress(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            from apps.progress.models import LessonProgress
            progress = LessonProgress.objects.filter(
                student=request.user, lesson=obj
            ).first()
            return float(progress.completion_percentage) if progress else 0
        return 0

    def get_quiz_id(self, obj):
        quiz = getattr(obj, 'quiz', None)
        return str(quiz.id) if quiz else None

    def get_quiz_question_count(self, obj):
        quiz = getattr(obj, 'quiz', None)
        return quiz.question_count if quiz else None

    def get_assignment_id(self, obj):
        assignment = getattr(obj, 'assignment', None)
        return str(assignment.id) if assignment else None
```

Then in `LessonDetailSerializer`, add the same three `SerializerMethodField`
declarations and the same three `get_*` methods (identical bodies — copy them
verbatim), and add `'quiz_id', 'quiz_question_count', 'assignment_id',` to its `Meta.fields`
list (next to `'is_downloadable', 'download_size_mb',`).

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest apps/lessons/tests.py -k LessonQuizAssignmentLinkageTests -v`
Expected: all six PASS.

- [ ] **Step 6: Run the broader lesson/course/module test files**

Run: `venv/Scripts/python.exe -m pytest apps/lessons/tests.py apps/modules/tests.py apps/courses/ tests/test_teach_authoring.py tests/test_institution_isolation.py tests/test_institution_isolation_phase2.py -v`
Expected: all PASS — adding read-only fields to a serializer's output doesn't change
existing assertions unless a test does exact dict-equality on the response body; if
any does, confirm it's asserting a subset (`assertEqual(data['x'], y)`) not the whole
payload before treating a failure as a real regression.

- [ ] **Step 7: Commit**

```bash
git add apps/lessons/serializers.py apps/lessons/tests.py
git commit -m "feat(lessons): expose quiz/assignment linkage and question count on lesson reads"
```

---

### Task 6: Builder UI — quiz settings panel + inline question editor

**Files:**
- Modify: `templates/teach/builder.html`

**Interfaces:**
- Consumes: `GET/POST/PATCH /api/v1/quizzes/`, `GET/POST/PATCH/DELETE
  /api/v1/quizzes/<id>/questions/` (Task 1), `quiz_id`/`quiz_question_count` on lesson
  detail (Task 5).
- Produces: Alpine state `quizForm`, `questions`, `questionForm`, `editQuestion`,
  `questionModal`; methods `defaultQuizForm()`, `loadQuiz(quizId)`,
  `saveQuizSettings()`, `openQuestionForm(q)`, `addOption()`, `removeOption(i)`,
  `markCorrect(i)`, `saveQuestion()`, `deleteQuestion(q)` — later tasks (8) read
  `quizForm`/`questions` state names as given here.

- [ ] **Step 1: Add i18n strings**

In the `{% trans %}` block near the top of `templates/teach/builder.html` (after line
41, before the `{% i18n_script %}` call), add:

```django
{% trans "Quiz settings" as t_quiz_settings %}
{% trans "Save the lesson first to configure its quiz." as t_save_lesson_first_quiz %}
{% trans "Save quiz settings" as t_save_quiz_settings %}
{% trans "Practice" as t_quiz_type_practice %}
{% trans "Graded" as t_quiz_type_graded %}
{% trans "Survey" as t_quiz_type_survey %}
{% trans "Passing score (%)" as t_passing_score %}
{% trans "Max attempts (0 = unlimited)" as t_max_attempts %}
{% trans "Time limit (min, 0 = none)" as t_time_limit %}
{% trans "Shuffle questions" as t_shuffle_questions %}
{% trans "Questions" as t_questions %}
{% trans "+ Add question" as t_add_question %}
{% trans "Question text" as t_question_text %}
{% trans "Question type" as t_question_type %}
{% trans "Multiple choice" as t_qt_mc %}
{% trans "True/False" as t_qt_tf %}
{% trans "Short answer" as t_qt_sa %}
{% trans "Fill in the blank" as t_qt_fb %}
{% trans "Options" as t_options %}
{% trans "+ Add option" as t_add_option %}
{% trans "Correct" as t_correct %}
{% trans "Correct answer" as t_correct_answer %}
{% trans "Points" as t_points %}
{% trans "Explanation (shown after answering)" as t_explanation %}
{% trans "Save question" as t_save_question %}
{% trans "Edit question" as t_edit_question %}
{% trans "New question" as t_new_question %}
{% trans "No questions yet." as t_no_questions %}
```

Then extend the existing `{% i18n_script "builder-i18n" ... %}` call (the long single
line at line 42) by appending the matching keyword args, e.g.
`quizSettings=t_quiz_settings saveLessonFirstQuiz=t_save_lesson_first_quiz
saveQuizSettings=t_save_quiz_settings quizTypePractice=t_quiz_type_practice
quizTypeGraded=t_quiz_type_graded quizTypeSurvey=t_quiz_type_survey
passingScore=t_passing_score maxAttempts=t_max_attempts timeLimit=t_time_limit
shuffleQuestions=t_shuffle_questions questionsLabel=t_questions
addQuestion=t_add_question questionText=t_question_text questionType=t_question_type
qtMc=t_qt_mc qtTf=t_qt_tf qtSa=t_qt_sa qtFb=t_qt_fb optionsLabel=t_options
addOption=t_add_option correctLabel=t_correct correctAnswer=t_correct_answer
pointsLabel=t_points explanationLabel=t_explanation saveQuestion=t_save_question
editQuestion=t_edit_question newQuestion=t_new_question noQuestions=t_no_questions`
(keep it on the same line as the existing call — Django template tags don't span
newlines inside a single `{% %}`).

- [ ] **Step 2: Add the quiz settings panel markup**

In the lesson modal form, immediately after the existing type-specific blocks (after
the `audio` block that ends around line 210, before the `<div>` wrapping the
transcript field at line 212), insert:

```django
        <div x-show="lessonForm.content_type === 'quiz'" x-cloak class="border border-border rounded-xl p-3 space-y-3">
          <h3 class="text-sm font-semibold text-text">{% trans "Quiz settings" %}</h3>
          <template x-if="!editLesson">
            <p class="text-xs text-muted">{{ t_save_lesson_first_quiz|default:"Save the lesson first to configure its quiz." }}</p>
          </template>
          <template x-if="editLesson && quizForm">
            <div class="space-y-3">
              <div class="grid sm:grid-cols-2 gap-3">
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="bq-type">{% trans "Type" %}</label>
                  <select id="bq-type" x-model="quizForm.quiz_type"
                          class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
                    <option value="practice" x-text="I.quizTypePractice"></option>
                    <option value="graded" x-text="I.quizTypeGraded"></option>
                    <option value="survey" x-text="I.quizTypeSurvey"></option>
                  </select>
                </div>
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="bq-pass" x-text="I.passingScore"></label>
                  <input id="bq-pass" x-model.number="quizForm.passing_score" type="number" min="0" max="100"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="bq-attempts" x-text="I.maxAttempts"></label>
                  <input id="bq-attempts" x-model.number="quizForm.max_attempts" type="number" min="0"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="bq-time" x-text="I.timeLimit"></label>
                  <input id="bq-time" x-model.number="quizForm.time_limit_minutes" type="number" min="0"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
              </div>
              <label class="flex items-center gap-2 text-sm text-text cursor-pointer">
                <input type="checkbox" x-model="quizForm.shuffle_questions" class="accent-current">
                <span x-text="I.shuffleQuestions"></span>
              </label>
              <p x-show="quizError" x-cloak class="text-sm text-red-500" x-text="quizError" role="alert"></p>
              <button type="button" @click="saveQuizSettings()" :disabled="quizSaving"
                      class="al-btn al-btn-secondary al-btn-sm" x-text="quizSaving ? BUILDER_I18N.saving : I.saveQuizSettings"></button>

              <template x-if="quizForm.id">
                <div class="border-t border-border pt-3 space-y-2">
                  <div class="flex items-center justify-between">
                    <h4 class="text-xs font-semibold text-muted2 uppercase" x-text="I.questionsLabel"></h4>
                    <button type="button" @click="openQuestionForm()" class="al-btn al-btn-secondary al-btn-sm" x-text="I.addQuestion"></button>
                  </div>
                  <p x-show="questions.length === 0" class="text-xs text-muted" x-text="I.noQuestions"></p>
                  <template x-for="(q, qi) in questions" :key="q.id">
                    <div class="flex items-center gap-2 text-sm py-1.5 border-b border-border/60 last:border-0">
                      <span class="text-muted text-xs w-5" x-text="(qi + 1) + '.'"></span>
                      <span class="flex-1 truncate" x-text="q.question_text"></span>
                      <span class="text-xs text-muted" x-text="q.points + ' pt'"></span>
                      <button type="button" @click="openQuestionForm(q)" class="text-xs text-sky">{% trans "Edit" %}</button>
                      <button type="button" @click="deleteQuestion(q)" class="text-xs text-muted hover:text-red-500">{% trans "Del" %}</button>
                    </div>
                  </template>
                </div>
              </template>
            </div>
          </template>
        </div>
```

Note: `{{ t_save_lesson_first_quiz|default:"..." }}` — since `t_save_lesson_first_quiz`
is a template-scoped `{% trans %}` variable (not JS), use it directly:
`{{ t_save_lesson_first_quiz }}` (drop the `|default` filter, it's always set by the
`{% trans %}` line above).

- [ ] **Step 3: Add the question editor sub-modal**

After the closing `</div>` of the lesson modal (after line 246, before its own
closing, i.e. as a sibling `<div>` right after the lesson modal's outer `</div>` and
before the outermost `</div>` at line 247), add:

```django
  <!-- Question modal (nested under the lesson modal for quiz lessons) -->
  <div x-show="questionModal" x-cloak @keydown.escape.window="questionModal = false"
       class="fixed inset-0 z-[500] flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="{% trans 'Question editor' %}">
    <div class="absolute inset-0 bg-black/50" x-transition.opacity.duration.150ms @click="questionModal = false"></div>
    <div class="relative bg-surface border border-border rounded-2xl w-full max-w-lg max-h-[85vh] overflow-y-auto p-6 anim-scale-in">
      <h2 class="font-display font-bold text-lg mb-4" x-text="editQuestion ? I.editQuestion : I.newQuestion"></h2>
      <form @submit.prevent="saveQuestion()" class="space-y-3">
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="bqq-text" x-text="I.questionText"></label>
          <textarea id="bqq-text" x-model="questionForm.question_text" rows="2" required
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky"></textarea>
        </div>
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="bqq-type" x-text="I.questionType"></label>
          <select id="bqq-type" x-model="questionForm.question_type"
                  class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
            <option value="multiple_choice" x-text="I.qtMc"></option>
            <option value="true_false" x-text="I.qtTf"></option>
            <option value="short_answer" x-text="I.qtSa"></option>
            <option value="fill_blank" x-text="I.qtFb"></option>
          </select>
        </div>

        <div x-show="['multiple_choice', 'true_false'].includes(questionForm.question_type)" class="space-y-2">
          <label class="block text-xs font-medium text-muted2" x-text="I.optionsLabel"></label>
          <template x-for="(opt, oi) in questionForm.options" :key="oi">
            <div class="flex items-center gap-2">
              <input type="radio" :name="'correct-opt'" :checked="opt.is_correct" @change="markCorrect(oi)" class="accent-current" :aria-label="I.correctLabel">
              <input x-model="opt.text" class="flex-1 bg-surf2 border border-border rounded-lg px-2 py-1.5 text-sm text-text outline-none focus:border-sky">
              <button type="button" @click="removeOption(oi)" x-show="questionForm.options.length > 2" class="text-xs text-muted hover:text-red-500">{% trans "Del" %}</button>
            </div>
          </template>
          <button type="button" @click="addOption()" x-show="questionForm.question_type !== 'true_false'" class="text-xs text-sky" x-text="I.addOption"></button>
        </div>

        <div x-show="['short_answer', 'fill_blank'].includes(questionForm.question_type)">
          <label class="block text-xs font-medium text-muted2 mb-1" for="bqq-answer" x-text="I.correctAnswer"></label>
          <input id="bqq-answer" x-model="questionForm.correct_answer"
                 class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
        </div>

        <div class="grid sm:grid-cols-2 gap-3">
          <div>
            <label class="block text-xs font-medium text-muted2 mb-1" for="bqq-points" x-text="I.pointsLabel"></label>
            <input id="bqq-points" x-model.number="questionForm.points" type="number" min="0.01" step="0.01" required
                   class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
          </div>
        </div>
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1" for="bqq-expl" x-text="I.explanationLabel"></label>
          <textarea id="bqq-expl" x-model="questionForm.explanation" rows="2"
                    class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky"></textarea>
        </div>
        <p x-show="questionError" x-cloak class="text-sm text-red-500" x-text="questionError" role="alert"></p>
        <div class="flex justify-end gap-2 pt-1">
          <button type="button" @click="questionModal = false" class="al-btn al-btn-secondary">{% trans "Cancel" %}</button>
          <button type="submit" :disabled="questionSaving" class="al-btn al-btn-primary"
                  x-text="questionSaving ? BUILDER_I18N.saving : I.saveQuestion"></button>
        </div>
      </form>
    </div>
  </div>
```

- [ ] **Step 4: Add Alpine state and methods**

In the `<script>` block, add new top-level state keys to the object returned by
`builder()` (alongside `saving: false, error: '', uploadPct: null,` at line 260):

```javascript
      quizForm: null, quizSaving: false, quizError: '',
      questions: [], questionModal: false, editQuestion: null, questionForm: {},
      questionSaving: false, questionError: '',
```

Update `openLessonModal` (line 347-372) to reset and load quiz state — replace the
whole method:

```javascript
      openLessonModal(m, l = null) {
        this.lessonModule = m;
        this.editLesson = l;
        this.files = {};
        this.uploadPct = null;
        this.error = '';
        this.quizForm = null; this.quizError = ''; this.questions = [];
        this.questionModal = false; this.questionForm = {}; this.editQuestion = null; this.questionError = '';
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
              if (src.content_type === 'quiz') this.loadQuiz(src.quiz_id);
            });
        } else {
          this.lessonForm = { title: '', content_type: 'text', content: '', video_url: '',
                              transcript: '', summary: '', duration_minutes: 0, is_published: false };
        }
        this.lessonModal = true;
      },

      // ── Quiz settings + questions ──────────────────────────
      defaultQuizForm() {
        return { id: null, quiz_type: 'practice', passing_score: 70, max_attempts: 0,
                 time_limit_minutes: 0, shuffle_questions: false };
      },

      async loadQuiz(quizId) {
        if (!quizId) { this.quizForm = this.defaultQuizForm(); this.questions = []; return; }
        const res = await Auth.apiFetch(`/api/v1/quizzes/${quizId}/`);
        if (res && res.ok) {
          const q = await res.json();
          this.quizForm = { id: q.id, quiz_type: q.quiz_type, passing_score: q.passing_score,
                             max_attempts: q.max_attempts, time_limit_minutes: q.time_limit_minutes,
                             shuffle_questions: q.shuffle_questions };
          this.questions = (q.questions || []).slice().sort((a, b) => a.order - b.order);
        }
      },

      async saveQuizSettings() {
        if (!this.editLesson) return;
        this.quizSaving = true; this.quizError = '';
        const payload = { ...this.quizForm, title: this.lessonForm.title,
                           lesson: this.editLesson.id, course: this.course.id };
        delete payload.id;
        const url = this.quizForm.id ? `/api/v1/quizzes/${this.quizForm.id}/` : '/api/v1/quizzes/';
        const method = this.quizForm.id ? 'PATCH' : 'POST';
        try {
          const res = await Auth.apiFetch(url, { method, headers: { 'Content-Type': 'application/json' },
                                                  body: JSON.stringify(payload) });
          if (res && res.ok) {
            const q = await res.json();
            this.quizForm.id = q.id;
            await this.loadQuiz(q.id);
            await this.load();
          } else {
            this.quizError = this.errorMessageFrom(res ? await res.text() : '', res ? res.status : 0);
          }
        } catch { this.quizError = I.networkError || 'Network error'; }
        this.quizSaving = false;
      },

      openQuestionForm(q = null) {
        this.editQuestion = q;
        this.questionError = '';
        this.questionForm = q
          ? { question_text: q.question_text, question_type: q.question_type,
              options: (q.options || []).map(o => ({ text: o.text, is_correct: !!o.is_correct })),
              correct_answer: q.correct_answer || '', points: q.points, order: q.order,
              explanation: q.explanation || '' }
          : { question_text: '', question_type: 'multiple_choice',
              options: [{ text: '', is_correct: true }, { text: '', is_correct: false }],
              correct_answer: '', points: 1, order: this.questions.length, explanation: '' };
        this.questionModal = true;
      },

      addOption() { this.questionForm.options.push({ text: '', is_correct: false }); },
      removeOption(i) { this.questionForm.options.splice(i, 1); },
      markCorrect(i) { this.questionForm.options.forEach((o, idx) => o.is_correct = idx === i); },

      async saveQuestion() {
        this.questionSaving = true; this.questionError = '';
        const base = `/api/v1/quizzes/${this.quizForm.id}/questions/`;
        const url = this.editQuestion ? base + this.editQuestion.id + '/' : base;
        const method = this.editQuestion ? 'PATCH' : 'POST';
        const payload = { ...this.questionForm };
        if (payload.question_type === 'true_false' && payload.options.length !== 2) {
          payload.options = [{ text: 'True', is_correct: payload.options[0] ? payload.options[0].is_correct : true },
                              { text: 'False', is_correct: !(payload.options[0] ? payload.options[0].is_correct : true) }];
        }
        if (!['multiple_choice', 'true_false'].includes(payload.question_type)) delete payload.options;
        if (!['short_answer', 'fill_blank'].includes(payload.question_type)) delete payload.correct_answer;
        try {
          const res = await Auth.apiFetch(url, { method, headers: { 'Content-Type': 'application/json' },
                                                  body: JSON.stringify(payload) });
          if (res && res.ok) {
            this.questionModal = false;
            await this.loadQuiz(this.quizForm.id);
            await this.load();
          } else {
            this.questionError = this.errorMessageFrom(await res.text(), res.status);
          }
        } catch { this.questionError = I.networkError || 'Network error'; }
        this.questionSaving = false;
      },

      async deleteQuestion(q) {
        const res = await Auth.apiFetch(`/api/v1/quizzes/${this.quizForm.id}/questions/${q.id}/`, { method: 'DELETE' });
        if (res && (res.ok || res.status === 204)) { await this.loadQuiz(this.quizForm.id); await this.load(); }
      },
```

Place `openLessonModal`'s replacement in the same position it already occupies (the
`// ── Lessons ──` section), and add the new quiz/question methods immediately after
it, before the `// ── Video upload UX helpers ──` comment.

- [ ] **Step 5: Manual QA (no JS test runner exists in this repo)**

Restart `runserver` (template cache). As a teacher account, open
`/teach/courses/<slug>/builder/`:
1. Create a new lesson with type "quiz", save it.
2. Reopen it for edit — confirm "Quiz settings" panel appears (not the "save lesson
   first" notice).
3. Set passing score / attempts / time limit, click "Save quiz settings" — confirm no
   error, and the "Questions" section appears afterward.
4. Add a multiple-choice question with 3 options, one marked correct — save, confirm
   it appears in the question list.
5. Add a short-answer question with a correct answer — save, confirm it appears.
6. Try saving a multiple-choice question with zero options marked correct — confirm a
   clear inline error appears and nothing is silently accepted.
7. Edit an existing question, change its points, save — confirm the update persists
   (reopen the lesson to verify).
8. Delete a question — confirm it disappears from the list.

- [ ] **Step 6: Commit**

```bash
git add templates/teach/builder.html
git commit -m "feat(teach): inline quiz settings and question editor in the course builder"
```

---

### Task 7: Builder UI — assignment settings panel + rubric editor

**Files:**
- Modify: `templates/teach/builder.html`

**Interfaces:**
- Consumes: `GET/POST/PATCH /api/v1/assignments/` (Task 4's validation applies),
  `assignment_id` on lesson detail (Task 5).
- Produces: Alpine state `assignmentForm`; methods `defaultAssignmentForm()`,
  `loadAssignment(assignmentId)`, `addRubricRow()`, `removeRubricRow(i)`,
  `saveAssignmentSettings()`.

- [ ] **Step 1: Add i18n strings**

Add alongside the quiz strings from Task 6, Step 1:

```django
{% trans "Assignment settings" as t_assignment_settings %}
{% trans "Save the lesson first to configure its assignment." as t_save_lesson_first_assignment %}
{% trans "Save assignment settings" as t_save_assignment_settings %}
{% trans "Instructions for students" as t_assignment_description %}
{% trans "Due date" as t_due_date %}
{% trans "Total points" as t_total_points %}
{% trans "Passing score" as t_assignment_passing_score %}
{% trans "Max file size (MB)" as t_max_file_size %}
{% trans "Allowed file types (comma-separated, e.g. pdf, docx)" as t_allowed_file_types %}
{% trans "Allow late submissions" as t_late_allowed %}
{% trans "Late penalty (%)" as t_late_penalty %}
{% trans "Late deadline" as t_late_deadline %}
{% trans "Rubric" as t_rubric %}
{% trans "+ Add criterion" as t_add_criterion %}
{% trans "Criterion" as t_criterion %}
{% trans "Description" as t_criterion_description %}
{% trans "Max points" as t_criterion_max_points %}
```

Append matching kwargs to the same `{% i18n_script %}` call as Task 6:
`assignmentSettings=t_assignment_settings
saveLessonFirstAssignment=t_save_lesson_first_assignment
saveAssignmentSettings=t_save_assignment_settings
assignmentDescription=t_assignment_description dueDate=t_due_date
totalPoints=t_total_points assignmentPassingScore=t_assignment_passing_score
maxFileSize=t_max_file_size allowedFileTypes=t_allowed_file_types
lateAllowed=t_late_allowed latePenalty=t_late_penalty lateDeadline=t_late_deadline
rubricLabel=t_rubric addCriterion=t_add_criterion criterionLabel=t_criterion
criterionDescription=t_criterion_description criterionMaxPoints=t_criterion_max_points`

- [ ] **Step 2: Add the assignment settings panel markup**

Immediately after the quiz settings `<div>` added in Task 6 Step 2 (same indentation
level, still inside the lesson `<form>`, before the transcript field), add:

```django
        <div x-show="lessonForm.content_type === 'assignment'" x-cloak class="border border-border rounded-xl p-3 space-y-3">
          <h3 class="text-sm font-semibold text-text" x-text="I.assignmentSettings"></h3>
          <template x-if="!editLesson">
            <p class="text-xs text-muted" x-text="I.saveLessonFirstAssignment"></p>
          </template>
          <template x-if="editLesson && assignmentForm">
            <div class="space-y-3">
              <div>
                <label class="block text-xs font-medium text-muted2 mb-1" for="ba-desc" x-text="I.assignmentDescription"></label>
                <textarea id="ba-desc" x-model="assignmentForm.description" rows="2" required
                          class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky"></textarea>
              </div>
              <div class="grid sm:grid-cols-3 gap-3">
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="ba-due" x-text="I.dueDate"></label>
                  <input id="ba-due" x-model="assignmentForm.due_date" type="datetime-local" required
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="ba-max" x-text="I.totalPoints"></label>
                  <input id="ba-max" x-model.number="assignmentForm.max_score" type="number" min="1"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="ba-pass" x-text="I.assignmentPassingScore"></label>
                  <input id="ba-pass" x-model.number="assignmentForm.passing_score" type="number" min="0" max="100"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
              </div>
              <div class="grid sm:grid-cols-2 gap-3">
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="ba-size" x-text="I.maxFileSize"></label>
                  <input id="ba-size" x-model.number="assignmentForm.max_file_size_mb" type="number" min="1"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="ba-ext" x-text="I.allowedFileTypes"></label>
                  <input id="ba-ext" x-model="assignmentForm.allowed_file_types"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
              </div>
              <label class="flex items-center gap-2 text-sm text-text cursor-pointer">
                <input type="checkbox" x-model="assignmentForm.late_submission_allowed" class="accent-current">
                <span x-text="I.lateAllowed"></span>
              </label>
              <div x-show="assignmentForm.late_submission_allowed" class="grid sm:grid-cols-2 gap-3">
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="ba-penalty" x-text="I.latePenalty"></label>
                  <input id="ba-penalty" x-model.number="assignmentForm.late_penalty_percent" type="number" min="0" max="100"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
                <div>
                  <label class="block text-xs font-medium text-muted2 mb-1" for="ba-latedl" x-text="I.lateDeadline"></label>
                  <input id="ba-latedl" x-model="assignmentForm.late_submission_deadline" type="datetime-local"
                         class="w-full bg-surf2 border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
                </div>
              </div>

              <div class="border-t border-border pt-3 space-y-2">
                <div class="flex items-center justify-between">
                  <h4 class="text-xs font-semibold text-muted2 uppercase" x-text="I.rubricLabel"></h4>
                  <button type="button" @click="addRubricRow()" class="al-btn al-btn-secondary al-btn-sm" x-text="I.addCriterion"></button>
                </div>
                <template x-for="(row, ri) in assignmentForm.rubric" :key="ri">
                  <div class="grid sm:grid-cols-[1fr_2fr_auto_auto] gap-2 items-center">
                    <input x-model="row.criterion" :placeholder="I.criterionLabel"
                           class="bg-surf2 border border-border rounded-lg px-2 py-1.5 text-sm text-text outline-none focus:border-sky">
                    <input x-model="row.description" :placeholder="I.criterionDescription"
                           class="bg-surf2 border border-border rounded-lg px-2 py-1.5 text-sm text-text outline-none focus:border-sky">
                    <input x-model.number="row.max_points" type="number" min="0.01" step="0.01" :placeholder="I.criterionMaxPoints"
                           class="w-20 bg-surf2 border border-border rounded-lg px-2 py-1.5 text-sm text-text outline-none focus:border-sky">
                    <button type="button" @click="removeRubricRow(ri)" class="text-xs text-muted hover:text-red-500">{% trans "Del" %}</button>
                  </div>
                </template>
              </div>

              <p x-show="assignmentError" x-cloak class="text-sm text-red-500" x-text="assignmentError" role="alert"></p>
              <button type="button" @click="saveAssignmentSettings()" :disabled="assignmentSaving"
                      class="al-btn al-btn-secondary al-btn-sm" x-text="assignmentSaving ? BUILDER_I18N.saving : I.saveAssignmentSettings"></button>
            </div>
          </template>
        </div>
```

- [ ] **Step 3: Add Alpine state and methods**

Add to the state object (alongside the quiz state from Task 6):

```javascript
      assignmentForm: null, assignmentSaving: false, assignmentError: '',
```

Update `openLessonModal` again (the same method touched in Task 6 Step 4) — add
`this.assignmentForm = null; this.assignmentError = '';` next to the quiz-state reset
line, and add `if (src.content_type === 'assignment') this.loadAssignment(src.assignment_id);`
next to the existing `if (src.content_type === 'quiz') this.loadQuiz(src.quiz_id);` line.

Add these methods after `deleteQuestion` (end of the quiz/question block from Task 6):

```javascript
      // ── Assignment settings ────────────────────────────────
      defaultAssignmentForm() {
        return { id: null, description: '', instructions: '', due_date: '', max_score: 100,
                 passing_score: 60, max_file_size_mb: 50, allowed_file_types: '',
                 rubric: [], late_submission_allowed: false, late_penalty_percent: 10,
                 late_submission_deadline: '' };
      },

      async loadAssignment(assignmentId) {
        if (!assignmentId) { this.assignmentForm = this.defaultAssignmentForm(); return; }
        const res = await Auth.apiFetch(`/api/v1/assignments/${assignmentId}/`);
        if (res && res.ok) {
          const a = await res.json();
          this.assignmentForm = {
            id: a.id, description: a.description || '', instructions: a.instructions || '',
            due_date: (a.due_date || '').slice(0, 16), max_score: a.max_score,
            passing_score: a.passing_score, max_file_size_mb: a.max_file_size_mb,
            allowed_file_types: (a.allowed_file_types || []).join(', '),
            rubric: Object.entries(a.rubric || {}).map(([criterion, spec]) => ({
              criterion, description: spec.description || '', max_points: spec.max_points || 0 })),
            late_submission_allowed: a.late_submission_allowed,
            late_penalty_percent: a.late_penalty_percent,
            late_submission_deadline: (a.late_submission_deadline || '').slice(0, 16),
          };
        }
      },

      addRubricRow() { this.assignmentForm.rubric.push({ criterion: '', description: '', max_points: 10 }); },
      removeRubricRow(i) { this.assignmentForm.rubric.splice(i, 1); },

      async saveAssignmentSettings() {
        if (!this.editLesson) return;
        this.assignmentSaving = true; this.assignmentError = '';
        const rubricObj = {};
        (this.assignmentForm.rubric || []).forEach(r => {
          if (r.criterion) rubricObj[r.criterion] = { description: r.description, max_points: Number(r.max_points) };
        });
        const payload = {
          title: this.lessonForm.title,
          description: this.assignmentForm.description,
          instructions: this.assignmentForm.instructions,
          lesson: this.editLesson.id, course: this.course.id,
          due_date: this.assignmentForm.due_date ? new Date(this.assignmentForm.due_date).toISOString() : null,
          max_score: this.assignmentForm.max_score, passing_score: this.assignmentForm.passing_score,
          max_file_size_mb: this.assignmentForm.max_file_size_mb,
          allowed_file_types: this.assignmentForm.allowed_file_types
            .split(',').map(s => s.trim()).filter(Boolean),
          rubric: rubricObj,
          late_submission_allowed: this.assignmentForm.late_submission_allowed,
          late_penalty_percent: this.assignmentForm.late_penalty_percent,
          late_submission_deadline: this.assignmentForm.late_submission_deadline
            ? new Date(this.assignmentForm.late_submission_deadline).toISOString() : null,
        };
        const url = this.assignmentForm.id ? `/api/v1/assignments/${this.assignmentForm.id}/` : '/api/v1/assignments/';
        const method = this.assignmentForm.id ? 'PATCH' : 'POST';
        try {
          const res = await Auth.apiFetch(url, { method, headers: { 'Content-Type': 'application/json' },
                                                  body: JSON.stringify(payload) });
          if (res && res.ok) {
            const a = await res.json();
            this.assignmentForm.id = a.id;
            await this.load();
          } else {
            this.assignmentError = this.errorMessageFrom(res ? await res.text() : '', res ? res.status : 0);
          }
        } catch { this.assignmentError = I.networkError || 'Network error'; }
        this.assignmentSaving = false;
      },
```

- [ ] **Step 4: Manual QA**

Restart `runserver`. As a teacher account:
1. Create a lesson with type "assignment", save it, reopen for edit — confirm
   "Assignment settings" appears.
2. Fill description, due date, total points, save — confirm no error.
3. Add two rubric rows with criterion/description/max points, save — reopen the
   lesson, confirm the rubric rows come back populated.
4. Set "Allow late submissions", set a late deadline *before* the due date, save —
   confirm the server rejects it with a visible inline error (Task 4's validation).
5. Fix the late deadline to be after the due date, save — confirm it succeeds.

- [ ] **Step 5: Commit**

```bash
git add templates/teach/builder.html
git commit -m "feat(teach): inline assignment settings and rubric editor in the course builder"
```

---

### Task 8: Incomplete/complete badges on lesson cards

**Files:**
- Modify: `templates/teach/builder.html`

**Interfaces:**
- Consumes: `quiz_question_count`, `assignment_id` on each lesson row (from `d.modules[].lessons[]`,
  Task 5's fields, already present in the `course` load `builder()` already performs).
- Produces: `lessonBadge(l)` method, used in the lesson-row template.

- [ ] **Step 1: Add i18n strings**

Add alongside the existing strings:

```django
{% trans "questions" as t_questions_suffix %}
{% trans "incomplete" as t_incomplete %}
{% trans "Quiz not configured" as t_quiz_not_configured %}
{% trans "Assignment not configured" as t_assignment_not_configured %}
```

Append to the `{% i18n_script %}` call:
`questionsSuffix=t_questions_suffix incomplete=t_incomplete
quizNotConfigured=t_quiz_not_configured assignmentNotConfigured=t_assignment_not_configured`

- [ ] **Step 2: Add the `lessonBadge` method**

Add to the Alpine component, near `typeIcon` (after it, still in the general helpers
area around line 297):

```javascript
      lessonBadge(l) {
        if (l.content_type === 'quiz') {
          const n = l.quiz_question_count;
          if (n === null || n === undefined) {
            return { text: I.quizNotConfigured || 'Quiz not configured', warn: true };
          }
          if (n === 0) {
            return { text: '0 ' + (I.questionsSuffix || 'questions') + ' — ' + (I.incomplete || 'incomplete'), warn: true };
          }
          return { text: n + ' ' + (I.questionsSuffix || 'questions'), warn: false };
        }
        if (l.content_type === 'assignment' && !l.assignment_id) {
          return { text: I.assignmentNotConfigured || 'Assignment not configured', warn: true };
        }
        return null;
      },
```

- [ ] **Step 3: Render the badge on each lesson row**

In the lesson-row template (line 96-100, the block rendering `l.title`/type/duration),
insert a badge right after the existing duration `<p>` (after line 99, before the
`is_published` status `<span>` at line 101):

```django
              <div class="min-w-0 flex-1">
                <p class="text-sm text-text truncate" x-text="l.title"></p>
                <p class="text-xs text-muted"><span x-text="typeLabel(l.content_type)"></span><template x-if="l.duration_minutes"><span> · <span x-text="l.duration_minutes"></span><span x-text="BUILDER_I18N.minSuffix"></span></span></template></p>
                <template x-if="lessonBadge(l)">
                  <p class="text-[11px] mt-0.5" :class="lessonBadge(l).warn ? 'text-amber' : 'text-muted'" x-text="lessonBadge(l).text"></p>
                </template>
              </div>
```

(This replaces the existing three-line `<div class="min-w-0 flex-1">...</div>` block
with the four-line version above — same opening/closing tags, one new `<template>`
inserted.)

- [ ] **Step 4: Manual QA**

Restart `runserver`. On `/teach/courses/<slug>/builder/`:
1. A freshly created quiz lesson (no `Quiz` row yet) shows "Quiz not configured" in
   amber.
2. After saving quiz settings but before adding any question, it shows
   "0 questions — incomplete" in amber.
3. After adding one question, it shows "1 questions" in the muted (non-warning) color
   — note the "1 questions" (not "1 question") grammar is accepted as-is for this
   slice; pluralization would need `ngettext`, out of scope here since the count is
   client-side and not a translated string.
4. A freshly created assignment lesson (no `Assignment` row yet) shows "Assignment not
   configured" in amber; after saving assignment settings, the badge disappears.
5. Non-quiz/assignment lesson types show no badge at all (unchanged from before).

- [ ] **Step 5: Commit**

```bash
git add templates/teach/builder.html
git commit -m "feat(teach): show incomplete-state badges for quiz/assignment lessons"
```

---

### Task 9: Full regression pass

**Files:** none (verification only)

- [ ] **Step 1: Run the targeted area**

Run: `venv/Scripts/python.exe -m pytest apps/quizzes/ apps/assignments/ apps/lessons/ apps/modules/ apps/courses/ tests/test_teach_authoring.py tests/test_institution_isolation.py tests/test_institution_isolation_phase2.py tests/test_admin_console.py -v`

Expected: all PASS.

- [ ] **Step 2: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`

Expected: same pass/fail counts as this branch's baseline before this plan started,
plus the new tests from Tasks 1-5, all passing. If any pre-existing test now fails:

1. Read its failure — is it because this plan's change touched behavior it asserts on
   (e.g. a test doing exact-equality on a lesson serializer's full field set, broken by
   Task 5's three new fields), or an unrelated pre-existing flake?
2. If caused by this plan: fix the regression in the plan's code (not by weakening the
   test), then re-run that one test file, then re-run the full suite again.
3. Do not delete or loosen an assertion to make it pass.

- [ ] **Step 3: `makemigrations --check`**

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: "No changes detected" — this plan adds no model fields.

- [ ] **Step 4: Final commit (only if Step 2 required fixes)**

```bash
git add -A
git commit -m "fix: address regressions found in full-suite run"
```

(Skip this commit if Step 2 required no changes.)

---

## Self-review notes (from the plan author, not a task)

- Spec coverage: every numbered item in the spec's "What gets built" section (1-6) maps
  to a task above (1→Task 1, 2→Task 2, 3→Task 3, 4→Task 4, 5→Task 5, 6→Tasks 6-8).
- No task introduces a migration — confirmed by re-checking every field referenced
  against `apps/quizzes/models.py`, `apps/assignments/models.py`,
  `apps/lessons/models.py` read during planning.
- Type/name consistency check: `quizForm`/`questions`/`assignmentForm` state names and
  `loadQuiz`/`saveQuizSettings`/`loadAssignment`/`saveAssignmentSettings`/`lessonBadge`
  method names are used identically across Tasks 6, 7, and 8 — Task 8's `lessonBadge`
  reads `l.quiz_question_count`/`l.assignment_id`, which are exactly the field names
  Task 5 adds to `LessonListSerializer`.
