from django.contrib.auth import get_user_model
from django.test import TestCase
from apps.core.models import (
    AboutUsConfig,
    StaffMember,
    about_banner_upload_path,
    staff_photo_upload_path,
)

User = get_user_model()


class StaffModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='staffadmin',
            email='staffadmin@example.com',
            password='password123',
        )

    def test_staff_member_creation_and_defaults(self):
        staff = StaffMember.objects.create(
            name="Dr. Jane Doe",
            role="Director of Learning",
            bio="Educator with 15 years experience.",
            created_by=self.user,
        )
        self.assertEqual(staff.name, "Dr. Jane Doe")
        self.assertEqual(staff.role, "Director of Learning")
        self.assertTrue(staff.is_active)
        self.assertTrue(staff.show_on_homepage)
        self.assertFalse(staff.is_deleted)
        self.assertEqual(staff.display_order, 0)
        self.assertEqual(staff.photo_url, "")
        self.assertEqual(str(staff), "Dr. Jane Doe")

    def test_staff_member_soft_delete(self):
        staff = StaffMember.objects.create(
            name="John Smith",
            role="Technologist",
        )
        staff.soft_delete()
        self.assertTrue(staff.is_deleted)
        self.assertNotIn(staff, StaffMember.objects.active())

    def test_staff_member_querysets_and_ordering(self):
        featured = StaffMember.objects.create(
            name="Featured Lead",
            role="Principal",
            display_order=2,
            is_active=True,
            show_on_homepage=True,
        )
        directory_only = StaffMember.objects.create(
            name="Directory Only",
            role="Tutor",
            display_order=1,
            is_active=True,
            show_on_homepage=False,
        )
        inactive = StaffMember.objects.create(
            name="Inactive Staff",
            role="Advisor",
            is_active=False,
            show_on_homepage=True,
        )
        deleted = StaffMember.objects.create(
            name="Deleted Staff",
            role="Former",
            is_active=True,
            show_on_homepage=True,
            is_deleted=True,
        )

        active_qs = list(StaffMember.objects.active())
        self.assertEqual(active_qs, [directory_only, featured])
        self.assertNotIn(inactive, active_qs)
        self.assertNotIn(deleted, active_qs)

        homepage_qs = list(StaffMember.objects.homepage())
        self.assertEqual(homepage_qs, [featured])

    def test_about_us_config_get_solo(self):
        config1 = AboutUsConfig.get_solo()
        self.assertIsNotNone(config1.pk)
        self.assertEqual(config1.title, "About PassMark Online")
        self.assertEqual(config1.banner_url, "")

        config2 = AboutUsConfig.get_solo()
        self.assertEqual(config1.pk, config2.pk)

        config3 = AboutUsConfig(title="Custom Title")
        config3.save()
        self.assertEqual(config3.pk, 1)
        self.assertEqual(AboutUsConfig.objects.count(), 1)

    def test_upload_path_helpers_sanitize_extensions(self):
        staff_path = staff_photo_upload_path(None, "profile.PNG")
        self.assertTrue(staff_path.startswith("staff/"))
        self.assertTrue(staff_path.endswith(".png"))

        fallback_staff_path = staff_photo_upload_path(None, "malicious.svg")
        self.assertTrue(fallback_staff_path.startswith("staff/"))
        self.assertTrue(fallback_staff_path.endswith(".jpg"))

        banner_path = about_banner_upload_path(None, "hero.webp")
        self.assertTrue(banner_path.startswith("about/"))
        self.assertTrue(banner_path.endswith(".webp"))
