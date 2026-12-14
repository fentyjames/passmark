# Institution Isolation — Phase 1 Inheritance Audit (2026-09-11)

Investigated whether apps that scope by "my enrollment"/"my course" (rather than doing their
own platform-wide listing) already inherit correct organization isolation now that
`Course`/`Certificate` are scoped (Tasks 3-4 of
`docs/superpowers/plans/2026-09-11-institution-data-isolation.md`). Read-only investigation,
no code changes.

**Result:** 2 of 11 apps inherit correctly (`progress`, `chat`). 9 gaps found — `quizzes`,
`assignments`, `lessons`, `modules`, `schedule`, `attendance`, `polls`, `gamification`,
`labs` — listed below, carried to a future Phase 2 per the design spec (not fixed here).

Almost every gap traces back to the same root cause: a viewset that either (a) has no
course/enrollment scoping at all (only `is_published`/`is_active`, or nothing but
`IsAuthenticated`), or (b) resolves a client-supplied `course_slug`/`quiz_id`/`notebook`
identifier with a raw model query (`get_object_or_404(Course, slug=...)`,
`Course.objects.filter(slug=...)`, an unfiltered `qs` branch) instead of going through the
org-scoped `CourseViewSet.get_queryset()` / `scope_to_organization()` helper (see
`apps/accounts/org_scoping.py`) or an explicit per-object ownership check.

---

## apps/progress

**Relevant code:** `apps/progress/views.py:28-29` (`ProgressViewSet.get_queryset`) and
`apps/progress/views.py:187-188` (`CourseProgressSummaryViewSet.get_queryset`):

```python
def get_queryset(self):
    return LessonProgress.objects.filter(student=self.request.user)
```

```python
def get_queryset(self):
    return CourseProgressSummary.objects.filter(student=self.request.user)
```

