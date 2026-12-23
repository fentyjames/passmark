"""Table row actions are labelled icons, and every data table turns into cards on phones
(docs/responsive_tables.md)."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / 'templates'
# Two-column key/count summaries already fit a phone.
TWO_COLUMN = 'x in rep.data.by_'

TAG = r'<%s\b(?:[^>"]|"[^"]*")*>'


def tables():
    for path in sorted(TEMPLATES.rglob('*.html')):
        if 'emails' in path.parts:
            continue
        for m in re.finditer(r'<table\b.*?</table>', path.read_text(encoding='utf-8'), re.S):
            if TWO_COLUMN not in m[0]:
                yield path.relative_to(TEMPLATES).as_posix(), m[0]


ALL_TABLES = list(tables())
ACTION_GROUPS = [(name, cell) for name, t in ALL_TABLES
                 for cell in re.findall(r'<td\b.*?</td>', t, re.S) if 'class="al-acts"' in cell]


def test_every_data_table_becomes_cards():
    assert ALL_TABLES
    assert [n for n, t in ALL_TABLES if 'al-table-cards' not in re.match(TAG % 'table', t)[0]] == []


def test_no_text_buttons_left_in_table_rows():
    left = [n for n, t in ALL_TABLES for c in re.findall(r'<td\b.*?</td>', t, re.S) if 'al-btn' in c]
    assert left == []


def test_action_icons_have_a_tooltip_and_an_accessible_name():
    assert len(ACTION_GROUPS) > 20
    for name, cell in ACTION_GROUPS:
        for tag in re.findall(TAG % '(?:a|button)', cell):
            if 'al-acts__item' in tag:
                continue
            assert 'class="al-act' in tag, (name, tag)
            assert 'data-tip="' in tag and 'aria-label="' in tag, (name, tag)


def test_menus_use_the_shared_button_and_label_their_items():
    menus = [(n, c) for n, c in ACTION_GROUPS if 'al-acts__menu' in c]
    assert menus
    for name, cell in menus:
        assert 'partials/acts_more.html' in cell, name
        assert 'popover="manual"' in cell, name
        for item in re.findall(r'<(a|button)\b((?:[^>"]|"[^"]*")*al-acts__item(?:[^>"]|"[^"]*")*)>(.*?)</\1>', cell, re.S):
            assert '<span' in item[2], (name, item)


@pytest.mark.django_db
def test_shell_loads_the_row_action_assets_before_alpine(superadmin_client):
    html = superadmin_client.get('/admin-tools/full-exams/').content.decode()
    assert '/static/css/al-table-actions.css?v=' in html
    assert html.index('/static/js/al-table-actions.js') < html.index('/static/vendor/alpinejs-')
    assert 'al-acts__more' in html and '#i-more' in html


@pytest.mark.django_db
def test_users_page_emails_people_instead_of_linking_to_the_retired_chat(superadmin_client):
    html = superadmin_client.get('/admin-tools/users/').content.decode()
    table = html[html.index('x-for="u in users"'):]
    assert "'mailto:' + encodeURIComponent(u.email)" in table and '<span>Email</span>' in table
    assert "'mailto:?bcc='" in html
    for name in ('users.html', 'user_detail.html'):
        source = (TEMPLATES / 'admin_tools' / name).read_text(encoding='utf-8')
        assert '/chat/' not in source and 'mailto:' in source, name


def test_revoking_a_role_assignment_asks_first():
    html = (Path(__file__).resolve().parent.parent / 'templates/admin_tools/roles.html').read_text(encoding='utf-8')
    body = html.split('async toggleAssignment(a) {', 1)[1].split('fetch(', 1)[0]
    assert 'if (a.is_active)' in body and 'AlDialog.confirm' in body and 'isConfirmed) return' in body
