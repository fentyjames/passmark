"""Public About PassMark page (/about/)."""
import pytest
from django.core.cache import cache
from django.test import Client

from apps.core.models import AboutUsConfig, StaffMember

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


def _get():
    r = Client().get('/about/')
    assert r.status_code == 200
    return r.content.decode()


def test_about_page_renders_with_built_in_copy():
    html = _get()
    assert '<h1' in html and 'About PassMark Online' in html
    assert 'Our mission' in html and 'Our vision' in html and 'Our story' in html
    for exam in ('WASSCE', 'BECE', 'NPSE', 'JAMB', 'NECO'):
        assert exam in html
    assert 'href="/register/"' in html and 'href="/exams/free/"' in html
    assert 'afrilumen' not in html.lower() and 'Offline-First' not in html


def test_admin_written_copy_replaces_the_defaults():
    cfg = AboutUsConfig.get_solo()
    cfg.headline = 'Helping every candidate pass'
    cfg.mission = 'Our own mission words.'
    cfg.save()
    html = _get()
    assert 'Helping every candidate pass' in html
    assert 'Our own mission words.' in html


def test_featured_team_is_listed_and_hidden_members_are_not():
    StaffMember.objects.create(name='Aminata Kamara', role='Head of Content', bio='Former WAEC examiner.')
    StaffMember.objects.create(name='Hidden Person', role='Intern', is_active=False)
    html = _get()
    assert 'Aminata Kamara' in html and 'Head of Content' in html
    assert 'Hidden Person' not in html


def test_no_team_section_without_staff():
    assert 'Meet the team' not in _get()


def test_about_is_linked_from_the_public_header_and_footer():
    html = Client().get('/').content.decode()
    assert html.count('href="/about/"') >= 3     # desktop nav, mobile nav, footer
