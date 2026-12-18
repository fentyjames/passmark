"""Public health check: GET /api/v1/health/ (apps/core/health.py)."""
from pathlib import Path

import pytest
from django.conf import settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core import health
from utils.throttling import HealthThrottle

pytestmark = pytest.mark.django_db

URL = '/api/v1/health/'


def test_route_name_and_path():
    assert reverse('health') == URL


def test_healthy_server_returns_ok_without_sign_in():
    r = APIClient().get(URL)
    assert r.status_code == 200
    assert r.json() == {'status': 'ok', 'checks': {'database': 'ok', 'cache': 'ok'}}
    assert r['Cache-Control'] == 'no-store'


def test_failing_dependency_returns_503_and_names_it_only(monkeypatch):
    def broken():
        raise RuntimeError('db password is hunter2 at 10.0.0.5')
    monkeypatch.setattr(health, 'CHECKS', (('database', broken), ('cache', health._cache)))
    r = APIClient().get(URL)
    assert r.status_code == 503
    assert r.json() == {'status': 'unavailable', 'checks': {'database': 'error', 'cache': 'ok'}}
    assert b'hunter2' not in r.content and b'10.0.0.5' not in r.content


def test_check_returning_false_is_an_error(monkeypatch):
    monkeypatch.setattr(health, 'CHECKS', (('cache', lambda: False),))
    r = APIClient().get(URL)
    assert r.status_code == 503 and r.json()['checks'] == {'cache': 'error'}


def test_only_get_is_allowed():
    assert APIClient().post(URL, {}, format='json').status_code == 405


def test_ignores_sign_in_cookies_and_needs_no_csrf(django_user_model):
    c = APIClient(enforce_csrf_checks=True)
    c.cookies['al_access'] = 'not-a-real-token'
    assert c.get(URL).status_code == 200


def test_throttled_per_ip_and_rate_set_in_base_settings():
    assert HealthThrottle.scope == 'health'
    base = (Path(settings.BASE_DIR) / 'config' / 'settings' / 'base.py').read_text(encoding='utf-8')
    assert "'health': '60/min'" in base


def test_throttle_lets_request_through_when_cache_is_down(monkeypatch):
    t = HealthThrottle()
    monkeypatch.setattr(t, 'THROTTLE_RATES', {'health': '1/min'})
    t.rate = '1/min'
    t.num_requests, t.duration = 1, 60

    class Down:
        def get(self, *a, **k):
            raise ConnectionError('redis down')
    monkeypatch.setattr(HealthThrottle, 'cache', Down())
    assert t.allow_request(type('R', (), {'META': {'REMOTE_ADDR': '1.2.3.4'}, 'user': None})(), None) is True


def test_throttle_blocks_after_the_rate(monkeypatch):
    from django.core.cache import cache
    cache.clear()
    monkeypatch.setattr(HealthThrottle, 'THROTTLE_RATES', {'health': '2/min'})
    c = APIClient()
    assert [c.get(URL).status_code for _ in range(3)] == [200, 200, 429]
