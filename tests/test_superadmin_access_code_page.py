import pytest
from django.test import Client
from apps.accounts.models import User


@pytest.fixture
def superuser(db):
    user, _ = User.objects.get_or_create(
        email='superadmin6@passmark.online',
        defaults={
            'username': 'superadmin_test6',
            'role': 'superadmin',
            'is_superuser': True,
            'is_staff': True,
            'is_active': True,
        }
    )
    return user


@pytest.fixture
def student_user(db):
    user, _ = User.objects.get_or_create(
        email='student6@passmark.online',
        defaults={
            'username': 'student_test6',
            'role': 'student',
            'is_active': True,
        }
    )
    return user


@pytest.fixture
def teacher_user(db):
    user, _ = User.objects.get_or_create(
        email='teacher6@passmark.online',
        defaults={
            'username': 'teacher_test6',
            'role': 'teacher',
            'is_active': True,
        }
    )
    return user


@pytest.mark.django_db
def test_superadmin_access_code_page_authorization(superuser, student_user, teacher_user):
    c = Client()
    # Anonymous redirects to login or 403
    r = c.get('/admin-tools/exam-access-codes/')
    assert r.status_code in (302, 403)

    # Student forbidden
    c.force_login(student_user)
    r = c.get('/admin-tools/exam-access-codes/')
    assert r.status_code == 403

    # Teacher forbidden
    c.force_login(teacher_user)
    r = c.get('/admin-tools/exam-access-codes/')
    assert r.status_code == 403

    # Superadmin success
    c.force_login(superuser)
    r = c.get('/admin-tools/exam-access-codes/')
    assert r.status_code == 200
    content = r.content.decode()
    assert 'Free Examination Access Code' in content or 'Access Code Management' in content
    assert 'accessCodeManager' in content
