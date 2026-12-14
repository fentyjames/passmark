# Chat Rich Media Capture & Preview Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add in-browser voice/video message recording, a shared draggable overlay viewer for video/Word/Excel/PowerPoint/CSV, and a per-room attachment gallery to the existing chat system.

**Architecture:** Reuse the existing `MessageAttachment` upload pipeline for recordings (no new model). Add one read-only gallery endpoint. Add a global `window.AlMedia` overlay component modeled on the existing `window.AlPdf`, lazy-loading renderers (docx-preview, pptx-preview, SheetJS) via the established `_injectScript` pattern. Wire it all into `templates/chat/index.html`.

**Tech Stack:** Django 5 + DRF + Channels, Alpine.js, Tailwind (CDN), MediaRecorder/getUserMedia, docx-preview, pptx-preview, SheetJS (xlsx).

## Global Constraints

- This directory is **not a git repo** (`Is a git repository: false`). "Commit" steps are replaced with a checkpoint note: run the listed checks, confirm green, move on.
- Dev server **caches templates** — restart `runserver` after any `base.html` / template edit before browser testing.
- Run Django via `venv\Scripts\python.exe` (system Python lacks `drf_yasg`).
- Verify scripts honor the `BASE`/`PASSMARK_BASE` env var; passmark dev server is on `:8001`.
- Allowed upload extensions (`CHAT_ALLOWED_EXTENSIONS`) already include `webm, ogg, wav, mp4` — no settings change needed for recordings.
- No new model / migration in this sub-project.
- Static JS cache-busting: bump/append `?v=` query strings on changed scripts.

---

### Task 1: Backend — `validate_upload` categorizes recordings by content-type

**Files:**
- Modify: `apps/chat/services.py` (`validate_upload`, ~line 69-89)
- Test: `apps/chat/tests.py`

**Interfaces:**
- Produces: `validate_upload(file, user) -> (kind, content_type)` where `kind` is now derived from `file.content_type` prefix (`audio/` → `'audio'`, `video/` → `'video'`) when present, else the existing `EXT_KIND[ext]` fallback.

- [ ] **Step 1: Write failing tests** in `apps/chat/tests.py` — a `SimpleUploadedFile` named `voice.webm` with `content_type='audio/webm'` yields `kind == 'audio'`; one named `clip.webm` with `content_type='video/webm'` yields `'video'`; one named `clip.webm` with empty content_type falls back to `'video'` (EXT_KIND). Use a student user fixture and assert the extension allowlist still accepts `webm`.

- [ ] **Step 2: Run** `venv\Scripts\python.exe -m pytest apps/chat/tests.py -k validate_upload -v` — expect FAIL (audio case returns `'video'`).

- [ ] **Step 3: Implement** in `validate_upload`, after the size check, replace the `kind = EXT_KIND.get(ext, 'other')` line with:
```python
    ct = (getattr(file, 'content_type', '') or '').lower()
    if ct.startswith('audio/'):
        kind = 'audio'
    elif ct.startswith('video/'):
        kind = 'video'
    else:
        kind = EXT_KIND.get(ext, 'other')
    content_type = ct or EXT_CONTENT_TYPE.get(ext, '')
    return kind, content_type
```
(Remove the now-duplicated trailing `kind`/`content_type`/`return` lines.)

- [ ] **Step 4: Run** the same pytest — expect PASS.

- [ ] **Step 5: Checkpoint** — `venv\Scripts\python.exe manage.py check` clean.

---

### Task 2: Backend — room attachment gallery endpoint

**Files:**
- Modify: `apps/chat/views.py` (`ChatRoomViewSet`, add `attachments` action near `messages`, ~line 188)
- Test: `apps/chat/tests.py`

**Interfaces:**
- Produces: `GET /api/v1/chat-rooms/<slug>/attachments/?kind=<k>&q=<s>&limit=<n>&before=<iso>` → JSON list, newest first, each item:
  `{id, url, name, kind, size, human_size, content_type, created_at, message_id, sender_name}`. Membership-gated via `_require_visible`. Excludes attachments on deleted messages.

