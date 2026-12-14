"""al_makemessages must extract {{ _("...") }} from templates, not only {% trans %}."""
from apps.core.management.commands.al_makemessages import VAR_TRANS_RE


def _msgs(src):
    return [m.group('msg') for m in VAR_TRANS_RE.finditer(src)]


def test_extracts_template_variable_gettext():
    assert _msgs('{{ _("Network error occurred.")|escapejs }}') == ['Network error occurred.']
    assert _msgs("{{ _( 'Spaced' ) }}") == ['Spaced']
    assert _msgs(r"""{{ _('It\'s here') }}""") == [r"It\'s here"]


def test_ignores_plain_variables():
    assert _msgs('{{ user_name }} {{ _ }}') == []
