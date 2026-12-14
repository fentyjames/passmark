"""Login sessions: models, policy and the apps.accounts.sessions service."""
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import RequestFactory
from django.utils import timezone
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import sessions
from apps.accounts.models import (AuditLog, Device, LoginAttempt, LoginAttemptImmutable,
                                  LoginSession, UserMFA)
from apps.core import runtime_config

User = get_user_model()
PW = 'Passw0rd!23'


@pytest.fixture
def user(db):
    return User.objects.create_user(email='s@passmark.test', password=PW,
                                    first_name='S', last_name='T', role='student')


@pytest.mark.django_db
class TestModels:
    def test_login_attempt_is_insert_only(self):
        a = LoginAttempt.objects.create(email_hash='x' * 64, success=False,
                                        failure_reason=LoginAttempt.REASON_BAD_CREDENTIALS)
        with pytest.raises(LoginAttemptImmutable):
            a.save()
        with pytest.raises(LoginAttemptImmutable):
            a.delete()

    def test_login_session_defaults(self, user):
        s = LoginSession.objects.create(user=user, expires_at=timezone.now() + timedelta(days=1))
        assert s.status == LoginSession.STATUS_ACTIVE
        assert s.refresh_jtis == [] and s.device is None and not s.is_new_device


@pytest.mark.django_db
class TestPolicy:
    def test_defaults(self):
        cfg = runtime_config.sessions()
        assert (cfg['limit_guest'], cfg['limit_student'], cfg['limit_parent'], cfg['limit_auditor'],
                cfg['limit_teacher'], cfg['limit_admin'], cfg['limit_superadmin']) == (1, 3, 3, 3, 5, 3, 2)
        assert cfg['idle_timeout_hours'] == 168 and cfg['max_lifetime_days'] == 30
        assert cfg['new_device_stepup'] is True and cfg['suspicious_alerts'] is True

    def test_validation_bounds(self):
        with pytest.raises(ValidationError):
            runtime_config.validate('sessions', {'limit_student': 99})
        with pytest.raises(ValidationError):
            runtime_config.validate('sessions', {'idle_timeout_hours': 0})
        assert runtime_config.validate('sessions', {'limit_student': 0}) == {'limit_student': 0}


ANDROID = ('Mozilla/5.0 (Linux; Android 13; SM-A135F) AppleWebKit/537.36 '
           '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36')
rf = RequestFactory()


def make_req(ip='192.168.1.20'):
    return rf.post('/api/v1/auth/login/', HTTP_USER_AGENT=ANDROID, REMOTE_ADDR=ip)


def open_(user, device='d1', **kw):
    return sessions.open_session(user, make_req(), device_hash=sessions.hash_device_token(device), **kw)


@pytest.fixture
def admin(db):
    return User.objects.create_user(email='a@passmark.test', password=PW,
                                    first_name='A', last_name='D', role='superadmin')


def with_policy(monkeypatch, **overrides):
    base = runtime_config.sessions()
    monkeypatch.setattr(sessions, 'policy', lambda: {**base, **overrides})


@pytest.mark.django_db
class TestOpenSession:
    def test_creates_row_and_sid_claim(self, user):
        refresh, s = open_(user)
        assert refresh[sessions.SID_CLAIM] == str(s.id)
        assert refresh.access_token[sessions.SID_CLAIM] == str(s.id)
        assert (s.browser, s.os, s.device_type) == ('Chrome', 'Android', 'mobile')
        assert s.ip_address == '192.168.1.20' and s.geo_city == 'School network'
        assert s.refresh_jtis == [refresh['jti']]
        assert s.is_new_device is True
        assert s.device.fingerprint_hash == sessions.hash_device_token('d1')
        assert s.expires_at > timezone.now() + timedelta(days=29)
        assert LoginAttempt.objects.filter(user=user, success=True).count() == 1

    def test_same_device_is_not_new(self, user):
        open_(user)
        _, s2 = open_(user)
        assert s2.is_new_device is False
        assert Device.objects.filter(user=user).count() == 1

    def test_no_device_token_is_unidentified_not_new(self, user):
        _, s = sessions.open_session(user, make_req(), device_hash='')
        assert s.device is None and s.is_new_device is False

    def test_success_resets_failure_counter(self, user):
        user.failed_login_attempts = 3
        user.save(update_fields=['failed_login_attempts'])
        open_(user)
        user.refresh_from_db()
        assert user.failed_login_attempts == 0


class TestHashing:
    def test_hash_device_token_rejects_junk(self):
        for junk in (None, 123, {'a': 1}, ['x'], '', '   ', 'x' * 201):
            assert sessions.hash_device_token(junk) == ''
        h = sessions.hash_device_token('abc')
        assert h == sessions.hash_device_token('abc') and len(h) == 64 and 'abc' not in h

    def test_hash_email_is_case_insensitive_and_opaque(self):
        assert sessions.hash_email('A@X.test') == sessions.hash_email(' a@x.test ')
        assert 'x.test' not in sessions.hash_email('a@x.test')


