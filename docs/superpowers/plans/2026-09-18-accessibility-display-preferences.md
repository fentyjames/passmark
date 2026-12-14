# Accessibility & Display Preferences Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Let an authenticated user control text size (8 steps, 12-28px), a
width mode for reading-style pages, and three accessibility reading modes
(High Readability, Reading Assistance, Senior Friendly) from a new
`/settings/` page, with instant client-side effect, no page reload, and
database persistence that follows the user across devices.

**Architecture:** A new `UserPreference` model (one row per user) is
exposed through a `preferences` action on the existing `UserViewSet`
(`/api/v1/users/preferences/`). A context processor makes both the current
user's preferences and admin-configured defaults/bounds (read from the
existing `SystemConfig` model) available on every page render, so
`templates/base.html`'s `<html>` tag can render the correct font-size/width/
toggle state directly into the first HTTP response (no flash of default
values — the whole app already requires login, so this is always accurate).
`appShell()`'s Alpine state takes over reactively after hydration, replacing
the base.html font-scale mechanism that already existed but was never wired
to any UI.

**Tech Stack:** Django 5 / DRF, Alpine.js 3 (no new JS dependency), existing
Tailwind build (no rebuild expected — see spec §3), SQLite (dev) / Postgres
(prod), pytest-django.

**Spec:** `docs/superpowers/specs/2026-09-18-accessibility-display-preferences-design.md`
(read both revision notes at the top before starting — the original design
was corrected twice during planning: the width-mode mechanism, and the
guest/localStorage tier being dropped entirely in favor of DB-only,
authenticated-only persistence).

## Global Constraints

- No `npm run build:css` expected — the font-scaling mechanism is a CSS
  custom property that cascades through Tailwind's existing `rem`-based
  type scale; the width/toggle CSS is hand-written, added to `base.html`'s
  existing inline `<style>` block, not new Tailwind utility classes.
- `UserPreference.id` is a UUID pk (`default=uuid.uuid4`), OneToOne to
  `settings.AUTH_USER_MODEL`, matching `UserMFA`'s exact shape
  (`apps/accounts/models.py:480-502`) — not `NotificationPreference`'s
  (default `AutoField`, and that whole ViewSet is dead code, zero frontend
  references — do not use it as a pattern).
- The preferences endpoint is a `@action` directly on `UserViewSet`
  (`apps/accounts/views.py`), following the `ai_tts_prefs` pattern
  (lines 235-256) — the one per-user-preference convention in this codebase
  actually wired to a frontend — not a separately router-registered
  `ModelViewSet`.
- **No `localStorage` tier, no guest persistence, no login-time
  reconciliation.** `/settings/` requires login exactly like every other
  interior page (`appShell()`'s `init()` already redirects unauthenticated
  visitors to `/login/` — `base.html:2293`). All five preferences are
  DB-backed from the very first write.
- No new Alpine component/JS file for `/settings/` — the page has no state
  of its own; every control binds directly to `appShell()`'s existing
  reactive scope (same technique the topbar theme dropdown already uses to
  call `setTheme()` without a `$root` prefix, `base.html:1386-1434`). This
  is a plan-level simplification of the spec's `static/js/accessibility.js`
  mention — behavior is identical, there is just nothing page-specific left
  to put in a dedicated component once the state lives on `appShell()`.
- New strings wrapped in `{% trans %}`; i18n catalogs regenerated and
  committed at the end (Task 8).
- `IsAuthenticated` (DRF default already on `UserViewSet`) is sufficient
  authorization — no object-level permission class needed since the
  `preferences` action only ever reads/writes `request.user`'s own row.
- Every task's migration/model/view changes must leave `pytest -q` and
  `manage.py makemigrations --check --dry-run` green before moving to the
  next task.

---

### Task 1: `UserPreference` model + migration + admin registration

**Files:**
- Modify: `apps/accounts/models.py` (append after `MFARecoveryCode`, which
  ends at line 526)
- Modify: `apps/accounts/admin.py`
- Create: `apps/accounts/migrations/0006_userpreference.py` (via
  `makemigrations`, not hand-written)
- Test: `tests/test_accounts.py` (append)

**Interfaces:**
- Produces: `apps.accounts.models.UserPreference` (fields: `font_size` int,
  `width_mode` str `'standard'|'wide'`, `high_readability` bool,
  `reading_assistance` bool, `senior_friendly` bool, `updated_at`
  datetime), `apps.accounts.models.ALLOWED_FONT_SIZES = [12, 14, 16, 18, 20,
  22, 24, 28]` — both consumed by Task 2 (validation) and Task 3
  (serializer/view).

- [x] **Step 1: Write the failing model test**

Append to `tests/test_accounts.py` (new class, after the existing
`TestAiTtsPrefs` class):

```python
@pytest.mark.django_db
class TestUserPreferenceModel:
    def test_defaults_on_creation(self, student_user):
        from apps.accounts.models import UserPreference
        pref = UserPreference.objects.create(user=student_user)
        assert pref.font_size == 16
        assert pref.width_mode == 'standard'
        assert pref.high_readability is False
        assert pref.reading_assistance is False
        assert pref.senior_friendly is False

    def test_one_to_one_with_user(self, student_user):
        from apps.accounts.models import UserPreference
        UserPreference.objects.create(user=student_user)
        assert student_user.preferences.font_size == 16

    def test_str(self, student_user):
        from apps.accounts.models import UserPreference
        pref = UserPreference.objects.create(user=student_user, font_size=20, width_mode='wide')
        assert str(student_user.id) in str(pref)
        assert '20' in str(pref)
```

- [x] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_accounts.py::TestUserPreferenceModel -v`
Expected: FAIL with `ImportError: cannot import name 'UserPreference'`

- [x] **Step 3: Add the model**

Append to `apps/accounts/models.py` (after line 526, the end of
`MFARecoveryCode`; `uuid`, `settings`, `models`, `_` are already imported at
the top of this file):

```python


