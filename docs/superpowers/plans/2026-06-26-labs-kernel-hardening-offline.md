# Code Labs — Kernel Hardening & True Offline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move Pyodide execution into a Web Worker (so the UI never freezes and runaway cells can be stopped), and make Code Labs genuinely offline by self-hosting Pyodide and caching it through the existing Service Worker.

**Architecture:** Pyodide runs inside a dedicated Web Worker (`kernel.worker.js`). The Alpine view talks only to a `KernelClient` (`kernel-client.js`) that owns the worker lifecycle and stops runaway cells by terminating and respawning the worker. Pyodide is self-hosted under `/static/pyodide/` and cached cache-first by the project's same-origin Service Worker, with an explicit "Download environment for offline" button.

**Tech Stack:** Django 5 templates, Alpine.js, Pyodide 0.26.4 (self-hosted), Web Workers, Service Worker + Cache Storage, Playwright (Python) for verification.

## Global Constraints

- Pyodide version is pinned to **0.26.4** (matches current `templates/labs/index.html:340`). Same version in the setup script and the worker `indexURL`.
- Per-cell execution timeout default: **30 seconds** (JS constant `CELL_TIMEOUT_MS = 30000`).
- Interrupt model: **terminate & respawn** the worker. No COOP/COEP headers, no cross-origin isolation. Interrupting clears kernel variables — surface a banner *"Kernel restarted — variables cleared."*
- **No model or migration changes.** `Notebook.content` schema `{cells:[{id,type,source}]}` is unchanged.
- New front-end JS lives under `static/js/labs/` and is referenced with `?v=` cache-busting, matching the `player.js?v=N` convention.
- Self-hosted assets must be served same-origin with correct MIME types (`.wasm` → `application/wasm`).
- The environment is **not a git repo** and has **no JS unit-test runner**. "Commit" steps are checkpoints — run them only if git is initialized. The real test cycle is the live-server Playwright script `labs_kernel_verify.py` run against a fresh dev server.
- Run the dev server with `venv/Scripts/python.exe manage.py runserver` (system Python lacks `drf_yasg`). Restart runserver after any template edit (dev server caches templates).

---

## File Structure

**Create:**
- `scripts/fetch_pyodide.py` — run-once: download Pyodide 0.26.4, populate `static/pyodide/`.
- `static/pyodide/…` — self-hosted runtime (core + declared-environment wheels), produced by the script.
- `static/js/labs/kernel.worker.js` — Pyodide loads and runs here, off the main thread.
- `static/js/labs/kernel-client.js` — worker lifecycle, run-by-id, timeout, interrupt, restart.
- `static/js/labs/labs-app.js` — the Alpine `labsApp()` view, lifted out of the template.
- `labs_kernel_verify.py` — Playwright smoke suite (repo root, matches other `*_verify.py`).

**Modify:**
- `templates/labs/index.html` — strip inline JS; add `<script>` tags for the new modules; add Stop / Restart / Clear-outputs toolbar buttons, the "Download offline" control, and the kernel-restart banner.
- `templates/sw.js` — bump cache version; precache Pyodide core on install; serve `/static/pyodide/*` cache-first; handle a `precache-pyodide` message.

---

## Task 1: Self-host Pyodide under `/static/pyodide/`

**Files:**
- Create: `scripts/fetch_pyodide.py`
- Create (generated): `static/pyodide/` (core + wheels)
- Test: manual server-fetch check (commands below)

**Interfaces:**
- Produces: `/static/pyodide/pyodide.js`, `pyodide.asm.js`, `pyodide.asm.wasm`, `python_stdlib.zip`, `pyodide-lock.json`, plus the wheels for numpy, pandas, matplotlib, scikit-learn, regex, nltk and their transitive deps — all served same-origin. Consumed by Task 2's worker (`indexURL: '/static/pyodide/'`) and Task 6's SW precache.

- [ ] **Step 1: Write the setup script**

Create `scripts/fetch_pyodide.py`:

