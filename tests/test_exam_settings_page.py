"""/admin-tools/exam-settings/ (templates/admin_tools/exam_settings.html): who may open it, and
the navigation entries. The data behind it is tested in test_exam_access.py."""
import pytest
from django.test import Client

from .exambank_helpers import org, user


def _get(u=None):
    c = Client()
    if u is not None:
        c.force_login(u)
    return c.get('/admin-tools/exam-settings/')


@pytest.mark.django_db
def test_anonymous_is_sent_to_sign_in():
    r = _get()
    assert r.status_code == 302 and '/login' in r['Location']


@pytest.mark.django_db
@pytest.mark.parametrize('role', ['student', 'teacher', 'parent'])
def test_non_admins_get_403(role):
    assert _get(user(f'{role}@x.test', role, org())).status_code == 403


@pytest.mark.django_db
def test_institution_admin_gets_the_page_without_platform_controls():
    r = _get(user('adm@x.test', 'admin', org('School A')))
    html = r.content.decode()
    assert r.status_code == 200 and 'examSettings()' in html
    assert '{"platform": false}' in html
    for tab in ('Durations', 'Access codes', 'Mock exams', 'Reports'):
        assert tab in html
    assert 'Official times come from WAEC' in html and 'Copy this access code now' in html
    # an institution admin does not get the System configuration link
    assert 'href="/admin-tools/system-config/#cfg-exams-title"' not in html


@pytest.mark.django_db
def test_superadmin_gets_the_page_with_platform_controls_and_system_config_link():
    u = user('root@x.test', 'superadmin')
    html = _get(u).content.decode()
    assert '{"platform": true}' in html
    assert 'href="/admin-tools/system-config/#cfg-exams-title"' in html


@pytest.mark.django_db
def test_sidebar_and_quick_links_list_exam_settings_for_admins():
    admin_html = Client()
    a = user('adm2@x.test', 'admin', org('School B'))
    admin_html.force_login(a)
    page = admin_html.get('/dashboard/').content.decode()
    assert 'href="/admin-tools/exam-settings/"' in page

    from apps.core import quick_links
    assert '/admin-tools/exam-settings/' in [q['href'] for q in quick_links.links_for('admin', a)]
    teacher = user('tq@x.test', 'teacher', org('School D'))
    assert '/admin-tools/exam-settings/' not in [q['href'] for q in quick_links.links_for('admin', teacher)]
