# Question Problem Reports

Candidates flag a problem with a question they sat; reviewers triage the reports.
Rules: `apps/exambank/services/question_reports.py`. Model: `ExamQuestionReport`.

## Candidates (`/exams/progress/attempts/<id>/`)

- Each question on **their own** paper report has **Report a problem**. Reasons:
  wrong answer key, typo/garbled text, unclear / no correct option, missing diagram or
  table, something else; optional note (≤ 1,000 characters).
- Only questions from an attempt the candidate sat (`ExamAttemptItem.attempt.student`).
  Guardians and staff viewing the report don't see the button.
- One open report per question per candidate (a repeat returns `200` with
  `already_reported: true`); at most 30 reports a day.
- The chosen answer is stored with the report, so it survives later edits.

## Reviewers (`/admin-tools/exam-question-reports/`)

- Anyone who can manage the bank (`permissions.can_manage`: exam reviewers, admins,
  platform staff, teachers with `manage_exambank`) sees reports on questions they
  could edit (`visible_q` + `can_edit_row`), grouped by question with the options and
  the marked answer. Tabs: Open / Fixed / Dismissed.
- Resolving closes **every** open report on the question:
  - **Mark fixed** — corrected in the question bank;
  - **Unpublish (back to draft)** — needs `can_publish`; the question leaves the
    practice pool and its `review_history` records `source: question_report`;
  - **Dismiss** — the question is correct.
- Each resolution writes a hash-chained `EXAMBANK_QUESTION_REPORT_RESOLVE` audit row
  and sends every reporter an in-app notification with the optional reviewer note.
- Linked from the sidebar: *Exam Management → Question reports* (admins) and
  *Teaching & Review → Question reports* (exam reviewers, bank-managing teachers).

## API (`/api/v1/exam-bank/`)

| Method | Path | Who | Body / result |
|---|---|---|---|
| `POST` | `question-reports/` | the candidate | `{item_id, reason, message}` → `201` (or `200` if already open) |
| `GET` | `question-reports/?status=open\|fixed\|dismissed` | bank managers | `{results: [{question, report_count, reasons, reports}]}` |
| `POST` | `question-reports/resolve/` | bank managers | `{question_id, outcome: fixed\|dismissed\|unpublish, note}` |

Errors use the standard DRF envelope (`detail`, `error_type`, `status_code`).

Tests: `tests/test_question_reports.py`.
