# Course Mode — Responsive Distraction-Free Learning Layout

**Date:** 2026-06-22
**Status:** Approved (design)
**Author:** session continuation of the mobile-first remediation work

## Problem

When a learner is on a lesson or course page, the full app chrome (top nav,
left sidebar, right context panel, bottom mobile nav, footer) competes with the
content. On small devices this is worse: horizontal overflow, the on-screen
keyboard covers the chat/AI composer, and there is no single-column,
"TikTok-style" focused reading experience.

We already have most of the primitives:
- `appShell()` on `<html>` with `sidebarCollapsed`, `mobileOpen`, `contextOpen`,
  `focusMode` and a `_learnPath(path)` route classifier that auto-collapses the
  sidebar on learning routes (desktop only, visual-only, session opt-out via
  `sessionStorage['al-learn-sidebar-user']`).
- `focus-mode` class already hides `#al-context`, `#al-bottomnav`, `footer`.
- `window.AlViewport` (1023px breakpoint, `al:viewport-change` event).
- `static/css/mobile.css` foundation + `body[data-no-fab]` FAB suppression +
  full-screen AI/Chat pop-out sheets on mobile.

**Course Mode is a stronger, auto-activated, mobile-focused sibling of focus
mode** that additionally hides the top nav + sidebar and goes full-bleed, while
keeping AI/Chat reachable.

## Decisions (locked with the user)

1. **Trigger:** auto-on on the existing `_learnPath` routes (lessons, individual
   course pages, studio, labs, present). A session-remembered exit chip lets the
   user leave; a re-enter affordance brings it back.
2. **Desktop scope:** mobile (≤1023px) hides the top nav + sidebar entirely for a
   full-bleed view; desktop (≥1024px) keeps the slim top bar and just collapses
   the sidebar (current behavior). No full chrome-hide on desktop.

## Goals

- Distraction-free, single-column, full-bleed learning view on mobile.
- Zero horizontal scroll inside course content, chat, and AI tutor.
- Chat + AI tutor remain **accessible but compact** (via the FAB → full-screen
  sheets, and collapsed list panels with a message-first thread).
- Sticky composer always visible above the on-screen keyboard, with iOS
  safe-area padding.
- Non-destructive: never overwrites the user's global sidebar/theme preferences;
  fully reversible within the session.

## Non-Goals (YAGNI)

- No backend changes, no new models, no new routes.
- No persistence of course-mode state beyond the session (a reload on a learning
  page re-evaluates auto-on; an explicit exit lasts the session).
- Standalone `/chat/` and `/ai-tutor/` pages do **not** enter the full
  chrome-hiding course-mode state — they only receive the chat/AI mobile
  refinements (§3), which are cheap and independently correct.
- No new theme; reuses existing tokens (`--t-surface`, `--t-border`, `--t-muted2`).

## Architecture

Pure shell + CSS + JS. Three cooperating layers plus tests.

### 1. Activation & state (`templates/base.html` → `appShell()`)

- Add reactive flag **`courseMode`** to `appShell()` (initial `false`).
- Add `course-mode` to the `<html>` `:class` binding next to `sidebar-collapsed`
  / `context-open` / `focus-mode`.
- Compute on `init()` and whenever the learning route changes (the existing
  `lesson-changed` / SPA-nav events):
  ```
  courseMode = _learnPath(location.pathname)
            && sessionStorage.getItem('al-course-mode-off') !== '1'
  ```
- When `courseMode` becomes true on mobile, also force `sidebarCollapsed = true`
  (visual only — do **not** `savePref()`), matching the existing learn-path rule.
- **Exit:** `exitCourseMode()` → `sessionStorage['al-course-mode-off']='1'`,
  `courseMode=false`. Rendered as a floating top-right pill
  **"✕ Exit course mode"** (`#al-coursemode-exit`), shown only while
  `courseMode` is true (primarily relevant on mobile, where chrome is hidden).
- **Re-enter:** `enterCourseMode()` → remove the session flag, recompute
  `courseMode`. Surfaced as a small book-glyph button **"Course mode"** in the
  (restored) top bar, shown only when `_learnPath` is true AND `courseMode` is
  false.
- No new persistence keys other than the session flag `al-course-mode-off`.

### 2. Chrome hiding (`static/css/mobile.css`)

Scoped strictly by breakpoint; bump `mobile.css?v=` in base.html on edit.

- **Mobile, `@media (max-width:1023px)` + `html.course-mode`:**
  - `display:none` on `nav[aria-label="Primary"]`, `#al-sidebar`,
    `#al-bottomnav`, `#al-context`, `footer`.
  - `#al-main { padding: 0 !important; min-height: 100dvh; }` and remove the
    `padding-bottom: calc(64px + safe-area)` reserved for the (now hidden)
    bottom nav; add `padding-bottom: env(safe-area-inset-bottom)`.
  - **Strict overflow-x:** set `overflow-x: hidden` and `max-width: 100%` on
    `#al-main`, the lesson wrap (`.lp-wrap`), and the chat/AI sheet bodies; force
    single-column on known multi-column learning containers.
  - **FAB reconciliation:** `html.course-mode body[data-no-fab] #al-float
    { display: flex !important; }` so the AI/Chat/Help FAB stays available (it is
    the compact accessible entry). Offset upward to clear a lesson bottom bar:
    `#al-float { bottom: calc(16px + env(safe-area-inset-bottom)); }`.
  - The floating exit pill (`#al-coursemode-exit`) sits `position:fixed; top` with
    `env(safe-area-inset-top)`, z above content (use the FAB tier, ~470).
