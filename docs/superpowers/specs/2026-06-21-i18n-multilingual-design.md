# i18n / Multilingual — Design (2026-06-21)

## Goal

Make PassMark Online usable in the languages of its audience. The Global UI/UX
Blueprint (§15) calls for **English, Krio, French, Arabic + RTL**. Today the app
is English-only: `USE_I18N=True` and `LANGUAGE_CODE` exist, but there is no
`LANGUAGES` setting, no `locale/`, no catalogs, and no switcher.

This first workstream delivers the **full mechanism** plus complete coverage of
the **global chrome** (which appears on every page) and the **key public pages**
(landing/auth/dashboard/courses). Remaining per-page strings are marked
incrementally later, guided by the documented pattern.

Scope decisions (confirmed with the user):
- **UI chrome only** — course/lesson *content* is not translated here.
- **Cookie/session switch, no URL prefixes** — least invasive given the custom
  URLConf, SPA pushState nav, and offline service-worker cache keys.
- **Ollama machine-bootstrap, flagged fuzzy** — ships a usable multilingual app
  now; FR/AR are decent, Krio (low-resource) is rough; fuzzy flags signal review.
- **Coverage:** global chrome + key pages + full mechanism + verify test.

## Languages

`en` (source/default), `kri` (Krio, ISO 639-3), `fr`, `ar` (RTL). Native labels
in the switcher: English / Krio / Français / العربية.

## Architecture

### Settings (`config/settings/base.py`)
- `from django.utils.translation import gettext_lazy as _`
- `LANGUAGES = [('en', _('English')), ('kri', _('Krio')), ('fr', _('French')), ('ar', _('Arabic'))]`
- `LOCALE_PATHS = [BASE_DIR / 'locale']`
- `django.middleware.locale.LocaleMiddleware` between Session and Common.
- `django.template.context_processors.i18n` added.

### URLs (`config/urls.py`)
- `i18n/` → `django.conf.urls.i18n` (the `set_language` view).
- `jsi18n/` → `JavaScriptCatalog` (defines `gettext`/`ngettext`/`interpolate` for JS).

### Two catalogs, one workflow
- **django.po** — `{% trans %}`/`{% blocktrans %}` in templates, `gettext_lazy`
  in Python. Extracted by `makemessages`.
- **djangojs.po** — `gettext()` in JS. Django's `makemessages -d djangojs` only
  scans `.js` *files*, never inline `<script>` or Alpine `x-text`. The dynamic
  chrome strings live there, so **`static/js/i18n.js`** lists every JS msgid as
  an extraction anchor (kept in sync with the runtime `gettext()` calls).

### Templates
- `<html lang="{{ LANGUAGE_CODE }}" dir="{% if LANGUAGE_BIDI %}rtl{% else %}ltr{% endif %}">`
  in `base.html` and `accounts/auth_base.html`.
- `<script src="{% url 'javascript-catalog' %}">` loaded before app JS.
- `partials/language_switcher.html` — POSTs to `set_language` with `language` +
  `next` (current path); native labels via `partials/_lang_label.html`.

### RTL
- `static/css/rtl.css`, gated behind `{% if LANGUAGE_BIDI %}`. The desktop shell
  is a CSS grid that already reverses column order under `dir="rtl"`; the file
  fixes the things grid does not (mobile drawer side, active-nav accent edge,
  fixed context panel side, floating button side, dropdown alignment, LTR
  numerals/code inside RTL prose).

## Tooling reality on this host

GNU gettext here is an ancient GnuWin32 build (v0.14): `xgettext` extracts but
**segfaults on `--version`** (breaks Django's `makemessages -d djangojs`),
`msgmerge` lacks `--previous`, and `xgettext` doesn't know JavaScript. So:

- **django.po** is produced by `manage.py makemessages` (works; the trailing
  msgmerge warning is harmless — the files are written completely).
- **djangojs.po** is built by the bootstrap command from `static/js/i18n.js`.
- **.mo** is compiled by **polib** (pure Python), not `compilemessages`.

## Bootstrap command (`manage.py bootstrap_translations`)

`apps/accounts/management/commands/bootstrap_translations.py`:
1. Syncs `djangojs.po` from `static/js/i18n.js` (gettext/ngettext regex).
2. Translates empty entries via local Ollama (`/api/generate`), marks them
   **fuzzy**, checkpoints every 10 entries, never aborts on a single failure.
3. Compiles `.po → .mo` with polib. **Critically**, it strips the fuzzy flag on
   a *copy* before compiling so the machine translations actually DISPLAY, while
   the source `.po` keeps its fuzzy markers for human review. (msgfmt/polib both
   exclude fuzzy from `.mo` by default — we deliberately override that.)

Flags: `--lang`, `--domain`, `--model`, `--compile-only`, `--no-compile`, `--force`.

## Coverage delivered

- `base.html` chrome: skip link, search, theme menu, language switcher, avatar
  menu, full sidebar (org, search, every section label + nav link), storage/sync
  footer, page footer, plus dynamic strings (net pill, sync status, theme labels,
  toasts) via `gettext`/`ngettext`.
- `accounts/auth_base.html` + `login.html` + `register.html`: all visible labels
  and inline-JS strings.
- Out of scope (documented follow-ups): full string coverage of every feature
  page and the large feature JS files (ai_tutor.js, player.js, chat, …); full
  RTL of every component; content translation; per-user profile language sync.

## Verification (`i18n_verify.py`)

urllib: `/jsi18n/` serves a catalog; `/login/` is English by default; under
`Accept-Language: fr` the page is `lang="fr"` with English replaced; under `ar`
it's `dir="rtl"`; the JS catalog is localized. Playwright: the switcher is
present, choosing Français reloads in French, choosing العربية flips to RTL, zero
console errors. Honors `PASSMARK_BASE`.

## Files

- **Edit:** `config/settings/base.py`, `config/urls.py`, `templates/base.html`,
  `templates/accounts/auth_base.html`, `login.html`, `register.html`,
  `requirements.txt`.
- **New:** `locale/{kri,fr,ar}/LC_MESSAGES/{django,djangojs}.{po,mo}`,
  `templates/partials/language_switcher.html`, `templates/partials/_lang_label.html`,
  `static/css/rtl.css`, `static/js/i18n.js`,
  `apps/accounts/management/commands/bootstrap_translations.py`, `i18n_verify.py`.
