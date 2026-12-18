"""Tests for exam report candidate details, restricted PDF actions,
and the admin/superadmin practice exam results list and filter."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.utils import timezone

from apps.exambank.models import ExamSession, ExamVisitor
from apps.exambank.services import sessions

User = get_user_model()


@pytest.mark.django_db
def test_free_exam_runner_markup_includes_candidate_info_and_pdf_lock():
    c = Client()
    r = c.get('/exams/free/')
    html = r.content.decode()
    assert r.status_code == 200
    assert 'data-testid="xh-candidate-info"' in html
    assert 'data-testid="xh-pdf-actions"' in html
    assert 'Test Taker / Candidate' in html
    assert 'Download PDF Report' in html
    assert 'Enrolled / Paid Only' in html
    assert 'PDF Download &amp; Print Locked' in html or 'PDF Download & Print Locked' in html


@pytest.mark.django_db
def test_session_state_exports_candidate_and_pdf_entitlement():
    # 1. Visitor free session
    v = ExamVisitor.objects.create(
        full_name='Mariama Kamara',
        contact_kind='phone',
        contact_hash='hash12345678',
        contact_masked='+232 ••• ••• 78',
        verified_at=timezone.now(),
    )
    s_free = ExamSession.objects.create(
        visitor=v,
        mode=ExamSession.MODE_EXAM,
        kind=ExamSession.KIND_SET,
        exam_type='WASSCE',
        subject='Mathematics',
        items=[],
        answers={},
        started_at=timezone.now(),
        status=ExamSession.STATUS_SUBMITTED,
        entitlement_source='free',
        percentage=72.5,
        grade='B3',
        total=20,
        answered=20,
        correct=15,
    )
    st_free = sessions.state(s_free)
    assert st_free['candidate_name'] == 'Mariama Kamara'
    assert st_free['candidate_contact'] == '+232 ••• ••• 78'
    assert st_free['candidate_kind'] == 'phone'
    assert st_free['is_free'] is True
    assert st_free['can_download_pdf'] is False
    assert st_free['result']['candidate_name'] == 'Mariama Kamara'
    assert st_free['result']['can_download_pdf'] is False

    # 2. Paid / Enrolled user session
    u = User.objects.create_user(
        email='student.alpha@passmark.online',
        password='pw-12345-secure',
        first_name='Alpha',
        last_name='Sesay',
        role='student',
        phone='+23276112233',
    )
    s_paid = ExamSession.objects.create(
        user=u,
        mode=ExamSession.MODE_EXAM,
        kind=ExamSession.KIND_SET,
        exam_type='WASSCE',
        subject='English Language',
        items=[],
        answers={},
        started_at=timezone.now(),
        status=ExamSession.STATUS_SUBMITTED,
        entitlement_source='purchase',
        percentage=85.0,
        grade='A1',
        total=20,
        answered=20,
        correct=17,
    )
    st_paid = sessions.state(s_paid)
    assert st_paid['candidate_name'] == 'Alpha Sesay'
    assert st_paid['candidate_contact'] == '+23276112233'
    assert st_paid['is_free'] is False
    assert st_paid['can_download_pdf'] is True
    assert st_paid['result']['can_download_pdf'] is True


@pytest.mark.django_db
def test_admin_exam_results_view_permissions_and_filters():
    admin = User.objects.create_user(
        email='admin@passmark.test',
        password='pw-admin-12345',
        role='admin',
        is_staff=True,
    )
    student = User.objects.create_user(
        email='student@passmark.test',
        password='pw-student-12345',
        role='student',
    )

    # 1. Anonymous access is redirected to login
    c = Client()
    r = c.get('/admin-tools/exam-results/')
    assert r.status_code == 302 and '/login/' in r['Location']

    # 2. Student access is forbidden (403)
    c.force_login(student)
    r = c.get('/admin-tools/exam-results/')
    assert r.status_code == 403

    # 3. Admin access succeeds
    c.force_login(admin)
    r = c.get('/admin-tools/exam-results/')
    assert r.status_code == 200
    html = r.content.decode()
    assert 'Practice exam results' in html
    assert 'Practice Exam Type' in html
    assert 'All Sittings (Free &amp; Paid)' in html or 'All Sittings (Free & Paid)' in html


@pytest.mark.django_db
def test_admin_exam_results_filtering_free_and_paid():
    admin = User.objects.create_user(
        email='super@passmark.test',
        password='pw-super-12345',
        role='superadmin',
        is_superuser=True,
        is_staff=True,
    )
    v = ExamVisitor.objects.create(
        full_name='Fatmata FreeVisitor',
        contact_kind='email',
        contact_hash='hashfatmata',
        contact_masked='f***@test.com',
        verified_at=timezone.now(),
    )
    s_free = ExamSession.objects.create(
        visitor=v,
        mode=ExamSession.MODE_EXAM,
        exam_type='BECE',
        subject='Social Studies',
        started_at=timezone.now(),
        status=ExamSession.STATUS_SUBMITTED,
        entitlement_source='free',
        percentage=60.0,
        grade='C4',
        total=20,
        answered=20,
        correct=12,
    )

    u = User.objects.create_user(
        email='paid.user@test.org',
        password='pw-paid-12345',
        first_name='Patrick',
        last_name='PaidUser',
        role='student',
    )
    s_paid = ExamSession.objects.create(
        user=u,
        mode=ExamSession.MODE_EXAM,
        exam_type='WASSCE',
        subject='Physics',
        started_at=timezone.now(),
        status=ExamSession.STATUS_SUBMITTED,
        entitlement_source='grant',
        percentage=90.0,
        grade='A1',
        total=20,
        answered=20,
        correct=18,
    )

    c = Client()
    c.force_login(admin)

    # Filter: Free Practice Only
    r_free = c.get('/admin-tools/exam-results/?practice_type=free')
    assert r_free.status_code == 200
    h_free = r_free.content.decode()
    assert 'Fatmata FreeVisitor' in h_free
    assert 'Patrick PaidUser' not in h_free

    # Filter: Paid / Enrolled Practice Only
    r_paid = c.get('/admin-tools/exam-results/?practice_type=paid')
    assert r_paid.status_code == 200
    h_paid = r_paid.content.decode()
    assert 'Patrick PaidUser' in h_paid
    assert 'Fatmata FreeVisitor' not in h_paid

    # Export CSV
    r_exp = c.get('/admin-tools/exam-results/export/?practice_type=free&file=csv')
    assert r_exp.status_code == 200
    assert 'text/csv' in r_exp['Content-Type']
    csv_body = r_exp.content.decode()
    assert 'Candidate Name,Contact,User Type,Practice Type' in csv_body
    assert 'Fatmata FreeVisitor' in csv_body
    assert 'Patrick PaidUser' not in csv_body

    # Detail API for inspection
    r_det = c.get(f'/admin-tools/exam-results/{s_free.id}/')
    assert r_det.status_code == 200
    data = r_det.json()
    assert data['candidate_name'] == 'Fatmata FreeVisitor'
    assert data['is_free'] is True


@pytest.mark.django_db
def test_admin_exam_results_hide_written_full_exam_sittings():
    admin = User.objects.create_user(email='super2@passmark.test', password='pw-super-12345', role='superadmin',
                                     is_superuser=True, is_staff=True)
    u = User.objects.create_user(email='writer@test.org', password='pw-paid-12345', first_name='Wanda',
                                 last_name='Writer', role='student')
    common = dict(user=u, mode=ExamSession.MODE_EXAM, exam_type='WASSCE', subject='Biology',
                  started_at=timezone.now(), status=ExamSession.STATUS_SUBMITTED, entitlement_source='grant')
    ExamSession.objects.create(percentage=80.0, total=10, answered=10, correct=8, **common)
    written = ExamSession.objects.create(kind=ExamSession.KIND_WRITTEN, percentage=0, total=25, answered=3,
                                         correct=0, **common)
    c = Client()
    c.force_login(admin)
    r = c.get('/admin-tools/exam-results/')
    assert r.status_code == 200
    assert r.context['total_count'] == 1 and r.context['filtered_total'] == 1
    assert r.context['avg_score'] == 80.0 and r.context['pass_rate'] == 100.0
    assert c.get(f'/admin-tools/exam-results/{written.id}/').status_code == 404
