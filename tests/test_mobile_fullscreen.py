"""Phones: app-level fullscreen hides the browser URL bar (static/js/al-fullscreen.js).

While the whole document is fullscreen, ``document.fullscreenElement`` is
<html>, so viewers must ask ``alFsEl()`` (element-level fullscreen only) or
their own fullscreen buttons would exit the app's fullscreen instead.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
JS = (ROOT / 'static' / 'js' / 'al-fullscreen.js').read_text(encoding='utf-8')

VIEWERS = [
    'static/js/lessons/player.js',
    'static/js/pdf_viewer.js',
    'static/js/al_media_viewer.js',
    'static/js/studio/present.js',
]


def test_base_loads_fullscreen_helper_before_viewers():
    helper = BASE.index('/static/js/al-fullscreen.js')
    assert helper < BASE.index('/static/js/pdf_viewer.js')
    assert helper < BASE.index('/static/js/al_media_viewer.js')
    assert helper < BASE.index('/static/vendor/alpine')


def test_dead_scroll_hack_removed():
    assert 'scrollTo(0, 1)' not in BASE


def test_menu_toggle_present_and_hidden_by_default():
    assert 'data-al-fs-toggle style="display:none"' in BASE


def test_helper_hides_navigation_ui_and_ignores_app_level_fullscreen():
    assert "navigationUI: 'hide'" in JS
    assert 'window.alFsEl' in JS
    assert 'el === de ? null : el' in JS


def test_viewers_use_element_level_fullscreen_check():
    for rel in VIEWERS:
        src = (ROOT / rel).read_text(encoding='utf-8')
        assert 'document.fullscreenElement' not in src, rel