**Reachability:** Yes. Every queryset in this app is filtered by `student=self.request.user`
(lines 29, 188) — always the caller's own rows, never a client-supplied course/lesson id used
for a read. `bulk_update` (lines 43-88) does `update_or_create(student=request.user,
lesson_id=lesson_id, ...)` for a client-supplied `lesson_id` with no enrollment check, but this
only ever writes a progress row *owned by the caller* under `student=request.user` — it
doesn't read or return any other organization's data. Not a Course/Enrollment-linked read leak
(worth a data-integrity look outside this audit's scope, but not an isolation gap).

**Verdict:** Inherits correct isolation from Course/Enrollment scoping.

---

## apps/quizzes

**Relevant code:** `apps/quizzes/views.py:48-53` (`QuizViewSet.get_queryset`),
`apps/quizzes/views.py:155-157` (`QuestionViewSet.get_queryset`),
`apps/quizzes/views.py:177-186` (`QuizAttemptViewSet.get_queryset`):

```python
def get_queryset(self):
    queryset = Quiz.objects.filter(is_active=True)
    user = self.request.user
    if not user.is_authenticated or not user.has_role_or_above('teacher'):
        queryset = queryset.filter(is_published=True)
    return queryset
```

```python
def get_queryset(self):
    quiz_id = self.kwargs.get('quiz_id')
    return Question.objects.filter(quiz__id=quiz_id, is_active=True)
```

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

**Reachability:** No, for two of the three. `QuizViewSet.get_queryset` (48-53) never joins to
`course` and never checks organization/enrollment — it filters only on `Quiz.is_active` /
`Quiz.is_published`. `filterset_fields = ['course', ...]` (line 23) even lets a client pass an
explicit `?course=<uuid>`. A published quiz belonging to a *private course in another
organization* is listed/retrievable by any authenticated non-teacher user. `QuestionViewSet
.get_queryset` (155-157) is worse: it trusts the client-supplied `quiz_id` URL kwarg directly
with **no** `is_published`, ownership, or organization check at all — even a draft quiz's
questions (with correct answers, via `QuestionSerializer`) are exposed to anyone who
knows/guesses the quiz UUID, since there is no gate before `list`/`retrieve` on this nested
viewset. `QuizAttemptViewSet.get_queryset` (177-186) *is* correctly scoped
(`student=user` or `quiz__course__instructor=user`) and inherits fine on its own.

**Verdict:** GAP FOUND — `QuizViewSet.get_queryset` (`apps/quizzes/views.py:48-53`) lists
published quizzes across organizations with no course/org check; `QuestionViewSet.get_queryset`
(`apps/quizzes/views.py:155-157`) leaks question content (including answers) for *any* quiz —
published or unpublished, any organization — to any authenticated user via a client-supplied
`quiz_id` in the URL.

---

## apps/assignments

**Relevant code:** `apps/assignments/views.py:39-44` (`AssignmentViewSet.get_queryset`),
`apps/assignments/views.py:63-75` (`AssignmentSubmissionViewSet.get_queryset`):

```python
def get_queryset(self):
    queryset = Assignment.objects.filter(is_active=True)
    user = self.request.user
    if not user.is_authenticated or not user.has_role_or_above('teacher'):
        queryset = queryset.filter(is_published=True)
    return queryset
```

```python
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
```

**Reachability:** No, for `AssignmentViewSet` — identical shape to `QuizViewSet`: filtered only
by `is_active`/`is_published`, no course/org join at all (`filterset_fields` at line 22 includes
`course`, letting a client target any course id directly). A published assignment (title,
description, due date, rubric via `AssignmentDetailSerializer`) belonging to another
organization's private course is listed/retrievable by any authenticated non-teacher user.
`AssignmentSubmissionViewSet.get_queryset` (63-75) *is* correctly scoped to `student=user` or
`assignment__course__instructor=user` and inherits fine.

**Verdict:** GAP FOUND — `AssignmentViewSet.get_queryset` (`apps/assignments/views.py:39-44`)
has no course/organization scoping; any published assignment in any organization's course is
visible to any authenticated user.

---

## apps/lessons

**Relevant code:** `apps/lessons/views.py:47-56` (`LessonViewSet.get_queryset`),
`apps/lessons/views.py:174-179` (`FlatLessonViewSet` — a static `queryset` attribute, not a
`get_queryset` method, which is why the brief's grep didn't surface it, but it's the same class
of bug and the more serious of the three), `apps/lessons/views.py:458-467`
(`LessonDiscussionViewSet.get_queryset`):

```python
def get_queryset(self):
    course_slug = self.kwargs.get('course_slug')
    module_id = self.kwargs.get('module_id')
    course = get_object_or_404(Course, slug=course_slug)
    module = get_object_or_404(Module, id=module_id, course=course)
    qs = Lesson.objects.filter(module=module, is_active=True)
    user = self.request.user
    if not (user.is_authenticated and user.has_role_or_above('teacher')):
        qs = qs.filter(is_published=True)
    return qs
```

```python
class FlatLessonViewSet(viewsets.ReadOnlyModelViewSet):
    """Flat lesson endpoint — /api/v1/lessons/<id>/ — no nesting required."""
    queryset = Lesson.objects.filter(is_active=True).select_related('module__course')
    serializer_class = LessonDetailSerializer
    permission_classes = [IsAuthenticated]
    lookup_field = 'pk'
```

```python
def get_queryset(self):
    qs = LessonDiscussion.objects.select_related('author').prefetch_related(
        'votes', 'replies__author', 'replies__votes'
    )
    lesson_id = self.request.query_params.get('lesson')
    if lesson_id:
        qs = qs.filter(lesson_id=lesson_id)
    if self.action == 'list':
        qs = qs.filter(parent__isnull=True)
    return qs
```

**Reachability:** No, on three separate paths.
1. `LessonViewSet.get_queryset` (47-56) resolves the client-supplied `course_slug` path kwarg
   with `get_object_or_404(Course, slug=course_slug)` — a raw model query, not
   `CourseViewSet.get_queryset()` — so it never runs `scope_to_organization()`
   (`apps/courses/views.py:102-106`). Any authenticated user can list/retrieve lessons (as long
   as `is_published=True`) for a course belonging to another organization, because the org
   check `CourseViewSet` enforces is simply never applied on this nested route.
2. `FlatLessonViewSet` (174-179) is registered at `/api/v1/lessons/<pk>/`
   (`config/api_router.py:53`, `basename='lesson-flat'`) with a static
   `queryset = Lesson.objects.filter(is_active=True)` — no `is_published` filter, no
   organization check, no enrollment check at all. Every action on it (`complete`, `track`,
   `slides`, `variants`, `deliver`, `generate_flashcards`, lines 181-399) calls
   `self.get_object()` against this fully unscoped queryset, so any authenticated user can fetch
   video/audio/slide delivery URLs and even trigger AI flashcard generation from the full text
   of *any* lesson — published or draft, any organization — purely by pk.
3. `LessonDiscussionViewSet.get_queryset` (458-467) has no `self.request.user` filter and no
   course/org join; it only narrows by an optional client-supplied `lesson` query param. Any
   authenticated user can read (and, per `perform_create` at 469-470, post into) discussion
   threads on any lesson regardless of organization.

(`LessonNoteViewSet` at 433-438 and `FlashcardViewSet` at 515-525 are fine — both always filter
by `user=self.request.user` first.)

**Verdict:** GAP FOUND — three separate leaks: `LessonViewSet.get_queryset`
(`apps/lessons/views.py:47-56`) bypasses `scope_to_organization` by fetching `Course` directly;
`FlatLessonViewSet` (`apps/lessons/views.py:174-179`) has zero scoping and is directly routed at
`/api/v1/lessons/<pk>/`; `LessonDiscussionViewSet.get_queryset`
(`apps/lessons/views.py:458-467`) exposes any lesson's discussion thread to any authenticated
user via `?lesson=<id>`.

---

## apps/modules

**Relevant code:** `apps/modules/views.py:33-36` (`ModuleViewSet.get_queryset`):

```python
def get_queryset(self):
    course_slug = self.kwargs.get('course_slug')
    course = get_object_or_404(Course, slug=course_slug)
    return Module.objects.filter(course=course, is_active=True)
```

**Reachability:** No — same root cause as `LessonViewSet`: `course_slug` is a client-supplied
URL kwarg resolved with a raw `get_object_or_404(Course, slug=course_slug)` that never passes
through `CourseViewSet.get_queryset()` / `scope_to_organization()`, and doesn't even filter by
`status='published'`. Any authenticated user can list a private course's modules
(titles/order/descriptions) belonging to another organization, simply by supplying that
course's slug in the URL.

**Verdict:** GAP FOUND — `apps/modules/views.py:33-36` bypasses organization scoping (and the
published/draft check) by querying `Course` directly instead of through the org-scoped
`CourseViewSet`.

---

## apps/chat

**Relevant code:** `apps/chat/views.py:57-66` (`ChatRoomViewSet.get_queryset`), backed by
`apps/chat/models.py:99-112` (`ChatRoom.visible_to`); `apps/chat/consumers.py` has no
`get_queryset` (as the grep found), but its `connect`/`check_access` (roughly lines 29-46,
162-179) apply the equivalent check:

```python
def get_queryset(self):
    qs = ChatRoom.visible_to(self.request.user)
    params = self.request.query_params
    if params.get('type'):
        qs = qs.filter(room_type=params['type'])
    if params.get('course'):
        qs = qs.filter(course_id=params['course'])
    if params.get('archived') != '1':
        qs = qs.filter(is_archived=False)
    return qs
```

```python
@classmethod
def visible_to(cls, user):
    """Rooms the user may see: their memberships, course rooms for their
    active enrollments / courses they teach, and open public groups."""
    if getattr(user, 'role', None) in ('admin', 'superadmin') or user.is_superuser:
        return cls.objects.filter(is_active=True)
    return cls.objects.filter(is_active=True).filter(
        Q(memberships__user=user)
        | Q(room_type__in=cls.COURSE_TYPES,
            course__enrollments__student=user,
            course__enrollments__status='active')
        | Q(room_type__in=cls.COURSE_TYPES, course__instructor=user)
        | Q(room_type=cls.TYPE_GROUP)
    ).distinct()
```

**Reachability:** Yes. `visible_to` grounds every course-linked room in the user's own active
`Enrollment` or `course.instructor == user`; the `course` query param at views.py:63 only
narrows an already-scoped queryset, so a client can't use it to escape the scoping. Detail
actions that take a client-supplied room `slug` (`_get_room`, views.py:68-78) deliberately look
the room up *unscoped* (so members get a 403, not a confusing 404, and archived rooms stay
reachable for moderators), but every action calls `self._require_visible(room)` (80-86)
immediately after and before returning any data — verified for `members` (146-150), `messages`
(154-214), `attachments` (217-246), and `summarize` (249-304). The WS consumer's `check_access`
(consumers.py:169-179) uses `room.can_join(user)` (`apps/chat/models.py:125-139`), which for
course-linked rooms checks `course.enrollments.filter(student=user, status='active')` — the same
enrollment tie. `TYPE_GROUP` rooms are open to every authenticated user by design (they are not
course-linked at all), so that branch is an intentional cross-org open space, not an
organization-isolation leak.

**Verdict:** Inherits correct isolation from Course/Enrollment scoping.

---

## apps/schedule

**Relevant code:** `apps/schedule/views.py:75-80` (`CalendarEventViewSet.get_queryset`), and
`apps/schedule/views.py:16-68` (`_collect_feed`, used by the `feed` action and `ical_feed`):

```python
def get_queryset(self):
    qs = CalendarEvent.objects.all()
    course = self.request.query_params.get('course')
    if course:
        qs = qs.filter(course_id=course)
    return qs
```

**Reachability:** No. `CalendarEvent.objects.all()` has no user/course/organization scoping
whatsoever — `permission_classes = [IsAuthenticated]` (line 73) is the only gate. A plain
`GET /api/v1/schedule/events/` returns *every* calendar event platform-wide, across every
organization, with no course filter required to get there. `_collect_feed` (16-68), used by both
the `feed` action (85-91) and the `ical_feed` view (102-131), does the identical thing for
`Meeting.objects.filter(scheduled_at__isnull=False, is_active=True)` and
`Assignment.objects.all()` — again, only an *optional* client-supplied `course` param narrows
it, and even then there's no check that the requester is enrolled in or teaches that course.

**Verdict:** GAP FOUND — `apps/schedule/views.py:75-80` (and `:16-68`) return calendar events,
meetings, and assignment due dates for every organization's courses to any authenticated user,
with no enrollment/instructor check at all.

---

## apps/attendance

**Relevant code:** `apps/attendance/views.py:27-32` (`AttendanceSessionViewSet.get_queryset`),
and `apps/attendance/views.py:84-88` (the `records` action):

```python
def get_queryset(self):
    qs = AttendanceSession.objects.all()
    course = self.request.query_params.get('course')
    if course:
        qs = qs.filter(course_id=course)
    return qs
```

```python
@action(detail=True, methods=['get'])
def records(self, request, pk=None):
    session = self.get_object()
    qs = session.records.select_related('student')
    return Response(AttendanceRecordSerializer(qs, many=True).data)
```

**Reachability:** No. Same shape as `schedule`: `AttendanceSession.objects.all()` has no
enrollment/instructor/organization scoping — only `IsAuthenticated` (line 25). Because
`get_object()` for detail actions is built from this same unscoped queryset, `check_in`
(self-check-in, 37-52) lets any authenticated user mark themselves present in *any*
organization's session by pk, and `records` (84-88) returns the full student roster (names,
status, notes) for any session to any authenticated user with **no `_is_manager` check at all**
— unlike `mark` (54-82) and `toggle` (90-99), which both do call `_is_manager` (line 16-20)
first.

