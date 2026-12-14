# Lesson Workspace Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn `/lessons/<uuid>/` into a unified learning workspace: upgraded video/audio/PDF players, transcript with click-to-seek + captions, private notes, lesson Q&A discussions, summary panel, resources/download center.

**Architecture:** New fields + two models in `apps.lessons` exposed via DRF viewsets on the existing flat router; frontend stays Django templates + Alpine.js + Tailwind, with `player.html` split into partials and its JS moved to `static/js/lessons/player.js`. PDF.js (pinned CDN) renders PDFs; transcript cues become a WebVTT blob for native captions.

**Tech Stack:** Django 5, DRF, pytest-django, Alpine.js, marked, highlight.js, PDF.js 3.x CDN.

**Note:** Project is not a git repository — "commit" steps are replaced by verification checkpoints.

---

### Task 1: Lesson model fields + LessonNote + LessonDiscussion models

**Files:**
- Modify: `apps/lessons/models.py`
- Test: `tests/test_lesson_workspace.py` (new)

- [ ] **Step 1: Write failing model tests** — create `tests/test_lesson_workspace.py` with fixtures mirroring `tests/test_courses.py` (teacher, student, course + module + video lesson) and tests:

```python
@pytest.mark.django_db
class TestWorkspaceModels:
    def test_lesson_workspace_fields(self, video_lesson):
        video_lesson.transcript = "00:05 Welcome\n00:12 Agenda"
        video_lesson.summary = "Intro lecture."
        video_lesson.key_takeaways = ["ML basics"]
        video_lesson.learning_objectives = ["Define ML"]
        video_lesson.save()
        video_lesson.refresh_from_db()
        assert video_lesson.key_takeaways == ["ML basics"]

    def test_note_and_discussion_models(self, student_user, video_lesson):
        from apps.lessons.models import LessonNote, LessonDiscussion, DiscussionVote
        note = LessonNote.objects.create(user=student_user, lesson=video_lesson,
                                         content="hi", video_timestamp_seconds=42)
        post = LessonDiscussion.objects.create(lesson=video_lesson, author=student_user, body="Q?")
        reply = LessonDiscussion.objects.create(lesson=video_lesson, author=student_user,
                                                body="A.", parent=post)
        DiscussionVote.objects.create(user=student_user, post=post)
        assert post.replies.count() == 1 and post.votes.count() == 1
        assert note.video_timestamp_seconds == 42
```

- [ ] **Step 2: Run** `venv\Scripts\python -m pytest tests/test_lesson_workspace.py -v` — expect FAIL (ImportError / missing fields).
- [ ] **Step 3: Implement** — add to `Lesson`: `transcript = models.TextField(blank=True)`, `summary = models.TextField(blank=True)`, `key_takeaways = models.JSONField(default=list, blank=True)`, `learning_objectives = models.JSONField(default=list, blank=True)`. Add models:

```python
class LessonNote(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lesson_notes')
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='notes')
    content = models.TextField()
    video_timestamp_seconds = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        db_table = 'lesson_notes'
        ordering = ['-created_at']

class LessonDiscussion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='discussions')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lesson_discussions')
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='replies')
    body = models.TextField()
    is_accepted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        db_table = 'lesson_discussions'
        ordering = ['created_at']

class DiscussionVote(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='discussion_votes')
    post = models.ForeignKey(LessonDiscussion, on_delete=models.CASCADE, related_name='votes')
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        db_table = 'lesson_discussion_votes'
        unique_together = ['user', 'post']
```

- [ ] **Step 4:** `venv\Scripts\python manage.py makemigrations lessons` then `migrate`; re-run tests — expect PASS.
- [ ] **Step 5:** Register `LessonNote`, `LessonDiscussion` in `apps/lessons/admin.py`; add the four new Lesson fields to admin (default ModelAdmin is fine). Run `manage.py check`.

### Task 2: Serializers + viewsets + router

**Files:**
- Modify: `apps/lessons/serializers.py`, `apps/lessons/views.py`, `config/api_router.py`
- Test: `tests/test_lesson_workspace.py`

