# Bandwidth-Adaptive Delivery — Slice 2: PDF Resolution Tiers — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give `content_type == 'pdf'` lessons the same hd/sd/low bandwidth-adaptive page tiering that slide-deck lessons already have, by generalizing the existing `SlideDeck`/`slides_service.py` image-deck pipeline to accept a `.pdf` source — no parallel model, service, or endpoint.

**Architecture:** The server render path (`convert_deck()`) and the API (`views.py::slides()`) become source-format-aware: a PDF-content-type lesson uses `lesson.pdf_file` and skips the LibreOffice `.pptx→PDF` step (PyMuPDF reads PDF natively), otherwise everything (tier specs, manifest shape, crash-safe staging swap, version-migration check, `SlideDeck` model) is reused unchanged. The client `pdfReader()` becomes dual-mode: `hd` keeps today's exact live-PDF.js behavior (full document download, full text search); `sd`/`low` render pre-rendered per-page `<img>` elements into the *same* scrollable container so the continuous-scroll reading feel is preserved, with in-document search disabled behind a visible prompt. PDFs over a page ceiling (`MAX_PDF_DECK_PAGES = 60`) are never rasterized — the client degrades to live PDF.js.

**Tech Stack:** Django 5, Django REST Framework, PyMuPDF (`fitz`), Alpine.js, PDF.js (already vendored), pytest, Playwright (live verification).

**Spec:** `docs/superpowers/specs/2026-08-28-bandwidth-adaptive-delivery-slice2-pdf-design.md`

## Global Constraints

- **No new model, service module, endpoint, URL, or manifest schema.** This slice is additive to the existing slides pipeline. `SlideDeck` (table `lesson_slide_decks`), `manifest.json` shape (`version`/`lesson_id`/`count`/`aspect`/`generated_at`/`source_hash`/`slides[]` with `index`/`images{tier}`/`dims{tier}`/`thumb`/`text`/`notes`), `MANIFEST_VERSION = 2`, and the `/api/v1/lessons/{id}/slides/` action name all stay exactly as they are.
- **Tier specs are reused verbatim:** `SLIDE_TIER_SPECS = {hd: 150dpi/1600px/png, sd: 100dpi/1000px/png, low: 60dpi/600px/jpg q70}`. No new tier design.
- **`_imageTier` floor logic is copied verbatim from `slidesReader()`:** `(netTier === 'audio' || netTier === 'text') ? 'low' : netTier`. Tier is resolved **once at setup**, not reactively.
- **Page ceiling:** `MAX_PDF_DECK_PAGES = 60` as a module constant in `slides_service.py`. Over it, `convert_deck()` sets `deck.status = SlideDeck.STATUS_FAILED` and `deck.error = 'pdf_too_large'` (this exact stable string, not free text) and returns without rendering, via a deliberate branch — not the generic `except Exception` handler.
- **Search-disabled copy (verbatim):** `Document search needs a faster connection.` — do **not** use "Switch to HD"; the PDF reader has no in-reader tier selector.
- **Don't rename what doesn't need renaming:** the `STATUS_FAILED` JSON response key stays the literal string `"slides_file"` even for a PDF source; `tests/test_slides.py` keeps its name.
- **TDD, DRY, YAGNI, frequent commits.** Run the full `pytest` suite green before each commit on server tasks.
- **Test account (live script):** demo student `bockarie.kamara@passmark.test` / `F1r3D9ROgw1v0!`, already enrolled in course `ai-and-machine-learning-for-beginners`.

---

## File Structure

| File | Change | Responsibility |
|------|--------|----------------|
| `apps/lessons/slides_service.py` | Modify | Add `MAX_PDF_DECK_PAGES`, import `Lesson`, make `convert_deck()` source-aware + enforce the page ceiling. Everything else unchanged. |
| `apps/lessons/views.py` | Modify | `slides()` action resolves `source_field` from `content_type`; `STATUS_FAILED` branch returns `source_field.url`. |
| `static/js/lessons/player.js` | Modify | `pdfReader()`: resolve `_imageTier` once at setup; `hd` → `_setupLivePdfJs()` (former body, unchanged); `sd`/`low` → `_setupPrerendered()` (poll manifest, render `<img>` into `#pdf-pages`); zoom/fit branch on mode; search disabled on prerendered path. |
| `templates/lessons/_media_stage.html` | Modify | PDF toolbar: search input + match nav wrapped so they hide on the prerendered path; add the visible "Document search needs a faster connection." prompt. |
| `templates/lessons/player.html` | Modify | One small CSS rule for the search-disabled prompt (`.pdf-search-note`). |
| `tests/test_slides.py` | Modify | Add `lesson_with_pdf` fixture (real sample PDF) + PDF-source coverage: manifest shape, portrait aspect, empty text/notes, `_pptx_to_pdf` not called, over-ceiling failure, endpoint source-awareness. |
| `docs/adaptive_delivery.md` | Modify | Reframe `## 11` to cover `.pptx` and `.pdf` under one "paginated image-deck" description; document the ceiling + first-open rasterization footprint. |
| `bandwidth_ladder_verify.py` | Modify | Add a seeded PDF lesson constant + 2 checks: low-tier override renders `<img>` pages (not `<canvas>`), and search is disabled with the prompt. |
| `<scratchpad>/seed_lesson_pdf.py` | Create | Dev-DB seed helper for the live verification lesson (mirrors the existing `seed_lesson_video.py` / slides seed pattern). Not committed. |

---

## Task 1: Server — `convert_deck()` accepts a `.pdf` source

**Files:**
- Modify: `apps/lessons/slides_service.py` (import line ~18; `convert_deck()` ~159–270; module docstring ~1–6)
- Test: `tests/test_slides.py` (add fixture + tests after the existing `lesson_with_pptx` block, ~line 73)

