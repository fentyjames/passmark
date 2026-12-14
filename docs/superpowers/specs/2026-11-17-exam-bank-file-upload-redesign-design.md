# Exam Bank File Upload Interface Redesign — Design Specification

**Date:** 2026-11-17  
**Branch:** `feat/exambank-answer-review`  
**Target Surface:** `/admin-tools/exam-bank/#add` and `/api/v1/exam-bank/papers/`  
**Target Users:** Platform Superadmins, School Administrators, and Exam Reviewers (`exam_reviewer`)

---

## 1. Executive Summary & Goals

The Exam Bank file intake interface at `/admin-tools/exam-bank/#add` is the front door for digitizing past national and institutional examination papers (WASSCE, BECE, NPSE, and school assessments).

This design transforms the file upload section from a basic multi-file form into a modern, responsive, accessible, and resilient **Upload Workstation** supporting:
1. **Drag-and-Drop & Multi-Method Intake:** Single file selection, browser multi-select, drag-and-drop dropzones with visual feedback, and ZIP archive batch uploads.
2. **Comprehensive Format Support:**
   - Documents: PDF (`.pdf`), Word (`.docx`, `.doc`), Text (`.txt`).
   - Tabular / Structured: JSON (`.json`), CSV (`.csv`), Excel (`.xlsx`, `.xls`).
   - Archives: ZIP (`.zip`).
3. **Real-time Progress & Telemetry:** Per-file and aggregate upload progress bars, byte counts, transfer rates, estimated time remaining, and processing stage pills (`uploading`, `scanning`, `extracting`, `parsing`, `ready_for_review`).
4. **Safe ZIP Archive Unpacking:** Automated extraction and per-file ingestion with strict zip bomb prevention (100:1 ratio cap, 100 MB max expanded), path traversal (`../`) sanitization, and malicious file exclusion.
5. **Interactive File Management Queue:** Active queue table displaying format icons, file sizes, extraction counters, format badges, and remove / retry controls.
6. **Robust Question Extraction:** Text and tabular parsers extracting questions, options, answer keys, explanations, and metadata into structured question candidates.
7. **Validation & Protection:** Magic-byte content verification, ClamAV anti-virus scanning, SHA-256 duplicate detection, file size gates, and inline diagnostic error messaging.
8. **Upload History:** Recents drawer / list tracking previous uploads, status outcomes, error codes, and retry buttons.
9. **Final Review Pre-Commit Staging:** An interactive preview modal allowing reviewers to inspect parsed questions, adjust stems and choices, verify answers, and selectively commit items into the question bank.

---

## 2. Architecture & Data Flow

```
[Browser / Administrator]
        │
        ├── (1) Drag-and-drop / Select files (.pdf, .docx, .txt, .json, .csv, .xlsx, .zip)
        ▼
[Frontend Upload Workstation]
        │  - Validates extension, size (<25MB doc, <50MB zip), non-empty
        │  - Calculates upload speed, ETA, and animated progress
        ▼
[POST /api/v1/exam-bank/papers/upload-batch/]
        │
        ├── (2) Security & Intake Layer (`apps/exambank/services/pipeline.py`)
        │       ├── ClamAV Virus Scan (`apps.core.scanning`)
        │       ├── Magic Byte Sniffing (`sniff_matches`)
        │       └── SHA-256 Duplicate Check
        │
        ├── (3) Archive Handler (`apps/exambank/services/archive.py`)
        │       ├── If ZIP: validate compression ratio (<100:1), total size (<100MB)
        │       ├── Sanitize paths (no `../`, no root slashes, skip __MACOSX)
        │       └── Unpack supported items into individual paper tasks
        │
        ├── (4) Extraction Engine (`apps/exambank/services/extraction.py`)
        │       ├── PDF -> PyMuPDF + Tesseract OCR fallback
        │       ├── DOCX -> XML Paragraph & Table extraction
        │       ├── TXT -> Line-buffered text reader
        │       ├── CSV / XLSX -> Standard tabular column reader
        │       └── JSON -> Schema validator & importer
        │
        ├── (5) Question Parser (`apps/exambank/services/parser.py`)
        │       └── Stems, Options (A-F), Keys, Explanations, Metadata
        │
        ▼
[Staged Extraction Payload / Draft ExamPaper & ExamQuestion]
        │
        ├── (6) Final Review Modal (Interactive correction before commit)
        ▼
[Exam Question Bank (Drafts / Verified)]
```

