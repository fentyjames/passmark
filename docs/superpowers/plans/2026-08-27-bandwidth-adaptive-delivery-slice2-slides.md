# Bandwidth-Adaptive Delivery — Slice 2: Slide-Deck Resolution Tiers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Render every slide-deck lesson's pages at three resolution/format tiers (hd/sd/low) in the same conversion pass, and have the slides viewer automatically pick the tier matching the visitor's detected network quality — extending bandwidth-adaptive delivery to slide decks, the one major content type Slice 1 and the audio sub-project haven't touched.

**Architecture:** No new model, no new Celery task, no new API endpoint. `SlideDeck`'s existing manifest-based pipeline (`slides_service.py::convert_deck()`) gets extended to render each page 3× instead of once, and `manifest.json` gains per-slide `images`/`dims` maps (keyed `hd`/`sd`/`low`) in place of the single `image`/`w`/`h` keys. The client (`slidesReader()` in `player.js`) resolves which tier to request once at setup time from the existing `window.AlNetwork.effectiveTier()`, no new client-side infrastructure.

**Tech Stack:** Django 5 / DRF / PyMuPDF / LibreOffice / Alpine.js. Same stack as Slice 1/2-audio, no additions.

**Spec:** `docs/superpowers/specs/2026-08-27-bandwidth-adaptive-delivery-slice2-slides-design.md`

## Global Constraints

