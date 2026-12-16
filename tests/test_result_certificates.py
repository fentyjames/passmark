"""Shareable, QR-verifiable result certificates (apps/exambank/services/certificates.py)."""
from decimal import Decimal

import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamPracticeAttempt, ResultCertificate
from apps.exambank.services import certificates

from .exambank_helpers import org, user

pytestmark = pytest.mark.django_db


def _attempt(student, mode='exam', n=1):
    return ExamPracticeAttempt.objects.create(
        student=student, client_id=f'c-{mode}-{n}', exam_type='WASSCE', subject='Mathematics', mode=mode,
        paper_seed='s', total=40, answered=40, correct=31, percentage=Decimal('77.5'), grade='B3')


@pytest.fixture
def enrolled():
    return user('cert@a.test', 'student', org('School A'), first_name='Aminata', last_name='Kamara')


def _api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def test_issue_is_idempotent_and_snapshots_result(enrolled):
    a = _attempt(enrolled)
    r = _api(enrolled).post('/api/v1/exam-bank/certificates/', {'attempt_id': str(a.pk)}, format='json')
    assert r.status_code == 201
    body = r.json()
    assert body['code'].startswith('PM-') and len(body['code']) == 12
    assert body['verify_url'].endswith(f"/verify/result/{body['code']}/")
    again = _api(enrolled).post('/api/v1/exam-bank/certificates/', {'attempt_id': str(a.pk)}, format='json')
    assert again.json()['code'] == body['code'] and ResultCertificate.objects.count() == 1
    cert = ResultCertificate.objects.get()
    assert cert.candidate_name == 'Aminata Kamara' and cert.percentage == Decimal('77.5') and cert.grade == 'B3'


def test_rules_exam_mode_owner_name_and_plan(enrolled):
    practice = _attempt(enrolled, mode='practice', n=2)
    r = _api(enrolled).post('/api/v1/exam-bank/certificates/', {'attempt_id': str(practice.pk)}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'cert_exam_only'

    other = user('other@a.test', 'student', enrolled.organization, first_name='B', last_name='C')
    r = _api(other).post('/api/v1/exam-bank/certificates/', {'attempt_id': str(_attempt(enrolled, n=3).pk)},
                         format='json')
    assert r.status_code == 404                                         # not your result

    nameless = user('noname@a.test', 'student', enrolled.organization)
    r = _api(nameless).post('/api/v1/exam-bank/certificates/', {'attempt_id': str(_attempt(nameless).pk)},
                            format='json')
    assert r.json()['error_type'] == 'cert_name_required'              # never print the email publicly

    free = user('free@x.test', 'student', None, first_name='Free', last_name='User')
    r = _api(free).post('/api/v1/exam-bank/certificates/', {'attempt_id': str(_attempt(free).pk)}, format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'cert_requires_plan'


def test_public_verify_page_valid_unknown_and_revoked(enrolled):
    cert = certificates.issue(enrolled, _attempt(enrolled).pk)
    anon = Client()
    page = anon.get(f'/verify/result/{cert.code}/')
    html = page.content.decode()
    assert page.status_code == 200 and 'data-status="valid"' in html and 'Aminata Kamara' in html
    assert enrolled.email not in html and 'noindex' in page['X-Robots-Tag']
    assert 'afrilumen' not in html.lower()

    typed = anon.get('/verify/result/', {'code': cert.code.replace('-', '').lower()})
    assert typed.status_code == 302 and typed.url == f'/verify/result/{cert.code}/'
    missing = anon.get('/verify/result/PM-ZZZZ-ZZZZ/')
    assert missing.status_code == 404 and 'data-status="not-found"' in missing.content.decode()
    assert anon.get('/verify/result/').status_code == 200

    staff = user('staff@p.test', 'superadmin', None, is_superuser=True, is_staff=True)
    assert _api(enrolled).post(f'/api/v1/exam-bank/certificates/{cert.code}/revoke/', {'reason': 'x'},
                               format='json').status_code == 403
    assert _api(staff).post(f'/api/v1/exam-bank/certificates/{cert.code}/revoke/', {'reason': 'Misconduct'},
                            format='json').status_code == 200
    assert AuditLog.objects.filter(action='EXAM_CERTIFICATE_REVOKE').exists()
    assert 'data-status="revoked"' in anon.get(f'/verify/result/{cert.code}/').content.decode()


def test_pdf_owner_only_with_qr(enrolled):
    cert = certificates.issue(enrolled, _attempt(enrolled).pk)
    pdf = certificates.certificate_pdf(cert, 'https://passmark.example')
    assert pdf.startswith(b'%PDF')
    c = Client()
    c.force_login(enrolled)
    r = c.get(f'/exams/certificates/{cert.code}.pdf')
    assert r.status_code == 200 and r['Content-Type'] == 'application/pdf'
    c.force_login(user('nosy@a.test', 'student', enrolled.organization))
    assert c.get(f'/exams/certificates/{cert.code}.pdf').status_code == 404


@pytest.mark.parametrize('raw,expected', [
    ('PM-ABCD-2345', 'PM-ABCD-2345'), ('pmabcd2345', 'PM-ABCD-2345'), (' abcd-2345 ', 'PM-ABCD-2345'),
    ('PM-ABCD-0345', ''), ('PM-ABC', ''), ('', ''),
])
def test_code_normalisation(raw, expected):
    assert certificates.normalise_code(raw) == expected


def test_dashboard_lists_my_certificates(enrolled):
    cert = certificates.issue(enrolled, _attempt(enrolled).pk)
    c = Client()
    c.force_login(enrolled)
    html = c.get('/dashboard/').content.decode()
    assert 'data-certificates' in html and f'/verify/result/{cert.code}/' in html
