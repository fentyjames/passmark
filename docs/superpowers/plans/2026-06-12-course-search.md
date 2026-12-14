# Course-Wide Search Implementation Plan (Phase 2, Workstream 1 of 4)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Search across all lessons in a course (title/summary/content/transcript/module titles) from the lesson workspace, course detail page, and Ctrl+K palette, with transcript hits seeking the video.

**Architecture:** One new `search` action on the existing `CourseViewSet` backed by a pure helper module (`apps/courses/search.py`) — single `icontains` ORM pass, Python ranking and snippeting. Frontend adds a search panel to the lesson-workspace sidebar (driving the existing SPA `navigateTo`), a search box on the course detail page, and a palette action. No migrations.

**Tech Stack:** Django 5 / DRF, Alpine.js, existing `player.js` SPA plumbing, Playwright smoke test.

**Spec:** `docs/superpowers/specs/2026-06-12-lesson-workspace-phase2-design.md` §1.

**⚠️ Project facts the executor must know:**
- NOT a git repository — there are no commit steps; each task ends with a verification checkpoint instead.
- Run tests: `venv/Scripts/python.exe -m pytest -q` (from `E:\passmark`). Full suite currently 177 passed.
- Dev server: `venv/Scripts/python.exe manage.py runserver 8002 --settings=config.settings.development --noreload` (use `--noreload` for background servers; orphan servers hold the port serving STALE templates — check `Get-NetTCPConnection -LocalPort 8002` and kill before Playwright runs).
- Admin login for smoke tests: `admin@passmark.online` / `Admin@12345`.
- `player.js` is included from `templates/lessons/player.html` with a `?v=7` cache-buster — bump to `?v=8` in this workstream.
- Role helper is `user.has_role_or_above('teacher')`; role string for superadmin is `superadmin` (no underscore).
- The spec mentions a `CourseSearchResultSerializer`; this plan returns plain dicts instead (results are computed read-only data — a serializer adds nothing). This is a deliberate YAGNI deviation.

---

### Task 1: Search helper module (pure functions)

**Files:**
- Create: `apps/courses/search.py`
- Test: `tests/test_course_search.py` (new file)

- [ ] **Step 1: Write failing tests for the pure helpers**

Create `tests/test_course_search.py`:

```python
"""
Course-wide lesson search tests.
Pure helpers (snippet, transcript timestamp) + ORM search + API action.
"""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.courses.models import Course, CourseCategory, Enrollment
from apps.modules.models import Module
from apps.lessons.models import Lesson


# ── Pure helpers (no DB) ───────────────────────────────────────────

class TestBuildSnippet:
    def test_wraps_hit_in_mark_and_escapes_html(self):
        from apps.courses.search import build_snippet
        text = '<script>alert(1)</script> learn python today'
        out = build_snippet(text, 'python')
        assert '<mark>python</mark>' in out
        assert '<script>' not in out          # escaped
        assert '&lt;script&gt;' in out

    def test_window_and_ellipses(self):
        from apps.courses.search import build_snippet
        text = ('a' * 200) + ' needle ' + ('b' * 200)
        out = build_snippet(text, 'needle')
        assert out.startswith('…') and out.endswith('…')
        assert '<mark>needle</mark>' in out
        assert len(out) < 400

    def test_case_insensitive(self):
        from apps.courses.search import build_snippet
        out = build_snippet('Learn PYTHON now', 'python')
        assert '<mark>PYTHON</mark>' in out


class TestTranscriptTimestamp:
    def test_plain_cue_lines(self):
        from apps.courses.search import transcript_timestamp
        t = "00:05 Welcome to the course\n01:12 Variables are boxes\n02:00 Loops"
        assert transcript_timestamp(t, 'variables') == 72

    def test_hours_cue(self):
        from apps.courses.search import transcript_timestamp
        t = "1:02:03 Deep dive section"
        assert transcript_timestamp(t, 'deep dive') == 3723

    def test_webvtt_cue(self):
        from apps.courses.search import transcript_timestamp
        t = ("WEBVTT\n\n00:00:05.000 --> 00:00:10.000\nWelcome everyone\n\n"
             "00:01:12.000 --> 00:01:20.000\nVariables are boxes\n")
        assert transcript_timestamp(t, 'variables') == 72

    def test_no_match_returns_none(self):
        from apps.courses.search import transcript_timestamp
        assert transcript_timestamp("00:05 Welcome", 'zzz') is None
        assert transcript_timestamp('', 'zzz') is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_search.py -q`
