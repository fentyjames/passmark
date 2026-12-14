# Code Labs — Slice A: Kernel Hardening & True Offline (Design)

> Status: Approved design, ready for implementation planning.
> Date: 2026-06-26
> Scope: First buildable slice of the Code Labs improvement program. Foundational —
> later slices (UX quick wins, learning & assessment, collaboration, engagement) build on it.

---

## 1. Problem & Motivation

Code Labs today (Phase 1) runs Pyodide **on the main thread** (`templates/labs/index.html:597`,
`runPythonAsync`). Consequences observed in the real code:

1. **Tab freeze.** A single `while True: pass` from one student locks the entire browser
   tab — no interrupt, no timeout, no recovery. In a 40-student classroom this is a
   guaranteed daily support fire.
2. **The "offline-first" promise is unbacked.** The status bar reads *"works offline after
   first load,"* but Pyodide loads from `cdn.jsdelivr.net`, and the Service Worker
   (`templates/sw.js:43`) **explicitly skips all cross-origin requests**. Nothing caches the
   ~30 MB runtime + wheels. Offline today survives only as long as the browser HTTP cache
   isn't evicted — unreliable on shared lab PCs, which is the core target environment.

This slice fixes both: it moves execution into a Web Worker (so the UI never freezes and
runaway cells can be stopped) and makes offline genuinely work by self-hosting Pyodide and
caching it through the existing same-origin Service Worker.

### Design decisions (locked during brainstorming)

- **Interrupt model:** *Terminate & respawn worker.* On Stop or timeout, kill the worker and
  spawn a fresh one. No COOP/COEP headers, no CDN breakage. Trade-off accepted: interrupting
  clears kernel variables (student re-runs cells).
- **Offline caching:** *Lazy + explicit "Download offline."* Pyodide core precached on SW
  install; wheels cached automatically on first online use; plus a deliberate
  "Download [environment] for offline" button for teacher-prepped lab PCs.
- **Code structure:** *Extract to `/static/js/labs/` modules.* The 700-line inline Alpine
  block in `index.html` is at its limit; this slice splits it into worker + client + view.

---

## 2. Architecture

Pyodide moves entirely off the main thread into a dedicated Web Worker. The Alpine view never
touches Pyodide directly — it talks to a `KernelClient` that owns the worker lifecycle and
exposes a promise-based API.

```
templates/labs/index.html          ← markup only (JS lifted out)
static/js/labs/kernel.worker.js    ← Pyodide loads & runs HERE (off main thread)
static/js/labs/kernel-client.js    ← spawn / run / interrupt / timeout / restart
static/js/labs/labs-app.js         ← Alpine labsApp() view (?v=1 cache-bust)
static/pyodide/…                   ← self-hosted Pyodide runtime (core + needed wheels)
scripts/fetch_pyodide.py           ← run-once setup: populate static/pyodide/
```

**No model or migration changes.** `Notebook.content` schema (`{cells:[{id,type,source}]}`) is
unchanged. The slice is front-end + Service Worker + static assets + one setup script. This
keeps it tight and independently shippable.

### Module boundaries

| Module | Responsibility | Depends on | Does NOT |
|---|---|---|---|
| `kernel.worker.js` | Load Pyodide, run code, capture stdout/stderr/result/figures, auto-install missing packages | Pyodide (self-hosted) | Know about Alpine, the DOM, or notebooks |
| `kernel-client.js` | Worker lifecycle, run dispatch by id, timeout timer, interrupt (terminate+respawn), restart, env loading, status/stream callbacks | `kernel.worker.js` | Touch the DOM directly |
| `labs-app.js` | Alpine `labsApp()` view: cells, CRUD, datasets, templates, rail; drives `KernelClient` and renders results | `kernel-client.js`, `Auth`, `marked`, `DOMPurify` | Run Python directly |

---

## 3. Components & Interfaces

### 3.1 `KernelClient` (kernel-client.js)

The only execution surface the view calls.

```
class KernelClient {
  constructor({ onStatus, onStream })   // onStatus(state), onStream({id, stream, text})

  async start()                         // spawn worker + init Pyodide; idempotent, lazy
  async loadEnv(packages)               // load a declared environment's wheels in the worker
  async run(code, { timeoutMs = 30000 })
      // → { result, stdout, stderr, imgs, error, interrupted }
  interrupt()                           // terminate running worker + respawn; resolves the
                                        //   in-flight run with { interrupted: true }
  async restart()                       // fresh worker; reload env packages; variables cleared

  get state()                           // 'idle' | 'loading' | 'ready' | 'busy' | 'error'
  get loadedPackages()                  // string[]
}
```

