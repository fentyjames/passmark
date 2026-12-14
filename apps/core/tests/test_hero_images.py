"""Homepage hero background carousel & admin console tests (/admin-tools/hero-images/, templates/index.html)."""
import io
import re

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.accounts.models import AuditLog, Organization
from apps.core import hero_services as hs
from apps.core.models import CAPTION_MAX, HeroBackgroundImage, HeroCarouselConfig

pytestmark = pytest.mark.django_db

AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}


def _img(name='hero.jpg', fmt='JPEG', size=(1200, 600), color=(30, 90, 160)):
    buf = io.BytesIO()
    Image.new('RGB', size, color).save(buf, format=fmt)
    ctype = 'image/jpeg' if fmt == 'JPEG' else f'image/{fmt.lower()}'
    return SimpleUploadedFile(name, buf.getvalue(), content_type=ctype)


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def superadmin(django_user_model):
    return django_user_model.objects.create_user(
        email='sa.hero@passmark.test',
        password='pw-123456A!',
        role='superadmin',
        status='active',
    )


@pytest.fixture
def platform_admin(django_user_model):
    return django_user_model.objects.create_user(
        email='platadmin.hero@passmark.test',
        password='pw-123456A!',
        role='admin',
        organization=None,
        status='active',
    )


@pytest.fixture
def institution_admin(django_user_model):
    org = Organization.objects.create(name='Bo Government School', slug='bo-gov', code='BOGOV')
    return django_user_model.objects.create_user(
        email='instadmin.hero@passmark.test',
        password='pw-123456A!',
        role='admin',
        organization=org,
        status='active',
    )


@pytest.fixture
def student_user(django_user_model):
    return django_user_model.objects.create_user(
        email='student.hero@passmark.test',
        password='pw-123456A!',
        role='student',
        status='active',
    )


@pytest.fixture
def sa_client(client, superadmin):
    client.force_login(superadmin)
    return client


@pytest.fixture
def pa_client(django_user_model, platform_admin):
    from django.test import Client
    c = Client()
    c.force_login(platform_admin)
    return c


def _upload(c, *files):
    return c.post('/admin-tools/hero-images/upload/', {'images': list(files)}, **AJAX)


def _make(order=1, active=True, color=(10, 20, 30)):
    h = HeroBackgroundImage(display_order=order, is_active=active, title=f'pic {order}')
    hs.apply_upload(h, _img(color=color), hs.validate_hero_image(_img(color=color)))
    h.save()
    return h


def _hero_tag(c):
    """The homepage opening <section ... id="hero"> tag (CSS is inlined in <head>)."""
    m = re.search(r'<section class="hero[^>]*>', c.get('/').content.decode('utf-8'))
    assert m is not None, 'Homepage <section class="hero..."> not found'
    return m.group(0)


def _captions_block(c):
    m = re.search(r'<div class="hero-captions" id="heroCaptions">(.*?)</div>', c.get('/').content.decode('utf-8'), re.S)
    return m.group(1) if m else None


# ── access & permissions ──

def test_page_requires_sign_in(client):
    r = client.get('/admin-tools/hero-images/')
    assert r.status_code == 302 and '/login/' in r['Location']
    post_r = _upload(client, _img())
    assert post_r.status_code == 401 and post_r.json()['error_type'] == 'not_authenticated'


def test_page_refuses_student_and_institution_admin(client, student_user, institution_admin):
    for user in (student_user, institution_admin):
        client.force_login(user)
        assert client.get('/admin-tools/hero-images/').status_code == 403
        r = _upload(client, _img())
        assert r.status_code == 403 and r.json()['error_type'] == 'permission_denied'
        assert not HeroBackgroundImage.objects.exists()


def test_institution_admin_does_not_see_hero_sidebar_link(client, institution_admin):
    client.force_login(institution_admin)
    dash = client.get('/dashboard/').content.decode('utf-8')
    assert '/admin-tools/hero-images/' not in dash


def test_page_renders_for_superadmin_and_platform_admin_with_passmark_branding(sa_client, pa_client):
    _make()
    for c in (sa_client, pa_client):
        r = c.get('/admin-tools/hero-images/')
        assert r.status_code == 200
        body = r.content.decode('utf-8')
        assert 'id="hero-state"' in body and 'heroImagesAdmin' in body
        assert '<header class="al-page-head">' in body
        assert 'PassMark Online' in body
        assert 'afrilumen' not in body.lower()
        assert 'Offline-First' not in body
        assert '/admin-tools/hero-images/' in body


