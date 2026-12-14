import pytest
from django.test import Client

pytestmark = pytest.mark.django_db


def test_login_page_renders_home_button_and_theme_switcher():
    client = Client()
    response = client.get('/login/')
    assert response.status_code == 200
    html = response.content.decode('utf-8')

    # Home button
    assert 'href="/"' in html
    assert 'Home' in html or 'home' in html
    assert 'auth-home-btn' in html or 'al-auth-home' in html

    # Theme switcher
    assert 'auth-theme-picker' in html or 'al-theme-auth' in html
    assert 'data-theme' in html or 'setTheme' in html

    # Centered header text
    assert 'mb-6 text-center' in html
    assert 'font-display font-bold text-2xl text-text mb-1' in html
    assert ('text-muted2 leading-relaxed text-sm max-w-2xl text-pretty' in html or 'text-sm text-muted' in html)

    # Redirect loop protection and expired token handling
    assert 'isTokenExpired' in html
    assert 'al_login_redir_ts' in html

    # Replicated floating vertical action dock from design.png
    assert 'al-action-dock' in html
    assert 'loginActionDock()' in html
    assert 'shareX()' in html
    assert 'shareTelegram()' in html
    assert 'shareLink()' in html
    assert 'toggleTheme()' in html
    assert 'toggleBookmark()' in html
    assert 'scrollToTop()' in html
    assert 'al-action-dock__pct' in html
