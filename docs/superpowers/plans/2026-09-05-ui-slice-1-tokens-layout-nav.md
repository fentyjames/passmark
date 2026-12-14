# UI Modernization Slice 1 — Tokens + Global Layout / Nav — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the missing semantic design tokens, token-backed Tailwind utilities, a reusable page-header partial, nav active-state hygiene, and a restrained admin/workspace cue — the shared foundation every later modernization slice builds on — without migrating the 57 templates.

**Architecture:** Pure additive work on the existing Fluent-inspired system. New CSS custom properties go into the five `[data-theme]` blocks in `templates/base.html`'s inline `<style>` layer; new Tailwind utilities are declared in `tailwind.config.js`, built with the existing `npm run build:css`, and committed as `static/css/tailwind.css`. A new Django context processor sets `data-workspace` on `<html>`; base.html renders a sidebar tint + label from it. Nav active-state is canonicalised on the `nav-active` class with an `aria-current` progressive-enhancement snippet. No JS framework, no build-pipeline change, no template-wide migration.

**Tech Stack:** Django 5 templates, Alpine.js (already loaded), Tailwind v3 CLI (dev-only, `npm run build:css`), pytest + `pytest-django`, standalone Playwright verifier scripts (`a11y_cwv_sweep.py`, `i18n_rtl_sweep.py`, `tailwind_build_verify.py`).

**Spec:** `docs/superpowers/specs/2026-09-05-ui-slice-1-tokens-layout-nav-design.md` (read it alongside this plan). Predecessor audit: `docs/ui_consistency_audit_2026-09-05.md`.

## Global Constraints

- **Token names stay `--t-*`.** Do not introduce `--color-*` custom properties. The brief's `--color-*` vocabulary is documented as a name map only (Task 8).
- **No new colours / no new accent.** Every new token value is either a neutral, a pale tint of an existing semantic hue, or white. The single interactive accent stays `#1d4ed8` (`--t-primary`).
- **Borders over shadows; 8px spacing grid; 4px controls / 6px cards.** New CSS obeys this.
- **Five theme blocks.** Every per-theme token is added to all of: `:root, [data-theme="light"]` (base.html ~L259), `[data-theme="dark"]` (~L294), `[data-theme="contrast"]` (~L322), `[data-theme="children"]` (~L346), `[data-theme="elderly"]` (~L400). The `[data-theme="children"][data-child-preset="…"]` blocks are NOT touched (they only swap accent/ribbon/surface tints and inherit everything else from the children block).
- **WCAG 2.2 AA.** New status-chip background tokens must reach ≥ 4.5:1 against their paired foreground token in light and dark themes.
- **i18n.** Every user-facing string added (the workspace label) goes through `{% trans %}`. No English literals in JS.
- **Tailwind rebuild protocol** (`DESIGN_SYSTEM.md` §13): after any `tailwind.config.js` or utility-class change → `npm run build:css` → bump the `?v=` query on the `<link>` in `templates/base.html` → commit `static/css/tailwind.css`. Node/npm are on the host.
- **Verifier baselines:** pytest 522 pass / 1 known `test_content_variants` flake; `i18n_rtl_sweep.py` 234/234 (or the seeded-data subset); `tailwind_build_verify.py` all checks pass incl. `check_critical_subset()` 5/5.
- **Commit style:** end every commit message with the two trailer lines:
  ```
  Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6
  ```
- **Branch:** `feat/ui-slice-1-tokens-layout-nav` (already created off `origin/main`; the spec is already committed on it). Target PR base: `main`.
- **Run commands** with the venv interpreter: `venv/Scripts/python.exe …` (Windows). Django settings: `config.settings.development`.

---

## File Structure

| File | Create/Modify | Responsibility |
|---|---|---|
| `templates/base.html` | Modify | New per-theme tokens (§2 spec); `.al-page-head*` + `.al-workspace-label` component CSS; collapsed-rail `sr-only` fix; `[data-workspace]` sidebar tint rule; `<html data-workspace>` attr; sidebar workspace-label markup; `aria-current` PE snippet; `?v=` bump. |
| `tailwind.config.js` | Modify | New colour keys (`success-subtle`, `warning-subtle`, `error-subtle`, `scrim`, `on-grad`, `on-grad-muted`), `borderRadius` keys (`control`, `card`), safelist entries. |
| `static/css/tailwind.css` | Modify (generated) | Rebuilt by `npm run build:css`; committed. |
| `templates/partials/page_header.html` | Create | Include-only page header: `title` (required) + `description` (optional). |
| `apps/core/context_processors.py` | Create | `workspace(request)` → `{'workspace', 'workspace_label'}` from URL path prefix. |
| `config/settings/base.py` | Modify | Register `apps.core.context_processors.workspace`. |
| `templates/courses/analytics.html` | Modify | Adopt `page_header.html` (reference adoption). |
| `templates/notifications/index.html` | Modify | Adopt `page_header.html`. |
| `templates/certificates/index.html` | Modify | Adopt `page_header.html`. |
| `templates/dashboard/index.html` | Modify | `py-4`→`py-6`; h1 `text-xl`→`text-2xl`. |
| `templates/dashboard/audit.html` | Modify | `py-4`→`py-6`; h1 `text-xl`→`text-2xl`. |
| `templates/conference/index.html` | Modify | h1 `text-xl`→`text-2xl`. |
| `templates/library/index.html` | Modify | h1 `text-3xl`→`text-2xl`. |
| `templates/teach/index.html`, `teach/courses.html`, `teach/builder.html`, `teach/grading.html`, `teach/students.html` | Modify | h1 `text-3xl`→`text-2xl`. |
| `DESIGN_SYSTEM.md` | Modify | §2.1, §2.5, new §2.7, §4, §5, new §14. |
| `tailwind_build_verify.py` | Modify | Add new utilities to `EXPECTED_CLASSES`. |
| `tests/test_design_tokens.py` | Create | Token presence (×5 per theme) + contrast-ratio assertions. |
| `tests/test_tailwind_build.py` | Modify | Add `test_expected_utilities_present` bridging `tbv.check_classes()`. |
| `tests/test_workspace_context.py` | Create | `workspace()` unit tests + settings-registration assertion. |
| `tests/test_page_header.py` | Create | Partial render tests. |
| `tests/test_shell_chrome.py` | Create | `data-workspace` wiring, collapsed-rail `sr-only` rule, `aria-current` snippet, repo-wide h1-scale guard. |
| `tests/test_design_system_doc.py` | Create | Anchors/keywords present in `DESIGN_SYSTEM.md`. |

