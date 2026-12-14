# Phase 3: Parent Engagement & Teacher Assistance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement Phase 3 of PassMark Online: Automated early-warning Celery dispatch, guardian-teacher direct chat routing, A4 academic term PDF report card generation, and local AI lesson plan & question drafting for teachers.

**Architecture:**
1. **Early-Warning Alerts Engine:** Nightly Celery task (`apps.courses.tasks.dispatch_early_warning_alerts_task`) and management command checking students at risk (`inactive_14d`, `failing_quizzes`, `slow_start`) and dispatching in-app `Notification` objects to course instructors and approved guardians.
2. **Guardian-Teacher Messaging Channel:** Extend `apps/chat/views.py:chat_contacts` and permissions so approved guardians can communicate with their children's teachers and vice-versa, preserving student privacy.
3. **Academic Term Report Card Generator:** Render branded A4-portrait PDF report cards combining course scores, paper assessment marks, attendance percentage, and teacher comments into signed official documents.
4. **Teacher AI Companion:** Curriculum-grounded local AI service (`apps.curriculum.services.ai_companion`) leveraging Ollama to generate structured lesson plans and export draft assessment items directly into Question Banks.

**Tech Stack:** Django 5, Celery Beat, ReportLab, Django REST Framework, Ollama Client, Alpine.js, Tailwind CSS, Pytest-Django.

**Spec:** October 2026 Senior Architectural Audit & Strategic Feature-Gap Report (Phase 3: Sprint 5–6).

## Global Constraints

- Preserve Django templates, Alpine.js, local Tailwind CSS, and UUID primary keys.
- Preserve tenant isolation and organization scoping (`scope_to_organization`).
- Support SQLite during development and PostgreSQL in production.
- Strictly maintain audit logging for administrative and grading actions via `record_admin_action()`.
- Service Worker must NEVER cache report cards, student private chats, or early-warning notifications.
- Zero external CDN dependencies or hosted LLM API dependencies.

## Review Focus

1. **Alert Spam Prevention:** Early warning dispatch must throttle notifications per student-course-reason (do not alert more than once every 7 days).
2. **Guardian-Teacher Channel Privacy:** Parents must ONLY be able to contact instructors teaching courses in which their approved linked children are actively enrolled.
3. **Report Card Score Synthesis:** Report card must correctly merge online course progress with offline paper assessment scores.
4. **Ollama Offline Graceful Degradation:** When Ollama is offline or unresponsive, AI companion must return clean structured fallback error messages without crashing.
5. **PDF Rendering Robustness:** ReportLab canvas generation must handle missing student avatars or long course titles without page overflow.

---

### Task 1: Automated Early-Warning Celery Task & Notifications

**Files:**
- Create: `apps/courses/tasks.py` (add `dispatch_early_warning_alerts_task`)
- Create: `apps/courses/management/commands/dispatch_early_warnings.py`
- Modify: `config/settings/local_server.py` (add Celery beat schedule)
- Create: `tests/test_early_warning_dispatch.py`

- [ ] **Step 1: Write failing tests for early-warning dispatch** in `tests/test_early_warning_dispatch.py`.
- [ ] **Step 2: Run pytest to confirm failure** (`pytest tests/test_early_warning_dispatch.py`).
- [ ] **Step 3: Implement early-warning detection and notification dispatch logic** with 7-day alert throttling.
- [ ] **Step 4: Create management command `dispatch_early_warnings`** wrapping the task logic for CLI and cron execution.
- [ ] **Step 5: Run tests to confirm passing** (`pytest tests/test_early_warning_dispatch.py`).

---

### Task 2: Guardian-Teacher Direct Messaging Channel in `apps.chat`

**Files:**
- Modify: `apps/chat/views.py` (`chat_contacts` function)
- Create: `tests/test_guardian_teacher_chat.py`

- [ ] **Step 1: Write failing tests for guardian-teacher contact resolution** in `tests/test_guardian_teacher_chat.py`.
- [ ] **Step 2: Run pytest to confirm failure** (`pytest tests/test_guardian_teacher_chat.py`).
- [ ] **Step 3: Update `chat_contacts(user)` in `apps/chat/views.py`** to resolve approved guardian-student-teacher relationships bidirectionally.
- [ ] **Step 4: Run tests to confirm passing** (`pytest tests/test_guardian_teacher_chat.py`).

---

### Task 3: Academic Term Report Card PDF Generator

**Files:**
- Create: `apps/curriculum/report_card.py`
- Modify: `apps/curriculum/views.py` (add report card generation action & view)
- Modify: `apps/curriculum/urls.py`
- Create: `tests/test_report_card_generator.py`

- [ ] **Step 1: Write failing tests for report card generation** in `tests/test_report_card_generator.py`.
- [ ] **Step 2: Run pytest to confirm failure** (`pytest tests/test_report_card_generator.py`).
- [ ] **Step 3: Implement `generate_term_report_card_pdf(student, academic_term)`** in `apps/curriculum/report_card.py` using ReportLab.
- [ ] **Step 4: Expose PDF download endpoint in `apps/curriculum/views.py`** under `/api/v1/curriculum/report-card/<uuid:student_id>/<uuid:term_id>/`.
- [ ] **Step 5: Run tests to confirm passing** (`pytest tests/test_report_card_generator.py`).

---

### Task 4: Teacher AI Companion: Lesson Plans & Question Drafting

**Files:**
- Create: `apps/curriculum/services/ai_companion.py`
- Modify: `apps/curriculum/views.py` (add AI companion endpoints)
- Modify: `apps/curriculum/urls.py`
- Create: `tests/test_teacher_ai_companion.py`

- [ ] **Step 1: Write failing tests for Teacher AI Companion** in `tests/test_teacher_ai_companion.py`.
- [ ] **Step 2: Run pytest to confirm failure** (`pytest tests/test_teacher_ai_companion.py`).
- [ ] **Step 3: Implement `generate_lesson_plan()` and `generate_curriculum_questions()`** with structured educational prompts and offline error fallback.
- [ ] **Step 4: Expose API endpoints in `apps/curriculum/views.py`** (`/api/v1/curriculum/ai-companion/lesson-plan/` and `/api/v1/curriculum/ai-companion/draft-questions/`).
- [ ] **Step 5: Run tests to confirm passing** (`pytest tests/test_teacher_ai_companion.py`).

---

### Task 5: Full Regression Verification & Phase 3 Sign-Off

**Files:**
- Regression test runner across all test modules.

- [ ] **Step 1: Run `python manage.py check`** and confirm 0 issues.
- [ ] **Step 2: Run `python manage.py makemigrations --check --dry-run`**.
- [ ] **Step 3: Run complete test suite across Phases 1, 2, and 3**.
- [ ] **Step 4: Verify Tailwind CSS build** (`python tailwind_build_verify.py`).
- [ ] **Step 5: Produce comprehensive Phase 3 delivery report.**
