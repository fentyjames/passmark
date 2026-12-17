# View-only original past papers

After a CBT sitting is submitted, each question on the results screen and on
the saved attempt report (`/exams/progress/attempts/<id>/`) shows its source
(e.g. `WASSCE · 2015 · Q6`) and, when allowed, a **View original paper**
button. A sitting drawn from one year shows that year in its heading
("WASSCE Mathematics 2009").

## Who sees what
| Viewer | Sees | Download |
|---|---|---|
| Student / parent | Papers with `rights_confirmed=True`, national or their own organisation, with a PDF/image file | Never |
| Exam-bank staff (`permissions.can_manage`) | Any paper they can list, rights or not | Yes, via `papers/<id>/file/?download=1` |

Links appear only once the sitting is closed (never during a timed exam).

## How the "view only" works
- `GET /api/v1/exam-bank/paper-view/<id>/` returns page count and
  `can_download`; `GET …/page/<n>/` returns one PNG rendered server-side
  (`services/page_render.py`) and stamped with the viewer's name, email and
  UTC time (`services/paper_viewer.py`). `Cache-Control: private, no-store`,
  inline only, scoped throttle `paper_view` (60/min).
- The original file never reaches a student: `papers/<id>/file/` stays
  staff-only (403).
- The overlay (`templates/partials/paper_view.html`, `static/js/paper_view.js`)
  blocks right-click, drag, copy, Ctrl/Cmd+P/S/C; printing prints a
  "Printing is disabled" notice; pages blur when the window loses focus or
  PrintScreen is pressed.

## Limits (say this honestly to schools)
No website can block OS screenshots, the Snipping Tool, phone screenshot
buttons or a camera. The watermark makes a leaked page traceable to the
account that viewed it.
