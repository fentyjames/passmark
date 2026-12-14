"""Static + render checks for the session admin page and its nav entries."""
import re
from pathlib import Path

import pytest
from django.test import Client

TEMPLATES = Path(__file__).resolve().parent.parent / 'templates'


def read(rel):
    return (TEMPLATES / rel).read_text(encoding='utf-8')


@pytest.mark.django_db
def test_page_renders():
    from django.contrib.auth import get_user_model
    client = Client()
    assert client.get('/admin-tools/sessions/').status_code == 302  # sign-in required
    client.force_login(get_user_model().objects.create_user(
        email='sess-page-super@test.com', password='Sess-Page-12345!', role='superadmin'))
    r = client.get('/admin-tools/sessions/')
    assert r.status_code == 200
    html = r.content.decode()
    assert 'x-data="sessionAdminPage()"' in html and 'session-admin-i18n' in html


def test_page_contract():
    src = read('admin_tools/sessions.html')
    assert "'/api/v1/session-admin/'" in src
    assert 'role="tablist"' in src and 'role="tab" ' in src and 'role="tabpanel"' in src
    assert 'al-table-cards' in src and 'al-col-lo' in src
    assert 'x-init="init()"' not in src and 'window.Auth' not in src
    assert 'navigator.onLine' in src
    assert 'not a verified physical device' in src
    for forbidden in ('refresh_jtis', 'fingerprint_hash', 'email_hash'):
        assert forbidden not in src
    assert 'hidden md:' not in src and 'focus:outline-none' not in src


def test_sidebar_links_for_admins_and_auditors():
    base = read('base.html')
    assert base.count('href="/admin-tools/sessions/"') == 2
    assert 'nav_admin_sessions' in base and 'nav_admin_sessions_auditor' in base


def test_tables_per_tab_and_fixes():
    src = read('admin_tools/sessions.html')
    for tab in ('sessions', 'devices', 'attempts'):
        assert '<template x-if="tab === \'%s\'' % tab in src
    # every table opener is followed directly by its <table> (one root per x-if)
    openers = src.count('<template x-if="tab === ')
    direct = re.findall(r'<template x-if="tab ===[^"]*">\s*<table', src)
    assert len(direct) == openers >= 6
    assert 'x-show="tab === \'sessions\'">' not in src.split('<table')[1]
    assert 'this.rows = []' in src
    assert 'End session — {name}' in src and "End {name}'s session" not in src
    assert 'deviceTypeLabel(' in src
    assert "getElementById('sa-panel-'" in src


def test_user_detail_has_sessions_panel():
    src = read('admin_tools/user_detail.html')
    assert 'x-data="userSessionsPanel()"' in src and 'function userSessionsPanel()' in src
    assert "'/api/v1/session-admin/'" in src and 'revoke-all/' in src
    assert 'id="us-dialog"' in src and 'navigator.onLine' in src
    # placed between the details grid and the academic tabs
    assert src.index('userSessionsPanel()') < src.index('class="ud-tabs" role="tablist"')
    assert 'x-init="init()"' not in src
    assert 'deviceTypeLabel(' in src and 'tabindex="-1"' in src


REASON_CODES = ('admin', 'admin_all', 'device_deactivated', 'concurrent_limit',
                'user_logout', 'user_other_devices', 'password_change', 'suspend')


def test_revoked_label_and_reason_subline():
    sess = read('admin_tools/sessions.html')
    det = read('admin_tools/user_detail.html')
    for src in (sess, det):
        assert 'Ended by an administrator' not in src
        assert 'revokeReasonLabel(' in src
        assert '{% trans "Ended" as' in src
    island = sess[sess.index('function sessionAdminPage()'):]
    for code in REASON_CODES:
        assert (code + ': I.rv') in island
        assert (code + ': I.rv') in det


def test_session_page_robustness():
    src = read('admin_tools/sessions.html')
    assert 'downloading' in src and ':disabled="downloading"' in src
    assert 'tab !== this.tab' in src
    assert '.filter((o) => o && o.id)' in src
    assert 'failMsg(' in src and 'finally { this.downloading = false; }' in src
    assert "params.get('q')" in src
    base = read('base.html')
    assert 'al-filters__check' in src
    assert 'min-height: 44px' in base.split('.al-filters__check {')[1].split('}')[0]


def test_user_panel_link_prefilters_and_catches():
    src = read('admin_tools/user_detail.html')
    assert 'tab=sessions&q=' in src
    panel = src[src.index('function userSessionsPanel()'):]
    assert 'catch {' in panel and 'failMsg(' in panel


def test_reports_tab_contract():
    src = read('admin_tools/sessions.html')
    assert "'reports'" in src and 'reports/' in src
    for kind in ('active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history'):
        assert f"'{kind}'" in src, kind
    for rule in ('failed_burst_account', 'failed_burst_ip', 'success_after_failures',
                 'new_country', 'over_limit', 'many_ips'):
        assert rule in src, rule
    assert 'suspicious_24h' in src and 'ruleLabel(' in src
    # every table still lives in its own x-if
    assert 'kind !== this.rep.kind' in src or 'kind === this.rep.kind' in src


def test_avatars_and_phone_filter_disclosure():
    src = read('admin_tools/sessions.html')
    assert 'al-avatar' in src and 'AlAvatar.initials(' in src and 'AlAvatar.colorFor(' in src
    assert 'aria-expanded' in src and 'filtersOpen' in src
    assert '@media (max-width: 640px)' in src or '@media (max-width:640px)' in src
    assert 'x-html' not in src
    style = src[src.index('<style>'):src.index('</style>')]
    # the shared .al-filters grid lives in base.html's <head> style, before this page's
    # collapse rule, so the phone collapse wins the cascade
    assert '.al-filters.sa-filters--collapsed { display: none; }' in style
    assert 'class="al-filters"' in src and '.al-filters { display: grid' in read('base.html')
    assert "%(n)s records" in src


def test_report_summary_names_the_report_and_uses_language_plurals():
    src = read('admin_tools/sessions.html')
    assert 'reportLine=t_rp_line' in src and 'kSuspicious=t_rp_suspicious' in src
    # Plural form comes from the djangojs catalog (CLDR rules per language), not n === 1.
    for name in ('summaryText() {', 'pageLabel() {'):
        fn = src[src.index(name):]
        fn = fn[:fn.index('\n    },')]
        assert 'ngettext(' in fn and '=== 1' not in fn
    assert 'I.reportLine' in src[src.index('summaryText() {'):]
    anchors = (TEMPLATES.parent / 'static/js/i18n.js').read_text(encoding='utf-8')
    for msgid in ("'%(n)s record'", "'%(n)s record · %(from)s – %(to)s'",
                  "'Page %(page)s of %(pages)s · %(count)s record'"):
        assert msgid in anchors