- [ ] **Step 1: Write failing tests** in `apps/chat/tests.py`: seed a room with messages bearing image + pdf attachments and a deleted message with an attachment. Assert: member GET returns 200 with the non-deleted attachments and correct keys; `?kind=image` filters; `?q=<partial name>` filters on `original_name`; non-member GET → 403; anonymous → 401; deleted-message attachment is excluded.

- [ ] **Step 2: Run** `venv\Scripts\python.exe -m pytest apps/chat/tests.py -k attachments -v` — expect FAIL (404, no route).

- [ ] **Step 3: Implement** the action on `ChatRoomViewSet`:
```python
    @action(detail=True, methods=['get'])
    def attachments(self, request, slug=None):
        room = self._get_room()
        self._require_visible(room)
        params = request.query_params
        qs = MessageAttachment.objects.filter(
            message__room=room, message__is_deleted=False,
        ).select_related('message', 'message__sender')
        if params.get('kind'):
            qs = qs.filter(kind=params['kind'])
        if params.get('q'):
            qs = qs.filter(original_name__icontains=params['q'])
        before = params.get('before')
        if before:
            dt = parse_datetime(before)
            if dt:
                qs = qs.filter(created_at__lt=dt)
        limit = min(int(params.get('limit', 60)), 200)
        page = list(qs.order_by('-created_at')[:limit])
        data = [{
            'id': str(a.id), 'url': a.file.url, 'name': a.original_name,
            'kind': a.kind, 'size': a.size_bytes, 'human_size': a.human_size,
            'content_type': a.content_type,
            'created_at': a.created_at.isoformat(),
            'message_id': str(a.message_id),
            'sender_name': services._display_name(a.message.sender),
        } for a in page]
        return Response(data)
```
Ensure `MessageAttachment` is imported in `views.py` (add to the existing models import if absent).

- [ ] **Step 4: Run** the pytest — expect PASS.

- [ ] **Step 5: Checkpoint** — `manage.py check` clean.

---

### Task 3: Global `AlMedia` overlay viewer (partial + JS + base wiring)

**Files:**
- Create: `templates/partials/media_viewer.html`
- Create: `static/js/al_media_viewer.js`
- Modify: `templates/base.html` (after the pdf_viewer include, ~line 1076)

**Interfaces:**
- Produces: `window.AlMedia.open(url, title, opts)` where `opts = {kind, name, revoke}` and `kind ∈ {'video','doc','sheet','slides','csv'}`. Draggable, resizable, Esc-to-close, download button. Lazy-loads renderers; on load/render failure shows a download fallback.

- [ ] **Step 1: Create `templates/partials/media_viewer.html`** — overlay shell mirroring `partials/pdf_viewer.html`: a hidden fixed `#al-media` container (z-index just below modals, e.g. 480 to match AlPdf), titlebar with title span + download `<a>` + close `✕`, a `.alm-body` scroll area, `resize: both`. Use design-system CSS vars (`--t-surf`, `--t-border`, etc.). Keep it framework-light (vanilla, controlled by `al_media_viewer.js`), same as pdf_viewer.

