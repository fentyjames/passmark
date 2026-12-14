# UI Slice 2 — Buttons / Forms — Design

**Status:** approved (brainstorm 2026-09-06)
**Base:** `main` @ `4244bed` · **Branch:** `feat/ui-slice-2-buttons-forms`
**Audit:** `docs/ui_consistency_audit_2026-09-05.md` (PR #20, on `feat/ui-modernization-audit`) — §9 slice **2 · Primitives**, narrowed.
**Predecessors:** Slice 1 (`ac5d84e`, tokens/layout/nav) · Slice 1.5 (`4244bed`, i18n leaks).

---

## 1. Goal

Give the app a single button hierarchy and a single form-field treatment, then
adopt them on the surfaces the audit explicitly flags. Rendered copy is
unchanged; this is consistency + accessibility execution, not redesign.

## 2. Scope

**In:**

1. Button hierarchy — `.al-btn` + `-primary / -secondary / -ghost / -danger`
   component classes in `base.html` (single-dash modifiers, matching the
   existing unstyled `.al-btn-primary` / `.al-btn-sm` usage in
   `presentations/*` and the `.float-btn` / `.al-hdr-btn` family); documented
   in `DESIGN_SYSTEM.md` §5.
2. Form-field primitive — `partials/form_field.html` + `.al-field*` classes;
   focus-ring repair; `<label for>` / `id` / `aria-required` wiring.
3. `templates/accounts/auth_base.html` — Tailwind Play CDN → built
   `static/css/tailwind.css` + shared `--t-*` tokens (audit §11 assigns this to
   Slice 2: "it owns the auth-form pass").
4. Full T4 button re-colour on the audit's explicitly flagged **file:line**
   sites: green / amber / red stop being action fills; flagged competing
   primaries resolved.
5. Kill coloured button shadows + pill radius on flagged buttons.
6. Audit **P0-3** (invisible `#fca5a5` quiz/assignment error text in
   `lessons/_media_stage.html`) — a one-line `var(--t-error)` swap, folded into
   the button-sweep task that already edits that file.

**Out (→ a later "Slice 2c" or the page slices that own the surface):**

- Card / surface de-nest pass, resting-shadow removal on cards.
- Status-badge component (1px border + dot/icon + semantic text).
- Shared skeleton / empty / error partials.
- Icon family / emoji sweep (audit slice 2b).
- The landing page's local `.btn` CSS system (only its competing-primary
  **class swaps** are in scope; the CSS is untouched).
- `teach/grading.html` tablist rewiring (Slice 5).
- "Weak focus ring platform-wide" beyond the audit's enumerated form list.

## 3. Global constraints

- Templates + `static/js/**` + `static/css/tailwind.css` (built) + locale-free.
  **No `apps/` Python.** No new runtime deps.
- **No new design tokens** and **no `tailwind.config.js` colour changes.** The
  `--t-success / --t-warning / --t-error` foreground tokens already exist across
  all five theme blocks (`base.html` L274–355); `--t-primary-h`, `--t-input-bg`
  exist. `success / warning / error / rounded-control / rounded-card /
  bg-*-subtle` already exist in `tailwind.config.js`.
- Component classes (`.al-btn*`, `.al-field*`) live in the `base.html` inline
  `<style>` next to `.al-page-head` (~L1079) — **not** in `tailwind.config.js`
  (they are components, not utilities), matching how Slice 1 shipped
  `.al-page-head*`.
- Rendered English reads identically. New `{% trans %}` wrappers only where a
  swept line already needed one; no copy rewording.
- Never stage `docker-jitsi-meet`.
- Commit trailer:
  `Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>` +
  `Claude-Session: https://claude.ai/code/session_01A7w7dYbLDRH4DxKfXSdzY6`.
- After any `templates/**` or `static/js/**` utility-class change: `npm run
  build:css`, bump `?v=` on the `base.html` `<link>`, commit
  `static/css/tailwind.css` (audit §10).

