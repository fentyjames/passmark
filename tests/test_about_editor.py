"""Superadmin About page editor (/admin-tools/about/)."""
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from PIL import Image

from apps.accounts.models import AuditLog
from apps.core.models import AboutUsConfig, StaffMember

pytestmark = pytest.mark.django_db

URL = '/admin-tools/about/'


@pytest.fixture(autouse=True)
def _isolated(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    cache.clear()
    yield
    cache.clear()


def _client(role='superadmin'):
    user = get_user_model().objects.create_user(
        email=f'about-{role}@example.com', password='Str0ng!pass-x', role=role, status='active')
    c = Client()
    c.force_login(user)
    return c


def _png(name='pic.png', size=(400, 200)):
    buf = BytesIO()
    Image.new('RGB', size, (20, 120, 200)).save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


def _text(**over):
    data = {'title': 'About PassMark Online', 'headline': 'Ready for exam day',
            'story': '', 'mission': '', 'vision': ''}
    data.update(over)
    return data


@pytest.mark.parametrize('role', ['admin', 'teacher', 'student'])
def test_only_superadmins_can_open_or_save(role):
    c = _client(role)
    assert c.get(URL).status_code == 403
    assert c.post(URL + 'update/', _text(headline='Hacked')).status_code == 403
    assert AboutUsConfig.get_solo().headline != 'Hacked'


def test_anonymous_is_sent_to_login():
    r = Client().get(URL)
    assert r.status_code == 302 and '/login/' in r['Location']


def test_editor_page_shows_current_text_and_team():
    cfg = AboutUsConfig.get_solo()
    cfg.story = 'We started in Freetown.'
    cfg.save()
    StaffMember.objects.create(name='Aminata Kamara', role='Head of Content')
    html = _client().get(URL).content.decode()
    assert '<h1 class="al-page-head__title">About page</h1>' in html
    assert 'We started in Freetown.' in html
    assert 'Aminata Kamara' in html and 'Head of Content' in html
    assert 'action="/admin-tools/about/update/"' in html
    assert 'action="/admin-tools/about/team/add/"' in html
    assert 'href="/about/"' in html


def test_saving_text_updates_the_public_page_and_is_audited():
    c = _client()
    _ = Client().get('/about/')  # warm the public page cache
    r = c.post(URL + 'update/', _text(headline='Ready for exam day', mission='Every candidate, ready.'))
    assert r.status_code == 302 and r['Location'] == URL
    cfg = AboutUsConfig.get_solo()
    assert cfg.headline == 'Ready for exam day' and cfg.mission == 'Every candidate, ready.'
    html = Client().get('/about/').content.decode()
    assert 'Ready for exam day' in html and 'Every candidate, ready.' in html
    assert AuditLog.objects.filter(action='ABOUT_US_CONFIG_UPDATED').exists()
    assert 'About Us configuration updated' in c.get(URL).content.decode()


def test_empty_headline_is_refused_with_a_message():
    c = _client()
    r = c.post(URL + 'update/', _text(headline='  '), follow=True)
    assert r.status_code == 200
    assert 'headline is required' in r.content.decode()
    assert AboutUsConfig.get_solo().headline != ''


def test_banner_upload_and_remove():
    c = _client()
    c.post(URL + 'update/', {**_text(), 'banner_image': _png()})
    cfg = AboutUsConfig.get_solo()
    assert cfg.banner_url
    assert cfg.banner_url in Client().get('/about/').content.decode()
    c.post(URL + 'update/', {**_text(), 'remove_banner': 'on'})
    assert not AboutUsConfig.get_solo().banner_url


def test_svg_banner_is_refused():
    c = _client()
    bad = SimpleUploadedFile('x.svg', b'<svg xmlns="http://www.w3.org/2000/svg"/>', content_type='image/svg+xml')
    r = c.post(URL + 'update/', {**_text(), 'banner_image': bad}, follow=True)
    assert 'SVG' in r.content.decode()
    assert not AboutUsConfig.get_solo().banner_url


def test_add_edit_hide_and_remove_a_team_member():
    c = _client()
    r = c.post(URL + 'team/add/', {'name': 'Mohamed Sesay', 'role': 'Founder', 'bio': 'Teacher for 12 years.',
                                   'display_order': '1', 'show_on_homepage': ['false', 'true'],
                                   'photo': _png('face.png', (200, 200))})
    assert r.status_code == 302 and r['Location'] == URL
    person = StaffMember.objects.get(name='Mohamed Sesay')
    assert person.photo_url and person.show_on_homepage
    assert 'Mohamed Sesay' in Client().get('/about/').content.decode()

    c.post(URL + f'team/{person.id}/update/', {'name': 'Mohamed Sesay', 'role': 'Founder and CEO',
                                              'display_order': '2', 'show_on_homepage': ['false', 'true']})
    person.refresh_from_db()
    assert person.role == 'Founder and CEO' and person.display_order == 2
    assert 'Founder and CEO' in Client().get('/about/').content.decode()

    r = c.post(URL + f'team/{person.id}/toggle/', {'field': 'show_on_homepage', 'value': 'false'})
    assert r.status_code == 302 and r['Location'] == URL
    person.refresh_from_db()
    assert not person.show_on_homepage
    assert 'Mohamed Sesay' not in Client().get('/about/').content.decode()

    c.post(URL + f'team/{person.id}/delete/')
    person.refresh_from_db()
    assert person.is_deleted
    assert f'id="ab-p-{person.id}"' not in c.get(URL).content.decode()
    actions = set(AuditLog.objects.values_list('action', flat=True))
    assert {'STAFF_MEMBER_CREATED', 'STAFF_MEMBER_UPDATED', 'STAFF_MEMBER_TOGGLED',
            'STAFF_MEMBER_DELETED'} <= actions


def test_unticking_show_hides_and_ticking_brings_back_an_inactive_member():
    c = _client()
    person = StaffMember.objects.create(name='Fatmata Bangura', role='Editor', is_active=False)
    c.post(URL + f'team/{person.id}/update/', {'name': 'Fatmata Bangura', 'role': 'Editor',
                                              'show_on_homepage': ['false', 'true']})
    person.refresh_from_db()
    assert person.is_active and person.show_on_homepage
    c.post(URL + f'team/{person.id}/update/', {'name': 'Fatmata Bangura', 'role': 'Editor',
                                              'show_on_homepage': 'false'})
    person.refresh_from_db()
    assert not person.show_on_homepage


def test_show_button_reactivates_an_inactive_member():
    c = _client()
    person = StaffMember.objects.create(name='Ibrahim Koroma', role='Support', is_active=False,
                                        show_on_homepage=False)
    c.post(URL + f'team/{person.id}/toggle/', {'field': 'show_on_homepage', 'value': 'true'})
    person.refresh_from_db()
    assert person.is_active and person.show_on_homepage


def test_bad_link_is_refused_with_a_message():
    c = _client()
    r = c.post(URL + 'team/add/', {'name': 'X', 'role': 'Y', 'linkedin_url': 'javascript:alert(1)'}, follow=True)
    assert 'Only http:// and https://' in r.content.decode()
    assert not StaffMember.objects.filter(name='X').exists()


def test_team_changes_need_post():
    c = _client()
    assert c.get(URL + 'team/add/').status_code == 405


def test_sidebar_and_palette_link_to_the_editor():
    html = _client().get(URL).content.decode()
    assert 'href="/admin-tools/about/"' in html
    assert "href: '/admin-tools/about/', roles: ['superadmin']" in html
