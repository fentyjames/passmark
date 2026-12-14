# Student Dashboard Slice 3: Recommendations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "Recommended for you" section (up to 4 courses, each with a reason) and "Skills to grow next" (untried categories) to the student dashboard. The catalogue page learns to filter by `?category=`.

**Architecture:** A new rule-based service, `apps/courses/recommendations.py`, ranks the courses a student could enroll in today, using only `Course.category` and `Course.level`. It runs in two queries: candidates plus history. `EnrollmentViewSet.student_summary` serialises its output into two new keys. The Alpine dashboard renders them through a new card partial, and the catalogue page reads `?category=` from its URL.

**Tech Stack:** Django 5 / DRF, Alpine.js 3, Tailwind v3 (committed build), pytest + pytest-django (SQLite).

**Spec:** `docs/superpowers/specs/2026-10-20-student-dashboard-slice3-recommendations-design.md`

## Global Constraints

- **Python:** use `venv/Scripts/python.exe`. Tests use `-p no:cacheprovider`.
- **Commits:** end every commit message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Line endings:** the repo is LF (`core.autocrlf=false`). Never convert a file to CRLF, and check `git diff --check` before each commit.
- **Data and scoping:**
  - no model changes and no migrations; `makemigrations --check` must say `No changes detected`;
  - visibility goes through `scope_for_user(qs, user)` from `apps/accounts/org_scoping.py`; never return another organisation's courses;
  - the payload must never carry enrollment counts, popularity numbers or any other user's data.
- **AI:** no OpenAI or hosted-LLM path, and no Ollama call in this slice.
- **Translation:** every user-facing string is wrapped:
  - `{% trans %}` in templates, or `gettext`/`ngettext`/`interpolate` in JS;
  - new JS msgids get anchors in `static/js/i18n.js`;
  - never concatenate a number with a translated fragment.
- **Styling and accessibility:**
  - use `--t-*` tokens or mapped utilities (`bg-surface`, `text-muted`, `border-border`, `text-sky`, …), never raw hex;
  - use logical properties (`ms-*`, `me-*`, `text-start`);
  - touch targets are ≥ 44px;
  - never use `focus:outline-none` on a control.
- **Tailwind:** if utility usage changes, run `npm run build:css`. If `static/css/tailwind.css` changes, bump `?v=10` to `?v=11` in **both** `templates/base.html` and `templates/accounts/auth_base.html` and commit the CSS. `python tailwind_build_verify.py` must pass.
- **Script order:** Alpine stays deferred and last in `<body>`; don't move scripts in `base.html`.
- **Don't touch:** the `docker-jitsi-meet` submodule drift; also don't use port 8002.
- **Git:** don't push. The branch is `feat/student-dashboard-slice3`.

## Review Focus

1. **Inactive category.** A course in an inactive (`is_active=False`) category the student hasn't touched is still recommended (`popular`), but the category never appears as a skill chip. Test in Task 1.
2. **Lower level.** A course in a touched category at a *lower* level than the student reached is `same_subject`, not `next_step` and not excluded. Test in Task 1.
3. **Pending enrollment.** A pending (awaiting-approval) enrollment counts as history: the next level in that category is a `next_step`. Test in Task 1.
4. **Parent users.** A parent user also loads `student_summary` (the student/parent dashboard shares `studentDash()`), and must get a 200 with both new keys as lists. Test in Task 2.
5. **Malformed category.** A malformed `?category=` value on `/courses/` is ignored on the client, never sent to the API (which would 400 on a non-UUID). Test in Task 4 (markup assertion on the UUID guard).

---

### Task 1: Recommendation service

**Files:**
- Modify: `apps/certificates/standing.py`, lines 1–27 (imports and `countable_lessons`)
- Create: `apps/courses/recommendations.py`
- Test: `tests/test_course_recommendations.py` (new), `tests/test_course_standing.py` (one test appended)

**Interfaces:**
- Consumes:
  - `scope_for_user(queryset, user)` from `apps/accounts/org_scoping.py`;
  - the `Course`, `CourseCategory` and `Enrollment` models.
- Produces:
  - `apps.certificates.standing.has_countable_lessons() -> Exists`, usable in `Course.objects.filter(...)`;
  - `apps.courses.recommendations`, exporting:
    - `REASON_NEXT_STEP = 'next_step'`, `REASON_SAME_SUBJECT = 'same_subject'`, `REASON_POPULAR = 'popular'`;
    - the frozen dataclass `Recommendation(course: Course, reason: str)`;
    - the frozen dataclass `Skill(category_id: UUID, name: str, course_count: int)`;
    - `enrollable_courses(queryset, now=None) -> QuerySet`;
    - `dashboard_recommendations(user, *, limit=4, skills_limit=5) -> {'recommendations': list[Recommendation], 'skills_to_grow': list[Skill]}`.

    Each `Recommendation.course` has `category` selected and a `local_popularity` int annotation.

- [ ] **Step 1: Write the failing `has_countable_lessons` test**

Append to `tests/test_course_standing.py`:

```python
class TestHasCountableLessons:
    def test_exists_only_for_courses_with_a_countable_lesson(self, teacher):
        from apps.certificates.standing import has_countable_lessons
        live = mk_course(teacher, 'hcl-live')
        mk_lesson(mk_module(live, 1), 1)
        draft_only = mk_course(teacher, 'hcl-draft')
        mk_lesson(mk_module(draft_only, 1), 1, is_published=False)
        hidden_module = mk_course(teacher, 'hcl-hidden')
        mk_lesson(mk_module(hidden_module, 1, is_active=False), 1)
        empty = mk_course(teacher, 'hcl-empty')
        got = set(Course.objects.filter(has_countable_lessons()).values_list('slug', flat=True))
        assert got == {'hcl-live'}
        assert empty.slug not in got
```

- [ ] **Step 2: Write the failing service tests**

Create `tests/test_course_recommendations.py`:

