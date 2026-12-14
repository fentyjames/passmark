import io
from PIL import Image
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from apps.core.models import AboutUsConfig, StaffMember
from apps.core.staff_services import (
    CACHE_KEY_ABOUT_CONFIG,
    CACHE_KEY_ALL_ACTIVE_STAFF,
    CACHE_KEY_HOMEPAGE_STAFF,
    MAX_PHOTO_EDGE,
    clean_staff_photo,
    clean_staff_url,
    get_about_config,
    get_all_active_staff,
    get_homepage_staff,
    invalidate_staff_caches,
    validate_staff_photo,
)


class StaffServicesTestCase(TestCase):
    def setUp(self):
        invalidate_staff_caches()

    def tearDown(self):
        invalidate_staff_caches()
    def _create_image_file(self, width=200, height=200, format='PNG'):
        stream = io.BytesIO()
        img = Image.new('RGB', (width, height), color=(50, 100, 150))
        img.save(stream, format=format)
        stream.seek(0)
        return SimpleUploadedFile(f"test.{format.lower()}", stream.read(), content_type=f"image/{format.lower()}")

    def test_valid_photo(self):
        f = self._create_image_file(250, 250, 'PNG')
        size, w, h, checksum = validate_staff_photo(f)
        self.assertGreater(size, 0)
        self.assertEqual(w, 250)
        self.assertEqual(h, 250)
        self.assertEqual(len(checksum), 64)

    def test_invalid_mime_type_fails(self):
        bad_file = SimpleUploadedFile("danger.exe", b"binary content", content_type="application/octet-stream")
        with self.assertRaises(ValidationError) as ctx:
            validate_staff_photo(bad_file)
        self.assertIn("Invalid image file format", str(ctx.exception))

    def test_dimensions_too_small_fails(self):
        tiny_file = self._create_image_file(40, 40, 'JPEG')
        with self.assertRaises(ValidationError) as ctx:
            validate_staff_photo(tiny_file)
        self.assertIn("minimum dimensions", str(ctx.exception).lower())

    def test_clean_staff_url_sanitizes_valid_url(self):
        self.assertEqual(clean_staff_url("https://linkedin.com/in/example"), "https://linkedin.com/in/example")
        self.assertEqual(clean_staff_url(""), "")

    def test_clean_staff_url_rejects_dangerous_protocols(self):
        with self.assertRaises(ValidationError):
            clean_staff_url("javascript:alert(1)")

    def test_svg_rejected(self):
        svg_file = SimpleUploadedFile(
            "avatar.svg",
            b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
            content_type="image/svg+xml",
        )
        with self.assertRaises(ValidationError):
            validate_staff_photo(svg_file)

    def test_oversized_photo_rejected(self):
        large_file = SimpleUploadedFile(
            "huge.png",
            b"x" * (5 * 1024 * 1024 + 1),
            content_type="image/png",
        )
        with self.assertRaises(ValidationError) as ctx:
            validate_staff_photo(large_file)
        self.assertIn("5 MB", str(ctx.exception))

    def test_valid_jpeg_and_webp_formats(self):
        for fmt in ('JPEG', 'WEBP'):
            f = self._create_image_file(200, 200, fmt)
            size, w, h, checksum = validate_staff_photo(f)
            self.assertGreater(size, 0)
            self.assertEqual((w, h), (200, 200))
            self.assertEqual(len(checksum), 64)

    def test_clean_staff_url_edge_cases(self):
        self.assertEqual(clean_staff_url("  https://x.com/passmark  "), "https://x.com/passmark")
        self.assertEqual(clean_staff_url("   "), "")
        with self.assertRaises(ValidationError):
            clean_staff_url("data:text/html,<script>alert(1)</script>")

    def test_invalidate_staff_caches_clears_keys(self):
        cache.set(CACHE_KEY_HOMEPAGE_STAFF, ["a"])
        cache.set(CACHE_KEY_ALL_ACTIVE_STAFF, ["b"])
        cache.set(CACHE_KEY_ABOUT_CONFIG, "c")

        invalidate_staff_caches()

        self.assertIsNone(cache.get(CACHE_KEY_HOMEPAGE_STAFF))
        self.assertIsNone(cache.get(CACHE_KEY_ALL_ACTIVE_STAFF))
        self.assertIsNone(cache.get(CACHE_KEY_ABOUT_CONFIG))

    def test_get_all_active_staff_caches_until_invalidated(self):
        s1 = StaffMember.objects.create(name="Active Member", role="Tutor", is_active=True)
        StaffMember.objects.create(name="Inactive Member", role="Tutor", is_active=False)

        first = get_all_active_staff()
        self.assertEqual([s.pk for s in first], [s1.pk])
        self.assertIsNotNone(cache.get(CACHE_KEY_ALL_ACTIVE_STAFF))

        s2 = StaffMember.objects.create(name="Second Active", role="Advisor", is_active=True)
        with self.assertNumQueries(0):
            second = get_all_active_staff()
        self.assertEqual([s.pk for s in second], [s1.pk])

        invalidate_staff_caches()
        refreshed = get_all_active_staff()
        self.assertEqual({s.pk for s in refreshed}, {s1.pk, s2.pk})

    def test_get_homepage_staff_caches_until_invalidated(self):
        featured = StaffMember.objects.create(
            name="Featured Lead", role="Director", is_active=True, show_on_homepage=True
        )
        StaffMember.objects.create(
            name="Directory Only", role="Tutor", is_active=True, show_on_homepage=False
        )

        first = get_homepage_staff()
        self.assertEqual([s.pk for s in first], [featured.pk])
        self.assertIsNotNone(cache.get(CACHE_KEY_HOMEPAGE_STAFF))

        featured2 = StaffMember.objects.create(
            name="New Featured", role="Dean", is_active=True, show_on_homepage=True
        )
        with self.assertNumQueries(0):
            second = get_homepage_staff()
        self.assertEqual([s.pk for s in second], [featured.pk])

        invalidate_staff_caches()
        refreshed = get_homepage_staff()
        self.assertEqual({s.pk for s in refreshed}, {featured.pk, featured2.pk})

    def test_get_about_config_caches_until_invalidated(self):
        config = AboutUsConfig.get_solo()
        config.title = "Cached About Title"
        config.save()

        first = get_about_config()
        self.assertEqual(first.title, "Cached About Title")
        self.assertIsNotNone(cache.get(CACHE_KEY_ABOUT_CONFIG))

        AboutUsConfig.objects.filter(pk=config.pk).update(title="Updated In DB")
        with self.assertNumQueries(0):
            second = get_about_config()
        self.assertEqual(second.title, "Cached About Title")

        invalidate_staff_caches()
        refreshed = get_about_config()
        self.assertEqual(refreshed.title, "Updated In DB")


