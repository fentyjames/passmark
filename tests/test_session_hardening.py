"""Slice A review carry-overs, fixed before the admin console builds on them."""
from datetime import timedelta
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import sessions
from apps.accounts.admin import LoginSessionAdmin
from apps.accounts.models import Device, LoginAttempt, LoginAttemptImmutable, LoginSession

User = get_user_model()
PW = 'Passw0rd!23'
rf = RequestFactory()


@pytest.fixture
def user(db):
    return User.objects.create_user(email='h@passmark.test', password=PW,
                                    first_name='H', last_name='T', role='student')


def open_(user, device='d1'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR='192.168.1.20'),
                                 device_hash=sessions.hash_device_token(device))


@pytest.mark.django_db
class TestAttemptsStayImmutable:
    def test_queryset_update_is_refused(self):
        LoginAttempt.objects.create(email_hash='x' * 64, success=False)
        with pytest.raises(LoginAttemptImmutable):
            LoginAttempt.objects.all().update(success=True)

    def test_bulk_update_is_refused(self):
        a = LoginAttempt.objects.create(email_hash='x' * 64, success=False)
        a.success = True
        with pytest.raises(LoginAttemptImmutable):
            LoginAttempt.objects.bulk_update([a], ['success'])

    def test_queryset_delete_still_works_for_the_purge(self):
        LoginAttempt.objects.create(email_hash='x' * 64, success=False)
        assert LoginAttempt.objects.all().delete()[0] == 1


@pytest.mark.django_db
class TestOpenSessionHardening:
    def test_lockout_reset_ignores_stale_in_memory_counter(self, user):
        stale = User.objects.get(pk=user.pk)                    # loaded while count is 0
        User.objects.filter(pk=user.pk).update(failed_login_attempts=4)
        sessions.open_session(stale, rf.post('/', REMOTE_ADDR='10.0.0.1'), device_hash='')
        user.refresh_from_db()
        assert user.failed_login_attempts == 0 and user.locked_until is None

    def test_concurrent_first_login_from_same_device_is_absorbed(self, user):
        h = sessions.hash_device_token('race')
        # the "other request" already inserted the row; our lookup ran just before it
        existing = Device.objects.create(user=user, device_id='web:' + h[:16],
                                         fingerprint_hash=h, platform='web')
        real_filter = Device.objects.filter
        calls = {'n': 0}

        def first_lookup_misses(*a, **kw):
            calls['n'] += 1
            return Device.objects.none() if calls['n'] == 1 else real_filter(*a, **kw)

        with mock.patch.object(Device.objects, 'filter', side_effect=first_lookup_misses):
            _, s = sessions.open_session(user, rf.post('/', REMOTE_ADDR='10.0.0.1'), device_hash=h)
        assert Device.objects.filter(user=user, fingerprint_hash=h).count() == 1
        assert s.device_id == existing.id and s.is_new_device is False

    def test_failure_after_eviction_does_not_mark_the_survivor_dead(self, user, monkeypatch):
        base = sessions.policy()
        monkeypatch.setattr(sessions, 'policy', lambda: {**base, 'limit_student': 1})
        _, first = open_(user, 'a')
        with mock.patch.object(sessions, 'record_attempt', side_effect=RuntimeError('boom')):
            with pytest.raises(RuntimeError):
                open_(user, 'b')
        # the failed sign-in left nothing behind and did not evict the live session
        assert sessions.is_active(first.id)
        assert LoginSession.objects.filter(user=user).count() == 1


