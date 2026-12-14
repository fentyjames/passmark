# Phase 2: Curriculum, Academic Structure & Exam Integrity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement Phase 2 of PassMark Online: MBSSE National Curriculum standards mapping, academic years/terms/class arms, reusable question banks with dynamic quiz generation, and offline-friendly tabular paper assessment marksheet entry.

**Architecture:** 
1. New `apps.curriculum` domain containing official Sierra Leone Ministry of Basic and Senior Secondary Education (MBSSE) academic calendar, grade level cycles (Primary, JSS, SSS), class arms, and paper assessment rosters.
2. Extended `apps.quizzes` domain with reusable tagged `QuestionBank` entities and a deterministic/randomized exam generator service.
3. Rapid tabular marksheet entry UI and bulk API for teachers administering paper assessments in low-device classrooms.

**Tech Stack:** Django 5, Django REST Framework, SQLite (dev) / PostgreSQL (prod), Alpine.js, Tailwind CSS (locally compiled), Pytest-Django.

**Spec:** October 2026 Senior Architectural Audit & Strategic Feature-Gap Report (Phase 2: Sprint 3–4).

## Global Constraints

- Preserve Django templates, Alpine.js, local Tailwind CSS, and UUID primary keys.
- Preserve tenant isolation and organization scoping (`scope_to_organization`).
- Support SQLite during development and PostgreSQL in production.
- Strictly maintain audit logging for administrative and grading actions via `record_admin_action()`.
- Backward-compatible schema evolution: existing quizzes and questions must continue functioning without data loss.
- Zero external CDN dependencies or hosted LLM API dependencies.

## Review Focus

1. **Schema Migration Backward Compatibility:** Nullable `quiz` foreign key on `Question` must not break existing quizzes or attempts.
2. **Multi-Tenant Scoping:** Class arms, terms, question banks, and paper marksheets must be strictly scoped to the user's organization.
3. **MBSSE Grade Boundaries:** Percentage-to-grade mapping must correctly calculate WAEC/MBSSE standards (A1–F9 and A–F).
4. **Bulk Entry Atomicity:** Roster marksheet submission must execute atomically in `transaction.atomic()`; partial student score writes must rollback on error.
5. **Offline Keyboard Usability:** Tabular marksheet grid must support rapid arrow/tab keyboard navigation for offline and low-bandwidth use.

---

### Task 1: Create `apps.curriculum` with MBSSE Curriculum and Calendar Models

**Files:**
- Create: `apps/curriculum/__init__.py`
- Create: `apps/curriculum/apps.py`
- Create: `apps/curriculum/models.py`
- Create: `apps/curriculum/admin.py`
- Modify: `config/settings/base.py`
- Create: `tests/test_curriculum_models.py`

- [ ] **Step 1: Write failing model tests** in `tests/test_curriculum_models.py` testing `AcademicYear`, `AcademicTerm`, `GradeLevel`, `ClassArm`, and `SubjectStrand`.
- [ ] **Step 2: Run pytest to confirm failures** (`pytest tests/test_curriculum_models.py`).
- [ ] **Step 3: Create `apps/curriculum` app and models** with UUID primary keys, organization foreign keys, cycle choices (Primary, JSS, SSS), and term choices (Michaelmas, Lent, Trinity).
- [ ] **Step 4: Register `apps.curriculum` in `config/settings/base.py`** in `LOCAL_APPS`.
- [ ] **Step 5: Generate and apply Django migrations** (`python manage.py makemigrations curriculum && python manage.py migrate`).
- [ ] **Step 6: Run tests to confirm passing** (`pytest tests/test_curriculum_models.py`).

---

### Task 2: Implement MBSSE Curriculum Seeding Command

**Files:**
- Create: `apps/curriculum/management/__init__.py`
- Create: `apps/curriculum/management/commands/__init__.py`
- Create: `apps/curriculum/management/commands/seed_mbsse_curriculum.py`
- Create: `tests/test_seed_mbsse_curriculum.py`

- [ ] **Step 1: Write tests for curriculum seeding** in `tests/test_seed_mbsse_curriculum.py` verifying that Primary 1–6, JSS 1–3, SSS 1–3 and foundational subject strands (Mathematics, English, Integrated Science, Social Studies) are created idempotently.
- [ ] **Step 2: Run pytest to confirm failure** (`pytest tests/test_seed_mbsse_curriculum.py`).
- [ ] **Step 3: Implement `seed_mbsse_curriculum.py` management command** with idempotent `update_or_create`.
- [ ] **Step 4: Execute `python manage.py seed_mbsse_curriculum`** and verify database state.
- [ ] **Step 5: Run tests to confirm passing** (`pytest tests/test_seed_mbsse_curriculum.py`).

---

### Task 3: Implement Reusable Question Banks & Exam Generator in `apps.quizzes`

**Files:**
- Modify: `apps/quizzes/models.py`
- Create: `apps/quizzes/services/generator.py`
- Modify: `apps/quizzes/serializers.py`
- Modify: `apps/quizzes/views.py`
- Modify: `apps/quizzes/urls.py`
- Create: `tests/test_question_bank_generator.py`

