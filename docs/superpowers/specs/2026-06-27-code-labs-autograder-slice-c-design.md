# Code Labs — Slice C: Autograder Core (Design)

> **Status:** Approved for planning.
> Scope: Third buildable slice of the Code Labs improvement program. Builds on
> Slice A (kernel-in-worker, self-hosted offline Pyodide) and Slice B (rich output,
> `.ipynb` I/O, dataset preview, variable inspector). Front-end only.

---

## 1. Goal

Let a notebook author mark any code cell as a **checkpoint** with a hidden check, and
give the student **instant, in-notebook pass/fail feedback with a score** when they run
it. Self-study only: no gradebook, no submission workflow, no server-authoritative
grading. The whole feature rides the existing notebook content JSON and kernel run path
— no models, no migration, no API, fully offline-capable, consistent with Slices A and B.

## 2. Background

Slice C on the roadmap (Slice B spec §10) bundles *auto-graded/checkpoint cells,
assignments, and progress*. Per the scoping decision for this slice, only the
**autograder core** ships now; instructor-authored graded assignments, a gradebook,
submissions, due dates, and progress/gamification roll-up are deferred to a later
slice (referred to here as **Slice C2**). The LMS already owns those subsystems
(`apps/assignments`, `apps/progress`, `apps/gamification`); Slice C2 will integrate
with them rather than duplicate them. Slice C deliberately touches none of them.

## 3. What a checkpoint is

A checkpoint is extra metadata on a **code** cell inside the existing
`content.cells[]` JSON. Two check kinds; the author picks per cell:

- **`assert`** — the author writes hidden Python test code (typically `assert`
  statements) that runs against the student's solution in the **same kernel namespace**
  immediately after the student's cell. A clean run = pass; any exception (AssertionError
  or otherwise) = fail.
- **`output`** — the author records an expected textual result; the student passes when
  their cell's normalized output reproduces it. Comparison modes: `exact` (normalized
  string equality) and `contains` (normalized substring).

### 3.1 Cell shape (authoring data)

```js
// on a code cell, optional:
checkpoint: {
  kind:     'assert' | 'output',
  test:     string,   // assert mode: hidden Python test code (ignored in output mode)
  expected: string,   // output mode: expected text       (ignored in assert mode)
  match:    'exact' | 'contains',  // output mode only; default 'exact'
  points:   number,   // integer >= 1, default 1
  hint:     string    // shown to the student on failure (optional)
}
```

A checkpoint is **inert** (treated as a normal cell, no grading, no badge) when it is
malformed: `assert` with empty `test`, or `output` with empty `expected`. In author
mode an inert checkpoint shows a "Not configured yet" notice.

### 3.2 Result shape (student state)

After an attempt, the cell carries (alongside `out`):

```js
out.check: {
  status:  'pass' | 'fail' | 'error',
  points:  number,   // points earned (== max on pass, 0 otherwise)
  max:     number,   // == checkpoint.points
  message: string    // '' on pass; hint + detail on fail; reason on error
}
```

Both `checkpoint` and `out.check` are plain JSON and persist through the existing
notebook **Save** (the same `content` round-trip Slice B already exercises), so
reopening a notebook restores the student's pass/fail state and score. They do **not**
travel through `.ipynb` export/import: Slice B's `ipynb.js` maps only explicit fields
(`id`/`type`/`source` + standard outputs), so a `.ipynb` export drops checkpoints and a
plain Jupyter import simply has none. Checkpoints are an PassMark extension carried by
the native notebook content only; no `.ipynb` work is in scope here.

## 4. Grading — orchestrated client-side, zero worker/kernel changes

Grading reuses the **existing** `KernelClient.run(code)` (returns
`{result, html, imgs, vars, error, interrupted}`) and the existing `onStream`
callback. No change to `kernel.worker.js` or `kernel-client.js`.

`labs-app.js` gains `async gradeCheckpoint(cell)`, called at the end of `runCell(cell)`
**only when** the cell has a valid `checkpoint`, the run was not interrupted, and (for
`assert`) the student's own cell did not itself error:

- **assert:** run the hidden `checkpoint.test` as a **second, silent** kernel run. It
  shares the live namespace because it is the same worker/kernel. "Silent" = `labs-app`
  sets `this._activeCell = null` (and a `this._grading = true` guard) for the duration,
  so the existing `onStream` handler — which appends to `this._activeCell.out.text` —
  has nowhere to write and the test's stdout/result never pollute the cell. Pass iff the
  returned `error` is empty. On failure, `message = hint + "\n" + error` (the real
  traceback tail, e.g. `AssertionError: expected 6 got 5` or
  `NameError: name 'add' is not defined`).
