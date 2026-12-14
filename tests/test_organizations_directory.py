"""
Test suite for Registered Institutions / Organizations directory page.
"""
import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import Organization, User

pytestmark = pytest.mark.django_db


@pytest.fixture
def org_data():
    org1 = Organization.objects.create(
        name="Fourah Bay College",
        slug="fourah-bay-college-test",
        city="Freetown",
        country="Sierra Leone",
        is_active=True,
    )
    org2 = Organization.objects.create(
        name="Njala University",
        slug="njala-university-test",
        city="Moyamba",
        country="Sierra Leone",
        is_active=True,
    )
    return org1, org2


def test_organizations_public_page_view(client, org_data):
    """Verify that any user (even anonymous/guest) can view the registered institutions directory."""
    url = reverse("organizations-list")
    resp = client.get(url)
    assert resp.status_code == status.HTTP_200_OK
    content = resp.content.decode("utf-8")
    assert "Registered Institutions" in content or "Partner Institutions" in content
    assert "Fourah Bay College" in content
    assert "Njala University" in content


def test_organizations_directory_filter(client, org_data):
    """Test filtering institutions by search query."""
    url = reverse("organizations-list") + "?q=Njala"
    resp = client.get(url)
    assert resp.status_code == status.HTTP_200_OK
    content = resp.content.decode("utf-8")
    assert "Njala University" in content
