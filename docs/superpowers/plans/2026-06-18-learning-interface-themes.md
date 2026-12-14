# Course Learning Interface Improvements — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Auto-collapse the app nav in learning mode, harmonize the lesson Course Progress Sidebar with the blue ribbon, and add Children + Elderly accessibility themes applied consistently across all learning surfaces.

**Architecture:** Pure client-side, token-driven. New `[data-theme]` CSS-variable blocks in `base.html` flow through every component that already reads `--t-*` (sidebars, AI Tutor). The lesson player's hardcoded hexes are tokenized so the new themes reach it too. Auto-collapse is Alpine state in `appShell()` guarded by route + session flag so it never clobbers the user's global sidebar preference.

**Tech Stack:** Django templates, Alpine.js, Tailwind (CDN) utility classes, CSS custom properties, Playwright smoke tests (`*_verify.py`).

## Global Constraints

- This repo is **not** a git repository — skip `git commit` steps; use the per-task verification run as the checkpoint instead.
- Theme is client-side only — no new endpoints, models, or migrations.
- Follow the existing token system: palettes are `[data-theme="…"]` blocks defining the `--t-*` set; `setTheme(id)` sets `data-theme` on `<html>` + persists `localStorage['al-theme']`.
- The dev server caches templates — restart `runserver` after `.html` edits before smoke-testing.
- Fresh server needs `venv\Scripts\python.exe` (system Python lacks deps like drf_yasg).
- New palettes must meet WCAG 2.2 AA: body text ≥ 4.5:1, large/UI text ≥ 3:1.
- Default theme `light`; retired ids `dim`/`midnight` remap to `dark` (existing, do not touch).

---

### Task 1: Theme tokens — ribbon token, sidebar tint, Children + Elderly palettes

**Files:**
- Modify: `templates/base.html` (token blocks ~lines 68–138; swatch CSS ~lines 576–578)

**Interfaces:**
- Produces: CSS `--t-ribbon` token on every theme; `[data-theme="children"]` and `[data-theme="elderly"]` blocks; `.theme-dot-children` / `.theme-dot-elderly` swatch classes. Consumed by Task 2 (picker) and Task 3 (lesson player).

- [ ] **Step 1: Add `--t-ribbon` + tint `--t-sidebar-bg` on existing themes**

In the `:root, [data-theme="light"]` block, change `--t-sidebar-bg: #ffffff;` to `--t-sidebar-bg: #f5f8ff;` and add after it:
```css
--t-ribbon: linear-gradient(160deg,#061220 0%,#082038 55%,#0a2d4a 100%);
```
In `[data-theme="dark"]`, change `--t-sidebar-bg: #1b2026;` to `--t-sidebar-bg: #0f1722;` and add:
```css
--t-ribbon: linear-gradient(160deg,#0a0f16 0%,#111a28 55%,#16263e 100%);
```
In `[data-theme="contrast"]`, keep `--t-sidebar-bg: #000000;` and add:
```css
--t-ribbon: #000000;
```

- [ ] **Step 2: Add the Children theme block**

Immediately after the `[data-theme="contrast"] { … }` block, add:
```css
/* Children — bright, engaging, friendly, high contrast */
[data-theme="children"] {
  --t-bg:#eef4ff; --t-surface:#ffffff; --t-surf2:#f3f7ff;
  --t-border:#cdddff; --t-border2:#9ec0ff;
  --t-text:#14213a; --t-muted:#4b5b7a; --t-muted2:#2f3f5e;
  --t-primary:#2563eb; --t-primary-h:#1d4ed8;
  --t-nav-bg:#ffffff; --t-input-bg:#ffffff; --t-sidebar-bg:#eaf2ff;
  --t-scrollbar:#9ec0ff; --t-shadow-pop:var(--elev-2);
  --t-glass:rgba(255,255,255,0.9);
  --grad-primary:linear-gradient(135deg,#2563eb 0%,#7c3aed 100%);
  --grad-slate:linear-gradient(135deg,#2563eb 0%,#06b6d4 100%);
  --t-ribbon:linear-gradient(160deg,#2563eb 0%,#7c3aed 60%,#db2777 100%);
}
/* Softer, friendlier corners for young learners */
[data-theme="children"] .rounded-lg { border-radius:8px !important; }
[data-theme="children"] .rounded-xl,
[data-theme="children"] .rounded-2xl,
[data-theme="children"] .rounded-3xl { border-radius:12px !important; }
```

