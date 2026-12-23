# PassMark Online — Enterprise Design System

**Version 3.0 · December 2026 · Design language: Fluent UI principles (flat, neutral, single accent)**

> 2026-12-13 update: aligned with the PassMark Online 7-app architecture (`apps.core`, `apps.accounts`, `apps.exambank`, `apps.quizzes`, `apps.billing`, `apps.notifications`, `apps.analytics`); see `THEME.md` for a quick token and theme summary.

This document is the normative reference for the platform UI. It replaces the previous
"Global UI/UX Blueprint" styling layer. The goal: a clean, professional, production-grade
interface suitable for government, enterprise, and institutional deployment — WCAG 2.2 AA,
8px spacing grid, light-first theming, zero decorative noise.

---

## 1. Design principles

1. **Function before decoration.** No glows, animated backgrounds, emoji icons, or
   "AI-styled" ornamentation. Every visual element must carry information. Gradients are
   allowed only through the sanctioned tokens in §10 (deep blue→navy / dark slate), in
   approved locations (auth hero, dashboard call-to-action banners).
2. **One accent color.** Blue (`#1d4ed8`) marks interactive/primary elements only.
   Green/amber/red are reserved for semantic status (success/warning/error).
3. **Borders over shadows.** Surfaces are separated by 1px borders. Resting cards are
   effectively flat (elev-1); stronger shadows are reserved for hover lift (`.card-hover`)
   and transient layers (menus, dialogs, toasts) per the §10 elevation ladder.
4. **8px grid.** All structural dimensions are multiples of 8 (topbar 56px, sidebar 240px,
   collapsed 64px, context panel 320px, section padding 24/40/80px).
5. **Light first.** Light is the default theme; Dark and High Contrast are equal-class
   alternatives. All three are driven by the same CSS custom-property tokens.
6. **Motion is opt-in and minimal.** Only 150–200ms color/opacity/position transitions.
   System `prefers-reduced-motion` and a manual toggle disable all animation.

---

## 2. Design tokens

### 2.1 Color — Light (default)

| Token | Value | Use |
|---|---|---|
| `--t-bg` | `#f3f4f6` | App canvas |
| `--t-surface` | `#ffffff` | Cards, panels, topbar, sidebar |
| `--t-surf2` | `#f9fafb` | Nested/hover surfaces, input wells |
| `--t-border` | `#e5e7eb` | Default 1px separators |
| `--t-border2` | `#d1d5db` | Emphasized borders, input borders |
| `--t-text` | `#111827` | Primary text (16.8:1 on surface) |
| `--t-muted` | `#63697a` | Secondary text (4.98:1 on `--t-bg`, 5.4:1 on surface) |
| `--t-muted2` | `#4b5563` | Tertiary/labels (7.5:1) |
| `--t-primary` | `#1d4ed8` | Interactive accent (6.3:1 on white) |
| `--t-primary-h` | `#1e40af` | Hover state |
| success / `green` | `#0f7038` | Positive status (~5.4:1 on the pale-green chip fill) |
| warning / `amber` | `#9a4708` | Caution status (~5.5:1 on the pale-amber chip fill) |
| error | `#b91c1c` | Destructive/error status |
| `--t-success-bg` | `#e6f2ec` | Pale success chip fill (~5.4:1 vs `--t-success`) |
| `--t-warning-bg` | `#f7ede3` | Pale warning chip fill (~5.5:1 vs `--t-warning`) |
| `--t-error-bg` | `#fbeaea` | Pale error chip fill (~5.6:1 vs `--t-error`) |

The `-bg` fills remap per theme in `base.html` (dark: dark-tinted; contrast: solid black + border).

> **a11y slice 3c-ii (2026-09-02):** `--t-muted` was `#6b7280`, `green`/`success`
> `#15803d`, `amber`/`warning` `#b45309`. Each was ~4.0–4.4:1 against the surface
> it's actually used on (app canvas / pale status-chip tints) — under WCAG AA for
> normal text. Darkened to clear AA with margin. Light-theme only; dark / contrast
> / children / elderly remap these tokens via `base.html` and are unaffected. The
> matching Tailwind utility colours (`text-muted`, `text-green`, `text-amber`) live
> in `tailwind.config.js` and changed too — hence a `build:css` rebuild.

### 2.2 Color — Dark

`--t-bg #14181d · surface #1b2026 · surf2 #21272e · border #2c343c · border2 #3a444e ·
text #e5e7eb · muted #8b949e · muted2 #b0b8c0 · primary #3b6fe0`.
Accent text remaps in dark: links/accents `#7da6f5`, success `#34d399`, warning `#fbbf24`, error `#f87171`.

### 2.3 Color — High Contrast (WCAG 2.2 AA assistive mode)

Pure black surfaces, white text, `#9ca3af` borders, `#93c5fd` links, and a 3px `#facc15`
focus outline on every focusable element.

### 2.4 Typography

| Role | Stack | Weights |
|---|---|---|
| Display + body | `"Source Sans 3", "Segoe UI", system-ui, sans-serif` | 400 / 600 / 700 |
| Code/IDs | `Consolas, "Cascadia Mono", ui-monospace, monospace` | 400 |