- [ ] **Step 2: Create `static/js/al_media_viewer.js`** — a vanilla IIFE exposing `window.AlMedia` with:
  - `open(url, title, {kind, name, revoke})`: show overlay, set title, set download href, clear body, dispatch to the right renderer; track `revoke` to `URL.revokeObjectURL` on close.
  - `close()`: hide, clear body, stop/teardown, revoke if needed.
  - `_inject(src)`: promise script loader (mirror `_injectScript`): resolve if already present.
  - Renderers:
    - `video` → `body.innerHTML = '<video controls style="max-width:100%">'` with `src`.
    - `csv` → fetch text, parse (simple quoted-CSV split), build `<table>`.
    - `sheet` → `await _inject('https://cdn.jsdelivr.net/npm/xlsx@0.18.5/dist/xlsx.full.min.js')`, fetch arraybuffer, `XLSX.read`, render first sheet to table + sheet-name tab buttons that re-render.
    - `doc` → ensure `window.JSZip` then docx-preview (same URLs as `player.js`: jszip 3.10.1, `docx-preview@0.3.2`), fetch blob, `window.docx.renderAsync(blob, body, null, {inWrapper:true, breakPages:true})`.
    - `slides` → `_inject('https://cdn.jsdelivr.net/npm/pptx-preview@1.0.2/dist/pptx-preview.umd.js')`, fetch arraybuffer, init previewer into body.
  - Drag (titlebar `mousedown`) + Esc handler. Wrap each renderer in try/catch → fallback `<div>` with a download link.

- [ ] **Step 3: Wire into `base.html`** after line 1076:
```html
{% include "partials/media_viewer.html" %}
<script src="/static/js/al_media_viewer.js?v=1"></script>
```

- [ ] **Step 4: Manual smoke** — restart runserver; on any page run in console `AlMedia.open('/static/<some>.csv','test',{kind:'csv'})` and confirm overlay opens with a table. (Covered more fully by Task 6.)

- [ ] **Step 5: Checkpoint** — no console errors on load; `manage.py check` clean.

---

### Task 4: Chat composer — voice & video recording

**Files:**
- Modify: `templates/chat/index.html` (composer block ~line 399-424; `chatApp()` state + methods)

**Interfaces:**
- Consumes: existing `addFiles(list)`, `pendingFiles`, `canPostHere()`, `send()`.
- Produces: recording adds a `File` to `pendingFiles` (so existing `send()` path uploads it). New state: `recording` (`null | 'audio' | 'video'`), `recSecs`, `recStream`, `recRecorder`, `recChunks`, `recTimer`. New methods: `startRec(kind)`, `stopRec()`, `cancelRec()`, `teardownRec()`.

- [ ] **Step 1: Add state** to `chatApp()` return object: `recording: null, recSecs: 0, recStream: null, recRecorder: null, recChunks: [], recTimer: null,` and constants `REC_MAX_AUDIO: 300, REC_MAX_VIDEO: 120,`.

- [ ] **Step 2: Add buttons** in the composer's left button group (next to 📎/😊/`</>`): 🎙 (`@click="startRec('audio')"`) and 🎥 (`@click="startRec('video')"`), each `x-show="!recording"`. Add a recording bar (`x-show="recording"`) replacing the textarea row: red ● dot, `x-text` `mm:ss` timer, a `<video x-ref="recPreview" x-show="recording==='video'" muted autoplay>` panel, **Stop** (`@click="stopRec()"`) and **Cancel** (`@click="cancelRec()"`) buttons.

