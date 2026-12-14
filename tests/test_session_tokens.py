"""Refresh, logout, password change and suspend respect LoginSessions."""
import pyotp
import pytest
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import sessions
from apps.accounts.models import LoginSession

User = get_user_model()
PW = 'Passw0rd!23'
ME = '/api/v1/users/me/'


@pytest.fixture
def user(db):
    return User.objects.create_user(email='s@passmark.test', password=PW,
                                    first_name='S', last_name='T', role='student')


def login(user, device='dev-1'):
    r = APIClient().post(reverse('token_obtain_pair'),
                         {'email': user.email, 'password': PW, 'device_token': device}, format='json')
    assert r.status_code == 200, r.data
    return r.data


def bearer(access):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
    return c


def refresh(token, **extra):
    return APIClient().post(reverse('token_refresh'), {'refresh': token, **extra}, format='json')


@pytest.mark.django_db
class TestRefresh:
    def test_refresh_rotates_and_keeps_sid(self, user):
        t = login(user)
        s = LoginSession.objects.get(user=user)
        r = refresh(t['refresh'])
        assert r.status_code == 200 and {'access', 'refresh'} <= set(r.data)
        new = RefreshToken(r.data['refresh'])
        assert new[sessions.SID_CLAIM] == str(s.id)
        s.refresh_from_db()
        assert new['jti'] in s.refresh_jtis
        # the old one was blacklisted by rotation: clients must store the new one
        assert refresh(t['refresh']).status_code == 401
        assert refresh(r.data['refresh']).status_code == 200

    def test_refresh_of_revoked_session_is_401(self, user):
        t = login(user)
        sessions.revoke(None, LoginSession.objects.get(user=user), reason='admin', audit=False)
        assert refresh(t['refresh']).status_code == 401

    def test_refresh_after_absolute_expiry_is_401(self, user):
        t = login(user)
        s = LoginSession.objects.get(user=user)
        LoginSession.objects.filter(pk=s.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        cache.delete(sessions.CACHE_PREFIX + str(s.id))
        assert refresh(t['refresh']).status_code == 401
        s.refresh_from_db()
        assert s.status == 'expired'

    def test_legacy_refresh_migrates(self, user):
        legacy = RefreshToken.for_user(user)
        r = refresh(str(legacy), device_token='dev-9')
        assert r.status_code == 200
        s = LoginSession.objects.get(user=user)
        assert RefreshToken(r.data['refresh'])[sessions.SID_CLAIM] == str(s.id)
        assert s.device.fingerprint_hash == sessions.hash_device_token('dev-9')
        assert refresh(str(legacy)).status_code == 401      # blacklisted on migration

    def test_legacy_refresh_for_mfa_user_migrates_without_stepup(self, user):
        from apps.accounts import mfa as mfa_service
        data = mfa_service.start_setup(user, password=PW)
        mfa_service.activate(user, pyotp.TOTP(data['secret']).now())
        legacy = RefreshToken.for_user(user)
        r = refresh(str(legacy), device_token='brand-new')
        assert r.status_code == 200
        assert LoginSession.objects.get(user=user).mfa_used is True

    def test_legacy_refresh_of_inactive_user_refused(self, user):
        legacy = RefreshToken.for_user(user)
        user.is_active = False
        user.save(update_fields=['is_active'])
        assert refresh(str(legacy)).status_code == 401
        assert not LoginSession.objects.exists()


@pytest.mark.django_db
class TestLogout:
    def test_logout_ends_session(self, user):
        t = login(user)
        c = bearer(t['access'])
        assert c.post(reverse('token_blacklist'), {'refresh': t['refresh']}, format='json').status_code == 200
        s = LoginSession.objects.get(user=user)
        assert s.status == 'logged_out'
        assert c.get(ME).status_code == 401
        assert refresh(t['refresh']).status_code == 401


@pytest.mark.django_db
class TestPasswordAndSuspend:
    def test_change_password_signs_out_other_sessions(self, user):
        login(user, 'a')
        t2 = login(user, 'b')
        r = bearer(t2['access']).post('/api/v1/users/change_password/', {
            'old_password': PW, 'new_password': 'N3w-passw0rd!', 'new_password_confirm': 'N3w-passw0rd!',
        }, format='json')
        assert r.status_code == 200
        by_status = dict(LoginSession.objects.values_list('device__fingerprint_hash', 'status'))
        assert by_status[sessions.hash_device_token('a')] == 'revoked'
        assert by_status[sessions.hash_device_token('b')] == 'active'
        assert LoginSession.objects.get(status='revoked').revoke_reason == 'password_change'
        assert bearer(t2['access']).get(ME).status_code == 200

    def test_admin_suspend_kills_live_access_token(self, user):
        boss = User.objects.create_user(email='boss@passmark.test', password=PW,
                                        first_name='B', last_name='S', role='superadmin')
        t = login(user)
        admin = APIClient()
        admin.force_authenticate(boss)
        r = admin.post(f'/api/v1/user-admin/{user.pk}/suspend/', {'reason': 'abuse'}, format='json')
        assert r.status_code == 200
        assert bearer(t['access']).get(ME).status_code == 401
        assert LoginSession.objects.get(user=user).revoke_reason == 'suspend'


def test_audit_redacts_refresh_and_access_bodies():
    from apps.accounts.middleware import AuditLogMiddleware
    mw = AuditLogMiddleware(lambda r: None)
    out = mw._redact({'refresh': 'x', 'access': 'y', 'keep': 'z'})
    assert out == {'refresh': '[redacted]', 'access': '[redacted]', 'keep': 'z'}