- **Run dispatch:** each `run()` posts `{type:'run', id, code}` and tracks the pending promise
  by `id`. The worker streams `{type:'stream', id, stream, text}` (forwarded to `onStream`) and
  finishes with `{type:'result', id, ...}`.
- **Timeout:** `run()` arms a timer (default **30 s**, a JS constant `CELL_TIMEOUT_MS`). On
  expiry it calls `interrupt()` and resolves the run with
  `{interrupted:true, error:'Execution stopped after 30 seconds.'}`.
- **Interrupt = terminate + respawn:** `worker.terminate()`, spawn a fresh worker, reload
  Pyodide (fast — served from cache) and re-load the previously loaded env packages. The
  in-flight run resolves as interrupted. `loadedPackages` is rebuilt from the env; user-defined
  variables are gone (communicated to the student via a banner — the accepted trade-off).

### 3.2 `kernel.worker.js`

- `importScripts('/static/pyodide/pyodide.js')`
- `loadPyodide({ indexURL: '/static/pyodide/' })`
- Installs the matplotlib AGG backend + `__al_figs()` figure-capture helper (moved verbatim
  from `index.html:533-550`).
- Message handlers: `init`, `loadEnv(packages)`, `run(id, code)`.
- **Run path** (mirrors current `runCell` semantics, now in the worker):
  1. `loadPackagesFromImports(code)`
  2. `runPythonAsync(code)`; on `ModuleNotFoundError` → micropip install the missing package,
     post `{type:'install', pkg}`, retry **once**.
  3. Redirect stdout/stderr via batched callbacks → post `{type:'stream', ...}` incrementally.
  4. Capture result repr and `__al_figs()` PNGs → post `{type:'result', id, result, imgs, error}`.
- **Crash isolation:** a Python exception is caught and returned as `error`; the worker stays
  alive. Only Stop/timeout terminates the worker.

### 3.3 `labs-app.js` (Alpine view)

The existing `labsApp()` moved out of the template, minus all direct Pyodide code. It now:
- Constructs one `KernelClient`, wires `onStatus` → kernel pill, `onStream` → `cell.out.text`.
- `runCell(cell)` → `client.run(cell.source, {timeoutMs})` → write `cell.out`; bump the existing
  `/api/v1/labs/notebooks/<id>/run/` telemetry.
- Adds toolbar handlers: `stop()`, `restartKernel()`, `clearAllOutputs()`.
- Adds `downloadEnvOffline()` (see §4).

---

## 4. Self-Hosting Pyodide & Offline Caching

### 4.1 Setup script — `scripts/fetch_pyodide.py`

Run-once, documented. Downloads Pyodide **0.26.4** and extracts into `static/pyodide/`:

- **Core:** `pyodide.js`, `pyodide.asm.js`, `pyodide.asm.wasm`, `python_stdlib.zip`,
  `pyodide-lock.json` (~6–10 MB).
- **Wheels** for the declared environments — numpy, pandas, matplotlib, scikit-learn, regex,
  nltk + transitive deps, resolved via `pyodide-lock.json`.

Rationale: vendoring the full ~200 MB distribution would bloat the repo; the script keeps
`static/pyodide/` to the subset actually used and is reproducible. The pinned version lives in
one place (the script + the worker's `indexURL`).

### 4.2 Service Worker changes — `templates/sw.js`

- **Precache Pyodide core on install** (best-effort: failure must not break SW install, matching
  the existing `.catch(() => self.skipWaiting())` pattern).
- **Serve `/static/pyodide/*` cache-first immutable** (new bucket or reuse the `MEDIA_CACHE`
  cache-first branch). Safe because the Pyodide version is pinned in the asset path.
- Everything is now same-origin, so the cross-origin skip at `sw.js:43` no longer blocks the
  runtime.

### 4.3 "Download [environment] for offline" button

- Reads the env's wheel URLs from `pyodide-lock.json` (the declared `ENV_PACKAGES[env]` +
  transitive deps).
- Posts the URL list to the SW (`postMessage({type:'precache-pyodide', urls})`); the SW adds
  them to the cache-first bucket via `cache.addAll`.
- UI: button transitions `Download Data Science offline` → `Caching…` → `Available offline ✓`;
  on partial failure, reports which wheels failed.
- **Lazy cache-on-use remains** as the automatic fallback for any package fetched while online.

---

## 5. Kernel Controls (UI)

