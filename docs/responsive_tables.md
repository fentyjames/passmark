# Responsive Tables & Mobile Admin Layouts

How **PassMark Online** keeps data-dense tables (`/admin-tools/*`, `/exams/reports/`, `/billing/`, `/audit/`) usable across phones (`360px`+), tablets, and wide desktop monitors without horizontal page overflow.

---

## 1. Core Patterns

1. **Dedicated Scroll Containers (`overflow-x-auto`):**
   - Data tables sit inside explicit `overflow-x-auto` card containers (`border border-border rounded-card bg-surface`) so wide tables scroll internally rather than widening the viewport or breaking the app shell.
2. **Lower-Priority Column Collapse (`.al-col-lo`):**
   - Defined in `templates/base.html` as plain custom CSS (so it never loses specificity to inlined critical CSS).
   - Apply `class="al-col-lo"` to both `<th>` and `<td>` of secondary metadata columns (e.g., internal timestamps, secondary counters) that can collapse cleanly below `md` (`768px`) while keeping primary identifier, status, and action columns visible.
3. **Mobile Card Fallbacks on High-Traffic Admin Views:**
   - Key operational consoles (`/admin-tools/users/`, `/admin-tools/exam-bank/`, `/admin-tools/billing/`, `/exams/reports/`) pair desktop tables (`hidden md:block`) or responsive wrappers with stacked mobile summary cards (`md:hidden`) where multi-action rows need comfortable `44px` touch targets.
4. **Wide Measure Mode (`html[data-width="wide"]`):**
   - Staff reviewing multi-column reports or audit logs can switch `/settings/` → **Page Width** to `wide` (`docs/accessibility_font_size.md`).

---

## 2. Authoring Checklist for New Tables

- Wrap every `<table>` in `<div class="overflow-x-auto">` inside its surface card.
- Keep `<th>` labels concise (`whitespace-nowrap text-xs uppercase tracking-wider text-muted2`) and use logical alignment (`text-start`, `text-end`, `ps-*`, `pe-*`) for RTL compatibility (`docs/rtl_guide.md`).
- Mark non-essential columns with `.al-col-lo` on **both** `<th>` and `<td>`.
- Give the table `al-table-cards` and every `<td>` a `data-label`, so each row becomes a card at `640px` and below.
- Put row actions in an icon group (section 3). Icons are always visible, never shown on hover only.

---

## 3. Row Actions

Row actions are icons, so the data columns get the width. Styles: `static/css/al-table-actions.css`; menu: `static/js/al-table-actions.js`.

- **View, edit and delete stay visible** (`.al-act--view`, `.al-act--edit`, `.al-act--delete`). Everything else goes in the three-dot menu.
- A table with none of those three (approve / reject, retry / cancel) shows its one or two actions as icons, without a menu.
- Every icon needs `data-tip` (the tooltip) and `aria-label`. Menu items show icon and text.
- The three-dot button hides itself when no item in the row's menu is available.

```django
{% load i18n al_icons %}
<td class="al-td-actions" data-label="{% trans 'Actions' %}">
  <div class="al-acts">
    <button type="button" class="al-act al-act--edit" data-tip="{% trans 'Edit' %}" aria-label="{% trans 'Edit' %}" @click="edit(r)">{% al_icon "edit" %}</button>
    {% include "partials/acts_more.html" %}
    <div class="al-acts__menu menu-pop" popover="manual">
      <button type="button" class="al-acts__item" @click="publish(r)">{% al_icon "publish" %}<span>{% trans 'Publish' %}</span></button>
    </div>
  </div>
</td>
```

Menu items must be direct children of `.al-acts__menu` (an Alpine `<template x-if>` around one is fine).

---

## 4. Verification

- `tests/test_mobile_admin_cards_and_shell.py` — Verifies responsive shell/admin table behavior and absence of viewport overflow traps.
- `tests/test_table_row_actions.py` — Every table is a card table, row actions are labelled icons, and menus are built from the shared parts.
