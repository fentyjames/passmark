import pytest
from django.test import Client

pytestmark = pytest.mark.django_db


def test_home_page_renders_theme_switcher():
    client = Client()
    response = client.get('/')
    assert response.status_code == 200
    html = response.content.decode('utf-8')

    # Theme switcher in public header
    assert 'public-theme-btn' in html or 'theme-menu-wrap' in html
    assert 'data-theme-val="system"' in html
    assert 'data-theme-val="light"' in html
    assert 'data-theme-val="dark"' in html
    assert 'data-theme-val="contrast"' in html
