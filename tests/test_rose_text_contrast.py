"""`text-rose-500` (#f43f5e) used as TEXT fails WCAG AA contrast in the light
and dark themes. Text uses the theme-aware `text-error` token instead; the
raw rose is allowed only on <svg> icons and `hover:` states of icon buttons."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_no_text_rose_500_on_text():
    offenders = []
    files = list((REPO / 'templates').rglob('*.html')) + list((REPO / 'static' / 'js').rglob('*.js'))
    for f in files:
        if 'vendor' in f.parts or 'pyodide' in f.parts:
            continue
        for n, line in enumerate(f.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
            for m in re.finditer(r'(?<![\w:-])text-rose-500\b', line):
                if '<svg' in line[:m.start()].rsplit('>', 1)[-1] or line.lstrip().startswith('<svg'):
                    continue
                offenders.append(f'{f.relative_to(REPO)}:{n}')
    assert offenders == [], offenders