```python
"""Student dashboard Slice 3: rule-based recommendations and skills to grow
next. See docs/superpowers/specs/2026-10-20-student-dashboard-slice3-
recommendations-design.md §4."""
import itertools
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Organization, User
from apps.courses.models import Course, CourseCategory, Enrollment
from apps.courses.recommendations import (
    REASON_NEXT_STEP, REASON_POPULAR, REASON_SAME_SUBJECT, Skill,
    dashboard_recommendations, enrollable_courses,
)
from apps.lessons.models import Lesson
from apps.modules.models import Module

pytestmark = pytest.mark.django_db

_seq = itertools.count()


@pytest.fixture(autouse=True)
def _tmp_media(settings, tmp_path):
    # Completed enrollments fire certificate auto-issue, which may write a PDF.
    settings.MEDIA_ROOT = str(tmp_path)


@pytest.fixture
def teacher():
    return User.objects.create_user(email='rc-teacher@passmark.online', password='pw12345!', role='teacher')


@pytest.fixture
def student():
    return User.objects.create_user(email='rc-student@passmark.online', password='pw12345!', role='student')


def person(org=None):
    u = User.objects.create_user(email=f'rc-other{next(_seq)}@passmark.online',
                                 password='pw12345!', role='student')
    if org is not None:
        User.objects.filter(pk=u.pk).update(organization=org)
        u.refresh_from_db()
    return u


def org(name):
    return Organization.objects.create(name=name, slug=name.lower().replace(' ', '-'))


def cat(name, **kw):
    return CourseCategory.objects.create(name=name, slug=name.lower().replace(' ', '-'), **kw)


def mk(teacher, slug, category=None, level='beginner', lessons=1, **kw):
    kw.setdefault('status', 'published')
    c = Course.objects.create(title=kw.pop('title', slug), slug=slug, description='d',
                              instructor=teacher, category=category, level=level, **kw)
    if lessons:
        m = Module.objects.create(course=c, title='M', slug='m', order=1, is_published=True)
        for i in range(lessons):
            Lesson.objects.create(module=m, title=f'L{i}', slug=f'l{i}', content_type='text',
                                  order=i, is_active=True, is_published=True)
    return c


def enrol(user, course, status='active'):
    return Enrollment.objects.create(student=user, course=course, status=status)


def recs(user, **kw):
    return dashboard_recommendations(user, **kw)['recommendations']


def slugs(user, **kw):
    return [r.course.slug for r in recs(user, **kw)]


def reasons(user, **kw):
    return {r.course.slug: r.reason for r in recs(user, **kw)}


def skills(user, **kw):
    return dashboard_recommendations(user, **kw)['skills_to_grow']


class TestReasons:
    def test_next_step_is_one_level_above_highest_reached(self, teacher, student):
        sci = cat('Science')
        enrol(student, mk(teacher, 'sci-b', sci, 'beginner'), 'completed')
        mk(teacher, 'sci-i', sci, 'intermediate')
        mk(teacher, 'sci-a', sci, 'advanced')
        assert reasons(student) == {'sci-i': REASON_NEXT_STEP, 'sci-a': REASON_SAME_SUBJECT}

    def test_highest_level_wins_across_enrollments(self, teacher, student):
        sci = cat('Science')
        enrol(student, mk(teacher, 'sci-b', sci, 'beginner'), 'completed')
        enrol(student, mk(teacher, 'sci-i', sci, 'intermediate'), 'active')
        mk(teacher, 'sci-a', sci, 'advanced')
        mk(teacher, 'sci-b2', sci, 'beginner')
        assert reasons(student) == {'sci-a': REASON_NEXT_STEP, 'sci-b2': REASON_SAME_SUBJECT}

    def test_advanced_reached_gives_no_next_step(self, teacher, student):
        sci = cat('Science')
        enrol(student, mk(teacher, 'sci-a', sci, 'advanced'))
        mk(teacher, 'sci-b', sci, 'beginner')
        mk(teacher, 'sci-i', sci, 'intermediate')
        assert reasons(student) == {'sci-b': REASON_SAME_SUBJECT, 'sci-i': REASON_SAME_SUBJECT}

    def test_lower_level_in_touched_category_is_same_subject(self, teacher, student):
        # Review Focus 2
        sci = cat('Science')
        enrol(student, mk(teacher, 'sci-i', sci, 'intermediate'))
        mk(teacher, 'sci-b', sci, 'beginner')
        assert reasons(student) == {'sci-b': REASON_SAME_SUBJECT}

    def test_pending_enrollment_counts_as_history(self, teacher, student):
        # Review Focus 3
        sci = cat('Science')
        enrol(student, mk(teacher, 'sci-b', sci, 'beginner'), 'pending')
        mk(teacher, 'sci-i', sci, 'intermediate')
        assert reasons(student) == {'sci-i': REASON_NEXT_STEP}

    def test_uncategorised_course_is_only_ever_popular(self, teacher, student):
        enrol(student, mk(teacher, 'plain-b', None, 'beginner'))
        mk(teacher, 'plain-i', None, 'intermediate')
        assert reasons(student) == {'plain-i': REASON_POPULAR}

    def test_new_student_gets_popular_recommendations(self, teacher, student):
        mk(teacher, 'p1', cat('Science'))
        mk(teacher, 'p2', cat('Mathematics'))
        assert reasons(student) == {'p1': REASON_POPULAR, 'p2': REASON_POPULAR}


class TestOrdering:
    def test_tiers_come_before_tie_breaks(self, teacher, student):
        sci = cat('Science')
        enrol(student, mk(teacher, 'sci-b', sci, 'beginner'))
        mk(teacher, 'pop', None, is_featured=True, average_rating=5)
        mk(teacher, 'same', sci, 'advanced', is_featured=True, average_rating=5)
        mk(teacher, 'next', sci, 'intermediate')
        assert slugs(student) == ['next', 'same', 'pop']

    def test_featured_then_rating_then_local_popularity_then_title(self, teacher, student):
        mk(teacher, 'p-low', average_rating=2)
        mk(teacher, 'p-b', title='Beta', average_rating=5)
        mk(teacher, 'p-a', title='Alpha', average_rating=5)
        pop = mk(teacher, 'p-pop', title='Zulu', average_rating=5)
        mk(teacher, 'p-feat', is_featured=True, average_rating=1)
        enrol(person(), pop)
        enrol(person(), pop)
        assert slugs(student, limit=10) == ['p-feat', 'p-pop', 'p-a', 'p-b', 'p-low']

    def test_local_popularity_counts_same_org_active_or_completed_only(self, teacher, student):
        home, away = org('Home School'), org('Away School')
        User.objects.filter(pk=student.pk).update(organization=home)
        student.refresh_from_db()
        mk(teacher, 'pa')
        b = mk(teacher, 'pb')
        for _ in range(3):
            enrol(person(away), b)                 # other organisation: ignored
        enrol(person(home), b, 'dropped')          # wrong status: ignored
        enrol(person(home), b, 'pending')          # wrong status: ignored
        assert slugs(student) == ['pa', 'pb']      # title tie-break
        enrol(person(home), b, 'completed')
        assert slugs(student) == ['pb', 'pa']

    def test_limit_default_and_custom(self, teacher, student):
        for i in range(6):
            mk(teacher, f'lim-{i}')
        assert len(recs(student)) == 4
        assert len(recs(student, limit=2)) == 2


class TestExclusions:
    @pytest.mark.parametrize('status', ['pending', 'active', 'completed', 'suspended', 'dropped'])
    def test_any_enrollment_excludes_the_course(self, teacher, student, status):
        enrol(student, mk(teacher, 'mine'), status)
        mk(teacher, 'other')
        assert slugs(student) == ['other']

    def test_other_organisations_course_is_excluded(self, teacher, student):
        home, away = org('Home School'), org('Away School')
        User.objects.filter(pk=student.pk).update(organization=home)
        student.refresh_from_db()
        mk(teacher, 'home', organization=home)
        mk(teacher, 'global')
        mk(teacher, 'away', organization=away)
        assert sorted(slugs(student)) == ['global', 'home']

    def test_draft_is_excluded(self, teacher, student):
        mk(teacher, 'draft', status='draft')
        mk(teacher, 'live')
        assert slugs(student) == ['live']

    def test_enrollment_window(self, teacher, student):
        now = timezone.now()
        mk(teacher, 'not-yet', enrollment_start=now + timedelta(days=1))
        mk(teacher, 'closed', enrollment_end=now - timedelta(days=1))
        mk(teacher, 'open', enrollment_start=now - timedelta(days=1), enrollment_end=now + timedelta(days=1))
        assert slugs(student) == ['open']

    def test_capacity_counts_active_enrollments_only(self, teacher, student):
        enrol(person(), mk(teacher, 'full', max_students=1))
        enrol(person(), mk(teacher, 'unlimited', max_students=0))
        enrol(person(), mk(teacher, 'roomy', max_students=2))
        enrol(person(), mk(teacher, 'pending-only', max_students=1), 'pending')
        assert sorted(slugs(student, limit=10)) == ['pending-only', 'roomy', 'unlimited']

    def test_course_without_countable_lessons_is_excluded(self, teacher, student):
        mk(teacher, 'empty', lessons=0)
        drafty = mk(teacher, 'drafty', lessons=0)
        m = Module.objects.create(course=drafty, title='M', slug='m', order=1, is_published=True)
        Lesson.objects.create(module=m, title='L', slug='l', content_type='text', order=1,
                              is_active=True, is_published=False)
        mk(teacher, 'real')
        assert slugs(student) == ['real']

    def test_query_form_agrees_with_can_enroll(self, teacher):
        now = timezone.now()
        mk(teacher, 'q-open')
        mk(teacher, 'q-not-yet', enrollment_start=now + timedelta(days=1))
        mk(teacher, 'q-closed', enrollment_end=now - timedelta(days=1))
        enrol(person(), mk(teacher, 'q-full', max_students=1))
        mk(teacher, 'q-unlimited', max_students=0)
        mk(teacher, 'q-draft', status='draft')
        open_ids = set(enrollable_courses(Course.objects.all()).values_list('id', flat=True))
        for c in Course.objects.all():
            assert (c.id in open_ids) == c.can_enroll, c.slug


class TestHistory:
    def test_suspended_and_dropped_are_not_history_but_still_excluded(self, teacher, student):
        sci = cat('Science')
        enrol(student, mk(teacher, 'sci-b', sci, 'beginner'), 'suspended')
        enrol(student, mk(teacher, 'sci-b2', sci, 'beginner'), 'dropped')
        mk(teacher, 'sci-i', sci, 'intermediate')
        assert reasons(student) == {'sci-i': REASON_POPULAR}


class TestSkills:
    def test_untouched_active_categories_with_candidates_only(self, teacher, student):
        sci, math, art = cat('Science'), cat('Mathematics'), cat('Art')
        hist = cat('History', is_active=False)
        cat('Empty')
        lang = cat('Languages')
        enrol(student, mk(teacher, 'sci-b', sci))
        mk(teacher, 'sci-i', sci, 'intermediate')
        mk(teacher, 'm1', math)
        mk(teacher, 'm2', math)
        mk(teacher, 'a1', art)
        for i in range(3):
            mk(teacher, f'h{i}', hist)
        mk(teacher, 'lang-draft', lang, status='draft')
        assert skills(student) == [Skill(math.id, 'Mathematics', 2), Skill(art.id, 'Art', 1)]

    def test_inactive_category_course_still_recommended(self, teacher, student):
        # Review Focus 1
        hist = cat('History', is_active=False)
        mk(teacher, 'h1', hist)
        assert reasons(student) == {'h1': REASON_POPULAR}
        assert skills(student) == []

    def test_count_covers_every_candidate_not_just_those_shown(self, teacher, student):
        math = cat('Mathematics')
        for i in range(5):
            mk(teacher, f'm{i}', math)
        out = dashboard_recommendations(student, limit=1)
        assert len(out['recommendations']) == 1
        assert out['skills_to_grow'] == [Skill(math.id, 'Mathematics', 5)]

    def test_order_and_limit(self, teacher, student):
        sizes = {'Alpha': 1, 'Bravo': 3, 'Charlie': 2, 'Delta': 2, 'Echo': 1, 'Foxtrot': 4}
        for name, n in sizes.items():
            c = cat(name)
            for i in range(n):
                mk(teacher, f'{name.lower()}-{i}', c)
        got = [(s.name, s.course_count) for s in skills(student)]
        assert got == [('Foxtrot', 4), ('Bravo', 3), ('Charlie', 2), ('Delta', 2), ('Alpha', 1)]


class TestQueryCount:
    def test_constant_in_history_and_catalogue_size(self, teacher, student):
        def grow(tag, n):
            for i in range(n):
                c = cat(f'{tag} Cat {i}')
                enrol(student, mk(teacher, f'{tag}-mine-{i}', c))
                mk(teacher, f'{tag}-next-{i}', c, 'intermediate')
                mk(teacher, f'{tag}-new-{i}', cat(f'{tag} New {i}'))

        def count():
            with CaptureQueriesContext(connection) as ctx:
                out = dashboard_recommendations(student)
                [r.course.category for r in out['recommendations']]
            return len(ctx.captured_queries)

        grow('s', 1)
        small = count()
        grow('l', 5)
        assert count() == small == 2
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_course_recommendations.py tests/test_course_standing.py::TestHasCountableLessons`
Expected: collection fails with `ModuleNotFoundError: No module named 'apps.courses.recommendations'`. `TestHasCountableLessons` fails with `ImportError: cannot import name 'has_countable_lessons'`.

