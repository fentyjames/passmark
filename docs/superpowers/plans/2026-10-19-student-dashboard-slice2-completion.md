# Student Dashboard Slice 2 (Completion, Certificates, Standing) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show each student's per-course standing toward the certificate, their completed courses and their recent certificates on `/dashboard/`, using one shared definition of "what counts", which also fixes certificate eligibility and progress.

**Architecture:**
- A new `apps/certificates/standing.py` defines the countable lessons, graded quizzes and graded assignments for a list of courses, and computes a `Standing` per course in a fixed number of grouped queries.
- Certificate eligibility, `Enrollment` progress, next-lesson resolution and the `student_summary` API all read it.
- A one-off management command recalculates existing enrollments.
- The dashboard template reuses the existing course card with new branches, plus two new sections.

**Tech Stack:** Django 5 + DRF, pytest-django (SQLite), Alpine.js 3 templates, the repo's `al_makemessages` i18n tooling.

**Spec:** `docs/superpowers/specs/2026-10-19-student-dashboard-slice2-completion-design.md`. Read it first; this plan argues from it. Three planning amendments are marked inline in the spec:
- begin vs resume keeps Slice 1's meaning;
- a bulk `resolve_next_lessons`;
- the recalculation command also issues certificates for already-completed enrollments.

## Global Constraints

- Python: `venv/Scripts/python.exe` (Windows). Tests: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider <path>`. Settings: `config.settings.development` (SQLite, LocMem).
- **No new models, fields or migrations.** `manage.py makemigrations --check --dry-run` must print `No changes detected`.
- All PKs are UUIDs. Course ids passed to `standing.py` are `uuid.UUID` values (`course.id` / `enrollment.course_id`), never strings.
- Every `.values(...).annotate(...)` on a model with `Meta.ordering` (Lesson, LessonProgress, Quiz, QuizAttempt, Assignment, AssignmentSubmission) must call `.order_by()` first, or the ordering columns leak into GROUP BY.
- Never use `Max()` on a boolean (it fails on Postgres). Use `Count('id', filter=Q(...))`.
- Never return another student's data. Every progress, attempt, submission and certificate query filters on the requesting student.
- Certificate payloads on the dashboard never include `pdf_file`, `student`, `revoked_reason`, or a bare `verification_code`.
- UI:
  - `--t-*` token utilities only, no raw hex;
  - `{% trans %}` for template strings, and `gettext` / `ngettext` + `interpolate` for JS strings, never number + translated fragment concatenation;
  - no `focus:outline-none`;
  - icon-only controls need an `aria-label`;
  - one primary button per card.
- Tailwind: use only utilities already in `static/css/tailwind.css`. If you add one, `npm run build:css`, bump `tailwind.css?v=10` to `?v=11` in **both** `templates/base.html` and `templates/accounts/auth_base.html`, and update the `?v=` assertions in `tests/test_pages.py`.
- Restart any running `runserver` after template edits.
- Commit messages are Conventional Commits with a scope, ending with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Test fixtures: `Module.is_published` **defaults to False**. Any test module that should count toward progress or eligibility must be created with `is_published=True`. When an existing test breaks only because its module fixture lacks `is_published=True`, add it there (precedent: commit c6cef47). Never weaken an assertion.
- Certificate issuance writes PDFs to `MEDIA_ROOT`. New pytest files that can trigger issuance must point `MEDIA_ROOT` at `tmp_path` (autouse fixture shown in Task 1).

## Review Focus

1. **Best attempt failed, an earlier attempt passed:** the quiz still counts as passed. Test in Task 1.
2. **Graded quizzes exist but none attempted:** `average_score` is `None`, not `0` or `100`. Test in Task 1.
3. **Legacy completed enrollment with `completed_at = NULL`:** it sorts last in `completed_courses` and shows a status label without a date; recalculation stamps `completed_at`. Tests in Tasks 3 and 6.
4. **Course whose modules are all unpublished:** standing is all-zero and not eligible, `next_lesson` is `None`, and nothing crashes. Test in Task 6.
5. **Running `recalculate_progress` twice:** the second run reports no changes and issues no duplicate certificate. Test in Task 4.

---

### Task 1: Standing service (`apps/certificates/standing.py`)

**Files:**
- Create: `apps/certificates/standing.py`
- Test: `tests/test_course_standing.py` (new)

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `countable_lessons(course_ids: Iterable[UUID]) -> QuerySet[Lesson]`
  - `graded_quizzes(course_ids) -> QuerySet[Quiz]` (each row annotated `resolved_course_id: UUID`)
  - `graded_assignments(course_ids) -> QuerySet[Assignment]` (annotated `resolved_course_id`)
  - `Standing` (frozen dataclass): fields `lessons_total`, `lessons_done`, `quizzes_total`, `quizzes_passed`, `assignments_total`, `assignments_submitted`, `assignments_graded` (all `int`), `average_score: float | None`; property `eligible: bool`; methods `remaining() -> dict` with keys `lessons`, `quizzes`, `assignments_to_submit`, `assignments_awaiting_grading`, and `as_dict() -> dict` (all fields + `eligible` + `remaining`).
  - `course_standing_bulk(student, course_ids) -> dict[UUID, Standing]`, with a key for **every** id passed in.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_course_standing.py`:

```python
"""Student dashboard Slice 2: the shared standing service (what counts toward
finishing a course). See docs/superpowers/specs/2026-10-19-student-dashboard-
slice2-completion-design.md §4."""
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.assignments.models import Assignment, AssignmentSubmission
from apps.certificates.standing import (
    Standing, countable_lessons, course_standing_bulk, graded_assignments, graded_quizzes,
)
from apps.courses.models import Course
from apps.lessons.models import Lesson
from apps.modules.models import Module
from apps.progress.models import LessonProgress
from apps.quizzes.models import Quiz, QuizAttempt

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _tmp_media(settings, tmp_path):
    # LessonProgress/QuizAttempt saves fire certificate auto-issue, which writes a PDF.
    settings.MEDIA_ROOT = str(tmp_path)


@pytest.fixture
def teacher():
    return User.objects.create_user(email='st-teacher@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def student():
    return User.objects.create_user(email='st-student@passmark.online', password='pw12345!', role='student')


@pytest.fixture
def other_student():
    return User.objects.create_user(email='st-other@passmark.online', password='pw12345!', role='student')


def mk_course(teacher, slug):
    return Course.objects.create(title=slug, slug=slug, description='d', instructor=teacher,
                                 status='published', level='beginner')


def mk_module(course, order=1, **kw):
    kw.setdefault('is_published', True)
    return Module.objects.create(course=course, title=f'M{order}', slug=f'm{order}', order=order, **kw)


def mk_lesson(module, order=1, **kw):
    kw.setdefault('is_published', True)
    kw.setdefault('is_active', True)
    return Lesson.objects.create(module=module, title=f'L{order}', slug=f'l{order}',
                                 content_type='text', order=order, **kw)


def done(student, lesson):
    return LessonProgress.objects.create(student=student, lesson=lesson, is_completed=True,
                                         completion_percentage=100)


def mk_quiz(course=None, module=None, lesson=None, **kw):
    kw.setdefault('quiz_type', Quiz.TYPE_GRADED)
    kw.setdefault('is_published', True)
    return Quiz.objects.create(course=course, module=module, lesson=lesson, title='Q', **kw)


def attempt(student, quiz, pct, passed, n=1):
    return QuizAttempt.objects.create(quiz=quiz, student=student, attempt_number=n,
                                      status=QuizAttempt.STATUS_GRADED, score=pct, max_score=100,
                                      percentage=pct, is_passed=passed)


def mk_assignment(course, **kw):
    kw.setdefault('is_published', True)
    return Assignment.objects.create(course=course, title='A', description='d',
                                     due_date=timezone.now() + timedelta(days=7), **kw)


def submit(student, assignment, status=AssignmentSubmission.STATUS_SUBMITTED):
    return AssignmentSubmission.objects.create(assignment=assignment, student=student,
                                               status=status, text_submission='x')


class TestCountableLessons:
    def test_excludes_inactive_lesson_deleted_module_and_unpublished_module(self, teacher):
        c = mk_course(teacher, 'cl')
        live = mk_lesson(mk_module(c, 1), 1)
        mk_lesson(live.module, 2, is_active=False)
        mk_lesson(mk_module(c, 2, is_active=False), 1)      # soft-deleted module
        mk_lesson(mk_module(c, 3, is_published=False), 1)   # unpublished module
        assert list(countable_lessons([c.id])) == [live]


class TestGradedSets:
    def test_quiz_filters_and_three_way_linkage(self, teacher):
        c = mk_course(teacher, 'gq')
        m = mk_module(c)
        l = mk_lesson(m)
        by_course = mk_quiz(course=c)
        by_module = mk_quiz(module=m)
        by_lesson = mk_quiz(lesson=l)
        mk_quiz(course=c, is_published=False)               # draft
        mk_quiz(course=c, is_active=False)                  # deactivated
        mk_quiz(course=c, quiz_type=Quiz.TYPE_PRACTICE)
        mk_quiz(course=c, quiz_type=Quiz.TYPE_SURVEY)
        rows = {q.id: q.resolved_course_id for q in graded_quizzes([c.id])}
        assert rows == {by_course.id: c.id, by_module.id: c.id, by_lesson.id: c.id}

    def test_quiz_linked_two_ways_counted_once(self, teacher):
        c = mk_course(teacher, 'gq2')
        q = mk_quiz(course=c, module=mk_module(c))
        assert [x.id for x in graded_quizzes([c.id])] == [q.id]

    def test_assignment_filters(self, teacher):
        c = mk_course(teacher, 'ga')
        live = mk_assignment(c)
        mk_assignment(c, is_published=False)
        mk_assignment(c, is_active=False)
        assert [a.id for a in graded_assignments([c.id])] == [live.id]


class TestStanding:
    def test_counts_and_eligibility(self, teacher, student):
        c = mk_course(teacher, 'st')
        l1 = mk_lesson(mk_module(c), 1)
        l2 = mk_lesson(l1.module, 2)
        q = mk_quiz(course=c)
        a = mk_assignment(c)
        done(student, l1)
        attempt(student, q, 55, False)
        submit(student, a)
        s = course_standing_bulk(student, [c.id])[c.id]
        assert (s.lessons_total, s.lessons_done) == (2, 1)
        assert (s.quizzes_total, s.quizzes_passed) == (1, 0)
        assert (s.assignments_total, s.assignments_submitted, s.assignments_graded) == (1, 1, 0)
        assert s.average_score == 55.0
        assert s.eligible is False
        assert s.remaining() == {'lessons': 1, 'quizzes': 1,
                                 'assignments_to_submit': 0, 'assignments_awaiting_grading': 1}

        done(student, l2)
        attempt(student, q, 90, True, n=2)
        AssignmentSubmission.objects.filter(assignment=a, student=student).update(
            status=AssignmentSubmission.STATUS_GRADED)
        s = course_standing_bulk(student, [c.id])[c.id]
        assert s.eligible is True
        assert s.average_score == 90.0   # best attempt, not the mean of attempts

    def test_earlier_passing_attempt_still_counts_when_best_later_attempt_fails(self, teacher, student):
        # Review Focus 1: "best" is by percentage; passing is any attempt with is_passed.
        c = mk_course(teacher, 'st-pass')
        q = mk_quiz(course=c, passing_score=50)
        attempt(student, q, 60, True, n=1)
        attempt(student, q, 40, False, n=2)
        s = course_standing_bulk(student, [c.id])[c.id]
        assert s.quizzes_passed == 1
        assert s.average_score == 60.0

    def test_average_is_none_when_graded_quizzes_unattempted(self, teacher, student):
        # Review Focus 2
        c = mk_course(teacher, 'st-none')
        mk_lesson(mk_module(c))
        mk_quiz(course=c)
        s = course_standing_bulk(student, [c.id])[c.id]
        assert s.quizzes_total == 1 and s.average_score is None

    def test_no_graded_quizzes_gives_none_average(self, teacher, student):
        c = mk_course(teacher, 'st-noq')
        mk_lesson(mk_module(c))
        assert course_standing_bulk(student, [c.id])[c.id].average_score is None

    def test_zero_countable_lessons_is_never_eligible(self, teacher, student):
        c = mk_course(teacher, 'st-zero')
        s = course_standing_bulk(student, [c.id])[c.id]
        assert s == Standing()
        assert s.eligible is False

    def test_other_students_rows_never_count(self, teacher, student, other_student):
        c = mk_course(teacher, 'st-iso')
        l = mk_lesson(mk_module(c))
        q = mk_quiz(course=c)
        a = mk_assignment(c)
        done(other_student, l)
        attempt(other_student, q, 100, True)
        submit(other_student, a, AssignmentSubmission.STATUS_GRADED)
        s = course_standing_bulk(student, [c.id])[c.id]
        assert (s.lessons_done, s.quizzes_passed, s.assignments_submitted) == (0, 0, 0)

    def test_as_dict_shape(self, teacher, student):
        c = mk_course(teacher, 'st-dict')
        d = course_standing_bulk(student, [c.id])[c.id].as_dict()
        assert set(d) == {'lessons_total', 'lessons_done', 'quizzes_total', 'quizzes_passed',
                          'assignments_total', 'assignments_submitted', 'assignments_graded',
                          'average_score', 'eligible', 'remaining'}


class TestBulk:
    def _course(self, teacher, student, slug, passed):
        c = mk_course(teacher, slug)
        l = mk_lesson(mk_module(c))
        done(student, l)
        attempt(student, mk_quiz(course=c), 80 if passed else 20, passed)
        mk_assignment(c)
        return c

    def test_no_cross_talk_between_courses(self, teacher, student):
        a = self._course(teacher, student, 'bk-a', True)
        b = self._course(teacher, student, 'bk-b', False)
        empty = mk_course(teacher, 'bk-empty')
        res = course_standing_bulk(student, [a.id, b.id, empty.id])
        assert set(res) == {a.id, b.id, empty.id}
        assert res[a.id].quizzes_passed == 1 and res[a.id].average_score == 80.0
        assert res[b.id].quizzes_passed == 0 and res[b.id].average_score == 20.0
        assert res[empty.id] == Standing()

    def test_query_count_constant_in_number_of_courses(self, teacher, student):
        one = [self._course(teacher, student, 'qc-0', True).id]
        five = one + [self._course(teacher, student, f'qc-{i}', i % 2 == 0).id for i in range(1, 5)]

        def count(ids):
            with CaptureQueriesContext(connection) as ctx:
                course_standing_bulk(student, ids)
            return len(ctx.captured_queries)

        assert count(five) == count(one)

    def test_empty_input(self, student):
        assert course_standing_bulk(student, []) == {}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_course_standing.py`
