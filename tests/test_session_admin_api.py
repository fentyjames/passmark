"""/api/v1/session-admin/ — access control, scope, filters, masking, shape."""
import csv
import io
import zipfile
from datetime import timedelta as _td
from unittest import mock

import pytest
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import RequestFactory
from django.utils import timezone as _tz
from rest_framework.test import APIClient
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import session_admin as sa
from apps.accounts import sessions
from apps.accounts.audit_chain import verify_chain
from apps.accounts.models import AuditLog, Device, LoginSession, Organization, User
from apps.accounts.models import LoginAttempt as _Attempt
from apps.accounts import session_reports

pytestmark = pytest.mark.django_db
BASE = '/api/v1/session-admin/'
rf = RequestFactory()
FORBIDDEN = ('refresh_jtis', 'fingerprint_hash', 'email_hash')


def mk(email, role, org=None):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name=email.split('@')[0],
                                    last_name='T', role=role, organization=org)


def grant(user):
    user.user_permissions.add(Permission.objects.get(codename='sessionadmin_revoke',
                                                     content_type__app_label='accounts'))
    return User.objects.get(pk=user.pk)


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def sign_in(user, device='d', ip='41.77.1.2'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip),
                                 device_hash=sessions.hash_device_token(device))[1]


@pytest.fixture
def org_a():
    return Organization.objects.create(name='Org A', slug='org-a')


@pytest.fixture
def org_b():
    return Organization.objects.create(name='Org B', slug='org-b')


@pytest.fixture
def world(org_a, org_b):
    """Two schools, one signed-in student in each, plus the viewers."""
    w = {
        'root': mk('root@x.t', 'superadmin'),
        'admin_a': mk('ad@a.t', 'admin', org_a),
        'auditor_a': mk('au@a.t', 'auditor', org_a),
        'teacher_a': mk('t@a.t', 'teacher', org_a),
        'student_a': mk('s@a.t', 'student', org_a),
        'student_b': mk('s@b.t', 'student', org_b),
    }
    w['sess_a'] = sign_in(w['student_a'], 'da')
    w['sess_b'] = sign_in(w['student_b'], 'db')
    return w


class TestAccess:
    @pytest.mark.parametrize('role', ['student', 'teacher', 'parent', 'guest'])
    def test_non_admin_roles_are_403(self, role):
        c = client_for(mk(f'{role}@x.t', role))
        for path in ('me/', 'stats/', 'sessions/', 'devices/', 'attempts/'):
            assert c.get(BASE + path).status_code == 403, path

    def test_anonymous_is_401(self):
        assert APIClient().get(BASE + 'sessions/').status_code == 401

    def test_auditor_reads(self, world):
        c = client_for(world['auditor_a'])
        me = c.get(BASE + 'me/').data
        assert me['capabilities'] == ['export', 'view'] and me['scope'] == 'organization'
        assert c.get(BASE + 'sessions/').status_code == 200


class TestScope:
    def test_org_admin_cannot_see_other_org(self, world):
        c = client_for(world['admin_a'])
        emails = {r['user']['email'] for r in c.get(BASE + 'sessions/').data['results']}
        assert emails == {'s@a.t'}
        assert c.get(f"{BASE}sessions/{world['sess_b'].id}/").status_code == 404
        dev_b = world['sess_b'].device_id
        assert c.get(f'{BASE}devices/{dev_b}/').status_code == 404
        assert c.get(f"{BASE}users/{world['student_b'].id}/sessions/").status_code == 404

    def test_foreign_org_filter_is_empty(self, world, org_b):
        r = client_for(world['admin_a']).get(BASE + 'sessions/', {'organization': str(org_b.id)})
        assert r.data['count'] == 0

    def test_superadmin_sees_all(self, world):
        assert client_for(world['root']).get(BASE + 'sessions/').data['count'] == 2

    def test_garbage_ids_are_404(self, world):
        c = client_for(world['root'])
        for path in ('sessions/nope/', 'devices/123/', 'users/zzz/sessions/'):
            assert c.get(BASE + path).status_code == 404, path