ALLOWED_FONT_SIZES = [12, 14, 16, 18, 20, 22, 24, 28]


class UserPreference(models.Model):
    """Per-user display/accessibility preferences (font size, width, reading modes)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='preferences'
    )
    font_size = models.PositiveSmallIntegerField(default=16)
    width_mode = models.CharField(
        max_length=20,
        choices=[('standard', 'Standard'), ('wide', 'Wide')],
        default='standard',
    )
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

- [x] **Step 4: Generate and run the migration**

Run: `venv/Scripts/python.exe manage.py makemigrations accounts`
Expected: creates `apps/accounts/migrations/0006_userpreference.py`

Run: `venv/Scripts/python.exe manage.py migrate`
Expected: `Applying accounts.0006_userpreference... OK`

- [x] **Step 5: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_accounts.py::TestUserPreferenceModel -v`
Expected: 3 passed

- [x] **Step 6: Register in Django admin**

In `apps/accounts/admin.py`, add `UserPreference` to the existing import
line (currently `from .models import User, Organization, Group,
GroupMember, Device, AuditLog, UserMFA`) and append at the end of the file:

```python
@admin.register(UserPreference)
class UserPreferenceAdmin(admin.ModelAdmin):
    list_display = ('user', 'font_size', 'width_mode', 'high_readability',
                     'reading_assistance', 'senior_friendly', 'updated_at')
    list_filter = ('width_mode', 'high_readability', 'reading_assistance', 'senior_friendly')
    search_fields = ('user__email',)
    readonly_fields = ('created_at', 'updated_at')
```

- [x] **Step 7: Full regression check**

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: "No changes detected"

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: all tests pass (same pass count as before this task, plus the 3 new ones)

- [x] **Step 8: Commit**

```bash
git add apps/accounts/models.py apps/accounts/admin.py apps/accounts/migrations/0006_userpreference.py tests/test_accounts.py
git commit -m "feat(accounts): add UserPreference model for accessibility settings"
```

---

### Task 2: Admin-configurable defaults — `get_accessibility_defaults()`

**Files:**
- Create: `apps/analytics/accessibility_defaults.py`
- Test: `tests/test_analytics.py` if it exists, else
  `tests/test_accessibility_defaults.py` (check which exists first — run
  `ls tests/ | grep analytics` before choosing the file)

**Interfaces:**
- Consumes: `apps.analytics.models.SystemConfig` (`key`, `value` JSONField,
  `is_active`) — existing model, no changes.
- Produces: `get_accessibility_defaults() -> dict` with keys
  `default_font_size`, `min_font_size`, `max_font_size`,
  `default_width_mode`, `default_high_readability`,
  `default_reading_assistance`, `default_senior_friendly` — consumed by
  Task 3 (serializer validation) and Task 4 (context processor).

- [x] **Step 1: Check which test file to extend**

Run: `ls tests/ | grep -i analytics`

If `tests/test_analytics.py` exists, append the new test class there
(follow its existing fixture style). If it does not exist, create
`tests/test_accessibility_defaults.py` with the header
`"""Tests for apps.analytics.accessibility_defaults."""` and the same
`import pytest` / `@pytest.mark.django_db` style as `tests/test_accounts.py`.

- [x] **Step 2: Write the failing test**

```python
import pytest


@pytest.mark.django_db
class TestGetAccessibilityDefaults:
    def test_returns_hardcoded_defaults_when_no_systemconfig_rows(self):
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        d = get_accessibility_defaults()
        assert d == {
            'default_font_size': 16,
            'min_font_size': 12,
            'max_font_size': 28,
            'default_width_mode': 'standard',
            'default_high_readability': False,
            'default_reading_assistance': False,
            'default_senior_friendly': False,
        }

    def test_reads_overrides_from_systemconfig(self):
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.default_font_size', value=20)
        SystemConfig.objects.create(key='accessibility.default_width_mode', value='wide')
        d = get_accessibility_defaults()
        assert d['default_font_size'] == 20
        assert d['default_width_mode'] == 'wide'
        assert d['max_font_size'] == 28  # untouched key keeps its hardcoded default

    def test_ignores_inactive_rows(self):
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.default_font_size', value=24, is_active=False)
        d = get_accessibility_defaults()
        assert d['default_font_size'] == 16

    def test_clamps_misconfigured_min_greater_than_max(self):
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.min_font_size', value=28)
        SystemConfig.objects.create(key='accessibility.max_font_size', value=12)
        d = get_accessibility_defaults()
        assert d['min_font_size'] == 12
        assert d['max_font_size'] == 28

    def test_clamps_default_outside_min_max(self):
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.default_font_size', value=40)
        SystemConfig.objects.create(key='accessibility.max_font_size', value=28)
        d = get_accessibility_defaults()
        assert d['default_font_size'] == 28
```

- [x] **Step 3: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_accessibility_defaults.py -v`
(or the analytics test file path chosen in Step 1)
Expected: FAIL with `ModuleNotFoundError: No module named 'apps.analytics.accessibility_defaults'`

- [x] **Step 4: Write the implementation**

Create `apps/analytics/accessibility_defaults.py`:

```python
"""Admin-configurable accessibility defaults, stored as SystemConfig rows
under the 'accessibility.*' key namespace. Self-corrects against a
misconfigured min/max/default combination so a bad admin edit can't break
font sizing app-wide — see CLAUDE.md §0 on SystemConfig for the reuse
rationale.
"""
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
    values = dict(DEFAULTS)
    rows = SystemConfig.objects.filter(
        key__startswith='accessibility.', is_active=True
    ).values_list('key', 'value')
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

- [x] **Step 5: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_accessibility_defaults.py -v`
Expected: 5 passed

- [x] **Step 6: Commit**

```bash
git add apps/analytics/accessibility_defaults.py tests/test_accessibility_defaults.py
git commit -m "feat(analytics): add get_accessibility_defaults() helper for SystemConfig-backed a11y defaults"
```

(Substitute the actual test file path from Step 1 if it turned out to be
`tests/test_analytics.py` instead.)

---

### Task 3: `UserPreferenceSerializer` + `UserViewSet.preferences` action

**Files:**
- Modify: `apps/accounts/serializers.py` (append after `AuditLogSerializer`,
  which ends at line 284)
- Modify: `apps/accounts/views.py` (add import, add action after
  `ai_tts_prefs`, which ends at line 256)
- Test: `tests/test_accounts.py` (append)

**Interfaces:**
- Consumes: `apps.accounts.models.UserPreference`, `ALLOWED_FONT_SIZES`
  (Task 1); `apps.analytics.accessibility_defaults.get_accessibility_defaults`
  (Task 2).
- Produces: `GET/PATCH /api/v1/users/preferences/` (DRF route name
  `user-preferences`, matching the `user-ai-tts-prefs` naming convention) —
  consumed by Task 5/6/7's frontend code and Task 9's verify script.

- [x] **Step 1: Write the failing API tests**

Append to `tests/test_accounts.py` (new class):

```python
@pytest.mark.django_db
class TestUserPreferences:
    def test_requires_authentication(self, api_client):
        url = reverse('user-preferences')
        assert api_client.get(url).status_code in (
            status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_get_creates_row_with_defaults(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        response = api_client.get(reverse('user-preferences'))
        assert response.status_code == status.HTTP_200_OK
        assert response.data['font_size'] == 16
        assert response.data['width_mode'] == 'standard'
        from apps.accounts.models import UserPreference
        assert UserPreference.objects.filter(user=student_user).exists()

    def test_patch_updates_and_partial_update_preserves_other_fields(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        url = reverse('user-preferences')
        r1 = api_client.patch(url, {'font_size': 20}, format='json')
        assert r1.status_code == status.HTTP_200_OK
        assert r1.data['font_size'] == 20
        r2 = api_client.patch(url, {'high_readability': True}, format='json')
        assert r2.status_code == status.HTTP_200_OK
        assert r2.data['high_readability'] is True
        assert r2.data['font_size'] == 20  # untouched by the second PATCH

    def test_patch_rejects_font_size_not_in_allowed_steps(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        response = api_client.patch(reverse('user-preferences'), {'font_size': 15}, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'font_size' in response.data

    def test_patch_rejects_font_size_outside_configured_range(self, api_client, student_user):
        from apps.analytics.models import SystemConfig
        SystemConfig.objects.create(key='accessibility.max_font_size', value=20)
        api_client.force_authenticate(user=student_user)
        response = api_client.patch(reverse('user-preferences'), {'font_size': 24}, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_noop_patch_does_not_bump_updated_at(self, api_client, student_user):
        api_client.force_authenticate(user=student_user)
        url = reverse('user-preferences')
        api_client.patch(url, {'font_size': 20}, format='json')
        from apps.accounts.models import UserPreference
        before = UserPreference.objects.get(user=student_user).updated_at
        api_client.patch(url, {'font_size': 20}, format='json')
        after = UserPreference.objects.get(user=student_user).updated_at
        assert before == after

    def test_one_users_preferences_never_leak_to_another(self, api_client, student_user, teacher_user):
        api_client.force_authenticate(user=student_user)
        api_client.patch(reverse('user-preferences'), {'font_size': 28}, format='json')
        api_client.force_authenticate(user=teacher_user)
        response = api_client.get(reverse('user-preferences'))
        assert response.data['font_size'] == 16  # teacher's own row, untouched
```

- [x] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_accounts.py::TestUserPreferences -v`
Expected: FAIL — `NoReverseMatch: Reverse for 'user-preferences' not found`

- [x] **Step 3: Write the serializer**

Append to `apps/accounts/serializers.py` (after line 284, the end of
`AuditLogSerializer`), and add `UserPreference` to the existing import line
(currently `from .models import User, Organization, Group, GroupMember,
Device, GuardianLink, AuditLog`):

```python


class UserPreferenceSerializer(serializers.ModelSerializer):
    """Read/write for a user's own accessibility & display preferences."""
    class Meta:
        model = UserPreference
        fields = [
            'font_size', 'width_mode', 'high_readability',
            'reading_assistance', 'senior_friendly', 'updated_at',
        ]
        read_only_fields = ['updated_at']

    def validate_font_size(self, value):
        from apps.accounts.models import ALLOWED_FONT_SIZES
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        if value not in ALLOWED_FONT_SIZES:
            raise serializers.ValidationError('Font size must be one of the supported steps.')
        defaults = get_accessibility_defaults()
        if not (defaults['min_font_size'] <= value <= defaults['max_font_size']):
            raise serializers.ValidationError('Font size is outside the configured range.')
        return value