**Interfaces:**
- Consumes: existing `_render_pdf_to_images(pdf_path, out_dir) -> (slides_meta, aspect)`, `_file_hash`, `manifest_path`, `deck_render_dir`, `_media_url`, `MANIFEST_VERSION`, `_manifest_is_current`, `SlideDeck` model.
- Produces: `convert_deck(lesson, *, force=False) -> SlideDeck` — unchanged signature — now also handles `lesson.content_type == Lesson.TYPE_PDF` reading `lesson.pdf_file`. For a PDF source, every manifest slide's `text` and `notes` are `''`. `_pptx_to_pdf()` is **not** called for a PDF source.

- [ ] **Step 1: Write the failing fixture + first test**

Add to `tests/test_slides.py` (after the `lesson_with_pptx` fixture, ~line 73). Note the module-level import block near line 12 already imports `Lesson, SlideDeck`.

```python
SAMPLE_PDF = settings.BASE_DIR / 'media' / 'lesson_pdfs' / 'python_data_types.pdf'


@pytest.fixture
def pdf_lesson(db):
    teacher = User.objects.create_user(
        email='pdf.teacher@passmark.test', password='x', role='teacher',
        first_name='Pdf', last_name='Teacher')
    course = Course.objects.create(
        title='PDFs 101', slug='pdfs-101',
        description='A course about PDF lessons.', instructor=teacher)
    module = Module.objects.create(course=course, title='M1', order=1)
    return Lesson.objects.create(
        module=module, title='Python Data Types', slug='py-data-types',
        content_type='pdf', order=1)


@pytest.fixture
def lesson_with_pdf(pdf_lesson):
    assert SAMPLE_PDF.exists(), f'missing sample pdf: {SAMPLE_PDF}'
    with open(SAMPLE_PDF, 'rb') as fh:
        pdf_lesson.pdf_file.save('python_data_types.pdf', File(fh), save=True)
    yield pdf_lesson
    d = deck_render_dir(pdf_lesson)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)


def test_convert_deck_pdf_source_produces_tiered_manifest(lesson_with_pdf):
    """A .pdf source renders the same hd/sd/low manifest a .pptx source does —
    no LibreOffice needed, so this test carries no @requires_soffice mark."""
    import json

    deck = convert_deck(lesson_with_pdf)
    assert deck.status == 'ready'
    assert deck.slide_count == 2                      # sample PDF is 2 pages

    with open(manifest_path(lesson_with_pdf), encoding='utf-8') as fh:
        manifest = json.load(fh)
    assert manifest['version'] == 2
    assert manifest['count'] == 2
    assert manifest['aspect'] < 1                     # A4 portrait, ~0.71
    for slide in manifest['slides']:
        assert set(slide['images']) == {'hd', 'sd', 'low'}
        assert set(slide['dims']) == {'hd', 'sd', 'low'}
        assert slide['images']['low'].endswith('.jpg')
        assert slide['text'] == ''
        assert slide['notes'] == ''


def test_convert_deck_pdf_low_tier_smaller_than_hd(lesson_with_pdf):
    from apps.lessons.slides_service import deck_render_dir
    convert_deck(lesson_with_pdf)
    d = deck_render_dir(lesson_with_pdf)
    hd = os.path.getsize(os.path.join(d, 'slide-001-hd.png'))
    low = os.path.getsize(os.path.join(d, 'slide-001-low.jpg'))
    assert low < hd


def test_convert_deck_pdf_source_skips_libreoffice(lesson_with_pdf, monkeypatch):
    """Proves the .pptx→PDF step is genuinely bypassed, not just fast."""
    def _boom(*a, **k):
        raise AssertionError('_pptx_to_pdf must not be called for a PDF source')
    monkeypatch.setattr('apps.lessons.slides_service._pptx_to_pdf', _boom)
    deck = convert_deck(lesson_with_pdf)
    assert deck.status == 'ready'
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -k pdf -v`
Expected: FAIL — `convert_deck` currently does `if not lesson.slides_file:` → returns a `STATUS_FAILED` deck with error `'No slides_file on lesson'`, so `deck.status == 'ready'` assertions fail.

- [ ] **Step 3: Make `convert_deck()` source-aware**

In `apps/lessons/slides_service.py`:

Change the import (line ~18):
```python
from .models import Lesson, SlideDeck
```

Add the constant right after `SLIDE_TIER_SPECS` (after line ~32):
```python
# A PDF lesson is unbounded input in a way a .pptx deck is not (chapter
# scans, workbooks run to hundreds of pages). Rasterising every page to 3
# tiers + a thumb on the background thread the endpoint spawns on first
# open is a prohibitive CPU + disk cost on the edge node, and a low-res
# JPEG deck of a 200-page PDF is not reliably smaller than the original
# file anyway. Above this ceiling convert_deck() fails fast with the
# stable code 'pdf_too_large' and the client degrades to live PDF.js.
MAX_PDF_DECK_PAGES = 60
```

Rewrite the head of `convert_deck()` (the `if not lesson.slides_file:` block and the `src_path` line, ~161–170):
```python
def convert_deck(lesson, *, force: bool = False) -> SlideDeck:
    """Render `lesson.slides_file` (.pptx) or `lesson.pdf_file` (.pdf) to an
    image deck + manifest. Idempotent."""
    deck, _ = SlideDeck.objects.get_or_create(lesson=lesson)

    is_pdf_source = lesson.content_type == Lesson.TYPE_PDF
    source_field = lesson.pdf_file if is_pdf_source else lesson.slides_file
    if not source_field:
        deck.status = SlideDeck.STATUS_FAILED
        deck.error = 'No source file on lesson'
        deck.save(update_fields=['status', 'error', 'updated_at'])
        return deck

    src_path = source_field.path
```