- [ ] **Step 3: Add the Elderly theme block**

Immediately after the Children block, add:
```css
/* Elderly — soft, low-strain, high contrast, larger type (font bump in JS) */
[data-theme="elderly"] {
  --t-bg:#f4f1ea; --t-surface:#fffefb; --t-surf2:#efece4;
  --t-border:#b9b3a6; --t-border2:#8c8678;
  --t-text:#1a1a17; --t-muted:#46443d; --t-muted2:#2c2b26;
  --t-primary:#1e40af; --t-primary-h:#1b3a9c;
  --t-nav-bg:#fffefb; --t-input-bg:#fffefb; --t-sidebar-bg:#efeae0;
  --t-scrollbar:#8c8678; --t-shadow-pop:var(--elev-2);
  --t-glass:rgba(255,254,251,0.95);
  --grad-primary:linear-gradient(135deg,#1e3a8a 0%,#1e40af 100%);
  --grad-slate:linear-gradient(135deg,#1f2937 0%,#374151 100%);
  --t-ribbon:linear-gradient(160deg,#0f2e5c 0%,#16407e 100%);
}
[data-theme="elderly"] *:focus-visible { outline:3px solid var(--t-primary) !important; outline-offset:2px; }
```

- [ ] **Step 4: Add swatch dots**

After `.theme-dot-contrast { … }` (~line 578) add:
```css
.theme-dot-children { background: linear-gradient(135deg,#2563eb 0%,#7c3aed 55%,#db2777 100%); }
.theme-dot-elderly  { background: #f4f1ea; box-shadow: inset 0 0 0 2px #1e40af; }
```

- [ ] **Step 5: Verify it loads**

Restart the dev server, open any page, and in DevTools run:
```js
document.documentElement.setAttribute('data-theme','children');
getComputedStyle(document.documentElement).getPropertyValue('--t-ribbon');
```
Expected: returns the blue→violet→pink gradient string (non-empty). Repeat for `elderly` → deep-blue gradient. Reset to `light`.

---

### Task 2: Theme picker — Accessibility group + elderly auto-bump

**Files:**
- Modify: `templates/base.html` (dropdown markup ~lines 647–662; Alpine `themes`/`setTheme` ~lines 1153–1218)

**Interfaces:**
- Consumes: `.theme-dot-children` / `.theme-dot-elderly` (Task 1), existing `setFontScale()`, `reduceMotion`.
- Produces: `a11yThemes` array; updated `setTheme()` with elderly bump.

- [ ] **Step 1: Add the `a11yThemes` array**

After the `themes: [ … ]` array (ends ~line 1157), add:
```js
      a11yThemes: [
        { id: 'children', label: 'Children' },
        { id: 'elderly',  label: 'Elderly' },
      ],
```

- [ ] **Step 2: Render the grouped section in the dropdown**

In the picker dropdown, after the closing `</template>` of the existing `x-for="t in themes"` loop (~line 661) and before the closing `</div>` of the dropdown, insert:
```html
      <div class="px-3 py-2 border-t border-b text-[11px] font-semibold uppercase tracking-wider"
           style="border-color: var(--t-border); color: var(--t-muted)">Accessibility</div>
      <template x-for="t in a11yThemes" :key="t.id">
        <button @click="setTheme(t.id); open=false"
                class="w-full flex items-center gap-3 px-3 py-2.5 text-sm text-left hover:bg-surf2 transition-colors"
                style="color: var(--t-text);">
          <div :class="'theme-dot theme-dot-' + t.id + (theme===t.id ? ' active' : '')"></div>
          <span x-text="t.label" class="flex-1 font-medium text-xs"></span>
          <svg x-show="theme===t.id" class="w-3 h-3" style="color: var(--t-primary)" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="3"><path d="M20 6L9 17l-5-5"/></svg>
        </button>
      </template>
```

- [ ] **Step 3: Show the toggle-button icon for the new themes**

The toggle button (~lines 642–644) only has icons for light/dark/contrast, so it shows nothing for children/elderly. Change the light-icon condition from `x-show="theme==='light'"` to:
```html
      <svg x-show="theme==='light' || theme==='children' || theme==='elderly'" class="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>
```

- [ ] **Step 4: Add the elderly auto-bump to `setTheme()`**