**Verdict:** GAP FOUND — `apps/attendance/views.py:27-32` has no course/organization scoping;
`:84-88` (`records`) additionally has no manager/ownership check at all, so any authenticated
user can read another organization's attendance roster by session id.

---

## apps/polls

**Relevant code:** `apps/polls/views.py:15-20` (`PollViewSet.get_queryset`), and
`apps/polls/views.py:25-55` (the `vote` action):

```python
def get_queryset(self):
    qs = Poll.objects.prefetch_related('options', 'votes')
    course = self.request.query_params.get('course')
    if course:
        qs = qs.filter(course_id=course)
    return qs
```

**Reachability:** No. `Poll.objects.prefetch_related(...)` is unscoped by user, enrollment, or
organization — only `IsAuthenticated` (line 13) gates it. `vote` (25-55) calls
`poll = self.get_object()` against this same unscoped queryset, so any authenticated user can
list, read, and cast a vote on any organization's course poll purely by pk.

**Verdict:** GAP FOUND — `apps/polls/views.py:15-20` has no course/organization scoping; any
authenticated user can list, read, and vote on any organization's polls.

---

## apps/gamification

**Relevant code:** `apps/gamification/views.py:44-59` (the `leaderboard` action — no
`get_queryset` method exists in this file, which is why the brief's grep found nothing:
`GamificationViewSet` is a plain `ViewSet`, not a `ModelViewSet`):

