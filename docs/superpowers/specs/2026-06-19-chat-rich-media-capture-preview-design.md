# Chat — Rich Media Capture & Preview (Sub-project 1)

**Date:** 2026-06-19
**Status:** Approved design, pending implementation plan
**App:** `apps/chat` + `templates/chat/index.html` + new global viewer partial/JS

## Context

`apps/chat` is already a mature Django + Channels chat system. An audit against the
"modern educational collaboration platform" request found that **most requested
features already exist**: multi-file upload, drag-and-drop, image/PDF preview,
edit/delete, reply/pin, reactions, @mention notification, read receipts, typing
indicators, message + file search, history persistence, WebSocket real-time,
RBAC access control, automatic file categorization (`MessageAttachment.kind`), and
an audit log. A virus-scan *seam* exists in `apps/chat/services.py::validate_upload`
but is not wired.

The remaining work was split into four sub-projects (each its own spec → plan →
implementation cycle), to be built in this order:

1. **Rich media capture & preview** ← *this spec*
2. Message power actions (forward, bookmark, @mention autocomplete)
3. AI summaries (documents + conversation)
4. Hardened file security (real virus scanning + storage hardening)

This spec covers **only sub-project 1**.

## Goals

Add the genuinely-missing rich-media capabilities to chat:

1. **In-browser voice messages** — record audio in the composer and send it.
2. **In-browser video messages** — record webcam video in the composer and send it.
3. **Inline-without-leaving-chat preview** for **video, Word, Excel, PowerPoint, CSV**
   (image + PDF preview already exist), via one shared draggable overlay viewer.
4. **Attachment gallery** — a per-room panel listing every shared file, filterable
   by category and name.

## Non-goals

- No new persistence model. Recordings flow through the existing
  `MessageAttachment` pipeline.
- No real virus scanning (sub-project 4).
- No forward/bookmark/mention-autocomplete (sub-project 2).
- No AI summaries (sub-project 3).
- The overlay viewer is built as a reusable global (`window.AlMedia`) but is only
  *wired into chat* in this sub-project.

## Existing building blocks reused

| Capability | Existing asset |
|---|---|
| Upload pipeline | `ChatRoomViewSet.send` → `services.persist_message` → `MessageAttachment` |
| File validation | `services.validate_upload(file, user)` (extension allowlist + per-role MB cap) |
| Categorization | `MessageAttachment.kind` + `services.EXT_KIND` |
| PDF overlay UX | `window.AlPdf` (global, draggable, resizable, Esc, download, pop-out) |
| Word reader | `docx-preview` (`window.docx.renderAsync`), loaded via `_injectScript` in `player.js` |
| PowerPoint reader | `pptx-preview` (`window.pptxPreview`), same loader |
| Dynamic script loader | `_injectScript(url)` pattern in `static/js/lessons/player.js` |
| Allowed extensions | `CHAT_ALLOWED_EXTENSIONS` already includes `webm, ogg, wav, mp4` |

## Design

### A. In-browser recording (frontend, composer)

Two new composer buttons next to the existing 📎 / 😊 / `</>` controls.

**Voice (🎙):**
- `navigator.mediaDevices.getUserMedia({ audio: true })` →
  `MediaRecorder` with `audio/webm;codecs=opus` (fallback `audio/ogg` if unsupported).
- While recording: replace composer with a recording bar — red dot, live `mm:ss`
  timer, **Stop** and **Cancel**.
- Hard cap **5 min** (auto-stop). Configurable client constant.
- On stop: produce a `Blob`, show a playback chip (`<audio controls>` + duration +
  ✕ discard) in the existing `pendingFiles` area as a `File`
  named `voice-message-<ISO>.webm`, `type: audio/webm`.
- Sending reuses the existing `send()` FormData path unchanged.

**Video (🎥):**
- `getUserMedia({ video: true, audio: true })` → live `<video muted autoplay>`
  webcam preview inside a small recording panel above the composer.
- `MediaRecorder` with `video/webm` (codec auto). Recording bar with timer.
- Hard cap **2 min** (auto-stop).
- On stop: playback `<video controls>` preview chip, ✕ to discard / re-record;
  sends as `File` `video-message-<ISO>.webm`, `type: video/webm`.

**Lifecycle / safety:**
- Always stop all `MediaStreamTrack`s on stop, cancel, discard, send, room switch,
  and component teardown (no hanging camera/mic indicator).
- If `getUserMedia` is denied/unavailable: toast "Microphone/camera unavailable"
  and leave the composer untouched.
- Recording is mutually exclusive with editing and only available when
  `canPostHere()` is true.

**Backend touch (the only server change for recording):**
`services.validate_upload` currently derives `kind` from the file *extension* only,
so `EXT_KIND['webm'] == 'video'` would mislabel a recorded **audio** webm as video.
Fix: prefer the uploaded `content_type` prefix when disambiguating:

```python
# in validate_upload, after computing ext / before EXT_KIND lookup
ct = (getattr(file, 'content_type', '') or '').lower()
if ct.startswith('audio/'):
    kind = 'audio'
elif ct.startswith('video/'):
    kind = 'video'
else:
    kind = EXT_KIND.get(ext, 'other')
```