- No new Python or JS dependencies.
- Direct-to-`main` commits, no worktree/branch — this repo's established convention for this whole feature area.
- Restart the dev server after any template edit (none in this plan) or static-asset edit (`static/js/lessons/player.js` — bump its `?v=` cache-buster at every include site, per this repo's established convention).
- No migration needed — this plan touches no Django model fields (`SlideDeck` is unchanged; only the manifest file's JSON shape and the rendered image files change).
- Tests append to `tests/test_slides.py` via Edit; the two existing tests that read the *old* manifest shape (`test_convert_deck_produces_images_and_manifest`) are explicitly rewritten in Task 2 to match the new shape — this is a deliberate, planned exception to "never touch existing tests without justification," not a silent deviation, since the manifest shape itself is what this plan changes.
- `requires_soffice` (LibreOffice) gates every test that actually renders — matches this file's existing convention exactly.

---

### Task 1: Multi-tier page rendering in `_render_pdf_to_images()`

**Files:**
- Modify: `apps/lessons/slides_service.py:66-98`
- Test: `tests/test_slides.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `SLIDE_TIER_SPECS` dict (module-level constant) and a changed
  `_render_pdf_to_images(pdf_path, out_dir)` return shape — was
  `(slides, aspect)` where each `slides[i]` had
  `{index, image_name, thumb_name, w, h}`; now each `slides[i]` has
  `{index, images: {hd: name, sd: name, low: name}, dims: {hd: {w,h}, sd: {...}, low: {...}}, thumb_name}`.
  `aspect` is unchanged (computed once per page from the PDF rect, tier-independent).
  Consumed by Task 2's `convert_deck()` changes — no other caller of
  `_render_pdf_to_images()` exists in the codebase (confirmed via grep
  during design: only `convert_deck()` calls it).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_slides.py`, immediately after `test_convert_deck_is_idempotent` (currently ending around line 106, right before the `# Task 3: stale-on-change signal` comment block):

```python
# ---------------------------------------------------------------------------
# Slice 2 (slides): multi-tier rendering
# ---------------------------------------------------------------------------

@requires_soffice
def test_render_pdf_to_images_produces_three_tiers_per_page(lesson_with_pptx):
    from apps.lessons.slides_service import _pptx_to_pdf, _render_pdf_to_images
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
        pdf_path = _pptx_to_pdf(lesson_with_pptx.slides_file.path, tmp)
        slides_meta, aspect = _render_pdf_to_images(pdf_path, out)
    assert len(slides_meta) >= 1
    first = slides_meta[0]
    assert set(first['images'].keys()) == {'hd', 'sd', 'low'}
    assert set(first['dims'].keys()) == {'hd', 'sd', 'low'}
    assert first['images']['hd'].endswith('.png')
    assert first['images']['sd'].endswith('.png')
    assert first['images']['low'].endswith('.jpg')
    assert first['dims']['hd']['w'] > first['dims']['sd']['w'] > first['dims']['low']['w']


@requires_soffice
def test_render_pdf_to_images_low_tier_file_is_smaller_than_hd(lesson_with_pptx):
    from apps.lessons.slides_service import _pptx_to_pdf, _render_pdf_to_images
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
        pdf_path = _pptx_to_pdf(lesson_with_pptx.slides_file.path, tmp)
        slides_meta, aspect = _render_pdf_to_images(pdf_path, out)
        first = slides_meta[0]
        hd_size = os.path.getsize(os.path.join(out, first['images']['hd']))
        low_size = os.path.getsize(os.path.join(out, first['images']['low']))
    assert low_size < hd_size, 'low tier should be genuinely smaller, not just lower-resolution'
```

Add `import tempfile` to the top of `tests/test_slides.py` if not already
present (check the existing import block first — `os`/`shutil`/`pytest`
are already there; `tempfile` is not, per the current file read during
design).

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -v -k "render_pdf_to_images"`
Expected: both FAIL — `slides_meta[0]` still has the old flat
`{index, image_name, thumb_name, w, h}` shape, so `first['images']`
raises `KeyError`.

- [ ] **Step 3: Rewrite `_render_pdf_to_images()` in `apps/lessons/slides_service.py`**

Add this constant right after the module's imports (currently ending at
line 18, right before `def deck_render_dir`):

```python
# Slide-deck resolution/format tiers — reuses the video ladder's hd/sd/low
# naming for consistency, though this module shares no code with
# variants_service.py (PyMuPDF page rendering, not ffmpeg transcoding).
# 'low' switches to JPEG: DPI/edge reduction alone doesn't meaningfully
# shrink slides containing photos/gradients — PNG's lossless encoding is
# the real bandwidth cost on that kind of content, not pixel count.
SLIDE_TIER_SPECS = {
    'hd':  {'dpi': 150, 'max_edge': 1600, 'ext': 'png'},
    'sd':  {'dpi': 100, 'max_edge': 1000, 'ext': 'png'},
    'low': {'dpi': 60,  'max_edge': 600,  'ext': 'jpg'},
}
```

Change (currently lines 66-98):
```python
def _render_pdf_to_images(pdf_path: str, out_dir: str):
    """Render each PDF page to PNG + thumb. Returns (slides_meta, aspect)."""
    import fitz  # PyMuPDF

    doc = fitz.open(pdf_path)
    dpi = settings.SLIDES_RENDER_DPI
    max_edge = settings.SLIDES_MAX_EDGE
    thumb_w = settings.SLIDES_THUMB_WIDTH
    slides = []
    aspect = 1.7778
    for i, page in enumerate(doc, start=1):
        rect = page.rect
        if rect.height:
            aspect = float(rect.width) / float(rect.height)
        zoom = dpi / 72.0
        longest_pt = max(rect.width, rect.height)
        if longest_pt * zoom > max_edge:
            zoom = max_edge / longest_pt
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        img_name = f'slide-{i:03d}.png'
        pix.save(os.path.join(out_dir, img_name))

        tzoom = thumb_w / rect.width if rect.width else 0.25
        tpix = page.get_pixmap(matrix=fitz.Matrix(tzoom, tzoom), alpha=False)
        thumb_name = f'thumb-{i:03d}.png'
        tpix.save(os.path.join(out_dir, thumb_name))

        slides.append({
            'index': i, 'image_name': img_name, 'thumb_name': thumb_name,
            'w': pix.width, 'h': pix.height,
        })
    doc.close()
    return slides, aspect
```
to:
```python
def _render_pdf_to_images(pdf_path: str, out_dir: str):
    """Render each PDF page at every SLIDE_TIER_SPECS tier + one thumb.
    Returns (slides_meta, aspect). Each slides_meta[i] is
    {index, images: {tier: filename}, dims: {tier: {w, h}}, thumb_name}."""
    import fitz  # PyMuPDF

    doc = fitz.open(pdf_path)
    thumb_w = settings.SLIDES_THUMB_WIDTH
    slides = []
    aspect = 1.7778
    for i, page in enumerate(doc, start=1):
        rect = page.rect
        if rect.height:
            aspect = float(rect.width) / float(rect.height)
        longest_pt = max(rect.width, rect.height)

        images = {}
        dims = {}
        for tier, spec in SLIDE_TIER_SPECS.items():
            zoom = spec['dpi'] / 72.0
            if longest_pt * zoom > spec['max_edge']:
                zoom = spec['max_edge'] / longest_pt
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            img_name = f"slide-{i:03d}-{tier}.{spec['ext']}"
            if spec['ext'] == 'jpg':
                pix.save(os.path.join(out_dir, img_name), jpg_quality=70)
            else:
                pix.save(os.path.join(out_dir, img_name))
            images[tier] = img_name
            dims[tier] = {'w': pix.width, 'h': pix.height}

        tzoom = thumb_w / rect.width if rect.width else 0.25
        tpix = page.get_pixmap(matrix=fitz.Matrix(tzoom, tzoom), alpha=False)
        thumb_name = f'thumb-{i:03d}.png'
        tpix.save(os.path.join(out_dir, thumb_name))

        slides.append({
            'index': i, 'images': images, 'dims': dims, 'thumb_name': thumb_name,
        })
    doc.close()
    return slides, aspect
```
`settings.SLIDES_RENDER_DPI`/`SLIDES_MAX_EDGE` are no longer read by this
function (superseded by `SLIDE_TIER_SPECS['hd']`'s literal `150`/`1600` —
the same values, so `hd`'s output is byte-for-byte unchanged from today's
single-tier output). Do not delete the two settings constants from
`config/settings/base.py` — auditing every other reference to them is out
of this plan's scope; leaving them as unused-but-harmless is the correct,
minimal choice here.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -v -k "render_pdf_to_images"`
Expected: both PASS.

- [ ] **Step 5: Run the full `test_slides.py` file**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -v`
Expected: `test_render_pdf_to_images_*` (2, new) PASS. `test_convert_deck_produces_images_and_manifest` and `test_convert_deck_is_idempotent` FAIL — expected at this point, since `convert_deck()` still tries to read the old `s['image_name']`/`s['w']`/`s['h']` keys from `_render_pdf_to_images()`'s now-changed return shape; Task 2 fixes this. Do not attempt to fix `convert_deck()` in this task — that is Task 2's job, keeping this task's diff scoped to `_render_pdf_to_images()` alone.

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/slides_service.py tests/test_slides.py
git commit -m "feat(lessons): render slide-deck pages at hd/sd/low resolution tiers"
```

---

### Task 2: `convert_deck()` manifest assembly + version-based idempotency

**Files:**
- Modify: `apps/lessons/slides_service.py:120-189`
- Test: `tests/test_slides.py`

**Interfaces:**
- Consumes: `_render_pdf_to_images()`'s new return shape (Task 1).
- Produces: `manifest.json`'s new shape (`slides[i]` has `images`/`dims`
  maps, top-level `version: 2`) — consumed by Task 3 (client) and Task 4
  (live verification, docs). `convert_deck(lesson, *, force=False) ->
  SlideDeck` — **signature unchanged**, every existing caller
  (`views.py`'s `slides()` action, `management/commands/convert_slides.py`,
  `apps/lessons/signals.py`'s stale-on-change path if any — confirmed via
  grep during design that only those two call `convert_deck()` directly)
  needs no changes.

- [ ] **Step 1: Update the two existing tests for the new manifest shape**

In `tests/test_slides.py`, change
`test_convert_deck_produces_images_and_manifest` (currently lines 75-96):
```python
@requires_soffice
def test_convert_deck_produces_images_and_manifest(lesson_with_pptx):
    import json
    from PIL import Image

    deck = convert_deck(lesson_with_pptx)
    assert deck.status == 'ready'
    assert deck.slide_count >= 1
    assert deck.aspect_ratio > 0

    mpath = manifest_path(lesson_with_pptx)
    assert os.path.exists(mpath)
    manifest = json.loads(open(mpath, encoding='utf-8').read())
    assert manifest['count'] == deck.slide_count
    assert len(manifest['slides']) == deck.slide_count

    first = manifest['slides'][0]
    img_fs = settings.MEDIA_ROOT / first['image'].split('/media/', 1)[1]
    im = Image.open(img_fs).convert('L')
    px = list(im.getdata())
    assert max(px) > 200, 'rendered slide appears blank/dark'
    assert 'text' in first and 'notes' in first
```
to:
```python
@requires_soffice
def test_convert_deck_produces_images_and_manifest(lesson_with_pptx):
    import json
    from PIL import Image

    deck = convert_deck(lesson_with_pptx)
    assert deck.status == 'ready'
    assert deck.slide_count >= 1
    assert deck.aspect_ratio > 0

    mpath = manifest_path(lesson_with_pptx)
    assert os.path.exists(mpath)
    manifest = json.loads(open(mpath, encoding='utf-8').read())
    assert manifest['version'] == 2
    assert manifest['count'] == deck.slide_count
    assert len(manifest['slides']) == deck.slide_count

    first = manifest['slides'][0]
    assert set(first['images'].keys()) == {'hd', 'sd', 'low'}
    assert set(first['dims'].keys()) == {'hd', 'sd', 'low'}
    img_fs = settings.MEDIA_ROOT / first['images']['hd'].split('/media/', 1)[1]
    im = Image.open(img_fs).convert('L')
    px = list(im.getdata())
    assert max(px) > 200, 'rendered slide appears blank/dark'
    assert 'text' in first and 'notes' in first
```
(This is the plan's one deliberate exception to "never touch existing
tests without justification" — flagged in this plan's Global Constraints
— since the manifest shape itself is what Task 1/2 change.)

Append a new test immediately after `test_convert_deck_is_idempotent`
(currently ending around line 106) — after Task 1's two new tests, so
this lands right before the `# Task 3: stale-on-change signal` comment
block:

```python
@requires_soffice
def test_convert_deck_regenerates_old_version_manifest(lesson_with_pptx):
    # Simulate a deck rendered under the pre-Slice-2-Slides scheme: a
    # ready deck whose manifest is version 1 (or missing the key) with a
    # source_hash that still matches the current file — must regenerate
    # into the new shape rather than being treated as already current.
    import json
    from apps.lessons.slides_service import _file_hash

    deck1 = convert_deck(lesson_with_pptx)
    src_hash = _file_hash(lesson_with_pptx.slides_file.path)
    mpath = manifest_path(lesson_with_pptx)
    with open(mpath, encoding='utf-8') as fh:
        manifest = json.load(fh)
    manifest['version'] = 1
    for s in manifest['slides']:
        s['image'] = s['images']['hd']  # simulate the old single-key shape
    with open(mpath, 'w', encoding='utf-8') as fh:
        json.dump(manifest, fh)

    deck2 = convert_deck(lesson_with_pptx)  # source_hash unchanged, force=False
    assert deck2.source_hash == src_hash
    with open(mpath, encoding='utf-8') as fh:
        regenerated = json.load(fh)
    assert regenerated['version'] == 2
    assert 'images' in regenerated['slides'][0]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -v -k "convert_deck"`
Expected: `test_convert_deck_produces_images_and_manifest` FAILs (`manifest['version'] == 2` — current code still writes `version: 1`; `first['images']` — `KeyError`, `convert_deck()` still builds the old flat `image`/`w`/`h` shape from `_render_pdf_to_images()`'s new return, which will itself raise a `KeyError` on `s['image_name']` before ever reaching the assertion). `test_convert_deck_regenerates_old_version_manifest` FAILs (can't even call `convert_deck()` successfully yet for the same reason). `test_convert_deck_is_idempotent` FAILs too (same underlying `KeyError`).

- [ ] **Step 3: Update `convert_deck()` in `apps/lessons/slides_service.py`**

Change (currently lines 120-189):
```python
def convert_deck(lesson, *, force: bool = False) -> SlideDeck:
    """Render `lesson.slides_file` to an image deck + manifest. Idempotent."""
    deck, _ = SlideDeck.objects.get_or_create(lesson=lesson)

    if not lesson.slides_file:
        deck.status = SlideDeck.STATUS_FAILED
        deck.error = 'No slides_file on lesson'
        deck.save(update_fields=['status', 'error', 'updated_at'])
        return deck

    src_path = lesson.slides_file.path
    src_hash = _file_hash(src_path)
    if (not force and deck.status == SlideDeck.STATUS_READY
            and deck.source_hash == src_hash and os.path.exists(manifest_path(lesson))):
        return deck

    deck.status = SlideDeck.STATUS_PROCESSING
    deck.error = ''
    deck.save(update_fields=['status', 'error', 'updated_at'])

    out_dir = deck_render_dir(lesson)
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)

    try:
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = _pptx_to_pdf(src_path, tmp)
            slides_meta, aspect = _render_pdf_to_images(pdf_path, out_dir)

        notes_meta = []
        try:
            notes_meta = _extract_text_and_notes(src_path)
        except Exception:
            notes_meta = []

        slides = []
        for s in slides_meta:
            extra = notes_meta[s['index'] - 1] if s['index'] - 1 < len(notes_meta) else {}
            slides.append({
                'index': s['index'],
                'image': _media_url(os.path.join(out_dir, s['image_name'])),
                'thumb': _media_url(os.path.join(out_dir, s['thumb_name'])),
                'w': s['w'], 'h': s['h'],
                'text': extra.get('text', ''),
                'notes': extra.get('notes', ''),
            })

        manifest = {
            'version': 1,
            'lesson_id': str(lesson.pk),
            'count': len(slides),
            'aspect': aspect,
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'source_hash': src_hash,
            'slides': slides,
        }
        with open(manifest_path(lesson), 'w', encoding='utf-8') as fh:
            json.dump(manifest, fh)

        deck.status = SlideDeck.STATUS_READY
        deck.slide_count = len(slides)
        deck.aspect_ratio = aspect or 1.7778
        deck.source_hash = src_hash
        deck.error = ''
        deck.save()
    except Exception as exc:  # noqa: BLE001
        deck.status = SlideDeck.STATUS_FAILED
        deck.error = f'{type(exc).__name__}: {exc}'[:2000]
        deck.save(update_fields=['status', 'error', 'updated_at'])
    return deck
```
to:
```python
MANIFEST_VERSION = 2


def _manifest_is_current(mpath: str) -> bool:
    """A manifest.json on disk is only 'current' if it exists and matches
    MANIFEST_VERSION — a version-1 (or missing-version) manifest is stale
    even if source_hash still matches, since the *shape* changed, not
    just the content. See docs/superpowers/specs/2026-08-27-
    bandwidth-adaptive-delivery-slice2-slides-design.md §7."""
    if not os.path.exists(mpath):
        return False
    try:
        with open(mpath, encoding='utf-8') as fh:
            return json.load(fh).get('version') == MANIFEST_VERSION
    except Exception:
        return False


def convert_deck(lesson, *, force: bool = False) -> SlideDeck:
    """Render `lesson.slides_file` to an image deck + manifest. Idempotent."""
    deck, _ = SlideDeck.objects.get_or_create(lesson=lesson)

    if not lesson.slides_file:
        deck.status = SlideDeck.STATUS_FAILED
        deck.error = 'No slides_file on lesson'
        deck.save(update_fields=['status', 'error', 'updated_at'])
        return deck

    src_path = lesson.slides_file.path
    src_hash = _file_hash(src_path)
    mpath = manifest_path(lesson)
    if (not force and deck.status == SlideDeck.STATUS_READY
            and deck.source_hash == src_hash and _manifest_is_current(mpath)):
        return deck

    deck.status = SlideDeck.STATUS_PROCESSING
    deck.error = ''
    deck.save(update_fields=['status', 'error', 'updated_at'])

    out_dir = deck_render_dir(lesson)
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)

    try:
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = _pptx_to_pdf(src_path, tmp)
            slides_meta, aspect = _render_pdf_to_images(pdf_path, out_dir)

        notes_meta = []
        try:
            notes_meta = _extract_text_and_notes(src_path)
        except Exception:
            notes_meta = []

        slides = []
        for s in slides_meta:
            extra = notes_meta[s['index'] - 1] if s['index'] - 1 < len(notes_meta) else {}
            slides.append({
                'index': s['index'],
                'images': {tier: _media_url(os.path.join(out_dir, name))
                           for tier, name in s['images'].items()},
                'dims': s['dims'],
                'thumb': _media_url(os.path.join(out_dir, s['thumb_name'])),
                'text': extra.get('text', ''),
                'notes': extra.get('notes', ''),
            })

        manifest = {
            'version': MANIFEST_VERSION,
            'lesson_id': str(lesson.pk),
            'count': len(slides),
            'aspect': aspect,
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'source_hash': src_hash,
            'slides': slides,
        }
        with open(mpath, 'w', encoding='utf-8') as fh:
            json.dump(manifest, fh)

        deck.status = SlideDeck.STATUS_READY
        deck.slide_count = len(slides)
        deck.aspect_ratio = aspect or 1.7778
        deck.source_hash = src_hash
        deck.error = ''
        deck.save()
    except Exception as exc:  # noqa: BLE001
        deck.status = SlideDeck.STATUS_FAILED
        deck.error = f'{type(exc).__name__}: {exc}'[:2000]
        deck.save(update_fields=['status', 'error', 'updated_at'])
    return deck
```
(`_manifest_is_current()` swallows any exception reading/parsing the file
— including a genuinely corrupt or half-written manifest — and treats
that as "not current," which is the correct conservative default: fall
through to regenerating rather than risk serving/trusting a broken file.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -v -k "convert_deck"`
Expected: all PASS.

- [ ] **Step 5: Run the full `test_slides.py` file**

Run: `venv/Scripts/python.exe -m pytest tests/test_slides.py -v`
Expected: all PASS — in particular confirm `test_changing_slides_file_marks_deck_pending` (unrelated to this task, tests the `pre_save`/`post_save` signal path, not `convert_deck()` directly) and the two API-level tests (`test_slides_endpoint_ready_returns_manifest`) still pass; the latter only asserts `body['count']`/`len(body['slides'])`, not the old `image` key, so it's unaffected by the shape change.

- [ ] **Step 6: Run the full bare suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: 508 (Slice 2 audio's final count — 507, plus its own same-day follow-up commit's +1 new test = 508) + this plan's new tests so far (3: Task 1's 2, Task 2's 1), 0 failures.

- [ ] **Step 7: Commit**

```bash
git add apps/lessons/slides_service.py tests/test_slides.py
git commit -m "feat(lessons): write hd/sd/low tiers into the slide-deck manifest; version-based regeneration"
```

---

### Task 3: Client tier resolution (`slidesReader()`)

**Files:**
- Modify: `static/js/lessons/player.js:2244-2333` (bump `?v=` at all 3 include sites — see Global Constraints)

**Interfaces:**
- Consumes: `window.AlNetwork.effectiveTier()` (unchanged, from Slice 1).
- Produces: nothing consumed by any other task in this plan.

- [ ] **Step 1: Resolve the image tier once at setup**

In `static/js/lessons/player.js`'s `slidesReader()`, add a state field to
the returned object's top-level property list (currently line 2255,
right after `_pollTimer: null, _pollDelay: 1200, _pollTries: 0,`):
```javascript
    _pollTimer: null, _pollDelay: 1200, _pollTries: 0,
    _imageTier: 'sd',
```
Change `setupSlides()` (currently lines 2260-2268):
```javascript
    async setupSlides() {
      const L = window.__lesson || {};
      this.lessonId = L.id || (document.querySelector('[data-lesson-id]') || {}).dataset?.lessonId;
      if (!this.lessonId) { this.status = 'failed'; return; }
      window.__slidesActive = true;   // arrows page slides, not lessons
      this._bindKeys();
      this._bindSwap();
      await this._poll();
    },
```
to:
```javascript
    async setupSlides() {
      const L = window.__lesson || {};
      this.lessonId = L.id || (document.querySelector('[data-lesson-id]') || {}).dataset?.lessonId;
      if (!this.lessonId) { this.status = 'failed'; return; }
      window.__slidesActive = true;   // arrows page slides, not lessons
      // Resolved once at setup, not reactive to later network changes —
      // slides are static paginated content, not a stream a user is
      // mid-buffering, so there's no "network degraded, drop tier now"
      // UX need the way there is for video/audio playback.
      const netTier = window.AlNetwork ? window.AlNetwork.effectiveTier() : 'sd';
      this._imageTier = netTier === 'audio' ? 'low' : netTier;  // 'audio' has no image equivalent; floor to 'low'
      this._bindKeys();
      this._bindSwap();
      await this._poll();
    },
```

- [ ] **Step 2: Make `curSlide` tier-aware**

Change (currently line 2258):
```javascript
    get curSlide() { return this.slides[this.cur - 1] || {}; },
```
to:
```javascript
    get curSlide() {
      const s = this.slides[this.cur - 1] || {};
      if (!s.images) return s;  // pre-Slice-2-Slides manifest shape, or empty
      return { ...s, image: s.images[this._imageTier] || s.images.sd || s.images.hd || '' };
    },
```

- [ ] **Step 3: Make `_cacheNear()` tier-aware**

Change (currently lines 2329-2333):
```javascript
    _cacheNear() {
      [this.cur - 1, this.cur, this.cur + 1].forEach(n => {
        const s = this.slides[n - 1];
        if (s && s.image) { const im = new Image(); im.src = s.image; }
      });
```
to:
```javascript
    _cacheNear() {
      [this.cur - 1, this.cur, this.cur + 1].forEach(n => {
        const s = this.slides[n - 1];
        const url = s && s.images ? (s.images[this._imageTier] || s.images.sd || s.images.hd) : (s && s.image);
        if (url) { const im = new Image(); im.src = url; }
      });
```
(The `s && s.image` fallback branch keeps this function safe against the
same pre-Slice-2-Slides manifest shape `curSlide`'s guard handles — in
practice this never occurs once Task 2's version check is live, since
`convert_deck()` always regenerates a stale-shape manifest before the
`slides()` API ever serves it, but matches this file's existing pattern
of defensive fallbacks rather than assuming the network payload's exact
shape unconditionally.)

- [ ] **Step 4: Bump `?v=` cache-busters**

Run: `grep -rn "lessons/player.js" templates/` — increment the version
number at every site found (same 3 sites Slice 2's audio sub-project's
Task 3/4/etc. already bumped repeatedly: `templates/lessons/player.html`,
`templates/dashboard/index.html`, `templates/courses/detail.html`).

- [ ] **Step 5: Manual smoke check**

Start the dev server (`venv/Scripts/python.exe manage.py runserver`,
uppercase `E:\passmark` path). Open a lesson with `content_type='slides'`
and a real, already-converted (`version: 2`) manifest — the seeded lesson
from Task 4 below, or force-convert any existing slides lesson via
`venv/Scripts/python.exe manage.py convert_slides --lesson <id> --force`
first. In devtools console before the page loads (or via
`Alpine.store('network').setManualOverride('low')` then reload), confirm
`document.querySelector('[x-data*="slidesReader"]')._x_dataStack[0]._imageTier`
reflects the override, and that the rendered `<img class="slides-img">`'s
actual `src` attribute ends in `-low.jpg` (Network tab or `.getAttribute('src')`)
rather than always the `-hd.png` file regardless of network setting.

- [ ] **Step 6: Full regression check**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: same pass count as Task 2's checkpoint, 0 failures (pure JS change, no Python tests affected).

- [ ] **Step 7: Commit**

```bash
git add static/js/lessons/player.js templates/lessons/player.html templates/dashboard/index.html templates/courses/detail.html
git commit -m "feat(lessons): pick the slide-deck image tier from detected network quality"
```

---

### Task 4: Live verification, docs, full regression

**Files:**
- Modify: `bandwidth_ladder_verify.py` (seed a real slides lesson + 2 new checks)
- Modify: `docs/adaptive_delivery.md`

**Interfaces:** None — verification and documentation only.

- [ ] **Step 1: Seed a real slides lesson with a converted (version-2) deck**

`media/lesson_slides/study-skills-deck.pptx` (the existing test fixture
asset) is real, LibreOffice-convertible content — reuse it, and reuse the
audio sub-project's established pattern of attaching to a lesson sharing
the seeded video-demo lesson's `module`/`course` (so the demo student is
already enrolled, no separate enrollment step). Run:
```
venv/Scripts/python.exe manage.py shell -c "
from apps.lessons.models import Lesson
from apps.lessons.slides_service import convert_deck
from django.core.files import File

video_demo = Lesson.objects.get(pk='bf4ceadf-9a3e-4937-a4c2-c24af19cc047')
module = video_demo.module
lesson = Lesson.objects.filter(slug='bandwidth-ladder-slides-demo').first()
if not lesson:
    lesson = Lesson.objects.create(
        module=module, title='Bandwidth Ladder Slides Demo',
        slug='bandwidth-ladder-slides-demo', content_type='slides', order=97)
with open('media/lesson_slides/study-skills-deck.pptx', 'rb') as fh:
    lesson.slides_file.save('study-skills-deck.pptx', File(fh), save=True)
deck = convert_deck(lesson, force=True)
print('lesson id:', lesson.pk)
print('deck status:', deck.status, 'slide_count:', deck.slide_count)
"
```
Note the printed lesson id — used as `SLIDES_LESSON_ID` below. If
`deck.status != 'ready'`, do not proceed to Step 2 until it is — check
`deck.error` and confirm `settings.LIBREOFFICE_BIN` is configured on this
machine (the same LibreOffice dependency this repo's existing slides
tests already require).

- [ ] **Step 2: Add the constant and checks to `bandwidth_ladder_verify.py`**

Add near the existing `AUDIO_LESSON_ID` constant (currently around line
76):
```python
SLIDES_LESSON_ID = '<paste the lesson id printed in Step 1>'
```
Add new checks after check 17c (the audio media-src check, immediately
before `sync_ctx.close()`):
```python
    # ══ 18-19: Slide-deck resolution tiers (Slice 2 slides) ══
    spage = new_page(sync_ctx, [])
    login_page(spage)
    spage.evaluate("() => { try { Alpine.store('network').setManualOverride('low'); } catch (e) {} }")
    spage.goto(BASE + f'/lessons/{SLIDES_LESSON_ID}/')
    spage.wait_for_selector('.slides-img', timeout=20000)
    spage.wait_for_timeout(500)
    img_src = spage.evaluate(
        "document.querySelector('.slides-img') ? document.querySelector('.slides-img').getAttribute('src') : ''")
    check('18. Slide image renders for a slides lesson', bool(img_src))
    check('19. Low-bandwidth override resolves the slide image to the low (JPEG) tier',
          img_src.endswith('.jpg'))
    spage.evaluate("() => { try { Alpine.store('network').setManualOverride('auto'); } catch (e) {} }")
    sync_ctx.close()
```
(Reuses the same `sync_ctx` browser context established for checks 14-19
in this script — no new context needed. The `try/catch` around
`Alpine.store(...)` calls guards against this specific lesson's page not
yet having `network_store.js`'s Alpine store registered at the instant
`evaluate()` runs, matching a defensive pattern already used elsewhere in
this script for early-page-load timing.)

- [ ] **Step 3: Run the live suite**

Start the dev server (`venv/Scripts/python.exe manage.py runserver 8021`,
uppercase `E:\passmark` path — no `CELERY_TASK_ALWAYS_EAGER` needed for
this check specifically, since slide conversion doesn't use Celery, but
keep it set anyway for the pre-existing video/audio checks in this same
script run), then:
```
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe bandwidth_ladder_verify.py
```
Expected: **30/30** (this plan's Task 4 baseline of 28 — Slice 2 audio's
final live-suite count — plus checks 18-19 from this task). If check 19
fails, confirm the manual override actually took effect before
`setupSlides()` ran (Alpine's `x-init="setupSlides()"` fires on page
load — the `setManualOverride('low')` call must land before that
`goto()` navigates, which the Step 2 code above already sequences
correctly by calling it before `spage.goto(...)`, but confirm this timing
holds in practice; if it's racing, move the override call to fire via
`page.add_init_script()` instead so it's guaranteed to run before any
page script on the next navigation, following whatever pattern this
script already uses for setting localStorage tokens via `login_page()`
if a similar early-injection need already exists there).

- [ ] **Step 4: Update `docs/adaptive_delivery.md`**

Every existing numbered section (`## 1` through `## 10`, confirmed via
`grep -n "^## " docs/adaptive_delivery.md` during design) is
`ContentVariant`/video/audio-centric — `SlideDeck` isn't covered
anywhere in this doc today, and slides' manifest-based architecture
doesn't fit into any of those sections' framing (no `pending`/
`processing` per-tier DB state, no `source_field` discriminator, no
Celery task). Rather than force a slides note into an ill-fitting
existing section the way audio's notes were interspersed into sections
that already existed for video, add a new top-level section after the
existing `## 10. Known limitations` (currently the doc's last section):

```markdown
## 11. Slide-deck resolution tiers (Slice 2 — slides)

Structurally different from video/audio: `SlideDeck`'s pipeline
(`apps/lessons/slides_service.py`) renders **all three tiers
simultaneously** into one `manifest.json` per deck — there is no
`pending`/`processing` per-tier state the way `ContentVariant` rows
have, and no Celery task involved (slide conversion still runs on a
background thread, unchanged from Slice 1). The client
(`slidesReader()` in `static/js/lessons/player.js`) picks which
already-rendered URL to fetch, with no server round-trip per tier
choice.

| Tier | DPI | Max edge | Format |
|------|-----|----------|--------|
| `hd` | 150 | 1600px | PNG |
| `sd` | 100 | 1000px | PNG |
| `low` | 60 | 600px | JPEG, quality 70 |

`low` switches to JPEG specifically because DPI/edge reduction alone
doesn't meaningfully shrink slides containing photos/gradients — PNG's
lossless encoding is the real bandwidth cost on that content, not pixel
count.

Tier is resolved once, client-side, at slide-viewer setup time from
`window.AlNetwork.effectiveTier()` — not reactively on later network
changes, since slides are static paginated content, not a stream a
user is mid-buffering.

`manifest.json`'s `version` field (currently `2`) is the migration
signal: a deck rendered under the pre-tiering scheme has a matching
`source_hash` but a stale manifest shape, so `convert_deck()`'s
idempotency check also requires `version == 2` before treating a ready
deck as current — an old-shape deck regenerates automatically the next
time its lesson's `slides/` endpoint is requested, no manual backfill
needed.
```

- [ ] **Step 5: Full regression suite**

Run, in order:
```
venv/Scripts/python.exe manage.py check
venv/Scripts/python.exe -m pytest -q
venv/Scripts/python.exe page_sweep.py
```
Then, against the live dev server:
```
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe i18n_verify.py
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe guardian_verify.py
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe bandwidth_ladder_verify.py
```
Expected: `manage.py check` clean; bare `pytest -q` shows 508 (Slice 2
audio's final count, including its same-day follow-up fixes) + this
plan's 3 new tests (Task 1's 2, Task 2's 1) = 511, 0 failures;
`page_sweep.py` unchanged (25/25); `i18n_verify.py` and
`guardian_verify.py` fully pass (9/9, 16/16); `bandwidth_ladder_verify.py`
30/30.

- [ ] **Step 6: Commit**

```bash
git add bandwidth_ladder_verify.py docs/adaptive_delivery.md
git commit -m "test(lessons): add live slide-tier verification; document slides tiering; full regression clean"
```

---

## Self-Review

**Spec coverage:** every section of the spec maps to a task — §3
(resolution/format tiers) → Task 1; §4 (manifest shape) + §5
(`slides_service.py` changes) → Tasks 1-2; §6 (client) → Task 3; §7
(backward compatibility) → Task 2's version check + its dedicated
regeneration test; §8 (testing) → each task's own tests plus Task 4's
live verification; §9 (documentation) → Task 4.

**Placeholder scan:** no TBD/TODO. The one genuinely implementation-time
judgment call the spec left open — extending `bandwidth_ladder_verify.py`
vs. a parallel script — is resolved here concretely (extend the existing
script, matching the established pattern from both prior Slice 2
sub-projects) with exact code, not a vague instruction.

**Type/interface consistency:** `SLIDE_TIER_SPECS` (Task 1) is the exact
name Task 1's own rewritten `_render_pdf_to_images()` uses — no other
task references it directly. `_render_pdf_to_images()`'s new return
shape (`images`/`dims` per slide) is produced in Task 1 and consumed
exactly as shaped in Task 2's `convert_deck()` rewrite. `MANIFEST_VERSION
= 2` and `_manifest_is_current()` (Task 2) are used consistently within
that same task; no other task references them. `_imageTier` (Task 3) is
the exact property name both `curSlide` and `_cacheNear()` read in that
same task. `convert_deck(lesson, *, force=False) -> SlideDeck`'s
signature is unchanged across Task 2's rewrite and every existing caller.

**Scope:** this plan covers slide-deck resolution tiering only, matching
its spec's explicit boundary — PDF variants and every other Slice 2
roadmap item remain untouched, no task here creates a new model, Celery
task, or API endpoint (confirmed against the spec's own §1 justification
for the manifest-based approach over a `ContentVariant`-style redesign).
