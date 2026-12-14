# Slice 2 — Tailwind Play CDN → Built Static CSS

**Date:** 2026-09-02
**Status:** Approved (design), awaiting spec review
**Part of:** UX/UI global-standards modernization (gap-closure, slice 2 of 7)

---

## Context

`templates/base.html` currently loads Tailwind via the **Play CDN**
(`<script src="https://cdn.tailwindcss.com">`, Tailwind **v3** JIT) plus an
inline `<script>tailwind.config = {…}</script>` block. This means:

- Every page ships the full Tailwind engine (~400 KB JS) and compiles CSS in the
  browser on every load — a measurable FCP / CPU cost, and a hard dependency on
  an external CDN for an offline-first product.
- The CDN emits a `console.warn` that it is not for production.
- No purge: the browser generates only what the rendered DOM needs, but the
  engine itself is always downloaded and run.

The rest of the styling layer is already static and hand-written:
`static/css/{main,animations,mobile,al-voicebar,rtl}.css` and a ~800-line inline
`<style>` block in `base.html` (theme tokens + `[data-theme]` remaps + component
CSS). **None of that changes in this slice.**

**Environment note.** Earlier slices assumed no Node toolchain on the host.
That is no longer true — `node v24.16.0` / `npm 11.13.0` are available. This slice
uses npm for a **dev-time-only** build; the deploy path stays toolchain-free.

### How dark mode works here (important for the build)

The app has **zero `dark:` variants** (`grep -rn "dark:" templates/` → 0). All
theming — `light` / `dark` / `contrast` / `children` (+ presets) / `elderly` — is
done with `[data-theme="…"]` attribute selectors in the inline `<style>` block
that remap the custom color utilities via `!important` (e.g.
`[data-theme="dark"] .bg-surface { background-color: var(--t-surface) !important }`).
Consequences:

- `tailwind.config.js` needs **no `darkMode` key**.
- The built stylesheet MUST load **before** the inline `<style>` block so those
  `!important` remaps still win the cascade.
- The custom utilities referenced only inside the remap block
  (`.text-red-400`, `.hover\:text-sky`, …) must survive purge — see §4.

## Decisions (locked)

1. **Toolchain:** Tailwind **v3** CLI via npm (`tailwindcss@^3.4`), pinned,
   dev-dependency only. Chosen over v4 (a version jump layered on the CDN swap =
   more regression surface) and the standalone binary (committing a
   platform-specific executable). The existing inline config is already
   v3-shaped, so it ports verbatim.
2. **Build artifact:** the built `static/css/tailwind.css` is **committed to the
   repo**, mirroring the committed `.mo` catalogs from slices 1/1b. Deploy runs
   `collectstatic` only — no Node, no build stage.
3. **Scope:** Tailwind only. Alpine / htmx / marked CDNs, extraction of the
   inline `<style>` block, and self-hosting Source Sans 3 are explicit
   follow-ups (§8).
4. **"Done" =** the CDN script + inline config are gone from `base.html`; the
   committed built stylesheet reproduces every utility the app uses (verified);
   all three theme families and the RTL path render unchanged on a live spot-check;
   `i18n_rtl_sweep.py` and `i18n_coverage_verify.py` stay green.

## Scope

| Area | Change |
|---|---|
| `package.json` (new) | dev-dep `tailwindcss@^3.4`; scripts `build:css`, `watch:css` |
| `package-lock.json` (new) | committed |
| `.gitignore` | add `node_modules/` |
| `tailwind.config.js` (new) | verbatim port of the inline `tailwind.config` |
| `static/css/tailwind.src.css` (new) | `@tailwind base; @tailwind components; @tailwind utilities;` |
| `static/css/tailwind.css` (new, **built + committed**) | minified purged output |
| `templates/base.html` | replace CDN `<script>` + inline config (lines 32–62) with one `<link>` |
| `tailwind_build_verify.py` (new) | build-integrity verifier |
| `DESIGN_SYSTEM.md` | rebuild-discipline note |

No Python runtime code changes. No changes to any template other than
`base.html`. No changes to the other `static/css/*.css` files or the inline
`<style>` block.

## Design

### 1. Toolchain (`package.json`)

```jsonc
{
  "name": "passmark-frontend",
  "private": true,
  "devDependencies": { "tailwindcss": "^3.4.0" },
  "scripts": {
    "build:css": "tailwindcss -i static/css/tailwind.src.css -o static/css/tailwind.css --minify",
    "watch:css": "tailwindcss -i static/css/tailwind.src.css -o static/css/tailwind.css --watch"
  }
}
```

`node_modules/` is gitignored. `package-lock.json` is committed so the pinned
resolution is reproducible. Nothing in `config/settings/` or the deploy scripts
references npm — `build:css` is run by a developer and its output committed.

