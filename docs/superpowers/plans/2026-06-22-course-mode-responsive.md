# Course Mode — Responsive Distraction-Free Layout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an auto-activated, distraction-free "Course Mode" learning shell — full-bleed single-column on mobile (hides nav/sidebar/chrome), slim-top-bar + collapsed-sidebar on desktop — with AI/Chat kept reachable and a keyboard-aware sticky composer.

**Architecture:** Pure shell + CSS + JS. A reactive `courseMode` flag on the existing `appShell()` (Alpine, on `<html>`) drives a `course-mode` class; `static/css/mobile.css` does the breakpoint-scoped chrome-hiding; a tiny `AlKeyboard` helper publishes `--al-kb` so sticky composers ride above the on-screen keyboard. No backend, no models, no routes.

**Tech Stack:** Django 5 templates, Alpine.js, hand-rolled CSS tokens (`var(--t-*)`), Playwright (Python) verify scripts.

## Global Constraints

- **No git repo** — every "commit" step is replaced by a verify-script checkpoint. Never run git.
- Dev server **caches templates** — RESTART runserver after ANY `base.html`/template edit: `venv/Scripts/python.exe manage.py runserver <port> --noreload`. Static JS/CSS is fresh via `?v=`, but **bump `mobile.css?v=`** in `base.html` on every `mobile.css` edit.
- Mobile breakpoint is **1023px** (`@media (max-width:1023px)`); desktop is `≥1024px`. This is `window.AlViewport`'s boundary.
- Course-mode sidebar collapse is **visual only** — never call `savePref()` for it (don't clobber the user's global sidebar preference), exactly like the existing `_learnPath` rule.
- Reuse existing tokens (`--t-surface`, `--t-border`, `--t-text`, `--t-muted2`, `--t-shadow-pop`). No new theme, deps, models, or routes.
- Learning routes are defined by the existing `appShell._learnPath(path)`: `/lessons/…`, `/courses/<slug>/`, `/studio/…`, `/labs/…`, `/present/…`.
- Session opt-out key: `sessionStorage['al-course-mode-off'] === '1'` means "user exited course mode this session."

## File Structure

- `templates/base.html` — `appShell()` gets `courseMode` + `onLearnPath` state, `_refreshCourseMode()`/`exitCourseMode()`/`enterCourseMode()` methods, `course-mode` in the `<html>` `:class` binding, the exit pill + re-enter button markup, pill CSS, and the `AlKeyboard` IIFE. Bump `mobile.css?v=`.
- `static/css/mobile.css` — new course-mode chrome-hiding block (mobile), FAB override, overflow-x guards, `.al-kb-sticky`, `.al-surface-card`, message overflow rules.
- `templates/chat/index.html` — add `al-kb-sticky` to the composer wrapper.
- `templates/ai_tutor/chat.html` — add `al-kb-sticky` to the composer wrapper, `al-surface-card` to the messages area.
- `tmp/course_mode_verify.py` — NEW Playwright verification (mobile + desktop).
- `tmp/mobile_verify.py` — reconcile ONE assertion (lesson FAB is intentionally visible under course mode).

---

### Task 1: Course Mode shell state & activation

**Files:**
- Modify: `templates/base.html` (the `<html>` `:class` binding line ~3; `appShell()` state near line ~1549; methods near `toggleFocusMode` line ~1568; `init()` near line ~1637)

**Interfaces:**
- Consumes: existing `appShell._learnPath(path)`, `window.AlViewport.isMobile`.
- Produces: reactive `courseMode` (bool) and `onLearnPath` (bool) on `appShell`; methods `_refreshCourseMode()`, `exitCourseMode()`, `enterCourseMode()`; `course-mode` class on `<html>` when active.

- [ ] **Step 1: Add the `courseMode` + `onLearnPath` state**

In `templates/base.html`, find (near line 1549):

```js
      focusMode: false,
```

Add immediately after it:

```js
      courseMode: false,
      onLearnPath: false,
```

- [ ] **Step 2: Add `course-mode` to the `<html>` class binding**

Find (line ~3):

```html
      :class="(sidebarCollapsed ? 'sidebar-collapsed ' : '') + (contextOpen ? 'context-open ' : '') + (focusMode ? 'focus-mode' : '')"
```

Replace with:

