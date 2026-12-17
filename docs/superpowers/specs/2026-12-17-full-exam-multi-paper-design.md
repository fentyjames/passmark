# Full exams: Objective + Theory + Alternative to Practical as one examination

Status: design, awaiting approval (2026-12-17)

## 1. Intent

Science subjects (Biology, Chemistry, Physics, Agricultural Science, ...) are
examined in three papers: **Paper 1 Objective**, **Paper 2 Essay/Theory** and
**Paper 3 Alternative to Practical**. Today a candidate can only sit one
auto-marked paper at a time, and theory questions in the bank are never set
(`services/sessions.py` only draws `ExamQuestion.AUTO_MARKED` types).

We want a candidate who picks e.g. **WASSCE Biology 2025** to sit the
examination as one entry: one redemption code, one attempt, one result,
covering all three papers in the real order, with written answers marked by
AI first and confirmed by a teacher or reviewer.

## 2. Decisions made with the product owner

| Topic | Decision |
|---|---|
| Paper order | Fixed: Objective → Essay/Theory → Alternative to Practical. Objective is always first. |
| Skipping | After finishing each paper the candidate may **continue to the next paper** or **stop here**. Skipped papers are recorded as "Not taken". |
| Billing | One code / one grant use for the whole exam. An attempt pack is charged once, when paper 1 starts. |
| Marking | AI marks written parts first (result shown as **provisional**); a teacher of the candidate's school, or a PassMark exam reviewer for candidates without a school, confirms or changes each mark (result becomes **final**). |
| Answer input | Phase 1: typed answers per part, plus a photo upload on parts that need a drawing/table. Phase 2 (later): photos of a full handwritten script. |
| Free trial | Full exams are **not** available on the free trial. Starting one needs a grant (code, payment, seat) or an institution policy. Guest visitors without an account cannot sit full exams. |
| Build approach | A new "full exam" layer above the existing sitting (`ExamSession`); each paper remains an ordinary sitting. |

## 3. Goals, non-goals, anti-goals

Goals
- Admins assemble a full exam from existing `ExamPaper`s and publish it.
- Candidates sit it paper by paper under real time limits, with one charge.
- Written answers (text + optional photo) are saved per part, AI-marked, then human-confirmed.
- One combined result page and PDF, showing each paper and the overall outcome.

Non-goals (this project)
- Full handwritten-script photo upload and AI reading of images (phase 2).
- Importing content from third-party websites. Papers enter the bank only through the existing upload/import paths with `rights_confirmed` and a `rights_note` (see §11).
- The real (school-candidate) Practical paper with specimens.
- Practice mode for full exams. Practice of single papers continues to work as today.

Anti-goals (would be a failure even if it works)
- A candidate is charged twice for one full exam, or a code is consumed by paper 2/3.
- AI marks presented as final, or an AI mark recorded without a human able to change it.
- Marking schemes or model answers reachable by the candidate before their paper is submitted.
- Any change in behaviour for existing single-paper sittings, mocks, review sittings or their tests.

## 4. Approaches considered

- **A. Full-exam layer (chosen).** New `FullExam` / `FullExamAttempt` above `ExamSession`. Each paper is a normal sitting linked to the attempt, so timers, server deadlines, key-hiding, the one-active-exam constraint and the paper viewer keep working. Cost: a few new tables.
- B. Stretch one `ExamSession` over all papers with per-stage deadlines. Fewer tables, but rewrites timing/submit/key-hiding logic every current sitting depends on. Rejected as too risky.
- C. Build on `ExamMock`. Mocks are school-assigned with windows and target groups; overloading them would blur both features. Rejected (a mock may point at a full exam later).

## 5. Bank changes: structured written questions

Written papers have nested parts with marks (`1(b)(i) [3 marks]`). Each
**markable part** is stored as its own `ExamQuestion` row of type
`structured`, which already has `stem`, `correct_answer` (model answer),
`marking_scheme`, `instructions`, `diagram`, `original_label`.

New fields on `ExamQuestion` (all optional, defaults keep current rows valid):
- `marks` — PositiveSmallInteger, null for objective items. Required to publish a `structured` item that belongs to a full-exam paper.
- `part_label` — e.g. `(b)(i)`; `question_number` stays the main number (1, 2, ...).
- `parent_stem` — shared text/diagram for the main question, duplicated onto each part row at import (simplest; avoids a tree). The runner groups parts by `(paper, question_number)` and shows the shared stem once.
- `answer_format` — `text` (default) | `drawing` | `table`. `drawing`/`table` parts show a photo upload in addition to the text box.

`ExamPaper` gains:
- `paper_role` — `objective` | `theory` | `practical` | blank.
- `section_rules` — JSON list, e.g. `[{"label": "Section A", "questions": [1,2,3,4], "answer": 2}, {"label": "Section B", "questions": [5], "answer": "all"}]`. Blank = answer all.