Replace the body of `setTheme(id)` (~lines 1214–1218) with:
```js
      setTheme(id) {
        this.theme = id;
        localStorage.setItem('al-theme', id);
        document.documentElement.setAttribute('data-theme', id);
        if (id === 'elderly') {
          if (this.fontScale === 's' || this.fontScale === 'm') this.setFontScale('l');
          this.reduceMotion = true;
          localStorage.setItem('al-motion', 'reduce');
        }
      },
```

- [ ] **Step 5: Verify in the browser**

Restart server. Open the theme dropdown → confirm an "Accessibility" divider with Children + Elderly appears. Click **Elderly** → `<html>` gets `data-theme="elderly"`, `data-fontsize="l"`, `data-motion="reduce"`; text is visibly larger and warm. Click **Children** → bright blue UI. Reload → selection persists. Reset to Light.

---

### Task 3: Tokenize the lesson Course Progress Sidebar

**Files:**
- Modify: `templates/lessons/player.html` (CSS ~lines 60–119)

**Interfaces:**
- Consumes: `--t-ribbon`, `--t-primary` (Task 1).
- Produces: lesson sidebar that reflects the active theme; no JS API change.

- [ ] **Step 1: Ribbon header → token**

Change `.lpn-header { … background:linear-gradient(160deg,#061220 0%,#082038 55%,#0a2d4a 100%); … }` so the `background` line reads:
```css
  background:var(--t-ribbon);
```

- [ ] **Step 2: Progress + label accents → token**

Replace these declarations:
```css
.lpn-prog-fill { height:3px; background:var(--t-primary); border-radius:4px; transition:width .4s; }
.lpn-prog-label{ font-size:10px; font-weight:700; letter-spacing:.1em; color:var(--t-primary);
                 font-family:Consolas,monospace; margin-top:5px; }
.lpn-back:hover { color:var(--t-primary); }
```
(Only the color/background values change from `#1d4ed8`/`rgba(29,78,216,.8)` to `var(--t-primary)`; keep all other properties.)

- [ ] **Step 3: Slim-nav number accents → token**

Replace (~lines 60–62):
```css
.lpn-num:hover { border-color:var(--t-primary); color:var(--t-primary); }
.lpn-num.done { border-color:#15803d; color:#15803d; }
.lpn-num.active { background:var(--t-primary); border-color:var(--t-primary); color:#fff; }
```
(`.done` stays green; only the brand-blue hexes become `var(--t-primary)`.)

- [ ] **Step 4: Lesson-row accents → token**

Replace (~lines 109–118):
```css
.lpn-lesson:hover { background:color-mix(in srgb, var(--t-primary) 6%, transparent); }
.lpn-lesson.active { background:color-mix(in srgb, var(--t-primary) 10%, transparent); }
.lpn-lesson.active .lpn-lesson-title { color:var(--t-primary); font-weight:600; }
```
and the active row-num:
```css
.lpn-lesson.active .lpn-row-num { border-color:var(--t-primary); color:var(--t-primary); }
```

- [ ] **Step 5: Verify across themes**

Restart server, open a lesson (e.g. via the populated course `ai-and-machine-learning-for-beginners`). For each theme (light/dark/contrast/children/elderly): the ribbon header and the panel body share a harmonized tint, the progress bar fill and active-lesson highlight use the theme's primary color, and text stays readable. Confirm `.lpn-num.done` is still green.

---

### Task 4: Auto-collapse global app nav on learning pages

**Files:**
- Modify: `templates/base.html` (`appShell()` `init()` ~lines 1230–1234; `toggleSidebar()`/`toggleCollapse()` ~lines 1289–1302)

**Interfaces:**
- Consumes: existing `sidebarCollapsed`, `savePref()`.
- Produces: route-guarded auto-collapse + `sessionStorage['al-learn-sidebar-user']` opt-out flag. No new public API.

- [ ] **Step 1: Add a route helper + auto-collapse in `init()`**

Inside `init()`, right after the existing "auto-collapse on small desktop" block (~line 1234), add:
```js
        // Learning mode: collapse the global app nav to maximize learning space.
        // Visual-only (no savePref) so the user's global sidebar preference is untouched.
        const _learnPath = (p) => /^\/lessons\//.test(p) || /^\/courses\/[^/]+\/?$/.test(p);
        if (_learnPath(window.location.pathname) && window.innerWidth >= 1024 &&
            sessionStorage.getItem('al-learn-sidebar-user') === null) {
          this.sidebarCollapsed = true;
        }
```

