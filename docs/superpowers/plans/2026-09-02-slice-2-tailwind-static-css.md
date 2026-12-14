# Slice 2 — Tailwind Play CDN → Built Static CSS — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the runtime Tailwind Play CDN in `templates/base.html` with a committed, purged `static/css/tailwind.css` built by a dev-only Tailwind v3 npm CLI, with no change to any rendered page.

**Architecture:** Add an npm dev-dependency on `tailwindcss@^3.4` and a `tailwind.config.js` that is a byte-for-byte port of the current inline `tailwind.config`. A `build:css` script compiles `static/css/tailwind.src.css` (the three `@tailwind` directives) into `static/css/tailwind.css`, which is committed to the repo — deploy runs `collectstatic` only. `base.html` swaps the `<script src="cdn.tailwindcss.com">` + inline-config block for one `<link>` at the same cascade position, so the inline `<style>` `[data-theme]` `!important` remaps still win. A standalone `tailwind_build_verify.py` guards against a stale or under-purged build; the two existing live i18n verifiers plus a light/dark/contrast screenshot matrix are the rendering-regression net.

**Tech Stack:** Tailwind CSS v3.4 (npm CLI), Node 24 / npm 11 (dev only), Django 5 + WhiteNoise `CompressedManifestStaticFilesStorage`, Playwright (existing, for the screenshot matrix), pytest.

**Spec:** `docs/superpowers/specs/2026-09-02-slice-2-tailwind-static-css-design.md`

## Global Constraints

- Tailwind version: `tailwindcss@^3.4` (v3, matches the current `cdn.tailwindcss.com` engine). No v4.
- `tailwind.config.js` `content`: exactly `['templates/**/*.html', 'static/js/**/*.js']`.
- No `darkMode` key in the config — the app has zero `dark:` variants; theming is `[data-theme="…"]` attribute selectors in `base.html`'s inline `<style>`.
- Color + font token names in the config are copied verbatim from the inline config; no template class may need to change. Hex values: `bg #f3f4f6`, `surface #ffffff`, `surf2 #f9fafb`, `border #e5e7eb`, `border2 #d1d5db`, `sky #1d4ed8`, `green #15803d`, `amber #b45309`, `success #15803d`, `warning #b45309`, `error #b91c1c`, `text #111827`, `muted #6b7280`, `muted2 #4b5563`.
- `static/css/tailwind.css` is a **committed build artifact**. Deploy adds no Node/build step.
- The new `<link>` goes at the **old CDN position** in `base.html` — before the conditional `rtl.css` link and before the inline `<style>` block.
- Scope is Tailwind only. Do **not** touch the Alpine / htmx / marked CDNs, the inline `<style>` block, the Google Fonts CDN, or the other `static/css/*.css` files.
- Server for live checks: `venv/Scripts/python.exe manage.py runserver --noreload 8021` with `--settings=config.settings.development`, launched from an **uppercase** `E:\passmark` path (drive-casing crash otherwise). Restart it after any template edit — it caches.
- Branch: `feat/slice-2-tailwind-static-css` (already exists, off `main`, spec already committed as `27b7e92`).

---

### Task 1: Scaffold the Tailwind build toolchain and produce the committed CSS

**Files:**
- Create: `package.json`
- Create: `package-lock.json` (npm-generated)
- Create: `tailwind.config.js`
- Create: `static/css/tailwind.src.css`
- Create: `static/css/tailwind.css` (npm-generated, committed)
- Modify: `.gitignore` (add `node_modules/`)

**Interfaces:**
- Consumes: nothing.
- Produces: `static/css/tailwind.css` — a minified, purged Tailwind v3 stylesheet at the repo path `static/css/tailwind.css`. `npm run build:css` regenerates it from `static/css/tailwind.src.css` + `tailwind.config.js`. Task 2's verifier reads this file; Task 3's `base.html` `<link>` points at `/static/css/tailwind.css`.

- [ ] **Step 1: Confirm the toolchain is present**