## 4. Button primitive

Component classes in `base.html` (`<style>`, next to `.al-page-head`):

```css
.al-btn {
  display:inline-flex; align-items:center; justify-content:center; gap:8px;
  padding:8px 16px; border:1px solid transparent; border-radius:var(--r-control);
  font:inherit; font-size:.875rem; font-weight:600; line-height:1.2;
  cursor:pointer; text-decoration:none; white-space:nowrap;
  transition:background-color .15s ease, border-color .15s ease, color .15s ease;
}
.al-btn:disabled, .al-btn[aria-disabled="true"] { opacity:.55; cursor:not-allowed; }
.al-btn svg { width:16px; height:16px; flex:none; }

.al-btn-primary   { background:#1d4ed8; color:#fff; }
.al-btn-primary:hover:not(:disabled)   { background:#1e40af; }
.al-btn-secondary { background:var(--t-surface); color:var(--t-text); border-color:var(--t-border2); }
.al-btn-secondary:hover:not(:disabled) { border-color:var(--t-muted); }
.al-btn-ghost     { background:transparent; color:var(--t-muted2); }
.al-btn-ghost:hover:not(:disabled)     { background:var(--t-surf2); color:var(--t-text); }
.al-btn-danger    { background:#b91c1c; color:#fff; }
.al-btn-danger:hover:not(:disabled)    { filter:brightness(1.06); }

.al-btn-block { width:100%; }
.al-btn-sm    { padding:5px 10px; font-size:.8125rem; }

[data-theme="contrast"] .al-btn-primary,
[data-theme="contrast"] .al-btn-danger { outline:1px solid #fff; outline-offset:-2px; }
```

**Literal-fill decision (sanctioned exception).** `-primary` and `-danger`
use the literal `#1d4ed8` / `#b91c1c`, not `var(--t-primary)` / `var(--t-error)`.
The themed values fail WCAG AA as a white-text fill (`--t-primary` dark
`#3b6fe0` = 3.4:1, contrast `#93c5fd` = 1.4:1). This is the identical situation
already sanctioned in `DESIGN_SYSTEM.md` §11 for `lessons/player.html` /
`labs/index.html`, and what `chat/index.html`'s `.al-hdr-btn--primary` already
does. `#1d4ed8` on white text = 5.9:1 (AA) and reads correctly on every theme's
surface. `-secondary` / `-ghost` stay fully tokenised (AA by construction).
Add both to the §11 exceptions list with this rationale.

- No hover lift, no `box-shadow`. The RM-gated `:active{transform:scale(.96)}`
  from `animations.css:71` still applies (consistent with all buttons).
- `<a>` used as a button also takes `.al-btn` (`display:inline-flex`,
  `text-decoration:none`).
- **No button partial.** The variation across call sites (`@click`, `x-show`,
  `:disabled`, `x-text`, inline SVG, `<a>` vs `<button>`) makes an `{% include %}`
  net friction. Documented in `DESIGN_SYSTEM.md` §5 with copy-paste examples +
  guarded by `tests/test_ui_primitives.py`.

## 5. Form-field primitive

Component classes in `base.html`:

```css
.al-field { margin-bottom:16px; }
.al-field__label { display:block; font-size:.875rem; font-weight:500; color:var(--t-muted2); margin-bottom:6px; }
.al-field__req { color:var(--t-error); }
.al-field__control {
  width:100%; padding:9px 12px;
  background:var(--t-input-bg); color:var(--t-text);
  border:1px solid var(--t-border2); border-radius:var(--r-control);
  font:inherit; font-size:.875rem;
}
.al-field__control::placeholder { color:var(--t-muted); }
.al-field__hint  { font-size:.75rem; color:var(--t-muted); margin-top:4px; }
.al-field__error { font-size:.75rem; color:var(--t-error); margin-top:4px; }
.al-field__control[aria-invalid="true"], .al-field__control.field-invalid { border-color:var(--t-error); }
```

