# UI Slice 2 — Buttons / Forms Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship one button hierarchy (`.al-btn` + `-primary/-secondary/-ghost/-danger`) and one form-field treatment (`.al-field*` + `partials/form_field.html`), migrate `auth_base.html` off the Tailwind CDN, and adopt both on the surfaces the UI audit explicitly flags — with rendered copy unchanged.

**Architecture:** Two additive component-class blocks in the `base.html` inline `<style>` (next to `.al-page-head`), one small Django include partial, one standalone-template stylesheet migration, and a bounded markup sweep keyed to audit file:line anchors. No `apps/` Python, no new tokens, no `tailwind.config.js` colour changes.

**Tech Stack:** Django 5 templates, Alpine.js, Tailwind v3 dev-CLI build (`npm run build:css` → committed `static/css/tailwind.css`), pytest, Playwright sweeps (`a11y_cwv_sweep.py`, `i18n_rtl_sweep.py`, `i18n_coverage_verify.py`, `tailwind_build_verify.py`).

**Spec:** `docs/superpowers/specs/2026-09-06-ui-slice-2-buttons-forms-design.md`

## Global Constraints

- Scope: `templates/**`, `static/js/**`, `static/css/tailwind.css` (built output only), `sw.js`, the four verifier scripts, `DESIGN_SYSTEM.md`, `tests/**`. **No `apps/` Python. No new runtime deps.**
- **No new design tokens; no `tailwind.config.js` colour edits.** `--t-success/--t-warning/--t-error` (fg) exist in all 5 theme blocks (`base.html` L274–355); `--t-primary-h`, `--t-input-bg` exist; `success/warning/error/rounded-control/rounded-card/bg-*-subtle` exist in `tailwind.config.js`.
- Component classes (`.al-btn*`, `.al-field*`) go in the `base.html` inline `<style>` right after the `.al-page-head` block (`base.html:1078-1093`), **not** in `tailwind.config.js`.
- Button modifiers are **single-dash** (`.al-btn-primary`), matching the existing unstyled `.al-btn-primary`/`.al-btn-sm` usage in `presentations/index.html` + `editor.html` and the `.float-btn`/`.al-hdr-btn` family. Form sub-elements are BEM `__` (`.al-field__label`), matching `.al-page-head__title`.
- `.al-btn-primary` fill = literal `#1d4ed8`; `.al-btn-danger` fill = literal `#b91c1c` (NOT `var(--t-primary)`/`var(--t-error)` — those fail AA as white-text fills; sanctioned like `DESIGN_SYSTEM.md` §10/§11 does for player/labs). `-secondary`/`-ghost` are fully tokenised.
- Rendered English reads identically. Add `{% trans %}` only where a swept line already required one.
- Never `git add` `docker-jitsi-meet`. Stage explicit paths only.
- Commit trailer on every commit:
  ```
  Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6
  ```
- Tailwind link version is `?v=4` today (`base.html:73-74`). Bump to **`?v=5`** in Task 7 (both `base.html` lines + the new `auth_base.html` line).
- Python is `venv/Scripts/python.exe`. Node/npm are on PATH. Host has **no** GNU gettext.
- Sweep sites: locate by the surrounding class string / visible text, not the line number, if the line has drifted.

---

## File Structure

| File | Responsibility | Tasks |
|---|---|---|
| `templates/base.html` | `.al-btn*` + `.al-field*` component CSS; tokenise `.field-invalid`/`.form-error-text`; `?v=5` bump | 1, 2, 7 |
| `templates/partials/form_field.html` | **New.** Plain-input field partial (label+id+required+error slot) | 2 |
| `templates/accounts/auth_base.html` | CDN `<script>` → built `<link>`; 5-theme `--t-*` block | 3 |
| `templates/accounts/login.html`, `register.html`, `profile.html` | Adopt `.al-btn`/`.al-field*`; `id`/`for`/`aria-required`; drop focus-ring defeats | 3 |
| `templates/attendance/index.html`, `lessons/_media_stage.html`, `dashboard/index.html` | Button sweep A | 4 |
| `templates/livestream/host.html`, `presentations/index.html`, `presentations/editor.html`, `teach/grading.html`, `index.html`, `chat/index.html` | Button sweep B | 5 |
| `templates/dashboard/_dash_parent.html`, `dashboard/_dash_auditor.html`, `library/manage.html`, `polls/index.html`, `attendance/index.html`, `schedule/index.html`, `chat/index.html`, `courses/list.html`, `lessons/_workspace_tabs.html`, `presentations/editor.html` | Form sweep (labels + focus) | 6 |
| `sw.js` | Drop `cdn.tailwindcss.com` from CDN origin lists | 3 |
| `tailwind_build_verify.py` | Empty `CDN_ALLOWLIST` | 3 |
| `i18n_rtl_sweep.py` | Add `/login/`, `/register/` rows | 7 |
| `static/css/tailwind.css` | Rebuilt output (committed) | 7 |
| `DESIGN_SYSTEM.md` | §5 `.al-btn`/`.al-field` rows; §10/§11 literal-fill exception | 1, 2, 7 |
| `tests/test_ui_primitives.py` | **New.** All primitive + sweep guard assertions | 1–7 |

---

## Task 1: Button primitive (`.al-btn*`)

**Files:**
- Modify: `templates/base.html` — insert after `.al-page-head` block (currently ends `base.html:1093`, the `@media (max-width: 479px) { .al-page-head__row … }` line)
- Modify: `DESIGN_SYSTEM.md` — §5 component table + §10 "Premium layer (sanctioned exceptions)" table
- Create: `tests/test_ui_primitives.py`

