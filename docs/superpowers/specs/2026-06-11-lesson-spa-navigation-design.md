# Lesson SPA Navigation — Design (2026-06-11)

## Goal

Make lesson-to-lesson navigation inside the lesson workspace (`/lessons/<uuid>/`)
feel instant: Next / Previous / sidebar clicks swap only the content area,
never reloading the application shell. Modeled on Coursera/Udemy-style players.

## Context

`templates/lessons/player.html` is already a fully client-rendered Alpine
workspace: `lessonPlayer()` fetches `/api/v1/lessons/<id>/` JSON and renders
everything reactively. The *only* full-page behavior left is navigation —
sidebar rows, the dock pill, and the bottom Prev/Next cards are plain
`<a href="/lessons/<id>/">` links.

Child components (videoCtl, pdfReader, notesPanel, discussionPanel,
quizPlayer, assignmentPlayer) initialize from `window.__lesson` /
`window.__cues` in their `x-init`, so a clean *remount* of the workspace
subtree re-initializes everything for a new lesson with no further plumbing.

## Approaches considered

1. **HTMX partial templates** — render server-side partials and swap HTML.
   Rejected: the page is already API-JSON driven; introducing a parallel
   server-rendered partial path duplicates every player feature.
2. **Manual per-component "reload" methods** — teach each child component to
   reset itself on a lesson-change event. Rejected: 6 components × state
   resets is fragile; misses future components.
3. **Client-side swap + keyed remount (chosen)** — `navigateTo(id)` fetches
   lesson JSON (cache-first), updates `lesson`/globals, and bumps a `wsKey`
   that keys a `<template x-for>` wrapper around the workspace body. Alpine
   destroys and recreates the subtree, re-running every child `x-init`.
   Minimal code, automatically covers all current and future content types.

## Design

### Navigation core (`lessonPlayer` in `static/js/lessons/player.js`)

- `navigateTo(id, {push=true})`:
  1. Ignore if same lesson or a newer navigation superseded this one (`_navSeq`).
  2. Snapshot current playback time into the lesson cache (so returning to
     the lesson resumes correctly), then dispatch `lesson-swap` so the media
     player saves progress and tears down its document-level listeners/timers.
  3. Fade out (`swapping=true`, 160 ms CSS transition); show a thin
     indeterminate load bar only if the fetch takes > 250 ms.
  4. Fetch lesson JSON — cache-first (module-level `Map`, 8 entries, 5 min TTL).
  5. Apply: set `lessonId`, `lesson`, `window.__lesson/__cues/__lessonCtx`,
     reset per-lesson UI state (active tab, transcript search, counts),
     bump `wsKey` (remount), open the containing module in the outline,
     close the mobile nav overlay, scroll the content pane to top,
     `history.pushState` + `document.title`, dispatch `lesson-changed`.
  6. Fade in; schedule background prefetch of `next_lesson`/`prev_lesson`.
  - On fetch failure: stay on the current lesson, show a transient error
    notice. URL is only pushed on success.
- `popstate` handler navigates with `push:false`; initial load does a
  `history.replaceState` so Back returns to the first lesson correctly.
- Links keep real `href`s (middle-click / open-in-new-tab still work) and add
  `@click.prevent="navigateTo(...)"`.

### Keyboard shortcuts

- `ArrowLeft` / `ArrowRight` = previous / next lesson — **except** while a
  media player is mounted, where plain arrows keep their established
  seek-±5 s behavior (YouTube convention, already shipped).
- `Alt+ArrowLeft` / `Alt+ArrowRight` always navigate, on every content type.
- Ignored while typing in inputs/textareas/contenteditable.

### State preservation

- AI tutor panel, course outline, theme, and shell live *outside* the keyed
  remount → chat history, scroll, and outline state survive navigation.
- Video progress: saved on `lesson-swap` (plus existing pause/10 s autosave),
  and written back into the client cache so an immediate return resumes
  without waiting for the server round-trip.
- Notes/discussion/quiz/assignment are per-lesson and reload on remount
  (their APIs are always fetched fresh — no staleness).
- AI panel listens for `lesson-changed`: updates its context label and
  re-arms the one-time lesson-context prefix for the next message.

### Listener hygiene (new requirement created by SPA behavior)

`videoCtl` and `pdfReader` register document/window listeners and a save
interval. Each now stores handlers and removes them on the `lesson-swap`
event (fired once per navigation), preventing accumulation across swaps.
`LessonMedia.el` is cleared on teardown so arrow-key routing is correct on
non-media lessons.

### Out of scope

- EPUB / Jupyter / dataset lesson types — not in the data model yet; they
  will inherit SPA behavior automatically once added as content types,
  since all content flows through the same keyed workspace container.
- Offline-first sync beyond the existing offline pill.
- PDF annotation persistence (viewer has no annotation feature yet; page
  position and zoom are per-mount).

## Files

- `static/js/lessons/player.js` — navigation core, prefetch cache, keyboard,
  teardown hooks (bump `?v=4` in template).
- `templates/lessons/player.html` — keyed remount wrapper, link interception,
  fade CSS, load bar, error notice.
- `templates/lessons/_media_stage.html` — intercept quiz-results "Next Lesson".

## Testing

- New `spa_verify.py` (Playwright): marks `window` with a sentinel, navigates
  via dock/bottom/sidebar/keyboard, asserts the sentinel survives (no reload),
  URL updates, content swaps, Back/Forward works, video → text → video swap
  re-mounts the player, prefetch cache hit is instant.
- Re-run `ws_verify.py` end-to-end as the regression gate.
