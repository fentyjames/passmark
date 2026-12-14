# Chat AI Summaries — Design Spec

**Date:** 2026-06-20
**Sub-project:** 3 of 4 in the `/chat/` enhancement (see `2026-06-19-chat-rich-media-capture-preview-design.md` for the parent decomposition).
**Status:** Approved design, ready for implementation plan.

> Not a git repo — "commit" steps in the plan are checkpoint notes only.

## Goal

Add on-demand AI summaries to `/chat/`, covering three sources:
1. **Documents** — summarize a text-bearing attachment (pdf/docx/txt/md).
2. **Conversations** — recap a room's recent discussion ("catch me up since last read" or "recent").
3. **Threads / selections** — summarize one reply thread or a user-picked set of messages.

Summaries are powered by the existing **local Ollama** stack and shown in a **private side-panel** to the requester, with an optional "Share to chat".

## Decisions (locked during brainstorming)

- **Scope:** all three sources (document, conversation, thread/selection).
- **Display:** private side-panel visible only to the requester; optional "Share to chat" button posts it as a normal message.
- **Caching:** **documents only** — a document's summary is stored once (keyed by attachment), reused for everyone, with a Regenerate option. Conversation/thread/selection summaries are computed live and **never stored** (they go stale).
- **Permissions:** any member who can see the room may generate any summary and may regenerate a document summary. Protected by a per-user throttle, not by role.
- **Output format:** summaries are **prose returned as markdown** (rendered with the existing `marked`). No JSON parsing.

## Architecture

```
Frontend (templates/chat/index.html)
  ├─ summary side-panel  (aside, like Saved/Gallery)
  └─ triggers: attachment button · header button · message action · selection mode
        │  POST
        ▼
Chat API (apps/chat/views.py)
  ├─ ChatMessageViewSet.summarize_attachment   (cached; AttachmentSummary)
  └─ ChatRoomViewSet.summarize                 (live; recent/since_read/thread/selection)
        │  calls
        ▼
AI services (ai_tutor/services/summaries.py)
  ├─ summarize_document(text, …)        ── get_ollama_client().generate(...)
  └─ summarize_conversation(messages, …)
        │  text extraction (documents)
        ▼
ai_tutor/services/document_processor.py  (DocumentProcessor.process_file — existing)
```

Each unit is independently testable: the service functions take plain inputs and return markdown (mockable client); the endpoints handle access + caching; the panel is a self-contained Alpine component.

## Component 1 — Summaries service (`ai_tutor/services/summaries.py`)

New module mirroring `flashcards.py`.

```python
SOURCE_CHAR_LIMIT = 12000      # cap document text fed to the model
MAX_MESSAGES = 120             # cap messages fed for a conversation summary
TRANSCRIPT_CHAR_LIMIT = 12000  # cap total conversation transcript chars

class EmptySourceError(ValueError):
    """No text to summarize (→ HTTP 400)."""

def summarize_document(text, *, title='', model=None) -> str
def summarize_conversation(messages, *, mode, model=None) -> str
```

- `summarize_document(text, title='', model=None)`:
  - Strip; if empty → raise `EmptySourceError`.
  - Truncate to `SOURCE_CHAR_LIMIT`; if truncated, tell the model the text was cut.
  - Prompt: produce a short overview paragraph followed by a "Key points" bullet list (and definitions/takeaways where clearly present). Return markdown only, no preamble.
  - `client.generate(prompt=..., model=model, temperature=0.3)`; return `response.content.strip()`.

- `summarize_conversation(messages, mode, model=None)`:
  - `messages`: list of `{'sender_name': str, 'content': str, 'created_at': iso/str}`.
  - Drop empty-content entries; if none → raise `EmptySourceError`.
  - Cap to last `MAX_MESSAGES` and build a `Name: content` transcript trimmed to `TRANSCRIPT_CHAR_LIMIT` (keep the most recent if over budget).
  - Prompt: produce markdown with sections **Overview**, **Key points**, **Decisions**, **Action items**, **Open questions**; omit a section if it has nothing. `mode` lightly tunes the lead-in ("catch-up since the reader was last here" vs "recap of recent discussion").
  - `client.generate(...)`, temperature 0.3; return markdown.

Model-unreachable exceptions (`OllamaConnectionError`/`OllamaTimeoutError`/`OllamaAPIError`/generic) **propagate**; the views map them to 503.

## Component 2 — Data model (`apps/chat/models.py`, migration `0004`)

