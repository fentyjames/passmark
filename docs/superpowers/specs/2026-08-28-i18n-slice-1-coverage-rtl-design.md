# i18n Slice 1 — String Coverage + RTL Hardening

**Date:** 2026-08-28
**Status:** Approved, in implementation
**Part of:** UX/UI global-standards modernization (gap-closure, slice 1 of 7)

---

## Context

The app already has a complete i18n *infrastructure*: cookie/session `set_language`
(no URL prefixes), `/jsi18n/` `JavaScriptCatalog`, `rtl.css` gated on
`LANGUAGE_BIDI`, a `static/js/i18n.js` extraction-anchor file for inline-script
strings, and a `bootstrap_translations` management command that machine-translates
the `.po` catalogs via local Ollama, flags every entry fuzzy, and compiles
`.po -> .mo` with `polib`.

Languages: `en` (source), `kri` (Krio, ISO 639-3 — Sierra Leone lingua franca),
`fr`, `ar` (RTL).

**The gap is coverage, not plumbing.** At slice start:

- 46 of 53 templates have zero `{% trans %}` (only `base.html`, the auth pages,
  and 3 partials are wrapped).
- `django.po` = 108 msgids; `djangojs.po` = 33 msgids; Arabic `djangojs.po` is
  22/33 empty.
- The large interactive templates (`chat/index` 114 KB, `labs/index` 111 KB,
  `lessons/player` 60 KB, all dashboards, `teach/*`, `courses/*`) carry
  significant user-facing text inside inline `<script>` blocks and Alpine
  `x-text` / `x-data` expressions, which `makemessages` cannot see.
- RTL has only ever been exercised on `/login/`; no cross-page sweep exists.

## Decisions (locked)

1. **Translation source:** machine-translate `fr/kri/ar` via the existing
   `bootstrap_translations` (Ollama, model `qwen3.5:latest` — confirmed
   available), leave entries **fuzzy** for later native-speaker review. "Done"
   for this slice = every user-facing string wrapped + extracted + a fuzzy
   machine translation present.
2. **Slice coverage:** shared chrome + the top ~12 learner/teacher surfaces
   (list below). `teach/*`, `labs/*`, `presentations/*`, `admin_tools/*`,
   `livestream/*`, `conference/`, `schedule/`, `attendance/`, `polls/`, and
   `ai_tutor/chat.html` are deferred to **slice 1b**. Django admin localization
   is slice 7.
3. **JS/Alpine string mechanism:** Approach **C — strings bundle** (below). No
   Babel; no scaling of the manual-anchor file for new strings.

## Scope

| Group | Files |
|---|---|
| Chrome | `templates/base.html` (finish), `partials/context_panel.html`, `partials/command_palette.html`, `partials/bottom_nav.html`, `partials/media_viewer.html`, `partials/pdf_viewer.html`, `partials/chat_window.html`, `partials/ai_tutor_window.html` |
| Dashboards | `dashboard/index.html`, `dashboard/_dash_student.html`, `_dash_teacher.html`, `_dash_admin.html`, `_dash_parent.html`, `_dash_auditor.html` |
| Courses | `courses/list.html`, `courses/detail.html`, `courses/analytics.html` |
| Lessons | `lessons/player.html`, `lessons/_media_stage.html` (finish), `lessons/_workspace_tabs.html` |
| Learner surfaces | `library/index.html`, `certificates/index.html`, `certificates/verify.html`, `notifications/index.html`, `accounts/profile.html` |
| Auth | already done — spot-check only |
| Chat | `chat/index.html` |

**Deferred (slice 1b):** `teach/*`, `labs/*`, `presentations/*`,
`admin_tools/*`, `livestream/*`, `conference/`, `schedule/`, `attendance/`,
`polls/`, `ai_tutor/chat.html`.
**Out of scope:** native-speaker translation review (ongoing follow-up), Django
admin localization (slice 7), the other six modernization slices.

## The strings-bundle convention (Approach C)

New minimal app `apps/core` (no models) holding
`apps/core/templatetags/al_i18n.py`:

```python
from django.template import Library
from django.utils.safestring import mark_safe
import json

register = Library()

@register.simple_tag
def i18n_bundle(**kwargs):
    """Package already-translated strings into a JSON literal safe for an
    Alpine x-data / x-init expression. Literals must still live in real
    {% trans %} tags elsewhere in the template so makemessages extracts them."""
    return mark_safe(json.dumps(kwargs, ensure_ascii=False))
```

Usage:

```django
{% load i18n al_i18n %}
{% trans "Saving…"                as t_saving %}
{% trans "Message failed to send" as t_failed %}
{% trans "Retry"                  as t_retry %}

<div x-data="chatComposer()"
     x-init="i18n = {% i18n_bundle saving=t_saving failed=t_failed retry=t_retry %}">
  <button x-text="i18n.retry"></button>
</div>
```

Rules for interactive templates:

- **Static text** stays as `{% trans %}` DOM nodes toggled with `x-show` — never
  swapped via `x-text="'English literal'"`.
- **Runtime strings** (toasts, dynamic labels, computed messages) are read from
  the page's `i18n` bundle prop.
- **Runtime plurals:** pass both forms (`typing_one` / `typing_many`), JS picks
  on count. Genuine ICU-style cases keep the global `ngettext()` +
  a `static/js/i18n.js` anchor (expected rare).
- **HTML attributes** in static markup: plain `{% trans %}` —
  `placeholder="{% trans 'Search courses' %}"`, plus `aria-label`, `title`,
  `data-tip`, `alt`.
- The existing `static/js/i18n.js` chrome anchors stay as-is. No *new* strings
  are added to that file.

`DESIGN_SYSTEM.md` gains a subsection documenting this as the standard for all
future interactive templates.

## Per-template wrapping conventions

- `{% load i18n %}` (plus `al_i18n` where a bundle is used) at the top of every
  touched file.
- Visible text -> `{% trans "…" %}`. Text with variables or inline markup ->
  `{% blocktrans trimmed %}…{{ var }}…{% endblocktrans %}`.
- Countable text -> `{% blocktrans trimmed count n=items|length %}{{ n }} item{% plural %}{{ n }} items{% endblocktrans %}`.
- Do **not** wrap: code, IDs, class names, URLs, `x-*` expression bodies, brand
  nouns ("PassMark Online", language names).

## RTL hardening

**Prefer logical properties over `rtl.css` overrides.** In the in-scope
templates, convert directional Tailwind utilities to their dir-aware logical
equivalents (all built into Tailwind v3):

`pl-* -> ps-*`, `pr-* -> pe-*`, `ml-* -> ms-*`, `mr-* -> me-*`,
`left-* -> start-*`, `right-* -> end-*`, `rounded-l-* -> rounded-s-*`,
`rounded-r-* -> rounded-e-*`, `text-left -> text-start`,
`text-right -> text-end`, `border-l -> border-s`, `border-r -> border-e`.

Raw CSS in `{% block extra_css %}`: `margin-left -> margin-inline-start`,
`left: -> inset-inline-start:`, `text-align:left -> text-align:start`, etc.

**`static/css/rtl.css` gets targeted additions** only for what cannot be
expressed logically:

- JS-positioned popovers / menus (already partly covered).
- `translateX` drawers and mobile sheets.
- Inset box-shadow accents (nav active bar — already covered; extend to any new
  ones).
- Mirrored chevron / disclosure / prev-next icons:
  `[dir="rtl"] .al-chev, [dir="rtl"] .al-mirror { transform: scaleX(-1); }`
- Progress-bar fill direction.
- Chat bubble alignment (sent vs received swap sides).
- Lesson-player rail side.

New `docs/rtl_guide.md` captures the logical-property rules and the `rtl.css`
scope contract (chrome + positioned exceptions only; never page layout).

**Sweep:** `i18n_rtl_sweep.py` (Playwright) loads each in-scope page with the
`django_language=ar` cookie at 390 / 768 / 1440 px and asserts:

- `document.documentElement.dir === 'rtl'`
- no horizontal overflow (`body.scrollWidth <= body.clientWidth`; no element with
  `getBoundingClientRect().right > innerWidth + 1`)
- zero console errors

and writes a screenshot per page/width for human review.

## Locale-aware formatting

Django 5 localization is always on; `LANGUAGE_CODE`, `LANGUAGES`,
`LANGUAGE_BIDI` are already in template context. Light audit only:

- Replace hardcoded `date:"M d, Y"` / `time:"H:i"` filters in the 12 pages with
  bare `{{ value }}` (locale-formatted) or `{% localize on %}` where an exact
  format is required for meaning.
- Keep `humanize` outputs (`naturaltime`, `intcomma`) — already locale-aware.
- Extend the `rtl.css` LTR-island rule (currently `code, kbd, .font-mono`) to
  `.tabular-nums` and stat-value elements so digits stay LTR in RTL prose.

## Translation pipeline

1. `python manage.py makemessages -l fr -l kri -l ar -i venv -i staticfiles`
   (django domain — templates + `.py`).
2. `djangojs.po` unchanged (Approach C adds no JS strings); the command's
   `_sync_js_catalogs()` still covers chrome anchors.