**Task dependency order:** 1 → 2 → (3 ∥ 7) → 4 → 5 → 6 → 8 → 9. Tasks 3 and 7 are independent of 2 and of each other; everything else is linear. Execute in numeric order for simplicity.

---

## Task 1: Design tokens in `base.html` (five theme blocks)

**Files:**
- Modify: `templates/base.html` — the five `[data-theme]` blocks (~L259, ~L294, ~L322, ~L346, ~L400) and the `:root` where `--elev-*` live (~L283).
- Test: `tests/test_design_tokens.py` (create)

**Interfaces:**
- Produces: CSS custom properties available to all later tasks and to page templates —
  `--t-success-bg`, `--t-warning-bg`, `--t-error-bg`, `--t-scrim`, `--t-on-grad`, `--t-on-grad-muted`, `--t-sidebar-bg-workspace` (per-theme, ×5 blocks); `--r-control`, `--r-card` (once, on `:root`).
- Consumes: nothing.

**Token values** (from spec §2). Light column also applies to the `:root, [data-theme="light"]` block:

| Token | light | dark | contrast | children | elderly |
|---|---|---|---|---|---|
| `--t-success-bg` | `#e6f2ec` | `#12241c` | `#000000` | `#e6f2ec` | `#e6f2ec` |
| `--t-warning-bg` | `#f7ede3` | `#241a10` | `#000000` | `#f7ede3` | `#f7ede3` |
| `--t-error-bg` | `#fbeaea` | `#241414` | `#000000` | `#fbeaea` | `#fbeaea` |
| `--t-scrim` | `rgba(16,24,40,0.40)` | `rgba(0,0,0,0.55)` | `rgba(0,0,0,0.70)` | `rgba(16,24,40,0.40)` | `rgba(16,24,40,0.40)` |
| `--t-on-grad` | `#ffffff` | `#ffffff` | `#ffffff` | `#ffffff` | `#ffffff` |
| `--t-on-grad-muted` | `rgba(255,255,255,0.78)` | `rgba(255,255,255,0.78)` | `#ffffff` | `rgba(255,255,255,0.78)` | `rgba(255,255,255,0.78)` |
| `--t-sidebar-bg-workspace` | `#eef1f6` | `#0d1420` | `#000000` | `#eaf0fa` | `#eef1f6` |

`--r-control: 4px;` and `--r-card: 6px;` go once, on the `:root, [data-theme="light"]` selector block, next to `--elev-1` (they are theme-independent).

- [ ] **Step 1: Write the failing test**

Create `tests/test_design_tokens.py`:

```python
"""Guards for the semantic design tokens added in UI modernization Slice 1.

base.html holds the token layer inline. These tests parse the raw template
text (not a rendered page) so they run without a DB or a browser.
"""
import re
from pathlib import Path

BASE_HTML = Path(__file__).resolve().parent.parent / "templates" / "base.html"

PER_THEME_TOKENS = [
    "--t-success-bg", "--t-warning-bg", "--t-error-bg",
    "--t-scrim", "--t-on-grad", "--t-on-grad-muted",
    "--t-sidebar-bg-workspace",
]
ROOT_ONLY_TOKENS = ["--r-control", "--r-card"]

# Exact values the spec pins, per theme. (theme_key -> {token -> value})
EXPECTED = {
    "light": {
        "--t-success-bg": "#e6f2ec", "--t-warning-bg": "#f7ede3", "--t-error-bg": "#fbeaea",
        "--t-on-grad": "#ffffff",
    },
    "dark": {
        "--t-success-bg": "#12241c", "--t-warning-bg": "#241a10", "--t-error-bg": "#241414",
    },
}


def _text():
    return BASE_HTML.read_text(encoding="utf-8")


def test_per_theme_tokens_defined_in_all_five_blocks():
    text = _text()
    for token in PER_THEME_TOKENS:
        # one declaration per theme block: light, dark, contrast, children, elderly
        count = len(re.findall(re.escape(token) + r"\s*:", text))
        assert count == 5, f"{token}: expected 5 declarations (one per theme), found {count}"


def test_radius_tokens_defined_once():
    text = _text()
    for token in ROOT_ONLY_TOKENS:
        count = len(re.findall(re.escape(token) + r"\s*:", text))
        assert count == 1, f"{token}: expected exactly 1 declaration, found {count}"
    assert "--r-control: 4px" in text or "--r-control:4px" in text
    assert "--r-card: 6px" in text or "--r-card:6px" in text


def _srgb_to_lin(c):
    c = c / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_str):
    hex_str = hex_str.lstrip("#")
    r, g, b = (int(hex_str[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _srgb_to_lin(r) + 0.7152 * _srgb_to_lin(g) + 0.0722 * _srgb_to_lin(b)


def _contrast(a, b):
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# Foreground tokens already shipped (base.html): light + dark values.
FG = {
    "light": {"--t-success-bg": "#0f7038", "--t-warning-bg": "#9a4708", "--t-error-bg": "#b91c1c"},
    "dark": {"--t-success-bg": "#34d399", "--t-warning-bg": "#fbbf24", "--t-error-bg": "#f87171"},
}


def test_status_chip_backgrounds_meet_AA_against_their_foreground():
    for theme, tokens in EXPECTED.items():
        for token, bg in tokens.items():
            if token not in FG[theme]:
                continue
            ratio = _contrast(bg, FG[theme][token])
            assert ratio >= 4.5, f"{theme} {token} {bg} vs {FG[theme][token]}: {ratio:.2f} < 4.5"


def test_exact_light_and_dark_values_present():
    text = _text()
    for _theme, tokens in EXPECTED.items():
        for token, value in tokens.items():
            assert f"{token}: {value}" in text or f"{token}:{value}" in text, f"missing {token}: {value}"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_design_tokens.py -v`
Expected: FAIL — `--t-success-bg: expected 5 declarations … found 0` (and the value/contrast tests fail too).

- [ ] **Step 3: Add the tokens to all five theme blocks**

In `templates/base.html`, inside `:root, [data-theme="light"] { … }` (after the `--t-error` line, before `--t-nav-bg`), add:

```css
      --t-success-bg: #e6f2ec;
      --t-warning-bg: #f7ede3;
      --t-error-bg:   #fbeaea;
      --t-scrim:      rgba(16,24,40,0.40);
      --t-on-grad:    #ffffff;
      --t-on-grad-muted: rgba(255,255,255,0.78);
      --t-sidebar-bg-workspace: #eef1f6;
```

In the same block, next to `--elev-1: …` add the theme-independent radius scale:

```css
      --r-control: 4px;
      --r-card:    6px;
```

In `[data-theme="dark"] { … }` add:

```css
      --t-success-bg: #12241c;
      --t-warning-bg: #241a10;
      --t-error-bg:   #241414;
      --t-scrim:      rgba(0,0,0,0.55);
      --t-on-grad:    #ffffff;
      --t-on-grad-muted: rgba(255,255,255,0.78);
      --t-sidebar-bg-workspace: #0d1420;
```

In `[data-theme="contrast"] { … }` add:

```css
      --t-success-bg: #000000;
      --t-warning-bg: #000000;
      --t-error-bg:   #000000;
      --t-scrim:      rgba(0,0,0,0.70);
      --t-on-grad:    #ffffff;
      --t-on-grad-muted: #ffffff;
      --t-sidebar-bg-workspace: #000000;
```

In `[data-theme="children"] { … }` add:

```css
      --t-success-bg:#e6f2ec; --t-warning-bg:#f7ede3; --t-error-bg:#fbeaea;
      --t-scrim:rgba(16,24,40,0.40); --t-on-grad:#ffffff; --t-on-grad-muted:rgba(255,255,255,0.78);
      --t-sidebar-bg-workspace:#eaf0fa;
```

In `[data-theme="elderly"] { … }` add:

```css
      --t-success-bg:#e6f2ec; --t-warning-bg:#f7ede3; --t-error-bg:#fbeaea;
      --t-scrim:rgba(16,24,40,0.40); --t-on-grad:#ffffff; --t-on-grad-muted:rgba(255,255,255,0.78);
      --t-sidebar-bg-workspace:#eef1f6;
```

