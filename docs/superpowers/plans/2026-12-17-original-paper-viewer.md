# Original Paper Viewer & Exam Year Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show the exam year/source on CBT results and let students view (not download/print) the original past paper per question; staff may download.

**Architecture:** A new service `apps/exambank/services/paper_viewer.py` decides viewability and renders watermarked page PNGs via the existing `page_render.render_page`. Two student API endpoints serve metadata and pages. `sessions.state()` attaches `paper_id` to items only after the sitting closes. A small Alpine overlay (`static/js/paper_view.js` + partial) displays pages with print/save deterrents.

**Tech Stack:** Django 5.2, DRF, PyMuPDF (`fitz`), Pillow, Alpine.js, pytest.

**Spec:** `docs/superpowers/specs/2026-12-17-original-paper-viewer-design.md`

## Global Constraints
- Students never receive the original file; `papers/<id>/file/` stays `CanManageExamBank`-only.
- Viewable for students: `rights_confirmed=True` AND file ext in `pdf, png, jpg, jpeg, webp` AND in `practice.student_scope_q(user)`.
- Staff (`exambank.permissions.can_manage(user)`) may view any paper in `permissions.visible_q(user)` with a file, regardless of rights; `can_download = can_manage(user)`.
- Page responses: `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`, `Content-Disposition: inline`.
- Throttle scope `paper_view`, rate `'60/min'` in `DEFAULT_THROTTLE_RATES`.
- `paper_id` appears on session items only when the session is closed and owned by a signed-in user (visitors get none).
- Ids parsed with `<uuid:...>` path converters (malformed → 404).
- UI: `--t-*` tokens only, logical RTL props, all copy in `{% trans %}`/`gettext`; new JS loads above Alpine in `templates/base.html`; no `afrilumen` copy.
- Do not touch `config/settings/production.py` or `sync_engine/`.

## Review Focus
- Paper deleted or file missing after the sitting → link hidden / endpoint 404, never 500. (Task 1 test `test_missing_file_not_viewable`)
- Page number beyond `page_count` or 0 → 404. (Task 2 test `test_page_out_of_range_404`)
- Student from another organisation requesting an org-scoped paper id → 404. (Task 2 test `test_other_org_paper_404`)
- Rights later revoked → previously shown link now 404s. (Task 2 test `test_rights_revoked_404`)
- Item from `_set_items` with no `question_id` (national generated question) → `paper_id` null, no crash. (Task 3 test `test_item_without_question_has_no_paper`)

---

### Task 1: Viewer service (viewability + watermark)

**Files:**
- Create: `apps/exambank/services/paper_viewer.py`
- Test: `tests/test_paper_viewer.py`

**Interfaces:**
- Produces:
  - `VIEW_EXTS = ('pdf','png','jpg','jpeg','webp')`
  - `viewable_qs(user) -> QuerySet[ExamPaper]`
  - `get_viewable(user, paper_id) -> ExamPaper | None` (also None if file missing on disk)
  - `viewable_ids(user, paper_ids: Iterable[str]) -> set[str]`
  - `meta(user, paper) -> dict` keys `id,title,exam_type,subject,year,paper_label,page_count,can_download`
  - `watermarked_page(user, paper, number:int) -> bytes | None` (PNG)
  - `watermark_text(user, now) -> str` = `f"{name} · {email or username} · {now:%Y-%m-%d %H:%M} UTC"`

- [ ] **Step 1: Write failing tests** in `tests/test_paper_viewer.py` using `exam_env`, `make_pdf`, `user`, `org` from `exambank_helpers`. Store the PDF with `ExamPaper.file.save('p.pdf', ContentFile(make_pdf(['Q1 text','Q2 text'])))`, `file_ext='pdf'`, `page_count=2`.
  - `test_student_sees_rights_confirmed_paper`: `get_viewable(student, p.pk)` is `p`.
  - `test_unconfirmed_rights_hidden_from_student`: rights False → None; for `user(..., role='admin')` → `p`.
  - `test_other_org_hidden`: paper org B, student org A → None.
  - `test_missing_file_not_viewable`: delete the stored file from disk → None.
  - `test_docx_not_viewable`: `file_ext='docx'` → None.
  - `test_meta_can_download`: student `False`, admin `True`; `page_count == 2`.
  - `test_watermark_changes_pixels`: `watermarked_page(student,p,1)` starts with `b'\x89PNG'` and differs from `page_render.render_page(p,1)`.
  - `test_watermark_text_has_identity`: contains student email and `'UTC'`.
