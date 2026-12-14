# Design Spec: Exam Bank Question Downloads and Import Templates

**Date:** 2026-11-17  
**Author:** Antigravity Team  
**Status:** Approved  
**Topic:** Exam Bank Overview Question Export & Add Page Enriched Import Templates

---

## 1. Objectives & Business Requirements

1. **Overview Page Question Export (`/admin-tools/exam-bank/#overview`):**
   - Provide comprehensive question export in **PDF, CSV, Excel (XLSX), and JSON** formats.
   - Comprehensive multi-filter combinations:
     - Examination category: `WASSCE`, `BECE`, `NPSE`, and `AI-Generated Practice Questions` (`origin='ai_generated'`).
     - Subject: Case-insensitive filtering.
     - Examination year: Single year or range.
     - Question category/topic and subtopic.
     - Upload batch or Batch ID: Matching `paper_id` (UUID) or paper source reference.
     - Recently uploaded presets (`24h`, `7d`, `30d`).
     - Upload date or custom date range (`date_from`, `date_to`).
     - "All questions" matching filter criteria.
   - Multi-question selection: Preview table of matching questions with checkboxes to export specific questions or export all filtered results.
   - Live export progress indicator, animated status, and download completion summary banner.
   - **Crucial Security Gate:**
     - **Only superadmins** (`request.user.is_superuser or request.user.role == 'superadmin'`) can download examination questions. Non-superadmins receive `403 Forbidden`.
     - **Only published questions** (`status=ExamQuestion.STATUS_PUBLISHED`) are returned/exported.

2. **Add Page Import Templates (`/admin-tools/exam-bank/#add`):**
   - Review and improve CSV, Excel, and JSON templates.
   - Required standard fields:
     - `exam_type` (WASSCE, BECE, NPSE)
     - `year` (Examination year, e.g. 2024)
     - `subject` (Subject name, e.g. Mathematics, Integrated Science)
     - `paper_number` (Paper 1, Paper 2)
     - `question_type` (Objective / MCQ, Theory / Structured, Practical / Short answer)
     - `topic` & `subtopic`
     - `question` / `stem`
     - Answer options: `option_a`, `option_b`, `option_c`, `option_d`, `option_e`
     - `correct_answer`
     - `explanation`
     - `source` / `source_attribution`
     - `batch_id` / upload batch reference
   - Downloadable updated templates for CSV, Excel (multi-sheet workbook with `Questions_Template` and `Field_Guide_and_Validation`), and JSON (structured schema + field guides + sample items).
   - **Round-Trip Compatibility:** Exported files from Overview can be re-imported through `#add` with zero data loss.

---

## 2. Architecture & File Layout

```
apps/
  exambank/
    services/
      question_exports.py      # PDF, XLSX, CSV, JSON export generators
      template_specs.py        # Enriched template generation (CSV, XLSX, JSON)
      extraction.py            # Enhanced tabular extractors for new template fields
    views.py                   # API endpoints for export-preview, export, and templates/download
static/
  js/
    exambank/
      export_station.js        # Overview export UI controller (filters, preview, progress, download)
      upload_station.js        # Add page updated to fetch enriched templates from backend
templates/
  admin_tools/
    exam_bank.html             # Overview export station markup & Add template actions
tests/
  test_exambank_question_exports.py  # Unit & integration tests for exports, filters, permissions, and templates
```

---

## 3. Detailed Component Specifications

### 3.1 Backend Export Engine (`apps/exambank/services/question_exports.py`)