Expected: collection error `ModuleNotFoundError: No module named 'apps.certificates.standing'`.

- [ ] **Step 3: Implement `apps/certificates/standing.py`**

```python
"""What counts toward finishing a course: the single source of truth.

Certificate eligibility (services.check_eligibility), Enrollment progress
(Enrollment.recalculate_progress), next-lesson resolution
(courses.services.resolve_next_lessons) and the student dashboard standing all
read these definitions, so they cannot disagree. Every function takes a list
of course ids (UUIDs) so one call serves a whole dashboard in a fixed number
of queries.
"""
from dataclasses import dataclass

from django.db.models import Count, Max, Q, UUIDField
from django.db.models.functions import Coalesce


def _ids(course_ids):
    return list(dict.fromkeys(course_ids))


def countable_lessons(course_ids):
    """Active lessons in active, published modules of these courses."""
    from apps.lessons.models import Lesson
    return Lesson.objects.filter(
        module__course_id__in=_ids(course_ids),
        is_active=True, module__is_active=True, module__is_published=True,
    )


def _resolved_course():
    # A quiz/assignment may be attached by course, module or lesson; the
    # serializers reject mismatches, so the first non-null path is the course.
    return Coalesce('course_id', 'module__course_id', 'lesson__module__course_id',
                    output_field=UUIDField())


def graded_quizzes(course_ids):
    """Published, active graded quizzes, each annotated with resolved_course_id."""
    from apps.quizzes.models import Quiz
    return (Quiz.objects
            .filter(quiz_type=Quiz.TYPE_GRADED, is_active=True, is_published=True)
            .annotate(resolved_course_id=_resolved_course())
            .filter(resolved_course_id__in=_ids(course_ids)))


def graded_assignments(course_ids):
    """Published, active assignments, each annotated with resolved_course_id."""
    from apps.assignments.models import Assignment
    return (Assignment.objects
            .filter(is_active=True, is_published=True)
            .annotate(resolved_course_id=_resolved_course())
            .filter(resolved_course_id__in=_ids(course_ids)))


@dataclass(frozen=True)
class Standing:
    lessons_total: int = 0
    lessons_done: int = 0
    quizzes_total: int = 0
    quizzes_passed: int = 0
    assignments_total: int = 0
    assignments_submitted: int = 0
    assignments_graded: int = 0
    average_score: float | None = None

    @property
    def eligible(self):
        return (self.lessons_total > 0
                and self.lessons_done >= self.lessons_total
                and self.quizzes_passed >= self.quizzes_total
                and self.assignments_graded >= self.assignments_total)

    def remaining(self):
        return {
            'lessons': max(self.lessons_total - self.lessons_done, 0),
            'quizzes': max(self.quizzes_total - self.quizzes_passed, 0),
            'assignments_to_submit': max(self.assignments_total - self.assignments_submitted, 0),
            'assignments_awaiting_grading': max(self.assignments_submitted - self.assignments_graded, 0),
        }

    def as_dict(self):
        return {
            'lessons_total': self.lessons_total,
            'lessons_done': self.lessons_done,
            'quizzes_total': self.quizzes_total,
            'quizzes_passed': self.quizzes_passed,
            'assignments_total': self.assignments_total,
            'assignments_submitted': self.assignments_submitted,
            'assignments_graded': self.assignments_graded,
            'average_score': self.average_score,
            'eligible': self.eligible,
            'remaining': self.remaining(),
        }


def course_standing_bulk(student, course_ids):
    """{course_id: Standing} for every id given, in a fixed number of queries."""
    from apps.assignments.models import AssignmentSubmission
    from apps.progress.models import LessonProgress
    from apps.quizzes.models import QuizAttempt

    ids = _ids(course_ids)
    if not ids:
        return {}

    lessons = countable_lessons(ids)
    lessons_total = dict(
        lessons.order_by().values('module__course_id')
        .annotate(n=Count('id')).values_list('module__course_id', 'n'))
    lessons_done = dict(
        LessonProgress.objects
        .filter(student=student, is_completed=True, lesson__in=lessons)
        .order_by().values('lesson__module__course_id')
        .annotate(n=Count('lesson_id', distinct=True))
        .values_list('lesson__module__course_id', 'n'))

    quiz_course = dict(graded_quizzes(ids).order_by().values_list('id', 'resolved_course_id'))
    quiz_rows = (QuizAttempt.objects
                 .filter(student=student, quiz_id__in=list(quiz_course))
                 .order_by().values('quiz_id')
                 .annotate(best=Max('percentage'),
                           passes=Count('id', filter=Q(is_passed=True))))

    asg_course = dict(graded_assignments(ids).order_by().values_list('id', 'resolved_course_id'))
    sub_rows = (AssignmentSubmission.objects
                .filter(student=student, assignment_id__in=list(asg_course))
                .order_by().values('assignment_id')
                .annotate(subs=Count('id'),
                          graded=Count('id', filter=Q(status=AssignmentSubmission.STATUS_GRADED))))

    acc = {cid: {'qt': 0, 'qp': 0, 'scores': [], 'at': 0, 'as': 0, 'ag': 0} for cid in ids}
    for cid in quiz_course.values():
        acc[cid]['qt'] += 1
    for row in quiz_rows:
        a = acc[quiz_course[row['quiz_id']]]
        if row['passes']:
            a['qp'] += 1
        if row['best'] is not None:
            a['scores'].append(float(row['best']))
    for cid in asg_course.values():
        acc[cid]['at'] += 1
    for row in sub_rows:
        a = acc[asg_course[row['assignment_id']]]
        if row['subs']:
            a['as'] += 1
        if row['graded']:
            a['ag'] += 1

    return {
        cid: Standing(
            lessons_total=lessons_total.get(cid, 0),
            lessons_done=lessons_done.get(cid, 0),
            quizzes_total=a['qt'],
            quizzes_passed=a['qp'],
            assignments_total=a['at'],
            assignments_submitted=a['as'],
            assignments_graded=a['ag'],
            average_score=round(sum(a['scores']) / len(a['scores']), 2) if a['scores'] else None,
        )
        for cid, a in acc.items()
    }
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_course_standing.py`
Expected: all pass. If `test_query_count_constant_in_number_of_courses` fails, print both query lists. A difference usually means a missing `.order_by()` or a per-row lookup; fix the code, not the test.