Replace the render section inside the `try:` (currently `with tempfile.TemporaryDirectory() as tmp: pdf_path = _pptx_to_pdf(...)` then `_render_pdf_to_images(...)`, ~192–199):
```python
    try:
        if is_pdf_source:
            import fitz
            with fitz.open(src_path) as _probe:
                n_pages = _probe.page_count
            if n_pages > MAX_PDF_DECK_PAGES:
                deck.status = SlideDeck.STATUS_FAILED
                deck.error = 'pdf_too_large'
                deck.save(update_fields=['status', 'error', 'updated_at'])
                shutil.rmtree(staging_dir, ignore_errors=True)
                return deck
            slides_meta, aspect = _render_pdf_to_images(src_path, staging_dir)
        else:
            with tempfile.TemporaryDirectory() as tmp:
                pdf_path = _pptx_to_pdf(src_path, tmp)
                slides_meta, aspect = _render_pdf_to_images(pdf_path, staging_dir)

        notes_meta = []
        if not is_pdf_source:
            try:
                notes_meta = _extract_text_and_notes(src_path)
            except Exception:
                notes_meta = []
        # is_pdf_source: notes_meta stays [] — the existing
        # `extra = notes_meta[...] if ... else {}` guard below then makes
        # every slide's text/notes '' with no extra code path.
```

> Note: the over-ceiling `return` is placed **after** `staging_dir` is created (so the `shutil.rmtree(staging_dir, ...)` is valid) but before any render work. The `MAX_PDF_DECK_PAGES` split from Task 1 to Task 2 below is only for review granularity — if you are doing both in one sitting, this step already contains the ceiling code; Task 2 is then just its dedicated tests.

Update the module docstring first paragraph (lines ~1–6) to note PDF sources skip the LibreOffice step:
```python
"""Server-side slide-source → image-deck conversion.

Pipeline (.pptx source): LibreOffice (.pptx → PDF) → PyMuPDF (PDF → PNG +
thumb) → python-pptx (text + speaker notes) → manifest.json.
Pipeline (.pdf source): PyMuPDF (PDF → PNG + thumb) → manifest.json — the
source is already a PDF, so the LibreOffice and python-pptx steps are
skipped and every slide's text/notes are ''. Tracked by SlideDeck.

Pure of HTTP/Alpine concerns: bytes/files in, images + manifest out.
"""
```

- [ ] **Step 4: Run the Task 1 tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -k "pdf and not too_large" -v`
Expected: PASS — `test_convert_deck_pdf_source_produces_tiered_manifest`, `test_convert_deck_pdf_low_tier_smaller_than_hd`, `test_convert_deck_pdf_source_skips_libreoffice`.

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS — 513 prior + 3 new = 516 passing (PPTX tests still skip without LibreOffice, unchanged).

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/slides_service.py tests/test_slides.py
git commit -m "feat(lessons): convert_deck() renders a .pdf source into the shared image deck

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

## Task 2: Server — enforce `MAX_PDF_DECK_PAGES`

**Files:**
- Modify: `apps/lessons/slides_service.py` (the over-ceiling branch is already added in Task 1 Step 3 — this task only adds its tests; if Task 1 was implemented without it, add the branch now)
- Test: `tests/test_slides.py`

**Interfaces:**
- Consumes: `convert_deck`, `deck_render_dir`, `manifest_path`, `MAX_PDF_DECK_PAGES`.
- Produces: over-ceiling call → `deck.status == SlideDeck.STATUS_FAILED`, `deck.error == 'pdf_too_large'`, no image files written, any previously-`READY` deck's on-disk render left intact.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_slides.py`:
```python
def test_convert_deck_pdf_over_page_ceiling_fails_with_stable_code(lesson_with_pdf, monkeypatch):
    monkeypatch.setattr('apps.lessons.slides_service.MAX_PDF_DECK_PAGES', 1)
    deck = convert_deck(lesson_with_pdf)                # sample PDF is 2 pages
    assert deck.status == 'failed'
    assert deck.error == 'pdf_too_large'
    d = deck_render_dir(lesson_with_pdf)
    assert not os.path.isdir(d) or not os.listdir(d)    # nothing rendered


def test_convert_deck_pdf_over_ceiling_preserves_previous_deck(lesson_with_pdf, monkeypatch):
    # First a real render succeeds.
    deck1 = convert_deck(lesson_with_pdf)
    assert deck1.status == 'ready'
    d = deck_render_dir(lesson_with_pdf)
    before = sorted(os.listdir(d))
    # Now the ceiling drops below the page count and a re-render is forced.
    monkeypatch.setattr('apps.lessons.slides_service.MAX_PDF_DECK_PAGES', 1)
    deck2 = convert_deck(lesson_with_pdf, force=True)
    assert deck2.status == 'failed'
    assert deck2.error == 'pdf_too_large'
    # The previously-working on-disk deck is untouched (staging-only discard).
    assert sorted(os.listdir(d)) == before
```

- [ ] **Step 2: Run to verify**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -k too_large -v`
Expected: if the Task 1 Step 3 branch is in place → PASS. If it is not → FAIL (`deck.status == 'ready'`), then add the over-ceiling branch shown in Task 1 Step 3 and re-run to PASS.

- [ ] **Step 3: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS — 518 passing.

- [ ] **Step 4: Commit**

```bash
git add apps/lessons/slides_service.py tests/test_slides.py
git commit -m "feat(lessons): cap PDF-source decks at MAX_PDF_DECK_PAGES with a stable pdf_too_large code

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

## Task 3: Server — `views.py::slides()` becomes source-aware

**Files:**
- Modify: `apps/lessons/views.py` — the `slides()` action (~264–311)
- Test: `tests/test_slides.py` (endpoint test section, ~236–300)

