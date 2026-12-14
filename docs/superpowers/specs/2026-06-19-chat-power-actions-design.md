# Chat Message Power Actions — Design Spec

**Date:** 2026-06-19
**Sub-project:** 2 of 4 in the chat collaboration upgrade (see
`2026-06-19-chat-rich-media-capture-preview-design.md` for sub-project 1).

## Goal

Add four message-level "power actions" to the `/chat/` experience that exist in
modern collaboration tools but are missing here:

1. **Forward** a message (with its attachments) into any other room the user can
   post to.
2. **Bookmark / Save** a message for later, with a cross-room "Saved" panel.
3. **Copy** a message's text to the clipboard.
4. **@mention autocomplete** — a typeahead in the composer over the current
   room's members.

The chat system is already mature (multi-file upload, image/PDF/media preview,
edit/delete, reply/quote, pin, reactions, read receipts, typing, search,
WebSockets, RBAC, audit log, @mention *notification*). This sub-project layers
power actions on top without disturbing those flows.

## Scope (YAGNI)

In scope: the four features above, server endpoints + models for forward and
bookmark, frontend wiring, tests.

Explicitly **out of scope**: forwarding to users outside a room (no DM-creation
side effects), bulk/multi-select forward, folders/tags on saved messages,
mention autocomplete that hits a new server endpoint (the member list is already
loaded per room), and cross-instance forward provenance chains beyond one hop.

## Data Model

Migration `apps/chat/migrations/0003_*`:

### `RoomMessage.forwarded_from`
A nullable self-referential FK recording one hop of provenance:

```python
forwarded_from = models.ForeignKey(
    'self', on_delete=models.SET_NULL, null=True, blank=True,
    related_name='forwards',
)
```

When A is forwarded to create B, `B.forwarded_from = A`. If A is later deleted,
the FK nulls and B simply loses its "Forwarded from …" label. Only one hop is
stored — forwarding B sets `C.forwarded_from = B` (not A); the UI shows the
immediate source name, which is sufficient.

### `SavedMessage` (new model)
Per-user bookmark. A message can be saved by many users; each (user, message)
pair is unique.

```python
class SavedMessage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='saved_messages')
    message = models.ForeignKey(RoomMessage, on_delete=models.CASCADE,
                                related_name='saved_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'chat_saved_messages'
        unique_together = ['user', 'message']
        ordering = ['-created_at']
```

No new audit actions are required; forward reuses the existing `'send'` action
(it *is* a send). Bookmarking is a private, per-user act and is not audited.

## Services (`apps/chat/services.py`)

### `forward_message(source, sender, target_room) -> RoomMessage`
The one write path for forwards. Mirrors `create_message`'s fan-out:

- Creates a new `RoomMessage` in `target_room` with `sender=sender`,
  `content=source.content`, `message_type=source.message_type`,
  `forwarded_from=source`, and `link_url`/`link_label` copied.
- Copies each `MessageAttachment` by **referencing the same stored file path**
  (`MessageAttachment(file=src_att.file.name, …)`) — no byte re-upload, no
  duplicate storage, attachments already passed validation when first uploaded.
