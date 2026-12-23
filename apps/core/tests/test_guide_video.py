"""How-to video: managed on /admin-tools/hero-images/, shown in the floating homepage box."""
import os

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.accounts.models import AuditLog
from apps.core import guide_video
from apps.core.models import GuideVideoConfig

pytestmark = pytest.mark.django_db

URL = '/admin-tools/hero-images/video/'
MP4 = b'\x00\x00\x00\x20ftypisom' + b'\x00' * 200
WEBM = b'\x1a\x45\xdf\xa3' + b'\x00' * 200


def _file(name='demo.mp4', data=MP4):
    return SimpleUploadedFile(name, data, content_type='video/mp4')


@pytest.fixture(autouse=True)
def _isolated(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    cache.clear()


@pytest.fixture
def admin(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(
        email='sa.video@passmark.test', password='pw-123456A!', role='superadmin', status='active'))
    return client


@pytest.mark.parametrize('f', [('demo.mp4', MP4), ('demo.webm', WEBM)])
def test_upload_shows_on_homepage_and_audits(admin, f):
    res = admin.post(URL, {'video': _file(*f)})
    assert res.status_code == 200, res.content
    url = res.json()['video']['url']
    html = admin.get('/').content.decode()
    assert 'id="guide-video"' in html and f'data-src="{url}"' in html
    assert AuditLog.objects.filter(action='GUIDE_VIDEO_UPLOAD').exists()


@pytest.mark.parametrize('f', [('demo.mp4', b'<html>not a video</html>'), ('demo.webm', MP4), ('demo.exe', MP4)])
def test_rejects_other_files(admin, f):
    assert admin.post(URL, {'video': _file(*f)}).status_code == 400
    assert not GuideVideoConfig.get_solo().video


def test_rejects_missing_and_oversize(admin, monkeypatch):
    assert admin.post(URL).status_code == 400
    monkeypatch.setattr(guide_video, 'MAX_BYTES', 100)
    assert admin.post(URL, {'video': _file()}).status_code == 400


def test_replace_and_remove_delete_the_old_file(admin, django_capture_on_commit_callbacks):
    admin.post(URL, {'video': _file()})
    first = GuideVideoConfig.get_solo().video.path
    with django_capture_on_commit_callbacks(execute=True):
        admin.post(URL, {'video': _file('b.mp4')})
    second = GuideVideoConfig.get_solo().video.path
    assert not os.path.exists(first) and os.path.exists(second)
    with django_capture_on_commit_callbacks(execute=True):
        assert admin.post(URL + 'remove/').json()['video']['has_video'] is False
    assert not os.path.exists(second)
    assert 'id="guide-video"' not in admin.get('/').content.decode()


def test_settings_text_and_switches(admin):
    admin.post(URL, {'video': _file()})
    assert 'data-start-open="0"' in admin.get('/').content.decode()
    admin.post(URL + 'settings/', {'title': ' My  <b>guide</b> ', 'start_open': 'true'})
    html = admin.get('/').content.decode()
    assert 'My &lt;b&gt;guide&lt;/b&gt;' in html and 'data-start-open="1"' in html
    assert admin.post(URL + 'settings/', {'title': 'x' * 81}).status_code == 400
    admin.post(URL + 'settings/', {'enabled': 'false'})
    assert 'id="guide-video"' not in admin.get('/').content.decode()


def test_homepage_has_no_box_without_a_video_or_when_the_file_is_missing(admin):
    assert 'id="guide-video"' not in admin.get('/').content.decode()
    admin.post(URL, {'video': _file()})
    os.remove(GuideVideoConfig.get_solo().video.path)
    assert 'id="guide-video"' not in admin.get('/').content.decode()


def test_only_platform_staff(client, django_user_model):
    assert client.post(URL, {'video': _file()}).status_code == 401
    client.force_login(django_user_model.objects.create_user(
        email='st.video@passmark.test', password='pw-123456A!', role='student', status='active'))
    for path in (URL, URL + 'settings/', URL + 'remove/'):
        assert client.post(path, {'video': _file()}).status_code == 403


def test_admin_page_has_the_section(admin):
    assert 'id="how-to-video"' in admin.get('/admin-tools/hero-images/').content.decode()


def test_hero_has_the_mobile_slot_only_with_a_video(admin):
    assert 'id="guide-video-slot"' not in admin.get('/').content.decode()
    admin.post(URL, {'video': _file()})
    html = admin.get('/').content.decode()
    assert html.index('class="hero-ctas"') < html.index('id="guide-video-slot"') < html.index('class="hero-facts"')
