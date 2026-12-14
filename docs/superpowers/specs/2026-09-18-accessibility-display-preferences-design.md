# Accessibility & Dynamic Font Size Management — Design

## 1. Goal

Add a settings surface (`/settings/`) where an authenticated user can control
text size, a width mode for reading-style pages, and three accessibility
reading modes (High Readability, Reading Assistance, Senior Friendly), with
instant client-side effect and no page reload. Choices persist to the
database and follow the user across devices. Admins get global
defaults/bounds via the existing `SystemConfig` mechanism.

This closes two long-standing gaps this codebase already half-built and never
wired up: a 4-step `data-fontsize` scaling mechanism and a `data-motion`
manual reduced-motion toggle both exist in `templates/base.html` today but no
UI exposes either of them.

**Revision note (post-approval):** the original design assumed a
"guest persists to `localStorage`, reconciles into the DB on login" flow,
matching the source brief's generic-web-app assumption. Investigation during
planning found this app has no anonymous-browsing surface at all —
`appShell()`'s `init()` (`base.html:2293`) hard-redirects any unauthenticated
visitor to `/login/`, and `/login/`+`/register/` run on a separate,
lightweight `auth_base.html` shell that never loads `appShell()` in the first
place. There is therefore no real "browsing as a guest" scenario for these
preferences to apply to. Per a follow-up decision, `/settings/` requires
login like every other interior page, all five preferences are DB-backed
from the start, and there is no `localStorage` tier or reconciliation logic
for them. This also removes the FOUC concern the original design solved with
a pre-paint-script localStorage read: since the app is gated, the server
already has `request.user` on every page and renders the correct values
directly into the first HTML response (§4.4, §4.9) — no client-side seeding
step is needed at all. Every mention of guest/localStorage persistence
below is superseded by this note.

**Revision note (final fix wave, 2026-09-18):** the assumption above — that
"the app requires login" makes the SSR `style`/`data-*` attributes correct
on first paint — turned out to be false. This app's login flow never
establishes a Django session; it only issues JWTs stored in `localStorage`
and consumed client-side by `Auth.apiFetch()`. `request.user` in the
`accessibility()` context processor is therefore **anonymous on nearly every
request**, including for a fully logged-in user, so the SSR attributes in
§4.4/§4.9 render the *admin default*, not the signed-in user's real
preference — they are a safe static-default layer that prevents a flash of
unstyled content before Alpine hydrates, not the primary personalization
mechanism as originally written. Real personalization happens client-side:
a hydration fetch in `appShell().init()` (`GET /api/v1/users/preferences/`)
applies the real per-user value after login, and — as of this fix wave — a
`localStorage` cache (`al-pref-cache`, written by `persistPreference()` and
by the hydration fetch) is also read by the pre-paint `<script>` in `<head>`,
so a *repeat* visit on the same device shows the correct value with no
visible flash even before hydration completes. §4.4's claim ("No pre-paint-
script changes are needed for any of this... already correct on first paint
because the app requires login") is corrected by this note: the pre-paint
script *does* now read and apply the preference cache.

## 2. Scope

**In scope:**
- `UserPreference` model (`apps/accounts`) + a `preferences` action on the
  existing `UserViewSet`.
- Replacing `base.html`'s dead 4-step `%`-based font-scale mechanism with an
   8-step, px-based CSS-variable mechanism, wired to real UI for the first
  time.
- A new "width mode" that widens specific reading-style page containers
  (library detail and similar), **not** a change to the app's fluid/full-bleed
  dashboard, table, and form layouts.
- Three new toggles (High Readability, Reading Assistance, Senior Friendly)
  as `data-*` attributes + CSS blocks, following the same pattern as the
  existing `elderly`/`contrast` theme blocks.
- `/settings/` page (`apps/accounts`, `page()` helper, matches `/profile/`'s
  pattern) + `static/js/accessibility.js`.
- Admin defaults/bounds as `SystemConfig` rows under an `accessibility.*` key
  namespace, read through one small helper.
- Tests (`apps/accounts` model/API tests + `settings_verify.py`).