- **output:** no extra run. Normalize the just-produced `cell.out.result` (and, if the
  result is empty, `cell.out.text` / stdout) and compare to the normalized
  `checkpoint.expected` per `match`. Normalization (in `grader.js`): trim, collapse
  trailing whitespace per line, normalize line endings, drop a single trailing newline.

If the student's own cell errored (`cell.out.err` non-empty), an `assert` checkpoint
short-circuits to `status:'fail'` with the student's error as the message — we do not
run the test against broken code. An `output` checkpoint with a student error is `fail`.

If grading is requested while the kernel is busy/interrupted/respawning (the second run
returns `interrupted`), the result is `status:'error'`, `message:'Could not grade — run
the cell again.'`, `points:0`.

## 5. Two modes (transient UI state, not stored)

A single notebook-level **author mode** toggle (toolbar ✏️ "Author checkpoints"),
held in Alpine state only (default **off** = attempt). It is a *view* toggle, not
notebook data, and is never saved.

- **Attempt mode (default):** a checkpoint code cell shows a compact tag
  `🎯 Checkpoint · N pts` above/below the editor; the test and expected value are
  hidden. Running the cell auto-grades and renders a result badge:
  `✓ Passed · N pts` (green) or `✗ Not yet · 0/N pts` (red) with the hint/detail
  message; `output` failures may show "expected vs got" succinctly. The student's
  source remains fully editable; re-running re-grades.
- **Author mode:** the same cell shows a **checkpoint editor** inline — kind selector
  (assert / output), a test-code textarea *or* an expected-output textarea + match
  selector, a points number input, and a hint input. A "Make checkpoint" / "Remove
  checkpoint" affordance toggles the `checkpoint` object on/off for a cell. Non-checkpoint
  cells in author mode show only the "Make checkpoint" affordance.

### 5.1 Notebook summary

A header chip summarizes progress, computed (not stored) from the cells:
`✓ {passed}/{total} checkpoints · {earned}/{possible} pts`, where totals count only
valid checkpoints and `passed`/`earned` reflect current `out.check` state. The chip
appears only when the notebook contains at least one valid checkpoint.

### 5.2 Honest limitation

Because Pyodide runs in the browser, the `test`/`expected` text is present in the
downloaded notebook JSON. Author mode hides it in the UI, but it is **soft-hidden** —
a determined student can read it via export or dev tools. This is acceptable for
self-study practice. Server-authoritative, truly-hidden grading is explicitly a
**Slice C2** concern (it requires the gradebook and a trust boundary this slice does
not build).

## 6. Components / files

- **`static/js/labs/grader.js`** *(new, focused unit; `window.AlGrader`)* — pure
  helpers, independently reasonable and testable:
  - `normalizeOutput(s) -> string`
  - `compareOutput(actual, expected, match) -> bool`
  - `gradeOutput(cell, checkpoint) -> {status, points, max, message}` (pure; no kernel)
  - `isValidCheckpoint(checkpoint) -> bool`
  - `summarize(cells) -> {passed, total, earned, possible}`
  Assert orchestration (the second kernel run) stays in `labs-app.js` because it needs
  the live `KernelClient`; `grader.js` stays pure.
- **`static/js/labs/labs-app.js`** (`?v=13`) — `authorMode` state; `gradeCheckpoint(cell)`
  (assert orchestration + delegate to `AlGrader.gradeOutput`); call it from `runCell`;
  `makeCheckpoint(cell)` / `removeCheckpoint(cell)`; a `checkpointSummary` computed getter
  delegating to `AlGrader.summarize`; ensure `out.check` is included where cell `out`
  objects are reset (so a re-run clears the prior badge before re-grading); the `_grading`
  / `_activeCell=null` silent-run guard.
- **`templates/labs/index.html`** — author-mode toolbar toggle; per-cell checkpoint
  editor (author mode) and tag + result badge + hint (attempt mode); header summary chip;
  `grader.js` script tag (before `labs-app.js`); badge/tag/editor CSS (themeable, matches
  `.labs-rich`/rail patterns).
- **`templates/sw.js`** — bump CACHE `passmark-v8` → **`passmark-v9`**; add
  `'/static/js/labs/grader.js'` to `APP_SHELL`.
- **`labs_autograder_verify.py`** *(new live-server Playwright suite; default `:8033`,
  honors `BASE`/`PASSMARK_BASE`; logs in `uitest@passmark.test` / `UiTest1234!`)*.

No Python/Django/model/migration/serializer/URL/API changes anywhere in this slice.

## 7. Data flow

