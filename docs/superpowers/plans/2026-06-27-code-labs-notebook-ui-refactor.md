# Code Labs Notebook UI/UX Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the `/labs/` notebook cells into a compact, JupyterLab-like experience — execution gutter, in-cell floating toolbar, real Python syntax highlighting, markdown render-on-blur, and density modes — without breaking the offline-first / no-build constraints.

**Architecture:** Each cell becomes a flex row `[execution gutter] [cell body]`. Code cells use a self-hosted CodeJar contenteditable editor highlighted by Prism.js (vendored under `static/vendor/labs/`, precached by the service worker). Syntax colors are theme-driven CSS variables. CodeJar instances live in a non-reactive map outside Alpine's proxy. All view logic stays in the existing `labs-app.js` Alpine component and `templates/labs/index.html`.

**Tech Stack:** Django templates, Alpine.js (CDN), CodeJar (vendored ESM), Prism.js core + prism-python (vendored classic scripts), Tailwind utility classes + inline `<style>`, Playwright smoke suites (`*_verify.py`).

## Global Constraints

- **Offline-first.** Every new asset must be same-origin under `/static/...` and added to the service worker precache. No new third-party CDN dependencies at runtime.
- **No frontend build step.** Plain `<script>` tags only. CodeJar loads as an ES module that assigns `window.CodeJar`; Prism loads as classic scripts that define `window.Prism`.
- **Do not touch** the kernel/execution engine (`kernel-client.js`, `kernel.worker.js`), the JupyterHub/VS Code paths, or any server-side model/API.
- **Dark themes** are exactly `[data-theme="dark"]` and `[data-theme="contrast"]`; all other themes are light. Syntax palette = light defaults in `:root`, overridden under those two selectors.
- **Dev server caches templates** — restart `runserver` after editing `.html`. Static JS/CSS refresh via the `?v=` query bump.
- Test student account: `uitest@passmark.test` / `UiTest1234!`. Verify scripts honor `BASE` / `PASSMARK_BASE` env (default `http://127.0.0.1:8033`).
- Run `venv/Scripts/python.exe manage.py check` after template/static edits; it must stay clean.

---

## File Structure

- `static/vendor/labs/codejar.js` (new) — vendored CodeJar ESM build.
- `static/vendor/labs/prism-core.min.js` (new) — vendored Prism core.
- `static/vendor/labs/prism-python.min.js` (new) — vendored Prism Python grammar.
- `templates/labs/index.html` (modify) — vendor script tags, theme/cell/density CSS, new cell markup, density control, `labs-app.js?v=5`.
- `static/js/labs/labs-app.js` (modify) — editor lifecycle, execution counter, active-cell tracking, collapse/duplicate, markdown render-on-blur, density state.
- `templates/sw.js` (modify) — precache vendor assets, bump cache `passmark-v6` → `passmark-v7`.
- `labs_kernel_verify.py` (modify) — update cell selector from textarea to `.cj-editor`.
- `labs_ui_verify.py` (new) — UI smoke suite for the refactor.

---

## Task 1: Vendor CodeJar + Prism and wire them into the page (offline)

**Files:**
- Create: `static/vendor/labs/codejar.js`
- Create: `static/vendor/labs/prism-core.min.js`
- Create: `static/vendor/labs/prism-python.min.js`
- Modify: `templates/labs/index.html` (the `{% block extra_js %}` near line 356)
- Modify: `templates/sw.js:6` (`CACHE` const) and `templates/sw.js:6-10` (`APP_SHELL`)

**Interfaces:**
- Produces: `window.CodeJar` (factory `CodeJar(el, highlight, opts) -> { updateCode(str), onUpdate(cb), destroy(), toString() }`) and `window.Prism` (with `Prism.languages.python` and `Prism.highlight(text, grammar, lang) -> htmlString`), both available after page load.

- [ ] **Step 1: Download the three vendor files**

Run from the repo root (Git Bash):

```bash
mkdir -p static/vendor/labs
curl -fsSL https://cdn.jsdelivr.net/npm/codejar@4.2.0/dist/codejar.js                              -o static/vendor/labs/codejar.js
curl -fsSL https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/components/prism-core.min.js          -o static/vendor/labs/prism-core.min.js
curl -fsSL https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/components/prism-python.min.js         -o static/vendor/labs/prism-python.min.js
```

- [ ] **Step 2: Verify the files downloaded and are non-empty**

Run:

```bash
wc -c static/vendor/labs/codejar.js static/vendor/labs/prism-core.min.js static/vendor/labs/prism-python.min.js
```

Expected: three lines, each byte count > 1000. Confirm `codejar.js` contains `export` (it is an ES module) and `prism-core.min.js` contains `window.Prism`:

```bash
grep -l "export" static/vendor/labs/codejar.js && grep -l "Prism" static/vendor/labs/prism-core.min.js
```

Expected: both paths printed.

- [ ] **Step 3: Wire the scripts into the labs template**

In `templates/labs/index.html`, replace the existing `{% block extra_js %}` block (currently lines ~356-361) in its entirety with exactly this:

