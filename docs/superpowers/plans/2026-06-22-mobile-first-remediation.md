# Mobile-first Remediation & Polish — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the six confirmed mobile defects (FAB collisions, AI-tutor overflow, lesson/quiz header collision, desktop-window pop-outs on phones, chat header crowding, sub-44px tap targets) and add a systematic mobile-first foundation, without regressing desktop.

**Architecture:** A shared foundation layer (`static/css/mobile.css` + a `window.AlViewport` matchMedia helper, both loaded once in `base.html`) carries cross-cutting concerns (44px tap targets, fluid type, safe-area insets, `100dvh`, table→card helper, a reusable `.al-sheet` full-screen mobile sheet, and a declarative FAB-suppression rule). Per-surface template/JS edits then fix each surface, leaning on the foundation. All work is presentation-only (CSS/HTML/JS); no backend changes.

**Tech Stack:** Django templates, Alpine.js, Tailwind CDN, hand-rolled CSS tokens, Playwright (Python) for verification.

## Global Constraints

- **No git repo** in this project (`Is a git repository: false`). Replace every "commit" checkpoint with running `mobile_verify.py` and confirming the target assertions pass. Do **not** run `git`.
- **Touch tap targets:** interactive controls must present a ≥44×44px hit area on touch viewports (`<1024px`). Visual size may stay smaller via an `::after` hit-expander where density matters.
- **Breakpoint:** "mobile" = `max-width: 1023px` (matches the existing shell drawer/bottom-nav breakpoint). Tablet check at 768px.
- **Full-height surfaces** use `100dvh`, never `100vh`.
- **Cache-busting:** every edited `static/...` asset referenced in `base.html` (or a page) must have its `?v=N` query bumped, and the dev server restarted after `.html` edits (this server caches templates).
- **Verification accounts:** `student.demo@passmark.test` / `Student@12345` (seed via `venv\Scripts\python.exe seed_role_accounts.py`). Quiz lesson id `2d946fd4-9a13-4e6c-bc3c-6b261a7948ae`.
- **Server:** run a fresh dedicated instance, e.g. `venv\Scripts\python.exe manage.py runserver 8031 --noreload`; orphan servers on 8000/8001 serve stale templates.
- **Desktop must not regress:** desktop pop-out windows stay draggable/resizable; bubble layout unchanged ≥1024px.

---

## File Structure

- **Create** `static/css/mobile.css` — the mobile-first foundation layer (the only new stylesheet).
- **Modify** `templates/base.html` — load `mobile.css`; add the `AlViewport` helper script; bump `?v=`.
- **Modify** `templates/partials/ai_tutor_window.html` + `templates/partials/chat_window.html` — add the `.al-sheet` mobile override block.
- **Modify** `static/js/ai_tutor.js` + `static/js/chat_window.js` — guard geometry on mobile; clear inline geometry on viewport change; bump `?v=`.
- **Modify** `templates/chat/index.html` — mobile `⋯` header-overflow menu; composer safe-area; mark page as FAB-suppressing.
- **Modify** `templates/lessons/player.html` — reposition the dock pill off the title on mobile; tab edge-fade; mark FAB-suppressing.
- **Create** `tmp/mobile_verify.py` — the Playwright assertion suite (390px + 768px).

---

## Task 1: Foundation layer — `mobile.css` + `AlViewport`

**Files:**
- Create: `static/css/mobile.css`
- Modify: `templates/base.html` (head: add stylesheet link after line 776 `animations.css`; add `AlViewport` script in the global JS block ~line 1309)

**Interfaces:**
- Produces:
  - CSS classes/rules: `.al-sheet`, `.al-table-cards`, `[data-no-fab]` FAB suppression, global 44px touch rule, fluid-type vars, `--al-dvh` usage.
  - JS global `window.AlViewport = { isMobile: boolean, MOBILE_Q: MediaQueryList }` plus a window event `al:viewport-change` (detail `{ isMobile }`) fired on breakpoint cross.

- [ ] **Step 1: Write `static/css/mobile.css`**

