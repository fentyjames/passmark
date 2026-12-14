# Offline Download + Sync (Phase 2, Workstream 4) — Design

**Date:** 2026-06-13
**Status:** Approved in session; awaiting written-spec review.
**Builds on:** Phase 2 design (`2026-06-12-lesson-workspace-phase2-design.md`, §4), the chat
offline-outbox pattern (`apps/chat`, `client_id` dedupe + replay), the existing service worker
(`templates/sw.js`, registered at `/sw.js`), and the `AlNet` / `Auth.apiFetch` plumbing in
`templates/base.html`.

This is the largest Phase 2 workstream and the one most central to the project's core principle:
**offline-first community education for low-connectivity regions**. It makes downloaded course
content fully usable with no connection, and reconciles learner activity (progress, notes, quiz
attempts) when connectivity returns.

## Goals

- Download any downloadable lesson (text, code, video, audio, PDF, EPUB, Word, PowerPoint, quiz,
  assignment) for full offline use, plus a course-level "Download all".
- Read/watch downloaded content with zero connectivity, including video playback from cache.
- Capture learner mutations offline (lesson progress, notes, quiz attempts) and replay them
  reliably on reconnect, with dedupe so replays are idempotent.
- Manage downloaded content (list, size, delete, free space) from the dashboard.

## Non-goals (this build)

- **Flashcards** (Phase 2 WS3) are not built yet, so they are excluded from the offline outbox.
  The outbox is designed to be extensible (kind-tagged entries) so wiring flashcard `review/`
  in later is a one-line registration — but no flashcard code ships here.
- The heavyweight `sync_engine` CRDT app (healthcare-oriented, not wired into LMS data) is left
  **untouched**. We use the lightweight IndexedDB + Cache Storage approach below, matching the
  chat outbox already in use.
- Out of scope (Phase 3+): offline search, offline discussion posting, cross-device download
  sync, content versioning, conflict UI beyond last-write-wins.

---

## Architecture overview

Three cooperating layers, each independently testable:

1. **`offline.js`** — a small dependency-free module owning all IndexedDB and Cache Storage
   access. Pure storage/queue primitives; no UI, no DOM. Exposed on `window.AlOffline`.
2. **Service worker (`sw.js`)** — adds a cache-first route for the downloads bucket so cached
   media/pages are served transparently when offline. No knowledge of IndexedDB.
3. **UI + sync glue** — download buttons, My Downloads, offline badges, and the outbox
   replay driver live in `player.js`, `base.html` (boot/online hooks), and the relevant
   templates. They call `AlOffline` and `Auth.apiFetch`.

The clean boundary: `offline.js` knows storage but not the app; `sw.js` knows caching but not the
queue; the UI knows the app but delegates all persistence to `offline.js`. Each can be reasoned
about and tested without the others.

---

## 1. Client storage (`static/js/offline.js`)

A new module loaded in `base.html` (before `player.js`), exposing `window.AlOffline`.

### IndexedDB database `al_offline` (version 1)

- **`lessons`** object store, `keyPath` = lesson id (string):
  ```
  {
    id,                       // lesson UUID
    lesson,                   // full lesson JSON — identical shape navigateTo() consumes
    manifest: {
      media_urls: [...],      // every same-origin media URL referenced by the lesson
      total_bytes,            // sum of cached file sizes (best-effort)
      downloaded_at,          // ISO timestamp
      course_slug, title, content_type,
      status                  // 'complete' | 'partial'
    },
    progress: { ... }         // optimistic local progress mirror (resume position, completion)
  }
  ```
- **`outbox`** object store, `keyPath` = `seq` (auto-increment):
  ```
  { seq, client_id, kind, method, url, body, queued_at }
  ```
  `kind ∈ {'progress','note_create','note_update','note_delete','quiz_attempt'}`.
  `client_id` is a fresh UUID per logical mutation (used for server-side dedupe).

`AlOffline` API (all Promise-based):

- `putLesson(record)`, `getLesson(id)`, `deleteLesson(id)`, `allLessons()`
- `enqueue(entry)`, `peekAll()`, `dequeue(seq)`, `outboxCount()`
- `mergeLessonProgress(id, patch)` — update the local progress mirror so resume positions
  survive offline.
- Small helpers: `isDownloaded(id)`, `estimate()` → wraps `navigator.storage.estimate()`.

### Cache Storage bucket `al-lessons-v1`

Separate from the SW's versioned `passmark-v4` app-shell cache. Holds:

