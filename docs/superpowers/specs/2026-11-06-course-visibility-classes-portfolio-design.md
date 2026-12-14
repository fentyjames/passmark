# Course visibility, open classes and teacher portfolio — design

Date: 2026-11-06 · Status: draft for owner approval

## 1. Why

PassMark serves school pupils **and** college/university students **and** any adult who
wants to learn (e.g. a graduate taking "Digital Literacy Essentials"). Today the platform
is built around institutions: a teacher's course is visible only inside the teacher's
school, only a super admin can price a course, a class must belong to an institution,
only brand-new PIN children can join a class, and a teacher who enrols in someone else's
course has nowhere to see it.

Goal: one platform where

- professors and teachers (including **independent** teachers with no institution) can
  offer free or paid courses to the public, to professionals, to their institution, to a
  class, or privately;
- any learner can enrol in open courses without joining a class, and can join several
  classes;
- teachers can teach and learn at the same time;
- teachers see distinct-student totals per class, per course, and across their portfolio.

## 2. Goals, non-goals, anti-goals

**Goals** — the six slices in §5.

**Non-goals (this initiative)**
- Teacher revenue/payout analytics (finance stays capability-gated; analytics are
  enrolment counts only).
- Linking another institution's course to a class (class courses stay same-organisation).
- Multiple instructors / co-teachers per course.
- A marketplace (ratings, search ranking, recommendations changes) beyond catalogue tabs.

**Anti-goals (failure even if it "works")**
- Any course content (lessons, quizzes, assignments, live sessions, discussions,
  certificates, AI/RAG) leaking to a user the new visibility rule doesn't admit — or a
  public course's lessons 404ing for a learner who enrolled in it.
- Bypassing payment verification, admissions review, or the paid-lesson lock.
- A teacher widening a course's audience or setting a price without the configured
  approval.
- A class teacher seeing another institution's data about a learner beyond the
  learner's name and display identifier.
- Breaking PIN children, the waiting gate, or existing enrolments.

## 3. Constraints (from the codebase, CLAUDE.md §0)

- Enrolment stays in `CourseViewSet.enroll` → `finance.initial_enrollment_status` →
  `admissions.initial_admission_status`. Lesson gating stays in `finance/access.py`.
- Class placement stays in `class_enrolment.place_in_class`; class authority stays in
  `class_access.py` (`class_for_actor_or_404`).
- Audit of admin decisions only via `record_admin_action`.
- Policy lives in `runtime_config` (changed only via `set_overrides()`), shown on the
  System configuration page (platform-config access rules unchanged).
- SQLite dev/CI; UUID PKs; `makemigrations --check`; i18n for every string; `--t-*` tokens;
  Tailwind rebuild + `?v=` bump when utilities change.

## 4. The model

### 4.1 Course visibility (`Course.visibility`)

| Value | Who can see the course and its content | How you get in |
|---|---|---|
| `institution` (default for courses with an organisation) | members of the course's organisation (today's rule) | self-enrol if `is_self_enrollment` |
| `public` | everyone, including anonymous catalogue browsing | self-enrol |
| `professional` | same as `public` | self-enrol; listed under a "Professional courses" catalogue tab |
| `private` | instructor, admins in scope, and people already enrolled | an invite link (`Course.invite_code`, join-code alphabet, regenerable) |
| `class_only` | instructor, admins in scope, and accepted members of a class that links the course | class placement only (no self-enrol) |

Always visible regardless of value (unchanged carve-outs): the course's instructor,
superadmin, org-less (platform) admins; institution admins for their organisation's
courses. Drafts stay hidden from non-teachers as today. A learner with a live (not
dropped/rejected) enrolment always keeps access, so narrowing a course's visibility later
never strands someone who enrolled or paid; it only stops new people from finding it.

**One rule, one place.** New `apps/courses/visibility.py`:
- `visible_courses_q(user, prefix='')` → a `Q` over `<prefix>course` rows.
- `visible_courses(user)` → queryset; `can_see_course(user, course)`.

Every call site that today scopes course-dependent data by
`scope_for_user(..., org_field='…course__organization')` /
`get_scoped_course_or_404` (≈40 sites in courses, lessons, modules, quizzes, assignments,
attendance, schedule, livestreams/access, certificates, gamification, polls, ai_tutor,
recommendations, admissions) switches to the helper. Finance *reports* keep org scoping
(they are staff views of money, not course access). A regression test parametrised over
every content endpoint asserts: public course → outsider can read after enrolling;
institution course → outsider 404; class_only → non-member 404, member 200.

**Migration** (data-preserving): courses with `organization IS NULL` → `public` (today
they are visible to everyone); all others → `institution`. Behaviour is unchanged on day 1.

### 4.2 Approval policy (`runtime_config` section `courses`)

```
approval:
  public:       none | institution_admin | platform     (default platform)
  professional: none | institution_admin | platform     (default platform)
  paid:         none | institution_admin | platform     (default platform)
teacher_pricing: off | on                                (default on)
independent_classes: off | on                            (default on)
```

- `institution_admin` = an admin of the course's organisation **or** platform staff;
  `platform` = superadmin or org-less admin. An independent teacher's course always uses
  `platform` when a level asks for `institution_admin`.
- Narrowing the audience (to `institution`/`private`/`class_only`) or making a course free
  never needs approval.
- `teacher_pricing: off` restores today's rule exactly (only a super admin prices).
- Super admins acting directly keep today's immediate effect (no request created).

