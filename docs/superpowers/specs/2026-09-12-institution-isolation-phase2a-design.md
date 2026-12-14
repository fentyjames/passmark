# Institution Data Isolation — Phase 2a (mechanical fixes) — Design

**Status:** approved (brainstorm 2026-09-12)
**Base:** `main` @ `dea27c9` (post Phase 1 merge)
**Branch:** `feat/institution-data-isolation-phase2a`
**Integration target:** `main`
**Parent request:** Phase 1's audit (`docs/institution_isolation_audit.md`) found 9 apps with real,
pre-existing organization-isolation gaps, documented but explicitly not fixed under Phase 1's scope.
This spec covers the subset that fixes cleanly with Phase 1's existing mechanism; the remainder
(items needing a bespoke access-control redesign, not just a scope filter) is Phase 2b, a separate
future spec.

---

## 1. Goal

Close the 7 of 9 audited apps whose isolation gap is the same shape Phase 1 already solved: a
`get_queryset()` (or, for `schedule`, several inline queries) with no organization scoping at all,
fixable by applying the existing `scope_to_organization` helper. Plus one directly-adjacent bug
(`attendance.records`'s complete lack of any manager check) found while reading the same file this
pass already touches.

## 2. Scope

**In — Group A from the brainstorm, all fixed the same way:**

- `apps/schedule` — `CalendarEventViewSet.get_queryset` + the shared `_collect_feed()` helper
  (used by both the `feed` action and the standalone `ical_feed` view).
- `apps/attendance` — `AttendanceSessionViewSet.get_queryset`, plus adding the existing
  `_is_manager` check (already used by `mark`/`toggle`) to the currently-unchecked `records` action.
- `apps/polls` — `PollViewSet.get_queryset`.
- `apps/assignments` — `AssignmentViewSet.get_queryset` (its sibling
  `AssignmentSubmissionViewSet` is already correctly scoped and is not touched).
- `apps/quizzes` — `QuizViewSet.get_queryset` only (its sibling `QuizAttemptViewSet` is already
  correct and is not touched; `QuestionViewSet`'s answer-leak is Group B — different fix shape).
- `apps/modules` — `ModuleViewSet.get_queryset`, switched to a new shared helper (see §5) that also
  restores the missing `status='published'` filter the audit separately noted in the same method.
- `apps/lessons` — `LessonViewSet.get_queryset` only (the nested `/courses/<slug>/modules/<id>/
  lessons/` route). `FlatLessonViewSet` and `LessonDiscussionViewSet` are Group B.

**Out (explicitly deferred to a future Phase 2b spec, not this one):**

- `apps/lessons.FlatLessonViewSet` — a flat `/api/v1/lessons/<pk>/` route with no course context in
  the URL at all; needs its own enrollment/ownership check, not a queryset filter.
- `apps/lessons.LessonDiscussionViewSet` — same shape, needs a lesson-ownership check.
- `apps/quizzes.QuestionViewSet` — needs to check the *parent quiz's* publish/organization state
  via its `quiz_id` kwarg, a different fix shape than a plain queryset filter.
- `apps/gamification.leaderboard` — its `is_staff` check is role-only, not "does this teacher
  actually teach *this* course."
- `apps/attendance._is_manager` — **newly found while writing this spec, not in the original
  Phase 1 audit**: the same role-only-not-course-specific shape as `gamification.leaderboard`
  (checks `role in {'teacher','admin','superadmin'}`, never whether this teacher instructs the
  session's course). Used by `mark`/`toggle`, and now also by `records` (§4). Reusing it as-is in
  this pass, not redesigning it — added to the Group B list alongside `gamification.leaderboard`
  since they're the same bug shape and should get one consistent fix, not two independent ones.
- `apps/labs.NotebookCommentViewSet` — only re-checks notebook visibility on `list`; other actions
  fall through to an unfiltered queryset.

## 3. Global constraints

- Reuses `apps/accounts/org_scoping.py::scope_to_organization` exactly as Phase 1 built it — no
  changes to that file.
- Every fixed `get_queryset()` keeps `admin`/`superadmin` platform-wide, unchanged — same pattern
  as Phase 1 (`if not (user.is_authenticated and user.has_role_or_above('admin')): queryset =
  scope_to_organization(...)`).
- Must work identically on SQLite (dev/CI) and Postgres — no new mechanism, so this is inherited
  for free from Phase 1's own constraint.
- No privileged field is ever accepted from a request body (unaffected — no serializer changes in
  this spec).
- `pytest -q` stays green; `manage.py makemigrations --check --dry-run` stays clean (no model
  changes in this spec — every fix here is a `get_queryset`/view-function change only).
- New tests live in a new file, `tests/test_institution_isolation_phase2.py` — Phase 1's
  `tests/test_institution_isolation.py` (Course/Certificate) is not touched or grown further here.

## 4. Per-app fixes

**`apps/schedule/views.py`:**
- `CalendarEventViewSet.get_queryset` (currently `views.py:75-80`): add the same admin-bypass +
  `scope_to_organization(qs, user, org_field='course__organization')` pattern Phase 1 used for
  `CourseViewSet`/`CertificateViewSet`. A `CalendarEvent` with `course=None` (a platform-wide
  event) stays visible to everyone — same "NULL = global" rule as everywhere else in this project.
- `_collect_feed(start=None, end=None, course=None)` (currently `views.py:16-68`) gains a `user`
  parameter: `_collect_feed(user, start=None, end=None, course=None)`. Its three inline queries
  (`CalendarEvent.objects.all()`, `Meeting.objects.filter(...)`, `Assignment.objects.all()`) each
  get the same org-scoping applied (admin bypass, then `scope_to_organization` with
  `org_field='course__organization'` for all three, since `CalendarEvent`/`Meeting`/`Assignment`
  all reach `Course` via their own `course` field).
- `feed` action (`views.py:85-91`) and `ical_feed` view (`views.py:102-131`) both pass
  `request.user` into their `_collect_feed(...)` call.

**`apps/attendance/views.py`:**
- `AttendanceSessionViewSet.get_queryset` (currently `views.py:27-32`): same admin-bypass +
  `scope_to_organization(qs, user, org_field='course__organization')` pattern.
- `records` (currently `views.py:84-88`, `session = self.get_object(); qs = session.records
  .select_related('student'); return Response(...)` with no check at all): add `if not
  _is_manager(session, request.user): return Response({'error': 'Only the session owner or staff
  can view attendance records.'}, status=403)` before building the response — reusing the existing
  `_is_manager` function (`views.py:16-20`) exactly as `mark`/`toggle` already do, no changes to
  that function itself.

**`apps/polls/views.py`:**
- `PollViewSet.get_queryset` (currently `views.py:15-20`): same pattern,
  `org_field='course__organization'`.

**`apps/assignments/views.py`:**
- `AssignmentViewSet.get_queryset` (currently `views.py:39-44`): same pattern,
  `org_field='course__organization'`.

**`apps/quizzes/views.py`:**
- `QuizViewSet.get_queryset` (currently `views.py:48-53`): same pattern,
  `org_field='course__organization'`.

**`apps/modules/views.py` and `apps/lessons/views.py`:** both currently resolve a client-supplied
`course_slug` via a raw `get_object_or_404(Course, slug=course_slug)`
(`apps/modules/views.py:35`, `apps/lessons/views.py:50`), bypassing scoping entirely. Rather than
duplicating "scope then 404" in two files, add one shared helper (§5) both call.
- `apps/modules/views.py:33-36` (`ModuleViewSet.get_queryset`): swap the raw lookup for the shared
  helper, and add the `status='published'` filter for non-teachers that Phase 1's audit separately
  noted was missing here (matching `CourseViewSet`'s own "drafts only to instructors/admins" rule
  — `apps/courses/views.py:98-100` is the precedent to mirror).
- `apps/lessons/views.py:47-56` (`LessonViewSet.get_queryset`): swap the raw `Course` lookup for
  the shared helper; the existing `Module`/`Lesson`/`is_published` logic below it is unchanged.
- Neither app's `perform_create` needs this fix — both already call `check_course_manager(user,
  course)` (`apps/modules/views.py:17-20`) immediately after their own raw lookup, which already
  restricts course *creation* under a course to that course's own instructor (or admin) —
  independent of organization, so a cross-org teacher is already blocked there by ownership, not
  by scoping. Confirmed by reading both `perform_create` methods during spec-writing.

## 5. Shared helper: `apps/courses/org_scoping.py`

New file, mirroring `apps/accounts/org_scoping.py`'s naming but Course-specific (both `modules`
and `lessons` already import `Course` from `apps.courses.models`, so this keeps the dependency
direction consistent):

```python
from django.shortcuts import get_object_or_404

from apps.accounts.org_scoping import scope_to_organization
from .models import Course


def get_scoped_course_or_404(user, slug):
    """Look up a Course by slug, 404ing if it's outside `user`'s organization scope
    (admin/superadmin see every course; global courses are visible to everyone)."""
    qs = Course.objects.all()
    if not (user.is_authenticated and user.has_role_or_above('admin')):
        qs = scope_to_organization(qs, user)
    return get_object_or_404(qs, slug=slug)
```

`modules`/`lessons` import this instead of `get_object_or_404(Course, slug=...)` directly. The
exact literal code is finalized in the implementation plan.

## 6. Testing

New file `tests/test_institution_isolation_phase2.py`, reusing Phase 1's exact `two_orgs` fixture
shape (a fresh copy in this file, per the Global Constraints rule of not growing Phase 1's file
further — the two files intentionally do not share a fixture module in this pass; consolidating
them is a nice-to-have for a future cleanup, not blocking).

Per app (7 apps × the same 4 test shapes Phase 1 established):
- A private row belonging to Org B never appears in an Org A teacher/student's list response.
- Direct-by-ID/slug access to Org B's private row from an Org A user 404s.
- A global (`course__organization=None` via the course itself) row is visible to both orgs.
- `admin`/`superadmin` list/detail responses are unchanged.

Plus two app-specific tests:
- `attendance.records`: a non-manager, non-session-owner authenticated user gets 403.
- `schedule.ical_feed`: a cross-org event/meeting/assignment does not appear in the exported
  `.ics` text for a scoped user.

## 7. Rollout note (explicit behavior change, not a regression)

Same as Phase 1: nothing existing becomes newly invisible (global-by-default via `course=None`
staying universally visible), but any teacher/student currently relying on cross-organization
visibility in these 7 apps genuinely loses it — that is the fix this spec exists to make, called
out explicitly in the PR description, not treated as a risk to soften.

## 8. Open items carried to Phase 2b (not blocking this plan)

- `apps/lessons.FlatLessonViewSet`, `apps/lessons.LessonDiscussionViewSet`,
  `apps/quizzes.QuestionViewSet`, `apps/gamification.leaderboard`, and
  `apps/attendance._is_manager` (the last one newly found while writing this spec) — all need a
  bespoke access-control fix, not a queryset filter. `gamification.leaderboard` and
  `apps/attendance._is_manager` share the identical bug shape (role-only check, no
  course-instructor verification) and should get one consistent fix pattern when Phase 2b is
  scoped.
- Consolidating `tests/test_institution_isolation.py` and
  `tests/test_institution_isolation_phase2.py`'s duplicated `two_orgs` fixture into one shared
  module — a nice-to-have, not done here per §6.
