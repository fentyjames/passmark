"""/settings/ has a Language section that posts to Django's set_language
view (the same cookie/session switch as the top-bar globe), so it works
without JavaScript."""
import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client


@pytest.fixture
def client_logged_in(db):
    user = get_user_model().objects.create_user(
        email='lang.settings@example.test', password='Passw0rd!x', role='student')
    c = Client()
    c.force_login(user)
    return c


def test_settings_page_offers_every_language(client_logged_in):
    html = client_logged_in.get('/settings/').content.decode()
    assert 'data-settings-language' in html
    assert 'action="/i18n/setlang/"' in html
    for code, _ in settings.LANGUAGES:
        if code == 'xx':  # DEBUG-only pseudolocale: never offered in the UI
            assert 'id="language-xx"' not in html
            continue
        assert f'id="language-{code}" value="{code}"' in html


def test_current_language_is_checked(client_logged_in):
    client_logged_in.cookies[settings.LANGUAGE_COOKIE_NAME] = 'fr'
    html = client_logged_in.get('/settings/').content.decode()
    assert 'id="language-fr" value="fr"\n                     checked' in html


def test_saving_switches_language_and_returns_to_settings(client_logged_in):
    r = client_logged_in.post('/i18n/setlang/', {'language': 'fr', 'next': '/settings/'})
    assert r.status_code == 302 and r['Location'] == '/settings/'
    assert r.cookies[settings.LANGUAGE_COOKIE_NAME].value == 'fr'


def test_only_english_krio_and_french_are_offered(client_logged_in):
    codes = [c for c, _ in settings.LANGUAGES if c != 'xx']
    assert codes == ['en', 'kri', 'fr']
    html = client_logged_in.get('/settings/').content.decode()
    assert 'id="language-ar"' not in html
    # an old Arabic cookie falls back to English
    client_logged_in.cookies[settings.LANGUAGE_COOKIE_NAME] = 'ar'
    page = client_logged_in.get('/settings/').content.decode()
    assert '<html lang="en" dir="ltr"' in page