class CleanStaffPhotoTestCase(TestCase):
    """Published staff photos must not carry camera metadata (GPS) and must be re-encoded."""

    def _jpeg_with_exif(self, width=300, height=200, orientation=None):
        img = Image.new('RGB', (width, height), color=(10, 20, 30))
        exif = Image.Exif()
        exif[0x010F] = 'PhoneMaker'  # Make
        exif[0x8825] = {1: 'N', 2: (8.0, 29.0, 0.0), 3: 'W', 4: (13.0, 14.0, 0.0)}  # GPS
        if orientation:
            exif[0x0112] = orientation
        stream = io.BytesIO()
        img.save(stream, format='JPEG', exif=exif.tobytes())
        return SimpleUploadedFile('me.jpg', stream.getvalue(), content_type='image/jpeg')

    def test_strips_exif_and_gps(self):
        upload = self._jpeg_with_exif()
        self.assertIn(0x8825, Image.open(io.BytesIO(upload.read())).getexif())
        upload.seek(0)
        cleaned, size, w, h, checksum = clean_staff_photo(upload)
        data = cleaned.read()
        out = Image.open(io.BytesIO(data))
        self.assertEqual(out.format, 'JPEG')
        self.assertEqual(len(out.getexif()), 0)
        self.assertNotIn(b'PhoneMaker', data)
        self.assertEqual((size, w, h, len(checksum)), (len(data), 300, 200, 64))
        self.assertTrue(cleaned.name.endswith('.jpg'))

    def test_applies_orientation(self):
        cleaned, _, w, h, _ = clean_staff_photo(self._jpeg_with_exif(300, 200, orientation=6))
        self.assertEqual((w, h), (200, 300))

    def test_caps_longest_edge(self):
        stream = io.BytesIO()
        Image.new('RGBA', (MAX_PHOTO_EDGE * 2, 400)).save(stream, format='PNG')
        upload = SimpleUploadedFile('big.png', stream.getvalue(), content_type='image/png')
        cleaned, _, w, h, _ = clean_staff_photo(upload)
        self.assertEqual(w, MAX_PHOTO_EDGE)
        self.assertEqual(Image.open(cleaned).format, 'PNG')

    def test_still_rejects_invalid(self):
        bad = SimpleUploadedFile('x.jpg', b'not an image', content_type='image/jpeg')
        with self.assertRaises(ValidationError):
            clean_staff_photo(bad)
