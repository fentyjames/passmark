# Code Labs — Slice C: Autograder Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a notebook author mark any code cell as a checkpoint (hidden `assert` test or expected output) and give the student instant in-notebook pass/fail + score, entirely client-side.

**Architecture:** A checkpoint is metadata on a code cell in the existing `content.cells[]` JSON. Grading reuses the existing `KernelClient.run()` — `assert` checks run the hidden test as a silent second run in the same namespace; `output` checks compare normalized text in JS. A new pure `grader.js` module owns the comparison/summary logic; `labs-app.js` orchestrates; `index.html` renders an author editor, attempt tag, result badge, and header summary chip. No backend.

**Tech Stack:** Alpine.js, Pyodide-in-Web-Worker (unchanged), CodeJar editor, Service Worker cache, plain ES (no build).

## Global Constraints

- **Front-end only.** No Python/Django/model/migration/serializer/URL/API changes anywhere in this slice. A diff touching `apps/` Python is out of scope.
- Files in scope: `static/js/labs/grader.js` (new), `static/js/labs/labs-app.js`, `templates/labs/index.html`, `templates/sw.js`, `labs_autograder_verify.py` (new).
- Grading does **not** modify `kernel.worker.js` or `kernel-client.js`.
- Check kinds: `assert` and `output`; output match modes: `exact` (default) and `contains` only. No numeric/regex matching.
- Asset cache-busting must stay consistent: `labs-app.js?v=13`, new `grader.js?v=1`, SW `passmark-v9` with `grader.js` in `APP_SHELL`. `kernel-client.js?v=3`, worker `?v=3`, `ipynb.js?v=1` unchanged.
- Start the dev server for any live check with an UPPERCASE drive path and venv Python: `E:\passmark\venv\Scripts\python.exe manage.py runserver 8033`. The user's own server runs on `:8001` — never touch it. Kill any `:8033` server you start. Test student: `uitest@passmark.test` / `UiTest1234!`.
- Commit trailer exactly: `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
- `git add` only the named files per task; the repo has unrelated untracked/modified scratch (`.superpowers/sdd/*`, `docker-jitsi-meet`, `video.mp4`) that must never be staged.

---

## Task 0: Confirm branch

**Files:** none (branch already exists).

- [ ] **Step 1: Verify you are on `labs-slice-c`**

The design spec was committed on branch `labs-slice-c` (based on `labs-slice-b`). Confirm:
```bash
git branch --show-current
```
Expected: `labs-slice-c`. If not, `git checkout labs-slice-c`. Record the current HEAD commit as the baseline (it is the spec commit `65fe928` or later). Do not create a new branch.

---

## Task 1: `grader.js` pure module + SW precache + script tag

**Files:**
- Create: `static/js/labs/grader.js`
- Modify: `templates/sw.js` (CACHE bump + APP_SHELL)
- Modify: `templates/labs/index.html` (script tag)

**Interfaces:**
- Produces: `window.AlGrader` with:
  - `normalizeOutput(s: any) -> string`
  - `compareOutput(actual, expected, match: 'exact'|'contains') -> boolean`
  - `isValidCheckpoint(cp) -> boolean`
  - `maxPoints(cp) -> number` (integer ≥ 1, default 1)
  - `gradeOutput(cell, cp) -> {status:'pass'|'fail', points, max, message}` (pure; reads `cell.out.result`/`cell.out.text`/`cell.out.err`)
  - `summarize(cells) -> {passed, total, earned, possible}`
  Consumed by Task 2 (`labs-app.js`).

- [ ] **Step 1: Create `static/js/labs/grader.js`**

```javascript
/* grader.js — pure autograder helpers for Code Labs checkpoints. No kernel, no DOM. */
(function () {
  function normalizeOutput(s) {
    if (s == null) return '';
    return String(s)
      .replace(/\r\n/g, '\n')
      .replace(/\r/g, '\n')
      .split('\n')
      .map(function (line) { return line.replace(/\s+$/, ''); })  // strip trailing ws per line
      .join('\n')
      .replace(/\n+$/, '');                                       // drop trailing blank line(s)
  }

  function compareOutput(actual, expected, match) {
    var a = normalizeOutput(actual);
    var e = normalizeOutput(expected);
    if (match === 'contains') return a.indexOf(e) !== -1;
    return a === e;   // 'exact' (default)
  }

  function maxPoints(cp) {
    var n = parseInt(cp && cp.points, 10);
    return (isFinite(n) && n >= 1) ? n : 1;
  }

  function isValidCheckpoint(cp) {
    if (!cp || (cp.kind !== 'assert' && cp.kind !== 'output')) return false;
    if (cp.kind === 'assert') return !!(cp.test && String(cp.test).trim());
    return !!(cp.expected != null && String(cp.expected).trim() !== '');  // output
  }

  // Pure grader for OUTPUT checkpoints. cell.out carries result/text/err.
  function gradeOutput(cell, cp) {
    var max = maxPoints(cp);
    var out = (cell && cell.out) ? cell.out : {};
    if (out.err) {
      return { status: 'fail', points: 0, max: max, message: (cp.hint ? cp.hint + '\n' : '') + out.err };
    }
    var actual = (out.result && out.result.length) ? out.result : (out.text || '');
    var ok = compareOutput(actual, cp.expected, cp.match || 'exact');
    if (ok) return { status: 'pass', points: max, max: max, message: '' };
    var got = normalizeOutput(actual).slice(0, 120);
    var want = normalizeOutput(cp.expected).slice(0, 120);
    return {
      status: 'fail', points: 0, max: max,
      message: (cp.hint ? cp.hint + '\n' : '') + 'Expected: ' + want + '\nGot: ' + got,
    };
  }

  function summarize(cells) {
    var passed = 0, total = 0, earned = 0, possible = 0;
    (cells || []).forEach(function (c) {
      if (!isValidCheckpoint(c.checkpoint)) return;
      var max = maxPoints(c.checkpoint);
      total += 1; possible += max;
      var chk = c.out && c.out.check;
      if (chk && chk.status === 'pass') { passed += 1; earned += max; }
    });
    return { passed: passed, total: total, earned: earned, possible: possible };
  }

  window.AlGrader = {
    normalizeOutput: normalizeOutput,
    compareOutput: compareOutput,
    maxPoints: maxPoints,
    isValidCheckpoint: isValidCheckpoint,
    gradeOutput: gradeOutput,
    summarize: summarize,
  };
})();
```

- [ ] **Step 2: Syntax-check the module**

Run: `node --check static/js/labs/grader.js`
Expected: no output, exit 0.

- [ ] **Step 3: Precache `grader.js` in the service worker**

In `templates/sw.js`, bump the cache name (line 2):
```javascript
const CACHE = 'passmark-v9';
```
And add `grader.js` to `APP_SHELL` immediately after the `ipynb.js` entry (line 13):
```javascript
  '/static/js/labs/ipynb.js',
  '/static/js/labs/grader.js',