- [ ] **Step 5: Commit**

```bash
git add apps/certificates/standing.py tests/test_course_standing.py
git commit -m "feat(certificates): add bulk course standing service

Single definition of what counts toward finishing a course: active lessons
in active+published modules, published+active graded quizzes (matched via
course, module or lesson) and assignments. course_standing_bulk computes a
Standing per course in a fixed number of grouped queries.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Rewire certificate eligibility and final score onto the standing service

**Files:**
- Modify: `apps/certificates/services.py` (`check_eligibility`, `_compute_final_score`; add `certificate_summary`)
- Test: `apps/certificates/tests.py` (extend; fix the `build_course` fixture)

**Interfaces:**
- Consumes: `course_standing_bulk`, `graded_quizzes` (Task 1).
- Produces:
  - `check_eligibility(student, course) -> (bool, dict)` with the unchanged keys `total_lessons`, `completed_lessons`, `lessons_ok`, `quizzes_total`, `quizzes_ok`, `assignments_total`, `assignments_ok`.
  - `certificate_summary(cert) -> dict` with keys `id`, `course_title`, `course_slug`, `certificate_number`, `final_score` (float), `issue_date` (ISO str or None), `state` (`'valid' | 'revoked' | 'expired'`), `verify_url` (used by Task 6). The caller must `select_related('course')`.

- [ ] **Step 1: Fix the existing fixture, then write the failing tests**

In `apps/certificates/tests.py`, `build_course` creates its module with the default `is_published=False`, which no longer counts after this task. Change:

```python
    module = Module.objects.create(course=course, title='M1', order=1)
```
to
```python
    module = Module.objects.create(course=course, title='M1', order=1, is_published=True)
```

and, in the same function, give the graded quiz `is_published=True` (draft quizzes no longer gate eligibility):

```python
        quiz = Quiz.objects.create(course=course, title='Final', quiz_type=Quiz.TYPE_GRADED,
                                   is_published=True)
```

Append to `apps/certificates/tests.py`:

```python
@override_settings(MEDIA_ROOT=TMP_MEDIA)
class StandingBackedEligibilityTests(APITestCase):
    """check_eligibility now reads apps.certificates.standing (Slice 2 spec §4.4)."""

    def setUp(self):
        self.teacher = User.objects.create_user(email='t2@example.com', password='pw12345!',
                                                 first_name='Tea', last_name='Cher', role='teacher')
        self.student = User.objects.create_user(email='s2@example.com', password='pw12345!',
                                                 role='student')

    def test_details_shape_unchanged(self):
        course, _, _, _ = build_course(self.teacher)
        _, details = services.check_eligibility(self.student, course)
        self.assertEqual(set(details), {'total_lessons', 'completed_lessons', 'lessons_ok',
                                        'quizzes_total', 'quizzes_ok',
                                        'assignments_total', 'assignments_ok'})

    def test_draft_graded_quiz_no_longer_blocks(self):
        course, _, lesson, _ = build_course(self.teacher)
        Quiz.objects.create(course=course, title='Draft', quiz_type=Quiz.TYPE_GRADED,
                            is_published=False)
        Enrollment.objects.create(student=self.student, course=course)
        complete_lesson(self.student, lesson)
        eligible, details = services.check_eligibility(self.student, course)
        self.assertTrue(eligible)
        self.assertEqual(details['quizzes_total'], 0)
        self.assertTrue(Certificate.objects.filter(student=self.student, course=course).exists())

    def test_lesson_in_deleted_module_no_longer_blocks(self):
        course, _, lesson, _ = build_course(self.teacher)
        gone = Module.objects.create(course=course, title='Gone', order=2,
                                     is_published=True, is_active=False)
        Lesson.objects.create(module=gone, title='Hidden', content_type='text',
                              is_active=True, order=1)
        complete_lesson(self.student, lesson)
        eligible, details = services.check_eligibility(self.student, course)
        self.assertTrue(eligible)
        self.assertEqual(details['total_lessons'], 1)

    def test_final_score_ignores_draft_quizzes(self):
        course, _, _, quiz = build_course(self.teacher, with_quiz=True)
        draft = Quiz.objects.create(course=course, title='Draft', quiz_type=Quiz.TYPE_GRADED,
                                    is_published=False)
        QuizAttempt.objects.create(quiz=quiz, student=self.student, percentage=80, is_passed=True)
        QuizAttempt.objects.create(quiz=draft, student=self.student, percentage=10, is_passed=False)
        self.assertEqual(services._compute_final_score(self.student, course), 80.0)

    def test_certificate_summary_states_and_safe_fields(self):
        course, _, _, _ = build_course(self.teacher)
        cert = Certificate.objects.create(student=self.student, course=course, title='C')
        cert = Certificate.objects.select_related('course').get(pk=cert.pk)
        s = services.certificate_summary(cert)
        self.assertEqual(s['state'], 'valid')
        self.assertEqual(s['verify_url'], f'/certificates/verify/{cert.verification_code}/')
        self.assertEqual(set(s), {'id', 'course_title', 'course_slug', 'certificate_number',
                                  'final_score', 'issue_date', 'state', 'verify_url'})
        from datetime import timedelta
        cert.expiry_date = timezone.now() - timedelta(days=1)
        self.assertEqual(services.certificate_summary(cert)['state'], 'expired')
        cert.is_revoked = True
        self.assertEqual(services.certificate_summary(cert)['state'], 'revoked')
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/certificates/tests.py`
Expected: `test_draft_graded_quiz_no_longer_blocks`, `test_lesson_in_deleted_module_no_longer_blocks` and `test_final_score_ignores_draft_quizzes` fail on assertions; `test_certificate_summary_states_and_safe_fields` fails with `AttributeError: ... has no attribute 'certificate_summary'`. The pre-existing tests pass.

- [ ] **Step 3: Implement**

In `apps/certificates/services.py`, replace the whole body of `check_eligibility` (keep its signature and docstring first line):

```python
def check_eligibility(student, course):
    """
    Return (eligible: bool, details: dict) for a student/course pair.
    What counts is defined once in apps.certificates.standing.
    """
    from .standing import course_standing_bulk

    s = course_standing_bulk(student, [course.id])[course.id]
    details = {
        'total_lessons': s.lessons_total,
        'completed_lessons': s.lessons_done,
        'lessons_ok': s.lessons_total > 0 and s.lessons_done >= s.lessons_total,
        'quizzes_total': s.quizzes_total,
        'quizzes_ok': s.quizzes_passed >= s.quizzes_total,
        'assignments_total': s.assignments_total,
        'assignments_ok': s.assignments_graded >= s.assignments_total,
    }
    return s.eligible, details
```

In `_compute_final_score`, replace the line
`graded_quizzes = Quiz.objects.filter(course=course, quiz_type=Quiz.TYPE_GRADED)` with:

```python
    from .standing import graded_quizzes as _graded
    graded_quizzes = _graded([course.id])
```

and delete the `from apps.quizzes.models import Quiz, QuizAttempt` import there, keeping `QuizAttempt` (`from apps.quizzes.models import QuizAttempt`). The rest of the function (Max percentage per quiz, mean, `100.00` when none) is unchanged.

Add after `verify_url`:

```python
def certificate_summary(cert):
    """Dashboard-safe view of a certificate. No PDF path, student or
    revocation reason; the verification code only travels inside the public
    verify URL. Callers should select_related('course')."""
    if cert.is_revoked:
        state = 'revoked'
    elif cert.expiry_date and cert.expiry_date < timezone.now():
        state = 'expired'
    else:
        state = 'valid'
    return {
        'id': str(cert.id),
        'course_title': cert.course.title,
        'course_slug': cert.course.slug,
        'certificate_number': cert.certificate_number,
        'final_score': float(cert.final_score),
        'issue_date': cert.issue_date.isoformat() if cert.issue_date else None,
        'state': state,
        'verify_url': verify_path(cert),
    }
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/certificates/tests.py tests/test_course_standing.py tests/test_institution_isolation.py`
Expected: all pass. If an existing test fails only because its module or graded-quiz fixture lacks `is_published=True`, add the flag to that fixture (Global Constraints); never change an assertion.

- [ ] **Step 5: Commit**

```bash
git add apps/certificates/services.py apps/certificates/tests.py
git commit -m "fix(certificates): base eligibility and final score on the standing service

Draft/inactive graded quizzes and assignments no longer block certificates,
lessons in deleted or unpublished modules no longer count, quizzes linked
only by module/lesson are found, and the per-quiz N+1 is gone. Adds
certificate_summary() for the dashboard.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 3: `Enrollment` progress on countable lessons (`compute_progress` / `recalculate_progress`)

**Files:**
- Modify: `apps/courses/models.py` (`Enrollment.update_progress`, about lines 305–330)
- Modify: `tests/test_dashboard_student.py` (fixture flags only)
- Test: `tests/test_enrollment_progress.py` (new)