```python
@action(detail=False, methods=['get'])
def leaderboard(self, request):
    slug = request.query_params.get('course')
    if not slug:
        return Response({'detail': 'course query param required.'},
                        status=status.HTTP_400_BAD_REQUEST)
    course = Course.objects.filter(slug=slug).first()
    if not course:
        return Response({'detail': 'Course not found.'}, status=status.HTTP_404_NOT_FOUND)

    # Access policy mirrors course-search: enrolled students, or teachers+.
    is_staff = getattr(request.user, 'role', '') in ('teacher', 'admin', 'superadmin')
    enrolled = Enrollment.objects.filter(student=request.user, course=course).exists()
    if not (is_staff or enrolled):
        return Response({'detail': 'Not enrolled in this course.'},
                        status=status.HTTP_403_FORBIDDEN)
    ...
```

**Reachability:** No. `me` (19-27) and `badges` (29-42) are fully self-scoped
(`request.user`) and fine. `leaderboard` (44-89) takes a client-supplied `course` slug and
fetches `Course.objects.filter(slug=slug).first()` directly — bypassing `CourseViewSet`'s
`scope_to_organization()` entirely — then gates access with `is_staff OR enrolled` (line 57).
`enrolled` correctly checks the *specific* course via `Enrollment`, but `is_staff` is a blanket
role check (`role in ('teacher', 'admin', 'superadmin')`, line 55) with no check that this
teacher actually instructs *this particular* course — unlike `check_course_manager` /
`_can_grade` used everywhere else in the codebase (e.g. `apps/modules/views.py:17-20`,
`apps/assignments/views.py:77-80`). Any teacher account, in any organization, can view another
organization's private-course leaderboard (student display names, avatars, XP totals) just by
knowing/guessing its slug.

**Verdict:** GAP FOUND — `apps/gamification/views.py:44-59`, the `is_staff` bypass at
line 55/57 grants any teacher-role account access to any organization's course leaderboard, not
only courses they actually teach.

---

## apps/labs

**Relevant code:** `apps/labs/views.py:86-98` (`NotebookViewSet.get_queryset`),
`apps/labs/views.py:213-217` (`LabDatasetViewSet.get_queryset`),
`apps/labs/views.py:283-293` (`NotebookCommentViewSet.get_queryset`),
`apps/labs/views.py:354-364` (`LabAssignmentViewSet.get_queryset`):

```python
def get_queryset(self):  # NotebookViewSet
    user = self.request.user
    qs = Notebook.objects.filter(
        models.Q(owner=user)
        | models.Q(visibility='public')
        | models.Q(visibility='course',
                   shared_course_id__in=user_member_course_ids(user))
    ).distinct()
    ...
```

```python
def get_queryset(self):  # LabDatasetViewSet
    user = self.request.user
    return LabDataset.objects.filter(
        models.Q(is_public=True) | models.Q(owner=user)
    ).distinct()
```

