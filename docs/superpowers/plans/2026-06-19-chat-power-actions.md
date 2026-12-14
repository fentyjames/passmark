# Chat Message Power Actions — Implementation Plan

> **For agentic workers:** Implement task-by-task. Steps use checkbox (`- [ ]`)
> syntax. **This is NOT a git repository** — every "Commit" step is a *checkpoint
> note*: run the verification, confirm green, and move on (do not run `git`).

**Goal:** Add Forward, Bookmark/Save, Copy, and @mention autocomplete to `/chat/`.

**Architecture:** New `SavedMessage` model + `RoomMessage.forwarded_from` self-FK
(migration 0003). A `forward_message` service mirrors the existing
`create_message` fan-out. Three `@action`s on the existing `ChatMessageViewSet`
(`forward`, `bookmark`, `saved`) plus an `is_saved` annotation on the room
`messages` list. Frontend adds buttons, a forward picker modal, a Saved panel,
and a members-driven mention typeahead in `chatApp()`.

**Tech Stack:** Django 5, DRF, Django Channels, Alpine.js, Tailwind (CDN),
Playwright (smoke), pytest.

## Global Constraints

- Settings module `config.settings.development`; dev DB `E:\passmark\db.sqlite3`.
- Not a git repo → no commits; checkpoints = run tests, confirm green.
- Dev server caches templates → restart runserver / use a fresh port after
  `templates/chat/index.html` edits; verify, then stop the throwaway server.
- Reuse existing seams: `ChatMessageViewSet.get_object()` already gates room
  access; `create_message`/`message_side_effects` define the send fan-out shape;
  `message_payload` is the single message dict shape for REST + WS.
- Forward shares the original file path (no re-upload). One hop of provenance.
- `is_saved` is per-viewer → never in the shared WS payload; only annotated on
  REST reads for the requesting user.

---

### Task 1: Data model — `forwarded_from` + `SavedMessage`

**Files:**
- Modify: `apps/chat/models.py` (add field to `RoomMessage`; add `SavedMessage`)
- Create: `apps/chat/migrations/0003_savedmessage_forwarded_from.py` (via makemigrations)
- Test: `apps/chat/tests.py`

- [ ] **Step 1: Write the failing test**

Add to `apps/chat/tests.py` (top-level, near other model imports — extend the
existing `from .models import (...)` line to include `SavedMessage`):

```python
class SavedMessageModelTests(TestCase):
    def test_forwarded_from_and_saved_message(self):
        from apps.chat.models import (
            ChatRoom, RoomMembership, RoomMessage, SavedMessage,
        )
        User = get_user_model()
        u = User.objects.create_user(email='m1@x.test', password='pw')
        room = ChatRoom.objects.create(name='R', room_type=ChatRoom.TYPE_GROUP)
        RoomMembership.objects.create(room=room, user=u)
        a = RoomMessage.objects.create(room=room, sender=u, content='hello')
        b = RoomMessage.objects.create(room=room, sender=u, content='hello',
                                       forwarded_from=a)
        self.assertEqual(b.forwarded_from_id, a.id)
        self.assertIn(b, a.forwards.all())
        SavedMessage.objects.create(user=u, message=a)
        self.assertEqual(a.saved_by.count(), 1)
        self.assertTrue(SavedMessage.objects.filter(user=u, message=a).exists())
```

(If `get_user_model` / `TestCase` aren't already imported at the top of
`tests.py`, they are — the file already uses them. Reuse the existing imports.)

- [ ] **Step 2: Run it, verify it fails**

Run: `python manage.py test apps.chat.tests.SavedMessageModelTests --settings=config.settings.development`
Expected: FAIL — `cannot import name 'SavedMessage'` / no `forwarded_from`.

- [ ] **Step 3: Add the field and model**

In `apps/chat/models.py`, inside `RoomMessage`, right after the `reply_to`
field:

```python
    forwarded_from = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='forwards',
    )
```

At the end of `apps/chat/models.py`, add:

```python
class SavedMessage(models.Model):
    """Per-user bookmark of a message (private; many users may save one msg)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='saved_messages',
    )
    message = models.ForeignKey(
        RoomMessage, on_delete=models.CASCADE, related_name='saved_by',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'chat_saved_messages'
        unique_together = ['user', 'message']
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user} ★ {self.message_id}"
```

