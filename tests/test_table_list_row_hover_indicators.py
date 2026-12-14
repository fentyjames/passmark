import pytest
from django.test import Client

pytestmark = pytest.mark.django_db


def test_base_html_table_and_list_row_hover_rules():
    with open('templates/base.html', 'r', encoding='utf-8') as f:
        base_content = f.read()

    # Universal table row hover and active indicator
    assert 'table tbody tr:hover' in base_content
    assert 'background-color: var(--t-surf2) !important;' in base_content
    assert 'table tbody tr:hover > td:first-child' in base_content
    assert 'box-shadow: inset 4px 0 0 var(--t-primary) !important;' in base_content

    # RTL support
    assert '[dir="rtl"] table tbody tr:hover > td:first-child' in base_content
    assert 'box-shadow: inset -4px 0 0 var(--t-primary) !important;' in base_content

    # Focus-within and active row state support
    assert 'table tbody tr:focus-within' in base_content
    assert 'table tbody tr.is-active' in base_content
    assert 'table tbody tr.active' in base_content
    assert 'table tbody tr.is-selected' in base_content

    # Interactive list row hover indicator
    assert '.al-row-hover:hover' in base_content
    assert '.al-list-row:hover' in base_content
    assert '.xh-row:hover' in base_content


def test_mobile_css_table_cards_hover_indicators():
    with open('static/css/mobile.css', 'r', encoding='utf-8') as f:
        mobile_content = f.read()

    # Mobile card row hover and active indicator
    assert 'table.al-table-cards tr:hover' in mobile_content
    assert 'border-color: var(--t-primary) !important;' in mobile_content
    assert 'inset 4px 0 0 var(--t-primary)' in mobile_content
    assert '[dir="rtl"] table.al-table-cards tr:hover' in mobile_content


def test_rendered_pages_include_table_and_row_hover_styles():
    client = Client()
    # Check rendered HTML
    response = client.get('/login/')
    assert response.status_code == 200
    html = response.content.decode('utf-8')
    assert 'al-row-hover:hover' in html or 'table tbody tr:hover' in html or 'inset 4px 0 0 var(--t-primary)' in html