@pytest.mark.django_db
class TestLimits:
    def test_evicts_least_recently_active(self, user, monkeypatch):
        with_policy(monkeypatch, limit_student=2)
        _, a = open_(user, 'a')
        _, b = open_(user, 'b')
        LoginSession.objects.filter(pk=b.pk).update(last_activity_at=timezone.now() - timedelta(hours=2))
        _, c = open_(user, 'c')
        states = dict(LoginSession.objects.values_list('id', 'status'))
        assert states[a.id] == 'active' and states[c.id] == 'active'
        assert states[b.id] == 'revoked'
        assert LoginSession.objects.get(pk=b.pk).revoke_reason == LoginSession.REASON_LIMIT
        assert not sessions.is_active(b.id)

    def test_zero_is_unlimited(self, user, monkeypatch):
        with_policy(monkeypatch, limit_student=0)
        for d in 'abcdef':
            open_(user, d)
        assert LoginSession.objects.filter(user=user, status='active').count() == 6


@pytest.mark.django_db
class TestStateAndRevoke:
    def test_is_active_garbage(self):
        assert sessions.is_active(None) is False
        assert sessions.is_active('not-a-uuid') is False
        assert sessions.is_active(str(uuid.uuid4())) is False

    def test_revoke_survives_cache_flush(self, user):
        _, s = open_(user)
        assert sessions.is_active(s.id)
        assert sessions.revoke(None, s, reason=LoginSession.REASON_ADMIN, audit=False) is True
        assert not sessions.is_active(s.id)
        cache.clear()
        assert not sessions.is_active(s.id)

    def test_revoke_twice_is_a_no_op(self, user):
        _, s = open_(user)
        sessions.revoke(None, s, reason='admin', audit=False)
        assert sessions.revoke(None, s, reason='admin', audit=False) is False

    def test_revoke_blacklists_refresh(self, user):
        refresh, s = open_(user)
        sessions.revoke(None, s, reason='admin', audit=False)
        with pytest.raises(TokenError):
            RefreshToken(str(refresh))

    def test_revoke_writes_chained_audit_row(self, user, admin):
        _, s = open_(user)
        sessions.revoke(admin, s, reason=LoginSession.REASON_ADMIN, note='lost phone')
        log = AuditLog.objects.get(action='SESSION_REVOKED')
        assert log.request_data['reason'] == 'lost phone'
        assert log.request_data['actor']['id'] == str(admin.id)
        assert log.request_data['target_user'] == str(user.id)
        assert log.chain_seq and log.integrity_hash
        s.refresh_from_db()
        assert s.revoked_by == admin and s.revoke_note == 'lost phone'

    def test_cache_miss_does_not_resurrect_concurrently_revoked_session(self, user, monkeypatch):
        _, s = open_(user)
        stale = LoginSession.objects.get(pk=s.pk)          # still-active snapshot
        cache.delete(sessions.CACHE_PREFIX + str(s.id))    # force the miss path
        real_get = LoginSession.objects.get

        def racing_get(*a, **k):
            sessions.revoke(None, s, reason='admin', audit=False)   # revoke lands mid-load
            return stale

        monkeypatch.setattr(LoginSession.objects, 'get', racing_get)
        sessions.is_active(s.id)
        monkeypatch.setattr(LoginSession.objects, 'get', real_get)
        assert sessions.is_active(s.id) is False           # cache intact: still 'dead'

    def test_idle_expiry(self, user):
        _, s = open_(user)
        LoginSession.objects.filter(pk=s.pk).update(last_activity_at=timezone.now() - timedelta(hours=169))
        cache.delete(sessions.CACHE_PREFIX + str(s.id))
        assert not sessions.is_active(s.id)
        s.refresh_from_db()
        assert s.status == LoginSession.STATUS_EXPIRED

    def test_absolute_expiry(self, user):
        _, s = open_(user)
        LoginSession.objects.filter(pk=s.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        cache.delete(sessions.CACHE_PREFIX + str(s.id))
        assert not sessions.is_active(s.id)

    def test_touch_is_throttled(self, user):
        _, s = open_(user)
        cache.delete(sessions.TOUCH_PREFIX + str(s.id))
        assert sessions.touch(s.id) is True
        assert sessions.touch(s.id) is False

    def test_record_rotation_keeps_last_five(self, user):
        refresh, s = open_(user)
        for i in range(6):
            sessions.record_rotation(s.id, f'j{i}')
        s.refresh_from_db()
        assert s.refresh_jtis == ['j1', 'j2', 'j3', 'j4', 'j5']

    def test_logout(self, user):
        _, s = open_(user)
        assert sessions.logout(s.id) is True
        s.refresh_from_db()
        assert s.status == LoginSession.STATUS_LOGGED_OUT and s.revoke_reason == LoginSession.REASON_LOGOUT
        assert not sessions.is_active(s.id)

    def test_revoke_pushes_socket_close(self, user, monkeypatch):
        sent = []

        class _Layer:
            async def group_send(self, group, message):
                sent.append((group, message))

        monkeypatch.setattr('channels.layers.get_channel_layer', lambda *a, **k: _Layer())
        _, s = open_(user)
        sessions.revoke(None, s, reason='admin', audit=False)
        assert sent == [(f'session.{s.id}', {'type': 'session.revoked'})]


@pytest.mark.django_db
class TestRevokeAllAndDevices:
    def test_revoke_all_keeps_one_and_kills_legacy(self, user):
        legacy = RefreshToken.for_user(user)          # sid-less, issued before this feature
        r1, s1 = open_(user, 'a')
        r2, s2 = open_(user, 'b')
        n = sessions.revoke_all_for_user(None, user, reason=LoginSession.REASON_OTHER_DEVICES,
                                         keep_sid=s2.id, audit=False)
        assert n == 1
        assert not sessions.is_active(s1.id) and sessions.is_active(s2.id)
        RefreshToken(str(r2))                         # still valid
        for dead in (r1, legacy):
            with pytest.raises(TokenError):
                RefreshToken(str(dead))

    def test_revoke_all_audits_once(self, user, admin):
        open_(user, 'a')
        open_(user, 'b')
        assert sessions.revoke_all_for_user(admin, user, reason=LoginSession.REASON_ADMIN_ALL,
                                            note='compromised') == 2
        log = AuditLog.objects.get(action='SESSIONS_REVOKED_ALL')
        assert log.request_data['sessions_revoked'] == 2 and log.request_data['reason'] == 'compromised'

    def test_deactivate_device_then_login_is_new_again(self, user, admin):
        _, s = open_(user, 'd1')
        device = s.device
        assert sessions.deactivate_device(admin, device, note='stolen') == 1
        device.refresh_from_db()
        assert device.deactivated_at and not device.is_trusted and device.deactivated_by == admin
        s.refresh_from_db()
        assert s.status == 'revoked' and s.revoke_reason == LoginSession.REASON_DEVICE
        assert AuditLog.objects.filter(action='DEVICE_DEACTIVATED').count() == 1
        _, s2 = open_(user, 'd1')
        device.refresh_from_db()
        assert s2.is_new_device is True and s2.device_id == device.id and device.deactivated_at is None


@pytest.mark.django_db
class TestStepUp:
    def _mfa(self, user):
        UserMFA.objects.create(user=user, is_enabled=True, secret_enc=b'x')

    def test_new_device_without_mfa_refused_for_mfa_user(self, user):
        self._mfa(user)
        with pytest.raises(sessions.StepUpRequired):
            open_(user, 'new', mfa_used=False)
        assert not LoginSession.objects.exists() and not Device.objects.exists()

    def test_with_mfa_is_fine(self, user):
        self._mfa(user)
        _, s = open_(user, 'new', mfa_used=True)
        assert s.mfa_used is True

    def test_toggle_off(self, user, monkeypatch):
        self._mfa(user)
        with_policy(monkeypatch, new_device_stepup=False)
        open_(user, 'new', mfa_used=False)


@pytest.mark.django_db
class TestPurge:
    def test_purges_old_attempts_and_ended_sessions_and_expires_stale(self, user, settings):
        settings.LOGIN_ATTEMPT_RETENTION_DAYS = 10
        old = timezone.now() - timedelta(days=11)
        LoginAttempt.objects.create(email_hash='x' * 64, success=False, created_at=old)
        _, ended = open_(user, 'a')
        sessions.logout(ended.id)
        LoginSession.objects.filter(pk=ended.pk).update(created_at=old)
        _, stale = open_(user, 'b')
        LoginSession.objects.filter(pk=stale.pk).update(last_activity_at=timezone.now() - timedelta(hours=200))
        out = sessions.purge_old_records()
        assert out == {'attempts': 1, 'sessions': 1, 'expired': 1}
        assert LoginSession.objects.get(pk=stale.pk).status == 'expired'


@pytest.mark.django_db
def test_purge_task_runs(user):
    from apps.accounts.tasks import purge_login_records_task
    assert purge_login_records_task() == {'attempts': 0, 'sessions': 0, 'expired': 0}


@pytest.mark.django_db
def test_stored_outstanding_token_carries_sid(user):
    from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
    refresh, session = open_(user)
    stored = OutstandingToken.objects.get(jti=refresh['jti']).token
    assert RefreshToken(stored)['sid'] == str(session.id)