class TestShape:
    def test_paginated_rows_without_secrets(self, world):
        d = client_for(world['root']).get(BASE + 'sessions/').data
        assert {'count', 'next', 'previous', 'page', 'pages', 'page_size', 'results'} <= set(d)
        row = d['results'][0]
        assert all(k not in row for k in FORBIDDEN) and 'actions' in row

    def test_ip_masked_and_filter_ignored_without_sensitive(self, world):
        c = client_for(world['admin_a'])
        row = c.get(BASE + 'sessions/').data['results'][0]
        assert row['ip'] == '41.77.x.x'
        assert c.get(BASE + 'sessions/', {'ip': '10.'}).data['count'] == 1   # ignored
        full = client_for(world['root']).get(BASE + 'sessions/', {'ip': '41.77.1'}).data
        assert full['count'] == 2 and full['results'][0]['ip'] == '41.77.1.2'

    def test_device_detail_lists_its_sessions(self, world):
        d = client_for(world['root']).get(f"{BASE}devices/{world['sess_a'].device_id}/").data
        assert d['kind'] == 'sign_in' and [s['id'] for s in d['sessions']] == [str(world['sess_a'].id)]

    def test_user_sessions_panel(self, world):
        d = client_for(world['admin_a']).get(f"{BASE}users/{world['student_a'].id}/sessions/").data
        assert d['user']['email'] == 's@a.t' and d['actions'] == {'revoke_all': False}
        assert len(d['sessions']) == 1 and len(d['devices']) == 1

    def test_attempts_hide_unknown_accounts_from_org_admins(self, world):
        sessions.record_attempt(rf.post('/'), email='ghost@x.t', success=False, reason='bad_credentials')
        org_rows = client_for(world['admin_a']).get(BASE + 'attempts/').data['results']
        assert all(r['user'] for r in org_rows)
        root_rows = client_for(world['root']).get(BASE + 'attempts/', {'success': 'false'}).data
        assert root_rows['count'] == 1 and root_rows['results'][0]['user'] is None

    def test_stats(self, world):
        d = client_for(world['admin_a']).get(BASE + 'stats/').data
        assert d['active_sessions'] == 1 and set(d) == {
            'active_sessions', 'users_with_concurrent_sessions', 'failed_logins_24h',
            'new_devices_7d', 'locked_accounts', 'suspicious_24h'}

    def test_actions_flag_reflects_the_guard(self, world):
        admin = grant(world['admin_a'])
        rows = client_for(admin).get(BASE + 'sessions/').data['results']
        assert rows[0]['actions'] == {'revoke': True}
        rows = client_for(world['auditor_a']).get(BASE + 'sessions/').data['results']
        assert rows[0]['actions'] == {'revoke': False}          # no grant


class TestRobustness:
    def test_junk_filters_never_500(self, world):
        c = client_for(world['root'])
        for path in ('sessions/', 'devices/', 'attempts/'):
            for params in ({'page': 'abc'}, {'from': 'not-a-date', 'to': '2026-99-99'},
                           {'organization': 'garbage'}, {'status': 'bogus'}, {'success': 'maybe'},
                           {'page_size': '100000'}):
                assert c.get(BASE + path, params).status_code < 500, (path, params)


def csv_rows(resp):
    body = b''.join(resp.streaming_content) if resp.streaming else resp.content
    return list(csv.reader(io.StringIO(body.decode('utf-8-sig'))))