```

- [ ] **Step 4: Load `grader.js` before `labs-app.js`**

In `templates/labs/index.html`, the labs script block is (lines 633-635):
```html
<script src="{% static 'js/labs/kernel-client.js' %}?v=3"></script>
<script src="{% static 'js/labs/ipynb.js' %}?v=1"></script>
<script src="{% static 'js/labs/labs-app.js' %}?v=12"></script>
```
Change it to add `grader.js` and bump `labs-app.js` to `?v=13`:
```html
<script src="{% static 'js/labs/kernel-client.js' %}?v=3"></script>
<script src="{% static 'js/labs/ipynb.js' %}?v=1"></script>
<script src="{% static 'js/labs/grader.js' %}?v=1"></script>
<script src="{% static 'js/labs/labs-app.js' %}?v=13"></script>
```
(`labs-app.js` gets its new code in Task 2; bumping the version here is harmless and keeps the asset fresh.)

- [ ] **Step 5: Confirm the file serves**

Start a fresh server (`E:\passmark\venv\Scripts\python.exe manage.py runserver 8033`), then:
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8033/static/js/labs/grader.js
```
Expected: `200`. Kill the server.

- [ ] **Step 6: Commit**

```bash
git add static/js/labs/grader.js templates/sw.js templates/labs/index.html
git commit -m "feat(labs): grader.js pure checkpoint helpers + SW precache (passmark-v9)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: `labs-app.js` — checkpoint state, grading, persistence

**Files:**
- Modify: `static/js/labs/labs-app.js`

**Interfaces:**
- Consumes: `window.AlGrader.*` (Task 1); existing `KernelClient.run(code, {timeoutMs}) -> {result, html, imgs, vars, error, interrupted}`.
- Produces: on the `labsApp()` Alpine component — state `authorMode` (bool) and `_grading` (bool); methods `gradeCheckpoint(cell)`, `makeCheckpoint(cell)`, `removeCheckpoint(cell)`, `markCheckpointDirty()`; getters `checkpointSummary` (`{passed,total,earned,possible}`) and `hasCheckpoints` (bool). Cells gain an optional `checkpoint` object and `cell.out.check` result. Consumed by Task 3 (`index.html`) and Task 4 (verify).

- [ ] **Step 1: Add `authorMode` + `_grading` state**

In `static/js/labs/labs-app.js`, the state block has (line 42) `_activeCell: null,` and (line 55) `variables: [],`. Add two fields. Change:
```javascript
    _activeCell: null,