Single webfont family (3 weights) for performance. Base size 16px, line-height 1.6.
User text scaling: an 8-step, px-based `--al-font-size` CSS custom property
(12 / 14 / 16 / 18 / 20 / 22 / 24 / 28px, admin-bounded via `SystemConfig`
`accessibility.min_font_size`/`max_font_size`), set on `<html>` and consumed by
`html { font-size: var(--al-font-size, 16px); }`. Controlled from `/settings/`
via `appShell().setFontSize(px)` / `.stepFontSize(dir)` / `.resetFontSize()`,
persisted server-side per-user via `UserPreference.font_size` (`PATCH
/api/v1/users/preferences/`). This replaces an earlier 4-step `data-fontsize` attribute mechanism, which
was never wired to any UI and has been removed.

### 2.5 Shape & elevation

- Radius: tokens `--r-control` (`4px` — buttons, inputs, selects, chips, tabs) and
  `--r-card` (`6px` — cards, dialogs, menus, sheets). Tailwind: `rounded-control` /
  `rounded-card`. (Legacy `rounded-xl/2xl/3xl` are normalized to these.)
- Elevation ladder (tokens `--elev-1 … --elev-4`, utilities `.elev-1 … .elev-4`):
  **0** page background · **1** resting cards (effectively flat) · **2** dropdowns/menus/toasts
  (`--t-shadow-pop` aliases elev-2) · **3** modals + command palette · **4** critical alerts.
  Hover lift uses `--elev-1-h`. High Contrast theme zeroes all elevation.
- Backdrop blur is disabled for legacy utility classes; limited glass is sanctioned only
  via the §10 glass treatment (command palette, transient menus).
- Scrims should use the `--t-scrim` token (dialog/sheet/overlay); raw `rgba()`
  scrims (≈20 sites) migrate with slices 2–8.

### 2.6 Spacing scale

`4 / 8 / 12 / 16 / 24 / 32 / 40 / 56 / 80` px. Structural variables:
`--navbar-h: 56px`, `--sidebar-w: 240px`, `--sidebar-collapsed-w: 64px`, `--context-w: 320px`.

### 2.7 Token vocabulary map

| Brief's name | This system | Notes |
|---|---|---|
| `--color-bg` | `--t-bg` | |
| `--color-surface` | `--t-surface` | |
| `--color-surface-subtle` | `--t-surf2` | |
| `--color-border` | `--t-border` / `--t-border2` | two steps |
| `--color-text` | `--t-text` | |
| `--color-text-muted` | `--t-muted` / `--t-muted2` | two steps |
| `--color-primary` | `--t-primary` | |
| `--color-primary-hover` | `--t-primary-h` | |
| `--color-success` / `-warning` / `-danger` | `--t-success` / `--t-warning` / `--t-error` (+ `-bg` fills) | |
| `--focus-ring` | global `:focus-visible` 2px `--t-primary` (§6) | not a property |

`--t-*` is canonical. `--color-*` names are not defined in the codebase; this table is
for cross-referencing the modernization brief only.

---

## 3. Layout hierarchy

```
<html data-theme data-motion data-width data-readability
      data-reading-assist data-senior style="--al-font-size">   ← appShell() Alpine state
└── body
    ├── .skip-link                                    ← WCAG skip to content
    ├── nav (topbar, 56px, fixed)
    │   ├── sidebar toggle · logo
    │   ├── global search trigger (Ctrl+K)
    │   ├── connection pill (Online / Offline / Syncing)
    │   ├── display settings (theme menu)
    │   ├── context-panel toggle · notifications · account menu
    ├── aside#al-sidebar (240px sticky grid column; 64px collapsed; drawer < 1024px)
    │   ├── organization switcher
    │   ├── search trigger
    │   ├── nav groups: OVERVIEW / LEARNING / COLLABORATION / RECORDS / SETTINGS
    │   └── current-user block
    ├── div#al-main (flexible 1fr grid column — always fills remaining width)
    │   ├── {% block content %}                        ← page root MUST be .al-page
    │   └── footer
    ├── aside#al-context (320px, right; push ≥1280px, overlay below)
    │   └── tabs: Alerts · Assistant · Notes · Progress
    ├── nav#al-bottomnav (mobile < 1024px; 5 uniform items, no FAB)
    ├── command palette dialog (Ctrl+K)
    ├── focus-mode exit button (Ctrl+Shift+F / Esc)
    └── status toast (aria-live)
```

**App-shell grid.** `body` is a CSS Grid: `grid-template-columns: var(--rail-col)
minmax(0, 1fr) var(--ctx-col)`. The state classes Alpine toggles on `<html>`
(`sidebar-collapsed`, `context-open`, `focus-mode`) only change those two column
variables; the grid recalculates every track itself with a single
`transition: grid-template-columns 0.2s ease`. Never position content with
margin/width math against the sidebar.

**Page container.** Every page's root element under `{% block content %}` is
`<div class="al-page pt-2.5 sm:pt-3 pb-8">` — fluid width (100% of the content track,
no `max-w-*` cap) with viewport-scaled gutters `clamp(16px, 2.5vw, 48px)`.
Full-height workspaces (AI tutor, lesson player) may use their own
flex/grid root instead, but it must be `width: 100%` with `min-width: 0`
on the flexible pane. Wrap wide tables in `overflow-x-auto`; images,
video, canvas and iframes are globally capped at `max-width: 100%`.

Responsive behavior:
- **≥1280px** — three-pane: sidebar + content + optional context panel (content reflows).
- **1024–1279px** — sidebar + content; context panel overlays.
- **<1024px** — single pane; sidebar becomes a full-width drawer (rail column = 0, drawer
  always shows labels — see §11); bottom navigation appears.