class TestExports:
    def test_session_csv(self, world):
        r = client_for(world['root']).get(BASE + 'sessions/export/', {'file': 'csv'})
        assert r.status_code == 200 and 'login_sessions_' in r['Content-Disposition']
        rows = csv_rows(r)
        assert rows[0] == sa.SESSION_HEADER and len(rows) == 3
        log = AuditLog.objects.get(action='SESSION_EXPORT')
        assert log.request_data['count'] == 2 and log.request_data['sensitive'] is True

    def test_export_masks_ip_without_sensitive(self, world):
        rows = csv_rows(client_for(world['admin_a']).get(BASE + 'sessions/export/'))
        ip_col = sa.SESSION_HEADER.index('IP')
        assert [r[ip_col] for r in rows[1:]] == ['41.77.x.x']
        assert AuditLog.objects.get(action='SESSION_EXPORT').request_data['sensitive'] is False

    def test_export_applies_filters_and_scope(self, world):
        rows = csv_rows(client_for(world['root']).get(BASE + 'sessions/export/', {'q': 's@b.t'}))
        assert len(rows) == 2 and rows[1][sa.SESSION_HEADER.index('Email')] == 's@b.t'

    def test_export_never_contains_secret_values(self, world):
        s = world['sess_a']
        body = b''.join(client_for(world['root']).get(BASE + 'sessions/export/').streaming_content)
        assert s.refresh_jtis[0].encode() not in body
        assert s.device.fingerprint_hash.encode() not in body
        dev_body = b''.join(client_for(world['root']).get(BASE + 'devices/export/').streaming_content)
        assert s.device.fingerprint_hash.encode() not in dev_body
        att = b''.join(client_for(world['root']).get(BASE + 'attempts/export/').streaming_content)
        from apps.accounts.models import LoginAttempt
        assert LoginAttempt.objects.first().email_hash.encode() not in att

    def test_device_and_attempt_xlsx(self, world):
        c = client_for(world['root'])
        for path, action in (('devices/export/', 'DEVICE_EXPORT'), ('attempts/export/', 'LOGIN_ATTEMPT_EXPORT')):
            r = c.get(BASE + path, {'file': 'xlsx'})
            assert r.status_code == 200 and r['Content-Type'].startswith(
                'application/vnd.openxmlformats-officedocument.spreadsheetml')
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                assert any(n.startswith('xl/worksheets/') for n in z.namelist())
            assert AuditLog.objects.filter(action=action).count() == 1

    def test_export_is_capped(self, world, monkeypatch):
        monkeypatch.setattr(sa, 'EXPORT_MAX', 1)
        rows = csv_rows(client_for(world['root']).get(BASE + 'sessions/export/'))
        assert len(rows) == 2

    def test_export_forbidden_for_non_admins(self, world):
        assert client_for(world['teacher_a']).get(BASE + 'sessions/export/').status_code == 403


OK = {'reason': 'lost phone', 'confirm': True}


def sign_in_tokens(user, device='dx'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR='41.77.1.2'),
                                 device_hash=sessions.hash_device_token(device))


class TestRevoke:
    def test_revoke_ends_the_session_everywhere(self, world):
        refresh, s = sign_in_tokens(world['student_a'])
        admin = grant(world['admin_a'])
        r = client_for(admin).post(f'{BASE}sessions/{s.id}/revoke/', OK, format='json')
        assert r.status_code == 200 and r.data['status'] == 'revoked'
        assert r.data['actions'] == {'revoke': False}
        assert not sessions.is_active(s.id)
        with pytest.raises(TokenError):
            RefreshToken(str(refresh))
        live = APIClient()
        live.credentials(HTTP_AUTHORIZATION=f'Bearer {refresh.access_token}')
        assert live.get('/api/v1/users/me/').status_code == 401
        log = AuditLog.objects.get(action='SESSION_REVOKED')
        assert log.request_data['reason'] == 'lost phone'
        assert log.request_data['actor']['id'] == str(admin.id)
        assert verify_chain()['ok'] is True

    def test_reason_and_confirm_are_required(self, world):
        c = client_for(grant(world['admin_a']))
        url = f"{BASE}sessions/{world['sess_a'].id}/revoke/"
        for body in ({}, {'reason': 'x', 'confirm': True}, {'reason': 'lost phone'},
                     {'reason': 'lost phone', 'confirm': False}):
            assert c.post(url, body, format='json').status_code == 400, body
        assert sessions.is_active(world['sess_a'].id)
        assert not AuditLog.objects.filter(action='SESSION_REVOKED').exists()

    def test_revoke_ended_session_is_409(self, world):
        c = client_for(grant(world['admin_a']))
        url = f"{BASE}sessions/{world['sess_a'].id}/revoke/"
        assert c.post(url, OK, format='json').status_code == 200
        assert c.post(url, OK, format='json').status_code == 409
        assert AuditLog.objects.filter(action='SESSION_REVOKED').count() == 1

    def test_needs_the_grant(self, world):
        url = f"{BASE}sessions/{world['sess_a'].id}/revoke/"
        assert client_for(world['auditor_a']).post(url, OK, format='json').status_code == 403
        assert client_for(world['admin_a']).post(url, OK, format='json').status_code == 403
        assert client_for(grant(world['auditor_a'])).post(url, OK, format='json').status_code == 200

    def test_admin_cannot_revoke_peer_or_self(self, world, org_a):
        admin = grant(world['admin_a'])
        peer = mk('ad2@a.t', 'admin', org_a)
        own = sign_in(admin, 'own')
        theirs = sign_in(peer, 'peer')
        boss = sign_in(world['root'], 'boss')
        c = client_for(admin)
        for s in (own, theirs, boss):
            assert c.post(f'{BASE}sessions/{s.id}/revoke/', OK, format='json').status_code in (403, 404)
        assert c.post(f'{BASE}sessions/{own.id}/revoke/', OK, format='json').status_code == 403
        assert c.post(f'{BASE}sessions/{theirs.id}/revoke/', OK, format='json').status_code == 403
        assert all(sessions.is_active(s.id) for s in (own, theirs, boss))

    def test_revoke_out_of_scope_is_404(self, world):
        c = client_for(grant(world['admin_a']))
        assert c.post(f"{BASE}sessions/{world['sess_b'].id}/revoke/", OK, format='json').status_code == 404
        assert sessions.is_active(world['sess_b'].id)

    def test_superadmin_may_revoke_another_superadmin(self, world):
        other = mk('root2@x.t', 'superadmin')
        s = sign_in(other, 'r2')
        r = client_for(world['root']).post(f'{BASE}sessions/{s.id}/revoke/', OK, format='json')
        assert r.status_code == 200

    def test_get_is_not_allowed(self, world):
        r = client_for(world['root']).get(f"{BASE}sessions/{world['sess_a'].id}/revoke/")
        assert r.status_code == 405