```
to:
```javascript
    _activeCell: null,
    _grading: false,         // true during a silent checkpoint-grading run
```
and change:
```javascript
    variables: [],
```
to:
```javascript
    variables: [],
    authorMode: false,       // toolbar toggle — reveal checkpoint editors
```

- [ ] **Step 2: Make the stream handler ignore the silent grading run**

In `init()` the kernel is wired (line 78):
```javascript
        onStream: ({ text }) => { if (this._activeCell) this._activeCell.out.text += text; },
```
Change it to also guard on `_grading`:
```javascript
        onStream: ({ text }) => { if (this._activeCell && !this._grading) this._activeCell.out.text += text; },
```

- [ ] **Step 3: Restore `checkpoint` + `out.check` when opening a notebook**

In `openLoaded()` the cells are mapped (lines 186-191):
```javascript
      this.cells = raw.map(c => ({
        id: c.id || this.uid(), type: c.type || 'code', source: c.source || '',
        out: { text: '', err: '', result: '', html: '', imgs: [] }, running: false,
        editing: (c.type === 'markdown') ? false : false,
        collapsed: false, execCount: null,
      }));
```
Replace with (restores persisted checkpoint + last result):
```javascript
      this.cells = raw.map(c => ({
        id: c.id || this.uid(), type: c.type || 'code', source: c.source || '',
        out: { text: '', err: '', result: '', html: '', imgs: [], check: c.check || null }, running: false,
        checkpoint: c.checkpoint || null,
        editing: false,
        collapsed: false, execCount: null,
      }));
```

- [ ] **Step 4: Persist `checkpoint` + `out.check` on save**

In `save()` the content is built (lines 231-233):
```javascript
      const content = {
        cells: this.cells.map(c => ({ id: c.id, type: c.type, source: c.source })),
      };
```
Replace with:
```javascript
      const content = {
        cells: this.cells.map(c => {
          const o = { id: c.id, type: c.type, source: c.source };
          if (c.checkpoint) o.checkpoint = c.checkpoint;
          if (c.out && c.out.check) o.check = c.out.check;
          return o;
        }),
      };
```

- [ ] **Step 5: Carry a `check` slot in the other cell `out` literals**

For shape consistency (so re-runs clear the prior badge), add `check: null` to the `out` literals in `addCell` and `duplicateCell`, and to the `runCell` reset.

In `addCell` (line 310):
```javascript
                     out: { text: '', err: '', result: '', html: '', imgs: [] },
```
→
```javascript
                     out: { text: '', err: '', result: '', html: '', imgs: [], check: null },
```

In `duplicateCell` (line 336):
```javascript
        out: { text: '', err: '', result: '', html: '', imgs: [] }, running: false,
```
→
```javascript
        out: { text: '', err: '', result: '', html: '', imgs: [], check: null }, running: false,
```

In `runCell` (line 463):
```javascript
      cell.out = { text: '', err: '', result: '', html: '', imgs: [] };
```
→
```javascript
      cell.out = { text: '', err: '', result: '', html: '', imgs: [], check: null };
```

- [ ] **Step 6: Grade a checkpoint cell at the end of `runCell`**

In `runCell` the success path ends (lines 472-481):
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
Append a grading call right after that `if/else` block (still inside the `try`, before the `catch`):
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
        if (!res.interrupted && AlGrader.isValidCheckpoint(cell.checkpoint)) {
          await this.gradeCheckpoint(cell);
        }
```

