# Task 3 Report — Checkpoint UI (author editor, attempt tag, result badge, summary chip, CSS)

## Status: DONE

## Commit

SHA: `d6f62af`
Branch: `labs-slice-c`
Files changed: `templates/labs/index.html` (+93 lines, 0 deletions)

## Edits made

### Edit 1 — Header summary chip (before Restart button)
Inserted `<div x-show="hasCheckpoints" x-cloak class="labs-ckpt-chip" ...>` immediately before the Restart button at line 369 of the original file. Chip is hidden (`x-show="hasCheckpoints"`) until at least one checkpoint exists; turns green (`labs-ckpt-chip-done`) when all pass.

### Edit 2 — Author-mode toolbar toggle (before cell-visibility group)
Inserted the Author toggle `<button @click="authorMode = !authorMode" ...>` immediately before the `<div ... role="group" aria-label="Cell visibility">` at line 433. Uses `bg-sky text-white` when active.

### Edit 3 — Per-cell checkpoint block (inside code-cell template)
Inserted the `<!-- Checkpoint UI (Slice C) -->` block **after** the `.labs-output` closing `</div>` (original line 528) and **before** the `x-show="!cell.collapsed"` wrapper closing `</div>` (original line 529). Anchor used: the 6-line sequence ending with `</figure> </template> </div> </div> </div> </template>` (lines 525-530), which is unique in the file. Indentation: 22 spaces for the outer `.labs-ckpt` div (one level inside `x-show="!cell.collapsed"` at 20 spaces), descending by 2 per level — consistent with the rest of the template.

### Edit 4 — CSS (after `.labs-rich td:first-child` rule)
Inserted all 26 `.labs-ckpt*` CSS rules immediately after the `.labs-rich td:first-child` rule at line 118. Added `/* Checkpoints (Slice C) */` header comment.

## Manual smoke test observations

Server: `http://127.0.0.1:8033` (fresh runserver, template cache cleared by restart)
User: `uitest@afrilumen.test` (student role)

| Step | Result |
|---|---|
| Author toggle visible in notebook toolbar | PASS |
| Chip hidden before any checkpoint | PASS |
| Author mode ON (aria-pressed=true after click) | PASS |
| "Make checkpoint" button appears on code cell | PASS |
| Clicking it shows the checkpoint form | PASS |
| Kind select defaults to 'assert' (Hidden test) | PASS |
| Typed assert code into test textarea | PASS |
| Author mode OFF (aria-pressed=false after click) | PASS |
| Checkpoint tag visible showing "Checkpoint . 1 pts" | PASS |
| JS console errors (filtered) | NONE |

Playwright smoke script: all 9 assertions passed, OVERALL: PASS.
Tag text observed: "Checkpoint . 1 pts" (with emoji prefix).

## Deviations / ambiguities resolved

None significant. The brief's indentation in the code block exactly matched the file's indentation (verified by counting leading spaces on the anchor lines). The `x-show="cell.type === 'code'"` attribute on the outer `.labs-ckpt` div correctly limits visibility to code cells only. Server was started fresh to clear Django's template cache before smoke testing.
