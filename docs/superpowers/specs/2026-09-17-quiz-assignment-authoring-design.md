# Quiz + Assignment Inline Authoring — Design

**Source:** user-supplied "Course Builder End-to-End Completion" prompt, §2–§4 only
(quiz authoring, assignment authoring, server-side completeness validation). The other
22 sections of that prompt (pricing/settings, content-type completion, readiness/publish
gate, upload validation, ordering, prerequisites, soft-delete, duplication, autosave,
concurrency) are out of scope — each is its own future slice.

**Audited against:** `fix/lessons-video-upload-crash` branch, 2026-09-17. No new model
fields or migrations are needed — every field this slice touches already exists on
`Quiz`, `Question`, `Assignment`.

## Where the source prompt's assumptions don't match this codebase

The prompt was written generically and assumes backend capabilities that don't exist
here. Per this repo's own rule ("don't invent fields/APIs — inspect first, choose the
smallest architecture-compatible implementation, document what can't be done"):

- **"Multiple select" question type** — `Question.TYPE_CHOICES` has no multi-answer
  type, and `QuizAttempt.calculate_score()` only ever credits a single matching option.
  Building this would mean inventing a new question type *and* new scoring logic —
  deferred. This slice's inline editor supports the four types that already work
  end-to-end: `multiple_choice`, `true_false`, `short_answer`, `fill_blank`.
- **Assignment `submission_type` (file/text/link)** — no such field exists;
  `AssignmentSubmission` already accepts `text_submission` and `file` simultaneously,
  with no "link" concept anywhere. Not built. `allowed_file_types` (existing field)
  still gates what a file submission may be.
- **Separate `Rubric` model with "points per criterion"** — rubric is a `JSONField`
  dict on `Assignment` (`{criterion: {description, max_points}}`). The UI edits that
  dict as a list of rows; no new model.

## A gap the source prompt didn't know about, found during the audit

`QuestionViewSet` exists (`apps/quizzes/views.py`) but **has no live URL** —
`apps/quizzes/urls.py` registers it, but that file isn't included anywhere in
`config/urls.py` (only in a dead commented-out block). `config/api_router.py`, the
router that's actually mounted at `/api/v1/`, never imports `QuestionViewSet`. Today
there is no way to create/edit/delete a quiz question over HTTP at all. Existing tests
in `apps/quizzes/tests.py` work around this by instantiating `QuestionViewSet` directly
via `APIRequestFactory` against a fake URL. This slice adds the real nested route.

## Scope boundary: what "server-side completeness validation" means here

The source prompt's §4 also says "a quiz lesson must contain at least one valid
question" should be enforced through "the existing lesson create/update flow." Doing
that literally would block saving a lesson shell before its questions exist — which
contradicts §2's own requirement that an empty quiz must be *visibly flagged*
(`"0 questions — incomplete"`), implying it's allowed to exist in that state during
authoring. Blocking *publish* on an incomplete quiz is a course-readiness concern
(source prompt §9–10), not a lesson-save concern, and needs a readiness-validator
slice this session hasn't been asked to build. This slice therefore:

- Enforces validation **at the field/record level** — a `Question` or `Assignment`
  saved through the API must itself be internally valid (a multiple-choice question
  needs ≥2 options with exactly one marked correct; a short-answer question needs a
  non-blank correct answer; an assignment's rubric entries need a description and a
  positive `max_points`; etc.). This is real "never trust client validation alone"
  enforcement, at the layer that actually owns those rules.
- Does **not** block saving a `Lesson` because its linked quiz currently has zero
  questions, or because a `content_type='assignment'` lesson has no `Assignment` row
  yet. It surfaces that state as a visible, non-blocking "incomplete" indicator on the
  builder's lesson card instead, computed from `Lesson.quiz_question_count` /
  `Lesson.assignment_id` (new read-only serializer fields).
- Leaves the publish-time hard gate ("course cannot publish with an empty quiz") for
  the course-readiness-validator slice, which is a separate, not-yet-scheduled task.

## What gets built

1. `QuestionViewSet` gets a real nested route:
   `POST/GET /api/v1/quizzes/<quiz_id>/questions/`,
   `GET/PATCH/PUT/DELETE /api/v1/quizzes/<quiz_id>/questions/<id>/`.
2. `QuestionCreateSerializer.validate()` enforces type-appropriate shape (see above).
3. Teachers who manage a quiz's course can read `correct_answer`/`rubric` on questions
   (needed to edit an existing question) — students still never see them; the existing
   `QuestionSerializer` (no answer fields) still backs every other reader.
4. `AssignmentCreateUpdateSerializer` gets `validate_rubric` / `validate_allowed_file_types`
   / `validate_max_file_size_mb` / a cross-field `late_submission_deadline > due_date`
   check.
5. `LessonListSerializer` / `LessonDetailSerializer` gain `quiz_id`,
   `quiz_question_count`, `assignment_id` (read-only, `None` when unlinked) so the
   builder can render the incomplete-state badge from the course's existing single
   load, no extra round trip.
6. `templates/teach/builder.html`: quiz-settings panel + inline question editor;
   assignment-settings panel + rubric row editor; "N questions — incomplete/complete" /
   "Assignment not configured" badges on lesson cards. Reuses this template's existing
   raw-Tailwind form markup style (it doesn't use `.al-field`/`partials/form_field.html`
   today — new sections match what's already there rather than mixing conventions
   within one file).

## Explicit non-goals (future slices)

Publish-time readiness gate, course pricing/settings modal, additional lesson content
types (doc/slides in the dropdown, code/interactive honesty pass), drag-and-drop
ordering, module prerequisites UI, soft-delete, duplication fix (quiz/assignment aren't
copied today), autosave/concurrency locking.
