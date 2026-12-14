"""config.settings.production must import cleanly and carry real multi-process backends.

It used to raise KeyError on import (it patched CACHES['default']['OPTIONS'] on base.py's
LocMemCache), which broke config/wsgi.py's default. Each check imports the module in a
subprocess so the test run's own settings (development) are untouched.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

_DUMP = (
    "import json, config.settings.production as s;"
    "print(json.dumps({"
    "'cache': s.CACHES['default'],"
    "'channels': s.CHANNEL_LAYERS['default']['BACKEND'],"
    "'jwt_key_matches': s.SIMPLE_JWT['SIGNING_KEY'] == s.SECRET_KEY,"
    "'debug': s.DEBUG,"
    "}))"
)


def _run(secret_key):
    env = dict(os.environ, SECRET_KEY=secret_key)
    env.pop('DJANGO_SETTINGS_MODULE', None)
    return subprocess.run(
        [sys.executable, '-c', _DUMP], cwd=ROOT, env=env,
        capture_output=True, text=True, timeout=120,
    )


def test_production_settings_import_with_redis_backends():
    r = _run('a-real-production-secret-key-for-the-test-0123456789')
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    cache = out['cache']
    assert cache['BACKEND'] == 'django_redis.cache.RedisCache'
    assert cache['OPTIONS']['CONNECTION_POOL_CLASS'] == 'redis.connection.BlockingConnectionPool'
    assert cache['OPTIONS']['CONNECTION_POOL_CLASS_KWARGS'] == {'max_connections': 50, 'timeout': 20}
    assert out['jwt_key_matches'] is True
    assert out['debug'] is False


def test_production_settings_refuse_missing_or_placeholder_secret_key():
    for bad in ('', 'django-insecure-change-me-in-production'):
        r = _run(bad)
        assert r.returncode != 0, f'imported with SECRET_KEY={bad!r}'
        assert 'ImproperlyConfigured' in r.stderr and 'SECRET_KEY' in r.stderr


def test_sentry_does_not_send_pii():
    src = (ROOT / 'config' / 'settings' / 'production.py').read_text(encoding='utf-8')
    assert 'send_default_pii=False' in src
    assert 'send_default_pii=True' not in src


def test_requirements_list_drf_yasg_and_not_openai():
    lines = [
        l.split('#')[0].strip().lower()
        for l in (ROOT / 'requirements.txt').read_text(encoding='utf-8').splitlines()
    ]
    names = {l.split('>')[0].split('=')[0].split('<')[0].strip() for l in lines if l}
    assert 'drf-yasg' in names
    assert 'openai' not in names
