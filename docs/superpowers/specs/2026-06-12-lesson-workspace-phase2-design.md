# Lesson Workspace Phase 2 — Design

**Date:** 2026-06-12
**Status:** Approved approaches; sections 1–2 user-approved in session, 3–4 pending spec review.
**Builds on:** `2026-06-11-lesson-workspace-phase1-design.md` (lesson workspace), SPA navigation
(`2026-06-11-lesson-spa-navigation-design.md`), chat offline outbox pattern (apps/chat).

Four independent workstreams, built and verified in this order (each independently shippable):

1. Course-wide search
2. Instructor analytics
3. AI flashcards (spaced repetition)
4. Offline download + sync (full content parity incl. video/audio)

Deferred again (not in this phase): speech-to-text transcript generation, multi-language
translation, PDF highlighting/annotation, content versioning.

Global constraints (from DESIGN_SYSTEM.md and prior sessions):

- Django templates + Alpine.js + Tailwind CDN; no new frontend frameworks. Token classes only;
  premium utilities per DESIGN_SYSTEM.md §10.
- All lesson-player JS stays in `static/js/lessons/player.js`; bump its `?v=` cache-buster on
  every change (currently `?v=7`).
- Any `x-data` component used inside the workspace `wsKey` remount subtree must be a factory
  function and must remove document/window listeners on `lesson-swap`.
- Never store PDF.js/epub.js (or other proxy-fragile) objects in Alpine state — module-level vars.
- Role string is `superadmin` (no underscore). New-user status defaults to `pending`;
  `IsActiveUser` 403s pending users (test fixtures must set `status='active'`).
- Dev server caches templates — restart after template edits; check for orphan servers holding
  the port (`Get-NetTCPConnection -LocalPort <port>`).
- Keep green: full pytest suite (177), `ws_sweep.py` (42), `page_sweep.py` (22), `ui_verify.py`.

---

## 1. Course-wide search

### Backend

New `search` action on the existing `CourseViewSet` (`apps/courses/views.py`) — no new app, no
migrations.

- `GET /api/v1/courses/<slug>/search/?q=<query>`
- **Permissions:** authenticated + active; students must be enrolled (active enrollment) in the
  course; instructors/admin/superadmin per existing course-visibility rules. Unenrolled student
  → 403.
- **Validation:** `q` required, trimmed, min 2 chars → else 400 with a hint message.
- **Scope:** published + active lessons of that course only.
- **Query:** single ORM pass with `Q(title__icontains=q) | Q(summary__icontains=q) |
  Q(content__icontains=q) | Q(transcript__icontains=q) | Q(module__title__icontains=q)`,
  `select_related('module')`. Ranking done in Python (dataset per course is small):
  title hit = 3, summary = 2, content = 1, transcript = 1, module-title-only = 1.
  Sort by (score desc, module order, lesson order). Cap 50 results.
- **Result shape** per item:
  - `lesson_id`, `title`, `content_type`, `module_title`
  - `field`: which field matched first (title/summary/content/transcript/module)
  - `snippet`: ~120 chars around the first hit. HTML-escape the raw text FIRST, then wrap the
    matched query in `<mark>` (frontend renders snippet with `x-html`; escaping order is the
    XSS guard).
  - `timestamp_seconds`: only for transcript hits — parse the matched cue line with the same
    `[hh:]mm:ss` convention the Phase 1 transcript parser uses; null otherwise.
- New `CourseSearchResultSerializer` (plain `Serializer`, read-only fields).

### Frontend

Three entry points, one results renderer:

1. **Lesson workspace** (`templates/lessons/player.html` + `player.js`): search icon button in
   the sidebar header toggles a search panel that replaces the lesson list (Esc or ✕ restores).
   The search panel lives OUTSIDE the `wsKey` remount subtree (like the PDF preview popup) so
   open searches survive SPA navigation. Results grouped by module; each row shows type icon,
   title, snippet (`x-html`), and a `mm:ss` chip for transcript hits.
   - Click → existing `navigateTo(lessonId)`. Transcript hits pass the timestamp: extend
     `navigateTo(id, opts)` with optional `opts.seekTo` (seconds); after the lesson loads and
     media is ready, seek via the existing `window.LessonMedia.seek`.
