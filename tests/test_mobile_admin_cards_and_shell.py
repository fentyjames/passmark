import re
from pathlib import Path
import pytest
from django.test import Client

TEMPLATES_DIR = Path("templates")
STATIC_DIR = Path("static")


def test_base_html_mobile_meta_and_shell():
    base_path = TEMPLATES_DIR / "base.html"
    content = base_path.read_text(encoding="utf-8")

    # Mobile web app fullscreen meta tags
    assert 'name="viewport"' in content
    assert 'viewport-fit=cover' in content
    assert 'name="mobile-web-app-capable" content="yes"' in content
    assert 'name="apple-mobile-web-app-capable" content="yes"' in content
    assert 'name="apple-mobile-web-app-status-bar-style"' in content

    # Sidebar mobile header with close button
    assert 'closeMobileSidebar()' in content
    assert 'lg:hidden flex items-center justify-between' in content

    # Auto-close drawer on link click in mobile view
    assert 'closeMobileSidebar()' in content
    assert '@click="if ($event.target.closest(\'a\') && window.innerWidth < 1024) closeMobileSidebar()"' in content

    # Collapsed sidebar text hiding constrained to desktop
    assert '@media (min-width: 1024px)' in content
    assert '.sidebar-collapsed .al-nav-text' in content


def test_mobile_css_sidebar_and_table_cards():
    mobile_css_path = STATIC_DIR / "css" / "mobile.css"
    content = mobile_css_path.read_text(encoding="utf-8")

    # Table card transformation for mobile <=640px
    assert 'table.al-table-cards' in content
    assert 'table.al-table-cards tr' in content
    assert 'content: attr(data-label)' in content
    assert 'table.al-table-cards td[colspan]' in content

    # Mobile drawer unhiding collapsed text
    assert 'html.sidebar-collapsed .al-nav-text' in content
    assert 'position: static !important' in content
    assert 'opacity: 1 !important' in content


def test_exam_access_codes_table_cards():
    path = TEMPLATES_DIR / "admin_tools" / "exam_access_codes.html"
    content = path.read_text(encoding="utf-8")

    assert 'xc-table al-table-cards' in content
    assert 'data-label="{% trans \'Select\' %}"' in content
    assert 'data-label="{% trans \'Access Code\' %}"' in content
    assert 'data-label="{% trans \'Category / Type\' %}"' in content
    assert 'data-label="{% trans \'Label & Scope\' %}"' in content
    assert 'data-label="{% trans \'Redemptions\' %}"' in content
    assert 'data-label="{% trans \'Expires\' %}"' in content
    assert 'data-label="{% trans \'Status\' %}"' in content
    assert 'data-label="{% trans \'Actions\' %}"' in content


def test_exam_results_table_cards():
    path = TEMPLATES_DIR / "admin_tools" / "exam_results.html"
    content = path.read_text(encoding="utf-8")

    assert 'al-table-cards' in content
    assert 'data-label="{% trans \'Candidate\' %}"' in content
    assert 'data-label="{% trans \'Type\' %}"' in content
    assert 'data-label="{% trans \'Exam / Subject\' %}"' in content
    assert 'data-label="{% trans \'Score / Grade\' %}"' in content
    assert 'data-label="{% trans \'Status / Duration\' %}"' in content
    assert 'data-label="{% trans \'Sitting Date\' %}"' in content
    assert 'data-label="{% trans \'Actions\' %}"' in content


def test_campuses_and_roles_table_cards():
    campuses_path = TEMPLATES_DIR / "admin_tools" / "campuses.html"
    campuses_content = campuses_path.read_text(encoding="utf-8")
    assert 'al-table-cards' in campuses_content
    assert 'data-label="{% trans \'Student\' %}"' in campuses_content

    roles_path = TEMPLATES_DIR / "admin_tools" / "roles.html"
    roles_content = roles_path.read_text(encoding="utf-8")
    assert 'al-table-cards' in roles_content
    assert 'data-label="{% trans \'User\' %}"' in roles_content
    assert 'data-label="{% trans \'Permission\' %}"' in roles_content
