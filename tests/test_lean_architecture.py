"""TDD tests for Task 4: PassMark Online 7-app lean architecture, online-first cleanup, and fresh DB migration."""
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from django.test import Client


EXPECTED_LOCAL_APPS = {
    'apps.core',
    'apps.accounts',
    'apps.exambank',
    'apps.quizzes',
    'apps.billing',
    'apps.notifications',
    'apps.analytics',
}

DECOMMISSIONED_APPS = {
    'apps.courses',
    'apps.modules',
    'apps.lessons',
    'apps.assignments',
    'apps.progress',
    'apps.certificates',
    'apps.library',
    'apps.sync',
    'apps.chat',
    'apps.meetings',
    'apps.livestreams',
    'apps.attendance',
    'apps.schedule',
    'apps.polls',
    'apps.labs',
    'apps.presentations',
    'apps.gamification',
    'apps.schoolfees',
    'apps.donations',
    'apps.finance',
    'apps.curriculum',
    'apps.registrations',
    'ai_tutor',
}


def test_installed_apps_contains_only_seven_lean_local_apps():
    installed = set(settings.INSTALLED_APPS)
    local_apps = {
        app for app in installed
        if app.startswith('apps.') or app == 'ai_tutor'
    }
    assert local_apps == EXPECTED_LOCAL_APPS
    assert not (installed & DECOMMISSIONED_APPS)


def test_no_offline_or_captive_middlewares_or_decommissioned_context_processors():
    mw = set(settings.MIDDLEWARE)
    assert 'apps.core.captive.CaptivePortalMiddleware' not in mw
    assert 'apps.accounts.middleware.OfflineContextMiddleware' not in mw

    ctx_procs = set(settings.TEMPLATES[0]['OPTIONS']['context_processors'])
    assert 'apps.certificates.branding.context' not in ctx_procs
    assert 'apps.core.context_processors.school_fees_nav' not in ctx_procs
    assert 'apps.core.context_processors.device_trust' not in ctx_procs
    assert 'apps.core.context_processors.lan_moved' not in ctx_procs


@pytest.mark.django_db
def test_service_worker_never_caches_and_only_handles_push():
    """Online-first: the worker evicts legacy caches and has no fetch handler, so it can
    never serve stale pages. It stays registered only to receive Web Push."""
    resp = Client().get('/sw.js')
    assert resp.status_code == 200
    assert 'application/javascript' in resp['Content-Type']
    body = resp.content.decode('utf-8')
    assert 'caches.keys' in body and 'caches.delete' in body
    assert "addEventListener('fetch'" not in body and 'caches.open' not in body and 'cache.put' not in body
    assert "addEventListener('push'" in body and "addEventListener('notificationclick'" in body


def test_decommissioned_app_directories_and_root_debug_clutter_removed():
    base = Path(settings.BASE_DIR)
    for app_path in DECOMMISSIONED_APPS:
        rel = app_path.replace('.', '/')
        assert not (base / rel).exists(), f'Decommissioned directory still exists: {rel}'

    assert not (base / 'config' / 'settings' / 'offline.py').exists()
    assert not (base / 'config' / 'settings' / 'lan_sqlite.py').exists()
    assert not list(base.glob('*_verify.py'))
    assert not list(base.glob('*_sweep.py'))


def test_django_system_check_passes_with_zero_issues():
    call_command('check')


@pytest.mark.django_db
def test_prune_legacy_tables_command_runs_dry_and_confirm():
    from io import StringIO

    out = StringIO()
    call_command('passmark_prune_legacy_tables', stdout=out)
    assert 'PassMark' in out.getvalue()

    out2 = StringIO()
    call_command('passmark_prune_legacy_tables', '--confirm', stdout=out2)
    assert 'PassMark' in out2.getvalue()
