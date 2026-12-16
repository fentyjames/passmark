"""Install the app: a public /install/ page anyone can share, links to it from
the public site and the signed-in shell, and an install card on the dashboard
that only shows when the browser can install."""
import json
import re
from pathlib import Path

import pytest
from django.test import Client

from .exambank_helpers import user

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.django_db
@pytest.mark.parametrize('signed_in', [False, True])
def test_install_page_renders_for_everyone(signed_in):
    c = Client()
    if signed_in:
        c.force_login(user('s@a.test', 'student'))
    r = c.get('/install/')
    assert r.status_code == 200
    body = r.content.decode()
    assert 'data-pwa-install' in body                       # the one-tap install button
    assert 'id="install-steps"' in body                     # fallback steps the button scrolls to
    for device in ('data-install-device="android"', 'data-install-device="ios"', 'data-install-device="desktop"'):
        assert device in body
    assert '/static/manifest.webmanifest' in body
    assert '/static/js/al-pwa-install.js' in body
    assert 'http://testserver/install/' in body              # shareable link
    assert 'afrilumen' not in body.lower() and 'Offline-First' not in body


@pytest.mark.django_db
def test_public_header_links_to_install_page():
    body = Client().get('/faq/').content.decode()
    assert body.count('href="/install/"') >= 2               # desktop nav + mobile menu


@pytest.mark.django_db
def test_shell_sidebar_and_dashboard_offer_install():
    c = Client()
    c.force_login(user('s@a.test', 'student'))
    body = c.get('/dashboard/').content.decode()
    assert 'href="/install/"' in body
    assert 'data-hide-when-installed' in body
    # The card stays hidden until the browser reports it can install.
    card = re.search(r'<section[^>]*data-pwa-install-card[^>]*>', body)
    assert card and 'hidden' in card.group(0)
    # Installer script loads before Alpine (CLAUDE.md §0.2).
    assert body.index('/static/js/al-pwa-install.js') < body.index('/static/vendor/alpinejs-')


def test_install_script_never_uses_blocking_alert():
    js = (ROOT / 'static/js/al-pwa-install.js').read_text(encoding='utf-8')
    assert not re.search(r'(?<![\w.])alert\(', js)
    assert 'AlDialog.alert' not in js
    assert "'/install/'" in js                               # last-resort fallback is the steps page


def test_manifest_is_installable():
    m = json.loads((ROOT / 'static/manifest.webmanifest').read_text(encoding='utf-8'))
    assert m['display'] in ('standalone', 'fullscreen', 'minimal-ui')
    assert m['start_url'] and m['name'] == 'PassMark Online'
    sizes = {i['sizes'] for i in m['icons']}
    assert {'192x192', '512x512'} <= sizes
    for icon in m['icons']:
        assert (ROOT / icon['src'].lstrip('/')).exists(), icon['src']
