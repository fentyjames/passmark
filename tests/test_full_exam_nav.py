"""Admin navigation to the full exam assembly page (/admin-tools/full-exams/)."""
import re

import pytest
from django.test import Client

from .exambank_helpers import user

pytestmark = pytest.mark.django_db


def _admin_client():
    c = Client()
    c.force_login(user('root@x.test', 'superadmin'))
    return c


def test_sidebar_links_to_full_exams_and_marks_it_active():
    c = _admin_client()
    html = c.get('/admin-tools/full-exams/').content.decode()
    link = re.search(r'<a href="/admin-tools/full-exams/"[^>]*class="al-nav-link ([^"]*)"', html)
    assert link and 'nav-active' in link.group(1)
    # the Exam Management group is open on this page
    assert re.search(r'al-nav-group is-open has-active"[^>]*>\s*<button[^>]*aria-controls="al-nav-exambank"', html)
    other = c.get('/admin-tools/exam-settings/').content.decode()
    assert re.search(r'<a href="/admin-tools/full-exams/"[^>]*class="al-nav-link\s*"', other)


def test_command_palette_lists_full_exams():
    html = _admin_client().get('/dashboard/').content.decode()
    assert "href: '/admin-tools/full-exams/'" in html