Expected: FAIL / ERROR with `ModuleNotFoundError: No module named 'apps.courses.search'` (or ImportError) on every test.

- [ ] **Step 3: Implement the helper module**

Create `apps/courses/search.py`:

```python
"""
Course-wide lesson search.
Single icontains ORM pass + Python ranking/snippeting (per-course datasets
are small; portable across SQLite dev and Postgres prod).
"""
import re

from django.db.models import Q
from django.utils.html import escape

SNIPPET_RADIUS = 60
MAX_RESULTS = 50

# Ranking: first matching field by priority decides the score.
FIELD_WEIGHTS = [('title', 3), ('summary', 2), ('content', 1), ('transcript', 1)]

# "[hh:]mm:ss text" cue line (Phase 1 transcript convention)
_CUE_LINE = re.compile(r'^(?:(\d+):)?(\d{1,2}):(\d{2})(?:\.\d+)?\s+(.+)$')
# WebVTT timestamp line: "00:01:12.000 --> 00:01:20.000"
_VTT_TS = re.compile(r'^(?:(\d+):)?(\d{1,2}):(\d{2})(?:\.\d+)?\s*-->')


def _to_seconds(h, m, s):
    return int(h or 0) * 3600 + int(m) * 60 + int(s)


def transcript_timestamp(transcript, query):
    """Seconds of the first transcript cue whose text contains query, else None."""
    q = (query or '').lower()
    if not q:
        return None
    current = None
    for line in (transcript or '').splitlines():
        line = line.strip()
        if not line:
            continue
        m = _VTT_TS.match(line)
        if m:  # VTT timing line — remember time, text follows on later lines
            current = _to_seconds(m.group(1), m.group(2), m.group(3))
            continue
        m = _CUE_LINE.match(line)
        if m:  # plain cue: time + text on one line
            current = _to_seconds(m.group(1), m.group(2), m.group(3))
            if q in m.group(4).lower():
                return current
            continue
        if current is not None and q in line.lower():
            return current
    return None


def build_snippet(text, query, radius=SNIPPET_RADIUS):
    """~120-char excerpt around the first hit. Escape FIRST, then <mark> the
    query — the escaping order is the XSS guard (frontend renders via x-html)."""
    if not text:
        return ''
    idx = text.lower().find(query.lower())
    if idx == -1:
        idx = 0
    start = max(0, idx - radius)
    end = min(len(text), idx + len(query) + radius)
    out = escape(text[start:end])
    marked = re.compile(re.escape(escape(query)), re.IGNORECASE)
    out = marked.sub(lambda m: '<mark>' + m.group(0) + '</mark>', out)
    if start > 0:
        out = '…' + out
    if end < len(text):
        out = out + '…'
    return out


def search_course_lessons(course, query):
    """Ranked search over a course's published+active lessons.
    Returns a list of plain dicts (the API response payload)."""
    from apps.lessons.models import Lesson

    q = query.strip()
    lessons = (
        Lesson.objects
        .filter(module__course=course, is_active=True, is_published=True)
        .filter(Q(title__icontains=q) | Q(summary__icontains=q) |
                Q(content__icontains=q) | Q(transcript__icontains=q) |
                Q(module__title__icontains=q))
        .select_related('module')
        .order_by('module__order', 'order')
    )

    ql = q.lower()
    results = []
    for lesson in lessons:
        score, field, source = 1, 'module', lesson.title  # module-title-only hit
        for name, weight in FIELD_WEIGHTS:
            value = getattr(lesson, name) or ''
            if ql in value.lower():
                score, field, source = weight, name, value
                break
        ts = transcript_timestamp(lesson.transcript, q) if field == 'transcript' else None
        snippet = build_snippet(source, q) if field != 'module' else escape(lesson.title)
        results.append({
            'lesson_id': str(lesson.id),
            'title': lesson.title,
            'content_type': lesson.content_type,
            'module_title': lesson.module.title,
            'field': field,
            'snippet': snippet,
            'timestamp_seconds': ts,
            '_rank': (-score, lesson.module.order, lesson.order),
        })

    results.sort(key=lambda r: r['_rank'])
    for r in results:
        del r['_rank']
    return results[:MAX_RESULTS]
```

