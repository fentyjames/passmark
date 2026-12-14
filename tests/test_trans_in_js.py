"""Translations inside JavaScript must be JS-escaped (audit F-07).

`'{% trans "Submit l'assignment" %}'` inside an Alpine attribute or a <script>
breaks the page as soon as a translation contains an apostrophe (French
"Soumettre l'assignation"). Inside JS use `{{ _("…")|escapejs }}` instead.
"""
import pathlib
import re

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / 'templates'
TRANS = re.compile(r"""\{%\s*trans(?:late)?\s+(["'])((?:(?!\1)[^\\]|\\.)*)\1\s*%\}""")
TAG = re.compile(r"\{%.*?%\}|\{\{.*?\}\}", re.S)
NAME = re.compile(r"""\s([:@]?[\w.:-]+)\s*=\s*$""")


def _js_context(src, i):
    so, sc = src.rfind('<script', 0, i), src.rfind('</script', 0, i)
    if so > sc:
        return True
    head = TAG.sub(lambda m: 'X' * len(m.group(0)), src[max(0, i - 4000):i])
    q = head.rfind('"')
    if q < 0:
        return False
    m = NAME.search(head[:q])
    if not m:
        return False
    name = m.group(1)
    return name[:1] in (':', '@') or name.startswith('x-')


def test_no_unescaped_trans_inside_javascript():
    offenders = []
    for path in sorted(TEMPLATES.rglob('*.html')):
        src = path.read_text(encoding='utf-8')
        for m in TRANS.finditer(src):
            if _js_context(src, m.start()):
                line = src.count('\n', 0, m.start()) + 1
                offenders.append(f'{path.relative_to(TEMPLATES)}:{line} {m.group(2)[:40]}')
    assert not offenders, 'Use {{ _("…")|escapejs }} inside JS:\n' + '\n'.join(offenders[:30])