- Bumps `target_room.updated_at`, logs `'send'`, then `ws_send_room` +
  `message_side_effects` exactly like a normal send (so the target room's
  members get the live message and sidebar ping; @mentions in copied content
  re-fire for the *target* room's members).

Permission checks live in the view, not the service.

### `message_payload` addition
Add a `forwarded_from` key:

```python
'forwarded_from': (
    {'sender_name': _display_name(message.forwarded_from.sender)}
    if message.forwarded_from_id and message.forwarded_from
       and not message.forwarded_from.is_deleted
    else None
),
```

`is_saved` is **not** put in the shared payload (it is per-viewer). Instead the
`messages` list view annotates each returned payload with `is_saved` for the
requesting user (see below), and `saved`/`bookmark` responses carry the flag.

## REST Endpoints (`ChatMessageViewSet`, a `GenericViewSet` over `RoomMessage`)

`get_object()` already enforces that the requester can see the message's room.

### `POST /api/v1/chat-messages/<id>/forward/`
Body: `{"room_slug": "..."}` (accept `room_id` too).
- Reject if `source.is_deleted` → 400.
- Resolve target room from the slug; 404 if not found.
- Require the requester is a member who `can_post(target_room)` → else 403
  (auto-join is **not** done for forward; you forward into rooms you're in).
- Call `forward_message`; return the new message payload (`201`).

### `POST /api/v1/chat-messages/<id>/bookmark/`
Toggle. If a `SavedMessage(user, message)` exists, delete it; else create it.
Returns `{"saved": true|false}`.

### `GET /api/v1/chat-messages/saved/` (detail=False)
The requester's saved messages across all rooms they can still see, newest
first. Excludes deleted messages and messages in rooms no longer visible.
Optional `?q=` filters on content (icontains). Each item is the standard
`message_payload` plus `room_name` and `room_slug` (already in payload) and
`is_saved: true`. Capped at 100.

### `messages` list view — `is_saved` annotation
After building the page in `ChatRoomViewSet.messages`, fetch the set of message
ids in the page that the requester has saved and set `payload['is_saved']` on
each. One extra query; no N+1.

Routing: all three are `@action`s on the existing `ChatMessageViewSet` already
registered at `chat-messages` — no new router entries.

## Frontend (`templates/chat/index.html`, `chatApp()`)

### Message action row (existing hover toolbar, ~line 240)
Add three buttons after Reply:
- `⧉` **Copy** → `copyMessage(m)` → `navigator.clipboard.writeText(m.content)` +
  toast; captures `m.content` synchronously.
- `➡` **Forward** → `openForward(m)` opens the forward picker modal.
- `🔖` **Save** → `toggleSave(m)`; filled (`🔖`) vs outline (`📑`) by
  `m.is_saved`.

### Forwarded-from label
Under the sender line of a bubble, when `m.forwarded_from`, render a small
`↪ Forwarded from <name>` line (muted, italic).

### Forward picker modal
A centered modal listing the user's **postable** rooms, derived client-side from
the already-loaded `this.rooms`:
`r.is_member && !r.am_muted && !r.is_archived &&
 (r.post_policy === 'everyone' || r.can_moderate)`, excluding the current room.
A name filter input narrows the list. Clicking a room calls
`forwardTo(room)` → POST forward → toast "Forwarded to <room>" → close. Server
remains the source of truth (403 → toast).

### Saved panel
A header `🔖` button toggles a right-side panel (mirrors the gallery panel from
sub-project 1): lists saved messages across rooms via `GET …/saved/`, each row
showing room name, sender, snippet, time, an "Open" link (switches to that room
and jumps to the message) and an "unsave" ✕. A name/content filter box feeds
`?q=`.

### @mention autocomplete
Pure frontend over `this.members` (already loaded per room):
- On `@input` of the composer, detect the active `@token` immediately left of
  the caret (regex `/@([\w.\-]*)$/` on the text before the caret).
- If matched, show a dropdown anchored above the composer with up to 6 members
  whose name or email-local starts-with/contains the token (case-insensitive),
  excluding self. `↑`/`↓` move, `Enter`/`Tab` accept, `Esc` dismisses.
- Accepting replaces the `@token` with `@<first-name-or-email-local> ` and keeps
  focus in the composer. Falls back silently if no members match.
- The dropdown must not hijack `Enter` when closed (normal send still works).

### State added to `chatApp()`
`forwardFor: null, forwardQ: '', showSaved: false, saved: [], savedQ: '',`
`mentionOpen: false, mentionItems: [], mentionIndex: 0, mentionStart: -1`.

On `openRoom()` reset: `this.forwardFor = null; this.showSaved = false;`
`this.mentionOpen = false;`.

## Error Handling

- Forward to a room you can't post in → server 403 → toast
  "You can't post in that room." Picker pre-filters, so this is the edge case
  (e.g. muted after the list loaded).
- Forward a deleted message → 400 (button is hidden for deleted messages anyway).
- Bookmark toggle network failure → revert the optimistic `is_saved` flip + toast.
- Clipboard API unavailable (insecure context) → fallback `document.execCommand`
  or toast "Copy not supported here."
- Mention list empty → dropdown simply doesn't open; typing `@` is harmless.

## Testing

### `apps/chat/tests.py` (pytest)
New `PowerActionTests` (reusing the `make_course_setup` helper):
- Forward copies content + attachments into a target room the user belongs to;
  new message has `forwarded_from` set and a fresh attachment row pointing at the
  same file path; original is unchanged.
- Forward into a room the user is not a member of → 403, no message created.
- Forward a deleted message → 400.
- Forwarded message's `message_payload['forwarded_from']['sender_name']` matches
  the original sender.
- Bookmark toggles: first POST → `saved: true` + row exists; second → `saved:
  false` + row gone.
- `saved` list returns only the requester's saves, newest first, excludes
  another user's saves and deleted messages; `?q=` filters by content.
- `messages` list sets `is_saved: true` for a saved message and `false`
  otherwise.

### `chat_power_verify.py` (Playwright smoke, honors BASE/PASSMARK_BASE)
Logs in as admin, opens the first room with messages:
- Copy button present on a message.
- Save button toggles a message into the Saved panel (panel opens, row present),
  then unsaves it.
- Forward button opens the picker; picking a room posts a forwarded message
  (assert a new bubble with the "Forwarded from" label appears in the target).
- Typing `@a` in the composer opens the mention dropdown; pressing Enter inserts
  a `@name` token into the draft.
- No unexpected console errors.

### Regression
`pytest apps/chat`, `chat_media_verify.py` (sub-project 1), `page_sweep.py`,
`manage.py check` all stay green.

## Out-of-Repo Notes

- Not a git repository — "commit" steps in the plan are checkpoint notes only.
- Dev server caches templates; restart the runserver (or use a fresh port) after
  `index.html` edits. Verify on a throwaway port, then stop it.
- Headless browsers grant `navigator.clipboard` only on localhost/secure
  contexts; the verify asserts the button + toast, not OS clipboard contents.