- [ ] **Step 4: Run the pure-helper tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_search.py -q`
Expected: 8 passed.

- [ ] **Step 5: Checkpoint** — `venv/Scripts/python.exe -m pytest -q` → full suite still green (185 total expected).

---

### Task 2: ORM search + API action

**Files:**
- Modify: `apps/courses/views.py` (CourseViewSet, `get_permissions` ~line 48, new action after `progress` ~line 144)
- Test: `tests/test_course_search.py` (append)

- [ ] **Step 1: Write failing ORM + API tests**

Append to `tests/test_course_search.py`:

```python
# ── ORM search + API ───────────────────────────────────────────────

@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def teacher_user():
    return User.objects.create_user(
        email='teacher@passmark.online', password='teacher123',
        first_name='Teacher', last_name='User', role='teacher', status='active',
    )


@pytest.fixture
def student_user():
    return User.objects.create_user(
        email='student@passmark.online', password='student123',
        first_name='Student', last_name='User', role='student', status='active',
    )


@pytest.fixture
def outsider_user():
    return User.objects.create_user(
        email='outsider@passmark.online', password='outsider123',
        first_name='Out', last_name='Sider', role='student', status='active',
    )


@pytest.fixture
def search_course(teacher_user, student_user):
    category = CourseCategory.objects.create(name='Programming', slug='programming')
    course = Course.objects.create(
        title='Python Basics', slug='python-basics',
        description='Learn Python', instructor=teacher_user,
        category=category, status='published', level='beginner',
    )
    module = Module.objects.create(course=course, title='Loops Module', slug='loops', order=1)
    Lesson.objects.create(  # title hit (weight 3)
        module=module, title='Generators explained', slug='generators', order=1,
        content_type=Lesson.TYPE_TEXT, content='Iteration tools.',
        is_active=True, is_published=True,
    )
    Lesson.objects.create(  # content hit (weight 1)
        module=module, title='Functions', slug='functions', order=2,
        content_type=Lesson.TYPE_TEXT,
        content='How generators work: a generator function uses yield.',
        is_active=True, is_published=True,
    )
    Lesson.objects.create(  # transcript hit with timestamp
        module=module, title='Video intro', slug='video-intro', order=3,
        content_type=Lesson.TYPE_VIDEO,
        transcript='00:05 Welcome\n01:30 Generators are lazy iterables',
        is_active=True, is_published=True,
    )
    Lesson.objects.create(  # UNPUBLISHED — must never appear
        module=module, title='Generators secret draft', slug='draft', order=4,
        content_type=Lesson.TYPE_TEXT, is_active=True, is_published=False,
    )
    Enrollment.objects.create(student=student_user, course=course, status='active')
    return course


@pytest.mark.django_db
class TestSearchCourseLessons:
    def test_ranking_title_beats_content_beats_module(self, search_course):
        from apps.courses.search import search_course_lessons
        results = search_course_lessons(search_course, 'generators')
        titles = [r['title'] for r in results]
        assert titles[0] == 'Generators explained'          # title hit first
        assert 'Generators secret draft' not in titles      # unpublished excluded
        fields = {r['title']: r['field'] for r in results}
        assert fields['Functions'] == 'content'
        assert fields['Video intro'] == 'transcript'

    def test_transcript_hit_carries_timestamp(self, search_course):
        from apps.courses.search import search_course_lessons
        results = search_course_lessons(search_course, 'lazy iterables')
        assert len(results) == 1
        assert results[0]['timestamp_seconds'] == 90

    def test_module_title_match_returns_lessons(self, search_course):
        from apps.courses.search import search_course_lessons
        results = search_course_lessons(search_course, 'Loops Module')
        assert len(results) == 3      # all published lessons of the module
        assert all(r['field'] == 'module' for r in results)