- [ ] **Step 4: Add `has_countable_lessons` to `apps/certificates/standing.py`**

Replace the `django.db.models` import line and `countable_lessons` (current lines 12 and 20–27) with:

```python
from django.db.models import Count, Exists, Max, OuterRef, Q, UUIDField
```

```python
_COUNTABLE = dict(is_active=True, is_published=True,
                  module__is_active=True, module__is_published=True)


def countable_lessons(course_ids):
    """Active, published lessons in active, published modules of these courses."""
    from apps.lessons.models import Lesson
    return Lesson.objects.filter(module__course_id__in=_ids(course_ids), **_COUNTABLE)


def has_countable_lessons():
    """Exists() for a Course queryset: the course has at least one countable lesson."""
    from apps.lessons.models import Lesson
    return Exists(Lesson.objects.filter(module__course_id=OuterRef('pk'), **_COUNTABLE))
```

- [ ] **Step 5: Create `apps/courses/recommendations.py`**

```python
"""Student dashboard Slice 3: rule-based course recommendations and "skills to
grow next" (course categories the student hasn't tried). Existing data only:
Course.category and Course.level, with no model changes and no AI. See
docs/superpowers/specs/2026-10-20-student-dashboard-slice3-recommendations-design.md §4."""
from dataclasses import dataclass
from uuid import UUID

from django.db.models import Count, Exists, F, OuterRef, Q
from django.utils import timezone

from apps.accounts.org_scoping import scope_for_user
from apps.certificates.standing import has_countable_lessons

from .models import Course, Enrollment

REASON_NEXT_STEP = 'next_step'
REASON_SAME_SUBJECT = 'same_subject'
REASON_POPULAR = 'popular'

_TIER = {REASON_NEXT_STEP: 0, REASON_SAME_SUBJECT: 1, REASON_POPULAR: 2}
_LEVEL_RANK = {Course.LEVEL_BEGINNER: 0, Course.LEVEL_INTERMEDIATE: 1, Course.LEVEL_ADVANCED: 2}
_HISTORY_STATUSES = [Enrollment.STATUS_PENDING, Enrollment.STATUS_ACTIVE, Enrollment.STATUS_COMPLETED]
_POPULAR_STATUSES = [Enrollment.STATUS_ACTIVE, Enrollment.STATUS_COMPLETED]


@dataclass(frozen=True)
class Recommendation:
    course: Course
    reason: str


@dataclass(frozen=True)
class Skill:
    category_id: UUID
    name: str
    course_count: int


def enrollable_courses(queryset, now=None):
    """`queryset` narrowed to courses open for enrollment now: the query form of
    Course.can_enroll (published, inside the enrollment window, not full).
    Capacity counts active enrollments only, like Course.enrollment_count."""
    now = now or timezone.now()
    return (queryset
            .filter(status=Course.STATUS_PUBLISHED)
            .filter(Q(enrollment_start__isnull=True) | Q(enrollment_start__lte=now))
            .filter(Q(enrollment_end__isnull=True) | Q(enrollment_end__gte=now))
            .annotate(active_count=Count('enrollments', distinct=True,
                                         filter=Q(enrollments__status=Enrollment.STATUS_ACTIVE)))
            .filter(Q(max_students=0) | Q(active_count__lt=F('max_students'))))


def _candidates(user):
    """Every course the user could be recommended, in one query."""
    org_id = getattr(user, 'organization_id', None)
    same_org = (Q(enrollments__student__organization_id=org_id) if org_id
                else Q(enrollments__student__organization__isnull=True))
    already = Enrollment.objects.filter(student_id=user.pk, course_id=OuterRef('pk'))
    qs = enrollable_courses(scope_for_user(Course.objects.all(), user))
    return list(qs
                .filter(has_countable_lessons())
                .filter(~Exists(already))
                .annotate(local_popularity=Count(
                    'enrollments', distinct=True,
                    filter=Q(enrollments__status__in=_POPULAR_STATUSES) & same_org))
                .select_related('category')
                .order_by())


def _history(user):
    """Highest level rank reached per category id, from the user's pending,
    active and completed enrollments. Suspended/dropped ones aren't history."""
    best = {}
    rows = (Enrollment.objects
            .filter(student_id=user.pk, status__in=_HISTORY_STATUSES,
                    course__category__isnull=False)
            .order_by()
            .values_list('course__category_id', 'course__level'))
    for category_id, level in rows:
        best[category_id] = max(best.get(category_id, -1), _LEVEL_RANK.get(level, 0))
    return best


def _reason(course, history):
    reached = history.get(course.category_id) if course.category_id else None
    if reached is None:
        return REASON_POPULAR
    if _LEVEL_RANK.get(course.level, 0) == reached + 1:
        return REASON_NEXT_STEP
    return REASON_SAME_SUBJECT


def _rank_key(rec):
    c = rec.course
    return (_TIER[rec.reason], not c.is_featured, -float(c.average_rating),
            -c.local_popularity, c.title, str(c.id))


def _skills(candidates, history, limit):
    found = {}
    for c in candidates:
        category = c.category
        if category is None or not category.is_active or category.id in history:
            continue
        name, n = found.get(category.id, (category.name, 0))
        found[category.id] = (name, n + 1)
    out = [Skill(category_id=cid, name=name, course_count=n) for cid, (name, n) in found.items()]
    out.sort(key=lambda s: (-s.course_count, s.name, str(s.category_id)))
    return out[:limit]


def dashboard_recommendations(user, *, limit=4, skills_limit=5):
    """{'recommendations': [Recommendation], 'skills_to_grow': [Skill]} for the
    student dashboard, in two queries (candidates and history) whatever the
    catalogue or history size."""
    candidates = _candidates(user)
    history = _history(user)
    ranked = sorted((Recommendation(c, _reason(c, history)) for c in candidates), key=_rank_key)
    return {'recommendations': ranked[:limit],
            'skills_to_grow': _skills(candidates, history, skills_limit)}
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_course_recommendations.py tests/test_course_standing.py`
Expected: all pass. If `test_constant_in_history_and_catalogue_size` reports a number other than 2, find the extra query with `print([q['sql'] for q in ctx.captured_queries])` and remove it. Don't loosen the assertion.

