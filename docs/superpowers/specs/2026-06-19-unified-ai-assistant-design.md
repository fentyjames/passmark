# Unified AI Assistant + Learning-Space Polish — Design

**Date:** 2026-06-19
**Status:** Implemented (2026-06-19) — see "Implementation outcome" below

## Problem

The platform has **four independent AI-chat surfaces**, each with its own
session and its own copy of the send/tools/voice logic:

1. **Global pop-out window** — `static/js/ai_tutor.js` (`alAiTutorWindow()`) +
   `templates/partials/ai_tutor_window.html`. Full-featured. Mounted on every
   page via `base.html`.
2. **`/ai-tutor/` page** — `aiChat()` in `templates/ai_tutor/chat.html`. Brought
   to "full window parity" previously.
3. **Context-panel "Assistant" tab** — `contextPanel().aiSend()` in
   `templates/partials/context_panel.html`. Minimal: spins up its own separate
   "Quick assistant — <date>" session, no history/tools/voice/markdown.
4. **Lesson player floating panel** — `aiChatPanel()` in
   `static/js/lessons/player.js`, markup in `templates/lessons/player.html`
   ("Ask AI Tutor" FAB). Its own session + lesson-context attach. On a lesson
   page this means **two** floating AI chats (this one *and* the global pop-out).

Consequences: inconsistent capabilities, separate conversation histories, no
shared memory/voice/settings, and visible duplication on lesson pages.

Separately, requirement #1 (auto-collapse the sidebar on learning surfaces) is
**partially built**: `appShell._learnPath()` in `base.html` already collapses on
`/lessons/...` and `/courses/<slug>/`.

## Goals

1. Auto-collapse the left sidebar on all learning surfaces (courses, lessons,
   content modes) to maximize learning space.
2. Make the AI pop-out persistent across navigation: same conversation, context,
   and state; only an explicit close dismisses it.
3. Eliminate the functional duplication between the global pop-out and the
   lesson "Ask AI Tutor" panel — merge into one unified experience.
4. Upgrade the context-panel Assistant tab to full AI-Tutor parity, sharing the
   same engine, memory, settings, voice, and history.
5. A single, synchronized AI experience across every entry point.

## Architecture — one shared engine: `window.AlAi`

New module `static/js/al_ai.js` exposes a singleton `window.AlAi`, following the
existing `AlTTS` / `AlPdf` conventions. It is the **single source of truth** for
AI conversation state; every UI surface is a thin view over it.

### State (canonical)
- `sessionId` — active server chat-session id
- `messages[]` — decorated message objects (`{id, role, content, html, created_at}`)
- `sessions[]` — recent sessions for the history switcher
- `model` — selected model (mirrors `localStorage['al_ai_model']`)
- `thinking` — request in flight
- `lessonCtx` — mirror of `window.__lessonCtx`

### Methods
- Session: `loadLatest()`, `loadSessions()`, `newChat()`, `switchSession(id)`,
  `rename(id,title)`, `deleteSession(id)`
- Chat: `send(text)`, `applyTool(kind)` (summarize/simpler/example/quiz),
  `translateLast(lang)`, `explainText(text)`, `askAboutLesson()`
- Util: `renderMd(text)`, `exportChat()`, `setModel(m)`

### Persistence & memory
- Conversation history stays **server-backed** via the existing
  `/api/ai-tutor/chat-sessions/` endpoints — **no API or migration changes**.
- Active `sessionId`, the selected `model`, and the unsent `draft` are persisted
  to `localStorage` (keys `al_ai_session`, `al_ai_model`, `al_ai_draft`) so they
  survive page reloads. The pop-out open-state persists under `al_ai_open` and
  its geometry under `al_ai_win`.
- Voice/TTS continues through the existing shared `window.AlTTS`.
- A one-time, per-session lesson-context injection is gated by an internal
  `_lessonCtxSent` flag, re-armed on `lesson-changed` / `lesson-swap`.

### Live synchronization
- Emits `al:ai-change` (a same-document `CustomEvent`) whenever `messages`,
  `sessionId`, `sessions`, or `thinking` change. Same-doc views re-render from
  this (the `storage` event does **not** fire in the same document — this mirrors
  the existing `al:tts-change` pattern).
- Listens to `storage` for `al_ai_session` / `al_ai_model` to sync across tabs.

## Per-requirement implementation

### #1 — Sidebar auto-collapse (broadened)
Extend `appShell._learnPath(p)` in `base.html` to also match content modes:
`/studio/`, `/labs/`, presentation present-mode, and full-screen content
viewers, in addition to the current `/lessons/` and `/courses/<slug>/`. Preserve
the current behavior of respecting a manual toggle for the rest of the session
(`sessionStorage['al-learn-sidebar-user']`).

### #2 — Persistent pop-out across navigation
- Persist the window `open` flag to `localStorage['al_ai_open']` (geometry is
  already persisted under `al_ai_win`).
- On each page load, if `open` was true, auto-`show()` the window. `AlAi`
  restores the same active session (history/context preserved) and the unsent
  draft. Only `hide()`/explicit close clears `al_ai_open`.
- Approach is "persist & auto-restore" for the Django MPA — a brief re-render on
  navigation, but state/history/context all preserved.