def test_platform_admin_can_upload_and_change_settings(pa_client, client):
    r = _upload(pa_client, _img('platform-admin.jpg', color=(25, 65, 130)))
    assert r.status_code == 201, r.content
    img_id = r.json()['created'][0]['id']

    r_cfg = pa_client.post('/admin-tools/hero-images/settings/', {'interval_seconds': '8'}, **AJAX)
    assert r_cfg.status_code == 200 and r_cfg.json()['config']['interval_seconds'] == 8

    r_upd = pa_client.post(f'/admin-tools/hero-images/{img_id}/update/', {'caption': 'WASSCE CBT Centre'}, **AJAX)
    assert r_upd.status_code == 200 and r_upd.json()['image']['caption'] == 'WASSCE CBT Centre'

    home_html = client.get('/').content.decode('utf-8')
    assert 'hero--carousel' in home_html
    assert 'data-interval="8"' in home_html
    assert 'WASSCE CBT Centre' in home_html


def test_mutations_are_post_only(sa_client):
    h = _make()
    assert sa_client.get(f'/admin-tools/hero-images/{h.id}/toggle/').status_code == 405


# ── upload & validation ──

def test_upload_creates_rows_with_optimised_copy_and_audit(sa_client):
    r = _upload(sa_client, _img('a.jpg', size=(2400, 1200)), _img('b.png', fmt='PNG', color=(1, 2, 3)))
    assert r.status_code == 201, r.content
    assert len(r.json()['created']) == 2
    rows = list(HeroBackgroundImage.objects.order_by('display_order'))
    assert [h.display_order for h in rows] == [1, 2]
    big = rows[0]
    assert big.display_image.name.endswith('.webp')
    with Image.open(big.display_image.path) as im:
        assert im.width == hs.DISPLAY_MAX_WIDTH
    assert big.display_url.endswith('.webp')
    assert AuditLog.objects.filter(action='HERO_IMAGE_UPLOAD').count() == 2


def test_upload_skips_duplicates_and_reports_bad_files(sa_client):
    _upload(sa_client, _img('a.jpg'))
    fake = SimpleUploadedFile('evil.jpg', b'<svg onload=alert(1)>', content_type='image/jpeg')
    small = _img('small.jpg', size=(400, 300), color=(9, 9, 9))
    r = _upload(sa_client, _img('a-again.jpg'), fake, small)
    assert r.status_code == 400
    body = r.json()
    assert body['duplicates'] == ['a-again.jpg']
    assert {e['name'] for e in body['errors']} == {'evil.jpg', 'small.jpg'}
    assert body['detail']
    assert HeroBackgroundImage.objects.count() == 1


def test_svg_extension_refused():
    with pytest.raises(Exception):
        hs.validate_hero_image(SimpleUploadedFile('x.svg', b'<svg/>', content_type='image/svg+xml'))


# ── public homepage ──

def test_homepage_keeps_default_hero_without_pictures(client):
    body = client.get('/').content.decode('utf-8')
    assert '<section class="hero" id="hero">' in body
    assert 'heroCarousel' not in body and 'hero-carousel.js' not in body


def test_homepage_shows_active_pictures_only(client):
    a = _make(1, color=(1, 1, 1))
    _make(2, active=False, color=(2, 2, 2))
    c = _make(3, color=(3, 3, 3))
    body = client.get('/').content.decode('utf-8')
    assert 'hero--carousel' in body and 'id="heroCarousel"' in body
    assert f'src="{a.display_url}"' in body
    assert f'data-src="{c.display_url}"' in body
    assert body.count('class="hero-slide') == 2
    assert 'hero-carousel.js' in body and 'heroCarouselToggle' in body


def test_single_picture_has_no_controls(client):
    _make()
    body = client.get('/').content.decode('utf-8')
    assert 'hero--carousel' in _hero_tag(client)
    assert 'id="heroCarousel"' in body and 'heroCarouselToggle' not in body