```html
      :class="(sidebarCollapsed ? 'sidebar-collapsed ' : '') + (contextOpen ? 'context-open ' : '') + (focusMode ? 'focus-mode ' : '') + (courseMode ? 'course-mode' : '')"
```

(Note the added trailing space after `focus-mode ` so both classes can coexist.)

- [ ] **Step 3: Add the course-mode methods**

Find (near line 1568):

```js
      toggleFocusMode() {
        this.focusMode = !this.focusMode;
      },
```

Add immediately after it:

```js
      // Course Mode: focused, distraction-free learning shell. Auto-on on
      // learning routes unless the user exited this session. Visual-only — never
      // persists the sidebar collapse (don't clobber the global preference).
      _refreshCourseMode() {
        this.onLearnPath = this._learnPath(location.pathname);
        this.courseMode = this.onLearnPath
          && sessionStorage.getItem('al-course-mode-off') !== '1';
        if (this.courseMode && window.AlViewport && window.AlViewport.isMobile)
          this.sidebarCollapsed = true;
      },
      exitCourseMode() {
        sessionStorage.setItem('al-course-mode-off', '1');
        this.courseMode = false;
      },
      enterCourseMode() {
        sessionStorage.removeItem('al-course-mode-off');
        this._refreshCourseMode();
      },
```

- [ ] **Step 4: Call `_refreshCourseMode()` from `init()`**

Find the learn-path sidebar block in `init()` (near line 1637):

```js
        // Learning mode: collapse the global app nav to maximize learning space.
        // Visual-only (no savePref) so the user's global sidebar preference is untouched.
        if (this._learnPath(window.location.pathname) && window.innerWidth >= 1024 &&
            sessionStorage.getItem('al-learn-sidebar-user') === null) {
          this.sidebarCollapsed = true;
        }
```

Add immediately after that closing `}`:

```js
        // Course Mode evaluation (mobile hides chrome via CSS; desktop keeps the
        // top bar and just collapses the sidebar above).
        this._refreshCourseMode();
```

- [ ] **Step 5: Restart server and verify the class applies**

Restart runserver, then run this one-off check (replace `<LESSON>` with a real lesson id from the DB):

```bash
venv/Scripts/python.exe - <<'PY'
from playwright.sync_api import sync_playwright
import json, urllib.request
BASE='http://127.0.0.1:8031'
def api(p,d=None,t=None):
    h={'Content-Type':'application/json'}
    if t:h['Authorization']='Bearer '+t
    b=json.dumps(d).encode() if d else None
    return json.loads(urllib.request.urlopen(urllib.request.Request(BASE+p,data=b,headers=h,method='POST' if d else 'GET')).read())
tok=api('/api/v1/auth/login/',{'email':'student.demo@passmark.test','password':'Student@12345'})
with sync_playwright() as p:
    b=p.chromium.launch(headless=True)
    c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    pg=c.new_page(); pg.goto(BASE+'/login/')
    pg.evaluate(f"()=>{{localStorage.setItem('access_token',{tok['access']!r});localStorage.setItem('refresh_token',{tok['refresh']!r});}}")
    pg.goto(BASE+'/courses/'); pg.wait_for_timeout(1500)
    slug=pg.evaluate("()=>{const a=document.querySelector('a[href^=\"/courses/\"][href$=\"/\"]');return a?a.getAttribute('href'):null;}")
    print('slug-href',slug)
    pg.goto(BASE+slug); pg.wait_for_timeout(1500)
    print('course-mode on course page:', pg.evaluate("()=>document.documentElement.classList.contains('course-mode')"))
    b.close()
PY
```

Expected: `course-mode on course page: True`.

- [ ] **Step 6: Checkpoint commit-equivalent**

No git. Record: course-mode class present on a learning page at mobile width. Proceed.

---

### Task 2: Exit pill + re-enter button

**Files:**
- Modify: `templates/base.html` (pill/button markup near the focus-exit button line ~1227; pill CSS near `#al-focus-exit` line ~576; top-nav re-enter button near line ~800)

**Interfaces:**
- Consumes: `courseMode`, `onLearnPath`, `exitCourseMode()`, `enterCourseMode()` (Task 1).
- Produces: `#al-coursemode-exit` floating pill (mobile, while active); a top-bar "Course mode" re-enter button (shown when `onLearnPath && !courseMode`).