**Tokenise the two existing raw-hex rules** (`base.html` L565–568):

- `.field-invalid { border-color:var(--t-error) !important; }` (was `#b91c1c`)
- `.form-error-text { color:var(--t-error); font-size:.75rem; margin-top:4px; }`
  (was `#b91c1c`) — and **delete** the now-redundant
  `[data-theme="dark"] .form-error-text { color:#f87171; }` override.
- Names `.field-invalid` / `.form-error-text` are **kept** (existing JS
  references them); only the colour source changes.

**Partial** `templates/partials/form_field.html` — plain case only
(text / email / tel / url / number / password-without-toggle):

```django
{% include "partials/form_field.html" with id="login-email" label=t_email type="email" required=True autocomplete="email" xmodel="email" placeholder="you@example.com" %}
```

Renders: `<label for="{{id}}" class="al-field__label">` (+ `.al-field__req` `*`
when `required`), `<input id="{{id}}" class="al-field__control">` with
`type` (default `text`), `required` + `aria-required="true"` when required, and
optional `autocomplete` / `placeholder` / `x-model="{{xmodel}}"` /
`aria-describedby`. Optional `hint` → `<p id="{{id}}-hint" class="al-field__hint">`.
Optional `error_xtext` → `<p class="al-field__error" x-show="{{error_xtext}}" x-text="{{error_xtext}}" role="alert">`.

**Selects, file inputs, password-with-visibility-toggle** compose manually with
the same `.al-field*` classes — documented in §5 of the design system.

**Focus-ring repair.** The primitive relies on the *existing* global
`*:focus-visible { outline:2px solid var(--t-primary) }` (`base.html:714`) +
`input:not([type=checkbox]):not([type=radio]):focus` border + ring emphasis
(`base.html:559`). The sweep **removes**
`focus:outline-none focus:border-sky/60 focus:ring-1 focus:ring-sky/30`
(and near-variants) from flagged inputs so those actually render.

## 6. `auth_base.html` — CDN → built stylesheet

`templates/accounts/auth_base.html` is standalone (does not extend `base.html`),
serving `login.html` / `register.html`. Today it loads
`https://cdn.tailwindcss.com` + an inline `tailwind.config` with a **divergent**
`green:#047857` and no `success` / `warning` tokens, plus a hand-rolled inline
`--t-*` mini-layer for three themes only.

**Change:**

- Remove the `<script src="https://cdn.tailwindcss.com">` and the inline
  `tailwind.config = {…}` block.
- Add `<link rel="stylesheet" href="/static/css/tailwind.css?v=N">` at the same
  cascade slot (N = the bumped version used app-wide this slice).
- Replace the 3-theme inline `--t-*` block with the **full five-theme token
  set** — light / dark / contrast / children / elderly — copied verbatim from
  `base.html` `:root` + `[data-theme=…]` blocks (values only; auth_base stays a
  standalone file, so it carries its own copy, kept identical). Keep the
  existing `.auth-hero` gradient rules.
- Keep the `<script src="{% url 'javascript-catalog' %}">` and the
  `{% if LANGUAGE_BIDI %}` rtl.css line.
- `login.html` / `register.html`: adopt `.al-btn .al-btn-primary .al-btn-block`
  for submit; `.al-field*` for inputs; add `id` / `for` / `aria-required`;
  remove the `focus:outline-none…ring-sky/30` utilities; the inline error alert
  keeps its markup but swaps the raw `rgba(185,28,28,…)` / `#b91c1c` inline
  style for `var(--t-error)` / `var(--t-error-bg)` (must theme across all five).
- `profile.html` (extends `base.html`, **not** part of the CDN migration —
  bundled here only because the edits mirror the auth forms): Save →
  `.al-btn-primary`, avatar / ID-upload → `.al-btn-secondary`; the two bare
  labels at `:101` / `:108` get `for` / `id`; adopt `.al-field*` on its inputs.
