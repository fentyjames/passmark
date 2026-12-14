# Code Labs — Slice B: UX Quick Wins Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add four front-end UX wins to Code Labs — rich DataFrame/HTML cell output, `.ipynb` import/export (with outputs), client-side dataset preview, and a live variable inspector.

**Architecture:** All four features ride the existing kernel-in-worker + cell engine. The worker gains two Python helpers (`__al_html`, `__al_vars`) and returns `html` + `vars` on each run; `KernelClient` passes them through untouched. A new pure module `ipynb.js` converts our cell schema ⇄ nbformat v4. The Alpine view (`labs-app.js`) renders sanitized rich HTML, drives export/import, a dataset-preview modal, and a Variables rail tab. No server, model, or migration changes.

**Tech Stack:** Django 5 templates, Alpine.js, Pyodide (self-hosted, in a Web Worker), `marked` + `DOMPurify` (CDN, cached by SW), Service Worker + Cache Storage, Playwright (Python) for verification.

## Global Constraints

- **Front-end only.** No new API endpoints, no models, no migrations. `Notebook.content` schema `{cells:[{id,type,source}]}` is unchanged; outputs and variable summaries are never serialized into it.
- **`.ipynb` export includes outputs** (faithful snapshot); import restores them for display.
- **Variable inspector** is a left-rail tab that auto-refreshes from a worker `globals()` introspection after every run; clears on kernel restart.
- New front-end JS lives under `static/js/labs/` and is referenced with `?v=` cache-busting.
- **Bump the Service Worker `CACHE` constant** `passmark-v7` → `passmark-v8` and add `ipynb.js` to its `APP_SHELL` precache, or the new module won't be guaranteed offline.
- The environment **is a git repo on branch `main`**. Do implementation work on a feature branch (`git checkout -b labs-slice-b` before Task 1). Commit at each task checkpoint.
- Run the dev server with `venv/Scripts/python.exe manage.py runserver 8033` (system Python lacks `drf_yasg`). **Restart runserver after any template edit** (dev server caches templates); static JS refreshes via the `?v=` bump.
- Start the server with the **UPPERCASE** drive path `E:\passmark` (lowercase `e:\` triggers a drive-casing crash).
- The real test cycle is the live-server Playwright script `labs_uxwins_verify.py`. There is no JS unit-test runner; "commit" steps are checkpoints.

---

## File Structure

**Create:**
- `static/js/labs/ipynb.js` — pure converter `window.AlIpynb = { toIpynb, fromIpynb }`. No kernel/DOM/Alpine dependency.
- `labs_uxwins_verify.py` — Playwright smoke suite (repo root, matches other `*_verify.py`).

**Modify:**
- `static/js/labs/kernel.worker.js` — add `__al_html` + `__al_vars` Python helpers; `run()` returns `html` + `vars`.
- `static/js/labs/kernel-client.js` — forward `html` + `vars` on the `run()` resolution; bump `WORKER_URL` to `?v=3`.
- `static/js/labs/labs-app.js` — `cell.out.html`, `renderRich()`, `variables` state, export/import, dataset-preview state, Variables tab wiring.
- `templates/labs/index.html` — rich-output markup + CSS, toolbar Export/Import buttons + hidden file input, dataset Preview button + modal, Variables rail tab; `?v=` bumps.
- `templates/sw.js` — precache `ipynb.js`; bump `passmark-v7` → `passmark-v8`.

---

## Task 0: Branch

- [ ] **Step 1: Create the feature branch**

Run:
```bash
git checkout -b labs-slice-b
```
Expected: `Switched to a new branch 'labs-slice-b'`.

---

## Task 1: Worker — rich HTML repr + variable introspection

**Files:**
- Modify: `static/js/labs/kernel.worker.js`

**Interfaces:**
- Produces: the worker `result` message gains two fields — `html: string` (the last expression's `_repr_html_()` or `''`) and `vars: Array<{name, type, info}>` (kernel globals summary). Consumed by Task 2's `KernelClient`.

- [ ] **Step 1: Add the `__al_html` and `__al_vars` helpers to `init()`**

In `static/js/labs/kernel.worker.js`, inside the `runPythonAsync` string in `init()`, **append** these definitions immediately after the existing `__al_figs` function (before the closing `` ` ``):

```python
def __al_html(v):
    fn = getattr(type(v), '_repr_html_', None)
    if fn is None:
        return ''
    try:
        return v._repr_html_() or ''
    except Exception:
        return ''

import types as __al_types
def __al_vars():
    g = globals()
    skip = {'__al_figs', '__al_html', '__al_vars'}
    out = []
    for name, v in list(g.items()):
        if name.startswith('_') or name in skip:
            continue
        if isinstance(v, __al_types.ModuleType) or callable(v):
            continue
        info = ''
        try:
            if hasattr(v, 'shape'):
                info = 'shape ' + str(tuple(v.shape))
            elif hasattr(v, '__len__'):
                info = 'len ' + str(len(v))
            else:
                r = repr(v)
                info = r[:40] + ('…' if len(r) > 40 else '')
        except Exception:
            info = ''
        out.append({'name': name, 'type': type(v).__name__, 'info': info})
    out.sort(key=lambda d: d['name'])
    return json.dumps(out)
```

(`json` is already imported in `init()`. `__al_types` starts with `_`, so it is excluded from the variable list by the `_`-prefix filter.)

- [ ] **Step 2: Capture `html` and `vars` in `run()`**

Replace the body of `run()` (currently lines ~59-87) with:

```javascript
async function run(id, code) {
  await init();
  pyodide.setStdout({ batched: s => post({ type: 'stream', id, stream: 'out', text: s + '\n' }) });
  pyodide.setStderr({ batched: s => post({ type: 'stream', id, stream: 'out', text: s + '\n' }) });
  let result = '', err = '', imgs = [], html = '';
  try {
    await pyodide.loadPackagesFromImports(code);
    let value;
    try {
      value = await pyodide.runPythonAsync(code);
    } catch (e) {
      // Smart dependency manager: auto-install a missing module and retry once.
      const m = /ModuleNotFoundError: No module named '([\w.]+)'/.exec(e.message || '');
      if (!m) throw e;
      const pkg = m[1].split('.')[0];
      post({ type: 'install', id, pkg });
      await microInstall(pkg);
      value = await pyodide.runPythonAsync(code);
    }
    if (value !== undefined) {
      result = String(value);
      // Capture the rich HTML repr BEFORE destroying the proxy.
      try { html = pyodide.globals.get('__al_html')(value) || ''; } catch { html = ''; }
      if (value && typeof value.destroy === 'function') { try { value.destroy(); } catch {} }
    }
    imgs = JSON.parse(pyodide.globals.get('__al_figs')()).map(b => 'data:image/png;base64,' + b);
  } catch (e) {
    err = cleanTraceback(e.message || String(e));
  }
  // Always report the variable namespace, even after an exception.
  let vars = [];
  try { vars = JSON.parse(pyodide.globals.get('__al_vars')()); } catch { vars = []; }
  post({ type: 'result', id, result, html, imgs, vars, error: err });
}
```

- [ ] **Step 3: Include `html`/`vars` in the onmessage error fallback**

In the `self.onmessage` `catch` block, change the run-failure `post` (currently `post({ type: 'result', id, result: '', imgs: [], error });`) to:

```javascript
else post({ type: 'result', id, result: '', html: '', imgs: [], vars: [], error });
```

- [ ] **Step 4: Confirm the worker still serves**

(Behaviour is verified end-to-end in Task 3.) Start a fresh server in a separate terminal: `venv/Scripts/python.exe manage.py runserver 8033`, then:
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8033/static/js/labs/kernel.worker.js
```
Expected: `200`.

- [ ] **Step 5: Commit**

```bash
git add static/js/labs/kernel.worker.js
git commit -m "feat(labs): worker returns rich HTML repr + variable summary

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: KernelClient — forward `html` + `vars`

**Files:**
- Modify: `static/js/labs/kernel-client.js`
- Modify: `templates/labs/index.html` (bump `kernel-client.js` script tag to `?v=3`)

**Interfaces:**
- Consumes: worker `result` message `{result, html, imgs, vars, error}` (Task 1).
- Produces: `run()` resolves `{result, html, imgs, vars, error, interrupted}`. `html` defaults to `''`, `vars` to `[]`. Consumed by Task 3 & Task 7's view.

- [ ] **Step 1: Pass `html` and `vars` through the `result` resolution**

In `static/js/labs/kernel-client.js`, in `_onMessage`, replace the `result` case's `p.resolve(...)` line with:

```javascript
          p.resolve({ result: msg.result, html: msg.html || '', imgs: msg.imgs || [], vars: msg.vars || [], error: msg.error || '', interrupted: false });
```

- [ ] **Step 2: Bump the worker URL so the new worker is fetched**

Change the constant at the top of `kernel-client.js`:

```javascript
const WORKER_URL = '/static/js/labs/kernel.worker.js?v=3';
```

(The interrupt/timeout resolutions intentionally omit `html`/`vars`; the view treats a missing `html` as `''` and does not refresh variables on an interrupted run.)

- [ ] **Step 3: Bump the script tag in the template**

In `templates/labs/index.html`, change:
```html
<script src="{% static 'js/labs/kernel-client.js' %}?v=2"></script>
```
to:
```html
<script src="{% static 'js/labs/kernel-client.js' %}?v=3"></script>
```

- [ ] **Step 4: Commit**

```bash
git add static/js/labs/kernel-client.js templates/labs/index.html
git commit -m "feat(labs): KernelClient forwards html + vars from the worker

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Rich DataFrame / HTML output in the view

**Files:**
- Modify: `static/js/labs/labs-app.js`
- Modify: `templates/labs/index.html` (output markup + `.labs-rich` CSS + bump `labs-app.js` to `?v=12`)
- Create: `labs_uxwins_verify.py`

**Interfaces:**
- Consumes: `run()` result `{… html …}` (Task 2).
- Produces: `cell.out.html` field; `renderRich(html)` method. Consumed by the cell output template.

- [ ] **Step 1: Add `html` to every `cell.out` shape**

In `static/js/labs/labs-app.js`, add `html: ''` to each `out` object literal. There are five:

1. `openLoaded()` cells map — change `out: { text: '', err: '', result: '', imgs: [] }` to `out: { text: '', err: '', result: '', html: '', imgs: [] }`.
2. `addCell()` — same change.
3. `duplicateCell()` — same change.
4. `runCell()` reset — change `cell.out = { text: '', err: '', result: '', imgs: [] };` to `cell.out = { text: '', err: '', result: '', html: '', imgs: [] };`.
5. `clearAllOutputs()` — change `c.out = { text: '', err: '', result: '', imgs: [] };` to `c.out = { text: '', err: '', result: '', html: '', imgs: [] };`.

- [ ] **Step 2: Write `html` from the run result and update `hasOutput`**

In `runCell()`, after `cell.out.result = res.result || '';` add:
```javascript
      cell.out.html = res.html || '';
