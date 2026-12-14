# Premium UI Layer — Design

**Date:** 2026-06-10 · **Status:** Approved (derived from user's "Additional Premium UI Requirements" brief)
**Scope:** Frontend templates only. Extends Design System v2.0 without breaking its contract.

## Goal

Raise the interface to the polish level of Dynamics 365 / ServiceNow / GitHub Enterprise:
restrained elevation, premium hover states, limited glass, professional gradients,
micro-interactions, smart tables, floating utilities, and visual trust elements —
while keeping the flat, token-driven, WCAG 2.2 AA enterprise baseline.

## Reconciliation with Design System v2.0

The v2.0 contract bans gradients, blur, and shadows-on-cards. The premium brief
sanctions them in specific places. Resolution: the contract is **amended**, not ignored —
each premium effect is allowed only through a named token/utility, and `DESIGN_SYSTEM.md`
is updated so the document stays normative.

| Premium ask | Decision |
|---|---|
| Elevation system 0–4 | Complete the existing `--elev-1..4` tokens (light), add dark variants, contrast = none. `.elev-1..4` utilities. Cards rest at elev-1; dropdowns elev-2; modals/palette elev-3; critical alerts elev-4. |
| Premium hover | `.card-hover` utility: 1px lift + `--elev-1-h` shadow + border emphasis, 200ms. No scaling, no glow. Disabled lift in High Contrast and reduced-motion. |
| Glassmorphism (limited) | Command palette + dropdown menus (`.menu-pop`) only, via `--t-glass` + 14px blur. Solid fallback for High Contrast and browsers without `backdrop-filter`. Context panel stays solid (docked, not transient). |
| Professional gradients | `--grad-primary` (deep blue→navy) and `--grad-slate` only. Applied to: auth hero band, dashboard "Continue learning" banner. High Contrast remaps to solid black. No animated/rainbow gradients. |
| Floating components | Bottom-right cluster: Help (opens context panel) + scroll-to-top (appears after 480px scroll). 36px, surface+border, elev-2. Clears mobile bottom nav and open context panel; hidden in focus mode. NOT re-adding a floating dock/nav (removed deliberately in v2.0); quick actions + global search remain in Ctrl+K palette; notification center remains topbar + context panel; system status remains the topbar net pill. |
| Micro-interactions | Input focus ring emphasis (150ms), `.field-invalid`/`.form-error-text` validation styles, toast type variants (success/error/info), notification badge pop animation (250ms). All gated by reduced-motion. |
| Dashboard | KPI cards become interactive links with `card-hover`; resume banner becomes gradient call-to-action; enrollment cards get hover lift. |
| Command palette | Already shipped (Ctrl+K) — gains glass + elev-3. |
| Smart tables | `.smart-table` CSS: sticky header, row hover highlight, optional `.sticky-col` first column. Applied to attendance; CSV export added there. Column resize/reorder/saved views deferred (needs a JS table lib — out of scope). |
| Trust elements | Footer trust row: encrypted-connection badge, "All systems operational" dot, live sync status. Auth pages: encrypted-connection line. Role label already in sidebar user block; verify page already has Valid/Not-valid badge. |

## Files touched

- `templates/base.html` — tokens (dark/contrast elev + glass), premium CSS layer, floating cluster markup, footer trust row, toast types, badge pop, scroll listener.
- `templates/dashboard/index.html` — interactive KPI cards, gradient resume banner, card hovers.
- `templates/attendance/index.html` — smart table, CSV export.
- `templates/accounts/auth_base.html` — gradient hero band, elevated card shadow, trust line.
- `templates/accounts/login.html` — enterprise error alert colors.
- `templates/courses/list.html` — card hover lift.
- `DESIGN_SYSTEM.md` — contract amendments (§1, §2.5, new §10).

## Error handling / a11y

- High Contrast: no shadows, no blur, no gradients (solid black + border), no transform.
- Reduced motion (system or manual): all transitions/animations effectively off; hover lift transform suppressed.
- All floating buttons have `aria-label`s; trust status uses `role="status"`.

## Testing

`ui_verify.py` Playwright smoke (desktop + mobile + palette + context panel + themes) must pass with no JS errors; screenshots reviewed.
