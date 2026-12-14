"""The JS gettext catalog URL carries the language, so the service worker
(stale-while-revalidate, keyed by URL) caches one copy per language instead
of serving the previous language's catalog on the first page after a switch."""
import re

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

CATALOG_SRC = re.compile(r'<script[^>]*src="/jsi18n/\?l=([a-z-]+)"')


def _client(lang):
    c = Client()
    c.cookies['django_language'] = lang
    return c


@pytest.mark.django_db
@pytest.mark.parametrize('lang', ['en', 'fr'])
def test_shell_catalog_url_is_per_language(lang):
    user = get_user_model().objects.create_user(
        email=f'cat-{lang}@example.com', password='pw-12345678',
        first_name='C', last_name='U', status='active',
    )
    c = _client(lang)
    c.force_login(user)
    html = c.get('/dashboard/').content.decode()
    assert CATALOG_SRC.findall(html) == [lang]


# /login/ reads runtime_config (SystemConfig) once its cache is cold.
@pytest.mark.django_db
@pytest.mark.parametrize('lang', ['en', 'fr'])
def test_auth_catalog_url_is_per_language(lang):
    html = _client(lang).get('/login/').content.decode()
    assert CATALOG_SRC.findall(html) == [lang]


def test_catalog_view_ignores_the_cache_key_param():
    # The active language comes from the cookie, not ?l=.
    body = _client('fr').get('/jsi18n/?l=en').content.decode()
    assert 'Connect\\u00e9' in body or 'Connecté' in body
