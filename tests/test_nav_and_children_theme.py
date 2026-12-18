"""Sidebar "Security & system" submenu, the District Oversight gate fix, and
the Children theme layer (presets, pictures, mascot)."""
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

ROOT = Path(__file__).resolve().parent.parent
BASE = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
        'source', 'track', 'wbr', 'path', 'circle', 'rect', 'use', 'ellipse', 'polyline', 'line'}


class _Nav(HTMLParser):
    """Records, for every <a>/<button> inside #al-sidebar, its classes and the
    ancestor chain (roles gates + nav-group classes)."""

    def __init__(self):
        super().__init__()
        self.stack, self.items, self.in_sidebar = [], [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in VOID:
            return
        if a.get('id') == 'al-sidebar':
            self.in_sidebar = len(self.stack) + 1
        self.stack.append((tag, a))
        if self.in_sidebar and tag in ('a', 'button'):
            self.items.append({'tag': tag, 'attrs': a, 'anc': list(self.stack[:-1])})

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if self.in_sidebar and len(self.stack) < self.in_sidebar:
            self.in_sidebar = 0


def _nav(html):
    p = _Nav()
    p.feed(html)
    return p.items


def _roles(item):
    """Intersection of every .al-role-gated ancestor's data-roles (None = ungated)."""
    allowed = None
    for _tag, a in item['anc']:
        if 'al-role-gated' in (a.get('class') or '').split():
            r = set(a.get('data-roles', '').split())
            allowed = r if allowed is None else allowed & r
    return allowed


def _link(items, href):
    return [i for i in items if i['attrs'].get('href') == href]


def _in_group(item, group_id=None):
    if group_id:
        return any(a.get('id') == group_id for _t, a in item['anc'])
    return any('al-nav-group__panel' in (a.get('class') or '') for _t, a in item['anc'])


@pytest.fixture
def superadmin(db):
    return get_user_model().objects.create_user(
        email='nav-sa@example.com', password='Str0ng!pass-x', role='superadmin', status='active')


def _get(user, url):
    c = Client()
    c.force_login(user)
    r = c.get(url)
    assert r.status_code == 200, (url, r.status_code)
    return r.content.decode()


AD, SA = {'admin', 'superadmin'}, {'superadmin'}
ADMIN_GROUPS = {
    'al-nav-exambank': {
        '/admin-tools/exam-bank/': AD,
        '/admin-tools/exam-settings/': AD,
        '/admin-tools/full-exams/': AD,
        '/admin-tools/exam-question-reports/': AD,
        '/admin-tools/exam-access-codes/': AD,   # plus a server-side superadmin {% if %}
        '/admin-tools/exam-access-codes/stock/': AD,
        '/admin-tools/exam-results/': AD,
    },
    'al-nav-billing': {
        '/admin-tools/billing/': AD,
        '/admin-tools/finance/vouchers/': AD,
        '/admin-tools/vendors/': AD,
        '/admin-tools/seats/': AD,
        '/admin-tools/billing/gateways/': SA,
    },
    'al-nav-people': {
        '/admin-tools/users/': AD,
        '/admin-tools/institutions/': SA,
        '/admin-tools/institution/': AD,
        '/admin-tools/campuses/': AD,
        '/admin-tools/roles/': AD,
    },
    'al-nav-secsys': {
        '/admin-tools/sessions/': AD,
        '/audit/': AD,
        '/admin-tools/analytics/daily/': AD,   # same platform-staff {% if %} as hero-images
        '/admin-tools/hero-images/': AD,   # plus a server-side platform-staff {% if %}
        '/admin-tools/faq/': AD,           # same platform-staff {% if %} as hero-images
        '/admin-tools/security/': SA,
        '/admin-tools/system-config/': SA,
        '/admin-tools/sms/': SA,
        '/admin-tools/contact-box/': SA,
        '/admin-tools/about/': SA,
        '/admin/': SA,
    },
}


@pytest.mark.django_db
def test_admin_tools_submenus_hold_their_links_with_role_gates(superadmin):
    items = _nav(_get(superadmin, '/dashboard/'))
    for gid, expect in ADMIN_GROUPS.items():
        for href, roles in expect.items():
            grouped = [i for i in _link(items, href) if _in_group(i, gid)]
            assert len(grouped) == 1, (gid, href)
            assert _roles(grouped[0]) == roles, (href, _roles(grouped[0]))
        held = {i['attrs'].get('href') for i in items if _in_group(i, gid) and i['tag'] == 'a'}
        assert held == set(expect), gid
    # Each admin page is listed once (no duplicates across or outside the submenus).
    # (Timetables is also under Records for every role, on purpose.)
    for expect in ADMIN_GROUPS.values():
        for href in set(expect) - {'/schedule/timetables/'}:
            admin_copies = [i for i in _link(items, href) if _roles(i) not in ({'auditor'}, {'sales'})
                            and 'al-nav-link' in (i['attrs'].get('class') or '')]
            assert len(admin_copies) == 1, href
    auditor_sessions = [i for i in _link(items, '/admin-tools/sessions/') if not _in_group(i)]
    assert len(auditor_sessions) == 1 and _roles(auditor_sessions[0]) == {'auditor'}
    sales_codes = [i for i in _link(items, '/admin-tools/exam-access-codes/') if not _in_group(i)]
    assert len(sales_codes) == 1 and _roles(sales_codes[0]) == {'sales'}


def test_admin_tools_is_the_last_sidebar_section():
    side = BASE[BASE.index('id="al-sidebar"'):]
    side = side[:side.index('  </nav>')]
    labels = re.findall(r'<div class="al-section-label">\{% trans "([^"]+)" %\}</div>', side)
    assert labels[-1] == 'Admin tools', labels
    order = [side.index(f'aria-controls="{g}"') for g in ADMIN_GROUPS]
    assert order == sorted(order)


@pytest.mark.django_db
def test_group_toggle_is_an_accessible_button(superadmin):
    items = _nav(_get(superadmin, '/dashboard/'))
    toggles = [i for i in items if 'al-nav-group__toggle' in (i['attrs'].get('class') or '') and i['attrs'].get('aria-controls') == 'al-nav-secsys']
    assert len(toggles) == 1
    t = toggles[0]['attrs']
    assert toggles[0]['tag'] == 'button' and t.get('type') == 'button'
    assert t.get('aria-controls') == 'al-nav-secsys'
    assert t.get('aria-expanded') == 'false'          # closed on an unrelated page
    assert 'id="al-nav-secsys"' in _get(superadmin, '/dashboard/')


@pytest.mark.django_db
@pytest.mark.parametrize('url,gid', [
    ('/admin-tools/security/', 'al-nav-secsys'),
    ('/admin-tools/sessions/', 'al-nav-secsys'),
    ('/admin-tools/system-config/', 'al-nav-secsys'),
    ('/admin-tools/contact-box/', 'al-nav-secsys'),
    ('/admin-tools/about/', 'al-nav-secsys'),
    ('/admin-tools/hero-images/', 'al-nav-secsys'),
    ('/admin-tools/billing/', 'al-nav-billing'),
    ('/admin-tools/exam-bank/', 'al-nav-exambank'),
    ('/admin-tools/full-exams/', 'al-nav-exambank'),
])
def test_group_renders_open_with_active_child_on_its_pages(superadmin, url, gid):
    html = _get(superadmin, url)
    m = re.search(r'<div class="al-nav-group ([^"]*)"[^>]*>\s*<button[^>]*aria-controls="' + gid + '"', html)
    assert m and 'is-open' in m.group(1) and 'has-active' in m.group(1)
    assert re.search(r'aria-expanded="true"\s+aria-controls="' + gid + '"', html)
    # only the current page's submenu is open
    assert len(re.findall(r'aria-expanded="true"\s+aria-controls="al-nav-', html)) == 1
    items = _nav(html)
    active = [i for i in _link(items, url) if _in_group(i, gid)]
    assert 'nav-active' in active[0]['attrs']['class']


def test_collapsed_rail_rules_are_desktop_only():
    base = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
    i = base.index('.sidebar-collapsed .al-nav-group__toggle { display: none; }')
    assert '@media (min-width: 1024px) {' in base[i - 800:i]


def test_sidebar_scroll_preservation_and_active_position_in_base_html():
    base = (ROOT / 'templates' / 'base.html').read_text(encoding='utf-8')
    # Immediate pre-paint scroll restore after </nav>
    assert "sessionStorage.getItem('al-sidebar-scroll')" in base
    assert "#al-sidebar .sidebar-scroll" in base
    # Check that scroll listeners save scroll position
    assert "sessionStorage.setItem('al-sidebar-scroll', sidebarNav.scrollTop)" in base
    # Submenu toggles keep opened groups in view and update scroll
    assert ".al-nav-group__toggle" in base
    # Active element detection and keep-in-view logic present
    assert "sidebarNav.scrollTop -=" in base
    assert "sidebarNav.scrollTop +=" in base


# ── Children theme ─────────────────────────────────────────────────────────

PRESETS = ('blueberry', 'ocean', 'jungle', 'sunshine', 'bubblegum', 'galaxy', 'savanna', 'emerald')


def test_every_children_preset_has_tokens_pattern_dot_and_label():
    for p in PRESETS:
        assert f"--kid-pat-{p}: url(\"data:image/svg+xml," in BASE, p
        assert f".cpreset-dot-{p}" in BASE, p
        assert f"{{ id: '{p}'," in BASE, p
        if p != 'blueberry':  # blueberry is the base [data-theme="children"] block
            assert f'[data-theme="children"][data-child-preset="{p}"] {{' in BASE, p
            assert f'[data-child-preset="{p}"]' in BASE.split('--kid-pattern: var(--kid-pat-blueberry)')[1]
    settings = (ROOT / 'templates' / 'accounts' / 'settings.html').read_text(encoding='utf-8')
    for p in PRESETS:
        assert f'.al-cpreset__swatch--{p}' in settings, p


def test_children_pictures_switch_off_paths():
    # user choice + the reading modes + lessons switch the pictures off
    for sel in ('[data-kid-pattern="off"] body', '[data-readability="high"] body',
                '[data-reading-assist="on"] body', '.course-mode body', 'body.al-embed'):
        assert '[data-theme="children"]' + sel in BASE or '[data-theme="children"] ' + sel in BASE, sel
    # pre-paint mirror + Alpine state + setter
    assert "localStorage.getItem('al-kid-pattern') === 'off'" in BASE
    assert ":data-kid-pattern=\"kidPatterns ? null : 'off'\"" in BASE
    assert 'setKidPatterns(on)' in BASE


def test_children_pattern_is_faint():
    for m in re.finditer(r"fill-opacity='\.(\d+)' stroke-opacity='\.(\d+)'", BASE):
        assert int(m.group(1)) <= 10 and int(m.group(2)) <= 12


def test_mascot_is_decorative_and_children_only(db):
    m = (ROOT / 'templates' / 'partials' / '_kid_mascot.html').read_text(encoding='utf-8')
    assert 'aria-hidden="true"' in m and 'al-kid-only' in m
    assert '.al-kid-only { display: none; }' in BASE
    assert '[data-theme="children"] .al-kid-only { display: block; }' in BASE
    # its bob animation is gated on reduced motion
    i = BASE.index('.al-kid-mascot { animation')
    assert 'prefers-reduced-motion: no-preference' in BASE[i - 200:i]
    assert 'html:not([data-motion="reduce"])' in BASE[i - 80:i]


@pytest.mark.django_db
def test_settings_page_renders_pictures_switch(superadmin):
    html = _get(superadmin, '/settings/')
    assert 'role="switch" aria-labelledby="kid-patterns-label"' in html
    assert 'al-cpreset-grid' in html


@pytest.mark.django_db
def test_mascot_partial_renders_no_comment_text(superadmin):
    # Django's {# #} is single-line only; a multi-line one renders as page text.
    html = _get(superadmin, '/dashboard/')
    assert 'al-kid-mascot' in html
    assert 'Children-theme mascot' not in html