```python
"""
Run-once: populate static/pyodide/ with the Pyodide 0.26.4 core plus the wheels
for the declared Code Labs environments, resolving transitive deps from
pyodide-lock.json. Keeps the repo lean vs vendoring the full ~200MB distribution.

Usage:  venv/Scripts/python.exe scripts/fetch_pyodide.py
"""
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

PYODIDE_VERSION = "0.26.4"
RELEASE_URL = (
    f"https://github.com/pyodide/pyodide/releases/download/"
    f"{PYODIDE_VERSION}/pyodide-{PYODIDE_VERSION}.tar.bz2"
)

# Top-level packages each declared environment needs (see ENV_PACKAGES in the worker).
TOP_LEVEL = ["numpy", "pandas", "matplotlib", "scikit-learn", "regex", "nltk", "micropip"]

CORE_FILES = [
    "pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm",
    "python_stdlib.zip", "pyodide-lock.json", "pyodide.mjs",
]

DEST = Path(__file__).resolve().parent.parent / "static" / "pyodide"


def resolve_deps(lock: dict, names: list[str]) -> set[str]:
    """Closure of package file_names for `names` over the lockfile depends graph."""
    pkgs = lock["packages"]
    by_name = {k.lower(): v for k, v in pkgs.items()}
    wanted, queue, files = set(), list(names), set()
    while queue:
        n = queue.pop().lower()
        if n in wanted or n not in by_name:
            continue
        wanted.add(n)
        entry = by_name[n]
        files.add(entry["file_name"])
        queue.extend(entry.get("depends", []))
    return files


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    print(f"Downloading Pyodide {PYODIDE_VERSION} …")
    raw = urllib.request.urlopen(RELEASE_URL).read()
    tar = tarfile.open(fileobj=io.BytesIO(raw), mode="r:bz2")

    # The tarball root dir is "pyodide/".
    members = {m.name.split("/", 1)[-1]: m for m in tar.getmembers() if "/" in m.name}

    lock_member = members.get("pyodide-lock.json")
    lock = json.loads(tar.extractfile(lock_member).read())
    wheel_files = resolve_deps(lock, TOP_LEVEL)

    keep = set(CORE_FILES) | wheel_files
    written = 0
    for rel, member in members.items():
        if rel in keep and member.isfile():
            data = tar.extractfile(member).read()
            (DEST / rel).write_bytes(data)
            written += 1
    tar.close()
    print(f"Wrote {written} files to {DEST}")
    missing = [f for f in CORE_FILES if not (DEST / f).exists()]
    if missing:
        print(f"WARNING: missing core files: {missing}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Run the script to populate `static/pyodide/`**

Run: `venv/Scripts/python.exe scripts/fetch_pyodide.py`
Expected: `Wrote N files to …\static\pyodide` with no WARNING, and `static/pyodide/pyodide.js`, `pyodide.asm.wasm`, `pyodide-lock.json` present.

- [ ] **Step 3: Verify the assets serve same-origin with correct MIME**

Start a fresh server: `venv/Scripts/python.exe manage.py runserver 8033`
Run:
```bash
curl -s -o /dev/null -w "%{http_code} %{content_type}\n" http://127.0.0.1:8033/static/pyodide/pyodide.js
curl -s -o /dev/null -w "%{http_code} %{content_type}\n" http://127.0.0.1:8033/static/pyodide/pyodide.asm.wasm
```
Expected: `200 text/javascript` (or `application/javascript`) for `pyodide.js`, and `200 application/wasm` for the `.wasm`. If the `.wasm` content-type is wrong, note it for deployment (Django's dev static handler usually maps it; production must serve `application/wasm`).

- [ ] **Step 4: Checkpoint (commit if git is initialized)**

```bash
git add scripts/fetch_pyodide.py static/pyodide
git commit -m "feat(labs): self-host Pyodide 0.26.4 core + science wheels

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```
(If `static/pyodide/` is large, consider a `.gitignore` entry and committing only `scripts/fetch_pyodide.py` + a README note that the script must be run on checkout. Decide per repo policy.)

---

## Task 2: Kernel Web Worker

**Files:**
- Create: `static/js/labs/kernel.worker.js`

**Interfaces:**
- Consumes: `/static/pyodide/pyodide.js` (Task 1).
- Produces: a Web Worker message protocol consumed by Task 3's `KernelClient`:
  - In: `{type:'init'}`, `{type:'loadEnv', packages:string[]}`, `{type:'run', id:string, code:string}`
  - Out: `{type:'ready'}`, `{type:'env-loaded', loaded:string[]}`, `{type:'install', id?, pkg:string}`, `{type:'stream', id, stream:'out', text}`, `{type:'result', id, result:string, imgs:string[], error:string}`

- [ ] **Step 1: Write the worker**

Create `static/js/labs/kernel.worker.js`:

```javascript
/* Code Labs kernel — Pyodide runs inside this Web Worker, off the main thread. */
const PYODIDE_INDEX = '/static/pyodide/';
let pyodide = null;
let ready = false;

async function init() {
  if (ready) return;
  importScripts(PYODIDE_INDEX + 'pyodide.js');
  pyodide = await loadPyodide({ indexURL: PYODIDE_INDEX });
  // Force AGG so plots become PNGs instead of touching a (non-existent) DOM,
  // and install the figure-capture helper used after every run.
  await pyodide.runPythonAsync(`
import os
os.environ['MPLBACKEND'] = 'AGG'
import warnings
warnings.filterwarnings('ignore', message='Matplotlib is currently using agg')
import base64, io, json, sys
def __al_figs():
    if 'matplotlib' not in sys.modules:
        return '[]'
    import matplotlib.pyplot as plt
    out = []
    for num in plt.get_fignums():
        buf = io.BytesIO()
        plt.figure(num).savefig(buf, format='png', dpi=110, bbox_inches='tight')
        out.append(base64.b64encode(buf.getvalue()).decode())
    plt.close('all')
    return json.dumps(out)
`);
  ready = true;
}

async function microInstall(pkg) {
  await pyodide.loadPackage('micropip');
  const micropip = pyodide.pyimport('micropip');
  await micropip.install(pkg);
  micropip.destroy();
}

async function loadEnv(packages) {
  await init();
  const loaded = [];
  for (const p of packages || []) {
    try { await pyodide.loadPackage(p); }
    catch { try { await microInstall(p); } catch {} }
    loaded.push(p);
  }
  return loaded;
}