- [ ] **Step 1: Add the exit pill markup**

In `templates/base.html`, find the focus-mode exit button (line ~1227):

```html
<!-- Focus mode exit -->
<button id="al-focus-exit" @click="toggleFocusMode()" aria-label="Exit focus mode">
  <svg class="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M6 18L18 6M6 6l12 12"/></svg>
  Exit focus <span class="pal-kbd">Esc</span>
</button>
```

Add immediately after it:

```html
<!-- Course mode exit (mobile: the only chrome shown while course mode is active) -->
<button id="al-coursemode-exit" x-show="courseMode" x-cloak @click="exitCourseMode()" aria-label="Exit course mode">
  <svg class="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M6 18L18 6M6 6l12 12"/></svg>
  Exit
</button>
```

- [ ] **Step 2: Add the exit pill CSS**

Find the focus-exit pill CSS (near line 576):

```css
    #al-focus-exit {
      display: none;
      position: fixed; top: 12px; right: 12px; z-index: 10002;
```

Add a new rule block immediately before `#al-focus-exit {` (so it lives in the same `<style>`):

```css
    #al-coursemode-exit {
      display: none;
      position: fixed; right: 12px;
      top: calc(12px + env(safe-area-inset-top));
      z-index: 471; align-items: center; gap: 6px;
      min-height: 40px; padding: 7px 13px; border-radius: 999px;
      font-size: 13px; font-weight: 600;
      background: var(--t-surface); color: var(--t-text);
      border: 1px solid var(--t-border); box-shadow: var(--t-shadow-pop);
    }
    @media (max-width: 1023px) {
      html.course-mode #al-coursemode-exit { display: inline-flex; }
    }
```

(Desktop keeps its top bar, so the floating pill is mobile-only; `x-show="courseMode"` plus this media query means it renders only when both conditions hold.)

- [ ] **Step 3: Add the top-bar re-enter button**

Find the sidebar toggle button in the top nav (line ~795-800):

```html
  <!-- Sidebar toggle (hamburger on mobile, collapse on desktop) -->
  <button @click="toggleSidebar()" aria-label="Toggle navigation sidebar" data-tip="Collapse / expand menu"
          class="w-8 h-8 rounded-lg flex items-center justify-center text-muted hover:text-text hover:bg-surf2 transition-colors shrink-0">
    <svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
      <path d="M4 6h16M4 12h16M4 18h16"/>
    </svg>
  </button>
```

Add immediately after that closing `</button>`:

```html
  <!-- Re-enter course mode (learning pages, when the user has exited it) -->
  <button x-show="onLearnPath && !courseMode" x-cloak @click="enterCourseMode()"
          aria-label="Enter course mode" data-tip="Focused course mode"
          class="w-8 h-8 rounded-lg flex items-center justify-center text-muted hover:text-text hover:bg-surf2 transition-colors shrink-0">
    <svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 016.5 17H20M4 19.5A2.5 2.5 0 006.5 22H20V2H6.5A2.5 2.5 0 004 4.5v15z"/></svg>
  </button>
```

- [ ] **Step 4: Restart server and verify pill + re-enter behavior**

Restart runserver, then run (replace `<COURSE>` discovery as in Task 1 Step 5):

```bash
venv/Scripts/python.exe - <<'PY'
from playwright.sync_api import sync_playwright
import json, urllib.request
BASE='http://127.0.0.1:8031'
def api(p,d=None,t=None):
    h={'Content-Type':'application/json'}
    if t:h['Authorization']='Bearer '+t
    b=json.dumps(d).encode() if d else None
    return json.loads(urllib.request.urlopen(urllib.request.Request(BASE+p,data=b,headers=h,method='POST' if d else 'GET')).read())
tok=api('/api/v1/auth/login/',{'email':'student.demo@passmark.test','password':'Student@12345'})
with sync_playwright() as p:
    b=p.chromium.launch(headless=True)
    c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    pg=c.new_page(); pg.goto(BASE+'/login/')
    pg.evaluate(f"()=>{{localStorage.setItem('access_token',{tok['access']!r});localStorage.setItem('refresh_token',{tok['refresh']!r});}}")
    pg.goto(BASE+'/courses/'); pg.wait_for_timeout(1500)
    slug=pg.evaluate("()=>{const a=document.querySelector('a[href^=\"/courses/\"][href$=\"/\"]');return a?a.getAttribute('href'):null;}")
    pg.goto(BASE+slug); pg.wait_for_timeout(1500)
    print('pill visible:', pg.locator('#al-coursemode-exit').is_visible())
    pg.locator('#al-coursemode-exit').click(); pg.wait_for_timeout(400)
    print('course-mode after exit:', pg.evaluate("()=>document.documentElement.classList.contains('course-mode')"))
    print('session flag:', pg.evaluate("()=>sessionStorage.getItem('al-course-mode-off')"))
    print('re-enter btn visible:', pg.locator('[aria-label=\"Enter course mode\"]').is_visible())
    b.close()
PY
```

