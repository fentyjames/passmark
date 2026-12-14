# Bandwidth-Adaptive Delivery — Slice 2: Slide-Deck Resolution Tiers (Design)

> **Status:** Approved for planning.
> Scope: the second of Slice 2's independent sub-projects (per
> `bandwidth_adaptive_delivery_slice1.md`'s roadmap note — the first,
> standalone audio variant generation, shipped 2026-08-27, design spec
> `docs/superpowers/specs/2026-08-27-bandwidth-adaptive-delivery-slice2-audio-design.md`).
> This sub-project is deliberately scoped to `content_type == 'slides'`
> lesson decks (`Lesson.slides_file`, rendered by `SlideDeck`/`slides_service.py`)
> only — PDF variant generation is a separate sub-project with its own
> tiering strategy, to be spec'd on its own once this one ships. The
> reconnect-upgrade prompt, pre-download dialog, throttle matrix, and
> analytics roadmap items remain untouched here.
>
> Builds on Slice 1 (`docs/superpowers/specs/2026-08-24-bandwidth-adaptive-delivery-slice1-design.md`)
> and its hardening pass, but does **not** reuse `ContentVariant` or the
> Celery `tasks.py` pipeline those built — see §2 for why, a deliberate,
> confirmed architectural fork from the audio sub-project's approach.

---

## 1. Goal

Extend bandwidth-adaptive delivery to slide-deck lessons: a lesson's
rendered slide images get generated at multiple resolution/format tiers,
and the slides viewer automatically picks the tier matching the visitor's
detected network quality — exactly the mission's low-bandwidth goal, for
the one major lesson content type Slice 1/Slice 2's audio sub-project
haven't touched yet.

**Why this shape, not `ContentVariant`:** `ContentVariant` is built around
one generated **file** per tier (a full video or audio file swapped for a
smaller one). A slide deck at a given resolution needs **N image URLs**
(one per slide) — that doesn't fit `ContentVariant`'s one-row-one-file
shape. `SlideDeck`'s existing architecture is already a **manifest**
(`manifest.json`, one row of metadata + N image files it references) —
extending that manifest to hold N URLs per slide instead of 1 is the
natural fit, confirmed with the user over introducing a parallel
`ContentVariant`-style model + moving the pipeline onto Celery (a bigger,
separately-justifiable change this sub-project does not need).

## 2. Current state (audit)

- `apps/lessons/slides_service.py::convert_deck()` — LibreOffice (`.pptx`
  → PDF) → PyMuPDF (`_render_pdf_to_images()`, PDF → one PNG + one thumb
  per page, at fixed `settings.SLIDES_RENDER_DPI` (150) /
  `SLIDES_MAX_EDGE` (1600px) / `SLIDES_THUMB_WIDTH` (240px)) →
  `python-pptx` (speaker notes/text) → `manifest.json`
  (`{version, lesson_id, count, aspect, generated_at, source_hash, slides: [{index, image, thumb, w, h, text, notes}]}`).
  Idempotent: re-running with the same `source_hash` and an existing
  `status=='ready'` deck + manifest file is a no-op unless `force=True`.
- Triggered by `apps/lessons/views.py`'s `slides()` action — lazily kicks
  off conversion on a raw `threading.Thread` (**not** Celery) the first
  time a lesson's manifest is requested and not yet ready, then the
  client polls the same endpoint until `status=='ready'`. This is a
  deliberately different async model from the video/audio pipeline; this
  sub-project does not change it (see §1).
- `SlideDeck` model: one row per lesson (`status`, `slide_count`,
  `aspect_ratio`, `source_hash`, `error`) — no per-tier state, since a
  tier here isn't a separate generated artifact tracked by its own row,
  it's just more URLs in the same manifest.
- Client: `static/js/lessons/player.js`'s `slidesReader()` polls
  `/api/v1/lessons/{id}/slides/`, stores `d.slides` (the manifest's slide
  array) and `d.aspect`, and renders `this.curSlide.image` directly —
  currently a single fixed-resolution URL per slide, no tier concept.
  `_cacheNear()` pre-fetches the image for the current slide ± 1 on
  navigation.
