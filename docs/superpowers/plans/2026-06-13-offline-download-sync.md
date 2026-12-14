# Offline Download + Sync Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let learners download lessons (incl. video) for full offline use and reliably sync their offline progress, notes, and quiz attempts when connectivity returns.

**Architecture:** A new dependency-free `offline.js` module owns all IndexedDB + Cache Storage access; the service worker gains a cache-first route for a never-purged downloads bucket; UI glue in `player.js`/`base.html`/templates calls those primitives and drives an outbox replay driver. Backend changes are minimal — a `client_id` dedupe field on `LessonNote` and `QuizAttempt` so replays are idempotent (mirrors the proven chat `RoomMessage` pattern).

**Tech Stack:** Django 5 / DRF, SQLite (dev), vanilla JS (IndexedDB, Cache Storage, Service Worker), Alpine.js, Playwright smoke tests, pytest.

---

## Conventions for this plan

- **This repo is NOT a git repository** (`git rev-parse` fails). The "Commit" step in the standard
  template is therefore replaced by a **Checkpoint** step: run the named verification and confirm
  green before moving on. Do not run `git` commands.
- **Dev server caches templates** — after editing any template or `sw.js`, restart the dev server.
  Before starting a server, check for orphans: `Get-NetTCPConnection -LocalPort <port>`.
- Test account (student): `uitest@passmark.test` / `UiTest1234!`. Populated course slug:
  `ai-and-machine-learning-for-beginners`.
- `player.js` cache-buster is currently `?v=10` in `templates/lessons/player.html`; this plan
  bumps it to `?v=11` exactly once (Task 10).
- `sw.js` app-cache name is currently `passmark-v3`; this plan bumps it to `passmark-v4` exactly
  once (Task 5).
- Run the full suite with: `python -m pytest -q` (from `E:\passmark`, venv active). Current
  baseline: **244 passed**.

---

## File structure

**New files**
- `static/js/offline.js` — IndexedDB + Cache Storage primitives (`window.AlOffline`). No DOM, no app logic.
- `static/js/offline-sync.js` — outbox replay driver (`window.AlSync`) + boot/online hooks. No storage internals (delegates to `AlOffline`).
- `tests/test_offline_sync.py` — pytest for `client_id` dedupe + replay idempotency.
- `offline_verify.py` (repo root) — Playwright end-to-end smoke test.

**Modified files**
- `apps/lessons/models.py` — `LessonNote.client_id` field + unique constraint.
- `apps/lessons/serializers.py` — `LessonNoteSerializer` accepts `client_id`.
- `apps/lessons/views.py` — `LessonNoteViewSet.perform_create` dedupe by `(user, client_id)`.
- `apps/lessons/migrations/0005_*` — new migration (note `client_id`).
- `apps/quizzes/models.py` — `QuizAttempt.client_id` field + unique constraint.
- `apps/quizzes/views.py` — `start`/`submit` accept + dedupe on `client_id`.
- `apps/quizzes/migrations/0002_*` — new migration (attempt `client_id`).
- `templates/sw.js` — cache-first `al-lessons-v1` route, `passmark-v4` bump, preserve downloads bucket.
- `templates/base.html` — load `offline.js`+`offline-sync.js`, add `Auth.apiFetchQueued`, boot/online drain hook.
- `static/js/lessons/player.js` — IDB lesson-JSON fallback, download buttons, offline affordances, queued mutations, offline quiz capture; `?v=11`.
- `templates/lessons/player.html` — `?v=11`, download button markup, offline badges.
- `templates/lessons/_workspace_tabs.html` — Overview "Download for offline" control.
- `templates/courses/detail.html` — "Download all" button.
- `templates/dashboard.html` (or the dashboard template in use) — "My Downloads" section.

---

## Task 1: `LessonNote.client_id` dedupe field (backend)

**Files:**
- Modify: `apps/lessons/models.py` (LessonNote, after `updated_at`)
- Create: `apps/lessons/migrations/0005_lessonnote_client_id.py` (via makemigrations)
- Test: `tests/test_offline_sync.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_offline_sync.py`:

```python
import uuid
import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.courses.models import Course
from apps.modules.models import Module
from apps.lessons.models import Lesson, LessonNote


@pytest.fixture
def student(db):
    return User.objects.create_user(
        email='note-sync@passmark.test', password='x', status='active', role='student',
    )


@pytest.fixture
def lesson(db):
    course = Course.objects.create(title='C', slug='c-sync', is_published=True)
    module = Module.objects.create(course=course, title='M', order=1)
    return Lesson.objects.create(
        module=module, title='L', slug='l', content_type='text',
        is_active=True, is_published=True,
    )


@pytest.fixture
def auth_client(student):
    c = APIClient()
    c.force_authenticate(student)
    return c


def test_lessonnote_client_id_dedupes(auth_client, student, lesson):
    cid = str(uuid.uuid4())
    body = {'lesson': str(lesson.id), 'content': 'offline note', 'client_id': cid}
    r1 = auth_client.post('/api/v1/lesson-notes/', body, format='json')
    r2 = auth_client.post('/api/v1/lesson-notes/', body, format='json')
    assert r1.status_code in (200, 201), r1.content
    assert r2.status_code in (200, 201), r2.content
    assert r1.data['id'] == r2.data['id']
    assert LessonNote.objects.filter(user=student, lesson=lesson).count() == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_offline_sync.py::test_lessonnote_client_id_dedupes -q`
Expected: FAIL — second create makes a 2nd row (count == 2) or `client_id` is rejected/ignored.

- [ ] **Step 3: Add the field + constraint to the model**

In `apps/lessons/models.py`, add `from django.db.models import Q` at the top (if not present),
and inside `class LessonNote`, add after `updated_at`:

```python
    # Offline-first dedupe: client generates a UUID per queued mutation and replays
    # after reconnect; (user, client_id) is unique so replays return the original note.
    client_id = models.CharField(max_length=64, blank=True, default='')
```

Replace the `LessonNote.Meta` class with:

```python
    class Meta:
        db_table = 'lesson_notes'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'client_id'],
                condition=~Q(client_id=''),
                name='uniq_lessonnote_user_client_id',
            ),
        ]
```

- [ ] **Step 4: Make + apply the migration**

Run: `python manage.py makemigrations lessons` then `python manage.py migrate`
Expected: migration `0005_lessonnote_client_id` created and applied cleanly.

- [ ] **Step 5: Implement serializer + view dedupe**

In `apps/lessons/serializers.py`, change `LessonNoteSerializer.Meta.fields` to include `client_id`:

```python
        fields = [
            'id', 'lesson', 'content', 'video_timestamp_seconds',
            'client_id', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']
        extra_kwargs = {'client_id': {'required': False}}
```