- [ ] **Step 2: Run** `pytest tests/test_paper_viewer.py -q` → FAIL (module missing).
- [ ] **Step 3: Implement** `paper_viewer.py`. Staff path: `can_manage(user)` → `ExamPaper.objects.filter(permissions.visible_q(user))`; else `filter(student_scope_q(user), rights_confirmed=True)`; both `.exclude(file='').filter(file_ext__in=VIEW_EXTS)`. File-exists check via `paper.file.storage.exists(paper.file.name)`. Watermark: open PNG from `render_page` with Pillow, RGBA overlay, tile `watermark_text` rotated 30° every ~220px, fill `(120,120,120,60)`, default `ImageFont.load_default(size=18)`; composite and re-encode PNG.
- [ ] **Step 4: Run** tests → PASS.
- [ ] **Step 5: Commit** `feat(exambank): paper viewer service with watermarked pages`.

### Task 2: Student endpoints + throttle

**Files:**
- Modify: `apps/exambank/views.py` (append two function views), `apps/exambank/urls.py` (before `include(router.urls)`), `utils/throttling.py`, `config/settings/base.py` (`DEFAULT_THROTTLE_RATES`)
- Test: `tests/test_paper_viewer.py`

**Interfaces:**
- Consumes: Task 1 `get_viewable`, `meta`, `watermarked_page`.
- Produces:
  - `GET /api/v1/exam-bank/paper-view/<uuid:paper_id>/` → `meta(...)` JSON, name `exambank-paper-view`
  - `GET /api/v1/exam-bank/paper-view/<uuid:paper_id>/page/<int:number>/` → PNG, name `exambank-paper-view-page`
  - `class PaperViewThrottle(_UserOrIPThrottle): scope = 'paper_view'`

- [ ] **Step 1: Failing tests** (APIClient `force_authenticate`):
  - `test_meta_endpoint_student` 200, `can_download is False`.
  - `test_page_endpoint_png_no_store`: 200, `Content-Type image/png`, `'no-store' in Cache-Control`, `'inline' in Content-Disposition`.
  - `test_page_out_of_range_404`: page 0 and page 3 → 404.
  - `test_other_org_paper_404`, `test_rights_revoked_404` (set False after a 200 → 404).
  - `test_student_cannot_fetch_original_file`: `GET papers/<id>/file/` → 403.
  - `test_anonymous_401_or_403`.
  - `test_paper_view_throttle_registered`: `PaperViewThrottle in view.cls.throttle_classes` and `settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['paper_view'] == '60/min'`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `paper_view_meta` / `paper_view_page` with `@api_view(['GET'])`, `@permission_classes([IsAuthenticated])`, `@throttle_classes([PaperViewThrottle])`; 404 via `_err('not_found', 404)`; page response headers per Global Constraints. Add throttle class + rate.
- [ ] **Step 4: Run** `pytest tests/test_paper_viewer.py tests/test_security_settings.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(exambank): view-only paper endpoints for students`.

### Task 3: Session state carries `paper_id` and `years`

**Files:**
- Modify: `apps/exambank/services/sessions.py` (`state()`, ~line 535)
- Test: `tests/test_exam_sessions.py`

**Interfaces:**
- Consumes: Task 1 `viewable_ids(user, ids)`.
- Produces: each `state()['items'][i]['paper_id']: str | None`; `state()['years']: list[int]` (sorted distinct non-null item years).

- [ ] **Step 1: Failing tests** using the `world`/`clock` fixtures (mark `world` paper `rights_confirmed=True` with a saved PDF under `exam_env`):
  - `test_paper_id_hidden_while_active`: all items `paper_id is None` before submit.
  - `test_paper_id_after_submit`: submitted `kind='paper'` session → every item `paper_id == str(paper.pk)`.
  - `test_paper_id_none_without_rights`.
  - `test_item_without_question_has_no_paper`: item with `question_id=None` → `paper_id is None`.
  - `test_years_listed`: `state(s)['years'] == [2019]`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**: when `closed and s.user_id`, one query `ExamQuestion.objects.filter(pk__in=qids).values_list('pk','paper_id')`, filter with `viewable_ids(s.user, …)`; set `d['paper_id']` (default None for every item). Add `'years'` to `out`.
