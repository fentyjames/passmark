"""Tests for sidebar scroll position preservation and active menu/sub-menu visibility.
Ensures that clicking a menu or submenu item preserves the scroll position
and keeps the active menu/sub-menu item visible on the screen without requiring
the user to manually scroll again.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
BASE_HTML = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')


def test_sidebar_has_scroll_container_with_sidebar_scroll_class():
    assert '<nav class="flex-1 overflow-y-auto overflow-x-hidden py-2 sidebar-scroll"' in BASE_HTML


def test_immediate_pre_paint_scroll_restoration():
    """Verify an inline script runs right after sidebar </nav> to restore scrollTop before paint."""
    sidebar_start = BASE_HTML.index('id="al-sidebar"')
    nav_end = BASE_HTML.index('</nav>', sidebar_start)
    snippet = BASE_HTML[nav_end:nav_end + 350]
    assert "<script>" in snippet
    assert "sessionStorage.getItem('al-sidebar-scroll')" in snippet
    assert "nav.scrollTop = parseInt(saved, 10)" in snippet


def test_active_link_detection_and_aria_current():
    """Verify DOMContentLoaded detects the active link and sets aria-current."""
    assert "let activeLink = sidebarNav.querySelector('.al-nav-link.nav-active, .al-nav-link.active, [aria-current=\"page\"]')" in BASE_HTML
    assert "activeLink.setAttribute('aria-current', 'page')" in BASE_HTML


def test_parent_nav_group_opened_for_active_item():
    """Verify any parent submenu group containing the active item is automatically given is-open and has-active."""
    assert "const group = activeLink.closest('.al-nav-group')" in BASE_HTML
    assert "group.classList.add('is-open', 'has-active')" in BASE_HTML
    assert "toggle.setAttribute('aria-expanded', 'true')" in BASE_HTML


def test_active_item_scroll_into_view_calculation():
    """Verify that if the active item is outside the visible area, sidebarNav scrolls to keep it in view."""
    assert "const isVisible = (itemRect.top >= navRect.top && itemRect.bottom <= navRect.bottom)" in BASE_HTML
    assert "sidebarNav.scrollTop -= (navRect.top - itemRect.top + 16)" in BASE_HTML
    assert "sidebarNav.scrollTop += (itemRect.bottom - navRect.bottom + 16)" in BASE_HTML


def test_sidebar_scroll_events_saved():
    """Verify scroll and click events on sidebar links save the scroll position."""
    assert "sidebarNav.addEventListener('scroll'" in BASE_HTML
    assert "sessionStorage.setItem('al-sidebar-scroll', sidebarNav.scrollTop)" in BASE_HTML
    assert "sidebarNav.querySelectorAll('a.al-nav-link').forEach" in BASE_HTML


def test_submenu_toggle_ensures_expanded_panel_in_view():
    """Verify expanding a submenu panel scrolls the panel into view if pushed off bottom."""
    assert "sidebarNav.querySelectorAll('.al-nav-group__toggle').forEach" in BASE_HTML
    assert "targetRect.bottom > navRect.bottom" in BASE_HTML


def test_exam_management_group_includes_exam_access_codes():
    """The Exam Management submenu opens on every /admin-tools/exam-* page, access codes included,
    and on /admin-tools/full-exams/."""
    assert ("{% if '/admin-tools/exam-' in request.path or '/admin-tools/full-exams/' in request.path %}"
            "is-open has-active{% endif %}") in BASE_HTML
    assert 'href="/admin-tools/exam-access-codes/"' in BASE_HTML


def test_mobile_drawer_scrolls_active_into_view():
    """Verify mobile drawer opening scrolls the active item into view."""
    toggle_sidebar = BASE_HTML[BASE_HTML.index('toggleSidebar()'):BASE_HTML.index('toggleCollapse()')]
    assert 'this.mobileOpen' in toggle_sidebar
    assert 'active.getBoundingClientRect()' in toggle_sidebar