2. **Course detail page** (`templates/courses/detail.html`): same-styled search box above the
   curriculum; results are plain links to `/lessons/<id>/` (with `#t=<sec>` handled by player
   init for transcript hits).
3. **Ctrl+K palette** (`templates/partials/command_palette.html`): action "Search in current
   course…" shown only when `window.__lesson` or a course slug is present on the page; focuses
   the local search box (workspace) or navigates to course page search.

Behavior: 300 ms debounce, in-flight abort (AbortController), loading spinner, empty state
("No results for 'x'"), error state. Offline (`AlNet` reports offline) → inline note "Search
needs a connection"; no request fired.

### Testing

- pytest: ranking order (title beats content), enrollment scoping (enrolled 200 / unenrolled 403 /
  other-teacher per visibility), short-query 400, snippet HTML-escaping (inject `<script>` in
  lesson content → escaped in snippet, `<mark>` present), transcript timestamp parsing,
  unpublished lessons excluded.
- `search_verify.py` (repo root, kept): login → open workspace search → type query → results
  render → click result → lesson swaps in place (URL changes, no full reload) → transcript hit
  seeks video (assert `currentTime` > 0). Console-error capture like `ws_verify.py`.

---

## 2. Instructor analytics

### Backend

New read-only `analytics` action on `CourseViewSet`. No new models, no migrations.

- `GET /api/v1/courses/<slug>/analytics/`
- **Permissions:** course instructor, admin, or superadmin. Everyone else 403.
- **Implementation:** ORM aggregates (`values()/annotate()` per section, ~5–7 queries total).
  No per-student Python loops over querysets.
- **Payload:**
  - `summary`: active/completed/dropped enrollment counts, avg course completion %
    (from `Enrollment` progress), total + avg `time_spent_seconds` (LessonProgress), certificates
    issued count.
  - `lessons[]` (curriculum order): lesson id/title/type/module, started count (progress rows),
    completed count, completion rate, avg time spent, avg watch % (video lessons:
    `video_current_time/video_duration` where duration > 0), discussion count.
  - `quizzes[]`: quiz id/title/lesson, attempt count, pass rate, avg score, hardest question
    (lowest correct-answer rate; null if no attempts).
  - `assignments[]`: assignment id/title, submitted/graded/pending counts, avg grade.
  - `attention[]` (cap 20): students flagged by any of — no LessonProgress update in 14+ days
    while course incomplete; ≥2 failed attempts on the same quiz; <25% completion 30+ days after
    enrollment. Fields: student id/name, last_active, completion %, `reasons[]`.
  - `activity[]`: last 30 days, lessons-completed count per day (from
    `LessonProgress.is_completed` + its updated/completed timestamp).
- DRF Decimal values serialize as strings — frontend must `parseFloat` (Phase 1 gotcha).

### Frontend

New page `/courses/<slug>/analytics/` → `templates/courses/analytics.html` (extends base.html).

- Entry: "Analytics" button on the course detail page, visible only when
  `Auth.getUser().role ∈ {teacher, admin, superadmin}` (same gate as /live/ manage controls).
  Direct URL access by students → API 403 → toast + redirect to course page.
- Layout: KPI card row (enrolled, avg completion, quiz pass rate, certificates) with `.elev-1`;
  30-day activity trend as a dependency-free inline SVG bar chart (no chart library); lessons
  and quizzes tables as `.smart-table` with client-side **Export CSV** (reuse the attendance-page
  CSV helper pattern); "Students needing attention" card list with reason badges; assignments
  summary card.
