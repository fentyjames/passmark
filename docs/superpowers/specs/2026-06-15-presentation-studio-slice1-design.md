# Presentation Studio — Slice 1 (Editor Core MVP) Design

**Date:** 2026-06-15
**Status:** Approved (design phase)
**Author:** brainstorming session

## Context

PassMark Online already has a **read-only** slides *viewer*: the `SlideDeck`
model (migration `lessons/0007`) stores server-rendered PNGs extracted from an
uploaded PPTX via LibreOffice + PyMuPDF + python-pptx, served at
`/api/v1/lessons/<id>/slides/`. There is no authoring capability — users cannot
create or edit a deck inside the platform.

The broader request is a full **Presentation Studio**: a PowerPoint-Online /
Google-Slides / Canva-style suite to create, edit, collaborate on, present,
submit, and export presentations. That is roughly **eight independent
subsystems**, each its own spec → plan → build cycle:

1. Editor core (data model + CRUD + canvas editor) ← **this spec**
2. Rich content editing (charts, tables, video/audio, equations, code, embeds, animations, transitions)
3. Template gallery
4. AI deck generation (topic / lesson / PDF / EPUB / DOCX / course content)
5. Import PPTX/PPT → editable model
6. Presentation viewer (presenter view, audience mode, remote control, full a11y)
7. Export pipeline (full PPTX/PDF/HTML/PNG-JPG/notes/links)
8. Collaboration & sharing (real-time co-edit, comments, suggestions, permissions, activity, embedding)

This spec covers **Slice 1: Editor Core MVP** only. The remaining subsystems are
explicitly out of scope and will each be brainstormed separately.

## Scope decisions (locked in during brainstorming)

- **First slice:** Editor core MVP.
- **Ownership:** Standalone, **user-owned** presentations (a new top-level
  `/studio/`, like `/labs/`). Lesson/assignment/discussion attachment is a later
  slice, but ownership is built in now so it slots in cleanly.
- **MVP element types:** text boxes, images, basic shapes (rectangle, ellipse,
  line) + per-slide speaker notes. Everything else (charts, tables, video/audio,
  equations, code blocks, embeds, animations, transitions) is deferred.
- **Slice-1 extras (all included):** basic present mode, PPTX + PDF export,
  auto-save + restorable version snapshots, starter templates/themes.

## Architecture

### New app: `apps/presentations`

Parallel to `apps/labs`. UI mounted at `/studio/`, REST API at
`/api/v1/presentations/`. Registered in `INSTALLED_APPS` and the API/URL routers
following existing conventions.

### Data model — JSON scene-graph

Chosen over per-element DB rows (heavy querying, painful migrations, no benefit
for an editor that serializes whole slides) and over a heavyweight JS editor
library (the stack — Django templates + Alpine.js + vanilla JS + Tailwind CDN —
has no build pipeline; a library would fight it).

**`Presentation`**
- `id` UUID primary key
- `owner` FK → User (CASCADE)
- `title` CharField
- `theme` CharField (slug, default `"plain"`)
- `aspect_ratio` FloatField (default `1.7778` = 16:9)
- `thumbnail` ImageField (nullable; first-slide render, generated on save/export)
- `created_at`, `updated_at`, `last_edited_at`

**`Slide`**
- `id` UUID primary key
- `presentation` FK → Presentation (CASCADE, related_name `slides`)
- `order` PositiveIntegerField
- `layout` CharField (slug)
- `background` JSONField (e.g. `{"type":"color","value":"#ffffff"}` or image)
- `notes` TextField (speaker notes)
- `elements` JSONField (the array of element objects on the slide)
- `transition` CharField (slug, default `"none"`; stored but unused in slice 1)
- Meta: ordered by `order`; unique-together `(presentation, order)` is **not**
  enforced at DB level (reorder rewrites orders in a transaction).

**`PresentationAsset`**
- `id` UUID primary key
- `presentation` FK → Presentation (CASCADE)
- `file` ImageField
- `content_hash` CharField (SHA-256, indexed; dedupe per presentation)
- `created_at`

