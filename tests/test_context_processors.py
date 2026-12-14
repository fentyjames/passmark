"""Tests for apps.core.context_processors."""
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

    def test_cache_backend_failure_does_not_break_the_page(self, rf, monkeypatch):
        """A Redis outage (or any cache backend error) must fall back to computing
        defaults directly, not take down every page render.
        """
        from apps.core import context_processors
        from django.contrib.auth.models import AnonymousUser

        def boom(*args, **kwargs):
            raise ConnectionError('cache backend unreachable')

        monkeypatch.setattr(context_processors.cache, 'get_or_set', boom)
        request = rf.get('/')
        request.user = AnonymousUser()
        ctx = context_processors.accessibility(request)
        assert ctx['user_preference']['font_size'] == 16
        assert ctx['accessibility_defaults']['max_font_size'] == 28