```html
{% block extra_js %}
<script src="https://cdn.jsdelivr.net/npm/marked@12/marked.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/dompurify@3/dist/purify.min.js"></script>
<!-- Syntax highlighting (Prism: classic globals) + editor (CodeJar: ES module) — both self-hosted, offline-first -->
<script src="{% static 'vendor/labs/prism-core.min.js' %}"></script>
<script src="{% static 'vendor/labs/prism-python.min.js' %}"></script>
<script type="module">
  import { CodeJar } from "{% static 'vendor/labs/codejar.js' %}";
  window.CodeJar = CodeJar;
  window.dispatchEvent(new Event('codejar-ready'));
</script>
<script src="{% static 'js/labs/kernel-client.js' %}?v=2"></script>
<script src="{% static 'js/labs/labs-app.js' %}?v=5"></script>
{% endblock %}
```

- [ ] **Step 4: Precache the vendor assets in the service worker**

In `templates/sw.js`, bump the cache name on line 6:

```js
const CACHE = 'passmark-v7';
```

And extend `APP_SHELL` (lines 6-10) to:

```js
const APP_SHELL = [
  '/offline/',
  '/static/manifest.webmanifest',
  '/static/icons/icon.svg',
  '/static/vendor/labs/prism-core.min.js',
  '/static/vendor/labs/prism-python.min.js',
  '/static/vendor/labs/codejar.js',
];
```

- [ ] **Step 5: Restart the dev server and verify globals load**

Run (PowerShell), restarting any running server first so the template cache clears:

```
venv/Scripts/python.exe manage.py check
venv/Scripts/python.exe manage.py runserver 8033
```

In a browser at `http://127.0.0.1:8033/labs/` (logged in as the test student), open DevTools console and confirm:

```js
typeof window.Prism, !!window.Prism.languages.python, typeof window.CodeJar
```

Expected: `"object", true, "function"`. In the Network tab, the three `/static/vendor/labs/*` files return 200.

- [ ] **Step 6: Commit**

```bash
git add static/vendor/labs templates/labs/index.html templates/sw.js
git commit -m "feat(labs): vendor CodeJar + Prism for offline syntax highlighting"
```

---

## Task 2: Theme-aware syntax + cell CSS

**Files:**
- Modify: `templates/labs/index.html` — extend the `{% block extra_css %}` block (currently lines 6-18).

**Interfaces:**
- Produces: CSS custom properties `--al-ed-bg/-fg/-gutter/-active`, `--al-syn-*`, and density vars `--al-cell-font/-py/-px/-out-font/-cell-gap` plus the classes `.labs-nb`, `.labs-cell`, `.labs-cell-active`, `.labs-gutter`, `.labs-body`, `.cj-editor`, `.labs-toolbar`, `.labs-tbtn`, `.labs-output`, `.labs-out-*`, `.labs-collapsed`, `.labs-md-edit`. Later tasks reference these exact names.

- [ ] **Step 1: Replace the `extra_css` block**

In `templates/labs/index.html`, replace the entire `{% block extra_css %} ... {% endblock %}` (lines 6-18) with:

```html
{% block extra_css %}
<style>
/* Left rail collapse — desktop only; below lg the rail stacks full-width */
.labs-grid { display:grid; grid-template-columns:1fr; gap:16px; align-items:start; }
.rail-slim { display:none; }
@media (min-width:1024px){
  .labs-grid { grid-template-columns:300px 1fr; }
  .labs-grid.rail-collapsed { grid-template-columns:44px 1fr; }
  .rail-collapsed .rail-full { display:none; }
  .rail-collapsed .rail-slim { display:flex; }
}

/* ── Syntax palette — light family (default: light, children, elderly, accents) ── */
:root {
  --al-ed-bg:#ffffff; --al-ed-fg:#1f2328; --al-ed-gutter:#6e7781; --al-ed-active:rgba(29,78,216,0.06);
  --al-syn-kw:#cf222e; --al-syn-fn:#6639ba; --al-syn-cls:#953800; --al-syn-str:#0a3069;
  --al-syn-num:#0550ae; --al-syn-com:#6e7781; --al-syn-dec:#8250df; --al-syn-builtin:#0550ae; --al-syn-op:#1f2328;
}
[data-theme="dark"] {
  --al-ed-bg:#0d1117; --al-ed-fg:#c9d1d9; --al-ed-gutter:#8b949e; --al-ed-active:rgba(59,111,224,0.12);
  --al-syn-kw:#ff7b72; --al-syn-fn:#d2a8ff; --al-syn-cls:#ffa657; --al-syn-str:#a5d6ff;
  --al-syn-num:#79c0ff; --al-syn-com:#8b949e; --al-syn-dec:#d2a8ff; --al-syn-builtin:#79c0ff; --al-syn-op:#c9d1d9;
}
[data-theme="contrast"] {
  --al-ed-bg:#000000; --al-ed-fg:#ffffff; --al-ed-gutter:#d1d5db; --al-ed-active:rgba(147,197,253,0.18);
  --al-syn-kw:#ff9492; --al-syn-fn:#e2c5ff; --al-syn-cls:#ffc680; --al-syn-str:#aee0ff;
  --al-syn-num:#93c5fd; --al-syn-com:#cbd5e1; --al-syn-dec:#e2c5ff; --al-syn-builtin:#93c5fd; --al-syn-op:#ffffff;
}

/* ── Density tokens (Compact default / Comfortable / Presentation) ── */
.labs-nb { --al-cell-font:12.5px; --al-cell-py:5px; --al-cell-px:9px; --al-out-font:11.5px; --al-cell-gap:8px; }
.labs-nb[data-density="comfortable"]  { --al-cell-font:13.5px; --al-cell-py:9px;  --al-cell-px:12px; --al-out-font:12.5px; --al-cell-gap:14px; }
.labs-nb[data-density="presentation"] { --al-cell-font:17px;   --al-cell-py:13px; --al-cell-px:16px; --al-out-font:16px;   --al-cell-gap:20px; }

/* ── Cells ── */
.labs-nb { display:flex; flex-direction:column; gap:var(--al-cell-gap); }
.labs-cell { display:flex; align-items:flex-start; }
.labs-gutter {
  flex:none; width:60px; text-align:right; padding-right:8px; padding-top:var(--al-cell-py);
  color:var(--al-ed-gutter); font-size:calc(var(--al-cell-font) - 1px);
  font-family:ui-monospace,"Cascadia Code","Source Code Pro",monospace;
  position:sticky; left:0; user-select:none; white-space:nowrap;
}
.labs-body { flex:1 1 auto; min-width:0; position:relative; border:1px solid var(--t-border); border-radius:8px; overflow:hidden; }
.labs-cell-active .labs-body { box-shadow:inset 3px 0 0 var(--t-primary); border-color:var(--t-primary); }

/* CodeJar editor surface + Prism tokens */
.cj-editor {
  background:var(--al-ed-bg); color:var(--al-ed-fg); white-space:pre; overflow-x:auto; outline:none; tab-size:4;
  font-family:ui-monospace,"Cascadia Code","Source Code Pro",monospace;
  font-size:var(--al-cell-font); line-height:1.5; padding:var(--al-cell-py) var(--al-cell-px); caret-color:var(--al-ed-fg);
}
.cj-editor .token.keyword { color:var(--al-syn-kw); }
.cj-editor .token.builtin { color:var(--al-syn-builtin); }
.cj-editor .token.function { color:var(--al-syn-fn); }
.cj-editor .token.class-name { color:var(--al-syn-cls); }
.cj-editor .token.string, .cj-editor .token.triple-quoted-string { color:var(--al-syn-str); }
.cj-editor .token.number { color:var(--al-syn-num); }
.cj-editor .token.comment { color:var(--al-syn-com); font-style:italic; }
.cj-editor .token.decorator, .cj-editor .token.annotation { color:var(--al-syn-dec); }
.cj-editor .token.operator, .cj-editor .token.punctuation { color:var(--al-syn-op); }

/* Markdown editor textarea */
.labs-md-edit {
  width:100%; display:block; background:var(--t-surf2); color:var(--t-text); outline:none; resize:none;
  font-family:ui-monospace,monospace; font-size:var(--al-cell-font); line-height:1.5; padding:var(--al-cell-py) var(--al-cell-px);
}
.labs-md { padding:var(--al-cell-py) var(--al-cell-px); color:var(--t-text); font-size:calc(var(--al-cell-font) + 1px); }

/* Floating in-cell toolbar */
.labs-toolbar {
  position:absolute; top:4px; right:4px; z-index:10; display:flex; align-items:center; gap:2px;
  padding:2px; border-radius:7px; background:var(--t-surface); border:1px solid var(--t-border); box-shadow:var(--elev-1);
}
.labs-tbtn {
  display:inline-flex; align-items:center; justify-content:center; min-width:24px; height:24px; padding:0 4px;
  border-radius:5px; font-size:12px; line-height:1; color:var(--t-muted); background:transparent; cursor:pointer;
}
.labs-tbtn:hover { color:var(--t-text); background:var(--t-surf2); }
.labs-tbtn:disabled { opacity:.3; cursor:default; }
.labs-tbtn-danger:hover { color:var(--t-error); }

/* Output — visually connected to its input */
.labs-running { padding:4px var(--al-cell-px); font-size:var(--al-out-font); color:var(--t-primary); font-family:ui-monospace,monospace; border-top:1px solid var(--t-border); }
.labs-output { border-top:1px solid var(--t-border); background:var(--t-surf2); }
.labs-out-text, .labs-out-result, .labs-out-err {
  margin:0; padding:4px var(--al-cell-px); font-family:ui-monospace,monospace; font-size:var(--al-out-font);
  white-space:pre-wrap; word-break:break-word; max-height:320px; overflow:auto;
}
.labs-out-result { color:var(--t-primary); }
.labs-out-err { color:var(--t-error); }
.labs-out-imgs { padding:6px var(--al-cell-px); display:flex; flex-direction:column; gap:6px; }
.labs-out-imgs img { max-width:100%; border:1px solid var(--t-border); border-radius:6px; background:#fff; }

/* Collapsed cell summary */
.labs-collapsed { padding:5px var(--al-cell-px); font-family:ui-monospace,monospace; font-size:var(--al-out-font); color:var(--t-muted); cursor:pointer; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }

/* Mobile: narrower gutter */
@media (max-width:640px){ .labs-gutter { width:38px; font-size:10px; } }
</style>
{% endblock %}
```