Expected: `pill visible: True`, `course-mode after exit: False`, `session flag: 1`, `re-enter btn visible: True`.

- [ ] **Step 5: Checkpoint**

Record results. Proceed.

---

### Task 3: Mobile chrome-hiding CSS

**Files:**
- Modify: `static/css/mobile.css` (append a course-mode block); `templates/base.html` (bump `mobile.css?v=`)

**Interfaces:**
- Consumes: `html.course-mode` class (Task 1); existing ids `#al-main`, `#al-sidebar`, `#al-bottomnav`, `#al-context`, `#al-float`, `nav[aria-label="Primary"]`, `.lp-wrap`, `body[data-no-fab]`.
- Produces: full-bleed single-column mobile course view; FAB kept visible; zero horizontal overflow.

- [ ] **Step 1: Append the course-mode chrome-hiding block to `mobile.css`**

At the end of `static/css/mobile.css`, append:

```css
/* ── Course Mode: distraction-free learning shell ─────────────────
   html.course-mode is auto-set on learning routes. Mobile hides all chrome
   for a full-bleed, single-column view and keeps AI/Chat reachable via the
   FAB. Desktop is unchanged (top bar stays; sidebar collapse is driven by the
   JS sidebar-collapsed flag, not by this block). */
@media (max-width: 1023px) {
  html.course-mode nav[aria-label="Primary"],
  html.course-mode #al-sidebar,
  html.course-mode #al-bottomnav,
  html.course-mode #al-context,
  html.course-mode footer { display: none !important; }

  html.course-mode #al-main {
    padding: 0 !important;
    min-height: 100dvh;
    padding-bottom: env(safe-area-inset-bottom) !important;
    overflow-x: hidden;
    max-width: 100%;
  }
  html.course-mode .lp-wrap,
  html.course-mode #al-main .al-page { overflow-x: hidden; max-width: 100%; }

  /* Keep course content single-column. */
  html.course-mode #al-main .lp-content { display: block; }

  /* Keep AI/Chat reachable: re-show the FAB even where data-no-fab is set,
     and lift it above any lesson bottom bar + safe area. */
  html.course-mode body[data-no-fab] #al-float,
  html.course-mode #al-float {
    display: flex !important;
    bottom: calc(16px + env(safe-area-inset-bottom));
  }
}
```

- [ ] **Step 2: Bump the stylesheet version**

In `templates/base.html`, find the mobile.css link (currently `mobile.css?v=3`) and bump it to `?v=4`.

- [ ] **Step 3: Restart server and verify chrome-hiding + FAB + overflow**

Restart runserver, then run:

```bash
venv/Scripts/python.exe - <<'PY'
from playwright.sync_api import sync_playwright
import json, urllib.request
BASE='http://127.0.0.1:8031'
def api(p,d=None,t=None):
    h={'Content-Type':'application/json'}
    if t:h['Authorization']='Bearer '+t
    b=json.dumps(d).encode() if d else None
    return json.loads(urllib.request.urlopen(urllib.request.Request(BASE+p,data=b,headers=h,method='POST' if d else 'GET')).read())
tok=api('/api/v1/auth/login/',{'email':'student.demo@passmark.test','password':'Student@12345'})
def vis(pg,sel):
    return pg.evaluate("(s)=>{const e=document.querySelector(s);if(!e)return false;const r=e.getBoundingClientRect();const st=getComputedStyle(e);return st.display!=='none'&&st.visibility!=='hidden'&&r.height>0;}",sel)
with sync_playwright() as p:
    b=p.chromium.launch(headless=True)
    c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    pg=c.new_page(); pg.goto(BASE+'/login/')
    pg.evaluate(f"()=>{{localStorage.setItem('access_token',{tok['access']!r});localStorage.setItem('refresh_token',{tok['refresh']!r});}}")
    pg.goto(BASE+'/courses/'); pg.wait_for_timeout(1500)
    slug=pg.evaluate("()=>{const a=document.querySelector('a[href^=\"/courses/\"][href$=\"/\"]');return a?a.getAttribute('href'):null;}")
    pg.goto(BASE+slug); pg.wait_for_timeout(2000)
    print('topnav visible:', vis(pg,'nav[aria-label=\"Primary\"]'))   # expect False
    print('sidebar visible:', vis(pg,'#al-sidebar'))                  # expect False
    print('bottomnav visible:', vis(pg,'#al-bottomnav'))              # expect False
    print('FAB visible:', vis(pg,'#al-float'))                        # expect True
    ov=pg.evaluate("()=>document.documentElement.scrollWidth-document.documentElement.clientWidth")
    print('horizontal overflow px:', ov)                             # expect <= 1
    b.close()
PY
```