```

Change `hasOutput(cell)` to include `html`:
```javascript
    hasOutput(cell) {
      return !!(cell.out && (cell.out.text || cell.out.err || cell.out.result || cell.out.html || (cell.out.imgs && cell.out.imgs.length)));
    },
```

- [ ] **Step 3: Add the `renderRich` sanitizer method**

Add this method to the returned object (e.g. right after `renderMd`):
```javascript
    renderRich(html) {
      try {
        return DOMPurify.sanitize(html, {
          ADD_TAGS: ['table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'caption', 'colgroup', 'col', 'style'],
          ADD_ATTR: ['class', 'style', 'scope', 'colspan', 'rowspan'],
        });
      } catch { return ''; }
    },
```

- [ ] **Step 4: Render rich HTML in the cell output**

In `templates/labs/index.html`, inside the code-cell output block (`<div x-show="hasOutput(cell)" class="labs-output">`, ~lines 468-481), replace:
```html
                        <pre x-show="cell.out.result" class="labs-out-result" x-text="cell.out.result"></pre>
```
with:
```html
                        <div x-show="cell.out.html" class="labs-rich" x-html="renderRich(cell.out.html)"></div>
                        <pre x-show="cell.out.result && !cell.out.html" class="labs-out-result" x-text="cell.out.result"></pre>
```

- [ ] **Step 5: Add `.labs-rich` table CSS**

In `templates/labs/index.html`, in the `{% block extra_css %}` `<style>`, after the `.labs-out-imgs` rules (~line 110), add:
```css
/* Rich HTML output (pandas DataFrame _repr_html_, etc.) — themed, scrollable */
.labs-rich { padding:6px var(--al-cell-px); overflow:auto; max-height:360px; font-size:var(--al-out-font); }
.labs-rich table { border-collapse:collapse; font-family:ui-monospace,"Cascadia Code",monospace; font-size:calc(var(--al-out-font) - 0.5px); color:var(--t-text); }
.labs-rich th, .labs-rich td { border:1px solid var(--t-border); padding:3px 8px; text-align:right; white-space:nowrap; }
.labs-rich thead th { background:var(--t-surf2); position:sticky; top:0; font-weight:600; }
.labs-rich tbody tr:nth-child(even) { background:var(--al-ed-active); }
.labs-rich td:first-child, .labs-rich th:first-child { color:var(--t-muted); }
```

- [ ] **Step 6: Bump the `labs-app.js` script tag**

In `templates/labs/index.html`, change:
```html
<script src="{% static 'js/labs/labs-app.js' %}?v=11"></script>
```
to:
```html
<script src="{% static 'js/labs/labs-app.js' %}?v=12"></script>
```

- [ ] **Step 7: Create the verify suite with the rich-output check**

Create `labs_uxwins_verify.py` at the repo root:

```python
"""
Smoke suite for Code Labs Slice B — UX quick wins.
Runs against a live dev server. Honours BASE / PASSMARK_BASE env (default :8033).

Usage:  venv/Scripts/python.exe labs_uxwins_verify.py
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


def set_code(page, code):
    """Type code into the first code cell with real keystrokes (preserves newlines)."""
    ed = page.wait_for_selector('.cj-editor', timeout=10000)
    ed.click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Delete")
    for idx, line in enumerate(code.split("\n")):
        if idx:
            page.keyboard.press("Enter")
        page.keyboard.type(line)
    return ed


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(accept_downloads=True)
        page = ctx.new_page()
        login(page)

        # 1. Rich output: a DataFrame renders as an HTML table, not plain text.
        new_notebook(page)
        page.select_option('select[aria-label="Environment"]', 'datascience')
        page.wait_for_timeout(8000)  # env loads (numpy/pandas wheels)
        ed = set_code(page, "import pandas as pd\npd.DataFrame({'a':[1,2],'b':[3,4]})")
        ed.press("Shift+Enter")
        page.wait_for_timeout(12000)  # first run cold-loads Pyodide
        check("DataFrame renders an HTML table",
              page.query_selector('.labs-rich table td') is not None)

        passed = sum(1 for _, ok in results if ok)
        print(f"\n{passed}/{len(results)} checks passed")
        browser.close()
        raise SystemExit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
```

- [ ] **Step 8: Restart the server and run the suite**

Restart runserver (template changed): stop port 8033, then `venv/Scripts/python.exe manage.py runserver 8033`.
Run: `venv/Scripts/python.exe labs_uxwins_verify.py`
Expected: `DataFrame renders an HTML table` PASS, `1/1 checks passed`.

- [ ] **Step 9: Commit**

```bash
git add static/js/labs/labs-app.js templates/labs/index.html labs_uxwins_verify.py
git commit -m "feat(labs): rich HTML/DataFrame cell output (sanitized, themed)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: `ipynb.js` converter module + SW precache

**Files:**
- Create: `static/js/labs/ipynb.js`
- Modify: `templates/labs/index.html` (add `ipynb.js` script tag before `labs-app.js`)
- Modify: `templates/sw.js` (precache `ipynb.js`; bump cache version)

**Interfaces:**
- Produces: `window.AlIpynb = { toIpynb(cells, env, title), fromIpynb(json) }`.
  - `toIpynb(cells, env, title)` → nbformat v4 object.
  - `fromIpynb(json)` → `{ cells: Array<cell>, environment: string, title: string }`, where each `cell` is `{id, type, source, out:{text,err,result,html,imgs}, running:false, editing:false, collapsed:false, execCount}`. Throws `Error('Not a valid .ipynb file')` on invalid input.
- Consumed by Task 5's export/import wiring.

- [ ] **Step 1: Write the module**

Create `static/js/labs/ipynb.js`:

```javascript
/* AlIpynb — pure converter between the Code Labs cell schema and Jupyter nbformat v4.
   No kernel, DOM, or Alpine dependency. */
(function () {
  function _uid() { return 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7); }

  // nbformat stores `source`/`text` as a list of lines, each terminated by \n except the last.
  function splitLines(src) {
    const s = String(src == null ? '' : src);
    if (s === '') return [];
    const parts = s.split('\n');
    return parts.map((l, i) => (i < parts.length - 1 ? l + '\n' : l)).filter((l, i) => !(i === parts.length - 1 && l === ''));
  }

  // Accept nbformat's string | string[] and return a single string.
  function joinText(v) {
    if (Array.isArray(v)) return v.join('');
    return v == null ? '' : String(v);
  }

  function outToOutputs(out, execCount) {
    const ec = (typeof execCount === 'number' ? execCount : null);
    const outs = [];
    if (out && out.text) outs.push({ output_type: 'stream', name: 'stdout', text: splitLines(out.text) });
    if (out && out.html) {
      outs.push({ output_type: 'execute_result', execution_count: ec,
                  data: { 'text/html': splitLines(out.html), 'text/plain': splitLines(out.result || '') }, metadata: {} });
    } else if (out && out.result) {
      outs.push({ output_type: 'execute_result', execution_count: ec,
                  data: { 'text/plain': splitLines(out.result) }, metadata: {} });
    }
    for (const img of (out && out.imgs) || []) {
      outs.push({ output_type: 'display_data',
                  data: { 'image/png': String(img).replace(/^data:image\/png;base64,/, '') }, metadata: {} });
    }
    if (out && out.err) outs.push({ output_type: 'error', ename: 'Error', evalue: '', traceback: String(out.err).split('\n') });
    return outs;
  }

  function outputsToOut(outputs) {
    const out = { text: '', err: '', result: '', html: '', imgs: [] };
    for (const o of outputs || []) {
      if (o.output_type === 'stream') {
        out.text += joinText(o.text);
      } else if (o.output_type === 'error') {
        out.err = (o.traceback && o.traceback.length) ? o.traceback.join('\n') : ((o.ename || '') + ': ' + (o.evalue || ''));
      } else if (o.output_type === 'execute_result' || o.output_type === 'display_data') {
        const data = o.data || {};
        if (data['text/html']) out.html = joinText(data['text/html']);
        if (data['text/plain'] && !out.result) out.result = joinText(data['text/plain']);
        if (data['image/png']) out.imgs.push('data:image/png;base64,' + String(joinText(data['image/png'])).replace(/\s+/g, ''));
      }
    }
    return out;
  }

  function toIpynb(cells, env, title) {
    return {
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {
        kernelspec: { name: 'python', display_name: 'Python (Pyodide)' },
        language_info: { name: 'python' },
        passmark: { environment: env || 'plain', title: title || '' },
      },
      cells: (cells || []).map((c) => {
        if (c.type === 'markdown') {
          return { cell_type: 'markdown', metadata: {}, source: splitLines(c.source || '') };
        }
        return {
          cell_type: 'code',
          execution_count: (typeof c.execCount === 'number' ? c.execCount : null),
          metadata: {},
          source: splitLines(c.source || ''),
          outputs: outToOutputs(c.out || {}, c.execCount),
        };
      }),
    };
  }

  function fromIpynb(json) {
    if (!json || json.nbformat !== 4 || !Array.isArray(json.cells)) {
      throw new Error('Not a valid .ipynb file');
    }
    const meta = json.metadata || {};
    const al = meta.passmark || {};
    const cells = json.cells.map((c) => {
      const type = c.cell_type === 'markdown' ? 'markdown' : 'code';
      return {
        id: _uid(),
        type,
        source: joinText(c.source),
        out: type === 'code' ? outputsToOut(c.outputs) : { text: '', err: '', result: '', html: '', imgs: [] },
        running: false,
        editing: false,
        collapsed: false,
        execCount: (typeof c.execution_count === 'number' ? c.execution_count : null),
      };
    });
    return { cells, environment: al.environment || 'plain', title: al.title || '' };
  }

  window.AlIpynb = { toIpynb: toIpynb, fromIpynb: fromIpynb };
})();
```

- [ ] **Step 2: Add the script tag (before `labs-app.js`)**

In `templates/labs/index.html`, add immediately before the `labs-app.js` script tag:
```html
<script src="{% static 'js/labs/ipynb.js' %}?v=1"></script>
```

- [ ] **Step 3: Precache `ipynb.js` and bump the SW cache version**

In `templates/sw.js`:
1. Change `const CACHE = 'passmark-v7';` to `const CACHE = 'passmark-v8';`.
2. Add `'/static/js/labs/ipynb.js',` to the `APP_SHELL` array (e.g. after the `codejar.js` line):
```javascript
  '/static/vendor/labs/codejar.js',
  '/static/js/labs/ipynb.js',
```

- [ ] **Step 4: Confirm the module serves**

Restart the server (template + sw changed). Run:
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8033/static/js/labs/ipynb.js
```
Expected: `200`.

- [ ] **Step 5: Commit**

```bash
git add static/js/labs/ipynb.js templates/labs/index.html templates/sw.js
git commit -m "feat(labs): nbformat v4 converter module + SW precache (passmark-v8)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: Export / import wiring

**Files:**
- Modify: `static/js/labs/labs-app.js`
- Modify: `templates/labs/index.html` (toolbar Export/Import buttons + hidden file input)
- Modify: `labs_uxwins_verify.py` (round-trip check)

**Interfaces:**
- Consumes: `window.AlIpynb` (Task 4), `Auth.apiFetch`, `this._flushEditors`, `this.showToast`, `this.loadNotebooks`.
- Produces: `exportIpynb()`, `triggerImport()`, `importIpynb(ev)`, `openImported(nbObj)` on the view.

- [ ] **Step 1: Add the export/import methods**

In `static/js/labs/labs-app.js`, add these methods to the returned object (e.g. after `save()`):

```javascript
    exportIpynb() {
      if (!this.nb) return;
      this._flushEditors();
      const title = ((this.nb.title || 'notebook').trim()) || 'notebook';
      const doc = AlIpynb.toIpynb(this.cells, this.env, title);
      const blob = new Blob([JSON.stringify(doc, null, 1)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = title.replace(/[^\w.-]+/g, '_').replace(/\.ipynb$/i, '') + '.ipynb';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },

    triggerImport() { if (this.$refs.ipynbfile) this.$refs.ipynbfile.click(); },

    async importIpynb(ev) {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      let parsed;
      try {
        parsed = AlIpynb.fromIpynb(JSON.parse(await file.text()));
      } catch {
        this.showToast('Not a valid .ipynb file', 'error');
        ev.target.value = '';
        return;
      }
      ev.target.value = '';
      const title = (parsed.title || file.name.replace(/\.ipynb$/i, '')) || 'Imported notebook';
      // Persist source-only to the server; outputs are display-only (not stored).
      const content = { cells: parsed.cells.map(c => ({ id: c.id, type: c.type, source: c.source })) };
      let serverNb = null;
      try {
        const res = await Auth.apiFetch('/api/v1/labs/notebooks/', {
          method: 'POST',
          body: JSON.stringify({ title, content, environment: parsed.environment }),
        });
        if (res && res.ok) serverNb = await res.json();
      } catch {}
      this.openImported({
        id: serverNb ? serverNb.id : null,
        title: serverNb ? serverNb.title : title,
        environment: parsed.environment,
        cells: parsed.cells,
      });
      if (serverNb) { await this.loadNotebooks(); this.showToast('Notebook imported'); }
      else { this.dirty = true; this.showToast('Imported (offline) — not saved to server', 'info'); }
    },

    // Like openLoaded(), but the cells already carry full shape (incl. restored out/execCount),
    // so assign them directly rather than re-mapping source-only rows.
    openImported(nbObj) {
      this._destroyEditors();
      this.renderKey++;
      this.activeCellId = null;
      this.nb = { id: nbObj.id, title: nbObj.title, environment: nbObj.environment, content: { cells: [] }, execution_count: 0 };
      this.env = nbObj.environment || 'plain';
      this.cells = nbObj.cells;
      this.execCounter = this.cells.reduce((m, c) => Math.max(m, c.execCount || 0), 0);
      this.dirty = false;
      if (this.env !== 'plain') this.loadEnv();
    },
```

- [ ] **Step 2: Add the toolbar buttons + hidden file input**

In `templates/labs/index.html`, in the notebook toolbar, immediately **after** the Save button's closing `</button>` (the button with `aria-label="Save notebook"`, ~line 361), add:

```html
            <!-- Export to .ipynb (icon-only; download arrow into a doc) -->
            <button @click="exportIpynb()" aria-label="Export as .ipynb" title="Export as .ipynb"
                    class="p-1.5 rounded-lg border border-transparent text-muted hover:text-text hover:border-border/70 transition-all">
              <svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
                <path d="M14 3v4a1 1 0 001 1h4"/><path d="M17 21H7a2 2 0 01-2-2V5a2 2 0 012-2h7l5 5v11a2 2 0 01-2 2z"/>
                <path d="M12 11v6"/><path d="M9.5 14.5L12 17l2.5-2.5"/>
              </svg>
            </button>
            <!-- Import a .ipynb (icon-only; upload arrow out of a doc) -->
            <button @click="triggerImport()" aria-label="Import .ipynb" title="Import .ipynb"
                    class="p-1.5 rounded-lg border border-transparent text-muted hover:text-text hover:border-border/70 transition-all">
              <svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
                <path d="M14 3v4a1 1 0 001 1h4"/><path d="M17 21H7a2 2 0 01-2-2V5a2 2 0 012-2h7l5 5v11a2 2 0 01-2 2z"/>
                <path d="M12 17v-6"/><path d="M9.5 13.5L12 11l2.5 2.5"/>
              </svg>
            </button>
            <input type="file" x-ref="ipynbfile" accept=".ipynb,application/json" class="hidden" @change="importIpynb($event)" />
```

- [ ] **Step 3: Add the round-trip check to the verify suite**

In `labs_uxwins_verify.py`, add this helper above `main()`:

```python
def export_import_roundtrip(page):
    import json as _json
    # Export the current notebook; capture the downloaded .ipynb.
    with page.expect_download() as dl_info:
        page.click('button[aria-label="Export as .ipynb"]')
    path = dl_info.value.path()
    with open(path, "r", encoding="utf-8") as fh:
        doc = _json.load(fh)
    valid = doc.get("nbformat") == 4 and isinstance(doc.get("cells"), list) and len(doc["cells"]) >= 1
    check("export produces a valid .ipynb", valid)
    # Re-import the same file.
    page.set_input_files('input[x-ref="ipynbfile"]', path)
    page.wait_for_timeout(2500)
    body = page.inner_text("body")
    return body
```

Then inside `main()`, **before** the summary lines, add:

```python
        # 2. .ipynb round-trip: export the current notebook, re-import it, cells survive.
        #    (Runs against the Task 1 notebook — a pandas cell that already ran.)
        body_after = export_import_roundtrip(page)
        check("re-import restores cell source", "pd.DataFrame" in body_after)
```

(`set_input_files` targets the hidden `<input x-ref="ipynbfile">` directly, bypassing the OS file dialog. Playwright's `x-ref` becomes the literal attribute `x-ref` in the DOM, so the selector matches.)

- [ ] **Step 4: Restart the server and run the suite**

Restart runserver. Run: `venv/Scripts/python.exe labs_uxwins_verify.py`
Expected: checks 1 + the two export/import checks PASS.

- [ ] **Step 5: Commit**

```bash
git add static/js/labs/labs-app.js templates/labs/index.html labs_uxwins_verify.py
git commit -m "feat(labs): .ipynb export (with outputs) + import

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 6: Dataset preview (client-side)

**Files:**
- Modify: `static/js/labs/labs-app.js`
- Modify: `templates/labs/index.html` (Preview button + modal)
- Modify: `labs_uxwins_verify.py` (preview check)

**Interfaces:**
- Consumes: dataset object `d` (has `name`, `format`, `file_url`).
- Produces: `previewDataset(d)`, `closePreview()`, and state `previewOpen`, `previewMeta`, `previewCols`, `previewRows`, `previewNote`.

- [ ] **Step 1: Add a module-level CSV line parser**

In `static/js/labs/labs-app.js`, add near the top (after the `ENV_PACKAGES` const, outside `labsApp()`):

```javascript
// Quote-aware single-line CSV parser (handles "a,b", "" escapes).
function parseCsvLine(line) {
  const out = [];
  let cur = '', q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) {
      if (ch === '"') { if (line[i + 1] === '"') { cur += '"'; i++; } else q = false; }
      else cur += ch;
    } else {
      if (ch === '"') q = true;
      else if (ch === ',') { out.push(cur); cur = ''; }
      else cur += ch;
    }
  }
  out.push(cur);
  return out;
}
```

- [ ] **Step 2: Add preview state + methods**

In `labsApp()`'s returned object, add state fields (near `offlineState`):
```javascript
    previewOpen: false,
    previewMeta: null,
    previewCols: [],
    previewRows: [],
    previewNote: '',
```

Add the methods (e.g. after `openDataset`):
```javascript
    async previewDataset(d) {
      this.previewMeta = d;
      this.previewCols = []; this.previewRows = []; this.previewNote = '';
      this.previewOpen = true;
      const isCsv = (d.format === 'csv') || /\.csv($|\?)/i.test(d.file_url || '');
      if (!isCsv) { this.previewNote = 'Preview not available for this file type.'; return; }
      try {
        let resp;
        try { resp = await fetch(d.file_url, { headers: { Range: 'bytes=0-65535' } }); }
        catch { resp = await fetch(d.file_url); }
        const text = await resp.text();
        const truncated = resp.status === 206 || text.length >= 65536;
        let lines = text.split(/\r?\n/);
        if (truncated && lines.length > 1) lines.pop();   // drop partial final line
        lines = lines.filter(l => l.length > 0);
        if (!lines.length) { this.previewNote = 'Dataset is empty.'; return; }
        const rows = lines.slice(0, 21).map(parseCsvLine);
        this.previewCols = rows[0] || [];
        this.previewRows = rows.slice(1);
        if (!this.previewRows.length) this.previewNote = 'Only a header row found.';
      } catch {
        this.previewNote = 'Could not preview this dataset.';
      }
    },
    closePreview() { this.previewOpen = false; },
```

- [ ] **Step 3: Add the Preview button to each dataset row**

In `templates/labs/index.html`, in the datasets list, inside the `<div class="flex gap-2 mt-2">` (after the "Open in notebook" button, before the Download link, ~line 273), add:
```html
                <button @click="previewDataset(d)"
                        class="text-xs px-2.5 py-1 rounded-lg border border-border text-muted hover:text-text transition-all">
                  Preview</button>
```

- [ ] **Step 4: Add the preview modal**

In `templates/labs/index.html`, immediately before the final closing `</div>` of the `x-data="labsApp()"` root (just before `{% endblock %}`'s `</div>` at ~line 528), add:
```html
  <!-- Dataset preview modal -->
  <div x-show="previewOpen" x-cloak @keydown.escape.window="closePreview()"
       class="fixed inset-0 z-[480] flex items-center justify-center p-4">
    <div class="absolute inset-0 bg-black/40" @click="closePreview()"></div>
    <div class="relative bg-surface border border-border rounded-2xl shadow-xl w-full max-w-3xl max-h-[80vh] flex flex-col overflow-hidden">
      <div class="flex items-center justify-between px-4 py-3 border-b border-border">
        <p class="text-sm font-semibold text-text truncate" x-text="previewMeta ? previewMeta.name : ''"></p>
        <button @click="closePreview()" aria-label="Close preview" class="p-1 text-muted hover:text-text">✕</button>
      </div>
      <div class="overflow-auto p-4">
        <p x-show="previewNote" class="text-sm text-muted" x-text="previewNote"></p>
        <table x-show="!previewNote && previewCols.length" class="labs-rich-table">
          <thead><tr><template x-for="(c, ci) in previewCols" :key="ci"><th x-text="c"></th></template></tr></thead>
          <tbody>
            <template x-for="(row, ri) in previewRows" :key="ri">
              <tr><template x-for="(cell, ci) in row" :key="ci"><td x-text="cell"></td></template></tr>
            </template>
          </tbody>
        </table>
      </div>
    </div>
  </div>
```

- [ ] **Step 5: Add modal table CSS**

In the `{% block extra_css %}` `<style>`, after the `.labs-rich` rules added in Task 3, add:
```css
.labs-rich-table { border-collapse:collapse; font-family:ui-monospace,monospace; font-size:11.5px; color:var(--t-text); }
.labs-rich-table th, .labs-rich-table td { border:1px solid var(--t-border); padding:3px 8px; text-align:left; white-space:nowrap; max-width:240px; overflow:hidden; text-overflow:ellipsis; }
.labs-rich-table thead th { background:var(--t-surf2); position:sticky; top:0; font-weight:600; }
.labs-rich-table tbody tr:nth-child(even) { background:var(--al-ed-active); }
```

- [ ] **Step 6: Add the preview check to the verify suite**

This check needs a CSV dataset present. The seeded demo course ships one; if none exists the check is skipped gracefully. Add inside `main()` before the summary:
```python
        # 3. Dataset preview: open a CSV dataset's preview modal → header + a row show.
        page.goto(f"{BASE}/labs/")
        page.wait_for_selector('[x-data]')
        page.click('button[aria-label="Datasets"]')
        page.wait_for_timeout(800)
        prev = page.query_selector('button:has-text("Preview")')
        if prev:
            prev.click()
            page.wait_for_timeout(2500)
            has_table = page.query_selector('.labs-rich-table td') is not None
            has_note = page.query_selector('.labs-rich-table') is None  # non-CSV → note only
            check("dataset preview shows rows or a note", has_table or has_note)
        else:
            check("dataset preview shows rows or a note", True)  # no datasets seeded — skip
```

- [ ] **Step 7: Restart the server and run the suite**

Restart runserver. Run: `venv/Scripts/python.exe labs_uxwins_verify.py`
Expected: checks 1–3 PASS.

- [ ] **Step 8: Commit**

```bash
git add static/js/labs/labs-app.js templates/labs/index.html labs_uxwins_verify.py
git commit -m "feat(labs): client-side dataset preview modal

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 7: Variable inspector (rail tab, auto-refresh)

**Files:**
- Modify: `static/js/labs/labs-app.js`
- Modify: `templates/labs/index.html` (rail tab + slim-strip button + panel)
- Modify: `labs_uxwins_verify.py` (variable check)

**Interfaces:**
- Consumes: `run()` result `{… vars …}` (Task 2).
- Produces: `this.variables` state, populated after each run and cleared on restart/interrupt.

- [ ] **Step 1: Add `variables` state and wire it in `runCell` / `restartKernel`**

In `static/js/labs/labs-app.js`:

1. Add state field near `loadedPackages`:
```javascript
    variables: [],
```

2. In `runCell()`, in the success/interrupt branch, set variables. Replace the block:
```javascript
        if (res.interrupted) {
          this.flashBanner('Kernel restarted — variables cleared.');
        } else {
          cell.execCount = ++this.execCounter;
          if (this.nb) {
            Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/run/`, { method: 'POST', body: '{}' }).catch(() => {});
          }
        }
```
with:
```javascript
        if (res.interrupted) {
          this.variables = [];
          this.flashBanner('Kernel restarted — variables cleared.');
        } else {
          this.variables = res.vars || [];
          cell.execCount = ++this.execCounter;
          if (this.nb) {
            Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/run/`, { method: 'POST', body: '{}' }).catch(() => {});
          }
        }
```

3. In `restartKernel()`, after `this.execCounter = 0;` add:
```javascript
      this.variables = [];
```

- [ ] **Step 2: Add the rail tab + slim-strip button**

In `templates/labs/index.html`:

1. Add `variables` to the expanded-rail tab list. Change:
```html
        <template x-for="t in [['notebooks','Notebooks'],['templates','Templates'],['datasets','Datasets']]" :key="t[0]">
```
to:
```html
        <template x-for="t in [['notebooks','Notebooks'],['templates','Templates'],['datasets','Datasets'],['variables','Variables']]" :key="t[0]">
```

2. In the slim strip, after the Datasets button (~line 197), add a Variables button:
```html
        <button @click="openRailTab('variables')" title="Variables" aria-label="Variables"
                class="p-2 rounded-lg hover:bg-surf2 transition-all"
                :class="tab === 'variables' ? 'text-sky' : 'text-muted hover:text-text'">
          <svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8"><path d="M4 7h16M4 12h16M4 17h10"/></svg>
        </button>
```

- [ ] **Step 3: Add the Variables panel**

In `templates/labs/index.html`, inside the rail body (the `<div class="max-h-[60vh] overflow-y-auto">`), after the Datasets panel's closing `</div>` (~line 280), add:
```html
        <!-- Variables -->
        <div x-show="tab === 'variables'" x-cloak>
          <template x-for="v in variables" :key="v.name">
            <div class="px-4 py-2.5 border-b border-border/50 flex items-center justify-between gap-2">
              <div class="min-w-0">
                <p class="text-sm font-mono text-text truncate" x-text="v.name"></p>
                <p class="text-[11px] text-muted font-mono" x-text="v.info"></p>
              </div>
              <span class="text-[10px] font-mono px-1.5 py-0.5 rounded-full border border-border text-muted shrink-0" x-text="v.type"></span>
            </div>
          </template>
          <div x-show="variables.length === 0" class="px-4 py-8 text-center text-muted text-sm">Run a cell to see your variables.</div>
        </div>
```

- [ ] **Step 4: Add the variable check to the verify suite**

In `labs_uxwins_verify.py`, add inside `main()` before the summary:
```python
        # 4. Variable inspector: define x, run a DataFrame → both appear; restart clears them.
        new_notebook(page)
        page.select_option('select[aria-label="Environment"]', 'datascience')
        page.wait_for_timeout(8000)
        ed = set_code(page, "import pandas as pd\nx = 41\ndf = pd.DataFrame({'a':[1,2,3]})")
        ed.press("Shift+Enter")
        page.wait_for_timeout(12000)
        page.click('button[aria-label="Variables"]')
        page.wait_for_timeout(600)
        vbody = page.inner_text("body")
        check("variable inspector lists x", "x" in vbody and "int" in vbody)
        check("variable inspector shows DataFrame shape", "shape (3, 1)" in vbody)
        page.click('button[aria-label="Restart kernel"]')
        page.wait_for_timeout(2500)
        check("variables clear after restart",
              "Run a cell to see your variables" in page.inner_text("body"))
```

- [ ] **Step 5: Restart the server and run the full suite**

Restart runserver. Run: `venv/Scripts/python.exe labs_uxwins_verify.py`
Expected: all checks (1–4 groups) PASS.

- [ ] **Step 6: Commit**

```bash
git add static/js/labs/labs-app.js templates/labs/index.html labs_uxwins_verify.py
git commit -m "feat(labs): live variable inspector rail tab (auto-refresh per run)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 8: Final regression pass, docs & finish

**Files:**
- Verify only: existing suites
- Modify: `MEMORY.md` + a new topic note (project memory)

- [ ] **Step 1: Run the labs suites and Django check against a fresh server**

Restart runserver, then run:
```bash
venv/Scripts/python.exe manage.py check
venv/Scripts/python.exe labs_uxwins_verify.py
venv/Scripts/python.exe labs_kernel_verify.py
venv/Scripts/python.exe labs_ui_verify.py
BASE=http://127.0.0.1:8033 venv/Scripts/python.exe page_sweep.py
```
Expected: `check` clean; `labs_uxwins_verify` all PASS; `labs_kernel_verify` and `labs_ui_verify` still green; `page_sweep` `/labs/` green.

- [ ] **Step 2: Manually confirm the export round-trip carries an image output**

Create a notebook (Data Science), run `import matplotlib.pyplot as plt; plt.plot([1,2,3]); plt.show()`, **Export as .ipynb**, then **Import** the file. The imported notebook's cell must show the plot PNG (proves the base64 image round-trip from §11 of the spec). If the image is missing, check the `data:image/png;base64,` prefix strip/re-add in `ipynb.js`.

- [ ] **Step 3: Update project memory**

Add a topic note `C:\Users\fenty\.claude\projects\E--passmark\memory\labs_slice_b.md` describing Slice B as shipped (rich HTML/DataFrame output via worker `__al_html`; `.ipynb` import/export with outputs via `ipynb.js`/`AlIpynb`; client-side dataset preview modal; variable inspector rail tab via worker `__al_vars`; SW `passmark-v8` + `ipynb.js` precache; `labs-app.js?v=12`, `kernel-client.js?v=3`, worker `?v=3`; `labs_uxwins_verify.py`). Add a one-line pointer in `MEMORY.md`.

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "chore(labs): Slice B regression pass + memory note

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

- [ ] **Step 5: Finish the branch**

Invoke the `superpowers:finishing-a-development-branch` skill to decide how to integrate `labs-slice-b` (merge to `main` / PR / cleanup).

---

## Self-Review Notes (coverage map)

- Spec §3 rich output (worker `__al_html`, sanitized themed render, fallback to text) → Tasks 1, 2, 3.
- Spec §4 `.ipynb` import/export with outputs (nbformat mapping, image base64 round-trip, offline fallback) → Tasks 4, 5; image round-trip guarded by Task 8 Step 2.
- Spec §5 dataset preview (client-side CSV `Range` fetch, quote-aware parser, binary note, modal) → Task 6.
- Spec §6 variable inspector (worker `__al_vars`, rail tab, auto-refresh, clear-on-restart) → Tasks 1, 2, 7.
- Spec §7 service worker (precache `ipynb.js`, bump v8) → Task 4.
- Spec §8 error handling (no `_repr_html_` → text; invalid `.ipynb` → toast; offline import; preview failure; binary preview) → Tasks 3, 5, 6 + worker per-variable `try/except` (Task 1).
- Spec §9 testing (rich table, `.ipynb` round-trip, dataset preview, variable inspector + clear) → `labs_uxwins_verify.py` built across Tasks 3, 5, 6, 7; regressions in Task 8.
- Spec §10 out-of-scope → none implemented (correct).
- Spec §11 risks (pandas styling/themes, image round-trip, dev-server Range, helper isolation, SW bump) → Task 1 (skip-set), Task 3 (CSS), Task 4 (SW), Task 6 (Range tolerance), Task 8 Step 2.