| Control | Location | Behaviour |
|---|---|---|
| Run / Stop | per cell | Run while idle; Stop (■) while that cell is busy |
| Run all | toolbar | Sequential; respects per-cell timeout |
| Stop (■) | toolbar | Enabled while `state==='busy'`; calls `client.interrupt()` |
| Restart kernel (↻) | toolbar | `client.restart()`; reset `loadedPackages`; reload env; banner |
| Clear all outputs | toolbar | Pure view op — resets each `cell.out`, no kernel touch |

The existing kernel status pill gains a `busy` state. Default per-cell timeout: **30 s**
(`CELL_TIMEOUT_MS`). On timeout the cell shows *"Execution stopped after 30 seconds."*

---

## 6. Data Flow

**Normal run**
1. Shift+Enter → `labsApp.runCell(cell)` → `client.run(code, {timeoutMs})`.
2. Client lazily `start()`s the worker, posts `{type:'run', id, code}`.
3. Worker executes, streams stdout → `onStream` → `cell.out.text`; captures figures.
4. Worker posts `{type:'result', id, result, imgs, error}`; client resolves the run.
5. View writes `cell.out`; fires `/run/` telemetry.

**Interrupt / timeout**
1. Stop pressed or timer fires → `client.interrupt()`.
2. `worker.terminate()` → spawn fresh worker → reload Pyodide (cached) + env packages.
3. Pending run resolves `{interrupted:true}`; cell shows the stop message; banner:
   *"Kernel restarted — variables cleared."*

**Offline**
1. SW install precached Pyodide core; `/static/pyodide/*` served cache-first.
2. Teacher clicks "Download [env] for offline" → SW precaches the env wheels.
3. Student goes offline, reloads, runs a pandas cell → worker loads everything from cache → works.

---

## 7. Error Handling

| Situation | Behaviour |
|---|---|
| Runaway cell / `while True` | Main thread never blocks; Stop or 30 s timeout → *"Execution stopped after 30 seconds."* |
| Pyodide can't load (offline, never cached) | `state='error'`; toast *"Connect once to download the Python runtime."* |
| micropip install while offline | *"Package X isn't available offline — connect, or use Download-offline."* |
| Cell raises a Python exception | Caught, shown as cleaned traceback; kernel stays alive |
| Partial offline precache | Button reports which wheels failed |
| Worker fails to spawn | `state='error'`; toast; Run controls disabled |

---

## 8. Testing

New `labs_kernel_verify.py` (Playwright, following the project's `*_verify.py` convention,
honours the `BASE`/`PASSMARK_BASE` env):

1. Kernel starts in a worker; a simple cell runs with correct output.
2. **Headline:** an infinite-loop cell → Stop → page stayed responsive *during* the run
   (assert another button is clickable while the cell is running), and recovers.
3. Per-cell timeout auto-stops a long loop with the timeout message.
4. Restart kernel clears variables (define `x`, restart, reference `x` → `NameError`).
5. Clear-all-outputs empties every `cell.out`.
6. matplotlib still renders a PNG.
7. Dataset mount to `/data/` still works (regression).
8. **Offline:** with the env precached, set the browser context offline, reload, run a pandas
   cell → succeeds.

Plus: existing `page_sweep.py` green (includes `/labs/`), and `manage.py check` clean.

---

## 9. Out of Scope (deferred to later slices)

- SharedArrayBuffer live interrupt (would need app-wide COOP/COEP — rejected for v1).
- Memory cap monitoring / warnings (unreliable cross-browser).
- Rich DataFrame/HTML cell output, `.ipynb` import/export, dataset preview, variable inspector
  (Slice B — UX quick wins).
- Checkpoint/auto-graded cells, assignments, progress tracking (Slice C — learning & assessment).
- Version history, sharing scopes, cell comments (Slice D).
- Learning paths, gamification, search (Slice E).

---

## 10. Risks & Notes

- **Pyodide subset completeness:** `fetch_pyodide.py` must resolve transitive deps from
  `pyodide-lock.json`, or an env will fail to load offline. The verify suite's offline test
  guards this.
- **Dev-server template cache:** moving JS to versioned static files (`?v=`) actually *reduces*
  the established "restart runserver after template edits" pain for the labs JS — markup-only
  template changes still need a restart.
- **SW version bump:** `templates/sw.js` `CACHE` constant must bump (e.g. `passmark-v5` → `v6`)
  so the new Pyodide-aware fetch logic activates.
- **Worker path & static serving:** `kernel.worker.js` and `/static/pyodide/` must be served
  same-origin with correct MIME types (`.wasm` → `application/wasm`); verify under the project's
  static handling in dev and prod.