**Interfaces:**
- Consumes: `SlideDeck`, `convert_deck`, `manifest_path`, `_manifest_is_current`, `Lesson.TYPE_PDF`.
- Produces: `GET /api/v1/lessons/{id}/slides/` — for a `content_type == 'pdf'` lesson, checks `lesson.pdf_file` (not `slides_file`) for presence; the `STATUS_FAILED` response body's `slides_file` key carries `source_field.url` and its `error` key carries `deck.error` verbatim (so `'pdf_too_large'` reaches the client). Ready-manifest and 202-processing responses are unchanged (already generic).

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_slides.py`:
```python
def test_slides_endpoint_pdf_no_file_returns_failed(db, pdf_lesson, student):
    client = APIClient()
    client.force_authenticate(student)
    r = client.get(f'/api/v1/lessons/{pdf_lesson.pk}/slides/')
    assert r.status_code == 200
    assert r.json()['status'] == 'failed'


def test_slides_endpoint_pdf_ready_returns_manifest(db, lesson_with_pdf, student):
    convert_deck(lesson_with_pdf)
    client = APIClient()
    client.force_authenticate(student)
    r = client.get(f'/api/v1/lessons/{lesson_with_pdf.pk}/slides/')
    assert r.status_code == 200
    body = r.json()
    assert body['status'] == 'ready'
    assert body['count'] == 2
    assert len(body['slides']) == 2
    assert set(body['slides'][0]['images']) == {'hd', 'sd', 'low'}


def test_slides_endpoint_pdf_too_large_passes_stable_code_through(db, lesson_with_pdf, student, monkeypatch):
    monkeypatch.setattr('apps.lessons.slides_service.MAX_PDF_DECK_PAGES', 1)
    convert_deck(lesson_with_pdf)
    client = APIClient()
    client.force_authenticate(student)
    r = client.get(f'/api/v1/lessons/{lesson_with_pdf.pk}/slides/')
    body = r.json()
    assert body['status'] == 'failed'
    assert body['error'] == 'pdf_too_large'
    assert body['slides_file'].endswith('.pdf')       # source_field.url, not slides_file
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -k "endpoint_pdf" -v`
Expected: FAIL — `slides()` does `if not lesson.slides_file:` which is always true for a PDF lesson, so every case returns `{'status': 'failed', 'detail': 'No slides uploaded.'}` and the ready/too-large assertions fail.

- [ ] **Step 3: Make `slides()` source-aware**

In `apps/lessons/views.py::slides()`:

Add `Lesson` to the local import (the method already does `from .models import SlideDeck`):
```python
        from .models import Lesson, SlideDeck
```

Replace the presence check (currently `if not lesson.slides_file:` ~273–274):
```python
        lesson = self.get_object()
        source_field = (lesson.pdf_file if lesson.content_type == Lesson.TYPE_PDF
                        else lesson.slides_file)
        if not source_field:
            return Response({'status': 'failed', 'detail': 'No source uploaded.'})
```

Replace the `STATUS_FAILED` branch (currently returns `'slides_file': lesson.slides_file.url` ~286–290):
```python
        if deck.status == SlideDeck.STATUS_FAILED:
            return Response({
                'status': 'failed', 'error': deck.error,
                # Key name stays "slides_file" for a PDF source too — the
                # client's fallback handler already reads it; renaming it
                # would force a client change for zero benefit.
                'slides_file': source_field.url,
            })
```

Leave the docstring, the `STATUS_READY` manifest branch, and the PROCESSING-claim / thread-spawn block exactly as they are.

- [ ] **Step 4: Run the Task 3 tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -k "endpoint_pdf" -v`
Expected: PASS — 3 tests.

- [ ] **Step 5: Run the full suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: PASS — 521 passing. Confirm `test_slides_endpoint_no_file_returns_failed` (the PPTX one) still passes — its lesson is `content_type='slides'` so it takes the `else` branch unchanged.

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/views.py tests/test_slides.py
git commit -m "feat(lessons): slides/ endpoint resolves source field from content_type for PDF lessons

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

## Task 4: Client — `pdfReader()` dual-mode split

**Files:**
- Modify: `static/js/lessons/player.js` — `pdfReader()` (~1867–2030)

**Interfaces:**
- Consumes: `window.AlNetwork.effectiveTier()`, `window.__lesson` (`.pdf_file`, `.id`), `Auth.apiFetch`, existing `_pdfDoc` module var, existing methods `renderAll`, `watchScroll`, `watchResize`, `buildTextIndex`, `runSearch`, `goPage`.
- Produces: new component state `_imageTier` (string), `prerendered` (bool), `searchDisabled` (bool), `pages` (array of manifest slide entries when prerendered); new methods `_setupLivePdfJs()`, `_setupPrerendered()`, `_renderPrerendered()`, `_sizePrerendered()`. `zoomBy()` / `fitToWidth()` branch on `this.prerendered`. `runSearch()` early-returns when `this.searchDisabled`.

- [ ] **Step 1: Add state fields**

In the object returned by `pdfReader()`, extend the first state line:
```javascript
    numPages: 0, curPage: 1, zoom: 1, fitWidth: true,
    failed: false, loadingPdf: true, reading: false,
    pdfSearch: '', hits: [], hitIdx: -1, searching: false, textIndex: null,
    _renderToken: 0,
    _imageTier: 'hd', prerendered: false, searchDisabled: false, pages: [],
    _pollDelay: 1200, _pollTries: 0,
```

- [ ] **Step 2: Split `setupPdf()` — resolve tier once, branch**

