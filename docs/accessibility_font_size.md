# Accessibility & Dynamic Font Size — Feature Reference

**PassMark Online** lets candidates, teachers, reviewers, and administrators customize root font scaling (`12px`–`28px`), layout width, and three reading-assistance modes from **`/settings/`** with zero page reload and zero FOUC (flash of unstyled content).

---

## 1. User Controls & HTML Attributes

All display preferences are applied directly as CSS custom properties and `data-*` attributes on `<html>`:

| Setting | `<html>` Binding | Values | Purpose |
|---------|------------------|--------|---------|
| **Font Size** | `--al-font-size` | `12px`, `14px`, `16px` *(default)*, `18px`, `20px`, `22px`, `24px`, `28px` | Scales `html { font-size: var(--al-font-size, 16px); }` so all `rem`-based Tailwind & component typography scales proportionally |
| **Page Width** | `data-width` | `standard` \| `wide` | Controls comfortable reading measure vs full-width admin/report tables |
| **High Readability** | `data-readability="high"` | boolean | Increases line-height and paragraph rhythm for dense comprehension passages |
| **Reading Assistance** | `data-reading-assist="true"` | boolean | Dyslexia-friendly letter/word spacing and clearer character differentiation |
| **Senior Friendly** | `data-senior="true"` | boolean | Enlarged touch/click hit targets and reinforced control contrast |

---

## 2. Architecture & Files

| Layer | File | Responsibility |
|-------|------|----------------|
| **User Model** | `apps/accounts/models.py` (`UserPreference`) | One-to-one user record (`related_name='preferences'`) storing `font_size`, `width_mode`, `high_readability`, `reading_assistance`, `senior_friendly` |
| **Platform Defaults** | `apps/analytics/accessibility_defaults.py` | Reads/writes global `SystemConfig` bounds (`default_font_size`, `min_font_size`, `max_font_size`, default reading modes), cached under `'accessibility.defaults'` |
| **Template Context** | `apps/core/context_processors.py` (`accessibility`) | Injects `user_preference`, `accessibility_defaults`, and JSON payloads into every request |
| **Pre-Paint & Shell** | `templates/base.html` | Early `<head>` script applies `UserPreference` / `localStorage` before first paint; `appShell()` exposes `setFontSize(px)`, `stepFontSize(dir)`, `resetFontSize()` |
| **Settings UI** | `templates/accounts/settings.html` | Interactive font-size stepper/selector, live preview card, reading-mode toggles, and admin platform-default controls |
| **REST API** | `PATCH /api/v1/users/preferences/` | Persists authenticated user preferences and clamps `font_size` within `[min_font_size, max_font_size]` |

---

## 3. Precedence Rules

1. **Authenticated users:** Server-stored `UserPreference` is authoritative across devices and synced into `localStorage` on render.
2. **Signed-out visitors:** `localStorage` values apply immediately, falling back to `accessibility_defaults` from `SystemConfig`.
3. **Reset:** Restores the platform's configured `accessibility_defaults` (`16px`, standard width, assistive toggles off unless enabled globally).

---

## 4. Automated Tests

- `tests/test_accessibility_defaults.py` — Clamping, `SystemConfig` bounds, context processor, and API persistence
- `tests/test_design_system_doc.py` — Verifies `--al-font-size`, `setFontSize`, and `data-width` / `data-readability` / `data-reading-assist` / `data-senior` documentation coverage
