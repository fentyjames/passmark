from decimal import Decimal
import pytest
from django.test import Client
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.billing.models import ExamPlan
from apps.exambank.models import ExamAccessCode, ExamAccessGrant
from apps.exambank.services import access_codes


@pytest.fixture
def superuser(db):
    user, _ = User.objects.get_or_create(
        email='superadmin_e2e@passmark.online',
        defaults={
            'username': 'superadmin_e2e',
            'role': 'superadmin',
            'is_superuser': True,
            'is_staff': True,
            'is_active': True,
        }
    )
    return user


@pytest.fixture
def student(db):
    user, _ = User.objects.get_or_create(
        email='student_e2e@passmark.online',
        defaults={
            'username': 'student_e2e',
            'role': 'student',
            'is_active': True,
        }
    )
    return user


@pytest.fixture
def another_student(db):
    user, _ = User.objects.get_or_create(
        email='student2_e2e@passmark.online',
        defaults={
            'username': 'student2_e2e',
            'role': 'student',
            'is_active': True,
        }
    )
    return user


@pytest.fixture
def third_student(db):
    user, _ = User.objects.get_or_create(
        email='student3_e2e@passmark.online',
        defaults={
            'username': 'student3_e2e',
            'role': 'student',
            'is_active': True,
        }
    )
    return user


@pytest.mark.django_db
def test_e2e_superadmin_unlimited_exam_code_lifecycle(superuser, student, another_student, third_student):
    """E2E flow: Superadmin creates unlimited shared exam code, multiple students redeem,
    deactivation blocks access, reactivation restores it."""
    api = APIClient()
    api.force_authenticate(user=superuser)

    # 1. Superadmin creates unlimited shared exam code via API
    create_resp = api.post('/api/v1/exam-bank/codes/', {
        'code_category': 'exam',
        'code_type': 'unlimited_shared',
        'exam_types': ['npse', 'bece'],
        'note': 'Free exam practice campaign for all candidates',
    }, format='json')
    assert create_resp.status_code == 201
    code_id = create_resp.data['id']
    plain_code = create_resp.data['code']
    assert plain_code is not None

    # 2. Student 1 redeems for NPSE exam
    student_api = APIClient()
    student_api.force_authenticate(user=student)
    redeem_resp = student_api.post('/api/v1/exam-bank/access/redeem/', {
        'code': plain_code,
    }, format='json')
    assert redeem_resp.status_code == 201
    assert 'grant' in redeem_resp.data

    # 3. Student 2 also redeems the same unlimited code
    student2_api = APIClient()
    student2_api.force_authenticate(user=another_student)
    redeem2_resp = student2_api.post('/api/v1/exam-bank/access/redeem/', {
        'code': plain_code,
    }, format='json')
    assert redeem2_resp.status_code == 201
    assert 'grant' in redeem2_resp.data

    # Check redemption count on code
    code_obj = ExamAccessCode.objects.get(pk=code_id)
    assert code_obj.redemptions == 2
    assert ExamAccessGrant.objects.filter(code=code_obj).count() == 2

    # 4. Superadmin deactivates the code
    deact_resp = api.post(f'/api/v1/exam-bank/codes/{code_id}/deactivate/', {
        'reason': 'Campaign ended early',
    }, format='json')
    assert deact_resp.status_code == 200
    assert deact_resp.data['status'] == 'deactivated'

    # 5. Subsequent redemption fails immediately (third student trying to redeem deactivated code)
    student3_api = APIClient()
    student3_api.force_authenticate(user=third_student)
    redeem3_resp = student3_api.post('/api/v1/exam-bank/access/redeem/', {
        'code': plain_code,
    }, format='json')
    assert redeem3_resp.status_code in (400, 409)

    # 6. Superadmin reactivates the code
    react_resp = api.post(f'/api/v1/exam-bank/codes/{code_id}/reactivate/', {}, format='json')
    assert react_resp.status_code == 200
    assert react_resp.data['status'] == 'active'

    # 7. Redemption succeeds again for third student
    redeem4_resp = student3_api.post('/api/v1/exam-bank/access/redeem/', {
        'code': plain_code,
    }, format='json')
    assert redeem4_resp.status_code == 201
    assert ExamAccessGrant.objects.filter(code=code_obj).count() == 3


@pytest.mark.django_db
def test_e2e_subscription_plan_code_lifecycle(superuser, student):
    """E2E flow: Superadmin creates subscription code linked to ExamPlan,
    student redeems code and receives unlimited time-based ExamAccessGrant."""
    plan = ExamPlan.objects.create(
        code='wa-monthly-pass',
        name='West Africa Monthly Unlimited Pass',
        plan_kind=ExamPlan.KIND_SUBSCRIPTION,
        billing_interval=ExamPlan.INTERVAL_MONTHLY,
        valid_days=30,
        attempts_count=None,
        price=Decimal('10.00'),
        currency='USD',
        country_focus='WA',
        exam_types=['WASSCE', 'JAMB'],
    )

    api = APIClient()
    api.force_authenticate(user=superuser)

    resp = api.post('/api/v1/exam-bank/codes/', {
        'code_category': 'subscription',
        'code_type': 'limited',
        'max_redemptions': 1,
        'plan_id': str(plan.id),
        'note': 'Sponsored 30-day subscription pass',
    }, format='json')
    assert resp.status_code == 201, resp.data
    plain_code = resp.data['code']

    student_api = APIClient()
    student_api.force_authenticate(user=student)
    redeem_resp = student_api.post('/api/v1/exam-bank/access/redeem/', {
        'code': plain_code,
    }, format='json')
    assert redeem_resp.status_code == 201, redeem_resp.data
    grant = ExamAccessGrant.objects.get(user=student)
    assert grant.attempts_allowed is None
    assert grant.exam_types == ['WASSCE', 'JAMB']


@pytest.mark.django_db
def test_e2e_security_non_superadmin_forbidden(student):
    """Ensures regular students and teachers cannot access management endpoints or plain codes."""
    api = APIClient()
    api.force_authenticate(user=student)

    # List codes forbidden
    assert api.get('/api/v1/exam-bank/codes/').status_code == 403

    # Analytics forbidden
    assert api.get('/api/v1/exam-bank/codes/analytics/').status_code == 403

    # Export forbidden
    assert api.get('/api/v1/exam-bank/codes/export/').status_code == 403

    # Admin UI forbidden
    c = Client()
    c.force_login(student)
    assert c.get('/admin-tools/exam-access-codes/').status_code == 403


@pytest.mark.django_db
def test_session_user_can_redeem_access_code_without_csrf_failure(superuser):
    """Verifies that a user logged in via Django session (e.g. admin login) can redeem an
    access code without being blocked by CSRF token missing."""
    code_row, plain_code = access_codes.create(
        superuser,
        code_category='exam',
        code_type='unlimited_shared',
        exam_types=['wassce'],
        label='Test session CSRF exempt',
    )

    c = Client(enforce_csrf_checks=True)
    c.force_login(superuser)
    # Post without X-CSRFToken header
    resp = c.post(
        '/api/v1/exam-bank/access/redeem/',
        data='{"code": "%s"}' % plain_code,
        content_type='application/json'
    )
    assert resp.status_code == 201
    assert 'grant' in resp.json()