Expected: topnav/sidebar/bottomnav `False`, FAB `True`, overflow `<= 1`.

- [ ] **Step 4: Checkpoint** — record results. Proceed.

---

### Task 4: Keyboard-aware composer + chat/AI surface polish

**Files:**
- Modify: `templates/base.html` (add `AlKeyboard` IIFE after the `AlViewport` IIFE near line 1324); `static/css/mobile.css` (add `.al-kb-sticky`, `.al-surface-card`, message overflow rules; bump `?v=5`); `templates/chat/index.html` (composer line ~548); `templates/ai_tutor/chat.html` (composer line ~226, messages area line ~147)

**Interfaces:**
- Consumes: `window.visualViewport` (with fallback).
- Produces: `window.AlKeyboard.refresh()`; CSS var `--al-kb` on `<html>`; classes `.al-kb-sticky`, `.al-surface-card` applied to composers/message areas.

- [ ] **Step 1: Add the `AlKeyboard` helper**

In `templates/base.html`, find the end of the `AlViewport` IIFE (line ~1324):

```js
    if (mq.addEventListener) mq.addEventListener('change', onChange);
    else if (mq.addListener) mq.addListener(onChange); // older Safari
  })();
```

Add immediately after it:

```js
  /* ── Keyboard-aware composer: publish --al-kb (px the on-screen keyboard
        occupies) so sticky inputs ride above it on mobile. No-op fallback
        when visualViewport is unavailable. ─────────────────────────────── */
  (function () {
    var vv = window.visualViewport;
    function setKb() {
      var kb = 0;
      if (vv) kb = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
      document.documentElement.style.setProperty('--al-kb', kb + 'px');
    }
    if (vv) {
      vv.addEventListener('resize', setKb);
      vv.addEventListener('scroll', setKb);
    }
    setKb();
    window.AlKeyboard = { refresh: setKb };
  })();
```

- [ ] **Step 2: Add composer/surface CSS to `mobile.css`**

At the end of `static/css/mobile.css`, append:

```css
/* ── Keyboard-aware sticky composer + chat/AI surface polish ──────── */
@media (max-width: 1023px) {
  /* Sticky composer rides above the on-screen keyboard + safe area. */
  .al-kb-sticky {
    position: sticky; bottom: 0; z-index: 2;
    padding-bottom: calc(var(--al-kb, 0px) + env(safe-area-inset-bottom)) !important;
    background: var(--t-surface);
  }
  /* Subtle card surface behind a message area for separation. */
  .al-surface-card {
    background: var(--t-surface);
    border: 1px solid var(--t-border);
    border-radius: 12px;
  }
  /* No horizontal overflow from long words / code in messages. */
  .al-msg-in, .al-msg-in *, #chat-messages, #chat-messages * {
    overflow-wrap: anywhere; word-break: break-word; max-width: 100%;
  }
  .al-msg-in pre, .al-msg-in code, #chat-messages pre, #chat-messages code {
    overflow-x: auto; max-width: 100%;
  }
}
```

- [ ] **Step 3: Bump the stylesheet version**

In `templates/base.html`, bump `mobile.css?v=4` → `?v=5`.

- [ ] **Step 4: Add `al-kb-sticky` to the chat composer**

In `templates/chat/index.html`, find (line ~548):

