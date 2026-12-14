# Course Learning Interface Improvements — Design

**Date:** 2026-06-18
**Status:** Approved (pending spec review)

## Goal

Improve the course learning experience with five changes:

1. Auto-collapse the global app navigation when a user enters a lesson or course-content page, to maximize learning space.
2. Harmonize the in-lesson Course Progress Sidebar background with the existing blue "ribbon" accent.
3. Add two accessibility-focused themes: **Children** (bright, engaging, high-contrast, friendly) and **Elderly** (soft, readable, high-contrast, larger type, low strain).
4. Apply theme selection consistently across all learning pages, lessons, sidebars, and AI Tutor components.
5. Maintain responsiveness and accessibility across desktop, tablet, and mobile.

## Current State (relevant facts)

- **Themes** live in `templates/base.html`:
  - CSS `[data-theme="light|dark|contrast"]` token blocks define the `--t-*` palette.
  - Alpine `appShell()` holds `theme`, a `themes` array, and `setTheme(id)` which sets `data-theme` on `<html>` and persists `localStorage['al-theme']`.
  - Separate `fontScale` (`s|m|l|xl` → `html[data-fontsize]` → `font-size %`) and `reduceMotion` (`html[data-motion="reduce"]`) controls, persisted to `al-fontsize` / `al-motion`.
- **Global app sidebar** (`#al-sidebar`): `sidebarCollapsed` state persisted to `localStorage['al-sidebar-collapsed']`; toggled via `toggleSidebar()` / `toggleCollapse()` → `savePref()`.
- **Lesson Course Progress Sidebar** (`.lp-nav` in `templates/lessons/player.html`): body uses `var(--t-sidebar-bg)` (white in light theme); header `.lpn-header` is a hardcoded navy gradient `linear-gradient(160deg,#061220,#082038 55%,#0a2d4a)`; numerous hardcoded `#1d4ed8` accents (`.lpn-prog-fill`, `.lpn-lesson.active`, hover states, `.lpn-num:hover`).
- **AI Tutor** (`ai_tutor_window.html`, `chat/index.html`) already consumes `--t-*` tokens, so token-driven themes flow through automatically; the only gap to "consistency" is the hardcoded hexes in the lesson player.

## Design

### 1. Auto-collapse global app nav on learning pages

In `appShell.init()`:

```js
const path = window.location.pathname;
const isLearning = /^\/lessons\//.test(path) || /^\/courses\/[^/]+\/?$/.test(path);
if (isLearning && window.innerWidth >= 1024 &&
    sessionStorage.getItem('al-learn-sidebar-user') === null) {
  this.sidebarCollapsed = true;   // visual only — do NOT call savePref()
}
```

- `^/courses/[^/]+/?$` matches a specific course page but **not** the catalog `/courses/`.
- Setting `sidebarCollapsed` directly (not via `savePref()`) means `localStorage['al-sidebar-collapsed']` — the user's global preference for non-learning pages — is untouched.
- The course-content/progress panel (`.lp-nav`) is unaffected and stays open.
- When the user manually toggles the app nav on a learning page, record their intent so we stop forcing it for the session. In `toggleSidebar()` and `toggleCollapse()`:

```js
if (/^\/lessons\//.test(location.pathname) || /^\/courses\/[^/]+\/?$/.test(location.pathname)) {
  sessionStorage.setItem('al-learn-sidebar-user', '1');
}
```

- Mobile (`<1024`): the sidebar is an overlay already closed by default — the `innerWidth >= 1024` guard skips auto-collapse there.

### 2. Course Progress Sidebar harmonized with the ribbon

Introduce a `--t-ribbon` token (the sidebar header gradient) per theme, and give `--t-sidebar-bg` a subtle blue wash so the panel body and the ribbon header read as one cohesive surface.

In `templates/lessons/player.html`, replace hardcoded values with tokens:

- `.lpn-header { background: var(--t-ribbon); }` (was the hardcoded navy gradient).
- `.lpn-prog-fill`, `.lpn-lesson.active` background/title color, `.lpn-lesson:hover`, `.lpn-num:hover`, `.lpn-lesson.active .lpn-row-num`, `.lpn-prog-label`, `.lpn-back:hover` → `var(--t-primary)` / `color-mix(... var(--t-primary) …)`.

This both harmonizes the sidebar and is what lets the new themes flow through the lesson player.

### 3 & 4. New accessibility themes (token-driven → consistent everywhere)

Add two `[data-theme]` token blocks in `base.html` mirroring the existing `--t-*` set, plus the new `--t-ribbon`. Because sidebars, the AI Tutor, and (after §2) the lesson player all read these tokens, the theme applies consistently; the only extra work is patching stray hardcoded hexes (§2).

**Children** — bright, engaging, friendly, high contrast:

```
--t-bg:         #eef4ff   --t-surface:    #ffffff   --t-surf2:    #f3f7ff
--t-border:     #cdddff   --t-border2:    #9ec0ff
--t-text:       #14213a   --t-muted:      #4b5b7a   --t-muted2:   #2f3f5e
--t-primary:    #2563eb   --t-primary-h:  #1d4ed8
--t-nav-bg:     #ffffff   --t-input-bg:   #ffffff   --t-sidebar-bg: #eaf2ff
--t-scrollbar:  #9ec0ff   --t-glass:      rgba(255,255,255,0.9)
--grad-primary: linear-gradient(135deg,#2563eb 0%,#7c3aed 100%)
--grad-slate:   linear-gradient(135deg,#2563eb 0%,#06b6d4 100%)
--t-ribbon:     linear-gradient(160deg,#2563eb 0%,#7c3aed 60%,#db2777 100%)
```