- [ ] **Step 1: Write failing API tests** — authenticated student: notes CRUD via `/api/v1/lesson-notes/` (`?lesson=` filter; cannot see another user's notes); discussion post + reply + upvote toggle via `/api/v1/lesson-discussions/`; `accept` 403 for student, 200 for teacher; `POST /api/v1/lessons/<id>/track/` saves `video_current_time` and auto-completes at ≥90%; lesson detail returns `transcript`/`summary`/`key_takeaways`/`learning_objectives`.
- [ ] **Step 2: Run — expect FAIL** (404s / missing fields).
- [ ] **Step 3: Implement:**
  - `LessonDetailSerializer` + `LessonCreateUpdateSerializer`: add the 4 new fields.
  - `LessonNoteSerializer` (fields: id, lesson, content, video_timestamp_seconds, created_at, updated_at; lesson writable on create).
  - `DiscussionReplySerializer` / `LessonDiscussionSerializer` with `author_name` (`get_full_name` fallback email), `author_role`, `upvotes` (votes count), `my_vote` (bool), `replies` (only on top-level), `is_accepted`.
  - `LessonNoteViewSet(ModelViewSet)`: queryset `LessonNote.objects.filter(user=self.request.user)` + optional `?lesson=`; `perform_create` sets user. `IsAuthenticated`.
  - `LessonDiscussionViewSet(ModelViewSet)`: top-level queryset filtered by `?lesson=`, `parent__isnull=True` on list only; `perform_create` sets author; `upvote` action toggles `DiscussionVote`; `accept` action toggles `is_accepted` guarded by `IsTeacherOrAbove`; destroy allowed for author or teacher+.
  - `FlatLessonViewSet`: add `track` POST action — same body as nested `track_video` (update_or_create progress, ≥90% completes + enrollment update).
  - Router: `router.register(r'lesson-notes', LessonNoteViewSet, basename='lesson-note')`, `router.register(r'lesson-discussions', LessonDiscussionViewSet, basename='lesson-discussion')`.
- [ ] **Step 4:** Re-run test file — expect PASS. Run full `pytest tests/` to check no regressions.

### Task 3: Frontend skeleton — split player.html, add JS file, tab bar

**Files:**
- Modify: `templates/lessons/player.html` (becomes shell: layout, left nav, dock, AI panel include hooks)
- Create: `templates/lessons/_media_stage.html`, `templates/lessons/_workspace_tabs.html`, `static/js/lessons/player.js`

- [ ] **Step 1:** Move existing media stage markup (text/code/video/audio/pdf/quiz/assignment blocks) into `_media_stage.html`; keep quiz/assignment players working unchanged.
- [ ] **Step 2:** Create `_workspace_tabs.html` with `role="tablist"` bar (Overview, Transcript, Notes, Discussion, Resources) bound to `activeTab` in `lessonPlayer()`; tabs persist per lesson type (Transcript tab hidden when no transcript AND no video; Discussion shows count badge).
- [ ] **Step 3:** Move all inline `<script>` JS into `static/js/lessons/player.js`, loaded with `{% static %}` + cache-busting query; extend `lessonPlayer()` with `activeTab`, tab data stubs.
- [ ] **Step 4:** Restart dev server (template cache), smoke-load the page — content renders, quiz/assignment still work, no console errors.

### Task 4: Custom video/audio player

**Files:**
- Modify: `templates/lessons/_media_stage.html`, `static/js/lessons/player.js`, CSS in `player.html`

- [ ] **Step 1:** Replace bare `<video controls>` with custom shell: hidden native controls; control bar (play/pause, −10s/+10s, time display, progress bar w/ buffered, volume+mute, speed menu 0.5–2x persisted to localStorage, CC toggle, PiP, fullscreen). `videoCtl()` Alpine component managing one media element ref shared by video and audio types.
- [ ] **Step 2:** Keyboard shortcuts on `document` (skip when target is input/textarea/contenteditable): space/k, j/l ±10, ←/→ ±5, ↑/↓ volume, f, m, c, p, 0–9 percent seek, `<`/`>` speed.
- [ ] **Step 3:** Resume pill: if `my_progress.video_current_time > 10` show "Resume from M:SS" chip; click seeks and hides.
- [ ] **Step 4:** Progress autosave: every 10s while playing + on pause/`visibilitychange` POST `/api/v1/lessons/<id>/track/` `{current_time, duration}`; reuse existing ≥90% auto-complete behavior client-side indicator.
- [ ] **Step 5:** "Listen (audio only)" toggle on video lessons when `lesson.audio_file` exists. Verify in browser with the seeded lesson.

### Task 5: Transcript system + captions

**Files:**
- Modify: `static/js/lessons/player.js`, `templates/lessons/_workspace_tabs.html`

- [ ] **Step 1:** Parser `parseTranscript(text)` supporting WebVTT blocks and plain `[hh:]mm:ss text` lines → `[{t: seconds, end: seconds|null, text}]`; on failure return `null` (tab falls back to raw `<pre>`).
- [ ] **Step 2:** Transcript tab UI: search input filtering cues (highlight matches), cue rows `[MM:SS] text`, click → `seek(cue.t)` + switch focus to player; active cue tracked from `timeupdate`, highlighted + scrolled into view (suspend auto-scroll while user is hovering/searching).
- [ ] **Step 3:** Captions: build VTT text (`WEBVTT\n\n` + cues; end = next cue start or +5s), `URL.createObjectURL(new Blob(...))`, attach `<track kind="captions" default>`; CC button toggles `track.mode`.
- [ ] **Step 4:** Download transcript buttons: `.txt` (raw) and `.vtt` (generated). Verify click-to-seek and CC overlay in browser.

### Task 6: Notes tab

**Files:**
- Modify: `static/js/lessons/player.js`, `templates/lessons/_workspace_tabs.html`

- [ ] **Step 1:** `notesPanel()` component: load `GET /api/v1/lesson-notes/?lesson=<id>`; composer textarea + "@ M:SS" chip (auto-captures current video time when media exists, removable); create POST.
- [ ] **Step 2:** Note cards: content, relative date, timestamp chip (click seeks), inline edit (PATCH), delete (DELETE) with optimistic update + error rollback.
- [ ] **Step 3:** "Export notes (.md)" — client-side blob: `# Notes — <lesson title>` + each note with timestamp. Verify CRUD round-trip in browser.

### Task 7: Discussion tab

**Files:**
- Modify: `static/js/lessons/player.js`, `templates/lessons/_workspace_tabs.html`

- [ ] **Step 1:** `discussionPanel()`: load `GET /api/v1/lesson-discussions/?lesson=<id>`; sort accepted → upvotes → newest; tab badge count.
- [ ] **Step 2:** Composer for new question; per-post reply box (one level); upvote toggle button with count (optimistic); accepted badge; Accept/Unaccept button shown when `window.AUTH_USER_ROLE` teacher/admin (read from `Auth` profile already available — check `Auth` helper for role; otherwise fetch `/api/v1/users/me/` once); delete own posts.
- [ ] **Step 3:** Verify post → reply → upvote → accept in browser as teacher + student.

### Task 8: Overview (summary panel + AI chips) and Resources tabs

**Files:**
- Modify: `static/js/lessons/player.js`, `templates/lessons/_workspace_tabs.html`

- [ ] **Step 1:** Overview tab = existing rendered markdown content + collapsible "Lesson Summary" card (summary md, key takeaways ul, objectives ul — each section only when present).
- [ ] **Step 2:** "Ask about this lesson" chips (Summarize this lecture / Explain this again simply / Give me a practical example / Quiz me on this topic). Click → open AI panel (`aiOpen = true` via window event) and send the question with context prefix `[Context: course "...", module "...", lesson "...". Excerpt: <first 1500 chars of transcript||content>]`.
- [ ] **Step 3:** Resources tab: cards (icon, label, size note when `download_size_mb`) for video_file/video_url, audio_file, pdf_file, attachment, transcript (.vtt blob) — only when present; each with Download (+ `download` attr) and Open.
- [ ] **Step 4:** Verify all tabs in browser for text, video and pdf lessons.

### Task 9: PDF.js reader

**Files:**
- Modify: `templates/lessons/_media_stage.html`, `static/js/lessons/player.js`, CSS in `player.html`

- [ ] **Step 1:** Load pinned PDF.js (`pdfjs-dist@3.11.174` CDN, worker configured) only for pdf lessons. `pdfReader()` component: render pages to canvas in scrollable container, lazy render ±2 pages.
- [ ] **Step 2:** Toolbar: page x/y + input, zoom −/+/fit-width, search box (uses `page.getTextContent()`, builds index, next/prev hit jumps + count), Reading Mode (fixed full-viewport overlay, Esc closes), Fullscreen (`requestFullscreen`), Download, Open in tab.
- [ ] **Step 3:** Failure fallback: if PDF.js script or document load fails → render old iframe embed.
- [ ] **Step 4:** Verify with a seeded pdf lesson: zoom, search jump, reading mode.

### Task 10: Seed data + final verification

**Files:**
- Modify: `apps/courses/management/commands/seed_media.py` or shell patch
- Verify: whole feature

- [ ] **Step 1:** Patch one seeded video lesson with a realistic transcript (15+ cues), summary, takeaways, objectives (management shell one-off is fine).
- [ ] **Step 2:** `pytest tests/` full run — PASS.
- [ ] **Step 3:** Restart dev server; Playwright smoke (webapp-testing skill): login, open lesson → tabs render/switch, transcript click seeks video, captions track present, notes create/delete, discussion post+upvote, resources links, pdf lesson viewer.
- [ ] **Step 4:** Accessibility pass: tab roles/aria-selected, control aria-labels, keyboard reach.
