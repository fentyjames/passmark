"""`{{ _("… %s …") }}` doubles every percent sign (Django escapes `%` in
translated template literals), so JS format strings arrive as "Question %%s of
%%s": the page shows "Question %5 of %10" and the msgid never matches the
catalog. Format strings must use `{% translate "…" as v %}{{ v|escapejs }}`.
"""
import pathlib
import re

from django.template import engines
from django.utils import translation

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / 'templates'
VAR_TRANS_WITH_PERCENT = re.compile(r"""\{\{\s*_\((["'])[^"']*%[^"']*\1\)""")


def test_no_percent_format_strings_in_variable_translations():
    offenders = []
    for path in sorted(TEMPLATES.rglob('*.html')):
        src = path.read_text(encoding='utf-8')
        for m in VAR_TRANS_WITH_PERCENT.finditer(src):
            line = src.count('\n', 0, m.start()) + 1
            offenders.append(f'{path.relative_to(TEMPLATES)}:{line}')
    assert not offenders, (
        'Use {% translate "…" as v %}{{ v|escapejs }} for strings with %s:\n' + '\n'.join(offenders))


def test_translate_as_keeps_single_percent_and_js_escapes():
    tpl = engines['django'].from_string(
        '{% load i18n %}{% translate "Question %s of %s" as pct_msg %}{{ pct_msg|escapejs }}')
    with translation.override('en'):
        assert tpl.render({}) == 'Question %s of %s'


def test_exam_hall_page_sends_single_percent_format(client, django_user_model):
    user = django_user_model.objects.create_user(
        email='pct.check@passmark.test', password='Pct-Check-12345', role='student')
    client.force_login(user)
    html = client.get('/exams/practice/').content.decode()
    assert 'fQuestionOf: "Question %s of %s"' in html
    assert '%%s' not in html