- [ ] **Step 4: Make + run the migration**

Run: `python manage.py makemigrations chat --settings=config.settings.development`
Then: `python manage.py migrate --settings=config.settings.development`
Expected: creates `0003_*`, applies cleanly.

- [ ] **Step 5: Run the test, verify it passes**

Run: `python manage.py test apps.chat.tests.SavedMessageModelTests --settings=config.settings.development`
Expected: PASS.

- [ ] **Step 6: Checkpoint** — note migration 0003 added; proceed.

---

### Task 2: `forward_message` service + `forwarded_from` in payload

**Files:**
- Modify: `apps/chat/services.py`
- Test: `apps/chat/tests.py`

**Interfaces:**
- Produces: `forward_message(source, sender, target_room) -> RoomMessage`
  (full fan-out, like `create_message`); `message_payload(msg)` gains
  `forwarded_from` key (`{'sender_name': str}` or `None`).

- [ ] **Step 1: Write the failing test**

Add a `PowerActionServiceTests` class to `apps/chat/tests.py`. Use the existing
`make_course_setup(self)` helper used by `AttachmentGalleryTests` (it sets up a
room with members + an attachment). If that helper's exact shape is unclear,
read `AttachmentGalleryTests` first and mirror its setup. Minimal version:

```python
class PowerActionServiceTests(TestCase):
    def _mk(self):
        from apps.chat.models import ChatRoom, RoomMembership, RoomMessage
        User = get_user_model()
        u = User.objects.create_user(email='svc@x.test', password='pw')
        r1 = ChatRoom.objects.create(name='Src', room_type=ChatRoom.TYPE_GROUP)
        r2 = ChatRoom.objects.create(name='Dst', room_type=ChatRoom.TYPE_GROUP)
        RoomMembership.objects.create(room=r1, user=u)
        RoomMembership.objects.create(room=r2, user=u)
        src = RoomMessage.objects.create(room=r1, sender=u, content='carry me')
        return u, r1, r2, src

    def test_forward_message_copies_content_and_provenance(self):
        from apps.chat import services
        u, r1, r2, src = self._mk()
        fwd = services.forward_message(src, u, r2)
        self.assertEqual(fwd.room_id, r2.id)
        self.assertEqual(fwd.content, 'carry me')
        self.assertEqual(fwd.forwarded_from_id, src.id)
        payload = services.message_payload(fwd)
        self.assertEqual(payload['forwarded_from']['sender_name'],
                         services._display_name(u))

    def test_forward_message_copies_attachments_sharing_path(self):
        from apps.chat import services
        from apps.chat.models import MessageAttachment
        u, r1, r2, src = self._mk()
        att = MessageAttachment.objects.create(
            message=src, file='chat/attachments/2026/06/att_x.pdf',
            original_name='x.pdf', kind='pdf', size_bytes=10,
            content_type='application/pdf')
        fwd = services.forward_message(src, u, r2)
        new_att = fwd.attachments.first()
        self.assertIsNotNone(new_att)
        self.assertEqual(new_att.file.name, att.file.name)
        self.assertNotEqual(new_att.id, att.id)
```

- [ ] **Step 2: Run, verify it fails**

Run: `python manage.py test apps.chat.tests.PowerActionServiceTests --settings=config.settings.development`
Expected: FAIL — `module 'apps.chat.services' has no attribute 'forward_message'`.

- [ ] **Step 3: Implement the service + payload key**

In `apps/chat/services.py`, add the `forwarded_from` key inside the dict
returned by `message_payload` (next to `reply_to`):

```python
        'forwarded_from': (
            {'sender_name': _display_name(message.forwarded_from.sender)}
            if message.forwarded_from_id and message.forwarded_from
               and not message.forwarded_from.is_deleted
            else None
        ),
```

Add the import of `MessageAttachment` is already present. Append the service
(place it after `create_message`):