Content-type is still informational only for the size/extension *gates* (extension
allowlist + MB cap are unchanged); it only refines `kind`. No migration.

### B. Shared overlay viewer — `window.AlMedia`

New global component, modeled on `AlPdf`:

- **Files:** `templates/partials/media_viewer.html` (overlay shell) +
  `static/js/al_media_viewer.js?v=1`, both included from `base.html`.
- **API:** `AlMedia.open(url, title, { kind, name, revoke })` where `kind ∈
  {video, doc, sheet, slides, csv}`. PDF stays on `AlPdf`.
- **Shell:** single overlay (`#al-media`, high z-index below modals), draggable
  titlebar, `resize: both`, Esc-to-close, download button, pop-out/maximize —
  same affordances and styling as `AlPdf` (design-system consistent).
- **Renderers (lazy-loaded on first use via an `_injectScript`-style loader):**
  - `video` → native `<video controls>` (no library).
  - `doc` → `docx-preview` (reuse `loadDocxPreview` pattern → `window.docx.renderAsync`).
  - `slides` → `pptx-preview` (reuse `loadPptxPreview` pattern).
  - `sheet` (xlsx/xls) → **SheetJS** `xlsx` (new CDN dep, lazy-loaded) → render
    sheet to an HTML table with a sheet-tab switcher.
  - `csv` → client-side parse (no dependency) → HTML table.
- **Failure handling:** if a library/CDN fails to load or rendering throws, show a
  fallback panel with a download link (mirrors `player.js` doc/slides fallbacks).
- Only one library load per type per session (cached on `window`).

**Chat wiring:** in `templates/chat/index.html`, the non-image attachment card
gains a **View** button for `kind ∈ {video, doc, sheet, slides}` calling
`AlMedia.open(a.url, a.name, { kind: a.kind, name: a.name })`. PDF keeps its
existing `openPdf` (`AlPdf`). Images keep the existing lightbox.

### C. Attachment gallery

**Backend — one new endpoint:**
`GET /api/v1/chat-rooms/<slug>/attachments/` (DRF `@action`, detail, GET).
- Auth: caller must be a member of the room (same gate as `messages`).
- Query params: `kind` (one of the `KIND_*` values, optional), `q` (substring of
  `original_name`, optional), plus the existing limit/`before` cursor convention
  used by `messages`.
- Returns each attachment with enough context to render and locate it:
  `{ id, url, name, kind, size, human_size, content_type, created_at,
     message_id, sender_name }`, newest first.
- Excludes attachments on deleted messages.

**Frontend — gallery panel:**
- New header button **🖼 Files** (next to 🔍 / 📌 / 👥), toggles a right-side panel
  reusing the Members/Search panel pattern (mutually exclusive with them).
- Category filter chips: All, Images, Video, Audio, Docs, Sheets, Slides, Code,
  Archive, Other. A name filter input.
- Grid/list of items: thumbnail for images (→ lightbox), category icon otherwise,
  name + size + sender + date, with **View** (→ `AlMedia`/`AlPdf`/lightbox) and
  **download** actions.
- Loads on open; refetches on filter change.

## Files touched

**New:**
- `templates/partials/media_viewer.html`
- `static/js/al_media_viewer.js`
- `chat_media_verify.py` (repo-root smoke script, `*_verify.py` convention)
- `docs/superpowers/specs/2026-06-19-chat-rich-media-capture-preview-design.md` (this file)

**Modified:**
- `apps/chat/services.py` — `validate_upload` kind disambiguation by content-type.
- `apps/chat/views.py` — new `attachments` action on `ChatRoomViewSet`.
- `apps/chat/serializers.py` — attachment-gallery serializer (if not inlined).
- `templates/base.html` — include the media-viewer partial + script.
- `templates/chat/index.html` — recording UI, View buttons, gallery panel + JS state.

## Testing

- **pytest** (`apps/chat/tests.py` or a new test module):
  - `attachments` endpoint: membership gate (member 200 / non-member 403 / anon 401),
    `kind` filter, `q` filter, deleted-message exclusion, payload shape.
  - `validate_upload`: `audio/webm` content-type → `kind == 'audio'`;
    `video/webm` → `video`; extension fallback unchanged when content-type absent.
- **`chat_media_verify.py`** (Playwright smoke, honors `BASE`/`PASSMARK_BASE` env
  like the other verify scripts): open a room, assert the 🎙/🎥 buttons exist and the
  recording bar appears on click (mock or skip `getUserMedia` where headless can't
  grant it); upload a sample docx/xlsx/csv/mp4 and assert `AlMedia` overlay opens and
  renders a non-empty body; open the 🖼 Files gallery and assert items + filter work.
- Regression: `page_sweep.py` stays green; `manage.py check` clean.

## Risks / notes

- **SheetJS** is a new client dependency (lazy-loaded from CDN). If the CDN is
  unreachable the viewer degrades to a download link — acceptable and consistent
  with existing doc/slides fallbacks.
- Headless browsers cannot grant real `getUserMedia`; the verify script asserts UI
  wiring (buttons + recording-bar state), not actual capture.
- `webm` audio support varies by browser; `audio/ogg` fallback is included.
- Dev server caches templates — **restart `runserver` after `base.html` edits**
  (documented gotcha in project memory).
