# PowerPoint-grade Slide Viewer — Design

**Date:** 2026-06-15
**Status:** Approved (brainstorming)
**Lesson under test:** `http://127.0.0.1:8001/lessons/8dce0490-6a65-4d9a-af3c-d42bbae2bdb6/`

## Goal

Turn the `.pptx`/`.ppt` lesson reader into a modern, immersive presentation
viewer comparable to PowerPoint Online / Google Slides: large responsive slide
stage, full-screen presentation mode, thumbnail navigation, zoom, text search,
speaker notes, print/download, and full keyboard + screen-reader support — while
preserving original slide fidelity and aspect ratio.

## Decisions (locked during brainstorming)

1. **Render strategy:** Server-side pre-render. Each deck becomes high-res slide
   **images** + a **manifest** (slide text + speaker notes). The viewer renders
   the image deck. This gives full fidelity for charts/tables/images/fonts for
   free, and makes thumbnails / search / notes straightforward.
2. **Conversion trigger:** Lazy on first view (background thread, viewer polls),
   cached to media, plus a `convert_slides` management command to pre-warm.
   Auto-upgrades to Celery `.delay()` if a worker is detected; needs zero infra
   otherwise.
3. **Dependencies:** Install LibreOffice (headless converter) + `pymupdf`
   (`fitz`) + `python-pptx`. Pillow already present.
4. **Fallback:** On conversion failure or absent LibreOffice, fall back to the
   existing client-side `pptx-preview` render + Download. No regression vs today;
   the new viewer is a strict upgrade when conversion succeeds.

## Current state (what exists today)

- `Lesson.slides_file` (FileField) + `content_type == 'slides'`. **No**
  speaker-notes / slide-text fields.
- `static/js/lessons/player.js` → `slidesReader()` uses CDN `pptx-preview@1.0.2`
  (UMD). Single scrolling DOM render, thin prev/next + fullscreen + download.
  Flagged flaky ("Cannot convert undefined or null to object").
- `templates/lessons/_media_stage.html` → slides block (`x-if content_type ===
  'slides' && slides_file`) with the toolbar/`pdf-frame` chrome.
- Mature reusable infra: PDF.js viewer (`AlPdf`), offline cache (`AlOffline`),
  `_dragResize` helper, `pdf-frame`/`pdf-toolbar` styles.
- Sample asset for tests: `media/lesson_slides/study-skills-deck.pptx`.
- Celery configured (`config/celery.py`, Redis broker) but **no guaranteed
  worker** in the SQLite `config.settings.development` dev setup.

## Architecture

### 1. Conversion pipeline — `apps/lessons/services/slides.py` (new)

`convert_deck(lesson, *, force=False) -> SlideDeck`

Steps:
1. Resolve `lesson.slides_file` path; compute `source_hash` (sha256 of file).
   If a `ready` deck with the same hash exists and not `force`, return it.
2. Set deck `status='processing'`.
3. **PPTX → PDF:** run `soffice --headless --convert-to pdf --outdir <tmp>
   <slides_file>` (binary from `settings.LIBREOFFICE_BIN`, auto-detected).
4. **PDF → images:** PyMuPDF (`fitz`) opens the PDF; for each page render a
   pixmap at ~150 DPI, cap longest edge ~1600px → save
   `media/slides_render/<lesson_id>/slide-001.png`, and a downscaled
   `thumb-001.webp` (~240px wide).
5. **Text + notes:** `python-pptx` opens the original `.pptx`; per slide collect
   shape text (joined) for search, and
   `slide.notes_slide.notes_text_frame.text` for speaker notes. Align by index
   to the rendered pages.