```python
def forward_message(source, sender, target_room):
    """Copy `source` into `target_room` as a new message from `sender`, sharing
    the original attachments' stored files (no re-upload). Full fan-out, like
    create_message. Permission checks are the caller's responsibility."""
    message = RoomMessage.objects.create(
        room=target_room,
        sender=sender,
        content=source.content or '',
        message_type=source.message_type,
        forwarded_from=source,
        link_url=source.link_url or '',
        link_label=source.link_label or '',
    )
    for a in source.attachments.all():
        MessageAttachment.objects.create(
            message=message,
            file=a.file.name,          # share the stored path; do not re-upload
            original_name=a.original_name,
            kind=a.kind,
            size_bytes=a.size_bytes,
            content_type=a.content_type,
        )
    target_room.save(update_fields=['updated_at'])
    log_action(sender, 'send', room=target_room, message=message,
               forwarded_from=str(source.id))
    ws_send_room(target_room,
                 {'type': 'chat_message', 'payload': message_payload(message)})
    message_side_effects(message)
    return message
```

- [ ] **Step 4: Run, verify it passes**

Run: `python manage.py test apps.chat.tests.PowerActionServiceTests --settings=config.settings.development`
Expected: PASS (both tests).

- [ ] **Step 5: Checkpoint** — service + payload key done.

---

### Task 3: REST endpoints — `forward`, `bookmark`, `saved`, `is_saved`

**Files:**
- Modify: `apps/chat/views.py` (`ChatMessageViewSet` + `ChatRoomViewSet.messages`)
- Test: `apps/chat/tests.py`

**Interfaces:**
- Consumes: `services.forward_message`; `SavedMessage` model.
- Produces: routes (auto via existing router registration of `chat-messages`):
  - `POST /api/v1/chat-messages/<id>/forward/` body `{room_slug}` → `201` payload
  - `POST /api/v1/chat-messages/<id>/bookmark/` → `{saved: bool}`
  - `GET  /api/v1/chat-messages/saved/?q=` → list of payloads (+`is_saved`)
  - `GET  /api/v1/chat-rooms/<slug>/messages/` payloads gain `is_saved`

- [ ] **Step 1: Write the failing API tests**

