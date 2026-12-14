"""Self-service "Where you're signed in" API (Slice D)."""
import pytest
from django.test import RequestFactory
from rest_framework.test import APIClient

from apps.accounts import sessions
from apps.accounts.models import AuditLog, LoginSession, User

pytestmark = pytest.mark.django_db
rf = RequestFactory()
BASE = '/api/v1/sessions/mine/'


def mk(email='amina@x.t', role='student'):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name='Amina',
                                    last_name='T', role=role)


def sign_in(user, device='d', ip='41.77.1.2'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip),
                                 device_hash=sessions.hash_device_token(device))


def bearer(refresh):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {refresh.access_token}')
    return c


@pytest.fixture
def user():
    return mk()


class TestList:
    def test_lists_only_own_sessions_and_marks_current(self, user):
        here_refresh, here = sign_in(user, 'here')
        _, other = sign_in(user, 'phone')
        sign_in(mk('bob@x.t'), 'bob')
        d = bearer(here_refresh).get(BASE).data
        ids = {r['id'] for r in d['results']}
        assert ids == {str(here.id), str(other.id)}
        assert d['current'] == str(here.id)
        assert [r['current'] for r in d['results'] if r['id'] == str(here.id)] == [True]
        row = d['results'][0]
        assert row['ip'] == '41.77.x.x'
        assert not {'refresh_jtis', 'fingerprint_hash', 'user_agent'} & set(row)

    def test_needs_authentication(self):
        assert APIClient().get(BASE).status_code == 401


class TestEnd:
    def test_end_another_own_session(self, user):
        here_refresh, here = sign_in(user, 'here')
        _, other = sign_in(user, 'phone')
        r = bearer(here_refresh).post(f'{BASE}{other.id}/end/')
        assert r.status_code == 200 and r.data == {'ended': True, 'signed_out_here': False}
        assert not sessions.is_active(other.id) and sessions.is_active(here.id)
        other.refresh_from_db()
        assert other.revoke_reason == LoginSession.REASON_OTHER_DEVICES
        assert AuditLog.objects.filter(action='SESSION_REVOKED').exists()

    def test_end_current_signs_out_here(self, user):
        here_refresh, here = sign_in(user, 'here')
        c = bearer(here_refresh)
        r = c.post(f'{BASE}{here.id}/end/')
        assert r.status_code == 200 and r.data['signed_out_here'] is True
        assert not sessions.is_active(here.id)
        assert c.get(BASE).status_code == 401

    def test_cannot_end_someone_elses_session(self, user):
        here_refresh, _ = sign_in(user, 'here')
        _, bobs = sign_in(mk('bob@x.t'), 'bob')
        assert bearer(here_refresh).post(f'{BASE}{bobs.id}/end/').status_code == 404
        assert sessions.is_active(bobs.id)
        assert bearer(here_refresh).post(f'{BASE}not-a-uuid/end/').status_code == 404

    def test_already_ended_is_409(self, user):
        here_refresh, _ = sign_in(user, 'here')
        _, other = sign_in(user, 'phone')
        sessions.logout(other.id)
        res = bearer(here_refresh).post(f'{BASE}{other.id}/end/')
        assert res.status_code == 409
        # the client reads the real text from field_errors (the global handler's `detail` is a repr)
        assert (lambda v: v[0] if isinstance(v, list) else v)(res.json()['field_errors']['detail']) == 'This session has already ended.'


class TestEndOthers:
    def test_signs_out_everywhere_else(self, user):
        here_refresh, here = sign_in(user, 'here')
        sign_in(user, 'phone')
        sign_in(user, 'lab')
        r = bearer(here_refresh).post(f'{BASE}end-others/')
        assert r.status_code == 200 and r.data == {'sessions_ended': 2}
        assert sessions.is_active(here.id)
        assert LoginSession.objects.filter(user=user, status='active').count() == 1

    def test_end_others_needs_a_current_session(self, user):
        sign_in(user, 'phone')
        c = APIClient()
        c.force_authenticate(user)                       # no JWT → no login_session_id
        assert c.post(f'{BASE}end-others/').status_code == 400
        assert LoginSession.objects.filter(user=user, status='active').count() == 1


class TestAuditFilters:
    def test_export_audit_keeps_only_known_filter_keys(self):
        from apps.accounts.session_admin_views import _audit_filters
        from django.http import QueryDict
        qd = QueryDict(mutable=True)
        qd.setlist('q', ['amina'])
        qd.setlist('junk', ['x' * 10000])
        qd.setlist('from', ['y' * 500])
        out = _audit_filters(qd)
        assert 'junk' not in out and out['q'] == ['amina'] and len(out['from'][0]) == 200


class TestFixRound1:
    def test_old_live_session_is_listed_among_many_newer_ended(self, user):
        from datetime import timedelta
        from django.utils import timezone
        here_refresh, here = sign_in(user, 'here')
        _, old = sign_in(user, 'old')
        LoginSession.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(hours=1))
        for i in range(21):
            _, s = sign_in(user, f'gone{i}')
            sessions.logout(s.id)
        d = bearer(here_refresh).get(BASE).data
        assert str(old.id) in {r['id'] for r in d['results']}
        assert len(d['results']) <= 20 or all(r['status'] == 'active' for r in d['results'])

    def test_end_conflict_when_revoke_loses_the_race(self, user, monkeypatch):
        here_refresh, _ = sign_in(user, 'here')
        _, other = sign_in(user, 'phone')
        monkeypatch.setattr(sessions, 'revoke', lambda *a, **k: False)
        assert bearer(here_refresh).post(f'{BASE}{other.id}/end/').status_code == 409