- `apps/presentations/export/pptx_export.py` imports only the low-level
  `_pptx_to_pdf()` helper from `slides_service.py` — it does **not** call
  `convert_deck()` or touch the manifest/image-rendering path, so this
  sub-project's changes to `_render_pdf_to_images()`/`convert_deck()` do
  not affect the Presentations export flow at all. Confirmed by grep
  across `apps/` for every `slides_service`/`SlideDeck` import site.
- `apps/lessons/management/commands/convert_slides.py` (`--lesson`/`--all`/`--force`)
  calls `convert_deck()` directly — unaffected by this sub-project's
  internal changes to that function's rendering logic, no command-line
  interface change needed.
- Existing test coverage: `tests/test_slides.py`, `requires_soffice`
  marker (LibreOffice), `SAMPLE_PPTX` fixture
  (`media/lesson_slides/study-skills-deck.pptx`), `slides_lesson`/
  `lesson_with_pptx` fixtures (the latter cleans up `deck_render_dir()`
  after each test) — this sub-project's tests follow the same pattern.
- `window.AlNetwork` (`static/js/network_store.js`) already exposes
  `effectiveTier()` — `'hd' | 'sd' | 'low' | 'audio'` — folding in manual
  override + Data Saver + network-quality recommendation. This
  sub-project reads it directly; it does not need
  `AlDeliveryPolicy.selectTier()`'s cascading-availability logic (unlike
  video, every tier is always rendered for every deck — see §3 — so
  there's no "tier not ready yet" fallback to resolve).

## 3. Resolution/format tiers

| Tier | DPI | Max edge | Format |
|------|-----|----------|--------|
| `hd` | 150 (current default, unchanged) | 1600px | PNG |
| `sd` | 100 | 1000px | PNG |
| `low` | 60 | 600px | **JPEG, quality 70** |

`hd` is exactly today's existing single-resolution output — visually and
behaviorally unchanged for anyone already on a fast connection. `low`
switches to JPEG specifically because DPI/edge reduction alone doesn't
meaningfully shrink slides containing photos or gradients (PNG's lossless
encoding is the real bandwidth cost on that kind of content, not pixel
count) — this mirrors the video ladder's own pattern of the lowest tier
trading more than just resolution for real savings (its `low` tier drops
audio bitrate further too, not just video height).

No "never upscale" check (unlike `planned_tiers()`/`planned_audio_tiers()`
for video/audio): PyMuPDF renders a PDF page at a requested DPI directly
from vector content, it isn't shrinking a pre-existing raster the way
`ffmpeg -vf scale=...` on a source video is — there is no meaningful
"source resolution" ceiling to avoid upscaling past. All three tiers are
always rendered for every deck, every time.

Thumbnails (`SLIDES_THUMB_WIDTH = 240`) are **not** tiered — already small
and cheap at every network quality; tiering them would add complexity for
no measurable bandwidth benefit (confirmed with the user).

## 4. Manifest shape change

Each slide entry gains multi-resolution `images`/`dims` maps in place of
the single `image`/`w`/`h` keys:

```json
{
  "version": 2,
  "lesson_id": "...",
  "count": 12,
  "aspect": 1.7778,
  "generated_at": "...",
  "source_hash": "...",
  "slides": [
    {
      "index": 1,
      "images": {"hd": "/media/.../slide-001-hd.png",
                 "sd": "/media/.../slide-001-sd.png",
                 "low": "/media/.../slide-001-low.jpg"},
      "dims": {"hd": {"w": 1600, "h": 900},
               "sd": {"w": 1000, "h": 563},
               "low": {"w": 600, "h": 338}},
      "thumb": "/media/.../thumb-001.png",
      "text": "...", "notes": "..."
    }
  ]
}
```

`manifest['version']` bumps `1 → 2` — this is the migration signal (see
§7). `w`/`h` (singular, top-level per slide) are removed in favor of
`dims.hd`/`dims.sd`/`dims.low`; nothing in this codebase reads the old
singular `w`/`h` keys outside `slides_service.py` itself and
`tests/test_slides.py` (updated as part of this sub-project's
implementation).

## 5. `slides_service.py` changes

