# Bandwidth-Aware Adaptive Content Delivery — Slice 1: Video (Design)

> **Status:** Approved for planning.
> Scope: First slice of the adaptive-delivery program (the highest-priority
> infra-free gap identified against the mission — see `whats_left` memory).
> Builds the full architecture (model, Celery pipeline, network detection,
> delivery policy, API, player integration, offline tiering, tests, docs) for
> **video only**, since video is the dominant bandwidth cost and proves every
> layer. Slice 2 reuses this architecture to add audio, PDF, and PPTX variants
> plus the full network-throttle test matrix.

---

## 1. Goal

Let a lesson's video degrade gracefully — HD → SD → Low → Audio-only →
Transcript — based on detected network quality or an explicit user choice,
both online and for offline downloads, without regressing any existing lesson,
i18n, parent-portal, or offline functionality.

## 2. Audit findings (drove every decision below)

- No `LessonAsset` abstraction exists. Media lives as direct `FileField`s on
  `Lesson` (`video_file`, `audio_file`, `pdf_file`, `epub_file`, `doc_file`,
  `slides_file`, `attachment`). `ContentVariant` FKs to `Lesson` with a
  `source_field` discriminator, not a new asset model.
- `SlideDeck` (same file, `apps/lessons/models.py`) already establishes the
  exact "derived asset with status/error/source_hash" pattern this needs —
  followed, not reinvented.
- Celery is configured (`config/celery.py`, precedent in top-level
  `ai_tutor/tasks.py`) but Redis is not running on this dev machine and no
  `CELERY_TASK_ALWAYS_EAGER` exists anywhere in the repo. FFmpeg **is**
  installed system-wide (`ffmpeg 8.1.2`, on PATH).
- The video player is **not** Video.js — it's a fully custom Alpine
  component (`videoCtl()` in `static/js/lessons/player.js`, bound to
  `<video x-ref="media">` in `templates/lessons/_media_stage.html`).
- Offline system is `window.AlOffline` (IndexedDB `lessons` + `outbox`
  stores) + one Cache Storage bucket `al-lessons-v1`, driven by
  `downloadLessonOffline()` in `player.js`. One service worker
  (`templates/sw.js`) already cache-first-serves same-origin `/media/...`.
- `?format=` is a DRF-reserved query param that already bit this repo once
  (Presentations export, documented in PROGRESS.md) — avoided here too.
- No JS unit-test tooling exists anywhere (no `package.json`). All frontend
  verification in this repo is Playwright/live-server scripts at the repo
  root (`*_verify.py`). Followed, not replaced.
- Enrollment checks for lesson access already exist via
  `apps.courses.models.Enrollment`, used repeatedly in `apps/lessons/views.py`
  — reused for the new endpoints rather than re-implemented.

## 3. Data model (`apps/lessons/models.py`, one migration)

```python
class ContentVariant(models.Model):
    SOURCE_VIDEO = 'video_file'
    SOURCE_FIELD_CHOICES = [(SOURCE_VIDEO, 'Video')]   # Slice 2 adds audio/pdf/slides

    TIER_HD = 'hd'
    TIER_SD = 'sd'
    TIER_LOW = 'low'
    TIER_AUDIO = 'audio'
    TIER_CHOICES = [
        (TIER_HD, 'HD (720p)'), (TIER_SD, 'SD (480p)'),
        (TIER_LOW, 'Low (360p)'), (TIER_AUDIO, 'Audio only'),
    ]

    STATUS_PENDING = 'pending'
    STATUS_PROCESSING = 'processing'
    STATUS_READY = 'ready'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [(STATUS_PENDING, 'Pending'), (STATUS_PROCESSING, 'Processing'),
                       (STATUS_READY, 'Ready'), (STATUS_FAILED, 'Failed')]

    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='content_variants')
    source_field = models.CharField(max_length=20, choices=SOURCE_FIELD_CHOICES, default=SOURCE_VIDEO)
    tier = models.CharField(max_length=10, choices=TIER_CHOICES)
    file = models.FileField(upload_to='lesson_variants/%Y/%m/%d/', blank=True, null=True)
    file_size = models.PositiveBigIntegerField(null=True, blank=True)
    mime_type = models.CharField(max_length=100, blank=True)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    bitrate_kbps = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_PENDING)
    error = models.TextField(blank=True)
    source_hash = models.CharField(max_length=64, blank=True)
    generated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'lesson_content_variants'
        constraints = [models.UniqueConstraint(
            fields=['lesson', 'source_field', 'tier'], name='unique_content_variant')]
```