Plus a softer corner radius for a friendlier feel:
`[data-theme="children"] .rounded-lg { border-radius:8px !important; }` and `.rounded-xl,.rounded-2xl,.rounded-3xl { border-radius:12px !important; }`.

**Elderly** — soft, low-strain, high contrast, larger type:

```
--t-bg:         #f4f1ea   --t-surface:    #fffefb   --t-surf2:    #efece4
--t-border:     #b9b3a6   --t-border2:    #8c8678
--t-text:       #1a1a17   --t-muted:      #46443d   --t-muted2:   #2c2b26
--t-primary:    #1e40af   --t-primary-h:  #1b3a9c
--t-nav-bg:     #fffefb   --t-input-bg:   #fffefb   --t-sidebar-bg: #efeae0
--t-scrollbar:  #8c8678   --t-glass:      rgba(255,254,251,0.95)
--grad-primary: linear-gradient(135deg,#1e3a8a 0%,#1e40af 100%)
--grad-slate:   linear-gradient(135deg,#1f2937 0%,#374151 100%)
--t-ribbon:     linear-gradient(160deg,#0f2e5c 0%,#16407e 100%)
```

Also strengthen focus rings for elderly:
`[data-theme="elderly"] *:focus-visible { outline:3px solid var(--t-primary) !important; outline-offset:2px; }`.

**Existing themes** also get `--t-ribbon` and a tinted `--t-sidebar-bg`:
- `light`: `--t-sidebar-bg:#f5f8ff`; `--t-ribbon: linear-gradient(160deg,#061220 0%,#082038 55%,#0a2d4a 100%)` (the current navy).
- `dark`: `--t-sidebar-bg:#0f1722`; `--t-ribbon: linear-gradient(160deg,#0a0f16 0%,#111a28 55%,#16263e 100%)`.
- `contrast`: `--t-sidebar-bg:#000000`; `--t-ribbon: #000000` (with a `--t-border2` outline so the ribbon stays defined).

### Theme picker — grouped Accessibility section

- Add `a11yThemes: [{id:'children',label:'Children'},{id:'elderly',label:'Elderly'}]` alongside the existing `themes` array.
- In the dropdown, after the standard `themes` loop add a divider + an "Accessibility" uppercase label, then loop `a11yThemes` with the same button markup.
- Add swatch dots: `.theme-dot-children` (bright blue→violet gradient) and `.theme-dot-elderly` (soft warm `#f4f1ea` with a deep-blue ring).
- The theme-toggle button icons: fall back to the light/sun icon for `children` and `elderly` (or add simple distinct glyphs); not load-bearing.

`setTheme()` gains the elderly auto-bump:

```js
setTheme(id) {
  this.theme = id;
  localStorage.setItem('al-theme', id);
  document.documentElement.setAttribute('data-theme', id);
  if (id === 'elderly') {
    if (this.fontScale === 's' || this.fontScale === 'm') this.setFontScale('l');
    this.reduceMotion = true;
    localStorage.setItem('al-motion', 'reduce');
  }
}
```

Both font scale and motion remain user-overridable via their existing controls after the bump. The pre-paint theme script (top of `base.html`) does not need to handle children/elderly specially — unknown ids already pass through; only the retired `dim`/`midnight` remap exists.

### 5. Responsiveness & accessibility

All changes are CSS-variable / token driven, so existing responsive breakpoints, `data-fontsize` scaling, `focus-visible` rings, and `data-motion="reduce"` handling continue to work unchanged. New palettes are verified for WCAG 2.2 AA text contrast (body text and primary-on-surface ≥ 4.5:1; large text ≥ 3:1).

## Out of Scope

- No change to the AI Tutor TTS voice picker (separate feature).
- No new server endpoints or models — theme is client-side only, consistent with the current implementation.
- No refactor of unrelated hardcoded colors outside the lesson player and theme system.

## Verification

New `theme_verify.py` (Playwright, follows existing `*_verify.py` smoke-test pattern, honors `BASE`/`PASSMARK_BASE` env):

1. Each of the 5 themes, when selected, sets `data-theme` on `<html>` and persists `al-theme`.
2. Selecting **Elderly** sets `data-fontsize="l"` (when starting from s/m) and `data-motion="reduce"`; both remain changeable afterward.
3. On a lesson page (`>=1024` viewport), the global app sidebar starts collapsed while `.lp-nav` stays open; `localStorage['al-sidebar-collapsed']` is unchanged from its prior value.
4. Manually expanding the app nav on a lesson page sets `al-learn-sidebar-user` and survives in-session navigation.
5. The lesson ribbon (`.lpn-header`) and panel body share the harmonized tint, and `.lpn-prog-fill` / active-lesson accents reflect `--t-primary` under Children and Elderly.

Also run existing sweeps to confirm no regressions: `page_sweep.py`, `ai_tutor_verify.py`, `ws_sweep.py`.
