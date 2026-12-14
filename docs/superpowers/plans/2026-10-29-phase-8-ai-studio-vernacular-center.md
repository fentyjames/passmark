# Phase 8: Teacher AI Lesson Studio & Krio Vernacular STEM Learning Center Implementation Plan

## Goal
Implement Phase 8 of PassMark Online:
1. **Teacher AI Lesson Studio (`/teach/ai-companion/`)**: Interactive GUI for teachers to generate MBSSE 5E lesson plans and assessment question banks offline.
2. **Krio Vernacular STEM Learning Center (`/vernacular/`)**: Audio-first bilingual dictionary and soundboard scaffolding STEM and humanities concepts in Sierra Leone's vernacular Krio for low-literacy and primary learners.

## Architecture & Endpoints
- **Views**:
  - `teacher_ai_companion_studio_view` in `apps/curriculum/views.py` mapped to `/teach/ai-companion/`.
  - `vernacular_learning_center_view` in `apps/curriculum/views.py` mapped to `/vernacular/` and `/curriculum/vernacular/`.
- **Templates**:
  - `templates/teach/ai_companion.html`
  - `templates/curriculum/vernacular_center.html`
- **Navigation**:
  - Add "Vernacular Krio" in `templates/base.html` under Learning.
  - Add "AI Lesson Studio" in `templates/base.html` under Teaching.
  - Add quick action cards in `templates/teach/index.html`.

## Verification
- Unit & integration tests:
  - `tests/test_ai_companion_studio_ui.py`
  - `tests/test_vernacular_center_ui.py`
- Verify HTTP 200 on live server port 8001.