```css
/* ════════════════════════════════════════════════════════════════
   Mobile-first foundation layer (loaded once in base.html).
   Mobile rules are the base; desktop layers on via min-width queries.
   Scope: cross-cutting concerns only — per-surface fixes live with
   their surface. Breakpoint: 1023px = the shell drawer/bottom-nav edge.
════════════════════════════════════════════════════════════════ */

/* ── Fluid type tokens (320 → 1920px) ─────────────────────────── */
:root {
  --fs-xs:   clamp(0.70rem, 0.66rem + 0.20vw, 0.78rem);
  --fs-sm:   clamp(0.80rem, 0.75rem + 0.25vw, 0.90rem);
  --fs-base: clamp(0.92rem, 0.86rem + 0.30vw, 1.02rem);
  --fs-lg:   clamp(1.05rem, 0.96rem + 0.45vw, 1.25rem);
  --fs-xl:   clamp(1.30rem, 1.12rem + 0.90vw, 1.80rem);
}

/* ── Touch tap targets (≤1023px): ≥44px hit area ──────────────────
   Icon-dense controls keep their visual size but gain a centered
   invisible 44px hit-expander via ::after, so toolbars don't grow. */
@media (max-width: 1023px) and (pointer: coarse) {
  a, button, [role="button"], input[type="checkbox"], input[type="radio"],
  select, summary {
    position: relative;
  }
  /* default: grow the box itself where it's standalone */
  .al-tap, .al-tap button { min-height: 44px; min-width: 44px; }
  /* hit-expander for compact icon buttons that opt in */
  .al-hit::after {
    content: ""; position: absolute; top: 50%; left: 50%;
    width: 44px; height: 44px; transform: translate(-50%, -50%);
  }
}

/* ── Safe-area helpers (notches / home indicator) ─────────────── */
.al-safe-b { padding-bottom: max(env(safe-area-inset-bottom), 0px); }

/* ── Reusable full-screen mobile sheet ────────────────────────── */
/* Applied to a fixed element to make it a slide-up full-screen sheet
   on mobile. Desktop callers simply don't add the mobile override. */
.al-sheet-mobile {
  position: fixed !important;
  inset: 0 !important;
  left: 0 !important; top: 0 !important; right: 0 !important; bottom: 0 !important;
  width: 100vw !important; height: 100dvh !important;
  max-width: 100vw !important; max-height: 100dvh !important;
  border-radius: 0 !important;
  resize: none !important;
  transform: none !important;
}

/* ── Tables → cards (≤640px) ──────────────────────────────────── */
@media (max-width: 640px) {
  table.al-table-cards thead { position: absolute; width: 1px; height: 1px;
    overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  table.al-table-cards, table.al-table-cards tbody { display: block; width: 100%; }
  table.al-table-cards tr {
    display: block; margin-bottom: 10px; border: 1px solid var(--t-border);
    border-radius: 10px; padding: 6px 10px; background: var(--t-surface);
  }
  table.al-table-cards td {
    display: flex; justify-content: space-between; gap: 12px;
    padding: 5px 0; border: none; text-align: right;
  }
  table.al-table-cards td::before {
    content: attr(data-label); font-weight: 600; color: var(--t-muted2);
    text-align: left;
  }
}

/* ── Context-aware FAB suppression ────────────────────────────────
   A page that owns a sticky bottom UI (chat composer, lesson player)
   sets data-no-fab on <body>; hide the global FAB on mobile there so
   it never covers Send/Cancel/CTA. Desktop keeps it. */
@media (max-width: 1023px) {
  body[data-no-fab] #al-float { display: none !important; }
}
```

- [ ] **Step 2: Load `mobile.css` in `base.html`**

In `templates/base.html`, immediately after the `animations.css` link (currently `static/css/animations.css?v=1` at ~line 776), add:

```html
  <link rel="stylesheet" href="/static/css/mobile.css?v=1" />
```

- [ ] **Step 3: Add the `AlViewport` helper**

In `templates/base.html`, inside the GLOBAL JS `<script>` that begins ~line 1309 (right after `'use strict'` is not present there; just add a new self-contained block at the very top of that script, before the tooltip IIFE):

```javascript
  /* ── Viewport helper: single source of truth for the mobile breakpoint.
        Lets pop-out windows branch desktop-window ↔ mobile-sheet. ──── */
  (function () {
    var mq = window.matchMedia('(max-width: 1023px)');
    window.AlViewport = { MOBILE_Q: mq, isMobile: mq.matches };
    function onChange(e) {
      window.AlViewport.isMobile = e.matches;
      window.dispatchEvent(new CustomEvent('al:viewport-change',
        { detail: { isMobile: e.matches } }));
    }
    if (mq.addEventListener) mq.addEventListener('change', onChange);
    else if (mq.addListener) mq.addListener(onChange); // older Safari
  })();
```

