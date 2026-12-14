# RTL (right-to-left) implementation guide

PassMark ships Arabic (`ar`). Django sets `dir="rtl"` on `<html>` when the
active language is bidi (`{% if LANGUAGE_BIDI %}` in `base.html`), and
`static/css/rtl.css` is loaded **only** for those languages.

## The rule: logical properties first, `rtl.css` last

Write layout so it flips automatically. Reach for `rtl.css` only for things CSS
cannot express directionally.

### In templates — use dir-aware Tailwind utilities

| Physical (don't) | Logical (do) |
|---|---|
| `pl-4` `pr-4` | `ps-4` `pe-4` |
| `ml-2` `mr-2` `ml-auto` | `ms-2` `me-2` `ms-auto` |
| `left-0` `right-0` | `start-0` `end-0` |
| `text-left` `text-right` | `text-start` `text-end` |
| `border-l` `border-r` | `border-s` `border-e` |
| `rounded-l-lg` `rounded-r-lg` | `rounded-s-lg` `rounded-e-lg` |
| `float-left` | `float-start` |

All of these are built into Tailwind v3 and respond to `dir`.

### In raw CSS (`{% block extra_css %}` / component `<style>`)

| Physical | Logical |
|---|---|
| `margin-left` / `margin-right` | `margin-inline-start` / `margin-inline-end` |
| `padding-left` / `padding-right` | `padding-inline-start` / `padding-inline-end` |
| `left:` / `right:` (positioning) | `inset-inline-start:` / `inset-inline-end:` |
| `text-align: left` | `text-align: start` |
| `border-left` | `border-inline-start` |

## What legitimately belongs in `rtl.css`

Scope: **global chrome + positioned exceptions only. Never page layout.**

- JS-positioned popovers / menus (`.menu-pop.right-0` → align to inline-start).
- `translateX` drawers and mobile sheets (sidebar, context panel, sheets).
- Inset `box-shadow` accents (e.g. the active-nav-item bar).
- Icons that must mirror — chevrons, disclosure arrows, prev/next, "reply"
  arrows: add the class `al-mirror` and `rtl.css` applies `transform: scaleX(-1)`.
- Progress-bar fill origin.
- Chat bubble alignment (sent vs received swap sides).
- LTR islands inside RTL prose — code, IDs, phone numbers, standalone digits:
  `direction: ltr; unicode-bidi: embed;` (already covers `code, kbd, .font-mono`;
  extend to `.tabular-nums` and stat values).

## Verifying

`python i18n_rtl_sweep.py` loads every in-scope page with the Arabic language
cookie at 390 / 768 / 1440 px and asserts `documentElement.dir === "rtl"`, no
horizontal overflow, and zero console errors, writing a screenshot per
page/width to `shots/rtl/` for human review.

## Gotchas

- CSS Grid column order **does** reverse under `dir="rtl"` automatically — the
  app-shell grid (`--rail-col 1fr --ctx-col`) already puts the sidebar on the
  right in Arabic with no extra CSS.
- Flexbox `flex-direction: row` also reverses. `row-reverse` does NOT — avoid it
  for direction-dependent rows.
- `transform: translateX(100%)` is **not** direction-aware; off-canvas panels
  need an explicit `[dir="rtl"]` rule (see the context panel in `rtl.css`).
- Background-position, `linear-gradient(to right, …)`, and SVG paths do not flip.