@pytest.mark.django_db
class TestCourseSearchAPI:
    URL = '/api/v1/courses/python-basics/search/'

    def test_enrolled_student_can_search(self, api_client, student_user, search_course):
        api_client.force_authenticate(student_user)
        r = api_client.get(self.URL, {'q': 'generators'})
        assert r.status_code == 200
        assert r.data['count'] == 3
        assert '<mark>' in r.data['results'][0]['snippet']

    def test_unenrolled_student_403(self, api_client, outsider_user, search_course):
        api_client.force_authenticate(outsider_user)
        r = api_client.get(self.URL, {'q': 'generators'})
        assert r.status_code == 403

    def test_instructor_can_search(self, api_client, teacher_user, search_course):
        api_client.force_authenticate(teacher_user)
        r = api_client.get(self.URL, {'q': 'generators'})
        assert r.status_code == 200

    def test_short_query_400(self, api_client, student_user, search_course):
        api_client.force_authenticate(student_user)
        r = api_client.get(self.URL, {'q': 'g'})
        assert r.status_code == 400

    def test_anonymous_401(self, api_client, search_course):
        r = api_client.get(self.URL, {'q': 'generators'})
        assert r.status_code in (401, 403)

    def test_snippet_escapes_injected_html(self, api_client, student_user, search_course):
        lesson = Lesson.objects.get(slug='functions')
        lesson.content = '<img src=x onerror=alert(1)> generator trick'
        lesson.save()
        api_client.force_authenticate(student_user)
        r = api_client.get(self.URL, {'q': 'generator trick'})
        hit = [x for x in r.data['results'] if x['title'] == 'Functions'][0]
        assert '<img' not in hit['snippet']
        assert '&lt;img' in hit['snippet']