**Interfaces:**
- Produces: CSS classes `.al-btn`, `.al-btn-primary`, `.al-btn-secondary`, `.al-btn-ghost`, `.al-btn-danger`, `.al-btn-block`, `.al-btn-sm` — consumed by Tasks 3, 4, 5. Exact fills: `.al-btn-primary{background:#1d4ed8}`, `.al-btn-danger{background:#b91c1c}`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_ui_primitives.py`:

```python
"""Slice 2 — button/form primitives live in base.html; guard their shape."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE_HTML = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")


def test_al_btn_base_and_variants_defined():
    for cls in (".al-btn", ".al-btn-primary", ".al-btn-secondary",
                ".al-btn-ghost", ".al-btn-danger", ".al-btn-block", ".al-btn-sm"):
        assert re.search(re.escape(cls) + r"\s*[,{]", BASE_HTML), f"{cls} not defined in base.html"


def test_al_btn_primary_and_danger_use_literal_fill_not_token():
    # AA on a white-text fill requires the literal; the themed --t-* values fail.
    m_p = re.search(r"\.al-btn-primary\s*\{([^}]*)\}", BASE_HTML)
    m_d = re.search(r"\.al-btn-danger\s*\{([^}]*)\}", BASE_HTML)
    assert m_p and "#1d4ed8" in m_p.group(1) and "--t-primary" not in m_p.group(1)
    assert m_d and "#b91c1c" in m_d.group(1) and "--t-error" not in m_d.group(1)


def test_al_btn_secondary_and_ghost_are_tokenised():
    m_s = re.search(r"\.al-btn-secondary\s*\{([^}]*)\}", BASE_HTML)
    m_g = re.search(r"\.al-btn-ghost\s*\{([^}]*)\}", BASE_HTML)
    assert m_s and "var(--t-" in m_s.group(1)
    assert m_g and "var(--t-" in m_g.group(1)


def test_al_btn_has_no_box_shadow():
    block = re.search(r"\.al-btn\s*\{([^}]*)\}", BASE_HTML)
    assert block and "box-shadow" not in block.group(1)


def test_design_system_documents_al_btn():
    ds = (ROOT / "DESIGN_SYSTEM.md").read_text(encoding="utf-8")
    assert ".al-btn" in ds
    assert "#1d4ed8" in ds and "literal" in ds.lower()  # §10 exception rationale
```

- [ ] **Step 2: Run to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -v`
Expected: FAIL — `.al-btn-primary not defined in base.html` (and the DS doc assertion).

- [ ] **Step 3: Add the CSS**

In `templates/base.html`, immediately after the line
`@media (max-width: 479px) { .al-page-head__row { gap: 12px; } }` (end of the `.al-page-head` block, ~L1093), insert:

```css
    /* Button hierarchy — DESIGN_SYSTEM.md §5. Single-dash modifiers.
       -primary / -danger fills are LITERAL (#1d4ed8 / #b91c1c), not var(--t-*):
       the themed values fail WCAG AA on a white-text fill (see §10 exception).
       No hover lift, no box-shadow; the RM-gated :active press in
       animations.css:71 still applies. */
    .al-btn {
      display: inline-flex; align-items: center; justify-content: center; gap: 8px;
      padding: 8px 16px; border: 1px solid transparent; border-radius: var(--r-control);
      font: inherit; font-size: 0.875rem; font-weight: 600; line-height: 1.2;
      cursor: pointer; text-decoration: none; white-space: nowrap;
      transition: background-color .15s ease, border-color .15s ease, color .15s ease;
    }
    .al-btn:disabled, .al-btn[aria-disabled="true"] { opacity: .55; cursor: not-allowed; }
    .al-btn svg { width: 16px; height: 16px; flex: none; }
    .al-btn-primary   { background: #1d4ed8; color: #fff; }
    .al-btn-primary:hover:not(:disabled)   { background: #1e40af; }
    .al-btn-secondary { background: var(--t-surface); color: var(--t-text); border-color: var(--t-border2); }
    .al-btn-secondary:hover:not(:disabled) { border-color: var(--t-muted); }
    .al-btn-ghost     { background: transparent; color: var(--t-muted2); }
    .al-btn-ghost:hover:not(:disabled)     { background: var(--t-surf2); color: var(--t-text); }
    .al-btn-danger    { background: #b91c1c; color: #fff; }
    .al-btn-danger:hover:not(:disabled)    { filter: brightness(1.06); }
    .al-btn-block { width: 100%; }
    .al-btn-sm    { padding: 5px 10px; font-size: 0.8125rem; }
    [data-theme="contrast"] .al-btn-primary,
    [data-theme="contrast"] .al-btn-danger { outline: 1px solid #fff; outline-offset: -2px; }
```

- [ ] **Step 4: Document in `DESIGN_SYSTEM.md`**

In §5 "Component inventory", replace the three button rows
(`**Button, primary**`, `**Button, secondary**`, `**Button, ghost**`) with:

```markdown
| **Button, primary** | `.al-btn .al-btn-primary` — literal `#1d4ed8` fill (see §10), white text, `--r-control` radius, 600 weight, hover `#1e40af`; no shadow, no transform |
| **Button, secondary** | `.al-btn .al-btn-secondary` — surface bg, `--t-border2` border, hover darkens border |
| **Button, ghost** | `.al-btn .al-btn-ghost` — transparent, `--t-muted2` text, hover `--t-surf2` fill |
| **Button, danger** | `.al-btn .al-btn-danger` — literal `#b91c1c` fill (see §10), white text; destructive actions only |
| **Button sizes** | `.al-btn-sm` (dense toolbars); `.al-btn-block` (full-width form submit). `<a>` styled as a button also takes `.al-btn`. No partial — compose classes directly. |
```

In §10 "Premium layer (sanctioned exceptions)" table, add one row after the `.field-invalid` row:

```markdown
| `.al-btn-primary` / `.al-btn-danger` literal fill | Primary / destructive button fills use the literal `#1d4ed8` / `#b91c1c`, not `var(--t-primary)` / `var(--t-error)` | The themed values fail WCAG AA as a white-text fill (`--t-primary` dark `#3b6fe0` ≈ 3.4:1, contrast `#93c5fd` ≈ 1.4:1). Same rationale as the `player.html` / `labs` ribbon literal. Contrast theme adds a 1px white outline. |
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -v`
Expected: PASS (5 tests).

- [ ] **Step 6: Commit**

```bash
git add templates/base.html DESIGN_SYSTEM.md tests/test_ui_primitives.py
git commit -m "feat(ui): .al-btn button hierarchy primitive (Slice 2)

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 2: Form-field primitive (`.al-field*` + partial)

**Files:**
- Modify: `templates/base.html` — add `.al-field*` block after the `.al-btn` block; retarget `.field-invalid` + `.form-error-text` at `base.html:565-568`
- Create: `templates/partials/form_field.html`
- Modify: `DESIGN_SYSTEM.md` §5 "Input / select / textarea" row
- Modify: `tests/test_ui_primitives.py`

**Interfaces:**
- Consumes: nothing (additive).
- Produces: CSS `.al-field`, `.al-field__label`, `.al-field__req`, `.al-field__control`, `.al-field__hint`, `.al-field__error`; partial `partials/form_field.html` with `with` kwargs `id` (req), `label` (req), `type` (default `text`), `required` (bool), `autocomplete`, `placeholder`, `xmodel`, `hint`, `describedby`, `error_xtext`. Consumed by Tasks 3, 6.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_ui_primitives.py`:

```python
from django.template.loader import render_to_string  # noqa: E402


def test_al_field_classes_defined():
    for cls in (".al-field", ".al-field__label", ".al-field__req",
                ".al-field__control", ".al-field__hint", ".al-field__error"):
        assert re.search(re.escape(cls) + r"\s*[,{:]", BASE_HTML), f"{cls} missing"


def test_field_invalid_and_error_text_are_tokenised():
    inv = re.search(r"\.field-invalid\s*\{([^}]*)\}", BASE_HTML).group(1)
    err = re.search(r"\.form-error-text\s*\{([^}]*)\}", BASE_HTML).group(1)
    assert "var(--t-error)" in inv and "#b91c1c" not in inv
    assert "var(--t-error)" in err and "#b91c1c" not in err
    assert "[data-theme=\"dark\"] .form-error-text" not in BASE_HTML


def test_form_field_partial_wires_label_to_input():
    html = render_to_string("partials/form_field.html", {
        "id": "x-email", "label": "Email address", "type": "email",
        "required": True, "autocomplete": "email", "xmodel": "email",
    })
    assert 'for="x-email"' in html
    assert 'id="x-email"' in html
    assert 'type="email"' in html
    assert "required" in html and 'aria-required="true"' in html
    assert "al-field__req" in html                 # required marker rendered
    assert 'x-model="email"' in html


def test_form_field_partial_optional_parts_absent_by_default():
    html = render_to_string("partials/form_field.html", {"id": "x-name", "label": "Name"})
    assert 'type="text"' in html                   # default type
    assert "aria-required" not in html
    assert "al-field__hint" not in html
    assert "al-field__error" not in html
```

- [ ] **Step 2: Run to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -k "al_field or form_field or tokenised" -v`
Expected: FAIL — `.al-field missing` / `TemplateDoesNotExist: partials/form_field.html`.

- [ ] **Step 3a: Add `.al-field*` CSS**

In `templates/base.html`, immediately after the `.al-btn` block from Task 1, insert:

```css
    /* Form field — DESIGN_SYSTEM.md §5. label-above + control + hint/error slot.
       Focus is the global *:focus-visible + the input:focus emphasis above;
       never add focus:outline-none on a control. */
    .al-field { margin-bottom: 16px; }
    .al-field__label { display: block; font-size: 0.875rem; font-weight: 500; color: var(--t-muted2); margin-bottom: 6px; }
    .al-field__req { color: var(--t-error); }
    .al-field__control {
      width: 100%; padding: 9px 12px;
      background: var(--t-input-bg); color: var(--t-text);
      border: 1px solid var(--t-border2); border-radius: var(--r-control);
      font: inherit; font-size: 0.875rem;
    }
    .al-field__control::placeholder { color: var(--t-muted); }
    .al-field__hint  { font-size: 0.75rem; color: var(--t-muted); margin-top: 4px; }
    .al-field__error { font-size: 0.75rem; color: var(--t-error); margin-top: 4px; }
    .al-field__control[aria-invalid="true"], .al-field__control.field-invalid { border-color: var(--t-error); }
```

- [ ] **Step 3b: Tokenise the two raw-hex rules**

In `templates/base.html` at `base.html:565-568`, change:

```css
    .field-invalid { border-color: #b91c1c !important; }
    .field-invalid:focus { box-shadow: 0 0 0 3px rgba(185,28,28,0.12); }
    .form-error-text { color: #b91c1c; font-size: 0.75rem; margin-top: 4px; }
    [data-theme="dark"] .form-error-text { color: #f87171; }
```

to:

```css
    .field-invalid { border-color: var(--t-error) !important; }
    .field-invalid:focus { box-shadow: 0 0 0 3px color-mix(in srgb, var(--t-error) 12%, transparent); }
    .form-error-text { color: var(--t-error); font-size: 0.75rem; margin-top: 4px; }
```

(The `[data-theme="dark"] .form-error-text` line is deleted — `--t-error` already resolves to `#f87171` in the dark block.)

- [ ] **Step 3c: Create the partial**

`templates/partials/form_field.html`:

```django
{% comment %}
Form field — label above + control + optional hint / error slot.
Plain inputs only (text/email/tel/url/number/password-without-toggle).
Selects, file inputs, and password-with-visibility-toggle compose manually
with the same .al-field* classes — see DESIGN_SYSTEM.md §5.

with kwargs:
  id           (required)  input id + label `for`
  label        (required)  visible label text (pass a {% trans … as %} var)
  type         optional, default "text"
  required     optional bool → `required` + aria-required + a `*` marker
  autocomplete optional
  placeholder  optional
  xmodel       optional → x-model="<value>"
  hint         optional → <p id="{id}-hint" class="al-field__hint">
  describedby  optional → aria-describedby="<value>"
  error_xtext  optional → <p class="al-field__error" x-show/x-text role="alert">
{% endcomment %}
<div class="al-field">
  <label for="{{ id }}" class="al-field__label">{{ label }}{% if required %} <span class="al-field__req" aria-hidden="true">*</span>{% endif %}</label>
  <input id="{{ id }}" type="{{ type|default:'text' }}" class="al-field__control"
         {% if required %}required aria-required="true"{% endif %}
         {% if autocomplete %}autocomplete="{{ autocomplete }}"{% endif %}
         {% if placeholder %}placeholder="{{ placeholder }}"{% endif %}
         {% if xmodel %}x-model="{{ xmodel }}"{% endif %}
         {% if describedby %}aria-describedby="{{ describedby }}"{% elif hint %}aria-describedby="{{ id }}-hint"{% endif %} />
  {% if hint %}<p id="{{ id }}-hint" class="al-field__hint">{{ hint }}</p>{% endif %}
  {% if error_xtext %}<p class="al-field__error" x-show="{{ error_xtext }}" x-text="{{ error_xtext }}" role="alert"></p>{% endif %}
</div>
```

- [ ] **Step 3d: Document in `DESIGN_SYSTEM.md`**

Replace the §5 "Input / select / textarea" row with:

```markdown
| **Input / select / textarea** | `.al-field` wrapper + `.al-field__label` (above, `for`↔`id`) + `.al-field__control` (surface bg, `--t-border2` 1px, `--r-control` radius) + optional `.al-field__hint` / `.al-field__error`. Plain inputs: `{% include "partials/form_field.html" %}`. Selects / file / password-toggle compose the classes manually. Never `focus:outline-none` on a control — the global `:focus-visible` + `input:focus` emphasis own focus. |
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -v`
Expected: PASS (9 tests).

- [ ] **Step 5: Commit**

```bash
git add templates/base.html templates/partials/form_field.html DESIGN_SYSTEM.md tests/test_ui_primitives.py
git commit -m "feat(ui): .al-field form-field primitive + form_field.html partial (Slice 2)

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 3: `auth_base.html` CDN → built CSS + auth-form adoption

**Files:**
- Modify: `templates/accounts/auth_base.html` (140 lines)
- Modify: `templates/accounts/login.html`, `templates/accounts/register.html`, `templates/accounts/profile.html`
- Modify: `tailwind_build_verify.py:53` (`CDN_ALLOWLIST`)
- Modify: `sw.js`
- Modify: `tests/test_ui_primitives.py`

**Interfaces:**
- Consumes: `.al-btn .al-btn-primary .al-btn-block` (Task 1); `.al-field*` (Task 2).
- Produces: `auth_base.html` with no `cdn.tailwindcss.com`, a full 5-theme `--t-*` block, and `<link href="/static/css/tailwind.css?v=4">` (Task 7 bumps to `?v=5`). `CDN_ALLOWLIST = set()`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_ui_primitives.py`:

```python
AUTH_BASE = (ROOT / "templates" / "accounts" / "auth_base.html").read_text(encoding="utf-8")
LOGIN = (ROOT / "templates" / "accounts" / "login.html").read_text(encoding="utf-8")
REGISTER = (ROOT / "templates" / "accounts" / "register.html").read_text(encoding="utf-8")


def test_auth_base_is_off_the_cdn():
    assert "cdn.tailwindcss.com" not in AUTH_BASE
    assert "tailwind.config" not in AUTH_BASE
    assert "/static/css/tailwind.css?v=" in AUTH_BASE


def test_auth_base_has_five_theme_token_blocks():
    for sel in ('[data-theme="dark"]', '[data-theme="contrast"]',
                '[data-theme="children"]', '[data-theme="elderly"]'):
        assert sel in AUTH_BASE and "--t-surface" in AUTH_BASE
    # divergent auth-only green is gone
    assert "#047857" not in AUTH_BASE


def test_tailwind_build_verify_allowlist_is_empty():
    tv = (ROOT / "tailwind_build_verify.py").read_text(encoding="utf-8")
    assert re.search(r"CDN_ALLOWLIST\s*=\s*(set\(\)|\{\s*\})", tv)


def test_login_register_use_primitives_and_no_focus_defeat():
    for src in (LOGIN, REGISTER):
        assert "al-field__control" in src or "form_field.html" in src
        assert "al-btn-primary" in src
        assert "focus:outline-none" not in src
        assert "shadow-lg shadow-sky" not in src
    # every input has an id and a matching label for=
    for m in re.finditer(r'<input\b[^>]*\bid="([^"]+)"', LOGIN + REGISTER):
        assert f'for="{m.group(1)}"' in (LOGIN + REGISTER)
```

- [ ] **Step 2: Run to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -k "auth_base or login_register or allowlist" -v`
Expected: FAIL — `cdn.tailwindcss.com` still present, `CDN_ALLOWLIST` not empty.

- [ ] **Step 3a: Migrate `auth_base.html` head**

In `templates/accounts/auth_base.html`:

1. Delete `<script src="https://cdn.tailwindcss.com"></script>` and the entire following `<script> tailwind.config = { … } </script>` block (currently lines ~14–42).
2. In its place add:
   ```html
     <link rel="stylesheet" href="/static/css/tailwind.css?v=4" media="print" onload="this.media='all'" />
     <noscript><link rel="stylesheet" href="/static/css/tailwind.css?v=4" /></noscript>
   ```
   (Task 7 bumps both to `?v=5`.)
3. Replace the 3-theme inline token block (the `:root, [data-theme="light"] { --t-bg:… }` / `[data-theme="dark"]` / `[data-theme="contrast"]` lines, ~L60–62) with the **full five-theme set copied verbatim from `base.html`** — the `:root`/`[data-theme="light"]` block plus `[data-theme="dark"]`, `[data-theme="contrast"]`, `[data-theme="children"]`, `[data-theme="elderly"]` — the `:root, [data-theme="light"]` block starts at `base.html:260`; copy through the `[data-theme="elderly"]` `--t-*` declaration block and **stop before** `[data-theme="elderly"] *:focus-visible` (`base.html:442`). Copy the token *values* only (the `--t-*` custom-property declarations); do **not** copy the utility-remap rules that follow (`.bg-bg`, `.text-text`, etc. — `tailwind.css` supplies those now). Keep every existing `auth_base.html` rule below it (`.auth-hero`, scrollbar, `input…{background:var(--t-surface)…}`, `*:focus-visible`, `.rounded-xl…`, `.shadow…`).
4. Keep `<script src="{% url 'javascript-catalog' %}">`, the `{% if LANGUAGE_BIDI %}` rtl.css line, the Google Fonts links, the theme-bootstrap `<script>`, and `<script defer src="…alpinejs@3.x.x…">` (Alpine stays on its CDN — only Tailwind is migrating).

- [ ] **Step 3b: Adopt primitives in `login.html`**

- Card wrapper: leave structure; the global `.shadow-2xl` override now applies (no separate edit).
- Email field (`login.html:23-29`): replace the hand-rolled `<div><label…><input…/></div>` with:
  ```django
  {% trans "Email address" as t_email %}
  {% include "partials/form_field.html" with id="login-email" label=t_email type="email" required=True autocomplete="email" xmodel="email" placeholder="you@example.com" %}
  ```
- Password field (`login.html:31-50`): keep the show/hide-toggle structure (compose manually). Change the outer `<div>` to `<div class="al-field">`, the label to `class="al-field__label"` with `for="login-password"`, add `id="login-password"` to the `<input>`, set `class="al-field__control pr-10"`, and **remove** `focus:outline-none focus:border-sky/60 focus:ring-1 focus:ring-sky/30 transition-all` and `bg-surf2 border border-border rounded-xl px-4 py-2.5 text-sm text-text placeholder-muted` (the `.al-field__control` class supplies all of it; keep only `pr-10` for the toggle button clearance).
- Submit button (`login.html:53-61`): replace
  `class="w-full flex items-center justify-center gap-2 bg-sky hover:bg-sky/90 disabled:opacity-60 text-white font-semibold text-sm py-2.5 rounded-xl transition-all shadow-lg shadow-sky/20 mt-2"`
  with `class="al-btn al-btn-primary al-btn-block mt-2"`. Keep the inner spinner `<svg>` and `<span x-text=…>`.
- Error alert (`login.html:13-19`): replace the inline
  `style="background:rgba(185,28,28,0.07); border:1px solid rgba(185,28,28,0.35); color:#b91c1c"`
  with `style="background:var(--t-error-bg); border:1px solid var(--t-error); color:var(--t-error)"`.

- [ ] **Step 3c: Adopt primitives in `register.html`**

Same treatment:
- First name / Last name / Email (`register.html:31-56`): each → `{% include "partials/form_field.html" with id="reg-first"/"reg-last"/"reg-email" label=… type="text"/"text"/"email" required=True autocomplete="given-name"/"family-name"/"email" xmodel="firstName"/"lastName"/"email" %}`.
- Role `<select>` (`register.html:58-68`): keep the `<select>` (compose manually) — outer `<div class="al-field">`, `<label class="al-field__label" for="reg-role">`, `<select id="reg-role" class="al-field__control" x-model="role">`, remove `focus:outline-none focus:border-sky/60 focus:ring-1 focus:ring-sky/30 transition-all` and the `bg-surf2 border … rounded-xl` utilities.
- Password (`register.html:70-90`): same as login's password field (manual compose, `id="reg-password"`, `.al-field__control pr-10`, drop focus defeats).
- Submit (`register.html:93`): → `class="al-btn al-btn-primary al-btn-block mt-2"`.
- Any inline error alert: same `var(--t-error*)` swap as login.

- [ ] **Step 3d: `profile.html` — Save/upload buttons + 2 bare labels + `.al-field`**

- Save button (`profile.html:134`): → `class="al-btn al-btn-primary"` (keep inner spinner/label spans).
- Avatar-pick button (`profile.html:32`) and ID-doc-pick button (`profile.html:110`): → `class="al-btn al-btn-secondary al-btn-sm"`.
- Bare label + input, "National ID / Passport number" (`profile.html:101-102`): add `for="pf-national-id"` to the `<label class="al-field__label">` and `id="pf-national-id"` to the `<input>`.
- Bare label, "ID document (upload)" (`profile.html:108`): add `for="pf-id-doc"`; the `<input type="file" x-ref="idInput">` at `profile.html:120` gets `id="pf-id-doc"`.
- The existing `for=`/`id=` fields (`pf-first-name`, `pf-last-name`, `pf-phone`, `pf-address`, `pf-bio`): change their `<label class="block text-sm font-medium text-muted2 mb-1.5">` → `class="al-field__label"` and their `<input>`/`<textarea>` → add `class="al-field__control"` (keep any `rows=`), removing the hand-rolled `bg-surf2 border … rounded-xl … focus:*` utility strings.

- [ ] **Step 3e: `tailwind_build_verify.py` + `sw.js`**

- `tailwind_build_verify.py:53`: `CDN_ALLOWLIST = {"templates/accounts/auth_base.html"}` → `CDN_ALLOWLIST = set()`.
- `sw.js`: search for `cdn.tailwindcss.com`. If present in any origin/precache/runtime array, remove that entry. Leave `fonts.googleapis.com`, `fonts.gstatic.com`, `cdn.jsdelivr.net` (Alpine), `code.jquery.com` if present. If `cdn.tailwindcss.com` is absent, no change (note it in the report).

- [ ] **Step 4: Run tests + a manual render**

```bash
venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -v
venv/Scripts/python.exe -c "import django,os;os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development');django.setup();from django.test import Client;print('login',Client().get('/login/').status_code);print('register',Client().get('/register/').status_code)"
```
Expected: pytest PASS; both pages `200`.

- [ ] **Step 5: Commit**

```bash
git add templates/accounts/auth_base.html templates/accounts/login.html templates/accounts/register.html templates/accounts/profile.html tailwind_build_verify.py sw.js tests/test_ui_primitives.py
git commit -m "feat(ui): migrate auth_base.html off the Tailwind CDN; adopt button/field primitives on auth forms (Slice 2)

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 4: Button sweep A — attendance / media-stage / dashboard header

**Files:**
- Modify: `templates/attendance/index.html`, `templates/lessons/_media_stage.html`, `templates/dashboard/index.html`
- Modify: `tests/test_ui_primitives.py`

**Interfaces:** Consumes `.al-btn .al-btn-primary / -secondary / -ghost` (Task 1).

- [ ] **Step 1: Write the failing guard test**

Append to `tests/test_ui_primitives.py`:

```python
SWEEP_A = {
    "templates/attendance/index.html":  ["Check in"],
    "templates/lessons/_media_stage.html": ["Submit Quiz", "Submit Assignment"],
}


def test_sweep_a_primary_buttons_have_no_semantic_fill_or_shadow():
    for rel in SWEEP_A:
        src = (ROOT / rel).read_text(encoding="utf-8")
        # the primary action buttons no longer carry green/amber fills or sky shadows
        assert "bg-green/15" not in src, rel
        assert "bg-amber text-white" not in src, rel
        assert "shadow-lg shadow-amber" not in src, rel
        assert "shadow-lg shadow-sky" not in src, rel


def test_media_stage_error_text_is_tokenised_p0_3():
    src = (ROOT / "templates/lessons/_media_stage.html").read_text(encoding="utf-8")
    assert "#fca5a5" not in src            # audit P0-3
    assert "bg-sky text-white font-semibold text-sm rounded-xl" not in src  # assignment submit


def test_dashboard_header_actions_use_btn_hierarchy():
    src = (ROOT / "templates/dashboard/index.html").read_text(encoding="utf-8")
    assert "al-btn-secondary" in src and "al-btn-ghost" in src
```

- [ ] **Step 2: Run to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -k "sweep_a or dashboard_header" -v`
Expected: FAIL — `bg-green/15` still in `attendance/index.html`.

- [ ] **Step 3a: `attendance/index.html`**

"Check in" button (`attendance/index.html:74`): replace
`class="px-3 py-1.5 rounded-lg bg-green/15 border border-green/30 text-green text-xs font-medium hover:bg-green/25 disabled:opacity-40 transition-all"`
with `class="al-btn al-btn-primary al-btn-sm"`. Keep `@click`, `:disabled`, and the `{% trans "Check in" %}` text.

- [ ] **Step 3b: `lessons/_media_stage.html`**

- Quiz start button (`_media_stage.html:487-488`): replace
  `class="px-8 py-2.5 bg-amber text-white font-semibold text-sm rounded-xl hover:bg-amber/90 disabled:opacity-60 transition-colors shadow-lg shadow-amber/20"`
  with `class="al-btn al-btn-primary"`.
- Submit-quiz button (`_media_stage.html:553`): replace
  `class="px-4 py-2 bg-amber text-white text-xs font-semibold rounded-xl hover:bg-amber/90 disabled:opacity-60 transition-colors"`
  with `class="al-btn al-btn-primary al-btn-sm"`.
- Submit-assignment button (`_media_stage.html`, the `<button @click="submitAssignment()">` wrapping `Submit Assignment`, ~L619): replace
  `class="w-full py-2.5 bg-sky text-white font-semibold text-sm rounded-xl hover:bg-sky/90 disabled:opacity-60 transition-colors"`
  with `class="al-btn al-btn-primary al-btn-block"` (keep `@click`, `:disabled`, the inner span).
- **P0-3 fix (audit §4/§8):** the two quiz/assignment error `<p>` elements in this file styled `color:#fca5a5` (invisible on light `--t-surface`; audit P0-3) — change `#fca5a5` → `var(--t-error)`. `grep -n '#fca5a5' templates/lessons/_media_stage.html` to find both (the `submitError` line ~L621 and the quiz-error sibling).

- [ ] **Step 3c: `dashboard/index.html` header actions**

- "Browse courses" link (`dashboard/index.html:18`): replace
  `class="flex items-center gap-2 px-4 py-2 bg-surface border border-border rounded-xl …"`
  with `class="al-btn al-btn-secondary al-btn-sm"`. Keep the inner `<svg>` and label span.
- "AI Tutor" link (`dashboard/index.html:22`): replace
  `class="flex items-center gap-2 px-4 py-2 bg-sky/10 border border-sky/20 rounded-xl …"`
  with `class="al-btn al-btn-ghost al-btn-sm"`. Keep inner `<svg>` + label.

- [ ] **Step 4: Run tests**

```bash
venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -v
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add templates/attendance/index.html templates/lessons/_media_stage.html templates/dashboard/index.html tests/test_ui_primitives.py
git commit -m "fix(ui): route attendance / quiz / dashboard-header buttons through .al-btn (Slice 2)

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 5: Button sweep B — livestream / presentations / grading / landing / chat

**Files:**
- Modify: `templates/livestream/host.html`, `templates/presentations/index.html`, `templates/presentations/editor.html`, `templates/teach/grading.html`, `templates/index.html`, `templates/chat/index.html`
- Modify: `tests/test_ui_primitives.py`

**Interfaces:** Consumes `.al-btn .al-btn-primary / -secondary / -ghost / -danger / -sm` (Task 1).

- [ ] **Step 1: Write the failing guard test**

Append to `tests/test_ui_primitives.py`:

```python
def test_sweep_b_recolours_and_landing_single_primary():
    host = (ROOT / "templates/livestream/host.html").read_text(encoding="utf-8")
    assert "bg-red-600 text-white" not in host          # Go Live → primary
    assert "al-btn-primary" in host and "al-btn-danger" in host

    grading = (ROOT / "templates/teach/grading.html").read_text(encoding="utf-8")
    assert "bg-amber/10 border border-amber/20 rounded-xl text-sm text-amber" not in grading
    assert "al-btn-primary" in grading and "al-btn-secondary" in grading

    idx = (ROOT / "templates/index.html").read_text(encoding="utf-8")
    # landing nav CTA is no longer a second primary
    nav = idx[idx.index('<a href="/login/"'):idx.index('<a href="/login/"') + 400]
    assert 'class="btn btn-primary"' not in nav

    chat = (ROOT / "templates/chat/index.html").read_text(encoding="utf-8")
    hdr = chat[chat.index(".al-hdr-btn--primary"):]
    assert "box-shadow: 0 3px 10px" not in hdr[:400]     # hover shadow line gone
```

- [ ] **Step 2: Run to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -k sweep_b -v`
Expected: FAIL.

- [ ] **Step 3a: `livestream/host.html`**

- Create-session button (`host.html:64-65`): `class="w-full py-2.5 bg-amber text-white font-semibold text-sm rounded-xl …"` → `class="al-btn al-btn-primary al-btn-block"`.
- "Go Live Now" (`host.html:113-114`): `class="flex-1 py-2.5 bg-red-600 text-white font-semibold text-sm rounded-xl hover:bg-red-600/90 disabled:opacity-60 transition-all"` → `class="al-btn al-btn-primary"` + keep `x-show`, `@click`, `:disabled`. Wrap in a `flex-1`-carrying parent or add `style="flex:1"` — simplest: `class="al-btn al-btn-primary flex-1"` (Tailwind `flex-1` still applies alongside `.al-btn`).
- "End stream" (`host.html:117-118`): `class="flex-1 py-2.5 bg-surf2 border border-border text-text font-semibold text-sm rounded-xl hover:border-red-500/40 …"` → `class="al-btn al-btn-danger flex-1"`.
- The "Back to /live/" `<a>` (`host.html:121`): `class="flex-1 py-2.5 bg-sky text-white …"` → `class="al-btn al-btn-secondary flex-1 text-center"`.
- Leave the status-dot `:class` bindings at `:77` / `:80` (those are status pills, not buttons — Slice 2c).

- [ ] **Step 3b: `presentations/index.html`**

- `:17` `<button class="al-btn al-btn-primary" @click="openNew=true">` — already correct; the class now resolves. No change (verify).
- Row actions `:38-41`: `Edit` / `Present` stay `class="al-btn al-btn-sm"` (secondary by default look — add `al-btn-secondary`): `Edit` → `class="al-btn al-btn-secondary al-btn-sm"`, `Present` → `class="al-btn al-btn-secondary al-btn-sm"`, `Duplicate` → `class="al-btn al-btn-ghost al-btn-sm"`, `Delete` (`:41`) → `class="al-btn al-btn-danger al-btn-sm"`.
- Modal `:72-73`: `Cancel` → `class="al-btn al-btn-ghost"`, `Create` → `class="al-btn al-btn-primary"` (already `al-btn-primary`; add nothing else).

- [ ] **Step 3c: `presentations/editor.html`**

- `:64` `<a class="al-btn al-btn-sm al-btn-primary" …>Present</a>` — already correct (verify class resolves).
- Toolbar buttons `:47-61`, `:99-105` are `class="al-btn al-btn-sm"` — these now pick up the base `.al-btn` (inline-flex, border, radius). Leave the modifier off (neutral toolbar look = the base `.al-btn` with transparent border on surface). **No per-button recolour** — the audit flag for editor is "identical action buttons", addressed by `Present` being the sole `-primary`. Add `al-btn-danger` only to `:59` `Del slide` and any explicit delete. `Del slide` (`:59`) → `class="al-btn al-btn-sm al-btn-danger"`.

- [ ] **Step 3d: `teach/grading.html`**

- "Return for revision" (`grading.html:183-184`): `class="px-4 py-2 bg-amber/10 border border-amber/20 rounded-xl text-sm text-amber hover:bg-amber/20 disabled:opacity-50 transition-all"` → `class="al-btn al-btn-secondary"`.
- "Submit grade" (`grading.html:185-186`): `class="px-4 py-2 bg-sky text-white text-sm font-semibold rounded-xl hover:bg-sky/90 disabled:opacity-50 transition-all"` → `class="al-btn al-btn-primary"`.
- "Grade quiz" (`grading.html:207-208`): same `bg-sky` → `class="al-btn al-btn-primary"`.
- **Do not touch** the `role="tab"` buttons at `:46-52` (Slice 5) or the `:80` segmented open button or the `:66` kind badge.

- [ ] **Step 3e: `index.html` landing nav**

- Nav "Create account" (`index.html:244`): `class="btn btn-primary"` → `class="btn btn-outline"`. Leave `:243` "Sign in" `btn btn-ghost`, and every hero/CTA-band `btn btn-primary btn-lg` unchanged (the hero is now the single primary). **Class swap only — no CSS edit in `index.html`'s `<style>`.**

- [ ] **Step 3f: `chat/index.html` shadow line**

- `chat/index.html:34`: `.al-hdr-btn--primary:hover { filter: brightness(1.06); box-shadow: 0 3px 10px color-mix(in srgb, var(--t-primary) 32%, transparent); }` → drop the `box-shadow` declaration: `.al-hdr-btn--primary:hover { filter: brightness(1.06); }`. Leave `.al-hdr-btn--primary` itself (its `box-shadow: 0 1px 2px …` resting shadow at `:33` is a Slice 2c card-ish concern — out of scope; only the hover-shadow line is the flagged P1).

- [ ] **Step 4: Run tests + render smoke**

```bash
venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -v
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add templates/livestream/host.html templates/presentations/index.html templates/presentations/editor.html templates/teach/grading.html templates/index.html templates/chat/index.html tests/test_ui_primitives.py
git commit -m "fix(ui): button hierarchy on livestream / studio / grading; single landing primary; drop chat hdr-btn hover shadow (Slice 2)

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 6: Form sweep — labels + focus-ring repair on in-app forms

**Files:**
- Modify: `templates/dashboard/_dash_parent.html`, `templates/dashboard/_dash_auditor.html`, `templates/library/manage.html`, `templates/polls/index.html`, `templates/attendance/index.html`, `templates/schedule/index.html`, `templates/chat/index.html`, `templates/courses/list.html`, `templates/lessons/_workspace_tabs.html`, `templates/presentations/editor.html`
- Modify: `tests/test_ui_primitives.py`

**Interfaces:** Consumes `.al-field*` (Task 2). `.sr-only` is a Tailwind utility from the built `static/css/tailwind.css` (available app-wide) — not a `base.html` class.

- [ ] **Step 1: Write the failing guard test**

Append to `tests/test_ui_primitives.py`:

```python
FORM_SWEEP = [
    "templates/dashboard/_dash_parent.html",
    "templates/dashboard/_dash_auditor.html",
    "templates/library/manage.html",
    "templates/polls/index.html",
    "templates/attendance/index.html",
    "templates/schedule/index.html",
    "templates/chat/index.html",
    "templates/courses/list.html",
    "templates/lessons/_workspace_tabs.html",
    "templates/presentations/editor.html",
]

_INPUT_RE = re.compile(r"<(input|select|textarea)\b[^>]*>", re.I)


def test_form_sweep_inputs_have_no_focus_outline_none_and_are_labelled():
    problems = []
    for rel in FORM_SWEEP:
        src = (ROOT / rel).read_text(encoding="utf-8")
        for tag in _INPUT_RE.finditer(src):
            frag = tag.group(0)
            t = re.search(r'type="([^"]+)"', frag)
            if t and t.group(1) in ("hidden", "checkbox", "radio", "file", "range"):
                continue
            if "focus:outline-none" in frag or re.search(r'\boutline-none\b', frag):
                problems.append(f"{rel}: focus-defeat on {frag[:70]}")
            has_id = re.search(r'\bid="([^"]+)"', frag)
            has_aria = 'aria-label' in frag or 'aria-labelledby' in frag
            if not has_aria and not (has_id and f'for="{has_id.group(1)}"' in src):
                problems.append(f"{rel}: unlabelled {frag[:70]}")
    assert not problems, "\n".join(problems)
```

- [ ] **Step 2: Run to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -k form_sweep -v`
Expected: FAIL with a list of unlabelled / focus-defeated inputs.

- [ ] **Step 3: Per-file edits**

For every non-hidden `<input>/<select>/<textarea>` in the FORM_SWEEP files:

1. **Remove** `focus:outline-none`, `outline-none`, `focus:border-sky/60`, `focus:ring-1`, `focus:ring-sky/30` (and near-variants like `focus:border-sky`) from the class list. The global `*:focus-visible` + `input:focus` emphasis take over.
2. **Give it a name:**
   - **Visible-label form** (`_dash_parent.html:10` link-a-child email; `attendance/index.html:33` session title already has a label at `:32` — just wire `for`/`id`; `schedule/index.html` create form; `polls/index.html` question/option inputs; `library/manage.html` drawer fields): add `<label class="al-field__label" for="UNIQUE-ID">{% trans "…" %}</label>` immediately before the control and `id="UNIQUE-ID"` on it. Use a stable prefix per template (`dpar-`, `att-`, `sch-`, `poll-`, `libm-`). For `library/manage.html`, the drawer currently shows raw field keys — replace each with a real `{% trans %}` label.
   - **Compact inline search** (`_dash_auditor.html:101` `filters.q`; `chat/index.html` search drawer input; `courses/list.html` search input): add `<label class="sr-only" for="UNIQUE-ID">{% trans "Search" %}</label>` + `id` on the input (keep the visible `placeholder`).
   - **Composer textareas** (`lessons/_workspace_tabs.html` note + discussion + reply composers): add `<label class="sr-only" for="ws-note"/"ws-disc"/"ws-reply">{% trans "…" %}</label>` + `id`.
   - **`presentations/editor.html` title input**: add `<label class="sr-only" for="ed-title">{% trans "Slide title" %}</label>` + `id="ed-title"`.
3. Where `required` is present on the control, add `aria-required="true"`.
4. Do **not** restyle borders/padding/bg on these controls beyond removing the focus-defeat utilities — that is Slice 2c. (Adding `.al-field__control` is allowed but optional; the goal here is labels + focus.)

Keep every `x-model`, `@keydown`, `@change`, `:value`, `placeholder`, and Alpine binding intact.

- [ ] **Step 4: Run tests + render smoke**

```bash
venv/Scripts/python.exe -m pytest tests/test_ui_primitives.py -v
venv/Scripts/python.exe -m pytest tests/ -q -k "polls or attendance or schedule or library or courses" 2>&1 | tail -20
```
Expected: `test_ui_primitives.py` PASS; no new failures in the touched areas.

- [ ] **Step 5: Commit**

```bash
git add templates/dashboard/_dash_parent.html templates/dashboard/_dash_auditor.html templates/library/manage.html templates/polls/index.html templates/attendance/index.html templates/schedule/index.html templates/chat/index.html templates/courses/list.html templates/lessons/_workspace_tabs.html templates/presentations/editor.html tests/test_ui_primitives.py
git commit -m "fix(a11y): real <label>s + kill focus:outline-none on in-app form controls (Slice 2)

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Task 7: Build, gates, docs (controller-run)

**Files:**
- Modify: `templates/base.html:73-74` + `templates/accounts/auth_base.html` — `?v=4` → `?v=5`
- Modify: `static/css/tailwind.css` (rebuilt)
- Modify: `i18n_rtl_sweep.py:32-54` (`PAGES`)
- Modify: `tests/test_ui_primitives.py`, `tests/test_design_system_doc.py`
- Modify: `DESIGN_SYSTEM.md` (final consistency pass)

**Interfaces:** Consumes everything from Tasks 1–6.

- [ ] **Step 1: Bump the stylesheet version**

`sed -i 's/tailwind\.css?v=4/tailwind.css?v=5/g' templates/base.html templates/accounts/auth_base.html` (or edit the 3 lines by hand). Verify: `grep -rn 'tailwind.css?v=' templates/` shows only `?v=5`.

- [ ] **Step 2: Rebuild the CSS**

```bash
npm run build:css
git status --porcelain static/css/tailwind.css   # expect it modified
```

- [ ] **Step 3: Add the two auth rows to the RTL sweep**

In `i18n_rtl_sweep.py`, in the `PAGES` list (after the `('/', 'student')` entry added by Slice 1.5), add:

```python
    # auth pages — standalone template (auth_base.html); tokens ignored, page renders unauthenticated
    ('/login/', 'student'), ('/register/', 'student'),
```

- [ ] **Step 4: Add the design-doc guard**

Append to `tests/test_design_system_doc.py` (match its existing style):

```python
def test_design_system_has_al_btn_and_field_and_literal_exception():
    ds = (Path(__file__).resolve().parent.parent / "DESIGN_SYSTEM.md").read_text(encoding="utf-8")
    assert ".al-btn .al-btn-primary" in ds
    assert ".al-field" in ds and "form_field.html" in ds
    assert "literal `#1d4ed8`" in ds  # §10 sanctioned-exception row
```

- [ ] **Step 5: Full local gate run**

Start a throwaway server on `:8021` with seeded roles, then:

```bash
venv/Scripts/python.exe -m pytest -q                     # 646 baseline; only the 4 known pre-existing may fail
python tailwind_build_verify.py                          # 5/5 (CDN_ALLOWLIST now empty → enforced)
venv/Scripts/python.exe i18n_rtl_sweep.py                # was 243/243; now +6 (/login,/register × 3 widths)
venv/Scripts/python.exe i18n_coverage_verify.py          # 125/125
venv/Scripts/python.exe a11y_cwv_sweep.py                # button-name / color-contrast / target-size / label: 0, no new
```

Record each result in the ledger. If `a11y_cwv_sweep` shows a **new** `color-contrast` / `button-name` / `label` node on a touched surface, fix it before the task closes; pre-existing counts on untouched pages are noted, not fixed.

- [ ] **Step 6: `DESIGN_SYSTEM.md` final pass**

Re-read §5 and §10. Confirm the button rows, the input row, and the literal-fill exception row are present, mutually consistent, and reference the real class names (`.al-btn-primary`, not `--primary`).

- [ ] **Step 7: Commit**

```bash
git add templates/base.html templates/accounts/auth_base.html static/css/tailwind.css i18n_rtl_sweep.py tests/test_ui_primitives.py tests/test_design_system_doc.py DESIGN_SYSTEM.md
git commit -m "build(ui): rebuild tailwind.css @ v=5; RTL-sweep auth rows; Slice 2 doc guards

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6"
```

---

## Self-Review (done by the plan author)

**Spec coverage:**
- §4 button primitive → Task 1 ✓
- §5 form primitive + partial + tokenise → Task 2 ✓
- §6 auth_base CDN→built + login/register/profile + `CDN_ALLOWLIST` + `sw.js` → Task 3 ✓
- §7 button sweep → Tasks 3 (auth), 4 (attendance/media/dash), 5 (livestream/studio/grading/landing/chat) ✓
- §8 form sweep (10 templates) → Task 6 ✓
- §9 tests (`test_ui_primitives.py`, `test_design_system_doc.py`, `tailwind_build_verify` allowlist, RTL rows) → Tasks 1–7 ✓
- §10 gates → Task 7 Step 5 ✓
- §11 task breakdown → Tasks 1–7 (spec's 7 ≈ plan's 7; spec's "6a/6b split" folded into Task 6) ✓
- §12 rollback → additive tasks 1–2, Task 3 reverts to CDN line ✓

**Placeholder scan:** no TBD/TODO. Task 3b/6 "if present … / if absent, no change" are conditional real instructions with a stated fallback, not placeholders. Task 5 3c editor toolbar "leave the modifier off" is explicit.

**Type/name consistency:** `.al-btn-primary` / `-secondary` / `-ghost` / `-danger` / `-sm` / `-block` used identically in Tasks 1, 3, 4, 5. `.al-field` / `.al-field__label` / `.al-field__control` / `.al-field__req` / `.al-field__error` used identically in Tasks 2, 3, 6. Partial kwargs (`id`, `label`, `type`, `required`, `autocomplete`, `placeholder`, `xmodel`, `hint`, `describedby`, `error_xtext`) defined in Task 2, consumed with the same names in Task 3. `?v=4`→`?v=5` single source in Task 7. `CDN_ALLOWLIST = set()` asserted in Task 3, referenced in Task 7 Step 5.

**Gaps found & fixed:** none outstanding.