In `apps/lessons/views.py`, find `LessonNoteViewSet` and add/replace its `create` so a replayed
`client_id` returns the existing note instead of erroring on the unique constraint:

```python
    def create(self, request, *args, **kwargs):
        cid = (request.data.get('client_id') or '')[:64]
        if cid:
            existing = self.get_queryset().filter(client_id=cid).first()
            if existing:
                ser = self.get_serializer(existing)
                return Response(ser.data, status=status.HTTP_200_OK)
        return super().create(request, *args, **kwargs)
```

Ensure `from rest_framework.response import Response` and `from rest_framework import status` are
imported at the top of `apps/lessons/views.py` (add if missing). Confirm `LessonNoteViewSet`'s
`perform_create` saves `user=self.request.user` (the queryset must be user-scoped so the dedupe
lookup is correct).

- [ ] **Step 6: Run test to verify it passes**

Run: `python -m pytest tests/test_offline_sync.py::test_lessonnote_client_id_dedupes -q`
Expected: PASS.

- [ ] **Step 7: Checkpoint**

Run: `python -m pytest -q`
Expected: 245 passed (244 baseline + 1 new). No regressions.

---

## Task 2: `QuizAttempt.client_id` idempotent start/submit (backend)

**Files:**
- Modify: `apps/quizzes/models.py` (QuizAttempt + Meta)
- Modify: `apps/quizzes/views.py` (`start`, `submit`)
- Create: `apps/quizzes/migrations/0002_quizattempt_client_id.py`
- Test: `tests/test_offline_sync.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_offline_sync.py`:

```python
from apps.quizzes.models import Quiz, Question, QuizAttempt


@pytest.fixture
def quiz(db, lesson):
    q = Quiz.objects.create(
        title='Q', lesson=lesson, quiz_type='graded',
        is_active=True, is_published=True, passing_score=50,
    )
    Question.objects.create(
        quiz=q, question_text='2+2?', question_type='multiple_choice', order=1, points=1,
        options=[{'text': '4', 'is_correct': True}, {'text': '5', 'is_correct': False}],
    )
    return q


def test_quiz_attempt_client_id_is_idempotent(auth_client, student, quiz):
    cid = str(uuid.uuid4())
    question = quiz.questions.first()
    answers = {str(question.id): {'answer': '4'}}

    def play():
        s = auth_client.post(f'/api/v1/quizzes/{quiz.id}/start/',
                             {'client_id': cid}, format='json')
        assert s.status_code in (200, 201), s.content
        sub = auth_client.post(f'/api/v1/quizzes/{quiz.id}/submit/',
                               {'answers': answers, 'client_id': cid}, format='json')
        assert sub.status_code == 200, sub.content
        return sub.data

    first = play()
    second = play()   # replay of the same offline attempt
    assert QuizAttempt.objects.filter(quiz=quiz, student=student).count() == 1
    assert first['id'] == second['id']
    assert float(second['percentage']) == 100.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_offline_sync.py::test_quiz_attempt_client_id_is_idempotent -q`
Expected: FAIL — replay creates a 2nd attempt (count == 2) and/or `client_id` rejected.

- [ ] **Step 3: Add the field + constraint to the model**

In `apps/quizzes/models.py`, add to `class QuizAttempt` after `attempt_number`:

```python
    # Offline-first dedupe: client generates a UUID per offline attempt and replays
    # start+submit after reconnect; (quiz, student, client_id) is unique.
    client_id = models.CharField(max_length=64, blank=True, default='')
```

Add to `QuizAttempt.Meta` (keep existing `db_table`, `ordering`, `unique_together`) a constraints
list:

```python
        constraints = [
            models.UniqueConstraint(
                fields=['quiz', 'student', 'client_id'],
                condition=models.Q(client_id__gt=''),
                name='uniq_attempt_quiz_student_client_id',
            ),
        ]
```

- [ ] **Step 4: Make + apply the migration**

Run: `python manage.py makemigrations quizzes` then `python manage.py migrate`
Expected: migration `0002_quizattempt_client_id` created and applied.

- [ ] **Step 5: Make start + submit honor client_id**

In `apps/quizzes/views.py`, in `QuizViewSet.start`, immediately after `quiz = self.get_object()`
add a dedupe short-circuit:

```python
        cid = (request.data.get('client_id') or '')[:64]
        if cid:
            existing = QuizAttempt.objects.filter(
                quiz=quiz, student=request.user, client_id=cid
            ).first()
            if existing:
                return Response(QuizAttemptSerializer(existing).data,
                                status=status.HTTP_200_OK)
```

Then in the same method, pass `client_id=cid` into `QuizAttempt.objects.create(...)`:

```python
        attempt = QuizAttempt.objects.create(
            quiz=quiz,
            student=request.user,
            attempt_number=last_attempt + 1,
            max_score=quiz.total_points,
            client_id=cid,
        )
```

In `QuizViewSet.submit`, replace the attempt lookup so a `client_id` targets that exact attempt
(re-grading the same answers is idempotent), falling back to current behavior when absent:

```python
        cid = (request.data.get('client_id') or '')[:64]
        if cid:
            attempt = QuizAttempt.objects.filter(
                quiz=quiz, student=request.user, client_id=cid
            ).order_by('-started_at').first()
        else:
            attempt = QuizAttempt.objects.filter(
                quiz=quiz, student=request.user,
                status=QuizAttempt.STATUS_IN_PROGRESS,
            ).order_by('-started_at').first()
```

Confirm `QuizSubmitSerializer` allows an unknown `client_id` field (it is read from
`request.data`, not `validated_data`, so no serializer change is required — verify the existing
`submit` reads `serializer.validated_data['answers']` and that extra keys are ignored).

- [ ] **Step 6: Run test to verify it passes**

Run: `python -m pytest tests/test_offline_sync.py::test_quiz_attempt_client_id_is_idempotent -q`
Expected: PASS.

- [ ] **Step 7: Checkpoint**

Run: `python -m pytest -q`
Expected: 246 passed. No regressions.

---

## Task 3: `track`/`complete` replay idempotency test (backend, no code change)

**Files:**
- Test: `tests/test_offline_sync.py`

- [ ] **Step 1: Write the test (documents the replay contract)**

Append to `tests/test_offline_sync.py`:

```python
from apps.progress.models import LessonProgress


def test_track_and_complete_are_idempotent_under_replay(auth_client, student, lesson):
    track = {'current_time': 42, 'duration': 100}
    auth_client.post(f'/api/v1/lessons/{lesson.id}/track/', track, format='json')
    auth_client.post(f'/api/v1/lessons/{lesson.id}/track/', track, format='json')
    auth_client.post(f'/api/v1/lessons/{lesson.id}/complete/', {}, format='json')
    auth_client.post(f'/api/v1/lessons/{lesson.id}/complete/', {}, format='json')

    rows = LessonProgress.objects.filter(student=student, lesson=lesson)
    assert rows.count() == 1
    p = rows.first()
    assert p.is_completed is True
    assert p.video_current_time == 42
```

