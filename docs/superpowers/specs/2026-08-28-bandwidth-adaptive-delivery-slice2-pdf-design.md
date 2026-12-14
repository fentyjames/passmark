# Bandwidth-Adaptive Delivery — Slice 2: PDF Resolution Tiers (Design)

> **Status:** Approved for planning.
> Scope: the third of Slice 2's independent sub-projects (audio shipped
> 2026-08-27, slides shipped 2026-08-27/28). This sub-project extends
> the just-shipped slide-deck rendering pipeline to `content_type == 'pdf'`
> lessons (`Lesson.pdf_file`) rather than building anything new — see §1
> for why this is a generalization, not a parallel system. The
> reconnect-upgrade prompt, pre-download dialog, throttle matrix, and
> analytics roadmap items remain untouched here.
>
> Builds on: Slice 1 (`docs/superpowers/specs/2026-08-24-bandwidth-adaptive-delivery-slice1-design.md`),
> the audio sub-project (`docs/superpowers/specs/2026-08-27-bandwidth-adaptive-delivery-slice2-audio-design.md`),
> and directly extends the slides sub-project
> (`docs/superpowers/specs/2026-08-27-bandwidth-adaptive-delivery-slice2-slides-design.md`,
> implementation: `apps/lessons/slides_service.py`, `SlideDeck` model,
> `views.py::slides()`, `static/js/lessons/player.js`'s `slidesReader()`).

---

## 1. Goal

Give `content_type == 'pdf'` lessons the same bandwidth-adaptive tiering
slide decks just got — **without a parallel implementation**. Today, PDF
lessons are rendered entirely client-side: the browser downloads the
*full, original* PDF file via `pdfjsLib.getDocument(url)` regardless of
network condition, then renders pages to `<canvas>` locally
(`static/js/lessons/player.js::pdfReader()`). A PDF's size is baked into
one static file — there is no way to fetch "just the low-res version of
page 3" from it — so a genuine bandwidth win requires producing real,
smaller alternative representations, exactly the problem the slides
sub-project already solved for `.pptx` sources.

**Why this reuses `SlideDeck`/`slides_service.py` instead of a new
system:** a slide deck's manifest is already "a paginated set of
per-page images at hd/sd/low resolution/format tiers + metadata." A PDF
source needs exactly that same shape — the *only* structural difference
is that a `.pptx` source needs a LibreOffice conversion step before
PyMuPDF can render it, while a `.pdf` source is already in PyMuPDF's
native input format and skips that step entirely (a PDF-source deck
converts *faster* than a PPTX-source deck, not slower). Building a
second model/service/pipeline for this would duplicate the tiering
logic, the version-based migration mechanism, the crash-safe
staging/swap sequencing, and the atomic-claim fix — all of which the
slides sub-project's final review just hardened at real cost. This
generalizes, it doesn't parallel-build.

**Why the client can't just reuse `slidesReader()` as-is:** PDF reading
is a continuous-scroll *document* experience users already rely on
(`watchScroll()`, `goPage()`, in-document text search via
`buildTextIndex()`/PDF.js's `getTextContent()`); slides are a
discrete-page *presentation* experience (`go()`/`prev()`/`next()`, no
search). Confirmed with the user: **the continuous-scroll reading feel
must be preserved at every tier** — `hd` keeps today's exact behavior
(live PDF.js against the original file, full search/select/accessibility
unchanged), while `sd`/`low` swap in pre-rendered per-page images inside
the *same* scrollable container rather than switching to a slide-by-slide
paradigm. This is a real, if bounded, `pdfReader()` code change — not a
one-line gate widen the way slides' Task 6 was for the quality-selector.

## 2. Current state (audit)

- `Lesson.TYPE_PDF = 'pdf'` (`apps/lessons/models.py:20`), `pdf_file`
  field (`models.py:59`, `upload_to='lesson_pdfs/'`).
- `static/js/lessons/player.js::pdfReader()` (search `PDF.js reader`,
  currently around line 1867): `setupPdf()` sets `this.url = L.pdf_file`
  and calls `pdfjsLib.getDocument(this.url).promise` directly — the
  *entire* PDF is fetched by the browser before any page renders (PDF.js
  does support HTTP range-request-based lazy loading when the server
  advertises `Accept-Ranges`, which reduces *time-to-first-page* but not
  total bytes transferred for a lesson a student actually reads through
  — irrelevant to this sub-project's goal either way, since this audit
  doesn't change or depend on range-request behavior). `renderAll()`
  renders every page to a `<canvas>` at a `scale` computed from container
  width (`fitWidth`) or manual zoom. `watchScroll()` tracks which page is
  in view via `getBoundingClientRect()`. `buildTextIndex()`/`runSearch()`/
  `jumpHit()` depend entirely on live `_pdfDoc.getPage(p).getTextContent()`
  — there is no server-side text extraction for PDFs today (unlike
  slides' `_extract_text_and_notes()`, which only works on `.pptx` source
  via `python-pptx`, not PDF).
- `apps/lessons/slides_service.py` (current, post slides sub-project's
  final-review fixes — see the module for full detail, only the parts
  this sub-project changes are summarized here):
  - `SLIDE_TIER_SPECS` (hd 150dpi/1600px/png, sd 100dpi/1000px/png, low
    60dpi/600px/jpg q70) — reused verbatim, no new tier design needed.
  - `convert_deck(lesson, *, force=False)` currently hardcodes
    `lesson.slides_file` as the source and unconditionally calls
    `_pptx_to_pdf(src_path, tmp)` before `_render_pdf_to_images()`. Both
    need to become source-format-aware (§4).
  - `_render_pdf_to_images(pdf_path, out_dir)` already takes a **PDF
    path** as input — it has no PPTX-specific logic at all, meaning a
    `.pdf` source's `convert_deck()` call can skip straight to this
    function with `lesson.pdf_file.path` as `pdf_path`, no
    `_pptx_to_pdf()` call needed.
  - `_extract_text_and_notes(pptx_path)` uses `python-pptx` — genuinely
    PPTX-specific, no PDF equivalent exists or is being built here (§6).
  - The crash-safe staging/swap sequencing, `MANIFEST_VERSION`/
    `_manifest_is_current()` migration check, and `SlideDeck` model
    (`status`/`slide_count`/`aspect_ratio`/`source_hash`/`error`) are all
    already fully source-format-agnostic — nothing about them assumes
    PPTX. Reused with zero changes.
- `apps/lessons/views.py::slides()` currently hardcodes
  `if not lesson.slides_file` and, in the `STATUS_FAILED` branch, returns
  `lesson.slides_file.url` — both need to become source-field-aware
  (§5). The endpoint path/action name (`/api/v1/lessons/{id}/slides/`,
  Python method name `slides()`) stays unchanged — renaming it is
  unnecessary API churn for an internal naming detail; nothing about the
  URL or method name is user-visible as "PPTX-only."
- `SlideDeck` is a `OneToOneField(Lesson)` — a lesson is already
  exactly one `content_type`, so a PDF-source lesson getting its own
  `SlideDeck` row (exactly like a slides-source lesson does today)
  requires no model change at all.
- `apps/presentations/export/pptx_export.py` (confirmed during the
  slides sub-project's design and again during its final review) only
  imports the PPTX-specific `_pptx_to_pdf()` helper — this sub-project
  does not touch that function's signature or behavior, so that consumer
  is unaffected.

## 3. Server: `convert_deck()` and `_pptx_to_pdf` become source-aware

```python
def convert_deck(lesson, *, force: bool = False) -> SlideDeck:
    """Render lesson.slides_file (.pptx) or lesson.pdf_file (.pdf) to an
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
    ...  # src_hash / mpath / idempotency check unchanged, just src_path's origin changed
    ...
    try:
        if is_pdf_source:
            pdf_path = src_path            # already a PDF — no LibreOffice step
            import fitz
            with fitz.open(pdf_path) as _probe:
                n_pages = _probe.page_count
            if n_pages > MAX_PDF_DECK_PAGES:
                # A textbook-length PDF rasterised to 3 tiers/page is a
                # prohibitive CPU + disk cost on the edge node, and a
                # low-res JPEG deck of 200+ pages is not reliably smaller
                # than the original file anyway. Bail with a stable code
                # the client keys on to fall back to hd live-PDF.js
                # (range-request lazy page loading), NOT the iframe.
                deck.status = SlideDeck.STATUS_FAILED
                deck.error = 'pdf_too_large'
                deck.save(update_fields=['status', 'error', 'updated_at'])
                shutil.rmtree(staging_dir, ignore_errors=True)
                return deck
            slides_meta, aspect = _render_pdf_to_images(pdf_path, staging_dir)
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
        # is_pdf_source: notes_meta stays [] — every slide's extra defaults to {}
        # via the existing `extra = notes_meta[...] if ... else {}` guard, so
        # 'text'/'notes' land as '' for every PDF-source slide. No new code
        # path needed here — the existing fallback already does the right
        # thing once notes_meta is empty.
        ...  # manifest assembly / staging-swap / deck.save() all unchanged
```

`Lesson` needs importing into `slides_service.py` for the
`Lesson.TYPE_PDF` comparison — check the current top of the file; it
currently imports only `SlideDeck` from `.models`. Add `Lesson` to that
import line (`from .models import Lesson, SlideDeck`) — no circular
import risk, `models.py` doesn't import `slides_service.py`.

**Page-count ceiling.** Add a module constant
`MAX_PDF_DECK_PAGES = 60` near `SLIDE_TIER_SPECS`. Slide decks are
naturally bounded (~10–50 slides) so the slides sub-project needed no
guard; a PDF lesson is not bounded — chapter scans and workbooks run to
hundreds of pages, and `_render_pdf_to_images` does 3 tier encodes + 1
thumb per page inside the conversion thread the endpoint spawns on the
*first open of any PDF lesson*. On the low-power edge node that is the
deployment target, that is the difference between a bounded and an
unbounded per-lesson cost. Above the ceiling `convert_deck()` sets
`deck.status = STATUS_FAILED` with the stable code `deck.error =
'pdf_too_large'` (not a free-text message) and returns without
rendering. This is a deliberate, explicit branch — not routed through
the generic `except Exception` handler — so the client can tell "too
big, use the live reader" apart from "conversion genuinely broke, use
the iframe" (§5). `60` is a starting value; it can move to a Django
setting later without a schema change if real corpora need it.

`_file_hash()`, `deck_render_dir()`, `manifest_path()`,
`_media_url()`, `MANIFEST_VERSION`, `_manifest_is_current()`, the
staging-directory crash-safe swap sequence, and the outer
`try/except Exception` failure handling are **all reused completely
unchanged** — none of them reference `slides_file`/`.pptx` by name, they
operate on `lesson`/paths/dicts generically already.

## 4. Server: `views.py::slides()` becomes source-aware

```python
    def slides(self, request, pk=None):
        """Return the rendered page-deck manifest (PPTX slides or PDF
        pages); lazily kick off conversion."""
        ...
        lesson = self.get_object()
        source_field = (lesson.pdf_file if lesson.content_type == Lesson.TYPE_PDF
                        else lesson.slides_file)
        if not source_field:
            return Response({'status': 'failed', 'detail': 'No source uploaded.'})

        deck, _ = SlideDeck.objects.get_or_create(lesson=lesson)

        if deck.status == SlideDeck.STATUS_READY and _manifest_is_current(manifest_path(lesson)):
            ...  # unchanged
        if deck.status == SlideDeck.STATUS_FAILED:
            return Response({
                'status': 'failed', 'error': deck.error,
                'slides_file': source_field.url,   # was lesson.slides_file.url
            })
        ...  # PROCESSING-claim / thread-spawn logic unchanged (already generic)
```

The `STATUS_FAILED` response's `slides_file` JSON key name is
deliberately left unchanged even for a PDF-source lesson (still literally
the string `"slides_file"`) — the client's existing fallback handling
(§6) reads this key already; renaming it would require a matching client
change for zero behavioral benefit. This mirrors the same "don't rename
things that don't need renaming" call made for the action name and URL
path in §2.

## 5. Client: `pdfReader()` — dual-mode, tier resolved once at setup

Mirrors `slidesReader()`'s tier-resolution pattern exactly (same
`AlNetwork.effectiveTier()` read, same `'audio'`/`'text'` → `'low'`
floor, same "resolved once at setup, not reactive mid-session" scope
cut — for the identical reason slides accepted it: a PDF a student is
reading is not a stream they're mid-buffering).

```javascript
async setupPdf() {
  const L = window.__lesson || {};
  this.url = L.pdf_file;
  if (!this.url) { this.loadingPdf = false; return; }

  const netTier = window.AlNetwork ? window.AlNetwork.effectiveTier() : 'sd';
  this._imageTier = (netTier === 'audio' || netTier === 'text') ? 'low' : netTier;

  if (this._imageTier === 'hd') {
    await this._setupLivePdfJs();       // exactly today's existing body, unchanged
  } else {
    await this._setupPrerendered();     // new: poll the manifest, render <img>s
  }
},
```

**`hd` path (`_setupLivePdfJs()`):** the *entire current body* of
`setupPdf()` (search "PDF.js reader" in `player.js` for the exact current
code — `loadPdfJs()`, `pdfjsLib.getDocument()`, `renderAll()` rendering
`<canvas>` elements, `watchScroll()`, `watchResize()`, the swap-cleanup
listener) moves into this method unchanged. `buildTextIndex()`/
`runSearch()`/`jumpHit()` continue to work exactly as today, since
`_pdfDoc` is populated exactly as today.

**`sd`/`low` path (`_setupPrerendered()`, new):**
- Poll `/api/v1/lessons/{id}/slides/` (the same generalized endpoint §4
  produces) using the *same* poll-with-backoff pattern
  `slidesReader()::_poll()` already implements (`_pollDelay`/
  `_pollTries`, `status: 'processing'` → keep polling,
  `status: 'ready'`/`slides`+`count` present → proceed,
  `status: 'failed'` with `error === 'pdf_too_large'` → call
  `_setupLivePdfJs()` instead (the PDF is over the server's
  `MAX_PDF_DECK_PAGES` ceiling — §3 — so there is no image deck; the
  live PDF.js reader with range-request lazy page loading is the honest
  degrade, and its full search stays available),
  `status: 'failed'` with any other/empty `error` → fall back to
  today's `iframe`/direct-download path, mirroring `pdfReader()`'s own
  existing `this.failed = true` branch for a PDF.js load failure).
- Once ready: for each manifest slide entry, render an `<img>` (not
  `<canvas>`) into the `#pdf-pages` container, `src` set to
  `s.images[this._imageTier] || s.images.sd || s.images.hd`
  (identical fallback-chain shape to `slidesReader()::curSlide`), sized
  via `s.dims[this._imageTier]` and the *same* `fitWidth`/container-width
  scale computation `renderAll()` already uses for canvases — just
  applied as CSS width/height on an `<img>` instead of canvas
  width/height + a PDF.js render call. Reuse the existing `.pdf-canvas`
  CSS class name on these `<img>` elements (or a near-identical new class
  with the same sizing rules) so `watchScroll()`'s existing
  `querySelectorAll('.pdf-canvas')`/`getBoundingClientRect()` logic and
  `goPage()`'s `scrollIntoView()` call keep working against them with no
  further changes — this is what preserves the continuous-scroll feel
  the design's whole point is to keep.
- `zoomBy()`/`fitToWidth()`: on this path, re-applies CSS
  width/height against the SAME pre-rendered images (no new PyMuPDF
  render call, since only one resolution exists per tier) rather than
  re-rendering via PDF.js. Zooming in significantly beyond the tier's
  native resolution will look pixelated — an accepted, honest tradeoff
  of using a fixed-resolution image at a bandwidth-constrained tier, not
  a bug to hide.
- **Search is unavailable on this path** (`buildTextIndex()` needs live
  PDF.js). The search UI (existing `pdfSearch` input) is not removed,
  but on this path it's disabled with a visible, non-promising prompt —
  **"Document search needs a faster connection."** — rather than
  silently returning zero hits. The earlier draft's "Switch to HD to
  search" wording was dropped: the PDF reader has no in-reader tier
  selector (verified — the `vc-quality` menu in `_media_stage.html` is
  `x-show`n for `video`/`audio` only, and `slidesReader()` shipped with
  no selector either), so promising a "switch" the user can't find is
  worse than stating the constraint. The tier re-resolves on its own
  when `AlNetwork.effectiveTier()` improves on a later session (Slice
  1's reconnect-upgrade behaviour, untouched here). Adding a real
  per-reader quality toggle is listed as a deferred item in §6.
  Confirmed with the user: extracting real per-page searchable text into
  the manifest (independent of the image tiers, via PyMuPDF's own text
  extraction) is a genuine future nice-to-have, explicitly out of scope
  here to keep this sub-project's surface area matched to what the
  audio/slides sub-projects shipped with (§8).

No template change needed beyond what already exists: the `#pdf-pages`
container and `.pdf-canvas` styling are reused; only the JS decides
whether to fill it with `<canvas>` (rendered via PDF.js) or `<img>`
(pre-rendered URLs) elements.

## 6. Deliberately not handled here (YAGNI, not oversight)

- **Server-side searchable-text extraction for the `sd`/`low` path.**
  Confirmed with the user (§5) — a real future enhancement, not this
  slice's job. The `hd` tier's search stays fully functional today.
- **A dedicated PDF-specific "no source available" empty state.** The
  existing `pdfReader()` empty/failed states (search "PDF not yet
  uploaded"-style messaging in `_media_stage.html`) are reused unchanged.
- **A per-reader quality/tier selector on the PDF (or slides) toolbar.**
  Today the only manual tier override lives on the video/audio controls
  (`switchTier()` → `AlNetwork.setManualOverride()`); document readers
  resolve tier once at setup and rely on auto re-resolution next
  session. Giving the PDF reader its own toggle so a student can force
  `hd` to regain search is reasonable, but it's parity work that should
  land for slides at the same time and is out of scope for matching this
  sub-project to what audio/slides shipped with.
- **A page ceiling higher than `MAX_PDF_DECK_PAGES = 60`, or making it a
  deployment setting.** The constant is deliberately a hardcoded module
  value for now; promoting it to `settings` is a trivial, no-schema
  follow-up if a real corpus needs it (§3).
- **Changing the `/slides/` endpoint's name, URL, or the `SlideDeck`
  model's field/table names to be source-format-neutral.** A cosmetic
  rename with real client-routing risk for zero functional benefit —
  matches the same call made for the audio sub-project's decision not to
  rename `generate_video_variants_task` despite it dispatching audio rows
  too.
- **Ghostscript, or any PDF-image-downsampling approach that preserves
  the original vector/text layer.** Explicitly decided against during
  brainstorming (image-deck rasterization was the chosen approach) — see
  this doc's header for the alternatives considered and why they were
  not chosen.

## 7. Testing plan

`tests/test_slides.py` (the file's name stays as-is — it already tests
the shared `slides_service.py`/`SlideDeck`/`slides()` pipeline, adding
PDF-source coverage to it is the same kind of extension slides itself
was to `ContentVariant`'s existing test conventions) gains, mirroring the
file's existing `slides_lesson`/`lesson_with_pptx`/`requires_soffice`
fixture shapes exactly:

- A `pdf_lesson`/`lesson_with_pdf`-style fixture pair using a real
  sample PDF already in the repo: `media/lesson_pdfs/python_data_types.pdf`
  (4158 bytes, 2 pages, A4 **portrait** — page rect 595×842pt, aspect
  ≈ 0.71; confirmed valid via `fitz.open()` during this spec's own
  writing — mirrors exactly how `SAMPLE_VIDEO`/`SAMPLE_AUDIO`/
  `SAMPLE_PPTX` each point at a specific real, pre-verified asset rather
  than an implementation-time "find something" instruction).
- **None of the PDF-source `convert_deck()` tests carry
  `@requires_soffice`** — a PDF source never invokes LibreOffice, so
  these run in plain CI where the PPTX tests are skipped. Worth an
  explicit note in the plan; it's a genuine coverage gain, not just a
  speed one.
- `convert_deck()` on a PDF-source lesson: produces the same
  `images`/`dims`-shaped manifest, `hd`/`sd`/`low` all present, `low` is
  a `.jpg` and genuinely smaller than `hd` — same assertions the
  slides sub-project's own tests already make, applied to a PDF source
  instead of a PPTX source, proving the generalization actually works
  for both source types, not just PPTX. Additionally assert the
  manifest `aspect` is `< 1` (portrait) — distinct from a PPTX deck's
  ~1.78 — and that the client-consumed per-page `dims[tier]` values are
  what drive `<img>` sizing (§5), so a portrait or mixed-orientation PDF
  cannot be mis-sized by the single top-level `aspect`.
- `convert_deck()` on a PDF-source lesson does **not** invoke
  `_pptx_to_pdf()` — a monkeypatch-based assertion (`monkeypatch.setattr`
  on `_pptx_to_pdf` to a function that raises if called) proving the
  LibreOffice step is genuinely skipped, not just faster in practice.
- `convert_deck()` on a PDF over `MAX_PDF_DECK_PAGES`: sets
  `deck.status == STATUS_FAILED` and `deck.error == 'pdf_too_large'`,
  writes no image files, and leaves any previously-working deck
  untouched (same crash-safe guarantee the staging swap gives). Drive
  it by monkeypatching `MAX_PDF_DECK_PAGES` down to `1` against the
  2-page sample rather than committing a giant fixture PDF.
- `views.py::slides()` surfaces `error: 'pdf_too_large'` in its
  `STATUS_FAILED` response body (it already passes `deck.error`
  through) so the client's §5 branch has the value it keys on.
- `convert_deck()` on a PDF-source lesson: every slide's `text`/`notes`
  are empty strings (proving §3's "notes_meta stays []" claim is real,
  not just described).
- `views.py::slides()` on a PDF-source lesson: `no source uploaded`
  when `pdf_file` is empty (not checking `slides_file`, which stays
  empty for a PDF-content-type lesson); ready-manifest response shape
  matches a PPTX-source lesson's shape (same keys, same `images`/`dims`
  structure).
- No new live-verification-script section is designed here — extending
  `bandwidth_ladder_verify.py` (mirroring exactly how the audio and
  slides sub-projects each added their own lesson/checks to that same
  script) is an implementation-plan task to schedule, not a design
  decision, matching both prior sub-projects' specs.

## 8. Documentation

`docs/adaptive_delivery.md`'s `## 11` section (added by the slides
sub-project) gets renamed/reframed to cover both `.pptx` and `.pdf`
sources under the same "paginated image-deck" architecture description,
noting: (a) a PDF source skips the LibreOffice conversion step entirely;
(b) the client's dual-mode behavior (`hd` = live PDF.js, unchanged;
`sd`/`low` = pre-rendered images, search disabled with an explicit
in-UI prompt); (c) the deliberately-deferred searchable-text-extraction
item from §6, so a future reader understands it's a known, intentional
gap and not an oversight; (d) the `MAX_PDF_DECK_PAGES` ceiling and its
`pdf_too_large` → live-PDF.js degrade, so operators know large PDFs are
intentionally not rasterised; (e) a one-line operational note that,
exactly as with slides, the first open of any PDF lesson now spawns a
background rasterisation and leaves a per-lesson image deck on disk
under `deck_render_dir()` — bounded per lesson by the page ceiling, but
new footprint across a PDF-heavy corpus.

## Self-review

**Placeholder scan:** no TBD/TODO. §7's test fixture asset
(`media/lesson_pdfs/python_data_types.pdf`) is a specific, real,
pre-verified file, not a "find something" instruction.

**Consistency:** `Lesson.TYPE_PDF`/`is_pdf_source`/`source_field`
naming is used identically across §3 (server render) and §4 (server
API) — no drift. `_imageTier`'s floor logic (`'audio'`/`'text'` → `'low'`)
is copied verbatim from the already-shipped, already-fixed slides
sub-project logic (`static/js/lessons/player.js::slidesReader()`), not
reinvented. The `images`/`dims`/`thumb`/`version` manifest shape is
identical to what slides already produces — no new manifest schema
introduced, this sub-project is additive-only to the existing one.

**Scope:** confirmed with the user across all three brainstorming
questions (tiering-strategy fork resolved in the audio sub-project;
reuse-vs-parallel-system fork and continuous-scroll-vs-paginated-UX fork
both resolved here). Deferred items (§6): PDF
text-extraction-for-search-on-lower-tiers, a per-reader quality/tier
selector, and raising/config-promoting `MAX_PDF_DECK_PAGES` — each kept
out to keep this sub-project's surface area matched to what audio/slides
shipped with, not accumulating scope across sub-projects.

**Review-pass adjustments (2026-08-28):** two additions after a
codebase-grounded review of the first draft. (1) `MAX_PDF_DECK_PAGES =
60` ceiling — PDFs are unbounded input in a way `.pptx` decks are not,
and the endpoint spawns rasterisation on first open; over the ceiling
`convert_deck()` fails fast with the stable `pdf_too_large` code and the
client degrades to live PDF.js (search intact) rather than the iframe
(§3, §5, §7). (2) The `sd`/`low` search-disabled prompt was reworded
from "Switch to HD to search" to "Document search needs a faster
connection" — verified there is no in-reader tier selector on the PDF
(or slides) reader to switch with, so the original wording promised a
control that doesn't exist; a real toggle is deferred in §6.