`source_hash` (sha256 of the uploaded file, computed once) mirrors
`SlideDeck.source_hash`: a `pre_save` signal on `Lesson` compares the new
`video_file` hash against the newest ready variant's `source_hash` to tell a
genuine re-upload from an unrelated field save (title edit, etc.), and only a
real re-upload invalidates old variants and re-triggers generation.

## 4. Generation pipeline (`apps/lessons/tasks.py` — new file)

`post_save` on `Lesson` (guarded by the hash check in §3) does two things
synchronously and cheaply: creates `pending` `ContentVariant` rows for every
tier ≤ the source's probed resolution (via `ffprobe`, run synchronously since
it's near-instant and metadata-only — no transcoding happens outside Celery),
plus always an `audio` row when the source has an audio stream. It then calls
`generate_video_variants_task.delay(lesson_id)`.

`generate_video_variants_task` (`@shared_task(bind=True, max_retries=2)`,
follows the `ai_tutor.tasks` convention): for each `pending` row, mark
`processing`, shell out to `ffmpeg` (`subprocess.run`, no new dependency —
`ffmpeg-python` is not in `requirements.txt` and isn't needed for fixed CLI
invocations) with a fixed CRF/preset per tier, write the output file into
`FileField.storage`, populate `file_size`/`bitrate_kbps`/`duration_seconds`,
mark `ready`. On any exception (missing binary, corrupt input, timeout):
catch, mark that row `failed` with `error` set, log, and **continue to the
next tier** — one failed tier never blocks the others, and the original
`video_file` is never touched or deleted, so it always remains a valid
last-resort fallback even if every variant row is `failed`.

Idempotency: re-running the task (retry, or a repeated management-command
invocation) is safe — rows already `ready` are skipped unless `--force`.

## 5. Delivery policy (`apps/lessons/delivery_policy.py`)

Pure functions, no DB/network access, unit-testable in isolation:

```python
TIER_ORDER = ['hd', 'sd', 'low', 'audio']   # + 'text' = no file, transcript-only

def select_tier(available: set[str], requested: str) -> str | None:
    """requested may be 'auto' (caller resolves to a concrete tier first via
    network_policy) or an explicit tier. Walks TIER_ORDER from the requested
    tier's position; returns 'text' if the lesson has a transcript and
    nothing else is available; returns None only if there is truly nothing
    (no variants, no transcript, no original) to serve."""
```

`apps/lessons/network_policy.py` centralizes the classification thresholds
from spec §14 (`offline/very_poor/poor/moderate/good/excellent` →
recommended tier) as one dict, documented inline as a starting heuristic, not
a guarantee — exactly per spec's instruction not to treat the numbers as
gospel.

`static/js/lessons/delivery_policy.js` is a hand-mirrored port of
`select_tier` (same fallback table) for instant client-side decisions before
a network round-trip; the server is still authoritative when a request
actually lands (§7).

## 6. Network detection (`static/js/network_store.js` → `window.AlNetwork`)

Registered as `Alpine.store('network', …)`, following the existing
single-global-module convention (`AlOffline`, `AlSync`, `AlVoiceBar` — each
one file, one `window.Al*` export, initialized once). State: `connectionState,
effectiveType, downlink, rtt, recommendedTier, manualOverride, dataSaver`.
Uses `navigator.connection` + its `change` event when available; always also
runs a lightweight probe against new `GET /api/v1/ping/` (204, no body) every
10s (configurable), skipped while `document.hidden` or `!navigator.onLine`.
This probe is measurement-only — it must never touch `AlSync`/CRDT online
state (kept in a separate module, no shared listeners). Emits a
`tier:changed` DOM CustomEvent when `recommendedTier` changes so the player
and download UI can react without polling the store.

Manual override and Data Saver mode persist in `localStorage`
(`al_quality_pref`, `al_data_saver`) — the same mechanism already used for
other per-viewer player preferences (e.g. `al_epub_font` in `player.js`); no
new preferences infrastructure.

## 7. API (`apps/lessons/views.py`, `@action` on the existing flat `LessonViewSet`)

| Endpoint | Auth | Behavior |
|---|---|---|
| `GET /api/v1/lessons/{id}/variants/` | enrolled student, or course teacher/manager (same `Enrollment` check already used in this viewset) | List this lesson's `ContentVariant`s: tier, status, file_size, duration_seconds, bitrate_kbps. Never exposes storage paths directly — `file` is serialized as a URL only for `ready` rows. |
| `GET /api/v1/lessons/{id}/deliver/?tier=sd` | same | Resolves via `select_tier`; **302** to the chosen file's URL by default, or a JSON body (`{url, tier, file_size, estimated_download_time}`) when the request sends `Accept: application/json` — deliberately not a `?format=` param (DRF reserves it; already caused a 404 bug in Presentations per PROGRESS.md). `tier=auto` (default) has the server pick a **safe, moderate default** (`sd`) rather than assuming HD, per spec §22 — the client is expected to pass an explicit tier once `AlNetwork` has classified the connection. |
| `GET /api/v1/ping/` | `AllowAny` — no auth, no request/response body | `204 No Content`. Not registered under `lessons`; lives in `config/api_router.py` next to the other top-level utility routes. Open on purpose: it carries no data and must work as a pure RTT probe regardless of session state. |

