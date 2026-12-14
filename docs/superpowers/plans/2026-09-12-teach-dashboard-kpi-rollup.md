# Teach Dashboard KPI Rollup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the cross-course KPI rollup on the `/teach/` instructor dashboard:
quiz/assignment pass-rate rollup, a 30-day activity trend chart, and a per-course
comparison table.

**Architecture:** All three extend the existing `CourseViewSet.teaching_summary`
endpoint (`apps/courses/views.py`) and `templates/teach/index.html`. The trend chart's
rendering logic is extracted from `templates/courses/analytics.html` into a shared
static JS file so it isn't duplicated. No new models, no new endpoints, no new JS
library.

**Tech Stack:** Django 5 / DRF, Alpine.js 3 (existing `teachDash()`/`courseAnalytics()`
components), hand-rolled SVG chart (no charting library).

**Spec:** `docs/superpowers/specs/2026-09-12-teach-dashboard-kpi-rollup-design.md`

## Global Constraints

- No per-course loop calling `build_course_analytics()` for any new aggregate — every
  new number/list is computed with a query grouped across `course_ids` at once.
- No new JS charting library — the extracted `chartBars()`/`chartSvg()` logic is the
  only rendering method.
- `my_courses`/`course_ids` (already computed at the top of `teaching_summary`,
  admin-sees-all / teacher-sees-own) is reused for every new aggregate — never
  recomputed differently.
- `templates/teach/index.html`'s `teachDash()` component already has a data property
  called `activity` bound to the *existing* `recent_activity` feed — the new trend data
  goes on a **new** property `completionTrend`, never overwriting `activity`. The
  backend JSON key for the new data is `activity` (matching `build_course_analytics`'s
  own naming for the same concept) — this is the one place in this plan where a
  backend key and the frontend property reading it are deliberately named differently.
- Static JS files in this project are referenced as hardcoded `/static/js/...?v=N`
  paths, not the `{% static %}` template tag (see `templates/base.html`'s existing
  script tags for the convention) — no `{% load static %}` needed.
