"""Every translated string keeps exactly the placeholders of its source.

Machine translation (bootstrap_translations) sometimes rewrites `{code}` as
`%(code)s`, translates the name inside `{done}`, or invents a `%s`. Django
then raises or renders the literal, and JS `.replace('{n}', …)` silently
no-ops — so a mismatched msgstr must be left empty (English fallback).
"""
import re
from pathlib import Path

import polib
import pytest

PLACEHOLDER = re.compile(r"%\([^)]+\)[sd]|%[sd]|\{[^}]+\}")
CATALOGS = sorted(Path(__file__).resolve().parent.parent.glob('locale/*/LC_MESSAGES/*.po'))


def _ph(text):
    return sorted(PLACEHOLDER.findall(text or ''))


@pytest.mark.parametrize('path', CATALOGS, ids=lambda p: f'{p.parts[-3]}/{p.name}')
def test_translations_preserve_placeholders(path):
    bad = []
    for entry in polib.pofile(str(path)):
        if entry.obsolete:
            continue
        if entry.msgid_plural:
            for idx, text in (entry.msgstr_plural or {}).items():
                src = entry.msgid if idx == 0 else entry.msgid_plural
                # Singular forms may legitimately drop the count ("one hour").
                if text and _ph(text) and _ph(text) != _ph(src) and _ph(text) != _ph(entry.msgid_plural):
                    bad.append(entry.msgid)
        elif entry.msgstr and _ph(entry.msgstr) != _ph(entry.msgid):
            bad.append(entry.msgid)
    assert not bad, f'{len(bad)} placeholder mismatches, e.g. {bad[:5]}'