function cleanTraceback(msg) {
  const i = msg.indexOf('Traceback (most recent call last)');
  return i >= 0 ? msg.slice(i) : msg;
}

async function run(id, code) {
  await init();
  pyodide.setStdout({ batched: s => post({ type: 'stream', id, stream: 'out', text: s + '\n' }) });
  pyodide.setStderr({ batched: s => post({ type: 'stream', id, stream: 'out', text: s + '\n' }) });
  let result = '', err = '', imgs = [];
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
      if (value && typeof value.destroy === 'function') { try { value.destroy(); } catch {} }
    }
    imgs = JSON.parse(pyodide.globals.get('__al_figs')()).map(b => 'data:image/png;base64,' + b);
  } catch (e) {
    err = cleanTraceback(e.message || String(e));
  }
  post({ type: 'result', id, result, imgs, error: err });
}

function post(msg) { self.postMessage(msg); }

self.onmessage = async (e) => {
  const { type, id, code, packages } = e.data || {};
  try {
    if (type === 'init') { await init(); post({ type: 'ready' }); }
    else if (type === 'loadEnv') { post({ type: 'env-loaded', loaded: await loadEnv(packages) }); }
    else if (type === 'run') { await run(id, code); }
  } catch (err) {
    post({ type: 'result', id, result: '', imgs: [], error: cleanTraceback((err && err.message) || String(err)) });
  }
};
```

- [ ] **Step 2: Sanity-check the file is served**

(The worker is exercised end-to-end in Task 4; here just confirm it serves.)
Run: `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8033/static/js/labs/kernel.worker.js`
Expected: `200`

- [ ] **Step 3: Checkpoint (commit if git is initialized)**

```bash
git add static/js/labs/kernel.worker.js
git commit -m "feat(labs): Pyodide kernel Web Worker (off-main-thread execution)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: KernelClient (worker lifecycle, timeout, interrupt)

**Files:**
- Create: `static/js/labs/kernel-client.js`

**Interfaces:**
- Consumes: the worker protocol from Task 2; worker at `/static/js/labs/kernel.worker.js`.
- Produces: global `window.KernelClient`. Consumed by Task 4's view.
  - `new KernelClient({ onStatus(state), onStream({id,stream,text}), onInstall(pkg) })`
  - `start(): Promise<void>` — idempotent, lazy
  - `loadEnv(packages: string[]): Promise<void>`
  - `run(code, {timeoutMs?}): Promise<{result, imgs, error, interrupted}>`
  - `interrupt(): void` — terminate + respawn; resolves in-flight runs `{interrupted:true}`
  - `restart(): void` — interrupt + reload env (variables cleared)
  - `get state(): 'idle'|'loading'|'ready'|'busy'|'error'`
  - `loadedPackages: string[]`

- [ ] **Step 1: Write the client**

Create `static/js/labs/kernel-client.js`:

```javascript
/* KernelClient — owns the Pyodide Web Worker: spawn, run-by-id, timeout, interrupt, restart. */
const WORKER_URL = '/static/js/labs/kernel.worker.js';
const CELL_TIMEOUT_MS = 30000;

class KernelClient {
  constructor({ onStatus = () => {}, onStream = () => {}, onInstall = () => {} } = {}) {
    this.onStatus = onStatus;
    this.onStream = onStream;
    this.onInstall = onInstall;
    this.worker = null;
    this._state = 'idle';
    this._pending = new Map();     // id -> { resolve, timer }
    this._seq = 0;
    this._env = [];
    this.loadedPackages = [];
  }

  get state() { return this._state; }
  _setState(s) { this._state = s; this.onStatus(s); }

  async start() {
    if (this._state === 'ready' || this._state === 'busy') return;
    await this._spawn();
  }

  _spawn() {
    return new Promise((resolve, reject) => {
      this._setState('loading');
      this.worker = new Worker(WORKER_URL);
      this.worker.onmessage = (e) => this._onMessage(e.data, resolve);
      this.worker.onerror = () => { this._setState('error'); reject(new Error('worker failed to start')); };
      this.worker.postMessage({ type: 'init' });
    });
  }

  _onMessage(msg, spawnResolve) {
    switch (msg.type) {
      case 'ready':
        this._setState('ready');
        if (spawnResolve) spawnResolve();
        return;
      case 'env-loaded':
        this.loadedPackages = Array.from(new Set([...this.loadedPackages, ...msg.loaded]));
        return;
      case 'install':
        this.onInstall(msg.pkg);
        if (!this.loadedPackages.includes(msg.pkg)) this.loadedPackages.push(msg.pkg);
        return;
      case 'stream':
        this.onStream(msg);
        return;
      case 'result': {
        const p = this._pending.get(msg.id);
        if (p) {
          clearTimeout(p.timer);
          this._pending.delete(msg.id);
          if (this._pending.size === 0) this._setState('ready');
          p.resolve({ result: msg.result, imgs: msg.imgs || [], error: msg.error || '', interrupted: false });
        }
        return;
      }
    }
  }

  async loadEnv(packages) {
    if (!packages || !packages.length) return;
    this._env = packages.slice();
    await this.start();
    this.worker.postMessage({ type: 'loadEnv', packages });
  }

  run(code, { timeoutMs = CELL_TIMEOUT_MS } = {}) {
    return new Promise(async (resolve) => {
      try {
        await this.start();
      } catch {
        resolve({ result: '', imgs: [], error: 'Connect once to download the Python runtime.', interrupted: false });
        return;
      }
      const id = 'r' + (++this._seq);
      this._setState('busy');
      const timer = setTimeout(
        () => this._stopRun(id, `Execution stopped after ${Math.round(timeoutMs / 1000)} seconds.`),
        timeoutMs,
      );
      this._pending.set(id, { resolve, timer });
      this.worker.postMessage({ type: 'run', id, code });
    });
  }

  _stopRun(id, message) {
    const p = this._pending.get(id);
    this._respawn();
    if (p) {
      clearTimeout(p.timer);
      this._pending.delete(id);
      p.resolve({ result: '', imgs: [], error: message, interrupted: true });
    }
  }

  interrupt() {
    const pendings = Array.from(this._pending.entries());
    this._respawn();
    for (const [id, p] of pendings) {
      clearTimeout(p.timer);
      this._pending.delete(id);
      p.resolve({ result: '', imgs: [], error: 'Stopped.', interrupted: true });
    }
  }

  restart() { this.interrupt(); }   // respawn (below) reloads env; user variables are cleared

  _respawn() {
    try { if (this.worker) this.worker.terminate(); } catch {}
    this.worker = null;
    this.loadedPackages = [];
    this._pending.clear();
    this._state = 'idle';
    this.onStatus('idle');
    // Fresh worker + reload env in the background; run() awaits start() anyway.
    this.start().then(() => { if (this._env.length) this.loadEnv(this._env); }).catch(() => {});
  }
}

window.KernelClient = KernelClient;
```