Both lesson-scoped endpoints 403 for non-enrolled, non-managing users exactly
like the existing lesson detail endpoint — no new permission class needed.

## 8. Player integration (`static/js/lessons/player.js`, `_media_stage.html`)

`videoCtl()` gains: `variants` (fetched alongside lesson data),
`currentTier`, `switchTier(tier)`. Switching tiers preserves playback state
the same way the existing video-resume feature already does — record
`$refs.media.currentTime` and paused-state, swap `src` to the new tier's
`deliver/` URL, reseek on the `loadedmetadata` event. Downgrading
(HD→SD→Low) happens automatically when `tier:changed` fires a lower
recommendation; **upgrading never auto-fires** — spec §24/§34 explicitly
require a conservative policy and explicit consent before consuming more
bandwidth, so an upgrade only ever shows the "Better quality available"
prompt (§13 below), never auto-switches. `audio` tier switches the same
`<video>` element to an audio-only source and shows the poster
frame/thumbnail instead of the video surface (no separate audio element —
reuses the existing `audioOnly` Alpine flag already present in `videoCtl()`
for lesson `content_type === 'audio'`). Falling to `text` activates the
existing transcript tab/column (already rendered when `lesson.transcript` is
non-empty) and shows a one-time, non-repeating inline note ("Video
unavailable — reading transcript.").

A compact quality control (`Auto / HD / SD / Low / Audio / Text`) is added to
the existing video control bar in `_media_stage.html`, not a separate
overlay.

## 9. Floating network indicator

A small pill (`Auto · SD`, `Data Saver · Audio`) added in `base.html`, docked
near — not merged into — the existing single expanding FAB (`#al-float`), so
it stays a passive status readout, not a second floating menu. Tap opens a
small popover: manual tier buttons + Data Saver toggle + "Auto" reset.
44px+ touch targets, keyboard-reachable, `aria-label`s, no color-only status
(text label always present alongside any color dot). RTL-safe (uses
logical CSS properties, consistent with the rest of the theme system).

## 10. Offline integration

`downloadLessonOffline()` in `player.js` is extended, not replaced: before
building its `media` URL list, it resolves the lesson's video URL through
`select_tier` against the user's current preference (Auto/Data
Saver/explicit), using **real** `ContentVariant.file_size` values (from the
`variants/` payload already fetched for the player) to show the existing
size prompt (`HD 450MB / SD 180MB / Audio 45MB`) instead of the current
placeholder `download_size_mb` field. `AlOffline`'s stored `manifest` gains a
`tier` key. No second IndexedDB store, no second service worker — variant
files are same-origin `/media/lesson_variants/...` paths, so `sw.js`'s
existing cache-first `MEDIA_CACHE` branch (`templates/sw.js` fetch handler)
already covers them without modification.

**Reconnect upgrade:** when `AlNetwork` reports a materially better tier is
now reachable AND the user has a lower tier cached for a lesson, show a
one-line "Better quality available — update download?" prompt (dismissible,
never auto-downloads). Storage-quota handling reuses `AlOffline.estimate()`
(already implemented) — a `QuotaExceededError` from `cacheMedia` surfaces the
existing toast mechanism with a clear message; no corruption of already-cached
lessons (failed downloads never call `putLesson` with `status: 'complete'`).

## 11. Error handling

| Situation | Behavior |
|---|---|
| FFmpeg not installed / not on PATH | Task catches `FileNotFoundError`, marks all pending rows `failed` with a clear `error`, logs once; delivery policy falls back to the original `video_file` |
| ffprobe fails on corrupt/unsupported upload | No variant rows created (nothing to generate); original file still served as-is |
| Requested tier has no `ready` variant | `select_tier` walks down `TIER_ORDER`, then `text` (if transcript exists), then the raw original file — never a broken URL |
| `deliver/` called with an invalid `tier` value | 400 with the valid tier list |
| Non-enrolled user calls `variants/` or `deliver/` | 403, same as existing lesson-detail permission behavior |
| Storage quota exceeded mid-download | Download halted, existing toast shown, no partial lesson marked `complete` |
| `/api/v1/ping/` unreachable (offline) | `AlNetwork` treats as `offline`; not used as the CRDT online/offline signal — that stays `navigator.onLine`-driven, untouched |