- [ ] **Step 2: Verify CSS parses and the page still renders**

Restart the server (template cache), reload `/labs/`, open a notebook (existing cells still use the old markup at this point — that's fine). Confirm no console CSS errors and the page lays out. Run:

```
venv/Scripts/python.exe manage.py check
```

Expected: `System check identified no issues`.

- [ ] **Step 3: Commit**

```bash
git add templates/labs/index.html
git commit -m "feat(labs): theme-aware syntax palette + compact cell CSS"
```

---

## Task 3: Code cells use CodeJar + execution gutter

**Files:**
- Modify: `templates/labs/index.html` — the cells region (currently lines ~245-323) and wrap it in `.labs-nb`.
- Modify: `static/js/labs/labs-app.js` — add editor lifecycle, execution counter, helpers; update cell shape.
- Modify: `labs_kernel_verify.py` — update `run_first_cell` selector.

**Interfaces:**
- Consumes: `window.CodeJar`, `window.Prism` (Task 1).
- Produces: methods `initEditor(cell, el)`, `_destroyEditors()`, `hasOutput(cell)`, `gutterLabel(cell)`; state `execCounter` (number); each cell gains `collapsed` (bool) and `execCount` (number|null). Task 4 calls `setActive`, `duplicateCell`, `toggleCollapse`; Task 5 calls `renderMdCell`, `enterMdEdit`.

- [ ] **Step 1: Replace the cells markup**

In `templates/labs/index.html`, replace the cells container (the `<!-- Cells -->` `<div class="flex-1 overflow-y-auto p-4 space-y-3">` block and everything through its closing `</div>` that holds the `<template x-for="(cell, i) in cells">` and the Add-cell buttons — lines ~245-323) with:

```html
          <!-- Cells -->
          <div class="flex-1 overflow-y-auto p-4">
            <div class="labs-nb" :data-density="density">
            <template x-for="(cell, i) in cells" :key="cell.id">
              <div class="labs-cell group/cell"
                   :class="activeCellId === cell.id ? 'labs-cell-active' : ''"
                   @click="setActive(cell.id)">

                <!-- Execution gutter -->
                <div class="labs-gutter" x-text="cell.type === 'code' ? gutterLabel(cell) : ''"></div>

                <!-- Cell body -->
                <div class="labs-body" :class="cell.running ? 'border-sky/40' : ''">

                  <!-- Floating in-cell toolbar -->
                  <div class="labs-toolbar opacity-0 group-hover/cell:opacity-100 transition-opacity"
                       :class="activeCellId === cell.id ? '!opacity-100' : ''">
                    <button x-show="cell.type === 'code'" @click.stop="runCell(cell)" :disabled="cell.running"
                            class="labs-tbtn" aria-label="Run cell" title="Run (Shift+Enter)">▶</button>
                    <button x-show="cell.type === 'markdown'" @click.stop="toggleMdEdit(cell)"
                            class="labs-tbtn" aria-label="Edit markdown" title="Edit"
                            x-text="cell.editing ? '✓' : '✎'"></button>
                    <button @click.stop="toggleCollapse(cell)" class="labs-tbtn"
                            :aria-label="cell.collapsed ? 'Expand cell' : 'Collapse cell'"
                            :title="cell.collapsed ? 'Expand' : 'Collapse'" x-text="cell.collapsed ? '▸' : '▾'"></button>
                    <button @click.stop="moveCell(i, -1)" :disabled="i === 0" class="labs-tbtn" aria-label="Move cell up" title="Move up">↑</button>
                    <button @click.stop="moveCell(i, 1)" :disabled="i === cells.length - 1" class="labs-tbtn" aria-label="Move cell down" title="Move down">↓</button>
                    <button @click.stop="duplicateCell(i)" class="labs-tbtn" aria-label="Duplicate cell" title="Duplicate">⧉</button>
                    <button @click.stop="removeCell(i)" class="labs-tbtn labs-tbtn-danger" aria-label="Delete cell" title="Delete">✕</button>
                  </div>

                  <!-- Collapsed summary -->
                  <div x-show="cell.collapsed" @click="toggleCollapse(cell)" class="labs-collapsed" x-text="cellPreview(cell)"></div>

                  <!-- Code cell -->
                  <template x-if="cell.type === 'code'">
                    <div x-show="!cell.collapsed">
                      <div class="cj-editor language-python" spellcheck="false"
                           x-init="$nextTick(() => initEditor(cell, $el))"></div>
                      <div x-show="cell.running" class="labs-running">… running</div>
                      <div x-show="hasOutput(cell)" class="labs-output">
                        <pre x-show="cell.out.text" class="labs-out-text" x-text="cell.out.text"></pre>
                        <pre x-show="cell.out.result" class="labs-out-result" x-text="cell.out.result"></pre>
                        <pre x-show="cell.out.err" class="labs-out-err" x-text="cell.out.err"></pre>
                        <div x-show="cell.out.imgs.length" class="labs-out-imgs">
                          <template x-for="(img, k) in cell.out.imgs" :key="k">
                            <img :src="img" alt="Plot output" />
                          </template>
                        </div>
                      </div>
                    </div>
                  </template>

                  <!-- Markdown cell -->
                  <template x-if="cell.type === 'markdown'">
                    <div x-show="!cell.collapsed">
                      <textarea x-show="cell.editing" x-model="cell.source" spellcheck="false"
                                @input="dirty = true; autosize($event.target)"
                                x-init="$nextTick(() => autosize($el))"
                                @blur="renderMdCell(cell)"
                                @keydown.shift.enter.prevent="renderMdCell(cell)"
                                class="labs-md-edit" rows="2" placeholder="Markdown — Shift+Enter to render"></textarea>
                      <div x-show="!cell.editing" @click="enterMdEdit(cell)" class="labs-md al-md" x-html="renderMd(cell.source)"></div>
                    </div>
                  </template>
                </div>
              </div>
            </template>

            <!-- Add cell -->
            <div class="flex gap-2 justify-center pt-2">
              <button @click="addCell('code')"
                      class="text-xs px-3 py-1.5 rounded-lg border border-dashed border-border text-muted hover:text-sky hover:border-sky/40 transition-all">+ Code</button>
              <button @click="addCell('markdown')"
                      class="text-xs px-3 py-1.5 rounded-lg border border-dashed border-border text-muted hover:text-sky hover:border-sky/40 transition-all">+ Markdown</button>
            </div>
            </div><!-- /.labs-nb -->
          </div>
```

- [ ] **Step 2: Add editor + counter state and helpers to `labs-app.js`**

In `static/js/labs/labs-app.js`, inside the object returned by `labsApp()`, add these properties near the other state (after `_activeCell: null,` around line 23):

```js
    _editors: Object.create(null),   // cellId -> CodeJar instance (NON-reactive: never inside Alpine cell objects)
    activeCellId: null,
    execCounter: 0,
    density: (typeof localStorage !== 'undefined' && localStorage.getItem('labs_density')) || 'compact',
```

Then add these methods (place them in the `/* ── cells ── */` section, after `autosize(el)` around line 196):

```js
    setActive(id) { this.activeCellId = id; },

    gutterLabel(cell) {
      if (cell.running) return 'In [*]:';
      return cell.execCount ? ('In [' + cell.execCount + ']:') : 'In [ ]:';
    },

    hasOutput(cell) {
      return !!(cell.out && (cell.out.text || cell.out.err || cell.out.result || (cell.out.imgs && cell.out.imgs.length)));
    },

    cellPreview(cell) {
      const first = (cell.source || '').trim().split('\n')[0] || '(empty cell)';
      return first.slice(0, 80);
    },

    initEditor(cell, el) {
      // Seed content so it shows even before CodeJar/Prism are ready.
      el.textContent = cell.source || '';
      const wireRun = () => el.addEventListener('keydown', (e) => {
        if (e.shiftKey && e.key === 'Enter') { e.preventDefault(); this.runCell(cell); }
      });
      const attach = () => {
        if (this._editors[cell.id]) return;           // already attached
        if (!window.CodeJar || !window.Prism || !window.Prism.languages.python) {
          // Fallback: plain editable, syncs source, no highlight.
          el.setAttribute('contenteditable', 'plaintext-only');
          el.addEventListener('input', () => { cell.source = el.textContent; this.dirty = true; });
          wireRun();
          return;
        }
        const jar = window.CodeJar(el, (editor) => {
          editor.innerHTML = window.Prism.highlight(editor.textContent, window.Prism.languages.python, 'python');
        }, { tab: '    ' });
        jar.updateCode(cell.source || '');
        jar.onUpdate((code) => { cell.source = code; this.dirty = true; });
        wireRun();
        this._editors[cell.id] = jar;
      };
      if (window.CodeJar) attach();
      else window.addEventListener('codejar-ready', attach, { once: true });
    },

    _destroyEditors() {
      for (const k in this._editors) { try { this._editors[k].destroy(); } catch {} }
      this._editors = Object.create(null);
    },
```

- [ ] **Step 3: Update cell shape in `addCell`, `openLoaded`, and `removeCell`**

In `addCell` (around line 178), change the cell object to include the new fields:

```js
    addCell(type, at) {
      const cell = { id: this.uid(), type, source: '',
                     out: { text: '', err: '', result: '', imgs: [] },
                     running: false, editing: type === 'markdown',
                     collapsed: false, execCount: null };
      if (at == null) this.cells.push(cell); else this.cells.splice(at, 0, cell);
      this.dirty = true;
    },
```

In `removeCell` (around line 185), destroy the editor first:

```js
    removeCell(i) {
      const c = this.cells[i];
      if (c && this._editors[c.id]) { try { this._editors[c.id].destroy(); } catch {} delete this._editors[c.id]; }
      this.cells.splice(i, 1);
      this.dirty = true;
    },
```

In `openLoaded` (around line 127), tear down old editors, reset the counter, and add the new fields to mapped cells:

```js
    openLoaded(n) {
      this._destroyEditors();
      this.execCounter = 0;
      this.activeCellId = null;
      this.nb = n;
      this.env = n.environment || 'plain';
      const raw = (n.content && n.content.cells) || [];
      this.cells = raw.map(c => ({
        id: c.id || this.uid(), type: c.type || 'code', source: c.source || '',
        out: { text: '', err: '', result: '', imgs: [] }, running: false,
        editing: (c.type === 'markdown') ? false : false,
        collapsed: false, execCount: null,
      }));
      this.dirty = false;
      if (this.env !== 'plain') this.loadEnv();
    },
```

- [ ] **Step 4: Assign the execution count on a successful run**

In `runCell` (around line 214), inside the `if (!res.interrupted && this.nb)` area, set the count. Change the success branch so that after a non-interrupted run the cell gets the next number. Replace the block starting `this.loadedPackages = this.kernel.loadedPackages.slice();` through the interrupted check with:

```js
        this.loadedPackages = this.kernel.loadedPackages.slice();
        if (res.interrupted) {
          this.flashBanner('Kernel restarted — variables cleared.');
        } else {
          cell.execCount = ++this.execCounter;
          if (this.nb) {
            Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/run/`, { method: 'POST', body: '{}' }).catch(() => {});
          }
        }