- [ ] **Step 7: Add the grading + authoring methods**

Insert these methods immediately after `runCell` closes (after line 488, before `runAll`):
```javascript
    /* ── checkpoints (Slice C) ────────────────────── */
    async gradeCheckpoint(cell) {
      const cp = cell.checkpoint;
      if (!AlGrader.isValidCheckpoint(cp)) return;
      const max = AlGrader.maxPoints(cp);
      // Student's own cell errored → fail with their error; don't run a test against broken code.
      if (cell.out.err) {
        cell.out.check = { status: 'fail', points: 0, max, message: (cp.hint ? cp.hint + '\n' : '') + cell.out.err };
        return;
      }
      if (cp.kind === 'output') {
        cell.out.check = AlGrader.gradeOutput(cell, cp);
        return;
      }
      // assert: run the hidden test as a SILENT second run in the same namespace.
      this._grading = true;
      const prevActive = this._activeCell;
      this._activeCell = null;            // streams from the test have nowhere to write
      let res;
      try {
        res = await this.kernel.run(cp.test, { timeoutMs: 30000 });
      } finally {
        this._grading = false;
        this._activeCell = prevActive;
      }
      if (res.interrupted) {
        cell.out.check = { status: 'error', points: 0, max, message: 'Could not grade — run the cell again.' };
      } else if (res.error) {
        cell.out.check = { status: 'fail', points: 0, max, message: (cp.hint ? cp.hint + '\n' : '') + res.error };
      } else {
        cell.out.check = { status: 'pass', points: max, max, message: '' };
      }
    },

    makeCheckpoint(cell) {
      if (cell.type !== 'code') return;
      if (!cell.checkpoint) {
        cell.checkpoint = { kind: 'assert', test: '', expected: '', match: 'exact', points: 1, hint: '' };
      }
      this.dirty = true;
    },
    removeCheckpoint(cell) {
      cell.checkpoint = null;
      if (cell.out) cell.out.check = null;
      this.dirty = true;
    },
    markCheckpointDirty() { this.dirty = true; },

    get checkpointSummary() { return AlGrader.summarize(this.cells); },
    get hasCheckpoints() { return this.checkpointSummary.total > 0; },
```

- [ ] **Step 8: Syntax-check**

Run: `node --check static/js/labs/labs-app.js`
Expected: no output, exit 0.

- [ ] **Step 9: Commit**

```bash
git add static/js/labs/labs-app.js
git commit -m "feat(labs): checkpoint grading, author/summary state, persistence

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: `index.html` — author toggle, editor, badge, summary chip, CSS

**Files:**
- Modify: `templates/labs/index.html`

**Interfaces:**
- Consumes: `authorMode`, `checkpointSummary`, `hasCheckpoints`, `makeCheckpoint`, `removeCheckpoint`, `markCheckpointDirty`, `cell.checkpoint`, `cell.out.check` (Task 2).

- [ ] **Step 1: Add the header summary chip**

In `templates/labs/index.html`, find the Restart button (line 369):
```html
            <button @click="restartKernel()" aria-label="Restart kernel"
```
Insert this chip immediately **before** it:
```html
            <div x-show="hasCheckpoints" x-cloak class="labs-ckpt-chip"
                 :class="checkpointSummary.passed === checkpointSummary.total ? 'labs-ckpt-chip-done' : ''"
                 :title="checkpointSummary.earned + ' of ' + checkpointSummary.possible + ' points'">
              🎯 <span x-text="checkpointSummary.passed + '/' + checkpointSummary.total"></span> checkpoints ·
              <span x-text="checkpointSummary.earned + '/' + checkpointSummary.possible"></span> pts
            </div>
```

- [ ] **Step 2: Add the author-mode toolbar toggle**

Find the cell-visibility group (line 433):
```html
            <div class="flex items-center gap-0.5 ml-auto" role="group" aria-label="Cell visibility">
```
Insert this toggle immediately **before** it:
```html
            <button @click="authorMode = !authorMode" aria-label="Author checkpoints" :aria-pressed="authorMode"
                    :title="authorMode ? 'Exit checkpoint author mode' : 'Author checkpoints'"
                    class="flex items-center gap-1 px-2 py-1.5 rounded-lg border border-transparent text-xs transition-all"
                    :class="authorMode ? 'bg-sky text-white' : 'text-muted hover:text-text hover:border-border/70'">
              🎯 <span>Author</span>
            </button>