- [ ] **Step 4: Verify it loads (manual smoke)**

Restart the server, then run:

```bash
venv/Scripts/python.exe -c "import urllib.request; h=urllib.request.urlopen('http://localhost:8031/static/css/mobile.css').read(); print('mobile.css bytes:', len(h))"
```

Expected: a non-zero byte count (file served). `AlViewport` is asserted in Task 2.

- [ ] **Step 5: Checkpoint** — no git; this task is verified structurally by Task 2's `AlViewport` assertion. Proceed.

---

## Task 2: Verification harness — `mobile_verify.py`

**Files:**
- Create: `tmp/mobile_verify.py`

**Interfaces:**
- Consumes: `window.AlViewport` (Task 1); the foundation classes.
- Produces: a runnable suite printing `PASS`/`FAIL` per check and a final `N/N` line. Re-run after every later task; later tasks reference specific check names.

- [ ] **Step 1: Write the suite**

```python
"""Mobile-first remediation verification (390px phone + 768px tablet).

Asserts the fixes from docs/superpowers/plans/2026-06-22-mobile-first-remediation.md:
  - zero horizontal overflow on every key surface
  - AlViewport present and correct
  - pop-outs are full-screen sheets on mobile, windows on desktop
  - global FAB hidden on chat + lesson (data-no-fab) on mobile
  - chat composer Send not covered by the FAB
  - lesson header title not overlapped by the dock pill
Run: venv/Scripts/python.exe tmp/mobile_verify.py
"""
import json, os, urllib.request
from playwright.sync_api import sync_playwright

BASE = os.environ.get('BASE', 'http://localhost:8031')
EMAIL, PASSWORD = 'student.demo@passmark.test', 'Student@12345'
QUIZ_LESSON = '2d946fd4-9a13-4e6c-bc3c-6b261a7948ae'

req = urllib.request.Request(BASE + '/api/v1/auth/login/',
    data=json.dumps({'email': EMAIL, 'password': PASSWORD}).encode(),
    headers={'Content-Type': 'application/json'}, method='POST')
tok = json.loads(urllib.request.urlopen(req).read())

results = []
def check(name, ok, detail=''):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ''))

def overflow(page):
    return page.evaluate("()=>document.documentElement.scrollWidth-document.documentElement.clientWidth")

def auth(page):
    page.goto(BASE + '/login/')
    page.evaluate(f"()=>{{localStorage.setItem('access_token',{tok['access']!r});"
                  f"localStorage.setItem('refresh_token',{tok['refresh']!r});}}")

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # ── Phone pass ───────────────────────────────────────────────
    ctx = browser.new_context(viewport={'width': 390, 'height': 844},
                              device_scale_factor=2, is_mobile=True, has_touch=True)
    page = ctx.new_page()
    auth(page)

    # AlViewport
    page.goto(BASE + '/dashboard/'); page.wait_for_timeout(1500)
    av = page.evaluate("()=>window.AlViewport && {m:window.AlViewport.isMobile}")
    check('AlViewport present & mobile=true at 390px', bool(av) and av['m'] is True, str(av))

    # No horizontal overflow on key surfaces
    for name, url in [('dashboard','/dashboard/'), ('courses','/courses/'),
                      ('ai-tutor','/ai-tutor/'), ('chat','/chat/'),
                      ('lesson/quiz', f'/lessons/{QUIZ_LESSON}/')]:
        page.goto(BASE + url)
        try: page.wait_for_load_state('networkidle', timeout=12000)
        except Exception: pass
        page.wait_for_timeout(1800)
        ov = overflow(page)
        check(f'no horizontal overflow: {name}', ov <= 1, f'+{ov}px')

    # Chat: data-no-fab set, FAB hidden, Send not under FAB
    page.goto(BASE + '/chat/'); page.wait_for_timeout(2000)
    nofab = page.evaluate("()=>document.body.hasAttribute('data-no-fab')")
    check('chat sets body[data-no-fab]', nofab)
    fab_hidden = page.evaluate(
        "()=>{const f=document.getElementById('al-float');"
        "return !f|| getComputedStyle(f).display==='none';}")
    check('chat: global FAB hidden on mobile', fab_hidden)

    # Lesson: data-no-fab + dock pill not overlapping the header title
    page.goto(BASE + f'/lessons/{QUIZ_LESSON}/'); page.wait_for_timeout(2500)
    lesson_nofab = page.evaluate("()=>document.body.hasAttribute('data-no-fab')")
    check('lesson sets body[data-no-fab]', lesson_nofab)
    overlap = page.evaluate("""()=>{
      const dock=document.querySelector('.lp-dock');
      const h=document.querySelector('.lp-header h1');
      if(!dock||!h) return 'missing';
      const a=dock.getBoundingClientRect(), b=h.getBoundingClientRect();
      const hit = !(a.right<b.left||a.left>b.right||a.bottom<b.top||a.top>b.bottom);
      return hit ? 'OVERLAP' : 'ok';
    }""")
    check('lesson: dock pill does not overlap title', overlap == 'ok', str(overlap))

    # Pop-outs become full-screen sheets on mobile
    page.goto(BASE + '/dashboard/'); page.wait_for_timeout(1200)
    page.evaluate("()=>window.AlAiTutor && AlAiTutor.open()"); page.wait_for_timeout(1200)
    ai_sheet = page.evaluate("""()=>{const w=document.getElementById('al-ai-win');
      if(!w) return 'missing'; const r=w.getBoundingClientRect();
      return (r.width>=window.innerWidth-2 && r.height>=window.innerHeight-2)?'sheet':'window';}""")
    check('AI pop-out is full-screen sheet on mobile', ai_sheet == 'sheet', str(ai_sheet))
    page.evaluate("()=>window.AlAiTutor && AlAiTutor.close()")
    page.evaluate("()=>window.AlChat && AlChat.open()"); page.wait_for_timeout(1500)
    ch_sheet = page.evaluate("""()=>{const w=document.getElementById('al-chat-win');
      if(!w) return 'missing'; const r=w.getBoundingClientRect();
      return (r.width>=window.innerWidth-2 && r.height>=window.innerHeight-2)?'sheet':'window';}""")
    check('Chat pop-out is full-screen sheet on mobile', ch_sheet == 'sheet', str(ch_sheet))
    ctx.close()

    # ── Desktop regression: pop-outs stay windows ────────────────
    dctx = browser.new_context(viewport={'width': 1440, 'height': 900})
    dpage = dctx.new_page(); auth(dpage)
    dpage.goto(BASE + '/dashboard/'); dpage.wait_for_timeout(1200)
    dpage.evaluate("()=>window.AlAiTutor && AlAiTutor.open()"); dpage.wait_for_timeout(1000)
    ai_win = dpage.evaluate("""()=>{const w=document.getElementById('al-ai-win');
      if(!w) return 'missing'; const r=w.getBoundingClientRect();
      return r.width < window.innerWidth*0.8 ? 'window':'sheet';}""")
    check('desktop: AI pop-out stays a window', ai_win == 'window', str(ai_win))
    dctx.close()

    browser.close()

passed = sum(1 for r in results if r)
print(f"\n{passed}/{len(results)} checks passed")
raise SystemExit(0 if passed == len(results) else 1)
```

