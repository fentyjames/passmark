import pytest
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.exambank.models import ExamAccessCode


@pytest.fixture
def superuser(db):
    user, _ = User.objects.get_or_create(
        email='superadmin4@passmark.online',
        defaults={
            'username': 'superadmin_test4',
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
        email='student4@passmark.online',
        defaults={
            'username': 'student_test4',
            'role': 'student',
            'is_active': True,
        }
    )
    return user


@pytest.fixture
def teacher_user(db):
    user, _ = User.objects.get_or_create(
        email='teacher4@passmark.online',
        defaults={
            'username': 'teacher_test4',
            'role': 'teacher',
            'is_active': True,
        }
    )
    return user


@pytest.mark.django_db
def test_superadmin_code_apis_security_and_actions(superuser, student_user, teacher_user):
    c = APIClient()

    # 1. Non-superadmin forbidden
    c.force_authenticate(student_user)
    r = c.get('/api/v1/exam-bank/codes/analytics/')
    assert r.status_code == 403

    c.force_authenticate(teacher_user)
    r = c.post('/api/v1/exam-bank/codes/bulk-create/', {'count': 5})
    assert r.status_code == 403

    # 2. Superadmin access to analytics
    c.force_authenticate(superuser)
    r = c.get('/api/v1/exam-bank/codes/analytics/')
    assert r.status_code == 200
    assert 'total_codes' in r.data
    assert 'active_codes' in r.data
    assert 'total_redemptions' in r.data

    # 3. Bulk create
    r = c.post('/api/v1/exam-bank/codes/bulk-create/', {
        'count': 3,
        'code_category': 'exam',
        'code_type': 'unlimited_shared',
        'exam_types': ['WASSCE']
    }, format='json')
    assert r.status_code == 201
    assert len(r.data['codes']) == 3

    # 4. Bulk action (e.g. deactivate multiple)
    code_ids = [item['id'] for item in r.data['codes']]
    r_act = c.post('/api/v1/exam-bank/codes/bulk-action/', {
        'action': 'deactivate',
        'code_ids': code_ids,
        'reason': 'Bulk pause test'
    }, format='json')
    assert r_act.status_code == 200
    assert r_act.data['updated_count'] == 3
