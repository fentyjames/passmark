# Institution-Level Authorization & Data Isolation — Design

**Status:** approved (brainstorm 2026-09-11)
**Base:** `main` @ `c95d0fd` (post Admin Console Slice 1 + MFA/TOTP + UI Slice 2 merge)
**Branch:** `feat/institution-data-isolation`
**Integration target:** `main`
**Parent request:** the user flagged this at the top of the Slice 2 roadmap conversation as
"the biggest improvement I'd make right now" — closing the documented-but-deferred gap from
`docs/superpowers/specs/2026-09-11-admin-console-slice1-design.md` §11.

---

## 1. Goal

Make `Organization` a real, enforced data boundary for non-admin roles: a teacher or student in
Organization A should never see, list, or reach by ID a private (org-scoped) course, enrollment,
or certificate belonging to Organization B. `admin`/`superadmin` keep today's platform-wide
visibility unchanged.

## 2. Scope

This is **Phase 1** of a larger effort. The full surface area that could theoretically need
isolation (courses, certificates, library, analytics, chat, schedule, attendance, polls,
gamification, presentations, livestreams, meetings, labs) is too large for one plan — see the
"Exploring approaches" discussion in the brainstorm session. Phase 1 covers the mechanism plus
the highest-value, confirmed-leaking surfaces; a Phase 2 (a separate future spec) covers whatever
the Phase 1 audit (§7) finds actually needs its own fix.

**In:**

- A shared scoping helper (`apps/accounts/org_scoping.py`) — the single place isolation logic
  lives, called by every scoped `get_queryset()`.
- `Course.organization` — new nullable FK, backfilled from `instructor.organization`.
- `CourseViewSet.get_queryset()` scoped for non-admin roles (this also closes the enrollment
  path for free — see §6).
- `CertificateViewSet.get_queryset()` scoped for the `teacher` role specifically (admin/
  superadmin unchanged) — this directly closes the concern behind Finding 3 of the Admin
  Console Slice 1 final review (a plain teacher getting a platform-wide certificate console)
  more completely than that session's UI-only button-gating patch, since the underlying data
  access itself narrows here.
- A two-organization test fixture pattern, reused across every new/changed test.
- An audit (read-only investigation, not a blanket fix) of every other app that scopes by "my
  course membership" or "my enrollment" (chat, schedule, attendance, quizzes, assignments,
  progress, lessons, modules) to confirm they inherit correct isolation once `Course`/
  `Enrollment` are fixed, or to name a real gap for Phase 2 if one is found.

**Out (explicitly deferred to Phase 2 or later, not this plan):**

- Any app-specific fix the §7 audit finds necessary in chat/schedule/attendance/quizzes/
  assignments/progress/lessons/modules/labs/gamification/presentations/livestreams/meetings —
  named and ledgered, not fixed as a drive-by.
- `apps/library`'s existing org-scoping pattern is left as-is (it already works) — not touched,
  not used as the literal code (it's the *precedent* for `org_scoping.py`, not something this
  plan refactors).
- `apps/analytics`'s `AnalyticsViewSet.dashboard` action (`apps/analytics/views.py:25-45`) —
  verified during spec-writing to be a real, confirmed leak: it inherits the ViewSet's base
  `IsTeacherOrAbove` permission with no additional scoping, and returns platform-wide counts
  (`total_users`, `total_courses`, `total_enrollments`, …) to any teacher. **Named here as a
  confirmed Phase 2 finding, not silently asserted away** — deferred because it leaks aggregate
  counts only (no PII, no row-level content), a materially lower severity than the Course/
  Certificate leaks this plan fixes, and fixing it means auditing several more cross-app
  `.count()` queries inside one action, which is its own small, scoped follow-up rather than
  part of Phase 1's tight scope.
- Changing `admin`/`superadmin` visibility in any way — confirmed explicitly: both roles stay
  platform-wide, matching today's behavior and the just-shipped Admin Console Slice 1.
- A UI for assigning/reassigning a user's or course's `organization` — out of scope; existing
  `/admin/` (Django admin) and the `OrganizationViewSet`/`UserViewSet` API already support
  setting these fields; no new page is being built here.
- Multi-level tenancy (departments within one org, districts spanning several) — confirmed
  out of scope; `Organization` is the single tenant unit.

## 3. Global constraints

- Server-rendered Django + DRF, no new architecture — this is entirely backend `get_queryset()`/
  model changes, no new pages or Alpine components.
- Must work identically on SQLite (`development`/CI) and Postgres (`local_server`/`production`)
  — no Postgres-only mechanism (row-level security was considered and rejected for exactly this
  reason; see §4).
- `AUTH_USER_MODEL = 'accounts.User'`, UUID PKs — `Organization` is already UUID-keyed, no
  change needed there.
- No privileged fields accepted from request bodies (unaffected — this plan adds no new
  request-body-writable field to any serializer; `Course.organization` is set only via the
  backfill migration and, going forward, inherited at course-creation time from the creating
  teacher — never client-supplied).