```python
def get_queryset(self):  # NotebookCommentViewSet
    qs = NotebookComment.objects.select_related('author', 'notebook')
    if self.action == 'list':
        nb_id = self.request.query_params.get('notebook')
        if not nb_id:
            raise ValidationError({'notebook': 'This query parameter is required.'})
        notebook = get_object_or_404(Notebook, id=nb_id)
        if not user_can_view_notebook(self.request.user, notebook):
            self.permission_denied(self.request, message='Not a viewer of this notebook.')
        return qs.filter(notebook=notebook)
    return qs
```

```python
def get_queryset(self):  # LabAssignmentViewSet
    user = self.request.user
    qs = LabAssignment.objects.select_related('assignment', 'assignment__course')
    if user.has_role_or_above('admin'):
        return qs
    member = qs.filter(assignment__is_published=True, assignment__is_active=True,
                       assignment__course_id__in=user_member_course_ids(user))
    if user.has_role_or_above('teacher'):
        own = qs.filter(assignment__course__instructor=user)
        return (own | member).distinct()
    return member
```

**Reachability:** Mostly yes, with one real exception. `NotebookViewSet` (86-98) is grounded in
`apps/labs/services.py:60-67`'s `user_member_course_ids` (active/completed `Enrollment` rows +
courses the user teaches) — correctly tied to the user's own enrollment/teaching.
`LabDatasetViewSet` (213-217) is scoped to `owner=user` or an explicit `is_public` flag (a
deliberate global-sharing feature for personal files, not course-linked — same design choice as
`Notebook.visibility == 'public'`). `LabAssignmentViewSet` (354-364) is grounded the same way as
`NotebookViewSet`, plus `assignment__course__instructor=user` for teachers, and its mutating
actions (`create` at 366-397, `reseal` at 506-512) add an explicit
`course.instructor_id == user.id` check on top — correctly scoped throughout. But
`NotebookCommentViewSet.get_queryset` (283-293) only re-verifies `user_can_view_notebook` on the
`list` action (line 285-291); for every other action — `retrieve`, `update` (311-315), `destroy`
(317-322), `resolve` (324-333) — line 293 (`return qs`) hands back the entire **unfiltered**
`NotebookComment.objects` table, and DRF's default `get_object()` then just filters that by pk.
So `GET /api/v1/labs/comments/<pk>/` (a standard `ModelViewSet` retrieve route, registered at
`apps/labs/urls.py:20`) returns any comment's text/author for any notebook — including a
`visibility='course'` notebook shared to a course in another organization — to any authenticated
user, with no `user_can_view_notebook` check applied at all on that path.

**Verdict:** GAP FOUND — `apps/labs/views.py:283-293`, `NotebookCommentViewSet.get_queryset`
only checks notebook viewability on the `list` action; `retrieve`/`update`/`destroy`/`resolve`
(which call `self.get_object()` against the unfiltered branch at line 293) bypass that check
entirely, leaking per-cell comment content across course/organization/notebook-visibility
boundaries by comment id. (`NotebookViewSet`, `LabDatasetViewSet`, and `LabAssignmentViewSet` all
inherit correctly.)

---

## Addendum (final-review fix pass, 2026-09-11)

The final whole-branch review of this plan's 5-task build (before merge) found one CRITICAL
and several Important/Minor gaps that per-task review had missed. All were fixed in one
consolidated pass (no second fix wave, per process) — see
`.superpowers/sdd/2026-09-11-institution-data-isolation/final-review-fix-report.md` for the
full write-up. Summary relevant to this audit document:

**The `apps/certificates.issue` gap.** `CertificateViewSet.issue` resolved a client-supplied
`course` id with a raw `Course.objects.filter(id=...)` lookup and never checked `Enrollment`
at all — a cross-organization credential-forgery / course-existence oracle reachable by any
authenticated user. This app was in scope for Task 4 (`Certificate` organization scoping) but
Task 5's inheritance audit above never revisited it, because it assumed `apps/certificates`
was "already fixed" by Task 4. Task 4 had only scoped the **read** path
(`CertificateViewSet.get_queryset`, tested extensively in
`tests/test_institution_isolation.py::TestCertificateOrganizationIsolation`) — it never
touched the **write** path (`issue`), which resolves its own course reference independently
of `get_queryset()`. Fixed by requiring an active `Enrollment` before issuance, with a single
generic error message for "no such course" and "not enrolled" so the fix itself doesn't
become a new oracle.