### #3 — Eliminate the lesson-panel duplicate
- Remove `aiChatPanel()` from `player.js` and its floating-panel markup +
  associated CSS in `player.html`.
- Repoint the lesson "Ask AI Tutor" FAB to `AlAiTutor.open()`.
- Lesson context continues to flow via `window.__lessonCtx`; `AlAi` auto-attaches
  it (existing `lesson-changed` / `lesson-swap` events drive `AlAi.lessonCtx`).

### #4 — Context-panel Assistant tab → full parity
Rewrite the Assistant section of `context_panel.html` (`contextPanel`) from the
minimal quick-chat into a thin `AlAi` view: shared active session, markdown
replies, history switcher, study tools, translate, voice picker + read-aloud.
Remove the separate "Quick assistant" session creation in `aiSend()`.

### #5 — Unified, synchronized experience
The pop-out window, `/ai-tutor/` page, context-panel tab, and lesson FAB all
read/write the same `AlAi` state and re-render on `al:ai-change`. Typing in one
surface appears in all; switching sessions in one switches all.

## Surfaces as thin views

- **Pop-out window** (`ai_tutor.js`): keeps geometry/drag/resize/voice-panel UI
  local; delegates all chat/session/tools to `AlAi`; re-renders on `al:ai-change`.
- **`/ai-tutor/` page** (`chat.html`): repointed to consume `AlAi` for state
  (live-synced) rather than rewritten; keeps its richer page layout.
- **Context-panel tab** (`context_panel.html`): rebuilt as an `AlAi` view.
- **Lesson FAB** (`player.html`): launcher for the unified window.

## Scope / risk

- New file: `static/js/al_ai.js`.
- Refactor: `ai_tutor.js`, `context_panel.html`, `player.js` + `player.html`,
  `chat.html`, and `_learnPath()` in `base.html`.
- **No backend, API, or migration changes.**
- Each surface is independently testable; extend the existing
  `ai_tutor_verify.py` smoke suite + `page_sweep.py`.

## Testing

- Unit-ish smoke via Playwright (`ai_tutor_verify.py`): live `AlAi` send,
  cross-surface sync (type in window → appears in context tab), session switch
  propagation, persistence across a navigation, lesson FAB opens the unified
  window with lesson context, sidebar auto-collapse on each broadened route.
- `page_sweep.py` stays green (no new routes).

## Implementation outcome

Shipped 2026-06-19. All five requirements delivered with **no backend, API, or
migration changes**.

### Files
- **New:** `static/js/al_ai.js` (`window.AlAi` — the shared engine; loaded in
  `base.html` between `al_tts.js?v=2` and `ai_tutor.js?v=8`).
- **Refactored to thin views:** `static/js/ai_tutor.js` (pop-out window),
  `templates/ai_tutor/chat.html` (`aiChat()`), `templates/partials/context_panel.html`
  (`contextPanel()` Assistant tab — brought to full parity).
- **Duplication removed:** `aiChatPanel()` + the floating-panel markup/CSS deleted
  from `static/js/lessons/player.js` and `templates/lessons/player.html`;
  `lessonPlayer.askAI()` now calls `AlAiTutor.open()` + `AlAi.send(q, {withLesson:true})`.
  `player.js` bumped `?v=14 → ?v=15` (in `player.html`, `dashboard/index.html`,
  `courses/detail.html`).
- **Sidebar:** `appShell._learnPath()` in `base.html` broadened to `/lessons/`,
  individual `/courses/<slug>/` (catalog `/courses/` excluded), `/studio/`,
  `/labs/`, `/present/`.
- **Cache hygiene:** service worker cache bumped `passmark-v4 → v5`
  (`templates/sw.js`) so clients purge stale `base.html` / JS on next load.

### Verification (all green)
- `ai_tutor_verify.py` — **45/45** (window + page: persistence across navigation,
  drag/resize, geometry restore, copy, history/new/switch/export, study tools,
  translate, explain-selection, lesson context, and full TTS voice sync).
- **New** `context_panel_verify.py` — **16/16** (Assistant-tab parity: shared
  engine, control bar, markdown replies + copy, tools/translate/selection/lesson,
  New clears the shared conversation, voice cards).
- `page_sweep.py` — **25/25**; `manage.py check` — 0 issues.

### Gotchas worth keeping
- `AlAi.send()` gates on the **shared** `AlAi.state.thinking`, not a view's
  mirror — a still-generating live-Ollama reply blocks the next crafted prompt.
  Tests must reset `AlAi.state.thinking` (not just the view).
- `translateLast()` / `exportChat()` read `AlAi.state.messages`, so any test
  "seed assistant" must push to the engine and emit `al:ai-change`.
- Playwright persistent profiles carry `al_ai_win` / `al_ai_open` across runs —
  clear them after setting tokens or drag/resize thresholds fail.
- The context panel is in the DOM even when collapsed off-screen — drive
  `appShell.toggleContext()` + `setTab('ai')` via the component, not Playwright
  visibility.
- The dev server **caches templates** (`base.html`, `sw.js`): restart runserver
  after editing them (versioned static JS refreshes via `?v=`).