6. Read aspect ratio from PDF page size (width/height).
7. Write `media/slides_render/<lesson_id>/manifest.json`:
   ```json
   {
     "version": 1,
     "lesson_id": "...",
     "count": 32,
     "aspect": 1.7778,
     "generated_at": "ISO-8601",
     "source_hash": "...",
     "slides": [
       {"index": 1, "image": "/media/.../slide-001.png",
        "thumb": "/media/.../thumb-001.webp",
        "w": 1600, "h": 900, "text": "...", "notes": "..."}
     ]
   }
   ```
8. Update deck `status='ready'`, `slide_count`, `aspect_ratio`. On any
   exception: `status='failed'`, store `error`, leave `slides_file` intact for
   the client fallback.

Cleanliness: pure functions, no Alpine/HTTP knowledge. One job: bytes in →
images + manifest out. Independently unit-testable against the seeded deck.

### 2. `SlideDeck` model — migration `lessons/0007`

OneToOne → `Lesson`. Fields:
- `status` choices: `pending | processing | ready | failed` (default `pending`)
- `slide_count` (int, default 0)
- `aspect_ratio` (float, default 1.7778)
- `source_hash` (char, blank)
- `error` (text, blank)
- `created_at`, `updated_at`

A `post_save` signal on `Lesson`: if `slides_file` changed (hash differs from
deck.source_hash), set the deck back to `pending` so the next view re-converts.

### 3. API — `@action(detail=True) slides` on the flat lesson viewset

`GET /api/v1/lessons/<id>/slides/`
- Auth/enrollment check consistent with existing lesson-detail access.
- `deck.status == 'ready'` and manifest exists → `200` with manifest JSON +
  `{status:'ready'}`.
- `status in (pending, failed-but-stale)` → kick off conversion: Celery
  `.delay()` if a worker is reachable, else a daemon `threading.Thread`; set
  `processing`; return `202 {status:'processing'}`.
- `status == 'processing'` → `202 {status:'processing'}`.
- `status == 'failed'` (current hash) → `200 {status:'failed', slides_file}` so
  the client shows the pptx-preview fallback + download.

Concurrency guard: only one conversion per lesson (DB row state + a simple
in-process lock keyed by lesson id) to avoid duplicate threads on rapid polls.

Slide images/thumbs are served as ordinary `MEDIA_URL` static files.

### 4. Management command — `manage.py convert_slides`

`--lesson <id>` | `--all` | `--force`. Iterates `slides` lessons with a
`slides_file`, calls `convert_deck`. Used to pre-warm existing decks (the seeded
`study-skills-deck.pptx`) and for re-render after dependency install.

### 5. Viewer rewrite — `slidesReader()` (player.js) + `_media_stage.html`

Replace the pptx-preview render with an **image-deck viewer**. New Alpine state:
deck status, slides array, current index, zoom level/mode, panels (thumbnails,
notes, search) open flags, search query/results, presentation flag.

Lifecycle: `setupSlides()` fetches `/api/v1/lessons/<id>/slides/`; if
`processing`, show "Preparing slides…" and poll (e.g. every 1.5s, backing off,
cap ~60s) until `ready`/`failed`. On `failed`/absent → render the legacy
pptx-preview path (kept as `setupSlidesFallback()`). Remove listeners on
`lesson-swap` (SPA nav) — same discipline as existing readers.

UI (built on existing `pdf-frame`/`pdf-toolbar` styles + new `slides-*` CSS):
- **Stage:** occupies 80–90% of available width/height; slide centered;
  aspect-ratio preserved via `aspect-ratio` from manifest; responsive on
  desktop/tablet/mobile (thumbnail rail collapses to a drawer on mobile).
- **Thumbnail sidebar:** collapsible; lazy `thumb-*.webp`; current highlighted;
  click jumps; keyboard focusable.
- **Toolbar:** ‹ ›, `current / total`, zoom group (Fit · 100% · − · +), Search,
  Notes toggle, Thumbnails toggle, Fullscreen Presentation, Print, Download
  (original `.pptx`).