**`PresentationVersion`**
- `id` UUID primary key
- `presentation` FK → Presentation (CASCADE, related_name `versions`)
- `snapshot` JSONField (full deck: presentation meta + ordered slides)
- `label` CharField (blank for auto-snapshots)
- `created_by` FK → User (SET_NULL)
- `created_at`
- Retention: keep most recent ~20 per presentation (older auto-snapshots pruned).

### Element schema (stored in `Slide.elements`)

```
{
  "id":   "<uuid>",
  "type": "text" | "image" | "shape",
  "x": <px>, "y": <px>, "w": <px>, "h": <px>,   // on the 960x540 stage
  "rotation": <deg>,                             // stored; 0 in MVP UI
  "z": <int>,                                     // stacking order
  ...typeProps
}
```

- **text props:** `runs` (or `html`), `fontFamily`, `fontSize`, `color`,
  `bold`, `italic`, `underline`, `align`, `bullet` (none|bullet|number),
  `lineHeight`, `fill` (box background).
- **image props:** `assetId` (or `url`), `fit` (contain|cover).
- **shape props:** `shape` (rect|ellipse|line), `fill`, `stroke`,
  `strokeWidth`, `radius` (for rounded rect).

### Coordinate system

All geometry lives on a **fixed 960×540 px stage** (16:9). The stage scales
to fit its container in the editor and to the viewport in present mode.
960 px × 9525 EMU/px = 9,144,000 EMU = exactly a 10″ × 5.625″ PowerPoint slide,
so the JSON→PPTX mapping is exact and lossless (px → EMU is `× 9525`).

## API (DRF, owner-scoped)

Permission `IsOwner` (owner == request.user) or platform admin. Single editor
per deck for MVP (no real-time / collaboration).

**`PresentationViewSet`** — `/api/v1/presentations/`
- `GET` list → caller's own presentations
- `POST` create → new deck (optionally from a template slug), seeded with one slide
- `GET`/`PATCH`/`DELETE` detail (title, theme)
- `POST …/duplicate/` → deep copy (new UUIDs, owner = caller)
- `GET …/export/?format=pptx|pdf` → file download
- `GET …/versions/` → list snapshots
- `POST …/snapshot/` → create a snapshot (optional `label`)
- `POST …/versions/<vid>/restore/` → replace current slides with snapshot

**`SlideViewSet`** — nested `/api/v1/presentations/<pid>/slides/`
- `POST` add (optional `layout`, inserts at end or given index)
- `PATCH` → replaces `elements` / `notes` / `layout` / `background`
  (this is the **auto-save** target)
- `POST …/duplicate/`
- `DELETE`
- `POST …/reorder/` → body is ordered list of slide ids; rewrites `order` in a
  transaction

**Assets** — `POST /api/v1/presentations/<pid>/assets/` (multipart image upload;
returns asset id + url; content-hash deduped).

Serializers mirror existing app conventions (`apps/lessons/serializers.py`).

## Frontend

### `/studio/` — My Presentations
Django template + Alpine. Grid of deck cards (thumbnail, title, edited time) with
**new** (blank or template picker), **open**, **duplicate**, **delete**.

### `/studio/<id>/edit/` — the editor
Layout:
- **Left:** thumbnail rail with HTML5 drag-drop reorder → `reorder/` endpoint.
- **Center:** scaled 960×540 canvas stage.
- **Right:** inspector panel — properties of the selected element, or slide
  properties (layout, background) when nothing is selected.
- **Top:** toolbar — insert text / image / shape, undo / redo, present, export,
  save-status indicator.
- **Bottom:** collapsible speaker-notes drawer for the current slide.

**Editor engine** — `static/js/studio/editor.js?v=1`, a **plain-JS class**, not
Alpine `x-data` (per the project's hard-won rule that Alpine proxies corrupt
complex object graphs — cf. "never store PDF.js objects in Alpine x-data").
Responsibilities:
- Hold the in-memory document model for the open deck.
- Render each element as an absolutely-positioned DOM node inside the stage.
- Selection, drag-move, resize handles, z-order; text editing via
  `contenteditable`.