---

## 3. Backend Implementation Details

### 3.1 Extended Format Support (`config/settings/base.py` & `apps/exambank/services/extraction.py`)
- Update `EXAMBANK_UPLOAD_EXTENSIONS`:
  ```python
  EXAMBANK_UPLOAD_EXTENSIONS = [
      'pdf', 'docx', 'doc', 'txt', 'json', 'csv', 'xlsx', 'xls', 'zip',
      'png', 'jpg', 'jpeg', 'webp'
  ]
  EXAMBANK_ZIP_MAX_UNCOMPRESSED_MB = 100
  EXAMBANK_ZIP_MAX_FILES = 100
  ```

### 3.2 Magic Byte Sniffing Extensions (`apps/exambank/services/extraction.py`)
```python
_SIGNATURES = {
    'pdf': (b'%PDF',),
    'docx': (b'PK\x03\x04',),
    'xlsx': (b'PK\x03\x04',),
    'zip': (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08'),
    'png': (b'\x89PNG',),
    'jpg': (b'\xff\xd8\xff',),
    'jpeg': (b'\xff\xd8\xff',),
    'webp': (b'RIFF',),
    # TXT, CSV, JSON are validated via UTF-8 / ASCII decode sniffing
}
```

### 3.3 Safe ZIP Extraction Service (`apps/exambank/services/archive.py`)
- **Zip Bomb Defense:**
  - Track uncompressed byte total during scan. If `uncompressed_size > EXAMBANK_ZIP_MAX_UNCOMPRESSED_MB * 1024 * 1024` or ratio `uncompressed / compressed > 100`, reject with `zip_bomb_detected`.
  - Enforce max member count (`<= 100` files).
- **Directory Traversal Defense:**
  - Strip leading slashes and drive letters.
  - Reject or sanitize files containing `..` or path separators targeting outer directories.
  - Skip metadata files (`__MACOSX`, `.DS_Store`, Thumbs.db).
- **Individual Ingestion:**
  - Each extracted document is run through the standard `pipeline.create_paper` and processed individually.

### 3.4 Tabular & Text Extraction Handlers (`apps/exambank/services/extraction.py`)
1. **Spreadsheets (`.xlsx`, `.xls`):**
   - Implemented using stdlib `zipfile` + `ElementTree` for `.xlsx` (`xl/worksheets/sheet1.xml` and `xl/sharedStrings.xml`), maintaining 100% offline self-reliance without third-party dependencies.
   - Detects header row: `question` / `stem`, `option_a` (or `a`), `option_b` (or `b`), `option_c`, `option_d`, `answer` / `key`, `explanation`, `topic`.
2. **Delimited Files (`.csv`):**
   - Python stdlib `csv.Sniffer` for comma/tab delimiter auto-detection and UTF-8-sig encoding.
3. **Plain Text (`.txt`):**
   - Reads UTF-8 text with numbered question stem boundary detection (`1.`, `2.`, `Q1.`, `Question 1:`).
4. **JSON (`.json`):**
   - Supports both existing national bank structure (`{"WASSCE": {"Subject": [...]}}`) and flat question candidate arrays (`[{"stem": ..., "options": [...]}]`).

### 3.5 Batch Upload API (`POST /api/v1/exam-bank/papers/upload-batch/`)
- Accepts `multipart/form-data` with:
  - `files[]`: list of uploaded files.
  - `exam_type`, `subject`, `year`, `paper_label`, `source_attribution`, `rights_note`, `rights_confirmed`, `national`.
- Response:
  ```json
  {
    "batch_id": "uuid",
    "total_files": 4,
    "papers": [
      {
        "id": "uuid",
        "filename": "WASSCE_2015_Maths.pdf",
        "file_ext": "pdf",
        "status": "queued",
        "extracted_questions_count": 50,
        "error": null
      }
    ],
    "errors": []
  }
  ```

### 3.6 Upload History API (`GET /api/v1/exam-bank/papers/history/`)
- Returns the latest 20 uploads for the administrator's organisation (or platform-wide for Superadmin / Exam Reviewer).
- Includes status badges, timestamps, questions extracted count, error code, and retry link.

---