```python
class AttachmentSummary(models.Model):
    """Cached AI summary of a document attachment (shared across viewers)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attachment = models.OneToOneField(
        MessageAttachment, on_delete=models.CASCADE, related_name='summary')
    summary = models.TextField()                      # markdown
    model = models.CharField(max_length=120, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name='attachment_summaries')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'chat_attachment_summaries'
```

One-to-one on the attachment: cache hit = one lookup; regenerate overwrites the row (`updated_at` moves). Cascades away with the attachment/message.

## Component 3 — API endpoints (`apps/chat/views.py`)

### 3.1 Document — `POST /api/v1/chat-messages/<id>/summarize-attachment/`
`ChatMessageViewSet`, `@action(detail=True, methods=['post'])`, `url_path='summarize-attachment'`.

- `get_object()` already gates room access (404 on no access).
- Body `{ "attachment_id": "<uuid>" }`; resolve against `message.attachments` (404 if not found).
- Reject non-text kinds. In this codebase `EXT_KIND` (`apps/chat/services.py`) collapses `.pdf`→`pdf` and `.docx/.txt/.md`→`doc`, so **summarizable = `kind in ('pdf', 'doc')`** — one exact gate used both client- and server-side. `image/audio/video/sheet/slides/code/archive/other` → 400 `{detail: "This file type can't be summarized."}`. (A legacy binary `.doc` is kind `doc` but unsupported by `DocumentProcessor`; its `ValueError` is caught → 400 "No readable text to summarize.")
- Query `?regenerate=true` (case-insensitive truthy).
- Cache: if `AttachmentSummary` exists and not regenerating → return it with `cached: true`.
- Else: `DocumentProcessor().process_file(attachment.file.path)` → `summarize_document(text, title=original_name, model=...)` → `update_or_create` the row → return `cached: false`.
- `EmptySourceError` / `ValueError` (no extractable text, e.g. scanned PDF) → 400 `{detail: "No readable text to summarize."}`.
- Model offline → 503 `{detail: "The AI is unavailable right now (the local model may be offline)."}`.
- Response `200`: `{ summary, model, cached, created_at, attachment_id, original_name }`.

### 3.2 Conversation/thread/selection — `POST /api/v1/chat-rooms/<slug>/summarize/`
`ChatRoomViewSet`, `@action(detail=True, methods=['post'])`, `url_path='summarize'`.

- `get_object()` gates room access; require membership (or moderator/visibility) consistent with the existing `messages` action.
- Body `{ "mode": "recent" | "since_read" | "thread" | "selection", ... }`:
  - `recent` → last `limit` (default 50, hard-capped at `MAX_MESSAGES`) non-deleted messages, chronological.
  - `since_read` → non-deleted messages with `created_at > membership.last_read_at`; if `last_read_at` is null or nothing newer, fall back to `recent`.
  - `thread` → `{ "message_id": "<uuid>" }`: the root (must be in room) + its `replies` (non-deleted), chronological.
  - `selection` → `{ "message_ids": ["<uuid>", ...] }`: those messages filtered to this room + non-deleted, chronological; cap length.
- Build `[{sender_name, content, created_at}]` (reuse the display-name helper used by `message_payload`).
- Empty after gathering → 400 `{detail: "Nothing to summarize."}` (or "Nothing new to summarize." for since_read).
- `summarize_conversation(messages, mode=mode)` → return; **not stored**.
- Model offline → 503. Response `200`: `{ summary, model, mode, message_count }`.

### 3.3 Shared concerns
- **Share to chat** reuses the existing `create_message` path from the client (a normal message, body prefixed `✨ **Summary**\n\n…`). No new endpoint.
- **Throttle:** both actions use a DRF scoped throttle `ai_summary` (e.g. `20/min` per user) registered in REST_FRAMEWORK `DEFAULT_THROTTLE_RATES`; 429 → `{detail: ...}`.
- `display-name` reuse: import/extract the existing `_display_name` helper from `apps/chat/services.py`.

## Component 4 — Frontend (`templates/chat/index.html`)

### 4.1 Summary side-panel
A new `<aside x-show="summaryOpen" x-cloak>` matching the Saved/Gallery aside styling:
- Header: title (`summaryTitle`, e.g. "Summary · report.pdf" or "Conversation recap").
- Body: loading spinner while `summaryLoading`; otherwise the markdown rendered via `marked.parse(summaryMarkdown)` inside a prose container; error state with a Retry button when `summaryError`.
- Footer buttons: **✨ Share to chat** (`shareSummary()`), **⧉ Copy** (`copyText`), **↻ Regenerate** (only when `summarySource.type === 'doc'`), **✕ Close**.

