"""The sidebar's organisation label reads organization_name from /users/me/."""
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.accounts.models import Organization


@pytest.mark.django_db
def test_me_returns_organization_name():
    org = Organization.objects.create(name='Njala Test', slug='njala-test')
    user = get_user_model().objects.create_user(
        email='orgme@example.com', password='pw-12345678',
        first_name='O', last_name='M', status='active', organization=org,
    )
    client = APIClient()
    client.force_authenticate(user)
    assert client.get('/api/v1/users/me/').json()['organization_name'] == 'Njala Test'


@pytest.mark.django_db
def test_me_organization_name_null_without_org():
    user = get_user_model().objects.create_user(
        email='noorg@example.com', password='pw-12345678',
        first_name='N', last_name='O', status='active',
    )
    client = APIClient()
    client.force_authenticate(user)
    assert client.get('/api/v1/users/me/').json()['organization_name'] is None
