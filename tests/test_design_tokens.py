"""Guards for the semantic design tokens added in UI modernization Slice 1.

base.html holds the token layer inline. These tests parse the raw template
text (not a rendered page) so they run without a DB or a browser.
"""
import re
from pathlib import Path

BASE_HTML = Path(__file__).resolve().parent.parent / "templates" / "base.html"

PER_THEME_TOKENS = [
    "--t-success-bg", "--t-warning-bg", "--t-error-bg",
    "--t-scrim", "--t-on-grad", "--t-on-grad-muted",
    "--t-sidebar-bg-workspace",
]
ROOT_ONLY_TOKENS = ["--r-control", "--r-card"]

# Exact values the spec pins, per theme. (theme_key -> {token -> value})
EXPECTED = {
    "light": {
        "--t-success-bg": "#e6f2ec", "--t-warning-bg": "#f7ede3", "--t-error-bg": "#fbeaea",
        "--t-on-grad": "#ffffff",
    },
    "dark": {
        "--t-success-bg": "#12241c", "--t-warning-bg": "#241a10", "--t-error-bg": "#241414",
    },
}


def _text():
    return BASE_HTML.read_text(encoding="utf-8")


def test_per_theme_tokens_defined_in_all_five_blocks():
    text = _text()
    for token in PER_THEME_TOKENS:
        # one declaration per theme block: light, dark, contrast, children, elderly
        count = len(re.findall(re.escape(token) + r"\s*:", text))
        assert count == 5, f"{token}: expected 5 declarations (one per theme), found {count}"


def test_radius_tokens_defined_once():
    text = _text()
    for token in ROOT_ONLY_TOKENS:
        count = len(re.findall(re.escape(token) + r"\s*:", text))
        assert count == 1, f"{token}: expected exactly 1 declaration, found {count}"
    assert "--r-control: 4px" in text or "--r-control:4px" in text
    assert "--r-card: 6px" in text or "--r-card:6px" in text


def _srgb_to_lin(c):
    c = c / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_str):
    hex_str = hex_str.lstrip("#")
    r, g, b = (int(hex_str[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _srgb_to_lin(r) + 0.7152 * _srgb_to_lin(g) + 0.0722 * _srgb_to_lin(b)


def _contrast(a, b):
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# Foreground tokens already shipped (base.html): light + dark values.
FG = {
    "light": {"--t-success-bg": "#0f7038", "--t-warning-bg": "#9a4708", "--t-error-bg": "#b91c1c"},
    "dark": {"--t-success-bg": "#34d399", "--t-warning-bg": "#fbbf24", "--t-error-bg": "#f87171"},
}


def test_status_chip_backgrounds_meet_AA_against_their_foreground():
    for theme, tokens in EXPECTED.items():
        for token, bg in tokens.items():
            if token not in FG[theme]:
                continue
            ratio = _contrast(bg, FG[theme][token])
            assert ratio >= 4.5, f"{theme} {token} {bg} vs {FG[theme][token]}: {ratio:.2f} < 4.5"


def test_exact_light_and_dark_values_present():
    text = _text()
    for _theme, tokens in EXPECTED.items():
        for token, value in tokens.items():
            assert f"{token}: {value}" in text or f"{token}:{value}" in text, f"missing {token}: {value}"