- `tailwind_build_verify.py`: remove `templates/accounts/auth_base.html` from
  `CDN_ALLOWLIST` (→ empty set) so the verifier now enforces zero CDN markers
  app-wide.
- `sw.js`: drop `cdn.tailwindcss.com` from `CDN_ORIGINS` / the precache/runtime
  lists if present (verify; leave `fonts.googleapis.com` etc.).
- The auth card's `shadow-2xl shadow-black/40` (a *card* finding, out of scope)
  is neutralised **incidentally** by the built stylesheet's global
  `.shadow-2xl` override — no separate card work.

**Risk:** this is the one non-mechanical task. Login / register are the only
unauthenticated app surface; regressions are user-visible immediately. Gets the
most-capable model in SDD and a dedicated screenshot check (light/dark/contrast,
both pages) before its task review passes.

## 7. Bounded button sweep (audit file:line only)

| Template | Change |
|---|---|
| `accounts/login.html` submit · `register.html` submit | → `.al-btn .al-btn-primary .al-btn-block` (drops `shadow-lg shadow-sky/20`, `rounded-xl`) — done in the §6 task |
| `accounts/profile.html` Save · avatar/ID upload | Save → `-primary`; uploads → `-secondary` — done in the §6 task |
| `attendance/index.html` "Check in" | `bg-green/15 border-green/30 text-green` → `.al-btn .al-btn-primary` |
| `lessons/_media_stage.html` quiz "Start" / "Submit" | amber fill → `.al-btn .al-btn-primary` |
| `livestream/host.html` Create Session · "Go Live Now" | → `.al-btn .al-btn-primary` |
| `livestream/host.html` "End stream" | → `.al-btn .al-btn-danger` |
| `dashboard/index.html` header actions (`/courses/`, `/ai-tutor/`) | → `-secondary`, `-ghost` (no competing tint) |
| `teach/grading.html` "Submit grade" / "Return for revision" | → `-primary` / `-secondary` (tablist untouched) |
| `presentations/index.html` + `editor.html` action rows | 4 identical → primary / secondary / ghost + Delete `-danger` |
| `index.html` nav "Create account" | `.btn-primary` → `.btn-outline` (**class swap only**; hero stays sole primary) |
| `chat/index.html` `.al-hdr-btn--primary:hover` | delete the `box-shadow` declaration (one line) |

Any site whose exact line has drifted: locate by the surrounding text / class
string, not the line number.

## 8. Bounded form sweep (audit's enumerated set)

Handled in the §6 task: `login.html`, `register.html`, `profile.html`
(`:101`, `:108` bare labels).

Form-sweep task — real `<label>` (visible `.al-field__label`, or `.sr-only`
label + `aria-label` where the design is a compact inline search), `id` / `for`,
`aria-required` where `required`, and removal of the `focus:outline-none` ring
defeats:

- `dashboard/_dash_parent.html:10` · `dashboard/_dash_auditor.html:101`
- `library/manage.html` upload/edit drawer (also fixes the raw untranslated
  field-key labels — use `{% trans %}` strings)
- `polls/index.html` question / options inputs
- `attendance/index.html` create form
- `schedule/index.html` create form
- `chat/index.html` search drawer (`.sr-only` label / `aria-label`)
- `courses/list.html` search (`.sr-only` label / `aria-label`)
- `lessons/_workspace_tabs.html` note / discussion composers
- `presentations/editor.html` title input

## 9. Tests

New `tests/test_ui_primitives.py`:

- `.al-btn` and all four `.al-btn-primary/-secondary/-ghost/-danger` defined in
  `base.html`.
- `.al-btn-primary` contains `#1d4ed8` and **not** `var(--t-primary)`;
  `.al-btn-danger` contains `#b91c1c` and **not** `var(--t-error)`.
- `.al-field`, `.al-field__label`, `.al-field__control`, `.al-field__error`
  defined.
- `.field-invalid` and `.form-error-text` use `var(--t-error)` and no raw
  `#b91c1c`; no `[data-theme="dark"] .form-error-text` rule remains.
