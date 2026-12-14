# Labs Rail Collapse + Lesson Player Docked Content-Nav — Design

**Date:** 2026-06-11
**Status:** Approved (user selected both recommended options via interactive question)

## 1. Labs left rail — collapsible (make-colaps.png)

**File:** `templates/labs/index.html`

The left rail (Notebooks / Templates / Datasets, 300px grid column) gains a
collapse toggle. Collapsed, it becomes a ~44px vertical strip showing an
expand chevron plus one icon per tab; clicking a tab icon expands the rail
and switches to that tab.

- State: `railOpen` in `labsApp()`, persisted to `localStorage` key
  `labs_rail` (`'1'` open / `'0'` collapsed). Default open.
- Layout: the page grid gets a `labs-grid` class; when collapsed (`lg`+ only)
  the template columns change `300px 1fr` → `44px 1fr` via a
  `.rail-collapsed` modifier class bound with Alpine.
- Below `lg` (1024px) the grid is single-column, so the collapsed state has
  no effect there — the slim strip is hidden and the full rail always shows.
- Collapse button («) sits at the right end of the tab bar, visible `lg`+ only.

## 2. Lesson player — docked content navigation pill (content-nav.png)

**File:** `templates/lessons/player.html`

A docked pill, fixed bottom-center of the viewport, with three buttons:

| Button | Action |
|--------|--------|
| ‹ | Go to previous lesson (hidden when none) |
| ✕ / ☰ | Toggle the course-content sidebar (✕ when open, list icon when closed) |
| › | Go to next lesson (hidden when none) |

- State: `navOpen` in `lessonPlayer()`; defaults to open on desktop
  (>900px), closed on mobile.
- Sidebar visibility is driven by `x-show="navOpen"` instead of the current
  `@media(max-width:900px){ .lp-nav{display:none} }` rule, which made the
  course outline unreachable on mobile.
- On ≤900px the sidebar becomes a fixed overlay (left edge, below the 56px
  top bar, shadow) with a click-to-close backdrop.
- Pill styling follows DESIGN_SYSTEM: `--t-surface` background, `--t-border2`
  border, full-radius, elevation shadow, z-index 230 (below AI panel at 300,
  clear of the AI FAB at bottom-right).
- The existing prev/next links at the bottom of the lesson content remain.

## Error handling / edge cases

- No prev/next lesson: that pill button is hidden (matches existing
  bottom-of-content links).
- localStorage unavailable: rail simply defaults to open each visit.

## Testing

Manual: restart dev server (template cache), verify rail collapse persists
across reload, pill toggles sidebar on desktop and mobile widths, prev/next
navigate, AI FAB does not overlap the pill.
