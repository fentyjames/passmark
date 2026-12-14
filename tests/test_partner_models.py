import os
import uuid
from django.test import TestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from apps.core.models import PartnerOrganization, partner_logo_upload_path

User = get_user_model()


class PartnerOrganizationModelTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='superadmin@passmark.online',
            username='superadmin',
            role='superadmin',
            is_superuser=True
        )

    def test_upload_path_generates_expected_format(self):
        instance = PartnerOrganization(name="Test Partner")
        filename = "logo.png"
        path = partner_logo_upload_path(instance, filename)
        self.assertTrue(path.startswith("partners/"))
        self.assertTrue(path.endswith(".png"))

    def test_create_partner_organization(self):
        small_gif = (
            b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\x05\x04\x04'
            b'\x00\x00\x00\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x44'
            b'\x01\x00\x3b'
        )
        logo = SimpleUploadedFile("test_logo.gif", small_gif, content_type="image/gif")
        partner = PartnerOrganization.objects.create(
            name="UNICEF Sierra Leone",
            logo=logo,
            website_url="https://www.unicef.org/sierraleone",
            description="Supporting digital education in rural districts.",
            display_order=1,
            is_active=True,
            show_on_homepage=True,
            created_by=self.user
        )

        self.assertIsInstance(partner.id, uuid.UUID)
        self.assertEqual(partner.name, "UNICEF Sierra Leone")
        self.assertTrue(partner.logo_url.startswith("/media/") or "test_logo" in partner.logo_url)
        self.assertFalse(partner.is_deleted)
        self.assertEqual(str(partner), "UNICEF Sierra Leone")

    def test_active_and_homepage_querysets(self):
        p1 = PartnerOrganization.objects.create(
            name="Partner 1", display_order=2, is_active=True, show_on_homepage=True
        )
        p2 = PartnerOrganization.objects.create(
            name="Partner 2", display_order=1, is_active=True, show_on_homepage=False
        )
        p3 = PartnerOrganization.objects.create(
            name="Partner 3", display_order=3, is_active=False, show_on_homepage=True
        )
        p4 = PartnerOrganization.objects.create(
            name="Partner 4", display_order=0, is_active=True, show_on_homepage=True, is_deleted=True
        )

        active = list(PartnerOrganization.objects.active())
        self.assertEqual([p.name for p in active], ["Partner 2", "Partner 1"])

        homepage = list(PartnerOrganization.objects.homepage())
        self.assertEqual([p.name for p in homepage], ["Partner 1"])