- i18n: any new user-facing error message (e.g. the enrollment 404, if its detail text changes)
  must be wrapped (`gettext_lazy`), matching every existing DRF error message in these files.
- Tests: `pytest -q` full suite must stay green; new migration must pass
  `makemigrations --check --dry-run`.

## 4. Approaches considered

1. **Shared helper function called from each `get_queryset()`** (recommended, and the one this
   spec uses) — `scope_to_organization(queryset, user, org_field='organization')` returns
   `queryset.filter(Q(**{f'{org_field}__isnull': True}) | Q(**{f'{org_field}_id': user.organization_id}))`
   when the caller decides the current user's role needs scoping; the caller (the ViewSet)
   still owns the role branch, matching every existing `get_queryset()` in this codebase (CLAUDE.md
   §8: "ViewSets scope querysets by role in `get_queryset()`"). Low risk, no new abstraction
   layer, one file to audit, easy to unit-test in isolation from any particular ViewSet.
2. **A custom manager / QuerySet mixin** (e.g. `OrgScopedQuerySet.for_user(user)` attached to
   `Course.objects`) — marginally more "automatic" (harder to forget on a *new* model that reuses
   the manager) but is a bigger structural change for models that don't cleanly fit a single
   manager (e.g. `Certificate` needs to scope through `course__organization`, not its own field),
   and this codebase has no precedent for custom managers today. Rejected: more abstraction than
   the problem needs (YAGNI) and no smaller than approach 1 in practice, given only two models
   need it in Phase 1.