class TestDeactivateDevice:
    def test_deactivate_revokes_its_sessions_once(self, world):
        c = client_for(world['root'])
        dev = world['sess_a'].device_id
        r = c.post(f'{BASE}devices/{dev}/deactivate/', OK, format='json')
        assert r.status_code == 200 and r.data['status'] == 'deactivated'
        assert r.data['sessions_revoked'] == 1
        assert LoginSession.objects.get(pk=world['sess_a'].pk).revoke_reason == 'device_deactivated'
        assert AuditLog.objects.filter(action='DEVICE_DEACTIVATED').count() == 1
        assert c.post(f'{BASE}devices/{dev}/deactivate/', OK, format='json').status_code == 409
        assert Device.objects.get(pk=dev).deactivate_reason == 'lost phone'

    def test_out_of_scope_and_guard(self, world):
        c = client_for(grant(world['admin_a']))
        assert c.post(f"{BASE}devices/{world['sess_b'].device_id}/deactivate/", OK,
                      format='json').status_code == 404
        assert client_for(world['auditor_a']).post(
            f"{BASE}devices/{world['sess_a'].device_id}/deactivate/", OK, format='json').status_code == 403


class TestRevokeAll:
    def test_signs_the_user_out_everywhere(self, world):
        sign_in(world['student_a'], 'second')
        legacy = RefreshToken.for_user(world['student_a'])
        r = client_for(world['root']).post(f"{BASE}users/{world['student_a'].id}/revoke-all/", OK,
                                           format='json')
        assert r.status_code == 200 and r.data == {'sessions_revoked': 2}
        assert not LoginSession.objects.filter(user=world['student_a'], status='active').exists()
        with pytest.raises(TokenError):
            RefreshToken(str(legacy))
        log = AuditLog.objects.get(action='SESSIONS_REVOKED_ALL')
        assert log.request_data['reason'] == 'lost phone' and log.request_data['sessions_revoked'] == 2

    def test_self_and_scope(self, world):
        root = world['root']
        assert client_for(root).post(f'{BASE}users/{root.id}/revoke-all/', OK,
                                     format='json').status_code == 403
        assert client_for(grant(world['admin_a'])).post(
            f"{BASE}users/{world['student_b'].id}/revoke-all/", OK, format='json').status_code == 404


def _burst(user, ip='41.77.9.9'):
    now = _tz.now()
    for i in range(5):
        _Attempt.objects.create(user=user, email_hash=sessions.hash_email(user.email), ip_address=ip,
                                success=False, failure_reason='bad_credentials',
                                created_at=now - _td(minutes=i))


ALL_KINDS = ('active', 'concurrent', 'failed', 'suspicious', 'new-devices', 'history')