**Out of scope:**
- Any change to the color-theme system itself (`light/dark/contrast/
  children/elderly` stay as-is; Senior Friendly is a fully independent
  toggle, not an alias for the `elderly` theme, per the earlier design
  discussion).
- A new admin_tools template page for `SystemConfig` — it's edited via
  Django admin today for every other key; these new keys follow suit.
- Widening the app's core fluid grid layout (`.al-page`'s `max-width:none`
  is intentional existing behavior and stays).
- `apps.sync` conflict-resolution wiring for the declared-but-unimplemented
  `user_preference` entity type — a plain authenticated REST endpoint is
  enough for a display preference; no concurrent-edit conflict story is
  needed here.

## 3. Global constraints

- No Tailwind rebuild expected: the font-scaling mechanism works by setting
  `html`'s `font-size` via a CSS custom property, which cascades through
  Tailwind's default `rem`-based type scale (`tailwind.config.js` doesn't
  override `fontSize`, confirmed) with zero new utility classes. The width
  mode and the three toggles are hand-written CSS added to `base.html`'s
  existing inline `<style>` block, matching the `elderly`/`contrast` pattern
  — not Tailwind utilities either. If any genuinely new Tailwind utility
  class combo turns out to be needed on `/settings/`'s markup, run
  `npm run build:css`, bump `?v=` in both `base.html` and `auth_base.html`,
  and commit per §11.
- New strings wrapped in `{% trans %}` / `gettext()`; catalogs regenerated
  and committed (`al_makemessages` + `bootstrap_translations`).
- `UserPreference.id` is a UUID pk (`default=uuid.uuid4`), matching every
  other user-facing model in this codebase — mirrors `UserMFA`'s exact shape
  (`apps/accounts/models.py:480-502`), not `NotificationPreference`'s
  (default `AutoField`, and its whole `NotificationPreferenceViewSet` is
  dead code — zero references from any template/JS — so it is a pattern to
  avoid, not follow).
- Preference writes are exposed as an `@action` on `UserViewSet`
  (`/api/v1/users/preferences/`), following the `ai_tts_prefs` /
  `me` pattern (`apps/accounts/views.py:109-121,235-256`) — the one
  per-user-preference convention in this codebase that is actually wired to
  the frontend — not a separately router-registered `ModelViewSet`.
- `templates/base.html` currently has an unrelated uncommitted sidebar nav
  reorg (Profile link moved into the bottom user-block). It touches lines
  ~1582-1730 only; every change in this spec touches the `<head>`, the inline
  `<style>` block, and the `appShell()` script (lines 2-67, ~718-738,
  2148-2269) — no overlap. The new `/settings/` nav link is added next to the
  already-relocated Profile link in that bottom user-block, building on top
  of that WIP rather than reverting it.

## 4. Approach

### 4.1 Data model

`apps/accounts/models.py`, new model mirroring `UserMFA`'s shape exactly:

```python
class UserPreference(models.Model):
    """Per-user display/accessibility preferences (font size, width, reading modes)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='preferences')
    font_size = models.PositiveSmallIntegerField(default=16)
    width_mode = models.CharField(max_length=20, choices=[('standard', 'Standard'), ('wide', 'Wide')], default='standard')
    high_readability = models.BooleanField(default=False)
    reading_assistance = models.BooleanField(default=False)
    senior_friendly = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'user_preferences'
        verbose_name = _('user preference')
        verbose_name_plural = _('user preferences')

    def __str__(self):
        return f"UserPreference<{self.user_id} font={self.font_size} width={self.width_mode}>"
```

New migration in `apps/accounts/migrations/`.

`ALLOWED_FONT_SIZES = [12, 14, 16, 18, 20, 22, 24, 28]` lives in
`apps/accounts/models.py` (or a small `apps/accounts/constants.py` if one
already exists — verify at implementation time) and is imported by both the
serializer (server-side validation) and, via a template context var, by the
JS (client-side stepper bounds) so the two never drift.

### 4.2 Admin defaults — `SystemConfig`

New module `apps/analytics/accessibility_defaults.py`:

```python
from .models import SystemConfig

DEFAULTS = {
    'default_font_size': 16,
    'min_font_size': 12,
    'max_font_size': 28,
    'default_width_mode': 'standard',
    'default_high_readability': False,
    'default_reading_assistance': False,
    'default_senior_friendly': False,
}

def get_accessibility_defaults():
    """Admin-configured accessibility defaults, self-correcting against nonsense config."""
    values = dict(DEFAULTS)
    rows = SystemConfig.objects.filter(key__startswith='accessibility.', is_active=True).values_list('key', 'value')
    for key, value in rows:
        short = key.split('.', 1)[1]
        if short in values:
            values[short] = value
    lo, hi = values['min_font_size'], values['max_font_size']
    if lo > hi:
        lo, hi = hi, lo
    values['min_font_size'], values['max_font_size'] = lo, hi
    values['default_font_size'] = min(max(values['default_font_size'], lo), hi)
    return values
```

No existing helper reads `SystemConfig` by key prefix anywhere in the
codebase (verified) — this is new, self-contained, and used by both the
context processor (§4.6) and the `UserPreference` serializer's `font_size`
validator (clamp/reject outside `[min_font_size, max_font_size]`, and reject
values not in `ALLOWED_FONT_SIZES`). Admins edit the `accessibility.*` rows
through the existing `SystemConfigViewSet`/Django admin — no new admin page.

### 4.3 API

`apps/accounts/serializers.py`:

```python
class UserPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserPreference
        fields = ['font_size', 'width_mode', 'high_readability', 'reading_assistance', 'senior_friendly', 'updated_at']
        read_only_fields = ['updated_at']

    def validate_font_size(self, value):
        defaults = get_accessibility_defaults()
        if value not in ALLOWED_FONT_SIZES:
            raise serializers.ValidationError('Font size must be one of the supported steps.')
        if not (defaults['min_font_size'] <= value <= defaults['max_font_size']):
            raise serializers.ValidationError('Font size is outside the configured range.')
        return value
```

`apps/accounts/views.py`, new action on `UserViewSet`:

```python
@action(detail=False, methods=['get', 'patch'], url_path='preferences')
def preferences(self, request):
    pref, _ = UserPreference.objects.get_or_create(user=request.user)
    if request.method == 'PATCH':
        serializer = UserPreferenceSerializer(pref, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        # skip the write entirely if nothing actually changed
        changed = {k: v for k, v in serializer.validated_data.items() if getattr(pref, k) != v}
        if changed:
            serializer.save()
        return Response(UserPreferenceSerializer(pref).data)
    return Response(UserPreferenceSerializer(pref).data)
```

Routes at `/api/v1/users/preferences/` (sibling to `/api/v1/users/me/`), no
new router registration needed — `UserViewSet` is already registered.
`IsAuthenticated` (the DRF default already applied to `UserViewSet`) means
users can only ever read/write their own row via `request.user` — no
object-level permission class needed since there's no lookup by id.

### 4.4 Font scaling — replacing the dead mechanism

Delete the existing CSS (`base.html:718-722`):
```css
html[data-fontsize="s"]  { font-size: 87.5%; }
html[data-fontsize="m"]  { font-size: 100%; }
html[data-fontsize="l"]  { font-size: 112.5%; }
html[data-fontsize="xl"] { font-size: 125%; }
```
Replace with:
```css
:root { --al-font-size: 16px; }
html { font-size: var(--al-font-size); }
```

`<html>` tag (`base.html:2-6`): drop `:data-fontsize="fontScale"`, add a
**server-rendered** inline style for the zero-FOUC initial value (the app is
gated — every render of this tag has `request.user` available via the
context processor in §4.9) alongside the existing Alpine bindings, which take
over reactively after hydration:

```django
<html lang="{{ LANGUAGE_CODE }}" dir="{% if LANGUAGE_BIDI %}rtl{% else %}ltr{% endif %}" x-data="appShell()"
      data-workspace="{% block workspace %}{{ workspace }}{% endblock %}"
      style="--al-font-size:{{ user_preference.font_size|default:16 }}px"
      :style="'--al-font-size:' + fontSize + 'px'"
      :class="(sidebarCollapsed ? 'sidebar-collapsed ' : '') + (contextOpen ? 'context-open ' : '') + (focusMode ? 'focus-mode ' : '') + (courseMode ? 'course-mode ' : '') + (lessonFocus ? 'lesson-focus' : '')"
      :data-theme="theme" :data-motion="reduceMotion ? 'reduce' : ''"
      data-width="{{ user_preference.width_mode|default:'standard' }}" :data-width="widthMode"
      data-readability="{% if user_preference.high_readability %}high{% endif %}" :data-readability="highReadability ? 'high' : ''"
      data-reading-assist="{% if user_preference.reading_assistance %}on{% endif %}" :data-reading-assist="readingAssistance ? 'on' : ''"
      data-senior="{% if user_preference.senior_friendly %}on{% endif %}" :data-senior="seniorFriendly ? 'on' : ''"
      :data-child-preset="theme==='children' ? childrenPreset : null">
```

(Alpine's `:style`/`:data-*` bindings overwrite the plain attribute the
moment Alpine hydrates — the plain attribute only has to be right for the
handful of frames before that.)

`appShell()` state (`base.html:2176-2196`): rename `fontScale` → `fontSize`
(now an integer), add `widthMode`, `highReadability`, `readingAssistance`,
`seniorFriendly` — all seeded from the same server-rendered `user_preference`
context var via a JSON island (§4.9), not `localStorage`:

```js
fontSize: window.AL_USER_PREF.font_size,
widthMode: window.AL_USER_PREF.width_mode,
highReadability: window.AL_USER_PREF.high_readability,
readingAssistance: window.AL_USER_PREF.reading_assistance,
seniorFriendly: window.AL_USER_PREF.senior_friendly,
accessibilityDefaults: window.AL_ACCESSIBILITY_DEFAULTS,
```

Mutators replacing `setFontScale(s)` — no `localStorage` involved anywhere;
the DB (via debounced PATCH) is the only persistence:

```js
setFontSize(px) {
  const allowed = [12, 14, 16, 18, 20, 22, 24, 28];
  px = allowed.reduce((a, b) => Math.abs(b - px) < Math.abs(a - px) ? b : a);
  const d = this.accessibilityDefaults;
  px = Math.min(d.max_font_size, Math.max(d.min_font_size, px));
  this.fontSize = px;
  this.persistPreference({ font_size: px });
},
stepFontSize(dir) {
  const allowed = [12, 14, 16, 18, 20, 22, 24, 28];
  const i = allowed.indexOf(this.fontSize);
  const next = allowed[Math.min(allowed.length - 1, Math.max(0, (i === -1 ? 3 : i) + dir))];
  this.setFontSize(next);
},
resetFontSize() { this.setFontSize(this.accessibilityDefaults.default_font_size); },
setWidthMode(mode) {
  this.widthMode = mode;
  this.persistPreference({ width_mode: mode });
},
toggleHighReadability() {
  this.highReadability = !this.highReadability;
  this.persistPreference({ high_readability: this.highReadability });
},
toggleReadingAssistance() {
  this.readingAssistance = !this.readingAssistance;
  this.persistPreference({ reading_assistance: this.readingAssistance });
},
toggleSeniorFriendly() {
  this.seniorFriendly = !this.seniorFriendly;
  if (this.seniorFriendly) {
    this._preSeniorFontSize = this.fontSize;
    this.setFontSize(24);
  } else {
    this.setFontSize(this._preSeniorFontSize || this.accessibilityDefaults.default_font_size);
  }
  this.persistPreference({ senior_friendly: this.seniorFriendly });
},
persistPreference(patch) {
  clearTimeout(this._prefSaveTimer);
  this._prefSaveTimer = setTimeout(() => {
    Auth.apiFetch('/api/v1/users/preferences/', { method: 'PATCH', body: JSON.stringify(patch) })
      .catch(() => {}); // best-effort; UI already reflects the change regardless of network state
  }, 400);
},
```

`this._preSeniorFontSize` is a plain in-memory (non-reactive, non-persisted)
JS property — it only needs to survive the current page session for the
"restore prior size on disable" interaction; if the user reloads with Senior
Friendly still on, disabling it after a reload falls back to
`accessibilityDefaults.default_font_size`, which is an acceptable edge case
(matches the "restore... rather than blindly resetting" *intent* without a
6th DB column dedicated to a transient recall value).