- [ ] **Step 7: Guard the certificate code that shares `standing.py`**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/certificates/tests.py tests/test_enrollment_progress.py tests/test_dashboard_student.py`
Expected: all pass.

- [ ] **Step 8: Commit**

```bash
git diff --check
git add apps/certificates/standing.py apps/courses/recommendations.py tests/test_course_recommendations.py tests/test_course_standing.py
git commit -m "feat(courses): rule-based dashboard recommendations service

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: `student_summary` gains `recommendations` and `skills_to_grow`

**Files:**
- Modify: `apps/courses/views.py`:
  - module imports (top of file);
  - `EnrollmentViewSet.student_summary` (currently about lines 734–819).
- Test: `tests/test_dashboard_student.py`:
  - extend `TestSlice2Summary.test_query_count_constant_in_enrollments`;
  - append `TestSlice3Summary`.

**Interfaces:**
- Consumes: `dashboard_recommendations(user)` and its `Recommendation` and `Skill` types (Task 1); `_poster_thumb_url(course, request)`, already imported in `views.py` and used by `card()`.
- Produces: the response keys
  - `recommendations`, a list of `{course_slug, course_title, course_short_description, course_poster_thumbnail, category_id, category_name, level, is_free, price, currency, reason}`;
  - `skills_to_grow`, a list of `{category_id, name, course_count}`.

  Task 3 renders both.

