# CWV Critical-CSS Slice — Design

**Date:** 2026-09-05
**Branch:** `feat/slice-cwv-critical-css` (worktree, off `main` @ `a2280b0`)
**Follows:** [a11y_cwv_audit_2026-09-02.md](../../a11y_cwv_audit_2026-09-02.md) P1-4, deferred by the CWV load-order slice as "needs build tooling."

## 1. Problem

Every authenticated page still loads two render-blocking external stylesheets in `<head>`:

| File | Size | Why it's blocking today |
|---|---|---|
| `static/css/tailwind.css` | 42 KB | Every Tailwind utility used *anywhere* in the app (single JIT build, `content: ['templates/**/*.html', 'static/js/**/*.js']`) |
| `static/css/mobile.css` | 10 KB | Kept blocking by the CWV load-order slice because it defines `:root` fluid-type tokens needed before paint |

52 KB total, 2 requests, both synchronous, on every route — the render-blocking floor the load-order slice's own audit note left for "a structural slice."

Note: `base.html` also carries a large (~46 KB) inline `<style>` block (theme tokens + hand-authored `.al-*`/`.lp-*` component classes). Inline `<style>` doesn't block on a network round-trip the way an external `<link>` does, so it isn't counted in the Lighthouse-style "render-blocking resources" metric the audit measures — but it establishes the pattern this slice extends: **this codebase already hand-maintains a critical CSS block and already defers non-critical stylesheets** (`animations.css`, `al-voicebar.css` via `preload`+`onload` swap, proven safe in the CWV load-order slice: 0 new axe violations, 0 console errors, no CLS regression across 81 audits).

## 2. Goal

Shrink the render-blocking CSS floor below 52 KB without adding new build tooling or dependencies — reuse the pattern that's already proven in this codebase.

**Non-goals:** per-route CSS splitting (multiple Tailwind builds), automated critical-CSS extraction tooling (e.g. a `critical`-style headless-browser pipeline), touching `/lessons/` or `/labs/vscode/`'s LCP (separate, deferred problems — see the audit's P1-2).

## 3. Design

### 3.1 Mechanism

Extend the existing inline `<style>` block in `base.html` with a new, clearly-delimited section containing a small, hand-curated subset of Tailwind utility classes — just enough for the **shared chrome** (topbar `<nav>` at `base.html:939`, sidebar `<aside id="al-sidebar">` at `:1099`, its nested nav at `:1140`, the floating action menu `#al-float` at `:1422`) to render without a flash of unstyled content. This chrome renders on every single authenticated route before any page-specific content, so it's the one thing that must never flash.

The classes are **copied verbatim from the built `tailwind.css`**, not hand-written:
1. Grep the shell markup's `class="..."` attributes for Tailwind-recognizable utility tokens.
2. For each token, find its generated rule in `static/css/tailwind.css` (post-build, post-minify) and copy it byte-for-byte into the new inline section.
3. This guarantees the critical copy and the full stylesheet never visually disagree — they're the same rule, not a hand-reimplementation.

Page *content* below the shell (course cards, lesson body, form fields, etc.) is explicitly **not** covered — a brief unstyled flash there is an acceptable tradeoff for a network-round-trip win on every page; a flash in the nav/sidebar that's visible on every route is not.

### 3.2 Defer the full stylesheets

`tailwind.css`'s `<link rel="stylesheet">` converts to the same async pattern already used for `animations.css`/`al-voicebar.css`:

```html
<link rel="preload" as="style" href="/static/css/tailwind.css?v=3" onload="this.onload=null;this.rel='stylesheet'" />
<noscript><link rel="stylesheet" href="/static/css/tailwind.css?v=3" /></noscript>
```

(Version bump `?v=2` → `?v=3` since content changes — nothing else in the URL scheme changes.)

### 3.3 `mobile.css` split

Inspected: the file's first ~15 lines are the `:root` fluid-type tokens (`--fs-xs` … `--fs-xl`) that must stay synchronous (used by typography everywhere, including the shell). Everything else (~9.7 KB) is `@media (max-width: 1023px) and (pointer: coarse)` touch-target rules — layout/interaction sizing, not paint content, and only active on narrow/touch viewports.

- The `:root` token declaration moves into the new critical inline section (tiny, a few hundred bytes).
- The remainder of `mobile.css` gets the same `preload`+`onload` defer treatment.

**Named risk:** the touch-target rules set `min-height`/`min-width: 44px` on shared-chrome buttons (`nav[aria-label="Primary"] > button`, etc.) at `mobile.css:36-40`. If those rules apply late (after the deferred load), a control's hit-box could grow after first paint on touch viewports — a CLS risk the load-order slice didn't have to consider for `animations.css`/`al-voicebar.css` (pure decoration, no layout impact). This gets a dedicated check in verification (§4) on mobile-viewport sweep runs; if it regresses CLS, the fallback is keeping just that touch-target block synchronous (still a net win — it's a small fraction of the file) rather than reverting the whole split.

### 3.4 Staleness guard

`tailwind_build_verify.py` already runs 4 checks (`exists`, `classes`, `fresh`, `cdn_gone`). Add a 5th, `check_critical_subset`: parse the new inline critical-CSS section's class list out of `base.html`, and assert every one resolves to an **identical** rule in the freshly-built `tailwind.css`. This catches drift the moment `tailwind.config.js` or the shell markup changes without the inline copy being updated — a build-time/pre-commit check, no runtime cost, consistent with the verifier's existing local-only, non-CI scope (per `DESIGN_SYSTEM.md` §13).

## 4. Verification

Same regression harness every prior CSS/CWV slice used, run before and after:

- `a11y_cwv_sweep.py` — LCP/CLS/FCP deltas across all pages × {light, dark, contrast}; 0 new axe violations; explicit attention to CLS on touch/mobile-viewport rows per §3.3's named risk.
- `i18n_rtl_sweep.py` — RTL isn't touched by this change, but it's cheap insurance and every prior CSS slice ran it.
- `tailwind_build_verify.py` — now 5/5 with the new staleness check.
- `python -m pytest -q` — full suite, no regressions.

Success is a measured drop in render-blocking request count/bytes (target: 2 requests / 52 KB → 0-1 requests / a few KB, matching the load-order slice's own before/after reporting style) with FCP/LCP flat-to-better and zero new CLS/axe regressions — not a specific millisecond target, since dev-server timing noise already required 7-run medians in the prior slice.

## 5. Out of scope (explicitly deferred, not part of this slice)

- `/lessons/` LCP (~2.7 s — post-boot API round-trip + ~300 KB JS; a render-strategy question, not a CSS-delivery one).
- `/labs/vscode/` LCP (~4.8 s — the audit itself attributes most of this to a hub-status probe against an absent dev hub in the test environment, not a real production issue; needs its own investigation before deciding if/what to fix).
- Any new build dependency or automated critical-CSS tooling (explicitly ruled out for this slice — see §2 Non-goals).