- Emit change events → Alpine panels read them; debounced **auto-save**
  (~1.5 s idle) PATCHing the changed slide, with a visible save-status state.
- **Undo/redo** via a snapshot stack.

Alpine drives only the surrounding shell/panels and the `/studio/` index.

### Present mode (slice-1 subset)
Browser **Fullscreen API**, prev/next buttons, arrow-key navigation, slide
numbers. Renders each slide's elements read-only, scaled to the viewport,
reusing existing present-mode patterns. Presenter view (notes/timer/next-preview)
and audience mode belong to the *viewer* subsystem and are deferred.

## Export

**One code path**, `apps/presentations/export/`:
- `pptx.py` builds a real `.pptx` with **python-pptx**: text → textbox + runs,
  image → picture, shape → autoshape / connector (line); geometry px → EMU
  (`× 9525`); slide size 10″ × 5.625″.
- **PDF reuses the existing LibreOffice dependency** (already used by
  `slides_service.py`): generate the PPTX, then convert PPTX → PDF via
  LibreOffice headless. No new dependency, low risk.

## Templates / themes

A small **Python registry** (not DB) in `apps/presentations/templates_registry.py`:
- **Themes** (2–3): palette + font set + default background, keyed by slug,
  applied at the presentation level.
- **Starter layouts** (4–6): title / title+content / two-content / blank, each a
  predefined `elements` array. "New slide" offers a layout picker; "New deck"
  offers a theme + first-layout picker.
The full gallery (academic/business/research/etc.) is a later slice.

## Auto-save & version history

- **Auto-save:** debounced slide PATCH (~1.5 s idle) on any change; save-status
  indicator (saving / saved / error).
- **Version snapshots:** auto-snapshot at most once every ~5 minutes when the
  deck has changed since the last snapshot, plus a manual "Save version" action. Snapshots stored as full-deck
  JSON in `PresentationVersion`; **restore** replaces current slides
  transactionally. Retain most recent ~20.

## Testing & verification

- **pytest** (`apps/presentations/tests/`):
  - model behavior (ordering, cascade, version retention)
  - API CRUD, `IsOwner` permission (403 for non-owner, 401 anon), reorder,
    duplicate (deep copy with fresh UUIDs)
  - version snapshot + restore round-trip
  - **export test that opens the produced `.pptx` with python-pptx and asserts
    the expected shapes exist** (proves the JSON→PPTX mapping)
- **`presentations_verify.py`** Playwright smoke (matching the existing
  `*_verify.py` convention, honoring the `BASE`/`PASSMARK_BASE` env var):
  create deck → add slides → add text/image/shape → drag-reorder →
  reload proves auto-save persisted → enter present mode (fullscreen) →
  export downloads a `.pptx` and a `.pdf`.

## Out of scope (deferred to later slices)

Charts, tables, video/audio, equations, code blocks, embedded content,
animations, slide transitions (stored but inert), full template gallery, AI
generation, PPTX/PPT import, presenter view / audience mode / remote control,
HTML and PNG/JPG export, real-time collaboration, comments/suggestions,
permissions beyond owner, activity tracking, and embedding into
lessons/assignments/discussions.

## Implementation phasing (for the plan)

1. App scaffold + models + migration + admin
2. DRF serializers + ViewSets + URL/router wiring + permissions
3. Templates registry (themes + starter layouts)
4. `/studio/` index page
5. Editor page + `editor.js` canvas engine (text/image/shape, select/move/resize)
6. Auto-save + undo/redo + speaker notes
7. Thumbnail rail + drag-drop reorder + add/duplicate/delete slide
8. Present mode (fullscreen + nav)
9. Version snapshots + restore UI
10. Export (pptx + pdf) + download wiring
11. pytest suite + `presentations_verify.py`
