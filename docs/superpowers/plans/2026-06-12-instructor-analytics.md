# Instructor Analytics Implementation Plan (Phase 2, Workstream 2 of 4)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A per-course analytics endpoint + teacher-facing dashboard page: enrollment funnel, per-lesson completion table, quiz pass rates, assignment grading status, students-needing-attention flags, and a 30-day activity trend.

**Architecture:** Extend the EXISTING (placeholder-quality) `analytics` action on `CourseViewSet` by moving all computation into a new helper module `apps/courses/analytics.py` (mirror of the shipped `search.py` pattern) that returns plain dicts. New template page `/courses/<slug>/analytics/` with a dependency-free inline SVG chart, `.smart-table` tables, and client-side CSV export (attendance-page pattern). No new models, no migrations.

**Tech Stack:** Django 5 / DRF ORM aggregates, Alpine.js, Playwright smoke test.

**Spec:** `docs/superpowers/specs/2026-06-12-lesson-workspace-phase2-design.md` §2.

**⚠️ Project facts the executor must know:**
- NOT a git repository — no commit steps; verification checkpoints instead.
- Run tests: `venv/Scripts/python.exe -m pytest -q` from `E:\passmark`. **Current full-suite baseline: 220 passed** (parallel sessions added `tests/test_teach_*.py` — expect drift; what matters is zero failures and your new tests passing).
- Dev server: `venv/Scripts/python.exe manage.py runserver 8002 --settings=config.settings.development --noreload`; kill orphans on 8001/8002 first (`Get-NetTCPConnection -LocalPort 8001,8002 -State Listen ...`); ⚠️ even `--noreload` servers cache compiled templates — restart after template edits.
- Admin login for smoke tests: `admin@passmark.online / Admin@12345` (superadmin). `uitest@passmark.test` is a STUDENT.
- DRF Decimals serialize as strings — frontend must `parseFloat`.
- Role helper `user.has_role_or_above('teacher')`; superadmin role string is `superadmin`.
- ⚠️ MULTIPLE parallel sessions are active on this repo — ALWAYS read a file immediately before editing it; if an Edit fails with "modified since read", re-read and re-apply.