- [ ] **Step 2: Record manual intent in the toggles**

In `toggleSidebar()`, in the `else` branch (desktop), before `this.savePref();` add:
```js
          if (/^\/lessons\//.test(location.pathname) || /^\/courses\/[^/]+\/?$/.test(location.pathname))
            sessionStorage.setItem('al-learn-sidebar-user', '1');
```
In `toggleCollapse()`, before `this.savePref();` add the same two lines.

- [ ] **Step 3: Verify behavior**

Restart server.
- Visit a lesson page on a desktop-width window → the global left app nav starts collapsed, the lesson `.lp-nav` is open. In DevTools confirm `localStorage['al-sidebar-collapsed']` is unchanged from before the visit.
- Click the app-nav toggle to expand it → `sessionStorage['al-learn-sidebar-user']` becomes `'1'`. Navigate to another lesson → app nav stays as you left it (expanded).
- Visit `/dashboard/` → app nav reflects your normal global preference (not forced collapsed).

---

### Task 5: Smoke-test script + regression sweeps

**Files:**
- Create: `theme_verify.py` (repo root, mirroring existing `*_verify.py` scripts)

**Interfaces:**
- Consumes: everything above, via a running server (honors `BASE` / `PASSMARK_BASE` env, default `http://127.0.0.1:8001`).

- [ ] **Step 1: Read an existing verify script for the exact harness pattern**

Open `ai_tutor_verify.py` (or `page_sweep.py`) and copy its login/bootstrap helper (token seeding into `localStorage`, base-URL env handling, pass/fail counter, exit code). Reuse test accounts from memory: student `uitest@passmark.test` / `UiTest1234!`; populated course slug `ai-and-machine-learning-for-beginners`.

- [ ] **Step 2: Write the checks**

The script must assert (Playwright, headless):
1. For each id in `['light','dark','contrast','children','elderly']`: calling the page's `setTheme(id)` (via Alpine `$data` or clicking the picker) sets `document.documentElement.dataset.theme === id` and `localStorage['al-theme'] === id`.
2. After selecting `elderly` from a fresh `m` font scale: `document.documentElement.dataset.fontsize === 'l'` and `dataset.motion === 'reduce'`.
3. On a lesson URL at viewport `>=1280`: the app shell's `sidebarCollapsed` is `true` while `localStorage['al-sidebar-collapsed']` equals its pre-navigation value; the `.lp-nav` element is visible.
4. After clicking the app-nav toggle open on the lesson page, `sessionStorage['al-learn-sidebar-user'] === '1'`.
5. Under `children` and `elderly`, the computed `background-image` of `.lpn-header` is non-`none` and `.lpn-prog-fill` computed `background-color` matches the theme's `--t-primary` (compare to `getComputedStyle(documentElement).getPropertyValue('--t-primary')` resolved to rgb).

- [ ] **Step 3: Run it**

```bash
venv/Scripts/python.exe theme_verify.py
```
Expected: all checks pass (e.g. `N/N OK`), exit code 0. Fix any failures and re-run.

- [ ] **Step 4: Regression sweeps**

Run the existing sweeps against the same server and confirm no new failures vs. the known-flaky baseline noted in memory:
```bash
venv/Scripts/python.exe page_sweep.py
venv/Scripts/python.exe ai_tutor_verify.py
```
Expected: `page_sweep` 25/25; `ai_tutor_verify` 44/44.

---

## Self-Review

- **Spec coverage:** §1 auto-collapse → Task 4; §2 ribbon harmonize → Task 1 (tokens) + Task 3 (player); §3 Children/Elderly themes → Task 1 + Task 2; §4 consistency across sidebars/AI Tutor → token-driven (Tasks 1–3, AI Tutor already token-based); §5 responsiveness/AA → preserved by token approach, palettes chosen for AA, verified in Task 5. Picker grouping + elderly font-bump → Task 2. All covered.
- **Placeholder scan:** none — every step has concrete values/code.
- **Type consistency:** `a11yThemes`, `setTheme`, `_learnPath`, `al-learn-sidebar-user`, `--t-ribbon` used identically across tasks. `--t-sidebar-bg`/`--t-primary` are pre-existing token names.
