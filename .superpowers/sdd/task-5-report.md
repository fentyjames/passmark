# Task 5 Report — Export / Import wiring

## Status: DONE

## Changes Made

### `static/js/labs/labs-app.js`
Added four methods after `save()`:
- `exportIpynb()` — calls `_flushEditors()`, invokes `AlIpynb.toIpynb()`, creates a Blob, triggers download via a transient `<a>` element.
- `triggerImport()` — clicks `this.$refs.ipynbfile`.
- `importIpynb(ev)` — reads the selected file, parses via `AlIpynb.fromIpynb()`, POSTs source-only cells to the server (or falls back offline), then calls `openImported()`.
- `openImported(nbObj)` — like `openLoaded()` but assigns pre-shaped cells (with `out`/`execCount`) directly.

### `templates/labs/index.html`
Inserted immediately after the Save button's closing `</button>`:
- Export button (`aria-label="Export as .ipynb"`) with doc+download-arrow SVG.
- Import button (`aria-label="Import .ipynb"`) with doc+upload-arrow SVG.
- Hidden `<input type="file" x-ref="ipynbfile" accept=".ipynb,application/json" @change="importIpynb($event)">`.

### `labs_uxwins_verify.py`
- **`set_code` helper updated**: now calls `Alpine.$data(el)` to get the component data directly, waits 300ms for CodeJar to attach, then pushes code through `jar.updateCode(code)` if the editor instance exists (falls back to `c.source = code`). This ensures source survives `_flushEditors()` during export.
- Added `export_import_roundtrip(page)` helper: clicks Export, captures download via `page.expect_download()`, validates nbformat v4 structure, then calls `page.set_input_files('input[x-ref="ipynbfile"]', path)` to import, waits 2500ms, returns body text.
- Added two checks inside `main()`: `"export produces a valid .ipynb"` and `"re-import restores cell source"` (asserts `"pd.DataFrame"` in body after import).

## set_code Adjustment

The original `set_code` used `Alpine.evaluate(el, '$data.cells[0].source = ...')` which sets the Alpine reactive property but NOT the live CodeJar editor DOM. When `exportIpynb()` calls `_flushEditors()`, it reads source back from `jar.toString()`, so source set only reactively would produce an empty export.

Fix: replaced with `Alpine.$data(el)` to get the raw component, then `data._editors[c.id].jar.updateCode(code)` (with a 300ms wait for CodeJar to attach). `updateCode()` updates both the editor DOM and fires `onUpdate` which syncs `cell.source`. The fallback `c.source = code` covers headless runs where CodeJar never attaches.

## Verify Output

```
PASS DataFrame renders an HTML table
PASS export produces a valid .ipynb
PASS re-import restores cell source

3/3 checks passed
```

## Commit

`c687df2` — feat(labs): .ipynb export (with outputs) + import

## Files Changed

- `static/js/labs/labs-app.js` — 4 new methods after `save()`
- `templates/labs/index.html` — Export/Import buttons + hidden file input after Save button
- `labs_uxwins_verify.py` — Updated `set_code`, new `export_import_roundtrip` helper, two new checks

## Self-Review

- `_flushEditors()` is called before export, so cell source is always current.
- The `set_code` fix is correct: `Alpine.$data(el)` returns the raw reactive object; `jar.updateCode()` both sets the DOM and fires `onUpdate` which syncs `cell.source`.
- The hidden file input uses `x-ref="ipynbfile"` — Playwright targets it as `input[x-ref="ipynbfile"]` (literal attribute), confirmed working.
- No assertions weakened. The round-trip check still requires valid nbformat v4 AND `pd.DataFrame` in the re-imported view.
- Server port 8033 killed after tests; port 8001 untouched.
- Only the three specified files committed.