- States: loading skeleton, "No enrollments yet" empty state, error toast.
- Route in `config/urls.py` next to the existing `courses/<slug>/` page entry
  (`path('courses/<slug:slug>/analytics/', page('courses/analytics.html'), …)`); add to
  `page_sweep.py` (teacher-visible) and `tests/test_pages.py`.

### Testing

- pytest: fixture course with seeded enrollments/progress/attempts → assert exact computed
  rates; permission matrix (owner 200, other teacher 403, student 403, admin 200); empty course
  returns zeroed payload (no division-by-zero).
- `analytics_verify.py`: teacher login → open page → KPI cards non-empty, tables populated,
  SVG chart present, CSV download produces rows, zero console errors.

---

## 3. AI flashcards (SM-2 spaced repetition)

### Model (apps/lessons, migration 0004)

`Flashcard` — per-student cards, SM-2 state inline (cards are owned, not shared):

- `id` UUID pk; `user` FK; `lesson` FK (related_name `flashcards`)
- `front` TextField, `back` TextField
- `ai_generated` Bool (default False)
- SM-2 state: `easiness` Decimal default 2.50 (floor 1.30), `interval_days` PositiveInt default 0,
  `repetitions` PositiveInt default 0, `due_at` DateTime default now, `last_reviewed_at` nullable
- `created_at`/`updated_at`; db_table `lesson_flashcards`; index on (`user`, `due_at`)

### SM-2 grading

`grade ∈ {again, hard, good, easy}` → q ∈ {2, 3, 4, 5}:

- `again`: repetitions = 0, interval = 0, due = now + 10 min. Easiness unchanged.
- else: standard SM-2 — easiness' = max(1.3, easiness + (0.1 − (5−q)(0.08 + (5−q)·0.02));
  repetitions += 1; interval = 1 day (rep 1), 6 days (rep 2), round(prev_interval × easiness)
  (rep ≥ 3); `hard` additionally multiplies the new interval by 0.8 (min 1 day).
  due = now + interval.

Implemented as a pure function in `apps/lessons/services.py` (unit-testable without DB).

### API

- `FlashcardViewSet` at `/api/v1/flashcards/` (router in apps/lessons/urls.py):
  - Owner-scoped queryset always (`user=request.user`).
  - List filters: `?lesson=<id>`, `?course=<slug>`, `?due=1` (due_at ≤ now).
  - CRUD: create (manual cards), patch front/back, delete.
  - `POST /<id>/review/` body `{grade}` → applies SM-2, returns updated card.
  - `GET /due_count/?course=<slug>` → `{count}` (cheap; dashboard chip + course page).
- `POST /api/v1/lessons/<id>/generate_flashcards/` body `{model?}` (LessonViewSet action):
  - Enrollment/visibility check like other lesson actions.
  - Calls new `ai_tutor.services.flashcards.generate_flashcards(lesson, model=None)`:
    builds source text from summary + content + transcript (truncate ~6k chars), prompts the
    Ollama model (default `OLLAMA_DEFAULT_MODEL`, honors requested `model` like `send_message`)
    for a STRICT JSON array `[{"front":…, "back": …}]`, max 12 cards. Parse: `json.loads` first,
    then a bracket-extraction regex fallback (LLMs wrap JSON in prose).
  - Dedupe against the user's existing cards for that lesson (case-insensitive front match).
  - Empty lesson content → 400. Ollama down/parse failure → 503 with a friendly message
    (mirror the `send_message` graceful-degradation pattern). On success returns created cards.

### Frontend

- New **Flashcards tab** in `_workspace_tabs.html` (after Notes). Inside the `wsKey` remount
  subtree → component is a FACTORY function and cleans up its document keydown listener on
  `lesson-swap`.
  - Empty state: "Generate with AI" (uses the existing `al_ai_model` localStorage picker value)
    + "Add card" manual form.
  - Card list: front/back inline edit, delete, AI badge on generated cards, due chip.
  - **Review mode:** due-first queue for this lesson; card flip (click or Space), grade buttons
    Again/Hard/Good/Easy (keys 1–4); progress "3/12"; session-complete state. Suppress global
    player shortcuts while review mode focused (same guard approach as `__epubActive`).