- [ ] **Step 1: Write the failing endpoint tests**

Append to `tests/test_dashboard_student.py`:

```python
from apps.courses.models import CourseCategory


def categorised(teacher, slug, category, level='beginner'):
    c, _, _ = course_with(teacher, slug)
    Course.objects.filter(pk=c.pk).update(category=category, level=level)
    c.refresh_from_db()
    return c


RECO_KEYS = {'course_slug', 'course_title', 'course_short_description', 'course_poster_thumbnail',
             'category_id', 'category_name', 'level', 'is_free', 'price', 'currency', 'reason'}


class TestSlice3Summary:
    def test_recommendations_and_skills_shape(self, student, teacher):
        sci = CourseCategory.objects.create(name='Science', slug='science')
        math = CourseCategory.objects.create(name='Mathematics', slug='mathematics')
        Enrollment.objects.create(student=student, course=categorised(teacher, 's3-sci-b', sci),
                                  status='active')
        categorised(teacher, 's3-sci-i', sci, 'intermediate')
        categorised(teacher, 's3-math', math)
        d = summary(student)
        first = d['recommendations'][0]
        assert set(first) == RECO_KEYS
        assert (first['course_slug'], first['reason']) == ('dash-course-s3-sci-i', 'next_step')
        assert first['category_name'] == 'Science'
        assert first['category_id'] == str(sci.id)
        assert first['level'] == 'intermediate'
        assert [r['reason'] for r in d['recommendations']] == ['next_step', 'popular']
        assert d['skills_to_grow'] == [{'category_id': str(math.id), 'name': 'Mathematics',
                                        'course_count': 1}]

    def test_payload_carries_no_counts(self, student, teacher):
        c, _, _ = course_with(teacher, 's3-pop')
        other = User.objects.create_user(email='dash-s3-o@passmark.online', password='pw12345!',
                                         role='student')
        Enrollment.objects.create(student=other, course=c, status='active')
        rec = summary(student)['recommendations'][0]
        for banned in ('local_popularity', 'active_count', 'total_students',
                       'enrollment_count', 'average_rating'):
            assert banned not in rec

    def test_service_failure_still_returns_the_dashboard(self, student, teacher, monkeypatch):
        c, _, _ = course_with(teacher, 's3-mine')
        Enrollment.objects.create(student=student, course=c, status='active')

        def boom(user, **kw):
            raise RuntimeError('recommendations down')

        monkeypatch.setattr('apps.courses.recommendations.dashboard_recommendations', boom)
        d = summary(student)
        assert d['recommendations'] == [] and d['skills_to_grow'] == []
        assert [x['course_slug'] for x in d['my_courses']] == ['dash-course-s3-mine']

    def test_parent_gets_both_keys(self, teacher):
        # Review Focus 4
        parent = User.objects.create_user(email='dash-s3-parent@passmark.online', password='pw12345!',
                                          role='parent')
        course_with(teacher, 's3-par')
        d = summary(parent)
        assert isinstance(d['recommendations'], list)
        assert isinstance(d['skills_to_grow'], list)
```

In `TestSlice2Summary.test_query_count_constant_in_enrollments`, make the catalogue grow too. Add these two lines at the end of the `for i in range(n):` body inside `add(n)`, after `cert(student, d, days_ago=i)`:

```python
                r, _, _ = course_with(teacher, f'qr{n}-{i}')   # recommendable, not enrolled
                Course.objects.filter(pk=r.pk).update(
                    category=CourseCategory.objects.create(name=f'QR {n}-{i}', slug=f'qr-{n}-{i}'))
```

`CourseCategory` is imported by the appended block, but Python resolves the name at call time, so the module-level import further down the file is fine.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py -k "Slice3 or constant_in_enrollments"`
Expected: the `TestSlice3Summary` tests fail with `KeyError: 'recommendations'`. The constant-query test still passes, since nothing new runs yet.

- [ ] **Step 3: Wire the service into `student_summary`**

In `apps/courses/views.py`, add `import logging` to the standard-library imports at the top (next to `import itertools`), and this line after the import block:

```python
logger = logging.getLogger(__name__)
```

If `views.py` already defines a module-level `logger`, reuse it and skip both lines.

Inside `student_summary`, add to the function-local imports:

```python
        from . import recommendations as reco_service
