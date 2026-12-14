"""Tests for apps.analytics.accessibility_defaults."""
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

    def test_malformed_dict_value_falls_back_to_hardcoded_default(self):
        """A SystemConfig row left at its JSONField default ({}) must not crash
        get_accessibility_defaults() — it should fall back to DEFAULTS for that
        key instead of raising TypeError when compared/min/max'd against ints."""
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.min_font_size', value={})
        d = get_accessibility_defaults()
        assert d['min_font_size'] == 12

    def test_non_numeric_string_value_falls_back_to_hardcoded_default(self):
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.default_font_size', value='not-a-number')
        d = get_accessibility_defaults()
        assert d['default_font_size'] == 16

    def test_quoted_numeric_string_value_is_coerced_to_int(self):
        """A valid-but-tricky input: '20' is valid JSON (a string), not an int,
        but int('20') succeeds — _as_int should coerce it rather than falling
        back to the hardcoded default."""
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.default_font_size', value='20')
        d = get_accessibility_defaults()
        assert d['default_font_size'] == 20

    def test_invalid_width_mode_falls_back_to_hardcoded_default(self):
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.default_width_mode', value='ultrawide')
        d = get_accessibility_defaults()
        assert d['default_width_mode'] == 'standard'

    def test_non_bool_toggle_value_is_coerced(self):
        from apps.analytics.models import SystemConfig
        from apps.analytics.accessibility_defaults import get_accessibility_defaults
        SystemConfig.objects.create(key='accessibility.default_high_readability', value=1)
        d = get_accessibility_defaults()
        assert d['default_high_readability'] is True
