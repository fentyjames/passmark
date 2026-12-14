# Teach Dashboard KPI Rollup — Design

## 1. Goal

Complete the cross-course KPI rollup on the `/teach/` instructor dashboard, continuing
from the already-merged `avg_completion_pct` addition. Three items, all extending the
existing `CourseViewSet.teaching_summary` endpoint and `templates/teach/index.html`:

1. Quiz/assignment pass-rate rollup.
2. Cross-course 30-day activity trend chart.
3. Per-course comparison table.

## 2. Scope

**In scope:** the three items above, `apps/courses/views.py::CourseViewSet.teaching_summary`,
`templates/teach/index.html`, a new shared JS module for the activity chart, and
`templates/courses/analytics.html`'s refactor to use that shared module instead of its
own inline copy.

**Out of scope:** any change to `build_course_analytics()`'s own output shape or the
per-course analytics page's layout (only its chart-rendering *code* moves to a shared
file — the page's behavior is unchanged). No new models, no new endpoints, no new JS
charting library. No change to `AssignmentSubmission`/`QuizAttempt`'s existing
`is_passed` semantics.

## 3. Global Constraints

- No JS charting library — the existing hand-rolled SVG bar-chart approach
  (`chartBars()`/`chartSvg()`) is the only rendering method, shared not duplicated.
- No per-course loop calling `build_course_analytics()` for the new aggregates — every
  new number is computed with a query grouped across all the teacher's `course_ids` at
  once (a handful of queries total, not one set of queries per course).
- `admin` sees all courses in `teaching_summary` already (existing behavior,
  unchanged) — the new aggregates must respect the same `my_courses` queryset already
  computed at the top of the method.
- New/changed strings wrapped in `{% trans %}` / template JS `gettext()` per the
  project's i18n convention; catalogs are NOT regenerated for this change (2-3 new
  strings, same accepted-gap precedent used earlier in this session for
  `bootstrap_translations`'s documented multi-hour-retranslation risk).

## 4. Approach

### 4.1 Quiz/assignment pass-rate rollup

Both `QuizAttempt` and `AssignmentSubmission` already have a real, stored `is_passed`
boolean field (`QuizAttempt.is_passed`, set on `calculate_score()`;
`AssignmentSubmission.is_passed`, set on `calculate_grade()` as
`percentage >= assignment.passing_score`) — no new "what counts as a pass" definition
needed, this reuses exactly what each model already tracks.

Added to `teaching_summary`, right after the existing `avg_completion` computation:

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

Both values added to the existing `cards` dict as `quiz_pass_rate` and
`assignment_pass_rate`. `QuizAttempt` is already imported in `teaching_summary`;
`AssignmentSubmission` is already imported too — no new imports.

Two new cards on `templates/teach/index.html`, matching the existing card markup
exactly (see the `avg_completion_pct` card already there for the pattern):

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

The summary-card grid (`grid-cols-2 lg:grid-cols-5`, 5 cards today after the
`avg_completion_pct` merge) grows to 7 cards. At `lg:grid-cols-5` that wraps to a second
row of 2 — acceptable, matches the existing grid's own wrapping behavior; no layout
rework needed.

### 4.2 Cross-course 30-day activity trend chart

**Shared JS extraction first.** `templates/courses/analytics.html` has `chartBars()`
(lines ~319-340) and `chartSvg()` (lines ~346-358) as methods on its Alpine component,
both operating purely on `this.data.activity` (an array of `{date, completions}`) and
`this.i18n` (translated label strings) with no other component state. Extract both into
a new file `static/js/dashboard/activity_chart.js`:

```javascript
/* Shared 30-day activity bar chart, used by /teach/ and /courses/<slug>/analytics/.
   Pure function: takes the activity array + i18n strings, returns an SVG string. */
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

`templates/courses/analytics.html`'s component replaces its own `chartBars()`/`chartSvg()`
methods with a single delegating call:

```javascript
chartSvg() {
  return window.buildActivityChartSvg(this.data && this.data.activity, this.i18n);
},
```

(`chartBars()` is deleted entirely — nothing else in that file calls it.) Load the new
file via a `<script src="{% static 'js/dashboard/activity_chart.js' %}"></script>` tag
in both `templates/courses/analytics.html` and `templates/teach/index.html`, placed
before each page's own inline `<script>` (matching this project's existing
static-JS-before-inline-component convention — see `base.html`'s own script ordering
rules).

**Backend.** `teaching_summary` gains an `activity` field in the exact same shape
`build_course_analytics` already produces, just widened to all the teacher's courses:

```python
from apps.progress.models import LessonProgress
from django.db.models.functions import TruncDate