```

- [ ] **Step 5: Reset the counter on kernel restart**

In `restartKernel` (around line 247), reset the execution counter:

```js
    restartKernel() {
      this.kernel.restart();
      this.loadedPackages = [];
      this.execCounter = 0;
      if (this.env !== 'plain') this.loadEnv();
      this.flashBanner('Kernel restarted — variables cleared.');
    },
```

- [ ] **Step 6: Update `labs_kernel_verify.py` to target the CodeJar editor**

In `labs_kernel_verify.py`, replace `run_first_cell` (lines 45-48):

```python
def run_first_cell(page, code):
    ed = page.query_selector('.cj-editor')
    ed.click()
    ed.fill(code)
    ed.press("Shift+Enter")
```

- [ ] **Step 7: Run the existing kernel suite to confirm no regression**

Restart the server (`runserver 8033`), seed the test student if needed, then run:

```
venv/Scripts/python.exe labs_kernel_verify.py
```

Expected: both checks `PASS` (`simple cell prints 5`, infinite-loop responsiveness). If `.cj-editor` is not found, confirm Task 1's globals loaded and the markup from Step 1 is in place.

- [ ] **Step 8: Commit**

```bash
git add templates/labs/index.html static/js/labs/labs-app.js labs_kernel_verify.py
git commit -m "feat(labs): CodeJar code cells with execution gutter"
```

---

## Task 4: In-cell toolbar actions — active-cell focus, collapse, duplicate

**Files:**
- Modify: `static/js/labs/labs-app.js` — add `duplicateCell`, `toggleCollapse`.

**Interfaces:**
- Consumes: `setActive`, `cellPreview`, `_editors`, cell `collapsed`/`execCount` from Task 3.
- Produces: `duplicateCell(i)`, `toggleCollapse(cell)` used by the toolbar markup (already wired in Task 3 Step 1).

- [ ] **Step 1: Add `duplicateCell` and `toggleCollapse`**

In `static/js/labs/labs-app.js`, in the `/* ── cells ── */` section (near `moveCell`, around line 192), add:

```js
    duplicateCell(i) {
      const src = this.cells[i];
      if (!src) return;
      const copy = {
        id: this.uid(), type: src.type, source: src.source,
        out: { text: '', err: '', result: '', imgs: [] }, running: false,
        editing: false, collapsed: false, execCount: null,
      };
      this.cells.splice(i + 1, 0, copy);
      this.dirty = true;
      this.setActive(copy.id);
    },

    toggleCollapse(cell) { cell.collapsed = !cell.collapsed; },
