import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts import user_admin as ua_svc
from apps.accounts.models import Organization
from apps.exambank.models import ExamPaper, ExamQuestion
from apps.exambank import permissions as ex_perms

User = get_user_model()


@pytest.fixture
def org_alpha(db):
    return Organization.objects.create(name='Alpha Academy', slug='alpha-academy')


@pytest.fixture
def org_beta(db):
    return Organization.objects.create(name='Beta College', slug='beta-college')


@pytest.fixture
def superadmin_user(db):
    return User.objects.create_user(
        email='super@passmark.test', password='pw', role=User.ROLE_SUPERADMIN,
        first_name='Super', last_name='Admin', is_superuser=True, is_staff=True
    )


@pytest.fixture
def reviewer_user(db):
    return User.objects.create_user(
        email='reviewer@passmark.test', password='pw', role='exam_reviewer',
        first_name='Exam', last_name='Reviewer'
    )


@pytest.fixture
def normal_student(db, org_alpha):
    return User.objects.create_user(
        email='student@passmark.test', password='pw', role=User.ROLE_STUDENT,
        organization=org_alpha, first_name='Sara', last_name='Student'
    )


@pytest.fixture
def questions_setup(db, org_alpha, org_beta):
    # National paper and question (no organization)
    nat_paper = ExamPaper.objects.create(
        exam_type='WASSCE', subject='mathematics', year=2024,
        organization=None, title='National 2024', rights_confirmed=True
    )
    nat_q = ExamQuestion.objects.create(
        paper=nat_paper, organization=None, exam_type='WASSCE',
        subject='mathematics', question_type='mcq', stem='National Q1?',
        options=[{'key': 'A', 'text': '1', 'is_correct': True}, {'key': 'B', 'text': '2', 'is_correct': False}],
        correct_answer='A', status='draft', year=2024
    )

    # Org Alpha question
    alpha_paper = ExamPaper.objects.create(
        exam_type='WASSCE', subject='mathematics', year=2024,
        organization=org_alpha, title='Alpha 2024'
    )
    alpha_q = ExamQuestion.objects.create(
        paper=alpha_paper, organization=org_alpha, exam_type='WASSCE',
        subject='mathematics', question_type='mcq', stem='Alpha Q1?',
        options=[{'key': 'A', 'text': '1', 'is_correct': False}, {'key': 'B', 'text': '2', 'is_correct': True}],
        correct_answer='B', status='draft', year=2024
    )

    # Org Beta question
    beta_paper = ExamPaper.objects.create(
        exam_type='WASSCE', subject='mathematics', year=2024,
        organization=org_beta, title='Beta 2024'
    )
    beta_q = ExamQuestion.objects.create(
        paper=beta_paper, organization=org_beta, exam_type='WASSCE',
        subject='mathematics', question_type='mcq', stem='Beta Q1?',
        options=[{'key': 'A', 'text': '1', 'is_correct': True}, {'key': 'B', 'text': '2', 'is_correct': False}],
        correct_answer='A', status='draft', year=2024
    )
    return {'nat': nat_q, 'alpha': alpha_q, 'beta': beta_q}


@pytest.mark.django_db
def test_exam_reviewer_can_access_exam_bank_management_page(reviewer_user):
    c = Client()
    c.force_login(reviewer_user)
    resp = c.get('/admin-tools/exam-bank/')
    assert resp.status_code == 200


@pytest.mark.django_db
def test_exam_reviewer_permissions_helpers(reviewer_user, questions_setup):
    assert ex_perms.can_manage(reviewer_user) is True
    assert ex_perms.can_publish(reviewer_user) is True
    assert ex_perms.can_manage_national(reviewer_user) is True

    # Exam reviewer can edit all rows (national, Alpha, Beta)
    for q in questions_setup.values():
        assert ex_perms.can_edit_row(reviewer_user, q) is True


@pytest.mark.django_db
def test_exam_reviewer_sees_all_platform_questions(reviewer_user, questions_setup):
    client = APIClient()
    client.force_authenticate(reviewer_user)

    resp = client.get('/api/v1/exam-bank/questions/')
    assert resp.status_code == 200
    ids = {item['id'] for item in resp.json()['results']}
    assert str(questions_setup['nat'].id) in ids
    assert str(questions_setup['alpha'].id) in ids
    assert str(questions_setup['beta'].id) in ids


@pytest.mark.django_db
def test_exam_reviewer_meta_capabilities(reviewer_user):
    client = APIClient()
    client.force_authenticate(reviewer_user)

    resp = client.get('/api/v1/exam-bank/meta/')
    assert resp.status_code == 200
    caps = resp.json()['capabilities']
    assert caps['publish'] is True
    assert caps['national'] is True


@pytest.mark.django_db
def test_exam_reviewer_can_publish_questions(reviewer_user, questions_setup):
    client = APIClient()
    client.force_authenticate(reviewer_user)

    nat_q = questions_setup['nat']
    resp = client.post(f'/api/v1/exam-bank/questions/{nat_q.id}/publish/')
    assert resp.status_code == 200
    nat_q.refresh_from_db()
    assert nat_q.status == 'published'


@pytest.mark.django_db
def test_exam_reviewer_cannot_access_unauthorized_admin_tools(reviewer_user):
    from apps.accounts.permissions import can_manage_platform_config
    assert can_manage_platform_config(reviewer_user) is False

    client = APIClient()
    client.force_authenticate(reviewer_user)

    # User admin API endpoints
    resp = client.get('/api/v1/user-admin/users/')
    assert resp.status_code == 403

    # System config API endpoints
    resp = client.get('/api/v1/system-config/')
    assert resp.status_code == 403


@pytest.mark.django_db
def test_superadmin_can_assign_exam_reviewer_role_to_single_user(superadmin_user, normal_student):
    assert 'exam_reviewer' in ua_svc.ASSIGNABLE_ROLES

    target = ua_svc.change_role_or_org(
        actor=superadmin_user,
        target=normal_student,
        reason='Promote to platform exam reviewer',
        role='exam_reviewer'
    )
    assert target.role == 'exam_reviewer'
    normal_student.refresh_from_db()
    assert normal_student.role == 'exam_reviewer'


@pytest.mark.django_db
def test_superadmin_can_bulk_assign_exam_reviewer_role(superadmin_user, org_alpha, org_beta):
    u1 = User.objects.create_user(email='u1@passmark.test', password='pw', role=User.ROLE_STUDENT)
    u2 = User.objects.create_user(email='u2@passmark.test', password='pw', role=User.ROLE_TEACHER)

    client = APIClient()
    client.force_authenticate(superadmin_user)

    resp = client.post('/api/v1/user-admin/bulk/', {
        'action': 'set_role',
        'role': 'exam_reviewer',
        'ids': [str(u1.pk), str(u2.pk)],
        'reason': 'Bulk promotion to Exam Reviewer',
        'confirm': True
    }, format='json')

    assert resp.status_code == 200, resp.content
    assert resp.json()['succeeded'] == 2

    u1.refresh_from_db()
    u2.refresh_from_db()
    assert u1.role == 'exam_reviewer'
    assert u2.role == 'exam_reviewer'
