# Course Readiness + Publish Gate — Design

**Source:** user-supplied "Course Builder End-to-End Completion" prompt, §9–§10 only
(course readiness checklist, publish gate). This is the explicit follow-on slice named
as a non-goal in `docs/superpowers/specs/2026-09-17-quiz-assignment-authoring-design.md`
("Leaves the publish-time hard gate ... for the course-readiness-validator slice").
The other sections of that original prompt (pricing/settings UI, remaining content-type
completion, upload validation, ordering, prerequisites, soft-delete, duplication,
autosave, concurrency) remain out of scope — each is its own future slice.

**Audited against:** `main` @ `42aaa11` (post quiz-assignment-authoring merge),
2026-09-17. No new model fields or migrations are needed — every field this slice reads
already exists on `Course`, `Module`, `Lesson`, `Quiz`, `Assignment`.

## Where the source prompt's assumptions don't match this codebase

- **"Module publication state is valid"** — the prompt's §9 groups this under course
  readiness. There is no meaningful "invalid" module publication state to check
  (`Module.is_published` is a plain boolean with no dependent constraints) — the only
  real per-module check is "has at least one active lesson." Whether an unpublished
  module actually stays hidden from learners (the prompt's separate §15) is unrelated
  to readiness computation and out of scope here.
- **Per-content-type completeness for `interactive`/`code`** — these two content types
  have no dedicated backend fields at all today (confirmed: `Lesson` has real fields for
  every other type — `video_url`/`video_file`, `pdf_file`, `epub_file`, `doc_file`,
  `slides_file`, `audio_file` — but `interactive` and `code` fall back entirely to the
  generic `content` text field). Per this repo's "don't invent fields for UI appearance"
  rule, this slice treats them exactly like `text`: complete when `content` is non-blank.
  A future slice that gives these types real structure (embed URL, starter code +
  language) should update this rule alongside adding those fields.
- **Paid-course price validation "at minimum inspect and enforce"** — already enforced.
  `CourseCreateUpdateSerializer.validate()` (`apps/courses/serializers.py:213-224`)
  already rejects `is_free=False` with `price <= 0` at course-save time. The readiness
  check re-verifies this defensively (covering any row that predates that validation,
  or that was written by a path that bypasses the serializer) rather than assuming it
  can never be wrong.

## Scope decisions

- **Gate scope: publish-only, not lesson-save.** Teachers can save incomplete lessons
  freely while building a course — a half-written quiz lesson with zero questions saves
  fine, same as today. The readiness validator only blocks the course-level `publish`
  action. This matches the quiz-assignment slice's own precedent (empty quizzes are
  visibly flagged, not save-blocked) and avoids disrupting incremental authoring, which
  is how every teacher actually uses this builder.
- **`interactive`/`code` lessons:** treated like `text` — non-blank `content` is
  "complete." See above.
- **Live readiness endpoint, not publish-error-only.** A new read-only
  `GET /api/v1/courses/<slug>/readiness/` action lets the builder show a persistent
  checklist while the teacher works, not just after a failed publish attempt. Both this
  endpoint and the `publish` action call the same underlying function, so there is
  exactly one place the rules live.
- **Response shape is new, not forced into the generic DRF error convention.** This
  isn't field-level validation (`{detail, field_errors}` from
  `utils.exceptions.custom_exception_handler`) — it's a structured, multi-item report
  spanning course/module/lesson. Custom `@action`s in this codebase already return their
  own plain-dict shapes (see `CourseViewSet.analytics`); this one returns
  `{"ready": bool, "errors": [{"code", "module", "lesson", "message"}, ...]}`, matching
  the original prompt's own example structure.

## What gets built

1. **`apps/courses/readiness.py`** (new file, mirrors the existing
   `apps/courses/analytics.py` pattern — a plain function, not a class-based rule
   framework; 11 static per-content-type rules don't need runtime extensibility).
   `build_course_readiness(course) -> dict` returns `{"ready": bool, "errors": [...]}`.
   Walks `course.modules.filter(is_active=True)` → each module's
   `lessons.filter(is_active=True)`, applying one check per lesson keyed by
   `content_type` via a small dict dispatch, plus module- and course-level checks:
   - `video`: `video_url` or `video_file` present
   - `pdf` / `ebook` / `doc` / `slides` / `audio`: the matching file field present
   - `text` / `interactive` / `code`: `content` non-blank
   - `quiz`: a linked `Quiz` exists and `quiz.question_count >= 1` (reuses the
     `question_count` property already on `Quiz`)
   - `assignment`: a linked `Assignment` exists (its own serializer already guarantees
     valid internal shape at save time — see the quiz-assignment slice's Task 2/4)
   - module-level: every active module has ≥1 active lesson
   - course-level: `is_free=False` requires `price > 0`
   Each failing check appends one entry:
   `{code, module, module_id, lesson, lesson_id, message}`. `module`/`lesson` are titles
   (human-readable display); `module_id`/`lesson_id` are the actual UUIDs (stable
   identifiers the builder UI uses to scroll to and open the right element — titles alone
   aren't unique, so they can't drive click-to-navigate). `lesson`/`lesson_id` are `null`
   on module- and course-level errors.
2. **`GET /api/v1/courses/<slug>/readiness/`** — new `@action(detail=True,
   methods=['get'])` on `CourseViewSet`, `CanManageCourse` permission (same class already
   used for `publish`/`archive`/`duplicate` on this ViewSet). Returns
   `build_course_readiness(course)` directly.
3. **`CourseViewSet.publish`** (`apps/courses/views.py:230-245`) — modified to call
   `build_course_readiness(course)` first. If not ready: return
   `Response({"ready": False, "errors": [...]}, status=400)` and do not touch
   `course.status`/`published_at`/write an `AuditLog` row. If ready: unchanged existing
   behavior.
4. **Builder UI** (`templates/teach/builder.html`, near the existing course
   title/status header at the top of the page): a readiness checklist panel, fetched
   from the new endpoint on page load and re-fetched after any lesson/quiz/assignment
   save. Shows complete vs incomplete items grouped by module, a "Publish-ready" vs "N
   issues" summary state, and (where the builder's existing module/lesson expand/collapse
   state allows) a click target that scrolls to and opens the offending module/lesson.
   The Publish button's own click handler surfaces the same 400 response inline if a
   race lets an issue slip through between the last checklist fetch and the click.

## Explicit non-goals (future slices)

Module-publication learner-visibility enforcement (source prompt §15 — whether
`is_published=False` actually filters student querysets is a separate, pre-existing
concern this slice doesn't touch), course pricing/settings modal UI (§5 — fields already
exist, just not exposed in the create/edit form), remaining lesson content-type dropdown
exposure and real `interactive`/`code` structure (§6, §8), per-content-type upload
validation (§11), drag-and-drop ordering (§12–13), module prerequisites UI (§14),
soft-delete (§16), course duplication fixes (§17), autosave/concurrency locking
(§18–19).