Replace the current `async setupPdf() { ... }` method with:
```javascript
    async setupPdf() {
      const L = window.__lesson || {};
      this.url = L.pdf_file;
      this.lessonId = L.id || (document.querySelector('[data-lesson-id]') || {}).dataset?.lessonId;
      if (!this.url) { this.loadingPdf = false; return; }

      // Resolved once at setup, not reactive to later network changes — a
      // PDF a student is reading is static paginated content, not a stream
      // they're mid-buffering. Mirrors slidesReader()::setupSlides().
      const netTier = window.AlNetwork ? window.AlNetwork.effectiveTier() : 'sd';
      this._imageTier = (netTier === 'audio' || netTier === 'text') ? 'low' : netTier;

      if (this._imageTier === 'hd') {
        await this._setupLivePdfJs();
      } else {
        await this._setupPrerendered();
      }
    },

    async _setupLivePdfJs() {
      try {
        await loadPdfJs();
        _pdfDoc = await pdfjsLib.getDocument(this.url).promise;
        this.numPages = _pdfDoc.numPages;
        this.loadingPdf = false;
        await this.renderAll();
        this.watchScroll();
        this.watchResize();
        this._onEsc = (e) => {
          if (e.key === 'Escape' && this.reading) this.reading = false;
        };
        document.addEventListener('keydown', this._onEsc);
        this._onSwap = () => {
          document.removeEventListener('keydown', this._onEsc);
          try { this._ro && this._ro.disconnect(); } catch {}
          clearTimeout(this._roT);
          window.removeEventListener('lesson-swap', this._onSwap);
        };
        window.addEventListener('lesson-swap', this._onSwap);
      } catch (e) {
        console.warn('PDF.js failed, falling back to iframe:', e);
        this.failed = true; this.loadingPdf = false;
      }
    },
```

- [ ] **Step 3: Add `_setupPrerendered()` — poll the shared endpoint**

Insert after `_setupLivePdfJs()`:
```javascript
    async _setupPrerendered() {
      this.prerendered = true;
      this.searchDisabled = true;
      if (!this.lessonId) { this.failed = true; this.loadingPdf = false; return; }
      try {
        const r = await Auth.apiFetch('/api/v1/lessons/' + this.lessonId + '/slides/');
        if (!r) throw new Error('no response');
        const d = await r.json();

        if (d.status === 'ready' || (d.slides && d.count)) {
          this.pages = d.slides || [];
          this.numPages = d.count || this.pages.length;
          this.loadingPdf = false;
          this._renderPrerendered();
          this.watchScroll();
          this._watchPrerenderedResize();
          this._onSwap = () => {
            try { this._ro && this._ro.disconnect(); } catch {}
            clearTimeout(this._roT);
            window.removeEventListener('lesson-swap', this._onSwap);
          };
          window.addEventListener('lesson-swap', this._onSwap);
          return;
        }

        if (d.status === 'failed') {
          if (d.error === 'pdf_too_large') {
            // No image deck exists (server ceiling) — the honest degrade is
            // the live reader with range-request lazy page loading. Search
            // comes back with it.
            this.prerendered = false;
            this.searchDisabled = false;
            this._imageTier = 'hd';
            await this._setupLivePdfJs();
          } else {
            this.failed = true;          // -> existing <iframe x-show="failed">
            this.loadingPdf = false;
          }
          return;
        }

        // processing — poll with backoff (same shape as slidesReader::_poll)
        this._pollTries++;
        if (this._pollTries > 40) { this.failed = true; this.loadingPdf = false; return; }
        this._pollDelay = Math.min(3000, this._pollDelay + 200);
        setTimeout(() => this._setupPrerendered(), this._pollDelay);
      } catch (e) {
        console.warn('PDF prerendered poll failed', e);
        this.failed = true; this.loadingPdf = false;
      }
    },
```

- [ ] **Step 4: Add `_renderPrerendered()` + sizing helpers**

Insert after `_setupPrerendered()`:
```javascript
    _renderPrerendered() {
      const cont = this.container();          // #pdf-pages
      if (!cont) return;
      cont.innerHTML = '';
      this.pages.forEach((s) => {
        const src = (s.images && (s.images[this._imageTier] || s.images.sd || s.images.hd)) || '';
        const img = document.createElement('img');
        img.id = 'pdf-page-' + s.index;
        img.className = 'pdf-canvas';        // reuse: watchScroll()/goPage() query .pdf-canvas
        img.loading = 'lazy';
        img.alt = 'Page ' + s.index;
        img.src = src;
        img.dataset.w = (s.dims && s.dims[this._imageTier] && s.dims[this._imageTier].w) || 0;
        img.dataset.h = (s.dims && s.dims[this._imageTier] && s.dims[this._imageTier].h) || 0;
        cont.appendChild(img);
      });
      this._sizePrerendered();
    },

    // Same fit-width / manual-zoom math renderAll() uses for canvases, applied
    // as CSS on the fixed-resolution <img> (no re-render — one resolution per
    // tier; zooming past native res will look soft, an accepted tradeoff).
    _sizePrerendered() {
      const cont = this.container();
      if (!cont) return;
      const avail = cont.clientWidth - 32;
      cont.querySelectorAll('.pdf-canvas').forEach((img) => {
        const nativeW = parseFloat(img.dataset.w) || avail;
        const w = this.fitWidth ? Math.min(nativeW, avail) : nativeW * this.zoom;
        img.style.width = Math.max(120, w) + 'px';
        img.style.height = 'auto';
      });
    },

    _watchPrerenderedResize() {
      const frame = document.getElementById('pdf-frame');
      if (!frame || !window.ResizeObserver) return;
      this._lastW = frame.clientWidth;
      this._ro = new ResizeObserver(() => {
        const w = frame.clientWidth;
        if (Math.abs(w - this._lastW) < 6) return;
        this._lastW = w;
        clearTimeout(this._roT);
        this._roT = setTimeout(() => { if (this.fitWidth) this._sizePrerendered(); }, 160);
      });
      this._ro.observe(frame);
    },
```

- [ ] **Step 5: Branch `zoomBy()` / `fitToWidth()` and gate `runSearch()`**

