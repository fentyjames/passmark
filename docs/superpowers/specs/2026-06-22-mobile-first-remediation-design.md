# Mobile-first remediation & polish — design

Date: 2026-06-22
Status: Approved (design); implementation in progress

## Context

A mobile audit (Playwright, 390×844, `is_mobile`, `has_touch`) of every key surface
found that PassMark already has a working responsive foundation (drawer sidebar,
bottom nav, card stacking) but has concentrated breakage on a handful of surfaces.
This is a remediate-and-polish pass, **not** a from-scratch rebuild.

Screenshots of the audited states live in `shots/mobile/`.

### Confirmed issues (priority order)

1. 🔴 **Global ＋ FAB** overlaps Send/Cancel in the chat composer & recording bar;
   covers content on lesson/dashboard/course-detail.
2. 🔴 **AI Tutor page** has +73px horizontal overflow (the context aside); header row
   won't wrap; composer clips its placeholder.
3. 🔴 **Lesson/quiz player** floating nav-pill overlaps the title; "Next" / "Mark
   Complete" truncate; tab strip is cut off.
4. 🔴 **Pop-out windows** (`AlAiTutor`, `AlChat`) render as shrunken draggable desktop
   windows on phones — wrong pattern; model dropdown clipped; covers bottom nav.
5. 🟡 **Chat room** name truncates to "G..", ~7 header icons crammed, messages are
   full-width grey cards (no bubbles), per-message actions are hover-only.
6. 🟡 **Cross-cutting** tap targets ~36px vs the required 44px; top bar crams 9 icons.

## Approved decisions

- **Pop-outs on mobile** → full-screen slide-up sheet (desktop keeps draggable window).
- **Chat messages** → true chat bubbles (own right / others left), all screen sizes.
- **FAB** → context-aware: hidden on surfaces with their own sticky bottom UI.
- **Scope** → confirmed bugs **plus** a systematic foundation pass (44px targets, fluid
  type, table→card, safe-area insets).

## Architecture

Hybrid: a shared foundation layer + targeted per-surface edits. Three building blocks.

### A. `static/css/mobile.css` (new, loaded once in `base.html`)

Mobile-first foundation. Base rules target small screens; `min-width` queries layer on
desktop. Holds:

- **Tap targets** — interactive controls get a 44×44px minimum hit area on touch
  viewports (`min-height`/`min-width` + padding; icon-dense toolbars use an
  `::after` hit-expander so they don't grow visually).
- **Fluid typography** — `clamp()`-based scale for headings/body (320→1920px).
- **Safe-area insets** — `env(safe-area-inset-*)` padding for bottom nav, sticky
  composers, FAB.
- **Table → card** — `.al-table-cards` helper that stacks rows into labeled cards
  below ~640px (uses `data-label` attributes on cells).
- **`.al-sheet`** — reusable full-screen mobile sheet (slide-up, top close/grabber
  bar, `100dvh`, safe-area aware) used by the pop-outs.
- Full-height surfaces use `100dvh` (not `100vh`) to survive mobile URL-bar resize.

### B. `window.AlViewport` (small JS helper in `base.html`)

`matchMedia('(max-width: 1023px)')` wrapper exposing `AlViewport.isMobile` plus an
`al:viewport-change` event on breakpoint cross. Lets `AlAiTutor`/`AlChat` branch
between desktop-window and mobile-sheet at open time and re-apply on resize/rotation.

### C. Per-surface template edits

Chat bubbles + header overflow menu; lesson/quiz header + tab strip; AI-tutor page
overflow; FAB suppression hooks.

## Per-surface designs

### FAB (context-aware)

- A declarative suppression rule: pages owning a sticky bottom UI set a body/data
  attribute (`data-no-fab` or a body class); `mobile.css` hides `#al-float` below
  1024px when present. Not hardcoded per-URL.
- Sticky composers/bars get bottom safe-area padding so the last action is never
  clipped even where the FAB is shown.
- Browse/dashboard pages: FAB unchanged.

### Chat (`templates/chat/index.html`)

- **Bubbles** — own messages right-aligned with accent tint; others left-aligned with
  avatar; `max-width: ~80%`; rounded; compact sender/time. All sizes.
- **Header overflow** — on mobile the ~7 action icons collapse into a single `⋯` menu;
  room name gets space (no "G.." truncation).
- **Per-message actions** — replace hover-only reveal with a tap-to-open `⋯` per bubble
  (works on touch); keep hover affordance on desktop.
- **Composer/recording bar** — safe-area padding + FAB suppression so Send/Cancel are
  never covered.

### Lesson / quiz player

- The floating `‹☰` nav-pill no longer overlaps the title (title gets padding / pill
  moves into header flow on mobile); long titles wrap/ellipsize.
- Action buttons ("Next", "Mark Complete") wrap to full-width on narrow screens.
- Tab strip becomes horizontally scrollable (momentum + edge fade) instead of cut off.
- FAB suppressed here (covers the "Ask about this lesson" card today).

### AI-Tutor page (`templates/ai_tutor/chat.html`)

- Kill the +73px overflow: the context aside stacks below the chat on mobile instead of
  forcing horizontal scroll.
- Header row wraps; composer textarea gets adequate height.
- The mobile sheet reuses this page's component, so the fix benefits both.

### Pop-outs → full-screen sheets (`ai_tutor.js`, chat window JS + partials)

- `AlAiTutor.open()` / `AlChat.open()` check `AlViewport.isMobile`. On mobile they
  render as a `.al-sheet` (full-screen slide-up, close/grabber bar, no drag/resize
  chrome, safe-area aware). On desktop, the existing draggable window is untouched.
- On resize across the breakpoint, an open surface re-applies the correct mode.

## Testing

- New **`mobile_verify.py`** (Playwright, 390px + 768px passes) asserting: zero
  horizontal overflow on every key surface; no interactive element <44px; FAB not
  overlapping the composer; chat bubbles have own/other alignment; pop-outs are sheets
  on mobile and windows on desktop; no lesson/quiz header title/pill collision.
- Re-run `chat_*_verify.py`, `ai_tutor_verify.py`, `ws_verify.py`, `page_sweep.py` for
  desktop regressions.
- Re-screenshot audited surfaces for before/after.

## Implementation sequence

1. §A foundation (`mobile.css` + `AlViewport`) — everything builds on its tokens.
2. FAB context-awareness.
3. Per-surface passes: chat → lesson/quiz → AI-tutor page → pop-out sheets.
4. Verification suite + regression runs.

## Out of scope

- Backend/API changes (this is presentation-only).
- New native-app packaging (PWA install is already present via `sw.js`).
- Redesign of surfaces that audited clean (quiz body, chat drawer, core shell).