```

- [ ] **Step 2: Run to verify the API tests fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_search.py -q`
Expected: the `TestSearchCourseLessons` tests PASS (helper exists from Task 1); every `TestCourseSearchAPI` test FAILS with 404 (route doesn't exist yet — DRF returns 404 for unknown actions).

- [ ] **Step 3: Add the `search` action to CourseViewSet**

In `apps/courses/views.py`:

(a) Add to imports (top of file, after the existing `from .serializers import ...` block):

```python
from .search import search_course_lessons
```

(b) In `get_permissions` (line ~48), add a branch before the final `return [AllowAny()]`:

```python
        elif self.action == 'search':
            return [IsAuthenticated(), IsActiveUser()]
```

(c) Add the action after the `progress` action (after line ~144):

```python
    @action(detail=True, methods=['get'])
    def search(self, request, slug=None):
        """Search this course's lessons (title/summary/content/transcript)."""
        course = self.get_object()
        q = (request.query_params.get('q') or '').strip()
        if len(q) < 2:
            return Response(
                {'detail': 'Enter at least 2 characters.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        if not user.has_role_or_above('teacher'):
            enrolled = course.enrollments.filter(
                student=user, status='active'
            ).exists()
            if not enrolled:
                return Response(
                    {'detail': 'Enroll in this course to search it.'},
                    status=status.HTTP_403_FORBIDDEN,
                )

        results = search_course_lessons(course, q)
        return Response({'query': q, 'count': len(results), 'results': results})
```

- [ ] **Step 4: Run the file's tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_course_search.py -q`
Expected: all pass (18 — Task 1 landed 9 pure tests after review fixes; this task adds 9).

- [ ] **Step 5: Checkpoint** — `venv/Scripts/python.exe -m pytest -q` → full suite green.

---

### Task 3: Workspace sidebar search panel + seek plumbing (player.js + player.html)

**Files:**
- Modify: `static/js/lessons/player.js` (lessonPlayer factory, line ~115; `init()` line ~141; `navigateTo` line ~190)
- Modify: `templates/lessons/player.html` (sidebar `.lpn-full` block, lines ~537–586; `player.js` script tag `?v=7` → `?v=8`)

No pytest here (pure frontend); verified by Task 6's Playwright script. Steps are still bite-sized.

- [ ] **Step 1: Add search state + methods to `lessonPlayer()`**

In `static/js/lessons/player.js`, inside the object returned by `lessonPlayer()` (after the SPA-navigation state block, line ~139), add state:

```js
    /* course search (sidebar panel) */
    searchOpen: false, sQuery: '', sResults: null, sLoading: false,
    _sDebounce: null, _sAbort: null,
```

After the `onNavKey` method (line ~275), add the methods:

```js
    /* ── Course search ── */
    openSearch() {
      this.searchOpen = true;
      this.navOpen = true;
      this.$nextTick(() => {
        const el = document.getElementById('lpn-search-input');
        if (el) el.focus();
      });
    },
    closeSearch() {
      this.searchOpen = false; this.sQuery = ''; this.sResults = null;
      this.sLoading = false;
      if (this._sAbort) this._sAbort.abort();
    },
    onSearchInput() {
      clearTimeout(this._sDebounce);
      const q = this.sQuery.trim();
      if (q.length < 2) { this.sResults = null; this.sLoading = false; return; }
      this._sDebounce = setTimeout(() => this.runSearch(q), 300);
    },
    async runSearch(q) {
      if (!this.lesson.course_slug) return;
      if (!navigator.onLine) { this.sResults = { offline: true, results: [] }; return; }
      if (this._sAbort) this._sAbort.abort();
      this._sAbort = new AbortController();
      this.sLoading = true;
      try {
        const r = await Auth.apiFetch(
          '/api/v1/courses/' + this.lesson.course_slug + '/search/?q=' + encodeURIComponent(q),
          { signal: this._sAbort.signal });
        this.sResults = (r && r.ok) ? await r.json() : { results: [], error: true };
      } catch (e) {
        if (e.name === 'AbortError') return;     // superseded — keep spinner state
        this.sResults = { results: [], error: true };
      }
      this.sLoading = false;
    },
    gotoResult(res) {
      const seekTo = res.timestamp_seconds != null ? res.timestamp_seconds : null;
      if (res.lesson_id === this.lessonId) {
        if (seekTo != null) this._applySeek(seekTo);
      } else {
        this.navigateTo(res.lesson_id, seekTo != null ? { seekTo } : {});
      }
      if (window.innerWidth <= 900) this.navOpen = false;
    },
    // Media mounts async after a lesson swap — retry until the player exists.
    _applySeek(t, tries = 0) {
      const el = window.LessonMedia.el;
      if (el && document.body.contains(el)) {
        window.LessonMedia.seek(t);
        return;
      }
      if (tries < 25) setTimeout(() => this._applySeek(t, tries + 1), 200);
    },
```

**Note:** check that `Auth.apiFetch` (defined in `templates/base.html`) passes its second argument through to `fetch` — it does for `method`/`body` (chat uses it); `signal` rides along in the same options object. If it turns out to swallow unknown options, pass the signal anyway and verify aborts work in Task 6.

- [ ] **Step 2: Wire seek into `navigateTo` and initial page load**

(a) In `navigateTo` (line ~190), after the line `window.dispatchEvent(new CustomEvent('lesson-changed'));` (line ~241), add:

```js
      if (opts.seekTo != null) this._applySeek(opts.seekTo);
```

(b) In `init()` (line ~141), after `this.prefetchAdjacent();` (line ~161), add:

```js
      // Deep-link seek (?t=SECONDS) from course-page search results
      const t0 = parseInt(new URLSearchParams(window.location.search).get('t') || '', 10);
      if (!isNaN(t0) && t0 >= 0) this._applySeek(t0);
      // Ctrl+K palette action opens the sidebar search panel
      window.addEventListener('open-course-search', () => this.openSearch());
```

- [ ] **Step 3: Add the search UI to the sidebar in `player.html`**

(a) In the `lpn-header` div (line ~539), after the collapse button (line ~548), add a search toggle:

```html
      <button @click="searchOpen ? closeSearch() : openSearch()" class="lpn-collapse"
              title="Search this course" aria-label="Search this course"
              style="right:34px">
        <svg style="width:13px;height:13px" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.35-4.35"/></svg>
      </button>
```

(Check the `.lpn-collapse` CSS rule in the same file: if it is absolutely positioned, the inline `right:34px` offsets the new button beside it; if it is inline-flex in normal flow, drop the `style` attribute.)

(b) Wrap the existing outline content — the `<!-- Module sections -->` `<template x-for="(mod, mi) in modules">` block AND the loading skeleton div (lines ~556–584) — in:

```html
    <div x-show="!searchOpen">
      ...existing module sections template + loading skeleton, unchanged...
    </div>
```

(c) Immediately after that wrapper (still inside `.lpn-full`), add the panel:

```html
    <!-- Course search panel (replaces the outline while open) -->
    <div x-show="searchOpen" x-cloak style="padding:10px">
      <div style="display:flex; align-items:center; gap:6px; margin-bottom:10px">
        <input id="lpn-search-input" type="search" x-model="sQuery" @input="onSearchInput()"
               @keydown.escape.stop="closeSearch()"
               placeholder="Search this course…" aria-label="Search this course"
               style="flex:1; min-width:0; background:var(--t-surf2); border:1px solid var(--t-border);
                      border-radius:6px; padding:6px 9px; font-size:12px; color:var(--t-text); outline:none" />
        <button @click="closeSearch()" class="lpn-collapse" title="Close search"
                aria-label="Close search" style="position:static">✕</button>
      </div>

      <div x-show="sLoading" style="font-size:11px; color:var(--t-muted); padding:6px 2px">Searching…</div>

      <div x-show="!sLoading && sResults && sResults.offline"
           style="font-size:11.5px; color:var(--t-muted2); padding:6px 2px">
        Search needs a connection.
      </div>

      <div x-show="!sLoading && sResults && !sResults.offline && (sResults.results || []).length === 0"
           style="font-size:11.5px; color:var(--t-muted2); padding:6px 2px">
        <span x-show="!sResults || !sResults.error">No results for “<span x-text="sQuery"></span>”.</span>
        <span x-show="sResults && sResults.error">Search failed — try again.</span>
      </div>

      <template x-for="(res, ri) in (sResults && sResults.results) || []" :key="res.lesson_id + '-' + ri">
        <div>
          <!-- module header row whenever the module changes -->
          <div x-show="ri === 0 || sResults.results[ri-1].module_title !== res.module_title"
               style="font-size:10px; font-weight:700; letter-spacing:.06em; text-transform:uppercase;
                      color:var(--t-muted); padding:8px 2px 3px" x-text="res.module_title"></div>
          <a :href="'/lessons/' + res.lesson_id + '/'" @click.prevent="gotoResult(res)"
             style="display:block; padding:7px 8px; border-radius:6px; text-decoration:none"
             onmouseover="this.style.background='var(--t-surf2)'" onmouseout="this.style.background=''">
            <div style="display:flex; align-items:center; gap:6px">
              <span style="font-size:12px; font-weight:600; color:var(--t-text); flex:1; min-width:0;
                           white-space:nowrap; overflow:hidden; text-overflow:ellipsis" x-text="res.title"></span>
              <span x-show="res.timestamp_seconds != null"
                    style="font-size:10px; font-family:Consolas,monospace; color:#1d4ed8"
                    x-text="Math.floor(res.timestamp_seconds/60) + ':' + String(res.timestamp_seconds%60).padStart(2,'0')"></span>
            </div>
            <div style="font-size:11px; color:var(--t-muted2); margin-top:2px; line-height:1.45;
                        display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden"
                 x-html="res.snippet"></div>
          </a>
        </div>
      </template>
    </div>
```

(`x-html` on the snippet is safe because the server escaped the text before inserting `<mark>` — Task 1's `build_snippet` contract, locked by the XSS pytest.)

(d) Add a `<mark>` style to the page's `<style>` block (line ~508, before `</style>`):

```css
.lpn-full mark { background:rgba(29,78,216,.18); color:inherit; border-radius:2px; padding:0 1px; }
```

- [ ] **Step 4: Bump the cache-buster**

In `templates/lessons/player.html`, find the script include containing `js/lessons/player.js?v=7` and change to `?v=8`.

- [ ] **Step 5: Quick syntax check** — run `venv/Scripts/python.exe -m pytest tests/test_pages.py -q` (template renders without syntax errors). Expected: pass. Full visual verification happens in Task 6.

---

### Task 4: Course detail page search box

**Files:**
- Modify: `templates/courses/detail.html` (curriculum card header line ~104; Alpine data object — state next to `totalLessons` getter line ~306)

- [ ] **Step 1: Add search state + methods to the page's Alpine data**

In `templates/courses/detail.html`, inside the page's Alpine data object (immediately before the `totalLessons` getter at line ~306), add:

```js
    /* curriculum search */
    csQuery: '', csResults: null, csLoading: false, _csDebounce: null,

    onCsInput() {
      clearTimeout(this._csDebounce);
      const q = this.csQuery.trim();
      if (q.length < 2) { this.csResults = null; this.csLoading = false; return; }
      this._csDebounce = setTimeout(() => this.runCsSearch(q), 300);
    },
    async runCsSearch(q) {
      if (!navigator.onLine) { this.csResults = { offline: true, results: [] }; return; }
      this.csLoading = true;
      try {
        const r = await Auth.apiFetch(
          '/api/v1/courses/' + this.course.slug + '/search/?q=' + encodeURIComponent(q));
        this.csResults = (r && r.ok) ? await r.json() : { results: [], error: true };
      } catch { this.csResults = { results: [], error: true }; }
      this.csLoading = false;
    },
    csHref(res) {
      let url = '/lessons/' + res.lesson_id + '/';
      if (res.timestamp_seconds != null) url += '?t=' + res.timestamp_seconds;
      return url;
    },
```

Also add inside the component's `init()` (or equivalent load function — locate where `this.course` is first set, line ~335 area):

```js
      window.addEventListener('open-course-search', () => {
        const el = document.getElementById('course-search-input');
        if (el) { el.scrollIntoView({ block: 'center' }); el.focus(); }
      });
```

- [ ] **Step 2: Add the search box + results to the curriculum card**

In the curriculum card (`id="modules"`, line ~104), directly under the header row containing "Course Curriculum" (line ~106-108), add:

```html
        <!-- Search this course -->
        <div class="px-5 pb-4">
          <input id="course-search-input" type="search" x-model="csQuery" @input="onCsInput()"
                 placeholder="Search lessons in this course…" aria-label="Search lessons in this course"
                 class="w-full bg-canvas border border-border rounded px-3 py-2 text-sm outline-none focus:border-sky" />

          <div x-show="csLoading" class="text-xs text-muted2 mt-2">Searching…</div>
          <div x-show="!csLoading && csResults && csResults.offline" class="text-xs text-muted2 mt-2">
            Search needs a connection.
          </div>
          <div x-show="!csLoading && csResults && !csResults.offline && (csResults.results || []).length === 0"
               class="text-xs text-muted2 mt-2">
            No results for “<span x-text="csQuery"></span>”.
          </div>

          <div x-show="csResults && (csResults.results || []).length > 0" class="mt-2 space-y-1">
            <template x-for="res in (csResults && csResults.results) || []" :key="res.lesson_id">
              <a :href="csHref(res)" class="block px-3 py-2 rounded border border-border hover:bg-canvas">
                <div class="flex items-center gap-2">
                  <span class="text-sm font-semibold truncate" x-text="res.title"></span>
                  <span class="text-[10px] text-muted2 uppercase tracking-wide" x-text="res.module_title"></span>
                  <span x-show="res.timestamp_seconds != null" class="text-[10px] font-mono text-sky ml-auto"
                        x-text="Math.floor(res.timestamp_seconds/60) + ':' + String(res.timestamp_seconds%60).padStart(2,'0')"></span>
                </div>
                <div class="text-xs text-muted2 mt-0.5" x-html="res.snippet"></div>
              </a>
            </template>
          </div>
        </div>
```

(Match the utility-class vocabulary already used in this file — `bg-surface`, `border-border`, `text-muted2`, etc. If a class like `bg-canvas` or `text-sky` isn't present elsewhere in the file, swap for the file's equivalent: read neighboring markup and reuse its tokens. DESIGN_SYSTEM.md is the arbiter.)

- [ ] **Step 3: Smoke check** — `venv/Scripts/python.exe -m pytest tests/test_pages.py -q` → pass.

---

### Task 5: Ctrl+K palette action

**Files:**
- Modify: `templates/partials/command_palette.html` (`get actions()`, line ~99)

- [ ] **Step 1: Add the contextual action**

In `get actions()` (line ~99), add as the FIRST array entry (so it ranks at the top when relevant):

```js
          ...((window.__lesson || /^\/courses\/[^/]+\/$/.test(location.pathname)) ? [{
            label: 'Search in this course',
            act: () => window.dispatchEvent(new CustomEvent('open-course-search')),
          }] : []),
```

Both listeners already exist after Tasks 3–4 (lesson workspace opens its sidebar panel; course page focuses its box). The palette's own `act()` runner closes the palette after running an action — verify that behavior exists in this file (look for where `act` is invoked); if it doesn't auto-close, append `this.open = false;` to match the other actions' UX.

- [ ] **Step 2: Smoke check** — `venv/Scripts/python.exe -m pytest tests/test_pages.py -q` → pass.

---

### Task 6: Playwright smoke test `search_verify.py` + full verification

**Files:**
- Create: `search_verify.py` (repo root — sibling of `spa_verify.py`, `ws_verify.py`)

- [ ] **Step 1: Kill orphan servers, start a fresh one**

```powershell
Get-NetTCPConnection -LocalPort 8002 -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
```

Then start (background): `venv/Scripts/python.exe manage.py runserver 8002 --settings=config.settings.development --noreload`

- [ ] **Step 2: Write `search_verify.py`**

**First open `spa_verify.py` and copy its harness verbatim** — login helper (admin@passmark.online / Admin@12345), console-error capture, UTF-8 stdout reconfigure (cp1254 console chokes on ✓/✕), check-counter pattern. Keep the same structure and replace the checks with:

```python
"""
Course search smoke test. Server must be running on :8002.
Reuses the spa_verify.py harness (login, console capture, check()).
Checks:
 1. Workspace sidebar search button exists on a lesson page
 2. Panel opens, input focused
 3. Typing a known seeded term returns results (uses the seeded demo
    video lesson 55beef03's transcript — fetch its text via API first
    and search its first >4-char word, so the test is data-driven)
 4. Result snippet contains <mark>
 5. Clicking a result swaps the lesson WITHOUT full reload
    (set window.__navProbe = 1 before click; assert it survives)
 6. A transcript-timestamped result on a video lesson seeks the player
    (assert video.currentTime > 0 within 6s)
 7. Esc closes the panel, outline returns
 8. Course detail page search box returns results; result href carries ?t=
 9. Ctrl+K palette lists 'Search in this course' on a lesson page
10. No console errors anywhere
"""
```

Implement each numbered check with the harness's `check(name, bool)` helper. For check 3's data-driven term: `GET /api/v1/lessons/55beef03.../` via `page.request` (or fall back to fetching the lesson list and picking any video lesson with a transcript).

- [ ] **Step 3: Run it**

Run: `venv/Scripts/python.exe search_verify.py`
Expected: `10/10 ok` (or however many granular checks the harness counts), zero console errors. Debug failures via screenshots saved to `shots/` (harness convention).

- [ ] **Step 4: Full regression sweep**

```
venv/Scripts/python.exe -m pytest -q                 # expect 195 passed (177 + 18 new)
venv/Scripts/python.exe ws_sweep.py                  # expect 42/42
venv/Scripts/python.exe page_sweep.py                # expect 22/22
venv/Scripts/python.exe spa_verify.py                # expect 20/20
```

All green = workstream 1 done.

- [ ] **Step 5: Stop the dev server** (find and stop the background process; verify port 8002 is free).

---

## Self-review notes (already applied)

- Spec §1 coverage: backend action ✓ (T2), helper+ranking+snippets+timestamps ✓ (T1), workspace panel outside remount ✓ (sidebar is outside `wsKey`, T3), `navigateTo` seekTo ✓ (T3), course page + `?t=` deep link ✓ (T4 + T3 Step 2b), palette ✓ (T5), pytest matrix ✓ (T1/T2), `search_verify.py` ✓ (T6).
- Deviation from spec, intentional: no `CourseSearchResultSerializer` (plain dicts; see header note).
- Type consistency: `timestamp_seconds` (API) ↔ `res.timestamp_seconds` (frontend); `opts.seekTo` ↔ `_applySeek`; `open-course-search` event name used in T3/T4/T5 identically.