- [ ] **Step 1: Write failing tests for QuestionBank and QuizGenerator** in `tests/test_question_bank_generator.py`.
- [ ] **Step 2: Run pytest to confirm failures** (`pytest tests/test_question_bank_generator.py`).
- [ ] **Step 3: Update `Question` model in `apps/quizzes/models.py`** to make `quiz` nullable, add `bank` FK to new `QuestionBank`, add `QuestionTag` M2M, and add `difficulty` field.
- [ ] **Step 4: Generate and run migrations** (`python manage.py makemigrations quizzes && python manage.py migrate`).
- [ ] **Step 5: Implement `generate_quiz_from_bank()` service** in `apps/quizzes/services/generator.py` supporting count, difficulty filtering, and randomized selection.
- [ ] **Step 6: Expose `QuestionBankViewSet` and `generate-quiz` action** in `apps/quizzes/views.py` and `apps/quizzes/urls.py`.
- [ ] **Step 7: Run tests to confirm passing** (`pytest tests/test_question_bank_generator.py`).

---

### Task 4: Implement Paper Assessment Models & Roster Marksheet API

**Files:**
- Modify: `apps/curriculum/models.py` (add `PaperAssessment`, `PaperAssessmentScore`)
- Create: `apps/curriculum/grading.py` (MBSSE grade calculation logic)
- Create: `apps/curriculum/serializers.py`
- Create: `apps/curriculum/views.py`
- Create: `apps/curriculum/urls.py`
- Modify: `config/urls.py`
- Create: `tests/test_paper_assessment_marksheet.py`

- [ ] **Step 1: Write failing tests for PaperAssessment and Roster Marksheet** in `tests/test_paper_assessment_marksheet.py`.
- [ ] **Step 2: Run pytest to confirm failures** (`pytest tests/test_paper_assessment_marksheet.py`).
- [ ] **Step 3: Add `PaperAssessment` and `PaperAssessmentScore`** with unique student-assessment constraint and validation.
- [ ] **Step 4: Generate and apply migrations** (`python manage.py makemigrations curriculum && python manage.py migrate`).
- [ ] **Step 5: Implement `compute_mbsse_grade()` utility** in `apps/curriculum/grading.py` mapping percentage to WAEC/MBSSE standards (A1–F9).
- [ ] **Step 6: Implement `PaperAssessmentViewSet`** with `roster-marksheet` GET (fetch students) and POST (atomic bulk marksheet submission) with audit logging.
- [ ] **Step 7: Wire `apps.curriculum.urls` into `config/urls.py`** under `/api/v1/curriculum/`.
- [ ] **Step 8: Run tests to confirm passing** (`pytest tests/test_paper_assessment_marksheet.py`).

---

### Task 5: Build Teacher Marksheet UI Template and Navigation

**Files:**
- Create: `templates/teach/paper_marksheet.html`
- Modify: `apps/courses/views.py` (or `apps/curriculum/views.py` teacher view)
- Modify: `templates/teach/index.html` (add quick action for Marksheet Entry)
- Create: `tests/test_paper_marksheet_ui.py`

- [ ] **Step 1: Write failing test for teacher paper marksheet view** in `tests/test_paper_marksheet_ui.py`.
- [ ] **Step 2: Implement server-rendered template view** in `apps/curriculum/views.py` (`teacher_paper_marksheet_view`) under `/teach/assessments/marksheet/`.
- [ ] **Step 3: Create `templates/teach/paper_marksheet.html`** with Alpine.js tabular grid, keyboard arrow/tab navigation, auto grade computation, and offline-resilient submission.
- [ ] **Step 4: Add link to Paper Marksheet in `templates/teach/index.html`** and `templates/teach/grading.html`.
- [ ] **Step 5: Verify Tailwind CSS build** with `python tailwind_build_verify.py` (run `npm run build:css` if classes added).
- [ ] **Step 6: Run tests to confirm passing** (`pytest tests/test_paper_marksheet_ui.py`).

---

### Task 6: Full Regression Verification & System Integrity

**Files:**
- Regression test runner across all modules.

- [ ] **Step 1: Run `python manage.py check`** and confirm 0 issues.
- [ ] **Step 2: Run `python manage.py makemigrations --check --dry-run`** and confirm no pending migrations.
- [ ] **Step 3: Run complete test suite** (`pytest tests/test_curriculum_models.py tests/test_seed_mbsse_curriculum.py tests/test_question_bank_generator.py tests/test_paper_assessment_marksheet.py tests/test_paper_marksheet_ui.py tests/test_backup_restore.py tests/test_pwa_service_worker.py tests/test_offline_sync.py tests/test_sync_hardening.py`).
- [ ] **Step 4: Verify Tailwind CSS build** (`python tailwind_build_verify.py`).
- [ ] **Step 5: Produce comprehensive Phase 2 delivery report.**
