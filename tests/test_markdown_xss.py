"""User/teacher/LLM-authored markdown must never reach x-html / innerHTML raw.

- chat renderMd() interpolates URLs into href="…": a " in a message used to
  break out of the attribute (stored XSS -> token theft from localStorage).
- every marked.parse() output is sanitised with DOMPurify (marked passes raw
  HTML through).
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHAT = ROOT / 'templates' / 'chat' / 'index.html'

PAYLOADS = [
    'https://a"onmouseover="alert(1)',
    "see [x](https://a\"onfocus=\"alert(1)) now",
    "https://a'onclick='alert(1)",
    '<img src=x onerror=alert(1)>',
]


def _extract(src, start_pat):
    """Return the source of a JS function/method starting at start_pat (brace-matched)."""
    m = re.search(start_pat, src)
    assert m, start_pat
    i = src.index('{', m.end() - 1)
    depth = 0
    for j in range(i, len(src)):
        if src[j] == '{':
            depth += 1
        elif src[j] == '}':
            depth -= 1
            if depth == 0:
                return src[m.start():j + 1]
    raise AssertionError('unbalanced ' + start_pat)


def _sources():
    for p in (ROOT / 'static' / 'js').rglob('*.js'):
        if 'vendor' in p.parts or 'pyodide' in p.parts:
            continue
        yield p
    yield from (ROOT / 'templates').rglob('*.html')


def test_every_marked_parse_is_sanitised():
    offenders = []
    for p in _sources():
        text = p.read_text(encoding='utf-8', errors='ignore')
        if 'marked.parse(' in text and 'DOMPurify.sanitize' not in text:
            offenders.append(str(p.relative_to(ROOT)))
    assert not offenders, f'marked.parse() without DOMPurify in: {offenders}'