- [ ] **Step 2: Run it (expect failures)**

```bash
venv/Scripts/python.exe tmp/mobile_verify.py
```

Expected: `AlViewport` check PASSes (Task 1 done); FAB, pop-out-sheet, dock-overlap, and some overflow checks FAIL. This is the baseline.

- [ ] **Step 3: Checkpoint** — baseline recorded. Proceed.

---

## Task 3: Context-aware FAB suppression

**Files:**
- Modify: `templates/chat/index.html` (root page element, ~line 23)
- Modify: `templates/lessons/player.html` (root wrapper)

**Interfaces:**
- Consumes: `body[data-no-fab]` rule from `mobile.css` (Task 1).
- Produces: `document.body` carries `data-no-fab` while on chat / lesson surfaces.

- [ ] **Step 1: Mark the chat page**

In `templates/chat/index.html`, on the root `x-data="chatApp()"` div (line 23), add an `x-init` that tags the body and cleans up on teardown. Change:

```html
<div x-data="chatApp()" class="al-page {% if request.GET.embed %}py-2{% else %}py-4{% endif %}"
```

to:

```html
<div x-data="chatApp()" class="al-page {% if request.GET.embed %}py-2{% else %}py-4{% endif %}"
     x-init="document.body.setAttribute('data-no-fab','')"
     @beforeunload.window="document.body.removeAttribute('data-no-fab')"
```