- [ ] **Step 3: Implement methods** in `chatApp()`:
```javascript
    async startRec(kind) {
      if (this.recording || !this.canPostHere()) return;
      try {
        const constraints = kind === 'video' ? { video: true, audio: true } : { audio: true };
        this.recStream = await navigator.mediaDevices.getUserMedia(constraints);
      } catch (_) { this.showToast('Unavailable', 'Microphone/camera access was denied.'); return; }
      this.recording = kind; this.recSecs = 0; this.recChunks = [];
      if (kind === 'video') this.$nextTick(() => { const v = this.$refs.recPreview; if (v) { v.srcObject = this.recStream; v.play().catch(()=>{}); } });
      const mime = kind === 'video' ? 'video/webm' : 'audio/webm';
      const type = MediaRecorder.isTypeSupported(mime) ? mime : '';
      this.recRecorder = new MediaRecorder(this.recStream, type ? { mimeType: type } : undefined);
      this.recRecorder.ondataavailable = (e) => { if (e.data.size) this.recChunks.push(e.data); };
      this.recRecorder.onstop = () => this._finishRec(kind);
      this.recRecorder.start();
      const max = kind === 'video' ? this.REC_MAX_VIDEO : this.REC_MAX_AUDIO;
      this.recTimer = setInterval(() => { if (++this.recSecs >= max) this.stopRec(); }, 1000);
    },
    stopRec() { if (this.recRecorder && this.recRecorder.state !== 'inactive') this.recRecorder.stop(); clearInterval(this.recTimer); },
    cancelRec() { this.recChunks = []; this.stopRec(); this.teardownRec(); this.recording = null; },
    _finishRec(kind) {
      const blob = new Blob(this.recChunks, { type: kind === 'video' ? 'video/webm' : 'audio/webm' });
      this.teardownRec();
      if (this.recording && this.recChunks.length) {
        const stamp = new Date().toISOString().replace(/[:.]/g, '-');
        const name = (kind === 'video' ? 'video-message-' : 'voice-message-') + stamp + '.webm';
        const file = new File([blob], name, { type: blob.type });
        this.addFiles([file]);
      }
      this.recording = null; this.recChunks = [];
    },
    teardownRec() { if (this.recStream) { this.recStream.getTracks().forEach(t => t.stop()); this.recStream = null; } clearInterval(this.recTimer); },
    recClock() { const s = this.recSecs; return String((s/60)|0).padStart(2,'0') + ':' + String(s%60).padStart(2,'0'); },
```

- [ ] **Step 4: Teardown on room switch** — in `openRoom()`, add `this.cancelRec();` near the top (after the socket close), so switching rooms stops the camera/mic.

- [ ] **Step 5: Bump JS** — none (inline script). Manual smoke: click 🎙, grant mic, see timer, Stop → a `voice-message-*.webm` chip appears in pending files; Send posts it and it renders as an audio attachment. Repeat 🎥.

- [ ] **Step 6: Checkpoint** — `manage.py check` clean; no console errors.

---

### Task 5: Chat — View buttons (AlMedia) + attachment gallery panel

**Files:**
- Modify: `templates/chat/index.html` (attachment card ~line 291-306; header buttons ~line 158-177; new panel; `chatApp()` state + methods)

**Interfaces:**
- Consumes: `window.AlMedia.open`, existing `openPdf`, `lightbox`, the Task 2 endpoint.
- Produces: gallery state `showGallery`, `gallery` (array), `galleryKind`, `galleryQ`; methods `toggleGallery()`, `loadGallery()`, `viewAttachment(a)`.

- [ ] **Step 1: Audio/video inline + View button** — in the non-image attachment card, before the existing PDF `view` button add:
  - `<audio x-show="a.kind==='audio'" :src="a.url" controls class="h-8">` rendered instead of the file row for audio (or below the row).
  - A generic **View** button for office/video:
```html
<button x-show="['video','doc','sheet','slides'].includes(a.kind)" @click="viewAttachment(a)"
        class="text-[10px] text-sky font-medium px-1.5 py-0.5 rounded border border-sky/30 hover:bg-sky/5">view</button>
```

- [ ] **Step 2: `viewAttachment` method** in `chatApp()`:
```javascript
    viewAttachment(a) {
      if (a.kind === 'image') { this.lightbox = a.url; return; }
      if (a.kind === 'pdf') { window.AlPdf.open(a.url, a.name); return; }
      window.AlMedia.open(a.url, a.name, { kind: a.kind, name: a.name });
    },
```

- [ ] **Step 3: Gallery header button** — add next to 👥 in the room header:
```html
<button @click="toggleGallery()" data-tip="Files & media"
        class="w-8 h-8 rounded-lg text-muted hover:text-text hover:bg-surf2 transition-colors" :class="showGallery?'bg-surf2 text-text':''">🖼</button>
```
and set `showMembers=false; showSearch=false` inside `toggleGallery`.