**Deliberate deviations from spec §2 (document, don't re-add):**
- "Hardest question (lowest correct-rate)" is DEFERRED: `QuizAttempt.answers` stores `{question_id: {answer, time_spent}}` without per-question correctness records; computing it would mean re-grading every attempt in the view. Out of scope until correctness is persisted.
- "avg watch % (video lessons)" is folded into the per-lesson avg of `LessonProgress.completion_percentage` (the track endpoint already writes watch-based percentages for media lessons). One column, same meaning.
- The old `CourseAnalyticsSerializer` is REPLACED by plain dicts (consistent with the shipped search action). Task 2 deletes it after verifying nothing else references it.

**Verified model facts (don't re-derive):**
- `Enrollment` (apps/courses/models.py:195): status pending/active/completed/suspended/dropped, `progress_percentage` Decimal, `enrolled_at`, `completed_at`, `last_accessed_at` (nullable).
- `LessonProgress` (apps/progress/models.py): student+lesson unique, `completion_percentage` Decimal, `time_spent_seconds`, `is_completed`, `first_accessed_at`, `last_accessed_at`, `completed_at` (nullable).
- `Quiz` (apps/quizzes/models.py): FKs course/module/lesson (lesson is OneToOne, related_name `quiz`), `quiz_type` practice/graded/survey. `QuizAttempt`: related_name `attempts`, `status` (in_progress/completed/graded/abandoned), `percentage` Decimal nullable, `is_passed` BooleanField(null=True), `submitted_at`.
- `Assignment` (apps/assignments/models.py): FK course, `max_score`/`passing_score`. `AssignmentSubmission`: related_name `submissions`, `status` submitted/grading/graded/late/resubmitted/returned, `score` Decimal nullable, `graded_at`.
- `LessonDiscussion` (apps/lessons/models.py): lesson FK related_name `discussions` (replies have `parent` non-null — count top-level only: `parent__isnull=True`).
- Certificates: `apps/certificates` Certificate model has a `course` FK and `is_revoked` flag (check the model file for the exact related_name when you write the query; `Certificate.objects.filter(course=course, is_revoked=False).count()` is the intent).
- Existing analytics action: `apps/courses/views.py` lines ~146-181 (computes summary + placeholders); `CourseAnalyticsSerializer` in `apps/courses/serializers.py` lines ~196-209; `get_serializer_class` has an `analytics` branch; `get_permissions` has `IsTeacherOrAbove` for `analytics` (KEEP — any-teacher access is this codebase's documented read policy, same as search).

---

### Task 1: Analytics helper module + tests

**Files:**
- Create: `apps/courses/analytics.py`
- Test: `tests/test_course_analytics.py` (new file)

- [ ] **Step 1: Write failing tests**

Create `tests/test_course_analytics.py`:

```python
"""
Instructor analytics tests: helper computation + API action + page wiring.
"""
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.courses.models import Course, CourseCategory, Enrollment
from apps.modules.models import Module
from apps.lessons.models import Lesson, LessonDiscussion
from apps.progress.models import LessonProgress
from apps.quizzes.models import Quiz, QuizAttempt
from apps.assignments.models import Assignment, AssignmentSubmission


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def teacher_user():
    return User.objects.create_user(
        email='ana_teacher@passmark.online', password='teacher123',
        first_name='Ana', last_name='Teacher', role='teacher', status='active',
    )


@pytest.fixture
def student_a():
    return User.objects.create_user(
        email='ana_stud_a@passmark.online', password='student123',
        first_name='Alpha', last_name='Student', role='student', status='active',
    )


@pytest.fixture
def student_b():
    return User.objects.create_user(
        email='ana_stud_b@passmark.online', password='student123',
        first_name='Beta', last_name='Student', role='student', status='active',
    )


@pytest.fixture
def analytics_course(teacher_user, student_a, student_b):
    """2 lessons, 1 quiz, 1 assignment, 2 enrolled students with known activity."""
    category = CourseCategory.objects.create(name='Analytics', slug='analytics-cat')
    course = Course.objects.create(
        title='Analytics 101', slug='analytics-101',
        description='x', instructor=teacher_user,
        category=category, status='published', level='beginner',
    )
    module = Module.objects.create(course=course, title='M1', slug='m1', order=1)
    l1 = Lesson.objects.create(
        module=module, title='Intro', slug='intro', order=1,
        content_type=Lesson.TYPE_TEXT, is_active=True, is_published=True,
    )
    l2 = Lesson.objects.create(
        module=module, title='Deep dive', slug='deep', order=2,
        content_type=Lesson.TYPE_VIDEO, is_active=True, is_published=True,
    )
    Enrollment.objects.create(student=student_a, course=course, status='active',
                              progress_percentage=50)
    Enrollment.objects.create(student=student_b, course=course, status='active',
                              progress_percentage=0)

    now = timezone.now()
    # student_a completed l1 (recent), started l2
    LessonProgress.objects.create(student=student_a, lesson=l1,
                                  completion_percentage=100, is_completed=True,
                                  time_spent_seconds=300, completed_at=now)
    LessonProgress.objects.create(student=student_a, lesson=l2,
                                  completion_percentage=40, is_completed=False,
                                  time_spent_seconds=120)
    LessonDiscussion.objects.create(lesson=l1, author=student_a, body='Q?')

    quiz = Quiz.objects.create(course=course, lesson=None, title='Quiz 1',
                               quiz_type='graded')
    QuizAttempt.objects.create(quiz=quiz, student=student_a, status='graded',
                               percentage=80, is_passed=True, submitted_at=now)
    QuizAttempt.objects.create(quiz=quiz, student=student_b, status='graded',
                               percentage=40, is_passed=False, submitted_at=now)
    QuizAttempt.objects.create(quiz=quiz, student=student_b, status='graded',
                               percentage=45, is_passed=False, submitted_at=now)

    assignment = Assignment.objects.create(course=course, title='Essay')
    AssignmentSubmission.objects.create(assignment=assignment, student=student_a,
                                        status='graded', score=90,
                                        graded_at=now)
    AssignmentSubmission.objects.create(assignment=assignment, student=student_b,
                                        status='submitted')
    return course


@pytest.mark.django_db
class TestBuildCourseAnalytics:
    def test_summary_counts(self, analytics_course):
        from apps.courses.analytics import build_course_analytics
        data = build_course_analytics(analytics_course)
        s = data['summary']
        assert s['enrolled_active'] == 2
        assert s['completed'] == 0
        assert s['avg_progress_pct'] == 25.0      # (50 + 0) / 2
        assert s['total_time_spent_seconds'] == 420

    def test_per_lesson_rows_in_curriculum_order(self, analytics_course):
        from apps.courses.analytics import build_course_analytics
        rows = build_course_analytics(analytics_course)['lessons']
        assert [r['title'] for r in rows] == ['Intro', 'Deep dive']
        intro = rows[0]
        assert intro['started'] == 1
        assert intro['completed'] == 1
        assert intro['completion_rate'] == 50.0   # 1 of 2 enrolled
        assert intro['discussions'] == 1
        deep = rows[1]
        assert deep['started'] == 1 and deep['completed'] == 0

    def test_quiz_stats(self, analytics_course):
        from apps.courses.analytics import build_course_analytics
        rows = build_course_analytics(analytics_course)['quizzes']
        assert len(rows) == 1
        q = rows[0]
        assert q['attempts'] == 3
        assert q['pass_rate'] == pytest.approx(33.3, abs=0.1)
        assert q['avg_percentage'] == 55.0        # (80+40+45)/3

    def test_assignment_stats(self, analytics_course):
        from apps.courses.analytics import build_course_analytics
        rows = build_course_analytics(analytics_course)['assignments']
        a = rows[0]
        assert a['submitted'] == 2 and a['graded'] == 1 and a['pending'] == 1
        assert a['avg_score'] == 90.0

    def test_attention_flags_failing_and_slow(self, analytics_course, student_b):
        from apps.courses.analytics import build_course_analytics
        # make student_b a slow starter too: enrolled 40 days ago, <25%
        e = Enrollment.objects.get(student=student_b, course=analytics_course)
        Enrollment.objects.filter(pk=e.pk).update(
            enrolled_at=timezone.now() - timedelta(days=40))
        flagged = build_course_analytics(analytics_course)['attention']
        b = [f for f in flagged if f['email'] == 'ana_stud_b@passmark.online']
        assert b, 'student_b must be flagged'
        assert 'failing_quizzes' in b[0]['reasons']
        assert 'slow_start' in b[0]['reasons']

    def test_activity_series(self, analytics_course):
        from apps.courses.analytics import build_course_analytics
        series = build_course_analytics(analytics_course)['activity']
        assert sum(d['completions'] for d in series) == 1
        assert all(set(d) == {'date', 'completions'} for d in series)

    def test_empty_course_returns_zeroed_payload(self, teacher_user):
        from apps.courses.analytics import build_course_analytics
        category = CourseCategory.objects.create(name='Empty', slug='empty-cat')
        course = Course.objects.create(
            title='Empty', slug='empty-course', description='x',
            instructor=teacher_user, category=category, status='published',
        )
        data = build_course_analytics(course)
        assert data['summary']['enrolled_active'] == 0
        assert data['summary']['avg_progress_pct'] == 0.0
        assert data['lessons'] == [] and data['quizzes'] == []
        assert data['assignments'] == [] and data['attention'] == []
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_analytics.py -q`
Expected: every test errors with `ModuleNotFoundError: No module named 'apps.courses.analytics'`.
(If the FIXTURE fails first — e.g., a required field this plan missed — adapt the fixture minimally by consulting the model files; do not weaken assertions.)

- [ ] **Step 3: Implement `apps/courses/analytics.py`**

```python
"""
Per-course instructor analytics.
All computation lives here (plain dicts out), keeping the view thin —
same pattern as apps/courses/search.py. ORM aggregates only; no new models.
"""
from datetime import timedelta

from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone

ATTENTION_CAP = 20
INACTIVE_DAYS = 14
SLOW_START_DAYS = 30
SLOW_START_PCT = 25
ACTIVITY_DAYS = 30


def _f(value, digits=1):
    """Decimal/None → rounded float (DRF would stringify Decimals)."""
    return round(float(value), digits) if value is not None else 0.0


def build_course_analytics(course):
    """Full analytics payload for one course. Returns plain dicts."""
    from apps.lessons.models import Lesson
    from apps.progress.models import LessonProgress
    from apps.quizzes.models import Quiz
    from apps.assignments.models import Assignment

    now = timezone.now()
    enrollments = course.enrollments.all()
    active = enrollments.filter(status='active')
    enrolled_active = active.count()
    total = enrollments.count()
    completed = enrollments.filter(status='completed').count()
    dropped = enrollments.filter(status='dropped').count()

    progress_qs = LessonProgress.objects.filter(lesson__module__course=course)
    time_totals = progress_qs.aggregate(total=Sum('time_spent_seconds'))

    try:
        from apps.certificates.models import Certificate
        certificates = Certificate.objects.filter(
            course=course, is_revoked=False).count()
    except Exception:
        certificates = 0

    denominator = enrolled_active + completed  # students who can still progress
    summary = {
        'enrolled_active': enrolled_active,
        'enrolled_total': total,
        'completed': completed,
        'dropped': dropped,
        'completion_rate': _f(completed / total * 100) if total else 0.0,
        'avg_progress_pct': _f(
            enrollments.exclude(status='dropped')
                       .aggregate(a=Avg('progress_percentage'))['a']),
        'total_time_spent_seconds': time_totals['total'] or 0,
        'certificates_issued': certificates,
    }

    # ── Per-lesson table (curriculum order) ──
    lesson_rows = []
    lessons = (Lesson.objects
               .filter(module__course=course, is_active=True, is_published=True)
               .select_related('module')
               .annotate(
                   started=Count('progress_records', distinct=True),
                   done=Count('progress_records', distinct=True,
                              filter=Q(progress_records__is_completed=True)),
                   avg_pct=Avg('progress_records__completion_percentage'),
                   avg_secs=Avg('progress_records__time_spent_seconds'),
                   discussion_count=Count(
                       'discussions', distinct=True,
                       filter=Q(discussions__parent__isnull=True)),
               )
               .order_by('module__order', 'order'))
    for lesson in lessons:
        lesson_rows.append({
            'lesson_id': str(lesson.id),
            'title': lesson.title,
            'content_type': lesson.content_type,
            'module_title': lesson.module.title,
            'started': lesson.started,
            'completed': lesson.done,
            'completion_rate': _f(lesson.done / denominator * 100)
                               if denominator else 0.0,
            'avg_progress_pct': _f(lesson.avg_pct),
            'avg_time_spent_seconds': int(lesson.avg_secs or 0),
            'discussions': lesson.discussion_count,
        })

    # ── Quizzes ──
    quiz_rows = []
    quizzes = (Quiz.objects
               .filter(Q(course=course) | Q(lesson__module__course=course) |
                       Q(module__course=course))
               .distinct()
               .select_related('lesson')
               .annotate(
                   attempt_count=Count('attempts', distinct=True),
                   passed=Count('attempts', distinct=True,
                                filter=Q(attempts__is_passed=True)),
                   avg_pct=Avg('attempts__percentage'),
               ))
    for quiz in quizzes:
        quiz_rows.append({
            'quiz_id': str(quiz.id),
            'title': quiz.title,
            'lesson_title': quiz.lesson.title if quiz.lesson_id else '',
            'attempts': quiz.attempt_count,
            'pass_rate': _f(quiz.passed / quiz.attempt_count * 100)
                         if quiz.attempt_count else 0.0,
            'avg_percentage': _f(quiz.avg_pct),
        })

    # ── Assignments ──
    assignment_rows = []
    assignments = (Assignment.objects
                   .filter(course=course)
                   .annotate(
                       submitted=Count('submissions', distinct=True),
                       graded=Count('submissions', distinct=True,
                                    filter=Q(submissions__status='graded')),
                       avg_score=Avg('submissions__score'),
                   ))
    for a in assignments:
        assignment_rows.append({
            'assignment_id': str(a.id),
            'title': a.title,
            'submitted': a.submitted,
            'graded': a.graded,
            'pending': a.submitted - a.graded,
            'avg_score': _f(a.avg_score),
        })

    # ── Students needing attention ──
    from apps.quizzes.models import QuizAttempt

    attention = []
    inactive_cutoff = now - timedelta(days=INACTIVE_DAYS)
    slow_cutoff = now - timedelta(days=SLOW_START_DAYS)
    failing_ids = set(
        QuizAttempt.objects
        .filter(quiz__in=quizzes, is_passed=False)
        .values('student_id', 'quiz_id')
        .annotate(n=Count('id'))
        .filter(n__gte=2)
        .values_list('student_id', flat=True)
    )

    for enrollment in active.select_related('student'):
        reasons = []
        last = enrollment.last_accessed_at
        if (enrollment.progress_percentage or 0) < 100 and (
                (last and last < inactive_cutoff) or
                (not last and enrollment.enrolled_at < inactive_cutoff)):
            reasons.append('inactive_14d')
        if enrollment.student_id in failing_ids:
            reasons.append('failing_quizzes')
        if (enrollment.progress_percentage or 0) < SLOW_START_PCT and \
                enrollment.enrolled_at < slow_cutoff:
            reasons.append('slow_start')
        if reasons:
            attention.append({
                'student_id': str(enrollment.student_id),
                'name': enrollment.student.get_full_name()
                        or enrollment.student.email,
                'email': enrollment.student.email,
                'last_active': last.isoformat() if last else None,
                'progress_pct': _f(enrollment.progress_percentage),
                'reasons': reasons,
            })
    attention.sort(key=lambda r: r['last_active'] or '')
    attention = attention[:ATTENTION_CAP]

    # ── 30-day completions trend ──
    activity = [
        {'date': str(row['day']), 'completions': row['n']}
        for row in (progress_qs
                    .filter(is_completed=True,
                            completed_at__gte=now - timedelta(days=ACTIVITY_DAYS))
                    .values(day=TruncDate('completed_at'))
                    .annotate(n=Count('id'))
                    .order_by('day'))
    ]

    return {
        'summary': summary,
        'lessons': lesson_rows,
        'quizzes': quiz_rows,
        'assignments': assignment_rows,
        'attention': attention,
        'activity': activity,
    }
```

Add `from django.db.models.functions import TruncDate` to the module imports (top of file, with the other django.db imports).

**Verify while implementing:**
- The `Certificate` import path/field names against `apps/certificates/models.py` (the try/except keeps analytics resilient either way).
- If `get_full_name()` doesn't exist on the User model, use `(user.first_name + ' ' + user.last_name).strip() or user.email` — check `apps/accounts/models.py`.

- [ ] **Step 4: Run the tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_analytics.py -q`
Expected: 7 passed.

- [ ] **Step 5: Checkpoint** — full suite: `venv/Scripts/python.exe -m pytest -q` → no failures (227 expected = 220 + 7, modulo parallel-session drift).

---

### Task 2: Rewire the `analytics` action; retire the placeholder serializer

**Files:**
- Modify: `apps/courses/views.py` (analytics action ~line 146-181; `get_serializer_class` ~line 39-46; import block)
- Modify: `apps/courses/serializers.py` (delete `CourseAnalyticsSerializer` ~196-209)
- Test: `tests/test_course_analytics.py` (append)

- [ ] **Step 1: Append failing API tests**

```python
@pytest.mark.django_db
class TestCourseAnalyticsAPI:
    URL = '/api/v1/courses/analytics-101/analytics/'

    def test_instructor_gets_full_payload(self, api_client, teacher_user,
                                          analytics_course):
        api_client.force_authenticate(teacher_user)
        r = api_client.get(self.URL)
        assert r.status_code == 200
        for key in ('summary', 'lessons', 'quizzes', 'assignments',
                    'attention', 'activity'):
            assert key in r.data
        assert r.data['summary']['enrolled_active'] == 2
        assert len(r.data['lessons']) == 2

    def test_student_403(self, api_client, student_a, analytics_course):
        api_client.force_authenticate(student_a)
        r = api_client.get(self.URL)
        assert r.status_code == 403

    def test_anonymous_blocked(self, api_client, analytics_course):
        r = api_client.get(self.URL)
        assert r.status_code in (401, 403)

    def test_other_teacher_allowed_documented_policy(self, api_client,
                                                     analytics_course):
        """Any teacher may view analytics — same read policy as search."""
        other = User.objects.create_user(
            email='ana_other_t@passmark.online', password='pass1234',
            first_name='Other', last_name='T', role='teacher', status='active',
        )
        api_client.force_authenticate(other)
        assert api_client.get(self.URL).status_code == 200
```

- [ ] **Step 2: Run — `TestCourseAnalyticsAPI` should FAIL** (the old action returns the legacy flat payload without `summary`/`lessons` keys; permission tests may already pass — that's fine).

- [ ] **Step 3: Rewire the action**

In `apps/courses/views.py`:

(a) Add to the imports next to `from .search import search_course_lessons`:

```python
from .analytics import build_course_analytics
```

(b) Replace the BODY of the existing `analytics` action (keep the decorator and signature) with:

```python
    @action(detail=True, methods=['get'])
    def analytics(self, request, slug=None):
        """Course analytics (any teacher/admin — documented read policy).

        Computation lives in apps/courses/analytics.py; plain-dict payload:
        summary / lessons / quizzes / assignments / attention / activity.
        """
        course = self.get_object()
        return Response(build_course_analytics(course))
```

(c) Remove the `elif self.action == 'analytics': return CourseAnalyticsSerializer` branch from `get_serializer_class`, and remove `CourseAnalyticsSerializer` from the serializers import list. KEEP the `get_permissions` analytics branch (`IsTeacherOrAbove`) unchanged.

(d) In `apps/courses/serializers.py`: first `Grep` the whole repo for `CourseAnalyticsSerializer` — if views.py was the only consumer (expected), delete the class; if anything else references it, leave it and note the finding in your report.

- [ ] **Step 4: Run the file's tests** — `venv/Scripts/python.exe -m pytest tests/test_course_analytics.py -q` → 11 passed.

- [ ] **Step 5: Checkpoint** — full suite green (231 expected, modulo drift). If any pre-existing test asserted the OLD analytics payload shape (grep tests/ for `analytics`), update that test to the new shape and report it.

---

### Task 3: Analytics page + route + entry button

**Files:**
- Create: `templates/courses/analytics.html`
- Modify: `config/urls.py` (add route next to the `courses/<slug:slug>/` page entry, ~line 106)
- Modify: `templates/courses/detail.html` (Analytics button, teacher-gated)
- Modify: `tests/test_pages.py` (add the new page to the smoke list, following the file's existing pattern)

- [ ] **Step 1: Route**

In `config/urls.py`, add ABOVE the existing course-detail page line:

```python
    path('courses/<slug:slug>/analytics/', page('courses/analytics.html'), name='course-analytics'),
```

- [ ] **Step 2: Page template**

Create `templates/courses/analytics.html` extending base.html like sibling pages (read `templates/attendance/index.html` first for the established pattern: `{% extends 'base.html' %}`, content block, page-scoped Alpine component, `.smart-table`, `exportCsv()` helper). Structure:

- Alpine component `courseAnalytics()`: `slug` parsed from `location.pathname` (`/courses/<slug>/analytics/`), `data: null, loading: true, error: ''`; `init()` fetches `/api/v1/courses/' + slug + '/analytics/'` via `Auth.apiFetch`; 403/404 → `showToast`-style error state + link back to the course page (read how detail.html surfaces errors and match it).
- Header row: course-back link (`/courses/<slug>/`), title "Course analytics".
- KPI cards row (flex/grid of 4, `.elev-1` style cards matching dashboard KPI markup — read `templates/dashboard/index.html` KPI card markup and reuse its classes): Active students (`summary.enrolled_active`), Avg progress (`summary.avg_progress_pct + '%'`), Completion rate (`summary.completion_rate + '%'`), Certificates (`summary.certificates_issued`). Remember `parseFloat` on anything numeric you compute client-side.
- **Activity chart**: dependency-free inline SVG bar chart of `data.activity` (last 30 days; fill missing days with 0 client-side). Implementation: compute `max = Math.max(1, ...counts)`; render `<template x-for>` of `<rect>` elements inside a fixed `viewBox="0 0 600 120"` svg, bar width = 600/days, height proportional, `fill="#1d4ed8"`, with an `x-text` tooltip via `<title>`. Keep it ~30 lines.
- **Lessons table** (`.smart-table`): columns Module / Lesson / Type / Started / Completed / Completion % / Avg progress % / Avg time (render `mm:ss` from seconds) / Discussions. "Export CSV" button using the exact `exportCsv()` pattern from `templates/attendance/index.html` (~line 171: quote-escaping, Blob download) adapted to these columns.
- **Quizzes table** (`.smart-table`): Quiz / Lesson / Attempts / Pass rate % / Avg score %. Second Export CSV button reusing the same helper (parameterize: `exportCsv(rows, filename)`).
- **Assignments card list**: title, submitted/graded/pending chips, avg score.
- **Needing attention card**: list of `data.attention` rows — name, email, progress %, last-active (relative or date), reason badges (`inactive_14d` → "Inactive 14+ days", `failing_quizzes` → "Failing quizzes", `slow_start` → "Slow start"). Empty → "No students currently flagged. 🎉" (plain text, no emoji if the design system forbids it — check DESIGN_SYSTEM.md tone; if unsure use "No students currently flagged.").
- States: loading skeleton (copy a skeleton block from detail.html), error state, "No enrollments yet" empty state when `summary.enrolled_total === 0`.

- [ ] **Step 3: Entry button on the course page**

In `templates/courses/detail.html`, next to the course-management controls in the header/action area (find where teacher-only controls or the enroll button live — read the file), add:

```html
<a :href="'/courses/' + course.slug + '/analytics/'"
   x-show="['teacher','admin','superadmin'].includes((Auth.getUser() || {}).role)"
   x-cloak
   class="px-3 py-1.5 rounded border border-border text-muted text-xs hover:text-text hover:border-border2 transition-all">
  Analytics
</a>
```

Match the neighboring buttons' utility classes (the snippet mirrors the attendance Export button; adjust to siblings).

- [ ] **Step 4: Page smoke test**

Add the new route to `tests/test_pages.py` following its existing list/pattern (it smoke-renders templates; use slug `analytics-101`? No — the page test list uses static URLs; check how it handles slug routes — `courses/<slug>/` pages are likely tested with a seeded slug or skipped; FOLLOW THE FILE'S EXISTING APPROACH for the course-detail entry and do the same for analytics).

- [ ] **Step 5: Run** — `venv/Scripts/python.exe -m pytest tests/test_pages.py tests/test_course_analytics.py -q` → all pass. Full suite → green.

---

### Task 4: `analytics_verify.py` smoke test + regression sweep

**Files:**
- Create: `analytics_verify.py` (repo root)

- [ ] **Step 1:** Kill orphan servers on 8001/8002; start fresh on 8002 (`--noreload`, background); wait until it responds.

- [ ] **Step 2:** Write `analytics_verify.py` copying the harness from `search_verify.py` (login admin@passmark.online / Admin@12345, console capture, check() counter, UTF-8 stdout, shots/ on failure). Checks:

1. Course detail page of a seeded course (fetch `/api/v1/courses/` in-session, pick one with enrollments — the demo course `demo-digital-literacy-essentials` has enrolled demo students) shows the Analytics button for the admin user.
2. Clicking it lands on `/courses/<slug>/analytics/` and the page renders (header present).
3. Four KPI cards render with non-empty values.
4. The SVG activity chart element exists.
5. Lessons `.smart-table` has ≥1 data row.
6. Quizzes table renders (≥0 rows — assert the table or its empty state exists; don't require quiz data).
7. Lessons "Export CSV" click triggers a download (Playwright `expect_download`) and the file has a header row + ≥1 data row.
8. Attention card renders (list or "No students currently flagged." state).
9. A STUDENT hitting the URL directly gets the error/redirect state, not data (login as `uitest@passmark.test` / `UiTest1234!` in a second context; assert no KPI values render and the error state shows).
10. Zero console errors across the run — EXCEPT: the student-403 API response will log a console error in the student context; filter 403-status request failures from the student context the way `page_sweep.py` filters the demo-page 403 (read its filter).

- [ ] **Step 3:** Run and iterate until all checks pass: `venv/Scripts/python.exe analytics_verify.py`. Never weaken a check to pass; report genuinely-wrong checks as concerns.

- [ ] **Step 4:** Regression sweep (server running): full pytest (no failures), `search_verify.py` (13/13), `spa_verify.py` (20/20), `ws_sweep.py`, `page_sweep.py` (pass counts may have drifted upward from parallel sessions — zero FAILURES is the bar).

- [ ] **Step 5:** Stop all servers you started; verify 8001/8002 free.

---

## Self-review notes (already applied)

- Spec §2 coverage: endpoint ✓ (T1+T2), permission matrix ✓ (T2 tests), KPI cards/SVG chart/smart-tables/CSV/attention list ✓ (T3), entry button gated ✓ (T3), empty/error states ✓ (T3), verify script ✓ (T4). Deviations (hardest-question, avg-watch-fold, serializer removal) documented in header.
- Type consistency: payload keys `summary/lessons/quizzes/assignments/attention/activity` used identically in helper (T1), API tests (T2), and page bindings (T3). Reason strings `inactive_14d/failing_quizzes/slow_start` consistent between helper and badge labels.
- Placeholder scan: T1 Step 3 contains explicit scaffolding with mandatory cleanup instructions (dead `if False` block deletion + TruncDate inlining) — flagged loudly, not silent.