Run: `node --version && npm --version`
Expected: `v24.x` and `11.x` (any recent v3-capable Node is fine). If npm is unavailable or offline and `npm install` in Step 6 fails, STOP and report — the spec locks the npm CLI path; do not silently switch to the standalone binary.

- [ ] **Step 2: Create `package.json`**

```json
{
  "name": "passmark-frontend",
  "version": "0.0.0",
  "private": true,
  "description": "Dev-only Tailwind build for PassMark Online. Output (static/css/tailwind.css) is committed; deploy runs collectstatic only.",
  "devDependencies": {
    "tailwindcss": "^3.4.0"
  },
  "scripts": {
    "build:css": "tailwindcss -i static/css/tailwind.src.css -o static/css/tailwind.css --minify",
    "watch:css": "tailwindcss -i static/css/tailwind.src.css -o static/css/tailwind.css --watch"
  }
}
```

- [ ] **Step 3: Create `tailwind.config.js`**

```js
/** @type {import('tailwindcss').Config} */
// Verbatim port of the inline `tailwind.config` that used to live in
// templates/base.html. See docs/superpowers/specs/2026-09-02-slice-2-tailwind-static-css-design.md
module.exports = {
  content: ['templates/**/*.html', 'static/js/**/*.js'],
  theme: {
    extend: {
      colors: {
        bg: '#f3f4f6',
        surface: '#ffffff',
        surf2: '#f9fafb',
        border: '#e5e7eb',
        border2: '#d1d5db',
        sky: '#1d4ed8',
        green: '#15803d',
        amber: '#b45309',
        success: '#15803d',
        warning: '#b45309',
        error: '#b91c1c',
        text: '#111827',
        muted: '#6b7280',
        muted2: '#4b5563',
      },
      fontFamily: {
        display: ['"Source Sans 3"', 'Segoe UI', 'system-ui', 'sans-serif'],
        body: ['"Source Sans 3"', 'Segoe UI', 'system-ui', 'sans-serif'],
        mono: ['Consolas', '"Cascadia Mono"', 'ui-monospace', 'monospace'],
      },
    },
  },
  // Defensive only — classes that live solely in JS map values (static/js/dashboard/audit.js)
  // or the base.html inline <style> remap block. The content globs above already cover them;
  // this is belt-and-suspenders. See spec §4.
  safelist: [
    'text-red-400', 'text-rose-500', 'bg-rose-500',
    'bg-rose-500/10', 'text-rose-500/10',
    'bg-sky/10', 'bg-green/10', 'bg-amber/10', 'bg-border/10',
    'text-sky', 'text-green', 'text-amber',
    'hover:text-sky',
  ],
  plugins: [],
};
```

- [ ] **Step 4: Create `static/css/tailwind.src.css`**

```css
/* Input for `npm run build:css` -> static/css/tailwind.css (committed).
   Component CSS stays in main.css / animations.css / mobile.css / al-voicebar.css
   and the base.html inline <style> block; nothing is added here in slice 2. */
@tailwind base;
@tailwind components;
@tailwind utilities;
```

- [ ] **Step 5: Add `node_modules/` to `.gitignore`**

First check whether it is already ignored: `grep -n "node_modules" .gitignore` — if present, skip this step. Otherwise append a line `node_modules/` to `.gitignore`.

- [ ] **Step 6: Install and build**

Run: `npm install`
Expected: `node_modules/` and `package-lock.json` created; "added N packages" with no error. (Offline failure → STOP per Step 1.)

Run: `npm run build:css`
Expected: prints `Rebuilding...` then `Done in NNNms`; `static/css/tailwind.css` now exists.

- [ ] **Step 7: Sanity-check the built file**

Run each; all must hold:
- `wc -c static/css/tailwind.css` → **> 5000** bytes (a real purged build is ~15–45 KB; a near-empty file means the `content` globs matched nothing — investigate before continuing).
- `grep -c "tailwindcss v3" static/css/tailwind.css` → 1 (the build header comment).
- `sed 's/\\\\//g' static/css/tailwind.css | grep -o -e '.bg-surface' -e '.text-muted' -e '.grid-cols-\[280px_1fr\]' -e '.hover:text-sky' -e '.bg-sky/10' | sort -u | wc -l` → **5** (every sampled utility survived the purge).