**Methodological lesson for Phase 2.** This audit's method — grepping `def get_queryset` across
a fixed list of apps — is exactly the shape that missed both this gap and the `ai_tutor`
finding (an unscoped `Course.objects.filter(status='published')` catalog dump for course
recommendations, apps/views entirely outside this audit's app list). Neither is a
`get_queryset()` at all: one is a write action's raw lookup, the other is a function-based
view in a different app that has no ViewSet/`get_queryset()` shape. A repo-wide grep for
`Course.objects\.(all|filter)|get_object_or_404\(Course` (and the equivalent for `Certificate`)
would have caught both in a single pass. **Recommendation for Phase 2:** run that grep across
the whole repo up front, rather than walking a fixed per-app list assuming each app's read
path is representative of every place that model gets looked up.

**`Course.organization` uses `on_delete=models.SET_NULL`.** Deleting an `Organization` silently
makes every one of its private courses global (visible to every other organization) —
a backwards fail-direction for a tenancy boundary. This matches the existing precedent in
`apps/library/models.py` (also `SET_NULL` on its organization-shaped FK), so it's consistent
with prior art rather than a new mistake introduced by this plan, but it's worth revisiting
(e.g. `PROTECT`, or an explicit "archive this organization's courses first" admin flow) if
organization deletion becomes a real operational path rather than a hypothetical one.

**`scope_to_organization` doesn't special-case `is_superuser`.** It only checks
`user.has_role_or_above('admin')` (role-based), matching every other role check in this
codebase. `apps/chat`'s `ChatRoom.visible_to`, by contrast, independently checks both
`role in ('admin', 'superadmin')` **or** `is_superuser`. This is a pre-existing, cross-codebase
inconsistency between "is a Django superuser" and "has an elevated role" — not introduced by
this plan, and not a leak (a superuser without an elevated role gets scoped, i.e. fails
closed, not open) — but worth settling consistently project-wide at some point rather than
leaving two different conventions for "is this user platform-privileged".

---

## Addendum (final-review fix pass, 2026-09-12)

The final whole-branch review of Phase 2a's 9-task build (org-scoping across `schedule`,
`attendance`, `polls`, `assignments`, `quizzes`, `modules`, `lessons`) found two Important
code gaps (fixed in this pass — see the sibling review's own report,
`.superpowers/sdd/2026-09-12-institution-isolation-phase2a/final-review-fix-report.md`, for
those) plus the following documentation-only findings, which are recorded here rather than
fixed in code because they're either pre-existing, out of this phase's scope, or genuine
backlog items rather than regressions this branch introduced:

**I3 — create-path write gap on `course` FKs (real Phase 2b backlog item).** Every app this
phase scoped for reads (`schedule`, `polls`, `attendance`, `assignments`, `quizzes`) still
accepts a plain writable `course` FK on its create serializer, with no check that the
requesting user is enrolled in or otherwise associated with that course's organization. An
Org A user can `POST` a row that names an Org B course id directly, planting a row inside
Org B's now-scoped data (a calendar event, poll, attendance session, assignment, or quiz that
Org B's own users will then see, since `get_queryset()` correctly includes rows whose
`course__organization` matches theirs — regardless of who created the row). `update`/`destroy`
are safe because they route through the now-scoped `get_object()` (a cross-org row 404s
before any mutation can touch it) — this is a create-path-only gap. Pre-existing in the sense
that these serializers never validated `course` against the actor at any point in this
project's history, but it was undocumented anywhere until now, and this phase is what made it
a *cross-organization* injection path rather than a same-tenant one. Real Phase 2b backlog
item: each create serializer/`perform_create` needs a "does this user have standing on this
course" check (instructor, admin, or — for student-writable models like attendance check-in —
enrollment), mirroring the object-level checks (`check_course_manager`, `_can_grade`, etc.)
that already exist for update/destroy.

**M1 — the admin-bypass predicate is duplicated ~11x; a shared helper is Phase 2b's first
task.** `not (user.is_authenticated and user.has_role_or_above('admin'))` (or the
`'teacher'` variant) is hand-copied at every one of this phase's (and Phase 1's) call sites
rather than expressed once. The duplication already caused a real drift within this branch:
Finding I2 (`apps/courses/org_scoping.py`'s `get_scoped_course_or_404`) reimplemented
`CourseViewSet.get_queryset`'s scoping logic by hand and simply forgot the instructor
carve-out that the original had, because there was nothing forcing the two copies to agree.
Recommendation: a shared `scope_for_user(queryset, user, org_field='organization')` wrapper in
`apps/accounts/org_scoping.py` that folds the admin-bypass (and, where relevant, the
instructor-carve-out) into one place, so future scoping helpers can't silently diverge from
each other the way these two did. Should be Phase 2b's first task, before any further
app-by-app scoping work.

**M2/M3 — `modules` vs `lessons` draft-visibility asymmetry, and a 200-vs-404 consistency
nit.** `ModuleViewSet.get_queryset` (as of the M4 fix in this pass) filters out a draft
course's modules for non-teachers via `course.status`; `LessonViewSet.get_queryset` has no
equivalent check at all — a non-teacher who already knows a lesson's module/course path can
list a draft course's published lessons where they'd get an empty module list one level up.
Separately, both nested routes return `200 []` for a draft course's non-teacher visitor
(after the module-level filter engages) where `CourseViewSet`/`get_scoped_course_or_404`
itself would 404 the course directly for the same visitor in the equivalent unpublished-course
case. Neither is a cross-organization leak (both are already correctly org-scoped via
`get_scoped_course_or_404`) — this is a status-visibility consistency nit, not a security
issue, and is left as a follow-up for whichever slice next touches `modules`/`lessons`
together.

**M5 — one-directional assertions and an unused `student_b` fixture field.** Several of this
phase's "global content is visible to both organizations" tests (e.g.
`test_global_event_visible_to_both_orgs`, `test_global_session_visible_to_both_orgs`,
`test_global_poll_visible_to_both_orgs`, `test_global_assignment_visible_to_both_orgs`,
`test_global_quiz_visible_to_both_orgs`) only authenticate as one org's teacher and assert the
global row is visible — they never check the *other* direction with the *other* org's
teacher, so a directional regression (global content visible from Org A but not Org B, or
vice versa) would pass these tests undetected. Separately, `two_orgs.student_b` is
constructed in the shared fixture (`tests/test_institution_isolation_phase2.py`) but never
referenced by any of the ~30 tests across all 7 apps this phase covers — every isolation
assertion in Phase 2a is exercised from a teacher's or admin's role, never a student's. This
is a real test-coverage gap on the student-role path across most of Phase 2a; a follow-up pass
should add student-role assertions (parallel to the existing teacher-role ones) for at least
one app per model family, and use `student_b` for the reverse-direction global-content checks.

