# Code Labs Notebook UI/UX Refactor — Design

**Date:** 2026-06-27
**Status:** Approved, pending implementation plan
**Area:** `/labs/` Code Labs notebook (Pyodide-in-worker, offline-first)

## Problem

The current notebook cells consume too much vertical and horizontal space, so
little code and output is visible at once. Cells use plain `<textarea>`s with no
syntax highlighting, a full-width toolbar strip above each cell, no execution
counter, and markdown that stays in editor mode. The goal is a compact,
JupyterLab-like experience while preserving the project's hard constraints:
**offline-first** and **no frontend build pipeline** (plain `<script>` tags +
Alpine + CDN libs).

## Constraints (non-negotiable)

- **Offline-first.** The service worker (`templates/sw.js`) caches `/static/...`
  assets and a CDN whitelist. Anything added must work fully offline.
- **No frontend build step** for the main app. CodeMirror 6 / Monaco (ESM,
  require bundling) are rejected for this reason. Highlighting must come from a
  drop-in, self-hosted, no-build library.
- **Don't touch** the kernel/execution engine, the JupyterHub/VS Code paths, or
  server models.

## Decisions

- **Editor + highlighting:** CodeJar (tiny contenteditable editor) + Prism.js
  (`prism-core` + `prism-python`), self-hosted under `static/vendor/labs/`.
- **Density modes:** all three (Compact / Comfortable / Presentation) with a
  persisted toggle; Compact is the new default.
- **In-cell toolbar:** floating overlay at the cell's top-right (Jupyter-style,
  with a translucent backdrop), revealed on hover/focus — not a reserved strip.

## Design

### 1. Vendored libraries (offline-first)

Add self-hosted, no-build assets under `static/vendor/labs/`:

- **CodeJar** (~2.5 KB) — contenteditable editor with Tab indent, undo, and a
  keydown hook (for Shift+Enter → run).
- **Prism.js** `prism-core` + `prism-python` — tokenizer for highlighting.

Token colors are **not** shipped as Prism theme CSS files. Instead define
`--al-syn-*` CSS variables in each app theme block (light, dark, and the third
theme) so highlighting tracks the existing theme switcher automatically
(GitHub-Light-like on light themes, One-Dark-like on dark). Tokens covered:
keywords, functions, classes, imports, strings, numbers, comments, decorators,
built-in types, operators/punctuation.

Add the new vendor files to the service worker install-time precache and bump
the cache version `passmark-v6` → `passmark-v7`, so they are guaranteed
offline (consistent with how Pyodide core and Alpine are precached).

### 2. Cell layout (core change)

Each cell becomes a flex row: **`[execution gutter] [cell body]`**.

- **Execution gutter** (left): `In [N]:` for code cells, `In [*]:` while
  running, and a blank spacer (aligned to editor top) for markdown cells.
  `position: sticky; left: 0` so it stays visible during horizontal code scroll.
- **In-cell toolbar:** absolutely positioned at the cell's top-right, inside the
  cell box, over a translucent backdrop. `opacity: 0` by default; becomes fully
  visible on `:hover` and `:focus-within`. Actions: **Run** (code only),
  **Edit** (markdown only), **Move ↑**, **Move ↓**, **Duplicate**, **Delete**,
  **Collapse/Expand**. Each is a real `<button>` with an `aria-label` and is
  Tab-reachable for keyboard users.
- **Touch / small screens:** hover does not exist, so the toolbar reveals when
  the cell is the active/selected cell (tap to select), not hover-only. The
  gutter narrows on small screens.
- **Cell focus state:** the active cell gets a subtle left accent border + ring,
  tracked via `activeCellId`.
- **Compact spacing:** padding/margins are cut substantially. Output sits
  directly beneath input within the same cell box, separated only by a hairline
  divider (no gap), so outputs read as belonging to their cell. This applies to
  text, results, errors/tracebacks, plots, and tables.

### 3. Execution counter (client-side, Jupyter semantics)

The app holds a monotonic `execCounter`. On run, the cell shows `In [*]`, then
receives the next integer on completion. The counter **resets to 0 on kernel
restart / "variables cleared"** (matches Jupyter). It is ephemeral — **not**
serialized into the saved notebook content. The existing server-side
`execution_count` field (total notebook runs, shown in the left rail) is left
untouched.

### 4. Markdown cells

New markdown cells start in edit mode. They **render on run (Shift+Enter) or on
focus loss**; clicking/selecting or double-clicking switches back to edit mode.
Rendering uses the existing `marked` + `DOMPurify` pipeline (headings, lists,
tables, images, code blocks). "Collapsible sections for large notebooks" is
satisfied by the per-cell Collapse/Expand action.

### 5. CodeJar ↔ Alpine integration

CodeJar instances are stored in a **non-reactive** plain map
(`this._editors[cellId]`), never inside Alpine-reactive `cell` objects — the
codebase already documents that wrapping such objects in Alpine's proxy breaks
library internals (PDF.js private fields). Editors initialize on cell mount via
`x-init` and are torn down on cell removal. `cell.source` remains the single
source of truth; CodeJar's `onUpdate` writes back to it; highlighting runs via
`Prism.highlightElement`. Shift+Enter still runs the cell.

### 6. Density modes

`density` state (`compact` | `comfortable` | `presentation`), persisted to
`localStorage['labs_density']`, applied as `data-density` on the notebook
container. A small segmented control in the toolbar switches it. Spacing,
font-size, and line-height are driven by CSS variables keyed off `data-density`.
Default is `compact`.

### 7. Verification

New `labs_ui_verify.py` (Playwright smoke test, following the existing
`labs_kernel_verify.py` pattern) asserts:

- Prism token `<span>`s render inside a code cell.
- Gutter shows `In [*]` during a run and `In [N]` after completion.
- The in-cell toolbar reveals on hover/focus.
- A markdown cell renders to HTML after run and returns to edit on select.
- The density toggle flips `data-density`.
- Collapse hides the cell body; Expand restores it.
- Syntax colors apply under both a light and a dark theme.

The existing `labs_kernel_verify.py` must stay green.

## Files touched

- `static/vendor/labs/*` — new vendored CodeJar + Prism assets.
- `templates/labs/index.html` — cell markup, gutter, in-cell toolbar, density
  control, vendor `<script>`/`<link>` tags, `labs-app.js` cache-bust `?v=5`.
- `static/js/labs/labs-app.js` — editor lifecycle, exec counter, active-cell
  tracking, density state, markdown render-on-blur.
- Theme CSS — `--al-syn-*` syntax variables per theme.
- `templates/sw.js` — precache vendor assets, bump `passmark-v6` → `v7`.
- `labs_ui_verify.py` — new smoke suite.

## Out of scope

- Kernel/execution engine changes.
- JupyterHub / VS Code lab paths.
- Server-side model or API changes.

## Notes / gotchas

- The dev server caches templates — restart `runserver` after `.html` edits;
  static JS refreshes via the `?v=` bump.
- Touch devices have no hover: gate toolbar reveal on active-cell selection too.
- Keep CodeJar/Prism instances out of Alpine's reactive tree.