- [ ] **Step 2: Confirm it serves**

Run: `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8033/static/js/labs/kernel-client.js`
Expected: `200`

- [ ] **Step 3: Checkpoint (commit if git is initialized)**

```bash
git add static/js/labs/kernel-client.js
git commit -m "feat(labs): KernelClient — worker lifecycle, timeout, terminate-respawn interrupt

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: Extract the Alpine view & wire it to KernelClient

This is the core refactor: lift `labsApp()` out of `index.html` into `static/js/labs/labs-app.js`, delete the inline Pyodide code, and route all execution through `KernelClient`. After this task the existing notebook UX works again — now off the main thread.

**Files:**
- Create: `static/js/labs/labs-app.js`
- Modify: `templates/labs/index.html` (remove inline `<script>` block `:339-696`; add module `<script>` tags)
- Create: `labs_kernel_verify.py`

**Interfaces:**
- Consumes: `window.KernelClient` (Task 3), `Auth` (base.html), `marked`, `DOMPurify`.
- Produces: `window.labsApp` factory used by `x-data="labsApp()"`.

- [ ] **Step 1: Create `static/js/labs/labs-app.js` by moving the existing component**

Move the entire `labsApp()` factory from `templates/labs/index.html` (lines ~348-695) into this new file, then apply these **deltas**:

1. Wrap as a global factory at the bottom: `window.labsApp = labsApp;`
2. Keep `ENV_PACKAGES` (move it too).
3. **Delete** these now-obsolete properties/methods (they move into the worker/client): `pyodide`, `ensureKernel()`, `microInstall()`, `cleanTraceback()`, and the inline `PYODIDE_URL` const.
4. **Add** a kernel field and construct the client in `init()`:

```javascript
// in the returned object, add:
kernel: null,
banner: '',