- **Desktop, `@media (min-width:1024px)` + `html.course-mode`:** no chrome
  hidden; sidebar collapse is driven by the JS flag (`sidebar-collapsed` class)
  exactly as today. (No CSS needed beyond what already styles
  `.sidebar-collapsed`.)

### 3. Chat & AI Tutor refinements (mobile)

Applies to the full-screen AI sheet (`#al-ai-win`), the chat sheet
(`#al-chat-win`), and the standalone `/chat/` & `/ai-tutor/` pages on mobile.

- **List/history panels collapse by default on mobile:** room list (chat) and
  session list (AI) hidden behind a toggle; the message thread is the primary
  surface. Implemented with the existing per-surface Alpine list-toggle state,
  defaulted closed when `AlViewport.isMobile`.
- **Card surface** behind the message area: `background: var(--t-surface);
  border: 1px solid var(--t-border); border-radius: 12px;` (within the sheet /
  page content), for separation and clarity.
- **No message overflow:** message bubbles get `overflow-wrap:anywhere;
  word-break:break-word; max-width:100%;` and code/pre blocks
  `overflow-x:auto; max-width:100%`.
- **Keyboard-aware sticky composer:** a small shared helper **`window.AlKeyboard`**
  in base.html uses `window.visualViewport` `resize`/`scroll` to publish a CSS
  custom property `--al-kb` (= pixels the keyboard occupies) on
  `document.documentElement`. Sticky composers set
  `bottom: calc(var(--al-kb, 0px) + env(safe-area-inset-bottom))` so the input +
  Send button ride above the keyboard. Falls back to `0px` when
  `visualViewport` is unavailable. The helper is a no-op on desktop pointers.

### 4. Testing

- **New `tmp/course_mode_verify.py`** (Playwright, login as demo student):
  - **Mobile 390×844** on `/lessons/<id>/` and `/courses/<slug>/`:
    - `html.course-mode` present.
    - top nav, `#al-sidebar`, `#al-bottomnav` not visible (display:none).
    - `#al-float` (FAB) **is** visible (accessibility requirement).
    - zero horizontal overflow (`scrollWidth <= clientWidth + 1`).
    - exit pill present → click → `course-mode` removed, top nav visible again,
      `sessionStorage['al-course-mode-off'] === '1'`.
    - reload → still exited (session flag honored); re-enter button present and
      restores course mode.
    - keyboard offset: fake `visualViewport` height shrink → `--al-kb` > 0 and
      composer `bottom` reflects it (assert via computed style).
  - **Desktop 1280×800** on a lesson: `course-mode` present, sidebar collapsed,
    **top bar visible**, no chrome hidden, no overflow.
- **Regression gates:** `tmp/mobile_verify.py` 13/13 (note: lesson/chat still set
  `data-no-fab`, but course-mode overrides FAB visibility — update the relevant
  mobile_verify assertion to reflect that the FAB is intentionally visible under
  course mode, or scope that check to non-course-mode), `ws_verify.py`,
  `page_sweep.py`, `chat_window_verify.py`, `ai_tutor_verify.py`.

## Risks / Notes

- **`data-no-fab` vs course-mode FAB:** the prior mobile-remediation work hides
  the FAB on lessons/chat to avoid covering sticky bottom UI; course mode
  deliberately re-shows it as the compact AI/Chat entry. Resolved via CSS
  specificity (`html.course-mode body[data-no-fab] #al-float`) + an upward offset.
  `mobile_verify.py`'s "lesson sets data-no-fab → FAB hidden" assertion must be
  reconciled (the attribute is still set; the FAB is shown by the course-mode
  override). Update that assertion rather than removing the attribute.
- **Dev server caches templates** — restart `runserver` after base.html/template
  edits; bump `mobile.css?v=` for the stylesheet.
- **Landing `/` and `/login/` do not extend base.html** — course mode is
  irrelevant there (and they are not `_learnPath`).
- **`visualViewport` keyboard handling** is best-effort; `100dvh` covers layout,
  `--al-kb` covers the composer. Graceful fallback to safe-area only.
- No git repo: verify scripts are the checkpoints (no commits).

## Files touched

- `templates/base.html` — `appShell()` `courseMode` state + methods, `<html>`
  class binding, exit pill + re-enter button markup, `AlKeyboard` helper,
  `mobile.css?v=` bump.
- `static/css/mobile.css` — course-mode chrome-hiding block (mobile), FAB
  override, overflow-x rules, chat/AI card surface + composer keyboard offset.
- `templates/chat/index.html` and `templates/ai_tutor/chat.html` (chat & AI
  standalone pages) — default list panel collapsed on mobile, composer `--al-kb`
  offset, card surface hooks (class names only; styling lives in mobile.css).
- `templates/partials/ai_tutor_window.html` (AI sheet) — default the in-sheet
  history panel collapsed on mobile, card surface + composer offset hooks.
- `static/js/ai_tutor.js` / chat sheet JS — default the in-sheet list/history
  panel collapsed on mobile (reuse existing toggle state).
- `tmp/course_mode_verify.py` — new verification script.