`setTheme()`'s `elderly` side-effect (`base.html:2259-2269`) updates from the
old step-name comparison to the new px value: `if (this.fontSize <= 16)
this.setFontSize(18);` (same "only bump if not already bumped" intent).

No pre-paint-script changes are needed for any of this — see the revision
note in §1: the server-rendered `style`/`data-*` attributes above are already
correct on first paint because the app requires login before any of these
attributes are ever displayed.

### 4.5 Width mode

Scoped to reading-style page containers, not the fluid dashboard/table/form
grid (`.al-page`'s `max-width:none` is intentional and untouched). Confirmed
existing reading-width container: `templates/library/detail.html:7`,
`<div class="al-page py-8 max-w-5xl">`. During implementation, verify which
of the other `max-w-(prose|3xl|4xl|2xl)` hits found in `teach/builder.html`,
`courses/detail.html`, `certificates/index.html`, `ai_tutor/chat.html`,
`livestream/watch.html` are similarly page-root reading containers (paired
with `.al-page`) versus incidental narrow elements (a paragraph, a modal
panel) — only page-root containers get the override. New CSS in `base.html`
(same section as the `elderly`/`contrast` blocks):

```css
html[data-width="wide"] .al-page.max-w-5xl,
html[data-width="wide"] .al-page.max-w-4xl,
html[data-width="wide"] .al-page.max-w-3xl,
html[data-width="wide"] .al-page.max-w-2xl {
  max-width: 88rem;
}
```

`<html>` gains `:data-width="widthMode"` binding. No mobile-specific
override needed: `.al-page`'s existing `padding-inline: clamp(...)` gutter
and the surrounding grid already prevent overflow regardless of the
`max-width` value on a wide viewport-constrained container — `max-width`
never causes horizontal scroll on its own, only `width`/fixed pixel values
would.

### 4.6 High Readability / Reading Assistance

New CSS blocks in `base.html`, same attribute-selector style as
`[data-theme="elderly"]`:

```css
[data-readability="high"] { line-height: 1.7; }
[data-readability="high"] *:focus-visible { outline: 3px solid var(--t-primary) !important; outline-offset: 2px; }
[data-readability="high"] .al-btn, [data-readability="high"] .al-field__control { border-width: 1.5px; }

[data-reading-assist="on"] body { font-family: "Segoe UI", system-ui, sans-serif !important; }
[data-reading-assist="on"] p, [data-reading-assist="on"] li {
  letter-spacing: 0.02em; word-spacing: 0.06em; line-height: 1.65;
}
```

`<html>` gains `:data-readability="highReadability ? 'high' : ''"` and
`:data-reading-assist="readingAssistance ? 'on' : ''"` bindings — matching
the ternary-to-explicit-string style the existing `:data-motion="reduceMotion
? 'reduce' : ''"` binding already uses (`base.html:5`), rather than binding
the raw boolean (which Alpine would stringify to the literal `"true"`/`"false"`
attribute values — functionally workable but inconsistent with this
codebase's established pattern for attribute-driven CSS state). Reading
Assistance drops
only the Google Font (`Source Sans 3`) in favor of the already-declared
system fallback (`base.html:123`) — no new font dependency, per the "don't
introduce an external font unless one is already used" rule.

### 4.7 Senior Friendly

```css
[data-senior="on"] .al-btn { min-height: 48px; padding-inline: 1.1em; }
[data-senior="on"] .al-field__control { min-height: 48px; }
[data-senior="on"] .al-nav-link { min-height: 48px; }
[data-senior="on"] *:focus-visible { outline: 3px solid var(--t-primary) !important; outline-offset: 3px; }
```

`<html>` gains `:data-senior="seniorFriendly ? 'on' : ''"` (same ternary
style as §4.6). Font-size interaction (set
24px on enable, restore prior value on disable) is handled in
`toggleSeniorFriendly()` above, per the earlier design decision that this is
a fully independent toggle from color theme.

### 4.8 `/settings/` page

`config/urls.py`: `path('settings/', page('accounts/settings.html'),
name='settings')` — identical pattern to `/profile/` (`page()` passes no
custom context of its own, but `render()` still runs every registered
context processor, so `user_preference`/`accessibility_defaults_json` from
§4.9 are present; the page loads everything else client-side via
`appShell()`'s already-hydrated state plus `Auth.apiFetch()`, matching how
every other `page()`-rendered template in this app works). Reaching
`/settings/` at all already requires login — `appShell()`'s `init()`
redirects otherwise, same as every other interior page (§1 revision note).

`templates/accounts/settings.html` — sections matching the approved mockup
exactly: Text (3-way radio labeled Small/Standard/Large, mapped explicitly to
`fontSize` values 14/16/20 — **not** the 8-step table's own "Large" label,
which is 18; the two scales share numbers but not names, resolved this way
during design review, see the brainstorming conversation). The radio reflects
whichever of `{14, 16, 20}` currently matches `fontSize` exactly and shows no
selection when the steppers land on 12/18/22/24/28. A−/Reset/A+ call
`stepFontSize(-1)`/`resetFontSize()`/`stepFontSize(1)`, walking the full
8-value array regardless of what the radio shows. A live preview paragraph
is styled with `:style="'font-size:' + fontSize + 'px'"`),
Width (2-way radio bound to `widthMode`), Reading (3 checkboxes bound to
`highReadability`/`readingAssistance`/`seniorFriendly`). All controls call
`appShell()`'s methods directly (nested `x-data` inherits ancestor scope in
this codebase's existing Alpine components — see the topbar theme dropdown,
`base.html:1386-1434`, which already calls `setTheme()` the same way) — no
new store, no prop drilling.