def test_master_switch_off_restores_default(sa_client, client):
    _make()
    r = sa_client.post('/admin-tools/hero-images/settings/', {'enabled': 'false'}, **AJAX)
    assert r.status_code == 200 and r.json()['config']['enabled'] is False
    assert 'heroCarousel' not in client.get('/').content.decode('utf-8')
    sa_client.post('/admin-tools/hero-images/settings/', {'enabled': 'true'}, **AJAX)
    assert 'heroCarousel' in client.get('/').content.decode('utf-8')


def test_interval_validated_and_rendered(sa_client, client):
    _make(1, color=(4, 4, 4))
    _make(2, color=(5, 5, 5))
    assert sa_client.post('/admin-tools/hero-images/settings/', {'interval_seconds': '7'}, **AJAX).status_code == 400
    assert sa_client.post('/admin-tools/hero-images/settings/', {'interval_seconds': '10'}, **AJAX).status_code == 200
    assert HeroCarouselConfig.get_solo().interval_seconds == 10
    assert 'data-interval="10"' in client.get('/').content.decode('utf-8')


# ── toggle / reorder / update / delete ──

def test_toggle_hides_and_shows_on_homepage(sa_client, client):
    h = _make()
    r = sa_client.post(f'/admin-tools/hero-images/{h.id}/toggle/', {'value': 'false'}, **AJAX)
    assert r.status_code == 200 and r.json()['image']['is_active'] is False
    assert 'heroCarousel' not in client.get('/').content.decode('utf-8')
    sa_client.post(f'/admin-tools/hero-images/{h.id}/toggle/', **AJAX)
    h.refresh_from_db()
    assert h.is_active is True


def test_reorder_changes_public_order(sa_client, client):
    a = _make(1, color=(6, 6, 6))
    b = _make(2, color=(7, 7, 7))
    client.get('/')  # warm cache
    r = sa_client.post('/admin-tools/hero-images/reorder/', {'order': f'{b.id},{a.id},not-a-uuid'}, **AJAX)
    assert r.status_code == 200
    assert [i['id'] for i in r.json()['images']] == [str(b.id), str(a.id)]
    assert f'src="{b.display_url}"' in client.get('/').content.decode('utf-8')


def test_update_title_and_replace_image(sa_client):
    h = _make()
    old_checksum = h.checksum
    r = sa_client.post(
        f'/admin-tools/hero-images/{h.id}/update/',
        {'title': ' Freetown ', 'description': 'Exam centre', 'image': _img(color=(200, 10, 10))},
        **AJAX,
    )
    assert r.status_code == 200, r.content
    h.refresh_from_db()
    assert h.title == 'Freetown' and h.description == 'Exam centre' and h.checksum != old_checksum


def test_delete_is_soft_and_hidden_everywhere(sa_client, client):
    h = _make()
    assert sa_client.post(f'/admin-tools/hero-images/{h.id}/delete/', **AJAX).status_code == 200
    h.refresh_from_db()
    assert h.is_deleted and not h.is_active
    assert 'heroCarousel' not in client.get('/').content.decode('utf-8')
    assert sa_client.post(f'/admin-tools/hero-images/{h.id}/toggle/', **AJAX).status_code == 404


# ── background colour (default / solid / gradient) ──

def test_default_style_leaves_hero_untouched(client):
    body = _hero_tag(client)
    assert '<section class="hero" id="hero">' in body
    assert '--hero-custom' not in body


def test_solid_colour_applies_to_hero(sa_client, client):
    r = sa_client.post('/admin-tools/hero-images/settings/', {'bg_mode': 'solid', 'solid_color': '#14532D'}, **AJAX)
    assert r.status_code == 200, r.content
    assert r.json()['config']['solid_color'] == '#14532d'
    body = _hero_tag(client)
    assert 'hero--custom' in body and 'style="--hero-custom: #14532d;"' in body
    assert 'hero--animated' not in body


def test_gradient_with_movement(sa_client, client):
    r = sa_client.post(
        '/admin-tools/hero-images/settings/',
        {
            'bg_mode': 'gradient',
            'gradient_start': '#052e16',
            'gradient_end': '#15803d',
            'gradient_angle': '135',
            'gradient_animate': 'true',
        },
        **AJAX,
    )
    assert r.status_code == 200, r.content
    body = _hero_tag(client)
    assert 'linear-gradient(135deg, #052e16 0%, #15803d 100%)' in body
    assert 'hero--animated' in body
    sa_client.post('/admin-tools/hero-images/settings/', {'gradient_animate': 'false'}, **AJAX)
    assert 'hero--animated' not in _hero_tag(client)