## 12. Testing

- **pytest** `apps/lessons/tests/test_content_variants.py`: model constraints
  (unique `lesson+source_field+tier`); `pre_save` hash-change detection
  (unrelated save doesn't re-trigger; real re-upload does); task success path
  (mocked/real ffmpeg on a tiny fixture clip); task failure path (missing
  binary, corrupt input) leaves original playable; `select_tier` unit matrix
  (all §43 cases: offline/very-poor/poor/moderate/good/excellent, unknown,
  Data Saver, manual override, missing HD, missing SD, missing Low, audio
  fallback, text fallback); API permission matrix (enrolled/non-enrolled/
  teacher); `deliver/` tier fallback + invalid-tier 400 + `Accept` header vs.
  redirect behavior (explicitly asserting `?format=json` is NOT used).
  A `conftest.py` fixture sets `CELERY_TASK_ALWAYS_EAGER=True` for the test
  session only (Redis is not required to run this suite).
- **`bandwidth_ladder_verify.py`** (new, repo's live-server Playwright
  convention): normal playback, Auto mode, manual HD/SD/Low/Audio/Text
  selection, offline cached playback, download-size prompt from real
  variant sizes, reconnect-upgrade prompt, mobile layout, RTL (Arabic),
  keyboard + screen-reader operability of the quality control and floating
  indicator. Simulated-2G/3G throttling and the remaining spec §44 items
  land in Slice 2 (need audio/PDF/text fallback content to meaningfully
  degrade into across content types).
- **Admin:** `ContentVariant` inline/list on the Lesson admin (tier, status,
  file_size, bitrate, generated_at) + a "Regenerate variants" action that
  enqueues the Celery task (never blocks the admin request).
- **Management command:** `python manage.py generate_variants --lesson-id=X
  [--tier=sd|all] [--force]`, for backfilling existing lessons whose videos
  predate this feature.
- **Regression:** `manage.py check`; full `pytest` (currently 442, must stay
  ≥442 passing); `page_sweep.py`; `i18n_verify.py`; `guardian_verify.py`
  (parent portal); `voice_input_verify.py`, `ai_tutor_verify.py`,
  `labs_*` suites — none of these touch `Lesson.video_file` handling, but
  they're run to confirm the new `post_save` signal doesn't regress lesson
  save/creation flows they depend on.

## 13. Documentation

`docs/adaptive_delivery.md` (new): architecture diagram, tier table,
`ContentVariant` model, Celery task + FFmpeg requirement, network
classification thresholds (with the "starting heuristic, not gospel" caveat),
API endpoints, offline behavior, admin/management-command usage, testing,
and an explicit "Slice 2 will add: audio/PDF/PPTX variants, Data-Saver UI
polish, full network-throttle test matrix" limitations section. Kept out of
the main `README.md` (which already accumulated too much session-log
content per the prior codebase review).

## 14. Out of scope (Slice 1)

- Audio, PDF, and PPTX variant generation (Slice 2 — architecture here is
  designed so `source_field`/`TIER_CHOICES` extend without a model rewrite).
- Full 18-point Playwright matrix / simulated 2G-3G throttling tests.
- Data-Saver UI polish beyond a functional toggle.
- Analytics on tier selection (spec §38 marks this optional; deferred until
  there's a demonstrated need).
- Any change to CRDT sync, existing offline-sync outbox behavior, or
  the i18n/parent-portal features already shipped — audited to confirm no
  overlap, not touched.

## 15. Risks & notes

- **No Redis running locally.** Automated tests bypass this via
  `CELERY_TASK_ALWAYS_EAGER` in the test session; a real dev/manual run of
  the pipeline still needs `redis-server` + a `celery -A config worker`
  process, exactly like the existing `ai_tutor` async path already requires
  and documents in the README's Ollama setup instructions.
- **FFmpeg is a new hard runtime dependency** for variant generation
  (already installed on this machine, but not yet documented as a
  prerequisite anywhere in `README.md`/`requirements.txt` comments — the new
  `docs/adaptive_delivery.md` will state it explicitly, matching how
  LibreOffice is already documented as a system dependency for the PPTX
  pipeline).
- **Large existing video files** get transcoded on first save under this
  feature; for lessons with big pre-existing videos, backfill via the
  management command (rate-limited/one-at-a-time) rather than a bulk
  `post_save` storm — the plan should stage backfill as an explicit,
  separate step from shipping the pipeline.
- **`select_tier`'s `text` fallback has no file** — it's a signal to the
  frontend to switch to transcript display, not a `ContentVariant` row.
  Callers of `deliver/` must handle `tier: 'text'` in the JSON response
  (no `url`) distinctly from a 404.