Add `PowerActionAPITests(APITestCase)` to `apps/chat/tests.py`. Mirror the auth
pattern used by `AttachmentGalleryTests` (it already authenticates a member via
DRF's `force_authenticate` or token — read it and copy the pattern). Tests:

```python
class PowerActionAPITests(APITestCase):
    def setUp(self):
        from apps.chat.models import ChatRoom, RoomMembership, RoomMessage
        User = get_user_model()
        self.u = User.objects.create_user(email='api@x.test', password='pw')
        self.other = User.objects.create_user(email='oth@x.test', password='pw')
        self.r1 = ChatRoom.objects.create(name='Src', room_type=ChatRoom.TYPE_GROUP)
        self.r2 = ChatRoom.objects.create(name='Dst', room_type=ChatRoom.TYPE_GROUP)
        self.rX = ChatRoom.objects.create(name='NoAccess', room_type=ChatRoom.TYPE_GROUP)
        RoomMembership.objects.create(room=self.r1, user=self.u)
        RoomMembership.objects.create(room=self.r2, user=self.u)
        # rX: u is NOT a member
        self.msg = RoomMessage.objects.create(room=self.r1, sender=self.u, content='hi')
        self.client.force_authenticate(self.u)

    def test_forward_to_member_room(self):
        res = self.client.post(f'/api/v1/chat-messages/{self.msg.id}/forward/',
                               {'room_slug': self.r2.slug})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data['forwarded_from']['sender_name'],
                         self.u.get_full_name() or self.u.email)
        from apps.chat.models import RoomMessage
        self.assertTrue(RoomMessage.objects.filter(
            room=self.r2, forwarded_from=self.msg).exists())

    def test_forward_to_non_member_room_forbidden(self):
        res = self.client.post(f'/api/v1/chat-messages/{self.msg.id}/forward/',
                               {'room_slug': self.rX.slug})
        self.assertEqual(res.status_code, 403)

    def test_forward_deleted_message_rejected(self):
        self.msg.is_deleted = True
        self.msg.save(update_fields=['is_deleted'])
        res = self.client.post(f'/api/v1/chat-messages/{self.msg.id}/forward/',
                               {'room_slug': self.r2.slug})
        self.assertEqual(res.status_code, 400)

    def test_bookmark_toggle(self):
        url = f'/api/v1/chat-messages/{self.msg.id}/bookmark/'
        r1 = self.client.post(url)
        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.data['saved'])
        r2 = self.client.post(url)
        self.assertFalse(r2.data['saved'])

    def test_saved_list_scoped_and_filtered(self):
        from apps.chat.models import SavedMessage, RoomMessage
        SavedMessage.objects.create(user=self.u, message=self.msg)
        other_msg = RoomMessage.objects.create(room=self.r1, sender=self.u,
                                               content='zzz unique')
        SavedMessage.objects.create(user=self.other, message=other_msg)
        res = self.client.get('/api/v1/chat-messages/saved/')
        ids = [m['id'] for m in res.data]
        self.assertIn(str(self.msg.id), ids)
        self.assertNotIn(str(other_msg.id), ids)  # saved by someone else
        # q filter
        SavedMessage.objects.create(user=self.u, message=other_msg)
        res2 = self.client.get('/api/v1/chat-messages/saved/?q=zzz')
        ids2 = [m['id'] for m in res2.data]
        self.assertEqual(ids2, [str(other_msg.id)])

    def test_messages_list_sets_is_saved(self):
        from apps.chat.models import SavedMessage
        SavedMessage.objects.create(user=self.u, message=self.msg)
        res = self.client.get(f'/api/v1/chat-rooms/{self.r1.slug}/messages/')
        row = next(m for m in res.data if m['id'] == str(self.msg.id))
        self.assertTrue(row['is_saved'])
```

- [ ] **Step 2: Run, verify they fail**

Run: `python manage.py test apps.chat.tests.PowerActionAPITests --settings=config.settings.development`
Expected: FAIL — 404s on forward/bookmark/saved; `is_saved` KeyError.

- [ ] **Step 3: Implement the endpoints**

In `apps/chat/views.py`, add `SavedMessage` to the model import line. Add to
`ChatMessageViewSet` (after `announce`):

```python
    @action(detail=True, methods=['post'])
    def forward(self, request, pk=None):
        source = self.get_object()           # gates source-room access
        if source.is_deleted:
            return Response({'detail': 'Cannot forward a deleted message.'},
                            status=status.HTTP_400_BAD_REQUEST)
        slug = request.data.get('room_slug')
        room_id = request.data.get('room_id')
        target = ChatRoom.objects.filter(
            Q(slug=slug) | Q(id=room_id), is_active=True
        ).first() if (slug or room_id) else None
        if target is None:
            return Response({'detail': 'Target room not found.'},
                            status=status.HTTP_404_NOT_FOUND)
        if not (target.memberships.filter(user=request.user).exists()
                and target.can_post(request.user)):
            raise PermissionDenied('You cannot post in that room.')
        message = services.forward_message(source, request.user, target)
        return Response(services.message_payload(message),
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def bookmark(self, request, pk=None):
        msg = self.get_object()
        existing = SavedMessage.objects.filter(user=request.user, message=msg)
        if existing.exists():
            existing.delete()
            return Response({'saved': False})
        SavedMessage.objects.create(user=request.user, message=msg)
        return Response({'saved': True})

    @action(detail=False, methods=['get'])
    def saved(self, request):
        visible_rooms = ChatRoom.visible_to(request.user)
        qs = SavedMessage.objects.filter(
            user=request.user,
            message__is_deleted=False,
            message__room__in=visible_rooms,
        ).select_related(
            'message', 'message__sender', 'message__room',
        ).prefetch_related('message__attachments', 'message__reactions')
        q = (request.query_params.get('q') or '').strip()
        if q:
            qs = qs.filter(message__content__icontains=q)
        rows = list(qs[:100])
        data = []
        for s in rows:
            payload = services.message_payload(s.message)
            payload['is_saved'] = True
            payload['room_name'] = s.message.room.name
            data.append(payload)
        return Response(data)
```

Note `Q` is already imported in `views.py`. `room_name` is added here; the
shared payload already includes `room_slug`.

Then annotate `is_saved` in `ChatRoomViewSet.messages`, right before
`return Response(data)`:

```python
        saved_ids = set(
            str(mid) for mid in SavedMessage.objects.filter(
                user=request.user, message_id__in=[m.id for m in page]
            ).values_list('message_id', flat=True)
        )
        for payload in data:
            payload['is_saved'] = payload['id'] in saved_ids
```

(Place the `saved_ids` computation after the `data` list is built in the loop;
`data` items are dicts with an `'id'` key.)

- [ ] **Step 4: Run, verify they pass**

Run: `python manage.py test apps.chat.tests.PowerActionAPITests --settings=config.settings.development`
Expected: PASS (all six).

- [ ] **Step 5: Run the whole chat suite**

Run: `python manage.py test apps.chat --settings=config.settings.development`
Expected: PASS (prior 57 + new tests).

- [ ] **Step 6: Checkpoint** — backend complete.

---

### Task 4: Frontend — Copy, Forward, Save buttons + forwarded label

**Files:**
- Modify: `templates/chat/index.html`

- [ ] **Step 1: Add buttons to the hover action row**

In the `msg-actions` toolbar (~line 243, after the Reply button), add:

```html
                        <button @click="copyMessage(m)" data-tip="Copy text" class="text-[11px] px-1 hover:bg-surf2 rounded">⧉</button>
                        <button @click="openForward(m)" data-tip="Forward" class="text-[11px] px-1 hover:bg-surf2 rounded">➡</button>
                        <button @click="toggleSave(m)" :data-tip="m.is_saved ? 'Unsave' : 'Save'" class="text-[11px] px-1 hover:bg-surf2 rounded" x-text="m.is_saved ? '🔖' : '📑'"></button>
```

- [ ] **Step 2: Add the "Forwarded from" label**

Right after the sender-name block inside the bubble (after the `x-show="!mine(m)"`
header div, ~line 260), add:

```html
                        <p x-show="m.forwarded_from" class="text-[10px] italic text-muted mb-0.5">↪ Forwarded from <span x-text="m.forwarded_from?.sender_name"></span></p>
```

- [ ] **Step 3: Add state + methods to `chatApp()`**

In the `chatApp()` return object's state (near `replyTo: null,`), add:

```javascript
    forwardFor: null, forwardQ: '',
    showSaved: false, saved: [], savedQ: '',
```

In `openRoom()`, alongside the existing resets, add:

```javascript
      this.forwardFor = null; this.showSaved = false;
```

Add these methods to `chatApp()` (place near `pinMsg`):

```javascript
    async copyMessage(m) {
      const text = m.content || '';
      try {
        await navigator.clipboard.writeText(text);
        this.showToast('Copied', 'Message text copied to clipboard.');
      } catch (e) {
        try {
          const ta = document.createElement('textarea');
          ta.value = text; document.body.appendChild(ta); ta.select();
          document.execCommand('copy'); ta.remove();
          this.showToast('Copied', 'Message text copied.');
        } catch (e2) { this.showToast('Copy failed', 'Copy not supported here.'); }
      }
    },
    async toggleSave(m) {
      const prev = !!m.is_saved;
      m.is_saved = !prev;                       // optimistic
      const res = await Auth.apiFetch(`/api/v1/chat-messages/${m.id}/bookmark/`, { method: 'POST' });
      if (!res || !res.ok) { m.is_saved = prev; this.showToast('Error', 'Could not update saved.'); return; }
      const d = await res.json();
      m.is_saved = !!d.saved;
      if (this.showSaved) this.loadSaved();
    },
    openForward(m) { this.forwardFor = m; this.forwardQ = ''; },
    forwardTargets() {
      const cur = this.active && this.active.slug;
      const q = this.forwardQ.trim().toLowerCase();
      return this.rooms.filter(r =>
        r.slug !== cur && r.is_member && !r.am_muted && !r.is_archived &&
        (r.post_policy === 'everyone' || r.can_moderate) &&
        (!q || (r.name || '').toLowerCase().includes(q))
      );
    },
    async forwardTo(room) {
      const m = this.forwardFor; if (!m) return;
      const res = await Auth.apiFetch(`/api/v1/chat-messages/${m.id}/forward/`,
        { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ room_slug: room.slug }) });
      if (res && res.ok) this.showToast('Forwarded', `Sent to ${room.name}.`);
      else this.showToast('Error', "You can't post in that room.");
      this.forwardFor = null;
    },
    async toggleSaved() {
      this.showSaved = !this.showSaved;
      if (this.showSaved) { this.showGallery = false; await this.loadSaved(); }
    },
    async loadSaved() {
      const q = this.savedQ.trim();
      const res = await Auth.apiFetch(`/api/v1/chat-messages/saved/${q ? '?q=' + encodeURIComponent(q) : ''}`);
      if (res && res.ok) this.saved = await res.json();
    },
    async openSaved(item) {
      this.showSaved = false;
      const room = this.rooms.find(r => r.slug === item.room_slug);
      if (room) { await this.openRoom(room); this.$nextTick(() => this.jumpTo(item.id)); }
    },
```

- [ ] **Step 4: Add the forward picker modal + Saved panel + header button**

Add a `🔖` header button next to the existing `🖼` gallery button (find the
gallery button added in sub-project 1 and place this beside it):

```html
            <button @click="toggleSaved()" data-tip="Saved messages" class="text-[13px] px-2 py-1 hover:bg-surf2 rounded" :class="showSaved ? 'bg-surf2' : ''">🔖</button>
```

Add the forward modal near the lightbox markup (top level of the chat panel):

```html
      <!-- forward picker -->
      <div x-show="forwardFor" x-cloak @click.self="forwardFor=null"
           class="fixed inset-0 z-[460] bg-black/40 flex items-center justify-center p-4">
        <div class="bg-surface border border-border rounded-xl w-full max-w-sm max-h-[70vh] flex flex-col">
          <div class="px-4 py-3 border-b border-border flex items-center justify-between">
            <p class="text-sm font-semibold">Forward to…</p>
            <button @click="forwardFor=null" class="text-muted">✕</button>
          </div>
          <div class="p-3">
            <input x-model="forwardQ" placeholder="Search rooms…"
                   class="w-full text-sm bg-surf2 border border-border rounded-lg px-3 py-1.5" />
          </div>
          <div class="overflow-y-auto px-2 pb-3">
            <template x-for="r in forwardTargets()" :key="r.slug">
              <button @click="forwardTo(r)" class="w-full text-left px-3 py-2 rounded-lg hover:bg-surf2 flex items-center gap-2">
                <span class="text-sm" x-text="r.name"></span>
                <span x-show="r.course_title" class="text-[10px] text-muted truncate" x-text="r.course_title"></span>
              </button>
            </template>
            <p x-show="!forwardTargets().length" class="text-xs text-muted px-3 py-4 text-center">No rooms you can post to.</p>
          </div>
        </div>
      </div>
```

Add the Saved panel beside the gallery `aside` (mirror its markup/classes):

```html
      <!-- saved messages panel -->
      <aside x-show="showSaved" x-cloak class="w-72 shrink-0 border-l border-border bg-surface flex flex-col">
        <div class="px-3 py-2 border-b border-border flex items-center justify-between">
          <p class="text-sm font-semibold">🔖 Saved</p>
          <button @click="showSaved=false" class="text-muted text-xs">✕</button>
        </div>
        <div class="p-2">
          <input x-model="savedQ" @input.debounce.300ms="loadSaved()" placeholder="Search saved…"
                 class="w-full text-xs bg-surf2 border border-border rounded-lg px-2 py-1.5" />
        </div>
        <div class="flex-1 overflow-y-auto px-2 pb-2 space-y-1">
          <template x-for="s in saved" :key="s.id">
            <div class="border border-border rounded-lg p-2 hover:bg-surf2">
              <div class="flex items-center justify-between gap-1">
                <p class="text-[10px] text-muted truncate" x-text="(s.room_name || '') + ' · ' + s.sender_name"></p>
                <button @click="quickUnsave(s)" data-tip="Unsave" class="text-[10px] text-muted">✕</button>
              </div>
              <p class="text-xs text-text break-words line-clamp-3" x-text="s.content || '[file]'"></p>
              <button @click="openSaved(s)" class="text-[10px] text-sky mt-1">Open ↗</button>
            </div>
          </template>
          <p x-show="!saved.length" class="text-xs text-muted px-2 py-4 text-center">Nothing saved yet.</p>
        </div>
      </aside>
```

Add the `quickUnsave` method to `chatApp()`:

```javascript
    async quickUnsave(s) {
      const res = await Auth.apiFetch(`/api/v1/chat-messages/${s.id}/bookmark/`, { method: 'POST' });
      if (res && res.ok) {
        this.saved = this.saved.filter(x => x.id !== s.id);
        const m = this.messages.find(x => x.id === s.id);
        if (m) m.is_saved = false;
      }
    },
```

- [ ] **Step 5: Manual sanity (template render)**

Restart the dev server on a throwaway port (`python manage.py runserver 8021
--noreload --settings=config.settings.development`), load `/chat/`, confirm no
Alpine console errors and the buttons render. (Full assertions in Task 6.)

- [ ] **Step 6: Checkpoint** — power-action UI in place.

---

### Task 5: Frontend — @mention autocomplete

**Files:**
- Modify: `templates/chat/index.html`

- [ ] **Step 1: Add state**

In `chatApp()` state, add:

```javascript
    mentionOpen: false, mentionItems: [], mentionIndex: 0, mentionStart: -1,
```

In `openRoom()` resets add: `this.mentionOpen = false;`.

- [ ] **Step 2: Add methods**

```javascript
    onMentionInput(e) {
      const el = e.target;
      const caret = el.selectionStart;
      const before = (this.draft || '').slice(0, caret);
      const mt = before.match(/@([\w.\-]*)$/);
      if (!mt) { this.mentionOpen = false; return; }
      this.mentionStart = caret - mt[0].length;
      const tok = mt[1].toLowerCase();
      const me = (window.__me && window.__me.id) || (Auth.getUser() && Auth.getUser().id);
      const cands = (this.members || [])
        .map(m => m.user || m)
        .filter(u => String(u.id) !== String(me))
        .filter(u => {
          const name = (u.name || '').toLowerCase();
          const local = (u.email || '').split('@')[0].toLowerCase();
          return !tok || name.includes(tok) || local.startsWith(tok);
        })
        .slice(0, 6);
      this.mentionItems = cands;
      this.mentionIndex = 0;
      this.mentionOpen = cands.length > 0;
    },
    mentionPick(u) {
      const handle = (u.name || u.email.split('@')[0]).trim().split(/\s+/)[0];
      const caret = this.$refs.composer.selectionStart;
      const text = this.draft || '';
      this.draft = text.slice(0, this.mentionStart) + '@' + handle + ' ' + text.slice(caret);
      this.mentionOpen = false;
      this.$nextTick(() => {
        const pos = this.mentionStart + handle.length + 2;
        this.$refs.composer.focus();
        this.$refs.composer.setSelectionRange(pos, pos);
      });
    },
    mentionKey(e) {
      if (!this.mentionOpen) return false;
      if (e.key === 'ArrowDown') { this.mentionIndex = (this.mentionIndex + 1) % this.mentionItems.length; e.preventDefault(); return true; }
      if (e.key === 'ArrowUp') { this.mentionIndex = (this.mentionIndex - 1 + this.mentionItems.length) % this.mentionItems.length; e.preventDefault(); return true; }
      if (e.key === 'Enter' || e.key === 'Tab') { this.mentionPick(this.mentionItems[this.mentionIndex]); e.preventDefault(); return true; }
      if (e.key === 'Escape') { this.mentionOpen = false; e.preventDefault(); return true; }
      return false;
    },
```

- [ ] **Step 3: Wire the composer**

Find the composer `<textarea>` (~line 479). Update its handlers so mention keys
take priority over send. The existing `@input` calls `onTyping()` /
`autoGrow(...)` and there's a keydown for Enter-to-send. Change them to:

```html
              <textarea x-model="draft" x-ref="composer" rows="1" placeholder="Message… (markdown supported, @name to mention)"
                        @input="onMentionInput($event); onTyping(); autoGrow($event.target)"
                        @keydown="if (!mentionKey($event) && $event.key === 'Enter' && !$event.shiftKey) { $event.preventDefault(); send(); }"
```

(Keep the rest of the textarea attributes/classes intact — only the `@input`
and `@keydown` change. If the existing keydown differs, preserve its send
behavior and just gate it behind `!mentionKey($event)`.)

- [ ] **Step 4: Add the dropdown markup**

Directly above the composer input area (inside the composer's relatively
positioned container; add `class="relative"` to that wrapper if absent), add:

```html
            <div x-show="mentionOpen" x-cloak
                 class="absolute bottom-full left-3 mb-1 z-30 w-60 bg-surface border border-border rounded-lg shadow-lg overflow-hidden">
              <template x-for="(u, i) in mentionItems" :key="u.id">
                <button @mousedown.prevent="mentionPick(u)"
                        class="w-full text-left px-3 py-1.5 text-sm flex items-center gap-2"
                        :class="i === mentionIndex ? 'bg-surf2' : 'hover:bg-surf2'">
                  <span x-text="u.name || u.email"></span>
                  <span x-show="u.role && u.role !== 'student'" class="text-[8px] uppercase text-sky" x-text="u.role"></span>
                </button>
              </template>
            </div>
```

- [ ] **Step 5: Manual sanity**

On the throwaway `:8021` server, open a room, type `@` then a letter — the
dropdown should appear; Enter inserts a token; Esc dismisses; a normal message
with no open dropdown still sends on Enter.

- [ ] **Step 6: Checkpoint** — mention typeahead in place.

---

### Task 6: Smoke verification + regression

**Files:**
- Create: `chat_power_verify.py`

- [ ] **Step 1: Write the verify script**

Create `chat_power_verify.py` modeled on `chat_media_verify.py` (same login +
env + console-error harness). Assertions:

```python
# after opening the first room with messages:
check('copy button present',
      page.locator('button[data-tip="Copy text"]').count() > 0)
check('forward button present',
      page.locator('button[data-tip="Forward"]').count() > 0)

# save toggles into the Saved panel
save_btn = page.locator('.msg-actions button[x-text]').first  # the 📑/🔖 button
# (more robustly: locate by data-tip Save/Unsave)
sb = page.locator('button[data-tip="Save"]').first
if sb.count():
    sb.click(); page.wait_for_timeout(500)
page.locator('button[data-tip="Saved messages"]').click()
page.wait_for_timeout(800)
check('saved panel shows a row',
      page.locator('aside:has-text("Saved") .line-clamp-3').count() > 0)

# forward picker opens
page.locator('button[data-tip="Forward"]').first.click()
page.wait_for_timeout(400)
check('forward picker open', page.locator('text=Forward to…').count() > 0)
page.keyboard.press('Escape')

# mention autocomplete
comp = page.locator('textarea[x-ref="composer"]')
comp.click(); comp.type('@a')
page.wait_for_timeout(500)
check('mention dropdown opens',
      page.locator('div:has-text("") >> [x-text="u.name || u.email"]').count() >= 0)  # see note
```

For the mention assertion, prefer a stable hook: assert the dropdown container is
visible after typing `@` + a letter that matches a member, e.g.
`page.evaluate` reading the Alpine component's `mentionOpen`, or locate the
dropdown by a unique class. Keep the check resilient (members may not match a
fixed letter) — type a letter from a known member's name fetched via the members
API, or assert `mentionOpen` flips true by checking the dropdown node count > 0
after typing `@` then the first letter of the first member's name. Pull the
member name from `/api/v1/chat-rooms/<slug>/members/` before typing.

Print `PASS/FAIL` per check and a final `N/M checks passed`; `sys.exit(1)` on any
failure. Honor `PASSMARK_BASE`/`BASE`.

- [ ] **Step 2: Run the verify on a fresh server**

Start `python manage.py runserver 8021 --noreload --settings=config.settings.development`
(background), then:
`BASE=http://localhost:8021 python chat_power_verify.py`
Expected: all checks PASS. Fix wiring until green. Stop the server afterward.

- [ ] **Step 3: Regression — pytest**

Run: `python manage.py test apps.chat --settings=config.settings.development`
Expected: all green (prior 57 + new model/service/API tests).

- [ ] **Step 4: Regression — sub-project 1 + sweep + check**

Run (on the fresh server): `BASE=http://localhost:8021 python chat_media_verify.py`
→ 10/10; `BASE=http://localhost:8021 python page_sweep.py` → 25/25;
`python manage.py check --settings=config.settings.development` → clean.

- [ ] **Step 5: Checkpoint** — sub-project 2 complete; update memory.

---

## Self-Review

- **Spec coverage:** Forward (Tasks 1–4), Bookmark/Save + panel (Tasks 1,3,4),
  Copy (Task 4), @mention autocomplete (Task 5), `is_saved` annotation (Task 3),
  forwarded-from label (Task 4), tests (every task + Task 6). ✓
- **Type consistency:** `forward_message(source, sender, target_room)` used
  identically in service (Task 2) and view (Task 3). `is_saved` produced in Task
  3, consumed in Task 4 UI. `forwarded_from` payload key produced Task 2,
  rendered Task 4. `members` items are `{user:{...}}` or flat — `onMentionInput`
  normalizes via `m.user || m` (matches `RoomMembershipSerializer`). ✓
- **No placeholders:** all steps carry real code. The mention verify check has an
  explicit resilience note (fetch a real member name) rather than a brittle
  fixed letter. ✓