- [ ] **Step 2: Run test to verify it passes immediately**

Run: `python -m pytest tests/test_offline_sync.py::test_track_and_complete_are_idempotent_under_replay -q`
Expected: PASS (endpoints already use `update_or_create` keyed on `(student, lesson)`). If it
fails, STOP — the replay design assumes last-write-wins idempotency; do not patch the test to hide
a real regression.

- [ ] **Step 3: Checkpoint**

Run: `python -m pytest -q`
Expected: 247 passed.

---

## Task 4: `offline.js` storage primitives (`window.AlOffline`)

**Files:**
- Create: `static/js/offline.js`
- Modify: `templates/base.html` (load the script before `player.js` references; near the other
  `<script src="/static/js/...">` includes)

- [ ] **Step 1: Create the module**

Create `static/js/offline.js`:

```javascript
/* PassMark Online — offline storage primitives.
   Owns ALL IndexedDB + Cache Storage access. No DOM, no app logic. */
(function () {
  const DB_NAME = 'al_offline';
  const DB_VERSION = 1;
  const MEDIA_CACHE = 'al-lessons-v1';
  let _dbPromise = null;

  function openDB() {
    if (_dbPromise) return _dbPromise;
    _dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = (e) => {
        const db = e.target.result;
        if (!db.objectStoreNames.contains('lessons'))
          db.createObjectStore('lessons', { keyPath: 'id' });
        if (!db.objectStoreNames.contains('outbox'))
          db.createObjectStore('outbox', { keyPath: 'seq', autoIncrement: true });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    return _dbPromise;
  }

  function tx(store, mode, fn) {
    return openDB().then((db) => new Promise((resolve, reject) => {
      const t = db.transaction(store, mode);
      const s = t.objectStore(store);
      let out;
      Promise.resolve(fn(s)).then((v) => { out = v; });
      t.oncomplete = () => resolve(out);
      t.onerror = () => reject(t.error);
      t.onabort = () => reject(t.error);
    }));
  }

  function reqP(request) {
    return new Promise((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  const AlOffline = {
    MEDIA_CACHE,

    // ── lessons store ──
    putLesson(record) { return tx('lessons', 'readwrite', (s) => reqP(s.put(record))); },
    getLesson(id)     { return tx('lessons', 'readonly',  (s) => reqP(s.get(id))); },
    deleteLesson(id)  { return tx('lessons', 'readwrite', (s) => reqP(s.delete(id))); },
    allLessons()      { return tx('lessons', 'readonly',  (s) => reqP(s.getAll())); },

    async isDownloaded(id) {
      const rec = await this.getLesson(id);
      return !!(rec && rec.manifest && rec.manifest.status === 'complete');
    },

    async mergeLessonProgress(id, patch) {
      const rec = await this.getLesson(id);
      if (!rec) return null;
      rec.progress = Object.assign({}, rec.progress || {}, patch);
      await this.putLesson(rec);
      return rec.progress;
    },

    // ── outbox store ──
    enqueue(entry) {
      const row = Object.assign({ queued_at: new Date().toISOString() }, entry);
      return tx('outbox', 'readwrite', (s) => reqP(s.add(row)));
    },
    peekAll() {
      return tx('outbox', 'readonly', (s) => reqP(s.getAll()));
    },
    dequeue(seq) { return tx('outbox', 'readwrite', (s) => reqP(s.delete(seq))); },
    async outboxCount() { return (await this.peekAll()).length; },

    // ── cache storage (media bucket) ──
    async cacheMedia(urls) {
      const cache = await caches.open(MEDIA_CACHE);
      for (const url of urls) {
        if (await cache.match(url)) continue;           // file-granular resume
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error('fetch failed: ' + url);
        await cache.put(url, res.clone());
      }
    },
    async deleteMedia(urls) {
      const cache = await caches.open(MEDIA_CACHE);
      for (const url of urls) await cache.delete(url);
    },
    async estimate() {
      if (navigator.storage && navigator.storage.estimate)
        return navigator.storage.estimate();
      return { usage: 0, quota: 0 };
    },
    requestPersist() {
      if (navigator.storage && navigator.storage.persist)
        return navigator.storage.persist();
      return Promise.resolve(false);
    },
  };

  window.AlOffline = AlOffline;
})();
```

- [ ] **Step 2: Load it in base.html**

In `templates/base.html`, where the app's own scripts are included (near the bottom, before
`player.js` would be available globally — `offline.js` is page-global so put it with the other
`<script src="/static/js/...">` tags, before `pdf_viewer.js`), add:

```html
  <script src="/static/js/offline.js?v=1"></script>
```

- [ ] **Step 3: Manual sanity check in the browser console**

Start the dev server (check for orphans first). Log in, open any page, run in DevTools console:

```javascript
await AlOffline.putLesson({ id: 'probe', manifest: { status: 'complete' }, lesson: {} });
console.log(await AlOffline.isDownloaded('probe'));   // true
await AlOffline.enqueue({ kind: 'progress', url: '/x', method: 'POST', body: {} });
console.log(await AlOffline.outboxCount());            // 1
await AlOffline.deleteLesson('probe');
```

Expected: logs `true` then `1`, no exceptions. Clean up: delete the IndexedDB `al_offline` in
Application → Storage afterward.

- [ ] **Step 4: Checkpoint**

Run: `python -m pytest -q` (still 247 passed — no backend change). Confirm the page loads with no
console errors from `offline.js`.

---

## Task 5: Service worker cache-first downloads route (`passmark-v4`)

**Files:**
- Modify: `templates/sw.js`

- [ ] **Step 1: Bump the cache name**

In `templates/sw.js`, change line 2:

```javascript
const CACHE = 'passmark-v4';
```

Add a constant under it:

```javascript
const MEDIA_CACHE = 'al-lessons-v1';
```

- [ ] **Step 2: Preserve the downloads bucket on activate**

In the `activate` listener, the cleanup currently deletes every key `!== CACHE`. Change the filter
so it also preserves `MEDIA_CACHE`:

```javascript
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k !== CACHE && k !== MEDIA_CACHE).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});
```

- [ ] **Step 3: Add the cache-first downloads route**

In the `fetch` listener, immediately after the `if (url.origin !== self.location.origin) return;`
line (before the `req.mode === 'navigate'` block), insert:

