# Task 8 Report — Per-course Leaderboard Panel

## Insertion point

`templates/courses/detail.html`, inside the right sidebar column (`<!-- Right: Enroll card (sticky) -->`).

The leaderboard `<section>` was inserted **after the enroll card's closing `</div>`** (after original line 339 / before the right column's closing `</div>`), so it stacks below the enroll card in the same sticky sidebar. The `<script>` block for `courseLeaderboard()` was added in `{% block extra_js %}` just before `{% endblock %}` (after the player.js `<script src>` tag).

## How the slug is exposed

The file is **fully JS-driven**: there is no Django template context variable `course` — the course data is fetched from `/api/v1/courses/<slug>/` inside `courseDetail().init()`, which derives the slug from `window.location.pathname`. The plan's `{{ course.slug }}` template syntax would render as a literal string.

**Resolution**: `courseLeaderboard()` derives the slug the same way `courseDetail().init()` does:
```js
const parts = window.location.pathname.split('/').filter(Boolean);
this.slug = parts[parts.length - 1] || parts[parts.length - 2];
```
This is correct for `/courses/<slug>/` URLs.

## Conventions matched

- No `.al-card` class used (not defined in this file); used the file's standard `bg-surface border border-border rounded-2xl p-5` pattern.
- `font-display font-semibold text-sm` heading (matches existing sidebar headings).
- `text-muted2`, `text-sky`, `text-text`, `text-xs` utility classes match the rest of the file.
- No `{% load static %}` added (file deliberately omits it per repo memory).
- The Alpine island is fully self-contained with its own `x-data="courseLeaderboard()"` — no interference with the existing `courseDetail()` component.
- Inline styles retained only for flex layout properties where no exact Tailwind shorthand exists (per plan guidance).

## manage.py check output

```
System check identified no issues (0 silenced).
```

## Concerns / deviations

1. **Slug source**: Plan said `x-data="courseLeaderboard('{{ course.slug }}')"` but `course` is not a Django context variable — it's a JS object populated post-load. Derived slug from URL path instead (same approach as existing component). No functional difference for standard `/courses/<slug>/` URLs.
2. **Panel visibility for non-enrolled users**: The API returns 403 if the requester is not enrolled/teaching. The panel silently no-ops in that case (`loaded` stays `false`, `x-cloak` hides it) — this is intentional per the plan ("non-critical" catch).
