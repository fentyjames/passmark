# Past Examination Questions Bank + Practice — design (2026-11-05)

Builds on `/exams/practice/` (`apps/curriculum/services/exam_simulator.py`,
`templates/curriculum/exam_simulator.html`). Nothing there is replaced: the
paper builder gains a new question source, new filters, and server-side
recording. New code lives in a new app, `apps/exambank`.

## What exists today (audit)

- One view, `national_exam_simulator_view`, builds a seeded paper
  (`?tier&subject&count&mode&paper=<hex seed>`) from three sources: the
  viewer's school `QuestionBank`s (org-scoped), the built-in JSON bank
  (`data/national_exam_questions.json`, ~170 MCQs), and maths generators.
- Grading is entirely client-side; history lives in `localStorage` per user
  per device. Nothing reaches the server, so no cross-device progress and no
  analytics.
- The paper is shipped with answers (practice mode needs instant feedback
  offline). Keep that, but never trust a client score.

## Data model (`apps/exambank`)

| Model | Purpose | Key fields |
|---|---|---|
| `ExamPaper` | An uploaded/imported source document | `organization` (null = national, platform staff only), `exam_type` (WASSCE/BECE/NPSE), `subject`, `year`, `paper_label`, `sitting`, `source_kind` (upload/url/manual), `source_url`, `source_attribution`, `rights_note`, `rights_confirmed`, `file` (private storage), `file_sha256` (dedupe), `status` (queued→processing→extracted / needs_ocr / failed), `error_code`, `page_count`, `extracted_text`, `stats` JSON |
| `ExamPaperAsset` | Diagram/image extracted from a page | `paper`, `page`, `image` (downscaled, media), `width/height` |
| `ExamQuestion` | One bank item | `organization` (null = national), `paper` (null for AI/manual), `exam_type`, `subject`, `topic`, `subtopic`, `year`, `question_number`, `question_type` (mcq/true_false/short_answer/structured), `stem`, `options` [{text,is_correct}], `correct_answer`, `explanation`, `instructions`, `diagram` FK→asset, `difficulty`, `origin` (past_paper/ai_generated/teacher/imported), `status` (draft/approved/published/rejected), `content_hash`, `duplicate_of`, `category_confidence`, `ai_model`, reviewer + timestamps |
| `ExamPracticeAttempt` | One recorded paper | `student`, `client_id` (idempotent outbox replays), `exam_type`, `subject`, `filters` JSON, `mode`, `paper_seed`, `total/correct/percentage/grade`, `time_used_seconds`, `timed_out`, `submitted_at` |
| `ExamAttemptItem` | One graded answer (analytics source) | `attempt`, `question` FK (nullable), `question_key`, `topic`, `is_correct`, `answered` |

Authentic vs AI: `origin` is a required field and every student-facing label
derives from it ("WASSCE 2019 past question" vs "AI practice question").
Year and source are copied onto each question from its paper and kept even
if the paper row is later deleted (`SET_NULL`).

## Pipeline

1. **Upload** (PDF / DOCX / PNG / JPG / WEBP, ≤25 MB) → extension + magic
   check → ClamAV via `scan_file` (fails closed like every other upload) →
   SHA-256; the same file in the same scope is refused (409 with the existing
   paper id) → private storage `EXAMBANK_PRIVATE_ROOT` → task queued.
2. **Background task** `process_exam_paper` (Celery; inline fallback when no
   broker, same pattern as lesson variants): text per page (PyMuPDF; DOCX via
   stdlib zip+XML), OCR per page/image through the `tesseract` binary when
   installed (`TESSERACT_BIN`, argv list, no shell), else status `needs_ocr`
   — the reviewer can paste text and re-run parsing. Embedded images become
   `ExamPaperAsset`s.
3. **Parse** numbered questions, A–E options (one per line or inline),
   section instructions, and an answer key section ("1. C  2. A", "1-C").
4. **Categorise**: exam type / year / subject from text + filename; topic and
   subtopic from a keyword taxonomy (`data/exam_taxonomy.json`); question type
   from shape; difficulty heuristic. Confidence stored for the reviewer.
5. **Dedupe**: normalised stem+options hash (exact → skipped, counted);
   near-duplicate (difflib ≥ 0.9 on normalised stems in same exam/subject) →
   saved as draft with `duplicate_of` set for the reviewer.
6. **Review**: everything lands as `draft`. Edit → approve → publish (or
   reject). Only `published` questions reach students.

## AI generation

Uses the existing local path (`get_ollama_client`, `_normalize_item`,
`_extract_json` from `ai_companion.py`), model from
`runtime_config.ai_tutor()`. Few-shot examples come from published past
questions in the same exam/subject/topic. Output is `origin=ai_generated`,
`status=draft` — a human publishes it. No placeholders are saved when the
model is offline (the endpoint answers `ai_unavailable`). The endpoint sits
under `_AI_WORK` so the AI off-switch covers it.

**Deliberate deviation from the brief:** "configurable AI providers" is
honoured as *configurable local model* only. CLAUDE.md §0 forbids routing
quiz/question generation to hosted providers (owner decision 2026-10-30:
online AI is tutor chat only). Extending it needs the owner's sign-off.

## Online collection

No crawler. "Import from URL" fetches **one** document an administrator
names, with a required rights attestation + licence note, through
`apps/core/outbound.py` (public HTTPS only, re-resolved before connecting),
no redirects, `robots.txt` honoured, 25 MB cap, content-type allowlist; the
source URL and attribution are stored on the paper. A structured JSON import
(the built-in bank's format plus `year`) covers banks shared by exam bodies or
partner schools.

## Practice integration

- `get_simulator_questions` gains a fourth source: published `ExamQuestion`s
  (national + viewer's organisation), MCQ/true-false only (auto-markable).
- New filters: topic, year, difficulty, source (all / past papers / AI).
- Items carry `origin`, `year`, `diagram` URL; the page labels them.
- On submit the page posts `{client_id, paper params, answers[{id, choice_text}]}`
  through `Auth.apiFetchQueued` (offline outbox). The server **rebuilds the
  paper from the same seed and grades it itself**; the client score is never
  stored. Idempotent on `(student, client_id)`.
- `/exams/progress/` (server-rendered): attempts trend per subject, weakest
  topics (≥3 answers, lowest accuracy), and one-click "practise this topic"
  papers.

## Administration

`/admin-tools/exam-bank/` (Alpine + DRF): overview stats; papers (upload,
import from URL, status, re-process, delete); review queue (filters, inline
edit, approve / publish / reject, bulk publish, duplicate flag); generate with
AI. Access (`apps/exambank/permissions.py`): superadmin + admin manage and
publish; teachers need the `exambank.manage_exambank` grant to upload/edit and
`exambank.publish_exambank` to publish. National (org-less) content only by
superadmin or an org-less admin. Everyone else is scoped to their own
organisation. Publish/reject/delete write `record_admin_action` rows.

## Tests

`tests/test_exambank_*.py`: extraction (generated PDF, DOCX, image without
OCR), parsing + answer keys, categorisation, duplicate detection, upload
permissions/scan/dedupe, URL import guards, AI generation (mocked model,
offline), practice paper sourcing + filters + tenant isolation, server-side
grading, idempotent replay, progress analytics.

## Out of scope (this slice)

Self-marked short-answer/structured practice in the simulator (stored and
reviewable, not yet practised), diagram cropping inside a page, translation of
question content, hosted-AI generation.