If the grep count is < 5, the purge is dropping classes — do not commit; recheck the `content` globs and `safelist`, rebuild, re-test.

- [ ] **Step 8: Commit**

```bash
git add package.json package-lock.json .gitignore tailwind.config.js static/css/tailwind.src.css static/css/tailwind.css
git commit -m "$(cat <<'EOF'
build(ui): add dev-only Tailwind v3 CLI + committed static/css/tailwind.css

package.json (devDep tailwindcss@^3.4, build:css / watch:css scripts),
tailwind.config.js as a verbatim port of the base.html inline config
(13 color tokens, 3 font stacks, no darkMode key), tailwind.src.css with
the three @tailwind directives, and the built + minified static/css/tailwind.css.
node_modules/ gitignored. base.html is not touched in this commit — the CDN
swap is the next task.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01M3ovz76cZhnHo4yQ2EfeNF
EOF
)"
```

---

### Task 2: Build-integrity verifier (`tailwind_build_verify.py`)

**Files:**
- Create: `tailwind_build_verify.py`

**Interfaces:**
- Consumes: `static/css/tailwind.css` (Task 1), `templates/base.html` (unchanged until Task 3).
- Produces: `python tailwind_build_verify.py` — exit 0 when all four checks pass, exit 1 otherwise. Task 3 and Task 4 run it as the pass/fail gate.

- [ ] **Step 1: Confirm the sampled utility list against real usage**

The verifier checks that a curated sample of utilities survived the purge. Before writing the script, confirm each candidate is actually used, so a legitimate build does not fail the check. Run:

```bash
for c in bg-bg bg-surface bg-surf2 border-border border-border2 \
         text-text text-muted text-muted2 text-sky text-green text-amber \
         flex hidden grid rounded-lg rounded-xl gap-2 px-4 py-2 text-sm font-semibold transition \
         'sm:flex' 'md:hidden' 'lg:grid' 'hover:text-sky' 'focus:outline-none' \
         'bg-sky/10' 'grid-cols-[280px_1fr]' 'aspect-[16/9]' 'max-w-[92vw]' \
         'h-[calc(100dvh-3.5rem-1.25rem)]' text-red-400 text-rose-500; do
  n=$(grep -rl -- "$c" templates/ static/js/ 2>/dev/null | wc -l)
  echo "$n  $c"
done
```

For any row printing `0`, replace that class in `EXPECTED_CLASSES` below with a sibling that IS used (e.g. if `lg:grid` is `0` but `lg:gap-4` is used, swap it; if `focus:outline-none` is `0`, use a `focus:`/`focus-visible:` class that is). `text-red-400` and `text-rose-500` may print `0` from templates but appear in `templates/base.html` / `static/js/dashboard/audit.js` respectively — keep them (that is exactly what the check is for); confirm with `grep -rn "text-red-400" templates/base.html` and `grep -rn "rose-500" static/js/`.

- [ ] **Step 2: Write `tailwind_build_verify.py`**