```html
          <!-- composer -->
          <div class="border-t border-border p-3 shrink-0 al-safe-b">
```

Replace the `<div>` line with:

```html
          <div class="border-t border-border p-3 shrink-0 al-safe-b al-kb-sticky">
```

- [ ] **Step 5: Add `al-kb-sticky` to the AI composer and `al-surface-card` to the AI messages area**

In `templates/ai_tutor/chat.html`, find the messages area (line ~147):

```html
  <div class="flex-1 overflow-y-auto px-4 sm:px-6 py-6 space-y-4" id="chat-messages" x-ref="messages">
```

Replace with:

```html
  <div class="flex-1 overflow-y-auto px-4 sm:px-6 py-6 space-y-4 al-surface-card" id="chat-messages" x-ref="messages">
```

Then find the composer form (line ~226):

```html
    <form @submit.prevent="send()" class="flex items-end gap-3">
```

Replace with:

```html
    <form @submit.prevent="send()" class="flex items-end gap-3 al-kb-sticky">
```

- [ ] **Step 6: Restart server and verify keyboard offset + surface**

Restart runserver, then run:

```bash
venv/Scripts/python.exe - <<'PY'
from playwright.sync_api import sync_playwright
import json, urllib.request
BASE='http://127.0.0.1:8031'
def api(p,d=None,t=None):
    h={'Content-Type':'application/json'}
    if t:h['Authorization']='Bearer '+t
    b=json.dumps(d).encode() if d else None
    return json.loads(urllib.request.urlopen(urllib.request.Request(BASE+p,data=b,headers=h,method='POST' if d else 'GET')).read())
tok=api('/api/v1/auth/login/',{'email':'student.demo@passmark.test','password':'Student@12345'})
with sync_playwright() as p:
    b=p.chromium.launch(headless=True)
    c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    pg=c.new_page(); pg.goto(BASE+'/login/')
    pg.evaluate(f"()=>{{localStorage.setItem('access_token',{tok['access']!r});localStorage.setItem('refresh_token',{tok['refresh']!r});}}")
    pg.goto(BASE+'/ai-tutor/'); pg.wait_for_timeout(2000)
    # --al-kb exists and is 0 with no keyboard
    kb0=pg.evaluate("()=>getComputedStyle(document.documentElement).getPropertyValue('--al-kb').trim()")
    print('--al-kb baseline:', kb0)            # expect '0px'
    # composer sticky bottom resolves
    sticky=pg.evaluate("()=>{const e=document.querySelector('.al-kb-sticky');return e?getComputedStyle(e).position:'none';}")
    print('composer position:', sticky)        # expect 'sticky'
    card=pg.evaluate("()=>{const e=document.getElementById('chat-messages');return e?getComputedStyle(e).borderStyle:'none';}")
    print('messages card border:', card)       # expect 'solid'
    b.close()
PY
```

Expected: `--al-kb baseline: 0px`, `composer position: sticky`, `messages card border: solid`.

- [ ] **Step 7: Checkpoint** — record results. Proceed.

---

### Task 5: Full verification + regression reconciliation

**Files:**
- Create: `tmp/course_mode_verify.py`
- Modify: `tmp/mobile_verify.py` (reconcile the lesson-FAB assertion)

**Interfaces:**
- Consumes: everything from Tasks 1-4.
- Produces: a green `course_mode_verify.py`; updated `mobile_verify.py` that reflects course-mode FAB visibility.

- [ ] **Step 1: Write `tmp/course_mode_verify.py`**

Create `tmp/course_mode_verify.py`:

```python
"""Course Mode verification: mobile chrome-hiding + FAB + overflow + exit/re-enter,
plus desktop (top bar stays, sidebar collapsed). Run with the dev server up.

  venv/Scripts/python.exe manage.py runserver 8031 --noreload   # in another shell
  venv/Scripts/python.exe tmp/course_mode_verify.py
"""
import json, os, urllib.request
from playwright.sync_api import sync_playwright

BASE = os.environ.get('BASE', 'http://127.0.0.1:8031')
EMAIL = 'student.demo@passmark.test'
PASSWORD = 'Student@12345'

passed = failed = 0
def check(name, ok, extra=''):
    global passed, failed
    if ok: passed += 1; print(f'  PASS  {name}')
    else:  failed += 1; print(f'  FAIL  {name}  {extra}')

def api(path, data=None, token=None):
    h = {'Content-Type': 'application/json'}
    if token: h['Authorization'] = 'Bearer ' + token
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, headers=h,
                                 method='POST' if data is not None else 'GET')
    return json.loads(urllib.request.urlopen(req).read())

tok = api('/api/v1/auth/login/', {'email': EMAIL, 'password': PASSWORD})

VIS = """(s)=>{const e=document.querySelector(s);if(!e)return false;
  const r=e.getBoundingClientRect();const st=getComputedStyle(e);
  return st.display!=='none'&&st.visibility!=='hidden'&&r.height>0;}"""

def set_auth(pg):
    pg.goto(BASE + '/login/')
    pg.evaluate(f"()=>{{localStorage.setItem('access_token',{tok['access']!r});"
                f"localStorage.setItem('refresh_token',{tok['refresh']!r});}}")

def discover_slug(pg):
    pg.goto(BASE + '/courses/'); pg.wait_for_timeout(1500)
    return pg.evaluate("()=>{const a=document.querySelector("
                       "'a[href^=\"/courses/\"][href$=\"/\"]');"
                       "return a?a.getAttribute('href'):null;}")

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # ── Mobile ────────────────────────────────────────────────────
    print('\n[mobile 390x844]')
    ctx = browser.new_context(viewport={'width': 390, 'height': 844},
                              device_scale_factor=2, is_mobile=True, has_touch=True)
    pg = ctx.new_page(); set_auth(pg)
    slug = discover_slug(pg); print('  slug =', slug)
    pg.goto(BASE + slug); pg.wait_for_timeout(2000)

    check('course-mode class on course page',
          pg.evaluate("()=>document.documentElement.classList.contains('course-mode')"))
    check('top nav hidden', not pg.evaluate(VIS, 'nav[aria-label="Primary"]'))
    check('sidebar hidden', not pg.evaluate(VIS, '#al-sidebar'))
    check('bottom nav hidden', not pg.evaluate(VIS, '#al-bottomnav'))
    check('FAB still visible (AI/Chat reachable)', pg.evaluate(VIS, '#al-float'))
    ov = pg.evaluate("()=>document.documentElement.scrollWidth-document.documentElement.clientWidth")
    check('zero horizontal overflow', ov <= 1, f'overflow={ov}')
    check('exit pill visible', pg.evaluate(VIS, '#al-coursemode-exit'))

    # exit → chrome returns + session flag
    pg.locator('#al-coursemode-exit').click(); pg.wait_for_timeout(500)
    check('course-mode cleared after exit',
          not pg.evaluate("()=>document.documentElement.classList.contains('course-mode')"))
    check('top nav back after exit', pg.evaluate(VIS, 'nav[aria-label="Primary"]'))
    check('session flag set', pg.evaluate("()=>sessionStorage.getItem('al-course-mode-off')") == '1')
    check('re-enter button visible', pg.evaluate(VIS, '[aria-label="Enter course mode"]'))

    # reload honors the session opt-out
    pg.reload(); pg.wait_for_timeout(1500)
    check('still exited after reload (session honored)',
          not pg.evaluate("()=>document.documentElement.classList.contains('course-mode')"))

    # re-enter restores course mode
    pg.locator('[aria-label="Enter course mode"]').click(); pg.wait_for_timeout(500)
    check('re-enter restores course mode',
          pg.evaluate("()=>document.documentElement.classList.contains('course-mode')"))

    # keyboard offset var present (baseline 0)
    pg.goto(BASE + '/ai-tutor/'); pg.wait_for_timeout(1800)
    kb = pg.evaluate("()=>getComputedStyle(document.documentElement).getPropertyValue('--al-kb').trim()")
    check('--al-kb published (baseline)', kb.endswith('px'), f'val={kb!r}')
    ctx.close()

    # ── Desktop ───────────────────────────────────────────────────
    print('\n[desktop 1280x800]')
    ctx = browser.new_context(viewport={'width': 1280, 'height': 800})
    pg = ctx.new_page(); set_auth(pg)
    pg.goto(BASE + slug); pg.wait_for_timeout(2000)
    check('course-mode class on desktop too',
          pg.evaluate("()=>document.documentElement.classList.contains('course-mode')"))
    check('desktop top bar still visible', pg.evaluate(VIS, 'nav[aria-label="Primary"]'))
    check('desktop sidebar collapsed',
          pg.evaluate("()=>document.documentElement.classList.contains('sidebar-collapsed')"))
    ov = pg.evaluate("()=>document.documentElement.scrollWidth-document.documentElement.clientWidth")
    check('desktop zero horizontal overflow', ov <= 1, f'overflow={ov}')
    ctx.close()

    browser.close()

print(f'\n=== {passed} passed, {failed} failed ===')
raise SystemExit(1 if failed else 0)
```