(Match each block's existing whitespace/format style — the compact blocks use one-liners, the light/dark blocks use aligned columns.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_design_tokens.py -v`
Expected: PASS (5/5).

- [ ] **Step 5: Sanity-check nothing else broke**

Run: `venv/Scripts/python.exe -m pytest tests/test_pages.py -q`
Expected: all pass (token-only CSS change; pages still render).

- [ ] **Step 6: Commit**

```bash
git add templates/base.html tests/test_design_tokens.py
git commit -m "feat(ui): add status-chip / scrim / on-gradient / workspace tokens (Slice 1)

Adds --t-success-bg/-warning-bg/-error-bg, --t-scrim, --t-on-grad[-muted] and
--t-sidebar-bg-workspace to all five theme blocks, plus the theme-independent
--r-control/--r-card radius scale on :root. Values from the Slice 1 spec §2;
status-bg fills verified >=4.5:1 against their foreground token in light+dark.
No template consumes them yet (that is slices 2-8).

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 2: Tailwind utilities + rebuild

**Files:**
- Modify: `tailwind.config.js` (`theme.extend.colors`, `theme.extend.borderRadius`, `safelist`)
- Modify: `static/css/tailwind.css` (regenerated)
- Modify: `templates/base.html` (`?v=3` → `?v=4`, two occurrences ~L72-73)
- Modify: `tailwind_build_verify.py` (`EXPECTED_CLASSES`)
- Test: `tests/test_tailwind_build.py` (add one test)

**Interfaces:**
- Consumes: the `--t-*` tokens from Task 1 (the utilities are `var(--t-*)` refs).
- Produces: utility classes `bg-success-subtle`, `bg-warning-subtle`, `bg-error-subtle`, `bg-scrim`, `text-on-grad`, `text-on-grad-muted`, `rounded-control`, `rounded-card` in the built `static/css/tailwind.css`. `text-success` / `text-warning` / `text-error` already resolve (existing `success`/`warning`/`error` colour keys) — documented, not re-added.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_tailwind_build.py`:

```python
def test_expected_utilities_present():
    """tbv.check_classes() confirms every EXPECTED_CLASSES entry (incl. the
    Slice 1 additions) survived the last `npm run build:css` purge."""
    assert tbv.check_classes(), (
        "tailwind_build_verify.check_classes() reported missing utilities — "
        "run `npm run build:css` and commit static/css/tailwind.css."
    )
```

- [ ] **Step 2: Add the new utilities to `EXPECTED_CLASSES`**

In `tailwind_build_verify.py`, extend the `EXPECTED_CLASSES` list (add a new group before the closing `]`):

```python
    # Slice 1 semantic-token utilities
    ".bg-success-subtle", ".bg-warning-subtle", ".bg-error-subtle",
    ".bg-scrim", ".text-on-grad", ".text-on-grad-muted",
    ".rounded-control", ".rounded-card",
```

- [ ] **Step 3: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_tailwind_build.py::test_expected_utilities_present -v`
Expected: FAIL — `check_classes()` prints `8 expected utilities absent from tailwind.css` (they are not built yet).

- [ ] **Step 4: Edit `tailwind.config.js`**

In `theme.extend.colors`, after the existing `muted2:` line, add:

```js
        'success-subtle': 'var(--t-success-bg)',
        'warning-subtle': 'var(--t-warning-bg)',
        'error-subtle':   'var(--t-error-bg)',
        'scrim':          'var(--t-scrim)',
        'on-grad':        'var(--t-on-grad)',
        'on-grad-muted':  'var(--t-on-grad-muted)',
```

Add a `borderRadius` key inside `theme.extend` (sibling of `colors` / `fontFamily`):

```js
      borderRadius: {
        control: 'var(--r-control)',
        card:    'var(--r-card)',
      },
```

Extend `safelist`:

```js
    'bg-success-subtle', 'bg-warning-subtle', 'bg-error-subtle',
    'bg-scrim', 'text-on-grad', 'text-on-grad-muted',
    'rounded-control', 'rounded-card',
```

- [ ] **Step 5: Rebuild the CSS**

Run: `npm run build:css`
Expected: exits 0; `static/css/tailwind.css` changes (new rules appended).

- [ ] **Step 6: Bump the cache-buster in `base.html`**

In `templates/base.html`, change both `tailwind.css?v=3` occurrences (~L72 `<link>` and ~L73 `<noscript>`) to `?v=4`.

- [ ] **Step 7: Run the full tailwind guard + the new test**

Run: `venv/Scripts/python.exe tailwind_build_verify.py`
Expected: `ok` on all five checks (`check_exists`, `check_classes` now with 8 more, `check_fresh`, `check_cdn_gone`, `check_critical_subset`). If `check_critical_subset` fails, the build reordered an inlined rule — STOP and report; do not regenerate the critical block in this slice.

Run: `venv/Scripts/python.exe -m pytest tests/test_tailwind_build.py -v`
Expected: PASS (both `test_critical_css_subset_matches_built_sources` and `test_expected_utilities_present`).

- [ ] **Step 8: Commit**

```bash
git add tailwind.config.js static/css/tailwind.css templates/base.html tailwind_build_verify.py tests/test_tailwind_build.py
git commit -m "feat(ui): token-backed Tailwind utilities for status fills + radius scale (Slice 1)

bg-success-subtle/-warning-subtle/-error-subtle -> --t-*-bg; bg-scrim,
text-on-grad[-muted]; rounded-control (4px) / rounded-card (6px). These are the
token-safe replacements page slices use instead of bg-green/10 and rounded-2xl.
Rebuilt tailwind.css, bumped ?v=3->4, extended EXPECTED_CLASSES + a pytest
bridge for check_classes().

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 3: `workspace()` context processor

**Files:**
- Create: `apps/core/context_processors.py`
- Modify: `config/settings/base.py` (context_processors list, ~L117-123)
- Test: `tests/test_workspace_context.py` (create)

**Interfaces:**
- Produces: `apps.core.context_processors.workspace(request) -> dict` with keys
  `workspace` (`"teach"` | `"admin"` | `""`) and `workspace_label` (translated `str` | `""`).
  Consumed by `templates/base.html` in Task 5 as `{{ workspace }}` / `{{ workspace_label }}`.
- Consumes: nothing from earlier tasks.

- [ ] **Step 1: Write the failing test**

Create `tests/test_workspace_context.py`:

```python
"""Unit tests for the workspace() context processor (UI Slice 1)."""
from django.conf import settings
from django.test import RequestFactory

from apps.core.context_processors import workspace

rf = RequestFactory()


def test_teach_index_path():
    ctx = workspace(rf.get("/teach/"))
    assert ctx["workspace"] == "teach"
    assert str(ctx["workspace_label"])  # non-empty, translated


def test_teach_subpath():
    assert workspace(rf.get("/teach/grading/"))["workspace"] == "teach"
    assert workspace(rf.get("/teach/courses/algebra/builder/"))["workspace"] == "teach"


def test_admin_tools_path():
    ctx = workspace(rf.get("/admin-tools/demo-accounts/"))
    assert ctx["workspace"] == "admin"
    assert str(ctx["workspace_label"])


def test_learner_paths_are_empty():
    for p in ("/", "/dashboard/", "/courses/", "/lessons/1/", "/library/", "/teaching-materials/"):
        ctx = workspace(rf.get(p))
        assert ctx["workspace"] == ""
        assert ctx["workspace_label"] == ""


def test_registered_in_settings():
    procs = settings.TEMPLATES[0]["OPTIONS"]["context_processors"]
    assert "apps.core.context_processors.workspace" in procs
```

Note the `"/teaching-materials/"` case in `test_learner_paths_are_empty` — the match must be prefix-anchored on `/teach/`, not a bare `"teach" in path`.

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_workspace_context.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.core.context_processors'`.

- [ ] **Step 3: Create the context processor**

Create `apps/core/context_processors.py`:

```python
"""Template context: which top-level "workspace" the current URL belongs to.

Used by templates/base.html to render a restrained admin/teaching cue
(sidebar tint + section label) so instructor/admin surfaces don't look
identical to learner surfaces. See docs/superpowers/specs/
2026-09-05-ui-slice-1-tokens-layout-nav-design.md §6.
"""
from django.utils.translation import gettext_lazy as _

# path prefix -> (workspace key, label)
_PREFIXES = (
    ("/teach/", ("teach", _("Teaching workspace"))),
    ("/admin-tools/", ("admin", _("Administration"))),
)


def workspace(request):
    path = request.path or "/"
    for prefix, (key, label) in _PREFIXES:
        if path.startswith(prefix):
            return {"workspace": key, "workspace_label": label}
    return {"workspace": "", "workspace_label": ""}
```

- [ ] **Step 4: Register it in settings**

In `config/settings/base.py`, in the `TEMPLATES[0]['OPTIONS']['context_processors']` list, add after `'django.template.context_processors.i18n',`:

```python
                'apps.core.context_processors.workspace',
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_workspace_context.py -v`
Expected: PASS (5/5).

- [ ] **Step 6: Commit**

```bash
git add apps/core/context_processors.py config/settings/base.py tests/test_workspace_context.py
git commit -m "feat(ui): workspace() context processor for admin/teaching surface cue (Slice 1)

Path-prefix match (/teach/, /admin-tools/) -> {workspace, workspace_label}.
base.html will render <html data-workspace> + a sidebar tint/label from it
(Task 5). Learner paths return empty.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 4: `page_header.html` partial + `.al-page-head` component CSS

**Files:**
- Create: `templates/partials/page_header.html`
- Modify: `templates/base.html` (component `<style>` layer — put the rules next to other `.al-*` component classes, e.g. just after the `.al-nav-link` / `.al-section-label` group ~L1041)
- Test: `tests/test_page_header.py` (create)

**Interfaces:**
- Consumes: nothing (uses `--t-*` tokens + `--font-display`, both already defined; `--r-*` from Task 1 not needed here).
- Produces: `partials/page_header.html` — `{% include %}` target taking `title` (required str), `description` (optional str). CSS classes `.al-page-head`, `.al-page-head__row`, `.al-page-head__lead`, `.al-page-head__title`, `.al-page-head__desc` for pages that compose a header with an action/status row inline.

- [ ] **Step 1: Write the failing test**

Create `tests/test_page_header.py`:

```python
"""Render tests for partials/page_header.html (UI Slice 1)."""
from django.template.loader import render_to_string


def test_title_only():
    html = render_to_string("partials/page_header.html", {"title": "Analytics"})
    assert html.count("<h1") == 1
    assert "al-page-head__title" in html
    assert "Analytics" in html
    assert "al-page-head__desc" not in html


def test_with_description():
    html = render_to_string(
        "partials/page_header.html",
        {"title": "Certificates", "description": "Your earned certificates."},
    )
    assert "al-page-head__desc" in html
    assert "Your earned certificates." in html


def test_missing_title_is_visible_not_crash():
    # title is required; absent -> renders an empty <h1>, does not raise
    html = render_to_string("partials/page_header.html", {})
    assert "<h1" in html
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_page_header.py -v`
Expected: FAIL — `TemplateDoesNotExist: partials/page_header.html`.

- [ ] **Step 3: Create the partial**

Create `templates/partials/page_header.html`:

```django
{% comment %}
Page header — one <h1> plus an optional one-line description.
Usage:  {% include "partials/page_header.html" with title=t_title description=t_desc %}
`title` is required (caller wraps in {% trans %}); `description` is optional.
A page that also needs a primary action / status row composes its header
inline with the .al-page-head* classes (defined in base.html). See
docs/superpowers/specs/2026-09-05-ui-slice-1-tokens-layout-nav-design.md §4.
{% endcomment %}
<header class="al-page-head">
  <div class="al-page-head__row">
    <div class="al-page-head__lead">
      <h1 class="al-page-head__title">{{ title }}</h1>
      {% if description %}<p class="al-page-head__desc">{{ description }}</p>{% endif %}
    </div>
  </div>
</header>
```

- [ ] **Step 4: Add the component CSS to `base.html`**

In `templates/base.html`, in the inline `<style>` block near the other `.al-*` component rules (after `.al-section-label { … }` ~L1041), add:

```css
    /* Page header — title -> description -> (inline) primary action.
       DESIGN_SYSTEM.md §5. */
    .al-page-head { margin-bottom: 24px; }
    .al-page-head__row {
      display: flex; align-items: flex-start; justify-content: space-between;
      gap: 16px; flex-wrap: wrap;
    }
    .al-page-head__lead { min-width: 0; }
    .al-page-head__title {
      font-family: var(--font-display, "Source Sans 3", "Segoe UI", system-ui, sans-serif);
      font-weight: 700; font-size: 1.5rem; line-height: 1.25; color: var(--t-text);
    }
    .al-page-head__desc {
      color: var(--t-muted); font-size: 0.95rem; margin-top: 2px; max-width: 60ch;
    }
    @media (max-width: 479px) { .al-page-head__row { gap: 12px; } }
```

(If `--font-display` is not a defined custom property in this codebase, use the literal stack `"Source Sans 3", "Segoe UI", system-ui, sans-serif` — grep `--font-display` in `base.html` first; the Tailwind `font-display` utility exists but the CSS var may not.)

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_page_header.py -v`
Expected: PASS (3/3).

- [ ] **Step 6: Commit**

```bash
git add templates/partials/page_header.html templates/base.html tests/test_page_header.py
git commit -m "feat(ui): page_header.html partial + .al-page-head component CSS (Slice 1)

Include-only header: title (required) + optional one-line description, rendering
a single <h1 class=al-page-head__title> at text-2xl. Pages needing an action row
compose inline against the same classes. No adopters yet (Task 6).

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 5: Wire `data-workspace`, sidebar label, collapsed-rail a11y, `aria-current`

**Files:**
- Modify: `templates/base.html` — `<html>` tag (~L2); collapsed-rail rule (~L1044-1046); new `.al-workspace-label` + `[data-workspace] #al-sidebar` CSS; sidebar markup above the org switcher (~L1276); `aria-current` snippet in the trailing `DOMContentLoaded` script (~L2192-2203)
- Test: `tests/test_shell_chrome.py` (create — h1 guard is added in Task 7)

**Interfaces:**
- Consumes: `{{ workspace }}` / `{{ workspace_label }}` (Task 3); `--t-sidebar-bg-workspace` (Task 1).
- Produces: `<html data-workspace="…">` on every page; a `.al-workspace-label` element in `#al-sidebar` when in a workspace; `aria-current="page"` on the active sidebar link after load.

- [ ] **Step 1: Write the failing test**

Create `tests/test_shell_chrome.py`:

```python
"""Shell-chrome guards for UI Slice 1: workspace cue, collapsed-rail a11y,
aria-current PE snippet. (The repo-wide h1-scale guard is added in Task 7.)"""
import re
from pathlib import Path

import pytest
from django.test import Client

BASE_HTML = (Path(__file__).resolve().parent.parent / "templates" / "base.html").read_text(encoding="utf-8")


@pytest.mark.django_db
def test_teach_page_marks_workspace():
    html = Client().get("/teach/").content.decode()
    assert 'data-workspace="teach"' in html
    assert "al-workspace-label" in html


@pytest.mark.django_db
def test_learner_page_has_no_workspace_cue():
    html = Client().get("/dashboard/").content.decode()
    assert 'data-workspace=""' in html
    assert "al-workspace-label" not in html


def test_collapsed_rail_text_stays_in_a11y_tree():
    # the collapsed rule must use an sr-only clip, not visibility:hidden/width:0,
    # so icon-only rail links keep an accessible name (a11y audit P0-2).
    m = re.search(r"\.sidebar-collapsed \.al-nav-text[^{]*\{([^}]*)\}", BASE_HTML)
    assert m, "collapsed .al-nav-text rule not found"
    body = m.group(1)
    assert "clip-path: inset(50%)" in body or "clip: rect(0 0 0 0)" in body
    assert "visibility: hidden" not in body


def test_aria_current_snippet_present():
    assert "aria-current" in BASE_HTML
    assert ".al-nav-link.nav-active" in BASE_HTML or "al-nav-link.nav-active" in BASE_HTML
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_shell_chrome.py -v`
Expected: FAIL — `data-workspace` absent, collapsed rule still `visibility: hidden`, no `aria-current`.

- [ ] **Step 3: Add `data-workspace` to `<html>`**

`templates/base.html` line ~2 — add the attribute (static Django var, not an Alpine binding):

```html
<html lang="{{ LANGUAGE_CODE }}" dir="{% if LANGUAGE_BIDI %}rtl{% else %}ltr{% endif %}" x-data="appShell()"
      data-workspace="{{ workspace }}"
```

- [ ] **Step 4: Replace the collapsed-rail hide rule**

Find (~L1044-1046):

```css
    .sidebar-collapsed .al-nav-text,
    .sidebar-collapsed .al-nav-header,
    .sidebar-collapsed .al-section-label { opacity: 0; visibility: hidden; width: 0; overflow: hidden; padding: 0; }
```

Replace with:

```css
    /* Collapsed rail: clip the label out of view but KEEP it in the
       accessibility tree so each icon-only link still has an accessible
       name (a11y audit P0-2). */
    .sidebar-collapsed .al-nav-text,
    .sidebar-collapsed .al-nav-header,
    .sidebar-collapsed .al-section-label,
    .sidebar-collapsed .al-workspace-label {
      position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
      overflow: hidden; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap;
    }
```

- [ ] **Step 5: Add the workspace tint + label CSS**

Near the `.al-section-label` / `.al-page-head` rules, add:

```css
    /* Admin / teaching workspace cue — sidebar tint + label only (no colour,
       no topbar change). DESIGN_SYSTEM.md §14. */
    [data-workspace="teach"] #al-sidebar,
    [data-workspace="admin"] #al-sidebar { background: var(--t-sidebar-bg-workspace); }
    .al-workspace-label {
      padding: 12px 16px; margin: 0;
      font-size: 0.68rem; font-weight: 700; letter-spacing: 0.06em;
      text-transform: uppercase; color: var(--t-muted);
      border-bottom: 1px solid var(--t-border);
    }
```

- [ ] **Step 6: Add the label markup above the org switcher**

`templates/base.html` ~L1276, immediately before `<!-- Organization switcher -->`:

```django
  {% if workspace_label %}
  <p class="al-workspace-label">{{ workspace_label }}</p>
  {% endif %}
```

- [ ] **Step 7: Add the `aria-current` PE snippet**

In the trailing `<script>` (~L2192), inside the existing `document.addEventListener('DOMContentLoaded', () => { … })`:

```js
    // Mirror the server-rendered active nav class onto aria-current for AT.
    document.querySelectorAll(
      '#al-sidebar .al-nav-link.nav-active, #al-sidebar .al-nav-link.active'
    ).forEach((a) => a.setAttribute('aria-current', 'page'));
```

- [ ] **Step 8: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_shell_chrome.py -v`
Expected: PASS (4/4).

Run: `venv/Scripts/python.exe -m pytest tests/test_pages.py -q`
Expected: all pass.

- [ ] **Step 9: Manual visual check**

Start the dev server (`venv/Scripts/python.exe manage.py runserver --noreload 8021 --settings=config.settings.development`), open `/teach/` and `/dashboard/` in light + dark + contrast. Confirm: the `/teach/` sidebar is a perceptibly cooler neutral with an uppercase "TEACHING WORKSPACE" label at the top; `/dashboard/` sidebar unchanged; collapse the rail (rail toggle) and confirm the label + nav text vanish visually but the page has no console error. Note results in the commit body.

- [ ] **Step 10: Commit**

```bash
git add templates/base.html tests/test_shell_chrome.py
git commit -m "feat(ui): data-workspace sidebar cue + collapsed-rail a11y + aria-current (Slice 1)

- <html data-workspace> from the context processor; teach/admin sidebars get
  --t-sidebar-bg-workspace + an uppercase section label above the org switcher.
- Collapsed rail: visibility:hidden/width:0 -> sr-only clip so icon-only links
  keep an accessible name (closes a11y audit P0-2, link-name 129 nodes).
- aria-current='page' mirrored onto the active nav link on DOMContentLoaded
  (active styling stays server-rendered via .nav-active).
Visual check: <paste light/dark/contrast + collapsed observations>.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 6: Adopt `page_header.html` on three reference pages

**Files:**
- Modify: `templates/courses/analytics.html`, `templates/notifications/index.html`, `templates/certificates/index.html`
- Test: `tests/test_shell_chrome.py` (add one parametrized test)

**Interfaces:**
- Consumes: `partials/page_header.html` (Task 4).
- Produces: nothing downstream — reference adoption only.

- [ ] **Step 1: Read the three current headers**

```bash
sed -n '1,45p' templates/notifications/index.html
sed -n '1,45p' templates/certificates/index.html
sed -n '25,60p' templates/courses/analytics.html
```

Identify in each the existing `<h1>` block (title text, any subtitle `<p>`, and any sibling action button / back-link). Keep the `{% load i18n %}` and any `{% trans … as t_x %}` already present.

- [ ] **Step 2: Write the failing test**

Add to `tests/test_shell_chrome.py`:

```python
@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/notifications/", "/certificates/"])
def test_reference_pages_use_page_header(path):
    html = Client().get(path).content.decode()
    assert html.count("<h1") == 1
    assert "al-page-head__title" in html
```

(`/courses/<slug>/analytics/` needs a seeded course — it is covered by the manual screenshot in Step 6, not this test, to avoid a fixture dependency here.)

- [ ] **Step 3: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_shell_chrome.py -k reference_pages -v`
Expected: FAIL — `al-page-head__title` not in the rendered pages.

- [ ] **Step 4: Edit `templates/notifications/index.html`**

Replace the hand-rolled title block with:

```django
{% include "partials/page_header.html" with title=_("Notifications") description=_("Alerts, mentions and system messages.") %}
```

If the page has a header action (e.g. "Mark all read"), compose the header inline instead:

```django
<header class="al-page-head">
  <div class="al-page-head__row">
    <div class="al-page-head__lead">
      <h1 class="al-page-head__title">{% trans "Notifications" %}</h1>
      <p class="al-page-head__desc">{% trans "Alerts, mentions and system messages." %}</p>
    </div>
    <button type="button" @click="markAllRead()" class="al-btn al-btn-ghost">{% trans "Mark all read" %}</button>
  </div>
</header>
```

Use whichever button classes the page already uses; do not invent a button style (that is Slice 2). Remove the now-dead old markup. Ensure exactly one `<h1>` remains on the page.

- [ ] **Step 5: Edit `certificates/index.html` and `courses/analytics.html` the same way**

- `certificates/index.html`: `title=_("Certificates")`, `description=_("Your completed courses and their certificates.")`. Preserve any existing count/filter row as a sibling *below* the header, not inside it.
- `courses/analytics.html`: it already has `back-link → h1 → KPIs`. Keep the back-link where it is (above the header). Convert the `h1` (+ its subtitle if any) to the partial or inline form. Preserve the course name in the title (`title=course.title|default:_("Course analytics")` style — match how the template currently gets the name).

- [ ] **Step 6: Run tests + visual check**

Run: `venv/Scripts/python.exe -m pytest tests/test_shell_chrome.py tests/test_pages.py tests/test_course_analytics.py -q`
Expected: all pass.

Visual: with the dev server running, screenshot `/notifications/`, `/certificates/`, and a seeded `/courses/<slug>/analytics/` in light + dark. Confirm the header reads title → description → (action) with the 24px bottom gap and no layout shift vs. before.

- [ ] **Step 7: Commit**

```bash
git add templates/notifications/index.html templates/certificates/index.html templates/courses/analytics.html tests/test_shell_chrome.py
git commit -m "refactor(ui): adopt page_header.html on 3 reference pages (Slice 1)

notifications, certificates, course analytics now render their title via
partials/page_header.html (or inline .al-page-head when they carry a header
action). One <h1> per page; title -> description -> action hierarchy. These are
the reference implementations page slices 3-7 copy.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 7: Mechanical scope fixes — `py-4` → `py-6`, h1 size normalisation

**Files:**
- Modify: `templates/dashboard/index.html`, `templates/dashboard/audit.html`, `templates/conference/index.html`, `templates/library/index.html`, `templates/teach/index.html`, `templates/teach/courses.html`, `templates/teach/builder.html`, `templates/teach/grading.html`, `templates/teach/students.html`
- Test: `tests/test_shell_chrome.py` (add the repo-wide guard)

**Interfaces:** none (mechanical).

- [ ] **Step 1: Re-confirm the exact set**

```bash
grep -rn 'class="al-page py-4' templates/
grep -rn '<h1[^>]*font-display font-bold text-3xl' templates/
grep -rn '<h1[^>]*font-display font-bold text-xl' templates/
```

Expected: `py-4` in `dashboard/index.html` + `dashboard/audit.html`; `text-3xl` h1 in `library/index.html` + `teach/{index,courses,builder,grading,students}.html`; `text-xl` h1 in `conference/index.html` + `dashboard/{index,audit}.html`. If the set differs, adjust the edits below to match the grep output (do not skip files it finds).

- [ ] **Step 2: Write the failing guard test**

Add to `tests/test_shell_chrome.py`:

```python
def test_no_offscale_h1_in_templates():
    """Page <h1>s are `font-display font-bold text-2xl` app-wide (Slice 1).
    ai_tutor/chat.html uses text-sm for a docked-panel title by design and is
    not a page <h1> — it does not match this pattern and needs no allowlist."""
    root = Path(__file__).resolve().parent.parent / "templates"
    bad = []
    pat = re.compile(r"<h1[^>]*font-display font-bold text-(xl|3xl|4xl|5xl)\b")
    for p in root.rglob("*.html"):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if pat.search(line):
                bad.append(f"{p.relative_to(root)}:{i}")
    assert not bad, "off-scale <h1> (should be text-2xl): " + ", ".join(bad)
```

- [ ] **Step 3: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_shell_chrome.py::test_no_offscale_h1_in_templates -v`
Expected: FAIL — lists the 9 offending `file:line`s.

- [ ] **Step 4: Apply the edits**

In `templates/dashboard/index.html`: change `class="al-page py-4"` → `class="al-page py-6"`; change the `<h1 … text-xl …>` → `text-2xl`.
In `templates/dashboard/audit.html`: same two changes.
In `templates/conference/index.html`: `<h1 … text-xl …>` → `text-2xl`.
In `templates/library/index.html`, `templates/teach/index.html`, `templates/teach/courses.html`, `templates/teach/builder.html`, `templates/teach/grading.html`, `templates/teach/students.html`: `<h1 … text-3xl …>` → `text-2xl`.

Leave every other class on those `<h1>`s untouched (e.g. `sm:text-3xl` responsive bumps, if any, stay — the guard pattern only matches the base `text-3xl` token immediately after `font-bold`; re-check the grep output and only change the base size).

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_shell_chrome.py tests/test_pages.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add templates/dashboard/index.html templates/dashboard/audit.html templates/conference/index.html templates/library/index.html templates/teach/index.html templates/teach/courses.html templates/teach/builder.html templates/teach/grading.html templates/teach/students.html tests/test_shell_chrome.py
git commit -m "fix(ui): normalise page <h1> to text-2xl; dashboard roots py-4 -> py-6 (Slice 1)

18 pages were already text-2xl; this brings the 6 text-3xl (teach/*, library)
and 3 text-xl (conference, dashboard, audit) into line, and fixes the two
al-page py-4 roots to the DESIGN_SYSTEM.md §3 py-6. Repo-wide pytest guard added.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 8: `DESIGN_SYSTEM.md` updates

**Files:**
- Modify: `DESIGN_SYSTEM.md`
- Test: `tests/test_design_system_doc.py` (create)

**Interfaces:** none.

- [ ] **Step 1: Write the failing test**

Create `tests/test_design_system_doc.py`:

```python
"""DESIGN_SYSTEM.md must document the Slice 1 additions."""
from pathlib import Path

DOC = (Path(__file__).resolve().parent.parent / "DESIGN_SYSTEM.md").read_text(encoding="utf-8")


def test_slice1_anchors_and_keywords_present():
    required = [
        "--t-success-bg", "--t-warning-bg", "--t-error-bg",
        "--t-scrim", "--r-control", "--r-card",
        "## 2.7", "Token vocabulary map",
        "nav-active", "aria-current",
        "page_header.html", "al-page-head",
        "## 14", "data-workspace", "--t-sidebar-bg-workspace",
    ]
    missing = [s for s in required if s not in DOC]
    assert not missing, f"DESIGN_SYSTEM.md missing: {missing}"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_design_system_doc.py -v`
Expected: FAIL — lists the missing strings.

- [ ] **Step 3: Edit `DESIGN_SYSTEM.md`**

- **§2.1 colour table** — add three rows:
  `| `--t-success-bg` | `#e6f2ec` | Pale success chip fill (5.0:1 vs `--t-success`) |`
  `| `--t-warning-bg` | `#f7ede3` | Pale warning chip fill (5.1:1 vs `--t-warning`) |`
  `| `--t-error-bg` | `#fbeaea` | Pale error chip fill |`
  and a sentence: "The `-bg` fills remap per theme in `base.html` (dark: dark-tinted; contrast: solid black + border)."
- **§2.5 Shape & elevation** — replace "Radius: **4px** controls…, **6px** cards…" with:
  "Radius: tokens `--r-control` (`4px` — buttons, inputs, selects, chips, tabs) and `--r-card` (`6px` — cards, dialogs, menus, sheets). Tailwind: `rounded-control` / `rounded-card`. (Legacy `rounded-xl/2xl/3xl` are normalized to these.)"
  Add to the scrim/blur paragraph: "Scrims use the `--t-scrim` token (dialog/sheet/overlay); never a raw `rgba()`."
- **new §2.7 "Token vocabulary map"** — a short table:
  ```
  | Brief's name | This system | Notes |
  |---|---|---|
  | --color-bg | --t-bg | |
  | --color-surface | --t-surface | |
  | --color-surface-subtle | --t-surf2 | |
  | --color-border | --t-border / --t-border2 | two steps |
  | --color-text | --t-text | |
  | --color-text-muted | --t-muted / --t-muted2 | two steps |
  | --color-primary | --t-primary | |
  | --color-primary-hover | --t-primary-h | |
  | --color-success / -warning / -danger | --t-success / --t-warning / --t-error (+ `-bg` fills) | |
  | --focus-ring | global `:focus-visible` 2px `--t-primary` (§6) | not a property |
  ```
  plus: "`--t-*` is canonical. `--color-*` names are not defined in the codebase; this table is for cross-referencing the modernization brief only."
- **§4 Navigation architecture** — add: "New pages set the active sidebar item with the `nav-active` class (`active` is a legacy alias). The active link also carries `aria-current=\"page\"` (applied on load from the class)."
- **§5 Component inventory** — add a row: `| **Page header** | `partials/page_header.html` (`title` + optional `description`) → one `<h1>` `font-display font-bold text-2xl`; pages with a header action compose inline with `.al-page-head*`. Order: title → description → primary action → status. |`
  and update the **Button** / **Card** rows to reference `--r-control` / `--r-card`.
- **new §14 "Workspace surfaces"** — one paragraph:
  "Instructor (`/teach/…`) and administrative (`/admin-tools/…`) surfaces get a restrained cue so they don't read as learner surfaces: `apps/core/context_processors.workspace` sets `<html data-workspace=\"teach|admin\">`; `base.html` then tints `#al-sidebar` with `--t-sidebar-bg-workspace` (a cooler neutral, no hue shift) and renders an uppercase section label above the org switcher. No topbar change, no new colour. Templates whose path prefix doesn't match may set it via a `{% block workspace %}` override."

- [ ] **Step 4: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_design_system_doc.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add DESIGN_SYSTEM.md tests/test_design_system_doc.py
git commit -m "docs(ui): DESIGN_SYSTEM.md — Slice 1 tokens, page header, nav, workspace (§2.1/2.5/2.7/4/5/14)

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 9: Full verification sweep + PR

**Files:** none (verification + PR).

- [ ] **Step 1: Full pytest**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: baseline + the new tests pass; only the known `test_content_variants` flake may fail. If anything else fails, fix it before proceeding.

- [ ] **Step 2: Tailwind guard**

Run: `venv/Scripts/python.exe tailwind_build_verify.py`
Expected: all 5 checks `ok`. If `check_fresh` complains the CSS is uncommitted, `git add static/css/tailwind.css` (should already be committed in Task 2).

- [ ] **Step 3: i18n + RTL sweep (needs a running server)**

```bash
venv/Scripts/python.exe seed_role_accounts.py
venv/Scripts/python.exe manage.py runserver --noreload 8001 --settings=config.settings.development &
venv/Scripts/python.exe i18n_rtl_sweep.py
venv/Scripts/python.exe i18n_coverage_verify.py
```
Expected: `i18n_rtl_sweep` 234/234 (or the seeded subset it reports); zero horizontal overflow; `i18n_coverage_verify` clean. The new sidebar label + `.al-page-head` must not introduce RTL overflow — spot-check `/teach/` and `/notifications/` at `?lang=ar`.

- [ ] **Step 4: a11y sweep (needs server + axe.min.js)**

```bash
# one-time: curl -o axe.min.js https://cdnjs.cloudflare.com/ajax/libs/axe-core/4.10.2/axe.min.js
A11Y_OUT=. AXE_JS=./axe.min.js venv/Scripts/python.exe a11y_cwv_sweep.py
```
Expected: `link-name` on `/labs/`, `/labs/vscode/`, `/studio/` → **0 nodes** (was 129 — the collapsed-rail fix); no new violations anywhere; `color-contrast` still 0 (verify the new `-bg` fills didn't introduce a flagged pair). If the environment can't run this (no seeded content), record that and note the collapsed-rail change is inspection-verified against the P0-2 finding.

- [ ] **Step 5: Screenshot set**

With the server running, capture light / dark / contrast for: `/notifications/`, `/certificates/`, a seeded `/courses/<slug>/analytics/`, `/teach/` (workspace cue), and `/dashboard/` with the sidebar collapsed. Confirm no unintended visual change and the workspace tint is perceptible but quiet.

- [ ] **Step 6: Push + open the PR**

```bash
git push -u origin feat/ui-slice-1-tokens-layout-nav
gh pr create --base main --head feat/ui-slice-1-tokens-layout-nav \
  --title "feat(ui): Slice 1 — tokens + global layout / nav" \
  --body "<summary from the spec; list the 8 task commits; paste the Step 1-5 verification results; link docs/superpowers/specs/2026-09-05-ui-slice-1-tokens-layout-nav-design.md and PR #20 (audit)>"
```

- [ ] **Step 7: Update the audit doc's slice status**

In a follow-up commit on `main` (or note for the audit PR): mark Slice 1 done in `docs/ui_consistency_audit_2026-09-05.md` §9 once merged.

---

## Self-Review

**1. Spec coverage**

| Spec section | Task |
|---|---|
| §2.1 status chip backgrounds | Task 1 |
| §2.2 scrim | Task 1 |
| §2.3 on-gradient text | Task 1 |
| §2.4 radius scale | Task 1 |
| §2.5 workspace sidebar bg | Task 1 |
| §3 Tailwind utilities + build | Task 2 |
| §4 page_header.html + classes | Task 4 |
| §4.4 reference adoption (3 pages) | Task 6 |
| §5.1 canonical nav class | Task 5 (+ doc Task 8) |
| §5.2 aria-current PE | Task 5 |
| §5.3 collapsed-rail sr-only | Task 5 |
| §6 data-workspace signal + treatment | Task 3 (signal) + Task 5 (treatment) |
| §7 DESIGN_SYSTEM.md rewrites | Task 8 |
| §8 py-4 + h1 outlier fixes | Task 7 |
| §9 verification gates | Task 9 |
| §10 risks (token ×5 guard, resolver None, critical-CSS) | Task 1 test (×5 count), Task 3 (path-prefix avoids resolver_match), Task 2 Step 7 (critical-subset check) |

No gaps.

**2. Placeholder scan** — no "TBD"/"handle appropriately". Task 6 Step 1 legitimately defers reading three files' current markup to execution time (their exact current headers aren't knowable from here); the edit shape is fully specified. Task 7 Step 1 re-confirms a grep set already run during planning.

**3. Type consistency** — `workspace(request) -> {"workspace", "workspace_label"}` used identically in Task 3 (definition), Task 5 (`{{ workspace }}` / `{{ workspace_label }}`), Task 5 test. Token names identical across Task 1 (define), Task 2 (`var(--t-*-bg)` refs), Task 5 (`var(--t-sidebar-bg-workspace)`). Utility names identical across Task 2 (define + EXPECTED_CLASSES) and the DESIGN_SYSTEM doc (Task 8). CSS class names `.al-page-head*` identical across Task 4 (define), Task 6 (use), tests. `.nav-active` identical across Task 5 snippet, Task 8 doc, existing base.html CSS.