```python
#!/usr/bin/env python3
"""Build-integrity verifier for the committed Tailwind stylesheet (modernization slice 2).

Run from the repo root:  python tailwind_build_verify.py
Exit 0 = all checks pass, 1 = at least one failed. No Django required.

Checks:
  1. static/css/tailwind.css exists and is a real purged build (> 5 KB).
  2. Every utility in EXPECTED_CLASSES is present (backslash-stripped match) —
     a miss means the purge dropped something the app uses.
  3. tailwind.css is not older than the newest file under templates/ or
     static/js/ — i.e. nobody edited markup without `npm run build:css`.
  4. templates/base.html no longer pulls the Tailwind Play CDN.

EXPECTED_CLASSES is a hand-curated sample spanning every purge-risk category
(custom tokens, responsive, state variants, opacity modifier, arbitrary values,
remap-only, JS-map-only). See
docs/superpowers/specs/2026-09-02-slice-2-tailwind-static-css-design.md sec 6.
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CSS = os.path.join(ROOT, "static", "css", "tailwind.css")
BASE_HTML = os.path.join(ROOT, "templates", "base.html")
SCAN_DIRS = [os.path.join(ROOT, "templates"), os.path.join(ROOT, "static", "js")]
SKIP_DIRS = {".git", "node_modules", "__pycache__", "staticfiles"}

EXPECTED_CLASSES = [
    # custom color tokens
    ".bg-bg", ".bg-surface", ".bg-surf2", ".border-border", ".border-border2",
    ".text-text", ".text-muted", ".text-muted2", ".text-sky", ".text-green", ".text-amber",
    # layout / spacing staples
    ".flex", ".hidden", ".grid", ".rounded-lg", ".rounded-xl", ".gap-2",
    ".px-4", ".py-2", ".text-sm", ".font-semibold", ".transition",
    # responsive (confirmed present in Step 1)
    ".sm:flex", ".md:hidden", ".lg:grid",
    # state variants
    ".hover:text-sky", ".focus:outline-none",
    # opacity modifier
    ".bg-sky/10",
    # arbitrary values
    ".grid-cols-[280px_1fr]", ".aspect-[16/9]", ".max-w-[92vw]",
    ".h-[calc(100dvh-3.5rem-1.25rem)]",
    # remap-only (base.html inline <style>) / JS-map-only (dashboard/audit.js)
    ".text-red-400", ".text-rose-500",
]


def _fail(msg):
    print(f"FAIL  {msg}")
    return False


def _ok(msg):
    print(f"ok    {msg}")
    return True


def check_exists():
    if not os.path.isfile(CSS):
        return _fail("static/css/tailwind.css missing - run `npm run build:css`")
    size = os.path.getsize(CSS)
    if size < 5120:
        return _fail(f"tailwind.css is {size} B (< 5 KB) - purge matched nothing?")
    return _ok(f"tailwind.css present ({size} B)")


def check_classes():
    if not os.path.isfile(CSS):
        return _fail("tailwind.css missing - cannot check classes")
    with open(CSS, encoding="utf-8") as fh:
        hay = fh.read().replace("\\", "")
    missing = [c for c in EXPECTED_CLASSES if c not in hay]
    if missing:
        return _fail(f"{len(missing)} expected utilities absent from tailwind.css: "
                     + ", ".join(missing))
    return _ok(f"all {len(EXPECTED_CLASSES)} sampled utilities present")


def check_fresh():
    if not os.path.isfile(CSS):
        return _fail("tailwind.css missing - cannot check freshness")
    built = os.path.getmtime(CSS)
    css_abs = os.path.abspath(CSS)
    newest, newest_file = 0.0, None
    for base in SCAN_DIRS:
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                path = os.path.join(dirpath, name)
                if os.path.abspath(path) == css_abs:
                    continue
                mtime = os.path.getmtime(path)
                if mtime > newest:
                    newest, newest_file = mtime, path
    if newest > built:
        rel = os.path.relpath(newest_file, ROOT)
        return _fail(f"tailwind.css is stale - {rel} is newer; run `npm run build:css`")
    return _ok("tailwind.css is newer than every scanned template / JS file")


def check_cdn_gone():
    with open(BASE_HTML, encoding="utf-8") as fh:
        text = fh.read()
    hits = [s for s in ("cdn.tailwindcss.com", "tailwind.config =") if s in text]
    if hits:
        return _fail("base.html still references: " + ", ".join(hits))
    return _ok("base.html has no Tailwind Play CDN reference")


def main():
    results = [check_exists(), check_classes(), check_fresh(), check_cdn_gone()]
    passed = sum(results)
    total = len(results)
    print()
    print(f"{'PASS' if passed == total else 'FAIL'}  {passed}/{total} checks")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 3: Run it — expect checks 1–3 pass, check 4 FAIL**

Run: `venv/Scripts/python.exe tailwind_build_verify.py; echo "exit=$?"`
Expected: `ok` for the exists / classes / fresh checks, `FAIL  base.html still references: cdn.tailwindcss.com, tailwind.config =`, then `FAIL  3/4 checks`, `exit=1`.

This is the intended failing-test state. Task 3 makes check 4 pass. If a check **other than #4** fails, fix it now: a class miss means adjust `EXPECTED_CLASSES` (Step 1) or the config `safelist`/`content` and rebuild; a staleness failure means run `npm run build:css` and re-commit `static/css/tailwind.css`.

- [ ] **Step 4: Commit**

```bash
git add tailwind_build_verify.py
git commit -m "$(cat <<'EOF'
test(ui): add tailwind_build_verify.py — build-integrity guard

