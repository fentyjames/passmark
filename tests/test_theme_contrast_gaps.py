"""Theme contrast gaps found by axe once the role dashboards rendered again
(2026-10-20): link-styled primary buttons lost their white text in the
contrast theme, and plain .bg-border stayed light gray in dark/contrast."""
from pathlib import Path

BASE = (Path(__file__).resolve().parent.parent / 'templates' / 'base.html').read_text(encoding='utf-8')


def test_contrast_theme_link_buttons_keep_readable_text():
    # `[data-theme="contrast"] a { color: #93c5fd !important }` would beat the
    # button text. Primary fills with contrast's light #93c5fd -> black text;
    # danger keeps its dark #b91c1c fill -> white text.
    assert '[data-theme="contrast"] a.al-btn-primary { color: #000 !important; }' in BASE
    assert '[data-theme="contrast"] a.al-btn-danger { color: #fff !important; }' in BASE


def test_plain_bg_border_remapped_in_dark_and_contrast():
    assert (r'[data-theme="dark"] .bg-border, [data-theme="dark"] .bg-border\/60, [data-theme="dark"] .bg-border\/40,'
            in BASE)
    assert (r'[data-theme="contrast"] .bg-border, [data-theme="contrast"] .bg-border\/60, '
            r'[data-theme="contrast"] .bg-border\/40 { background-color: var(--t-border) !important; }') in BASE


def test_contrast_theme_neutral_chip_text_is_white():
    # muted2 (#e5e7eb) on --t-border (#6b7280) is ~3.9:1; white is ~4.8:1.
    assert '[data-theme="contrast"] .bg-border.text-muted2 { color: #fff !important; }' in BASE