**Authoring:** author toggles ✏️ → "Make checkpoint" on a code cell → fills the editor →
the `checkpoint` object is written to the cell → existing **Save** persists it in
`content`. (The author can publish the notebook through the existing NotebookTemplate
flow unchanged; a student opening a copy gets the checkpoints in attempt mode.)

**Attempting:** student runs a checkpoint cell → `runCell` executes the student source
and renders output as today → `gradeCheckpoint(cell)` runs → `out.check` is set →
badge + hint render → header summary recomputes → result persists on the next Save
(and `runCell` may autosave consistently with current behavior).

## 8. Error handling

| Situation | Behavior |
|---|---|
| Malformed/empty checkpoint | Inert (no grading, no badge); author mode shows "Not configured yet" |
| Student cell raises (assert kind) | `fail`, message = the student's own error; test not run against broken code |
| Student cell raises (output kind) | `fail`, message = the student's own error |
| Assert test raises | `fail`, message = `hint + "\n" + <real traceback tail>` |
| Output mismatch | `fail`, message = hint (+ a short "expected … / got …") |
| Kernel busy/interrupted during grade | `error`, "Could not grade — run the cell again." |
| Output mode used for a plot/binary | Text compare only; author-mode note warns against output mode for non-text |

The grading second-run honors the existing 30 s cell timeout (a runaway test fails as
`error`, never hangs the UI).

## 9. Testing

`labs_autograder_verify.py` (live Playwright, the repo's established `*_verify.py`
convention — there is no JS unit runner), using Slice B's proven harness conventions
(`set_code` pushes through the live CodeJar editor; trigger runs via
`Alpine.evaluate(el,'runCell(cells[0])')` on `.al-page`; switch UI state via
`Alpine.$data(el)`):

1. **assert pass** — author an `assert` checkpoint (`assert add(2,3)==5`), student writes a
   correct `add`, run → `✓ Passed` badge + summary `1/1 · N pts`.
2. **assert fail + hint** — student writes a wrong `add`, run → `✗ Not yet`, hint visible,
   message contains the `AssertionError`/`NameError` detail; summary `0/1`.
3. **output pass** — `output`/`exact` checkpoint expecting `6`, student prints/returns `6`
   → pass.
4. **output fail** — student returns `5` → fail with the hint.
5. **summary chip** — two checkpoints, one pass one fail → chip reads `1/2 · earned/possible`.
6. **persistence** — after a pass, Save → reload `/labs/` open the notebook → the `✓`
   badge and summary are restored from `content`.

`grader.js` pure helpers are exercised transitively by the above (and are small enough
to read for correctness); a `node --check static/js/labs/grader.js` syntax gate runs in
the plan.

Regression: `manage.py check`, `labs_uxwins_verify.py`, `labs_kernel_verify.py`,
`labs_ui_verify.py`, and `page_sweep.py` (`/labs/`) must stay green.

## 10. Out of scope (deferred to later slices)

- Gradebook, instructor submission workflow, due dates, late penalties (→ Slice C2,
  integrating `apps/assignments`).
- Progress / completion roll-up and gamification (→ Slice C2, integrating
  `apps/progress` + `apps/gamification`).
- Server-authoritative or truly-hidden grading / anti-cheat (→ Slice C2).
- Numeric-tolerance or regex output matching (only `exact` / `contains` ship now).
- Multi-cell / project-level autograding; partial credit within a single check.
- Version history, sharing, comments (Slice D); learning paths, notebook search (Slice E).

## 11. Risks & notes

- **Namespace coupling (assert):** the test relies on symbols the student defined in the
  same kernel session. If the student never ran earlier setup cells, the test fails with
  a `NameError` — which is correct, actionable feedback. Author guidance: write
  self-contained checkpoints or instruct "Run all" first.
- **Silent grading run isolation:** the second run must not render into the cell or leave
  a stray entry in the variable inspector beyond what the test legitimately defines.
  Setting `_activeCell = null` covers stdout; the inspector reflects real namespace state
  (the test may define temporaries) — acceptable and consistent with how a real REPL
  behaves. Keep test code minimal in authoring guidance.
- **Output normalization:** Pyodide's last-expression `result` is the `repr`; a string
  value `'6'` reprs as `'6'` but `6` (int) reprs as `6`. Document that `output`/`exact`
  compares the displayed result text; for typed precision use `assert`.
- **Re-run clears prior badge:** `runCell` must reset `out.check` before grading so a
  previously-passed cell that is edited to a failing state updates correctly.
- **SW bump:** restart `runserver` after `index.html`/`sw.js` edits; new `grader.js` is
  precached under `passmark-v9`. Start the dev server with an UPPERCASE `E:\` path and
  the venv Python.
- **Soft-hidden tests:** see §5.2 — a known, accepted limitation of client-side grading.