Standalone (no Django): asserts static/css/tailwind.css exists and is a real
purged build, contains a curated sample of every purge-risk utility category,
is not older than any template / JS source, and that base.html no longer pulls
cdn.tailwindcss.com. Check 4 fails until the base.html swap (next task).

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01M3ovz76cZhnHo4yQ2EfeNF
EOF
)"
```

---

### Task 3: Capture the CDN baseline, swap `base.html`, verify no visual change

**Files:**
- Modify: `templates/base.html` (remove the CDN `<script>` + inline `tailwind.config` block, add one `<link>`)
- Create (throwaway): `scratch/shot_matrix.py` in the scratchpad dir — not committed

**Interfaces:**
- Consumes: `static/css/tailwind.css` (Task 1), `tailwind_build_verify.py` (Task 2).
- Produces: a `base.html` that loads the static stylesheet and no longer references the CDN; `python tailwind_build_verify.py` now exits 0.

- [ ] **Step 1: Start the dev server with the CDN still in place**

```bash
venv/Scripts/python.exe manage.py seed_role_accounts   # confirm exact name: manage.py help | grep -i seed
venv/Scripts/python.exe manage.py runserver --noreload 8021 --settings=config.settings.development
```
Run from an uppercase `E:\passmark` path. Leave it running in the background. Confirm `http://127.0.0.1:8021/dashboard/` returns 200.

- [ ] **Step 2: Write the throwaway screenshot-matrix script**

Save as `<scratchpad>/shot_matrix.py` (scratchpad path is in the session system prompt). It logs in as the demo student/teacher (same creds as `i18n_rtl_sweep.py`: `student.demo@passmark.test` / `Student@12345`, `teacher.demo@passmark.test` / `Teacher@12345`), then for each (page, theme) sets `localStorage['al-theme']`, reloads, and screenshots full-page to `<outdir>/<page>__<theme>.png`.

```python
import sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8021"
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
PAGES = [
    ("dashboard", "/dashboard/", "student"),
    ("courses",   "/courses/",   "student"),
    ("library",   "/library/",   "student"),
    ("chat",      "/chat/",      "student"),
    ("labs",      "/labs/",      "student"),
    ("teach",     "/teach/",     "teacher"),
]
THEMES = ["light", "dark", "contrast"]
CREDS = {
    "student": ("student.demo@passmark.test", "Student@12345"),
    "teacher": ("teacher.demo@passmark.test", "Teacher@12345"),
}

def login(ctx, who):
    email, pw = CREDS[who]
    pg = ctx.new_page()
    pg.goto(f"{BASE}/login/", wait_until="networkidle")
    pg.fill('input[name="username"], input[type="email"]', email)
    pg.fill('input[name="password"], input[type="password"]', pw)
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("networkidle")
    pg.close()

with sync_playwright() as p:
    browser = p.chromium.launch()
    sessions = {}
    for who in ("student", "teacher"):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        login(ctx, who)
        sessions[who] = ctx
    for name, path, who in PAGES:
        pg = sessions[who].new_page()
        pg.goto(f"{BASE}{path}", wait_until="networkidle")
        for theme in THEMES:
            pg.evaluate("t => { localStorage.setItem('al-theme', t); location.reload(); }", theme)
            pg.wait_for_load_state("networkidle")
            time.sleep(1.0)
            pg.screenshot(path=str(OUT / f"{name}__{theme}.png"), full_page=True)
            print(f"shot {name} {theme}")
        pg.close()
    browser.close()
```