**Interfaces:**
- Consumes: `countable_lessons` (Task 1).
- Produces:
  - `Enrollment.compute_progress() -> tuple[int, int, float, bool]`, i.e. `(total, done, pct, would_complete)`. It is read-only and never writes. `pct` is the existing `progress_percentage` when `total == 0`. `would_complete` is `pct >= 100 and status != 'completed'`.
  - `Enrollment.recalculate_progress(touch: bool = True) -> None`, which saves via `save()` so signals fire.
  - `Enrollment.update_progress()`, which delegates with `touch=True`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_enrollment_progress.py`:

```python
"""Slice 2 §5.1: Enrollment progress counts only countable lessons, and
completed_at is stamped once."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.courses.models import Course, Enrollment
from apps.lessons.models import Lesson
from apps.modules.models import Module
from apps.progress.models import LessonProgress

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _tmp_media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)


@pytest.fixture
def teacher():
    return User.objects.create_user(email='ep-teacher@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def student():
    return User.objects.create_user(email='ep-student@passmark.online', password='pw12345!', role='student')


def build(teacher, slug='ep'):
    """Course with 2 countable lessons + 1 in a deleted module + 1 in an unpublished module."""
    c = Course.objects.create(title=slug, slug=slug, description='d', instructor=teacher,
                              status='published', level='beginner')
    m = Module.objects.create(course=c, title='M1', slug='m1', order=1, is_published=True)
    live = [Lesson.objects.create(module=m, title=f'L{i}', slug=f'l{i}', content_type='text',
                                  order=i, is_active=True, is_published=True) for i in (1, 2)]
    gone = Module.objects.create(course=c, title='Gone', slug='gone', order=2,
                                 is_published=True, is_active=False)
    Lesson.objects.create(module=gone, title='G', slug='g', content_type='text', order=1,
                          is_active=True, is_published=True)
    draft = Module.objects.create(course=c, title='Draft', slug='draft', order=3, is_published=False)
    Lesson.objects.create(module=draft, title='D', slug='d', content_type='text', order=1,
                          is_active=True, is_published=True)
    return c, live


def finish(student, lesson):
    LessonProgress.objects.create(student=student, lesson=lesson, is_completed=True,
                                  completion_percentage=100)


class TestComputeProgress:
    def test_counts_only_countable_lessons_and_writes_nothing(self, teacher, student):
        c, live = build(teacher)
        e = Enrollment.objects.create(student=student, course=c, status='active')
        finish(student, live[0])
        before = Enrollment.objects.filter(pk=e.pk).values().get()
        assert e.compute_progress() == (2, 1, 50.0, False)
        assert Enrollment.objects.filter(pk=e.pk).values().get() == before

    def test_would_complete_flag(self, teacher, student):
        c, live = build(teacher)
        e = Enrollment.objects.create(student=student, course=c, status='active')
        for l in live:
            finish(student, l)
        assert e.compute_progress() == (2, 2, 100.0, True)

    def test_zero_countable_lessons_keeps_existing_percentage(self, teacher, student):
        c = Course.objects.create(title='z', slug='z', description='d', instructor=teacher)
        e = Enrollment.objects.create(student=student, course=c, status='active',
                                      progress_percentage=30)
        assert e.compute_progress() == (0, 0, 30.0, False)


class TestRecalculateProgress:
    def test_update_progress_completes_and_bumps_last_accessed(self, teacher, student):
        c, live = build(teacher)
        e = Enrollment.objects.create(student=student, course=c, status='active')
        for l in live:
            finish(student, l)
        e.update_progress()
        e.refresh_from_db()
        assert (e.total_lessons, e.completed_lessons) == (2, 2)
        assert float(e.progress_percentage) == 100.0
        assert e.status == Enrollment.STATUS_COMPLETED
        assert e.completed_at is not None
        assert e.last_accessed_at is not None

    def test_touch_false_leaves_last_accessed_alone(self, teacher, student):
        c, live = build(teacher)
        stamp = timezone.now() - timedelta(days=30)
        e = Enrollment.objects.create(student=student, course=c, status='active')
        Enrollment.objects.filter(pk=e.pk).update(last_accessed_at=stamp)
        e.refresh_from_db()
        finish(student, live[0])
        e.recalculate_progress(touch=False)
        e.refresh_from_db()
        assert e.last_accessed_at == stamp
        assert float(e.progress_percentage) == 50.0

    def test_completed_at_is_stamped_once(self, teacher, student):
        c, live = build(teacher)
        first = timezone.now() - timedelta(days=10)
        e = Enrollment.objects.create(student=student, course=c, status='completed',
                                      completed_at=first)
        for l in live:
            finish(student, l)
        e.recalculate_progress()
        e.refresh_from_db()
        assert e.completed_at == first

    def test_legacy_completed_without_date_gets_stamped(self, teacher, student):
        # Review Focus 3
        c, live = build(teacher)
        e = Enrollment.objects.create(student=student, course=c, status='completed')
        assert e.completed_at is None
        e.recalculate_progress(touch=False)
        e.refresh_from_db()
        assert e.completed_at is not None

    def test_never_reverts_completed_when_lessons_are_added(self, teacher, student):
        c, live = build(teacher)
        e = Enrollment.objects.create(student=student, course=c, status='active')
        for l in live:
            finish(student, l)
        e.update_progress()
        Lesson.objects.create(module=live[0].module, title='New', slug='new', content_type='text',
                              order=9, is_active=True, is_published=True)
        e.update_progress()
        e.refresh_from_db()
        assert e.status == Enrollment.STATUS_COMPLETED
        assert e.total_lessons == 3
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_enrollment_progress.py`
Expected: failures with `AttributeError: 'Enrollment' object has no attribute 'compute_progress'` / `recalculate_progress`, and `test_update_progress_completes_and_bumps_last_accessed` failing on `total_lessons` (4 instead of 2).

- [ ] **Step 3: Implement**

In `apps/courses/models.py`, replace the whole `update_progress` method of `Enrollment` with:

```python
    def compute_progress(self):
        """Read-only: (total, done, percentage, would_complete) under the
        countable-lesson rules in apps.certificates.standing. Never writes."""
        from apps.certificates.standing import countable_lessons
        from apps.progress.models import LessonProgress

        lessons = countable_lessons([self.course_id])
        total = lessons.count()
        done = LessonProgress.objects.filter(
            student_id=self.student_id, lesson__in=lessons, is_completed=True
        ).count()
        pct = round((done / total) * 100, 2) if total > 0 else float(self.progress_percentage)
        would_complete = pct >= 100 and self.status != self.STATUS_COMPLETED
        return total, done, pct, would_complete

    def recalculate_progress(self, touch=True):
        """Recompute and save progress. `touch=False` (bulk recalculation)
        leaves last_accessed_at alone so "Continue Learning" order is kept.
        Never reverts a completed enrollment; stamps completed_at once."""
        total, done, pct, would_complete = self.compute_progress()
        self.total_lessons = total
        self.completed_lessons = done
        self.progress_percentage = pct
        if would_complete:
            self.status = self.STATUS_COMPLETED
        if self.status == self.STATUS_COMPLETED and self.completed_at is None:
            self.completed_at = timezone.now()
        if touch:
            self.last_accessed_at = timezone.now()
        self.save()

    def update_progress(self):
        """Recalculate and update progress (records an access)."""
        self.recalculate_progress(touch=True)
```

`timezone` is already imported in this module; confirm with `grep -n "^from django.utils import timezone" apps/courses/models.py`.

- [ ] **Step 4: Fix the existing Slice 1 fixtures**

In `tests/test_dashboard_student.py`, add `is_published=True` to every `Module.objects.create(...)` call, since they all model live, learner-visible modules. Find them with `grep -n "Module.objects.create" tests/test_dashboard_student.py` and edit each one. For example,
`module = Module.objects.create(course=course, title='M1', order=1)` becomes
`module = Module.objects.create(course=course, title='M1', order=1, is_published=True)`.

- [ ] **Step 5: Run the targeted tests**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_enrollment_progress.py tests/test_dashboard_student.py tests/test_course_standing.py apps/certificates/tests.py`
Expected: all pass.

- [ ] **Step 6: Full-suite fixture sweep**

Tasks 1–3 change what counts for every progress and certificate path, so run the whole suite once (about 35 minutes; run it in the background):

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider 2>&1 | tail -30`
Expected: only the known flaky `tests/test_content_variants.py::test_deliver_returns_video_variant_not_a_stray_same_tier_audio_row` may fail.

For any other failure: if the test's `Module` (or graded `Quiz` / `Assignment`) fixture lacks `is_published=True` and the test is about a learner-visible course, add the flag and re-run that file. If the failure is anything else, stop and report it; it's a real regression.

- [ ] **Step 7: Commit**

```bash
git add apps/courses/models.py tests/test_enrollment_progress.py tests/test_dashboard_student.py
# plus any fixture files fixed in Step 6
git commit -m "fix(courses): count only countable lessons in Enrollment progress

Lessons in soft-deleted or unpublished modules made 100% unreachable.
Splits update_progress into a read-only compute_progress() and
recalculate_progress(touch=...); completed_at is stamped once.
Test fixtures now publish the modules they model as live.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: `manage.py recalculate_progress`

**Files:**
- Create: `apps/courses/management/commands/recalculate_progress.py`
- Test: `tests/test_enrollment_progress.py` (append)

**Interfaces:**
- Consumes:
  - `Enrollment.compute_progress()` and `Enrollment.recalculate_progress(touch=False)` (Task 3);
  - `course_standing_bulk` (Task 1);
  - the existing `apps.certificates.services.issue_certificate(student, course)`, which is a no-op when the student isn't eligible or already holds a valid certificate.
- Produces: the command `recalculate_progress [--course SLUG] [--dry-run]`. Its stdout ends with one of these summary lines:
  - real run: `Summary: changed=<n> completed=<n> certificates=<n> errors=<n>`
  - dry run: `Summary (dry run): changed=<n> completed=<n> certificate_eligible=<n> errors=<n>`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_enrollment_progress.py`:

```python
from io import StringIO

from django.core.management import CommandError, call_command

from apps.certificates.models import Certificate


def run(*args):
    out, err = StringIO(), StringIO()
    call_command('recalculate_progress', *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def stale(student, course, live):
    """An enrollment whose stored progress predates the countable-lesson fix:
    both live lessons done, but stored as 50% of 4 lessons and still active."""
    e = Enrollment.objects.create(student=student, course=course, status='active')
    for l in live:
        finish(student, l)
    Enrollment.objects.filter(pk=e.pk).update(
        status='active', total_lessons=4, completed_lessons=2, progress_percentage=50,
        completed_at=None, certificate_issued=False)
    Certificate.objects.filter(student=student, course=course).delete()
    e.refresh_from_db()
    return e


class TestRecalculateCommand:
    def test_dry_run_writes_nothing(self, teacher, student):
        c, live = build(teacher)
        e = stale(student, c, live)
        before = Enrollment.objects.filter(pk=e.pk).values().get()
        out, _ = run('--dry-run')
        assert Enrollment.objects.filter(pk=e.pk).values().get() == before
        assert not Certificate.objects.filter(student=student).exists()
        assert '50.0% → 100.0%' in out
        assert 'Summary (dry run): changed=1 completed=1 certificate_eligible=1 errors=0' in out

    def test_real_run_updates_and_issues_certificate(self, teacher, student):
        c, live = build(teacher)
        e = stale(student, c, live)
        out, _ = run()
        e.refresh_from_db()
        assert e.status == Enrollment.STATUS_COMPLETED
        assert float(e.progress_percentage) == 100.0
        assert Certificate.objects.filter(student=student, course=c, is_revoked=False).count() == 1
        assert 'Summary: changed=1 completed=1 certificates=1 errors=0' in out

    def test_already_completed_but_blocked_enrollment_gets_its_certificate(self, teacher, student):
        # Completed long ago; progress row already right, certificate blocked by the old rules.
        c, live = build(teacher)
        e = stale(student, c, live)
        Enrollment.objects.filter(pk=e.pk).update(
            status='completed', total_lessons=2, progress_percentage=100,
            completed_at=timezone.now())
        out, _ = run()
        assert Certificate.objects.filter(student=student, course=c).count() == 1
        assert 'changed=0' in out and 'certificates=1' in out

    def test_second_run_is_a_no_op(self, teacher, student):
        # Review Focus 5
        c, live = build(teacher)
        stale(student, c, live)
        run()
        out, _ = run()
        assert 'Summary: changed=0 completed=0 certificates=0 errors=0' in out
        assert Certificate.objects.filter(student=student, course=c).count() == 1

    def test_course_filter(self, teacher, student):
        c1, live1 = build(teacher, 'ep-one')
        c2, live2 = build(teacher, 'ep-two')
        e1 = stale(student, c1, live1)
        e2 = stale(student, c2, live2)
        run('--course', 'ep-one')
        e1.refresh_from_db()
        e2.refresh_from_db()
        assert e1.status == 'completed' and e2.status == 'active'

    def test_unknown_course_is_an_error(self):
        with pytest.raises(CommandError):
            run('--course', 'nope')

    def test_revoked_certificate_is_not_reinstated(self, teacher, student):
        c, live = build(teacher)
        e = stale(student, c, live)
        Enrollment.objects.filter(pk=e.pk).update(
            status='completed', total_lessons=2, completed_lessons=2,
            progress_percentage=100, completed_at=timezone.now())
        cert = Certificate.objects.create(student=student, course=c, title='C',
                                          is_revoked=True, revoked_reason='academic misconduct')
        out, _ = run()
        cert.refresh_from_db()
        assert cert.is_revoked is True
        assert 'certificates=0' in out

    def test_failing_row_is_reported_and_skipped(self, teacher, student, monkeypatch):
        c1, live1 = build(teacher, 'ep-bad')
        c2, live2 = build(teacher, 'ep-good')
        bad = stale(student, c1, live1)
        good = stale(student, c2, live2)
        real = Enrollment.compute_progress

        def flaky(self):
            if self.pk == bad.pk:
                raise RuntimeError('boom')
            return real(self)

        monkeypatch.setattr(Enrollment, 'compute_progress', flaky)
        out, err = run()
        good.refresh_from_db()
        assert good.status == 'completed'
        assert 'boom' in err
        assert 'errors=1' in out
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_enrollment_progress.py -k Command`
Expected: every test errors with `CommandError: Unknown command: 'recalculate_progress'`.

- [ ] **Step 3: Implement the command**

Create `apps/courses/management/commands/recalculate_progress.py`:

```python
"""One-off recalculation of Enrollment progress under the countable-lesson
rules (apps.certificates.standing), plus certificate issuance for students
the old eligibility rules wrongly blocked.

    manage.py recalculate_progress --dry-run          # report only, writes nothing
    manage.py recalculate_progress [--course SLUG]    # apply