- [ ] **Step 2: Run `course_mode_verify.py`**

Restart runserver first (if templates changed), then:

Run: `venv/Scripts/python.exe tmp/course_mode_verify.py`
Expected: all checks PASS, exit 0.

- [ ] **Step 3: Reconcile `mobile_verify.py` lesson-FAB assertion**

`mobile_verify.py` asserts the FAB is hidden on the lesson page (it sets `data-no-fab`). Under course mode the FAB is intentionally re-shown. Open `tmp/mobile_verify.py`, find the lesson block (near line 71-74) that checks the FAB is hidden, and update it: the lesson page DOES set `data-no-fab` (keep that assertion), but the FAB is now expected **visible** because course-mode overrides the suppression. Change the FAB-hidden expectation on the lesson surface to assert the FAB is visible AND `data-no-fab` is still present, with a comment referencing the course-mode override. (The chat-page FAB-hidden assertion stays as-is — `/chat/` is not a learning route, so course mode does not apply there.)

- [ ] **Step 4: Run the regression suites**

Run each with the server up:

```bash
venv/Scripts/python.exe tmp/mobile_verify.py
venv/Scripts/python.exe ws_verify.py
venv/Scripts/python.exe page_sweep.py
venv/Scripts/python.exe chat_window_verify.py
venv/Scripts/python.exe ai_tutor_verify.py
```

Expected: `mobile_verify` green (with the reconciled lesson-FAB assertion), `ws_verify` 26/26, `page_sweep` 24/25 (the 1 = the pre-existing intended 403 on `g-course-dbg`), `chat_window_verify` 25/25, `ai_tutor_verify` 45/45.

- [ ] **Step 5: Checkpoint + memory**

Record final tallies. Update `mobile_first_remediation.md` (or add a sibling `course_mode.md`) memory entry documenting the feature, and add a one-line pointer to `MEMORY.md`.

---

## Self-Review

**Spec coverage:**
- Hide sidebar/global nav/non-essential panels → Task 3 (mobile hides nav/sidebar/context/bottomnav/footer; desktop collapse via Task 1).
- Hide/collapse chat + AI list panels by default → already the default (`sidebarOpen:false`, `showHistory:false`); verified implicitly (no regression). No new work needed — documented in spec Non-Goals/§3.
- Strict overflow-x hidden → Task 3 (`#al-main`, `.lp-wrap`, `.al-page`) + Task 4 (message-level guards).
- Single-column on small devices → Task 3 (`#al-main .lp-content { display:block }` + full-bleed `#al-main`).
- Card surface behind chat/AI → Task 4 (`.al-surface-card` on AI messages area).
- Sticky bottom input always visible → Task 4 (`.al-kb-sticky` on both composers).
- Input above keyboard / safe-area → Task 4 (`AlKeyboard` + `--al-kb` + `env(safe-area-inset-bottom)`).
- Distraction-free TikTok-style → Tasks 1-3 combined (auto-on, full-bleed, exit/re-enter).

**Placeholder scan:** none — every code step shows complete code.

**Type/name consistency:** `courseMode`/`onLearnPath`/`_refreshCourseMode`/`exitCourseMode`/`enterCourseMode` defined in Task 1 and consumed in Task 2 markup; `course-mode` class produced in Task 1, consumed by CSS in Tasks 2-3; `--al-kb` produced in Task 4 Step 1, consumed in Task 4 Step 2; `.al-kb-sticky`/`.al-surface-card` defined in Task 4 Step 2, applied in Steps 4-5; `#al-coursemode-exit` defined Task 2 Step 1, styled Step 2, asserted Task 5.

**Adjustments vs spec:** the "collapse list panels by default" requirement needed no code (existing defaults already collapse on mobile) — verified, not re-implemented (YAGNI). This is the only deviation.
