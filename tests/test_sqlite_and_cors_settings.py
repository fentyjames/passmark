"""SQLite lock handling (audit F-05) and CORS (audit F-13)."""
import importlib

import pytest
from django.conf import settings
from django.test import Client


def test_sqlite_modes_wait_for_the_write_lock():
    opts = settings.DATABASES['default']['OPTIONS']
    assert opts['transaction_mode'] == 'IMMEDIATE'
    assert opts['timeout'] >= 20
    assert 'journal_mode=WAL' in opts['init_command']


@pytest.mark.parametrize('name', ['config.settings.development'])
def test_cors_never_reflects_every_origin(name):
    mod = importlib.import_module(name)
    assert mod.CORS_ALLOW_ALL_ORIGINS is False


@pytest.mark.django_db
def test_foreign_origin_gets_no_cors_grant():
    resp = Client().get('/api/v1/auth/login/', HTTP_ORIGIN='https://evil.example')
    assert 'access-control-allow-origin' not in {k.lower() for k in resp.headers}