Run --dry-run first and review the report: a real run issues certificates
(PDF + notification) to newly eligible students.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.certificates.models import Certificate
from apps.certificates.services import issue_certificate
from apps.certificates.standing import course_standing_bulk
from apps.courses.models import Course, Enrollment


def _has_any_cert(e):
    # Any row, revoked included: issue_certificate() without force re-issues a
    # non-valid certificate, and a revocation is a staff decision this command
    # must never undo.
    return Certificate.objects.filter(student_id=e.student_id, course_id=e.course_id).exists()


class Command(BaseCommand):
    help = 'Recalculate enrollment progress and issue certificates newly earned under the fixed rules.'

    def add_arguments(self, parser):
        parser.add_argument('--course', help='Only this course slug.')
        parser.add_argument('--dry-run', action='store_true', help='Report only; write nothing.')

    def handle(self, *args, course=None, dry_run=False, **options):
        qs = (Enrollment.objects
              .filter(status__in=[Enrollment.STATUS_PENDING, Enrollment.STATUS_ACTIVE,
                                  Enrollment.STATUS_COMPLETED])
              .select_related('course', 'student')
              .order_by('course__slug', 'enrolled_at'))
        if course:
            if not Course.objects.filter(slug=course).exists():
                raise CommandError(f'No course with slug {course!r}.')
            qs = qs.filter(course__slug=course)

        changed = completed = certs = errors = 0
        for e in qs.iterator():
            try:
                old_pct = float(e.progress_percentage)
                total, done, pct, would_complete = e.compute_progress()
                progress_changed = (total, done, pct) != (e.total_lessons, e.completed_lessons, old_pct)
                ends_completed = would_complete or e.status == Enrollment.STATUS_COMPLETED
                cert_candidate = ends_completed and not _has_any_cert(e)

                if progress_changed or would_complete:
                    changed += 1
                    line = f'{e.student.email} · {e.course.slug}: {old_pct:.1f}% → {pct:.1f}%'
                    if would_complete:
                        completed += 1
                        line += f' · status {e.status} → completed'
                    self.stdout.write(line)

                if dry_run:
                    if cert_candidate and course_standing_bulk(e.student, [e.course_id])[e.course_id].eligible:
                        certs += 1
                    continue

                with transaction.atomic():
                    if progress_changed or would_complete:
                        e.recalculate_progress(touch=False)
                    if cert_candidate:
                        issue_certificate(e.student, e.course)
                if cert_candidate and _has_any_cert(e):
                    certs += 1
            except Exception as exc:  # report, skip, keep going
                errors += 1
                self.stderr.write(f'{e.id} ({e.course.slug}): {exc}')

        if dry_run:
            self.stdout.write(f'Summary (dry run): changed={changed} completed={completed} '
                              f'certificate_eligible={certs} errors={errors}')
        else:
            self.stdout.write(f'Summary: changed={changed} completed={completed} '
                              f'certificates={certs} errors={errors}')
```

`cert_candidate` checks for *any* certificate row: `issue_certificate()` without `force` re-issues a revoked or expired certificate if the student is eligible, and the command must never undo a staff revocation.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_enrollment_progress.py`
Expected: all pass. In `test_real_run_updates_and_issues_certificate`, the certificate can come from either the `on_enrollment` signal (fired by `save()`) or the explicit `issue_certificate` call. Either way it must exist exactly once (`unique_together student+course`), and `certs` counts it once.

- [ ] **Step 5: Commit**

```bash
git add apps/courses/management/commands/recalculate_progress.py tests/test_enrollment_progress.py
git commit -m "feat(courses): add recalculate_progress management command

One-off recalculation under the countable-lesson rules. --dry-run reports
without writing (no save, so no signal-driven PDF); a real run saves per
enrollment and issues certificates to students the old rules blocked,
never reinstating a revoked one. Failing rows are reported and skipped.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Bulk next-lesson resolution

**Files:**
- Modify: `apps/courses/services.py` (`resolve_next_lesson`, about line 46)
- Test: `tests/test_dashboard_student.py` (append to `TestResolveNextLesson`)

**Interfaces:**
- Consumes: `countable_lessons` (Task 1).
- Produces:
  - `resolve_next_lessons(student, course_ids) -> dict[UUID, dict | None]`, with a key for every id. The value is `{'id': str, 'title': str, 'url': '/lessons/<id>/'}` or `None`.
  - `resolve_next_lesson(student, course) -> dict | None`, now a wrapper with an unchanged signature and return shape.

- [ ] **Step 1: Write the failing tests**

Append inside `class TestResolveNextLesson` in `tests/test_dashboard_student.py`:

```python
    def test_skips_lessons_in_unpublished_or_deleted_modules(self, student, course):
        from apps.courses.services import resolve_next_lesson

        draft = Module.objects.create(course=course, title='Draft', order=1, is_published=False)
        Lesson.objects.create(module=draft, title='Hidden', content_type='text',
                              order=1, is_active=True, is_published=True)
        gone = Module.objects.create(course=course, title='Gone', order=2,
                                     is_published=True, is_active=False)
        Lesson.objects.create(module=gone, title='Gone L', content_type='text',
                              order=1, is_active=True, is_published=True)
        live = Module.objects.create(course=course, title='Live', order=3, is_published=True)
        target = Lesson.objects.create(module=live, title='Target', content_type='text',
                                       order=1, is_active=True, is_published=True)
        assert resolve_next_lesson(student, course)['id'] == str(target.id)

    def test_bulk_resolves_many_courses_in_constant_queries(self, student, teacher):
        from apps.courses.services import resolve_next_lessons

        def course_with_lessons(n):
            c = make_course(teacher, f'nl{n}')
            m = Module.objects.create(course=c, title='M', order=1, is_published=True)
            first = Lesson.objects.create(module=m, title=f'First {n}', content_type='text',
                                          order=1, is_active=True, is_published=True)
            Lesson.objects.create(module=m, title=f'Second {n}', content_type='text',
                                  order=2, is_active=True, is_published=True)
            return c, first

        c1, f1 = course_with_lessons(1)
        empty = make_course(teacher, 'nl-empty')

        def count(ids):
            with CaptureQueriesContext(connection) as ctx:
                result = resolve_next_lessons(student, ids)
            return len(ctx.captured_queries), result

        q_small, res = count([c1.id, empty.id])
        assert res == {c1.id: {'id': str(f1.id), 'title': 'First 1', 'url': f'/lessons/{f1.id}/'},
                       empty.id: None}
        more = [course_with_lessons(i)[0].id for i in range(2, 7)]
        q_large, res = count([c1.id, empty.id] + more)
        assert q_large == q_small
        assert len(res) == 7
```

(`connection` and `CaptureQueriesContext` are already imported further up in that file.)

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py -k "unpublished_or_deleted or bulk_resolves"`
Expected: the first fails, returning `Hidden` instead of `Target`; the second fails with `ImportError: cannot import name 'resolve_next_lessons'`.

- [ ] **Step 3: Implement**

In `apps/courses/services.py`, replace `resolve_next_lesson` with:

```python
def resolve_next_lessons(student, course_ids):
    """{course_id: next lesson dict or None} for every id given, in one query.

    The next lesson is the first countable (active lesson, active + published
    module), published lesson in (module.order, lesson.order) that this
    student hasn't completed. None means zero orderable lessons or everything
    complete; callers fall back to the course page link.
    """
    from apps.certificates.standing import countable_lessons
    from apps.progress.models import LessonProgress

    ids = list(dict.fromkeys(course_ids))
    result = {cid: None for cid in ids}
    if not ids:
        return result
    completed = LessonProgress.objects.filter(
        student=student, is_completed=True).values('lesson_id')
    rows = (countable_lessons(ids)
            .filter(is_published=True)
            .exclude(id__in=completed)
            .order_by('module__course_id', 'module__order', 'order')
            .values_list('module__course_id', 'id', 'title'))
    for course_id, lesson_id, title in rows:
        if result[course_id] is None:
            result[course_id] = {'id': str(lesson_id), 'title': title,
                                 'url': f'/lessons/{lesson_id}/'}
    return result


def resolve_next_lesson(student, course):
    """Single-course wrapper around resolve_next_lessons()."""
    return resolve_next_lessons(student, [course.id])[course.id]
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py`
Expected: all pass, including the two pre-existing `TestResolveNextLesson` tests, whose modules gained `is_published=True` in Task 3.