```

- [x] **Step 4: Write the view action**

In `apps/accounts/views.py`, add `UserPreference` to the model import (line
17) and `UserPreferenceSerializer` to the serializer import (lines 22-29).

`get_permissions()` (lines 86-95) explicitly whitelists `ai_tts_prefs` for
the stricter `[IsAuthenticated(), IsActiveUser()]` check (line 93); without
adding `preferences` to that same list it would silently fall through to
the weaker generic `[IsAuthenticated()]` at line 95, letting a
suspended/locked account still adjust preferences via a lingering token.
Add `'preferences'` to the tuple on line 93:

```python
        elif self.action in ['me', 'update_me', 'change_password', 'dashboard', 'devices', 'ai_tts_prefs', 'preferences']:
```

Insert this action right after `ai_tts_prefs` (which currently ends at line
256, right before the blank line and `@action(detail=False, methods=['get'])
def devices`):

```python

    @action(detail=False, methods=['get', 'patch'], url_path='preferences')
    def preferences(self, request):
        """Get or update the current user's accessibility & display preferences."""
        pref, _ = UserPreference.objects.get_or_create(user=request.user)
        if request.method == 'PATCH':
            serializer = UserPreferenceSerializer(pref, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            changed = {k: v for k, v in serializer.validated_data.items() if getattr(pref, k) != v}
            if changed:
                serializer.save()
            return Response(UserPreferenceSerializer(pref).data)
        return Response(UserPreferenceSerializer(pref).data)
```

- [x] **Step 5: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_accounts.py::TestUserPreferences -v`
Expected: 7 passed

- [x] **Step 6: Full regression check**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: all tests pass

- [x] **Step 7: Commit**

```bash
git add apps/accounts/serializers.py apps/accounts/views.py tests/test_accounts.py
git commit -m "feat(accounts): add GET/PATCH /api/v1/users/preferences/ endpoint"
```

---

### Task 4: Context processor — preferences + admin defaults on every page

**Files:**
- Modify: `apps/core/context_processors.py`
- Modify: `config/settings/base.py:119-126`
- Test: `tests/test_context_processors.py` (create — check
  `ls tests/ | grep context` first in case one already exists for
  `workspace()`; if so, append there instead)

**Interfaces:**
- Consumes: `apps.analytics.accessibility_defaults.get_accessibility_defaults`
  (Task 2), `apps.accounts.models.UserPreference` (Task 1).
- Produces: template context vars `user_preference` (dict),
  `accessibility_defaults_json` (JSON string), `user_preference_json` (JSON
  string) — consumed by Task 5 (`base.html`'s `<html>` tag + JSON islands).

- [x] **Step 1: Check for an existing context-processor test file**

Run: `ls tests/ | grep -i context`

If `tests/test_context_processors.py` (or similar) exists, append the new
test class there. Otherwise create it with the header
`"""Tests for apps.core.context_processors."""`.

- [x] **Step 2: Write the failing test**

```python
import json

import pytest
from django.test import RequestFactory

from apps.accounts.models import User


@pytest.fixture
def rf():
    return RequestFactory()


@pytest.mark.django_db
class TestAccessibilityContextProcessor:
    def test_anonymous_gets_hardcoded_defaults_no_db_write(self, rf):
        from apps.core.context_processors import accessibility
        from django.contrib.auth.models import AnonymousUser
        request = rf.get('/')
        request.user = AnonymousUser()
        ctx = accessibility(request)
        assert ctx['user_preference']['font_size'] == 16
        from apps.accounts.models import UserPreference
        assert UserPreference.objects.count() == 0

    def test_authenticated_gets_own_row_and_it_is_created_lazily(self, rf):
        from apps.core.context_processors import accessibility
        user = User.objects.create_user(
            email='ctxproc@passmark.test', password='pw12345678',
            first_name='C', last_name='P', role='student',
        )
        request = rf.get('/')
        request.user = user
        ctx = accessibility(request)
        assert ctx['user_preference']['font_size'] == 16
        from apps.accounts.models import UserPreference
        assert UserPreference.objects.filter(user=user).exists()
        # JSON strings must round-trip cleanly (used directly in a <script> island)
        assert json.loads(ctx['user_preference_json'])['font_size'] == 16
        assert json.loads(ctx['accessibility_defaults_json'])['max_font_size'] == 28
```

- [x] **Step 3: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_context_processors.py -v`
Expected: FAIL — `ImportError: cannot import name 'accessibility'`

- [x] **Step 4: Write the context processor**

Append to `apps/core/context_processors.py`:

```python
import json


def accessibility(request):
    """Current user's accessibility/display preferences + admin defaults,
    available on every page so templates/base.html's <html> tag can render
    the correct font-size/width/toggle state in the first HTTP response —
    see docs/superpowers/specs/2026-09-18-accessibility-display-preferences-design.md §4.9.
    """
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

(`import json` goes at the top of the file alongside the existing
`from django.utils.translation import gettext_lazy as _`.)

- [x] **Step 5: Register it in settings**

In `config/settings/base.py`, add one line to the `context_processors` list
(currently ending `'apps.core.context_processors.workspace',` at line 125):

```python
                'apps.core.context_processors.workspace',
                'apps.core.context_processors.accessibility',
```

- [x] **Step 6: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_context_processors.py -v`
Expected: 2 passed

- [x] **Step 7: Full regression check**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: all tests pass (registering a new context processor must not
break any existing template render — this is the check that catches it)

- [x] **Step 8: Commit**

```bash
git add apps/core/context_processors.py config/settings/base.py tests/test_context_processors.py
git commit -m "feat(core): add accessibility context processor (preferences + admin defaults)"
```

---

### Task 5: Font-size mechanism in `base.html` — replacing the dead 4-step scale

**Files:**
- Modify: `templates/base.html` (multiple regions: `<html>` tag lines 2-6,
  head JSON islands, CSS lines 718-722, `appShell()` state lines 2176-2196,
  mutators lines 2231-2269)

No automated test exists for Alpine components in this codebase (confirmed
during planning — matches the precedent already accepted for the KPI-rollup
chart extraction). This task is verified by running the dev server and
checking the browser, per the steps below.

**Interfaces:**
- Consumes: `user_preference`, `accessibility_defaults_json`,
  `user_preference_json` (Task 4); `GET/PATCH /api/v1/users/preferences/`
  (Task 3).
- Produces: `appShell().fontSize` (int), `appShell().setFontSize(px)`,
  `appShell().stepFontSize(dir)`, `appShell().resetFontSize()`,
  `appShell().persistPreference(patch)`, `appShell().accessibilityDefaults`
  (object) — all consumed by Task 6 (the other three toggles reuse
  `persistPreference`) and Task 7 (`/settings/` page markup).

- [x] **Step 1: Update the `<html>` tag**

In `templates/base.html`, replace lines 2-6:

```html
<html lang="{{ LANGUAGE_CODE }}" dir="{% if LANGUAGE_BIDI %}rtl{% else %}ltr{% endif %}" x-data="appShell()"
      data-workspace="{% block workspace %}{{ workspace }}{% endblock %}"
      :class="(sidebarCollapsed ? 'sidebar-collapsed ' : '') + (contextOpen ? 'context-open ' : '') + (focusMode ? 'focus-mode ' : '') + (courseMode ? 'course-mode ' : '') + (lessonFocus ? 'lesson-focus' : '')"
      :data-theme="theme" :data-fontsize="fontScale" :data-motion="reduceMotion ? 'reduce' : ''"
      :data-child-preset="theme==='children' ? childrenPreset : null">
```

with:

```html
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

(This task only needs the `--al-font-size` line to function; the
`data-width`/`data-readability`/`data-reading-assist`/`data-senior` lines
are added now so Task 6 doesn't have to touch this tag again — they render
inert empty/standard values until Task 6 adds the matching CSS.)

- [x] **Step 2: Replace the font-scale CSS**

Replace lines 718-722:

```css
    html[data-fontsize="s"]  { font-size: 87.5%; }
    html[data-fontsize="m"]  { font-size: 100%; }
    html[data-fontsize="l"]  { font-size: 112.5%; }
    html[data-fontsize="xl"] { font-size: 125%; }
```

with:

```css
    :root { --al-font-size: 16px; }
    html { font-size: var(--al-font-size); }
```

- [x] **Step 3: Add the JSON islands**

In `templates/base.html`'s `<head>`, immediately after the closing
`</noscript>` of the Google Fonts block (line 19), add:

```django
  <script id="al-accessibility-defaults" type="application/json">{{ accessibility_defaults_json|safe }}</script>
  <script id="al-user-preference" type="application/json">{{ user_preference_json|safe }}</script>
  <script>
    window.AL_ACCESSIBILITY_DEFAULTS = JSON.parse(document.getElementById('al-accessibility-defaults').textContent);
    window.AL_USER_PREF = JSON.parse(document.getElementById('al-user-preference').textContent);
  </script>
```

- [x] **Step 4: Update `appShell()`'s state**

In `appShell()` (`base.html:2176-2196`), replace lines 2192-2193:

```js
      fontScale: localStorage.getItem('al-fontsize') || 'm',
      reduceMotion: localStorage.getItem('al-motion') === 'reduce',
```

with:

```js
      fontSize: window.AL_USER_PREF.font_size,
      widthMode: window.AL_USER_PREF.width_mode,
      highReadability: window.AL_USER_PREF.high_readability,
      readingAssistance: window.AL_USER_PREF.reading_assistance,
      seniorFriendly: window.AL_USER_PREF.senior_friendly,
      accessibilityDefaults: window.AL_ACCESSIBILITY_DEFAULTS,
      reduceMotion: localStorage.getItem('al-motion') === 'reduce',
```

(`reduceMotion` is unrelated to this feature and is untouched — moved down
one line only so the new block reads together; `localStorage.getItem
('al-fontsize')` is retired, not migrated — the old mechanism was never
wired to any UI, so there is no real user data in that key to carry
forward.)

- [x] **Step 5: Replace the font-scale mutator, add the new ones**

Replace lines 2231-2234:

```js
      setFontScale(s) {
        this.fontScale = s;
        localStorage.setItem('al-fontsize', s);
      },
```

with:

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

      resetFontSize() {
        this.setFontSize(this.accessibilityDefaults.default_font_size);
      },

      persistPreference(patch) {
        clearTimeout(this._prefSaveTimer);
        this._prefSaveTimer = setTimeout(() => {
          Auth.apiFetch('/api/v1/users/preferences/', { method: 'PATCH', body: JSON.stringify(patch) })
            .catch(() => {}); // best-effort; the UI already reflects the change regardless of network state
        }, 400);
      },
```

- [x] **Step 6: Update the `elderly` theme's font-bump side-effect**

In `setTheme(id)` (`base.html:2259-2269`), replace line 2265:

```js
          if (this.fontScale === 's' || this.fontScale === 'm') this.setFontScale('l');
```

with:

```js
          if (this.fontSize <= 16) this.setFontSize(18);
```

- [x] **Step 7: Manual verification**

Restart the dev server (template changes require a restart per this
project's convention):

```bash
netstat -ano | grep :8000
taskkill //F //PID <pid>
venv/Scripts/python.exe manage.py runserver 8000
```

In a browser, log in and open the browser console:
- `document.documentElement.style.getPropertyValue('--al-font-size')`
  should read `16px` (or whatever `UserPreference.font_size` was seeded to
  in Task 4's tests — a fresh user should read `16px`).
- Run `document.querySelector('html').__x.$data.setFontSize(24)` in the
  console — text across the page should visibly grow immediately, and
  Network tab should show a `PATCH /api/v1/users/preferences/` firing
  ~400ms later with `{"font_size":24}`.
- Reload the page — text should still be at 24px (server-rendered from the
  DB this time, not just the in-memory Alpine state from before reload).
- Check `document.getElementById('al-accessibility-defaults').textContent`
  and `al-user-preference` both parse as valid JSON with the expected keys.
- No new browser console errors on page load.

- [x] **Step 8: Commit**

```bash
git add templates/base.html
git commit -m "feat(ui): replace dead 4-step font-scale mechanism with wired, DB-backed 8-step scale"
```

---

### Task 6: Width mode + High Readability + Reading Assistance + Senior Friendly

**Files:**
- Modify: `templates/base.html` (CSS additions near the `elderly`/`contrast`
  theme blocks, `appShell()` mutators)

**Interfaces:**
- Consumes: `appShell().persistPreference` (Task 5).
- Produces: `appShell().setWidthMode(mode)`,
  `appShell().toggleHighReadability()`,
  `appShell().toggleReadingAssistance()`,
  `appShell().toggleSeniorFriendly()` — all consumed by Task 7.

- [x] **Step 1: Add the width-mode CSS**

In `templates/base.html`, immediately after the `.al-page` block (currently
lines 965-973, ending `}` before the "embedded media" comment at line 975),
add:

```css

    /* Width mode: scoped to reading-style pages that opt in with their own
       max-w-* cap on .al-page (confirmed today: templates/library/detail.html).
       Does NOT affect the fluid dashboard/table/form grid — .al-page's own
       max-width:none above is intentional and untouched. */
    html[data-width="wide"] .al-page.max-w-5xl,
    html[data-width="wide"] .al-page.max-w-4xl,
    html[data-width="wide"] .al-page.max-w-3xl,
    html[data-width="wide"] .al-page.max-w-2xl {
      max-width: 88rem;
    }
```

- [x] **Step 2: Add the High Readability + Reading Assistance CSS**

Immediately after the `[data-theme="elderly"] *:focus-visible { ... }` line
(line 442), add:

```css

    /* High Readability — orthogonal to color theme, composes with any of them */
    [data-readability="high"] { line-height: 1.7; }
    [data-readability="high"] *:focus-visible { outline: 3px solid var(--t-primary) !important; outline-offset: 2px; }
    [data-readability="high"] .al-btn, [data-readability="high"] .al-field__control { border-width: 1.5px; }

    /* Reading Assistance — drops only the Google Font in favor of the
       already-declared system fallback (base.html line 123); no new font dependency. */
    [data-reading-assist="on"] body { font-family: "Segoe UI", system-ui, sans-serif !important; }
    [data-reading-assist="on"] p, [data-reading-assist="on"] li {
      letter-spacing: 0.02em; word-spacing: 0.06em; line-height: 1.65;
    }

    /* Senior Friendly — independent of both color theme and the other
       reading modes; sets larger touch targets, font-size handled in JS. */
    [data-senior="on"] .al-btn { min-height: 48px; padding-inline: 1.1em; }
    [data-senior="on"] .al-field__control { min-height: 48px; }
    [data-senior="on"] .al-nav-link { min-height: 48px; }
    [data-senior="on"] *:focus-visible { outline: 3px solid var(--t-primary) !important; outline-offset: 3px; }
```

- [x] **Step 3: Add the four mutators**

In `appShell()`, immediately after `resetFontSize()` (added in Task 5,
right before `persistPreference`), add:

```js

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
```

- [x] **Step 4: Manual verification**

Restart the dev server. In the browser console (logged in):
- `document.querySelector('html').__x.$data.setWidthMode('wide')`, then
  navigate to `/library/<any-resource-id>/` — the page's content column
  should visibly widen. Navigate to `/dashboard/` — layout should look
  identical to before (fluid grid untouched).
- `toggleHighReadability()` — line spacing across the page should visibly
  loosen; a `PATCH` should fire.
- `toggleReadingAssistance()` — font should switch away from the Google
  Font to the system sans-serif stack.
- `toggleSeniorFriendly()` — font size jumps to 24px and buttons/nav links
  visibly grow; call it again to disable — font size returns to whatever it
  was before (test this after first setting `setFontSize(20)`, then
  enabling Senior Friendly, then disabling it — should land back on 20, not
  16).
- Reload after each toggle to confirm the server-rendered `<html>`
  attributes reflect the persisted DB value (no flash of the old state).
- At 375px and 768px browser widths, confirm none of the four toggles
  introduce horizontal scrolling on `/dashboard/`, `/library/<id>/`, or any
  admin table page.

- [x] **Step 5: Commit**

```bash
git add templates/base.html
git commit -m "feat(ui): add width mode + High Readability + Reading Assistance + Senior Friendly toggles"
```

---

### Task 7: `/settings/` page

**Files:**
- Modify: `config/urls.py:197` (add route after `/profile/`)
- Create: `templates/accounts/settings.html`
- Modify: `templates/base.html` (nav link, lines 1721-1738)

**Interfaces:**
- Consumes: `appShell().fontSize/widthMode/highReadability/
  readingAssistance/seniorFriendly` and their mutators (Tasks 5-6).
- Produces: the `/settings/` route (`name='settings'`), consumed by Task 9's
  verify script.

- [x] **Step 1: Add the URL**

In `config/urls.py`, immediately after line 197
(`path('profile/', page('accounts/profile.html'), name='profile'),`), add:

```python
    path('settings/',      page('accounts/settings.html'), name='settings'),
```

- [x] **Step 2: Write the template**

Create `templates/accounts/settings.html`:

```django
{% extends "base.html" %}
{% load i18n %}
{% block title %}{% trans "Settings" %} — PassMark Online{% endblock %}
{% block nav_settings %}nav-active{% endblock %}

{% block content %}
<div class="al-page py-8" style="max-width: 42rem;">

  <header class="al-page-head">
    <div class="al-page-head__row">
      <div class="al-page-head__lead">
        <h1 class="al-page-head__title">{% trans "Accessibility & Display Preferences" %}</h1>
        <p class="al-page-head__desc">{% trans "Adjust the appearance and readability of PassMark for your needs." %}</p>
      </div>
    </div>
  </header>

  <div class="space-y-5">

    <!-- Text size -->
    <section class="bg-surface border border-border rounded-2xl p-6">
      <h2 class="font-display font-semibold text-sm mb-1">{% trans "Text" %}</h2>
      <fieldset class="mt-3">
        <legend class="sr-only">{% trans "Text size" %}</legend>
        <div class="flex flex-wrap gap-4">
          <label class="flex items-center gap-2 text-sm" for="text-size-small">
            <input type="radio" name="text-size" id="text-size-small"
                   :checked="fontSize === 14" @change="setFontSize(14)">
            {% trans "Small" %}
          </label>
          <label class="flex items-center gap-2 text-sm" for="text-size-standard">
            <input type="radio" name="text-size" id="text-size-standard"
                   :checked="fontSize === 16" @change="setFontSize(16)">
            {% trans "Standard" %}
          </label>
          <label class="flex items-center gap-2 text-sm" for="text-size-large">
            <input type="radio" name="text-size" id="text-size-large"
                   :checked="fontSize === 20" @change="setFontSize(20)">
            {% trans "Large" %}
          </label>
        </div>
      </fieldset>

      <div class="flex items-center gap-2 mt-4">
        <button type="button" class="al-btn al-btn-secondary al-btn-sm"
                @click="stepFontSize(-1)" aria-label="{% trans 'Decrease text size' %}">A−</button>
        <button type="button" class="al-btn al-btn-secondary al-btn-sm"
                @click="resetFontSize()">{% trans "Reset" %}</button>
        <button type="button" class="al-btn al-btn-secondary al-btn-sm"
                @click="stepFontSize(1)" aria-label="{% trans 'Increase text size' %}">A+</button>
        <span class="text-xs text-muted ms-2" x-text="fontSize + 'px'"></span>
      </div>

      <div class="mt-5 pt-5 border-t border-border">
        <p class="text-xs text-muted uppercase tracking-wide mb-2">{% trans "Preview" %}</p>
        <p :style="'font-size:' + fontSize + 'px'" class="text-text">
          {% trans "The quick brown fox jumps over the lazy dog." %}<br>
          {% trans "This is how text will appear throughout the application." %}
        </p>
      </div>
    </section>

    <!-- Width -->
    <section class="bg-surface border border-border rounded-2xl p-6">
      <h2 class="font-display font-semibold text-sm mb-3">{% trans "Width" %}</h2>
      <fieldset>
        <legend class="sr-only">{% trans "Content width" %}</legend>
        <div class="flex flex-wrap gap-4">
          <label class="flex items-center gap-2 text-sm" for="width-standard">
            <input type="radio" name="width-mode" id="width-standard"
                   :checked="widthMode === 'standard'" @change="setWidthMode('standard')">
            {% trans "Standard" %}
          </label>
          <label class="flex items-center gap-2 text-sm" for="width-wide">
            <input type="radio" name="width-mode" id="width-wide"
                   :checked="widthMode === 'wide'" @change="setWidthMode('wide')">
            {% trans "Wide" %}
          </label>
        </div>
      </fieldset>
      <p class="text-xs text-muted mt-3">{% trans "Applies to reading-style pages, such as library resources; dashboards and tables already use the full available width." %}</p>
    </section>

    <!-- Reading modes -->
    <section class="bg-surface border border-border rounded-2xl p-6">
      <h2 class="font-display font-semibold text-sm mb-3">{% trans "Reading" %}</h2>
      <div class="space-y-3">
        <label class="flex items-center gap-2 text-sm" for="high-readability">
          <input type="checkbox" id="high-readability"
                 :checked="highReadability" @change="toggleHighReadability()">
          {% trans "Enable High Readability Mode" %}
        </label>
        <label class="flex items-center gap-2 text-sm" for="reading-assistance">
          <input type="checkbox" id="reading-assistance"
                 :checked="readingAssistance" @change="toggleReadingAssistance()">
          {% trans "Enable Reading Assistance Mode" %}
        </label>
        <label class="flex items-center gap-2 text-sm" for="senior-friendly">
          <input type="checkbox" id="senior-friendly"
                 :checked="seniorFriendly" @change="toggleSeniorFriendly()">
          {% trans "Senior Friendly Mode" %}
        </label>
      </div>
    </section>

  </div>
</div>
{% endblock %}
```

(No `x-data` on the outer `<div>` — every binding above (`fontSize`,
`setWidthMode`, etc.) resolves against the ancestor `<html x-data=
"appShell()">` scope, the same way the topbar theme dropdown already calls
`setTheme()` without redeclaring state — see Global Constraints.)

- [x] **Step 3: Add the nav link**

In `templates/base.html`, inside the bottom user-block `<div>` (currently
lines 1721-1738), insert a new link right after the closing `</a>` of the
Profile link (line 1737), before the block's closing `</div>` (line 1738):

```django
    <a href="/settings/" data-tip="{% trans 'Settings' %}"
       class="al-nav-link {% block nav_settings %}{% endblock %}">
      <svg class="al-nav-icon w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8"><path stroke-linecap="round" stroke-linejoin="round" d="M10.5 6h9.75M10.5 6a1.5 1.5 0 11-3 0m3 0a1.5 1.5 0 10-3 0M3.75 6H7.5m3 12h9.75m-9.75 0a1.5 1.5 0 01-3 0m3 0a1.5 1.5 0 00-3 0m-3.75 0H7.5m9-6h3.75m-3.75 0a1.5 1.5 0 01-3 0m3 0a1.5 1.5 0 00-3 0m-9.75 0h9.75" /></svg>
      <span class="al-nav-text transition-all">{% trans "Settings" %}</span>
    </a>
```

(A distinct "adjustments" icon, not the gear icon already used for
"Administration" elsewhere in the same sidebar for admin users — avoids two
identical icons in one nav.)

- [x] **Step 4: Manual verification**

Restart the dev server. Log in, click "Settings" in the sidebar (bottom
user-block area) — confirm:
- The page loads at `/settings/`, shows all three sections.
- Every `<input>` has a real `<label for>` (click the label text, not just
  the input, to confirm `for`/`id` wiring); Tab through all 8 controls with
  the keyboard, confirm a visible focus ring on each.
- Changing text size updates the preview paragraph immediately with no
  page reload; changing width mode and reloading `/library/<id>/` shows the
  wider layout; toggling all three checkboxes visibly changes the page
  immediately.
- Reload `/settings/` itself — all control states reflect the persisted DB
  values correctly (radios/checkboxes pre-checked to match).
- At 375px width, confirm no horizontal scroll on `/settings/`.

- [x] **Step 5: Commit**

```bash
git add config/urls.py templates/accounts/settings.html templates/base.html
git commit -m "feat(ui): add /settings/ page for accessibility & display preferences"
```

---

### Task 8: i18n — wrap strings, regenerate catalogs

**Files:**
- Modify: `locale/*/LC_MESSAGES/django.po` (regenerated, not hand-edited)

- [x] **Step 1: Confirm every new string is wrapped**

Run: `venv/Scripts/python.exe i18n_coverage_verify.py` (per CLAUDE.md §19 —
this is the unwrapped-string scanner). Confirm it reports no new unwrapped
strings introduced by `templates/accounts/settings.html` or the nav link
added in Task 7. All strings in this plan's template code already use
`{% trans %}` — this step is a verification pass, not new wrapping work.

- [x] **Step 2: Regenerate message catalogs**

```bash
venv/Scripts/python.exe al_makemessages
venv/Scripts/python.exe manage.py bootstrap_translations
```

- [x] **Step 3: Spot-check the diff**

Run: `git diff --stat locale/`

Confirm only new msgid/msgstr entries for the strings added in this plan
appear (e.g. "Accessibility & Display Preferences", "Text", "Small",
"Standard", "Large", "Reset", "Width", "Wide", "Reading", "Enable High
Readability Mode", "Enable Reading Assistance Mode", "Senior Friendly
Mode", "Settings", "Preview", etc.) — no unrelated churn.

- [x] **Step 4: Commit**

```bash
git add locale/
git commit -m "chore(i18n): regenerate catalogs for accessibility settings page"
```

---

### Task 9: `settings_verify.py` + full regression pass

**Files:**
- Create: `settings_verify.py` (repo root)

**Interfaces:**
- Consumes: `/settings/` (Task 7), `/api/v1/users/preferences/` (Task 3),
  `apps.accounts.models.UserPreference` (Task 1).

- [x] **Step 1: Write the verify script**

Create `settings_verify.py`, matching `library_verify.py`'s exact shape
(in-process `django.setup()` + `Client()`, no live server needed):

```python
"""Standalone verifier for the Accessibility & Display Preferences settings
page and API.

Runs in-process with django.test.Client (no live server needed). Creates
its own fixture users (emails prefixed "verify-a11y-") and cleans them up.

    venv/Scripts/python.exe settings_verify.py
"""
import os
import sys

import django

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')
django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from apps.accounts.models import UserPreference  # noqa: E402

User = get_user_model()
PASS, FAIL = 0, 0


def check(label, ok, detail=''):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
    mark = 'PASS' if ok else 'FAIL'
    print(f'  [{mark}] {label}' + (f'  — {detail}' if detail and not ok else ''))


def cleanup():
    UserPreference.objects.filter(user__email__startswith='verify-a11y-').delete()
    User.objects.filter(email__startswith='verify-a11y-').delete()


def main():
    cleanup()
    c = Client()

    print('\n/settings/ rendering')
    r = c.get('/settings/')
    check('GET /settings/ anonymous -> 200', r.status_code == 200, str(r.status_code))
    check('anonymous render creates no UserPreference row', UserPreference.objects.count() == 0)

    u1 = User.objects.create_user(email='verify-a11y-one@passmark.test', password='pw12345678',
                                   first_name='V', last_name='One', role='student')
    u2 = User.objects.create_user(email='verify-a11y-two@passmark.test', password='pw12345678',
                                   first_name='V', last_name='Two', role='student')

    c1 = Client()
    c1.login(email='verify-a11y-one@passmark.test', password='pw12345678')
    r = c1.get('/settings/')
    html = r.content.decode()
    check('GET /settings/ authenticated -> 200', r.status_code == 200, str(r.status_code))
    check('renders the three sections', 'Text' in html and 'Width' in html and 'Reading' in html)
    check('every control has a label with for=', html.count(' for="') >= 8, str(html.count(' for="')))

    print('\nAPI round-trip')
    r = c1.get(reverse('user-preferences'))
    check('GET creates default row', r.status_code == 200 and r.json()['font_size'] == 16, str(r.json()))

    r = c1.patch(reverse('user-preferences'), data='{"font_size": 24}', content_type='application/json')
    check('PATCH valid font_size -> 200', r.status_code == 200 and r.json()['font_size'] == 24)

    r = c1.patch(reverse('user-preferences'), data='{"font_size": 15}', content_type='application/json')
    check('PATCH invalid font_size (not a step) -> 400', r.status_code == 400, str(r.status_code))

    print('\nIsolation between users')
    c2 = Client()
    c2.login(email='verify-a11y-two@passmark.test', password='pw12345678')
    r = c2.get(reverse('user-preferences'))
    check("second user's GET is unaffected by first user's PATCH",
          r.status_code == 200 and r.json()['font_size'] == 16, str(r.json()))

    cleanup()
    print(f'\n{"=" * 52}\n  {PASS} passed, {FAIL} failed\n{"=" * 52}')
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        cleanup()
        raise
```

- [x] **Step 2: Run it**

Run: `venv/Scripts/python.exe settings_verify.py`
Expected: `0 failed`

- [x] **Step 3: Full project regression**

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: "No changes detected"

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: full suite green (this is the first point where the whole ~670+
test suite — not just this feature's own tests — is re-run; if anything
outside this feature's own files regresses, it means the new context
processor or the `<html>` tag changes broke an existing template render,
and that must be root-caused and fixed before continuing, not skipped)

- [x] **Step 4: Commit**

```bash
git add settings_verify.py
git commit -m "test: add settings_verify.py for the accessibility settings page and API"
```

## Self-Review Notes

**Spec coverage:** every in-scope item from the spec's §2 maps to a task —
`UserPreference` model (Task 1), admin defaults (Task 2), API (Task 3),
context processor (Task 4), font scaling (Task 5), width/readability/
assistance/senior (Task 6), `/settings/` page (Task 7), i18n (Task 8),
tests/verify script (Task 9). The spec's out-of-scope items (theme-system
changes, a new admin_tools page, widening the fluid grid, `apps.sync`
wiring) have no corresponding task, as intended.

**Type/name consistency check:** `fontSize`/`widthMode`/`highReadability`/
`readingAssistance`/`seniorFriendly`/`accessibilityDefaults`/
`persistPreference` are introduced once (Task 5) and referenced identically
in Tasks 6 and 7 — no renamed variants. `UserPreferenceSerializer`,
`ALLOWED_FONT_SIZES`, and `get_accessibility_defaults` are each defined in
exactly one task (3, 1, 2 respectively) and imported (not redefined)
everywhere else they're used.
