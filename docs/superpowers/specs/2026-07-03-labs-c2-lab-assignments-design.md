# Code Labs — Slice C2: Lab Assignments & Server-Mediated Grading (Design)

> **Status:** Approved for planning.
> Scope: Fourth buildable slice of the Code Labs improvement program. Delivers the
> scope Slice C deferred (spec 2026-06-27 §10): instructor-published graded lab
> assignments, submissions, gradebook integration, due dates/late penalties, and
> progress/gamification roll-up — integrating `apps/assignments`, `apps/progress`,
> and `apps/gamification` rather than duplicating them.

---

## 1. Goal

Let a teacher publish a checkpointed notebook as a **course assignment** with a due
date and points; let students attempt it in Labs with hidden tests they cannot read,
check their work for server-recorded feedback, and submit for a server-computed
score that lands in the existing gradebook; award XP and lesson progress on a pass.

## 2. Trust model (decided)

**Pluggable: sealed submit now, server runner later.**

Hidden tests live ONLY server-side (`sealed_content`), fixing Slice C's soft-hidden
leak (§5.2 there). Execution still happens in the student's browser (Pyodide): at
grade time the client fetches the tests over a short-lived signed grading session,
runs them exactly like Slice C's silent second run, and posts per-checkpoint
pass/fail. The server ignores client-supplied points and recomputes the score from
`sealed_content`; deadlines, late penalties, and pass/fail are server-computed.

**Honest limitation:** a determined attacker holding a valid session can forge
`results` (and can read the tests in devtools while the session is open). What C2
guarantees: tests hidden **at rest**, scoring/deadline/penalty authority on the
server, the full submitted notebook stored for teacher review, and an audit tag.
True execution authority arrives when a containerized server runner (Phase-2
Docker/JupyterHub stack) implements the `GradingBackend` interface (§6).

## 3. Data model (all in `apps/labs`, one migration)

### 3.1 `LabAssignment` — the bridge

- `assignment = OneToOneField('assignments.Assignment', on_delete=CASCADE, related_name='lab')`
- `source_notebook = ForeignKey(Notebook, on_delete=SET_NULL, null=True)` — provenance only;
  later edits to the source notebook do NOT leak into the assignment.
- `sealed_content` JSON — full notebook content **with** `checkpoint.test`/`expected`.
  Never exposed by any serializer (leak-tested).
- `student_content` JSON — same cells, each checkpoint stripped to
  `{kind, points, hint, sealed: true}` so the client knows grading is server-mediated.
- `environment` CharField (mirrors `Notebook.environment`).
- `total_points` PositiveIntegerField — sum of valid checkpoint points, fixed at publish.
- `created_at` / `updated_at`.

### 3.2 `LabAssignmentAttempt` — one per (lab_assignment, student)

- `lab_assignment` FK, `student` FK; `unique_together ['lab_assignment', 'student']`.
- `notebook = ForeignKey(Notebook, on_delete=CASCADE)` — a private notebook created
  from `student_content` at start, so ALL existing editor/save/version machinery
  works untouched.
- `latest_results` JSON — most recent server-recorded per-checkpoint results,
  `{cell_id: {status, points, max}}`; `graded_at` DateTimeField (nullable).

### 3.3 `LabSubmission` — extension of the generic submission

- `submission = OneToOneField('assignments.AssignmentSubmission', on_delete=CASCADE, related_name='lab')`
- `notebook_snapshot` JSON — deep copy of the student's notebook content at submit,
  outputs included (what the teacher reviews).
- `check_results` JSON — the per-checkpoint results the score was computed from.
- `backend` CharField default `'client-sealed'` — audit tag + pluggability seam.

### 3.4 Gamification (additive constant only, no schema change)

`XPEvent.EVENT_LAB = 'lab_assignment_pass'` added to `EVENT_CHOICES`
(`event_type` is a CharField); `LAB_XP = 25` in `apps/gamification/services.py`.
No model changes to `apps/assignments` or `apps/progress`.

## 4. Sealing & the grading session

`apps/labs/grading.py` owns `seal_notebook(content) -> (sealed, student)`:
- `sealed` = the content as-authored (valid checkpoints only, per Slice C's
  `isValidCheckpoint` rules re-implemented server-side).
- `student` = same cells with each checkpoint reduced to `{kind, points, hint, sealed: true}`.
- Invalid/inert checkpoints are dropped from both (they never grade).

Round-trip ("Check my work", usable repeatedly before submit):

1. `POST /api/v1/lab-assignments/<id>/grading_session/` — server verifies
   enrollment + attempt exists + not past the final deadline → returns
   `{token, tests: {cell_id: {kind, test|expected, match}}}`. Token = signed
   `django.core.signing` payload binding `user_id` + `attempt_id`, max age **5 min**.