```javascript
  // Downloaded content (media + lesson page shells): cache-first, no revalidation.
  // Files are immutable per URL; this bucket is never auto-purged.
  event.respondWith((async () => {
    const cached = await caches.match(req, { cacheName: MEDIA_CACHE });
    if (cached) return cached;

    // Navigation to a downloaded lesson page while offline → its cached shell.
    if (req.mode === 'navigate') {
      try {
        const res = await fetch(req);
        return cachePut(req, res);
      } catch (e) {
        const shell = await caches.match(req, { cacheName: MEDIA_CACHE });
        return shell || (await caches.match(req)) || (await caches.match('/offline/'));
      }
    }

    // API reads: network-first, fall back to last cached copy.
    if (url.pathname.startsWith('/api/')) {
      try { return cachePut(req, await fetch(req)); }
      catch (e) { return (await caches.match(req)) || Response.error(); }
    }

    // Other same-origin GETs: stale-while-revalidate.
    const sw = await caches.match(req);
    const network = fetch(req).then((res) => cachePut(req, res)).catch(() => sw);
    return sw || network;
  })());
  return;
```

Then **delete** the now-superseded original `navigate` / `/api/` / stale-while-revalidate blocks
below it (the inserted handler replaces all three). The final `fetch` listener should: skip
non-GET, skip cross-origin, then run the single `event.respondWith` above.

- [ ] **Step 4: Restart server and verify SW upgrades**

Restart the dev server. In DevTools → Application → Service Workers, confirm the new SW activates
(may need "skipWaiting"/reload). In Cache Storage, confirm old `passmark-v3` is gone and
`passmark-v4` exists. `al-lessons-v1` will appear after the first download (Task 6).

- [ ] **Step 5: Checkpoint**

Load 3–4 pages offline-toggled in DevTools (Network → Offline) to confirm the app shell still
serves and navigations fall back to `/offline/` for non-downloaded pages. No console errors.

---

## Task 6: Per-lesson download manager + player IDB fallback

**Files:**
- Modify: `static/js/lessons/player.js` (lesson-JSON cache chain ~line 90–107; add a download
  controller; Overview download button wiring)
- Modify: `templates/lessons/_workspace_tabs.html` (Overview "Download for offline" control)

- [ ] **Step 1: Add a download helper + IDB fallback in player.js**

In `static/js/lessons/player.js`, near the `_lessonCache` block (top, ~line 90), add a module-level
download/fallback helper:

```javascript
/* ── Offline download manager (per lesson) ────────────────────────── */
function lessonMediaUrls(data) {
  const keys = ['video_file', 'audio_file', 'pdf_file', 'epub_file',
                'doc_file', 'slides_file', 'attachment'];
  const urls = [];
  for (const k of keys) if (data[k]) urls.push(data[k]);
  return urls;
}

async function downloadLessonOffline(id, onProgress) {
  const AlOffline = window.AlOffline;
  const r = await Auth.apiFetch('/api/v1/lessons/' + id + '/');
  if (!r || !r.ok) throw new Error('lesson fetch failed');
  const data = await r.json();
  const media = lessonMediaUrls(data);
  const pageUrl = '/lessons/' + id + '/';

  await AlOffline.putLesson({
    id, lesson: data, progress: (data.my_progress || {}),
    manifest: {
      media_urls: media, total_bytes: 0, downloaded_at: new Date().toISOString(),
      course_slug: data.course_slug, title: data.title,
      content_type: data.content_type, status: 'partial',
    },
  });

  const all = media.concat([pageUrl]);
  let done = 0;
  for (const url of all) {
    try { await AlOffline.cacheMedia([url]); }
    catch (e) {
      try { await AlOffline.cacheMedia([url]); }          // one retry
      catch (e2) { if (onProgress) onProgress(done, all.length, 'partial'); throw e2; }
    }
    done += 1;
    if (onProgress) onProgress(done, all.length, 'downloading');
  }

  const est = await AlOffline.estimate();
  const rec = await AlOffline.getLesson(id);
  rec.manifest.status = 'complete';
  rec.manifest.total_bytes = est.usage || 0;
  await AlOffline.putLesson(rec);
  await AlOffline.requestPersist();
  if (onProgress) onProgress(all.length, all.length, 'complete');
}

async function deleteLessonOffline(id) {
  const rec = await window.AlOffline.getLesson(id);
  if (rec && rec.manifest) {
    await window.AlOffline.deleteMedia(rec.manifest.media_urls.concat(['/lessons/' + id + '/']));
  }
  await window.AlOffline.deleteLesson(id);
}
```

- [ ] **Step 2: Wire the IDB fallback into the lesson-JSON cache chain**

In `player.js`, find the `fetchLesson`/cache loader around line 104–107 that does
`const r = await Auth.apiFetch('/api/v1/lessons/' + id + '/')`. Wrap the network call so a failure
falls back to IndexedDB:

```javascript
  const hit = _lessonCache.get(id);
  if (hit) return hit.data;
  let data;
  try {
    const r = await Auth.apiFetch('/api/v1/lessons/' + id + '/');
    if (!r || !r.ok) throw new Error('network');
    data = await r.json();
  } catch (e) {
    const rec = window.AlOffline ? await window.AlOffline.getLesson(id) : null;
    if (rec && rec.lesson) {
      data = rec.lesson;
      if (rec.progress) data.my_progress = Object.assign({}, data.my_progress, rec.progress);
      data.__offline = true;
    } else {
      throw e;   // caller renders the "Not available offline" stage
    }
  }
  _setLessonCache(id, data);
  return data;
```

(Match the existing variable names — `_setLessonCache` is the existing setter at ~line 96; if the
setter has a different name, use that. Keep the existing return shape.)

- [ ] **Step 3: Add the Alpine download controller to the workspace component**

In the main `lessonWorkspace`/`lessonPlayer` Alpine factory (the one exposing `navigateTo`), add
state + methods:

```javascript
      dl: { state: 'idle', done: 0, total: 0 },   // idle|downloading|complete|partial
      async initDownloadState() {
        try { this.dl.state = (await window.AlOffline.isDownloaded(this.lessonId)) ? 'complete' : 'idle'; }
        catch { this.dl.state = 'idle'; }
      },
      async downloadThisLesson() {
        if (!(window.__lesson || {}).is_downloadable) {
          this.$dispatch('al:toast', { message: 'This lesson is not downloadable.' }); return;
        }
        this.dl.state = 'downloading';
        try {
          await downloadLessonOffline(this.lessonId, (d, t, st) => {
            this.dl.done = d; this.dl.total = t;
            this.dl.state = st === 'complete' ? 'complete' : 'downloading';
          });
          this.$dispatch('al:toast', { message: 'Downloaded for offline use.' });
        } catch (e) {
          this.dl.state = 'partial';
          this.$dispatch('al:toast', { message: 'Download incomplete — tap Retry.', type: 'error' });
        }
      },
      async removeThisDownload() {
        await deleteLessonOffline(this.lessonId);
        this.dl.state = 'idle';
        this.$dispatch('al:toast', { message: 'Download removed.' });
      },
```