- **Fullscreen Presentation Mode:** Fullscreen API on a dedicated container;
  hides toolbar/sidebar/site chrome; single slide fills the screen preserving
  aspect; click-to-advance (right half = next, left half = prev); optional
  presenter notes overlay; Esc / `f` toggles.
- **Zoom:** Fit-to-screen (default), 100%, in/out steps; pan via drag when
  zoomed beyond fit.
- **Search:** filters manifest `text`; lists matching slide numbers; Enter jumps
  through hits.
- **Speaker notes:** panel showing `notes` for the current slide (empty-state
  when none).
- **Keyboard:** ← / PageUp / Backspace → prev; → / Space / PageDown → next;
  Home/End → first/last; `f` fullscreen; `/` focus search; Esc exits
  presentation/search. Ignored while typing in inputs.
- **Lazy loading + caching:** thumbnails + current ± neighbor slides loaded
  first (`loading="lazy"` + priority hints); decoded full images retained in a
  small LRU; integrates with `AlOffline` so a downloaded lesson caches manifest
  + images.
- **Accessibility:** slide `<img>` `alt="Slide N: <first line of text>"`; focus
  moves into the presentation container on enter and restores on exit;
  `aria-live="polite"` region announces "Slide N of M"; all controls are real
  buttons with labels/titles.

### 6. Settings & deps

- `requirements*.txt`: add `pymupdf`, `python-pptx`.
- `config/settings/base.py`: `LIBREOFFICE_BIN = env('LIBREOFFICE_BIN',
  default=<auto-detect>)`. Auto-detect tries
  `C:\Program Files\LibreOffice\program\soffice.exe`, then `soffice`/`libreoffice`
  on PATH.
- Install LibreOffice via winget on this machine.

## Data flow

Teacher uploads `.pptx` → stored in `slides_file`. Student opens lesson →
viewer calls `/slides/` → first time triggers `convert_deck` (thread) →
LibreOffice→PDF→PyMuPDF images + python-pptx notes → manifest written, deck
`ready` → viewer polls, gets manifest, renders image deck. Subsequent views hit
the cached manifest. Changing the file flips the deck to `pending` → re-render
on next view.

## Error handling

- LibreOffice missing / convert error / PyMuPDF error → deck `failed` + `error`;
  API returns `failed`; viewer shows pptx-preview fallback + Download.
- Partial render (page count vs slide count mismatch) → align by min length,
  log a warning, still serve what rendered.
- Poll timeout in viewer → show "Taking longer than expected — Download / Retry".
- Conversion is idempotent and hash-guarded; safe to re-run.

## Testing

- **pytest** `apps/lessons/tests/test_slides.py`:
  - `convert_deck` against `study-skills-deck.pptx`: produces N≥1 images, each
    PNG has light (non-blank) pixels, manifest shape valid, notes/text captured,
    aspect > 0, deck `ready`.
  - Hash guard: second call no-ops; `--force` re-renders; changed file → re-render.
  - API: first GET → `processing`/`ready`; ready GET returns manifest; auth
    enforced.
  - `failed` path returns fallback payload (simulate missing LibreOffice).
- **Smoke** `slides_verify.py` (Playwright, honors `BASE`/`PASSMARK_BASE`):
  open the test lesson, assert total count, prev/next + keyboard, thumbnail
  jump, zoom Fit/100%, search jump, notes panel, fullscreen presentation enter
  works (slide fills, chrome hidden), Download present.
- Re-run existing `page_sweep.py` / `ws_sweep.py` to confirm no regression.

## Out of scope (YAGNI)

Slide editing, transitions/animations, live co-presenting, per-shape
interactivity, server-side OCR of image-only decks.

## Setup steps (one-time)

1. `winget install TheDocumentFoundation.LibreOffice` (or equivalent).
2. `pip install pymupdf python-pptx` into `venv`.
3. `manage.py migrate` (SlideDeck).
4. `manage.py convert_slides --all` to pre-warm existing decks.