- **Queryset Filter Builder:**
  ```python
  def build_export_queryset(user, params) -> QuerySet[ExamQuestion]:
      # Security check: must be superadmin
      if not (user.is_superuser or getattr(user, 'role', '') == 'superadmin'):
          raise PermissionDenied("Only superadmins can download examination questions.")
      
      # Base query: published only
      qs = ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED).select_related('paper')
      
      # Category / Exam type & Origin
      category = params.get('category') or params.get('exam_type')
      if category == 'ai_generated':
          qs = qs.filter(origin=ExamQuestion.ORIGIN_AI)
      elif category in ('WASSCE', 'BECE', 'NPSE'):
          qs = qs.filter(exam_type=category)
      
      # Subject
      if params.get('subject'):
          qs = qs.filter(subject__iexact=params['subject'].strip())
      
      # Year
      if params.get('year'):
          qs = qs.filter(year=int(params['year']))
      
      # Topic & Subtopic
      if params.get('topic'):
          qs = qs.filter(topic__icontains=params['topic'].strip())
      if params.get('subtopic'):
          qs = qs.filter(subtopic__icontains=params['subtopic'].strip())
          
      # Batch ID / Paper ID
      if params.get('batch_id'):
          bid = params['batch_id'].strip()
          qs = qs.filter(Q(paper_id=bid) | Q(paper__original_filename__icontains=bid) | Q(source_paper_sha256__startswith=bid))
          
      # Date range
      if params.get('date_from'):
          qs = qs.filter(created_at__date__gte=params['date_from'])
      if params.get('date_to'):
          qs = qs.filter(created_at__date__lte=params['date_to'])
          
      # Recent upload preset
      recent = params.get('recent')
      if recent == '24h':
          qs = qs.filter(created_at__gte=timezone.now() - timezone.timedelta(hours=24))
      elif recent == '7d':
          qs = qs.filter(created_at__gte=timezone.now() - timezone.timedelta(days=7))
      elif recent == '30d':
          qs = qs.filter(created_at__gte=timezone.now() - timezone.timedelta(days=30))
          
      # Specific IDs if provided
      if params.get('ids'):
          qs = qs.filter(id__in=params['ids'])
          
      return qs.order_by('exam_type', 'subject', 'year', 'question_number')
  ```

- **Exporters:**
  - `export_questions_csv(queryset) -> bytes`: Outputs RFC 4180 CSV with formula escaping (`=`, `+`, `-`, `@`), containing all 17 standard fields.
  - `export_questions_xlsx(queryset, title) -> bytes`: Uses stdlib `utils.xlsx_export.build_xlsx` to produce a high-performance `.xlsx` file with formatted headers, auto-filter, and metadata.
  - `export_questions_json(queryset) -> str`: Formatted JSON with metadata header (`exported_at`, `count`, `platform`), and an array of question records.
  - `export_questions_pdf(queryset, title, actor) -> bytes`: ReportLab PDF with PassMark header, summary KPI banner, styled question blocks with stem, options (A–E) with checkmark on the correct option, model answer / marking scheme for theory, explanation box, and metadata tags.

---

### 3.2 Template Download Engine (`apps/exambank/services/template_specs.py`)

- **Standard Field Definition:**
  ```python
  TEMPLATE_FIELDS = [
      ('exam_type', 'Examination category (WASSCE, BECE, NPSE)'),
      ('year', 'Examination year (e.g. 2024)'),
      ('subject', 'Subject name (e.g. Mathematics, English Language, Integrated Science)'),
      ('paper_number', 'Paper number / label (e.g. Paper 1, Paper 2)'),
      ('question_type', 'Question type: objective, theory, or practical'),
      ('topic', 'Topic or main syllabus strand'),
      ('subtopic', 'Subtopic or sub-strand'),
      ('question', 'Question stem / text prompt'),
      ('option_a', 'Option A (for objective/MCQ questions)'),
      ('option_b', 'Option B (for objective/MCQ questions)'),
      ('option_c', 'Option C (for objective/MCQ questions)'),
      ('option_d', 'Option D (for objective/MCQ questions)'),
      ('option_e', 'Option E (optional 5th choice)'),
      ('correct_answer', 'Correct answer letter (A-E) or model answer text for theory'),
      ('explanation', 'Step-by-step solution, rationale, or marking notes'),
      ('source', 'Original paper source or publisher reference'),
      ('batch_id', 'Optional batch identifier or reference tag'),
  ]
  ```
- **Sample Records:**
  - Sample 1: WASSCE Mathematics MCQ (Objective)
  - Sample 2: BECE Integrated Science Theory (Structured)
  - Sample 3: NPSE Verbal Aptitude MCQ (Objective)
  - Sample 4: WASSCE English Language MCQ (Objective)