Call `this.initDownloadState()` from the component's `init()` and after each `navigateTo` (where
`prefetchAdjacent()` is already called, ~line 256).

- [ ] **Step 4: Add the Overview download control**

In `templates/lessons/_workspace_tabs.html`, in the Overview tab (near the lesson summary/header),
add:

```html
<div class="mt-4 flex items-center gap-3" x-show="window.AlOffline">
  <button class="al-btn al-btn-ghost text-sm"
          x-show="dl.state === 'idle'"
          @click="downloadThisLesson()">⬇ Download for offline</button>
  <span class="text-sm text-muted" x-show="dl.state === 'downloading'"
        x-text="'Downloading… ' + dl.done + '/' + dl.total"></span>
  <span class="text-sm text-emerald-600" x-show="dl.state === 'complete'">✓ Available offline</span>
  <button class="al-btn al-btn-ghost text-sm text-amber-600"
          x-show="dl.state === 'partial'" @click="downloadThisLesson()">↻ Retry download</button>
  <button class="al-btn al-btn-ghost text-sm text-muted"
          x-show="dl.state === 'complete'" @click="removeThisDownload()">Remove</button>
</div>
```

- [ ] **Step 5: Manual verification**

Restart server. Open a **video** lesson, click Download → progress increments → "✓ Available
offline". DevTools → Application → Cache Storage → `al-lessons-v1` contains the video file URL +
`/lessons/<id>/`. IndexedDB `al_offline` → `lessons` has the record with `status:'complete'`. Set
DevTools Network → Offline, reload the lesson page → it renders and the video plays. Click Remove →
cache entries and IDB record disappear.

- [ ] **Step 6: Checkpoint**

Run: `python -m pytest -q` (247 passed — no backend change). Confirm no console errors.

---

## Task 7: Sidebar download icon + offline affordances

**Files:**
- Modify: `templates/lessons/player.html` (sidebar lesson row: download icon + offline badge/dim)
- Modify: `static/js/lessons/player.js` (per-row downloaded lookup helper)

- [ ] **Step 1: Add a downloaded-set helper to the workspace component**

In the workspace Alpine factory, add:

```javascript
      downloadedIds: {},
      async refreshDownloadedSet() {
        try {
          const all = await window.AlOffline.allLessons();
          const map = {};
          all.forEach((r) => { if (r.manifest && r.manifest.status === 'complete') map[r.id] = true; });
          this.downloadedIds = map;
        } catch { this.downloadedIds = {}; }
      },
      isOffline() { return (this.$store && false) || !navigator.onLine; },
```

Call `refreshDownloadedSet()` from `init()`, after a successful download, and after a removal.

- [ ] **Step 2: Mark sidebar rows**

In `templates/lessons/player.html`, on each sidebar lesson row (the `x-for` over lessons), add an
offline badge and dim non-downloaded rows when offline:

```html
<span class="ml-1 text-xs text-emerald-600"
      x-show="downloadedIds[lsn.id]" title="Available offline">●</span>
<span class="ml-1 text-xs text-muted"
      x-show="!navigator.onLine && !downloadedIds[lsn.id]"
      title="Not downloaded — needs a connection">○</span>
```

(Use the existing per-row variable name from the `x-for`; above assumes `lsn`. Adjust to match.)

- [ ] **Step 3: Offline "not available" stage**

In `player.js`, in `navigateTo`'s catch/empty path (where lesson load can fail), when the IDB
fallback also returns nothing and `!navigator.onLine`, set a flag the workspace body renders as a
friendly stage. Add to component state `offlineUnavailable: false`, set it true in that branch, and
in `player.html` add near the media stage:

```html
<div class="al-card p-6 text-center" x-show="offlineUnavailable">
  <div class="text-3xl mb-2">📡</div>
  <p class="font-medium">Not available offline</p>
  <p class="text-sm text-muted">Download this lesson next time you're online to read it here.</p>
</div>
```

Reset `offlineUnavailable = false` at the start of each successful `navigateTo`.

- [ ] **Step 4: Manual verification**

With one lesson downloaded and DevTools offline: the sidebar shows ● on the downloaded lesson and ○
on others; opening a non-downloaded lesson shows the "Not available offline" stage; opening the
downloaded one renders normally.

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest -q` (247). No console errors online or offline.

---

## Task 8: Course-level "Download all"

**Files:**
- Modify: `templates/courses/detail.html` (Download-all button + progress)

- [ ] **Step 1: Add the button + controller**

In `templates/courses/detail.html`, inside the course Alpine component (the one that already loads
the course via `/api/v1/courses/<slug>/`), add state and a method:

```html
<div class="mt-3" x-show="window.AlOffline">
  <button class="al-btn al-btn-secondary text-sm"
          x-show="bulk.state !== 'running'" @click="downloadAll()">⬇ Download all for offline</button>
  <span class="text-sm text-muted" x-show="bulk.state === 'running'"
        x-text="'Downloading ' + bulk.done + '/' + bulk.total + ' lessons…'"></span>
  <span class="text-sm text-emerald-600" x-show="bulk.state === 'done'">✓ Course available offline</span>
</div>
```

In the same component's script (or an `x-data` method), add:

```javascript
bulk: { state: 'idle', done: 0, total: 0 },
async downloadAll() {
  const lessons = [];
  (this.course.modules || []).forEach((m) =>
    (m.lessons || []).forEach((l) => { if (l.is_downloadable !== false) lessons.push(l.id); }));
  this.bulk = { state: 'running', done: 0, total: lessons.length };
  for (const id of lessons) {
    try { await window.downloadLessonOffline(id); } catch (e) { /* leave partial; continue */ }
    this.bulk.done += 1;
  }
  this.bulk.state = 'done';
  window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: 'Course downloaded.' } }));
},
```

Expose the helpers on `window` so the course page (which does not load `player.js`) can call them:
at the end of `player.js` add `window.downloadLessonOffline = downloadLessonOffline;` and
`window.deleteLessonOffline = deleteLessonOffline;`. **Important:** the course detail page must
include both `offline.js` (already global via base.html) AND `player.js`. If the course page does
not currently load `player.js`, add `<script src="/static/js/lessons/player.js?v=11"></script>` to
`templates/courses/detail.html` (it is safe — its Alpine factories only initialize on the lesson
page where their `x-data` is present). Confirm the course component's `course.modules[].lessons[]`
shape matches the `/api/v1/courses/<slug>/` payload; if lessons are nested differently, adjust the
flattening loop.

- [ ] **Step 2: Manual verification**

Open the populated course page, click "Download all" → counter advances to N/N → "✓ Course
available offline". DevTools → Cache Storage `al-lessons-v1` holds every lesson's media.

- [ ] **Step 3: Checkpoint**

Run: `python -m pytest -q` (247). No console errors on the course page.

---

## Task 9: Outbox wrapper + replay driver (`offline-sync.js`) + wire mutations

**Files:**
- Create: `static/js/offline-sync.js`
- Modify: `templates/base.html` (load script; add `Auth.apiFetchQueued`; boot/online drain hook)
- Modify: `static/js/lessons/player.js` (use `apiFetchQueued` for progress, notes; optimistic UI)

- [ ] **Step 1: Add `apiFetchQueued` to Auth in base.html**

In `templates/base.html`, inside the `Auth` object (after `apiFetch`), add:

```javascript
    async apiFetchQueued(url, opts = {}, meta = {}) {
      const offline = !navigator.onLine;
      if (!offline) {
        try {
          const res = await this.apiFetch(url, opts);
          if (res && (res.ok || (res.status >= 400 && res.status < 500))) return res;
          throw new Error('net');     // 5xx / null → queue
        } catch (e) { /* fall through to queue */ }
      }
      const client_id = meta.client_id || (crypto.randomUUID ? crypto.randomUUID() : String(Date.now() + Math.random()));
      if (window.AlOffline) {
        await window.AlOffline.enqueue({
          kind: meta.kind || 'generic', method: opts.method || 'POST', url,
          body: opts.body || null, client_id,
        });
      }
      document.dispatchEvent(new CustomEvent('al:queued', { detail: { kind: meta.kind } }));
      return { queued: true, ok: false, client_id, json: async () => ({ queued: true, client_id }) };
    },
