# Student Dashboard Foundation — Design

## 1. Goal

Redesign the student-facing `/dashboard/` body (`templates/dashboard/_dash_student.html`,
role-branched from `templates/dashboard/index.html`) into a real learning dashboard:
correct per-course progress, a working Begin/Resume/View action that routes to the
actual next lesson, a free/paid + access-status display, and a single efficient backend
endpoint replacing today's 6 parallel client fetches. This is Slice 1 of a 3-slice
initiative (Slice 2: Completed Courses + Certificates + Grades; Slice 3: Recommendations
+ Skills to grow next — each gets its own design/approval before being built).

## 2. Scope

**In scope:**
- `apps/courses/models.py::Enrollment.update_progress()` — fix the missing
  `is_active=True` filter.
- New nullable `Enrollment.access_expires_at` field + migration, and an `access_state`
  property.
- New `apps/courses/services.py::resolve_next_lesson()` helper.
- New `EnrollmentViewSet.student_summary` action (`GET /api/v1/enrollments/student_summary/`).
- `templates/dashboard/_dash_student.html` — course card rework, split into
  "Continue Learning" / "My Courses" sections, fix the dead `stats.hours` tile.
- `tests/test_dashboard_student.py` (new).

**Out of scope:**
- Completed Courses section, Certificates section, grade/pass display (Slice 2).
- Recommendations, Skills to grow next (Slice 3).
- Any real payment/billing implementation — `access_expires_at` is infrastructure for a
  future billing system; nothing in this slice ever sets it to a non-null value. The
  "Upgrade Now" button is a UI hook with no backend action behind it yet.
- `CourseProgressSummary`/`.recalculate()` — confirmed dead code (never called from
  application code); left untouched, not this slice's concern.
- Any other role's dashboard partial (`_dash_teacher.html`, `_dash_admin.html`, etc.).
- The "Your Progress" sidebar card, Quick Access, Notifications, Guardian requests,
  Flashcards-due banner, My Downloads — unrelated data, not part of the N+1 problem
  this slice fixes, left as separate calls exactly as they are today.

## 3. Global Constraints

- Every new query scoped to `request.user` — reuses `EnrollmentViewSet.get_queryset()`,
  unchanged.
- No N+1: the new endpoint uses one queryset with
  `select_related('course', 'course__category', 'course__instructor')` for the card
  list; per-enrollment next-lesson resolution is O(1) queries per enrollment (bounded by
  the small page of enrollments actually rendered), not a query per lesson.
- No new JS dependency, no new CDN. Follows the existing `@action(detail=False)` pattern
  already used by `CourseViewSet.teaching_summary` (`apps/courses/views.py:490`).
- New/changed user-facing strings wrapped in `{% trans %}` (template) / passed through
  the existing `dash-student-i18n` `{% i18n_script %}` block for JS-side strings.
- Existing `.al-btn`, `.al-card`-equivalent (`bg-surface border border-border
  rounded-2xl`) markup patterns reused, not reinvented.
- Migration must pass `manage.py makemigrations --check`.

## 4. Approach

### 4.1 Bug fix: `Enrollment.update_progress()`

`apps/courses/models.py:296-318`. Add `is_active=True` to both queries so the stored
`progress_percentage` agrees with `CourseProgressSummary.recalculate()`
(`apps/progress/models.py:96`) and certificate eligibility
(`apps/certificates/services.py:38`), which already filter it:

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
    ...
```

### 4.2 `Enrollment.access_expires_at` + `access_state`

New migration on `apps.courses`:

```python
access_expires_at = models.DateTimeField(null=True, blank=True)
```

Property on `Enrollment`:

```python
@property
def access_state(self):
    """'active' | 'expiring_soon' | 'expired'. Free courses and any course with
    no expiry set (the only case that exists until a billing system sets one)
    are always 'active'."""
    if not self.access_expires_at:
        return self.STATE_ACTIVE
    now = timezone.now()
    if self.access_expires_at < now:
        return self.STATE_EXPIRED
    if self.access_expires_at <= now + timedelta(days=7):
        return self.STATE_EXPIRING_SOON
    return self.STATE_ACTIVE
