"""The public navbar groups four links under one "Explore" menu (desktop and mobile)."""
import re

import pytest
from django.test import Client

GROUPED = ('/exams/practice/', '/quizzes/', '/#redeem', '/about/')


@pytest.mark.django_db
@pytest.mark.parametrize('menu_id', ['nav-explore-menu', 'm-explore-menu'])
def test_explore_menu_holds_the_grouped_links(menu_id):
    html = Client().get('/faq/').content.decode()
    panel = re.search(rf'<div [^>]*id="{menu_id}" hidden>(.*?)</div>', html, re.S)
    assert panel, menu_id
    assert re.findall(r'href="([^"]+)"', panel.group(1)) == list(GROUPED)
    assert re.search(rf'<button [^>]*aria-expanded="false" aria-controls="{menu_id}"', html)


@pytest.mark.django_db
def test_grouped_links_are_not_repeated_at_top_level():
    html = Client().get('/faq/').content.decode()
    top = re.search(r'<ul class="nav-links">.*?</ul>', html, re.S).group(0)
    for href in GROUPED:
        assert top.count(f'href="{href}"') == 1


@pytest.mark.django_db
def test_explore_is_marked_active_on_a_grouped_page():
    assert 'nav-dropdown-btn is-active' in Client().get('/about/').content.decode()
    assert 'nav-dropdown-btn is-active' not in Client().get('/faq/').content.decode()