- [ ] **Step 4: Gallery panel** — add an `<aside x-show="showGallery" x-cloak>` beside the messages list (sibling of the members panel ~line 347), with: title "Files & media", category filter chips bound to `galleryKind` (`''`,`image`,`video`,`audio`,`doc`,`sheet`,`slides`,`code`,`archive`,`other`), a name filter input bound to `galleryQ` (`@input.debounce.300ms="loadGallery()"`), and a scrollable list of `gallery` items: image thumb (`@click="lightbox=item.url"`) or `kindIcon`, name/size/sender/date, **View** (`@click="viewAttachment(item)"`) + download `<a>`.

- [ ] **Step 5: Gallery state + methods** in `chatApp()`:
```javascript
    showGallery: false, gallery: [], galleryKind: '', galleryQ: '',
    toggleGallery() { this.showGallery = !this.showGallery; this.showMembers = false; this.showSearch = false; if (this.showGallery) this.loadGallery(); },
    async loadGallery() {
      const p = new URLSearchParams({ limit: '80' });
      if (this.galleryKind) p.set('kind', this.galleryKind);
      if (this.galleryQ.trim()) p.set('q', this.galleryQ.trim());
      const res = await Auth.apiFetch(`/api/v1/chat-rooms/${this.active.slug}/attachments/?${p}`);
      if (res && res.ok) this.gallery = await res.json();
    },
```
Add `galleryKind` reactivity: re-call `loadGallery()` when a chip is clicked (set + load in the click handler). Reset `showGallery=false` in `openRoom()`.

- [ ] **Step 6: Checkpoint** — restart runserver; manually: upload a docx/xlsx/csv/mp4, click View → AlMedia overlay renders; open 🖼 panel → items listed, filter by category + name works.

---

### Task 6: Verification script + regression

**Files:**
- Create: `chat_media_verify.py` (repo root)

- [ ] **Step 1: Write `chat_media_verify.py`** — Playwright script honoring `BASE`/`PASSMARK_BASE` (default `http://127.0.0.1:8001`), logging in as the seeded student (`uitest@passmark.test` / `UiTest1234!`), opening `/chat/`, entering a room, and asserting: (a) 🎙 and 🎥 buttons exist; (b) the 🖼 Files panel opens and shows category chips; (c) `AlMedia` is defined (`page.evaluate("typeof window.AlMedia")`); (d) calling `AlMedia.open` with a known static CSV opens `#al-media` with a non-empty `.alm-body`. Print `PASS n/n`, exit non-zero on failure. Do **not** attempt real getUserMedia (headless can't grant it) — assert only that clicking 🎙 with permissions denied surfaces the toast OR skip actual capture.

- [ ] **Step 2: Run pytest** — `venv\Scripts\python.exe -m pytest apps/chat/tests.py -v` — all chat tests pass.

- [ ] **Step 3: Run verify** — start the dev server on `:8001` (kill orphans first), `venv\Scripts\python.exe chat_media_verify.py` — expect `PASS n/n`.

- [ ] **Step 4: Run** `venv\Scripts\python.exe page_sweep.py` — stays green (chat page still loads).

- [ ] **Step 5: Checkpoint** — `manage.py check` clean; summarize results.

## Self-Review

- **Spec coverage:** Voice (T4) ✓, Video (T4) ✓, overlay viewer for video/doc/sheet/slides/csv (T3) ✓, View wiring (T5) ✓, gallery endpoint (T2) ✓, gallery panel (T5) ✓, recording categorization fix (T1) ✓, tests (T1,T2,T6) ✓.
- **Placeholders:** none — all code blocks concrete.
- **Type consistency:** `AlMedia.open(url, title, {kind,name,revoke})` used identically in T3/T5; attachment payload keys in T2 match T5 gallery rendering (`url,name,kind,human_size,sender_name,created_at`); `viewAttachment` routes pdf→AlPdf, image→lightbox, else→AlMedia consistently.
