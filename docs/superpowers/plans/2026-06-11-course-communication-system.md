# PASSMARK Course Communication System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the existing thin `apps.chat` scaffold into the full PASSMARK course communication system: course group chats with instructor moderation, request-based private chat, file sharing with previews, threaded replies/reactions/pins, delivery receipts, mentions/notifications, offline outbox, and PDF chat export.

**Architecture:** Extend the existing `apps/chat` Django app (models + DRF viewsets + Channels consumer) rather than creating a new app. REST handles everything persistent (send included, so the offline outbox can replay over HTTP); WebSockets only fan out events (message/typing/reaction/edit/delete/pin/seen/presence) and feed a personal notification channel. Server reads plaintext by design (moderation/search/audit — same rationale as LionWatch: **no client E2E**). PDF export uses reportlab per `docs/pdf_preview.md`, previewed in a draggable popup via blob URLs (avoids X-Frame-Options entirely).

**Tech Stack:** Django 5, DRF + SimpleJWT, Channels 4 (daphne, InMemory dev / Redis prod), reportlab, Alpine.js + Tailwind-token templates per `DESIGN_SYSTEM.md`.

---

## Scope decisions (spec → plan mapping)

| Spec section | Decision |
|---|---|
| §1 Course group chats | Course default room exists (signal). Add: enrollment auto-join, instructor auto-moderator, instructor sub-groups + announcement channels (`post_policy='moderators'`), backfill command `seed_course_chats`. |
| §1 Private chat requests | New `ChatRequest` model: pending→accepted/rejected/cancelled/expired (7-day expiry), accept creates `direct` room with both members. `UserBlock` + `AbuseReport` + daily request rate limit. |
| §2 File sharing | `MessageAttachment` (many per message), extension allowlist per spec, per-role size limits, drag&drop + pre-send preview + download in UI. Virus scanning = extension+content-sniff validation hook (`validate_upload`) — pluggable for ClamAV later; cloud storage = existing `STORAGES` (MinIO config already in requirements.local). |
| §3 Instructor controls | Sub-group/announcement creation, pin, mute member, remove member, archive, monitor (audit log), export PDF, convert message → announcement notification. |
| §4 Message features | text/markdown-lite/code snippets, attachments, threaded `reply_to`, time-limited edit for students (15 min default), soft delete, reactions (fixed professional emoji set). |
| §5 Real-time | Extended `ChatConsumer` + `NotificationConsumer`; sent/delivered/read via `MessageReceipt`; offline outbox replays via REST `send` with `client_id` dedupe. |
| §7 Security | RBAC (student/teacher/admin), `ChatAuditLog`, abuse reports, rate limits, no E2E (server-side moderation requirement), DRF throttling already global. |
| §8 Offline-first | localStorage outbox keyed per room, `client_id` UUID dedupe server-side, sync on reconnect/`online` event, lightweight JSON payloads. |
| §9 Course integration | `link_url`/`link_label` on messages (renderable deep links to assignments/notebooks/materials); announcement conversion. Notebook-side "ask in chat" buttons deferred. |
| §10 Notifications | Reuse `apps.notifications.Notification` rows (mention/request/announcement/file) + real-time push over `ws/chat-notify/`. Email/push channels deferred (flags exist on the model). |
| §11–12 UI/perf | Enterprise light-first per DESIGN_SYSTEM.md; cursor pagination (`?before=`), lazy history, filters (text/files/sender/date), responsive. |
| §13 stack | Already matches (Django/Channels/Redis-capable/Celery present). PostgreSQL in prod settings, SQLite dev. |
| §14 future | AI assistant, summarization, translation, voice — out of scope, noted in docs. |

## File map

| File | Action | Responsibility |
|---|---|---|
| `config/settings/base.py` | modify | `CHAT_*` constants (edit window, upload limits/types, request limits) |
| `apps/chat/models.py` | rewrite | All chat models |
| `apps/chat/migrations/0002_*.py` | generate | Schema migration |
| `apps/chat/services.py` | create | Permissions, upload validation, mentions, dispatch, notify, audit |
| `apps/chat/signals.py` | extend | Course room + instructor moderator + enrollment auto-join |
| `apps/chat/management/commands/seed_course_chats.py` | create | Idempotent backfill |
| `apps/chat/serializers.py` | rewrite | All serializers |
| `apps/chat/views.py` | rewrite | `ChatRoomViewSet`, `ChatMessageViewSet`, `ChatRequestViewSet`, `UserBlockViewSet`, `AbuseReportViewSet`, user search |
| `apps/chat/pdf_export.py` | create | reportlab room-history export |
| `apps/chat/consumers.py` | rewrite | `ChatConsumer` (full event set) + `NotificationConsumer` |
| `apps/chat/routing.py` | extend | `ws/chat-notify/` |
| `apps/chat/urls.py` | extend | New routers |
| `apps/chat/admin.py` | rewrite | Admin for all models (admin audit view) |
| `apps/chat/tests.py` | extend | Full suite |
| `templates/chat/index.html` | rewrite | Chat workspace UI |

