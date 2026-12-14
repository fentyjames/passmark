"""Guards for the 2026-10-21 motion audit (plans/001-005).

- No entrance animation on the keyboard-opened command palette or on every page root.
- The shell grid doesn't tween grid-template-columns; sidebar labels don't use transition-all.
- Dropdowns (.menu-pop) have one motion mechanism and grow from their anchor.
- Hover movement is limited to devices that really hover.
- The status toast fades in and out by transition; badges settle without overshoot.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANIM = (ROOT / 'static/css/animations.css').read_text(encoding='utf-8')
BASE = (ROOT / 'templates/base.html').read_text(encoding='utf-8')


def test_palette_and_page_root_have_no_entrance_animation():
    assert '#al-palette' not in ANIM
    assert not re.search(r'\.al-page\s*\{[^}]*animation', ANIM)


def test_shell_does_not_animate_layout_on_sidebar_toggle():
    assert 'transition: grid-template-columns' not in BASE
    for cls in re.findall(r'class="([^"]*)"', BASE):
        tokens = cls.split()
        if 'al-nav-text' in tokens or 'al-section-label' in tokens:
            assert 'transition-all' not in tokens, cls


def test_menus_have_one_mechanism_and_anchor_origin():
    for path in (ROOT / 'templates').rglob('*.html'):
        html = path.read_text(encoding='utf-8')
        for tag in re.findall(r'<div\b[^>]*>', html, flags=re.S):
            if 'menu-pop' in tag:
                assert 'x-transition' not in tag, f'{path}: {tag[:120]}'
    assert re.search(r'\.menu-pop\.right-0[^{]*\{\s*transform-origin:\s*top right', ANIM)
    assert re.search(r'\[dir="rtl"\] \.menu-pop\.right-0\s*\{\s*transform-origin:\s*top left', ANIM)
    assert re.search(r'\.menu-pop\.bottom-full\s*\{\s*transform-origin:\s*bottom', ANIM)


def test_hover_movement_is_gated_to_fine_pointers():
    assert 'al-nav-icon' not in ANIM
    gated = re.search(r'@media \(hover: hover\) and \(pointer: fine\) \{\s*\.al-media-zoom:hover', ANIM)
    assert gated
    assert re.search(r'@media \(hover: hover\) and \(pointer: fine\) \{\s*\.card-hover:hover \{ transform: translateY\(-1px\); \}', BASE)
    ungated = re.search(r'^\s*\.card-hover:hover \{[^}]*transform', BASE, flags=re.M)
    assert ungated is None or 'translateY' not in ungated.group(0)


def test_toast_uses_a_symmetric_transition_not_a_keyframe():
    assert 'al-toast-in' not in ANIM
    assert not re.search(r'#al-toast\s*\{[^}]*animation', ANIM)
    tag = re.search(r'<div id="al-toast"[^>]*>', BASE, flags=re.S).group(0)
    assert 'x-show="toastOpen"' in tag
    assert 'x-transition:enter-start="al-toast-off"' in tag
    assert 'x-transition:leave-end="al-toast-off"' in tag
    assert re.search(r'#al-toast\.al-toast-off \{ opacity: 0; transform: translate\(-50%, -8px\)', ANIM)
    # the text must outlive the fade-out: the timer closes, it doesn't clear the label
    assert "setTimeout(() => { this.toastOpen = false; }" in BASE


def test_count_badge_has_no_overshoot_or_tiny_scale():
    kf = re.search(r'@keyframes al-pop \{[^\n]*', BASE).group(0)
    assert 'scale(0.6)' not in kf and '1.15' not in kf


def test_loadbar_moves_with_transform():
    kf = re.search(r'@keyframes al-loadbar-slide \{.*?\n\}', ANIM, flags=re.S).group(0)
    assert 'left' not in kf and 'translateX' in kf
