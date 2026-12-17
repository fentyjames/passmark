"""Request body cap (apps.core.middleware.RequestBodyLimitMiddleware), the 50 MB
exam-bank question upload limit, and the hardened HTTPS settings (lan_https)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client, override_settings

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.django_db
MB = 1024 * 1024


def _post(path, size, content_type='application/json'):
    # Content-Length is what the middleware judges; a small real body keeps the test fast.
    return Client().generic('POST', path, data=b'{}', content_type=content_type,
                            CONTENT_LENGTH=str(size))


def test_large_json_body_refused_on_ordinary_routes():
    r = _post('/api/v1/auth/login/', 6 * MB)
    assert r.status_code == 413 and r.json()['error_type'] == 'request_too_large'


def test_question_routes_accept_up_to_the_full_limit():
    r = _post('/api/v1/exam-bank/papers/import-json/', 40 * MB)
    assert r.status_code != 413                 # reaches the view (auth decides next)
    r = _post('/api/v1/exam-bank/papers/import-json/', settings.DATA_UPLOAD_MAX_MEMORY_SIZE + 1)
    assert r.status_code == 413


def test_multipart_uploads_are_left_to_their_file_limits():
    r = _post('/api/v1/billing/me/', 20 * MB, content_type='multipart/form-data; boundary=x')
    assert r.status_code != 413


def test_small_bodies_pass():
    r = Client().post('/api/v1/auth/login/', data='{"email": "a@b.test", "password": "x"}',
                      content_type='application/json')
    assert r.status_code != 413


def test_exambank_question_upload_limit_is_50mb():
    assert settings.EXAMBANK_UPLOAD_MAX_MB == 50
    src = (ROOT / 'static' / 'js' / 'exambank' / 'upload_station.js').read_text(encoding='utf-8')
    assert '25 * 1024 * 1024' not in src and 'dataset.maxMb' in src


def test_exam_bank_page_passes_the_limit_to_the_upload_station():
    from apps.accounts.models import User
    admin = User.objects.create_user(email='eb@p.test', password='Password@123', first_name='E',
                                     last_name='B', role='superadmin', is_staff=True, is_superuser=True)
    c = Client()
    c.force_login(admin)
    r = c.get('/admin-tools/exam-bank/')
    assert r.status_code == 200
    assert f'data-max-mb="{settings.EXAMBANK_UPLOAD_MAX_MB}"' in r.content.decode()


def _lan_https(code):
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='config.settings.lan_https',
               SECRET_KEY='x' * 64 + 'Strong-Test-Key-0123456789')
    return subprocess.run([sys.executable, '-c', 'import django; django.setup(); ' + code],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


def test_lan_https_settings_are_hardened():
    out = _lan_https(
        'from django.conf import settings as s; '
        'print(s.DEBUG, s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, "*" in list(s.ALLOWED_HOSTS), '
        'any("8447" in o for o in s.CSRF_TRUSTED_ORIGINS))')
    assert out.returncode == 0, out.stderr
    assert out.stdout.split()[-5:] == ['False', 'True', 'True', 'False', 'False']


def test_lan_https_refuses_a_weak_secret_key():
    env = dict(os.environ, DJANGO_SETTINGS_MODULE='config.settings.lan_https',
               SECRET_KEY='django-insecure-abc')
    out = subprocess.run([sys.executable, '-c', 'import django; django.setup()'], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode != 0 and 'SECRET_KEY' in out.stderr


def test_https_launcher_uses_lan_https_and_spares_other_projects():
    src = (ROOT / 'deploy' / 'serve-lan-https.ps1').read_text(encoding='utf-8')
    assert "config.settings.lan_https" in src and 'lan_sqlite' not in src
    assert 'function Test-OursProcess' in src
    # Both places that stop processes check they belong to this checkout.
    assert src.count('Test-OursProcess $') >= 2


def test_autostart_installer_is_safe_beside_another_server():
    src = (ROOT / 'deploy' / 'install-autostart.ps1').read_text(encoding='utf-8')
    assert '[int]$Port = 8447' in src and '-Port $Port' in src
    assert "$taskArgs += ' -NoServices'" in src and 'LocalPort 3310' in src
    assert 'function Test-OursProcess' in src and '$foreignWebPorts' in src
    assert '[switch]$DryRun' in src
    assert 'daphne :8001' not in src


def test_passmark_keeps_to_its_own_https_port():
    """Another server (afrilumen) owns 443/80/8001 on this PC: PassMark never
    takes them unless -StandardPorts is given, whichever server starts first."""
    serve = (ROOT / 'deploy' / 'serve-lan-https.ps1').read_text(encoding='utf-8')
    assert '[switch]$StandardPorts' in serve and '[int[]]$ReservedPorts = @(80, 443, 8001, 8443)' in serve
    assert 'if ($Port -in $ReservedPorts)' in serve
    block = serve[serve.index('$nameOn = $false'):serve.index('foreach ($p in @(443, 80))')]
    assert 'if ($StandardPorts)' in block and 'if ($nameOn)' in block
    inst = (ROOT / 'deploy' / 'install-autostart.ps1').read_text(encoding='utf-8')
    assert "if ($StandardPorts) { $taskArgs += ' -StandardPorts' }" in inst
    assert '$skipNameTask = $foreignWebPorts -or -not $StandardPorts' in inst
