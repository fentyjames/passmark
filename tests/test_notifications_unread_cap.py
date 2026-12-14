"""/notifications/unread/ keeps the full count but caps the rows it returns."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.notifications.models import Notification


@pytest.fixture
def client_and_user(db):
    user = User.objects.create_user(email='bell@x.test', password='x', status='active')
    Notification.objects.bulk_create([
        Notification(recipient=user, title=f'n{i}', message='m') for i in range(120)
    ])
    c = APIClient()
    c.force_authenticate(user)
    return c, user


def test_default_cap_keeps_count(client_and_user):
    c, _ = client_and_user
    data = c.get('/api/v1/notifications/unread/').json()
    assert data['count'] == 120
    assert len(data['notifications']) == 50


def test_limit_param_is_clamped(client_and_user):
    c, _ = client_and_user
    assert len(c.get('/api/v1/notifications/unread/?limit=5').json()['notifications']) == 5
    assert len(c.get('/api/v1/notifications/unread/?limit=999').json()['notifications']) == 100
    assert len(c.get('/api/v1/notifications/unread/?limit=x').json()['notifications']) == 50


def test_read_ones_are_not_counted(client_and_user):
    c, user = client_and_user
    Notification.objects.filter(recipient=user).update(is_read=True)
    data = c.get('/api/v1/notifications/unread/').json()
    assert data == {'count': 0, 'notifications': []}