```

- [ ] **Step 3: Add the per-cell checkpoint block (editor / tag / badge)**

In the code-cell template, the output `<div>` closes and then the code-cell wrapper closes (lines 528-530):
```html
                        </div>
                      </div>
                    </div>
                  </template>
```
The first `</div>` (528) closes `.labs-output`; the second (529) closes `<div x-show="!cell.collapsed">`. Insert the checkpoint block **between** them — after `.labs-output` closes, before the `x-show="!cell.collapsed"` wrapper closes:
```html
                        </div>
                      </div>

                      <!-- Checkpoint UI (Slice C): author editor / attempt tag / result badge -->
                      <div class="labs-ckpt" x-show="cell.type === 'code'">
                        <template x-if="authorMode">
                          <div>
                            <template x-if="!cell.checkpoint">
                              <button @click.stop="makeCheckpoint(cell)" class="labs-ckpt-add">🎯 Make checkpoint</button>
                            </template>
                            <template x-if="cell.checkpoint">
                              <div class="labs-ckpt-form" @click.stop>
                                <div class="labs-ckpt-row">
                                  <select x-model="cell.checkpoint.kind" @change="markCheckpointDirty()" aria-label="Checkpoint kind">
                                    <option value="assert">Hidden test (assert)</option>
                                    <option value="output">Expected output</option>
                                  </select>
                                  <label class="labs-ckpt-pts">Points
                                    <input type="number" min="1" x-model.number="cell.checkpoint.points"
                                           @input="markCheckpointDirty()" aria-label="Points" />
                                  </label>
                                  <button @click="removeCheckpoint(cell)" class="labs-ckpt-rm" title="Remove checkpoint">Remove</button>
                                </div>
                                <template x-if="cell.checkpoint.kind === 'assert'">
                                  <textarea x-model="cell.checkpoint.test" @input="markCheckpointDirty()" rows="3" spellcheck="false"
                                            placeholder="Hidden test code, e.g.  assert add(2, 3) == 5" aria-label="Test code"></textarea>
                                </template>
                                <template x-if="cell.checkpoint.kind === 'output'">
                                  <div class="labs-ckpt-row">
                                    <textarea x-model="cell.checkpoint.expected" @input="markCheckpointDirty()" rows="2" spellcheck="false"
                                              placeholder="Expected output text" aria-label="Expected output"></textarea>
                                    <select x-model="cell.checkpoint.match" @change="markCheckpointDirty()" aria-label="Match mode">
                                      <option value="exact">Exact</option>
                                      <option value="contains">Contains</option>
                                    </select>
                                  </div>
                                </template>
                                <input x-model="cell.checkpoint.hint" @input="markCheckpointDirty()"
                                       placeholder="Hint shown on failure (optional)" aria-label="Hint" class="labs-ckpt-hintin" />
                              </div>
                            </template>
                          </div>
                        </template>

                        <template x-if="!authorMode && cell.checkpoint && (cell.checkpoint.kind === 'assert' ? !!cell.checkpoint.test : (cell.checkpoint.expected != null && cell.checkpoint.expected !== ''))">
                          <div class="labs-ckpt-tag">
                            🎯 Checkpoint · <span x-text="(parseInt(cell.checkpoint.points, 10) || 1)"></span> pts
                          </div>
                        </template>

                        <template x-if="cell.out && cell.out.check">
                          <div class="labs-ckpt-badge"
                               :class="cell.out.check.status === 'pass' ? 'labs-ckpt-pass' : (cell.out.check.status === 'error' ? 'labs-ckpt-warn' : 'labs-ckpt-fail')">
                            <span x-text="cell.out.check.status === 'pass' ? ('✓ Passed · ' + cell.out.check.points + ' pts') : (cell.out.check.status === 'error' ? '⚠ Could not grade' : ('✗ Not yet · 0/' + cell.out.check.max + ' pts'))"></span>
                            <pre x-show="cell.out.check.message" class="labs-ckpt-msg" x-text="cell.out.check.message"></pre>
                          </div>
                        </template>
                      </div>
                    </div>
                  </template>
