"""Shell-chrome guards for UI Slice 1: workspace cue, collapsed-rail a11y,
aria-current PE snippet. (The repo-wide h1-scale guard is added in Task 7.)"""
import re
from pathlib import Path

import pytest
from django.test import Client

BASE_HTML = (Path(__file__).resolve().parent.parent / "templates" / "base.html").read_text(encoding="utf-8")


@pytest.mark.django_db
def test_teach_page_marks_workspace(superadmin_client):
    html = superadmin_client.get("/teach/quizzes/").content.decode()
    assert 'data-workspace="teach"' in html
    assert '<p class="al-workspace-label"' in html


def test_workspace_sidebar_tint_wins_cascade():
    # The [data-workspace] sidebar tint (Task 5) sits *after* base.html's
    # `#al-sidebar { background: … !important }` author rule, so it must also
    # carry `!important` or it always loses the cascade and never renders.
    # (test_teach_page_marks_workspace only inspects label markup, not cascade.)
    m = re.search(
        r'\[data-workspace="teach"\] #al-sidebar[^{]*\{([^}]*)\}',
        BASE_HTML,
        re.DOTALL,
    )
    assert m, '[data-workspace="teach"] #al-sidebar rule block not found'
    bg = re.search(r"background\s*:[^;}]*;?", m.group(1))
    assert bg, "no `background` declaration in the workspace sidebar rule"
    assert "!important" in bg.group(0), (
        "workspace sidebar tint `background` must be !important: " + bg.group(0)
    )


@pytest.mark.django_db
def test_learner_page_has_no_workspace_cue(superadmin_client):
    html = superadmin_client.get("/dashboard/").content.decode()
    assert 'data-workspace=""' in html
    assert '<p class="al-workspace-label"' not in html


def test_collapsed_rail_text_stays_in_a11y_tree():
    # the collapsed rule must use an sr-only clip, not visibility:hidden/width:0,
    # so icon-only rail links keep an accessible name (a11y audit P0-2).
    m = re.search(r"\.sidebar-collapsed \.al-nav-text[^{]*\{([^}]*)\}", BASE_HTML)
    assert m, "collapsed .al-nav-text rule not found"
    body = m.group(1)
    assert "clip-path: inset(50%)" in body or "clip: rect(0 0 0 0)" in body
    assert "visibility: hidden" not in body


def test_aria_current_snippet_present():
    assert "aria-current" in BASE_HTML
    assert ".al-nav-link.nav-active" in BASE_HTML or "al-nav-link.nav-active" in BASE_HTML


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/notifications/"])
def test_reference_pages_use_page_header(path, django_user_model):
    # Both pages redirect signed-out visitors to the login page.
    c = Client()
    c.force_login(django_user_model.objects.create_user(email='hdr@shell.test', password='x', role='student'))
    html = c.get(path).content.decode()
    assert html.count("<h1") == 1
    assert "al-page-head__title" in html
    # `al-page-head__title` alone is a weak signal (the token also appears in
    # base.html's inlined critical CSS on every page); assert the rendered
    # component element too so this genuinely fails until the page adopts it.
    assert '<header class="al-page-head">' in html


def test_no_offscale_h1_in_templates():
    """Page <h1>s are `font-display font-bold text-2xl` app-wide (Slice 1).

    The regex also catches under-scale (`text-base`/`text-sm`/`text-lg`) so a
    future page <h1> can't quietly ship too small. Two known <h1>s are dense
    docked/sticky panel titles, NOT `.al-page` page headers, and stay small by
    design — they're explicitly allowlisted by (path, substring)."""
    root = Path(__file__).resolve().parent.parent / "templates"
    allow = {
        ("ai_tutor/chat.html", '<h1 class="font-display font-bold text-sm text-text">'),
        ("lessons/player.html", '<h1 class="font-display font-bold text-base text-text leading-tight truncate"'),
    }
    bad = []
    pat = re.compile(r"<h1[^>]*font-display font-bold text-(base|sm|lg|xl|3xl|4xl|5xl)\b")
    for p in root.rglob("*.html"):
        rel = p.relative_to(root).as_posix()
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if not pat.search(line):
                continue
            if any(rel == a_rel and a_sub in line for a_rel, a_sub in allow):
                continue
            bad.append(f"{rel}:{i}")
    assert not bad, "off-scale <h1> (should be text-2xl): " + ", ".join(bad)


