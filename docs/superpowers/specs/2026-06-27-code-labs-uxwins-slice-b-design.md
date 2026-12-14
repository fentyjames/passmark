# Code Labs — Slice B: UX Quick Wins (Design)

> Status: Approved design, ready for implementation planning.
> Date: 2026-06-27
> Scope: Second buildable slice of the Code Labs improvement program. Builds directly on
> Slice A (kernel-in-worker, self-hosted offline Pyodide) and the 2026-06-27 notebook UI
> refactor (CodeJar + Prism, execution gutter, density modes).

---

## 1. Problem & Motivation

Code Labs now runs Pyodide off the main thread with a polished, JupyterLab-like cell UI. But
the day-to-day data-science experience still has rough edges that the roadmap (Slice A spec §9)
flagged as "UX quick wins":

1. **DataFrames print as plain text.** `df.head()` currently renders through the cell's
   `result` as a monospace `repr()` — unreadable for anything wider than a few columns. Jupyter
   users expect a real HTML table.
2. **No interoperability.** Notebooks live only in our `{cells:[…]}` schema. A student can't take
   work home as a `.ipynb`, submit one, or open an existing Jupyter notebook in the lab.
3. **Datasets are opaque before use.** To see what's in a dataset a student must mount it and run
   `pd.read_csv(...).head()`. There's no way to peek at the columns/rows first.
4. **No variable visibility.** After a run there's no at-a-glance view of what's defined in the
   kernel — name, type, shape — so students lose track of state, especially after a restart.

This slice closes all four. Every feature rides the **existing** worker + cell engine; there are
**no server, model, or migration changes** and nothing depends on network access.

### Design decisions (locked during brainstorming)

- **Backend scope:** *Front-end only.* No new API surface, no migrations. Dataset preview parses
  CSVs client-side. Keeps the slice tight and fully offline-capable, consistent with Slice A's
  "no model changes" discipline.
- **`.ipynb` export fidelity:** *Include outputs.* The exported file is a faithful snapshot
  (source + rendered text/HTML/image outputs) — viewable on GitHub/nbviewer and submittable
  without re-running.
- **Variable inspector placement:** *Left-rail tab, auto-refresh after each run.* A "Variables"
  tab alongside Notebooks/Templates/Datasets; the worker introspects globals after every run.

---

## 2. Architecture

Four features, all front-end, sharing the established module boundaries. Pyodide stays in the
worker; the view never touches it directly.

```
static/js/labs/kernel.worker.js   ← + __al_html(value), __al_vars(); run() returns html + vars
static/js/labs/kernel-client.js   ← passes html + vars through run() (no logic)
static/js/labs/ipynb.js  (NEW)    ← pure converter: AlIpynb.toIpynb / fromIpynb
static/js/labs/labs-app.js        ← rich-output render, export/import, preview modal, Variables tab
templates/labs/index.html         ← toolbar buttons, preview modal, Variables tab, rich-output CSS
templates/sw.js                   ← precache ipynb.js; bump passmark-v7 → v8
```

**No model or migration changes.** `Notebook.content` schema `{cells:[{id,type,source}]}` is
unchanged; ephemeral run outputs and variable summaries are never serialized into it.

### Module boundaries

| Module | Responsibility | Depends on | Does NOT |
|---|---|---|---|
| `kernel.worker.js` | Add `__al_html`/`__al_vars` Python helpers; include `html` + `vars` in the run result | Pyodide | Know about Alpine, the DOM, nbformat |
| `kernel-client.js` | Forward `html` + `vars` on the run promise resolution | worker protocol | Add logic to either field |
| `ipynb.js` | Convert cells ⇄ nbformat v4 (with outputs) | nothing | Touch the kernel, DOM, or Alpine |
| `labs-app.js` | Render rich HTML output (sanitized), drive export/import, dataset preview, Variables tab | `KernelClient`, `ipynb.js`, `marked`, `DOMPurify`, `Auth` | Run Python directly |

---

## 3. Feature 1 — Rich DataFrame / HTML output

### Worker (`kernel.worker.js`)
Add a Python helper installed at `init()` time (next to `__al_figs`):

```python
def __al_html(v):
    if v is None:
        return ''
    fn = getattr(type(v), '_repr_html_', None)
    if fn is None:
        return ''
    try:
        return v._repr_html_() or ''
    except Exception:
        return ''
```

In `run()`, after obtaining `value`, capture HTML **before** destroying the proxy:

```javascript
if (value !== undefined) {
  result = String(value);
  try { html = pyodide.globals.get('__al_html')(value); } catch {}
  if (value && typeof value.destroy === 'function') { try { value.destroy(); } catch {} }
}
```

The result message gains `html`: `post({type:'result', id, result, html, imgs, error})`.

### Client (`kernel-client.js`)
`_onMessage` `result` branch and the interrupt/timeout resolutions include `html` (default `''`)
on the resolved object — pure pass-through.

### View (`labs-app.js` + `index.html`)
`cell.out` gains an `html` field. Render order in the output area: stdout text → **rich HTML (if
present) else plain `result` text** → images → error. HTML is sanitized:

```javascript
renderRich(html) {
  try {
    return DOMPurify.sanitize(html, {
      ADD_TAGS: ['table','thead','tbody','tfoot','tr','th','td','caption','colgroup','col','style'],
      ADD_ATTR: ['class','style','scope','colspan','rowspan'],
    });
  } catch { return ''; }
}
```

A `.labs-rich` wrapper provides themed table CSS (borders, header background, zebra rows, scroll
on overflow) using the existing `--t-*` theme variables, so pandas tables read well under light,
dark, and contrast themes. `clearAllOutputs()` and the per-run reset clear `html` too.

**Out of scope:** `IPython.display`-style explicit display and rich reprs for objects without
`_repr_html_` (deferred). Only the last-expression value is inspected, matching current `result`
semantics.

---

## 4. Feature 2 — `.ipynb` import/export (with outputs)

New pure module `static/js/labs/ipynb.js` exposing `window.AlIpynb`.

### `toIpynb(cells, env, title)` → nbformat v4 object

```
{
  nbformat: 4, nbformat_minor: 5,
  metadata: {
    kernelspec: { name: 'python', display_name: 'Python (Pyodide)' },
    language_info: { name: 'python' },
    passmark: { environment: env }
  },
  cells: [ … ]
}
```

Per cell (source is split to a list of newline-terminated lines, nbformat convention):
- **markdown** → `{cell_type:'markdown', metadata:{}, source}`
- **code** → `{cell_type:'code', execution_count: cell.execCount ?? null, metadata:{}, source, outputs}` where `outputs` is built from `cell.out`:
  - `out.text` → `{output_type:'stream', name:'stdout', text}`
  - `out.html` → `{output_type:'execute_result', execution_count, data:{'text/html': html, 'text/plain': out.result||''}, metadata:{}}`
  - else `out.result` → `{output_type:'execute_result', execution_count, data:{'text/plain': out.result}, metadata:{}}`
  - each `out.imgs[i]` (a `data:image/png;base64,…` URL) → `{output_type:'display_data', data:{'image/png': <b64-only>}, metadata:{}}`
  - `out.err` → `{output_type:'error', ename:'Error', evalue:'', traceback: <lines>}`

Export downloads `<sanitized title>.ipynb` via a `Blob` + object URL (revoked after click).

### `fromIpynb(json)` → `{ cells, environment, title }`
Validates `json.nbformat === 4` (reject otherwise with a thrown error the view turns into a
toast). Maps each nbformat cell back to `{id: uid(), type, source: join(source)}` and rebuilds
`out` from its `outputs` so an imported notebook shows prior results without re-running:
`stream`→`text`, `execute_result`/`display_data` `text/html`→`html` + `text/plain`→`result`,
`image/png`→`imgs` (re-prefixed `data:image/png;base64,`), `error`→`err`. `execution_count`→
`execCount`. Environment read from `metadata.passmark.environment` when present, else `plain`.

### View wiring (`labs-app.js` + `index.html`)
- **Export:** `exportIpynb()` — `_flushEditors()`, build via `AlIpynb.toIpynb`, download. Toolbar
  button **⤓ .ipynb**.
- **Import:** hidden `<input type="file" accept=".ipynb">`; on change, `FileReader` → `JSON.parse`
  → `AlIpynb.fromIpynb`. Create a notebook titled from the filename: POST to
  `/api/v1/labs/notebooks/` with the mapped content (reusing the `createNotebook` server shape);
  on failure (offline) open in-memory with a toast, mirroring `createNotebook`'s existing offline
  fallback. Then `openLoaded(...)`. Toolbar button **⤒ Import**.

`openLoaded` already rebuilds cells from `content.cells`; importing reuses it after constructing
an in-memory notebook object whose cells also carry restored `out`.

---

## 5. Feature 3 — Dataset preview (client-side)

Each dataset row in the Datasets rail gains a **Preview** button (next to "Open in notebook").

`previewDataset(d)`:
- For CSV (`d.format === 'csv'` or `.csv` name): `fetch(d.file_url, { headers: { Range: 'bytes=0-65535' } })`. Range keeps large files cheap; servers that ignore Range still work (we just slice the text). Decode, drop a trailing partial line, parse the first ~20 rows with a small quote-aware CSV parser (handles `"a,b"`, `""` escapes, `\r\n`).
- Non-CSV/binary: show name, format, size, and "Preview not available for this file type."
- Render into a lightweight modal (`previewOpen`, `previewData`, `previewMeta` state). The table is
  built with cell values assigned via `textContent` (no `innerHTML`) — no injection risk and no
  sanitization needed. Column count capped for display with a "+N more columns" note.

Works offline whenever the dataset bytes are already in the media cache. No server endpoint.

---

## 6. Feature 4 — Variable inspector (rail tab, auto-refresh)

### Worker (`kernel.worker.js`)
Add a Python helper:

```python
def __al_vars():
    import json, types
    g = globals()
    skip = {'__al_figs', '__al_html', '__al_vars'}
    out = []
    for name, v in list(g.items()):
        if name.startswith('_') or name in skip:
            continue
        if isinstance(v, types.ModuleType) or callable(v):
            continue
        tname = type(v).__name__
        info = ''
        try:
            if hasattr(v, 'shape'):          # ndarray, DataFrame
                info = 'shape ' + str(tuple(v.shape))
            elif hasattr(v, '__len__'):      # Series, list, dict, set, str
                info = 'len ' + str(len(v))
            else:
                r = repr(v)
                info = r[:40] + ('…' if len(r) > 40 else '')
        except Exception:
            info = ''
        out.append({'name': name, 'type': tname, 'info': info})
    out.sort(key=lambda d: d['name'])
    return json.dumps(out)
```

After each successful `run()`, the worker computes `vars = JSON.parse(pyodide.globals.get('__al_vars')())` and includes it in the result message. (Helpers are defined in `init()`, so they're present from the first run; they're excluded by the `skip` set + `_`-prefix filter.)

### Client + View
`kernel-client.js` forwards `vars` (default `[]`) on the run resolution. `labs-app.js` stores
`this.variables = res.vars` after each run; clears it to `[]` on `restartKernel()` / interrupt
("variables cleared"). A new **Variables** rail tab (added to the existing `tab` switch and the
slim-rail icon column) lists each entry as `name · type · info`, with an empty state ("Run a cell
to see your variables"). Auto-refresh is implicit — every run replaces the list.

---

## 7. Service Worker

`templates/sw.js`: add `'/static/js/labs/ipynb.js'` to `APP_SHELL` precache and bump
`CACHE` `passmark-v7` → `passmark-v8` so the new module is guaranteed offline (consistent with
how the CodeJar/Prism vendor assets are precached). The script tag in `index.html` uses a `?v=`
cache-bust; `labs-app.js` bumps its existing `?v=` too.

---

## 8. Error Handling

| Situation | Behaviour |
|---|---|
| Object has no `_repr_html_` | `__al_html` returns `''`; view falls back to plain `result` text |
| Malformed/oversized rich HTML | DOMPurify sanitizes; `.labs-rich` scrolls on overflow |
| Import of a non-v4 / invalid `.ipynb` | `fromIpynb` throws; view shows "Not a valid .ipynb file" toast |
| Import while offline | In-memory notebook + "Working offline — not saved" toast (mirrors `createNotebook`) |
| Dataset preview fetch fails / server ignores Range | Falls back to full text if small; on error → "Could not preview dataset" toast |
| Binary dataset preview | "Preview not available for this file type" |
| `__al_vars` raises on an exotic object | Per-variable `try/except` yields blank `info`; never breaks the run |

---

## 9. Testing

New `labs_uxwins_verify.py` (Playwright, repo-root `*_verify.py` convention, honours
`BASE`/`PASSMARK_BASE`, logs in as `uitest@passmark.test`):

1. **Rich output:** Data Science env, run `import pandas as pd; pd.DataFrame({'a':[1,2],'b':[3,4]})` → an HTML `<table>` with `td` cells renders in the cell output (not plain text).
2. **`.ipynb` round-trip:** run a cell, **Export** (capture the download), then **Import** that file → the new notebook's cells + restored output match.
3. **Dataset preview:** click **Preview** on a CSV dataset → the modal shows a header row and at least one data row.
4. **Variable inspector:** run `x = 41`, run a DataFrame → the Variables tab lists `x` (type `int`) and the DataFrame (with a shape); **Restart kernel** → the list clears.

Plus regressions: existing `labs_kernel_verify.py` and `labs_ui_verify.py` stay green;
`page_sweep.py` `/labs/` green; `venv/Scripts/python.exe manage.py check` clean.

---

## 10. Out of Scope (deferred to later slices)

- Server-side dataset preview (large/xlsx parsing via pandas).
- `IPython.display` / `display()` explicit rich output and rich reprs for objects lacking
  `_repr_html_`.
- Rich output for any but the last-expression value.
- Auto-graded/checkpoint cells, assignments, progress (Slice C).
- Version history, sharing scopes, cell comments (Slice D).
- Learning paths, gamification, notebook search (Slice E).

---

## 11. Risks & Notes

- **pandas HTML styling:** `_repr_html_` emits class names and a `border` attribute, not inline
  colors. The `.labs-rich` theme CSS owns appearance; DOMPurify keeps `class`/`style` so future
  `df.style` gradients survive. Verify tables are legible under all three themes.
- **`.ipynb` image round-trip:** export strips the `data:image/png;base64,` prefix (nbformat stores
  bare base64); import re-adds it. The round-trip test guards this.
- **Range requests in dev:** Django's dev static handler may ignore `Range`; the preview parser
  must tolerate a full-body response and still slice the first N rows.
- **Worker helper isolation:** `__al_vars`/`__al_html`/`__al_figs` live in the kernel namespace and
  must be excluded from the variable list (handled by the `skip` set + `_`-prefix filter) and never
  serialized into saved notebooks.
- **Dev-server template cache:** restart `runserver` after `index.html`/`sw.js` edits; static JS
  refreshes via the `?v=` bump. **Bump the SW `CACHE` constant** or the new precache won't activate.
