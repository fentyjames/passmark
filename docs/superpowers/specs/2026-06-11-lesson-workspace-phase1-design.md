# Lesson Workspace — Phase 1 Design

**Date:** 2026-06-11
**Status:** Approved
**Page:** `/lessons/<uuid>/` (`templates/lessons/player.html`, route `lesson-player` in `config/urls.py`)

## Goal

Upgrade the lesson page from a content viewer into a unified learning workspace:
watch, read, listen, annotate, discuss, download, and ask questions from one
interface — while staying light enough for low-bandwidth use.

## In scope (Phase 1)

### Backend — `apps/lessons` (one migration)

**`Lesson` model — new fields**

| Field | Type | Notes |
|---|---|---|
| `transcript` | `TextField(blank=True)` | WebVTT or plain `mm:ss text` / `hh:mm:ss text` lines, one cue per line. Instructor-provided. |
| `summary` | `TextField(blank=True)` | Short lesson summary (markdown). |
| `key_takeaways` | `JSONField(default=list, blank=True)` | List of strings. |
| `learning_objectives` | `JSONField(default=list, blank=True)` | List of strings. |

All four are exposed in `LessonDetailSerializer` and `LessonCreateUpdateSerializer`
and editable in Django admin.

**`LessonNote` model** — private per-student notes
- `id` (UUID), `user` FK, `lesson` FK, `content` (Text), `video_timestamp_seconds`
  (PositiveInteger, null=True), `created_at`, `updated_at`.
- `LessonNoteViewSet` (ModelViewSet) at `/api/v1/lesson-notes/`, queryset always
  filtered to `request.user`, supports `?lesson=<uuid>` filter. `IsAuthenticated`.

**`LessonDiscussion` model** — per-lesson Q&A
- `id` (UUID), `lesson` FK, `author` FK, `parent` FK (self, null → top-level; one
  reply level enforced in serializer), `body` (Text), `is_accepted` (bool),
  `created_at`, `updated_at`.
- `DiscussionVote`: `user` FK + `post` FK, `unique_together`. Upvote count is
  annotated/derived.
- `LessonDiscussionViewSet` at `/api/v1/lesson-discussions/`, `?lesson=<uuid>`
  filter, actions:
  - `POST <id>/upvote/` — toggle vote.
  - `POST <id>/accept/` — toggle `is_accepted`; teacher/admin only
    (`IsTeacherOrAbove`).
- Serializer exposes `author_name`, `author_role`, `upvotes`, `my_vote`,
  `replies` (nested, top-level only).
- Authors can edit/delete their own posts; teachers/admins can delete any.

**`FlatLessonViewSet`** — add `POST <id>/track/` action mirroring the nested
`track_video` logic (save `video_current_time`, auto-complete at ≥90%).

Routers: register the two new viewsets next to wherever `FlatLessonViewSet` is
registered.

### Frontend — workspace rebuild

`templates/lessons/player.html` becomes a thin shell that includes partials:

```
templates/lessons/player.html          — layout shell, left nav, dock, AI panel hooks
templates/lessons/_media_stage.html    — video/audio/pdf/text/code stage + quiz/assignment players
templates/lessons/_workspace_tabs.html — Overview | Transcript | Notes | Discussion | Resources
static/js/lessons/player.js            — Alpine components (lessonPlayer, transcript, notes, discussion, pdfReader, videoCtl)
```

Existing left outline nav, dock pill, quiz/assignment players, and the floating
AI tutor panel are preserved (moved, not rewritten).

**Custom video player** (wraps native `<video>`, custom control bar)
- Play/pause, ±10s skip, playback speed 0.5–2x (0.25 steps), volume + mute,
  PiP, fullscreen, CC toggle, buffered+played progress bar, time display.
- Keyboard: `Space`/`k` play-pause, `j`/`l` ±10s, `←`/`→` ±5s, `↑`/`↓` volume,
  `f` fullscreen, `m` mute, `p` PiP, `c` captions, `0–9` seek to N×10%,
  `<`/`>` speed. Ignored while typing in inputs.
- Resume: if `my_progress.video_current_time > 10`, show a "Resume from M:SS"
  pill; clicking seeks. Speed preference persisted in `localStorage`.
- Progress auto-save: throttled POST to `/api/v1/lessons/<id>/track/` every 10s
  while playing, plus on pause and `beforeunload` (sendBeacon-style best effort).
- Captions: transcript cues converted client-side into a WebVTT Blob attached as
  a `<track kind="captions">`, so native CC works.
- Audio lessons reuse the same control bar on `<audio>`; video lessons with an
  `audio_file` get a "Listen (audio only)" toggle.

**Transcript tab**
- Parser accepts WebVTT (`00:01:15.000 --> ...` blocks) and plain
  `[hh:]mm:ss text` lines.
- Cue list with timestamps; click seeks the video; the active cue is highlighted
  and auto-scrolled during playback; search box filters cues with match
  highlighting; Download as `.vtt` and `.txt`.

**Notes tab**
- Composer with optional "@ current video time" chip (auto-filled while a video
  is loaded, removable). Notes listed newest-first with clickable timestamp
  chips (seek), inline edit, delete, and "Export my notes (.md)".

**Discussion tab**
- Question composer; top-level posts with reply box (one level); upvote toggle;
  accepted-answer badge; teacher/admin sees an "Accept" control; sort:
  accepted first, then upvotes, then newest. Tab label shows the post count.

**Resources tab**
- Download cards rendered only for assets that exist: video file, audio file,
  PDF, transcript (.vtt generated client-side), attachment. Each card shows a
  type icon + download link (`download` attribute).

**Overview tab**
- Existing markdown content rendering (marked + highlight.js) plus a collapsible
  "Lesson summary" panel: summary text, key takeaways list, learning objectives
  list (rendered only when present).
- "Ask about this lesson" chips (e.g. "Summarize this lecture", "Give me a
  practical example", "Explain this again simply") that open the existing AI
  panel and send the question with enriched context (course/module/lesson title
  + first ~1500 chars of content or transcript).

**PDF lessons** — PDF.js (CDN, pinned version) replaces the iframe:
- Canvas rendering with text layer; page prev/next + page input; zoom in/out/
  fit-width; search within PDF (text layer matches, jump between hits);
  Reading Mode (full-viewport distraction-free overlay, Esc closes);
  browser fullscreen; Download / Open-in-tab buttons. Text-type lessons keep
  their existing PDF download strip.

**Accessibility**
- All controls keyboard-reachable with `aria-label`s; tabs use proper
  `role="tab"`/`aria-selected`; captions via native track; honors existing
  theme variables and reduced-motion.

## Out of scope (Phase 2+)

Offline service worker + background sync, course-wide search, instructor
analytics dashboard, AI flashcards/auto-generated quizzes, speech-to-text
transcript generation, multi-language translation, PDF highlighting/annotation
export, content versioning/approval workflow.

## Error handling

- Missing media → existing friendly empty states retained.
- Transcript parse failure → tab shows raw text fallback, no crash.
- API failures in notes/discussion → inline error text, optimistic UI rolled
  back.
- PDF.js load failure → fall back to the old iframe embed.

## Verification

1. `python manage.py makemigrations lessons && migrate` clean; `manage.py check`.
2. Seed/patch one video lesson with transcript + summary + takeaways.
3. API round-trips: notes CRUD, discussion post/upvote/accept, lesson track.
4. Playwright smoke on `/lessons/<id>/`: tabs render and switch, transcript
   click seeks, captions track attached, PDF viewer renders for a pdf lesson.
5. Restart dev server after template edits (template caching gotcha).