The existing upload/extraction pipeline and the editorial workflow (draft → verified → published) are reused. Builder: extend the extractor to emit `marks`/`part_label` where it can; otherwise reviewers fill them in the existing question editor (add the fields there).

## 6. New models (apps.exambank)

`FullExam`
- `exam_type`, `country`, `subject`, `year`, `sitting`, `title` (e.g. "WASSCE Biology 2025 (May/June)").
- `organization` (null = platform-wide), `is_published`, `created_by`, timestamps.
- `attempt_window_days` (default 14): time from starting paper 1 by which all papers must be started. Real papers are sat on different days, so breaks between papers are allowed.

`FullExamPaper` (ordered children)
- `full_exam`, `paper` (FK `ExamPaper`), `position` (1, 2, 3), `role` (copied from `paper_role`), `weight` (Decimal, default = paper's total marks, see §9).
- Unique `(full_exam, position)`. Publishing a `FullExam` requires: position 1 is objective; every paper has a published question set and an approved `ExamDuration`; every structured part has `marks` and a marking scheme or model answer; every paper `rights_confirmed`.

`FullExamAttempt`
- Owner: `user` only (signed-in candidates; no visitors, see §2).
- `full_exam`, `grant` (FK `ExamAccessGrant`, nullable), `entitlement_source`, `organization`.
- `status`: `in_progress` | `awaiting_marking` | `provisional` | `final` | `abandoned`.
- `current_position`, `started_at`, `window_ends_at`, `finished_at`.
- Combined result fields: `total_marks`, `max_marks`, `percentage`, `grade` (only when every paper was taken and all marks are final), `papers_taken`.
- Constraint: one `in_progress` attempt per owner per `FullExam`.

`ExamSession` gains a nullable FK `full_exam_attempt` and `position`.

`WrittenAnswer` (one row per structured part per sitting)
- `session` (FK `ExamSession`), `question` (FK `ExamQuestion`, SET_NULL) + snapshot fields (`question_key`, `part_label`, `stem_snapshot`, `max_marks`, `marking_scheme_snapshot`, `model_answer_snapshot`), so marking survives bank edits.
- `text` (capped, e.g. 10 000 chars), `photo` (private storage, nullable), `selected` (bool — for "answer N of M" sections), `saved_at`.
- AI: `ai_marks`, `ai_feedback`, `ai_model`, `ai_status` (`pending` | `done` | `skipped` | `failed`), `ai_marked_at`.
- Human: `final_marks`, `marker_comment`, `marked_by`, `marked_at`, `status` (`awaiting_ai` | `awaiting_human` | `confirmed`).
- Check: `0 <= ai_marks, final_marks <= max_marks`.

## 7. Candidate flow

1. **Choose.** The Exam & Practice Hall lists published full exams for the candidate's tier (`allowed_exam_types`). Card shows papers, times, total marks.
2. **Start paper 1.** `full_exam.start(user, full_exam)` calls `entitlements.decide(...)` once for the full exam and refuses a `free` decision (`error_type: 'full_exam_needs_access'`, with a link to pricing / voucher redemption); creates the `FullExamAttempt` and the paper-1 `ExamSession` in one transaction, and calls `entitlements.consume(decision, session)` exactly once. Paper-1 sitting uses the existing objective runner unchanged.
3. **Between papers.** After paper 1 is submitted the candidate sees their objective score and a choice: **Continue to Paper 2 (Essay)** or **Stop here**. "Stop here" ends the attempt; remaining papers become "Not taken". Leaving the page is not "stop": they can return until `window_ends_at`.
4. **Later papers.** `full_exam.start_next(attempt)` creates the next `ExamSession` linked to the attempt **without** calling decide/consume (it was paid at step 2), even if the grant has since expired or run out. It must still respect the one-active-exam constraint. Later papers carry the attempt's `entitlement_source` but must not count again toward institution allowances (that counter excludes sessions with `position > 1`). *(Builder-check call)* If the grant was **revoked** (`revoked_at` set, e.g. refund), later papers cannot be started and the attempt ends with remaining papers "Not taken"; refund rules in `apps/billing` are unchanged.
5. **Written runner.** One screen per main question: shared stem and diagram once, then each part with its marks, a text box, and a photo upload where `answer_format` is drawing/table. Section rules are shown at the top; in "answer 2 of 4" sections the candidate ticks which questions they are answering and cannot tick more than N. Answers autosave (debounced) to the server; the server timer and grace rules are the same as today. On time-up the sitting is submitted with whatever was saved.
6. **After the last paper** (or "stop"), the attempt moves to `awaiting_marking` (if any written answers) or straight to `final` (objective only).

Uploads go through `Auth.apiFetch` / `AlUpload.send` (invariant §0.1), are magic-byte checked (JPEG/PNG/HEIC→reject or convert, builder's call), ClamAV-scanned (`apps/core/scanning.py`), stored outside `MEDIA_ROOT`, and served only to the owner and their markers.

## 8. Marking

**AI pass** (Celery task queued on submit of a written sitting):
- For each selected `WrittenAnswer` with text: send stem, part label, max marks, marking scheme and model answer, plus the candidate's text clearly delimited as data. Expect JSON `{marks, feedback, points_awarded[]}`; clamp marks to `[0, max_marks]`; on bad output retry once, then `ai_status=failed`.
- Candidate text is untrusted: instructions inside it must not change the rubric (prompt says so; output is clamped; a human confirms every mark anyway).
- Photo-only answers and drawing parts: `ai_status=skipped` — human only in phase 1.
- When AI is off (`AI_ONLINE_PROVIDERS_ALLOWED` false) or no provider is configured, every answer is `skipped` and goes straight to the human queue.
- When all AI work is done the attempt becomes `provisional`; the candidate sees AI marks labelled "Provisional — awaiting teacher confirmation".

**Human pass** — marking queue at `/exams/marking/`:
- Who sees a script: if the candidate is a member of a school (`entitlements.membership`), teachers of that organization; otherwise users with role `exam_reviewer` (and admins/superadmins). Builder may narrow teachers by group/subject if the data allows; not required.
- The marker sees the question, marking scheme, model answer, the candidate's text/photo and the AI mark with its feedback, and either **Confirm** or **Change mark** (comment required when changing). Bulk "confirm all AI marks for this script" is allowed but each row records `marked_by`.
- Escalation: a school script not confirmed within `FULL_EXAM_SCHOOL_MARKING_DAYS` (default 7, runtime config) also appears in the reviewer queue.
- Every confirm/change records `apps.accounts.audit_chain.record_admin_action(...)` (invariant §0.8). Markers can never mark their own attempts.
- When every written answer in the attempt is `confirmed`, the attempt becomes `final` and the candidate gets an in-app notification (and email if enabled).

## 9. Results

- One result page per attempt: each paper with its marks (objective score, written marks per question/part, "Not taken" for skipped papers), status badge (Provisional / Final), marker comments and AI feedback, and the model answers/marking schemes once the paper is submitted.
- Combined score = sum over taken papers of `paper_marks / paper_max × weight`; percentage over the sum of weights of **all** papers. Default weights = each paper's raw max marks; admins may override per `FullExamPaper`. The letter grade (existing grade bands) is shown only when all papers were taken and the attempt is final; otherwise "No overall grade — not all papers taken".
- The attempt appears in `/reports/` (candidate, parent via `?student=`, class/institution reports) as one row with per-paper columns; PDF uses `pdf_branding`. Result certificates (`services/certificates.py`) are issued only for final, complete attempts.
- *(Builder-check call)* Only the **Objective** paper writes an `ExamPracticeAttempt` (so review-of-missed-questions and objective analytics keep working). Written sittings do not, because that record has no place for awarded marks and would show 0% / F9 before marking. Sittings linked to a full-exam attempt are hidden from the existing per-sitting lists, leaderboard/streak counts and the retake offer (`services/retake.py`); the full-exam attempt is the one row in reports.
- *(Builder-check call)* **Final means locked** in this project. Re-marking/appeals (with certificate revoke and re-issue) is a later project. Certificates for full exams need a link to `FullExamAttempt` (the current certificate is tied to `ExamPracticeAttempt`): add a nullable FK and make the two links mutually exclusive.

## 10. Admin

`/admin-tools/full-exams/`: create a full exam, pick papers by role, set order/weights/section rules/window, see the publish checklist (§6) and publish/unpublish. Staff only; mutations audited.

## 11. Content rights

Full exams may only be built from papers with `rights_confirmed=True` and a `rights_note` naming the permission. No automated download from third-party sites is part of this project. If written permission from a site owner is obtained later, an importer for that source is a separate task.

## 12. Phases

1. Bank fields (§5), models (§6), admin assembly (§10).
2. Candidate flow and written runner with typed answers and drawing photos (§7).
3. AI marking task and human marking queue (§8).
4. Combined results, reports, PDF, certificate (§9).
5. Later project: handwritten full-script photos + AI image reading.

## 13. Left to the builder

- Exact URL/API shapes (follow `/api/v1/exam-bank/` conventions, `parse_uuid`, scoped throttles, DRF error envelope).
- Autosave interval, text cap, image size/format limits (within `EXAMBANK_UPLOAD_MAX_MB`).
- AI prompt wording and which provider model is used (via `apps/core/ai/providers.py`).
- UI layout, following `DESIGN_SYSTEM.md` tokens and page-header rules.
- How the extractor detects marks/part labels; manual entry is the fallback.
