# Exam Bank File Upload Interface Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transform `/admin-tools/exam-bank/#add` into an enterprise-grade upload workstation supporting drag-and-drop, multi-file selection, safe ZIP unpacking, multi-format extraction (PDF, DOCX, DOC, TXT, JSON, CSV, XLSX, XLS), animated progress telemetry, upload history, and an interactive Final Review pre-commit staging modal.

**Architecture:** Extend backend extraction (`apps/exambank/services/`) with a secure ZIP archive unpacker (`archive.py`) and tabular/text extractors (`extraction.py`), wire a batch upload and staged preview API (`views.py`), and redesign the `#add` tab (`templates/admin_tools/exam_bank.html`) with Alpine.js queue telemetry and a pre-commit review drawer.

**Tech Stack:** Django 5, DRF, Python stdlib (`zipfile`, `ElementTree`, `csv`, `json`), PyMuPDF, Tailwind CSS tokens (`--t-*`), Alpine.js, SVG primitives.

**Spec:** [`docs/superpowers/specs/2026-11-17-exam-bank-file-upload-redesign-design.md`](file:///E:/passmark/docs/superpowers/specs/2026-11-17-exam-bank-file-upload-redesign-design.md)

## Global Constraints
- Zero external CDN dependencies; all styles use existing CSS variables (`--t-*`) and local icons.
- Strict ZIP bomb defense (compression ratio < 100:1, uncompressed cap 100 MB, max 100 files).
- Strict directory traversal defense (`../` removal, absolute path stripping, skip `__MACOSX` and `.DS_Store`).
- Idempotent deduplication via SHA-256 and `pipeline.add_question` rules.
- Maintain full backward compatibility with existing single-file upload, OCR, and AI generation flows.

## Review Focus
- Attempted ZIP bomb or massive expansion rejected before disk exhaustion.
- Path traversal attack in ZIP archive (e.g. `../../etc/passwd`) sanitized to safe basename.
- CSV/Excel file with mixed casing or unusual delimiters detected and parsed into valid question candidates.
- Large upload with network interruption or client cancel leaves no orphaned locks or corrupted records.
- Staged final review modal allows correcting stems/options before saving to the bank.

---

### Task 1: Safe ZIP Archive & Compression Security Service

**Files:**
- Create: `apps/exambank/services/archive.py`
- Create: `tests/test_exambank_archive.py`
- Modify: `config/settings/base.py`

**Steps:**
- [ ] Write failing tests in `tests/test_exambank_archive.py` testing safe ZIP unpacking, zip bomb rejection (high ratio / oversized), path traversal sanitization, and unsupported member filtering.
- [ ] Run `pytest tests/test_exambank_archive.py` and verify failure.
- [ ] Add `EXAMBANK_ZIP_MAX_UNCOMPRESSED_MB = 100` and `EXAMBANK_ZIP_MAX_FILES = 100` to `config/settings/base.py`.
- [ ] Implement `apps/exambank/services/archive.py` with `unpack_zip(file_obj_or_path, max_uncompressed_bytes=..., max_files=...)` yielding sanitized `(filename, content_bytes, ext)` tuples.
- [ ] Run `pytest tests/test_exambank_archive.py` and verify 100% pass.
- [ ] Commit with message: `feat(exambank): add safe ZIP archive extraction service with security guards`.

---

### Task 2: Multi-Format Question Extractors (CSV, XLSX, TXT, JSON)

**Files:**
- Modify: `config/settings/base.py`
- Modify: `apps/exambank/services/extraction.py`
- Create: `tests/test_exambank_tabular_extraction.py`

**Steps:**
- [ ] Write failing tests in `tests/test_exambank_tabular_extraction.py` testing CSV, XLSX, and TXT parsing into text / question structures.
- [ ] Run `pytest tests/test_exambank_tabular_extraction.py` and verify failure.
- [ ] Update `EXAMBANK_UPLOAD_EXTENSIONS` in `config/settings/base.py` to include `txt`, `json`, `csv`, `xlsx`, `xls`, `zip`.
- [ ] Extend `sniff_matches()` in `apps/exambank/services/extraction.py` to validate `xlsx`, `zip`, and text formats.
- [ ] Implement `extract_csv()` and `extract_xlsx()` (using stdlib `zipfile` + `ElementTree` for Office Open XML sheets) in `extraction.py`.
- [ ] Implement `extract_txt()` in `extraction.py`.
- [ ] Update `extract()` router in `extraction.py` to route all new extensions.
- [ ] Run `pytest tests/test_exambank_tabular_extraction.py` and verify 100% pass.
- [ ] Commit with message: `feat(exambank): add CSV, XLSX, TXT, and JSON extractors without external dependencies`.

---

### Task 3: Batch Upload, Extraction Staging & History APIs

**Files:**
- Modify: `apps/exambank/services/pipeline.py`
- Modify: `apps/exambank/views.py`
- Modify: `config/urls.py`
- Create: `tests/test_exambank_batch_upload.py`

**Steps:**
- [ ] Write failing tests in `tests/test_exambank_batch_upload.py` for `POST /api/v1/exam-bank/papers/upload-batch/`, ZIP handling, pre-commit staging preview, and `GET /api/v1/exam-bank/papers/history/`.
- [ ] Run `pytest tests/test_exambank_batch_upload.py` and verify failure.
- [ ] In `apps/exambank/services/pipeline.py`, add `process_batch_upload(files, user, organization, meta)` handling individual files and unpacked ZIP archives.
- [ ] In `apps/exambank/views.py`, add `@action(detail=False, methods=['post'], url_path='upload-batch')` on `ExamPaperViewSet`.
- [ ] In `apps/exambank/views.py`, add `@action(detail=False, methods=['get'], url_path='history')` on `ExamPaperViewSet` returning recent uploads and processing statuses.
- [ ] In `apps/exambank/views.py`, add `@action(detail=False, methods=['post'], url_path='stage-preview')` to parse uploaded files into an editable staging structure without committing to the bank.
- [ ] In `apps/exambank/views.py`, add `@action(detail=False, methods=['post'], url_path='commit-staged')` to save approved questions into `ExamPaper` and `ExamQuestion`.
- [ ] Run `pytest tests/test_exambank_batch_upload.py` and verify 100% pass.
- [ ] Commit with message: `feat(exambank): add batch upload, staging preview, and upload history APIs`.

---

### Task 4: Frontend Upload Workstation UI & Telemetry

**Files:**
- Modify: `templates/admin_tools/exam_bank.html`
- Create: `static/js/exambank/upload_station.js`
- Create: `tests/test_exambank_upload_ui.py`

**Steps:**
- [ ] Write tests in `tests/test_exambank_upload_ui.py` checking upload workstation elements, dragover classes, format chips, and progress indicators.
- [ ] Create `static/js/exambank/upload_station.js` providing Alpine.js helpers for drag-and-drop event handling, file queue management, XHR upload progress with bytes/speed/ETA calculation, and ZIP expansion.
- [ ] In `templates/admin_tools/exam_bank.html`, redesign `#add` tab:
  - Hero drag-and-drop dropzone with animated border, file type tags, and browse buttons.
  - Interactive file queue list with format icons, sizes, progress bars, status badges, and remove/retry buttons.
  - Download sample template buttons for CSV and Excel.
  - Collapsible shared paper metadata bar (Exam Type, Subject, Year, Sitting, Rights Note).
  - Recent uploads history table with status chips and refresh.
- [ ] Run `pytest tests/test_exambank_upload_ui.py` and `tests/test_shell_chrome.py`.
- [ ] Commit with message: `feat(ui): redesign exam bank #add upload workstation with drag-drop and progress telemetry`.

---

### Task 5: Final Review Pre-Commit Staging Modal & Correction Flow

**Files:**
- Modify: `templates/admin_tools/exam_bank.html`
- Modify: `static/js/exambank/upload_station.js`
- Create: `tests/test_exambank_final_review.py`

**Steps:**
- [ ] Write failing tests in `tests/test_exambank_final_review.py` testing pre-commit preview, stem/option corrections, and batch save.
- [ ] In `templates/admin_tools/exam_bank.html`, add `#xb-final-review-modal`:
  - Header with extraction summary metrics (e.g. `48 MCQ, 2 Theory parsed`).
  - Card list of questions with editable stem textareas, option radio toggles for verified answer keys, and delete button.
  - Diagram thumbnail preview if captured.
  - Save button: `"Confirm & Save N Questions to Bank"`.
- [ ] Wire modal to `commit-staged` endpoint and update review queue seamlessly.
- [ ] Run `pytest tests/test_exambank_final_review.py` and verify 100% pass.
- [ ] Commit with message: `feat(exambank): add interactive final review modal for pre-commit question validation`.

---

### Task 6: Comprehensive End-to-End Test Suite & Verification

**Files:**
- Create: `tests/test_exambank_upload_e2e.py`
- Modify: `PROGRESS.md`

**Steps:**
- [ ] Write end-to-end integration tests in `tests/test_exambank_upload_e2e.py`:
  - Uploading a ZIP archive containing a PDF, a CSV, and a DOCX.
  - Inspecting progress and verification of unpacked papers.
  - Testing pre-commit staging, editing question stem, and saving to question bank.
  - Verifying duplicate upload prevention and error handling.
- [ ] Run all exambank test suites (`tests/test_exambank_*.py`).
- [ ] Run `tests/test_shell_chrome.py` and `tests/test_ui_primitives.py`.
- [ ] Record Session 42 in `PROGRESS.md`.
- [ ] Commit with message: `test(exambank): add comprehensive e2e test suite for multi-format upload workstation`.

---

## Execution Choice
Execute inline in the current workspace or invoke subagents. All tests will be verified before completion.
