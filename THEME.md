# PassMark Online — Theme & Accessibility Guide

Normative quick reference for **PassMark Online** theming, `--t-*` CSS custom properties, display accessibility modes, workspace cues, and the Tailwind CSS build pipeline. For full component specs (buttons, form fields, avatars, elevation, modals, and RTL rules), see `DESIGN_SYSTEM.md`.

---

## 1. Visual Character

- **Light-first, high-trust academic aesthetic.** Neutral surfaces, crisp `1px` borders, zero decorative neon/glows, and WCAG 2.2 AA contrast across all five themes.
- **Single interactive accent.** Primary blue (`--t-primary`: `#1d4ed8` in Light, `#3b6fe0` in Dark) marks interactive actions and active states. Green, amber, and red are reserved strictly for semantic status (`success`, `warning`, `error`).
- ** Typography.** `"Source Sans 3", "Segoe UI", system-ui, sans-serif` (`400 / 600 / 700`) for display and body copy; `Consolas, "Cascadia Mono", ui-monospace, monospace` for voucher codes (`XXXX-XXXX-XX`), order references, timers, and technical IDs.
- **Self-hosted assets.** Fonts, SVG sprite icons (`static/icons/al-icons.svg`), Alpine.js, KaTeX, and compiled Tailwind CSS (`static/css/tailwind.css`) are served directly by PassMark Online with zero runtime CDN dependency on app shell pages.

---

## 2. Five Built-In Themes (`<html data-theme="...">`)

Users switch themes from the topbar appearance menu or `/settings/` (persisted in `localStorage` for instant pre-paint application and synced to `UserPreference` for authenticated users).

| `data-theme` | Purpose | Canvas (`--t-bg`) | Surface (`--t-surface`) | Primary Text (`--t-text`) | Primary Accent (`--t-primary`) |
|--------------|---------|-------------------|-------------------------|---------------------------|--------------------------------|
| `light` *(default)* | Standard daytime exam & study workspace | `#f3f4f6` | `#ffffff` | `#111827` | `#1d4ed8` |
| `dark` | Low-light evening study | `#14181d` | `#1b2026` | `#e5e7eb` | `#3b6fe0` |
| `contrast` | WCAG 2.2 AA+ assistive high-contrast mode (zero shadows, `3px #facc15` focus ring) | `#000000` | `#000000` | `#ffffff` | `#93c5fd` |
| `children` | Warm, approachable palette for primary/junior candidates (NPSE / BECE) | Warm cream | `#ffffff` | High-contrast ink | Royal blue |
| `elderly` | Calm, reduced-glare, high-legibility reading surface | Warm neutral | Soft ivory | Deep charcoal | High-contrast navy/blue |

---

## 3. Core CSS Custom Properties (`--t-*`)

Defined inline in `templates/base.html` (and mirrored verbatim in `templates/accounts/auth_base.html`):

```css
/* Surfaces & borders */
--t-bg                    /* Page canvas */
--t-surface               /* Cards, panels, topbar, sidebar */
--t-surf2                 /* Nested wells, table headers, subtle hover fills */
--t-border                /* Default 1px structural border */
--t-border2               /* Input controls & emphasized borders */
--t-sidebar-bg-workspace  /* Tinted sidebar fill for /teach/* and /admin-tools/* */

/* Text & interactive accent */
--t-text                  /* Primary text */
--t-muted                 /* Secondary metadata */
--t-muted2                /* Labels & table secondary copy */
--t-primary               /* Primary buttons & active indicators */
--t-primary-h             /* Primary hover fill */

/* Semantic status & overlays */
--t-success-bg            /* Pale success chip background */
--t-warning-bg            /* Pale warning chip background */
--t-error-bg              /* Pale error chip background */
--t-scrim                 /* Modal / drawer backdrop scrim */

/* Radii & elevation */
--r-control               /* 4px — buttons, inputs, selects, segmented controls */
--r-card                  /* 6px — cards, modals, dropdowns */
--elev-1 .. --elev-4      /* Resting card -> popover -> modal -> critical alert */
```

> **Sync Invariant (`tests/test_ui_primitives.py`):** `templates/accounts/auth_base.html` carries a verbatim copy of both the `:root, [data-theme="light"] … --t-sidebar-bg-workspace` token block and the `.al-btn*` / `.al-field*` / `.al-seg*` component CSS block from `templates/base.html`. Always update both files together.

---

## 4. Accessibility & Reading Preferences

Controlled via `appShell()` in `templates/base.html` and `/settings/` (`docs/accessibility_font_size.md`):

- **8-Step Dynamic Font Scaling (`--al-font-size`):** `12px`, `14px`, `16px` *(default)*, `18px`, `20px`, `22px`, `24px`, `28px` set on `<html>` (`html { font-size: var(--al-font-size, 16px); }`), bounded by `SystemConfig` (`accessibility.min_font_size` / `max_font_size`).
- **`html[data-width]`:** Comfortable reading measure vs wide data-table measure.
- **`html[data-readability]`:** Enhanced line-height and letter/word spacing for long exam passages.
- **`html[data-reading-assist]`:** Focus/line-guide assistance for dense question stems.
- **`html[data-senior]`:** Enlarged hit targets and simplified contrast cues.
- **`html[data-motion="reduce"]` & `@media (prefers-reduced-motion: reduce)`:** Disables non-essential motion across all transitions and upload trays.

---

## 5. Workspace Cue (`data-workspace`)

`apps/core/context_processors.workspace` tags instructor (`/teach/...` → `data-workspace="teach"`) and admin (`/admin-tools/...` → `data-workspace="admin"`) pages on `<html>`. `#al-sidebar` switches its background to `--t-sidebar-bg-workspace` (`!important`) and displays an uppercase workspace badge above the navigation rail.

---

## 6. Modifying Styles & Rebuilding Tailwind CSS

| Change | Where to Edit | Build Step |
|--------|---------------|------------|
| Theme variables or `.al-btn*` / `.al-field*` / `.al-seg*` primitives | `templates/base.html` **and** `templates/accounts/auth_base.html` | Run `pytest tests/test_ui_primitives.py` |
| Tailwind utility classes in templates or `static/js/*.js` | `templates/**/*.html`, `static/js/**/*.js`, `tailwind.config.js`, `static/css/tailwind.src.css` | Run `npm run build:css`, bump `?v=` on `tailwind.css` in `templates/base.html`, run `python manage.py collectstatic --noinput`, and commit `static/css/tailwind.css` |
| RTL overrides | `static/css/rtl.css` | Run `python manage.py collectstatic --noinput` |