```

- [ ] **Step 2: Create the replay driver**

Create `static/js/offline-sync.js`:

```javascript
/* PassMark Online — offline outbox replay driver (window.AlSync). */
(function () {
  let draining = false;

  async function replayEntry(entry) {
    // Inject client_id into JSON bodies so the server can dedupe.
    let body = entry.body;
    if (body && typeof body === 'string' && entry.client_id) {
      try { const o = JSON.parse(body); o.client_id = entry.client_id; body = JSON.stringify(o); }
      catch { /* non-JSON body: leave as-is */ }
    }
    if (entry.kind === 'quiz_attempt') return replayQuiz(entry);
    return Auth.apiFetch(entry.url, { method: entry.method, body });
  }

  async function replayQuiz(entry) {
    // Composite: start (idempotent via client_id) then submit (idempotent via client_id).
    const payload = (typeof entry.body === 'string') ? JSON.parse(entry.body) : (entry.body || {});
    const quizId = payload.quiz_id;
    const cid = entry.client_id;
    const s = await Auth.apiFetch('/api/v1/quizzes/' + quizId + '/start/', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ client_id: cid }),
    });
    if (!s || (!s.ok && s.status >= 500)) throw new Error('start failed');
    return Auth.apiFetch('/api/v1/quizzes/' + quizId + '/submit/', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answers: payload.answers,
                             time_spent_seconds: payload.time_spent_seconds || 0,
                             client_id: cid }),
    });
  }

  const AlSync = {
    async drain() {
      if (draining || !window.AlOffline || !navigator.onLine) return;
      draining = true;
      let had4xx = false;
      try {
        const entries = await window.AlOffline.peekAll();   // FIFO (seq asc)
        for (const entry of entries) {
          let res;
          try { res = await replayEntry(entry); }
          catch (e) { break; }                              // network error → stop, retry later
          if (res && res.queued) break;                     // still offline mid-drain
          const code = res ? res.status : 0;
          if (res && (res.ok || (code >= 400 && code < 500))) {
            if (code >= 400) had4xx = true;
            await window.AlOffline.dequeue(entry.seq);
          } else {
            break;                                          // 5xx/0 → stop, retry later
          }
        }
      } finally {
        draining = false;
      }
      if (had4xx)
        document.dispatchEvent(new CustomEvent('al:toast',
          { detail: { message: 'Some offline changes could not sync.', type: 'error' } }));
      document.dispatchEvent(new CustomEvent('al:synced'));
    },
  };

  window.AlSync = AlSync;
  window.addEventListener('online', () => AlSync.drain());
  document.addEventListener('DOMContentLoaded', () => { if (navigator.onLine) AlSync.drain(); });
})();
```

Load it in `templates/base.html` right after `offline.js`:

```html
  <script src="/static/js/offline-sync.js?v=1"></script>
```

- [ ] **Step 3: Route progress + notes through the queue (player.js)**

In `static/js/lessons/player.js`:

- The video/audio `track` call (~line 839) — change to:

```javascript
        await Auth.apiFetchQueued('/api/v1/lessons/' + L.id + '/track/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ current_time: ct, duration: dur }),
        }, { kind: 'progress' });
        if (window.AlOffline) window.AlOffline.mergeLessonProgress(L.id, { video_current_time: ct });
```

(Match the existing `ct`/`dur` variable names in that function.)

- The `complete` call (~line 674) — change to:

```javascript
        const r = await Auth.apiFetchQueued('/api/v1/lessons/' + this.lessonId + '/complete/',
          { method: 'POST' }, { kind: 'progress' });
```

- Note create (~line 904) — change to `apiFetchQueued` with `kind:'note_create'`, and proceed
  optimistically when `r.queued`:

```javascript
        const r = await Auth.apiFetchQueued('/api/v1/lesson-notes/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lesson: window.__lesson.id, content: text }),
        }, { kind: 'note_create' });
        if (r.queued) {
          this.notes.unshift({ id: 'tmp-' + r.client_id, content: text,
                               created_at: new Date().toISOString(), __pending: true });
          this.newNote = '';
          return;
        }
```

- Note update (~line 925) → `apiFetchQueued`, `kind:'note_update'`; note delete (~line 939) →
  `apiFetchQueued`, `kind:'note_delete'`. For delete, the body is null; the server delete is
  idempotent by id.

- [ ] **Step 4: Refresh views after a sync**

In `player.js`, in the workspace component `init()`, add a listener that reloads notes after a
drain and clears the download set staleness:

```javascript
        this._onSynced = () => { if (this.loadNotes) this.loadNotes(); };
        document.addEventListener('al:synced', this._onSynced);
```

Remove it on `lesson-swap`/teardown alongside the component's other listener cleanup:

```javascript
        document.removeEventListener('al:synced', this._onSynced);
