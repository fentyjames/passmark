# Standalone Exam Quizzes & Bank Importer (`apps/quizzes`)

`apps.quizzes` delivers course-independent topic drills, timed subject tests, and school/cohort assessments across **PassMark Online**, integrated with the West African examination taxonomy (`apps.exambank`) and subscription entitlements (`apps.billing`).

---

## 1. Key Capabilities

- **Standalone Exam Taxonomy:** Every `Quiz` and `QuestionBank` is classified directly by:
  - `exam_type`: `WASSCE`, `BECE`, `NPSE`, `JAMB`, `NECO`, or `CUSTOM`
  - `country`: `SL`, `NG`, `GH`, `WA`, or `INTL`
  - `subject` & `topic`
  - `access_tier`: `free` (open to all signed-in candidates) or `premium` (checked against `apps.exambank.services.entitlements.decide` for an active subscription, attempt pack, voucher grant, or institution policy)
  - `organization` (`NULL` for platform-wide quizzes; set for school-scoped quizzes) and optional `target_group` (`accounts.Group` cohort assignment)
- **7 Supported Question Types (`Question.QUESTION_TYPES`):**
  1. `multiple_choice` — Single or multi-option MCQ with `QuestionOption` records
  2. `true_false` — Boolean choice
  3. `short_answer` — Case-normalized text match with optional manual override
  4. `fill_blank` — Cloze / blank completion
  5. `matching` — Prompt-to-answer pair matching
  6. `essay` — Long-form response queued for teacher/admin rubric grading
  7. `code` — Code snippet response
- **1-Click ExamBank Import:** Teachers and admins can populate any quiz directly from published `ExamQuestion` past-paper items (`POST /api/v1/quizzes/<id>/import-from-exambank/`) filtered by `exam_type`, `country`, `subject`, `year`, `topic`, and `count`.
- **Unified Reporting:** Completed `QuizAttempt` scores automatically feed into the candidate's `/reports/` hub and staff `/exams/reports/` cohort analytics alongside CBT `ExamPracticeAttempt` sittings.

---

## 2. Security & Integrity Rules

- **Answer-Key Hiding (`tests/test_quiz_answer_key_hidden.py`):** Candidate-facing serializers never expose `is_correct`, `correct_answer`, or worked `explanation` fields while an attempt is in progress or before submission.
- **Idempotent Submission (`tests/test_quiz_submit_idempotency.py`):** Re-submitting an already-completed `QuizAttempt` returns the existing graded result without double-counting attempts or mutating scores.
- **Tenant Isolation:** Institution teachers and admins manage only quizzes belonging to their `organization` (while superadmins manage platform-wide quizzes with `organization=None`).

---

## 3. Web & API Surfaces

- **Candidate Surfaces:**
  - `/quizzes/` — Filterable standalone quiz catalog (`exam_type`, `country`, `subject`, `access_tier`, search)
  - `/quizzes/<uuid:quiz_id>/` — Interactive timed/untimed quiz runner, attempt submission, and post-submission review
- **Authoring & Grading Console:**
  - `/teach/quizzes/` — Create/edit quizzes, author questions across all 7 types, run 1-click imports from `ExamQuestion`, and grade pending `essay` / `short_answer` responses (`data-workspace="teach"`)
- **REST Endpoints (`/api/v1/`):**
  - `/api/v1/quizzes/` — Quiz CRUD, `start` attempt, `import-from-exambank`, attempts summary
  - `/api/v1/questions/` — Question & `QuestionOption` authoring
  - `/api/v1/quiz-attempts/` — Submit responses & teacher manual grading
  - `/api/v1/question-banks/` — Reusable question pools & `QuestionTag` management