- `partials/form_field.html` renders (Django `render_to_string`): `<label>`'s
  `for` equals the `<input>`'s `id`; `required=True` yields `required` +
  `aria-required="true"` + a `.al-field__req` marker.
- Regex guard over the swept template list: no `focus:outline-none` on an
  `<input>`/`<select>`/`<textarea>` line; the named **primary** action buttons
  (attendance "Check in", `_media_stage` quiz Start/Submit, auth submits) carry
  neither `shadow-lg shadow-sky/` nor `bg-green/1` / `bg-amber/1` fills
  (danger buttons are exempt — they legitimately use the `-danger` fill).
- `test_design_system_doc.py`: §5 has `.al-btn*` rows; §11 lists the button
  literal-fill exception.

`tailwind_build_verify.py`: `CDN_ALLOWLIST` is empty; existing checks pass.

`i18n_rtl_sweep.py`: add `('/login/', 'student')` and `('/register/', 'student')`
to `PAGES` (standalone-template precedent — Slice 1.5 added `/` the same way).

## 10. Regression gates (audit §10 — unchanged)

- `venv/Scripts/python.exe a11y_cwv_sweep.py` — `button-name`, `color-contrast`,
  `target-size`, `label` → 0 nodes, no new violations anywhere.
- `venv/Scripts/python.exe i18n_rtl_sweep.py` — 243/243 + the 2 new auth rows
  green; zero horizontal overflow 320–1920 px.
- `venv/Scripts/python.exe i18n_coverage_verify.py` — 125/125.
- `python tailwind_build_verify.py` — 5/5 after `npm run build:css` + `?v=` bump.
- `venv/Scripts/python.exe -m pytest` — full suite; 646 baseline, the 4 known
  pre-existing failures (`test_content_variants`,
  `test_library::test_pagination`, 2× `test_labs_versions`) may remain, nothing
  new.
- Light / Dark / High Contrast screenshots on every touched surface — no
  regression; a dedicated pass on `/login/` + `/register/`.

## 11. Task breakdown (for the plan)

1. **Button primitive** — `.al-btn*` in `base.html`; `DESIGN_SYSTEM.md` §5 rows
   + §11 exception; `tests/test_ui_primitives.py` button assertions. (standard)
2. **Form primitive** — `.al-field*` in `base.html`; tokenise `.field-invalid` /
   `.form-error-text`; `partials/form_field.html`; `DESIGN_SYSTEM.md` §5 input
   rows; test_ui_primitives form assertions. (standard)
3. **`auth_base.html` migration + auth forms** — CDN → built CSS + five-theme
   token block; adopt `.al-btn` / `.al-field` in `login` / `register`;
   `profile` primitive adoption + its 2 bare labels;
   `tailwind_build_verify.py` `CDN_ALLOWLIST`; `sw.js`. (most capable — risk)
4. **Button sweep A** — `attendance`, `lessons/_media_stage`,
   `dashboard/index.html`. (cheap–standard)
5. **Button sweep B** — `livestream/host`, `presentations/index` + `editor`,
   `teach/grading`, `index.html` nav swap, `chat/index.html` shadow line.
   (standard)
6. **Form sweep** — the 10 in-app form templates in §8. (standard; may split
   6a/6b if the diff is large)
7. **Build + gates + docs** — `npm run build:css`, `?v=` bump, commit
   `tailwind.css`, add the 2 `i18n_rtl_sweep` rows, run every §10 gate, finalize
   `DESIGN_SYSTEM.md`. (controller-run)

## 12. Rollback

Each task is one commit or a small contiguous group. The primitives (tasks 1–2)
are additive — reverting later tasks leaves unused CSS, harmless. Task 3 is the
only one that changes a page's load path; it reverts cleanly to the CDN
`<script>` + `CDN_ALLOWLIST` entry. No `apps/` code, no migrations, no data.