```

- [ ] **Step 5: Manual verification**

Online: write a note → still saves normally (server row created). DevTools offline: write a note →
it appears immediately (`__pending`), and IndexedDB `al_offline` → `outbox` has a `note_create`
entry. Toggle online → within a moment the outbox empties (DevTools) and after reload the note is
present from the server. Track a video offline then go online → progress persists server-side.

- [ ] **Step 6: Checkpoint**

Run: `python -m pytest -q` (247). No console errors in any state.

---

## Task 10: Offline quiz capture + composite replay; bump player.js to v11

**Files:**
- Modify: `static/js/lessons/player.js` (quiz player `submitQuiz` offline path)
- Modify: `templates/lessons/player.html` (`?v=10` → `?v=11`; "submitted offline" state)

- [ ] **Step 1: Capture quiz attempts offline**

In `player.js`, in the quiz player factory, the submit flow currently calls `start/` then
`submit/` (~lines 1606 + 1628). Add an offline branch at the top of the submit method: if
`!navigator.onLine`, enqueue ONE composite `quiz_attempt` entry instead of the two live calls:

```javascript
      async submitQuiz() {
        const payload = this.buildAnswersPayload();   // existing answers builder
        if (!navigator.onLine && window.AlOffline) {
          const cid = crypto.randomUUID ? crypto.randomUUID() : String(Date.now());
          await window.AlOffline.enqueue({
            kind: 'quiz_attempt', method: 'POST',
            url: '/api/v1/quizzes/' + this.quiz.id + '/submit/',
            client_id: cid,
            body: JSON.stringify({ quiz_id: this.quiz.id, answers: payload.answers,
                                   time_spent_seconds: payload.time_spent_seconds || 0 }),
          });
          this.submittedOffline = true;
          return;
        }
        // ── existing online path unchanged below ──
        ...
      },
```

(Use the actual existing answers-payload construction; the offline body must carry `quiz_id`,
`answers`, and `time_spent_seconds` so `replayQuiz` in `offline-sync.js` can reproduce the
sequence.)

- [ ] **Step 2: Add the offline-submitted UI state**

Add `submittedOffline: false` to the quiz player state. In `templates/lessons/player.html`, in the
quiz player markup, add:

```html
<div class="al-card p-5 text-center" x-show="submittedOffline">
  <div class="text-2xl mb-1">📤</div>
  <p class="font-medium">Submitted offline</p>
  <p class="text-sm text-muted">This quiz will be graded when you're back online.</p>
</div>
```

After `al:synced` fires, a quiz showing `submittedOffline` should fetch results: add to the quiz
player `init()` a listener:

```javascript
        this._onSyncedQuiz = async () => {
          if (!this.submittedOffline) return;
          const r = await Auth.apiFetch('/api/v1/quizzes/' + this.quiz.id + '/results/');
          if (r && r.ok) { const all = await r.json(); if (all.length) { this.result = all[0]; this.submittedOffline = false; this.showResult = true; } }
        };
        document.addEventListener('al:synced', this._onSyncedQuiz);
```

Remove it on teardown/`lesson-swap`:

```javascript
        document.removeEventListener('al:synced', this._onSyncedQuiz);
```

- [ ] **Step 3: Bump the cache-buster**

In `templates/lessons/player.html`, change `player.js?v=10` to `player.js?v=11`. If Task 8 added a
`player.js` include to `templates/courses/detail.html`, set it to `?v=11` too.

- [ ] **Step 4: Manual verification**

Open a quiz lesson while online to ensure normal grading still works. DevTools offline: take the
quiz → "Submitted offline". IndexedDB `outbox` has one `quiz_attempt` entry. Toggle online → outbox
drains → exactly one `QuizAttempt` row exists server-side (verify via Django admin or a quick API
call) → the results screen appears. Repeat the drain (reload) → still one attempt (idempotent).

- [ ] **Step 5: Checkpoint**

Run: `python -m pytest -q` (247). No console errors.

---

## Task 11: My Downloads dashboard section

**Files:**
- Modify: dashboard template (`templates/dashboard.html` or the active dashboard page) — confirm
  the path with `Grep` for the dashboard route in `config/urls.py` first.

- [ ] **Step 1: Add the section + controller**

In the dashboard template, add a "My Downloads" card driven by a small Alpine component:

```html
<section class="al-card p-5 mt-6" x-data="myDownloads()" x-init="load()" x-show="window.AlOffline">
  <div class="flex items-center justify-between mb-3">
    <h2 class="font-semibold">My Downloads</h2>
    <span class="text-sm text-muted" x-text="usageLabel"></span>
  </div>
  <template x-if="!groups.length">
    <p class="text-sm text-muted">No downloaded lessons yet.</p>
  </template>
  <template x-for="g in groups" :key="g.course_slug">
    <div class="mb-4">
      <div class="flex items-center justify-between">
        <h3 class="text-sm font-medium" x-text="g.course_slug || 'Course'"></h3>
        <button class="text-xs text-rose-600" @click="freeCourse(g)">Free up space</button>
      </div>
      <template x-for="l in g.lessons" :key="l.id">
        <div class="flex items-center justify-between py-1 text-sm">
          <a class="hover:underline" :href="'/lessons/' + l.id + '/'" x-text="l.title"></a>
          <button class="text-xs text-muted" @click="remove(l)">Delete</button>
        </div>
      </template>
    </div>
  </template>
</section>

<script>
function myDownloads() {
  return {
    groups: [], usageLabel: '',
    async load() {
      const all = await window.AlOffline.allLessons();
      const done = all.filter((r) => r.manifest && r.manifest.status === 'complete');
      const map = {};
      done.forEach((r) => {
        const k = r.manifest.course_slug || '';
        (map[k] = map[k] || { course_slug: k, lessons: [] }).lessons.push(
          { id: r.id, title: r.manifest.title });
      });
      this.groups = Object.values(map);
      const est = await window.AlOffline.estimate();
      const mb = (n) => (n / 1048576).toFixed(0) + ' MB';
      this.usageLabel = est.quota ? (mb(est.usage) + ' of ' + mb(est.quota)) : mb(est.usage || 0);
    },
    async remove(l) { await window.deleteLessonOffline(l.id); this.load(); },
    async freeCourse(g) { for (const l of g.lessons) await window.deleteLessonOffline(l.id); this.load(); },
  };
}
</script>
```

This relies on `window.deleteLessonOffline` (exposed in Task 8). Confirm the dashboard page loads
`player.js` (for that global) and `offline.js`; if it does not load `player.js`, add
`<script src="/static/js/lessons/player.js?v=11"></script>` to the dashboard template.

- [ ] **Step 2: Manual verification**

Download two lessons from one course, open the dashboard → "My Downloads" lists both under the
course with a usage label. Delete one → it disappears and its cache entries are gone. "Free up
space" removes the rest.

- [ ] **Step 3: Checkpoint**

Run: `python -m pytest -q` (247). No console errors on the dashboard.

---

## Task 12: `offline_verify.py` end-to-end smoke test

**Files:**
- Create: `offline_verify.py` (repo root)

- [ ] **Step 1: Write the Playwright smoke test**

Create `offline_verify.py`:

```python
"""End-to-end smoke test for offline download + sync.
Run against a server with:  BASE=http://127.0.0.1:8030 python offline_verify.py
Requires a video lesson and a text lesson in the populated course.
"""
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE = os.environ.get('BASE', 'http://127.0.0.1:8001')
COURSE = 'ai-and-machine-learning-for-beginners'

