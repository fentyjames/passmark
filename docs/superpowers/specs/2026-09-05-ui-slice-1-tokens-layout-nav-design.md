# UI modernization — Slice 1: tokens + global layout / nav

**Date:** 2026-09-05 · **Status:** design · **Predecessor:** `docs/ui_consistency_audit_2026-09-05.md` (Slice 0)

Slice 1 of the "Accessible Educational Fluent UI" pass. It builds the shared
foundation every later slice depends on: the missing design tokens, the
token-backed Tailwind utilities that replace the drift patterns, one reusable
page-header partial, nav active-state hygiene, and a restrained
admin/workspace visual cue. It does **not** migrate the 57 templates — that
rides with each downstream slice.

Preserves the existing Fluent-inspired language exactly: no new colours, no new
accent, borders over shadows, 8px grid, 4–6px radii, light-first + Dark + High
Contrast (+ `children` / `elderly`) on one token set. Token names stay `--t-*`
(per the engagement decision); the brief's `--color-*` vocabulary is documented
as a mapping, not migrated.

## 1. Goals / non-goals

**Goals**
- Add the semantic tokens the audit found missing, in all five theme blocks.
- Ship token-backed Tailwind utilities so page slices have a correct
  replacement for `bg-green/10` (→ `bg-success-subtle`) and `rounded-2xl`
  (→ `rounded-card`).
- One `partials/page_header.html` establishing the
  title → description → primary-action → status hierarchy; adopt on 3 reference
  pages.
- Canonicalise the sidebar active class, add `aria-current="page"`, and close
  the still-open collapsed-rail accessible-name gap (a11y audit P0-2).
- A `data-workspace` cue that makes `teach/*` and `admin_tools/*` read as
  "not a learner surface" — sidebar tint + section label only.
- Rewrite the affected `DESIGN_SYSTEM.md` sections.
- Fix the two `py-4` page roots and the nine `<h1>` size outliers.

**Non-goals**
- No template-wide colour/radius migration (slices 2–8).
- No change to the token *values* already shipped (light `--t-muted` /
  `--t-success` / `--t-warning` stay as a11y-slice-3c-ii set them).
- No new nav destinations, no sidebar markup rewrite, no `{% nav_link %}` tag
  (noted as possible future work).
- No JS framework, no build-pipeline change beyond the existing
  `npm run build:css`.

## 2. New tokens (`templates/base.html` `<style>` layer)

Added to each of `:root, [data-theme="light"]`, `[data-theme="dark"]`,
`[data-theme="contrast"]`, `[data-theme="children"]`, `[data-theme="elderly"]`.

### 2.1 Status chip backgrounds
The pale fills that pair with the existing `--t-success` / `--t-warning` /
`--t-error` foregrounds. Every value verified ≥ 4.5:1 for its own foreground
token in that theme.

| Token | light | dark | contrast |
|---|---|---|---|
| `--t-success-bg` | `#e6f2ec` | `#12241c` | `#000000` |
| `--t-warning-bg` | `#f7ede3` | `#241a10` | `#000000` |
| `--t-error-bg`   | `#fbeaea` | `#241414` | `#000000` |

`children` / `elderly`: same hues as light, lightened one step to sit on their
`--t-surface`. Contrast theme keeps `#000000` fill + relies on the `--t-border`
+ foreground for the shape (matches how contrast already zeroes elevation).

### 2.2 Scrim
Replaces `rgba(16,24,40,0.4)` (dialogs), `rgba(15,23,42,.55)` (media / pdf
viewers), `bg-black/40` (base overlay), `rgba(0,0,0,.4)` (presentations modal).

| Token | light | dark | contrast |
|---|---|---|---|
| `--t-scrim` | `rgba(16,24,40,0.40)` | `rgba(0,0,0,0.55)` | `rgba(0,0,0,0.70)` |

### 2.3 On-gradient text
For text on `.grad-primary` / `.grad-slate` / `--t-ribbon` bands (dashboard
resume banner uses `rgba(255,255,255,0.75)` literal today).

| Token | all themes |
|---|---|
| `--t-on-grad` | `#ffffff` |
| `--t-on-grad-muted` | `rgba(255,255,255,0.78)` |

Contrast theme: both `#ffffff` (the ribbon is solid black there).

### 2.4 Radius scale
Single source for the shape rule (`DESIGN_SYSTEM.md` §2.5). Theme-independent —
declared once on `:root`.

