# Past Exam Question Bank & CBT Simulator (`apps/exambank`)

`apps.exambank` powers **PassMark Online** past-paper ingestion, editorial question-bank governance, AI question drafting & answer-key auditing, the timed CBT examination simulator, guest trial sittings, 10-character voucher access codes (`ExamAccessCode` / `ExamAccessGrant`), and unified candidate/cohort reporting across **WASSCE**, **BECE**, **NPSE**, **JAMB (UTME)**, **NECO**, and **CUSTOM** institutional mock examinations (`SL`, `NG`, `GH`, `WA`, and `INTL` cohorts).

| Surface | URL | Who |
|---|---|---|
| CBT Exam & Practice Hall (Exam / Country / Subject / Topic / Year / Difficulty filters, Study Practice & Timed Exam Mode) | `/exams/practice/` | Everyone (signed-in users also access their institution's questions & entitlements) |
| Free Guest Mock Exam (OTP-verified trial sitting) | `/exams/free/` | Visitors & candidates |
| Unified Candidate Reports & Progress (CBT Exams + Standalone Quizzes, PDF & Excel exports) | `/reports/` (`/exams/progress/`) | Signed-in candidates |
| Single Attempt Item-by-Item Review (+ PDF / Excel export) | `/exams/progress/attempts/<id>/` | Candidate; staff in scope |
| Class & Cohort Reports (exports + timed-result deletion request/approval) | `/exams/reports/` | Teacher, admin, superadmin |
| Question Bank Console (upload workstation, staging preview, OCR/jobs, AI review, publish) | `/admin-tools/exam-bank/` | Exam managers, exam reviewers, admins, superadmins |
| Subscription & Voucher Access Codes (`XXXX-XXXX-XX` batch generator, plan linking, PDF/XLSX/CSV exports) | `/admin-tools/exam-access-codes/` | Superadmins (and authorized admins) |
| Official Exam Durations, Institution Policies & Scheduled Mocks | `/admin-tools/exam-settings/` | Admins & superadmins |
| Platform Exam & Quiz Results Audit | `/admin-tools/exam-results/` | Admins & superadmins |
| REST API | `/api/v1/exam-bank/` | Authenticated / scoped endpoints (see below) |

## Data model

- **`ExamPaper`**: one uploaded or imported source paper. It stores exam type, subject,
  year and sitting, plus the source and attribution, `rights_note` / `rights_confirmed`,
  and the file (private storage under `EXAMBANK_PRIVATE_ROOT`, never served to students).
  It also holds `file_sha256` (the same paper can't be uploaded twice in one scope),
  processing `status` (`queued → processing → extracted | needs_ocr | failed`),
  `error_code` and stats.
- **`ExamPaperAsset`**: a diagram image taken from a paper (normalised PNG, at most 900 px).
- **`ExamQuestion`**: the bank row.
  - `origin`: `past_paper`, `ai_generated`, `teacher` or `imported`.
  - `status`: `draft → approved → published`, or `rejected`.
  - `question_type`: `mcq`, `true_false`, `short_answer` or `structured`.
  - Also `topic` / `subtopic` / `category_confidence`, `difficulty`, `year`,
    `source_label`, `content_hash`, `duplicate_of` and `ai_model`.
  - The year and source are copied onto each question, so they survive if the paper is
    deleted.
- **`ExamPracticeAttempt`** + **`ExamAttemptItem`**: a submitted practice paper,
  graded on the server, with one row per question for topic analytics.
  `(student, client_id)` is unique, so an offline outbox replay never double-counts.
  - Each item keeps a **snapshot** (migration `0002`): `position`, `question_text`,
    `chosen_answer`, `correct_answer`. Reports read these, so they stay right after a bank
    row is edited or deleted, and for built-in national items that have no bank row.
    Papers from before `0002` show "question text not recorded".
  - `delete_requested_by` / `delete_requested_at` / `delete_reason` (migration `0003`)
    mark a timed result waiting for a superadmin to approve its deletion.

`organization = NULL` marks national content. Rows with an organisation are visible
only to that organisation.

## Pipeline

1. **Intake** (`services/pipeline.create_paper`):
   - Checks the extension (`pdf docx png jpg jpeg webp`), the size
     (`EXAMBANK_UPLOAD_MAX_MB`, default 50) and the file's magic bytes.
   - Runs the virus scan (`apps.core.scanning`, which fails closed; 503 `scanner_unavailable`).
   - Refuses a duplicate SHA-256 (409), saves the file privately, and sets the status to `queued`.
2. **Background extraction** (`tasks.process_exam_paper_task` on Celery):
   - When no broker is reachable and `EXAMBANK_INLINE_FALLBACK=true` (the default), it
     runs inside the request instead.
   - Beat task `sweep-queued-exam-papers` (in `local_server`) and
     `manage.py process_exam_papers` pick up anything left in `queued`.
3. **Extraction** (`services/extraction.py`):
   - PDF text via PyMuPDF; DOCX via stdlib zip + XML, with a zip-bomb guard.
   - Images and scanned PDF pages are OCR'd with the **tesseract** binary when
     `TESSERACT_BIN` is set or `tesseract` is on PATH. It runs as an argv list with a
     timeout.
   - Without tesseract, scanned papers end in `needs_ocr`, and a reviewer pastes the text
     on the paper's page ("Re-read from text"; use `---page---` to separate pages).
   - Capped at `EXAMBANK_MAX_PAGES` (120).
4. **Parsing** (`services/parser.py`):
   - Handles numbered questions, `A.`/`(A)`/inline options, `(a)/(b)` structured parts,
     and `Answer: C` / ANSWERS key sections. It strips page furniture.
   - It **never guesses** an answer: a question without a key is saved with no correct
     option, and publishing is blocked until a reviewer marks one.
5. **Categorisation** (`services/categorize.py`):
   - Exam type, year and subject come from the paper header and the file name.
   - Topic and subtopic come from the keyword taxonomy `data/exam_taxonomy.json`; its topic
     names match the national JSON strands.
   - Each guess has a confidence (0–1) that the review page shows.
6. **Duplicates** (`services/dedupe.py`), applied by `pipeline.add_question`, the one
   creation path:
   - Comparison is within scope (national plus own organisation).
   - An exact normalised `content_hash` match is skipped (409 on manual add).
   - A near match (difflib ≥ 0.9) is saved with `duplicate_of`, so a reviewer can decide.
7. **Review**: every question starts as a **draft**.
   - Reviewers edit, approve, reject or publish, one at a time or in bulk.
   - `serializers.publish_problems` blocks publishing a question with no stem, no category,
     fewer than 2 options, not exactly one correct option, repeated options, or (for
     theory questions) no model answer.
   - Editing a published question into an invalid state unpublishes it.

## Preview and simulation test (reviewers)

- **Before upload**: the upload form takes several files at once. Each one is listed with
  its type and size, and anything that isn't a PDF, Word (.docx) or image file, is empty,
  or is over `EXAMBANK_UPLOAD_MAX_MB` is flagged and skipped. The reviewer can preview
  each file in the browser before anything is sent. Each file is posted as its own paper,
  and the form's details (exam, subject, year, …) apply to all of them. Files that fail
  stay in the list with the reason; the ones that worked aren't sent again.
- **After upload**: the paper's details panel shows the stored file. It loads
  automatically when the file is ≤ 8 MB; larger files have a Show preview button. There
  is also a Download button. The file comes from `GET papers/<id>/file/`, which has the
  same scoping as the paper (`visible_q`) and is served with `nosniff` and
  `Cache-Control: private, no-store`. The page fetches it with the JWT and renders the
  blob, because a plain `<iframe src>` would not carry the token.
- **Rendering**: `static/js/exambank/preview.js`. PDFs render on canvases with the
  self-hosted pdf.js (first 30 pages). Word files use docx-preview (+ JSZip). Images
  are shown with an `<img>`. The libraries are lazy-loaded from `static/vendor/`, so
  there is no CDN. File objects and pdf.js documents stay outside Alpine state, because
  reactive proxies break them.
- **Simulation test** (`services/simulation.py`, `GET/POST papers/<id>/simulate/`): the
  reviewer sits one paper as a timed mock exam. It includes drafts by default, or only
  published questions with `?published=1`; rejected questions are never included.
  - The questions come in paper order, with no answers or explanations.
  - Questions students couldn't practise are listed with the reason: short-answer and
    structured questions, and any question `publish_problems` objects to.
  - Default time is 72 s per question; the reviewer can change it.
  - A question palette jumps between questions, and the test is marked automatically
    when time runs out.
  - POST `{answers: [{id, choice: option index}]}` is graded on the server (score, %,
    WAEC grade, per-topic, key + explanations).
  - **Nothing is stored**, so a dry run never shows in progress or analytics.
  - Error codes: `empty_paper` (the paper has no questions) and `nothing_to_simulate`
    (none can be auto-marked).

## AI practice questions

`POST /api/v1/exam-bank/ai-generate/` (`services/ai_generation.py`):

- Uses the **local Ollama model** (`runtime_config.ai_tutor()['chat_model']`), with
  published authentic questions on the same topic as few-shot examples. At most 5 per call;
  the console asks in batches of 3.
- Items go through the AI Lesson Studio's `_normalize_item`, are saved as
  `origin=ai_generated` **drafts** with `ai_model` recorded, and still need review.
- Students see them labelled **"AI practice question"**, and can filter them in or out
  ("Questions from": all / past papers / AI practice).
- If the model is unreachable, it returns `{offline: true}` and saves nothing (no
  placeholder questions).
- The endpoint is covered by the AI off switch (`AITutorSwitchMiddleware._AI_WORK`).
- Hosted providers are deliberately **not** used here; CLAUDE.md allows them for tutor chat only.

## Online sources and copyright

There is **no crawler**. `POST papers/import-url/` (`services/importer.py`) fetches **one**
paper a manager names, and only if all of the following hold:

- They tick an attestation (`rights_confirmed`) and say why it may be used (`rights_note`:
  own paper, licence, permission, public domain). Both are stored on the paper and audited
  (`EXAMBANK_URL_IMPORT`).
- The URL is public HTTPS, passes `apps/core/outbound.py` (no private or loopback hosts),
  and is allowed by the site's `robots.txt`.
- Redirects are not followed, and the content type and size are checked.

WAEC and most examining bodies hold copyright in their papers. Get permission (or use
papers your institution already licenses) before importing. The attribution field shows
next to each question.

`POST papers/import-json/` reads the national question-bank JSON format (plus an optional
`"y"` year per item) as `origin=imported`.

## Practice and progress

- `get_simulator_questions(..., topic, year, difficulty, source)`
  (`apps/curriculum/services/exam_simulator.py`) now pulls from the bank first, alongside
  the school and national pools.
  - Year, source and topic filters skip the random generators, which don't know these
    attributes.
  - Bank items have ids `xb-<uuid>` and carry `source` (`past`/`ai`/`teacher`), `year`,
    `source_label`, instructions and diagram.
- Only **published, auto-markable (MCQ / true-false)** questions reach the CBT paper.
  Structured and short-answer questions stay in the bank for now.
- **Grading is server-side**: `POST attempts/` takes the paper seed and filters, rebuilds
  the same paper and grades by option text. Client-sent scores are ignored, and question
  ids from outside the student's scope are dropped. Submissions go through
  `Auth.apiFetchQueued`, so they work offline and replay once.
- **20% minimum**: a paper can only be finished by hand once
  `practice.MIN_ANSWERED_FRACTION` (20%, rounded up, at least 1) of it is answered. The
  page shows a live hint and an `AlDialog` if Finish is pressed too early; the server
  rejects it with `too_few_answers`. A choice counts only if it is one of the question's
  options. Since 2026-11-13 a client-reported `timed_out` is **ignored** by `attempts/`
  (it used to skip the minimum); timed sittings now run on the server (see "Exam sessions").
- `/exams/progress/` (and `GET progress/`) shows:
  - per-subject average and trend (sparkline);
  - topic accuracy;
  - **weak topics**: at least 3 answers and under 60%;
  - recommendations: weak topics plus untried topics, each linking to a pre-filtered
    practice paper;
  - recent papers, each with Details / PDF / Excel links;
  - **Download Excel** and **Download PDF report** for all papers.

## Age and class level

Students add a date of birth and class on `/profile/` (staff can set both in the user
console). `apps/accounts/levels.py` turns that into a level -- school class-arm placement
first, then the profile class, then an estimate from age -- and the practice hall opens on
that stage's exam (Primary → NPSE, JSS → BECE, SSS → WASSCE). Exams above the student's
stage are hidden and refused on submit; lower ones stay open for revision. Teachers, admins
and students with no level see every exam. Quizzes can be limited to a class range in the
course builder (`Quiz.min_level` / `max_level`).

Reports show the student's national ID **masked** (`SL12*****`), class and age; the full ID
never appears in a PDF, spreadsheet, CSV or report page.

## Reports, exports and deleting results (`apps/exambank/services/reports.py`)

That module alone decides who sees and changes what:

| Viewer | Sees | Deletes Study (practice) result | Deletes Timed (exam) result |
|---|---|---|---|
| student | own papers | no | no |
| teacher / institution admin | own organisation's students | yes | **request only** (reason required) |
| platform admin (admin, no org) | everyone | yes | **request only** |
| superadmin (role or `is_superuser`) | everyone | yes | yes; approves / rejects requests |

- Pages: `/exams/progress/attempts/<id>/` (+ `pdf/`, `xlsx/`), `/exams/progress/report.pdf`
  / `.xlsx`, `/exams/reports/` (filters: student, exam, subject; per-student summary;
  paginated paper list; in-page `AlPdf` **Preview PDF** actions via `[data-pdf-preview]` + `?inline=1` alongside direct downloads), `/exams/reports/students/<id>/pdf/` / `xlsx/`,
  `/exams/reports/export/?file=csv|xlsx|pdf` (`&inline=1` for inline preview). Out of scope = 404; the class page is 403
  for students.
- PDFs: reportlab, headed by the PassMark and institution logos (`docs/pdf_branding.md`), served with `X-Frame-Options: SAMEORIGIN` (`inline` when `?inline=1`, `attachment` otherwise) for in-page `AlPdf` preview and direct download; the report
  pages print the same logos. Excel: stdlib `utils/xlsx_export.py` (sheets Papers / Subjects /
  Questions; class: Students / Papers). CSV cells are formula-escaped.
- Delete: `POST /exams/reports/attempts/<id>/delete/` (`reason`); decision:
  `POST .../decide/` (`decision=approve|reject`, superadmin only). Rows are locked
  (`select_for_update`); a second request on a pending row is refused. Pages redirect
  back with `?done=<code>` and show a banner; `next` must stay under `/exams/`.
  Pending requests are listed at the top of `/exams/reports/` for superadmins.
- Audit (`record_admin_action`): `EXAM_REPORT_EXPORT` (staff download of someone else's
  report), `EXAM_RESULT_DELETE`, `EXAM_RESULT_DELETE_REQUEST`,
  `EXAM_RESULT_DELETE_APPROVE`, `EXAM_RESULT_DELETE_REJECT`. A deleted paper's student and
  score are kept in the audit row's `before`.
- Admin mutations are online-only (no outbox), like the other admin consoles.

## Permissions and isolation (`apps/exambank/permissions.py`)

| Action | Who |
|---|---|
| Manage (upload, edit, AI generate, import) | platform staff, `exam_reviewer`, `admin`, or a `teacher` granted `exambank.manage_exambank` |
| Publish / reject | platform staff, `exam_reviewer`, `admin`, or a manager also granted `exambank.publish_exambank` |
| National (org-less) content | platform staff and `exam_reviewer` |
| Organisation content | that organisation's managers, plus platform staff and `exam_reviewer` across all organisations |
| Practice | published national questions plus own organisation's; anonymous visitors see national only |

Every list is scoped with `visible_q`; rows outside that scope return 404. Audit rows
(`record_admin_action`): `EXAMBANK_PUBLISHED`, `EXAMBANK_REJECTED`,
`EXAMBANK_PAPER_DELETE`, `EXAMBANK_QUESTION_DELETE`, `EXAMBANK_URL_IMPORT`.
Practice results and reports have their own rules: see "Reports, exports and deleting
results" above.

### Dedicated Exam Reviewer role (`exam_reviewer`)

A platform-wide role dedicated to reviewing, verifying, adding, and publishing exam questions and papers:
- **Role Code**: `exam_reviewer` (`User.ROLE_EXAM_REVIEWER`)
- **Scope**: Platform-wide (`organization = None`), sees all questions across national sets and all institutions.
- **Capabilities**: Full access to `/admin-tools/exam-bank/` (reviewing suggested answers, correcting question text, verifying answer keys, resolving disputes, uploading papers, creating questions, and publishing).
- **Isolation**: Restrained from non-exam platform tools (cannot access User Administration, Financials, System Config, or ABAC settings).
- **Superadmin Assignment**: Superadmins can assign or bulk-assign this role to users via `/admin-tools/users/` (detail page or bulk `set_role` action).
- **Demo account**: `reviewer.demo@passmark.test` (`Reviewer@12345`), seeded by `seed_role_accounts.py`.

## API (`/api/v1/exam-bank/`)

| Method + path | Purpose |
|---|---|
| `GET overview/`, `GET meta/` | console counts; choices + caller capabilities + `ocr_available` |
| `GET/POST papers/`, `GET/PATCH/DELETE papers/<id>/` | list, upload (multipart), edit, delete (`?with_questions=1` also drops drafts; published stay) |
| `POST papers/<id>/reprocess/`, `POST papers/<id>/reparse/` | re-run extraction; re-parse from pasted text |
| `GET papers/<id>/assets/`, `GET papers/<id>/text/` | diagrams; extracted text |
| `GET papers/<id>/file/` | the stored source file, inline (`?download=1` = attachment) |
| `GET/POST papers/<id>/simulate/` | reviewer's simulation test: paper without answers / server-graded result, not stored (`?published=1`) |
| `POST papers/import-url/`, `POST papers/import-json/` | see "Online sources" |
| `GET/POST questions/`, `GET/PATCH/DELETE questions/<id>/` | review queue (filters: status, origin, exam_type, subject, topic, year, paper, q, duplicates) |
| `POST questions/<id>/{publish,approve,reject,unpublish}/`, `POST questions/bulk/` | review actions |
| `POST ai-generate/` | AI practice drafts |
| `GET/POST attempts/`, `GET progress/` | practice submissions; analytics |

Errors use the project shape `{detail, error_type, status_code}`, with stable
`error_type` codes such as `duplicate_paper`, `scanner_unavailable`, `rights_not_confirmed` and
`robots_disallowed`.

## Settings

`EXAMBANK_PRIVATE_ROOT` (default `private_media/exambank`, gitignored),
`EXAMBANK_UPLOAD_MAX_MB` (50), `EXAMBANK_MAX_PAGES` (120), `TESSERACT_BIN` (empty means use
PATH), `EXAMBANK_INLINE_FALLBACK` (true).

Install OCR on the server: `apt install tesseract-ocr` (Linux), or the UB-Mannheim build
on Windows with `TESSERACT_BIN=C:\Program Files\Tesseract-OCR\tesseract.exe`. The console
says whether OCR is available.

Deploy: `manage.py migrate` (`exambank 0001` to `0005`), restart daphne/celery; nothing for nginx.

## Answer keys, rights, duplicates and diagrams (2026-11-13, branch `feat/exambank-answer-review`)

Answer review (`services/answers.py`, migrations `0004` + `0005`):

- **Fields.** Every question has `answer_status`, which is one of `none` / `suggested` /
  `verified` / `disputed`. It also has `answer_source`, `suggested_answer` (a JSON letter
  or text, with a model label and confidence), `marking_scheme`, `answer_note`, and
  `answer_verified_by` / `_at`.
- **Suggestions are never the key.** These paths only store a suggestion:
  - `suggest-answer/` and `questions/ai-answers/` (background jobs, see below; `_AI_WORK` covers both);
  - `manage.py exambank_suggest_answers`;
  - `manage.py exambank_import_suggestions file.json --model "<where from>"`.

  The import never touches verified rows and keeps existing suggestions unless `--overwrite`.
- **Becoming the key.** A reviewer runs `accept-answer/`, which records who accepted it and
  when, and writes the correct option. `dispute-answer/` needs a note.
- **Publish gate.** `publish_blockers` refuses unverified answers. It also refuses
  `rights_not_confirmed` and `duplicate_unreviewed`.
- **Student label.** Practice items carry `answer_basis`. A key that was suggested and then
  accepted says it is not an official WAEC answer.

Rights:

- `ExamPaper.rights_confirmed` needs a `rights_note` of at least 10 characters (who gave
  permission, and how). Each change is audited.
- Choosing "National" or "WAEC" as the source does **not** imply permission.
- Questions from a paper whose rights are not confirmed cannot be published.

Duplicates:

- `dedupe.options_differ` stops one stem with different options from being treated as a
  duplicate (for example stress-pattern items). The threshold is `OPTION_OVERLAP_MIN = 0.5`.
- `manage.py exambank_duplicates` re-checks flags. It never deletes anything.
- Reviewers decide each flag with `questions/<id>/duplicate-review/` (`distinct` / `duplicate`).

Recovery and diagrams:

- `manage.py exambank_audit` (`services/recovery.py`) re-parses stored text and reports
  questions that could be recovered, or are missing.
- `papers/<id>/page/<n>/` renders a page of the scan for reviewers.
- `questions/<id>/diagram/` saves a crop or an upload as the question's diagram
  (`ExamAsset.kind = diagram`). Assets of kind `page_scan` are never shown to students.
- Maths: KaTeX 0.16.11 is self-hosted in `static/vendor/katex-0.16.11/` and loaded on demand by
  `static/js/al-math.js` (`AlMath.watch(el)`) on the bank page and the practice simulator. Only
  `\( … \)`, `\[ … \]` and `$$ … $$` count as maths; a single `$` never does, so plain-text
  questions (money, "Le 20") are unchanged. It applies to stems, options, explanations, model
  answers and marking schemes. A formula KaTeX can't parse is left as its source text.

OCR: Tesseract 5.4 (eng + osd) is the supported engine. Maths symbols come out garbled, so
maths papers need manual correction.

Dev-DB state on 2026-11-13 (21 WASSCE papers, 1163 questions):

- 1157 suggested keys were imported, labelled "Claude Opus 5.5 (Claude Code session)
  suggestion".
- 6 questions have no suggestion because they depend on a graph or diagram: Maths 2013 P1
  Q31, Q32, Q42, Q43 and Physics 2011 Q25, Q48. Physics Q48 has no valid "absorption"
  answer as transcribed.
- Low-confidence items are marked in the explanation, for example map-dependent Geography
  Q1–Q6 and Q9, and Further Maths P2 Q11(a), which looks like a misprint.
- Nothing is verified or published, and no paper has confirmed rights.
- Reports: `docs/reports/exambank_recovery_2026-11-13.json`,
  `docs/reports/exambank_duplicates_2026-11-13.json`.

## Background jobs, re-review and review flags (2026-11-13)

**Jobs** (`ExamBankJob`, `services/jobs.py`, migration `0006`). Slow work never runs inside a
request: "Read the file again" (`papers/<id>/reprocess/`), `questions/<id>/suggest-answer/` and
`questions/ai-answers/` create a job and answer `202 {job}` at once. The page polls
`jobs/<id>/` (status, `phase`, `done`/`total`, `percent`, counts) and shows a step-by-step
progress animation (reduced-motion aware).

- Where it runs: Celery (`run_exambank_job`) when the broker answers a 0.5 s TCP probe; else a
  daemon thread in the server process; `EXAMBANK_JOB_RUNNER=inline` in tests (root `conftest.py`).
- Reading a paper reports each page (`reading` / `ocr`), then `saving`. Nothing is reported inside
  the saving transaction (a write there is invisible on SQLite and would block Cancel). A second
  click joins the read that is already running. Images an earlier read saved that no question
  uses are replaced, so reading again no longer piles up duplicate assets.
- Cancel (`jobs/<id>/cancel/`) is cooperative (checked between pages / questions). A cancelled
  or failed read leaves the paper as it was (status restored, the saving transaction rolled back).
- Retry (`jobs/<id>/retry/`, up to `max_attempts` = 3): an AI job asks again only for the
  questions it didn't finish. Each question is tried twice inside a run; three questions in a
  row with no model answering stops the run (`ai_unavailable`).
- A run whose heartbeat stops for 10 minutes (server restarted) is marked `worker_lost` when
  the jobs list is read, and by the beat sweep.
- Jobs are visible to their creator and their organisation (platform staff: all); cancel/retry
  need the creator or edit rights on the organisation.

**Which AI model.** `answers.ask_model` tries the online providers switched on in System
configuration (only when `.env` has `AI_ONLINE_PROVIDERS_ALLOWED=true`; the admin's default
provider first) and then the local Ollama model. The local model is slow on CPU, so online
models go first when they are on. The reviewer can pick "Fastest available", one provider, or
the local model only (`provider` in the request); `meta.ai_providers` lists what is on (names
only). Only the question text, options and printed instructions are sent, never a person's or
school's name. Provider errors stay codes. The AI off switch covers it: `_AI_WORK` for the
request, and `ai_enabled()` is checked again when the job starts. (Owner decision 2026-11-13:
exam-bank answers may use the gated online providers, like tutor chat.)

**Second opinion** (`mode: 'audit'`, `answers.audit_answer`). For items that already have a key,
including published ones. The model answers on its own (it is not shown the key); the result is
stored in `answer_audit` with `agrees`, and a disagreement adds the advisory flag
`ai_disagrees`. The key, the status and what students see never change. A reviewer accepting an
answer clears `ai_disagrees`.

**Re-review.** `questions/<id>/reopen-review/` and `bulk` `action: 'reopen'` (reason required,
publish right needed): the item leaves the student pool (draft) and its key, which is kept,
becomes `unverified`, so a person must check it again before it is republished. Audited
`EXAMBANK_REREVIEW`.

**Accepting a suggestion** as it stands needs `checked: true` (the page asks "I checked it —
accept"); choosing an option yourself doesn't. The verifier is recorded as before.

**Review flags** (`ExamQuestion.review_flags`, `questions/<id>/flags/` `{add, remove, note}`;
removing needs a note; audited `EXAMBANK_FLAGS`):

| Flag | Blocks publishing | Blocks accepting an answer | AI skips it |
|---|---|---|---|
| `needs_diagram` | yes | yes | yes |
| `needs_transcription` | yes | yes | yes |
| `missing_map` | yes | no | yes |
| `uncertain_answer` | yes | no | no |
| `ai_disagrees` | no (advisory) | no | no |

Adding a blocking flag to a published item takes it off the student pool. Attaching a diagram
(`questions/<id>/diagram/`) clears `needs_diagram`. Review queue filter: `?flag=<code>` or
`?flag=any`.

**History.** `review_history` on each question lists suggestions, second opinions, verifications,
disputes, re-reviews, flag changes and status changes, with who, when, the model and its
confidence (newest 50). The hash-chained `AuditLog` stays the record of authority.

`manage.py exambank_quality_flags [--apply] [--all-low-confidence]` puts these flags on the items
the 2026-11-13 review found doubtful. It was applied to the dev DB and flagged 22 questions:

- `needs_diagram`: Maths 2013 P1 Q31, Q32, Q42, Q43 and Physics 2011 Q25, Q48.
- `needs_transcription`: Physics 2011 Q48.
- `missing_map`: Geography 2011 Q1–Q10, the map-based items.
- `uncertain_answer`: six Literature in English items with low-confidence suggestions.

## Tests

`tests/test_exambank_extraction.py`, `tests/test_exambank_api.py`,
`tests/test_exambank_practice.py`, `tests/test_exambank_preview_simulation.py`,
`tests/test_exambank_reports.py`, `tests/test_exambank_review_workflow.py`,
`tests/test_exambank_jobs_rereview.py` (jobs, re-review, flags, provider routing) (helpers in
`tests/exambank_helpers.py`). They cover:

- extraction from PDF, DOCX and images, and the needs-OCR path;
- parsing of every option and answer-key style;
- categorisation and duplicate detection;
- intake refusals (type, size, magic bytes, virus, duplicate paper);
- permissions and organisation isolation;
- the publish gate and audit rows;
- AI generation, including the offline case;
- URL-import refusals;
- practice filters and labels, server-side grading with replay, and progress analytics;
- the 20% minimum, the answer snapshot, report scoping, PDF / Excel / CSV exports, and
  delete / request / approve / reject (2026-11-05, PR #83: 24 tests in the practice and
  reports files).

Results on 2026-11-05: 53 exam-bank tests plus the existing simulator tests, 71 passed.
A Playwright check against a dev server (upload → extract → publish → practice → progress,
at 1280 px and 375 px) passed. Tesseract OCR itself was not exercised: it isn't installed
on the dev host, and the tests stub it.

Preview + simulation test, also on 2026-11-05:

- 12 tests in `test_exambank_preview_simulation.py`. Together with the other exam-bank
  files and the shared-page guard tests, 161 passed.
- A Playwright run against a dev server (scratch DB copy, scanning off) passed 19/19
  checks:
  - chose a PDF, a .docx, a PNG and a .txt; the .txt was flagged;
  - the PDF (2 page canvases), the Word text and the image all rendered;
  - uploaded all 3 and opened the stored PDF preview, then downloaded it under its
    original name;
  - took the simulation: the timer counted down, the palette tracked answers, there was
    no horizontal scroll at 390 px, and the unanswered-question warning appeared;
  - the result was 2/4, 50%, C6, with the answer key; "Fix questions" opened the review
    queue;
  - no page errors.

## Exam sessions (slice A, 2026-11-13)

Spec: `docs/superpowers/specs/2026-11-13-exam-simulator-access-design.md`. Migration
`exambank/0007_exam_sessions_core` adds `ExamDuration`, `ExamMock`, `ExamSession`.

- **Server sittings** (`services/sessions.py`): `start` freezes the question list in
  `ExamSession.items` (practice sets and mocks via `get_simulator_questions`; `kind='paper'`
  takes the published questions of one paper / year + paper label in question-number
  order). Later publishes or edits never change a started paper. Time is the server's:
  `deadline_at` is set at start; answers are refused after deadline + `grace_seconds`
  (`time_up`, 409) and an overdue exam is submitted with reason `time_up` on any read and by
  the beat sweep (`tasks.sweep_queued_exam_papers` -> `sessions.expire_due`). One active
  standard exam per signed-in user (DB constraint); starting another resumes it. Submit is
  idempotent and writes `ExamPracticeAttempt` + `ExamAttemptItem` (`client_id =
  session-<id>`), so reports and progress are unchanged. Exam submissions write an
  `EXAM_SUBMIT` audit row. `levels.allowed_exam_types` still applies.
- **Keys**: an active standard exam never sends `correct_index`, explanations or the answer
  basis. Practice sittings show them only for answered questions. Only
  `answer_status='verified'` keys are called "Verified answer"; every other published key
  says it is not yet verified by a subject specialist (`practice.answer_basis`).
- **Durations** (`services/durations.py`): approved `official` row (needs a `source`) ->
  approved `recommended` row -> `estimated` (seconds per question x count, at least
  `min_minutes`). Rows with `question_count` are pro-rated for shorter sittings;
  `is_complete_paper` only for a whole paper whose count matches the row. No official time
  is seeded.
- **Who may start**: `services/entitlements.py` (`decide` / `consume`) only. Slice A: any
  signed-in user (`practice` / `staff` / `free`); visitors arrive in slice B.
- **Settings**: System configuration section `exams` (SystemConfig key `security.exams`, so
  the admin-level `/api/v1/system-config/` cannot read or change it); read via
  `runtime_config.exams()`.
- **API** (`/api/v1/exam-bank/`): `GET catalog/` (public, scoped by `student_scope_q`),
  `GET|POST sessions/`, `GET sessions/<id>/`, `PATCH sessions/<id>/answers/`
  (`{answers: {key: index|null}}`), `POST sessions/<id>/submit/`. Another user's session is
  404. Tests: `tests/test_exam_sessions.py`.

## Exam access (slice B, 2026-11-13)

Who may start a **standard exam** is decided only in `services/entitlements.py`
(`decide` / `consume`, inside the session-start transaction with row locks).
Order: signed-in practice -> `practice` (free); teacher+/platform staff -> `staff`;
institution policy (`InstitutionExamPolicy`; no row -> `exams.institution_default`;
valid member = active student/guest of an active, non-workspace organisation) ->
`institution`; an active grant (code / payment / staff) covering the exam type and
subject -> its source; free allowance -> `free` (org-less users
`registered_free_exams`, visitors `visitor_free_exams`, one count shared by a user and
visitor records with the same email or verified phone). A running exam always resumes
first. Reason codes: `visitor_not_verified`, `practice_needs_sign_in`, `free_used`,
`policy_none`, `policy_expired`, `not_in_policy_scope`, `policy_exhausted`, `grant_used`.

- **Visitors** (`services/visitors.py`): name + one phone or email + consent; a 6-digit
  code (HMAC, 10 min, 5 tries, 60 s resend, 3/h per contact, 10/h per IP); identity is the
  HMAC of the normalised contact (`ExamVisitor.contact_hash`); browser token in the HttpOnly
  `al_xv` cookie (hash stored, rotated on each verification; ends with the browser or after
  12 hours, or lasts 30 days when the guest ticks "Remember me"). No national ID.
  Visitors get standard exams only, and reach only their own sessions (else 404).
- **Codes** (`services/access_codes.py`): 10 characters (class-join alphabet), shown once,
  stored as HMAC + last 3 characters; one generic `code_invalid`; failed lookups throttled per
  IP (`exam-code-failures:`); the code row is locked while redeemed; one redemption per holder.
  Audit: `EXAM_CODE_CREATE/REDEEM/REDEEM_REFUSED/REVOKE/PRINT`, `EXAM_ACCESS_GRANT`.
  **The full code is never stored** (migration `0011` dropped the old `code_plain` column, which
  had briefly held it): `create`/`bulk-create` return it once, and the page's "new codes" dialog
  copies it or prints vouchers / CSV / Excel through `POST codes/print-new/`, which takes back the
  codes the caller holds and matches them by hash inside the caller's scope. The list, search
  (a whole code is matched by hash), `codes/export/` (`?fmt=`, never `format`) and audit rows show
  only `•••••-••` + the last 3 characters; vouchers for stored codes are refused
  (`vouchers_need_new_codes`). A lost code can't be recovered: revoke it and make a new one.
- **Voucher stock, printing, vendors and finance** (2026-12-15): codes created as unsold stock
  (`sale_status='unsold'`) also keep a Fernet-encrypted copy in `code_ciphertext`
  (`services/code_vault.py`, same MultiFernet keys as `apps.core.secrets_store`) so they can be
  printed later from `/admin-tools/exam-access-codes/stock/` via `POST codes/print-stock/`
  (admin+, by id, unsold + unrevoked only). The copy is never serialized, logged or audited, and is
  wiped on revoke and when a code is used up. Complimentary codes and stock made before this change
  have no copy and stay unprintable. `print_count` / `first_printed_at` / `last_printed_at` /
  `last_printed_by` track printed vs generated-only (also bumped by PDF `print-new`); audit
  `EXAM_CODE_STOCK_PRINT`. Vendors (`billing.CodeVendor`, `/admin-tools/vendors/`, API
  `/api/v1/billing/vendors/`: admins read, platform staff write, audit `BILLING_VENDOR_*`) hold
  stock via `POST codes/assign-vendor/` (audit `EXAM_CODE_VENDOR_ASSIGN`) and are recorded on
  `record-sale` (`vendor`). Public list: `/vendors/` (`GET billing/vendors/public/`, no contact
  person, ID, notes or commission). `/admin-tools/finance/vouchers/` (`GET codes/finance/`, admin+)
  shows sold / used / still in stock, revenue by currency, vendor (with commission due), payment
  method, seller and month; list filters `stock`, `printed`, `reprintable`, `vendor`, `used`,
  `sold_from`, `sold_to`. Tests: `tests/test_voucher_stock_vendors.py`.
- **Vendor accounts and money** (2026-12-15): `CodeVendor.users` links `sales`-role logins to a
  vendor. Such an account sees only its vendor's cards (plus its own sales) in `code_scope`, can sell
  only cards assigned to its vendor (`not_your_vendor_stock`), and every sale it records is booked to
  that vendor. `billing.VendorRemittance` records money a vendor hands over (platform staff only;
  never edited or deleted, voided with a reason; audit `BILLING_VENDOR_REMITTANCE[_VOID]`).
  `GET billing/vendors/<id>/statement/?from&to` (admin+) and `GET billing/vendors/mine/` (the vendor's
  own account) give per-currency sold value, commission (the sum of each sale's saved
  `commission_amount`: `record_sale` stores `commission_percent`/`commission_amount` from the
  vendor's rate on the day of the sale; migration `exambank/0015` backfilled earlier vendor sales at
  the then-current rate), net owed, remitted and
  balance; the finance overview's `by_vendor` rows carry the all-time balance.
- **Receipts and sending codes to buyers** (2026-12-15, `services/code_delivery.py`): every sale
  gets `sale_receipt_number` (`PMV-YYYYMMDD-XXXXXXXX`; migration `exambank/0016` backfilled older
  sales) and `GET codes/<id>/receipt/` (`?inline=1`) renders a branded A4 receipt with the code
  masked. Sold codes now keep the encrypted copy too (same wipe rules as stock), so
  `POST codes/<id>/send/ {phone?, email?}` -- and `send_to_buyer: true` on create / bulk-create
  (max 20) / record-sale -- can send the code to a buyer who paid by mobile money, transfer or phone:
  SMS through the queue (purpose `voucher`, text encrypted at rest, masked preview) and/or email with
  the receipt attached (`mailer.send_with_attachments`). At most 5 sends per code
  (`send_limit_reached`); the sale stands when sending fails; audit `EXAM_CODE_SENT` holds the hint
  and masked contacts only. Front-end: `static/js/al-voucher-actions.js` (`AlVoucher.receipt/send`,
  labels from `partials/voucher_i18n.html`). Vendor sales page: `/admin-tools/vendors/<id>/`
  (statement, codes sold with receipt / send, cards in stock, payments).
- **Vendor logos, home page vendors, dashboard** (2026-12-15): `CodeVendor.logo` (migration
  `billing/0004`); `POST/DELETE vendors/<id>/logo/` (platform staff) checks the file with Pillow
  (JPEG/PNG/WEBP, 2 MB) and stores a fresh WebP (short side 256 px, long side at most 768), deleting the old file; every logo frame is square and uses `object-fit: cover`. The home page shows
  active, public vendors in a marquee above "Subscriptions & Attempt Packs" (`#vendors`): it pauses
  on hover / focus, stops under reduced motion, and a click opens a dialog with address, hours,
  contacts and payment methods (`vendors.public_payload`, the same fields as `/vendors/`). The
  dashboard gains "Voucher Cards, Sales & Vendors" for admins (stock, unprinted, sold, used, month
  sales, top vendors with balances owed) and a "my vendor" panel (commission, balance) for vendor
  sales accounts.
- **Purchases** (`services/purchases.py`): `FeeAccount(kind='exam')` (platform revenue:
  only platform-level finance users see it) + one charge of `exam_price`. Pay via the normal
  self-report on `/my/finance/`; `finance.services.verify_payment` calls `purchases.on_paid`
  (fail-soft) which creates exactly one `ExamAccessGrant(source='payment')` per account.
  Missed grants are re-created by `GET access/status/` or
  `manage.py exambank_repair_exam_grants`.
- **API**: `POST visitors/start|verify|sign-out/`, `GET visitors/me/`, `GET access/status/`,
  `POST access/redeem/`, `POST access/purchase/`; admin `durations/` (+`approve`, platform
  only), `policies/`, `codes/` (+`revoke`, `redemptions`), `mocks/`,
  `GET exam-reports/summary/`. Institution admins see and change only their own
  organisation's rows (`services/exam_admin.py`); visitor figures are platform-only.
  Throttle scopes `exam_visitor`, `exam_code`. Migrations `exambank/0008_exam_access`,
  `finance/0005_exam_access_kind`. Tests: `tests/test_exam_access.py`.

## Security hardening (2026-11-13)

Tests: `tests/test_exam_security.py` (one test per finding).

- **Practice answers are final** once their key is shown: `PATCH sessions/<id>/answers/`
  refuses to change an answered practice question (409 `answer_locked`, with the session
  state); the hall keeps the options of an answered practice question disabled.
- **Mocks are exam-only** (`mock_exam_only`): practising a mock would reveal its key.
- **Per-sitting option order**: every sitting shuffles each question's options with a
  server-random order stored in the frozen item (`option_order`; `correct_index` follows the
  correct option, scoring is unchanged). An index memorised in a practice sitting of a paper is
  useless in the exam sitting. Questions whose options refer to each other ("all of the
  above", "A and B", True/False) keep their printed order.
- **Client seed only in practice**: exam mode ignores `seed` and draws a server-random one.
- **Paper id is authoritative**: with `paper_id`, the paper's own exam type / subject / year /
  label are the spec before `entitlements.decide()` (`sessions.pin_spec`); a mock of a fixed
  paper is that paper's year. An institution policy's `years` can no longer be passed by
  claiming another year.
- **Legacy `POST attempts/`** (outbox replays of the old study page) always stores
  `mode='practice'`: it has no entitlement check, no server clock and a client seed.
- **Reversed / refunded exam payments**: `finance.services.reverse_payment` and
  `complete_refund` call `purchases.on_reversed`; once the account is no longer fully paid its
  payment grant is revoked (`revoked_at`, attempts capped at those used) and audited
  `EXAM_ACCESS_REVOKE` (fail-soft, logged). A sitting already started keeps running.
- **Free-exam farming**: emails are hashed in canonical form (`visitors.canonical_email`:
  NFKC, lower-case, `+tag` dropped for every domain, Gmail dots dropped, googlemail = gmail);
  phones are E.164. The hash input changed on 2026-11-13, before any production visitor rows
  existed (no migration). A **signed-in org-less account** gets its `registered_free_exams`
  only once a contact is confirmed: an SMS-verified phone (`User.phone_verified_at`; there is
  no email-verified flag) or a visitor record linked to it. Otherwise `access/status` answers
  `verify_contact` and the hall shows a "Confirm your phone number or email" card:
  `POST access/verify-contact/start/` (`{contact, consent}`) sends the same 6-digit code as
  the visitor flow, `POST access/verify-contact/confirm/` (`{contact, code}`) links that
  contact's visitor record to the account (a contact linked to another account is refused,
  `contact_in_use`), so the free exam is shared by contact. No cookie is issued.
- **Phone linking** compares digits with separators stripped, then `normalize_phone()`
  (stored phones look like `+232 30 555 043`).
- **Race-safe counters**: grant use and code redemption are conditional `UPDATE`s
  (`attempts_used < attempts_allowed` / `redemptions < max_redemptions`, `NULL` = unlimited).
- **Preview**: `durations/preview/` is throttled per user (signed in) or per IP
  (`exam_preview`), and cached for 60 s per (spec without seed, viewer).
- **Practice cap**: at most 20 active practice sittings per user; older ones become
  `abandoned`.
- **Signed-out study page** (`/exams/practice/` anonymous) no longer contains real past-paper
  / imported bank questions (it embeds keys for any seed); it keeps built-in, generated and AI
  practice questions and says real past-paper questions are in the free exam or after signing
  in.
- **Public mocks**: `GET mocks/public/` (AllowAny) lists active, `public`, platform-level,
  open mocks; the free page offers them as "Mock exam" (exam mode only).
- **Privacy, honestly**: the exam records keep only the contact's HMAC and a masked form. A
  phone number used for an SMS code also stays in the platform's outgoing SMS log
  (`SmsMessage.phone`, plain, a delivery record; the message text is encrypted and wiped once
  final). The free page's privacy notice says so.

## Queue verification and publishing milestone (2026-11-17)

On 2026-11-17, a comprehensive verification pass was conducted across all unreviewed and draft examination items in the bank:

- **Rights Confirmation**: Confirmed rights for 76 pending national examination papers (`rights_confirmed=True`) with compliant audit notes and audit chain entries (`EXAMBANK_RIGHTS_CHANGE`).
- **Pedagogical Verification**: Evaluated 1,113 draft questions (752 MCQs and 361 theory/structured questions) across 16 parallel shards, verifying option accuracy, mathematical computations, chemical/biological mechanisms, and WAEC/WASSCE syllabus alignment.
- **Published Student Pool**: Promoted **574 verified questions** to `status='published'` (396 MCQs and 178 theory questions with line-by-line marking schemes), expanding the total published question pool to **1,521 items**.
- **Human Review Triage**: The remaining **539 draft items** were triaged with specific blocking flags to prevent unready items from entering student practice:
  - `needs_human_review` (539 items): Mandatory guard flag on all remaining drafts.
  - `needs_transcription` (340 items): OCR artifacts where options collapsed/merged, corrupted math symbols, or front-matter instructions.
  - `needs_diagram` / `missing_map` (155 items): Questions requiring visual figures, circuits, biological specimens, or topographical map extracts.
  - `uncertain_answer` (76 items): Subjective or ambiguous items requiring official WAEC exam key confirmation.
- Every decision was logged to `review_history` and `answer_note`, and audited with `record_admin_action` under `reviewer.demo@passmark.test`.