- [ ] **Step 4: Run** `pytest tests/test_exam_sessions.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(exambank): expose viewable source paper on closed sittings`.

### Task 4: Viewer overlay + results/report UI

**Files:**
- Create: `static/js/paper_view.js`, `templates/partials/paper_view.html`
- Modify: `templates/base.html` (include partial + `<script defer src="/static/js/paper_view.js?v=1">` above Alpine, near `pdf_viewer.js` line ~2747), `templates/exams/_exam_runner.html` (header line 10; review card ~line 357), `templates/exams/_exam_scripts.html` (T strings), `apps/exambank/services/reports.py` (`attempt_items` adds `paper_id`, `year`, `source_label`), `templates/exams/attempt_report.html` (~line 152)
- Test: `tests/test_paper_viewer_ui.py`

**Interfaces:**
- Consumes: Task 2 endpoints, Task 3 item fields.
- Produces: `window.AlPaperView.open(paperId, {page})`; links use `data-paper-view="<uuid>"` (delegated click).

- [ ] **Step 1: Failing tests**:
  - `test_base_loads_paper_view_before_alpine`: index of `paper_view.js` < index of `alpinejs-` in `templates/base.html`.
  - `test_runner_has_view_paper_link`: `_exam_runner.html` contains `data-paper-view` and `it.paper_id`.
  - `test_heading_shows_year`: `_exam_runner.html` heading expression references `st.year`.
  - `test_viewer_blocks_print`: partial contains `@media print` and `paper-view--blocked`.
  - `test_viewer_no_raw_file_url`: `paper_view.js` does not contain `/file/` except inside the `can_download` branch (assert `'download=1'` appears only once and the string `can_download` appears).
  - `test_attempt_items_paper_id` (db): `reports.attempt_items(a)[0]['paper_id']` equals viewable paper id, None otherwise.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**:
  - Heading: `st.title || [st.exam_type, st.subject, st.year].filter(Boolean).join(' ')`.
  - Review card source line: `[st.exam_type, it.year, it.source_label, it.number ? 'Q' + it.number : ''].filter(Boolean).join(' · ')` plus button `{% trans "View original paper" %}` with `x-show="it.paper_id"` and `:data-paper-view="it.paper_id"`.
  - Overlay: fetch meta via `Auth.apiFetch`, render pages lazily as `<img draggable="false">` with `oncontextmenu` prevented, CSS `user-select:none; -webkit-touch-callout:none`; block `keydown` Ctrl/Cmd+P,S,C and `contextmenu`, `dragstart`; on window `blur` / `visibilitychange` hidden add `.paper-view--blurred` (CSS `filter: blur(16px)`); `@media print { .paper-view { display:none } .paper-view--blocked { display:block } }` with message `{% trans "Printing is disabled for past papers." %}`. Download button (`x-show="meta.can_download"`) links to `/api/v1/exam-bank/papers/<id>/file/?download=1`. Esc closes; focus trapped; `role="dialog" aria-modal="true"`.
  - Attempt report: same button where `r.paper_id`.
- [ ] **Step 4: Run** `pytest tests/test_paper_viewer_ui.py tests/test_security_settings.py tests/test_upload_progress.py tests/test_passmark_pages.py tests/test_shell_chrome.py -q` → PASS; `npm run build:css` and bump `tailwind.css?v=` if new utility classes were used.
- [ ] **Step 5: Commit** `feat(exams): view-only original paper overlay on results and reports`.

### Task 5: Full verification + browser check

- [ ] **Step 1:** `python manage.py check` and `python manage.py makemigrations --check --dry-run` → no changes.
- [ ] **Step 2:** `pytest -q` → all pass.
- [ ] **Step 3:** Browser on `https://localhost:8447`: as `student.demo@passmark.test` submit a sitting, see year/source + link, open viewer, confirm Ctrl+P shows blocked page and no Download button; as admin confirm Download button.
- [ ] **Step 4:** Commit any fixes; add a short `docs/paper_viewer.md` note (rules + the screenshot limitation) and link from CLAUDE.md §5 under `/exams/practice/`.