activity = [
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

Added to the response body's top level (sibling to `cards`, `grading_queue`, etc.), not
inside `cards`. Matches `build_course_analytics`'s own naming for the identical concept
(its response also has a top-level `activity` key with this exact shape).

**Naming collision to avoid.** `teachDash()` (the Alpine component in
`templates/teach/index.html`) **already has** a data property called `activity`, bound
to the *existing, unrelated* `recent_activity` feed (`this.activity = d.recent_activity`
in `loadSummary()` — enrollments/submissions/discussions, not completion counts). Do
**not** reuse that property name for the new trend data. Add a new property
`completionTrend: []`, set it from `d.activity` (the new backend key) in the same
`loadSummary()` method, and reference `this.completionTrend` (not `this.activity`)
everywhere the new chart is rendered. The backend JSON key (`activity`) and the
frontend property that reads it (`completionTrend`) are intentionally named
differently — this is the one place in this spec where they don't match, and it's
because the frontend name was already taken.

**Frontend.** `templates/teach/index.html` gains a new section (placed after the
summary-cards grid, before the existing "left 2/3" grading/courses area). Matching
`analytics.html`'s own established pattern exactly (a method called directly from the
template, re-evaluated on each Alpine tick, not a stored/cached property), add a
`chartSvg()` method to `teachDash()`:
```javascript
chartSvg() {
  return window.buildActivityChartSvg(this.completionTrend, I);
},
```
(`I` is the same `window.TEACH_I18N || {}` constant already captured at the top of
`teachDash()` — reused, not re-fetched.) Rendered with `<div x-html="chartSvg()"></div>`,
identical to how `analytics.html` invokes its own `chartSvg()`.

**i18n wiring for the chart strings.** `analytics.html` defines its chart's 3 translated
strings right before its own `{% i18n_script %}` call:
```django
{% trans "Activity chart" as t_chart_aria %}
{% trans "{n} completion" as t_completion_one %}
{% trans "{n} completions" as t_completion_many %}
```
and passes them as `chartAria=t_chart_aria completionOne=t_completion_one
completionMany=t_completion_many` — matching keys `buildActivityChartSvg` reads
(`i18n.chartAria`, `i18n.completionOne`, `i18n.completionMany`). `teach/index.html`
already has its own `{% i18n_script "teach-i18n" ... %}` call (line 24) with a different
set of keys for its existing strings — add the same 3 `{% trans ... as %}` lines near
the top of the file and extend that existing `{% i18n_script %}` call with the same 3
`chartAria=/completionOne=/completionMany=` kwargs, so `buildActivityChartSvg` gets
identical keys from whichever page calls it.

### 4.3 Per-course comparison table

`teaching_summary` gains `course_breakdown`: one row per course the teacher instructs
(or, for admins, per course in `my_courses` — same queryset already used for everything
else in this method), each column from its own grouped-by-course query — never a loop
calling `build_course_analytics()`:

```python
at_risk_by_course = dict(
    enrollments.filter(
        status='active', progress_percentage__lt=30, enrolled_at__lte=risk_cut,
    ).values('course_id').annotate(n=Count('id')).values_list('course_id', 'n')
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

`risk_cut` is the same variable `teaching_summary` already computes for the existing
`at_risk_students` list — reused, not recomputed. Added to the response body's top
level, sibling to `activity`.

**Frontend.** New table section in `templates/teach/index.html`, below the activity
chart, following `analytics.html`'s existing `smart-table al-table-cards` markup and
`bg-surface border border-border rounded-2xl overflow-hidden` card wrapper:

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
        <template x-for="row in (summary.course_breakdown || [])" :key="row.slug">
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
  </div>
</div>
```

An empty state (`x-show="!summary.course_breakdown || !summary.course_breakdown.length"`)
follows the existing dashboard's empty-state pattern used elsewhere on the same page.

## 5. Testing

`pytest -q` (or `-k teach_summary`) must stay green. New tests in
`tests/test_teach_summary.py`, following that file's existing plain-fixture style:
- `test_summary_quiz_and_assignment_pass_rates` — 2 courses, a mix of passed/failed
  quiz attempts and graded/ungraded assignment submissions, asserts both rollup numbers.
- `test_summary_activity_trend_spans_all_courses` — completions in two different courses
  on the same day, asserts one merged `{date, completions}` entry with the summed count.
- `test_summary_course_breakdown_one_row_per_course` — 2 courses with different
  enrollment/completion/at-risk/pass-rate profiles, asserts `course_breakdown` has one
  row per course with the right numbers and no cross-contamination between courses.
- `test_summary_course_breakdown_excludes_other_teachers_courses` — mirrors the existing
  `test_summary_excludes_other_teachers_data` test's shape for the new field.

No dedicated JS test exists for `chartBars()`/`chartSvg()` today (verified: neither
`tests/test_pages.py` nor any other suite exercises `templates/courses/analytics.html`'s
JS) — the extraction is manually verified by loading both pages in a browser and
confirming the chart still renders identically on `/courses/<slug>/analytics/` before
and after, per this project's "start the dev server and use the feature in a browser"
convention for frontend changes.

## 6. Rollout note

No migrations (no new fields on any model — `is_passed` already exists on both
`QuizAttempt` and `AssignmentSubmission`). No new JS dependency. `npm run build:css` is
NOT needed unless a genuinely new Tailwind utility class is introduced by the new
markup above (check against `tailwind.config.js`'s existing safelist before assuming;
all classes used above — `smart-table`, `al-table-cards`, `text-sky`, `text-amber`,
`card-hover`, `bg-surface`, etc. — already appear elsewhere in this codebase, so no
rebuild is expected to be needed).

## 7. Open items

None. This closes the KPI-rollup backlog from the prior brainstorming session in full —
all 3 originally-deferred items (pass-rate rollup, trend chart, comparison table).
