"""Platform logo: upload/remove on /admin-tools/hero-images/, app-wide display, and PDFs."""
import io

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.accounts.models import AuditLog
from apps.core import branding
from apps.core.models import PlatformBrandingConfig
from apps.core.pdf_branding import builtin_logo_path, passmark_logo_path

pytestmark = pytest.mark.django_db

AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}


def _logo(name='logo.png', fmt='PNG', size=(400, 120), mode='RGBA'):
    buf = io.BytesIO()
    Image.new(mode, size, (20, 60, 200, 255) if mode == 'RGBA' else (20, 60, 200)).save(buf, format=fmt)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=f'image/{fmt.lower()}')


@pytest.fixture(autouse=True)
def _isolated(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def superadmin(django_user_model):
    return django_user_model.objects.create_user(email='sa.logo@passmark.test', password='pw-123456A!',
                                                 role='superadmin', status='active')


@pytest.fixture
def student(django_user_model):
    return django_user_model.objects.create_user(email='st.logo@passmark.test', password='pw-123456A!',
                                                 role='student', status='active')


def _upload(client, f):
    return client.post('/admin-tools/hero-images/logo/', {'logo': f}, **AJAX)


def test_upload_stores_png_and_audits(client, superadmin):
    client.force_login(superadmin)
    res = _upload(client, _logo('brand.jpg', 'JPEG', mode='RGB'))
    assert res.status_code == 200, res.content
    body = res.json()['logo']
    assert body['has_logo'] and body['url'].endswith('.png?v=' + PlatformBrandingConfig.get_solo().checksum[:10])
    cfg = PlatformBrandingConfig.get_solo()
    assert cfg.logo.name.startswith('branding/') and cfg.logo.name.endswith('.png')
    assert (cfg.width, cfg.height) == (400, 120)
    assert AuditLog.objects.filter(action='PLATFORM_LOGO_UPLOAD').exists()
    assert branding.logo_path() and passmark_logo_path() == branding.logo_path()


def test_large_logo_is_scaled_down(client, superadmin):
    client.force_login(superadmin)
    assert _upload(client, _logo(size=(3000, 1500))).status_code == 200
    cfg = PlatformBrandingConfig.get_solo()
    assert max(cfg.width, cfg.height) == branding.MAX_SIDE


@pytest.mark.parametrize('f', [
    SimpleUploadedFile('logo.svg', b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', content_type='image/svg+xml'),
    SimpleUploadedFile('logo.png', b'not really a png', content_type='image/png'),
])
def test_rejects_svg_and_fake_images(client, superadmin, f):
    client.force_login(superadmin)
    res = _upload(client, f)
    assert res.status_code == 400 and res.json()['error_type'] == 'validation_error'
    assert not PlatformBrandingConfig.get_solo().logo


def test_rejects_tiny_logo(client, superadmin):
    client.force_login(superadmin)
    assert _upload(client, _logo(size=(40, 40))).status_code == 400


def test_students_cannot_change_logo(client, student):
    client.force_login(student)
    assert _upload(client, _logo()).status_code == 403
    assert client.post('/admin-tools/hero-images/logo/remove/', **AJAX).status_code == 403


def test_logo_shown_across_app_and_removed(client, superadmin):
    client.force_login(superadmin)
    _upload(client, _logo())
    url = branding.logo_url()
    for path in ('/dashboard/', '/admin-tools/hero-images/'):
        html = client.get(path).content.decode()
        assert url in html and 'rel="icon"' in html
    client.logout()
    assert url in client.get('/login/').content.decode()
    assert url in client.get('/').content.decode()

    client.force_login(superadmin)
    res = client.post('/admin-tools/hero-images/logo/remove/', **AJAX)
    assert res.status_code == 200 and res.json()['logo']['has_logo'] is False
    assert branding.logo_url() == '' and passmark_logo_path() == builtin_logo_path()
    assert url not in client.get('/dashboard/').content.decode()


def test_print_brand_uses_uploaded_logo(rf, superadmin, client):
    from django.template import Context, Template
    client.force_login(superadmin)
    _upload(client, _logo())
    req = rf.get('/')
    req.user = superadmin
    html = Template('{% load al_print %}{% print_brand institution=False %}').render(Context({'request': req}))
    assert branding.logo_url().split('?')[0] in html


def test_receipt_pdf_embeds_uploaded_logo(client, superadmin, student):
    from apps.billing import services
    from tests.exambank_helpers import exam_pack_plan, pending_order

    order = pending_order(student, exam_pack_plan())
    services.fulfill_paid_order(order, transaction_id='TX-1')
    order.refresh_from_db()
    plain = services.generate_receipt_pdf(order)
    assert plain.startswith(b'%PDF') and b'/Width 640' not in plain

    client.force_login(superadmin)
    _upload(client, _logo(size=(640, 200)))
    branded = services.generate_receipt_pdf(order)
    assert branded.startswith(b'%PDF')
    # The uploaded 640×200 logo is embedded as an image XObject, scaled to its
    # printed size (apps.core.pdf_branding.LOGO_DPI) with its shape kept.
    import re
    images = re.findall(rb'<<[^>]*?/Subtype /Image[^>]*>>', branded)
    sizes = [(int(re.search(rb'/Width (\d+)', d)[1]), int(re.search(rb'/Height (\d+)', d)[1])) for d in images]
    assert any(abs(w / h - 3.2) < 0.05 and w < 640 for w, h in sizes), sizes