- Each lesson's media files (video/audio/pdf/epub/doc/slides/attachment) keyed by their URL.
- The `/lessons/<id>/` page HTML shell so a downloaded lesson opens cold offline.

**Never purged on SW `activate`** — only the versioned app cache is swept. Deleting downloads is
explicit (My Downloads UI calls `caches.open('al-lessons-v1')` + `cache.delete(url)` and
`AlOffline.deleteLesson`).

---

## 2. Download manager

### Entry points

- **Per-lesson Download** button — workspace Overview tab and a small icon on each sidebar lesson
  row. Hidden when `lesson.is_downloadable === false`.
- **Course-level "Download all"** — button on `templates/courses/detail.html` that iterates the
  course's downloadable lessons sequentially, with aggregate progress and a combined size
  estimate.

### Size estimate

Before downloading, show approximate size: issue `HEAD` requests for each media URL and sum
`Content-Length`; if a HEAD is unavailable/opaque, fall back to the lesson's `download_size_mb`.
Course-level sums per-lesson estimates.

### Download flow (per lesson)

1. Fetch lesson JSON (`/api/v1/lessons/<id>/`) → `AlOffline.putLesson` with `status:'partial'`.
2. Open `al-lessons-v1`; for each media URL **not already cached**, `fetch` then `cache.put`
   (file-granular resume — already-cached files are skipped).
3. `fetch` the `/lessons/<id>/` page HTML → `cache.put`.
4. Recompute `total_bytes`, set `status:'complete'`, re-`putLesson`.

Per-file progress bar. A file failure retries once, then the lesson is marked `partial` with a
**Retry** button (re-runs the flow, skipping cached files). On the first successful download,
call `navigator.storage.persist()`.

### My Downloads (dashboard)

A dashboard section (and an entry in the mobile-nav overflow) listing downloaded lessons grouped
by course:

- Per-lesson: title, type icon, size, **Delete**.
- Per-course: subtotal + **Free up space** (deletes all of that course's downloads).
- Total usage from `navigator.storage.estimate()` with a small usage bar.
- `QuotaExceededError` anywhere → toast "Storage full — free up space" linking to My Downloads.

---

## 3. Service worker changes (`templates/sw.js`)

- Bump app-cache name `passmark-v3` → **`passmark-v4`**.
- Add a **new routing rule before** all existing handlers in the `fetch` listener: on a GET,
  check `al-lessons-v1` first; if a match exists, serve it **cache-first** (no revalidation —
  media files are immutable per URL).
- Navigation requests to a downloaded `/lessons/<id>/` while offline → serve the cached shell
  from `al-lessons-v1`; otherwise fall through to the existing network-first → `/offline/` logic.
- `activate` purges only non-current **versioned** caches; it explicitly preserves
  `al-lessons-v1`.

No IndexedDB access in the SW — it only reads the cache bucket the download manager populated.

---

## 4. Player offline behavior (`static/js/lessons/player.js`, bump `?v=10` → `?v=11`)

- **Lesson JSON resolution** extends the existing in-memory cache chain: in-memory →
  `AlOffline.getLesson(id)` when the network fetch fails → friendly **"Not available offline —
  download it next time you're online"** stage when neither has it. When loaded from IDB, merge
  the local `progress` mirror so the resume position is correct.
- Media URLs are **not rewritten**; the SW serves them from `al-lessons-v1` transparently.
- **Offline affordances:** when `netState === 'offline'`, downloaded sidebar lessons show a small
  offline badge; non-downloaded lessons are dimmed with a tooltip. Search panel and Discussion
  tab show a "needs a connection" inline note offline (no request fired).
- All player offline UI keys off the existing `appShell.netState` (`online|syncing|offline`,
  already driven by `navigator.onLine` + `AlNet`).

---

## 5. Outbox + sync

### Queuing wrapper

Add `Auth.apiFetchQueued(url, opts, {kind, client_id})` in `base.html` alongside `apiFetch`:

- Attempts the normal `apiFetch`. On a network error **or** when `!navigator.onLine`, it writes
  the mutation to the IDB outbox (`AlOffline.enqueue`) with a fresh `client_id` and returns a
  synthetic `{queued: true}` result so callers proceed optimistically.
- Callers updated to use it: progress `track/` + `complete/`, `LessonNote` create/update/delete,
  and quiz attempt submission. Each passes its `kind`.
- Optimistic UI: a queued note appears immediately; queued progress is also written to the IDB
  lesson `progress` mirror so resume survives a reload while offline.

### Replay driver

A module-level `AlSync.drain()` in `base.html`:

- Triggered on the `online` event and once on app boot when `navigator.onLine`.
- A module-level boolean lock prevents concurrent drains.
- Drains the outbox **FIFO**: for each entry, replay with `Auth.apiFetch` carrying its
  `client_id`. `2xx`/`4xx` → `AlOffline.dequeue(seq)` (a `4xx` is also logged and accumulates a
  single toast "Some offline changes couldn't sync"). A network error → stop the drain and leave
  the rest queued for the next trigger.
- `quiz_attempt` entries are multi-request, so they are replayed by a **dedicated handler** (see
  below) rather than the generic single-request path.
- After a successful drain, dispatch `al:synced` so the UI can refresh affected views and clear
  the syncing indicator.

### Backend additions

- `track/` and `complete/` are already idempotent (last-write-wins); covered by replay tests, no
  schema change.
- **`LessonNote.client_id`** — new nullable `UUIDField`, `unique_together (user, client_id)`
  (migration `apps/lessons/migrations/0005`). The create serializer accepts an optional
  `client_id`; a replayed create with a seen `(user, client_id)` returns the existing note
  (idempotent), mirroring `RoomMessage` dedupe in `apps/chat`. Update/delete are naturally
  idempotent by note id.

### Quizzes offline (riskiest piece — built last, behind its own checks)

- Quiz questions ride inside the downloaded lesson JSON (already serialized for the player).
- Taking a quiz offline stores the chosen answer set locally and enqueues **one composite**
  outbox entry of `kind:'quiz_attempt'` containing the full answer payload.
- The dedicated replay handler reproduces the normal server sequence on reconnect: start attempt
  → submit answers → finalize, using the stored answers. UI state while queued:
  **"Submitted offline — will be graded when you're back online"**; after the drain succeeds and
  `al:synced` fires, the results screen is fetched and shown.
- A duplicate replay (e.g. interrupted drain) is guarded by the attempt's own `client_id`; if the
  backend's quiz-attempt create does not already dedupe, it gets the same nullable `client_id`
  treatment. (Resolved during planning by inspecting the quiz attempt model/endpoint.)

---

## 6. Testing

### pytest

- `LessonNote` `client_id` dedupe: two creates with the same `(user, client_id)` → one row, second
  returns the existing note.
- `track/` and `complete/` idempotency under repeated replay (same payload twice → consistent
  final state, no error).
- Quiz attempt replay idempotency (whatever dedupe key the attempt model uses).

### `offline_verify.py` (Playwright, repo root, kept; honors `BASE` env)

- Persistent context or `serviceWorkers: 'allow'`; **wait for SW registration/activation** before
  going offline.
- login → download a **video** lesson and a **text** lesson (assert both reach `status:'complete'`
  in IDB and files land in `al-lessons-v1`).
- `context.set_offline(True)` → open both lessons: content renders; video **plays from cache**
  (assert `currentTime` advances).
- Offline: write a note and take a quiz → assert outbox has the entries; note appears
  optimistically; quiz shows the "submitted offline" state.
- `context.set_offline(False)` → assert the outbox drains: note persists server-side after reload,
  quiz attempt is recorded and results appear.
- A non-downloaded lesson opened offline shows the friendly "Not available offline" stage.
- Delete a download → its files leave `al-lessons-v1` and the IDB record is gone.

Keep green after this workstream: full pytest suite, `ws_sweep.py`, `page_sweep.py`,
`docs_verify.py`.

---

## 7. Build order

1. `offline.js` (IndexedDB + Cache Storage primitives) + unit-level sanity via a tiny harness.
2. SW cache-first route for `al-lessons-v1` + `passmark-v4` bump.
3. Download manager (per-lesson) + My Downloads dashboard section.
4. Course-level "Download all".
5. Player offline JSON fallback + offline affordances.
6. Outbox wrapper + replay driver; `LessonNote.client_id` migration + serializer dedupe; wire
   progress + notes.
7. Quiz offline capture + composite replay handler (last, behind its own verify checks).
8. `offline_verify.py` + pytest; full suite green.

`player.js` `?v=` bumped once (→ `?v=11`). `sw.js` cache → `passmark-v4` in this workstream only.

## Error handling summary

- Download: per-file retry once then "partial" + Retry button; `QuotaExceededError` → toast +
  "Free up space" link.
- Offline read: not-downloaded → friendly stage; downloaded → served from cache via SW.
- Outbox: `4xx` removed from queue but logged + single toast; network error → stop, retry next
  trigger; never silently dropped.
- Quiz offline: clear "submitted offline" state; results appear only after a successful drain.
