# Full exams (multi-paper sittings)

A full exam bundles several papers of one examination (for example WASSCE
Mathematics Paper 1 objective + Paper 2 written) into one attempt with one
combined result. Code: `apps/exambank/services/full_exams.py` (assembly,
start, results), `written.py` / `written_marking.py` (written answers and
marking), `apps/exambank/full_exam_views.py` (pages and API).

## Routes

| Route | Who | Purpose |
|-------|-----|---------|
| `/admin-tools/full-exams/` | staff | Assemble, publish, unpublish full exams |
| `/exams/full/<attempt_id>/` | candidate | Run one attempt (start, continue, stop, written runner) |
| `/exams/full/<attempt_id>/result.pdf` | owner/staff | Combined result PDF |
| `/exams/marking/` | markers | Marking queue and script view |
| `/api/v1/exam-bank/full-exams/` (+ `catalog/`, `<id>/start/`) | | Assembly and catalog API |
| `/api/v1/exam-bank/full-exam-attempts/<id>/` (`next/`, `stop/`) | | Attempt API |
| `/api/v1/exam-bank/sessions/<id>/written/` (+ `photo/`) | | Written autosave and drawing photos |
| `/api/v1/exam-bank/marking/...` | markers | Queue, script, confirm, confirm-all |

## Publish checklist

A full exam can only be published when every paper passes. Problems are listed
on the assembly page, by code:

- `first_not_objective` - the first paper must be the objective one.
- `paper_has_no_questions` - a paper has no published questions.
- `paper_no_duration` - a paper has no duration.
- `part_missing_marks` - a written part has no marks.
- `part_missing_scheme` - a written part has no marking scheme.
- `paper_rights_not_confirmed` - paper rights not confirmed.
- `bad_section_rules` - invalid "answer N of M" rules (not a list, unknown or
  repeated question number, answer count below 1 or above the section size).
- `paper_mismatch` - a paper is of a different exam, subject or year.

**Preview** (assembly page, staff only, `GET /api/v1/exam-bank/full-exams/<id>/preview/`)
shows every paper in sitting order with the published questions a candidate
will get, the "answer N of M" rules, minutes, marks and weight. "Show answers
and marking schemes" reveals the correct options and the marking schemes.

Publishing and unpublishing are audited (`FULL_EXAM_PUBLISH`,
`FULL_EXAM_UNPUBLISH`).

## Candidate flow

- Starting an attempt uses one `ExamAccessGrant` use (or the institution
  policy). Full exams are never part of the free trial and never open to
  guest `ExamVisitor`s.
- Papers are sat in order. A candidate may continue later or stop (papers not
  sat become "Not taken"). Only one paper is active at a time.
- An attempt lasts `attempt_window_days` (default 14) from the start; after
  that it closes and unsat papers are "Not taken".
- A refund revokes the grant: the attempt, including an open paper, ends.
- Once anyone has started an exam, its papers, weights, exam type, subject and
  year are fixed (`409 has_attempts`); the title, attempt window and publish
  state may still change. To change the papers, create a new full exam. The admin form greys
  out the fixed fields once anyone has sat the exam.
- Written papers autosave. Drawing answers are photos (JPEG or PNG, up to
  `FULL_EXAM_PHOTO_MAX_MB`, 40 megapixels at most) uploaded to private storage.
  Each photo is virus-scanned, turned upright and re-encoded without its
  metadata (EXIF, GPS location, camera details). Where a section says "answer N of M", the candidate ticks the
  questions answered; at submit the ticks are auto-filled up to N.

## Marking

1. AI first pass: written answers get a draft mark only when
   `AI_ONLINE_PROVIDERS_ALLOWED=true` and a provider is switched on. When AI is
   off or unavailable, nothing is drafted and every answer goes to a person.
   Photo-only answers always go to people. A sweep in the 15-minute beat task
   rescues answers stuck in AI marking.
2. A person confirms every mark before it is final (`/exams/marking/`). Changing
   the mark needs a comment. Confirmations are audited (`WRITTEN_MARK_CONFIRM`)
   and the candidate gets a final notification (an attempt with nothing
   written to mark, e.g. stopped after the objective paper, gets a plain
   "result is ready" notice).
   The "Mark written papers" link shows only to people who can mark.
3. Who marks: school teachers and school admins mark their own school's
   scripts. `exam_reviewer`, superadmins and admins without an organization
   mark solo candidates, and also school scripts still unconfirmed after
   `FULL_EXAM_SCHOOL_MARKING_DAYS` (default 7).
4. Nobody marks their own script, and a marker who sat the same exam is
   excluded from marking it.

## Results

- Each paper has a weight; the default weight is the paper's maximum marks.
  Combined = sum over taken papers of (marks / max) x weight; maximum = all
  weights. A "Not taken" paper scores 0 of its weight.
- Each paper's maximum and weight are frozen on the attempt when it ends
  (`FullExamAttempt.paper_snapshot`), so later bank edits never change an old
  result, page or PDF.
- Status per paper: `final`, `provisional` (a written mark not yet confirmed;
  shown as "Provisional — awaiting marker confirmation") or `not_taken`.
- A letter grade is shown only when every paper was taken and the attempt is
  final; otherwise the result is provisional.
- Certificates (QR) only for final, complete attempts. The objective paper of a
  full exam gets no certificate on its own.
- Full attempts appear in reports and exports (`/reports/`, `/exams/reports/`).

## Settings

| Setting | Default | Meaning |
|---------|---------|---------|
| `FULL_EXAM_SCHOOL_MARKING_DAYS` | 7 | Days before unconfirmed school scripts escalate to platform markers |
| `FULL_EXAM_PHOTO_MAX_MB` | 10 | Largest photo of a drawing/table answer |

Throttle scopes: `exam_full_start` (10/min), `exam_written_photo` (30/min),
`exam_marking` (120/min), in `DEFAULT_THROTTLE_RATES`.