2. Client runs the checks in Pyodide exactly like Slice C (same `_grading` /
   `_activeCell=null` silent-run path), posts
   `POST .../grade/ {token, results: {cell_id: {status}}}`.
3. Server validates the token (expiry, user, attempt), **ignores client-supplied
   points**, recomputes points from `sealed_content` (unknown cell ids dropped;
   missing checkpoints count 0), stores into `attempt.latest_results` +
   `graded_at`, returns the graded summary `{results, earned, possible}`.

**Submit:** `POST .../submit/ {token, results, content}` — same validation, then
atomically:
- create/refresh the `AssignmentSubmission` (existing `save()` stamps `is_late`;
  resubmission follows existing assignment rules — the `unique_together
  [assignment, student]` row is updated and status becomes `resubmitted` when a
  prior submission exists and the flow permits it),
- `score = earned / total_points × assignment.max_score`,
- run the existing `calculate_grade()` (late penalty + `percentage` + `is_passed`),
- status `graded` (auto-graded; teacher can override or `return_for_revision`
  in /teach/ unchanged),
- write `LabSubmission` (snapshot + results + backend tag),
- run the roll-up (§7).

## 5. Flows

**Publish (Labs workspace):** owner of a notebook with ≥1 valid checkpoint, role
teacher+ → "Assign to course…" (rail/toolbar) → modal: course (from
`/api/v1/courses/mine/`), due date, max score, late-submission toggle + penalty % →
`POST /api/v1/lab-assignments/` creates the `Assignment`
(`apps/assignments`, type individual, `is_published=True`) + `LabAssignment`
(seals at publish). "Update assignment content" = explicit re-seal action
(`POST <id>/reseal/`), **blocked once submissions exist**.

**Student:** lab assignments appear on existing course/assignment surfaces with an
"Open in Labs" link (rendered when the assignment has a `.lab`) →
`POST .../start/` creates the attempt notebook (idempotent) → redirect to
`/labs/?nb=<notebook>&assignment=<id>`. The Labs UI shows an **assignment banner**:
title, due date (+ late/closed state), `total_points`, last server score, **Check
my work**, **Submit** (confirm dialog; disabled after deadline when late
submission is off). Checkpoint cells show the Slice C tag; running them executes
normally but does NOT grade locally (no tests present — `sealed: true`).

## 6. Grading backend interface (pluggability seam)

`apps/labs/grading.py`:

```python
class GradingBackend:                 # interface
    name: str
    def make_session(self, attempt) -> dict: ...      # token + client payload
    def accept_results(self, attempt, token, results) -> dict: ...

class ClientSealedBackend(GradingBackend):   # ships now, name='client-sealed'
    ...
```

Views call `get_backend()` (settings-selectable, default `client-sealed`). A future
`ServerRunnerBackend` (Phase-2 Docker stack) executes `notebook_snapshot` +
`sealed_content` server-side and never issues client sessions. `LabSubmission.backend`
records which backend scored each submission.

## 7. Progress & gamification roll-up

`apps/labs/rollup.py` — one explicit helper `rollup_pass(submission)` called from
the two places `is_passed` can become True (auto-grade at submit; teacher grade
override in `apps/assignments`' grade action **via a small hook** — see plan; no
signals, keeping it debuggable and consistent with the explicit `calculate_grade()`
style):

- **XP:** `award_xp(student, XPEvent.EVENT_LAB, LAB_XP, course=assignment.course,
  ref=str(submission.id), key=f'lab:{submission.id}')` — idempotent, re-grades
  cannot double-award.
- **Lesson progress:** if `assignment.lesson` is set →
  `LessonProgress.objects.get_or_create(...)` + `mark_completed()` (feeds the
  existing `CourseProgressSummary` machinery). Course-level assignments (no
  lesson) roll up via the gradebook + XP only.
- **Streak:** `record_activity(student)` on submit.

## 8. UI surfaces

- **Labs (`templates/labs/index.html` + `static/js/labs/labs-app.js` `?v` bump):**
  teacher "Assign to course…" modal + "Assigned · <course>" chip (links to
  gradebook) + re-seal action (disabled with submissions); student assignment
  banner (Check/Submit, server score, per-cell badges fed from the **server's**
  response, reusing Slice C badge CSS).
- **/teach/ grading (`templates/teach/grading.html`):** lab submissions already
  appear (they are `AssignmentSubmission`s). When `submission.lab` exists
  (submission serializer gains read-only `has_lab_notebook` + a lab summary),
  render the per-checkpoint results table and a **"View notebook"** button
  opening the snapshot read-only in Slice D's sandbox viewer
  (`/labs/?submission=<id>` → teacher-gated `GET /api/v1/lab-submissions/<id>/snapshot/`).
  Grade-override and return-for-revision work unchanged.
