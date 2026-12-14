"""Exam access codes are stored as a hash only.

The full code is returned once, when it is created. The list, search and
stored-code exports never contain it; vouchers and downloads of new codes
come from ``print-new``, which takes back the codes the caller was shown and
matches them by hash inside the caller's own scope.
"""
import csv
import io
import json

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, Organization, User
from apps.exambank.models import ExamAccessCode
from apps.exambank.services import access_codes

pytestmark = pytest.mark.django_db
CODES = '/api/v1/exam-bank/codes/'


def _user(email, role, org=None):
    return User.objects.create_user(email=email, password='pass12345', role=role, organization=org)


def _api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.fixture
def superadmin():
    return _user('super@x.test', 'superadmin')


def _create(api, **extra):
    res = api.post(CODES, {'code_category': 'exam', 'code_type': 'limited', 'label': 'Mock A', **extra},
                   format='json')
    assert res.status_code == 201, res.content
    return res.data


def test_new_code_is_returned_once_and_never_stored(superadmin):
    api = _api(superadmin)
    made = _create(api)
    plain = made['code']
    assert len(plain) == 11 and plain[5] == '-'
    row = ExamAccessCode.objects.get(pk=made['id'])
    assert row.code_hash == access_codes.code_hash(access_codes.normalise(plain))
    assert row.code_hint == plain[-3:]
    stored = json.dumps(list(ExamAccessCode.objects.filter(pk=row.pk).values()), default=str)
    assert plain not in stored and plain.replace('-', '') not in stored
    listed = api.get(CODES).json()['results'][0]
    assert 'code' not in listed and 'code_plain' not in listed
    assert plain not in json.dumps(api.get(f'{CODES}{row.pk}/').json())


def test_codes_still_redeem_by_hash(superadmin):
    plain = _create(_api(superadmin))['code']
    student = _user('kid@x.test', 'student')
    res = _api(student).post('/api/v1/exam-bank/access/redeem/', {'code': plain.lower()}, format='json')
    assert res.status_code == 201


def test_search_by_whole_code_matches_by_hash(superadmin):
    api = _api(superadmin)
    first, second = _create(api), _create(api, label='Mock B')
    ids = [r['id'] for r in api.get(CODES, {'q': first['code']}).json()['results']]
    assert ids == [first['id']]
    assert second['id'] not in ids


def test_audit_rows_never_hold_the_code(superadmin):
    api = _api(superadmin)
    plain = _create(api)['code']
    api.post(CODES + 'print-new/', {'codes': [plain], 'format': 'csv'}, format='json')
    blob = json.dumps(list(AuditLog.objects.values('request_data')), default=str)
    assert plain not in blob and plain.replace('-', '') not in blob
    assert AuditLog.objects.filter(action='EXAM_CODE_PRINT').exists()


def test_stored_code_exports_are_masked_and_vouchers_refused(superadmin):
    api = _api(superadmin)
    plain = _create(api)['code']
    body = api.get(CODES + 'export/', {'fmt': 'csv'}).content.decode('utf-8-sig')
    assert plain not in body and ('•••••-••' + plain[-3:]) in body
    assert api.get(CODES + 'export/', {'fmt': 'pdf', 'view': 'vouchers'}).status_code == 400
    assert api.get(CODES + 'export/', {'fmt': 'pdf', 'view': 'report'}).status_code == 200


def test_print_new_returns_the_codes_the_caller_holds(superadmin):
    api = _api(superadmin)
    plains = [_create(api)['code'] for _ in range(2)]
    res = api.post(CODES + 'print-new/', {'codes': plains + ['ZZZZZ-ZZZZZ'], 'format': 'csv'}, format='json')
    assert res.status_code == 200 and res['Cache-Control'] == 'no-store'
    rows = list(csv.reader(io.StringIO(res.content.decode('utf-8-sig'))))
    assert sorted(r[0] for r in rows[1:]) == sorted(plains)        # the unknown code is skipped
    pdf = api.post(CODES + 'print-new/', {'codes': plains, 'format': 'pdf'}, format='json')
    assert pdf.status_code == 200 and pdf['Content-Type'] == 'application/pdf'
    assert api.post(CODES + 'print-new/', {'codes': ['ZZZZZ-ZZZZZ']}, format='json').status_code == 404
    assert api.post(CODES + 'print-new/', {'codes': []}, format='json').status_code == 400


def test_print_new_stays_inside_the_callers_school(superadmin):
    school_a = Organization.objects.create(name='School A', slug='sa')
    school_b = Organization.objects.create(name='School B', slug='sb')
    plain_b = _create(_api(superadmin), organization=str(school_b.pk))['code']
    admin_a = _user('admin@a.test', 'admin', school_a)
    res = _api(admin_a).post(CODES + 'print-new/', {'codes': [plain_b], 'format': 'csv'}, format='json')
    assert res.status_code == 404
    admin_b = _user('admin@b.test', 'admin', school_b)
    assert _api(admin_b).post(CODES + 'print-new/', {'codes': [plain_b], 'format': 'csv'},
                              format='json').status_code == 200


def test_students_cannot_use_print_new(superadmin):
    plain = _create(_api(superadmin))['code']
    student = _user('kid2@x.test', 'student')
    assert _api(student).post(CODES + 'print-new/', {'codes': [plain]}, format='json').status_code == 403