- **Formats:**
  - **CSV:** UTF-8 BOM, standard headers, 4 rich sample rows.
  - **XLSX:** Multi-sheet workbook (`Questions_Template` + `Field_Guide_and_Validation`).
  - **JSON:** Contains `metadata`, `field_definitions`, `validation_rules`, and `sample_questions`.

---

### 3.3 API Endpoints (`apps/exambank/views.py`)

1. **`GET /api/v1/exam-bank/questions/export-preview/`:**
   - Perm: Superadmin only (`is_superuser or role == 'superadmin'`).
   - Query params: same as export filters.
   - Response:
     ```json
     {
       "total_matching": 42,
       "preview_items": [
         {
           "id": "...",
           "exam_type": "WASSCE",
           "subject": "Mathematics",
           "year": 2023,
           "question_number": 1,
           "stem_snippet": "Solve for x...",
           "question_type": "mcq",
           "topic": "Algebra"
         }
       ]
     }
     ```

2. **`POST /api/v1/exam-bank/questions/export/`:**
   - Perm: Superadmin only.
   - Payload:
     ```json
     {
       "format": "pdf|xlsx|csv|json",
       "filters": { ... },
       "selected_ids": ["uuid1", "uuid2"] // optional; if empty, exports all matching filters
     }
     ```
   - Response: File stream with proper `Content-Disposition`, `Content-Type`, and filename: `passmark_exam_questions_<timestamp>.<ext>`.

3. **`GET /api/v1/exam-bank/templates/download/`:**
   - Query param: `?format=csv|xlsx|json`.
   - Perm: Authenticated exam bank managers (`CanManageExamBank`).
   - Response: File stream of the enriched template.

---

### 3.4 Extraction Round-Trip Compatibility (`apps/exambank/services/extraction.py`)

- Update `_HEADER_MAP` to include mappings for:
  - `exam_type`
  - `subject`
  - `paper_number`
  - `question_type`
  - `subtopic`
  - `source`
  - `batch_id`
- Ensure `extract_csv`, `extract_xlsx`, and `extract_json` read these fields and supply them to `ParsedQuestion` and the staging preview.

---

### 3.5 Frontend UI Implementation (`templates/admin_tools/exam_bank.html` & `export_station.js`)

1. **Overview Page Export Station:**
   - Rendered only if `meta.capabilities.is_superadmin` is true.
   - Clean, modern panel in `#overview` with:
     - Filter grid: Category dropdown, Subject text/select, Year input, Topic search, Batch ID input, Date preset buttons (`Last 24h`, `7 days`, `30 days`, `Custom Range`), All Questions toggle.
     - Live matching counter badge (`"Matching: X published questions"`).
     - Preview drawer/table with "Select All" / Individual item selection checkboxes.
     - Export Action Bar: Format selector buttons (PDF, XLSX, CSV, JSON), "Export Filtered Questions" button.
     - Progress bar with simulated/real download phases and toast download summary.
2. **Add Page Template Section:**
   - Update download buttons to trigger `/api/v1/exam-bank/templates/download/?format=csv|xlsx|json`.
   - Provide an informative modal/popover describing the enriched fields and validation guidelines.

---

## 4. Verification & Testing Plan

1. **Unit Tests (`tests/test_exambank_question_exports.py`):**
   - Permission tests: non-superadmin gets 403; superadmin succeeds.
   - Status test: only published questions appear; draft/rejected questions excluded even if matching other filters.
   - Filter combination tests: category, subject, year, topic, batch_id, date ranges.
   - Format generation tests: CSV, XLSX, JSON, and PDF outputs validate without exceptions.
   - Template download test: CSV, XLSX, JSON templates return valid content and headers.
   - Round-trip re-import test: Exported CSV/XLSX/JSON questions re-extracted via `extraction.extract` produce identical question items with preserved stems, options, and keys.
2. **UI & End-to-End Tests:**
   - Verify `templates/admin_tools/exam_bank.html` loads without template errors and shell chrome passes (`test_shell_chrome.py`).