3. **Database-level enforcement (Postgres row-level security)** — the strongest guarantee (can't
   be bypassed by a missed `get_queryset()` call), but Postgres-only, and this project's dev/CI
   environment is SQLite-only by explicit constraint (CLAUDE.md §6/§26.2: "Postgres FTS degrades
   silently on SQLite... tests and dev must not assume Redis/Postgres"). Rejected outright — it
   would work in `local_server`/production but be silently unenforced in dev and every test run,
   which is worse than not having it, because it would look tested when it isn't.

**Recommendation:** approach 1. It matches the codebase's existing idiom exactly, needs no new
migration-adjacent tooling, and is small enough to review in one file plus its two call sites.

## 5. `apps/accounts/org_scoping.py`

```python
from django.db.models import Q

# Roles whose querysets get org-scoped. Anything not in this set (admin, superadmin) is the
# caller's responsibility to leave unscoped -- this helper never inspects role itself, callers
# decide when to invoke it, matching every other role branch in this codebase's get_querysets.


def scope_to_organization(queryset, user, org_field='organization'):
    """Restrict `queryset` to globally-visible rows (org_field IS NULL) plus rows belonging
    to `user`'s own organization. A user with no organization sees only global rows -- never
    everything. `org_field` is a lookup path, e.g. 'organization' or 'course__organization'."""
    isnull_lookup = f'{org_field}__isnull'
    id_lookup = f'{org_field}_id'
    if user.organization_id is None:
        return queryset.filter(**{isnull_lookup: True})
    return queryset.filter(
        Q(**{isnull_lookup: True}) | Q(**{id_lookup: user.organization_id})
    )
```

No class, no manager — a pure function over any queryset and any org-reachable lookup path,
because that is the entire shape of the problem: two call sites in Phase 1, each with a
different lookup path (`'organization'` for `Course`, `'course__organization'` for
`Certificate`).

## 6. `Course.organization` + `CourseViewSet.get_queryset()`

**Migration:** add `organization = models.ForeignKey(Organization, on_delete=models.SET_NULL,
null=True, blank=True, related_name='courses')` to `Course`. Data migration backfills it from
`instructor.organization` for every existing row (a straight `Course.objects.update()` per
distinct instructor, or a simple loop — the table is small enough in every known deployment that
performance isn't a concern here). New courses set `organization=instructor.organization` at
creation time in `perform_create` (already the code path that sets `instructor=self.request.user`
at `apps/courses/views.py:103-104`) — never accepted from the request body.

**`get_queryset()` change** (`apps/courses/views.py:84-101`): today it's `Course.objects.all()`
filtered only by `my_courses`/`instructor` query params and a published-only filter for non-
teachers. Add one more filter, applied for every authenticated non-admin user (and for anonymous
users too, since course browsing is currently `AllowAny` — an anonymous visitor should see only
global, published courses, never a private org's catalog):

```python
if not (user.is_authenticated and user.has_role_or_above('admin')):
    queryset = scope_to_organization(queryset, user if user.is_authenticated else AnonymousOrgUser)
```

(Exact anonymous-user handling: `AnonymousUser` has no `organization_id` attribute, so the real
implementation branches on `user.is_authenticated` and passes a value with `organization_id =
None` for anonymous requests — equivalent to "sees only global courses." The plan will spell out
the literal code; this spec fixes the behavior, not the exact one-liner.)

**Free consequence — enrollment:** `CourseViewSet.enroll` (`apps/courses/views.py:107`) fetches
the course via `self.get_object()`, which DRF filters through `get_queryset()`. Once
`get_queryset()` is org-scoped, a student attempting to enroll in another organization's private
course slug gets a 404 from `get_object()` itself — no separate enrollment-time guard needed.
The plan must add a test proving this (attempt enroll on a cross-org private course → 404), but
no new application code beyond the `get_queryset()` change above.

## 7. `CertificateViewSet.get_queryset()` + inheritance audit

**`get_queryset()` change** (`apps/certificates/views.py:54-59`): today, `if
user.has_role_or_above('teacher'): return qs` (unfiltered — the confirmed leak). Change to a
three-way branch:

```python
if user.has_role_or_above('admin'):
    return qs
if user.role == User.ROLE_TEACHER:
    return scope_to_organization(qs, user, org_field='course__organization')
return qs.filter(student=user)
```

(`has_role_or_above('teacher')` is true for teacher, admin, *and* superadmin, since it's a
`>=` hierarchy check — the fix must check admin-or-above first and teacher-exactly second, not
reuse the original `has_role_or_above('teacher')` condition, or admin/superadmin would
incorrectly fall into the scoped branch.)

**Inheritance audit (read-only investigation, part of this plan's tasks, not a blanket fix):**
walk every app whose `get_queryset()` scopes by "my enrollment" / "my course" rather than a
platform-wide list — `progress`, `quizzes`, `assignments`, `lessons`, `modules`, `chat` (room
membership), `schedule`, `attendance`, `polls`, `gamification`, `labs`. For each: confirm (cite
the exact `get_queryset()` or permission check) that it can only ever reach objects tied to a
course/enrollment the requesting user already legitimately has, which — once `Course` is
correctly scoped — means it can never surface another organization's data, because the user
could never have gotten an enrollment in an out-of-scope private course in the first place
(§6's free consequence). Document each app's finding in the plan's ledger. Any app where this
reasoning breaks down (e.g. an endpoint that lists by ID range, or trusts a client-supplied
course/enrollment ID without checking ownership) is a **named Phase 2 finding**, not fixed here.

## 8. Testing

**Two-organization fixture**, added once and reused by every new test in this plan:

```python
@pytest.fixture
def two_orgs(db):
    org_a = Organization.objects.create(name='Org A', slug='org-a')
    org_b = Organization.objects.create(name='Org B', slug='org-b')
    teacher_a = User.objects.create_user(email='teacher.a@test', role='teacher', organization=org_a, ...)
    student_a = User.objects.create_user(email='student.a@test', role='student', organization=org_a, ...)
    teacher_b = User.objects.create_user(email='teacher.b@test', role='teacher', organization=org_b, ...)
    student_b = User.objects.create_user(email='student.b@test', role='student', organization=org_b, ...)
    return SimpleNamespace(org_a=org_a, org_b=org_b, teacher_a=teacher_a, student_a=student_a,
                            teacher_b=teacher_b, student_b=student_b)
```

Required assertions (each against both `Course` and `Certificate`):

- A private (org-scoped) course/certificate belonging to Org A never appears in Org B's
  teacher/student list response.
- Direct-by-ID/slug access (`GET /courses/<slug>/`, `GET /certificates/<id>/`) to Org A's private
  object from an Org B teacher/student returns 404 — defense in depth, not just a list-view fix.
- A global (`organization=None`) course/certificate appears in *both* orgs' lists.
- Enrolling in Org A's private course as an Org B student returns 404 (§6's free consequence).
- `admin`/`superadmin` list/detail responses are unchanged — same rows visible before and after
  this plan, from both orgs' admin accounts.
- A user with `organization=None` (teacher or student) sees only global rows, never "everything."

## 9. Migration & rollout note (explicit behavior change, not a regression)

The `Course.organization` backfill defaults every existing row without an assignable instructor
organization to `organization=NULL` — i.e. global. Nothing existing becomes newly invisible on
deploy. What *does* change, intentionally: any teacher currently relying on seeing certificates
or courses outside their own organization loses that access once their organization is set and
those objects have an organization set. This is the fix this plan exists to make, not a
regression to avoid — call it out explicitly in the plan's PR description and this doc, per the
brainstorm discussion, rather than treating it as a risk to mitigate away.

## 10. Open items carried to a future Phase 2 (not blocking this plan)

- Whatever the §7 inheritance audit names as a real gap.
- `AnalyticsViewSet.dashboard`'s platform-wide counts, confirmed leaking to any teacher (§2).
- `apps/library`'s org-scoping pattern is correct today but lives entirely separately from
  `org_scoping.py` — worth a follow-up consolidation once Phase 2's scope is known, not now
  (premature to refactor a working pattern before a second real consumer exists beyond
  `Course`/`Certificate`).
- No UI exists yet for an admin to see "which organization is this course/certificate scoped
  to" at a glance in the Admin Console Slice 1 pages built last session — a small, natural
  follow-up once this phase's data model lands, not part of this plan (those pages are
  admin-only and admin already sees everything, so it's a display-clarity nicety, not a
  correctness gap).