3. `python manage.py bootstrap_translations --lang fr,kri,ar` — fills empty
   `msgstr` via Ollama, flags fuzzy, compiles `.mo` (fuzzy stripped in the `.mo`
   so translations display; fuzzy markers kept in the `.po` as the review
   signal).
4. Commit `.po` (with fuzzy) + `.mo`.
5. `docs/i18n_translation_review.md`: review workflow for native speakers —
   open the `.po` in Poedit, verify/fix, clear the fuzzy flag, re-run
   `bootstrap_translations --compile-only`.

**Fallback:** if Ollama is unreachable at Wave 2, the slice still lands as
"English wrapped + catalogs extracted, `msgstr` empty"; step 3 becomes a
one-command catch-up.

## Pseudolocale (optional — included)

Add a `--pseudo` mode to `bootstrap_translations` that generates an `xx` catalog
wrapping each msgid as `[Ṡ…text… ········]` (accented + ~40% padding).
Register `xx` in `LANGUAGES` **only when `settings.DEBUG`**. Surfaces
un-wrapped strings (render plain ASCII) and text-expansion overflow.

## Verification

New `i18n_coverage_verify.py` (supersedes `i18n_verify.py`, retains its config
checks 1–5):

- Each in-scope page (seeded student and teacher, `django_language=fr` cookie):
  HTTP 200, `<html lang="fr">`, and a curated list of **canary English phrases**
  for that page is absent from the rendered response.
- Same pages under `django_language=ar`: `dir="rtl"` and zero horizontal
  overflow.
- Zero console errors per page.
- Heuristic lint: report (not fail) probable unwrapped visible text in the 12
  templates.

**Slice completion gate:** `pytest` green + `i18n_coverage_verify.py` all-pass +
RTL screenshots reviewed.

## Execution & delegation

- **Wave 0 — foundation (one agent):** create `apps/core` + `i18n_bundle` tag;
  register in `INSTALLED_APPS`; finish `base.html` chrome wrapping; add
  `--pseudo` mode; scaffold `i18n_coverage_verify.py` and `i18n_rtl_sweep.py`;
  write `docs/rtl_guide.md` + `docs/i18n_translation_review.md` skeletons.
- **Wave 1 — parallel subagents, one page-group each:**
  - A: dashboards (`dashboard/index` + 5 `_dash_*`)
  - B: courses (`list`, `detail`, `analytics`)
  - C: lessons (`player`, `_media_stage` finish, `_workspace_tabs`)
  - D: library + certificates (`index`, `verify`) + notifications + profile
  - E: chat (`chat/index` + `partials/chat_window`)
  - F: shared partials (`context_panel`, `command_palette`, `bottom_nav`,
    `media_viewer`, `pdf_viewer`, `ai_tutor_window`)

  Each subagent: `{% load i18n %}`, wrap text + attributes, convert directional
  utilities to logical, add strings bundles for that page's inline JS, and
  deliver its **canary-phrase list**. No subagent runs `makemessages` (avoids
  `.po` merge conflicts).
- **Wave 2 — one agent, serial:** run `makemessages`; run
  `bootstrap_translations`; RTL screenshot sweep + `rtl.css` fixes; finish
  `i18n_coverage_verify.py` with all canary lists; run the full gate; update
  `DESIGN_SYSTEM.md` and memory.

## Files

**New:** `apps/core/__init__.py`, `apps/core/apps.py`,
`apps/core/templatetags/__init__.py`, `apps/core/templatetags/al_i18n.py`;
`i18n_coverage_verify.py`; `i18n_rtl_sweep.py`;
`docs/i18n_translation_review.md`; `docs/rtl_guide.md`.

**Modified:** `config/settings/base.py` (INSTALLED_APPS, optional `xx`);
~18 templates / partials (list above); `static/css/rtl.css`;
`templates/base.html`; `apps/accounts/management/commands/bootstrap_translations.py`
(`--pseudo`); `locale/{fr,kri,ar}/LC_MESSAGES/django.{po,mo}`;
`DESIGN_SYSTEM.md`; `MEMORY.md` + new memory file.

## Risks

- **Ollama availability** at Wave 2 — mitigated by the fallback above.
- **`.po` merge conflicts** — mitigated by keeping `makemessages` in Wave 2 only.
- **Inline-JS string volume in `chat/index` and `lessons/player`** — largest
  unknowns; subagents E and C get the most latitude to add bundle entries.
- **`makemessages` xgettext on this host** — the `bootstrap_translations`
  docstring states the template (`django` domain) path works; only the JS
  (`djangojs`) path is broken, which Approach C avoids.