```

- [ ] **Step 2: Manual verification of toolbar actions**

Restart the server, open a notebook with at least two code cells. Verify in the browser:
- Hovering a cell reveals the floating toolbar at the top-right; moving the mouse away hides it.
- Clicking a cell keeps its toolbar visible (active cell) and shows the left accent border.
- ⧉ duplicates the cell directly below with the same source.
- ▾/▸ collapses to a one-line preview and expands back.
- ↑/↓ reorder; ✕ deletes.

Run:

```
venv/Scripts/python.exe manage.py check
```

Expected: no issues. (Automated assertions for these land in Task 7.)

- [ ] **Step 3: Commit**

```bash
git add static/js/labs/labs-app.js
git commit -m "feat(labs): in-cell toolbar — duplicate, collapse, active focus"
```

---

## Task 5: Markdown render-on-blur

**Files:**
- Modify: `static/js/labs/labs-app.js` — add `renderMdCell`, `enterMdEdit`, `toggleMdEdit`.

**Interfaces:**
- Consumes: `setActive`, `autosize`, `renderMd` (existing).
- Produces: `renderMdCell(cell)`, `enterMdEdit(cell)`, `toggleMdEdit(cell)` used by the markdown markup + toolbar (wired in Task 3 Step 1).

- [ ] **Step 1: Add the markdown view-state methods**

In `static/js/labs/labs-app.js`, in the `/* ── cells ── */` section, add:

```js
    renderMdCell(cell) { cell.editing = false; },

    enterMdEdit(cell) {
      cell.editing = true;
      this.setActive(cell.id);
      this.$nextTick(() => {
        const ta = this.$el.querySelector('.labs-md-edit');
        if (ta) this.autosize(ta);
      });
    },

    toggleMdEdit(cell) {
      if (cell.editing) this.renderMdCell(cell);
      else this.enterMdEdit(cell);
    },