## Data model (contract)

- **ChatRoom** += `room_type` choices `course|subgroup|announcement|group|direct`; `post_policy` (`everyone|moderators`); `is_archived`.
- **RoomMembership** += `is_muted` (bool).
- **RoomMessage** += `message_type` (`text|file|code|system`), `reply_to` (self FK, SET_NULL), `is_pinned`/`pinned_at`/`pinned_by`, `client_id` (char 64, blank; unique `(room, sender, client_id)` when non-empty), `link_url`/`link_label`, `deleted_at`.
- **MessageAttachment**: `message` FK related_name `attachments`, `file` (`chat/attachments/%Y/%m/`), `original_name`, `kind` (`image|pdf|doc|sheet|slides|audio|video|code|archive|other`), `size_bytes`, `content_type`.
- **MessageReaction**: `(message, user, emoji)` unique, related_name `reactions`.
- **MessageReceipt**: `(message, user)` unique, `delivered_at`, `seen_at`.
- **ChatRequest**: `requester`, `recipient`, `note`, `status` (`pending|accepted|rejected|cancelled|expired`), `created_at`, `responded_at`, `expires_at` (+7 days), `room` FK nullable (set on accept). Unique pending per pair.
- **UserBlock**: `(blocker, blocked)` unique.
- **AbuseReport**: `reporter`, `reported_user`, `message` FK nullable, `reason` text, `status` (`open|reviewed|actioned|dismissed`).
- **ChatAuditLog**: `actor`, `action` (send/edit/delete/pin/unpin/react/mute/unmute/remove_member/archive/announce/export/request_*/block/report/room_create), `room` FK null, `message` FK null, `detail` JSON, `created_at`.

## Settings contract

```python
CHAT_EDIT_WINDOW_MINUTES = 15          # students; teachers/admins unlimited
CHAT_REQUEST_DAILY_LIMIT = 10
CHAT_REQUEST_EXPIRY_DAYS = 7
CHAT_UPLOAD_MAX_MB = {'student': 25, 'teacher': 100, 'admin': 200}  # role → MB
CHAT_ALLOWED_EXTENSIONS = {jpg,jpeg,png,webp,gif,pdf,doc,docx,xls,xlsx,csv,ppt,pptx,mp3,wav,ogg,mp4,mkv,webm,py,js,ts,html,css,json,ipynb,zip,txt,md}
```

## REST API contract (`/api/v1/`)

| Endpoint | Method | Behavior |
|---|---|---|
| `chat-rooms/` | GET | Only rooms visible to me: my memberships + active course rooms of my enrollments + rooms of courses I teach. `?type=`, `?course=`, `?archived=` filters. |
| `chat-rooms/` | POST | `group` anyone; `subgroup|announcement` require `course` + requester is instructor/admin; `direct` rejected (only via request accept). |
| `chat-rooms/{slug}/join|leave/` | POST | join blocked for `direct` and for course rooms unless enrolled/instructor. |
| `chat-rooms/{slug}/messages/` | GET | `?before=<iso>&limit=&q=&sender=&has_files=1&date_from=&date_to=&pinned=1`; chronological page; includes reactions, attachments, receipts summary, reply preview. |
| `chat-rooms/{slug}/send/` | POST (multipart) | `content`, `files[]`, `reply_to`, `message_type`, `client_id`, `link_url`, `link_label`. Validates post_policy, mute, membership, uploads. Dedupes on client_id. Dispatches WS + mentions. |
| `chat-rooms/{slug}/mark-read/` | POST | seen receipts for all messages ≤ now; broadcasts `seen`. |
| `chat-rooms/{slug}/members/` | GET | with role, mute state, presence-ish last_read. |
| `chat-rooms/{slug}/mute/`, `unmute/` | POST | moderator-only, `{user_id}`. |
| `chat-rooms/{slug}/remove-member/` | POST | moderator-only. |
| `chat-rooms/{slug}/archive/` | POST | moderator-only toggle. |
| `chat-rooms/{slug}/export/` | GET | PDF (`?download=1` → attachment). Moderator/instructor/admin only. |
| `chat-messages/{id}/` | PATCH/DELETE | edit (own, window for students) / soft delete (own or moderator). WS broadcast. |
| `chat-messages/{id}/react/` | POST | `{emoji}` toggle. |
| `chat-messages/{id}/pin/` | POST | moderator toggle. |
| `chat-messages/{id}/announce/` | POST | moderator: pin + Notification(announcement) to all members. |
| `chat-requests/` | GET/POST | `?box=inbox|outbox`; POST `{recipient, note}` — blocked-pair check, dup-pending check, daily limit. |
| `chat-requests/{id}/accept|reject|cancel/` | POST | accept → direct room + memberships + notify. |
| `chat-blocks/` | GET/POST/DELETE | my blocks. |
| `chat-reports/` | POST | abuse report (+ notification to admins). |
| `chat-users/search/?q=` | GET | name/email search for request compose (excludes blocked). |

