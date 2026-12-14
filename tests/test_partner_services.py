import io
from PIL import Image
from django.test import TestCase
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.core.models import PartnerOrganization
from apps.core.partner_services import (
    validate_partner_logo,
    clean_partner_url,
    get_homepage_partners,
    get_all_active_partners,
    invalidate_partner_caches,
    CACHE_KEY_HOMEPAGE_PARTNERS,
    CACHE_KEY_ALL_ACTIVE_PARTNERS,
)


class PartnerServicesTest(TestCase):
    def setUp(self):
        cache.clear()

    def _create_image_file(self, fmt='PNG', size=(100, 100), filename='test.png'):
        img = Image.new('RGB', size, color=(73, 109, 137))
        byte_io = io.BytesIO()
        img.save(byte_io, format=fmt)
        byte_io.seek(0)
        content_type = f'image/{fmt.lower()}'
        return SimpleUploadedFile(filename, byte_io.read(), content_type=content_type)

    def test_validate_partner_logo_valid_png(self):
        img_file = self._create_image_file(fmt='PNG', size=(200, 150), filename='partner_logo.png')
        file_size, width, height, checksum = validate_partner_logo(img_file)
        self.assertGreater(file_size, 0)
        self.assertEqual(width, 200)
        self.assertEqual(height, 150)
        self.assertEqual(len(checksum), 64)

    def test_validate_partner_logo_rejects_svg(self):
        svg_content = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        svg_file = SimpleUploadedFile('logo.svg', svg_content, content_type='image/svg+xml')
        with self.assertRaises(ValidationError) as ctx:
            validate_partner_logo(svg_file)
        self.assertIn('SVG', str(ctx.exception))

    def test_validate_partner_logo_rejects_corrupted_image(self):
        fake_png = SimpleUploadedFile('logo.png', b'not an image at all', content_type='image/png')
        with self.assertRaises(ValidationError):
            validate_partner_logo(fake_png)

    def test_validate_partner_logo_rejects_oversized_file(self):
        large_content = b'0' * (5 * 1024 * 1024 + 1)
        large_file = SimpleUploadedFile('big.png', large_content, content_type='image/png')
        with self.assertRaises(ValidationError) as ctx:
            validate_partner_logo(large_file)
        self.assertIn('5 MB', str(ctx.exception))

    def test_clean_partner_url(self):
        self.assertEqual(clean_partner_url('https://partner.org/about'), 'https://partner.org/about')
        self.assertEqual(clean_partner_url('  http://example.com/  '), 'http://example.com/')
        self.assertEqual(clean_partner_url(''), '')
        self.assertEqual(clean_partner_url(None), '')

        with self.assertRaises(ValidationError):
            clean_partner_url('javascript:alert(document.cookie)')

        with self.assertRaises(ValidationError):
            clean_partner_url('data:text/html;base64,PHNjcmlwdD4=')

        with self.assertRaises(ValidationError):
            clean_partner_url('ftp://ftp.partner.org')

    def test_caching_and_invalidation(self):
        p1 = PartnerOrganization.objects.create(name='P1', is_active=True, show_on_homepage=True)
        p2 = PartnerOrganization.objects.create(name='P2', is_active=True, show_on_homepage=False)

        hp = get_homepage_partners()
        self.assertEqual(len(hp), 1)
        self.assertEqual(hp[0].id, p1.id)
        self.assertIsNotNone(cache.get(CACHE_KEY_HOMEPAGE_PARTNERS))

        all_active = get_all_active_partners()
        self.assertEqual(len(all_active), 2)
        self.assertIsNotNone(cache.get(CACHE_KEY_ALL_ACTIVE_PARTNERS))

        invalidate_partner_caches()
        self.assertIsNone(cache.get(CACHE_KEY_HOMEPAGE_PARTNERS))
        self.assertIsNone(cache.get(CACHE_KEY_ALL_ACTIVE_PARTNERS))