(Note: chat is a full page load, so the attribute is naturally dropped on navigation; the `beforeunload` is belt-and-suspenders. Do **not** add it when `request.GET.embed` is set — the embedded chat lives inside the pop-out and has no FAB anyway; harmless but keep it simple by leaving the attribute, since the embed document is the iframe, not the host. Acceptable as-is.)

- [ ] **Step 2: Mark the lesson page**

In `templates/lessons/player.html`, find the outermost element of the page body (the element bearing the lesson player's root `x-data`, the `.lp-wrap` or its parent). Add `x-init` to set `data-no-fab`. Locate the root with:

Run: search the file for the top-level `x-data=` on the player container, then add `x-init="document.body.setAttribute('data-no-fab','')"` to it (merge with any existing `x-init` using `;`).

- [ ] **Step 3: Bump cache + restart**

No static asset changed here (template only). Restart the dev server so the template cache refreshes.

- [ ] **Step 4: Run targeted checks**

```bash
venv/Scripts/python.exe tmp/mobile_verify.py
```

Expected now PASS: `chat sets body[data-no-fab]`, `chat: global FAB hidden on mobile`, `lesson sets body[data-no-fab]`.

- [ ] **Step 5: Checkpoint** — FAB checks green. Proceed.

---

## Task 4: Pop-outs → full-screen sheets on mobile

**Files:**
- Modify: `templates/partials/ai_tutor_window.html` (`<style>` block, after the `#al-ai-win.minimized` rules ~line 22)
- Modify: `templates/partials/chat_window.html` (`<style>` block, after the `#al-chat-win.minimized` rules ~line 26)
- Modify: `static/js/ai_tutor.js` (`restoreGeometry`, `startDrag`, `clampToViewport`, `saveGeometry`; add viewport-change handler in `init`)
- Modify: `static/js/chat_window.js` (same methods)
- Modify: `templates/base.html` (bump `ai_tutor.js?v=8`→`?v=9`, `chat_window.js?v=5`→`?v=6`)

**Interfaces:**
- Consumes: `window.AlViewport.isMobile`, `al:viewport-change` (Task 1).
- Produces: on mobile, `#al-ai-win` / `#al-chat-win` fill the viewport (CSS) with no inline geometry overriding them.

- [ ] **Step 1: AI window — mobile CSS override**

In `templates/partials/ai_tutor_window.html`, after the `#al-ai-win.minimized .alai-body { display: none; }` rule (~line 22), add:

```css
  /* Mobile: full-screen sheet, not a draggable window. JS skips applying
     inline geometry below 1024px (see ai_tutor.js), so these win. */
  @media (max-width: 1023px) {
    #al-ai-win {
      inset: 0; left: 0; top: 0; right: 0; bottom: 0;
      width: 100vw; height: 100dvh;
      max-width: 100vw; max-height: 100dvh;
      border-radius: 0; resize: none;
    }
    #al-ai-win .alai-bar { cursor: default; }
    #al-ai-win .alai-body { padding-bottom: env(safe-area-inset-bottom); }
  }
```

- [ ] **Step 2: Chat window — mobile CSS override**

In `templates/partials/chat_window.html`, after `#al-chat-win.minimized .alch-body { display: none; }` (~line 26), add:

```css
  @media (max-width: 1023px) {
    #al-chat-win {
      inset: 0; left: 0; top: 0; right: 0; bottom: 0;
      width: 100vw; height: 100dvh;
      max-width: 100vw; max-height: 100dvh;
      border-radius: 0; resize: none;
    }
    #al-chat-win .alch-bar { cursor: default; }
  }
```

- [ ] **Step 3: Guard geometry in `ai_tutor.js`**

In `static/js/ai_tutor.js`, add a one-line guard at the top of each geometry method so inline styles are never written on mobile (which would beat the CSS):

`restoreGeometry()` — after `const win = this.$refs.win; if (!win) return;` insert:
```javascript
        if (window.AlViewport && AlViewport.isMobile) { this._clearGeom(win); return; }
```

`startDrag(e)` — make the first line:
```javascript
        if (this.maximized || (window.AlViewport && AlViewport.isMobile)) return;
```

`clampToViewport()` — after `if (!win) return;` insert:
```javascript
        if (window.AlViewport && AlViewport.isMobile) return;
```

`saveGeometry()` — change guard to:
```javascript
        if (!win || this.maximized || (window.AlViewport && AlViewport.isMobile)) return;
```

Add a helper method (next to `restoreGeometry`) that strips any inline geometry so the CSS sheet rules apply cleanly:
```javascript
      _clearGeom(win) {
        win = win || this.$refs.win; if (!win) return;
        ['left','top','right','bottom','width','height'].forEach(p => win.style.removeProperty(p));
      },
```

In `init()`, after the existing `al:ai-change` listener registration, add:
```javascript
        window.addEventListener('al:viewport-change', (e) => {
          if (!this.open) return;
          if (e.detail && e.detail.isMobile) this._clearGeom();
          else this.$nextTick(() => { this.restoreGeometry(); this.clampToViewport(); });
        });
```

- [ ] **Step 4: Guard geometry in `chat_window.js`**

Apply the identical pattern to `static/js/chat_window.js` (`restoreGeometry`, `startDrag`, `clampToViewport`, `saveGeometry`, add `_clearGeom`, and the `al:viewport-change` handler in `init`). Match the existing method bodies there (same shape as the AI window).

- [ ] **Step 5: Bump versions + restart**

In `templates/base.html`: `ai_tutor.js?v=8` → `?v=9`; `chat_window.js?v=5` → `?v=6`. Restart the server.

- [ ] **Step 6: Run checks**

```bash
venv/Scripts/python.exe tmp/mobile_verify.py
```

Expected PASS: `AI pop-out is full-screen sheet on mobile`, `Chat pop-out is full-screen sheet on mobile`, `desktop: AI pop-out stays a window`.

- [ ] **Step 7: Checkpoint** — pop-out checks green. Proceed.

---

## Task 5: Chat surface — header overflow menu + composer safe-area

**Files:**
- Modify: `templates/chat/index.html` (room header action row ~lines 158–185; composer wrapper ~line 523; message action toolbar ~line 260)

**Interfaces:**
- Consumes: foundation tap rules + safe-area helper.
- Produces: a mobile `⋯` menu collapsing the room-header icon row; composer never clipped at the bottom; `mine` message action toolbar never overflows the right edge.

- [ ] **Step 1: Inspect the current header action row**

Read `templates/chat/index.html` lines 150–200 to see the full set of header action buttons (🔍 📌 👥 🖼 🔖 rename ⚑ etc.) and the room-name element that currently truncates to "G..".

- [ ] **Step 2: Add a mobile overflow menu**

Wrap the dense header action buttons so that on mobile (`<lg`) they collapse into a single `⋯` toggle that opens a dropdown listing the same actions, while the room name gets `min-w-0 flex-1 truncate` room to breathe. Concretely:

- Give the action-button container `class="hidden lg:flex items-center gap-1"` so the inline icon row only shows on desktop.
- Add, as a sibling, a mobile-only control:

```html
<div class="relative lg:hidden" x-data="{ hdr:false }">
  <button class="al-hit w-9 h-9 rounded-lg text-muted hover:text-text hover:bg-surf2"
          @click="hdr=!hdr" data-tip="Room actions" aria-label="Room actions" :aria-expanded="hdr">⋯</button>
  <div x-show="hdr" x-cloak @click.outside="hdr=false"
       class="absolute right-0 top-10 z-30 w-52 bg-surface border border-border rounded-xl p-1 shadow-lg">
    <button @click="showSearch=!showSearch; hdr=false"  class="w-full text-left px-3 py-2 rounded-lg text-sm hover:bg-surf2">🔍 Search</button>
    <button @click="showPinned=!showPinned; hdr=false"  class="w-full text-left px-3 py-2 rounded-lg text-sm hover:bg-surf2">📌 Pinned</button>
    <button @click="showMembers=!showMembers; hdr=false" class="w-full text-left px-3 py-2 rounded-lg text-sm hover:bg-surf2">👥 Members</button>
    <button @click="showGallery=!showGallery; hdr=false" class="w-full text-left px-3 py-2 rounded-lg text-sm hover:bg-surf2">🖼 Media</button>
    <button @click="showSaved=!showSaved; hdr=false"    class="w-full text-left px-3 py-2 rounded-lg text-sm hover:bg-surf2">🔖 Saved</button>
  </div>
</div>
```

Map the menu items to the exact state toggles found in Step 1 (use the real `x-on:click` expressions from lines 160–185 — e.g. `showSearch`, `showPinned`, `showMembers`, `showGallery`, `showSaved`, and any moderator-only ones, preserving their `x-show` guards by duplicating the guard on the menu `<button>`). Keep summarize/rename/leave actions in the menu too if present.

- [ ] **Step 3: Composer safe-area + ensure full reach**

The composer wrapper at line 523 is `class="border-t border-border p-3 shrink-0"`. Add the safe-area helper so the last row clears the home indicator:

```html
<div class="border-t border-border p-3 shrink-0 al-safe-b">
```

(The FAB no longer overlaps it — Task 3 hides the FAB on chat. This just protects against the notch.)

- [ ] **Step 4: Keep `mine` message actions on-screen**

At the message action toolbar (line 260), the `mine` branch anchors `right-0`. On a narrow screen the toolbar can still sit fine since the bubble is right-aligned; no change needed unless Step 6 shows clipping. If `mobile_verify` reports overflow on `/chat/`, add `max-w-[90vw] flex-wrap` to the `.msg-actions` container.

- [ ] **Step 5: Restart server**

Template-only change; restart to clear the template cache.

- [ ] **Step 6: Run checks + visual**

```bash
venv/Scripts/python.exe tmp/mobile_verify.py
venv/Scripts/python.exe tmp/mobile_chat2.py   # re-screenshot room-open + recording
```

Expected: `no horizontal overflow: chat` PASS; screenshots show the room name fully readable, a single `⋯` in the header, and Send/Cancel fully visible (no FAB).

- [ ] **Step 7: Checkpoint** — chat checks green. Proceed.

---

## Task 6: Lesson / quiz player — dock pill collision + tab edge-fade

**Files:**
- Modify: `templates/lessons/player.html` (`.lp-dock` mobile rule ~line 47; `.lp-header` ~line 137; `.ws-tabs` ~line 267)

**Interfaces:**
- Consumes: foundation rules.
- Produces: the dock pill no longer overlaps the header title on mobile; tab strip shows a scroll affordance.

- [ ] **Step 1: Move the dock pill off the centered title on mobile**

The mobile rule at line 47–49 currently re-centers the pill at `top:66px`, overlapping the sticky `.lp-header h1`. Change it to right-align and shrink so it clears the title:

```css
@media(max-width:900px){
  .lp-dock { bottom:auto; top:62px; left:auto; right:10px; transform:none; }
}
```

- [ ] **Step 2: Give the header room beside the pill**

So a long title never slides under the right-aligned pill, add right padding to `.lp-header` on mobile. After the `.lp-header { … }` block (line 137–142), add:

```css
@media(max-width:900px){
  .lp-header { padding:10px 14px; }
  .lp-header > .flex-1 { padding-right:96px; } /* clear the top-right dock pill */
}
```

- [ ] **Step 3: Tab strip edge-fade affordance**

`.ws-tabs` already scrolls (`overflow-x:auto`). Add a right-edge fade so it's discoverable. After the `.ws-tabs::-webkit-scrollbar` rule (line 269), add:

```css
.ws-tabs { position:relative;
  -webkit-mask-image:linear-gradient(to right,#000 88%,transparent);
          mask-image:linear-gradient(to right,#000 88%,transparent); }
@media(min-width:1024px){ .ws-tabs{ -webkit-mask-image:none; mask-image:none; } }
```

- [ ] **Step 4: Restart server**

- [ ] **Step 5: Run checks + visual**

```bash
venv/Scripts/python.exe tmp/mobile_verify.py
venv/Scripts/python.exe tmp/mobile_audit2.py   # re-screenshot quiz
```

Expected PASS: `lesson: dock pill does not overlap title`, `no horizontal overflow: lesson/quiz`. Screenshot shows the full "Final Quiz: AI & ML" title and an un-truncated "Mark Complete".

- [ ] **Step 6: Checkpoint** — lesson checks green. Proceed.

---

## Task 7: AI-Tutor page overflow + composer height

**Files:**
- Modify: `templates/ai_tutor/chat.html` (root container line 25; header controls row; messages container)

**Interfaces:**
- Consumes: foundation `100dvh`.
- Produces: zero horizontal overflow on `/ai-tutor/`; header controls wrap; composer textarea tall enough.

- [ ] **Step 1: Pinpoint the overflow source**

Run the audit to get the exact wide element:

```bash
BASE=http://localhost:8031 venv/Scripts/python.exe tmp/mobile_audit.py
```

Read the `wide:` line printed for `ai-tutor` (the +73px element). Likely the controls/header row (model `<select>` + Tools chips) not wrapping, or a fixed `max-w-[170px]` child plus siblings exceeding 390px.

- [ ] **Step 2: Make the header controls wrap + switch to dvh**

Change the root container (line 25) from `h-[calc(100vh-3.5rem)]` to `h-[calc(100dvh-3.5rem)]`. On the header controls row that holds the model select and Tools/History/Voice buttons, ensure it wraps: add `flex-wrap` and `gap-2`, and give the model `<select>` `max-w-[150px] min-w-0` so it shrinks rather than pushing the row wide. Apply `min-w-0` to any `flex-1` children in that row.

- [ ] **Step 3: Composer textarea height**

Locate the composer `<textarea>` near the bottom of `chat.html` (the input row). Ensure it has `rows="1"` with `min-h-[44px]` and `max-h-40 overflow-y-auto` (autogrow) so the placeholder isn't clipped and the control meets the 44px target.

- [ ] **Step 4: Restart server**

- [ ] **Step 5: Run checks**

```bash
venv/Scripts/python.exe tmp/mobile_verify.py
```

Expected PASS: `no horizontal overflow: ai-tutor`.

- [ ] **Step 6: Checkpoint** — ai-tutor green. Proceed.

---

## Task 8: Tables→cards application + full audit + regressions

**Files:**
- Modify: data-table templates that render on mobile (analytics, audit-log, admin-tools) — add `class="al-table-cards"` to the `<table>` and `data-label="…"` to each `<td>`.

**Interfaces:**
- Consumes: `.al-table-cards` (Task 1).

- [ ] **Step 1: Find candidate tables**

Run: search templates for `<table` and identify those reachable by the demo roles (analytics, audit log, admin tools, gradebook). For each, add `al-table-cards` to the `<table>` and a `data-label` attr to every `<td>` matching its column header.

- [ ] **Step 2: Restart server**

- [ ] **Step 3: Full mobile audit (phone + tablet) + screenshots**

```bash
venv/Scripts/python.exe tmp/mobile_verify.py
venv/Scripts/python.exe tmp/mobile_audit.py     # full 19-page sweep, fresh screenshots
```

Expected: `mobile_verify.py` prints `N/N checks passed` (all green); `mobile_audit.py` reports `ok` (≤1px) overflow on every page and a reduced count of sub-44px tap targets.

- [ ] **Step 4: Desktop regression suites**

```bash
venv/Scripts/python.exe chat_window_verify.py
venv/Scripts/python.exe ai_tutor_verify.py
venv/Scripts/python.exe ws_verify.py
venv/Scripts/python.exe page_sweep.py
```

Expected: each suite passes at its known count (chat_window 25/25, ai_tutor 45/45, ws 26/26, page_sweep 25/25). Investigate any drop before declaring done.

- [ ] **Step 5: Final checkpoint** — record the before/after screenshots in `shots/mobile/` and report results to the user.

---

## Self-Review notes

- **Spec coverage:** §A foundation → Task 1; §B AlViewport → Task 1; FAB → Task 3; chat bubbles already exist (spec §4 partially pre-met — only header/composer remain → Task 5); lesson header/tabs → Task 6 (tabs already scroll, so only edge-fade + collision); AI-tutor page → Task 7; pop-out sheets → Task 4; tables→cards + safe-area + fluid type + 44px → Tasks 1 & 8; testing → Task 2 + Task 8.
- **No git:** all commit steps replaced with `mobile_verify.py` checkpoints per Global Constraints.
- **Type/name consistency:** `window.AlViewport.isMobile` and the `_clearGeom` helper are defined in Task 1/Task 4 and consumed consistently; `data-no-fab` rule (Task 1) consumed in Task 3; `.al-sheet-mobile` defined but the pop-out override uses direct `@media` rules in the partials (simpler than toggling a class via JS) — `.al-table-cards`, `.al-safe-b`, `.al-hit` all defined in Task 1 and used in Tasks 5/8.
- **Adjustment vs spec:** the `.al-sheet-mobile` utility class is retained in `mobile.css` for reuse, but pop-outs achieve the sheet via scoped `@media` blocks in their own partials (keeps the geometry-vs-CSS interaction local and avoids a JS class-toggle race). This is the only deviation and is noted here.
```