Replace `zoomBy` / `fitToWidth`:
```javascript
    async zoomBy(f) {
      this.fitWidth = false;
      this.zoom = Math.min(3, Math.max(0.4, this.zoom * f));
      if (this.prerendered) { this._sizePrerendered(); return; }
      await this.renderAll();
    },
    async fitToWidth() {
      this.fitWidth = true;
      if (this.prerendered) { this._sizePrerendered(); return; }
      await this.renderAll();
    },
```

At the top of `runSearch()`:
```javascript
    async runSearch() {
      if (this.searchDisabled) return;
      const q = this.pdfSearch.trim().toLowerCase();
      // ...unchanged...
```

- [ ] **Step 6: Manual sanity check in the browser**

The full behavioral verification is Task 6 (live script). For a quick local check now:
Run: `venv/Scripts/python.exe manage.py runserver 8021` (UPPERCASE `E:\` path per project note), open a PDF lesson, and in DevTools console run `Alpine.store('network').setManualOverride('low')` then reload. Expect the page area to fill with `<img class="pdf-canvas">` elements (check Elements panel), scrolling to update the page counter, and the search box to do nothing.
Reset: `Alpine.store('network').setManualOverride('auto')`.

- [ ] **Step 7: Commit**

```bash
git add static/js/lessons/player.js
git commit -m "feat(lessons): pdfReader() dual-mode — pre-rendered image pages on sd/low tiers

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

## Task 5: Template — search-disabled prompt

**Files:**
- Modify: `templates/lessons/_media_stage.html` — PDF toolbar block (~218–232)
- Modify: `templates/lessons/player.html` — add `.pdf-search-note` CSS near `.pdf-search` (~439–441)

**Interfaces:**
- Consumes: `pdfReader()` state `searchDisabled` (Task 4).
- Produces: no new JS; the existing `pdfSearch` input + match-nav buttons hide when `searchDisabled`, replaced by a static prompt.

- [ ] **Step 1: Gate the search controls and add the prompt**

In `templates/lessons/_media_stage.html`, replace the second `<div class="pdf-tools">` inner block that holds the search input and match nav. Add `!searchDisabled` to each control's visibility and add the prompt span (no `<template>` wrapper — keeps the flex layout of `.pdf-tools` intact):
```html
        <div class="pdf-tools">
          <input type="search" placeholder="Search PDF…" x-model="pdfSearch" x-show="!searchDisabled"
                 @keydown.enter="runSearch()" class="pdf-search" aria-label="Search within PDF">
          <span x-show="!searchDisabled && hits.length" class="pdf-meta">
            <span x-text="hitIdx + 1"></span>/<span x-text="hits.length"></span>
          </span>
          <button x-show="!searchDisabled && hits.length" @click="jumpHit(hitIdx - 1)" class="pdf-btn" aria-label="Previous match">↑</button>
          <button x-show="!searchDisabled && hits.length" @click="jumpHit(hitIdx + 1)" class="pdf-btn" aria-label="Next match">↓</button>
          <span x-show="searchDisabled" x-cloak class="pdf-search-note"
                title="This lesson is showing lower-resolution page images to save bandwidth; text search needs the full document.">
            Document search needs a faster connection.
          </span>
          <span class="pdf-sep"></span>
          <button @click="toggleReading()" class="pdf-btn" :class="reading ? 'on' : ''"
                  :title="reading ? 'Restore (Esc)' : 'Maximize to window'"
                  x-text="reading ? '❐ Restore' : '☐ Maximize'"></button>
          <button @click="pdfFullscreen()" class="pdf-btn" title="Fullscreen">⛶</button>
          <a :href="lesson.pdf_file" target="_blank" class="pdf-btn" style="text-decoration:none" title="Open in new tab">↗</a>
          <a :href="lesson.pdf_file" download class="pdf-btn pdf-dl" style="text-decoration:none">Download</a>
        </div>
```

- [ ] **Step 2: Add the CSS**

In `templates/lessons/player.html`, after the `.pdf-search:focus` rule (~441):
```css
.pdf-search-note { font-size:11px; color:var(--t-muted2); font-style:italic;
  padding:4px 6px; white-space:nowrap; }
```

- [ ] **Step 3: Restart the server and eyeball both modes**

Run: restart `runserver` (template edits need a restart per project note).
- Default network: search box present and functional on a PDF lesson.
- `Alpine.store('network').setManualOverride('low')` + reload: search box gone, italic prompt "Document search needs a faster connection." shown.
Reset the override afterward.

- [ ] **Step 4: Commit**

```bash
git add templates/lessons/_media_stage.html templates/lessons/player.html
git commit -m "feat(lessons): show a search-unavailable prompt on the PDF low-bandwidth path

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

## Task 6: Live verification — seed + `bandwidth_ladder_verify.py` checks

**Files:**
- Create: `<scratchpad>/seed_lesson_pdf.py` (not committed)
- Modify: `bandwidth_ladder_verify.py` — add `PDF_LESSON_ID` constant (~81) and 2 checks (~420, before `sync_ctx.close()`)

**Interfaces:**
- Consumes: the running dev server, demo student login, `Alpine.store('network').setManualOverride()`.
- Produces: 2 new numbered checks (20, 21). Total goes 19 → 21.

- [ ] **Step 1: Write the seed script**

Create `<scratchpad>/seed_lesson_pdf.py` — mirrors the slides seed (shares the demo video lesson's module so the demo student is enrolled):
```python
"""Seed one real PDF lesson for bandwidth_ladder_verify.py. Idempotent.
Run: venv/Scripts/python.exe manage.py shell < <scratchpad>/seed_lesson_pdf.py
Prints the lesson id to paste into bandwidth_ladder_verify.py::PDF_LESSON_ID.
"""
import uuid
from django.core.files import File
from django.conf import settings
from apps.lessons.models import Lesson
from apps.lessons.slides_service import convert_deck

SLUG = 'ladder-verify-pdf'
src = settings.BASE_DIR / 'media' / 'lesson_pdfs' / 'python_data_types.pdf'

# Reuse the module the demo video lesson lives in (student already enrolled).
anchor = Lesson.objects.get(id='bf4ceadf-9a3e-4937-a4c2-c24af19cc047')

lesson, created = Lesson.objects.get_or_create(
    slug=SLUG,
    defaults=dict(
        id=uuid.uuid4(), module=anchor.module, title='Ladder Verify PDF',
        content_type='pdf', order=99),
)
if not lesson.pdf_file:
    with open(src, 'rb') as fh:
        lesson.pdf_file.save('python_data_types.pdf', File(fh), save=True)

deck = convert_deck(lesson)
print('PDF_LESSON_ID =', repr(str(lesson.id)), '| deck status:', deck.status,
      '| pages:', deck.slide_count)
```

- [ ] **Step 2: Run the seed against the dev DB**

Run: `venv/Scripts/python.exe manage.py shell < <scratchpad>/seed_lesson_pdf.py`
Expected: prints `PDF_LESSON_ID = '<uuid>' | deck status: ready | pages: 2`. Copy the uuid.

- [ ] **Step 3: Add the constant + checks (test-first — they fail until steps 1–2 of Tasks 4–5 are deployed and the server restarted)**

In `bandwidth_ladder_verify.py`, after `SLIDES_LESSON_ID` (~81):
```python
# The PDF lesson seeded for Slice 2 (PDF sub-project) — shares the demo
# video lesson's module, so the demo student is already enrolled. Real
# pdf_file + a ready SlideDeck (manifest version 2, hd/sd/low page tiers).
PDF_LESSON_ID = '<paste-uuid-from-seed>'
```

Before `sync_ctx.close()` (~420), after the slides checks block:
```python
    # ══ 20-21: PDF page resolution tiers (Slice 2 — PDF) ══
    ppage = new_page(sync_ctx, [])
    login_page(ppage)
    ppage.evaluate("() => { try { Alpine.store('network').setManualOverride('low'); } catch (e) {} }")
    ppage.goto(BASE + f'/lessons/{PDF_LESSON_ID}/')
    ppage.wait_for_selector('#pdf-pages img.pdf-canvas', timeout=20000)
    ppage.wait_for_timeout(400)
    tag = ppage.evaluate(
        "document.querySelector('#pdf-pages img.pdf-canvas') ? 'img' : "
        "(document.querySelector('#pdf-pages canvas.pdf-canvas') ? 'canvas' : '')")
    img_src = ppage.evaluate(
        "document.querySelector('#pdf-pages img.pdf-canvas')?.getAttribute('src') || ''")
    check('20. Low-bandwidth override renders pre-rendered <img> PDF pages (not <canvas>)',
          tag == 'img' and ('/slide-' in img_src))
    note_shown = ppage.evaluate(
        "!!Array.from(document.querySelectorAll('.pdf-search-note')).find("
        "el => el.offsetParent !== null && /faster connection/i.test(el.textContent))")
    search_present = ppage.evaluate(
        "!!document.querySelector('.pdf-search') && document.querySelector('.pdf-search').offsetParent !== null")
    check('21. PDF search is disabled with the prompt on the low tier',
          note_shown and not search_present)
    ppage.evaluate("() => { try { Alpine.store('network').setManualOverride('auto'); } catch (e) {} }")
```

- [ ] **Step 4: Run the full live script**

Run (two terminals):
```
CELERY_TASK_ALWAYS_EAGER=1 venv/Scripts/python.exe manage.py runserver 8021
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe bandwidth_ladder_verify.py
```
Expected: `21/21 passed`, no `FAILED:` line. If 20 fails with `tag == 'canvas'`, the tier override isn't reaching `pdfReader()` before setup — confirm `_imageTier` resolution runs in `setupPdf()` before the branch. If 20 fails with empty `img_src`, the manifest poll didn't reach `ready` in 20s — check the seed printed `deck status: ready`.

- [ ] **Step 5: Commit**

```bash
git add bandwidth_ladder_verify.py
git commit -m "test(lessons): live-verify PDF page tiers render <img> on the low bandwidth path

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

## Task 7: Documentation — reframe `docs/adaptive_delivery.md` §11

**Files:**
- Modify: `docs/adaptive_delivery.md` — `## 11` section (starts ~421)

**Interfaces:** none (prose only).

- [ ] **Step 1: Rewrite the section heading + intro**

Change the heading `## 11. Slide-deck resolution tiers (Slice 2 — slides)` to `## 11. Paginated image-deck resolution tiers (Slice 2 — slides & PDF)` and update the opening paragraph so it describes both sources:

```markdown
## 11. Paginated image-deck resolution tiers (Slice 2 — slides & PDF)

`SlideDeck`'s pipeline (`apps/lessons/slides_service.py`) renders a
paginated set of per-page images at **all three tiers simultaneously**
into one `manifest.json` per deck — no per-tier `pending`/`processing`
state, no Celery task (conversion runs on a background thread). It serves
two source formats through the same code:

- **`.pptx` source** (`Lesson.slides_file`): LibreOffice converts the deck
  to PDF, then PyMuPDF rasterises each page, then python-pptx extracts
  per-slide text + speaker notes.
- **`.pdf` source** (`Lesson.pdf_file`, `content_type == 'pdf'`): the
  source is already a PDF, so the LibreOffice and python-pptx steps are
  skipped entirely — PyMuPDF rasterises the pages directly and every
  slide's `text`/`notes` are `''`. A PDF-source deck converts *faster*
  than a PPTX-source deck, not slower.

The client picks which already-rendered URL to fetch with no server
round-trip per tier choice.
```

- [ ] **Step 2: Add the client dual-mode + ceiling paragraphs**

After the tier table and the JPEG-rationale paragraph, before the `manifest.json version` paragraph, insert:
```markdown
**PDF client behaviour is dual-mode** (`pdfReader()` in
`static/js/lessons/player.js`), because PDF reading is a continuous-scroll
document experience users rely on:

- `hd` tier → today's live PDF.js against the original file, unchanged:
  full text search, selection, accessibility.
- `sd`/`low` tier → pre-rendered per-page `<img>` elements in the *same*
  scrollable container (continuous scroll preserved), sized from the
  manifest's per-page `dims`. In-document search is unavailable on this
  path and the search box is replaced by the prompt "Document search
  needs a faster connection." — there is no in-reader tier selector to
  offer a "switch to HD" action, and per-page searchable-text extraction
  into the manifest is a deliberate future enhancement, not built here.

**Page ceiling.** `slides_service.MAX_PDF_DECK_PAGES` (currently `60`)
bounds PDF rasterisation. A PDF over the ceiling is never rendered:
`convert_deck()` sets the deck `failed` with the stable error code
`pdf_too_large`, and the client responds by loading the `hd` live PDF.js
reader (range-request lazy page loading — search intact) instead of the
plain-embed iframe. Operationally, note that the first open of any PDF
lesson now spawns a background rasterisation and leaves a per-lesson
image deck on disk under `deck_render_dir()` — bounded per lesson by the
ceiling, but new footprint across a PDF-heavy corpus.
```

- [ ] **Step 3: Update the `version` paragraph's endpoint reference**

In the final paragraph, change "the `slides/` API action" phrasing so it reads "the `slides/` API action (which serves both `.pptx`- and `.pdf`-source decks)". No other change.

- [ ] **Step 4: Commit**

```bash
git add docs/adaptive_delivery.md
git commit -m "docs: reframe adaptive-delivery section 11 to cover PDF-source image decks

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>"
```

---

## Self-Review

**1. Spec coverage:**

| Spec section | Task(s) |
|---|---|
| §1 goal — reuse `SlideDeck`/`slides_service.py`, no parallel system | Tasks 1, 3 (no new model/service/endpoint) |
| §2 audit — `Lesson` import, `convert_deck` source hardcode, `views.slides()` hardcode, `SlideDeck` unchanged | Tasks 1, 3 |
| §3 server `convert_deck()` source-aware + `is_pdf_source`/`source_field` + notes_meta stays `[]` | Task 1 |
| §3 `MAX_PDF_DECK_PAGES = 60` ceiling + `pdf_too_large` deliberate branch | Tasks 1 (branch), 2 (tests) |
| §4 `views.slides()` source-aware + `slides_file` key kept + `error` passthrough | Task 3 |
| §5 client dual-mode, tier resolved once, `_setupLivePdfJs()` = former body, `_setupPrerendered()` renders `<img>` into `#pdf-pages` reusing `.pdf-canvas` | Task 4 |
| §5 `status:'failed'` + `error==='pdf_too_large'` → live PDF.js; other → iframe | Task 4 Step 3 |
| §5 `zoomBy()`/`fitToWidth()` re-apply CSS on prerendered path | Task 4 Step 5 |
| §5 search disabled with "Document search needs a faster connection." prompt | Tasks 4 (gate `runSearch`), 5 (UI) |
| §6 deferred items (text extraction, quality toggle, higher ceiling) | Documented in Task 7; no code |
| §7 fixtures mirror `lesson_with_pptx`; manifest shape, portrait aspect, `low` is `.jpg` & smaller, `_pptx_to_pdf` not called, no `@requires_soffice`, over-ceiling test via monkeypatched constant, endpoint `no source`/ready/`pdf_too_large` passthrough | Tasks 1, 2, 3 |
| §7 extend `bandwidth_ladder_verify.py` | Task 6 |
| §8 docs `## 11` reframe incl. ceiling + footprint note | Task 7 |

No gaps.

**2. Placeholder scan:** `<paste-uuid-from-seed>` in Task 6 Step 3 is a real value produced by Task 6 Step 2 and explicitly instructed — not a plan placeholder. `<scratchpad>` is the session scratchpad path. No TBD/TODO, no "add error handling", every code step has real code.

**3. Type consistency:**
- `is_pdf_source` / `source_field` — same names in Task 1 (service) and Task 3 (view). ✓
- `deck.error == 'pdf_too_large'` — set in Task 1 Step 3, asserted in Tasks 2 & 3, read as `d.error === 'pdf_too_large'` in Task 4 Step 3, matched in Task 6 & Task 7. ✓
- `_imageTier` — set in Task 4 Step 2, read in Task 4 Steps 3–4; floor logic matches `slidesReader()` verbatim. ✓
- `prerendered` / `searchDisabled` — declared in Task 4 Step 1, set in Task 4 Steps 2–3, read in Task 4 Step 5 (`zoomBy`/`fitToWidth`/`runSearch`) and Task 5 template (`x-if="!searchDisabled"` / `x-show="searchDisabled"`). ✓
- `.pdf-canvas` class + `#pdf-pages` container + `#pdf-frame` / `#pdf-scroll` ids — reused exactly as `watchScroll()` (`querySelectorAll('.pdf-canvas')`), `goPage()` (`#pdf-page-<n>`), and `watchResize()` already reference them. ✓
- Manifest keys `images` / `dims` / `count` / `slides` / `index` — consumed in Task 4 Step 4 exactly as `slides_service.py` writes them and `slidesReader()` reads them. ✓
- `convert_deck(lesson, *, force=False)` — signature unchanged across all tasks. ✓

Consistent.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-28-bandwidth-adaptive-delivery-slice2-pdf.md`. Two execution options:

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints.

Which approach?