- **<640px (phones)** — the topbar sheds the two controls that are redundant on a phone:
  the connection pill (state is mirrored in the sidebar sync footer) and the context-panel
  toggle (the FAB's Help opens the same panel). Theme + language stay in the bar.
- **<360px** — the decorative logo is also dropped so every functional control stays
  on-screen (home is still reachable via the drawer + bottom nav).

The full responsive/mobile system (breakpoints, touch targets, table→cards, off-canvas
safety net, Course Mode) is specified in **§11**.

---

## 4. Navigation architecture

Sidebar/topbar hybrid. Modules grouped by job-to-be-done:

| Group | Entries | Backend module |
|---|---|---|
| Overview | Dashboard, Notifications | `dashboard`, `notifications` |
| Learning | Courses, Library, Tutoring, Code Labs | `courses`/`lessons`, `library`, `ai_tutor`, `jupyter` |
| Collaboration | Chat, Meetings, Live Sessions, Polls | `chat`, `conference`, `livestream`, `polls` |
| Records | Attendance, Calendar, Certificates | `attendance`, `schedule`, `certificates` |
| Settings | Profile, Administration | `accounts`, Django admin |

Redundancy removed: the floating "quick dock" (third navigation surface) and the
draggable/floating sidebar mode were deleted. Every destination now has exactly one
sidebar entry, plus keyboard access through the command palette.

Secondary navigation: command palette (pages, actions, live course search), mobile
bottom nav (Home / Courses / Tutoring / Library / Menu).

New pages set the active sidebar item with the `nav-active` class (`active` is a legacy
alias). The active link also carries `aria-current="page"` (applied on load from the class).

### 4.1 Canonical Back Navigation

For subpages, detail views, settings panels, marksheets, and simulators returning to parent lists:
- **Class signature**: `al-touch text-xs text-muted2 hover:text-sky font-mono flex items-center gap-1 transition-colors`
- **RTL-safe chevron icon**: `<svg class="al-mirror w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2.5"><path stroke-linecap="round" stroke-linejoin="round" d="M15 19l-7-7 7-7"/></svg>` (uses `.al-mirror` for automatic chevron flipping in bidirectional/RTL locales)
- **Touch target guard**: `.al-touch` enforces minimum accessible 44px tap zone on mobile viewports.
- **Microcopy**: Short uppercase or sentence-case label (e.g., `{% trans "Back to Courses" %}`, `{% trans "Back to Institution Dashboard" %}`).

---

## 5. Component inventory

| Component | Spec |
|---|---|
| **Page header** | `partials/page_header.html` (`title` + optional `description`, each passed as a `{% trans "…" as t_x %}` variable — **not** `_()`, which `al_makemessages` cannot extract inside a template tag) → one `<h1>` `font-display font-bold text-2xl`; pages with a header action compose inline with `.al-page-head*`. Order: title → description → primary action → status. |
| **Button, primary** | `.al-btn .al-btn-primary` — `var(--t-primary)` fill, the same fill as a selected `.al-seg` segment / an "on" `.al-switch`, so buttons and toggles match on every theme (light = `#1d4ed8`). White text (>=4.6:1 on every theme's primary); High Contrast takes black text on its light `#93c5fd`. Hover = `filter: brightness(.9)` (dark's `--t-primary-h` is lighter and would fail AA). `--r-control` radius, 600 weight; no shadow, no transform |
| **Button, secondary** | `.al-btn .al-btn-secondary` — surface bg, `--t-border2` border, hover darkens border |
| **Button, ghost** | `.al-btn .al-btn-ghost` — transparent, `--t-muted2` text, hover `--t-surf2` fill |
| **Button, danger** | `.al-btn .al-btn-danger` — literal `#b91c1c` fill (see §10), white text; destructive actions only |
| **Button sizes** | Default `min-height: 40px` (= `.al-field__control` and `.al-seg--md`); `.al-btn-sm` 32px (= `.al-seg--text`, dense toolbars); `.al-btn-block` (full-width form submit). `mobile.css` lifts both to 44px on touch; the Children theme to 44/36px. `<a>` styled as a button also takes `.al-btn`. No partial — compose classes directly. Never hand-roll `px-* py-* rounded-* bg-sky text-white` buttons. |
| **Switch** | `.al-switch` (`<button role="switch" aria-checked>` + `.al-switch__track`) — on/off settings. 44px hit area, on-fill `var(--t-primary)`. Native checkboxes/radios/ranges get `accent-color: var(--t-primary)`. |
| **Sidebar submenu** | `.al-nav-group` > `button.al-nav-link.al-nav-group__toggle[aria-expanded]` + `.al-nav-group__panel` of `.al-nav-link`s. Rendered `is-open has-active` server-side (from `request.path`) when a child page is current; each child keeps its own `.al-role-gated` gate. Collapsed desktop rail hides the header and shows the child icons. |
| **Input / select / textarea** | `.al-field` wrapper + `.al-field__label` (above, `for`↔`id`) + `.al-field__control` (surface bg, `--t-border2` 1px, `--r-control` radius) + optional `.al-field__hint` / `.al-field__error`. Plain inputs: `{% include "partials/form_field.html" %}`. Selects / file / password-toggle compose the classes manually. Never `focus:outline-none` on a control — the global `:focus-visible` + `input:focus` emphasis own focus. |
| **Filter panel** | `form.al-filters` (CSS in `base.html`) on list pages (sessions, users, registrations, finance dashboard, SMS). Bordered surface panel; `.al-field`s (compact: 13px label, 7px control padding) in an auto-fit grid; one `.al-filters__actions` row last: optional checkbox `.al-filters__check` on the start side, `.al-filters__buttons` on the end side = **Clear** (`.al-btn-secondary`, `:disabled` while nothing is set) then **Apply** (`.al-btn-primary`, `:disabled` while loading). `.al-filters--inline` (2–3 fields: registrations, SMS) keeps the buttons on the fields' row. Date pairs take `.al-filters__half` so From/To share a row on phones (≤640px: other fields full width, buttons split the width). Only filters people actually use — no free-text code fields (country, currency). Keep a panel to one row on desktop: merge filters that describe the same thing into one `<select>` with `<optgroup>`s (users: account status + sign-in activity share **Status**; `act:*` values set the second API param) instead of adding a field. A page with many short controls may add a page-scoped modifier that lets fields shrink (`flex: 1 1 0` + `min-width`) from 1280px only, keeping 44px targets below (exam bank review: `.xb-filter-row`). |
| **Card** | Surface bg, `border` 1px, `--r-card` radius, 24px padding; flat |
| **Table** | Header row `surf2`, 1px row separators, sortable headers, paginated (DRF page_size) |
| **Row actions** | `.al-acts` > `.al-act` icon buttons with `data-tip` + `aria-label`: view, edit and delete visible, the rest in the three-dot `.al-acts__menu`. 34px, 44px on touch. See `docs/responsive_tables.md` §3 |
| **Menu / dropdown** | Surface, `border`, `--r-card` radius, `--t-shadow-pop` |
| **Dialog / modal** | Centered, surface, `border`, scrim `var(--t-scrim)` (no blur) |
| **Alert / confirm dialog** | `window.AlDialog` (`static/js/al-dialog.js` + `static/css/al-dialog.css`): `AlDialog.confirm({icon, title, text, details, confirmText, cancelText, danger})` → `Promise<{isConfirmed}>`; `.success/.error/.warning/.info(title, text)`. Animated stroke-drawn icons (`success`, `error`, `warning`, `info`, `question`, `shield`) in `--t-success/--t-error/--t-warning/--t-primary`; pop-in panel; buttons are `.al-btn`. Text only. Reduced motion: fades only, icons drawn. `role=alertdialog` for warning/error/danger, focus trapped, rest of page `inert`, Esc/backdrop dismiss. `danger: true` → danger button, Cancel focused, safe choice on top on phones. Use instead of `window.confirm()`/`alert()`. |
| **Upload progress tray** | `window.AlUpload` (`static/js/al-upload.js` + `static/css/al-upload.css`). Automatic: `Auth.apiFetch` sends any `FormData` that holds a file through it, so pages add nothing. One row per upload at the bottom corner beside `#al-float` (above the phone bottom bar): a file-type icon, the name, "1.1 MB of 3.0 MB · 37% · 401 KB/s · 5 s left", and a `--t-primary` bar with a moving sheen. The row then shows an indeterminate sweep while the server processes the file, a stroke-drawn `--t-success` tick when done (the row leaves after ~2.6 s), or a `--t-error` bar with a shake and the server's `detail` (~9 s, dismissable). Cancel aborts the upload (the caller gets 499 `upload_cancelled`; `AlDialog.apiError` stays quiet). Rows appear only after 250 ms, so instant uploads don't flash. `role=progressbar` + `aria-valuetext`; start, finish and failure are announced politely. Reduced motion: no motion, static bars. For an inline bar as well, pass `onProgress` (`Auth.apiFetch(url, {body, onProgress})` or `AlUpload.send`); `progress: false` opts out. |
| **Tabs** | 2px bottom-border indicator in primary; no fills |
| **Segmented control** | `.al-seg` (CSS in `base.html`) — pick **one of 2–5** options that switch a view, filter or mode (calendar Month/Agenda, courses grid/list, chat Chats/Requests, grading Pending/Graded, live bandwidth + recording parts, Settings text size/width). Selected segment = solid `var(--t-primary)` fill + white text (black in `contrast`), so it follows every theme and children preset; unselected = `--t-muted2` text, hover `--t-surf2`. Buttons: `role="group"` + `aria-label`, each `<button aria-pressed="true\|false">`. Form radios: `input.al-seg__radio` + `<label for>` siblings (inside a `<fieldset>`, works without `:has()`). Modifiers: `--text` (12px compact), `--md` (14px, input height), `--block` (full width, equal segments), `--stack` (two lines, sub-label `.al-seg__sub`); count badge `.al-seg__badge`. Not for on/off toggles (use `aria-pressed` on a lone button), section nav (Tabs), or option cards with descriptions (radio cards, e.g. Settings → Appearance). |
| **Status pill** | 1px border, 8px dot in semantic color, plain text (Online/Offline/Syncing) |
| **Badge (count)** | Solid `#b91c1c`, white text — notifications only |
| **Progress bar** | 6px track `--t-border`, solid primary fill (no gradient) |
| **Toast** | Top-center, surface + border + pop shadow, `role=status aria-live=polite` |
| **Skeleton loader** | `animate-pulse` neutral blocks (loading states are mandatory) |
| **Empty state** | Icon plate `surf2`, one-line explanation, single primary action |
| **Command palette** | 560px dialog, grouped results (Pages/Actions/Courses), full keyboard nav |
| **Avatar** | `.al-avatar` circle, sizes `-xs/-sm/-md/-lg/-xl` (16/24/32/48/64px). Fallback order: image → initials (`AlAvatar.initials()`, 2 letters, 1 at `-xs`) → generic person icon. Background for the non-image states is `AlAvatar.colorFor(name)` (`static/js/avatar.js`) — a deterministic pick from a fixed literal-hex palette, so the same name is always the same color everywhere (see §10). Status ring modifiers `.al-avatar--online/--away/--offline` are added **only** by callers with real presence data — never default one on. Group overlap: `.al-avatar-group` (logical-start negative margin, RTL-safe). |

States required on every interactive component: default / hover / focus-visible /
disabled, and for async views: loading (skeleton) / empty / error.

---

## 6. Accessibility (WCAG 2.2 AA)

- Skip-to-content link; logical landmark structure (`nav`, `aside`, `main`-equivalent, `footer`).
- `:focus-visible` 2px primary outline globally; 3px yellow in High Contrast.
- Full keyboard operation: Ctrl+K palette, Ctrl+Shift+F focus mode, Esc, arrow-key list nav.
- Text scaling to 125% without loss; reduced-motion via media query *and* manual toggle.
- All text colors ≥4.5:1 against their surfaces in all three themes; icon buttons have `aria-label`s; live regions for connection state and toasts.

---

## 7. Page wireframe notes

- **Landing (`/`)** — sticky white header → left-aligned hero (claim, sub, 2 CTAs, fact row)
  → challenge + 4-step model → capability cards (6, flat) → stats band → deployment steps
  → audience columns → field reports (plain quotes, no star ratings) → tech list → CTA band → footer. Static; no scroll animations.
- **Auth (`/login/`, `/register/`)** — centered 400px card on neutral canvas; logo, plain
  labeled fields, single primary action, inline validation. No background graphics.
- **Dashboard** — greeting row + 2 actions → 4 KPI stat cards → "Continue learning"
  (list + resume banner) → right rail: quick access + notifications.
- **Courses** — filter bar (search, category, level, price) → card grid with skeleton
  loading, pagination; level encoded with semantic colors.
- **Lesson player** — focused layout: left lesson list (`.lp-nav`), center stage (`.lp-content`), course progress
  bar (solid fill), workspace tabs (`.ws-pane`), tutoring drawer; focus and theater mode (`html.lesson-theater`, `html.lesson-text-focus`)
  hide chrome and expand media edge-to-edge. Video controls bar (`.vc-bar`) groups volume and mute into `.vc-vol-wrap`.
  Text & code stages feature raised cards, macOS-style window headers (`.code-head-bar`), reader controls toolbar
  (A4/Standard/Wide/Full frame presets, font stepper, code wrap, reading stats), distraction-free focus mode (`Escape` dismiss),
  and print-only A4 layout suppressing all surrounding chrome and workspace tabs.
  immediately after the play button, uses rounded-full pill buttons (`.vc-btn`, `.vc-rate`, `.vc-quality`), and employs 20px play / 18px tool icons.
  Header actions share uniform rectangle geometry (`rounded-lg` / 8px border-radius, `px-3 py-1.5` padding). Workspace panes
  feature animated fade entrances (`wsPaneFade`), 12px rounded cards (`.ws-card`), tactile flashcard components (`.ws-fc-item`, `.ws-fc-flip`),
  and dashed empty-state containers (`.ws-empty`).
- **Certificates** — neutral document-style cards; formal modal preview (bordered,
  no patterns/emoji); Download PDF + Share actions; public verify page is a white
  card with a clear Valid/Not-valid status badge and a facts table.
- **Library management (`/library/manage/`)** — SuperAdmin/Teacher content management: search/filter
  table, upload/edit drawer, publish/unpublish/archive/restore actions; Alpine + DRF
  (`/api/v1/library/`), signed media serving for preview and download.
- **Offline fallback** — self-contained, no network deps, single retry action.

---

## 8. Frontend–backend alignment

- Templates map 1:1 to Django apps (section 4 table); shared shell in `templates/base.html`,
  shared components in `templates/partials/`.
- All data access through the versioned REST API (`/api/v1/…`) via `Auth.apiFetch`
  (JWT + automatic refresh + sync-state tracking); HTMX requests carry the same bearer header.
- Separation of concerns: tokens/CSS in the shell `<style>` layer, behavior in Alpine
  components (`appShell`, `commandPalette`, `contextPanel`), services in `Auth`/`AlNet`/`Continuity`.
- Multi-tenant ready: organization switcher in the shell; org scoping is a backend concern.

## 9. Theming contract (for new pages)

Use only token utilities: `bg-bg / bg-surface / bg-surf2`, `border-border / border-border2`,
`text-text / text-muted / text-muted2`, `bg-sky / text-sky` (primary), semantic
`success / warning / error`. Never hardcode hex values, gradients, blurs, or colored
shadows in page templates — dark and high-contrast theming depend on the token remaps
defined in `base.html`. Premium effects are used only through the §10 utilities.

### 9.1 Global `<html>` state attributes

`appShell()` (`templates/base.html`) drives every theme/accessibility remap through
attributes and one CSS custom property on `<html>`, kept in sync with its own Alpine
state fields (`theme`, `reduceMotion`, `widthMode`, `highReadability`,
`readingAssistance`, `seniorFriendly`) and, for the accessibility set, with
`UserPreference`'s matching field names. If either side's field names change, update
the other — see CLAUDE.md §0.

| Attribute / property | Values | Drives |
|---|---|---|
| `data-theme` | `light` (default) `dark` `contrast` `children` `elderly` | Full color-token remap (§2.1–2.3) |
| `data-motion` | `reduce` or absent | Kills animation/transition, alongside `prefers-reduced-motion` |
| `--al-font-size` (inline style, not an attribute) | `12`–`28` px, 8 steps | `html { font-size: var(--al-font-size) }` — see §2.4 |
| `data-width` | `standard` (default) `wide` | Widens reading-style page containers that opt in with their own `.al-page.max-w-*` cap (currently only `templates/library/detail.html`) — never the fluid dashboard/table/form grid |
| `data-readability` | `high` or empty | High Readability: increased line-height, thicker focus ring, thicker control borders |
| `data-reading-assist` | `on` or empty | Reading Assistance: system-font override + letter/word spacing on body text |
| `data-senior` | `on` or empty | Senior Friendly: 48px touch targets (buttons, fields, sidebar nav links), wider sidebar rail, thicker focus ring; pairs with a 24px `--al-font-size` bump handled in `toggleSeniorFriendly()`, independent of `data-theme` |

The accessibility set (`data-width`/`data-readability`/`data-reading-assist`/
`data-senior`/`--al-font-size`) is server-rendered on first paint from
`UserPreference` (admin-default fallback if no session — see
`apps/core/context_processors.py`'s `accessibility()`), then confirmed/updated
client-side via a hydration fetch and a `localStorage` cache (`al-pref-cache`)
read by the pre-paint `<script>` in `<head>`, the same FOUC-avoidance pattern
already used for `data-theme` and the sidebar-collapsed state.

## 10. Premium layer (sanctioned exceptions)

Defined in `base.html`; spec: `docs/superpowers/specs/2026-06-10-premium-ui-layer-design.md`.

| Utility / token | Use | Restrictions |
|---|---|---|
| `.elev-1 … .elev-4` | Elevation ladder (cards / dropdowns / modals / critical alerts) | High Contrast → none |
| `.card-hover` | Card hover: 1px lift + `--elev-1-h` shadow + border emphasis, 200ms | No scaling/glow; lift suppressed in High Contrast & reduced-motion |
| Glass (`--t-glass` + 14px blur) | Command palette (`#al-palette`) and transient menus (`.menu-pop`) only | Solid surface in High Contrast and when `backdrop-filter` unsupported; never on docked panels or page content |
| `.grad-primary` / `.grad-slate` | Auth hero band, dashboard call-to-action banners, CTA sections | Deep blue→navy / dark slate only; never animated; High Contrast → solid black + outline |
| `.smart-table` (+ `.sticky-col`) | Data tables: sticky header, row hover highlight, optional sticky first column | Header bg `surf2`; pair with an `overflow-y-auto` container |
| `.field-invalid`, `.form-error-text` | Inline form validation feedback | Semantic error color only |
| `.al-btn-danger` literal fill | Destructive button fill uses the literal `#b91c1c`, not `var(--t-error)` (semantic, not themed). Contrast theme adds a 1px white outline. | `--t-error` is a light red in dark/contrast and fails AA as a white-text fill. (`.al-btn-primary` used the literal `#1d4ed8` too until 2026-10-30; it now follows `var(--t-primary)` like `.al-seg`. Measured white-text contrast: 4.63:1 on dark `#3b6fe0`, >=4.9:1 on every Children/Elderly primary; contrast `#93c5fd` takes black text. An earlier note here said dark was ≈3.4:1 — that figure was wrong.) |
| `.badge-pop` | Notification count pop-in (250ms) | Gated by reduced-motion |
| `AlAvatar.PALETTE` literal fills | Avatar background when no photo is set, chosen deterministically per name | Fixed 8-color literal-hex set (not `var(--t-*)`) — same white-text-contrast rationale as `.al-btn-primary`/`.al-btn-danger`, avoiding per-theme retuning across all 6 themes |
| `#al-float` / `.float-btn` | Floating utilities bottom-right: Help (opens context panel) + scroll-to-top (after 480px) | Unobtrusive 36px; clears mobile bottom nav & open context panel; hidden in focus mode; do **not** add floating navigation (dock was removed deliberately) |
| Trust elements | Footer: encrypted-connection badge, operational-status dot, live sync state; auth pages: encrypted-connection line | Plain text + 1px-border styling; no marketing badges |
| Toast types | `showToast(msg, type)` with `success / error / info` dot colors | Top-center, `role=status` |

Micro-interaction budget: 150–250ms, ease curves, color/opacity/position/shadow only.
All of it is disabled by `prefers-reduced-motion` and the manual motion toggle.

## 11. Mobile-first foundation & Course Mode

The cross-cutting responsive layer lives in **`static/css/mobile.css`** (loaded once in
`base.html`, cache-busted `?v=N` — bump on every edit). Per-surface fixes stay with their
surface; `mobile.css` holds only shared concerns. Breakpoints:

| Width | Meaning |
|---|---|
| **≤1023px** | "mobile": sidebar is a drawer, bottom nav shows, pop-outs become sheets |
| **≤639px** | "phone": topbar sheds redundant controls (§3) |
| **≤359px** | tiny phone: drop the decorative logo |
| **≤640px** | tables collapse to cards |

### 11.1 Viewport + keyboard helpers (`base.html`)
- **`window.AlViewport`** = `{ isMobile, MOBILE_Q }`, the single source of truth for the
  1023px breakpoint; fires `al:viewport-change` (`detail.isMobile`) on crossing. Components
  branch desktop-window ↔ mobile-sheet off this, never their own media query in JS.
- **`window.AlKeyboard`** publishes CSS var `--al-kb` (px the on-screen keyboard occupies,
  via `visualViewport`). Sticky composers add `.al-kb-sticky`
  (`bottom: calc(var(--al-kb,0px) + env(safe-area-inset-bottom))`) so the input + Send button
  ride above the keyboard. No-op fallback when `visualViewport` is absent.

### 11.2 Touch & fluid type
- **44×44px tap targets** under `@media (max-width:1023px) and (pointer:coarse)`: topbar icon
  controls and `#al-sidebar .al-nav-link` grow to 44px without opt-in; compact icon clusters
  opt in via `.al-tap` / `.al-hit`. (This rule widens the topbar — hence the phone thinning in §3.)
- **Fluid type tokens** `--fs-xs … --fs-xl` (`clamp()`, 320→1920px).
- `mobile.css` is loaded by all three shells (`base.html`, `auth_base.html`, `public_head.html`); bump `?v=` in all three together.
- **Fields are ≥16px on touch** (`pointer: coarse`) so iPhone Safari does not zoom in on focus. Text fields and selects are 44px tall; native checkboxes and radios are 24px.
- **Top-bar dropdowns** (`#al-topnav .relative > .menu-pop`) are pinned to the screen edge below 640px.
- **Grid items** inside `#al-main .grid` get `min-width: 0` below 1024px, so long content cannot push a card off-screen.
- **Table cards**: a cell with several child elements stacks them on the end side. Wrap text that must stay on one line in a single element.

### 11.3 Tables → cards
Wide tables get `class="… al-table-cards"` and each `<td data-label="…">`. At ≤640px the
`thead` is visually hidden, rows become bordered cards, and each cell renders its label via
`td::before { content: attr(data-label) }`. Used on analytics, attendance, teach/students,
and the auditor dashboard. (See `docs/responsive_tables.md`.)

### 11.4 Pop-outs → full-screen sheets
The global AI tutor (`#al-ai-win`) and Chat (`#al-chat-win`) pop-outs are draggable/resizable
windows on desktop and full-screen slide-up **sheets** on mobile (CSS `@media ≤1023px` →
inset 0, `100dvh`, no drag/resize). Their JS strips inline geometry on mobile and re-restores
it on `al:viewport-change`.

### 11.5 Context-aware FAB
A surface that owns a sticky bottom UI (chat composer, lesson player) sets
`body[data-no-fab]`; `mobile.css` then hides the consolidated `#al-float` FAB below 1024px so
it never covers Send/CTA. **Course Mode overrides this** (§11.7) to keep AI/Chat reachable.

### 11.6 Mobile drawer always shows labels
The sidebar collapses to a 64px icon rail on desktop (`html.sidebar-collapsed`), but on mobile
it opens as the full-width 240px drawer, where icon-only is useless (touch has no hover
tooltips). `mobile.css` un-hides `.al-nav-text` / `.al-nav-header` / `.al-section-label` and
left-aligns `.al-nav-link` inside `@media (max-width:1023px) html.sidebar-collapsed`, so the
drawer is always fully labelled regardless of the persisted/forced collapse state.

### 11.7 Course Mode — distraction-free learning shell
A stronger, auto-activated sibling of focus mode. State on `appShell()`: `courseMode` +
`onLearnPath` + `course-mode` on `<html>`.
- **Auto-on** on learning routes (`_learnPath`: `/lessons/…`, individual `/courses/<slug>/`,
  `/studio/…`, `/labs/…`, `/present/…`) unless the user exited this session
  (`sessionStorage['al-course-mode-off']`).
- **Mobile (≤1023px):** hides top nav, sidebar, bottom nav, context panel and footer; `#al-main`
  goes full-bleed `100dvh` + safe-area with strict `overflow-x` containment; the AI/Chat/Help FAB
  is re-shown (overriding `data-no-fab`) as the compact assistant entry. A floating
  **"✕ Exit course mode"** pill is the escape; a book-icon **re-enter** button returns in the
  restored top bar.
- **Desktop (≥1024px):** unchanged chrome — the top bar stays and the sidebar simply collapses.

### 11.8 Off-canvas safety net & overflow guarantee
`@media (max-width:1023px){ html { overflow-x: clip } }` contains off-canvas fixed chrome
(the context panel sits at `translateX(100%)`) without creating a scroll container (so
`.al-kb-sticky` keeps working). **Contract: zero horizontal scrolling on any page at any width
320–1920px.** Audited by `tmp/overflow_sweep.py` (all pages × {320,360,390,768,1024} × roles),
with `tmp/mobile_verify.py`, `tmp/course_mode_verify.py`, and `tmp/nav_reach.py` as the gates.

Feature reference: `docs/course_mode.md`.

---

## 12. Internationalization & localization

Cookie/session language switch (no URL prefixes). Languages: `en` (source),
`kri` (Krio), `fr`, `ar` (RTL). `LocaleMiddleware` + `set_language` +
`/jsi18n/` JS catalog are wired in; `<html lang dir>` come from
`LANGUAGE_CODE` / `LANGUAGE_BIDI`.

### 12.1 Wrapping strings

- **Templates:** every user-facing string — text nodes *and* attributes
  (`aria-label`, `title`, `placeholder`, `data-tip`, `alt`) — goes through
  `{% trans %}` / `{% blocktrans trimmed %}`. Each file needs its own
  `{% load i18n %}` (loads are not inherited by `{% include %}` / `{% extends %}`
  children). Do not wrap code, IDs, URLs, `x-*` expression bodies, numbers, the
  brand name, or language names.
- **Client-rendered strings (Alpine `x-text`, inline `<script>`):** do not put
  English literals in JS. Keep the literal in a real `{% trans "…" as t_x %}`
  tag (so it is extracted), then hand the translated values to the component as
  a JSON island:

  ```django
  {% load i18n al_i18n %}
  {% trans "Saving…" as t_saving %}
  {% trans "Retry"   as t_retry %}
  {% i18n_script "page-i18n" saving=t_saving retry=t_retry %}
  <div x-data="page()"
       x-init="i18n = JSON.parse(document.getElementById('page-i18n').textContent); init()">
  ```

  `{% i18n_script %}` (quote-safe `<script type="application/json">` island) is
  preferred over `{% i18n_bundle %}` (inline attribute JSON) because fr/ar
  `msgstr`s contain apostrophes and quotes. Runtime plurals: pass both forms
  (`x_one` / `x_many`) and pick by count in JS. Tags live in
  `apps/core/templatetags/al_i18n.py`.
- The legacy `static/js/i18n.js` anchor list stays for the ~35 chrome strings
  already shipped through the global `gettext()` in `base.html`; add no *new*
  strings there.

### 12.2 Extraction & translation

This host has no GNU gettext binaries and no Babel, so stock `makemessages`
cannot run. Use `python manage.py al_makemessages` (regex over templates +
`ast` over `.py`, merged with polib), then
`python manage.py bootstrap_translations --lang fr,kri,ar` to fill fuzzy
machine translations (local Ollama) and compile the `.mo`. Fuzzy = shown to
users, not yet human-reviewed — see `docs/i18n_translation_review.md`.
`bootstrap_translations --pseudo` builds a DEBUG-only `xx` pseudolocale
(`[Ṡáमpłé… ····]`) that exposes un-wrapped strings and text-expansion overflow.

### 12.3 RTL

Logical properties first (`ps-*`/`pe-*`/`ms-*`/`me-*`/`start-*`/`end-*`/
`text-start`/`rounded-s-*`/`border-s`), all dir-aware in Tailwind v3. Physical
positioning, `translateX`, inset shadows, and mirrored icons (`.al-mirror`)
that CSS cannot flip get a targeted rule in `static/css/rtl.css` (loaded only
for bidi languages). Full guide: `docs/rtl_guide.md`. Gate: `i18n_rtl_sweep.py`
(dir=rtl + zero overflow + screenshots) and `i18n_coverage_verify.py`
(fr canary-phrase absence + ar dir/overflow per page).

Design spec: `docs/superpowers/specs/2026-08-28-i18n-slice-1-coverage-rtl-design.md`.

## 13. Tailwind build

`static/css/tailwind.css` is generated, not hand-edited. It is produced by
`npm run build:css` (Tailwind v3 CLI, `tailwind.config.js`, input
`static/css/tailwind.src.css`) and committed to the repo — deploy runs
`collectstatic` only, no Node.

After adding or changing utility classes in `templates/` or `static/js/`:

1. `npm run build:css`
2. bump the `?v=` query on the `<link>` in `templates/base.html`
3. commit `static/css/tailwind.css`

`python tailwind_build_verify.py` is a **local / pre-commit** check (it needs a
git work tree; not wired into CI). It fails if the committed CSS is missing an
expected utility (an over-purge), or if `static/css/tailwind.css` /
`tailwind.config.js` / `static/css/tailwind.src.css` differ from `HEAD` in the
working tree — i.e. you rebuilt or edited them but did not commit the result.
It also prints an advisory `warn` when a source file is mtime-newer than the CSS
(mtimes are unreliable right after `git checkout`, so this never fails the run —
if `npm run build:css` produces no diff, the committed CSS is already current).
`npm run watch:css` rebuilds on save during development.

**Known gap.** `templates/accounts/auth_base.html` (the base template for
login / register) still loads the Tailwind Play CDN with its own inline
`tailwind.config` whose `green` is `#047857` (vs `#15803d` in the shared
`tailwind.config.js`) and which lacks the `success` / `warning` tokens.
`templates/sw.js` `CDN_ORIGINS` still lists `cdn.tailwindcss.com` for these
pages. Follow-up: fold `auth_base.html` onto the shared built stylesheet
(reconciling the `green` token, after a login / register visual check in
light / dark / contrast) and remove the `sw.js` `CDN_ORIGINS` entry.
`tailwind_build_verify.py`'s `CDN_ALLOWLIST` tracks this exception and will
fail once it is resolved but not removed from the allowlist.

## 14. Workspace surfaces

Instructor (`/teach/…`) and administrative (`/admin-tools/…`) surfaces get a restrained
cue so they don't read as learner surfaces: `apps/core/context_processors.workspace` sets
`<html data-workspace="teach|admin">`; `base.html` then tints `#al-sidebar` with
`--t-sidebar-bg-workspace` (a cooler neutral, no hue shift) and renders an uppercase
section label above the org switcher. No topbar change, no new colour. Templates whose
path prefix doesn't match may set it via a `{% block workspace %}` override.