- [ ] **Step 3: Capture the baseline (CDN)**

Run: `venv/Scripts/python.exe <scratchpad>/shot_matrix.py <scratchpad>/shots/baseline`
Expected: 18 PNGs in `<scratchpad>/shots/baseline/` (6 pages × 3 themes), each rendering normally.

- [ ] **Step 4: Read the exact CDN block in `base.html`**

Run: `sed -n '30,66p' templates/base.html` and confirm the block to remove runs from the line `<script src="https://cdn.tailwindcss.com"></script>` through the `</script>` that closes the `tailwind.config = { … }` script immediately after it (in the current tree, lines 32–62). If line numbers differ, use the content, not the numbers.

- [ ] **Step 5: Swap the block**

Use Edit on `templates/base.html`:

old_string:
```
  <script src="https://cdn.tailwindcss.com"></script>
  <script>
    tailwind.config = {
      theme: {
        extend: {
          colors: {
            /* Enterprise light-first tokens (Fluent-style neutral + single blue accent) */
            bg:      '#f3f4f6',
            surface: '#ffffff',
            surf2:   '#f9fafb',
            border:  '#e5e7eb',
            border2: '#d1d5db',
            sky:     '#1d4ed8',
            green:   '#15803d',
            amber:   '#b45309',
            success: '#15803d',
            warning: '#b45309',
            error:   '#b91c1c',
            text:    '#111827',
            muted:   '#6b7280',
            muted2:  '#4b5563',
          },
          fontFamily: {
            display: ['"Source Sans 3"', 'Segoe UI', 'system-ui', 'sans-serif'],
            body:    ['"Source Sans 3"', 'Segoe UI', 'system-ui', 'sans-serif'],
            mono:    ['Consolas', '"Cascadia Mono"', 'ui-monospace', 'monospace'],
          },
        }
      }
    }
  </script>
```

new_string:
```
  <!-- Tailwind: built + purged static stylesheet (npm run build:css). Config: tailwind.config.js -->
  <link rel="stylesheet" href="/static/css/tailwind.css?v=1" />
```

If the whitespace in the live file differs from the above (e.g. tab vs spaces, trailing spaces), match the live file exactly — Edit requires an exact match.

- [ ] **Step 6: Restart the dev server**

Stop and restart the `runserver` process (it caches templates). Confirm `http://127.0.0.1:8021/dashboard/` still returns 200.

- [ ] **Step 7: Run the build verifier — expect all 4 pass**

Run: `venv/Scripts/python.exe tailwind_build_verify.py; echo "exit=$?"`
Expected: four `ok` lines, `PASS  4/4 checks`, `exit=0`.

- [ ] **Step 8: Capture the "after" matrix and compare**

Run: `venv/Scripts/python.exe <scratchpad>/shot_matrix.py <scratchpad>/shots/after`
Then view each `baseline/<name>__<theme>.png` next to its `after/<name>__<theme>.png` (all 18 pairs). Acceptance: no visible difference — same colors, fonts, spacing, borders, shadows in light, dark, and contrast. Sub-pixel antialiasing differences are fine. Pay attention to: body background and text color (Preflight), card surfaces and borders (`bg-surface` / `border-border` remaps), status chips on the dashboard (`audit.js` colors), the chat and labs shells (heaviest utility users).

If anything differs: do not commit. Diagnose — a missing class → add to `content`/`safelist`, rebuild, re-commit `tailwind.css`, restart, re-shoot. A cascade/order issue → confirm the `<link>` sits before the inline `<style>` block.

- [ ] **Step 9: Commit `base.html`**

