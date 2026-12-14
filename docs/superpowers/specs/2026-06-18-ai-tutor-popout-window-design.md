# AI Tutor Pop-out Window + Page Polish — Design

**Date:** 2026-06-18
**Status:** Approved (pending spec review)
**Scope:** Frontend only. Reuses existing AI Tutor API; no new backend endpoints, no migrations.

## Goal

Turn the AI Tutor into a **global, draggable, resizable pop-out chat window** that can be
opened from any page, and **polish** the existing `/ai-tutor/` full page (markdown replies,
avatars, refined bubbles) without changing its data flow.

This mirrors two patterns already in the codebase:
- `AlPdf` (`static/js/pdf_viewer.js` + `templates/partials/pdf_viewer.html`) — a global,
  self-contained, draggable pop-out registered once in `base.html` and exposed on `window`.
- `marked` (loaded via CDN in `templates/lessons/player.html`) — the established markdown renderer.

## Out of Scope (YAGNI)

- The lessons-page AI **context panel** stays untouched.
- No new backend endpoints — the window and the page both use the existing
  `/api/ai-tutor/chat-sessions/` API.
- No response streaming (current API returns a single response object).
- No multi-window / multi-session management UI.

## Architecture

### Component 1 — `AlAiTutor` (global pop-out)

**Files:**
- `static/js/ai_tutor.js` — new. Self-contained module, mostly vanilla JS (matches `AlPdf`).
- `templates/partials/ai_tutor_window.html` — new. The window shell markup + the floating
  launch button. Included once near the end of `templates/base.html`, like `pdf_viewer.html`.

**Public interface (on `window`):**
- `AlAiTutor.open()` — show the window (creating/restoring position & size).
- `AlAiTutor.close()` — hide the window. State (messages, session) is retained in memory.
- `AlAiTutor.toggle()` — open if closed, close if open.

**Window shell behavior:**
- A **floating card** (not a full-screen overlay), default ~380×560px, anchored bottom-right
  on first open.
- **Draggable** by its titlebar (pointer events; clamped to viewport so it can't be lost
  off-screen).
- **Resizable** from the bottom-right corner (CSS `resize: both` plus an explicit corner
  handle for discoverability), with a sensible min size.
- Title-bar controls: **minimize** (collapse to titlebar), **maximize/restore**, **close**.
- Position + size + minimized state persist in `localStorage` under key `al_ai_win`.
  On open, restore and re-clamp to the current viewport.
- `z-index` sits just **below** the PDF viewer (`AlPdf` is `z-480`) so an opened PDF wins;
  proposed `z-470`.
- `Esc` closes the window only when it (not the PDF viewer) is the topmost surface.

**Chat behavior (reused logic, shared session):**
- Loads the latest chat session via `GET /api/ai-tutor/chat-sessions/?page_size=1`, then its
  messages — **identical** to the page, so the window and page share one conversation.
- Sends via `POST /api/ai-tutor/chat-sessions/<id>/send_message/` (creating a session first if
  none exists), passing the selected `model`.
- Model picker (same source: `GET /api/ai-tutor/models/`, filters out `embed`), persisted to
  the existing `localStorage` key `al_ai_model` so page and window stay in sync.
- Assistant replies rendered through `marked.parse(...)` with code blocks; user messages remain
  plain text. A copy-to-clipboard affordance on code blocks.
- Typing indicator while awaiting a reply; graceful error bubble if the request fails.

### Component 2 — Launch points

- **Floating 🤖 button** appended to the existing `#al-float` cluster (bottom-right) in
  `base.html`, present on every page. Calls `AlAiTutor.toggle()`. The existing Help/context
  button is **not** modified. A keyboard shortcut (proposed `Alt+A`) also toggles it; chosen to
  avoid clashing with the existing `Ctrl+K` palette and lesson `Alt+←/→` nav.
- **"⤢ Open as window" button** in the `/ai-tutor/` page header, calling `AlAiTutor.open()`.

### Component 3 — `/ai-tutor/` page polish

File: `templates/ai_tutor/chat.html` (page-local `aiChat()` Alpine component).

- Render assistant replies with `marked` (load the same CDN `<script>` the lessons page uses);
  add a small prose stylesheet scope so headings/lists/code render cleanly inside bubbles.
- Add **role avatars** (AI mark vs. user), refine bubble corners/spacing/timestamps.
- Smoother typing indicator and a more polished empty/suggestions state.
- **Keep** the existing data flow, model-picker logic, session/history loading, and scroll
  behavior unchanged.
- Add the "⤢ Open as window" header button.

Shared visual concern: both the page bubbles and the window bubbles should use the same
markdown-prose styling. Define it once (a small CSS block) and apply in both places to avoid
divergence.

## Data Flow

```
Float 🤖 / "Open as window"  ->  AlAiTutor.open()
AlAiTutor (and the page) -> GET  /api/ai-tutor/chat-sessions/?page_size=1   (latest session)
                          -> GET  /api/ai-tutor/chat-sessions/<id>/messages/ (history)
User sends                -> POST /api/ai-tutor/chat-sessions/<id>/send_message/ {message, model}
Models                    -> GET  /api/ai-tutor/models/
```

Both surfaces read/write the same session, so a conversation continued in the window is visible
on the page after reload, and vice-versa.

## Error Handling

- Network/AI failure on send -> an inline error bubble ("Sorry, I encountered an error…"),
  matching the page's current behavior; input is re-enabled.
- Missing/empty model list -> picker hidden, send still works with the server default.
- `localStorage` parse failure for `al_ai_win` -> fall back to default position/size.
- Drag/resize clamp ensures the window can never be dragged fully off-screen or sized to 0.

## Testing / Verification

New `ai_tutor_verify.py` (Playwright smoke test, following the existing `*_verify.py` convention
and honoring the `BASE`/`PASSMARK_BASE` env used by other smoke scripts):

1. `/ai-tutor/` page loads; header shows the "Open as window" button.
2. Floating 🤖 button is present on a non-tutor page (e.g. dashboard); clicking it opens the
   window.
3. **Drag**: titlebar drag changes the window's `left/top`.
4. **Resize**: corner resize changes the window's `width/height`.
5. **Persistence**: reload -> window reopens at the saved position/size.
6. **Message round-trip**: send a prompt; assert an assistant bubble appears (live Ollama runs
   on this PC). If AI is down, assert the graceful error bubble instead — test passes either way.

Existing `page_sweep.py` must stay green (no new routes are added; both artifacts are partial +
static asset).

## Files Touched

| File | Change |
|------|--------|
| `static/js/ai_tutor.js` | **new** — `AlAiTutor` module (window shell + chat) |
| `templates/partials/ai_tutor_window.html` | **new** — window markup + float button |
| `templates/base.html` | include the partial + `marked` CDN + `ai_tutor.js`; add 🤖 to `#al-float` |
| `templates/ai_tutor/chat.html` | polish bubbles/avatars/markdown; add "Open as window" button |
| `ai_tutor_verify.py` | **new** — Playwright smoke test |

## Open Decisions (defaults chosen, easy to change)

- Toggle shortcut: `Alt+A` (avoids `Ctrl+K` palette and lesson nav).
- Default window size: 380×560, bottom-right.
- `z-index`: 470 (below `AlPdf` 480).
