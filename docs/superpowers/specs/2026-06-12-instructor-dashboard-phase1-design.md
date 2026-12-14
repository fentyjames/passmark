# Instructor Teaching Workspace — Phase 1 Design

**Date:** 2026-06-12
**Status:** Approved by user (scope + approach confirmed via Q&A)
**Stack:** Django 5 templates + Alpine.js + Tailwind CDN + DRF (existing project stack; see `DESIGN_SYSTEM.md`)

## 1. Problem

The platform has no instructor-facing UI. `/dashboard/` is entirely student-centric and the only
teacher page is `/live/host/`. Meanwhile the backend already supports much of the teaching
workflow (course CRUD, publish/archive, per-course analytics, enrollment approve/suspend,
assignment grading, quiz grading, livestreams, schedule, chat, labs). Instructors need a unified
teaching command center.

## 2. Approach (chosen)

A **dedicated `/teach/` workspace**: a multi-page instructor hub built in phases. Existing
platform features (live host, chat, labs, calendar, library, AI tutor, attendance, polls,
conference) are integrated via deep links and contextual links — not rebuilt.

Backend scope: **fix teacher-visibility gaps + add key new endpoints**. Heavy new models
(rubric builder UI, content versioning, scheduled release, plagiarism, office hours, AI
generators, report exports beyond roster CSV) are deferred to later phases.

Rejected alternatives:
- *Single tabbed mega-dashboard at `/dashboard/`* — one huge template, hard to keep fast/maintainable.
- *Full spec in one pass* — months of work before anything ships; huge verification surface.

## 3. Access & navigation

- All `/teach/` pages require `role ≥ teacher` (client-side gate consistent with existing pages:
  redirect to `/dashboard/` with a toast when `Auth.getUser().role` is below teacher; API
  endpoints enforce real permissions server-side via `IsTeacherOrAbove` / instructor ownership).
- Base nav gains a **"Teach"** item rendered only when the app shell's `userRole` is
  `teacher | admin | superadmin` (the shell already exposes `userRole`).
- `/dashboard/` keeps its student view; teachers additionally see a slim banner linking to `/teach/`.

## 4. Pages

### 4.1 `/teach/` — Instructor Dashboard
- **Summary cards:** active (published) courses, total enrolled students across my courses,
  pending grading count, upcoming sessions (next 7 days: livestreams + calendar events).
- **Grading queue preview:** 5 oldest ungraded submissions (assignment + quiz) with course,
  student, age; links to `/teach/grading/`.
- **My Courses:** cards with status chip (draft/published/archived), enrollment count, average
  progress, quick actions: Builder, Students, Publish/Unpublish, Edit.
- **Upcoming classes:** merged list of scheduled livestreams + calendar events; "Start live
  class" deep-links to `/live/host/`.
- **Recent student activity feed:** newest lesson discussions, submissions, and enrollments
  across my courses (from `teaching_summary`).
- **Quick actions panel:** New course, Start live class, New assignment, Grading queue.
- **Integration tiles:** Live, Chat, Labs, Calendar, Library, AI Tutor, Attendance, Polls.

### 4.2 `/teach/courses/` — Course Manager
- Lists **all** my courses including drafts (`GET /api/v1/courses/mine/`).
- Create course via modal (title, short/long description, category, level, language, is_free).
- Edit metadata inline/modal (`PATCH /courses/{slug}/`).
- Publish / Unpublish / Archive / Duplicate actions.
- Search + status filter.

### 4.3 `/teach/courses/<slug>/builder/` — Curriculum Builder
- Module list with create/rename/delete and order up/down controls.
- Per module: lesson list with create/edit/delete and reorder; per-lesson publish toggle.
- Lesson editor supports all 9 existing content types (`video, text, quiz, assignment,
  interactive, code, pdf, audio, ebook`), file uploads (video/PDF/EPUB/audio via multipart),
  rich-text content, summary, transcript, duration.
- **Preview** opens `/lessons/<uuid>/` (existing player) in a new tab — teachers can already
  view unpublished content.

### 4.4 `/teach/grading/` — Grading Queue
- Unified queue of ungraded **assignment submissions** (status `submitted`/`late`) and
  **quiz attempts needing manual grading** across my courses; filter by course and type.