def test_back_to_default(sa_client, client):
    sa_client.post('/admin-tools/hero-images/settings/', {'bg_mode': 'solid'}, **AJAX)
    sa_client.post('/admin-tools/hero-images/settings/', {'bg_mode': 'default'}, **AJAX)
    assert '--hero-custom' not in _hero_tag(client)


@pytest.mark.parametrize(
    'field,value',
    [
        ('solid_color', '#ffffff'),
        ('gradient_end', '#fde68a'),
        ('solid_color', 'red;background:url(x)'),
        ('solid_color', '#12345'),
    ],
)
def test_bad_or_light_colours_refused(sa_client, field, value):
    r = sa_client.post('/admin-tools/hero-images/settings/', {field: value}, **AJAX)
    assert r.status_code == 400 and r.json()['field'] == field
    cfg = HeroCarouselConfig.get_solo()
    assert getattr(cfg, field) != value


def test_bad_mode_and_angle_refused(sa_client):
    assert sa_client.post('/admin-tools/hero-images/settings/', {'bg_mode': 'rainbow'}, **AJAX).status_code == 400
    assert sa_client.post('/admin-tools/hero-images/settings/', {'gradient_angle': '45'}, **AJAX).status_code == 400


def test_custom_colour_also_sits_behind_pictures(sa_client, client):
    _make()
    sa_client.post('/admin-tools/hero-images/settings/', {'bg_mode': 'solid', 'solid_color': '#7f1d1d'}, **AJAX)
    body = _hero_tag(client)
    assert 'hero--carousel' in body and 'hero--custom' in body


# ── captions ──

def test_no_captions_block_without_captions(client):
    _make(1, color=(11, 11, 11))
    _make(2, color=(12, 12, 12))
    assert _captions_block(client) is None


def test_caption_saved_normalised_and_shown(sa_client, client):
    _make(1, color=(13, 13, 13))
    b = _make(2, color=(14, 14, 14))
    r = sa_client.post(
        f'/admin-tools/hero-images/{b.id}/update/',
        {'caption': '  Candidates sitting   WASSCE mock\n in Freetown  '},
        **AJAX,
    )
    assert r.status_code == 200 and r.json()['image']['caption'] == 'Candidates sitting WASSCE mock in Freetown'
    block = _captions_block(client)
    assert block is not None
    assert block.count('class="hero-caption') == 2
    assert 'Candidates sitting WASSCE mock in Freetown' in block
    tags = re.findall(r'<p class="hero-caption[^>]*>', block)
    assert ' hidden' in tags[0]
    assert ' hidden' in tags[1] and 'is-active' not in tags[1]


def test_first_slide_caption_visible_without_js(sa_client, client):
    a = _make(1, color=(15, 15, 15))
    sa_client.post(f'/admin-tools/hero-images/{a.id}/update/', {'caption': 'Freetown CBT Hall'}, **AJAX)
    first_tag = _captions_block(client).split('>')[0]
    assert 'is-active' in first_tag and 'hidden' not in first_tag


def test_caption_is_escaped(sa_client, client):
    a = _make()
    sa_client.post(f'/admin-tools/hero-images/{a.id}/update/', {'caption': '<script>alert(1)</script>'}, **AJAX)
    block = _captions_block(client)
    assert '<script>alert(1)' not in block and '&lt;script&gt;' in block


def test_caption_too_long_refused(sa_client):
    a = _make()
    r = sa_client.post(f'/admin-tools/hero-images/{a.id}/update/', {'caption': 'x' * (CAPTION_MAX + 1)}, **AJAX)
    assert r.status_code == 400 and r.json()['field'] == 'caption'


def test_show_captions_switch(sa_client, client):
    a = _make()
    sa_client.post(f'/admin-tools/hero-images/{a.id}/update/', {'caption': 'Bo'}, **AJAX)
    r = sa_client.post('/admin-tools/hero-images/settings/', {'show_captions': 'false'}, **AJAX)
    assert r.json()['config']['show_captions'] is False
    assert _captions_block(client) is None
    a.refresh_from_db()
    assert a.caption == 'Bo'