```

with `STATE_ACTIVE = 'active'`, `STATE_EXPIRING_SOON = 'expiring_soon'`,
`STATE_EXPIRED = 'expired'` class constants next to the existing `STATUS_*` constants.

### 4.3 `resolve_next_lesson()` service

New function in `apps/courses/services.py`:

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

`completed_ids` is evaluated once per call (not per lesson) via the `exclude()`
subquery — one query per enrollment card, not one per lesson.

### 4.4 `EnrollmentViewSet.student_summary`

New action on `apps/courses/views.py::EnrollmentViewSet`, same shape as
`CourseViewSet.teaching_summary`:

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
    # "My Courses"/"Continue Learning" only show courses the student can still act on —
    # a suspended/dropped enrollment isn't a course to resume, so it's excluded from the
    # card lists even though it still counts toward the "Enrolled" stat tile below
    # (unfiltered, matching that tile's existing pre-this-slice semantics).
    active = qs.filter(
        status__in=[Enrollment.STATUS_PENDING, Enrollment.STATUS_ACTIVE]
    ).order_by('-last_accessed_at', '-enrolled_at')
    completed_count = qs.filter(status=Enrollment.STATUS_COMPLETED).count()
    cert_count = request.user.certificates.count()
    total_seconds = LessonProgress.objects.filter(
        student=request.user
    ).aggregate(s=Sum('time_spent_seconds'))['s'] or 0

    def card(e):
        # `e` is always pending/active here (never completed — see the `active`
        # queryset above), so there's always a next lesson to resolve and the
        # action is always begin/resume, never view.
        next_lesson = resolve_next_lesson(request.user, e.course)
        started = LessonProgress.objects.filter(
            student=request.user, lesson__module__course=e.course
        ).exists()
        action = 'resume' if started else 'begin'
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
            'action': action, 'next_lesson': next_lesson,
        }

    # Build each card once — an enrollment with progress > 0 appears in both
    # lists below, and card() isn't free (resolve_next_lesson + a "started"
    # check), so computing it twice per such enrollment would double those
    # queries for no reason.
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

`_poster_thumb_url` is imported from `apps.courses.serializers` (already a
module-level function there, used by `EnrollmentSerializer` — reused, not duplicated).

**Fixes the dead `stats.hours` tile** (`_dash_student.html:124` reads `stats.hours`,
which `loadStats()` never set — confirmed via grep, no other assignment exists) as a
direct byproduct of rebuilding `stats` from scratch here.

### 4.5 Frontend: `_dash_student.html` + `studentDash()`

`studentDash()` (`templates/dashboard/index.html:135-234`) loses `loadEnrollments()`
and the enrollment/completed/certificate-count portion of `loadStats()`; gains one
`loadSummary()`:

```javascript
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
```

`init()` calls `loadSummary()` in place of `loadEnrollments()`/the enrollment half of
`loadStats()`; `loadNotifications()`, `loadProgress()`, `loadFcDue()`,
`loadGuardianRequests()` unchanged.

Card markup (`_dash_student.html:154-196`) becomes a Django include,
`templates/dashboard/_course_card.html`, parameterized by an Alpine `enrollment` var, so
"Continue Learning" and "My Courses" render the same card without duplicating markup:

```django
{# templates/dashboard/_course_card.html — expects `enrollment` in Alpine scope #}
<div class="card-hover bg-surface border border-border rounded-2xl p-4 group">
  <div class="flex gap-4">
    <img :src="enrollment.course_poster_thumbnail || '/static/img/course-poster-placeholder.svg'"
         :alt="(enrollment.course_title || i18n.course || 'Course') + (i18n.poster || ' poster')"
         loading="lazy" class="w-16 h-16 rounded-xl border border-border object-cover shrink-0"
         @error="$el.src='/static/img/course-poster-placeholder.svg'">
    <div class="flex-1 min-w-0">
      <div class="flex items-start justify-between gap-2 flex-wrap">
        <h3 class="font-semibold text-sm text-text truncate group-hover:text-sky transition-colors"
            x-text="enrollment.course_title || i18n.untitled || 'Untitled'"></h3>
        <span class="shrink-0 text-xs font-mono text-muted" x-text="(enrollment.progress_percentage || 0) + '%'"></span>
      </div>
      <div class="flex items-center gap-2 mt-1 flex-wrap">
        <span class="text-[11px] px-2 py-0.5 rounded-full border"
              :class="enrollment.is_free ? 'text-green border-green/30 bg-green/5' : 'text-amber border-amber/30 bg-amber/5'"
              x-text="enrollment.is_free ? i18n.free : (i18n.paid || 'Paid')"></span>
        <template x-if="enrollment.access_state === 'expiring_soon'">
          <span class="text-[11px] px-2 py-0.5 rounded-full border text-amber border-amber/30 bg-amber/5" x-text="i18n.expiring_soon"></span>
        </template>
      </div>
      <div class="h-1.5 rounded-full bg-border overflow-hidden mt-2">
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
      <p class="text-xs text-rose-500 font-medium" x-text="i18n.expired_msg"></p>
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
       x-text="enrollment.action === 'begin' ? i18n.begin : i18n.resume"></a>
  </div>
</div>
```

(new i18n keys `free`, `paid`, `expiring_soon`, `expired_msg`, `begin`, `resume`,
`next_label` added to the existing `dash-student-i18n` `{% i18n_script %}` call in
`_dash_student.html:1-9`.) `enrollment.access_state === 'active'` renders neither badge
— no visual noise for the (currently 100%-of-the-time) common case. Every card in this
slice is pending/active (never completed — see §4.4's `active` queryset), so the action
button is always Begin/Resume, never View; a `view` action/label is intentionally not
introduced here — it belongs to Slice 2's Completed Courses section instead.

"Continue Learning" section iterates `continueLearning`; a new "My Courses" section
below it iterates `myCourses`, both `{% include "dashboard/_course_card.html" %}` inside
their own `x-for`. Empty states: "No courses yet" (existing copy, shown when
`myCourses.length === 0`); Continue Learning shows nothing (no separate empty state) when
empty — it's a subset view, not the primary list.

## 5. Testing

New `tests/test_dashboard_student.py`, following `tests/test_courses.py`'s plain-fixture
style (no `conftest.py`/`factories.py` in this repo — build objects inline):

- `test_update_progress_excludes_inactive_lessons` — a course with 2 active + 1 inactive
  lesson, 2 completed; asserts `progress_percentage == 100.0`, not less (regression test
  for the §4.1 fix).
- `test_access_state_active_when_no_expiry` — free and paid enrollments with
  `access_expires_at=None` both return `'active'`.
- `test_access_state_expiring_soon_and_expired` — enrollments with
  `access_expires_at` 3 days out / 3 days past, assert `'expiring_soon'` / `'expired'`.
- `test_resolve_next_lesson_skips_completed_and_inactive` — 3 lessons across 2 modules,
  1 completed, 1 inactive; asserts the returned lesson is the correct third one.
- `test_resolve_next_lesson_returns_none_when_all_complete`.
- `test_student_summary_scoped_to_request_user` — two students, asserts each only sees
  their own enrollments/stats (security).
- `test_student_summary_action_labels` — one enrollment with zero `LessonProgress` rows
  (`begin`), one with some completed lessons (`resume`).
- `test_student_summary_excludes_completed_and_dropped_from_lists` — a completed
  enrollment and a dropped enrollment both count toward `stats.enrolled` but appear in
  neither `continue_learning` nor `my_courses`.
- `test_student_summary_stats_hours` — `LessonProgress.time_spent_seconds` summed and
  converted correctly (regression test for the dead-tile fix in §4.4).
- `test_student_summary_query_count` — `django.test.utils.CaptureQueriesContext` (or
  `assertNumQueries`) around the endpoint call with 5 enrollments, asserting the query
  count doesn't scale linearly with enrollment count (guards the N+1 requirement in §3).

`pytest -k dashboard_student` must pass; full `pytest -q` run before considering the
slice done, per this repo's testing convention.

## 6. Rollout note

One migration (`Enrollment.access_expires_at`) — commit it,
`manage.py makemigrations --check` must pass. No Tailwind utility classes introduced
beyond ones already used elsewhere in this codebase (`al-btn-sm`, `bg-rose-500/5`,
`border-rose-500/20`, `text-rose-500` — all already appear in other templates per the
existing danger/destructive-state convention) — verify against
`tailwind.config.js`/existing usage before assuming, per this repo's Tailwind workflow;
if any class is genuinely new, run `npm run build:css` + bump `?v=` in `base.html` and
`auth_base.html` + commit `tailwind.css` before calling the slice done.

## 7. Open items

None for this slice. Slice 2 (Completed Courses, Certificates, grade/pass display) and
Slice 3 (Recommendations, Skills to grow next) are separate, later design/approval
cycles.