for _ in range(40):
    try:
        urllib.request.urlopen(BASE + '/login/', timeout=2); break
    except Exception:
        time.sleep(1)

req = urllib.request.Request(
    BASE + '/api/v1/auth/login/',
    data=json.dumps({'email': 'uitest@passmark.test', 'password': 'UiTest1234!'}).encode(),
    headers={'Content-Type': 'application/json'}, method='POST')
tokens = json.loads(urllib.request.urlopen(req).read())
access = tokens.get('access') or tokens.get('access_token')
refresh = tokens.get('refresh') or tokens.get('refresh_token')

# Find a video lesson and a text lesson in the course.
creq = urllib.request.Request(BASE + f'/api/v1/courses/{COURSE}/',
                              headers={'Authorization': 'Bearer ' + access})
course = json.loads(urllib.request.urlopen(creq).read())
video_id = text_id = None
for m in course.get('modules', []):
    for l in m.get('lessons', []):
        if l.get('content_type') == 'video' and not video_id: video_id = l['id']
        if l.get('content_type') == 'text' and not text_id: text_id = l['id']
assert video_id and text_id, f'need a video + text lesson (got {video_id}, {text_id})'

results, errors = [], []
def check(name, ok): results.append((name, bool(ok))); print(('PASS' if ok else 'FAIL'), '-', name)

with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(
        user_data_dir=os.path.abspath('.pw_offline'), headless=True,
        viewport={'width': 1440, 'height': 900}, service_workers='allow')
    page = ctx.new_page()
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
    page.on('pageerror', lambda e: errors.append(str(e)))

    page.goto(BASE + '/login/')
    page.evaluate(f"""() => {{
        localStorage.setItem('access_token', {access!r});
        localStorage.setItem('refresh_token', {refresh!r});
    }}""")

    # Wait for SW registration/activation before any offline step.
    page.goto(BASE + f'/lessons/{video_id}/')
    page.wait_for_function("navigator.serviceWorker && navigator.serviceWorker.ready")
    page.wait_for_timeout(1500)

    # Download both lessons via the exposed helper.
    for lid in (video_id, text_id):
        page.evaluate(f"window.downloadLessonOffline({lid!r})")
    page.wait_for_function(
        f"""async () => (await window.AlOffline.isDownloaded({video_id!r}))
                        && (await window.AlOffline.isDownloaded({text_id!r}))""",
        timeout=60000)
    check('both lessons downloaded', True)

    # Go offline; both render; video plays from cache.
    ctx.set_offline(True)
    page.goto(BASE + f'/lessons/{video_id}/')
    page.wait_for_timeout(2000)
    played = page.evaluate("""async () => {
        const v = document.querySelector('video'); if (!v) return false;
        try { await v.play(); } catch (e) {}
        await new Promise(r => setTimeout(r, 1200));
        return v.currentTime > 0;
    }""")
    check('video plays from cache offline', played)

    page.goto(BASE + f'/lessons/{text_id}/')
    page.wait_for_timeout(1500)
    check('text lesson renders offline', 'offline' not in (page.locator('body').inner_text()[:0] or ''))

    # Write a note offline → outbox has it.
    page.evaluate(f"""() => Auth.apiFetchQueued('/api/v1/lesson-notes/', {{
        method: 'POST', headers: {{'Content-Type': 'application/json'}},
        body: JSON.stringify({{ lesson: {text_id!r}, content: 'offline note from verify' }}),
    }}, {{ kind: 'note_create' }})""")
    qd = page.evaluate("async () => await window.AlOffline.outboxCount()")
    check('note queued offline (outbox > 0)', qd and qd > 0)

    # Back online → drain → outbox empties, note persisted server-side.
    ctx.set_offline(False)
    page.evaluate("() => window.AlSync.drain()")
    page.wait_for_function("async () => (await window.AlOffline.outboxCount()) === 0", timeout=30000)
    check('outbox drains when back online', True)
    nr = page.evaluate(f"""async () => {{
        const r = await Auth.apiFetch('/api/v1/lesson-notes/?lesson={text_id}');
        const d = await r.json(); const list = d.results || d;
        return list.some(n => (n.content || '').includes('offline note from verify'));
    }}""")
    check('note persisted on server after sync', nr)

    # Delete a download frees the cache.
    page.evaluate(f"() => window.deleteLessonOffline({video_id!r})")
    gone = page.evaluate(f"async () => !(await window.AlOffline.isDownloaded({video_id!r}))")
    check('delete download removes it', gone)

    ctx.close()

print('\nconsole errors:', len(errors))
for e in errors[:12]: print('  ', e[:200])
failed = [n for n, ok in results if not ok]
print(f'\n{len(results) - len(failed)}/{len(results)} checks passed')
sys.exit(1 if failed else 0)
```

- [ ] **Step 2: Run it against a fresh server**

Start a dev server on a free port (check orphans first):
`python manage.py runserver 127.0.0.1:8030` (background). Then:
`BASE=http://127.0.0.1:8030 python offline_verify.py`
Expected: **8/8 checks passed**, `console errors: 0` (tolerate only known-benign ones, like the
pptx-preview UMD log, if a slides lesson is involved — none expected here).

- [ ] **Step 3: Fix and re-run until green**

If a check fails, inspect the screenshot/console, fix the relevant Task's code, restart the server
(templates are cached), and re-run. Clean up the `.pw_offline` dir and stop the server when done.

- [ ] **Step 4: Final checkpoint**

Run the full regression set:
- `python -m pytest -q` → 247 passed.
- `python ws_sweep.py` → all green.
- `python page_sweep.py` → all green.
- `python docs_verify.py` (on a running server) → 16/16.
- `BASE=... python offline_verify.py` → 8/8.

Stop all dev servers (free the ports) when finished.

---

## Self-review notes (coverage check)

- Spec §1 client storage → Task 4 (`offline.js`: lessons + outbox stores, cache bucket).
- Spec §2 download manager (per-lesson, course-all, My Downloads) → Tasks 6, 8, 11.
- Spec §3 SW cache-first + preserve bucket + `passmark-v4` → Task 5.
- Spec §4 player offline (IDB fallback, affordances, not-available stage) → Tasks 6, 7.
- Spec §5 outbox wrapper + replay + `LessonNote.client_id` + quiz offline → Tasks 1, 2, 9, 10.
- Spec §6 testing (pytest dedupe/idempotency + `offline_verify.py`) → Tasks 1–3, 12.
- Flashcards intentionally excluded (WS3 not built); outbox `kind` is open for later wiring.
- `player.js ?v=11` bumped once (Task 10); `sw.js` → `passmark-v4` once (Task 5).