## WebSocket protocol

`ws/chat/<room_slug>/?token=` — connect requires membership (or auto-joinable course room).
Client→server: `{type: message|typing|read|reaction|edit|delete|pin}`.
Server→client: `message`, `typing`, `seen`, `reaction`, `edited`, `deleted`, `pinned`, `presence`.
`ws/chat-notify/?token=` — personal group `chatuser_<id>`; server pushes `{type: notification, ...}` and `{type: room_activity, room_slug, preview}` for sidebar badges. Messages are marked delivered for connected members when their consumer relays them.

## Frontend (templates/chat/index.html)

Single Alpine app, DESIGN_SYSTEM tokens (`bg-surface`, `border-border`, `text-muted`, `sky`, `al-page`...). Features: sectioned sidebar (Course chats / Groups / Direct / Requests with badges), header with members/search/export/archive menus, pinned bar, virtualized-ish lazy history (`before` cursor on scroll-top), message bubbles with reply quoting, reactions, receipts ticks (✓ sent, ✓✓ read for DMs; "read by N" for groups), typing indicator, markdown-lite renderer (escape-first; bold/italic/inline-code/fenced code/links), professional emoji palette, drag&drop + paste upload with pre-send preview chips, image lightbox + draggable/zoomable PDF preview popup (blob URL iframe per `docs/pdf_preview.md` §3, no XFO change needed), search/filter drawer, chat-request compose modal + inbox accept/reject, block/report menu, instructor tools (new subgroup/announcement channel, mute/remove, pin, announce, export with preview), offline outbox (localStorage `chat_outbox_v1`, replay on `online`/reconnect via REST send + client_id), mobile responsive (sidebar collapses to drawer).

---

## Tasks

### Task 1: Models, settings, admin, migration
**Files:** modify `config/settings/base.py`, rewrite `apps/chat/models.py`, rewrite `apps/chat/admin.py`, generate migration.
- [ ] Add `CHAT_*` settings block to base.py (contract above).
- [ ] Implement all models per data-model contract, preserving existing field names/db_tables (`chat_rooms`, `chat_room_memberships`, `chat_messages`) so migration 0002 is additive.
- [ ] `RoomMessage.can_edit(user)` / `can_delete(user)` helpers encapsulating window+role rules; `ChatRoom.is_moderator(user)`, `ChatRoom.can_post(user)`, `ChatRoom.visible_to(user)` queryset classmethod.
- [ ] `python manage.py makemigrations chat` then `migrate` (dev settings/SQLite).
- [ ] Run existing suite: `python -m pytest apps/chat/tests.py` — must stay green.

### Task 2: services.py
**Files:** create `apps/chat/services.py`; tests in `apps/chat/tests.py` (`ServiceTests`).
- [ ] `validate_upload(file, user)` → raises `ValidationError` on bad ext/size; sniffs kind from extension; returns `(kind, content_type)`.
- [ ] `create_message(room, sender, content, *, files=(), reply_to=None, message_type, client_id, link_url, link_label)` → dedupe on client_id, attachment creation, mention parse (`@first-name` / `@email-local` of members) → `notify_user(...)`, audit log, channel `group_send` to `chat_{room.id}` and `room_activity` to each member's `chatuser_{id}`.
- [ ] `notify_user(user, notif_type, title, body, url)` → `apps.notifications.Notification` + WS push.
- [ ] `log_action(actor, action, room=None, message=None, **detail)`.
- [ ] TDD: failing tests first (upload rejection oversize/bad ext, dedupe, mention notification row), then implement, run, commit.