class TestReports:
    def test_lists_kinds(self, world):
        d = client_for(world['root']).get(BASE + 'reports/').data
        assert d['kinds'] == list(ALL_KINDS)

    def test_each_kind_returns_the_envelope(self, world):
        c = client_for(world['root'])
        for kind in ALL_KINDS:
            r = c.get(f'{BASE}reports/{kind}/')
            assert r.status_code == 200, kind
            assert {'kind', 'window', 'summary', 'count', 'results', 'page', 'pages'} <= set(r.data), kind

    def test_unknown_kind_is_404(self, world):
        assert client_for(world['root']).get(BASE + 'reports/bogus/').status_code == 404

    def test_reports_are_org_scoped(self, world):
        cache.clear()
        _burst(world['student_b'])
        c = client_for(world['admin_a'])
        susp = c.get(BASE + 'reports/suspicious/').data
        assert susp['count'] == 0
        failed = c.get(BASE + 'reports/failed/').data
        assert failed['summary']['failures'] == 0
        hist = c.get(BASE + 'reports/history/').data
        assert {r['user']['email'] for r in hist['results']} == {'s@a.t'}
        root = client_for(world['root']).get(BASE + 'reports/suspicious/').data
        assert root['count'] >= 1

    def test_report_junk_params_never_500(self, world):
        c = client_for(world['root'])
        for kind in ('failed', 'suspicious', 'history', 'new-devices'):
            for params in ({'from': '1990-01-01'}, {'from': 'x', 'to': 'y'}, {'to': '2026-01-01', 'from': '2026-12-31'},
                           {'page': 'abc'}, {'organization': 'garbage'}):
                assert c.get(f'{BASE}reports/{kind}/', params).status_code < 500, (kind, params)

    def test_suspicious_rows_have_reason_and_masked_ip(self, world):
        _burst(world['student_a'])
        rows = client_for(world['admin_a']).get(BASE + 'reports/suspicious/').data['results']
        assert rows and all(r['reason'] for r in rows)
        assert {r['ip'] for r in rows if r['ip']} == {'41.77.x.x'}

    def test_report_export_masks_ip_and_audits(self, world):
        _burst(world['student_a'])
        r = client_for(world['admin_a']).get(BASE + 'reports/suspicious/export/', {'file': 'csv'})
        assert r.status_code == 200 and 'session_report_suspicious_' in r['Content-Disposition']
        body = b''.join(r.streaming_content).decode('utf-8-sig')
        assert '41.77.9.9' not in body and '41.77.x.x' in body
        log = AuditLog.objects.get(action='SESSION_REPORT_EXPORT')
        assert log.request_data['kind'] == 'suspicious' and log.request_data['sensitive'] is False

    def test_report_export_xlsx_for_every_kind(self, world):
        c = client_for(world['root'])
        for kind in ALL_KINDS:
            r = c.get(f'{BASE}reports/{kind}/export/', {'file': 'xlsx'})
            assert r.status_code == 200, kind

    def test_reports_forbidden_for_non_admins(self, world):
        assert client_for(world['teacher_a']).get(BASE + 'reports/active/').status_code == 403

    def test_stats_has_suspicious_tile(self, world):
        cache.clear()
        _burst(world['student_a'])
        d = client_for(world['admin_a']).get(BASE + 'stats/').data
        assert d['suspicious_24h'] >= 1

    def test_stats_suspicious_tile_is_cached(self, world):
        cache.clear()
        c = client_for(world['admin_a'])
        real = session_reports.suspicious_flags
        calls = []

        def counting(*a, **kw):
            calls.append(1)
            return real(*a, **kw)
        with mock.patch.object(session_reports, 'suspicious_flags', side_effect=counting):
            first = c.get(BASE + 'stats/').data['suspicious_24h']
            assert c.get(BASE + 'stats/').data['suspicious_24h'] == first
        assert len(calls) == 1
        cache.clear()

    def test_report_export_needs_export_capability(self, world, monkeypatch):
        monkeypatch.setattr(sa, 'capabilities', lambda user: frozenset({sa.CAP_VIEW}))
        c = client_for(world['admin_a'])
        assert c.get(BASE + 'reports/active/').status_code == 200
        r = c.get(BASE + 'reports/active/export/', {'file': 'csv'})
        assert r.status_code == 403
        assert not AuditLog.objects.filter(action='SESSION_REPORT_EXPORT').exists()

    def test_unknown_kind_export_is_404(self, world):
        assert client_for(world['root']).get(BASE + 'reports/bogus/export/',
                                             {'file': 'csv'}).status_code == 404