- `_render_pdf_to_images(pdf_path, out_dir)` renders each PDF page three
  times (once per tier's DPI/format/max-edge) instead of once, writing
  `slide-{i:03d}-{tier}.{ext}` (`.png` for `hd`/`sd`, `.jpg` for `low`)
  alongside the existing single `thumb-{i:03d}.png`. Returns a
  `slides_meta` list shaped for the new manifest structure (§4).
- A `TIER_SPECS`-style dict (mirroring `variants_service.py`'s naming
  convention for consistency, though this is a distinct module with no
  shared code — slides rendering has nothing in common with ffmpeg
  transcoding beyond the naming pattern):
  ```python
  SLIDE_TIER_SPECS = {
      'hd':  {'dpi': 150, 'max_edge': 1600, 'ext': 'png'},
      'sd':  {'dpi': 100, 'max_edge': 1000, 'ext': 'png'},
      'low': {'dpi': 60,  'max_edge': 600,  'ext': 'jpg'},
  }
  ```
  Overrides the existing `settings.SLIDES_RENDER_DPI`/`SLIDES_MAX_EDGE` —
  those two settings become unused by the tiered path (kept as
  `SLIDE_TIER_SPECS['hd']`'s literal values so nothing else referencing
  them at import time breaks; not deleted, since `SLIDES_RENDER_DPI`import 
  sites outside this module are out of this sub-project's audit scope and
  removing a settings constant is a larger, separate cleanup).
- PyMuPDF's `page.get_pixmap(...).save(path)` supports JPEG output
  directly via the output filename's extension (PyMuPDF/MuPDF infers
  format from extension; quality for JPEG is set via `pix.save(path, jpg_quality=70)`
  — confirmed against PyMuPDF's documented `Pixmap.save()` signature,
  which accepts a `jpg_quality` keyword specifically for this).
- `convert_deck()`'s idempotency check (currently:
  `if not force and deck.status == READY and deck.source_hash == src_hash and os.path.exists(manifest_path(lesson)): return deck`)
  gains a manifest-version check: read the existing manifest (if present)
  and additionally require `manifest.get('version') == 2` before
  treating the deck as already up to date. A deck rendered under the old
  single-resolution scheme (`version == 1` or missing) has a matching
  `source_hash` but a stale manifest shape — this check makes it
  regenerate on its own next trigger (any `slides()` API call that finds
  `status != ready` re-kicks conversion; `--force` on the management
  command also still works as an explicit override) rather than needing
  a one-off data migration or backfill script.

## 6. Client changes (`static/js/lessons/player.js`)