```

- [ ] **Step 4: Add the checkpoint CSS**

The labs CSS lives in a `<style>` block; the rich-output rules end around line 118. Immediately after the `.labs-rich td:first-child …` rule (line 118), add:
```css
/* Checkpoints (Slice C) */
.labs-ckpt-chip { display:inline-flex; align-items:center; gap:4px; padding:2px 9px; border-radius:9999px;
  font-size:11px; font-weight:600; background:var(--t-surf2); color:var(--t-muted); border:1px solid var(--t-border); white-space:nowrap; }
.labs-ckpt-chip-done { color:#16794d; border-color:#16794d55; background:#16794d12; }
.labs-ckpt { margin-top:6px; }
.labs-ckpt-add { font-size:11px; color:var(--t-muted); border:1px dashed var(--t-border); border-radius:8px; padding:3px 9px; background:transparent; cursor:pointer; }
.labs-ckpt-add:hover { color:var(--t-text); border-color:var(--t-text); }
.labs-ckpt-form { border:1px solid var(--t-border); border-radius:8px; padding:8px; background:var(--t-surf2); display:flex; flex-direction:column; gap:6px; }
.labs-ckpt-row { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.labs-ckpt-row textarea { flex:1 1 220px; }
.labs-ckpt-form textarea, .labs-ckpt-form select, .labs-ckpt-form input { font-size:12px; color:var(--t-text); background:var(--t-surf);
  border:1px solid var(--t-border); border-radius:6px; padding:4px 6px; outline:none; font-family:ui-monospace,monospace; }
.labs-ckpt-form textarea { width:100%; resize:vertical; }
.labs-ckpt-pts { font-size:11px; color:var(--t-muted); display:inline-flex; align-items:center; gap:4px; }
.labs-ckpt-pts input { width:54px; font-family:inherit; }
.labs-ckpt-hintin { width:100%; }
.labs-ckpt-rm { font-size:11px; color:var(--t-muted); border:1px solid var(--t-border); border-radius:6px; padding:3px 8px; background:transparent; cursor:pointer; margin-left:auto; }
.labs-ckpt-rm:hover { color:#c0392b; border-color:#c0392b55; }
.labs-ckpt-tag { display:inline-flex; align-items:center; gap:4px; font-size:11px; font-weight:600; color:#1d4ed8;
  background:#1d4ed812; border:1px solid #1d4ed833; border-radius:9999px; padding:2px 9px; }
.labs-ckpt-badge { margin-top:6px; font-size:12px; font-weight:600; border-radius:8px; padding:6px 10px; border:1px solid transparent; }
.labs-ckpt-pass { color:#16794d; background:#16794d12; border-color:#16794d33; }
.labs-ckpt-fail { color:#c0392b; background:#c0392b10; border-color:#c0392b33; }
.labs-ckpt-warn { color:#9a6700; background:#9a670012; border-color:#9a670033; }
.labs-ckpt-msg { margin-top:4px; font-weight:400; font-family:ui-monospace,monospace; font-size:11px; white-space:pre-wrap; color:inherit; opacity:0.95; }
```

- [ ] **Step 5: Manual smoke (server + browser)**

Restart the server (template cache: `runserver` must be restarted after `index.html` edits). Open `http://127.0.0.1:8033/labs/`, create a notebook. Toggle 🎯 Author → "Make checkpoint" appears on a code cell. Make one, choose Hidden test, type `assert add(2,3)==5`. Toggle Author off → the cell shows "🎯 Checkpoint · 1 pts". Confirm no console errors. Kill the server. (Behaviour is asserted end-to-end in Task 4.)

- [ ] **Step 6: Commit**

```bash
git add templates/labs/index.html
git commit -m "feat(labs): checkpoint author editor, attempt tag, result badge, summary chip

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: `labs_autograder_verify.py` live suite

**Files:**
- Create: `labs_autograder_verify.py`

**Interfaces:**
- Consumes the full feature (Tasks 1-3) on a running server.

- [ ] **Step 1: Create the verify suite**

Create `labs_autograder_verify.py`:
```python
"""
Smoke suite for Code Labs Slice C — autograder core (checkpoints).
Runs against a live dev server. Honours BASE / PASSMARK_BASE env (default :8033).

Usage:  venv/Scripts/python.exe labs_autograder_verify.py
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
    """Set the first code cell's source through the live CodeJar editor."""
    page.wait_for_selector('.cj-editor', timeout=10000)
    page.wait_for_timeout(300)
    page.evaluate(
        """(code) => {
            const el = document.querySelector('.al-page');
            if (!el) return;
            const data = Alpine.$data(el);
            const c = data.cells[0];
            const jar = data._editors[c.id];
            if (jar) jar.updateCode(code); else c.source = code;
        }""",
        code,
    )
    page.wait_for_timeout(200)


def set_checkpoint(page, cp):
    """Attach a checkpoint object to the first cell directly via Alpine state."""
    page.evaluate(
        """(cp) => {
            const el = document.querySelector('.al-page');
            if (!el) return;
            const d = Alpine.$data(el);
            d.cells[0].checkpoint = cp;
        }""",
        cp,
    )
    page.wait_for_timeout(150)


def run_first(page):
    page.evaluate("""() => {
        const el = document.querySelector('.al-page');
        if (el) window.Alpine.evaluate(el, 'runCell(cells[0])');
    }""")


def first_check(page):
    return page.evaluate("""() => {
        const el = document.querySelector('.al-page');
        if (!el) return null;
        const c = Alpine.$data(el).cells[0];
        return c.out ? c.out.check : null;
    }""")


def wait_for_check(page, timeout_ms=60000):
    """Poll the first cell's out.check until it is set (grading done)."""
    waited = 0
    while waited < timeout_ms:
        chk = first_check(page)
        if chk:
            return chk
        page.wait_for_timeout(500)
        waited += 500
    return None


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(accept_downloads=True)
        page = ctx.new_page()
        login(page)

        # 1+2. assert checkpoint: pass then fail+hint.
        new_notebook(page)
        set_code(page, "def add(a, b):\n    return a + b")
        set_checkpoint(page, {"kind": "assert", "test": "assert add(2, 3) == 5",
                              "expected": "", "match": "exact", "points": 2, "hint": "Add the two numbers."})
        run_first(page)
        chk = wait_for_check(page)
        check("assert checkpoint passes for correct code", chk and chk["status"] == "pass" and chk["points"] == 2)
        body = page.inner_text("body")
        check("passed badge + summary render", "✓ Passed" in body and "1/1" in body)

        # Break the solution → fail with hint + assertion detail.
        set_code(page, "def add(a, b):\n    return a - b")
        run_first(page)
        page.wait_for_timeout(4000)
        chk = first_check(page)
        check("assert checkpoint fails for wrong code", chk and chk["status"] == "fail")
        body = page.inner_text("body")
        check("failure shows hint + AssertionError", "Add the two numbers." in body and "AssertionError" in body)

        # 3+4. output checkpoint: pass then fail.
        new_notebook(page)
        set_code(page, "print(6)")
        set_checkpoint(page, {"kind": "output", "test": "", "expected": "6",
                              "match": "exact", "points": 1, "hint": "Print six."})
        run_first(page)
        chk = wait_for_check(page)
        check("output checkpoint passes when output matches", chk and chk["status"] == "pass")
        set_code(page, "print(5)")
        run_first(page)
        page.wait_for_timeout(3000)
        chk = first_check(page)
        check("output checkpoint fails when output differs", chk and chk["status"] == "fail")

        # 5. persistence: save, reload, badge restored.
        page.evaluate("""() => {
            const el = document.querySelector('.al-page');
            if (el) { const d = Alpine.$data(el); d.cells[0].source = 'print(6)'; }
        }""")
        set_checkpoint(page, {"kind": "output", "test": "", "expected": "6",
                              "match": "exact", "points": 1, "hint": ""})
        run_first(page)
        wait_for_check(page)
        nb_id = page.evaluate("""() => {
            const el = document.querySelector('.al-page');
            const d = Alpine.$data(el); d.save();
            return d.nb ? d.nb.id : null;
        }""")
        page.wait_for_timeout(2500)
        if nb_id:
            page.goto(f"{BASE}/labs/")
            page.wait_for_selector('[x-data]')
            page.evaluate(
                """(id) => {
                    const el = document.querySelector('.al-page');
                    const d = Alpine.$data(el);
                    const n = d.notebooks.find(x => x.id === id);
                    if (n) d.openLoaded(n);
                }""",
                nb_id,
            )
            page.wait_for_timeout(1500)
            chk = first_check(page)
            check("checkpoint result persists across reload", chk and chk["status"] == "pass")
        else:
            check("checkpoint result persists across reload", False)

        passed = sum(1 for _, ok in results if ok)
        print(f"\n{passed}/{len(results)} checks passed")
        browser.close()
        raise SystemExit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it against a fresh server**

Start `E:\passmark\venv\Scripts\python.exe manage.py runserver 8033`, then:
```bash
venv/Scripts/python.exe labs_autograder_verify.py
```
Expected: `7/7 checks passed`. If a check flakes on cold-load timing, raise the relevant `wait_for_timeout`/`wait_for_check` budget — do not change what is asserted. Kill the server when done.

- [ ] **Step 3: Commit**

```bash
git add labs_autograder_verify.py
git commit -m "test(labs): live autograder checkpoint verify suite (7 checks)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 5: Final regression, memory note & finish

**Files:**
- Verify only: existing suites.
- Memory note lives outside the repo (`C:\Users\fenty\.claude\projects\E--passmark\memory\`).

- [ ] **Step 1: Run the labs suites + Django check against a fresh server**

Restart the server, then run:
```bash
venv/Scripts/python.exe manage.py check
venv/Scripts/python.exe labs_autograder_verify.py
venv/Scripts/python.exe labs_uxwins_verify.py
venv/Scripts/python.exe labs_kernel_verify.py
venv/Scripts/python.exe labs_ui_verify.py
BASE=http://127.0.0.1:8033 venv/Scripts/python.exe page_sweep.py
```
Expected: `check` clean; `labs_autograder_verify` 7/7; `labs_uxwins_verify`, `labs_kernel_verify`, `labs_ui_verify` still green; `page_sweep` `/labs/` green. Kill the server.

- [ ] **Step 2: Update project memory**

Add a topic note `C:\Users\fenty\.claude\projects\E--passmark\memory\labs_slice_c.md` describing Slice C as shipped (checkpoint = code-cell metadata `{kind:'assert'|'output', test|expected, match, points, hint}`; client-side grading reusing the kernel run — assert = silent second run via `_grading`/`_activeCell=null`, output = `AlGrader.gradeOutput`; new pure `grader.js`/`window.AlGrader`; author/attempt modes via `authorMode`; header summary chip; persistence in `save()`/`openLoaded()` as `content.cells[].checkpoint` + `.check`; SW `passmark-v9` + `grader.js` precache; `labs-app.js?v=13`, `grader.js?v=1`; `labs_autograder_verify.py` 7/7; front-end only, gradebook/progress deferred to Slice C2). Add a one-line pointer in `MEMORY.md`. These memory files are outside the repo — do not `git add` them.

- [ ] **Step 3: Finish the branch**

Invoke the `superpowers:finishing-a-development-branch` skill to decide how to integrate `labs-slice-c`.

---

## Self-Review Notes (coverage map)

- Spec §3 checkpoint shape (assert/output, fields, inert when malformed) → Task 1 (`isValidCheckpoint`), Task 2 (`makeCheckpoint` defaults), Task 3 (editor + tag gating).
- Spec §3.1/§3.2 persistence via native Save, not `.ipynb` → Task 2 Steps 3-4 (`save`/`openLoaded`); no `.ipynb` change made.
- Spec §4 client-side grading, zero worker change (assert silent run, output JS compare, student-error short-circuit, kernel-busy → error) → Task 1 (`gradeOutput`), Task 2 Steps 2,6,7 (`gradeCheckpoint`).
- Spec §5 author/attempt modes + summary chip + soft-hidden → Task 2 (`authorMode`, getters), Task 3 (toggle, editor, tag, chip).
- Spec §6 files/`grader.js`/`labs-app.js?v=13`/SW v9 → Tasks 1-3.
- Spec §8 error-handling table → Task 1 `gradeOutput` (err path) + Task 2 `gradeCheckpoint` (interrupt/assert-error/student-error).
- Spec §9 testing (assert pass/fail+hint, output pass/fail, summary, persistence) + regressions → Task 4 + Task 5.
- Spec §10 out-of-scope → nothing built beyond the autograder core (correct).
- Spec §11 risks (re-run clears badge, silent-run isolation, output repr, SW bump) → Task 2 Step 5 (`check:null` reset), Step 2 (`_grading` guard), Task 1 (`gradeOutput`), Task 1 Step 3 (SW v9).