- Course detail page: "Review due cards (N)" button when due_count > 0 → review queue page
  section filtered by course (simplest: open the first due card's lesson workspace on the
  Flashcards tab with a `?review=course` flag that loads the course-wide due queue).
- Dashboard: due-count chip ("N cards due") linking to the same flow. Hidden at 0.
- Generation UX: button shows spinner + "Generating… (local AI, may take ~30s)"; 503 →
  toast with the friendly message.

### Testing

- pytest: SM-2 pure-function table tests (grade sequences → expected intervals/easiness);
  review action updates due_at; owner scoping (other user's cards invisible, 404 on review);
  generate endpoint with mocked Ollama (patch `ai_tutor.services.flashcards.<client>`) — happy
  path, prose-wrapped JSON, dedupe, AI-down 503, empty-content 400.
- `flashcards_verify.py`: login → lesson → Flashcards tab → add manual card → review (flip,
  grade Good) → due count drops → generate with mocked/real model optional-skipped if Ollama
  absent.

---

## 4. Offline download + sync

Full content parity: text, code, video, audio, PDF, EPUB, quiz, assignment lessons downloadable.
Design reuses two proven patterns: the chat offline outbox (`client_id` dedupe, replay on
reconnect) and the existing SW cache plumbing.

### Client storage layout

- **IndexedDB `al_offline`** (small wrapper module `static/js/offline.js`, no library):
  - `lessons` store (key: lesson id): full lesson JSON (the same payload `navigateTo` consumes),
    plus manifest `{media_urls[], total_bytes, downloaded_at, course_slug, title, content_type}`.
  - `outbox` store (key: auto-increment): queued mutations
    `{client_id (uuid), method, url, body, queued_at, kind}`.
- **Cache Storage bucket `al-lessons-v1`** (separate from the SW's `passmark-v3` app cache):
  media files (video/audio/pdf/epub/attachment URLs from the lesson JSON) + the player shell
  essentials (`/lessons/<id>/` HTML, `player.js`, lesson-related static).

### Download manager

- **Per-lesson "Download" button** (workspace Overview tab + sidebar row icon) and **course-level
  "Download all"** (course detail page). Respect `lesson.is_downloadable`; show approximate size
  before starting (HEAD requests for media Content-Length, falling back to
  `download_size_mb` when set).
- Flow per lesson: fetch lesson JSON → store in IDB → fetch each media URL with a streaming
  fetch and `cache.put` into `al-lessons-v1` → fetch the lesson page HTML → mark manifest
  complete. Per-file progress bar; failures retry once then mark the lesson "partial" with a
  retry button. Downloads are resumable at file granularity (skip files already in cache).
- **My Downloads**: section on the dashboard (and entry in mobile nav overflow) listing
  downloaded lessons grouped by course, per-lesson size + delete, total usage via
  `navigator.storage.estimate()`, "Free up space" deletes per course. Request
  `navigator.storage.persist()` on first download.

### Service worker changes (`templates/sw.js`, bump cache name to `passmark-v4`)

- New routing rule BEFORE existing handlers: if the request URL is cached in `al-lessons-v1`
  → cache-first (serve cached, no revalidation; media files are immutable per URL).
- Navigation fallback: `/lessons/<id>/` offline → cached page from `al-lessons-v1` if present,
  else existing `/offline/` fallback.
- `al-lessons-v1` is NEVER purged on SW activate (only the versioned app cache is) — user
  downloads survive SW updates. Deleting downloads is explicit (My Downloads UI).

### Player offline behavior (`player.js`)

- Lesson JSON fetch: network-first → on failure, fall back to IDB `lessons` store (extend the
  existing in-memory lesson cache lookup chain). Offline + not downloaded → friendly
  "Not available offline — download it next time you're online" stage.
- Media URLs need no rewriting — the SW serves them from cache transparently.
- Sidebar/course lists mark downloaded lessons with a small offline badge when `AlNet` is
  offline; non-downloaded lessons are dimmed with a tooltip.
- Search panel and Discussion tab show "needs a connection" inline notes when offline; Notes
  and Flashcards work offline through the outbox.

### Outbox + sync

- `Auth.apiFetch` gains an opt-in queueing wrapper (`apiFetchQueued`) used by: progress `track/`
  + `complete/`, LessonNote create/update/delete, flashcard `review/`, quiz answer submission.
  When offline (or the request network-errors), the mutation is written to the IDB outbox with a
  fresh `client_id` and the UI proceeds optimistically (note appears, progress saved locally
  into the IDB lesson JSON so resume positions survive).
- Replay: on `online` event + on app boot when online — drain outbox FIFO, sending each with its
  `client_id`; 2xx/4xx → remove from outbox (4xx logged + toast "some offline changes couldn't
  sync"); network error → stop, retry next trigger. A module-level lock prevents concurrent
  drains.
- **Backend additions (small):** `track/` and `complete/` are already idempotent
  (last-write-wins, matching sync_engine's default strategy). LessonNote create accepts an
  optional `client_id` (new nullable field, migration; unique on (user, client_id)) so replayed
  creates dedupe — same approach as RoomMessage. Flashcard `review/` replays are accepted as-is
  (a duplicate grade is a tolerable artifact; documented).
- **Quizzes offline:** quiz questions ride inside the downloaded lesson JSON. Taking a quiz
  offline stores the answer set locally; the outbox replays the normal start → answer → submit
  sequence on reconnect (one composite outbox entry of kind `quiz_attempt`, replayed by a
  dedicated handler since it is multi-request). UI shows "Submitted offline — will be graded
  when you're back online", and the results screen appears after sync. ⚠️ Riskiest piece of the
  phase; built last, behind its own verify checks.

### Testing

- pytest: LessonNote `client_id` dedupe; track/complete idempotency under repeated replay.
- `offline_verify.py` (Playwright, repo root, kept): login → download a video lesson + a text
  lesson → `context.set_offline(True)` → navigate to both (content renders, video plays from
  cache — assert `currentTime` advances) → write a note + grade a flashcard offline →
  `set_offline(False)` → assert outbox drains (note visible after reload, server has it) →
  delete download frees the cache. Non-downloaded lesson offline shows the friendly stage.
- ⚠️ SW behavior in Playwright requires a non-incognito persistent context or
  `serviceWorkers: 'allow'`; verify script must wait for SW registration before going offline.

---

## Build order, integration, and rollout

1. **Search** (backend → workspace UI → course page → palette) — `search_verify.py`
2. **Analytics** (endpoint → page) — `analytics_verify.py`
3. **Flashcards** (model/SM-2 → API → tab/review UI → AI generation) — `flashcards_verify.py`
4. **Offline** (offline.js + IDB → download manager → SW routes → outbox → quiz replay) —
   `offline_verify.py`

After each workstream: full pytest + `ws_sweep.py` + `page_sweep.py` green before starting the
next. `player.js` `?v=` bumped once per workstream that touches it. sw.js cache → `passmark-v4`
in workstream 4 only.

## Error handling summary

- Search: 400 short query, 403 unenrolled, offline inline note.
- Analytics: 403 non-instructor → toast + redirect; zeroed payload for empty courses.
- Flashcards: 503 AI-down with friendly toast; 400 empty source; parse-failure fallback then 503.
- Offline: partial downloads resumable; outbox 4xx surfaced via toast, never silently dropped
  (removed from queue but logged + toast); storage-full (`QuotaExceededError`) → toast with
  "Free up space" link.

## Out of scope (Phase 3+)

Speech-to-text transcript generation, multi-language translation, PDF annotations, content
versioning, offline search, offline discussion posting, analytics export to PDF, cross-device
download sync.
