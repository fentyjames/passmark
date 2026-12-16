"""Landing page: study tools, parents & schools, and the referral strip."""
import pytest
from django.core.cache import cache
from django.test import Client

from apps.accounts.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


def _home(client=None):
    r = (client or Client()).get('/')
    assert r.status_code == 200
    return r.content.decode()


def test_study_tools_link_to_the_new_features():
    html = _home()
    assert 'data-home-study-tools' in html
    for href in ('/exams/review/', '/exams/plan/', '/exams/leaderboard/', '/verify/result/',
                 '/notifications/', '/install/'):
        assert f'href="{href}" class="pm-feature-link"' in html, href


def test_parents_and_schools_for_visitors_and_signed_in():
    html = _home()
    assert 'href="/register/?intent=parent"' in html
    assert 'href="/register/?intent=institution"' in html
    assert 'href="/login/?next=/admin-tools/seats/"' in html
    c = Client()
    c.force_login(User.objects.create_user(email='p@x.test', password='pw-123456!', role='parent'))
    html = _home(c)
    assert 'href="/family/"' in html and 'href="/admin-tools/seats/"' in html


def test_referral_strip_follows_the_setting(monkeypatch):
    from apps.billing import promos
    monkeypatch.setattr(promos, '_referral_settings', lambda: (True, 15, 7))
    html = _home()
    assert 'data-home-referral' in html and '15% off' in html
    cache.clear()
    monkeypatch.setattr(promos, '_referral_settings', lambda: (False, 15, 7))
    assert 'data-home-referral' not in _home()


def test_no_retired_branding():
    html = _home().lower()
    assert 'afrilumen' not in html and 'offline-first' not in html
