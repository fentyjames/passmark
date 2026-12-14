"""Dashboard/profile shortcut tiles and the shared icon sprite."""
import re
from pathlib import Path

import pytest
from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import Resolver404, resolve

from apps.accounts.models import User
from apps.core.quick_links import QUICK_LINKS, links_for

ROOT = Path(__file__).resolve().parent.parent
SPRITE = (ROOT / 'static' / 'icons' / 'al-icons.svg').read_text(encoding='utf-8')
SPRITE_IDS = set(re.findall(r'<symbol id="i-([\w-]+)"', SPRITE))


def _user(email, role, **kw):
    return User.objects.create_user(email=email, password='Pw-123456!', role=role, **kw)


def test_every_quick_link_icon_is_in_the_sprite_and_every_href_resolves():
    for name, links in QUICK_LINKS.items():
        for link in links:
            assert link['icon'] in SPRITE_IDS, (name, link['icon'])
            try:
                resolve(link['href'].split('#')[0].split('?')[0])
            except Resolver404:  # pragma: no cover - the assert explains
                pytest.fail(f'{name}: {link["href"]} does not resolve')


def test_every_al_icon_used_in_templates_exists():
    used = set()
    for path in (ROOT / 'templates').rglob('*.html'):
        used |= set(re.findall(r'{%\s*al_icon\s+"([\w-]+)"', path.read_text(encoding='utf-8')))
    assert used, 'no {% al_icon %} found'
    assert used <= SPRITE_IDS, used - SPRITE_IDS


@pytest.mark.django_db
def test_links_are_filtered_by_role():
    teacher = _user('t@ql.test', 'teacher')
    hrefs = {l['href'] for l in links_for('teach', teacher)}
    assert '/teach/quizzes/' in hrefs and '/exams/reports/' in hrefs
    assert '/admin-tools/exam-bank/' not in hrefs          # needs the exam bank permission
    teacher.user_permissions.add(Permission.objects.get(codename='manage_exambank'))
    teacher = User.objects.get(pk=teacher.pk)               # drop the permission cache
    assert '/admin-tools/exam-bank/' in {l['href'] for l in links_for('teach', teacher)}

    admin = {l['href'] for l in links_for('admin', _user('a@ql.test', 'admin'))}
    assert '/admin-tools/users/' in admin and '/admin-tools/security/' not in admin
    auditor = {l['href'] for l in links_for('admin', _user('au@ql.test', 'auditor'))}
    assert auditor == {'/admin-tools/sessions/', '/audit/'}
    assert all(not l['gated'] for l in links_for('student', _user('s@ql.test', 'student')))


def test_anonymous_render_falls_back_to_css_role_gate():
    links = links_for('admin', None)
    assert links and all(l['gated'] for l in links)


@pytest.mark.django_db
def test_student_dashboard_has_shortcuts():
    c = Client()
    c.force_login(_user('s2@ql.test', 'student', class_level='SSS2'))
    html = c.get('/dashboard/').content.decode()
    assert 'class="al-qlinks"' in html
    assert 'href="/exams/practice/"' in html and 'href="/pricing/"' in html


@pytest.mark.django_db
def test_profile_has_account_shortcuts_and_no_admin_password_link():
    c = Client()
    c.force_login(_user('p@ql.test', 'student'))
    html = c.get('/profile/').content.decode()
    assert '/admin/accounts/user/' not in html
    assert 'requestReset()' in html and 'href="/settings/#sessions"' in html
    assert 'id="level"' in html


@pytest.mark.django_db
def test_student_shortcuts_start_with_practice_quizzes_reports():
    hrefs = [l['href'] for l in links_for('student', _user('order@ql.test', 'student'))]
    assert hrefs[:3] == ['/exams/practice/', '/quizzes/', '/reports/']
