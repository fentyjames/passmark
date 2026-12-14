"""Audit log rows stay inside the viewer's organisation (audit F-02).

An institution admin or an organisation's auditor used to read, summarise and
export every row on the platform. Platform staff (superadmin, org-less admin or
auditor) still see everything.
"""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, Organization, User


@pytest.fixture
def world(db):
    org_a = Organization.objects.create(name='School A', slug='school-a', code='SCA')
    org_b = Organization.objects.create(name='School B', slug='school-b', code='SCB')
    mk = User.objects.create_user
    w = {
        'admin_a': mk(email='admin@a.test', password='x', role='admin', organization=org_a),
        'auditor_a': mk(email='auditor@a.test', password='x', role='auditor', organization=org_a),
        'student_a': mk(email='student@a.test', password='x', role='student', organization=org_a),
        'student_b': mk(email='student@b.test', password='x', role='student', organization=org_b),
        'platform_admin': mk(email='padmin@x.test', password='x', role='admin'),
        'platform_auditor': mk(email='paud@x.test', password='x', role='auditor'),
        'super': mk(email='super@x.test', password='x', role='superadmin'),
    }

    def log(user, path):
        return AuditLog.objects.create(user=user, action='UPDATE', resource_type='x',
                                       method='PATCH', path=path, status_code=200)

    w['row_a'] = log(w['student_a'], '/api/v1/a/')
    w['row_b'] = log(w['student_b'], '/api/v1/b/')
    w['row_anon'] = log(None, '/api/v1/auth/login/')
    return w


def _client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def _paths(resp):
    assert resp.status_code == 200, resp.content[:300]
    return {r['path'] for r in resp.json()['results']}


@pytest.mark.parametrize('viewer', ['admin_a', 'auditor_a'])
def test_org_viewer_sees_only_own_org_rows(world, viewer):
    paths = _paths(_client(world[viewer]).get('/api/v1/audit-logs/?page_size=100'))
    assert '/api/v1/a/' in paths
    assert '/api/v1/b/' not in paths
    assert '/api/v1/auth/login/' not in paths  # anonymous rows are platform-only


@pytest.mark.parametrize('viewer', ['super', 'platform_admin', 'platform_auditor'])
def test_platform_viewer_sees_everything(world, viewer):
    paths = _paths(_client(world[viewer]).get('/api/v1/audit-logs/?page_size=100'))
    assert {'/api/v1/a/', '/api/v1/b/', '/api/v1/auth/login/'} <= paths


def test_org_viewer_cannot_open_other_org_row(world):
    c = _client(world['admin_a'])
    assert c.get(f"/api/v1/audit-logs/{world['row_b'].pk}/").status_code == 404
    assert c.get(f"/api/v1/audit-logs/{world['row_a'].pk}/").status_code == 200


def test_org_viewer_export_is_scoped(world):
    resp = _client(world['admin_a']).get('/api/v1/audit-logs/export/')
    assert resp.status_code == 200
    body = b''.join(resp.streaming_content).decode()
    assert 'student@a.test' in body
    assert 'student@b.test' not in body
    assert '/api/v1/auth/login/' not in body


def test_org_viewer_summary_is_scoped(world):
    data = _client(world['admin_a']).get('/api/v1/audit-logs/summary/').json()
    emails = {u['email'] for u in data['anomalies']['top_users']}
    assert 'student@b.test' not in emails
    assert data['events']['total_7d'] == 1
    # admin_a, auditor_a, student_a
    assert data['platform']['total_users'] == 3


def test_platform_summary_counts_everyone(world):
    data = _client(world['super']).get('/api/v1/audit-logs/summary/').json()
    assert data['events']['total_7d'] >= 3
    assert data['platform']['total_users'] == User.objects.count()