## 4. Frontend UI/UX Redesign (`templates/admin_tools/exam_bank.html`)

### 4.1 Modernized `#add` Workstation Layout
The `#add` tab is reorganized into a clean 2-column or full-width dashboard layout:
1. **Hero Dropzone Card:**
   - Large interactive dashed dropzone with tactile hover and active drag states (`.border-sky`, subtle scale animation).
   - Prominent upload icon, clear instructions: *"Drag and drop exam papers or ZIP archives here, or click to browse"*.
   - Supported format pill tags: `PDF` `DOCX` `TXT` `JSON` `CSV` `XLSX` `ZIP`.
   - Action buttons: `Browse Files` and `Upload ZIP Archive`.
   - Download sample CSV/Excel template link.
2. **Live Queue & Transfer Progress:**
   - Visual item card for every selected file:
     - File-type SVG icon (PDF red, Word blue, Excel green, JSON/TXT orange, ZIP purple).
     - File name, human-readable size (`2.4 MB`), and format badge.
     - Live progress bar with percent indicator (`0%` -> `100%`), upload speed (`1.2 MB/s`), and ETA.
     - Status chips: `Queued`, `Uploading`, `Scanning`, `Extracting`, `Ready for Review`, `Failed`.
     - Action buttons: `Preview Extraction`, `Remove`, `Retry`.
3. **Common Paper Metadata Bar (Collapsible/Accordion):**
   - Exam Type (`WASSCE`, `BECE`, `NPSE`), Subject (autocomplete datalist), Year, Paper Label, Source Attribution (`WAEC`), and Permission checkboxes.
   - Smart Auto-Detection: if metadata is left blank, the parser infers them from the document text.
4. **Final Review Modal (`#xb-final-review-modal`):**
   - Full-screen or large dialog showing the extracted questions prior to final bank commit.
   - Left side: paper metadata and summary stats (e.g. *"50 questions parsed: 48 MCQ, 2 Theory, 0 Errors"*).
   - Main body: interactive list of question cards:
     - Stem text (editable inline).
     - Option pills with radio toggle for the correct answer.
     - Diagram preview thumbnails if extracted.
     - Discard question button (removes unwanted parse artifacts).
   - Footer: *"Discard All"* and *"Confirm & Save 50 Questions to Bank"*.
5. **Recent Uploads History Card:**
   - Table of last uploads with format icon, paper title, upload date, status chip, questions created, and quick action to view paper in review tab.

---

## 5. Security & System Safeguards

1. **ZIP Bomb & Resource Exhaustion Defense:**
   - Maximum compressed file size: 50 MB.
   - Maximum uncompressed expanded size: 100 MB.
   - Maximum files per archive: 100.
   - Max compression ratio: 100:1.
2. **Path Traversal Protection:**
   - All extracted filenames are sanitized with `os.path.basename` and stripped of directory traversal characters.
3. **Virus & Malware Scanning:**
   - Every file (including each unpacked file from a ZIP) passes through `scan_file()` before being accepted.
4. **Idempotency & Duplicate Prevention:**
   - Computes SHA-256 for each document. Prevents duplicate papers from inflating the database.
5. **Offline Reliability:**
   - Uses zero external CDNs. All icons are embedded SVGs or Tailwind primitives. All parsers are implemented with Python standard libraries and already-installed packages (`PyMuPDF`, `ElementTree`).

---

## 6. Verification & Test Plan

1. **Unit & Service Tests:**
   - `test_zip_safe_extraction_rejects_zip_bombs()`
   - `test_zip_safe_extraction_rejects_path_traversal()`
   - `test_csv_question_extraction()`
   - `test_xlsx_question_extraction()`
   - `test_txt_numbered_question_extraction()`
   - `test_batch_upload_api_multi_file()`
   - `test_batch_upload_api_duplicate_handling()`
2. **E2E & Integration Tests:**
   - Full flow: Upload ZIP containing a PDF and an XLSX -> extract -> parse -> verify staged payload in API -> commit to question bank.
3. **UI / Shell Chrome Regression Tests:**
   - Run `tests/test_shell_chrome.py` and `tests/test_ui_primitives.py` to ensure zero CSS/HTML regressions.

---

## 7. Approval Gate

Please review this design specification. Once approved, I will proceed to invoke the **writing-plans** skill to generate the detailed, step-by-step implementation plan.