- Grade panel: score, per-criterion rubric scores (existing `rubric_scores` JSONField, driven
  by the assignment's `rubric` JSON), feedback text → existing `grade` actions.
- **Return for revision:** new `return_for_revision` action sets submission status to
  `returned` with feedback (status choice added if absent).

### 4.5 `/teach/courses/<slug>/students/` — Students
- Roster from enrollments of my course: student name/email, status, progress %, enrolled date,
  last accessed.
- Approve pending / suspend active enrollments (existing actions, with new permission guard).
- Link to `/chat/` for messaging; client-side CSV export of the roster table.

## 5. Backend changes

All in existing apps; no new Django apps. New/changed endpoints get pytest API tests.

1. **`CourseViewSet`** (`apps/courses/views.py`)
   - `GET /courses/mine/` — list action returning the requesting teacher's courses (all
     statuses) with per-course stats: enrollment counts by status, average progress, lesson
     count, pending submission count. Admin sees all courses. `IsTeacherOrAbove`.
   - `GET /courses/teaching_summary/` — dashboard aggregate: summary-card counts, 5-item
     grading queue preview, recent activity (latest 10 of: discussions, submissions,
     enrollments in my courses), upcoming events (7 days of livestreams + calendar events).
     `IsTeacherOrAbove`.
   - `POST /courses/{slug}/unpublish/` — back to draft. Same `CanManageCourse` guard as publish.
   - `POST /courses/{slug}/duplicate/` — deep-copies course (new slug `-copy[-n]`, status
     draft, requesting user as instructor) with modules and lessons (FileFields referenced,
     not re-uploaded). Returns the new course.
2. **`EnrollmentViewSet`** — teachers see enrollments for courses they instruct (in addition
   to their own student rows); `approve`/`suspend` restricted to the course's instructor or
   admin+. Add `course` filter usage on the roster page.
3. **`AssignmentSubmissionViewSet`** — queryset extended so teachers see submissions for their
   courses; add `status` + assignment-course filters; new `POST .../return_for_revision/`
   action (instructor/admin only) setting status `returned` + feedback. Verify/extend STATUS
   choices to include `returned`.
4. **Routing for authoring viewsets** (the gap found in review): `ModuleViewSet`
   (`apps/modules/views.py`) and nested `LessonViewSet` (`apps/lessons/views.py`) exist but are
   **unrouted**. Register nested routes `courses/{slug}/modules/` and
   `courses/{slug}/modules/{id}/lessons/` as plain `path()` entries mapping viewset actions
   (`as_view({'get': 'list', 'post': 'create'})` etc.) — no new dependency. Ensure
   write-permission = course instructor or admin; ensure multipart upload works for lesson files.
5. **Quiz grading queue source:** quiz attempts pending manual grading exposed via existing
   `QuizAttemptViewSet` extended with a teacher-visibility queryset + `pending_grading` filter
   (implementation may fold this into `teaching_summary` for the dashboard preview).

## 6. Frontend structure

- New templates: `templates/teach/index.html`, `teach/courses.html`, `teach/builder.html`,
  `teach/grading.html`, `teach/students.html`; URL routes added in `config/urls.py` with the
  existing `page()` helper (slug/uuid kwargs passed through where needed).
- Each page is a self-contained Alpine component following the existing dashboard pattern
  (`Auth.apiFetch`, skeleton loaders, empty states, `al:toast` events, `card-hover` /
  `bg-surface` design tokens). No new JS frameworks; shared helpers only if duplication
  emerges across pages.
- Builder uploads use `XMLHttpRequest`/`fetch` with `FormData` and a progress bar.
- Responsive per `DESIGN_SYSTEM.md`; keyboard accessible (focusable actions, aria labels,
  Esc-closable modals); works in all 3 themes.

## 7. Out of scope (later phases, surfaced as disabled/teaser tiles or omitted)

Gradebook page + grade export, analytics page (watch stats, reading stats, at-risk students,
bottlenecks), content versioning, scheduled content release, rubric builder UI, plagiarism,
office hours scheduling, AI teaching-assistant generators (summaries/quizzes/rubrics/
flashcards), notebook-assignment review workflow, accreditation reports, learning paths and
prerequisites, course import/export files, discussion-forum moderation beyond existing
lesson-discussion accept/delete.

## 8. Testing & verification

- **pytest:** API tests for `mine`, `teaching_summary`, `unpublish`, `duplicate`, enrollment
  teacher visibility + guarded approve/suspend, submission teacher visibility +
  `return_for_revision`, module/lesson authoring routes (create/update/reorder/delete,
  permission denied for students/non-owner teachers).
- **Playwright smoke (`teach_verify.py`):** login as demo teacher (`seed_demo_accounts`),
  walk all 5 pages, create a draft course, add module + text lesson, publish/unpublish,
  grade a seeded submission, approve a pending enrollment, check nav gating (student sees no
  "Teach" item and is redirected).
- **`page_sweep.py`** updated with the new pages.
- All existing suites stay green (pytest 186+, sweeps).

## 9. Risks / notes

- `UserViewSet.get_permissions()` ignores per-action `permission_classes` (known footgun) —
  new teacher endpoints live on course/enrollment/submission viewsets, not UserViewSet.
- Duplicate-course slug collisions handled with a numeric suffix loop.
- Orphan dev servers on stale ports serve old templates — restart before verifying.
- `teaching_summary` must aggregate with `select_related`/`prefetch_related` and capped list
  sizes to stay fast on SQLite.