State added to `chatApp()`:
```js
summaryOpen: false, summaryLoading: false, summaryError: '',
summaryTitle: '', summaryMarkdown: '',
summarySource: null,   // {type:'doc', messageId, attachmentId, name} | {type:'convo', mode, ...}
selectMode: false, selectedIds: [],   // selection mode
```
Reset all of the above in `openRoom`.

### 4.2 Triggers
- **Document:** a `✨ Summarize` button on attachment cards whose `kind` is `pdf` or `doc` → `summarizeAttachment(m, att)`.
- **Conversation:** a `✨` button in the room header → opens the panel showing a small mode toggle: **Catch me up (since last read)** and **Recent (last 50)**; choosing one calls `summarizeConversation(mode)`.
- **Thread:** a `✨ Summarize thread` button in the message hover-toolbar, shown only when the message has replies (`m.reply_count > 0` or equivalent existing flag) → `summarizeThread(m)`.
- **Selection:** a **Select** toggle in the header enables `selectMode`; checkboxes render on message rows; a floating bar shows "Summarize N selected" → `summarizeSelection()`; Esc/Clear exits.

### 4.3 Shared client helper
```js
async runSummary({ url, body, title, source }) {
  this.summaryOpen = true; this.summaryLoading = true;
  this.summaryError = ''; this.summaryMarkdown = '';
  this.summaryTitle = title; this.summarySource = source;
  const res = await Auth.apiFetch(url, { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
  // 200 → summaryMarkdown = data.summary; 400/503/429 → summaryError = friendly text
  this.summaryLoading = false;
}
```
`shareSummary()` posts `✨ **Summary**\n\n${summaryMarkdown}` via the normal send path into the active room and toasts confirmation. `regenerateSummary()` re-calls the document URL with `?regenerate=true`.

## Error handling summary

| Condition | HTTP | User sees |
|---|---|---|
| Model offline / timeout | 503 | Panel error + Retry |
| No extractable text (scanned PDF) | 400 | "No readable text to summarize." |
| Unsupported attachment kind | 400 | (button hidden; rare direct hit) toast |
| Empty conversation/since-read range | 400 | "Nothing (new) to summarize." |
| No room access / attachment not in message | 404 | toast |
| Throttle exceeded | 429 | "Slow down — too many summaries." |

Frontend guards double-submit via `summaryLoading`; panel resets on room switch.

## Testing

- **Service unit tests** (mock `get_ollama_client`): `summarize_document`/`summarize_conversation` include the source text in the prompt, pass markdown through, and raise `EmptySourceError` on empty input.
- **API tests** (`apps/chat/tests.py`, mock the `summaries` functions for determinism):
  - document: cache miss stores a row; cache hit returns `cached:true` with no second model call; `?regenerate=true` overwrites; unsupported kind → 400; outsider → 404.
  - conversation: each mode (recent/since_read/thread/selection) returns a summary; empty range → 400; outsider → 404.
- **Smoke verify** `chat_summary_verify.py` (Playwright, **LIVE Ollama**; honors `BASE`/`PASSMARK_BASE`, login `admin@passmark.online`): upload/seed a text document → Summarize → panel renders non-empty markdown → Share to chat posts a message → Regenerate re-runs; header Summarize → conversation recap renders; no unexpected console errors.
- **Regression:** `manage.py test apps.chat.tests`, `chat_media_verify.py`, `chat_power_verify.py`, `page_sweep.py`, `manage.py check`.

## Out of scope (YAGNI)

- Map-reduce summarization for very large documents (we truncate + note it).
- Caching conversation/thread/selection summaries.
- Summarizing images/audio/video (no OCR/ASR in this sub-project).
- Auto-summaries (everything is on demand).
- Streaming token output (single response; spinner while waiting).

## Known constraints / gotchas

- Dev server **caches templates** — restart runserver (or use a throwaway `--noreload` port) after `index.html` edits. JS in this file is inline, so the template-cache restart is mandatory.
- Use `venv/Scripts/python.exe` for `manage.py` (system Python lacks `drf_yasg`).
- `window.Auth` is undefined inside `page.evaluate` (classic-script bareword const) — don't reference it from injected test JS.
- msg-actions toolbar is `opacity:0` until row hover — hover the row or click with `force=True` in tests.
- Default Ollama model `qwen2.5-coder:7b`; `OLLAMA_TIMEOUT` is generous (300s) — a long document summary can take seconds.