**Requests.** New model `CourseChangeRequest` (course, requested_by, `visibility`,
`is_free`, `price`, `currency` — only the requested fields set, status
`pending/approved/rejected/withdrawn`, reviewer, reason, timestamps). At most one pending
request per course (a new one replaces the old, which becomes `withdrawn`). The course's
live values don't change until approval; approval applies the fields through a service in
`apps/courses/approvals.py` (row lock, 409 on a decided row — same shape as
`admissions.decide`), audited (`COURSE_CHANGE_APPROVE/REJECT`). Price changes reuse the
serializer's existing currency normalisation (SLL→SLE). Requester gets an in-app
notification on decision.

**Where teachers see it:** the course settings modal (`teach/courses.html`) shows the live
value, any pending request and its status, and a reason on rejection.
**Where approvers see it:** new `/admin-tools/course-approvals/` queue (filters: kind,
status; one-row filter bar like users/exam-bank), scoped by the approver rules above.

### 4.3 Eligibility (`Course.min_level` / `Course.max_level`)

Same codes and semantics as quizzes (`levels.CLASS_LEVELS`, blank = open). Reuse:
`levels.course_level_q()` (generalise `quiz_level_q`). Only `student`/`guest` with a known
effective level are restricted (an adult with no level, a teacher, a parent are not) —
targeting, not a security boundary. Enforced in `enroll` (400, code `level_not_eligible`);
the catalogue **shows** the course with a "For <levels>" badge and a disabled Enrol button
for an ineligible learner. Class placement ignores it (the teacher chose the class).

### 4.4 Classes for everyone

- **Independent teachers.** An active `teacher` with no organisation may create classes when
  `independent_classes` is on. The first class creates a personal workspace organisation
  (`institution_type='independent'`, name "<Teacher name> (independent)", no code) and sets
  the teacher's `organization` to it; its own academic year is created automatically.
  This keeps every existing `class_access`/org-isolation check working unchanged (no
  nullable `ClassArm.organization`). The teacher's existing org-less courses migrate to
  that organisation with `visibility='public'` so nothing they offered disappears.
- **Class subject.** `ClassArm.subject` (CharField, blank). Grade level stays required
  (tertiary `COLLEGE`/`UNI` levels exist).
- **Existing accounts join by code.** New `POST /api/v1/join/member/` (authenticated, any
  active learner incl. teachers) → `place_in_class(None, arm, user, status=pending)`;
  same wrong-code throttle and per-class pending cap as `JoinView`. Acceptance through the
  existing waiting list. The learner's own `organization` never changes. Joining from a
  different organisation is allowed; the class teacher sees only `display_identifier`,
  name and in-class data for such members, and cannot reset their password or edit their
  profile (`class_access` already limits PIN resets to same-org PIN children).
- A learner may be in several classes (already allowed by `unique_together`); the
  "refuse a PIN child already in another class" rule below admin is unchanged.
- **Nudge, not a rule.** A teacher with no class sees a "Create your first class" card on
  the teaching dashboard. Nothing is blocked.

### 4.5 Teach and learn ("My learning")

- The dashboard for teacher/admin roles gets a two-tab switch: **Teaching** | **My
  learning** (`.al-seg`). My learning renders the existing student partial from
  `/api/v1/enrollments/student_summary/` (already filters `student=user`). Last tab per
  user via `Auth.userKey('al-dash-mode')`. Tab appears only if the user has ≥1 enrolment.
- A course's instructor can't enrol in their own course (400 `own_course`).
- Sidebar: "My learning" link for teachers → `/dashboard/?mode=learning`.

### 4.6 Teacher analytics

Extend `teaching_summary` (one endpoint, constant query count):
- `portfolio`: distinct students across all the teacher's classes **and** courses (union of
  user ids, excluding dropped/rejected), counts of courses by visibility, free vs paid,
  classes count.
- `classes[]`: per class — accepted members, pending, distinct students, linked courses.
- `courses[]`: per course — distinct active learners, split `via_class` vs
  `self_enrolled`, pending admissions, pending payments (count only), completion rate
  (existing).
- New "Portfolio" panel on `/teach/` with those numbers + per-class and per-course tables
  (`.al-col-lo` for secondary columns, table→cards on phones). CSV export reusing the
  existing analytics export pattern.

## 5. Slices (one PR each, in order)

1. **Visibility core** — field + migration, `visibility.py`, switch all call sites,
   catalogue tabs (All / Professional), private invite links, class_only. Biggest risk;
   the parametrised access test is the gate.
2. **Approval policy + teacher pricing** — runtime_config section, `CourseChangeRequest`,
   service, queue page, settings-modal status.
3. **Eligibility targeting.**
4. **Classes for everyone** — independent workspace orgs, subject, member join by code.
5. **My learning.**
6. **Teacher analytics.**

Each slice: tests first for its rules, `pytest -k` subset for touched areas plus the
visibility access test, `makemigrations --check`, catalogs regenerated, Tailwind rebuilt if
utilities change, checked in Chrome against the dev server.

## 6. Calls I made (owner can override)

- `professional` = public access + its own catalogue tab (not a different access rule).
- Private courses use an invite link rather than the teacher adding people by hand.
- Independent teachers get a personal workspace organisation rather than nullable class
  organisations (keeps isolation code intact).
- Default approvals: public, professional and paid all need platform staff approval;
  teacher pricing on. Setting `teacher_pricing: off` gives today's behaviour.
- Ineligible courses are shown with a badge, not hidden.
- Learners from another institution may join a class; the teacher sees only name +
  identifier.
- No revenue in teacher analytics.
- Work branches off `feat/dashboards-levels-icons` (it carries the COLLEGE/UNI levels this
  relies on) — or off `main` once that branch merges.

## 7. Left to the builder

Exact UI copy and layout, field ordering in the modal, notification wording, index
choices, how call sites are batched within slice 1, test file names.