```

Then, directly before `return Response({`, add:

```python
        # Recommendations are optional on this page: a failure here must not
        # take the rest of the dashboard down (spec §5). Computed last.
        try:
            reco = reco_service.dashboard_recommendations(user)
        except Exception:
            logger.exception('student_summary: recommendations failed')
            reco = {'recommendations': [], 'skills_to_grow': []}

        def recommendation(r):
            c = r.course
            return {
                'course_slug': c.slug, 'course_title': c.title,
                'course_short_description': c.short_description,
                'course_poster_thumbnail': _poster_thumb_url(c, request),
                'category_id': str(c.category_id) if c.category_id else None,
                'category_name': c.category.name if c.category_id else None,
                'level': c.level,
                'is_free': c.is_free, 'price': str(c.price), 'currency': c.currency,
                'reason': r.reason,
            }
```

Then add two keys at the end of the `Response({...})` dict, after `'certificates': ...`:

```python
            'recommendations': [recommendation(r) for r in reco['recommendations']],
            'skills_to_grow': [{'category_id': str(s.category_id), 'name': s.name,
                                'course_count': s.course_count}
                               for s in reco['skills_to_grow']],
```

The service is called as `reco_service.dashboard_recommendations` (an attribute lookup at call time), so the test's `monkeypatch.setattr('apps.courses.recommendations.dashboard_recommendations', ...)` takes effect.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py`
Expected: all pass, including `test_student_summary_query_count` (`< 30`) and the extended `test_query_count_constant_in_enrollments`.

- [ ] **Step 5: Commit**

```bash
git diff --check
git add apps/courses/views.py tests/test_dashboard_student.py
git commit -m "feat(dashboard): recommendations and skills in student_summary

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Dashboard UI, level enums and JS strings

**Files:**
- Create: `templates/dashboard/_recommend_card.html`
- Modify:
  - `templates/dashboard/_dash_student.html`: the `{% trans ... as %}` header, the `dash-student-i18n` island (line 21), and a new section after the My Courses `<div class="space-y-4">` block, before `<!-- Completed Courses (Slice 2) -->`;
  - `templates/dashboard/index.html`: `studentDash()`, around lines 135–215;
  - `templates/base.html`: the `{% trans ... as t_en_* %}` lines before the `al-enums` island (line 1400), and the island itself (line 1401);
  - `static/js/i18n.js`: append anchors;
  - `static/css/tailwind.css`, `templates/base.html` and `templates/accounts/auth_base.html`, only if the build changes.
- Test: `tests/test_dashboard_student.py` (append `TestSlice3Template`), `tests/test_i18n_enums.py` (append one test).

**Interfaces:**
- Consumes: the `student_summary` keys `recommendations` and `skills_to_grow` (Task 2); `alEnum(group, value)` from `base.html`.
- Produces: Alpine state on `studentDash()`:
  - `recommendations: []` and `skillsToGrow: []`;
  - `reasonLabel(rec) -> string` and `skillLabel(skill) -> string`.

- [ ] **Step 1: Write the failing template and enum tests**

Append to `tests/test_dashboard_student.py`:

```python
class TestSlice3Template:
    def test_dashboard_renders_recommendations_section(self, student):
        from django.test import Client
        c = Client()
        c.force_login(student)
        html = c.get('/dashboard/').content.decode()
        assert 'aria-labelledby="dash-reco-h"' in html
        assert 'id="dash-reco-h"' in html
        assert 'x-for="rec in recommendations"' in html
        assert 'reasonLabel(rec)' in html
        assert "alEnum('level', rec.level)" in html
        assert 'x-for="s in skillsToGrow"' in html
        assert "'/courses/?category=' + encodeURIComponent(s.category_id)" in html
        assert 'skillLabel(s)' in html
        # Reason strings travel through the i18n island, never concatenated.
        assert 'reco_next_step' in html and 'reco_same_subject' in html and 'reco_popular' in html
        assert 'this.recommendations = d.recommendations || []' in html
        assert 'this.skillsToGrow = d.skills_to_grow || []' in html
```

Append to `tests/test_i18n_enums.py`:

```python
def test_level_enum_keys_match_course_level_choices():
    from apps.courses.models import Course
    for value, _label in Course.LEVEL_CHOICES:
        assert f"level_{value}=t_en_{value}" in BASE_HTML, f"al-enums missing level_{value}"
```

- [ ] **Step 2: Run them to verify they fail**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py::TestSlice3Template tests/test_i18n_enums.py`
Expected: both new tests FAIL on their first assertion.

- [ ] **Step 3: Add the level enums to `templates/base.html`**

After line 1400 (`{% trans "English" as t_en_lang_en %}…`), insert:

```django
{% trans "Beginner" as t_en_beginner %}{% trans "Intermediate" as t_en_intermediate %}{% trans "Advanced" as t_en_advanced %}
```

In the `{% i18n_script "al-enums" ... %}` line, insert this just before the closing `%}`, after `language_ar=t_en_lang_ar`:

```
 level_beginner=t_en_beginner level_intermediate=t_en_intermediate level_advanced=t_en_advanced
```

- [ ] **Step 4: Create `templates/dashboard/_recommend_card.html`**

```django
{% comment %}
Student dashboard recommendation card (Slice 3 spec §6.2). Expects `rec`
(one student_summary recommendation) and, from studentDash(): `i18n`,
reasonLabel(). The whole card is one link to the course page, where
enrolment already happens. (A block comment because Django's single-brace
hash comments can't span lines.)
{% endcomment %}
{% load i18n %}
<a :href="'/courses/' + rec.course_slug + '/'"
   class="card-hover flex gap-4 bg-surface border border-border rounded-2xl p-4 group">
  <img :src="rec.course_poster_thumbnail || '/static/img/course-poster-placeholder.svg'" alt=""
       loading="lazy"
       class="w-16 h-16 rounded-xl border border-border object-cover shrink-0"
       @error="$el.src='/static/img/course-poster-placeholder.svg'">
  <div class="flex-1 min-w-0">
    <h3 class="font-semibold text-sm text-text truncate group-hover:text-sky transition-colors"
        x-text="rec.course_title || i18n.untitled || 'Untitled'"></h3>
    <p class="text-xs text-muted mt-0.5 line-clamp-2" x-show="rec.course_short_description"
       x-text="rec.course_short_description"></p>
    <div class="flex items-center gap-2 mt-2 flex-wrap">
      <span class="text-[11px] px-2 py-0.5 rounded-full border border-border text-muted2"
            x-text="reasonLabel(rec)"></span>
      <span class="text-[11px] text-muted" x-text="alEnum('level', rec.level)"></span>
      <span class="text-[11px] px-2 py-0.5 rounded-full border"
            :class="rec.is_free ? 'text-green border-green/30 bg-green/5' : 'text-amber border-amber/30 bg-amber/5'"
            x-text="rec.is_free ? (i18n.free || 'Free') : (i18n.paid || 'Paid')"></span>
    </div>
  </div>
</a>
```

- [ ] **Step 5: Add the section and strings to `templates/dashboard/_dash_student.html`**

After the existing `{% trans "Verify certificate for %(course)s" as t_verify_for %}` line, add:

```django
{% trans "Next step in %(category)s" as t_reco_next_step %}
{% trans "More in %(category)s" as t_reco_same_subject %}
{% trans "Popular at your school" as t_reco_popular %}
```

In the `{% i18n_script "dash-student-i18n" ... %}` line, insert this before the closing `%}`:

```
 reco_next_step=t_reco_next_step reco_same_subject=t_reco_same_subject reco_popular=t_reco_popular
```

Directly before `<!-- Completed Courses (Slice 2) -->`, insert:

```django
      <!-- Recommended for you (Slice 3) -->
      <section class="space-y-4" aria-labelledby="dash-reco-h"
               x-show="!loadingCourses && (recommendations.length > 0 || skillsToGrow.length > 0)" x-cloak>
        <div class="flex items-center justify-between">
          <h2 id="dash-reco-h" class="font-display font-bold text-lg">{% trans "Recommended for you" %}</h2>
          <a href="/courses/" class="text-sm text-sky hover:text-sky/80 transition-colors">{% trans "All courses →" %}</a>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3" x-show="recommendations.length > 0">
          <template x-for="rec in recommendations" :key="'rc-' + rec.course_slug">
            {% include "dashboard/_recommend_card.html" %}
          </template>
        </div>
        <div x-show="skillsToGrow.length > 0">
          <h3 id="dash-skills-h" class="font-semibold text-sm text-text mb-2">{% trans "Skills to grow next" %}</h3>
          <ul class="flex flex-wrap gap-2" aria-labelledby="dash-skills-h">
            <template x-for="s in skillsToGrow" :key="'sk-' + s.category_id">
              <li>
                <a :href="'/courses/?category=' + encodeURIComponent(s.category_id)"
                   class="inline-flex items-center gap-1.5 min-h-[44px] px-3 rounded-full border border-border bg-surface text-sm text-text hover:border-sky/40 transition-colors">
                  <span x-text="s.name"></span>
                  <span class="text-xs text-muted" x-text="skillLabel(s)"></span>
                </a>
              </li>
            </template>
          </ul>
        </div>
      </section>

```

- [ ] **Step 6: Extend `studentDash()` in `templates/dashboard/index.html`**

After `certificates: [],` in the returned object, add:

```js
      recommendations: [],
      skillsToGrow: [],
```

After the `standingParts(s) { ... },` method, add:

```js
      // Slice 3 recommendation helpers (used by _recommend_card.html).
      reasonLabel(r) {
        if (r.reason === 'next_step')
          return interpolate(this.i18n.reco_next_step || 'Next step in %(category)s', { category: r.category_name }, true);
        if (r.reason === 'same_subject')
          return interpolate(this.i18n.reco_same_subject || 'More in %(category)s', { category: r.category_name }, true);
        return this.i18n.reco_popular || 'Popular at your school';
      },
      skillLabel(s) {
        return interpolate(ngettext('%s course', '%s courses', s.course_count), [s.course_count]);
      },
```

In `loadSummary()`, after `this.certificates = d.certificates || [];`, add:

```js
            this.recommendations = d.recommendations || [];
            this.skillsToGrow = d.skills_to_grow || [];
```

- [ ] **Step 7: Add the JS catalog anchors to `static/js/i18n.js`**

Before the final closing `}` of the file (after the Slice 2 block), add:

```js

  // Student dashboard Slice 3 (templates/dashboard/index.html + courses/list.html)
  ngettext('%s course', '%s courses', 1);
  gettext('Category: %s');
  gettext('Category');
  gettext('Remove category filter: %s');
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_dashboard_student.py tests/test_i18n_enums.py tests/test_i18n_placeholders.py tests/test_pages.py`
Expected: all pass.

- [ ] **Step 9: Rebuild Tailwind**

Run: `npm run build:css`, then `git status --short static/css/tailwind.css`.
If the file changed:
- bump `tailwind.css?v=10` to `?v=11` on **both** `<link>` lines and **both** `<noscript>` lines in `templates/base.html` (lines 121–122) and `templates/accounts/auth_base.html` (lines 21–22);
- run `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_tailwind_build.py tests/test_pages.py`, expecting a pass.

If it didn't change, leave the `?v=` values alone.

- [ ] **Step 10: Commit**

```bash
git diff --check
git add templates/dashboard/_recommend_card.html templates/dashboard/_dash_student.html templates/dashboard/index.html templates/base.html static/js/i18n.js tests/test_dashboard_student.py tests/test_i18n_enums.py
git add static/css/tailwind.css templates/accounts/auth_base.html   # only if Step 9 changed them
git commit -m "feat(dashboard): Recommended for you and Skills to grow next

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Catalogue `?category=` filter

**Files:**
- Modify: `templates/courses/list.html`:
  - the filters bar (after the "Free only" `<button>`, about line 108);
  - `courseList()` (about lines 296–352).
- Test: `tests/test_course_catalogue_category.py` (new)

**Interfaces:**
- Consumes:
  - the API's existing `?category=<uuid>` filter (`CourseViewSet.filterset_fields`);
  - the JS msgids `'Category: %s'`, `'Category'` and `'Remove category filter: %s'` (anchored in Task 3);
  - the skill chip links `/courses/?category=<id>` (Task 3).
- Produces: `courseList()` state `filters.category`, the getter `categoryName`, and `clearCategory()`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_course_catalogue_category.py`:

```python
"""Student dashboard Slice 3 §7: the catalogue honours ?category= from the
skill chips on /dashboard/."""
import re

import pytest
from django.test import Client

from apps.accounts.models import User

pytestmark = pytest.mark.django_db


def page_html():
    u = User.objects.create_user(email='cat-page@passmark.online', password='pw12345!', role='student')
    c = Client()
    c.force_login(u)
    res = c.get('/courses/')
    assert res.status_code == 200
    return res.content.decode()


def test_category_read_from_url_behind_a_uuid_guard():
    # Review Focus 5: a malformed value is ignored, never sent to the API.
    html = page_html()
    assert "new URLSearchParams(location.search).get('category')" in html
    guard = re.search(r"/\^\[0-9a-f\]\{8\}-\[0-9a-f\]\{4\}-\[0-9a-f\]\{4\}-\[0-9a-f\]\{4\}-\[0-9a-f\]\{12\}\$/i\.test\(", html)
    assert guard, 'category must be validated as a UUID before use'


def test_category_sent_to_api_and_clearable():
    html = page_html()
    assert "if (this.filters.category) params.set('category', this.filters.category);" in html
    assert 'clearCategory()' in html
    assert "history.replaceState" in html
    assert "gettext('Remove category filter: %s')" in html
    assert "filters = { level: '', ordering: '-created_at', is_free: '', category: '' }" in html
```

- [ ] **Step 2: Run it to verify it fails**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_course_catalogue_category.py`
Expected: both tests FAIL on their first assertion.

- [ ] **Step 3: Add the chip markup**

In `templates/courses/list.html`, directly after the "Free only" `</button>` (the line ending `{% trans "Free only" %}</button>`), insert:

```django
    <template x-if="filters.category">
      <button type="button" @click="clearCategory()"
              :aria-label="interpolate(gettext('Remove category filter: %s'), [categoryName || gettext('Category')])"
              class="flex items-center gap-1.5 border border-sky/30 bg-sky/10 text-sky rounded-xl px-3 py-2.5 text-sm transition-all">
        <span x-text="categoryName ? interpolate(gettext('Category: %s'), [categoryName]) : gettext('Category')"></span>
        <span aria-hidden="true">×</span>
      </button>
    </template>
```

- [ ] **Step 4: Update `courseList()`**

Change the `filters` initialiser to:

```js
      search: '', filters: { level: '', ordering: '-created_at', is_free: '', category: '' },
```

In `init()`, before `await this.fetchCourses();`, add:

```js
        const cat = new URLSearchParams(location.search).get('category') || '';
        if (/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(cat)) this.filters.category = cat;
```

In `fetchCourses()`, after `if (this.filters.is_free) params.set('is_free', this.filters.is_free);`, add:

```js
        if (this.filters.category) params.set('category', this.filters.category);
```

Replace `clearFilters()` with the following, and add `categoryName` and `clearCategory()` next to it:

```js
      get categoryName() {
        const c = this.filters.category && this.courses.find(x => x.category_name);
        return c ? c.category_name : '';
      },

      _dropCategoryParam() {
        try {
          const u = new URL(location.href);
          u.searchParams.delete('category');
          history.replaceState(null, '', u.pathname + u.search + u.hash);
        } catch {}
      },

      clearCategory() {
        this.filters.category = '';
        this._dropCategoryParam();
        this.fetchCourses();
      },

      clearFilters() {
        this.search = '';
        this.filters = { level: '', ordering: '-created_at', is_free: '', category: '' };
        this._dropCategoryParam();
        this.fetchCourses();
      },
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_course_catalogue_category.py tests/test_pages.py`
Expected: all pass.

- [ ] **Step 6: Check the API filter end to end**

Run:

```bash
venv/Scripts/python.exe manage.py shell -c "
from django.test import Client; from apps.accounts.models import User; from apps.courses.models import CourseCategory
u = User.objects.filter(role='student').first(); c = Client(); c.force_login(u)
cat = CourseCategory.objects.filter(courses__status='published').first()
r = c.get('/api/v1/courses/', {'category': str(cat.id)})
print(r.status_code, {x['category_name'] for x in r.json()['results']}, cat.name)"
```

Expected: `200 {'<name>'} <name>`. Every result is in that category.

- [ ] **Step 7: Rebuild Tailwind if needed**

Run `npm run build:css`, then `git status --short static/css/tailwind.css`. If it changed:
- bump `?v=` by one more on both lines in **both** `base.html` and `accounts/auth_base.html`; if Task 3 bumped to 11, go to 12;
- re-run `tests/test_tailwind_build.py`.

- [ ] **Step 8: Commit**

```bash
git diff --check
git add templates/courses/list.html tests/test_course_catalogue_category.py
git add static/css/tailwind.css templates/base.html templates/accounts/auth_base.html   # only if Step 7 changed them
git commit -m "feat(courses): catalogue honours ?category= from skill chips

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Catalogs, verification gates and hand-off

**Files:**
- Modify: `locale/{fr,ar,kri}/LC_MESSAGES/django.po` and `djangojs.po`, plus the compiled `.mo` files (regenerated, never hand-edited)
- Modify: `docs/i18n_translation_review.md` (append a Slice 3 note)

**Interfaces:**
- Consumes: everything above.
- Produces: a branch ready for the finishing-branch menu.

- [ ] **Step 1: Regenerate the catalogs**

```bash
venv/Scripts/python.exe manage.py al_makemessages
venv/Scripts/python.exe manage.py bootstrap_translations --compile-only
```

`--compile-only` doesn't sync the `djangojs` catalogs. Check that the new JS msgids landed:

```bash
grep -c "Remove category filter" locale/fr/LC_MESSAGES/djangojs.po
```

If that prints `0`, run the append-only JS sync Slice 2 used. It's the `Command._sync_js_catalogs(locale_root, langs)` method in `apps/accounts/management/commands/bootstrap_translations.py`, which only adds empty entries for new msgids:

```bash
venv/Scripts/python.exe manage.py shell -c "
from pathlib import Path; from django.conf import settings
from apps.accounts.management.commands.bootstrap_translations import Command
Command()._sync_js_catalogs(Path(settings.LOCALE_PATHS[0]), ['fr', 'ar', 'kri'])"
venv/Scripts/python.exe manage.py bootstrap_translations --compile-only
```

Check that no existing translation changed. This command must print nothing:

```bash
git diff -U0 -- locale | grep '^-msgstr' | grep -v 'msgstr ""' | head
```

Do **not** run `bootstrap_translations` without `--compile-only`.

- [ ] **Step 2: Record the new strings for translation QA**

Append to `docs/i18n_translation_review.md`:

```markdown
## Student dashboard Slice 3 batch (2026-10-20)

New msgids, empty in fr/ar/kri (English fallback until reviewed):
- django: "Next step in %(category)s", "More in %(category)s", "Popular at your school",
  "Recommended for you", "Skills to grow next", and the course-level enum labels "Beginner",
  "Intermediate" and "Advanced" (these already exist from courses/list.html, so they may not
  be new msgids).
- djangojs: "%s course" / "%s courses", "Category: %s", "Category",
  "Remove category filter: %s".
```

- [ ] **Step 3: Run the i18n guards**

Run: `venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_i18n_enums.py tests/test_i18n_placeholders.py`
Expected: all pass.

- [ ] **Step 4: Commit the catalogs**

```bash
git diff --check
git add locale docs/i18n_translation_review.md
git commit -m "chore(i18n): regenerate catalogs for student dashboard Slice 3

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

- [ ] **Step 5: Full suite and migrations gate**

```bash
venv/Scripts/python.exe -m pytest -q -p no:cacheprovider 2>&1 | tail -15     # about 35 min
venv/Scripts/python.exe manage.py makemigrations --check --dry-run
```

Expected:
- **pytest:** only `tests/test_content_variants.py::test_deliver_returns_video_variant_not_a_stray_same_tier_audio_row` may fail. It's known-flaky: it writes into the real `media/`, and a same-day stale `media/lesson_variants/<today>/v.mp4` makes it fail. Move that file aside and re-run that one test to confirm.
- **makemigrations:** `No changes detected`.

- [ ] **Step 6: Live sweeps**

Start a dev server on this branch at `:8021` (`venv/Scripts/python.exe manage.py runserver 8021`; restart it if one is already running, so templates reload). Seeded accounts come from `seed_role_accounts.py`. Then run:

```bash
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe a11y_cwv_sweep.py > a11y_after.txt 2>&1
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe i18n_rtl_sweep.py
venv/Scripts/python.exe tailwind_build_verify.py
```

Compare `a11y_after.txt` with a baseline. To get one:
- run the same sweep on `main` first: `git stash` isn't needed, because `git worktree add ../passmark-main main` gives a clean `main` checkout;
- or reuse the Slice 2 hand-off result: "`/dashboard/` back to baseline".

Expected:
- no new violations on `/dashboard/` or `/courses/` in any theme;
- the RTL sweep has no failures;
- the Tailwind verifier passes.

Delete `a11y_*.txt` afterwards; they aren't committed.

If the sweep flags contrast on the reason chip (`text-muted2` on `bg-surface`) or the category chip (`text-sky` on `bg-sky/10`), switch the reason chip to `text-muted` and the category chip to `text-text`. Then rebuild CSS per Global Constraints, re-run the sweep, and commit as `fix(a11y): …`.

- [ ] **Step 7: Hand off**

Report back:
- the commit list (`git log --oneline main..HEAD`);
- the results from Steps 3, 5 and 6;
- what the dev database's student dashboard now recommends, from one call as `student.demo@passmark.test`:

```bash
venv/Scripts/python.exe manage.py shell -c "
from apps.accounts.models import User; from apps.courses.recommendations import dashboard_recommendations
u = User.objects.get(email='student.demo@passmark.test'); d = dashboard_recommendations(u)
print([(r.course.slug, r.reason) for r in d['recommendations']]); print([(s.name, s.course_count) for s in d['skills_to_grow']])"
```

Don't push or open a PR; branch-finishing goes through `superpowers:finishing-a-development-branch`.
