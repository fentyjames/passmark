# Original paper viewer & exam year on CBT results — design

Date: 2026-12-17 · Status: approved

## Intent
After a CBT sitting, students want to see where each question came from and
look at the real printed paper (e.g. "WASSCE Mathematics 2009"). Seeing the
original helps them check diagrams, instructions and context. Students may
**view only**: no download, no print, screenshots discouraged. Admins may
download.

## Goals
- Results heading names the year when the sitting is one year/paper:
  "WASSCE Mathematics 2009".
- Each reviewed question shows its source ("WASSCE 2015 · Paper 1 · Q12")
  and a **View original paper** link.
- A student view-only viewer; admins/reviewers get a Download PDF button.

## Non-goals
- Changing how papers are uploaded, parsed or reviewed.
- Showing papers during a running sitting.

## Anti-goals (failure even if it "works")
- Students able to fetch the original file (`/papers/<id>/file/`).
- Showing papers whose rights are not confirmed (`ExamPaper.rights_confirmed`).
- Claiming screenshots are blocked. Browsers cannot block OS screenshots,
  the Snipping Tool, phone screenshots or cameras. We deter only.

## Approach (chosen; the only sensible one)
Reuse `services/page_render.render_page` (PyMuPDF/Pillow) to stream
**page images**, never the PDF, through a new student-scoped endpoint, with a
server-stamped watermark. Rejected: sending the PDF to a PDF.js viewer (file
reaches the browser = downloadable); a signed short-lived PDF link (same
problem).

## Design
1. **Item → paper.** `sessions.state()` adds `paper_id` (or null) per item
   **only when the sitting is closed**, resolved in one query from
   `question_id` → `ExamQuestion.paper`, and only if the paper is viewable
   (below). The header also gets `years` (distinct item years).
2. **Viewable paper** (`services/paper_viewer.py`): `rights_confirmed=True`,
   has a file of type pdf/png/jpg/jpeg/webp, and is in
   `student_scope_q(user)`. Staff (`is_platform_staff` / reviewer roles)
   bypass the rights check only for their own viewing.
3. **Endpoints** (`/api/v1/exam-bank/paper-view/<uuid>/`):
   - `GET …/` → `{title, exam_type, subject, year, paper_label, page_count,
     can_download}` (404 if not viewable).
   - `GET …/page/<n>/` → watermarked PNG. Headers: `Cache-Control: private,
     no-store`, `X-Content-Type-Options: nosniff`, `Content-Disposition:
     inline`. Scoped throttle `paper_view`.
   - Download stays on the existing staff `papers/<id>/file/?download=1`.
4. **Watermark**: tiled diagonal, low-opacity text "name · email · UTC time",
   drawn with Pillow on the rendered page.
5. **Viewer UI** (`static/js/paper_viewer_student.js`, loaded before Alpine;
   overlay partial): pages as `<img draggable=false>`, `user-select:none`,
   context menu / Ctrl+P / Ctrl+S / Ctrl+C blocked, `@media print` hides the
   viewer and shows "Printing is disabled", pages blur on
   `blur`/`visibilitychange`. Download button shown only when
   `can_download`.
6. **Where links appear**: the CBT results "Comprehensive Question Review"
   (`templates/exams/_exam_runner.html`) and the attempt report
   (`templates/exams/attempt_report.html`) when the item traces to a paper.
7. **Copy**: tokens only, RTL-safe classes, translatable strings.

## Tests
Student 403/404 on staff file endpoint; rights-unconfirmed paper → 404 and no
`paper_id` in state; no `paper_id` before submit; page response is PNG with
no-store; watermark changes pixels vs. unwatermarked render; staff
`can_download` true, student false; throttle scope registered.

## Left to the builder
Exact watermark font/size/opacity; viewer layout details; throttle rate
(default `60/min`).