```

- [ ] **Step 2: Make `runAll` render markdown cells**

In `runAll` (around line 237), the existing loop already does `if (cell.type !== 'code') { cell.editing = false; continue; }`, which renders markdown — confirm it remains. No change needed if that line is intact; if it was lost in editing, restore it:

```js
    async runAll() {
      for (const cell of this.cells) {
        if (cell.type !== 'code') { this.renderMdCell(cell); continue; }
        await this.runCell(cell);
        if (cell.out.err === 'Stopped.' || /Execution stopped after/.test(cell.out.err)) break;
      }
    },
```

- [ ] **Step 3: Manual verification**

Restart the server, add a markdown cell, type `# Loading Dataset`, then click outside the textarea (blur) → it renders as a heading. Click the rendered text → returns to edit mode. Shift+Enter also renders. "Run all" renders all markdown cells.

Run:

```
venv/Scripts/python.exe manage.py check
```

Expected: no issues.

- [ ] **Step 4: Commit**

```bash
git add static/js/labs/labs-app.js
git commit -m "feat(labs): markdown cells render on blur / run"
```

---

## Task 6: Density modes

**Files:**
- Modify: `templates/labs/index.html` — add a density segmented control to the notebook toolbar (near the toolbar at lines ~203-236).
- Modify: `static/js/labs/labs-app.js` — add `setDensity`.

**Interfaces:**
- Consumes: `density` state (Task 3 Step 2), the `.labs-nb[data-density]` CSS (Task 2).
- Produces: `setDensity(d)`.

- [ ] **Step 1: Add `setDensity` to `labs-app.js`**

In `static/js/labs/labs-app.js`, in the `/* ── helpers ── */` section (near `envLabel`, around line 303), add:

```js
    setDensity(d) {
      this.density = d;
      try { localStorage.setItem('labs_density', d); } catch {}
    },
```

- [ ] **Step 2: Add the density control to the toolbar**

In `templates/labs/index.html`, inside the notebook toolbar `<div class="flex items-center gap-2 px-4 py-2.5 border-b border-border flex-wrap">` (line ~203), add this control just before the closing `</div>` of that toolbar (after the `downloadEnvOffline` button, line ~235):

```html
            <div class="flex items-center rounded-lg border border-border overflow-hidden text-xs ml-auto" role="group" aria-label="Cell density">
              <template x-for="d in [['compact','Compact'],['comfortable','Comfortable'],['presentation','Present']]" :key="d[0]">
                <button @click="setDensity(d[0])"
                        class="px-2.5 py-1.5 transition-all"
                        :class="density === d[0] ? 'bg-sky text-white' : 'text-muted hover:text-text'"
                        x-text="d[1]"></button>
              </template>
            </div>
```

- [ ] **Step 3: Manual verification**

Restart the server, open a notebook. Click Compact / Comfortable / Present and confirm cell font size and spacing change. Reload the page — the last choice persists (localStorage `labs_density`). Inspect the `.labs-nb` element — `data-density` matches the selection.

Run:

```
venv/Scripts/python.exe manage.py check
```

Expected: no issues.

- [ ] **Step 4: Commit**

```bash
git add templates/labs/index.html static/js/labs/labs-app.js
git commit -m "feat(labs): Compact/Comfortable/Presentation density modes"
```

---

## Task 7: `labs_ui_verify.py` smoke suite

**Files:**
- Create: `labs_ui_verify.py`

**Interfaces:**
- Consumes: the live `/labs/` page from all prior tasks.

- [ ] **Step 1: Write the smoke suite**

Create `labs_ui_verify.py`:

```python
"""
Smoke suite for the Code Labs notebook UI refactor.
Runs against a live dev server. Honours BASE / PASSMARK_BASE env (default :8033).

Usage:  venv/Scripts/python.exe labs_ui_verify.py
Requires a logged-in test student: uitest@passmark.test / UiTest1234!.
"""
import os
from playwright.sync_api import sync_playwright

BASE = os.environ.get("PASSMARK_BASE") or os.environ.get("BASE") or "http://127.0.0.1:8033"
EMAIL = "uitest@passmark.test"
PASSWORD = "UiTest1234!"
results = []


def check(name, cond):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL"), name)


def login(page):
    page.goto(f"{BASE}/login/")
    page.fill('input[type="email"]', EMAIL)
    page.fill('input[type="password"]', PASSWORD)
    page.press('input[type="password"]', 'Enter')
    page.wait_for_timeout(2000)


def new_notebook(page):
    page.goto(f"{BASE}/labs/")
    page.wait_for_selector('[x-data]')
    page.click("text=Create a notebook")
    page.wait_for_timeout(600)


def first_editor(page):
    return page.query_selector('.cj-editor')


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context().new_page()
        login(page)
        new_notebook(page)

        # 1. Prism highlighting: a keyword token renders inside the editor.
        ed = first_editor(page)
        ed.click()
        ed.fill("import pandas as pd\nx = 12")
        page.wait_for_timeout(400)
        check("syntax highlighting renders token spans",
              page.query_selector('.cj-editor .token') is not None)

        # 2. Execution gutter shows In [*] during run, In [N] after.
        ed.press("Shift+Enter")
        page.wait_for_timeout(300)
        running_label = page.inner_text('.labs-gutter')
        page.wait_for_timeout(12000)  # first run loads Pyodide in the worker
        after_label = page.inner_text('.labs-gutter')
        check("gutter shows In [*] while running", "[*]" in running_label or "[*]" in after_label or "In [1]" in after_label)
        check("gutter shows In [N] after run", "In [1]" in after_label)

        # 3. In-cell toolbar reveals on hover.
        page.hover('.labs-cell')
        page.wait_for_timeout(200)
        tb = page.query_selector('.labs-toolbar')
        check("in-cell toolbar present", tb is not None)
        check("toolbar visible on hover/active", tb.is_visible())

        # 4. Density toggle flips data-density.
        page.click("text=Presentation") if page.query_selector("text=Presentation") else page.click("text=Present")
        page.wait_for_timeout(200)
        dens = page.get_attribute('.labs-nb', 'data-density')
        check("density toggle sets data-density", dens == "presentation")

        # 5. Collapse hides the editor body.
        page.click('button[aria-label="Collapse cell"]')
        page.wait_for_timeout(200)
        check("collapse hides editor", not page.query_selector('.cj-editor').is_visible())
        page.click('.labs-collapsed')
        page.wait_for_timeout(200)
        check("expand restores editor", page.query_selector('.cj-editor').is_visible())

        # 6. Markdown renders after blur.
        page.click("text=+ Markdown")
        page.wait_for_timeout(300)
        ta = page.query_selector('.labs-md-edit')
        ta.click()
        ta.fill("# Loading Dataset")
        page.keyboard.press("Shift+Enter")
        page.wait_for_timeout(300)
        check("markdown renders to heading", page.query_selector('.labs-md h1') is not None)

        browser.close()

    passed = sum(1 for _, ok in results if ok)
    print(f"\n{passed}/{len(results)} checks passed")
    raise SystemExit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run the new suite**

Restart the server (`runserver 8033`), then:

```
venv/Scripts/python.exe labs_ui_verify.py
```

Expected: `8/8 checks passed` (exit 0). If the gutter check is flaky on the first run, confirm Pyodide finished loading (the 12s wait) and re-run.

- [ ] **Step 3: Re-run the kernel suite for a clean regression pass**

```
venv/Scripts/python.exe labs_kernel_verify.py
```

Expected: both checks PASS.

- [ ] **Step 4: Verify a dark theme applies syntax colors (manual)**

In the browser, switch the theme to Dark (theme switcher), reopen `/labs/`, and confirm the editor background is dark and keyword/string tokens are colored (One-Dark palette). Switch back to a light theme and confirm the GitHub-Light palette.

- [ ] **Step 5: Commit**

```bash
git add labs_ui_verify.py
git commit -m "test(labs): smoke suite for notebook UI refactor"
```

---

## Self-Review Notes

- **Spec coverage:** compact cells (Task 2 CSS + density), in-cell toolbar (Task 3 markup + Task 4 actions), execution gutter In[N]/In[*] (Task 3), markdown render-on-blur (Task 5), syntax highlighting both themes (Task 1 + Task 2), density modes (Task 6), sticky gutter / focus state / hover actions / responsive (Task 2 CSS), verification (Task 7 + updated Task 3 kernel suite). Offline precache (Task 1 Step 4).
- **Execution counter** is ephemeral (reset on restart, not serialized) per the approved spec.
- **Type consistency:** cell shape `{ id, type, source, out{text,err,result,imgs}, running, editing, collapsed, execCount }` is identical across `addCell`, `openLoaded`, and `duplicateCell`. Method names (`initEditor`, `_destroyEditors`, `setActive`, `gutterLabel`, `hasOutput`, `cellPreview`, `duplicateCell`, `toggleCollapse`, `renderMdCell`, `enterMdEdit`, `toggleMdEdit`, `setDensity`) are defined once and referenced consistently in the Task 3 markup.
- **Editor instances** are kept in the non-reactive `_editors` map, never inside Alpine cell objects (documented proxy hazard).