**M6 — ungated `update`/`destroy` on `AttendanceSessionViewSet`, `PollViewSet`, and
`CalendarEventViewSet` (pre-existing, org-internal, not a cross-org leak).** All three
ViewSets rely entirely on the default `ModelViewSet` `update`/`partial_update`/`destroy`
actions with no ownership check layered on top (unlike, say, `ModuleViewSet`'s
`check_course_manager` or `AssignmentSubmissionViewSet`'s `_can_grade`) — any authenticated
user whose organization matches the row's course (now that this phase gives that scoping
well-defined boundaries for the first time) can edit or delete any other user's calendar
event, poll, or attendance session within the same organization, not just their own. This is
org-internal privilege escalation between same-tenant users, not a cross-organization data
leak, and it predates this branch — but because this phase is what first made "which
organization can see this row" well-defined for these three ViewSets, it's now newly worth
tracking as a concrete backlog item (add `check_course_manager`-style or `IsOwnerOrAdmin`-style
object-level gating to each) rather than leaving it undiscoverable inside "the object scope
was never well-defined anyway."

---

## Addendum (Phase 2b, 2026-09-12)

Phase 2b closed the M1/I3/M6 backlog items above (shared `scope_for_user()` wrapper;
create-path ownership checks; object-level update/destroy gating on
`AttendanceSessionViewSet`/`PollViewSet`/`CalendarEventViewSet`), plus 5 bespoke
read-path fixes (`lessons.FlatLessonViewSet`, `lessons.LessonDiscussionViewSet`,
`quizzes.QuestionViewSet`, `gamification.leaderboard`, `labs.NotebookCommentViewSet`),
the M2/M3 draft-visibility asymmetry, and the M5 test-coverage backfill. See
`docs/superpowers/plans/2026-09-12-institution-isolation-phase2b.md` and its spec.

**The final whole-branch review found a Critical gap the M6 fix itself opened.**
`check_row_manager` (added to close M6) validates a row *as it stands*, but the `course`
FK on all 5 of this phase's create serializers is a plain writable field with no
`validate_course` override or scoped queryset — so it was never re-checked on **update**.
A teacher could create a course-less row (no check fires), then `PATCH` it with a
different organization's course id: `check_row_manager` passes (still the creator),
`serializer.save()` writes the foreign FK unchecked, and the row becomes visible to that
organization's users. `Assignment`/`Quiz` had no `perform_update` at all, making this
even more direct. **Fixed**: `perform_update` on all 5 ViewSets now re-validates an
incoming `course` via `check_course_manager`, in addition to (not instead of)
`check_row_manager`'s existing-row check.

**Three more Important findings, all instances of the same "sibling task didn't mirror
a rule change" pattern this process exists to catch:**
- `FlatLessonViewSet` (fixed in an earlier task on this branch) never got the
  draft-course filter a later task added to its sibling `LessonViewSet` — a student
  could bypass the nested route's correct empty result and fetch a draft course's
  lesson directly via the flat route, including marking it complete for XP. **Fixed**:
  added the equivalent `module__course__status=Course.STATUS_PUBLISHED` filter.
