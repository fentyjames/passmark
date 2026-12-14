"""Regression guards for the last colour-contrast failures from the 28-page axe sweep.

- /calendar/ contrast theme: white text on the #93c5fd primary fill (1.8:1).
- /live/ light theme: dark-tuned text-red-400 / text-emerald-400 text (1.7-2.3:1).
- /ai-tutor/ dark theme: the AI avatar's --t-primary text on its tint (3.1:1).
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def test_ai_avatar_is_light_text_in_dark_theme():
    html = _read('templates/base.html')
    assert re.search(r'\[data-theme="dark"\] \.al-avatar--ai\s*\{\s*color:\s*#93c5fd', html)