def test_footer_sits_at_viewport_bottom_while_content_loads():
    # On first paint most pages are nearly empty, so a footer that follows the
    # content in normal flow sits high and is shoved down when data arrives
    # (CLS 0.02-0.06 on every async page). A flex column with a growing content
    # wrapper keeps it at the bottom of short pages from the start.
    assert re.search(r'<main id="al-main"[^>]*>\s*<div class="al-main-body">\s*\{% block content %\}\{% endblock %\}\s*</div>', BASE_HTML)
    main_rule = re.search(r'#al-main \{\s*grid-column: 2;[^}]*\}', BASE_HTML).group(0)
    assert 'display: flex;' in main_rule and 'flex-direction: column;' in main_rule
    assert re.search(r'\.al-main-body \{[^}]*flex: 1 0 auto;[^}]*min-width: 0;', BASE_HTML)


def test_sidebar_meter_and_account_block_hold_their_size():
    # The storage meter's visibility is known at first paint (API support),
    # not after the async estimate, so it never flips hidden -> shown.
    m = re.search(r'function dashFooter\(\) \{.*?init\(\)', BASE_HTML, re.S).group(0)
    assert "hasStorage: !!(navigator.storage && navigator.storage.estimate)" in m
    assert "this.hasStorage = true;" not in BASE_HTML
    # The role line under the name has height before the user loads.
    assert "x-text=\"userRole || '\u00a0'\"" in BASE_HTML


def _sidebar_html():
    start = BASE_HTML.index('<aside id="al-sidebar"')
    return BASE_HTML[start:BASE_HTML.index('</aside>', start)]


def test_role_nav_is_known_at_first_paint():
    # Role-only sidebar sections used to be <template x-if> blocks that only
    # existed after Alpine started, so inserting them pushed the rest of the
    # sidebar down on every teacher/admin page (CLS). The pre-paint script
    # sets html[data-role] from the cached user, and CSS shows the sections.
    pre = BASE_HTML[:BASE_HTML.index("d.classList.add('al-preload');")]
    assert "localStorage.getItem('user')" in pre
    assert "d.setAttribute('data-role', " in pre
    m = re.search(r'applyUser\(u\) \{.*?\n      \},', BASE_HTML, re.S).group(0)
    assert "document.documentElement.setAttribute('data-role', u.role" in m

    side = _sidebar_html()
    assert 'includes(userRole)' not in side and "userRole ===" not in side
    gated = re.findall(r'<(\w+) class="al-role-gated[^"]*" data-roles="([^"]+)"', side)
    assert sorted(r for _, r in gated) == sorted([
        'teacher exam_reviewer admin superadmin',  # Teaching & Review
        'teacher admin superadmin',   # Quiz Authoring
        'auditor',                    # Oversight
        'sales',                      # Voucher Sales
        'admin superadmin',           # Admin tools (last section)
        'superadmin',                 # Payment gateways (Plans & Billing)
        'superadmin',                 # Institutions & Orgs (People & accounts)
        'superadmin',                 # Security settings (Security & system)
    ])
    assert re.search(r'\.al-role-gated \{ display: none; \}', BASE_HTML)
    for role in ('teacher', 'exam_reviewer', 'admin', 'superadmin', 'auditor', 'sales', 'student', 'parent'):
        assert f'html[data-role="{role}"] .al-role-gated[data-roles~="{role}"]' in BASE_HTML


def test_html_style_binding_does_not_wipe_other_inline_props():
    # A string `:style` makes Alpine call setAttribute('style', …), which
    # erases every other inline custom property on <html> — notably
    # `--al-kb` (AlKeyboard's on-screen-keyboard offset), set before Alpine
    # starts and again on each visualViewport resize. The object form uses
    # style.setProperty and leaves the rest alone.
    tag = re.search(r"<html\b[^>]*>", BASE_HTML, re.DOTALL).group(0)
    m = re.search(r'\s:style="([^"]*)"', tag)
    assert m, "<html> lost its :style binding for --al-font-size"
    assert m.group(1).strip().startswith("{"), (
        "<html> :style must be an object, not a string: " + m.group(1)
    )
