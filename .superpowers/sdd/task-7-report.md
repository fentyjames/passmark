# Task 7 Report — Variable Inspector Rail Tab

## Status
DONE

## Commit
- SHA: `02a2c84`
- Branch: `labs-slice-b`
- Message: `feat(labs): live variable inspector rail tab (auto-refresh per run)`

## Changes Made

### `static/js/labs/labs-app.js`
- `variables: []` was already present in state (added by a prior task — no-op for step 1 item 1).
- Updated `runCell()`: in the success/interrupt branch, set `this.variables = res.vars || []` on success, and `this.variables = []` on interrupt.
- Updated `restartKernel()`: added `this.variables = [];` after `this.execCounter = 0;`.

### `templates/labs/index.html`
- Expanded-rail tab list: added `['variables','Variables']` to the `x-for` template array.
- Slim-strip: added a Variables button (`aria-label="Variables"`) with a lines SVG icon after the Datasets button.
- Rail body: added the Variables panel (`x-show="tab === 'variables'"`) with `x-for` over `variables`, showing name/info/type per row, and an empty-state message "Run a cell to see your variables."

### `labs_uxwins_verify.py`
- Added check group 4: creates a new notebook with datascience env, runs `import pandas as pd; x = 41; df = pd.DataFrame({'a':[1,2,3]})`, switches rail to Variables tab, asserts `x` + `int` visible, asserts `shape (3, 1)` visible, clicks Restart kernel, asserts empty-state text appears.

## Verify Command and Full Output

Command: `venv\Scripts\python.exe labs_uxwins_verify.py`

```
PASS DataFrame renders an HTML table
PASS export produces a valid .ipynb
PASS re-import restores cell source
PASS dataset preview shows rows or a note
PASS variable inspector lists x
PASS variable inspector shows DataFrame shape
PASS variables clear after restart

7/7 checks passed
```

## Deviations
None. The brief was followed exactly. No version bump was needed for `labs-app.js` (?v=12 already set per brief). The `variables: []` field was already present in the state object from a prior task, so step 1 item 1 was a no-op.