- `PollViewSet.close` was a third, divergent ownership expression that Task 3's M6
  sweep missed (it wasn't routed through the `_is_manager` helper Task 3 was
  specifically replacing, unlike attendance's structurally identical `toggle`). Its
  `poll.created_by_id and ...` guard silently allowed *any* authenticated user to
  toggle a poll once its creator was deleted (`created_by` is `SET_NULL`), and
  incorrectly blocked admins and the poll's own course instructor. **Fixed**: replaced
  with `check_row_manager`.
- `QuestionViewSet` (defensive fix, still unreachable — no live URL) called
  `check_course_manager(user, quiz.course)` unconditionally in 3 places, but
  `Quiz.course` is nullable — a crash waiting to happen the day this ViewSet is wired
  up. **Fixed**: null-guarded all 3 call sites. A companion test-quality finding
  (`assertRaises(Exception)` too broad to have caught this) was fixed alongside.

**The fix wave itself then had a bug caught by controller verification, not by its own
scoped re-review (which doesn't run the full suite, by design)**: the new
`FlatLessonViewSet` draft-course filter broke the exact same 4 pre-existing test
fixtures (`test_slides.py`'s `slides_lesson`/`pdf_lesson`,
`test_content_variants.py`'s `video_lesson`/`audio_lesson`) that an earlier task's own
fix round had already had to touch once, for a different reason — `Course.status`
defaults to `draft`, and none of these fixtures ever set it explicitly. Fixed by adding
`status='published'` to those same 4 fixtures. **This is the third time in this
project's history (Phase 1's certificate-issue fix, and twice within Phase 2b itself)
that a full-suite run — not a review — caught a fix's own regression; both prior
occurrences and this one were resolved the same way: one small, targeted correction, not
a reopening of the original findings.**

**Fixed as a same-day follow-up (was parked as Minor, non-blocking):**
- `PollViewSet.close`'s fix changed its 403 response body shape (from a manual
  `{'error': ...}` to DRF's standard `{detail, ...}`); `templates/polls/index.html`
  read the now-absent `.error` key and fell back to a generic "Not allowed" message
  instead of the specific one. Fixed: `templates/polls/index.html`'s `toggleClose`
  handler now reads `.detail`, matching the platform's standard error shape
  (CLAUDE.md §7). One-line JS change, no Tailwind/CSS/i18n impact.
- ~~`LessonDiscussionViewSet._can_moderate` (role-only, not per-course...)~~ and
  ~~`AttendanceSessionSerializer.meeting` (an unscoped writable FK...)~~ and
  ~~`gamification.leaderboard`'s missing `status='published'` filter~~ and
  ~~`AssignmentViewSet`/`QuizViewSet`'s within-organization ownership gap~~ — **all four
  fixed in Phase 2c** (see addendum below).

---

## Addendum (Phase 2c, 2026-09-12)

Closed the 4 items parked at the end of Phase 2b's addendum. Classified as a **Bounded**
change (each item reuses an existing helper/pattern, no new shared interface) — short
design in chat, one approval, implemented directly without a formal spec/plan/SDD cycle.
Branch `fix/institution-isolation-phase2c`, 4 commits, each with its own regression test,
full suite green throughout.

1. **`AssignmentViewSet`/`QuizViewSet`'s within-org ownership gap** (re-scoped from
   "tidy-up" to "worth prioritizing" by Phase 2b's final review). `perform_update` only
   ever checked an *incoming* `course` reassignment, never the row's *existing* course —
   any teacher-role user in the org could edit or delete another teacher's
   assignment/quiz outright, so long as they didn't touch `course`. Fixed: both
   `perform_update`s now check `check_course_manager` against the existing course
   unconditionally (in addition to the incoming-course check already there), and both
   gained a `perform_destroy` with the same check. `Quiz.course` is nullable
   (`Assignment.course` is not) — a course-less ("global") quiz has no `created_by`
   field either, so there's no ownership signal to check; left unchanged (any teacher can
   still touch a global quiz, matching its pre-existing, no-owner-concept behavior — not
   a regression, just an explicit non-goal for this fix).
2. **`LessonDiscussionViewSet._can_moderate`**. Was role-only
   (`role in ('teacher','admin','superadmin') or is_staff`) — any teacher account could
   delete or accept-answer on any course's discussion posts. Fixed: now resolves the
   post's own course (`post.lesson.module.course`) and requires admin+ or that specific
   course's instructor. Applied to both `destroy()` (already had a check) and `accept()`
   (had none at all — gated only by the blanket `IsTeacherOrAbove` permission class).
3. **`AttendanceSessionSerializer.meeting`**. Same shape as Phase 2b's Critical finding
   (an unscoped writable FK) but lower impact — a teacher could attach a session to a
   meeting whose course they don't manage. Fixed: `perform_create`/`perform_update` now
   check `check_course_manager` against `meeting.course` when a meeting is set (guarded,
   since `Meeting.course` is also nullable).
4. **`gamification.leaderboard`'s missing publish filter**. Scoped by organization
   (Phase 2b) but never checked `course.status`, so an enrolled student could view a
   draft course's leaderboard. Fixed: non-managers now get `404` on a draft course,
   matching `CourseViewSet`'s own "instructor sees their own draft" pattern — the
   course's instructor and admin+ are unaffected.

No new backlog items surfaced. This closes the institution-isolation initiative's
documented backlog end-to-end (Phase 1 → 2a → 2b → 2c) — the only remaining open items
are the two Phase 1 Minors never revisited (`Course.organization`'s `on_delete=SET_NULL`
behavior; `scope_to_organization`'s role-only, not `is_superuser`-aware, admin check),
both pre-existing, fail-closed, and explicitly low-priority.
