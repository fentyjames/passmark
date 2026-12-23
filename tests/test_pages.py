"""Smoke tests: the server-rendered template pages render without errors."""
import re
from pathlib import Path

import pytest
from django.test import Client

# Pages gated server-side (login_required / page_gate): anonymous -> login.
GATED = {'/dashboard/', '/notifications/', '/profile/', '/settings/'}

BASE_HTML = (Path(__file__).resolve().parent.parent / 'templates' / 'base.html').read_text(encoding='utf-8')
TAILWIND_V = re.search(r'tailwind\.css\?v=(\d+)', BASE_HTML).group(1)


@pytest.mark.django_db
@pytest.mark.parametrize('path', [
    '/',
    '/login/',
    '/register/',
    '/dashboard/',
    '/notifications/',
    '/profile/',
    '/settings/',
])
def test_page_renders(path, superadmin_client):
    """Template pages render server-side with HTTP 200 (gated ones once signed in)."""
    client = Client()
    response = client.get(path)
    if path in GATED:
        assert response.status_code == 302 and '/login/' in response.url
        response = superadmin_client.get(path)
    assert response.status_code == 200
    assert b'<!DOCTYPE html>' in response.content or b'<!doctype html>' in response.content


@pytest.mark.django_db
def test_service_worker_served_at_root():
    """sw.js is served at the origin root (it evicts old offline caches and handles Web Push)."""
    response = Client().get('/sw.js')
    assert response.status_code == 200
    assert 'javascript' in response['Content-Type']


@pytest.mark.django_db
def test_base_registers_pwa(superadmin_client):
    """Pages link the manifest and register the service worker."""
    content = superadmin_client.get('/dashboard/').content
    assert b'manifest.webmanifest' in content
    assert b"serviceWorker.register('/sw.js')" in content


@pytest.mark.django_db
def test_metrics_endpoint_if_enabled():
    """When django-prometheus is installed, /metrics serves Prometheus text."""
    from django.conf import settings
    if not getattr(settings, 'PROMETHEUS_ENABLED', False):
        pytest.skip('django-prometheus not installed in this environment')
    response = Client().get('/metrics')
    assert response.status_code == 200
    assert b'python_info' in response.content or b'django_http' in response.content


@pytest.mark.django_db
def test_tailwind_css_deferred_with_critical_inline(superadmin_client):
    resp = superadmin_client.get('/dashboard/')
    html = resp.content.decode()
    assert f'<link rel="stylesheet" href="/static/css/tailwind.css?v={TAILWIND_V}" media="print" onload="this.media=\'all\'" />' in html
    assert f"<noscript><link rel=\"stylesheet\" href=\"/static/css/tailwind.css?v={TAILWIND_V}\" /></noscript>" in html
    assert '<link rel="stylesheet" href="/static/css/tailwind.css?v=3" />' not in html
    # Spot-check a handful of the critical rules actually landed inline, not just the link change.
    assert ".flex{display:flex}" in html
    assert ".bg-surface{--tw-bg-opacity:1;background-color:rgb(255 255 255/var(--tw-bg-opacity,1))}" in html
    assert "@media (min-width:1024px){.lg\\:flex{display:flex}}" in html


@pytest.mark.django_db
def test_mobile_css_deferred_with_root_tokens_inline(superadmin_client):
    resp = superadmin_client.get('/dashboard/')
    html = resp.content.decode()
    assert '<link rel="stylesheet" href="/static/css/mobile.css?v=16" media="print" onload="this.media=\'all\'" />' in html
    assert "<noscript><link rel=\"stylesheet\" href=\"/static/css/mobile.css?v=16\" /></noscript>" in html
    assert '<link rel="stylesheet" href="/static/css/mobile.css?v=13" />' not in html
    assert "--fs-base: clamp(0.92rem, 0.86rem + 0.30vw, 1.02rem);" in html


@pytest.mark.django_db
def test_deferred_stylesheets_use_media_print_fallback_not_preload(superadmin_client):
    """rel=preload silently drops the stylesheet on browsers with JS but no
    native preload support (the <noscript> fallback never fires either, since
    JS IS enabled) - media=print+onload is universally supported instead."""
    resp = superadmin_client.get('/dashboard/')
    html = resp.content.decode()
    assert 'rel="preload"' not in html, "no stylesheet should rely on rel=preload support"
    for href in (
        f'/static/css/tailwind.css?v={TAILWIND_V}',
        '/static/css/mobile.css?v=16',
        '/static/css/animations.css?v=5',
        '/static/css/al-voicebar.css?v=3',
    ):
        assert f'<link rel="stylesheet" href="{href}" media="print" onload="this.media=\'all\'" />' in html
        assert f'<noscript><link rel="stylesheet" href="{href}" /></noscript>' in html
    assert ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700&display=swap" '
            'media="print" onload="this.media=\'all\'" />') in html
    assert ('<noscript><link href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700&display=swap" '
            'rel="stylesheet" /></noscript>') in html