```bash
git add templates/base.html
git commit -m "$(cat <<'EOF'
feat(ui): swap Tailwind Play CDN for the built static stylesheet

templates/base.html: remove <script src="cdn.tailwindcss.com"> and the inline
tailwind.config block; add one <link href="/static/css/tailwind.css?v=1"> at the
same position (before rtl.css and the inline <style> theme block, so the
[data-theme] !important remaps still win). No page renders differently —
verified against an 18-shot light/dark/contrast baseline. tailwind_build_verify.py
now passes 4/4.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01M3ovz76cZhnHo4yQ2EfeNF
EOF
)"
```

---

### Task 4: Live regression sweep, rebuild-discipline docs, PR

**Files:**
- Modify: `DESIGN_SYSTEM.md` (rebuild-discipline note)

**Interfaces:**
- Consumes: everything from Tasks 1–3; the dev server on :8021 from Task 3 (still running).
- Produces: a pushed branch and an open PR against `main`.

- [ ] **Step 1: RTL sweep**

Run: `PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe i18n_rtl_sweep.py`
Expected: `234/234` (unchanged from the i18n slices). Any new failure is a layout regression from the CSS swap — diagnose before continuing.

- [ ] **Step 2: Coverage / overflow verify**

Run: `PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe i18n_coverage_verify.py`
Expected: `125/125` (unchanged).

- [ ] **Step 3: Backend test suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: `521 passed, 1 failed` — the failure is the known pre-existing `tests/test_content_variants.py::test_deliver_returns_video_variant_not_a_stray_same_tier_audio_row` media-isolation flake. This diff adds no Python beyond `tailwind_build_verify.py` (not collected by pytest), so no other change is expected.

- [ ] **Step 4: Add the rebuild-discipline note to `DESIGN_SYSTEM.md`**

Find the existing Tailwind mention (around the "dir-aware in Tailwind v3" line, ~L396) or the closest "styling layer" / build section. Add:

```markdown
### Tailwind is a committed build

`static/css/tailwind.css` is generated, not hand-edited. It is produced by
`npm run build:css` (Tailwind v3 CLI, `tailwind.config.js`, input
`static/css/tailwind.src.css`) and committed to the repo — deploy runs
`collectstatic` only, no Node.

After adding or changing utility classes in `templates/` or `static/js/`:

1. `npm run build:css`
2. bump the `?v=` query on the `<link>` in `templates/base.html`
3. commit `static/css/tailwind.css`

`python tailwind_build_verify.py` fails CI/local checks if the committed CSS is
missing an expected utility or is older than a template / JS file.
`npm run watch:css` rebuilds on save during development.
```

- [ ] **Step 5: Commit the docs**

```bash
git add DESIGN_SYSTEM.md
git commit -m "$(cat <<'EOF'
docs(ui): DESIGN_SYSTEM — Tailwind is now a committed build

Record the npm run build:css workflow, the ?v= bump, and that
tailwind_build_verify.py guards staleness / under-purge.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01M3ovz76cZhnHo4yQ2EfeNF
EOF
)"
```

- [ ] **Step 6: Push and open the PR**