| Token | value | use |
|---|---|---|
| `--r-control` | `4px` | buttons, inputs, selects, chips, tabs |
| `--r-card` | `6px` | cards, dialogs, menus, sheets, popovers |
| `--r-pop` | `6px` | alias of `--r-card` for transient layers (deferred — not implemented in Slice 1) |

The existing `[data-theme="children"]` radius bumps (`.rounded-lg` → 8px etc.)
are left untouched — they already override by theme and are out of scope.

### 2.5 Workspace sidebar background
One more per-theme token, used only by §6. The current `--t-sidebar-bg` nudged
one step cooler/greyer — still a neutral, no hue shift.

| Token | light | dark | contrast |
|---|---|---|---|
| `--t-sidebar-bg-workspace` | `#eef1f6` | `#0d1420` | `#000000` |

`children` / `elderly`: their `--t-sidebar-bg` greyed one step, same method.

## 3. Tailwind utilities

`tailwind.config.js` `theme.extend`:

```js
colors: {
  // existing …
  'success-subtle': 'var(--t-success-bg)',
  'warning-subtle': 'var(--t-warning-bg)',
  'error-subtle':   'var(--t-error-bg)',
  'scrim':          'var(--t-scrim)',
  'on-grad':        'var(--t-on-grad)',
  'on-grad-muted':  'var(--t-on-grad-muted)',
},
borderRadius: {
  control: 'var(--r-control)',
  card:    'var(--r-card)',
},
```

`text-success` / `text-warning` / `text-error` already resolve via the existing
`success` / `warning` / `error` colour keys — no change; documented as the
canonical status-text utilities.

`safelist` additions: `bg-success-subtle`, `bg-warning-subtle`,
`bg-error-subtle`, `bg-scrim`, `text-on-grad`, `text-on-grad-muted`,
`rounded-control`, `rounded-card` (they first appear in `page_header.html` +
the 3 reference pages, so the content globs cover them, but safelist is
belt-and-suspenders per the slice-2 precedent).

Build: `npm run build:css` → bump `?v=` on the `base.html` `<link>` →
commit `static/css/tailwind.css`. `tailwind_build_verify.py` gate (incl. the
critical-CSS staleness check 5/5 — the inlined subset does **not** need these
classes since they are not shared-chrome-critical; confirm the verify still
passes).

## 4. `templates/partials/page_header.html`

### 4.1 Contract

`page_header.html` is **`{% include %}`-only** with two context vars:

```django
{% trans "Analytics" as t_title %}
{% trans "Per-course engagement and completion." as t_desc %}
{% include "partials/page_header.html" with title=t_title description=t_desc %}
```

Pass a `{% trans … as %}` variable, not `_()` — `al_makemessages` does not extract `_()` inside a template tag.

- `title` — **required**, plain string (caller passes a `{% trans "…" as t_x %}` variable).
- `description` — optional, one line; rendered in `--t-muted` at body size.

**No action / status slot.** Django `{% include %}` cannot host caller
`{% block %}`s, and threading raw `|safe` HTML through context vars is worse
than the problem. A page that needs a primary action or a status row **composes
the header inline** using the `.al-page-head*` classes the partial also
defines (§4.2) — `<header class="al-page-head"><div class="al-page-head__row">
<div class="al-page-head__lead">…</div><a class="al-btn al-btn-primary">…</a>
</div></header>`. The partial covers the common title-only / title+description
case (most pages); the class contract covers the rest. This keeps the partial
dependency-free. A slotted `{% page_header %}` inclusion tag can replace it in a
later slice if inline composition proves to be friction.

### 4.2 Markup
```html
<header class="al-page-head">
  <div class="al-page-head__row">
    <div class="al-page-head__lead">
      <h1 class="al-page-head__title">{{ title }}</h1>
      {% if description %}<p class="al-page-head__desc">{{ description }}</p>{% endif %}
    </div>
    {# inline composition point for a single primary action #}
  </div>
</header>
```
Classes (added to the `base.html` `<style>` layer):
- `.al-page-head` — `margin-bottom: 24px` (8px grid).
- `.al-page-head__row` — flex, `align-items: flex-start`, `gap: 16px`,
  `justify-content: space-between`; wraps below 480px.
- `.al-page-head__title` — `font-family: var(--font-display); font-weight: 700;
  font-size: 1.5rem` (== `text-2xl`); `line-height: 1.25`.
- `.al-page-head__desc` — `color: var(--t-muted); font-size: 0.95rem;
  margin-top: 2px; max-width: 60ch`.
- `.al-page-head__lead` — `min-width: 0` (truncation safety).

