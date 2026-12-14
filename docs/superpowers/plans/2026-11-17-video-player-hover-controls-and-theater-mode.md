# Video Player Hover Controls & Theater Mode Implementation Plan

## Problem & Goal
Currently, the lesson video player (`#vc-shell`) has its controls bar (`.vc-bar`, containing `.vc-progress` and `.vc-row`) continuously visible on desktop/tablets and static on phones.
We need:
1. **Hover-to-reveal controls**: Controls hide when playing and inactive; reveal smoothly on hover or pointer movement over the video player shell. In fullscreen mode ("full mode"), controls hide and only show when hovered/interacting. Controls must stay visible when paused, scrubbing, or when a dropdown menu is open.
2. **Theater mode**: A toggle button in `.vc-row` and `T` / `t` keyboard shortcut to switch between Theater mode and Normal mode. In Theater mode, the video expands large across the stage/container with cinematic height, while all other background sections of the page (sticky header, tabs, notes, discussion, transcript) remain visible and accessible.
3. **Small screens & mobile/tablets support**: Smooth touch/tap interaction, maintaining touch target requirements (>= 44px) and layout compatibility without breaking existing mobile learning layout guards.
4. **Theme adaptation**: Video stage and controls adapt to dark theme even in light/bright themes.
5. **Full layout integration**: In theater mode, collapse top nav (`#al-topnav`), course nav (`.lp-nav`), backdrop (`.lp-backdrop`), and main sidebar (`#al-sidebar`), zeroing `--rail-col: 0px` so the video window expands to 100% of the display width.

---

## Tasks & Status

### Task 1: Write Automated Verification Tests (Completed ✅)
**Files:**
- Created `tests/test_video_theater_and_controls.py`
- Verified against `tests/test_mobile_learning_layout.py`

**Steps completed:**
1. Defined tests verifying:
   - Theater toggle button in `templates/lessons/_media_stage.html` with `vc-btn vc-sec`, `toggleTheater()`, tooltip and accessible name.
   - Shortcut key `t` / `T` and `Escape` handled in `static/js/lessons/player.js` `onKey(e)`.
   - `videoCtl()` properties and methods (`theaterMode`, `controlsVisible`, `toggleTheater`, `showControls`, `scheduleHide`).
   - CSS rules in `templates/lessons/player.html` for `.vstage-theater`, `.vc-theater`, hover transitions for `.vc-bar`, and fullscreen hover rules.
   - Rail zeroing `--rail-col: 0px !important`, `#al-main` grid expansion `grid-column: 1 / -1 !important`, and edge-to-edge frame expansion `max-height: min(85vh, 880px)`.
2. All 12 tests passing.

### Task 2: Implement Controller State & Shortcuts in `player.js` (Completed ✅)
**Files:**
- `static/js/lessons/player.js`

**Steps completed:**
1. Added `theaterMode: false`, `controlsVisible: true`, `_hideTimer: null`, `_scrubbing: false` to `videoCtl()`.
2. Added `theaterMode: false` to `lessonPlayer()` and wired `al:theater-toggle` event listener to collapse/restore sidebar state.
3. Implemented:
   - `toggleTheater()`: toggles `this.theaterMode = !this.theaterMode`, toggles `.lesson-theater` on `<html>`, toggles `.vstage-theater` on `#vc-stage`, and dispatches `al:theater-toggle`.
   - `showControls()`: sets `controlsVisible = true` and calls `scheduleHide()`.
   - `scheduleHide()`: sets a timeout (2500ms) to set `controlsVisible = false` if playing, not paused, not scrubbing, and menus are closed.
   - `onPointerMove()` / `onPointerLeave()` / `onVideoClick()` / `onFocusOut(e)` methods.
4. Updated `onKey(e)`:
   - Added handler for `k === 't' || k === 'T'` calling `this.toggleTheater(); handled();`.
   - Added handler for `k === 'Escape' && this.theaterMode` calling `this.toggleTheater(); handled();`.
5. Added cleanup removing `.lesson-theater` on `_onSwap`.

### Task 3: Update Template Markup & Theater Button in `_media_stage.html` (Completed ✅)
**Files:**
- `templates/lessons/_media_stage.html`

**Steps completed:**
1. Bound `:class="(transcriptSideBySide() ? 'vstage-split ' : '') + (lesson.content_type === 'audio' ? 'vstage-audio' : '') + (theaterMode ? 'vstage-theater ' : '')"` to `div#vc-stage`.
2. Bound `:class="[lesson.content_type === 'audio' || audioOnly ? 'vc-audio' : '', theaterMode ? 'vc-theater' : '', !controlsVisible && playing ? 'vc-controls-hidden' : '']"` to `#vc-shell`.
3. Added `@pointerenter="showControls()"`, `@pointermove="onPointerMove()"`, `@pointerleave="onPointerLeave()"`, `@focusin="showControls()"`, `@focusout="onFocusOut($event)"` to `#vc-shell`.
4. Added Theater Mode button in `.vc-row` before the fullscreen button:
   - `class="vc-btn vc-sec"`
   - `x-show="lesson.content_type === 'video' && !audioOnly && !isFull"`
   - `@click="toggleTheater()"`
   - Accessible labels & tooltip `"Theater mode (t)"` / `"Default view (t)"`.
   - SVG theater mode icon.

### Task 4: Implement Styling for Hover Controls & Theater Mode in `player.html` and `base.html` (Completed ✅)
**Files:**
- `templates/lessons/player.html`
- `templates/base.html`

**Steps completed:**
1. Added CSS rules for `.vc-bar` hover & idle auto-hide:
   - Transitions for `opacity` and `transform`.
   - `.vc-shell:not(.vc-audio).vc-controls-hidden .vc-bar`: `opacity: 0 !important; pointer-events: none !important; transform: translateY(6px) !important;`.
   - `.vc-shell:not(.vc-audio):hover .vc-bar`, `:focus-within .vc-bar`: `opacity: 1; pointer-events: auto; transform: none;`.
   - Fullscreen rules: `.vc-shell:fullscreen.vc-controls-hidden .vc-bar`, showing on hover/focus-within.
   - Cursor hiding `cursor: none` on `#vc-shell` and `.vc-media` when controls are hidden.
2. Added CSS rules for Dark Theme in light/bright/children/elderly modes for `.vstage:not(.vstage-audio)`, `.vstage-tr`, and `.vc-quality-menu`.
3. Added CSS rules for Theater Mode:
   - Zeroes out `--rail-col: 0px !important` and `--ctx-col: 0px !important`.
   - Hides top nav (`#al-topnav`, `nav.fixed.top-0`), main sidebar (`#al-sidebar`), course nav (`.lp-nav`), backdrop (`.lp-backdrop`), and footer (`footer`).
   - Sets `body { grid-template-columns: minmax(0, 1fr) !important; padding-top: 0 !important; }`.
   - Spans `#al-main { grid-column: 1 / -1 !important; width: 100% !important; margin: 0 !important; padding: 0 !important; }`.
   - Expands `.vstage-theater` full width with `margin-inline: calc(-1 * var(--lp-pad))` and `.vc-media` up to `max-height: min(85vh, 880px) !important`.
   - Keeps other sections (workspace tabs, discussions, notes, overview, and prev/next links) visible below the video in theater dark palette (`#06090e`).
4. Preserved all mobile layout rules tested by `test_mobile_learning_layout.py`.

### Task 5: Verification & Regressions (Completed ✅)
**Results:**
- `pytest tests/test_video_theater_and_controls.py tests/test_mobile_learning_layout.py` -> 33 passed in 0.56s.