### 2. Config — verbatim port (`tailwind.config.js`)

```js
/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['templates/**/*.html', 'static/js/**/*.js'],
  theme: {
    extend: {
      colors: {
        bg: '#f3f4f6', surface: '#ffffff', surf2: '#f9fafb',
        border: '#e5e7eb', border2: '#d1d5db',
        sky: '#1d4ed8', green: '#15803d', amber: '#b45309',
        success: '#15803d', warning: '#b45309', error: '#b91c1c',
        text: '#111827', muted: '#6b7280', muted2: '#4b5563',
      },
      fontFamily: {
        display: ['"Source Sans 3"', 'Segoe UI', 'system-ui', 'sans-serif'],
        body: ['"Source Sans 3"', 'Segoe UI', 'system-ui', 'sans-serif'],
        mono: ['Consolas', '"Cascadia Mono"', 'ui-monospace', 'monospace'],
      },
    },
  },
  safelist: [/* see §4 */],
  plugins: [],
};
```

- **No `darkMode` key** (no `dark:` variants exist).
- **No `screens` override** — templates use default `sm:` / `md:` / `lg:`
  breakpoints, which the config leaves untouched.
- Color/font token names are byte-for-byte the inline config's, so no template
  class needs to change.

### 3. Input stylesheet (`static/css/tailwind.src.css`)

```css
@tailwind base;
@tailwind components;
@tailwind utilities;
```

`@tailwind base` keeps Preflight — the same reset the CDN injects today, so form
elements, headings, and margins render identically. No `@layer` additions in this
slice (component CSS stays in its current files).

### 4. Purge / safelist strategy

Exploration found **no dynamic utility-class construction** anywhere:

- Alpine `:class` expressions build only bespoke component classes
  (`sidebar-collapsed`, `net-<state>`, `theme-dot-<id>`, `cpreset-dot-<id>`,
  `q-<quality>`, `vstage-split`) — none are Tailwind utilities.
- `chat/index.html` uses `end-0` / `start-0` as **literal** strings in a `:class`
  expression → the extractor's regex tokenizer catches them.
- `static/js/dashboard/audit.js` builds color chips from **literal** map values
  (`'bg-sky/10 text-sky'`, `'bg-rose-500/10 text-rose-500'`, …) → caught because
  `static/js/**/*.js` is in `content`.
- No Django `{{ … }}` interpolation appears inside any `class="…"` attribute.
- Arbitrary-value utilities (`h-[calc(100dvh-3.5rem-1.25rem)]`,
  `grid-cols-[280px_1fr]`, `aspect-[16/9]`, `border-[#3a3b40]`) are all literal
  in templates → JIT arbitrary-value support emits them from the content scan.

The `content` globs therefore cover the app. Tailwind's extractor scans raw file
text including inside `<style>`, so the utilities referenced only in the
`base.html` remap block (`text-red-400`, `hover:text-sky`, `text-error`,
`text-green`, `text-amber`, `text-sky`, `text-muted`, `text-muted2`, `text-text`,
`bg-bg`, `bg-surf2`, `bg-surface`, `border-border`, `border-border2`) are picked
up from `base.html` itself.

**Defensive `safelist`** (belt-and-suspenders; ~14 entries) for the classes that
live *only* in JS map values or the remap block, in case a future edit moves them
out of a scannable position:

```
text-red-400 text-rose-500 bg-rose-500
bg-rose-500/10 text-rose-500/10
bg-sky/10 bg-green/10 bg-amber/10 bg-border/10
text-sky text-green text-amber
hover:text-sky
```

The safelist is intentionally tiny. It is **not** a substitute for correct
`content` globs; §6's verifier is what actually guards against purge gaps.

### 5. `base.html` change

Replace lines **32–62** (the `<script src="https://cdn.tailwindcss.com">` tag and
the following `<script>tailwind.config = {…}</script>` block) with:

```html
  <link rel="stylesheet" href="/static/css/tailwind.css?v=1" />
```

placed at the same position — i.e. **before** the conditional `rtl.css` link
(line 69) and **before** the inline `<style>` theme block (line 71). Cascade
order after the change:

```
tailwind.css  →  rtl.css (RTL only)  →  inline <style> ([data-theme] !important remaps)
              →  animations.css / mobile.css / al-voicebar.css (end of <body>)
```

identical to today's effective order (CDN-injected `<style>` sat in `<head>`
ahead of the inline block). Diff to `base.html`: **removes 31 lines (32–62),
adds 1**.

`?v=1` matches the repo's existing `?v=N` cache-bust convention for the other
`static/css/*` links; bump on each rebuild that changes output. (WhiteNoise
`CompressedManifestStaticFilesStorage` also content-hashes at `collectstatic`;
the hardcoded `/static/…` path matches how the 5 sibling CSS files are already
referenced — migrating those to `{% static %}` is out of scope.)