**Scope correction from the approved design:** the design conversation
described a POST-able `<form>` that degrades to a working page reload with
JS off, matching the source brief's general "progressive enhancement"
requirement (§14 there). Investigation found this app has exactly one
deliberate JS-optional surface in the entire codebase — the Library
(`apps/library/views_web.py`, called out explicitly in CLAUDE.md as the
exception) — and every other page, including `/profile/`, is 100%
client-driven: no server-side form POST handling anywhere else to follow as
a pattern, and Alpine/appShell (sidebar, nav, avatar, theme, toasts) are
already non-functional with JS disabled regardless of what `/settings/`
itself does. Building a bespoke POST-handling view here would be new
architecture invented for a scenario (a JS-disabled visitor operating inside
a JS-dependent shell) that doesn't meaningfully arise in this app. `/settings/`
instead follows `/profile/`'s exact pattern: real `<input type="radio">`/
`<input type="checkbox">` elements with `<label for>` (keyboard/screen-reader
accessible on their own merits), state and persistence entirely through
`appShell()` + `Auth.apiFetch()`, no `<form>`/POST/server view beyond the
plain `page()` route.

New nav link added next to the already-relocated Profile link in the bottom
user-block (`base.html`'s current WIP state, ~line 1718+), not under a
revived "Settings" section-label (that section was intentionally removed by
the in-progress nav reorg).

`static/js/accessibility.js` — the page's `accessibilitySettings()` Alpine
component (preview text, save-status indicator only; all actual state
mutation delegates to `appShell()`'s methods as above). Added as a `<script
defer>` before the Alpine CDN tag (`base.html:1902`), same rule as every
other component file in this codebase.

### 4.9 Context processor — preferences + admin defaults on every page

`apps/core/context_processors.py`, new function alongside the existing
`workspace()`:

```python
import json

def accessibility(request):
    from apps.analytics.accessibility_defaults import get_accessibility_defaults
    defaults = get_accessibility_defaults()
    pref = None
    if request.user.is_authenticated:
        from apps.accounts.models import UserPreference
        pref, _ = UserPreference.objects.get_or_create(user=request.user)
    pref_data = {
        'font_size': pref.font_size if pref else defaults['default_font_size'],
        'width_mode': pref.width_mode if pref else defaults['default_width_mode'],
        'high_readability': pref.high_readability if pref else defaults['default_high_readability'],
        'reading_assistance': pref.reading_assistance if pref else defaults['default_reading_assistance'],
        'senior_friendly': pref.senior_friendly if pref else defaults['default_senior_friendly'],
    }
    return {
        'user_preference': pref_data,
        'accessibility_defaults_json': json.dumps(defaults),
        'user_preference_json': json.dumps(pref_data),
    }
```

One indexed `OneToOne` lookup (`get_or_create`) per authenticated request —
comparable in cost to `workspace()`'s existing per-request work, and it's
what makes the `<html style="--al-font-size:{{ user_preference.font_size }}px" ...>`
SSR values in §4.4 correct on the very first response with no separate seed
step. Unauthenticated requests (only `auth_base.html` pages, per §1's
revision note) get pure admin defaults and never call `UserPreference.
objects.get_or_create` — no wasted row-creation for visitors who will never
see this page in the first place. Registered in `config/settings/base.py`'s
`TEMPLATES[0]['OPTIONS']['context_processors']` as
`'apps.core.context_processors.accessibility'`.

Rendered once in `base.html`'s `<head>` as two JSON islands (matching the
existing `AL_ENUMS` island pattern):

```django
<script id="al-accessibility-defaults" type="application/json">{{ accessibility_defaults_json|safe }}</script>
<script id="al-user-preference" type="application/json">{{ user_preference_json|safe }}</script>
```

`appShell()`'s state initializers (§4.4) read `window.AL_ACCESSIBILITY_DEFAULTS`/
`window.AL_USER_PREF` — two small inline `<script>` tags right after the two
islands parse them once into `window` (same technique `AL_ENUMS` already
uses), so the state initializers can reference them as plain globals instead
of re-parsing DOM text at construction time.

## 5. Testing

Backend (`apps/accounts/tests.py` or a new `tests/test_accessibility_preferences.py`,
matching this repo's plain-fixture style, no `factories.py`):
- `UserPreference` defaults on creation.
- `font_size` validation: accepts all 8 allowed values, rejects an
  in-between value (e.g. 15), rejects a value outside `SystemConfig`'s
  configured min/max.
- `GET`/`PATCH /api/v1/users/preferences/` — authenticated round-trip,
  partial update doesn't clobber other fields, unauthenticated request
  rejected, no-op PATCH (identical values) doesn't hit `save()` (assert via
  `updated_at` unchanged).
- `get_accessibility_defaults()` clamps a misconfigured `min > max` and a
  `default` outside `[min, max]`.

Frontend/manual (no automated JS suite exists in this codebase for
Alpine components — matches the precedent already set for the KPI-rollup
chart extraction): run the dev server and verify on `/settings/` — all 8
font steps via stepper, 3-way radio, Reset; width mode on
`/library/<slug>/` (the confirmed reading-width page); all three checkboxes;
reload to confirm DB persistence; log in as a second account to confirm the
first account's preferences don't leak across users. Spot-check at
375px/768px for horizontal scroll on `/settings/`, `/dashboard/`,
`/library/<slug>/`, and one admin table page.

New `settings_verify.py` at repo root, matching `library_verify.py`'s exact
in-process `django.setup()` + `Client()` shape: renders `/settings/`
logged-out (200, admin-defaults context, no `UserPreference` row created)
and logged-in (200, real `user_preference` context), PATCHes
`/api/v1/users/preferences/` with a valid and an invalid `font_size`, and
confirms a second user's `GET` never reflects the first user's saved values.

## 6. Rollout notes

New migration (`UserPreference`). No `npm run build:css` expected (§3). i18n
catalogs regenerated for the new settings-page strings. No changes to
`apps.sync`. `SystemConfig` rows for the new `accessibility.*` keys are
created lazily by `get_accessibility_defaults()`'s in-memory fallback — no
data migration required; an admin who wants to override a default creates
the row via Django admin.

## 7. Open items

- **Resolved during implementation:**
  - Reading-width containers beyond `library/detail.html` (§4.5): verified `templates/library/detail.html` (`max-w-5xl`) and `templates/accounts/settings.html` (`max-w-2xl`) both match the `html[data-width="wide"] .al-page.max-w-*` rules and resolve to 88rem in Wide mode.
  - `ALLOWED_FONT_SIZES` placement: placed directly in `apps/accounts/models.py`.
