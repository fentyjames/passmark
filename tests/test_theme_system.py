"""Theme preference: 'system' follows the OS light/dark setting, and /settings/
has an Appearance picker for every theme. 'al-theme' stores the *preference*
(possibly 'system'); the pre-paint scripts resolve it before first paint."""
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

ROOT = Path(__file__).resolve().parent.parent
BASE = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
AUTH_BASE = (ROOT / 'templates' / 'accounts' / 'auth_base.html').read_text(encoding='utf-8')
THEMES = ('system', 'light', 'dark', 'contrast', 'children', 'elderly')


@pytest.mark.parametrize('src', [BASE, AUTH_BASE], ids=['base', 'auth_base'])
def test_pre_paint_resolves_system_theme(src):
    assert "localStorage.getItem('al-theme') || 'system'" in src
    assert "matchMedia('(prefers-color-scheme: dark)')" in src


def test_shell_keeps_preference_separate_from_resolved_theme():
    assert "{ id: 'system',   label: gettext('System') }" in BASE
    assert '_resolveTheme(pref)' in BASE
    # persisting the resolved theme would silently turn 'system' into light/dark
    assert "localStorage.setItem('al-theme', this.themePref)" in BASE
    assert "localStorage.setItem('al-theme', this.theme)" not in BASE


@pytest.fixture
def client_logged_in(db):
    user = get_user_model().objects.create_user(
        email='theme.settings@example.test', password='Passw0rd!x', role='student')
    c = Client()
    c.force_login(user)
    return c


def test_settings_page_offers_every_theme(client_logged_in):
    html = client_logged_in.get('/settings/').content.decode()
    assert 'id="appearance"' in html
    for t in THEMES:
        assert f'id="theme-{t}" value="{t}"' in html
        assert f"@change=\"setTheme('{t}')\"" in html
    assert 'id="reduce-motion"' in html


def test_view_toggles_share_one_segmented_control():
    """Calendar Month/Agenda and courses grid/list used to style their selected
    segment differently (solid primary vs tint). Both now use .al-seg, whose
    selected segment is filled with the active theme's primary colour."""
    assert ('.al-seg > button[aria-pressed="true"],\n'
            '    .al-seg > .al-seg__radio:checked + label { background: var(--t-primary); color: #fff; }') in BASE
    assert '[data-theme="contrast"] .al-seg > button[aria-pressed="true"],' in BASE


SEGMENTED = {
    'templates/accounts/settings.html': 'al-seg al-seg--md',
}


@pytest.mark.parametrize('path', sorted(SEGMENTED))
def test_every_segmented_toggle_uses_al_seg(path):
    html = (ROOT / path).read_text(encoding='utf-8')
    assert f'class="{SEGMENTED[path]}"' in html


def test_al_seg_supports_radio_markup_without_has():
    assert '.al-seg > .al-seg__radio:checked + label { background: var(--t-primary); color: #fff; }' in BASE
    css = BASE[BASE.index('/* .al-seg'):BASE.index('.al-seg__badge {')]
    rules = css[css.index('*/') + 2:]  # skip the explanatory comment, which names :has()
    assert ':has(' not in rules