`slidesReader()`:
- `setupSlides()` resolves `this._imageTier` **once**, at setup time,
  from `window.AlNetwork.effectiveTier()` — mapping directly (`'hd'` →
  `'hd'`, `'sd'` → `'sd'`, `'low'` → `'low'`, and the video-only `'audio'`
  tier floors to `'low'`, the lowest tier that actually exists for
  images). Deliberately **not** reactive to `tier:changed` events
  mid-session (unlike `videoCtl()`'s `_onTierChanged`) — slides are
  static paginated content, not a stream a user is mid-buffering; there
  is no "network degraded, drop to a lower tier now" UX need the way
  there is for continuous video/audio playback. Resolving once per page
  load is simpler and sufficient; this is a deliberate, confirmed scope
  cut, not an oversight.
- `curSlide` getter's image access becomes:
  ```js
  get curSlide() {
    const s = this.slides[this.cur - 1] || {};
    if (!s.images) return s;  // fallback: pre-Slice-2-Slides manifest shape mid-poll, or fallback branch
    return { ...s, image: s.images[this._imageTier] || s.images.sd || s.images.hd || '' };
  }
  ```
  (Falling back `_imageTier → sd → hd` handles a hypothetical partial
  render failure for one tier on one slide without the whole slide
  becoming unviewable — not expected in practice since all three tiers
  render in the same pass and a failure fails the whole `convert_deck()`
  call per §5's unchanged error handling, but cheap defensive coding
  consistent with this codebase's existing fallback conventions
  elsewhere in this file.)
- `_cacheNear()` pre-fetches `s.images[this._imageTier]` (via the
  `curSlide`-style resolution) instead of the old bare `s.image`.
- No other function in `slidesReader()` needs to change — `go()`/`prev()`/
  `next()`/`_announce()`/search/presenting-mode all consume `curSlide`
  indirectly and are unaffected by the getter's internal resolution
  logic change.

No template change: `_media_stage.html`'s slides viewer template already
just binds to `curSlide.image` wherever it renders the current slide
image (confirmed — this stays a single binding point, not per-tier
markup).

## 7. Backward compatibility / migration

No forced backfill. `convert_deck()`'s widened idempotency check (§5)
means every existing rendered deck regenerates itself, in the new
multi-resolution shape, the next time anything triggers a `slides()`
API call for it and finds `status` isn't the fresh-and-current
combination — which happens automatically the next time a student opens
that lesson (the `slides()` action always checks `deck.status ==
STATUS_READY and os.path.exists(manifest_path(lesson))` before serving a
cached manifest; with the version check added, an old-shape ready deck no
longer satisfies that condition, so it's treated the same as any
not-yet-converted deck — background thread kicks off, client polls,
manifest lands in the new shape). No lesson is ever briefly unviewable
during this transition: the *previous* manifest file on disk is left in
place and still served (old shape, unaffected `image`/`w`/`h` keys) right
up until the new one finishes writing and the deck flips to `ready` again
— matching `convert_deck()`'s existing behavior of never serving a
half-written manifest.

## 8. Testing plan

`tests/test_slides.py` gains, alongside updating the existing
`test_convert_deck_produces_images_and_manifest` for the new
`images`/`dims` shape (the manifest's `first['image']` access becomes
`first['images']['hd']`, matching what §4 changed):

- A test asserting all three tiers (`hd`/`sd`/`low`) are actually present
  in every slide's `images` map after `convert_deck()`, with real files
  on disk at each referenced path.
- A test asserting the `low` tier's file is genuinely smaller (by file
  size) than the `hd` tier's file for the same slide — the actual
  bandwidth-savings claim this sub-project exists to deliver, not just
  "a file exists."
- A test asserting `low`'s file has a `.jpg` extension and `hd`/`sd` have
  `.png` (confirms the format switch, not just the DPI/edge numbers).
- A test asserting a `version: 1` (or missing-version) manifest triggers
  regeneration on the next `convert_deck()` call even though
  `source_hash` still matches (proves §7's migration mechanism works,
  not just described).
- `test_convert_deck_is_idempotent` (existing) needs no logic change
  but should be re-run to confirm it still passes against the new
  manifest shape (a `version: 2` manifest short-circuits identically to
  how a `version: 1` one used to).

No new live-verification script section is designed here — extending
`bandwidth_ladder_verify.py` (or a parallel slides-focused live check) is
an implementation-plan task to schedule, not a design decision, matching
how the audio sub-project's spec treated the equivalent item.

## 9. Documentation

`docs/adaptive_delivery.md` gains a new section (or an extension of §2's
existing tier table) describing slide-deck tiers as a third, structurally
different case from video (per-file swap) and audio (per-file swap,
reinterpreted bitrate meaning): slides render **all tiers simultaneously**
into one manifest, with the client choosing which URL to fetch — no
"tier not ready yet" state ever exists for slides, unlike video/audio's
`pending`/`processing` `ContentVariant` rows.

## Self-review

**Placeholder scan:** no TBD/TODO. The two genuinely implementation-time
decisions (exact PyMuPDF JPEG-quality API call shape, exact
`SLIDE_TIER_SPECS` dict literal) are both resolved above with concrete
values, not left open.

**Consistency:** `manifest['version']` is the sole migration signal,
referenced consistently in §4/§5/§7 with the same value (`2`). The
`images`/`dims` key names are used identically in §4 (manifest shape),
§5 (server writes them), and §6 (client reads them) — no naming drift.

**Scope:** confirmed with the user twice during brainstorming — (1)
manifest-based tiering over a `ContentVariant`+Celery redesign, (2)
auto-only tier selection over a manual UI control. Both are explicit,
recorded decisions, not silent scope-narrowing. PDF variants and every
other Slice 2 roadmap item remain untouched, matching this doc's header.