### Task 3: signals + seed command
**Files:** extend `apps/chat/signals.py`, create `apps/chat/management/commands/seed_course_chats.py`; tests `SignalTests`.
- [ ] Course post_save → room + instructor membership (moderator).
- [ ] Enrollment post_save (status active) → membership in course default room.
- [ ] `seed_course_chats`: idempotent; creates missing course rooms, syncs instructor+active enrollments; prints created/repaired counts.
- [ ] Tests: enrolling adds membership; command idempotent (second run creates 0).

### Task 4: rooms API
**Files:** rewrite `apps/chat/views.py` (room viewset part), `apps/chat/serializers.py`, `apps/chat/urls.py`; tests `RoomAPITests`.
- [ ] Implement list scoping, creation rules, join/leave guards, members, mute/unmute, remove-member, archive, messages with filters + `before` cursor, mark-read per contract.
- [ ] Keep existing tests' behavior for open `group` rooms (join/leave, history, moderator-on-create).
- [ ] Tests: student can't create subgroup; non-enrolled can't join course room; direct room hidden from outsiders; message filters work; mark-read sets receipts.

### Task 5: send + message actions API
**Files:** `views.py` (send + `ChatMessageViewSet`), serializers; tests `MessageAPITests`.
- [ ] Send (multipart) per contract incl. announcement-channel post_policy + muted rejection; returns serialized message.
- [ ] PATCH edit: student blocked after `CHAT_EDIT_WINDOW_MINUTES`; teacher own anytime.
- [ ] DELETE soft-delete: own or room moderator.
- [ ] react toggle, pin toggle (moderator), announce (moderator → notifications to members).
- [ ] Tests for each rule incl. 403s.

### Task 6: requests / blocks / reports API
**Files:** `views.py`, serializers, urls; tests `RequestAPITests`.
- [ ] ChatRequest create (block check both directions, dup-pending 409, daily limit 429), accept (→ direct room w/ both memberships, request.room set, notify), reject/cancel, auto-expire on access (`expires_at < now` → status expired).
- [ ] Blocks CRUD; blocking also rejects pending requests between pair.
- [ ] Reports create → notify admins.
- [ ] `chat-users/search` endpoint.

### Task 7: PDF export
**Files:** create `apps/chat/pdf_export.py`, wire `export` action; tests `ExportTests`.
- [ ] reportlab doc per `docs/pdf_preview.md` §2: header (PassMark brand, room/course title, date range), message table (time, sender, content, attachment names), footer. Inline vs `?download=1`.
- [ ] Permission: room moderator / course instructor / admin only.
- [ ] Test: 200, `application/pdf`, body starts `%PDF-`, student → 403.

### Task 8: consumers + routing
**Files:** rewrite `apps/chat/consumers.py`, extend `apps/chat/routing.py`; tests `ConsumerTests` (keep existing two green).
- [ ] Connect guard: membership required; auto-join only allowed for course rooms when enrolled + open `group` rooms (preserves existing test).
- [ ] Inbound: `message` (delegates to `services.create_message`), `typing`, `read` (receipts + broadcast `seen`), `reaction`, `edit`, `delete`, `pin` (permission-checked, broadcast).
- [ ] Presence: broadcast `presence` join/leave; mark receipts delivered when a member's consumer relays a message.
- [ ] `NotificationConsumer` at `ws/chat-notify/` joining `chatuser_<id>`.
- [ ] Tests: typing round-trip; read marks receipt; non-member of direct room rejected.

### Task 9: frontend workspace
**Files:** rewrite `templates/chat/index.html`.
- [ ] Implement full UI per Frontend section above. Restart dev server after template edits (template caching gotcha).
- [ ] Verify with a render smoke test (`GET /chat/` returns 200, contains app markup) — added to tests.

### Task 10: verification
- [ ] `python -m pytest apps/chat/tests.py -v` all green; `python manage.py check`.
- [ ] Manual checklist (two browsers): live message/typing/reaction/seen; request flow; upload+preview; export preview popup; offline outbox replay (DevTools offline).