```bash
git push -u origin feat/slice-2-tailwind-static-css
gh pr create --base main --title "feat(ui): Slice 2 — Tailwind Play CDN → built static CSS" --body "$(cat <<'EOF'
## What

Replaces the runtime Tailwind Play CDN (`cdn.tailwindcss.com` + inline
`tailwind.config`) in `base.html` with a committed, purged
`static/css/tailwind.css` built by a dev-only Tailwind v3 npm CLI. Slice 2 of
the UX/UI global-standards modernization.

Spec: `docs/superpowers/specs/2026-09-02-slice-2-tailwind-static-css-design.md`
Plan: `docs/superpowers/plans/2026-09-02-slice-2-tailwind-static-css.md`

## Changes

- `package.json` / `package-lock.json` — dev-dep `tailwindcss@^3.4`, `build:css` / `watch:css`
- `tailwind.config.js` — verbatim port of the inline config (13 color tokens, 3 font stacks, no `darkMode`), `content: ['templates/**/*.html','static/js/**/*.js']`, tiny defensive `safelist`
- `static/css/tailwind.src.css` — the three `@tailwind` directives
- `static/css/tailwind.css` — built, minified, **committed**
- `templates/base.html` — CDN `<script>` + inline config → one `<link>` at the same cascade position
- `tailwind_build_verify.py` — build-integrity guard (exists / purge sample / staleness / CDN-removed)
- `DESIGN_SYSTEM.md` — rebuild-discipline note
- `.gitignore` — `node_modules/`

## Verification

| Check | Result |
|---|---|
| `python tailwind_build_verify.py` | 4/4 |
| 18-shot light/dark/contrast matrix (6 pages) vs CDN baseline | no visible diff |
| `i18n_rtl_sweep.py` | 234/234 |
| `i18n_coverage_verify.py` | 125/125 |
| `pytest` | 521 pass / 1 pre-existing `test_content_variants` flake |

Deploy is unchanged (`collectstatic` only — no Node). Alpine / htmx / marked
CDNs, the inline `<style>` block, and self-hosted fonts are follow-ups.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
EOF
)"
```

- [ ] **Step 7: Stop the dev server.**

---

## Self-Review

**1. Spec coverage**

| Spec section | Task |
|---|---|
| §Decisions 1 — Tailwind v3 npm CLI | Task 1 Steps 2, 6 |
| §Decisions 2 — committed built artifact | Task 1 Steps 7–8; Task 4 docs |
| §Decisions 3 — Tailwind-only scope | Global Constraints; nothing else touched |
| §1 Toolchain (`package.json`) | Task 1 Step 2 |
| §2 Config verbatim port | Task 1 Step 3 |
| §3 Input stylesheet (`@tailwind base` keeps Preflight) | Task 1 Step 4; baseline diff (Task 3 Step 8) covers Preflight parity |
| §4 Purge / safelist | Task 1 Step 3 (`safelist`), Step 7 (grep gate); Task 2 (verifier check 2) |
| §5 `base.html` change (position, cascade) | Task 3 Steps 4–6, 9 |
| §6 `tailwind_build_verify.py` (4 checks) | Task 2 Step 2 |
| §7 Verification plan (build verifier, live verifiers, visual matrix, pytest, baseline-first) | Task 3 Steps 3, 8; Task 4 Steps 1–3 |
| §8 Out of scope | Global Constraints |
| §Risks — purge / staleness / preflight / cascade / whitenoise | Task 2 checks 2–3; Task 3 Step 8 |
| §Rollback — single-commit revert | Commits are per-file/per-concern; `base.html` revert alone disables the new files |

No gaps.

**2. Placeholder scan**

No "TBD"/"TODO"/"handle edge cases"/"similar to Task N". Every code step has literal content. Task 2 Step 1 asks the executor to confirm-and-trim the sample list against grep output — that is a real verification action with a concrete command and a concrete default list, not a placeholder.

**3. Type / name consistency**

- `static/css/tailwind.css` — same path in Task 1 (produce), Task 2 (`CSS` constant), Task 3 (`<link href>`), Task 4 (docs). Consistent.
- `static/css/tailwind.src.css` — input path identical in `package.json` scripts (Task 1 Step 2) and the file created in Task 1 Step 4. Consistent.
- `npm run build:css` — same script name throughout.
- `tailwind_build_verify.py` — same filename in Task 2, 3, 4 and the PR body. Four checks: exists / classes / fresh / cdn_gone — referenced consistently ("check 4" = `check_cdn_gone`).
- `al-theme` localStorage key — matches `base.html`'s pre-paint theme script (`localStorage.getItem('al-theme')`).
- Demo creds — `student.demo@passmark.test` / `Student@12345`, `teacher.demo@passmark.test` / `Teacher@12345` — same as `i18n_rtl_sweep.py`.

No inconsistencies found.