- **No new student dashboard surfaces** — existing assignment lists + the
  "Open in Labs" link.

## 9. API summary (`/api/v1/`, routed in `apps/labs/urls.py`)

| Endpoint | Who | What |
|---|---|---|
| `POST lab-assignments/` | teacher+, owner of source notebook, manager of course | publish (creates Assignment + LabAssignment) |
| `GET lab-assignments/` / `<id>/` | teacher: own; student: published, enrolled course | stripped serializer; `sealed_content` NEVER serialized |
| `POST lab-assignments/<id>/start/` | enrolled student | idempotent attempt-notebook creation |
| `POST lab-assignments/<id>/grading_session/` | student w/ attempt | signed 5-min token + tests payload |
| `POST lab-assignments/<id>/grade/` | student w/ token | record results, server recomputes points |
| `POST lab-assignments/<id>/submit/` | student w/ token | finalize → AssignmentSubmission + LabSubmission + roll-up |
| `POST lab-assignments/<id>/reseal/` | publishing teacher | re-seal from source notebook; 400 once submissions exist |
| `GET lab-submissions/<id>/snapshot/` | course teacher or owning student | read-only submitted notebook |

Permission checks use the repo's explicit `permission_denied` style.

## 10. Error handling

| Situation | Behavior |
|---|---|
| Grading token expired/tampered/wrong user | 403; client: "Session expired — check again." |
| Result for unknown/removed cell id | Dropped server-side; missing checkpoints score 0 |
| Submit past deadline, late not allowed | 400 with reason; banner shows closed state (allowed-late path stamps `is_late` via existing `AssignmentSubmission.save()`) |
| Duplicate submit | Existing resubmission rules (`unique_together` row updated, `STATUS_RESUBMITTED`) |
| Publish with zero valid checkpoints | 400 "Add at least one checkpoint." |
| Re-seal after submissions exist | 400 "Submissions exist — duplicate the assignment instead." |
| Kernel dead/interrupted during Check | Client marks those cells `error`; server scores them 0; banner invites re-check |
| Client tampers checkpoint metadata | Irrelevant: points recomputed only from `sealed_content` |

## 11. Testing

- **pytest** `tests/test_lab_assignments.py`: sealing strips test/expected, keeps
  kind/points/hint; publish permission matrix (student 403, non-manager teacher
  403, zero-checkpoint 400); start idempotency; token expiry/user-binding;
  grade recompute ignores client points + unknown cells; submit computes
  score/late-penalty/`is_passed` + creates both rows; resubmission; XP idempotent
  on re-grade; lesson progress marked when lesson-linked; **serializer leak test**
  (`sealed_content` absent from every payload); snapshot endpoint gating.
- **`labs_assignment_verify.py`** (live Playwright, repo convention): teacher
  authors checkpoint → assigns → student starts, Check fails (✗ badge from
  server), fixes code, Check passes, Submit → score visible; teacher sees
  checkpoint table in /teach/ grading, opens snapshot in sandbox viewer,
  overrides grade; XP chip increments.
- **Regression:** `manage.py check`, full pytest (416 + new),
  `labs_sharing_verify.py`, `labs_autograder_verify.py`, `page_sweep.py`.
- Ops notes: bump `labs-app.js` `?v=`; restart runserver after template edits;
  start dev server with UPPERCASE `E:\` and the venv Python.

## 12. Out of scope

- Server-side execution of student code (→ `ServerRunnerBackend`, needs the
  Phase-2 Docker/JupyterHub infra).
- Group / peer-review lab assignments; per-checkpoint partial credit.
- Plagiarism checks on notebooks; proctoring/anti-forgery beyond §2.
- Learning paths, notebook search, gamification badges specific to labs (Slice E;
  the XP event ships, lab-specific Badge criteria do not).

## 13. Risks & notes

- **Test exposure in transit:** tests are visible in devtools during an open
  grading session (§2). Accepted; mitigations: 5-min expiry, per-attempt binding,
  server-side scoring.
- **Attempt notebook divergence:** re-seal is blocked once submissions exist, so
  attempts never grade against a moving target; attempts started before a
  re-seal keep their notebook but grade against the CURRENT sealed tests (cell
  ids preserved by the seal make this stable; documented for authors).
- **`Assignment.due_date` is required** in `apps/assignments` — the publish modal
  makes it mandatory.
- **Teacher override hook:** the grade action lives in `apps/assignments`; the
  roll-up call must not create an import cycle — `rollup_pass` is imported
  lazily inside the action (matches the repo's lazy-import pattern, e.g.
  `share_targets`).