### 6. Build-integrity verifier (`tailwind_build_verify.py`)

A standalone script (no Django boot needed), run from the repo root. Fails
non-zero on any check:

1. **Exists & substantial** — `static/css/tailwind.css` is present and
   > 5 KB minified (a purged real build is ~15–40 KB; a near-empty file means the
   `content` globs matched nothing).
2. **Contains expected utilities** — greps the built file for a curated list of
   ~30 utilities actually used across templates, spanning every risk category:
   custom tokens (`.bg-surface`, `.text-muted`, `.border-border2`), responsive
   (`.md\:flex`, `.lg\:grid`), state (`.hover\:text-sky`, `.focus\:ring-2`),
   opacity (`.bg-sky\/10`), arbitrary values
   (`.h-\[calc\(100dvh-3\.5rem-1\.25rem\)\]`, `.grid-cols-\[280px_1fr\]`),
   remap-only (`.text-red-400`), and JS-map-only (`.text-rose-500`). Any miss is
   a purge gap.
3. **Not stale** — `mtime(tailwind.css)` ≥ newest `mtime` under `templates/` and
   `static/js/`. Catches "edited a template, forgot `npm run build:css`". Prints
   the offending newer file.
4. **CDN removed** — asserts `base.html` no longer contains
   `cdn.tailwindcss.com` or `tailwind.config =`.

The curated utility list is maintained in the script with a comment pointing
here.

### 7. Verification plan

| Layer | Check | Expected |
|---|---|---|
| Build integrity | `python tailwind_build_verify.py` | all 4 checks pass |
| Layout regression | `python i18n_rtl_sweep.py` (live, :8021) | **234/234** (unchanged) |
| Coverage/overflow | `python i18n_coverage_verify.py` (live, :8021) | **125/125** (unchanged) |
| Visual matrix | manual screenshots: dashboard, courses/detail, lessons/player, chat, labs, teach/index — each in `light` / `dark` / `contrast` — diffed against a CDN-baseline capture | no visible diff |
| Backend | `pytest` | 521 pass / 1 pre-existing `test_content_variants` flake (diff is Python-free bar the new verifier) |
| Manual smoke | load 3 pages with devtools Network throttled / offline after first load; confirm no `cdn.tailwindcss.com` request and no unstyled flash | clean |

**Order of operations:** capture the CDN-baseline screenshots *first*, on the
current `base.html`, before any edit. Then make the change and re-capture for the
diff.

The visual matrix is the acceptance gate for "renders unchanged"; the two
existing live verifiers are the automated safety net (they already load every key
page and assert no horizontal overflow).

### 8. Out of scope — follow-ups

- Self-host Alpine, htmx, marked as `static/js/vendor/*` (pinned).
- Move the ~800-line inline `<style>` block to `static/css/theme.css`.
- Self-host Source Sans 3 (`woff2`) and drop the Google Fonts CDN.
- Migrate the 6 `static/css/*` `<link>`s from hardcoded paths to `{% static %}`.
- Tailwind v4 upgrade.
- **Auth pages still on the Play CDN.** `templates/accounts/auth_base.html` (the
  base template for login / register) still loads the Tailwind Play CDN with its
  own inline `tailwind.config` whose `green` is `#047857` (vs `#15803d` in the
  shared `tailwind.config.js`) and which lacks `success` / `warning`.
  `templates/sw.js` `CDN_ORIGINS` still lists `cdn.tailwindcss.com` for these
  pages. Follow-up: fold `auth_base.html` onto the shared built stylesheet
  (reconciling the `green` token, after a login / register visual check in
  light / dark / contrast) and remove the `sw.js` `CDN_ORIGINS` entry.
  `tailwind_build_verify.py`'s `CDN_ALLOWLIST` tracks this exception and will
  fail once it is resolved but not removed from the allowlist.

## Risks

| Risk | Mitigation |
|---|---|
| Purge drops a class used only at runtime | §4 safelist + verifier check 2; visual matrix |
| Contributor edits a template, forgets to rebuild | verifier check 3 (staleness); DESIGN_SYSTEM.md note |
| Preflight/base differs subtly from CDN's injected reset | same Tailwind v3 minor line; visual matrix covers it |
| Cascade order regression (remaps stop winning) | `<link>` placed at the old CDN position, ahead of inline `<style>`; dark/contrast in the visual matrix |
| `collectstatic` / WhiteNoise hashing of a committed built file | no different from the 5 existing committed CSS files |

## Rollback

Revert the `base.html` hunk (restore the CDN `<script>` + inline config). The
new files (`package.json`, `tailwind.config.js`, `tailwind.src.css`,
`tailwind.css`, verifier) are inert if `base.html` doesn't link them. Single-commit
revert.