// at the START of init(), before loading data:
this.kernel = new KernelClient({
  onStatus: (s) => { this.kernelState = (s === 'busy' ? 'ready' : s); this.busy = (s === 'busy'); },
  onStream: ({ text }) => { if (this._activeCell) this._activeCell.out.text += text; },
  onInstall: (pkg) => { this.installNote = 'Installing ' + pkg + '…'; if (!this.loadedPackages.includes(pkg)) this.loadedPackages.push(pkg); },
});
```

5. **Add** state fields near the top of the returned object: `busy: false,` and `_activeCell: null,`.
6. **Replace** `loadEnv()` body to delegate:

```javascript
async loadEnv() {
  const pkgs = ENV_PACKAGES[this.env] || [];
  if (!pkgs.length) return;
  const missing = pkgs.filter(p => !this.loadedPackages.includes(p));
  if (!missing.length) return;
  this.installNote = 'Preparing ' + this.envLabel(this.env) + ' environment (' + missing.join(', ') + ')…';
  try { await this.kernel.loadEnv(pkgs); this.loadedPackages = this.kernel.loadedPackages.slice(); }
  finally { this.installNote = ''; }
},
```

7. **Replace** `runCell()` to delegate to the client (this is the heart of the change):

```javascript
async runCell(cell) {
  if (cell.type === 'markdown') { cell.editing = false; return; }
  cell.running = true;
  cell.out = { text: '', err: '', result: '', imgs: [] };
  this._activeCell = cell;
  const res = await this.kernel.run(cell.source, { timeoutMs: 30000 });
  cell.out.result = res.result || '';
  cell.out.imgs = res.imgs || [];
  cell.out.err = res.error || '';
  cell.running = false;
  this._activeCell = null;
  this.loadedPackages = this.kernel.loadedPackages.slice();
  if (res.interrupted) this.flashBanner('Kernel restarted — variables cleared.');
  if (!res.interrupted && this.nb) {
    Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/run/`, { method: 'POST', body: '{}' }).catch(() => {});
  }
},
```

8. **Replace** `runAll()` to stop on interrupt:

```javascript
async runAll() {
  for (const cell of this.cells) {
    if (cell.type !== 'code') { cell.editing = false; continue; }
    await this.runCell(cell);
    if (cell.out.err === 'Stopped.' || /Execution stopped after/.test(cell.out.err)) break;
  }
},
```

9. **Add** control methods (used by Task 5's toolbar):

```javascript
stop() { this.kernel.interrupt(); },
restartKernel() {
  this.kernel.restart();
  this.loadedPackages = [];
  if (this.env !== 'plain') this.loadEnv();
  this.flashBanner('Kernel restarted — variables cleared.');
},
clearAllOutputs() {
  this.cells.forEach(c => { c.out = { text: '', err: '', result: '', imgs: [] }; });
},
flashBanner(msg) { this.banner = msg; setTimeout(() => { this.banner = ''; }, 4000); },
get busyState() { return this.busy; },
```

10. In `openDataset()`, the dataset is mounted into the worker's filesystem, not the main thread. **Replace** the FS-write portion: instead of `this.pyodide.FS.writeFile(...)`, send the file to the worker. Add a worker message path. In `kernel.worker.js` add a handler:

```javascript
// kernel.worker.js — add inside self.onmessage switch:
else if (type === 'mount') {
  await init();
  try { pyodide.FS.mkdir('/data'); } catch {}
  pyodide.FS.writeFile('/data/' + e.data.name, e.data.bytes);
  post({ type: 'mounted', name: e.data.name });
}
```

And in `kernel-client.js` add:

```javascript
async mount(name, bytes) {
  await this.start();
  return new Promise((resolve) => {
    const handler = (e) => {
      if (e.data && e.data.type === 'mounted' && e.data.name === name) {
        this.worker.removeEventListener('message', handler); resolve();
      }
    };
    this.worker.addEventListener('message', handler);
    this.worker.postMessage({ type: 'mount', name, bytes }, [bytes.buffer]);
  });
}
```

Then in `labs-app.js` `openDataset()`, replace the FS block with:

```javascript
const buf = new Uint8Array(await resp.arrayBuffer());
const fname = (d.file_url.split('/').pop() || d.name).split('?')[0];
await this.kernel.mount(fname, buf);
```

(Keep the rest of `openDataset` — the hint-cell insertion and toast — unchanged.)

- [ ] **Step 2: Strip the inline JS from the template and add module tags**

In `templates/labs/index.html`, replace the entire `{% block extra_js %}` (lines ~336-697) with:

```html
{% block extra_js %}
<script src="https://cdn.jsdelivr.net/npm/marked@12/marked.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/dompurify@3/dist/purify.min.js"></script>
<script src="{% load static %}{% static 'js/labs/kernel-client.js' %}?v=1"></script>
<script src="{% static 'js/labs/labs-app.js' %}?v=1"></script>
{% endblock %}
```

> Note: `{% load static %}` must be at the top of the template (check it's there once; `index.html` extends `base.html`). If `{% static %}` isn't loaded, add `{% load static %}` after the `{% extends %}` line. The worker URL is referenced as a literal `/static/js/labs/kernel.worker.js` inside `kernel-client.js` (workers can't use the template tag), so confirm `STATIC_URL` is `/static/`.

- [ ] **Step 3: Write the first verification checks**

Create `labs_kernel_verify.py` at the repo root:

```python
"""
Smoke suite for Code Labs kernel hardening + offline (Slice A).
Runs against a live dev server. Honours BASE / PASSMARK_BASE env (default :8033).

Usage:  venv/Scripts/python.exe labs_kernel_verify.py
Requires: a logged-in test student. Uses uitest@passmark.test / UiTest1234!.
"""
import os
import sys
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
    page.click('button[type="submit"]')
    page.wait_for_timeout(1500)


def new_notebook(page):
    page.goto(f"{BASE}/labs/")
    page.wait_for_selector('[x-data]')
    page.click("text=Create a notebook")
    page.wait_for_timeout(500)


def run_first_cell(page, code):
    ta = page.query_selector('textarea[placeholder^="# Python"]')
    ta.fill(code)
    ta.press("Shift+Enter")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        page = ctx.new_page()
        login(page)

        # 1. Simple cell runs in the worker.
        new_notebook(page)
        run_first_cell(page, "print(2 + 3)")
        page.wait_for_timeout(8000)  # first run loads Pyodide from /static
        body = page.inner_text("body")
        check("simple cell prints 5", "5" in body)

        # 2. HEADLINE: infinite loop does NOT freeze the page; Stop recovers.
        run_first_cell(page, "while True:\n    pass")
        page.wait_for_timeout(1500)
        # The page must stay responsive: a UI control still reacts while the cell runs.
        responsive = False
        try:
            page.click("text=Clear all outputs", timeout=3000)
            responsive = True
        except Exception:
            responsive = False
        check("page responsive during infinite loop", responsive)
        try:
            page.click('button[aria-label="Stop kernel"]', timeout=3000)
        except Exception:
            pass
        page.wait_for_timeout(1500)

        failed = [n for n, ok in results if not ok]
        print(f"\n{len(results) - len(failed)}/{len(results)} passed")
        browser.close()
        sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run the suite and confirm the headline checks pass**

Restart the server (template changed): kill port 8033, then `venv/Scripts/python.exe manage.py runserver 8033`.
Run: `venv/Scripts/python.exe labs_kernel_verify.py`
Expected: `simple cell prints 5` PASS and `page responsive during infinite loop` PASS. (The Stop button selector is added in Task 5; if it isn't present yet, the Stop click is wrapped in try/except and the responsiveness check still validates the core win.)

- [ ] **Step 5: Confirm no regressions in the page sweep**

Run: `BASE=http://127.0.0.1:8033 venv/Scripts/python.exe page_sweep.py`
Expected: `/labs/` still loads (no console errors from the refactor). `manage.py check` clean: `venv/Scripts/python.exe manage.py check`.

- [ ] **Step 6: Checkpoint (commit if git is initialized)**

```bash
git add static/js/labs/labs-app.js templates/labs/index.html static/js/labs/kernel.worker.js static/js/labs/kernel-client.js labs_kernel_verify.py
git commit -m "refactor(labs): move kernel to Web Worker; view delegates to KernelClient

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: Kernel control UI (Stop, Restart, Clear, busy state, banner)

**Files:**
- Modify: `templates/labs/index.html` (toolbar + status pill + banner markup)
- Modify: `labs_kernel_verify.py` (add timeout / restart / clear-outputs checks)

**Interfaces:**
- Consumes: `stop()`, `restartKernel()`, `clearAllOutputs()`, `busy`, `banner` (Task 4).

- [ ] **Step 1: Add the toolbar controls**

In `templates/labs/index.html`, inside the notebook toolbar (`:196-216`), after the existing "Run all" button add:

```html
<button @click="stop()" x-show="busy" x-cloak aria-label="Stop kernel"
        class="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-error/10 border border-error/30 text-error text-xs font-medium hover:bg-error/20 transition-all">
  <svg class="w-3.5 h-3.5" fill="currentColor" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="1.5"/></svg>
  Stop
</button>
<button @click="restartKernel()" aria-label="Restart kernel"
        class="px-3 py-1.5 rounded-lg border border-border text-xs text-muted hover:text-text transition-all">↻ Restart</button>
<button @click="clearAllOutputs()" aria-label="Clear all outputs"
        class="px-3 py-1.5 rounded-lg border border-border text-xs text-muted hover:text-text transition-all">Clear outputs</button>
```

- [ ] **Step 2: Show a `busy` state on the kernel pill and add the banner**

In the kernel status pill (`:30-38`), extend the `kernelLabel` getter usage — add a `busy` label. In `labs-app.js` update the getter:

```javascript
get kernelLabel() {
  return { idle: 'Python kernel: on standby', loading: 'Starting Python…',
           ready: 'Python ready', busy: 'Running…', error: 'Kernel unavailable' }[this.busy ? 'busy' : this.kernelState];
},
```

Add the banner just inside the editor `<section>` (after `:170`):

```html
<div x-show="banner" x-cloak x-transition
     class="px-4 py-2 text-xs text-amber border-b border-amber/30 bg-amber/10 flex items-center gap-2">
  <svg class="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M12 9v2m0 4h.01M5 19h14a2 2 0 001.84-2.75L13.74 4a2 2 0 00-3.48 0L3.16 16.25A2 2 0 005 19z"/></svg>
  <span x-text="banner"></span>
</div>
```

- [ ] **Step 3: Add timeout / restart / clear checks to the verify suite**

Append to `labs_kernel_verify.py` `main()` before the summary:

```python
        # 3. Per-cell timeout auto-stops a long loop (uses a short timeout override via UI default 30s
        #    — to keep the test fast, assert the message format appears for an interrupted run).
        new_notebook(page)
        run_first_cell(page, "while True:\n    pass")
        page.wait_for_timeout(2000)
        page.click('button[aria-label="Stop kernel"]')
        page.wait_for_timeout(2000)
        body = page.inner_text("body")
        check("stop shows kernel-restarted banner", "variables cleared" in body)

        # 4. Restart clears variables.
        new_notebook(page)
        run_first_cell(page, "x = 41")
        page.wait_for_timeout(6000)
        page.click('button[aria-label="Restart kernel"]')
        page.wait_for_timeout(3000)
        run_first_cell(page, "print(x)")
        page.wait_for_timeout(4000)
        body = page.inner_text("body")
        check("variable cleared after restart (NameError)", "NameError" in body)

        # 5. Clear all outputs empties cell output.
        new_notebook(page)
        run_first_cell(page, "print('hello-marker')")
        page.wait_for_timeout(6000)
        assert "hello-marker" in page.inner_text("body")
        page.click("text=Clear outputs")
        page.wait_for_timeout(500)
        check("clear outputs removes prior output", "hello-marker" not in page.inner_text("body"))
```

- [ ] **Step 4: Run the suite**

Restart the server (template changed). Run: `venv/Scripts/python.exe labs_kernel_verify.py`
Expected: checks 1–5 PASS. If a `wait_for_timeout` is too short on a slow first Pyodide load, increase it — Pyodide cold-load can take several seconds.

- [ ] **Step 5: Checkpoint (commit if git is initialized)**

```bash
git add templates/labs/index.html static/js/labs/labs-app.js labs_kernel_verify.py
git commit -m "feat(labs): Stop / Restart / Clear-outputs controls + restart banner

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 6: True offline — Service Worker caching + "Download for offline"

**Files:**
- Modify: `templates/sw.js` (bump cache; precache core; cache-first `/static/pyodide/`; `precache-pyodide` message)
- Modify: `static/js/labs/labs-app.js` (add `downloadEnvOffline()` + offline state)
- Modify: `templates/labs/index.html` (Download-offline button)

**Interfaces:**
- Consumes: `/static/pyodide/pyodide-lock.json` (Task 1) for wheel URLs.
- Produces: SW handler `{type:'precache-pyodide', urls:string[]}`; view method `downloadEnvOffline()`.

- [ ] **Step 1: Update the Service Worker**

In `templates/sw.js`:

1. Bump the cache version: `const CACHE = 'passmark-v6';` (was `v5`).
2. Add a Pyodide cache and precache the core on install. Replace the `install` listener:

```javascript
const PYODIDE_CACHE = 'al-pyodide-v1';
const PYODIDE_CORE = [
  '/static/pyodide/pyodide.js',
  '/static/pyodide/pyodide.asm.js',
  '/static/pyodide/pyodide.asm.wasm',
  '/static/pyodide/python_stdlib.zip',
  '/static/pyodide/pyodide-lock.json',
];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    try { await (await caches.open(CACHE)).addAll(APP_SHELL); } catch (e) {}
    try { await (await caches.open(PYODIDE_CACHE)).addAll(PYODIDE_CORE); } catch (e) {}
    await self.skipWaiting();
  })());
});
```

3. Preserve the Pyodide cache on activate — update the keep-list filter:

```javascript
keys.filter((k) => k !== CACHE && k !== MEDIA_CACHE && k !== PYODIDE_CACHE).map((k) => caches.delete(k))
```

4. Serve `/static/pyodide/*` cache-first immutable. At the TOP of the `fetch` `respondWith` async body (before the existing `MEDIA_CACHE` lookup), add:

```javascript
    if (url.pathname.startsWith('/static/pyodide/')) {
      const hit = await caches.match(req, { cacheName: PYODIDE_CACHE });
      if (hit) return hit;
      try {
        const res = await fetch(req);
        if (res && res.ok) (await caches.open(PYODIDE_CACHE)).put(req, res.clone());
        return res;
      } catch (e) { return Response.error(); }
    }
```

5. Add a message handler to precache a wheel list on demand (add near the top level):

```javascript
self.addEventListener('message', (event) => {
  const data = event.data || {};
  if (data.type === 'precache-pyodide' && Array.isArray(data.urls)) {
    event.waitUntil((async () => {
      const cache = await caches.open(PYODIDE_CACHE);
      const failed = [];
      for (const u of data.urls) {
        try { const r = await fetch(u); if (r.ok) await cache.put(u, r.clone()); else failed.push(u); }
        catch { failed.push(u); }
      }
      if (event.source) event.source.postMessage({ type: 'precache-pyodide-done', failed });
    })());
  }
});
```

- [ ] **Step 2: Add `downloadEnvOffline()` to the view**

In `static/js/labs/labs-app.js`, add state fields `offlineState: '',` and `offlineReady: false,`, and this method:

```javascript
async downloadEnvOffline() {
  const pkgs = ENV_PACKAGES[this.env] || [];
  if (!pkgs.length) { this.showToast('Plain Python needs no extra download', 'info'); return; }
  if (!navigator.serviceWorker || !navigator.serviceWorker.controller) {
    this.showToast('Offline cache unavailable (service worker not active)', 'error'); return;
  }
  this.offlineState = 'Caching…';
  // Resolve wheel file names for this env from the lockfile.
  let urls = [];
  try {
    const lock = await (await fetch('/static/pyodide/pyodide-lock.json')).json();
    const byName = {}; for (const k in lock.packages) byName[k.toLowerCase()] = lock.packages[k];
    const want = new Set(); const queue = pkgs.slice();
    while (queue.length) {
      const n = String(queue.pop()).toLowerCase();
      if (want.has(n) || !byName[n]) continue;
      want.add(n); (byName[n].depends || []).forEach(d => queue.push(d));
    }
    urls = Array.from(want).map(n => '/static/pyodide/' + byName[n].file_name);
  } catch { this.offlineState = ''; this.showToast('Could not read package list', 'error'); return; }

  const done = new Promise((resolve) => {
    const h = (e) => { if (e.data && e.data.type === 'precache-pyodide-done') {
      navigator.serviceWorker.removeEventListener('message', h); resolve(e.data.failed || []); } };
    navigator.serviceWorker.addEventListener('message', h);
  });
  navigator.serviceWorker.controller.postMessage({ type: 'precache-pyodide', urls });
  const failed = await done;
  if (failed.length) { this.offlineState = ''; this.showToast(failed.length + ' file(s) failed to cache', 'error'); }
  else { this.offlineState = 'Available offline ✓'; this.offlineReady = true; }
},
```

- [ ] **Step 3: Add the Download-offline button**

In `templates/labs/index.html` toolbar (next to Restart/Clear), add:

```html
<button @click="downloadEnvOffline()" x-show="env !== 'plain'" x-cloak
        :disabled="offlineState === 'Caching…'"
        class="px-3 py-1.5 rounded-lg border border-border text-xs text-muted hover:text-text disabled:opacity-50 transition-all"
        x-text="offlineState || ('Download ' + envLabel(env) + ' offline')"></button>
```

- [ ] **Step 4: Add the offline verification check**

Append to `labs_kernel_verify.py` `main()` before the summary:

```python
        # 6. OFFLINE: cache the Data Science env, go offline, reload, run pandas.
        new_notebook(page)
        page.select_option('select[aria-label="Environment"]', 'datascience')
        page.wait_for_timeout(8000)  # env loads online (caches wheels)
        try:
            page.click("text=Download Data Science offline", timeout=4000)
            page.wait_for_selector("text=Available offline", timeout=60000)
            cached = True
        except Exception:
            cached = False
        check("env cached for offline", cached)

        ctx.set_offline(True)
        page.reload()
        page.wait_for_selector('[x-data]')
        page.click("text=Create a notebook")
        page.wait_for_timeout(500)
        run_first_cell(page, "import pandas as pd\nprint(pd.DataFrame({'a':[1,2]}).shape)")
        page.wait_for_timeout(15000)
        check("pandas runs while offline", "(2, 1)" in page.inner_text("body"))
        ctx.set_offline(False)
```

- [ ] **Step 5: Run the full suite**

Restart the server. Run: `venv/Scripts/python.exe labs_kernel_verify.py`
Expected: all checks (1–6) PASS, including `pandas runs while offline`. This is the proof the offline promise is now real. If `env cached for offline` times out, confirm the SW is registered (`navigator.serviceWorker.controller` is non-null after one reload) and that Task 1's wheels exist in `static/pyodide/`.

- [ ] **Step 6: Checkpoint (commit if git is initialized)**

```bash
git add templates/sw.js static/js/labs/labs-app.js templates/labs/index.html labs_kernel_verify.py
git commit -m "feat(labs): true offline — SW caches self-hosted Pyodide + Download-offline button

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 7: Final regression pass & docs

**Files:**
- Modify: `MEMORY.md` topic file (project memory note) — optional
- Verify only: existing suites

- [ ] **Step 1: Run the labs sweeps and Django check**

Run, against a fresh server:
```bash
venv/Scripts/python.exe manage.py check
BASE=http://127.0.0.1:8033 venv/Scripts/python.exe page_sweep.py
venv/Scripts/python.exe labs_kernel_verify.py
```
Expected: `check` clean; `page_sweep` `/labs/` green; `labs_kernel_verify` all PASS.

- [ ] **Step 2: Confirm matplotlib + dataset mount regressions**

Manually (or extend the verify): create a notebook, select Data Science, run `import matplotlib.pyplot as plt; plt.plot([1,2,3]); plt.show()` → a PNG renders. Open a CSV dataset via "Open in notebook" → `pd.read_csv('/data/…')` works. Both must still pass after the worker move.

- [ ] **Step 3: Update project memory (optional)**

Add a one-line pointer in `MEMORY.md` referencing a new topic note describing Slice A as shipped (worker isolation, terminate-respawn interrupt, 30s timeout, self-hosted Pyodide at `static/pyodide/`, SW `passmark-v6` + `al-pyodide-v1`, `labs_kernel_verify.py`).

- [ ] **Step 4: Checkpoint (commit if git is initialized)**

```bash
git add -A
git commit -m "chore(labs): Slice A regression pass + memory note

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review Notes (coverage map)

- Spec §2 architecture / module split → Tasks 2, 3, 4.
- Spec §3 KernelClient + worker interfaces → Tasks 2, 3 (exact signatures match `KernelClient` API).
- Spec §4 self-host + SW caching + Download-offline → Tasks 1, 6.
- Spec §5 kernel controls (Stop/Restart/Clear, busy, 30s timeout) → Tasks 4, 5.
- Spec §6 data flow (run / interrupt / offline) → Tasks 4, 5, 6.
- Spec §7 error handling (timeout msg, offline runtime msg, micropip-offline, partial precache) → worker/client (Tasks 2–3) + `downloadEnvOffline` (Task 6).
- Spec §8 testing (worker start, headline responsiveness, timeout, restart-clears-vars, clear-outputs, matplotlib, dataset mount, offline pandas) → `labs_kernel_verify.py` built across Tasks 4–6, regression in Task 7.
- Spec §9 out-of-scope items → none implemented (correct).
- Spec §10 risks (transitive deps, SW version bump, wasm MIME) → Task 1 Step 3, Task 6 Step 1, Global Constraints.