@pytest.mark.django_db
class TestConcurrentSignIns:
    def test_older_enforcement_never_evicts_a_newer_session(self, user, monkeypatch):
        base = sessions.policy()
        pol = {**base, 'limit_student': 1}
        monkeypatch.setattr(sessions, 'policy', lambda: pol)
        _, older = open_(user, 'a')
        _, newer = open_(user, 'b')
        from django.utils import timezone
        LoginSession.objects.filter(pk=older.pk).update(
            status=LoginSession.STATUS_ACTIVE,
            created_at=timezone.now() - timedelta(seconds=1))
        older.refresh_from_db()
        sessions._enforce_limit(user, older, timezone.now(), pol)
        assert LoginSession.objects.get(pk=newer.pk).status == LoginSession.STATUS_ACTIVE

    def test_tied_sign_ins_never_evict_each_other(self, user, monkeypatch):
        from django.utils import timezone
        base = sessions.policy()
        pol = {**base, 'limit_student': 1}
        monkeypatch.setattr(sessions, 'policy', lambda: pol)
        _, a = open_(user, 'a')
        _, b = open_(user, 'b')
        now = timezone.now()
        LoginSession.objects.filter(pk__in=[a.pk, b.pk]).update(
            created_at=now, status=LoginSession.STATUS_ACTIVE, revoked_at=None,
            revoke_reason='', revoke_note='')
        a.refresh_from_db()
        b.refresh_from_db()
        sessions._enforce_limit(user, a, now, pol)
        sessions._enforce_limit(user, b, now, pol)
        live = LoginSession.objects.filter(
            pk__in=[a.pk, b.pk], status=LoginSession.STATUS_ACTIVE).count()
        assert live == 1

    def test_revoke_between_commit_and_marker_is_not_resurrected(self, user):
        real = sessions._enforce_limit

        def revoke_new(u, session, now, pol):
            sessions.revoke(None, session, reason='admin', audit=False)
            return real(u, session, now, pol)

        with mock.patch.object(sessions, '_enforce_limit', side_effect=revoke_new):
            _, s = open_(user, 'x')
        assert sessions.is_active(s.id) is False


@pytest.mark.django_db
class TestRevokeAllBulk:
    def test_skips_expired_outstanding_tokens_and_keeps_kept_session(self, user):
        from django.utils import timezone
        from datetime import timedelta
        old = RefreshToken.for_user(user)
        OutstandingToken.objects.filter(jti=old['jti']).update(
            expires_at=timezone.now() - timedelta(days=1))
        r_keep, keep = open_(user, 'keep')
        r_kill, kill = open_(user, 'kill')
        assert sessions.revoke_all_for_user(None, user, reason='user_other_devices',
                                            keep_sid=keep.id, audit=False) == 1
        assert not BlacklistedToken.objects.filter(token__jti=old['jti']).exists()
        assert BlacklistedToken.objects.filter(token__jti=r_kill['jti']).exists()
        assert not BlacklistedToken.objects.filter(token__jti=r_keep['jti']).exists()

    def test_kept_session_rotated_mid_revoke_survives(self, user):
        r_keep, keep = open_(user, 'keep')
        open_(user, 'kill')
        rotated = RefreshToken.for_user(user)               # simulates a rotation landing late
        real_end = sessions._end

        def end_then_rotate(s, *a, **kw):
            out = real_end(s, *a, **kw)
            sessions.record_rotation(keep.id, rotated['jti'])
            return out

        with mock.patch.object(sessions, '_end', side_effect=end_then_rotate):
            sessions.revoke_all_for_user(None, user, reason='user_other_devices',
                                         keep_sid=keep.id, audit=False)
        assert not BlacklistedToken.objects.filter(token__jti=rotated['jti']).exists()

    def test_stale_sessions_end_expired_not_revoked(self, user):
        from django.utils import timezone
        from datetime import timedelta
        _, live = open_(user, 'live')
        _, stale = open_(user, 'stale')
        LoginSession.objects.filter(pk=stale.pk).update(
            last_activity_at=timezone.now() - timedelta(days=30))
        assert sessions.revoke_all_for_user(None, user, reason='admin_all', audit=False) == 1
        stale.refresh_from_db()
        live.refresh_from_db()
        assert stale.status == LoginSession.STATUS_EXPIRED and stale.revoke_reason == ''
        assert live.status == LoginSession.STATUS_REVOKED and live.revoke_reason == 'admin_all'


class TestAdmin:
    def test_login_sessions_cannot_be_deleted_from_django_admin(self):
        assert LoginSessionAdmin.has_delete_permission(LoginSessionAdmin, request=None) is False
