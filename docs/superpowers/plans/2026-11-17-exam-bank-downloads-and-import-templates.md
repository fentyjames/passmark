# Exam Bank Downloads and Import Templates Implementation Plan

> **Goal:** Build an end-to-end question export workstation on the Overview page (`/admin-tools/exam-bank/#overview`) with multi-format export (PDF, CSV, XLSX, JSON), filter combinations, selection preview, progress telemetry, and strict superadmin-only published-only restrictions; plus enriched import/export templates on the Add page (`/admin-tools/exam-bank/#add`) with multi-sheet XLSX, CSV, and JSON schemas ensuring round-trip re-import fidelity.

---

### Proposed Changes

#### Backend Services
- [ ] **`apps/exambank/services/template_specs.py`**:
  - Define `TEMPLATE_FIELDS` with all 17 schema fields (`exam_type`, `year`, `subject`, `paper_number`, `question_type`, `topic`, `subtopic`, `question`, `option_a` through `option_e`, `correct_answer`, `explanation`, `source`, `batch_id`).
  - Implement `generate_csv_template()` with standard headers, BOM, and 4 multi-subject sample records.
  - Implement `generate_xlsx_template()` using `utils.xlsx_export.build_xlsx` with Sheet 1 (`Questions_Template`) and Sheet 2 (`Field_Guide_and_Validation`).
  - Implement `generate_json_template()` returning structured schema definitions, validation rules, and sample records.

- [ ] **`apps/exambank/services/extraction.py`**:
  - Update `_HEADER_MAP` with aliases for `exam_type`, `subject`, `paper_number`, `question_type`, `subtopic`, `source`, `batch_id`.
  - Update tabular formatters to preserve and output these metadata items cleanly into `ParsedQuestion`.

- [ ] **`apps/exambank/services/question_exports.py`**:
  - `build_export_queryset(user, params)`: Strictly gates to superadmin (`is_superuser` or `role == 'superadmin'`) and `status=STATUS_PUBLISHED`. Filters by category, subject, year, topic, subtopic, batch_id, date range, and presets (`24h`, `7d`, `30d`).
  - `export_questions_csv(queryset) -> bytes`: Formula-escaped CSV with all 17 columns.
  - `export_questions_xlsx(queryset, title) -> bytes`: OpenXML multi-column formatted workbook via `build_xlsx`.
  - `export_questions_json(queryset) -> str`: High-fidelity JSON with metadata and questions list.
  - `export_questions_pdf(queryset, title, actor) -> bytes`: Professional ReportLab PDF with PassMark branding, KPI banner, styled question stems, formatted option choices (with indicator for correct choice), and explanation blocks.

#### Views & Endpoints
- [ ] **`apps/exambank/views.py`**:
  - Update `admin_exam_bank` context `capabilities` with `'is_superadmin': bool(request.user.is_superuser or getattr(request.user, 'role', '') == 'superadmin')`.
  - Add `export_preview` action on `ExamQuestionViewSet`: returns matching counts and paginated preview records (superadmin-only).
  - Add `export_questions` action on `ExamQuestionViewSet`: accepts filters or specific `selected_ids`, generates chosen format (`pdf`, `xlsx`, `csv`, `json`), and streams download with proper content type and headers (superadmin-only).
  - Add `download_template` action on `ExamPaperViewSet` (or top-level action): returns CSV, XLSX, or JSON template.

#### Frontend
- [ ] **`templates/admin_tools/exam_bank.html`**:
  - Add **Question Export Workstation** in `#overview` (conditioned on `meta.capabilities.is_superadmin`).
  - Add multi-filter panel, selection checkboxes, preview drawer, format buttons, and progress telemetry.
  - Update Add Page `#add` template download buttons and field guide modal.
- [ ] **`static/js/exambank/export_station.js`**:
  - Alpine/JS controller for live filter debounce, preview fetching, question multi-select, and binary streaming download with progress bar.
- [ ] **`static/js/exambank/upload_station.js`**:
  - Route template downloads to backend `/api/v1/exam-bank/templates/download/?format=...`.

#### Automated Tests
- [ ] **`tests/test_exambank_question_exports.py`**:
  - Superadmin permission tests (non-superadmin gets 403, superadmin succeeds).
  - Published-only test (drafts and rejected items are never exported).
  - Filter combination tests (category, subject, year, topic, batch_id, date range, presets).
  - Output format verification (PDF, XLSX, CSV, JSON).
  - Template download verification.
  - Round-trip re-import verification: export -> import -> verify identical stems and options.

---

### Verification Plan
1. `pytest tests/test_exambank_question_exports.py`
2. `pytest tests/test_exambank_tabular_extraction.py`
3. `pytest tests/test_exambank_batch_upload.py`
4. `pytest tests/test_shell_chrome.py`
5. Run full test suite: `pytest tests/`