### 4.3 a11y
Exactly one `<h1>` per page (the partial is the page's h1; callers must not
emit their own). Description is a plain `<p>`, not `aria-describedby`-wired
(it's contextual, not a control hint). No landmark — `<header>` inside `<main>`
is a generic header, not a banner.

### 4.4 Reference adoption (this slice)
`courses/analytics.html`, `notifications/index.html`, `certificates/index.html`
— chosen because all three are already reference-quality (§7 of the audit) and
span learner + records surfaces. Each: replace the hand-rolled title block with
the partial; keep their existing action buttons composed inline against the new
classes. Screenshot before/after.

## 5. Nav active-state + collapsed-rail a11y

### 5.1 Canonical class
`nav-active` is the canonical active class; `active` stays a documented alias
(`base.html:1032-1033` already styles both identically — no CSS change).
`DESIGN_SYSTEM.md` §4 updated to say new pages use `nav-active`.

### 5.2 `aria-current`
A 4-line progressive-enhancement snippet in the existing `base.html` inline
script block, run on `DOMContentLoaded`:
```js
document.querySelectorAll('#al-sidebar .al-nav-link.nav-active, #al-sidebar .al-nav-link.active')
  .forEach(function (a) { a.setAttribute('aria-current', 'page'); });
```
Active *styling* stays fully server-rendered (the class); only the ARIA
attribute is JS-applied. Acceptable under the progressive-enhancement mandate —
a screen reader without JS still gets the link text + landmark; the visual
active state is unaffected. (A future slice may replace `{% block nav_* %}`
with a `{% nav_link %}` inclusion tag that emits `aria-current` server-side.)

### 5.3 Collapsed-rail accessible name (a11y audit P0-2)
`base.html:1044-1046` currently hides `.al-nav-text` in the collapsed rail with
`visibility: hidden; width: 0` — which removes it from the accessibility tree,
leaving each rail link icon-only with no name. Change the collapsed rule to an
`sr-only`-style clip that keeps the text in the a11y tree:
```css
.sidebar-collapsed .al-nav-text,
.sidebar-collapsed .al-nav-header,
.sidebar-collapsed .al-section-label {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); clip-path: inset(50%); white-space: nowrap;
}
```
`.al-section-label` in the collapsed rail becomes an invisible-but-readable
group label — acceptable (it was decorative-only before). Verify the rail
visual is unchanged (icons still centered — `.sidebar-collapsed .al-nav-link
{ justify-content: center }` already handles layout independently of the text
node now being absolutely positioned).

## 6. `data-workspace` admin/workspace cue

### 6.1 Signal
New `apps/core/context_processors.py::workspace(request)` returning
`{'workspace': 'teach'|'admin'|'', 'workspace_label': …}` from
`request.resolver_match` (URL namespace / app_name — `teach` → "Teaching
workspace", `admin_tools` → "Administration"). Registered in
`config/settings/base.py` `TEMPLATES` context processors. Templates whose
namespace is ambiguous may override with `{% block workspace %}teach{% endblock %}`
(base.html reads the block if set, else the context var).

`base.html`: `<html … data-workspace="{{ workspace }}">`.

### 6.2 Treatment (sidebar tint + label only — no topbar change, no colour)
- `[data-workspace] #al-sidebar { background: var(--t-sidebar-bg-workspace); }`
  where `--t-sidebar-bg-workspace` is a new per-theme token = the current
  `--t-sidebar-bg` nudged one step cooler/greyer (light:
  `#f5f8ff` → `#eef1f6`; dark: `#0f1722` → `#0d1420`; contrast: unchanged
  `#000`). Still a neutral — no hue shift toward "government".
- A section label pinned at the top of the sidebar nav, above the org
  switcher: `{% if workspace %}<p class="al-workspace-label">{{ workspace_label }}</p>{% endif %}`
  styled like `.al-section-label` (0.68rem, 700, uppercase, `--t-muted`) with a
  `border-bottom: 1px solid var(--t-border)` and 12px bottom padding.
- Hidden in the collapsed rail (joins the `sr-only` clip set in §5.3) and in
  Course Mode (chrome is already stripped there).

### 6.3 Why this and not a topbar strip
The brief warns against the "corporate government dashboard" feel; a persistent
full-width bar reads as exactly that and costs 32px on every admin page. The
sidebar cue is always in view, costs nothing, and stays inside the existing
Fluent-flat surface language.

## 7. `DESIGN_SYSTEM.md` changes

- **§2.1** — add the three `--t-*-bg` status tokens to the light table + a note
  they remap per theme.
- **§2.5** — replace the prose radius rule with the `--r-control` / `--r-card`
  token names; add `--t-scrim` to the elevation/scrim paragraph.
- **new §2.7 "Token vocabulary map"** — table mapping the brief's `--color-bg`,
  `--color-surface`, `--color-primary`, … to the shipped `--t-*` names, stating
  `--t-*` is canonical and `--color-*` is not defined.
- **§4** — `nav-active` is canonical; active link carries `aria-current="page"`.
- **§5** — new "Page header" row (the `page_header.html` contract + `.al-page-head`
  classes); "Button" / "Card" rows reference `--r-control` / `--r-card`;
  note h1 is `font-display font-bold text-2xl` app-wide.
- **new §14 "Workspace surfaces"** — `data-workspace`, the context processor,
  the sidebar tint + label, the `{% block workspace %}` override.
- **§13 "Known gap"** — unchanged (auth_base.html CDN is Slice 2's problem).

## 8. Scope fixes (mechanical, in this slice)

- `templates/dashboard/index.html:7` and `templates/dashboard/audit.html:6`:
  `al-page py-4` → `al-page py-6`.
- `<h1>` size outliers → `text-2xl` (`font-display font-bold text-2xl`):
  the 6 `text-3xl` (`teach/index`, `teach/students`, `teach/courses`,
  `teach/builder`, `teach/grading`, + 1 other — grep confirms at plan time)
  and the 3 `text-xl` (`ai_tutor/chat` header stays `text-sm` by design — it is
  a docked-panel title, not a page h1; exclude it and note the exception).
  Re-grep in the plan to pin the exact file list.

## 9. Verification

| Gate | Expectation |
|---|---|
| `venv/Scripts/python.exe a11y_cwv_sweep.py` | `link-name` on `/labs/`, `/labs/vscode/`, `/studio/` (collapsed-rail surfaces) → **0 nodes** (was 129); no new violations anywhere; `color-contrast` still 0 — verify the new `--t-*-bg` fills against their fg tokens in light/dark/contrast. |
| `venv/Scripts/python.exe i18n_rtl_sweep.py` | 234/234 (or seeded subset); zero horizontal overflow 320–1920px; the new sidebar label + page-header wrap cleanly in RTL. |
| `venv/Scripts/python.exe i18n_coverage_verify.py` | no `fr` canary phrases; `ar` dir/overflow clean. |
| `python tailwind_build_verify.py` | 4/4 + critical-CSS 5/5; committed `tailwind.css` current; `?v=` bumped. |
| `venv/Scripts/python.exe -m pytest` | full suite green (baseline 522/0, known `test_content_variants` flake). |
| Screenshots (light / dark / contrast) | 3 reference-header pages + one `teach/*` page (workspace cue) + the collapsed sidebar rail — no unintended visual change; the workspace tint is perceptible but not loud. |

## 10. Risks

- **Token added to only 4 of 5 theme blocks** → a theme silently falls back to
  the inherited/`:root` value. Mitigation: the plan's token task edits all five
  blocks in one hunk and greps `grep -c 't-success-bg' base.html` == 5 (+1 for
  the `:root` radius block = the count is exact per token).
- **`aria-current` PE script races the sidebar drawer** on mobile (the drawer is
  the same `#al-sidebar` node) — fine, it runs once on load and the node
  persists.
- **Context processor on every request** — trivial cost (`resolver_match` is
  already computed); guard against `resolver_match is None` (404 pages).
- **`page_header.html` include-only (no action slot)** means the 3 reference
  pages compose their action button inline — slightly more markup than a full
  slotted component, but avoids the Django include/block limitation and keeps
  the partial dependency-free. A slotted `{% %}` tag can come later if adoption
  friction shows up.
- **Critical-CSS staleness guard** may flag if any new utility lands in the
  shared chrome — none should (page-header + status fills are page content), but
  the plan re-runs `tailwind_build_verify.py` after the build to confirm 5/5.

## 11. Out of scope → which slice

- `bg-sky/10` / `border-border/40` opacity-utility sweep → each page slice.
- `rounded-2xl` → `rounded-card` sweep → each page slice.
- Emoji-icon replacement → Slice 2b.
- `auth_base.html` CDN fold-in → Slice 2.
- i18n leaks (`audit.html` `{% load i18n %}`, unused islands) → Slice 1.5.
- Duplicated AI-assistant partial → Slice 8.