- New/changed user-facing strings wrapped in `{% trans %}`; i18n catalogs are NOT
  regenerated for this plan (small number of new strings, matches the accepted-gap
  precedent already used earlier in this project for the same reason —
  `bootstrap_translations`'s documented multi-hour-retranslation risk).

---

### Task 1: Quiz/assignment pass-rate rollup

**Files:**
- Modify: `apps/courses/views.py:495-511` (`CourseViewSet.teaching_summary`)
- Modify: `templates/teach/index.html:22-25` (trans block + i18n_script — no new keys
  needed for this task) and `templates/teach/index.html:42-63` (summary-cards grid)
- Test: `tests/test_teach_summary.py`

**Interfaces:**
- Produces: `teaching_summary`'s `cards` dict gains `quiz_pass_rate` (float, 0-100) and
  `assignment_pass_rate` (float, 0-100).
- Consumes: `QuizAttempt.is_passed` (existing field), `AssignmentSubmission.is_passed`
  (existing field, set by `calculate_grade()`), both already imported in
  `teaching_summary` (`QuizAttempt` and `AssignmentSubmission` are imported at the top
  of the method — check the existing `from apps.quizzes.models import QuizAttempt` and
  `from apps.assignments.models import AssignmentSubmission` lines are still there
  before adding anything).

- [ ] **Step 1: Write the failing test**

Add to `tests/test_teach_summary.py` (append after the existing
`test_summary_avg_completion_pct_across_courses` test):

```python
def test_summary_quiz_and_assignment_pass_rates(teacher):
    from apps.quizzes.models import Quiz, QuizAttempt

    course = Course.objects.create(title='PR', slug='pass-rate-course', description='d',
                                   instructor=teacher, status='published', level='beginner')
    s1 = User.objects.create_user(email='pr-s1@passmark.online', password='pw12345!', role='student')
    s2 = User.objects.create_user(email='pr-s2@passmark.online', password='pw12345!', role='student')
    quiz = Quiz.objects.create(course=course, title='Q1', quiz_type='practice')
    QuizAttempt.objects.create(quiz=quiz, student=s1, status='completed',
                               attempt_number=1, is_passed=True)
    QuizAttempt.objects.create(quiz=quiz, student=s2, status='completed',
                               attempt_number=1, is_passed=False)

    a = Assignment.objects.create(course=course, title='HW', description='d',
                                  due_date=timezone.now() + timedelta(days=3),
                                  is_published=True)
    AssignmentSubmission.objects.create(assignment=a, student=s1, text_submission='x',
                                        status='graded', is_passed=True)
    AssignmentSubmission.objects.create(assignment=a, student=s2, text_submission='x',
                                        status='graded', is_passed=False)
    AssignmentSubmission.objects.create(assignment=a, student=s1, text_submission='y',
                                        status='submitted')  # not graded, excluded

    res = client_for(teacher).get('/api/v1/courses/teaching_summary/')
    assert res.status_code == 200
    assert res.data['cards']['quiz_pass_rate'] == 50.0
    assert res.data['cards']['assignment_pass_rate'] == 50.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_teach_summary.py::test_summary_quiz_and_assignment_pass_rates -v`
Expected: FAIL with `KeyError: 'quiz_pass_rate'`

- [ ] **Step 3: Implement**

In `apps/courses/views.py`, inside `teaching_summary`, right after the existing
`avg_completion = ...` block (the one computed just before the `return Response(...)`
line) and before the `return Response({` line, add:

```python
        quiz_total = QuizAttempt.objects.filter(quiz__course_id__in=course_ids).count()
        quiz_passed = QuizAttempt.objects.filter(
            quiz__course_id__in=course_ids, is_passed=True).count()
        quiz_pass_rate = round(quiz_passed / quiz_total * 100, 1) if quiz_total else 0.0

        graded_subs = AssignmentSubmission.objects.filter(
            assignment__course_id__in=course_ids, status='graded')
        assignment_total = graded_subs.count()
        assignment_passed = graded_subs.filter(is_passed=True).count()
        assignment_pass_rate = round(assignment_passed / assignment_total * 100, 1) \
            if assignment_total else 0.0
```

Then add two keys to the existing `cards` dict inside the `return Response({...})`
(right after the existing `'avg_completion_pct': ...,` line):

```python
                'quiz_pass_rate': quiz_pass_rate,
                'assignment_pass_rate': assignment_pass_rate,
```

- [ ] **Step 4: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_teach_summary.py -v`
Expected: all tests in the file PASS

- [ ] **Step 5: Add the two new cards to the dashboard template**

In `templates/teach/index.html`, the summary-cards grid currently ends with the "Avg
completion" card added in a prior task, right before the closing `</div>` of the
`grid grid-cols-2 lg:grid-cols-5 gap-4 mb-8` container. Add two more cards right after
that "Avg completion" card, inside the same grid `<div>`:

```django
    <div class="card-hover bg-surface border border-border rounded-2xl p-5" aria-label="{% trans 'Quiz pass rate' %}">
      <p class="text-xs font-mono text-muted uppercase tracking-widest mb-3">{% trans "Quiz pass rate" %}</p>
      <p class="font-display font-bold text-3xl text-text"><span x-text="cards.quiz_pass_rate ?? '—'"></span>%</p>
      <p class="text-xs text-muted mt-0.5">{% trans "across all attempts" %}</p>
    </div>
    <div class="card-hover bg-surface border border-border rounded-2xl p-5" aria-label="{% trans 'Assignment pass rate' %}">
      <p class="text-xs font-mono text-muted uppercase tracking-widest mb-3">{% trans "Assignment pass rate" %}</p>
      <p class="font-display font-bold text-3xl text-text"><span x-text="cards.assignment_pass_rate ?? '—'"></span>%</p>
      <p class="text-xs text-muted mt-0.5">{% trans "graded submissions" %}</p>
    </div>
```

Verify manually: start the dev server (`venv/Scripts/python.exe manage.py runserver 8000`),
log in as a teacher, load `/teach/`, confirm the two new cards render with a number
(not blank/`—`) once you've seeded some quiz/assignment data, and confirm no console
errors.

- [ ] **Step 6: Commit**

```bash
git add apps/courses/views.py templates/teach/index.html tests/test_teach_summary.py
git commit -m "feat(teach): add quiz/assignment pass-rate rollup to the instructor dashboard"
```

---

### Task 2: Extract the shared activity-chart JS

**Files:**
- Create: `static/js/dashboard/activity_chart.js`
- Modify: `templates/courses/analytics.html:288` area (the `chartBars()`/`chartSvg()`
  methods, and the `<script>` tag list before the component script)

**Interfaces:**
- Produces: `window.buildActivityChartSvg(activity, i18n) -> string` (an SVG markup
  string). `activity` is an array of `{date: 'YYYY-MM-DD', completions: number}`.
  `i18n` is an object optionally containing `chartAria`, `completionOne`,
  `completionMany` string keys (all optional, with English fallbacks baked in).
- Consumes: nothing from earlier tasks. This task is infrastructure only — it changes
  no visible behavior on either page yet (Task 3 is what actually uses this on
  `/teach/`).

This task is a **pure refactor** — the SVG output must be byte-for-byte identical
before and after, since `templates/courses/analytics.html`'s own chart isn't changing,
only where its code lives.

- [ ] **Step 1: Create the shared file**

Create `static/js/dashboard/activity_chart.js`:

```javascript
/* Shared 30-day activity bar chart, used by /teach/ and /courses/<slug>/analytics/.
   Pure function: takes the activity array + i18n strings, returns an SVG string.
   Data is programmer-generated numerics/ISO dates only -- safe to render via x-html. */
window.buildActivityChartSvg = function(activity, i18n) {
  i18n = i18n || {};
  const apiMap = {};
  for (const row of (activity || [])) {
    apiMap[row.date] = row.completions;
  }
  const bars = [];
  const now = new Date();
  for (let i = 29; i >= 0; i--) {
    const d = new Date(now);
    d.setDate(d.getDate() - i);
    const key = d.toISOString().slice(0, 10);
    bars.push({ date: key, count: apiMap[key] || 0 });
  }
  const maxVal = Math.max(1, ...bars.map(b => b.count));
  const withHeight = bars.map(b => ({
    date: b.date, count: b.count, height: Math.round((b.count / maxVal) * 100),
  }));

  const aria = i18n.chartAria || 'Activity chart';
  const empty = '<svg viewBox="0 0 600 120" class="w-full" style="min-width:300px;height:120px" aria-label="' + aria + '"></svg>';
  if (!withHeight.length) return empty;
  const bw = 600 / withHeight.length;
  const rects = withHeight.map((b, i) => {
    const tmpl = b.count === 1 ? (i18n.completionOne || '{n} completion') : (i18n.completionMany || '{n} completions');
    const label = b.date + ': ' + tmpl.replace('{n}', b.count);
    return '<rect x="' + (i * bw) + '" y="' + (120 - b.height) + '" width="' + Math.max(1, bw - 2) +
           '" height="' + b.height + '" fill="#1d4ed8" opacity="0.85" rx="2"><title>' + label + '</title></rect>';
  }).join('');
  return '<svg viewBox="0 0 600 120" class="w-full" style="min-width:300px;height:120px" aria-label="' + aria + '">' + rects + '</svg>';
};
```

- [ ] **Step 2: Load the new file in `analytics.html` and delegate to it**

In `templates/courses/analytics.html`, add this line immediately before the existing
`<script>` tag that defines `courseAnalytics()` (the file's only `<script>` tag,
currently at line 288):

```django
<script src="/static/js/dashboard/activity_chart.js?v=1"></script>
```

Then replace the existing `chartBars()` and `chartSvg()` methods (the full block from
`chartBars() {` through the closing `},` of `chartSvg()`) with a single method:

```javascript
    chartSvg() {
      return window.buildActivityChartSvg(this.data && this.data.activity, this.i18n);
    },
```

(Delete `chartBars()` entirely — nothing else in this file calls it.)

- [ ] **Step 3: Verify manually — before/after comparison**

Start the dev server. Load `/courses/<any-published-course-slug>/analytics/` as its
instructor (or an admin) BEFORE this change (check out the previous commit briefly if
needed, or trust Step 1-2's transcription accuracy against the exact block quoted
above) — the "30-day lesson completion trend" chart should render identically after
this change: same bar heights, same tooltips on hover, no console errors. There is no
automated test for this chart (confirmed: no test file exercises
`templates/courses/analytics.html`'s JS) — this manual check is the verification.

- [ ] **Step 4: Run the existing test suite to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_analytics.py -v`
Expected: all PASS (this task changes no Python/API behavior, only where JS lives)

- [ ] **Step 5: Commit**

```bash
git add static/js/dashboard/activity_chart.js templates/courses/analytics.html
git commit -m "refactor(analytics): extract the activity chart SVG builder into a shared static JS file"
```

---

### Task 3: Cross-course 30-day activity trend chart on `/teach/`

**Files:**
- Modify: `apps/courses/views.py:398-420` (`CourseViewSet.teaching_summary` imports and
  body) and the `return Response({...})` block
- Modify: `templates/teach/index.html` (i18n block, script tags, component, new
  template section)
- Test: `tests/test_teach_summary.py`

**Interfaces:**
- Consumes: `window.buildActivityChartSvg(activity, i18n)` from Task 2.
- Produces: `teaching_summary`'s response body gains a top-level `activity` key
  (sibling to `cards`, `grading_queue`, etc. — NOT inside `cards`), shape
  `[{date: 'YYYY-MM-DD', completions: number}]`.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_teach_summary.py`:

```python
def test_summary_activity_trend_spans_all_courses(teacher):
    from apps.lessons.models import Lesson
    from apps.modules.models import Module
    from apps.progress.models import LessonProgress

    course_a = Course.objects.create(title='TA', slug='trend-course-a', description='d',
                                     instructor=teacher, status='published', level='beginner')
    course_b = Course.objects.create(title='TB', slug='trend-course-b', description='d',
                                     instructor=teacher, status='published', level='beginner')
    mod_a = Module.objects.create(course=course_a, title='M', order=1)
    mod_b = Module.objects.create(course=course_b, title='M', order=1)
    lesson_a = Lesson.objects.create(module=mod_a, title='LA', content_type='text', order=1)
    lesson_b = Lesson.objects.create(module=mod_b, title='LB', content_type='text', order=1)
    s1 = User.objects.create_user(email='trend-s1@passmark.online', password='pw12345!', role='student')
    s2 = User.objects.create_user(email='trend-s2@passmark.online', password='pw12345!', role='student')
    today = timezone.now()
    LessonProgress.objects.create(student=s1, lesson=lesson_a, is_completed=True, completed_at=today)
    LessonProgress.objects.create(student=s2, lesson=lesson_b, is_completed=True, completed_at=today)

    res = client_for(teacher).get('/api/v1/courses/teaching_summary/')
    assert res.status_code == 200
    today_key = today.date().isoformat()
    today_row = next((r for r in res.data['activity'] if r['date'] == today_key), None)
    assert today_row is not None
    assert today_row['completions'] == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_teach_summary.py::test_summary_activity_trend_spans_all_courses -v`
Expected: FAIL with `KeyError: 'activity'`

- [ ] **Step 3: Implement the backend aggregate**

In `apps/courses/views.py`, add two imports at the top of `teaching_summary` (alongside
the existing `from apps.assignments.models import AssignmentSubmission` /
`from apps.quizzes.models import QuizAttempt` / `from apps.lessons.models import
LessonDiscussion` / `from apps.livestreams.models import LiveStream` /
`from apps.schedule.models import CalendarEvent` lines already there):

```python
        from apps.progress.models import LessonProgress
        from django.db.models.functions import TruncDate
```

Then, right after the `quiz_pass_rate`/`assignment_pass_rate` block from Task 1 and
before the `return Response({` line, add:

```python
        completion_trend = [
            {'date': str(row['day']), 'completions': row['n']}
            for row in (
                LessonProgress.objects.filter(
                    lesson__module__course_id__in=course_ids, is_completed=True,
                    completed_at__gte=now - timedelta(days=30))
                .values(day=TruncDate('completed_at'))
                .annotate(n=Count('id'))
                .order_by('day')
            )
        ]
```

(Named `completion_trend` locally, not `activity` — the method already has a local
variable called `activity` for the unrelated recent-activity feed a few lines above;
using the same name here would shadow it. The **response key** is `activity`,
matching `build_course_analytics`'s own naming for the identical concept — only the
local Python variable name differs to avoid the collision.)

Add the response key inside `return Response({...})`, as a sibling to `'cards'`,
`'grading_queue'`, etc. (not inside `cards`):

```python
            'activity': completion_trend,
```

- [ ] **Step 4: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_teach_summary.py -v`
Expected: all tests in the file PASS

- [ ] **Step 5: Wire up the frontend**

In `templates/teach/index.html`, add 3 new `{% trans ... as %}` lines right after the
existing `{% trans "assignment" as t_kind_assignment %}` line (before the
`{% i18n_script %}` call):

```django
{% trans "Activity chart" as t_chart_aria %}
{% trans "{n} completion" as t_completion_one %}
{% trans "{n} completions" as t_completion_many %}
```

Extend the existing `{% i18n_script "teach-i18n" ... %}` call (currently ends with
`kindQuiz=t_kind_quiz kindAssignment=t_kind_assignment %}`) by adding 3 more kwargs
right before the closing `%}`:

```
chartAria=t_chart_aria completionOne=t_completion_one completionMany=t_completion_many
```

Add the shared chart script tag right before the file's existing `<script>` tag that
defines `teachDash()` (the tag currently at line 190):

```django
<script src="/static/js/dashboard/activity_chart.js?v=1"></script>
```

Inside the `teachDash()` component, add a new data property alongside the existing
`cards: {}, courses: [], queue: [], activity: [], upcoming: [],` line — do **not**
modify that line itself, add a new one right after it:

```javascript
      completionTrend: [],
```

In `loadSummary()`, right after the existing `this.upcoming = d.upcoming || [];` line,
add:

```javascript
            this.completionTrend = d.activity || [];
```

Add a `chartSvg()` method to the component (anywhere among the other methods, e.g.
right after `loadCourses()`):

```javascript
      chartSvg() {
        return window.buildActivityChartSvg(this.completionTrend, I);
      },
```

Add a new section to the template, placed after the closing `</div>` of the
summary-cards grid and before the `<div class="grid lg:grid-cols-3 gap-6">` that starts
the "left 2/3" area:

```django
  <div class="bg-surface border border-border rounded-2xl p-5 mb-6">
    <h2 class="font-display font-semibold text-sm mb-4">{% trans "30-day activity trend" %}</h2>
    <div class="overflow-x-auto" x-html="chartSvg()"></div>
  </div>
```

- [ ] **Step 6: Verify manually**

Start the dev server, log in as a teacher with data across 2+ courses, load `/teach/`,
confirm the new "30-day activity trend" chart renders below the summary cards with
bars reflecting completions across all your courses (not just one), and confirm no
console errors.

- [ ] **Step 7: Commit**

```bash
git add apps/courses/views.py templates/teach/index.html tests/test_teach_summary.py
git commit -m "feat(teach): add cross-course 30-day activity trend chart to the instructor dashboard"
```

---

### Task 4: Per-course comparison table

**Files:**
- Modify: `apps/courses/views.py:398-420` (`CourseViewSet.teaching_summary`)
- Modify: `templates/teach/index.html` (component + new template section)
- Test: `tests/test_teach_summary.py`

**Interfaces:**
- Produces: `teaching_summary`'s response body gains a top-level `course_breakdown` key
  (sibling to `cards`, `activity`, etc.), a list of
  `{slug, title, status, enrolled_active, avg_completion_pct, at_risk, quiz_pass_rate}`
  dicts, one per course in `my_courses`.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_teach_summary.py`:

```python
def test_summary_course_breakdown_one_row_per_course(teacher):
    from apps.quizzes.models import Quiz, QuizAttempt

    course_a = Course.objects.create(title='Breakdown A', slug='breakdown-course-a',
                                     description='d', instructor=teacher,
                                     status='published', level='beginner')
    course_b = Course.objects.create(title='Breakdown B', slug='breakdown-course-b',
                                     description='d', instructor=teacher,
                                     status='published', level='beginner')
    s1 = User.objects.create_user(email='bd-s1@passmark.online', password='pw12345!', role='student')
    s2 = User.objects.create_user(email='bd-s2@passmark.online', password='pw12345!', role='student')
    s3 = User.objects.create_user(email='bd-s3@passmark.online', password='pw12345!', role='student')
    Enrollment.objects.create(course=course_a, student=s1, status='active', progress_percentage=10)
    Enrollment.objects.create(course=course_a, student=s2, status='active', progress_percentage=90)
    Enrollment.objects.create(course=course_b, student=s3, status='active', progress_percentage=50)

    quiz_a = Quiz.objects.create(course=course_a, title='QA', quiz_type='practice')
    QuizAttempt.objects.create(quiz=quiz_a, student=s1, status='completed',
                               attempt_number=1, is_passed=True)
    QuizAttempt.objects.create(quiz=quiz_a, student=s2, status='completed',
                               attempt_number=1, is_passed=False)

    res = client_for(teacher).get('/api/v1/courses/teaching_summary/')
    assert res.status_code == 200
    rows = {r['slug']: r for r in res.data['course_breakdown']}
    assert set(rows.keys()) == {'breakdown-course-a', 'breakdown-course-b'}
    assert rows['breakdown-course-a']['enrolled_active'] == 2
    assert rows['breakdown-course-a']['avg_completion_pct'] == 50.0
    assert rows['breakdown-course-a']['quiz_pass_rate'] == 50.0
    assert rows['breakdown-course-b']['enrolled_active'] == 1
    assert rows['breakdown-course-b']['quiz_pass_rate'] == 0.0


def test_summary_course_breakdown_excludes_other_teachers_courses(teacher):
    other = User.objects.create_user(email='bd-other@passmark.online', password='pw12345!', role='teacher')
    Course.objects.create(title='Not Mine', slug='breakdown-not-mine', description='d',
                          instructor=other, status='published', level='beginner')
    res = client_for(teacher).get('/api/v1/courses/teaching_summary/')
    assert res.status_code == 200
    assert res.data['course_breakdown'] == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_teach_summary.py::test_summary_course_breakdown_one_row_per_course tests/test_teach_summary.py::test_summary_course_breakdown_excludes_other_teachers_courses -v`
Expected: both FAIL with `KeyError: 'course_breakdown'`

- [ ] **Step 3: Implement**

In `apps/courses/views.py`, inside `teaching_summary`, right after the
`completion_trend` block from Task 3 and before `return Response({`, add:

```python
        at_risk_by_course = dict(
            risk_qs.values('course_id').annotate(n=Count('id')).values_list('course_id', 'n')
        )
        quiz_by_course = {
            row['quiz__course_id']: row
            for row in QuizAttempt.objects.filter(quiz__course_id__in=course_ids)
                .values('quiz__course_id')
                .annotate(total=Count('id'), passed=Count('id', filter=Q(is_passed=True)))
        }

        course_breakdown = []
        for c in my_courses.annotate(
            enrolled_active=Count('enrollments', filter=Q(enrollments__status='active'), distinct=True),
            avg_completion=Avg('enrollments__progress_percentage', filter=~Q(enrollments__status='dropped')),
        ).order_by('title'):
            qstats = quiz_by_course.get(c.id, {'total': 0, 'passed': 0})
            course_breakdown.append({
                'slug': c.slug,
                'title': c.title,
                'status': c.status,
                'enrolled_active': c.enrolled_active,
                'avg_completion_pct': round(float(c.avg_completion), 1) if c.avg_completion is not None else 0.0,
                'at_risk': at_risk_by_course.get(c.id, 0),
                'quiz_pass_rate': round(qstats['passed'] / qstats['total'] * 100, 1) if qstats['total'] else 0.0,
            })
```

(`risk_qs` is the existing queryset already computed earlier in this method for the
`at_risk_students` list — reused directly, not recomputed.)

Add the response key inside `return Response({...})`, as a sibling to `'cards'`,
`'activity'`, etc.:

```python
            'course_breakdown': course_breakdown,
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_teach_summary.py -v`
Expected: all tests in the file PASS

- [ ] **Step 5: Wire up the frontend**

In `templates/teach/index.html`'s `teachDash()` component, add a new data property
alongside `completionTrend: []` (added in Task 3):

```javascript
      courseBreakdown: [],
```

In `loadSummary()`, right after the `this.completionTrend = d.activity || [];` line
added in Task 3, add:

```javascript
            this.courseBreakdown = d.course_breakdown || [];
```

Add a new template section right after the activity-trend chart section added in
Task 3:

```django
  <div class="bg-surface border border-border rounded-2xl overflow-hidden mb-6">
    <div class="px-5 py-4 border-b border-border">
      <h2 class="font-display font-semibold text-sm">{% trans "My courses at a glance" %}</h2>
    </div>
    <div class="overflow-x-auto">
      <table class="smart-table al-table-cards text-sm w-full">
        <thead>
          <tr class="text-[11px] font-mono text-muted uppercase tracking-wide">
            <th class="text-start py-2 px-3">{% trans "Course" %}</th>
            <th class="text-end py-2 px-3">{% trans "Students" %}</th>
            <th class="text-end py-2 px-3">{% trans "Completion %" %}</th>
            <th class="text-end py-2 px-3">{% trans "At risk" %}</th>
            <th class="text-end py-2 px-3">{% trans "Quiz pass rate" %}</th>
          </tr>
        </thead>
        <tbody>
          <template x-for="row in courseBreakdown" :key="row.slug">
            <tr class="border-t border-border">
              <td class="py-2 px-3">
                <a :href="'/courses/' + row.slug + '/analytics/'" class="text-sky hover:underline" x-text="row.title"></a>
              </td>
              <td class="text-end py-2 px-3" x-text="row.enrolled_active"></td>
              <td class="text-end py-2 px-3"><span x-text="row.avg_completion_pct"></span>%</td>
              <td class="text-end py-2 px-3" :class="row.at_risk > 0 ? 'text-amber' : 'text-muted'" x-text="row.at_risk"></td>
              <td class="text-end py-2 px-3"><span x-text="row.quiz_pass_rate"></span>%</td>
            </tr>
          </template>
        </tbody>
      </table>
      <p x-show="!courseBreakdown.length" class="text-center text-sm text-muted py-8">{% trans "No courses yet." %}</p>
    </div>
  </div>
```

- [ ] **Step 6: Verify manually**

Start the dev server, log in as a teacher with 2+ courses with different
enrollment/completion/quiz profiles, load `/teach/`, confirm the "My courses at a
glance" table shows one row per course with the right numbers, confirm each course
title links to its own `/courses/<slug>/analytics/` page, and confirm no console
errors.

- [ ] **Step 7: Commit**

```bash
git add apps/courses/views.py templates/teach/index.html tests/test_teach_summary.py
git commit -m "feat(teach): add per-course comparison table to the instructor dashboard"
```

---

## Final step: whole-branch review

After Task 4, use `superpowers:subagent-driven-development`'s final-review stage (most
capable available model) before `superpowers:finishing-a-development-branch`. Given
this plan's history of naming collisions being the exact kind of thing per-task review
can miss (the `activity` vs `completionTrend` naming split spans Tasks 3-4), pay
particular attention to: does every reference to the trend data on the frontend
consistently use `completionTrend`, never `activity`; does `course_breakdown`'s
`quiz_by_course` grouped-query approach actually avoid the N+1 pattern the spec
explicitly ruled out; and does Task 2's refactor leave `templates/courses/analytics.html`
byte-identical in rendered output to before (not just "looks right").