- [ ] **Step 5: Commit**

```bash
git add apps/courses/services.py tests/test_dashboard_student.py
git commit -m "perf(courses): resolve next lessons for many courses in one query

resolve_next_lessons() replaces the per-card lookup on the student
dashboard and, via countable_lessons, no longer points students at a
lesson inside an unpublished module they cannot open.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: `student_summary` additions (standing, completed courses, certificates)

**Files:**
- Modify: `apps/courses/views.py` (`EnrollmentViewSet.student_summary`, about lines 734–797)
- Test: `tests/test_dashboard_student.py` (append)

**Interfaces:**
- Consumes:
  - `course_standing_bulk` (Task 1);
  - `certificate_summary` (Task 2);
  - `resolve_next_lessons` (Task 5);
  - the existing `_poster_thumb_url` already used in this view.
- Produces the response consumed by Task 7. Existing keys are unchanged; the additions are:
  - every card in `continue_learning`, `my_courses` and `completed_courses` has `standing` (`Standing.as_dict()`);
  - `completed_courses`: a list of at most 6 cards, `completed_at` desc with nulls last, then `enrolled_at` desc. Each has `action: 'view'`, `next_lesson: None`, `completed_at` (ISO or null) and `certificate` (a `certificate_summary` dict or null);
  - `certificates`: a list of at most 3 `certificate_summary` dicts, newest `issue_date` first.
  - Active cards: `action` is `'resume'` if the student has any `LessonProgress` row in the course, else `'begin'` (Slice 1 meaning); `next_lesson` comes from `resolve_next_lessons`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_dashboard_student.py`:

```python
from apps.certificates.models import Certificate
from apps.quizzes.models import Quiz, QuizAttempt


@pytest.fixture(autouse=True)
def _tmp_media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)


def course_with(teacher, n, lessons=1, quiz=False):
    c = make_course(teacher, n)
    m = Module.objects.create(course=c, title='M', order=1, is_published=True)
    ls = [Lesson.objects.create(module=m, title=f'L{i}', content_type='text', order=i,
                                is_active=True, is_published=True) for i in range(lessons)]
    q = Quiz.objects.create(course=c, title='Q', quiz_type=Quiz.TYPE_GRADED,
                            is_published=True) if quiz else None
    return c, ls, q


def cert(student, course, days_ago=0, **kw):
    c = Certificate.objects.create(student=student, course=course, title='C', **kw)
    Certificate.objects.filter(pk=c.pk).update(issue_date=timezone.now() - timedelta(days=days_ago))
    return c


def summary(user):
    res = client_for(user).get('/api/v1/enrollments/student_summary/')
    assert res.status_code == 200
    return res.data


class TestSlice2Summary:
    def test_standing_on_active_cards(self, student, teacher):
        c, _, q = course_with(teacher, 's2-a', quiz=True)
        Enrollment.objects.create(student=student, course=c, status='active')
        card = summary(student)['my_courses'][0]
        assert card['standing']['quizzes_total'] == 1
        assert card['standing']['eligible'] is False
        assert card['standing']['remaining']['quizzes'] == 1

    def test_resume_when_started_but_nothing_completed(self, student, teacher):
        c, ls, _ = course_with(teacher, 's2-r', lessons=2)
        Enrollment.objects.create(student=student, course=c, status='active')
        LessonProgress.objects.create(student=student, lesson=ls[0], is_completed=False,
                                      completion_percentage=10)
        card = summary(student)['my_courses'][0]
        assert card['action'] == 'resume'
        assert card['next_lesson']['id'] == str(ls[0].id)

    def test_completed_courses_order_cap_and_shape(self, student, teacher):
        now = timezone.now()
        for i in range(7):
            c, _, _ = course_with(teacher, f's2-c{i}')
            Enrollment.objects.create(student=student, course=c, status='completed',
                                      completed_at=now - timedelta(days=i))
        legacy, _, _ = course_with(teacher, 's2-legacy')
        Enrollment.objects.create(student=student, course=legacy, status='completed')  # completed_at NULL
        got = summary(student)['completed_courses']
        assert len(got) == 6
        assert [x['course_slug'] for x in got] == [f'dash-course-s2-c{i}' for i in range(6)]
        assert all(x['action'] == 'view' and x['next_lesson'] is None for x in got)
        assert got[0]['completed_at'] is not None
        assert 'standing' in got[0] and 'certificate' in got[0]

    def test_legacy_null_completed_at_sorts_last(self, student, teacher):
        # Review Focus 3
        dated, _, _ = course_with(teacher, 's2-dated')
        legacy, _, _ = course_with(teacher, 's2-null')
        Enrollment.objects.create(student=student, course=legacy, status='completed')
        Enrollment.objects.create(student=student, course=dated, status='completed',
                                  completed_at=timezone.now() - timedelta(days=400))
        got = summary(student)['completed_courses']
        assert [x['course_slug'] for x in got] == ['dash-course-s2-dated', 'dash-course-s2-null']
        assert got[1]['completed_at'] is None

    def test_completed_card_carries_its_certificate(self, student, teacher):
        c, _, _ = course_with(teacher, 's2-cert')
        Enrollment.objects.create(student=student, course=c, status='completed',
                                  completed_at=timezone.now())
        cert(student, c)
        card = summary(student)['completed_courses'][0]
        assert card['certificate']['state'] == 'valid'
        assert card['certificate']['course_slug'] == 'dash-course-s2-cert'

    def test_certificates_latest_three_with_states_and_safe_fields(self, student, teacher):
        courses = [course_with(teacher, f's2-k{i}')[0] for i in range(4)]
        cert(student, courses[0], days_ago=0, is_revoked=True)
        cert(student, courses[1], days_ago=1, expiry_date=timezone.now() - timedelta(days=1))
        cert(student, courses[2], days_ago=2)
        cert(student, courses[3], days_ago=3)
        got = summary(student)['certificates']
        assert [c['state'] for c in got] == ['revoked', 'expired', 'valid']
        for c in got:
            assert not {'pdf_file', 'student', 'revoked_reason', 'verification_code'} & set(c)
            assert c['verify_url'].startswith('/certificates/verify/')

    def test_course_with_all_modules_unpublished(self, student, teacher):
        # Review Focus 4
        c = make_course(teacher, 's2-dark')
        m = Module.objects.create(course=c, title='Draft', order=1, is_published=False)
        Lesson.objects.create(module=m, title='L', content_type='text', order=1,
                              is_active=True, is_published=True)
        Enrollment.objects.create(student=student, course=c, status='active')
        card = summary(student)['my_courses'][0]
        assert card['standing']['lessons_total'] == 0
        assert card['standing']['eligible'] is False
        assert card['next_lesson'] is None

    def test_never_shows_another_students_data(self, student, teacher):
        other = User.objects.create_user(email='dash-other@passmark.online', password='pw12345!',
                                         role='student')
        c, _, q = course_with(teacher, 's2-iso', quiz=True)
        Enrollment.objects.create(student=student, course=c, status='active')
        Enrollment.objects.create(student=other, course=c, status='completed',
                                  completed_at=timezone.now())
        QuizAttempt.objects.create(quiz=q, student=other, percentage=100, is_passed=True)
        cert(other, c)
        data = summary(student)
        assert data['certificates'] == []
        assert data['completed_courses'] == []
        assert data['my_courses'][0]['standing']['quizzes_passed'] == 0

    def test_query_count_constant_in_enrollments(self, student, teacher):
        def add(n):
            for i in range(n):
                a, ls, q = course_with(teacher, f'qa{n}-{i}', lessons=2, quiz=True)
                Enrollment.objects.create(student=student, course=a, status='active')
                LessonProgress.objects.create(student=student, lesson=ls[0], is_completed=True,
                                              completion_percentage=100)
                QuizAttempt.objects.create(quiz=q, student=student, percentage=50, is_passed=False)
                d, _, _ = course_with(teacher, f'qd{n}-{i}')
                Enrollment.objects.create(student=student, course=d, status='completed',
                                          completed_at=timezone.now())
                cert(student, d, days_ago=i)

        def count():
            with CaptureQueriesContext(connection) as ctx:
                summary(student)
            return len(ctx.captured_queries)

        add(1)
        small = count()
        add(5)
        large = count()
        assert large == small, f'{small} queries with 1+1 enrollments vs {large} with 6+6'
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py -k TestSlice2Summary`
Expected: failures with `KeyError: 'standing'`, `KeyError: 'completed_courses'`, `KeyError: 'certificates'`, plus a query-count mismatch.

- [ ] **Step 3: Implement**

In `apps/courses/views.py`, replace the whole `student_summary` method (from `@action(detail=False, methods=['get'])` above `def student_summary` through its `return Response(...)`) with:

```python
    @action(detail=False, methods=['get'])
    def student_summary(self, request):
        """Aggregate for the student dashboard: stats, Continue Learning,
        My Courses, Completed Courses and recent Certificates. The query count
        is constant in the number of enrollments and certificates: standing,
        next lessons and the "started" check are each one bulk query."""
        from django.db.models import F, Sum
        from apps.certificates.models import Certificate
        from apps.certificates.services import certificate_summary
        from apps.certificates.standing import course_standing_bulk
        from apps.progress.models import LessonProgress
        from .services import resolve_next_lessons

        user = request.user
        qs = self.get_queryset().filter(student=user).select_related(
            'course', 'course__category', 'course__instructor'
        )
        # Suspended/dropped enrollments aren't courses to act on: excluded from
        # the card lists but still counted by the "Enrolled" tile (Slice 1).
        active = list(qs.filter(
            status__in=[Enrollment.STATUS_PENDING, Enrollment.STATUS_ACTIVE]
        ).order_by('-last_accessed_at', '-enrolled_at')[:20])
        completed_qs = qs.filter(status=Enrollment.STATUS_COMPLETED)
        completed = list(completed_qs.order_by(
            F('completed_at').desc(nulls_last=True), '-enrolled_at')[:6])
        completed_count = completed_qs.count()
        cert_count = user.certificates.count()
        total_seconds = LessonProgress.objects.filter(
            student=user
        ).aggregate(s=Sum('time_spent_seconds'))['s'] or 0

        active_ids = [e.course_id for e in active]
        completed_ids = [e.course_id for e in completed]
        standings = course_standing_bulk(user, active_ids + completed_ids)
        next_lessons = resolve_next_lessons(user, active_ids)
        started = set(
            LessonProgress.objects.filter(student=user, lesson__module__course_id__in=active_ids)
            .order_by().values_list('lesson__module__course_id', flat=True).distinct()
        )
        certs_by_course = {
            c.course_id: c for c in Certificate.objects.filter(
                student=user, course_id__in=completed_ids).select_related('course')
        }
        recent_certs = list(user.certificates.select_related('course').order_by('-issue_date')[:3])

        def card(e):
            data = {
                'id': str(e.id), 'course_slug': e.course.slug, 'course_title': e.course.title,
                'course_short_description': e.course.short_description,
                'course_poster_thumbnail': _poster_thumb_url(e.course, request),
                'category_name': e.course.category.name if e.course.category_id else None,
                'instructor_name': e.course.instructor.get_full_name() if e.course.instructor_id else None,
                'status': e.status, 'progress_percentage': float(e.progress_percentage),
                'completed_lessons': e.completed_lessons, 'total_lessons': e.total_lessons,
                'is_free': e.course.is_free, 'price': str(e.course.price), 'currency': e.course.currency,
                'access_state': e.access_state,
                'standing': standings[e.course_id].as_dict(),
            }
            if e.status == Enrollment.STATUS_COMPLETED:
                c = certs_by_course.get(e.course_id)
                data.update(
                    action='view', next_lesson=None,
                    completed_at=e.completed_at.isoformat() if e.completed_at else None,
                    certificate=certificate_summary(c) if c else None,
                )
            else:
                data.update(
                    action='resume' if e.course_id in started else 'begin',
                    next_lesson=next_lessons.get(e.course_id),
                )
            return data

        # Build each active card once: one with progress > 0 appears in both lists.
        all_cards = [card(e) for e in active]
        continue_learning = [c for c in all_cards if c['progress_percentage'] > 0][:5]

        return Response({
            'stats': {
                'enrolled': qs.count(),
                'completed': completed_count,
                'certificates': cert_count,
                'hours': round(total_seconds / 3600, 1),
            },
            'continue_learning': continue_learning,
            'my_courses': all_cards,
            'completed_courses': [card(e) for e in completed],
            'certificates': [certificate_summary(c) for c in recent_certs],
        })
```

`_poster_thumb_url` is already imported at module level (`apps/courses/views.py:23`); no import change is needed.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py tests/test_course_standing.py`
Expected: all pass, including the pre-existing `test_student_summary_query_count` (< 30). If the constant-count test fails, diff the two captured query lists. The extra query will be a per-row lookup, such as `e.course.category` without `select_related` or `cert.course` without `select_related`. Fix the query, not the test.

- [ ] **Step 5: Commit**

```bash
git add apps/courses/views.py tests/test_dashboard_student.py
git commit -m "feat(dashboard): add standing, completed courses and certificates to student_summary

Every card carries its certificate standing; completed courses (newest 6)
and recent certificates (latest 3, dashboard-safe fields only) join the
single summary request. Query count is now constant in enrollments.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Dashboard UI (card standing, Completed Courses, Certificates)

**Files:**
- Modify: `templates/dashboard/_course_card.html` (full replacement below)
- Modify: `templates/dashboard/_dash_student.html` (trans vars + island at lines 3–17; new sections after My Courses)
- Modify: `templates/dashboard/index.html` (`studentDash()` state, `loadSummary`, three helper methods)
- Modify: `templates/base.html` (`al-enums` island: `status_valid`)
- Modify: `static/js/i18n.js` (`_alI18nAnchors`: new JS msgids)
- Test: `tests/test_dashboard_student.py`, `tests/test_i18n_enums.py`

**Interfaces:**
- Consumes the Task 6 response: `standing` (with `remaining.quizzes`, `remaining.assignments_to_submit`, `remaining.assignments_awaiting_grading`, `average_score`, `eligible`), `completed_courses[]` (`action === 'view'`, `completed_at`, `certificate`), and `certificates[]` (`course_title`, `certificate_number`, `issue_date`, `final_score`, `state`, `verify_url`).
- Produces `studentDash()` state `completedCourses`, `certificates`, and methods `standingParts(s) -> string[]`, `lessonsLabel(e) -> string`, `fmtDay(iso) -> string`. The card partial calls these.

- [ ] **Step 0: Record the a11y baseline for `/dashboard/`**

Before editing templates, record what the sweep reports today, so "0 new violations" can be checked in Task 8:

```bash
venv/Scripts/python.exe seed_role_accounts.py
venv/Scripts/python.exe manage.py runserver 8021      # separate terminal / background
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe a11y_cwv_sweep.py > a11y_before.txt 2>&1
```
The sweep needs `axe.min.js` (gitignored). If it's missing, fetch axe-core 4.10.2 from cdnjs as the script's error message says. Keep `a11y_before.txt` out of git; it's scratch output.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_dashboard_student.py`:

```python
class TestSlice2Template:
    def test_dashboard_renders_new_sections(self, student):
        from django.test import Client
        c = Client()
        c.force_login(student)
        html = c.get('/dashboard/').content.decode()
        assert 'aria-labelledby="dash-completed-h"' in html
        assert 'id="dash-completed-h"' in html
        assert 'aria-labelledby="dash-certs-h"' in html
        assert 'id="dash-certs-h"' in html
        # Verify links carry the course name, not a bare "Verify".
        assert "i18n.verify_for" in html
        # The lessons count is pluralised, not "n / m" + a translated fragment.
        assert "lessonsLabel(enrollment)" in html
        assert "' lessons'" not in html
```

In `tests/test_i18n_enums.py`, in `test_al_enums_island_covers_backend_enum_values`, add before the `missing = ...` line:

```python
    # status — dashboard certificate state chips (certificates.services.certificate_summary)
    expected |= {"status_valid", "status_revoked", "status_expired"}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py -k Template tests/test_i18n_enums.py`
Expected: `test_dashboard_renders_new_sections` fails on the first assertion; `test_al_enums_island_covers_backend_enum_values` fails with `missing keys ... ['status_valid']`.

- [ ] **Step 3: Island label for `valid`**

In `templates/base.html`, append to the line containing `{% trans "Suspended" as t_en_suspended %}` (the `{% trans ... as t_en_* %}` block above the `al-enums` tag):

```
{% trans "Valid" as t_en_valid %}
```

and in the `{% i18n_script "al-enums" ... %}` tag, insert `status_valid=t_en_valid ` immediately before `status_revoked=t_en_revoked`.

- [ ] **Step 4: Replace `templates/dashboard/_course_card.html`**

Replace the whole file with:

```django
{# Shared student dashboard course card (Continue Learning / My Courses /
   Completed Courses). Expects `enrollment` (one card from student_summary) and,
   from the enclosing studentDash() scope: `i18n`, standingParts(),
   lessonsLabel(), fmtDay(). See the Slice 2 spec §7.2. #}
{% load i18n %}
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
        <span class="shrink-0 text-xs font-mono text-muted"
              x-text="enrollment.action === 'view'
                        ? (enrollment.completed_at
                            ? interpolate(i18n.completed_on || 'Completed %(date)s', {date: fmtDay(enrollment.completed_at)}, true)
                            : alEnum('status', 'completed'))
                        : (enrollment.progress_percentage || 0) + '%'"></span>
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
      <!-- Standing toward the certificate (spec §7.2) -->
      <template x-if="enrollment.standing">
        <div class="mt-2 flex items-center gap-2 flex-wrap text-xs">
          <template x-if="enrollment.standing.eligible && enrollment.certificate && enrollment.certificate.state === 'valid'">
            <span class="px-2 py-0.5 rounded-full bg-success-subtle text-green font-medium"
                  x-text="i18n.cert_earned || 'Certificate earned'"></span>
          </template>
          <template x-if="enrollment.standing.eligible && !(enrollment.certificate && enrollment.certificate.state === 'valid')">
            <span class="text-green font-medium" x-text="i18n.reqs_met || 'All requirements met'"></span>
          </template>
          <template x-if="!enrollment.standing.eligible && standingParts(enrollment.standing).length">
            <span class="text-muted" x-text="standingParts(enrollment.standing).join(' · ')"></span>
          </template>
          <template x-if="enrollment.standing.average_score !== null">
            <span class="text-muted font-mono"
                  x-text="interpolate(gettext('Avg. quiz score %s'), [Math.round(enrollment.standing.average_score) + '%'])"></span>
          </template>
        </div>
      </template>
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
      <span class="text-xs text-muted" x-text="lessonsLabel(enrollment)"></span>
      <template x-if="enrollment.next_lesson">
        <p class="text-xs text-muted2 truncate" x-text="(i18n.next_label || 'Next:') + ' ' + enrollment.next_lesson.title"></p>
      </template>
    </div>
    <a :href="enrollment.action !== 'view' && enrollment.next_lesson ? enrollment.next_lesson.url : '/courses/' + enrollment.course_slug + '/'"
       class="al-btn al-btn-sm al-btn-primary shrink-0"
       x-text="enrollment.action === 'view' ? (i18n.view_course || 'View Course')
               : (enrollment.action === 'begin' ? (i18n.begin || 'Begin Course') : (i18n.resume || 'Resume Course'))"></a>
  </div>
</div>
```

- [ ] **Step 5: `_dash_student.html`: translated strings and island**

Delete the line `{% trans " lessons" as t_lessons %}` (replaced by `lessonsLabel()`), and add after `{% trans "Next:" as t_next_label %}`:

```django
{% trans "View Course" as t_view_course %}
{% trans "Certificate earned" as t_cert_earned %}
{% trans "All requirements met" as t_reqs_met %}
{% trans "Completed %(date)s" as t_completed_on %}
{% trans "Verify certificate for %(course)s" as t_verify_for %}
```

In the `{% i18n_script "dash-student-i18n" ... %}` tag, remove `lessons=t_lessons` and append before `%}`:

```
view_course=t_view_course cert_earned=t_cert_earned reqs_met=t_reqs_met completed_on=t_completed_on verify_for=t_verify_for
```

- [ ] **Step 6: `_dash_student.html`: Completed Courses and Certificates sections**

Insert immediately after the closing `</div>` of the "My Courses" block, i.e. after this exact text:

```django
          <a href="/courses/" class="al-btn al-btn-primary">
            {% trans "Browse Courses" %}</a>
        </div>
      </div>
```

the following:

```django

      <!-- Completed Courses (Slice 2) -->
      <section class="space-y-4" aria-labelledby="dash-completed-h"
               x-show="completedCourses.length > 0" x-cloak>
        <div class="flex items-center justify-between">
          <h2 id="dash-completed-h" class="font-display font-bold text-lg">{% trans "Completed Courses" %}</h2>
          <a href="/courses/" class="text-sm text-sky hover:text-sky/80 transition-colors">{% trans "View all →" %}</a>
        </div>
        <template x-for="enrollment in completedCourses" :key="'cc-' + enrollment.id">
          {% include "dashboard/_course_card.html" %}
        </template>
      </section>

      <!-- Certificates (Slice 2) -->
      <section class="space-y-4" aria-labelledby="dash-certs-h"
               x-show="!loadingCourses && (certificates.length > 0 || stats.enrolled > 0)" x-cloak>
        <div class="flex items-center justify-between">
          <h2 id="dash-certs-h" class="font-display font-bold text-lg">{% trans "Certificates" %}</h2>
          <a href="/certificates/" class="text-sm text-sky hover:text-sky/80 transition-colors">{% trans "All certificates →" %}</a>
        </div>
        <ul class="bg-surface border border-border rounded-2xl" x-show="certificates.length > 0">
          <template x-for="(c, i) in certificates" :key="c.id">
            <li class="flex items-center gap-3 p-4 flex-wrap" :class="i > 0 ? 'border-t border-border' : ''">
              <div class="flex-1 min-w-0">
                <p class="text-sm font-semibold text-text truncate" x-text="c.course_title"></p>
                <p class="text-xs text-muted">
                  <span class="font-mono" x-text="c.certificate_number"></span>
                  · <span x-text="fmtDay(c.issue_date)"></span>
                  · <span x-text="interpolate(gettext('Score %s'), [Math.round(c.final_score) + '%'])"></span>
                </p>
              </div>
              <span class="text-[11px] px-2 py-0.5 rounded-full font-medium"
                    :class="c.state === 'valid' ? 'bg-success-subtle text-green'
                            : (c.state === 'revoked' ? 'bg-error-subtle text-error' : 'bg-warning-subtle text-amber')"
                    x-text="alEnum('status', c.state)"></span>
              <a :href="c.verify_url" class="al-btn al-btn-sm al-btn-secondary shrink-0"
                 :aria-label="interpolate(i18n.verify_for || 'Verify certificate for %(course)s', {course: c.course_title}, true)">{% trans "Verify" %}</a>
            </li>
          </template>
        </ul>
        <p x-show="certificates.length === 0"
           class="text-sm text-muted bg-surface border border-border border-dashed rounded-2xl p-4">{% trans "Finish a course to earn your first certificate" %}</p>
      </section>
```

- [ ] **Step 7: `studentDash()` in `templates/dashboard/index.html`**

In the returned object, after `myCourses: [],` add:

```js
      completedCourses: [],
      certificates: [],
```

In `loadSummary()`, after `this.myCourses = d.my_courses;` add:

```js
            this.completedCourses = d.completed_courses || [];
            this.certificates = d.certificates || [];
```

After the `formatDate: dashFmtDate,` line add:

```js
      // Slice 2 card/certificate helpers (used by _course_card.html).
      fmtDay(iso) {
        return iso ? new Date(iso).toLocaleDateString(document.documentElement.lang || undefined,
          { year: 'numeric', month: 'short', day: 'numeric' }) : '';
      },
      lessonsLabel(e) {
        return interpolate(ngettext('%(done)s / %(total)s lesson', '%(done)s / %(total)s lessons', e.total_lessons),
                           { done: e.completed_lessons, total: e.total_lessons }, true);
      },
      standingParts(s) {
        const r = (s && s.remaining) || {}, parts = [];
        if (r.quizzes > 0) parts.push(interpolate(ngettext('%s graded quiz to pass', '%s graded quizzes to pass', r.quizzes), [r.quizzes]));
        if (r.assignments_to_submit > 0) parts.push(interpolate(ngettext('%s assignment to submit', '%s assignments to submit', r.assignments_to_submit), [r.assignments_to_submit]));
        if (r.assignments_awaiting_grading > 0) parts.push(interpolate(ngettext('%s assignment awaiting grading', '%s assignments awaiting grading', r.assignments_awaiting_grading), [r.assignments_awaiting_grading]));
        return parts;
      },
```

- [ ] **Step 8: JS catalog anchors**

In `static/js/i18n.js`, inside `_alI18nAnchors()`, append before its closing `}`:

```js
  // Student dashboard Slice 2 (templates/dashboard/index.html + _course_card.html)
  ngettext('%(done)s / %(total)s lesson', '%(done)s / %(total)s lessons', 1);
  ngettext('%s graded quiz to pass', '%s graded quizzes to pass', 1);
  ngettext('%s assignment to submit', '%s assignments to submit', 1);
  ngettext('%s assignment awaiting grading', '%s assignments awaiting grading', 1);
  gettext('Avg. quiz score %s');
  gettext('Score %s');
```

- [ ] **Step 9: Run the tests**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py tests/test_i18n_enums.py tests/test_pages.py tests/test_tailwind_build.py tests/test_shell_chrome.py`
Expected: all pass. If `test_tailwind_build` fails because a class isn't in the build, follow the Tailwind rule in Global Constraints.

- [ ] **Step 10: Check it in a browser**

Restart the `:8021` server (template cache). Log in as `student.demo@passmark.test` (from `seed_role_accounts.py`), open `/dashboard/`, and confirm:
- the cards show the standing line;
- Completed Courses appears only if the account has a completed enrollment;
- Certificates shows the rows, or the empty-state line;
- there are no console errors;
- in the `light`, `dark` and `contrast` themes the chips are readable;
- at 375px width, rows wrap without horizontal scroll.

If the seeded student has no completed course, mark one completed in the dev DB for the check and revert it afterwards. Don't run `recalculate_progress` for real.

- [ ] **Step 11: Commit**

```bash
git add templates/dashboard/_course_card.html templates/dashboard/_dash_student.html \
        templates/dashboard/index.html templates/base.html static/js/i18n.js \
        tests/test_dashboard_student.py tests/test_i18n_enums.py
git commit -m "feat(dashboard): show course standing, completed courses and certificates

Cards gain a standing line (what is left before the certificate, average
quiz score); completed courses reuse the card with a View action; a
certificates list links to the public verify page with a course-named
label. Fixes the number+fragment lessons count with ngettext.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Catalogs, verification gates, dry-run report

**Files:**
- Modify: `locale/{fr,ar,kri}/LC_MESSAGES/django.po` and `djangojs.po`, plus compiled `.mo` (regenerated, not hand-edited)
- Modify: `docs/i18n_translation_review.md` (append a "Student dashboard Slice 2 batch" note)

**Interfaces:**
- Consumes: everything above.
- Produces: a branch ready for PR, and the `--dry-run` report for the user.

- [ ] **Step 1: Regenerate the catalogs**

```bash
venv/Scripts/python.exe manage.py al_makemessages
venv/Scripts/python.exe manage.py bootstrap_translations --compile-only
```
Check that no existing translation changed. The diff should be only new empty msgids and extractor reordering:

```bash
git diff -U0 -- locale | grep '^-msgstr' | grep -v 'msgstr ""' | head
```
Expected: no output. Do **not** run `bootstrap_translations` without `--compile-only`; machine translation needs a separately configured Ollama run (see `docs/i18n_translation_review.md`).

- [ ] **Step 2: Record the new strings for translation QA**

Append to `docs/i18n_translation_review.md`:

```markdown
## Student dashboard Slice 2 batch (2026-10-19)

New msgids, empty in fr/ar/kri (English fallback until reviewed):
- django: "View Course", "Certificate earned", "All requirements met",
  "Completed %(date)s", "Verify certificate for %(course)s", "Completed Courses",
  "View all →", "All certificates →", "Verify",
  "Finish a course to earn your first certificate", "Valid".
- djangojs: "%(done)s / %(total)s lesson(s)", "%s graded quiz/quizzes to pass",
  "%s assignment(s) to submit", "%s assignment(s) awaiting grading",
  "Avg. quiz score %s", "Score %s".
Removed: the " lessons" fragment (replaced by the plural above).
```

- [ ] **Step 3: Run the i18n guards**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_i18n_enums.py tests/test_i18n_placeholders.py`
Expected: all pass.

- [ ] **Step 4: Commit the catalogs**

```bash
git add locale docs/i18n_translation_review.md
git commit -m "chore(i18n): regenerate catalogs for student dashboard Slice 2

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

- [ ] **Step 5: Full suite and migrations gate**

```bash
venv/Scripts/python.exe -m pytest -q -p no:cacheprovider 2>&1 | tail -15     # about 35 min
venv/Scripts/python.exe manage.py makemigrations --check --dry-run
```
Expected:
- pytest: only `tests/test_content_variants.py::test_deliver_returns_video_variant_not_a_stray_same_tier_audio_row` (known flaky) may fail.
- makemigrations: `No changes detected`.

- [ ] **Step 6: Live sweeps**

With the `:8021` server restarted on this branch:

```bash
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe a11y_cwv_sweep.py > a11y_after.txt 2>&1
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe i18n_rtl_sweep.py
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe tailwind_build_verify.py
```
Expected:
- comparing `a11y_after.txt` against `a11y_before.txt` (Task 7 Step 0) shows **no new violations** on `/dashboard/` in any theme;
- the RTL sweep has no failures;
- the Tailwind verifier passes. If it fails because `tailwind.css` changed, follow the Tailwind rule in Global Constraints.

Delete `a11y_before.txt` / `a11y_after.txt` afterwards; they aren't committed.

- [ ] **Step 7: Dry-run report for the user (do NOT do a real run)**

```bash
venv/Scripts/python.exe manage.py recalculate_progress --dry-run
```
Paste the full output to the user, ending with the `Summary (dry run): ...` line. Say which enrollments would be completed and how many students look certificate-eligible. A real run (`manage.py recalculate_progress`) issues certificates and sends notifications, so it happens only after the user explicitly approves it, on whichever database they choose.

- [ ] **Step 8: Hand off**

Report back:
- the commit list;
- the test results from Steps 3 and 5;
- the sweep comparison;
- the dry-run output.

Don't push or open a PR until the user asks; branch-finishing goes through `superpowers:finishing-a-development-branch`.
