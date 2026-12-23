"""Sign-in paths open LoginSessions and record attempts."""
import pyotp
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts import sessions
from apps.accounts.models import LoginAttempt, LoginSession

User = get_user_model()
PW = 'Passw0rd!23'


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user(email='s@passmark.test', password=PW,
                                    first_name='S', last_name='T', role='student')


def login(c, email, password, device='dev-1', **extra):
    return c.post(reverse('token_obtain_pair'),
                  {'email': email, 'password': password, 'device_token': device},
                  format='json', **extra)


def enroll(u):
    from apps.accounts import mfa as mfa_service
    data = mfa_service.start_setup(u, password=PW)
    mfa_service.activate(u, pyotp.TOTP(data['secret']).now())
    u.mfa.refresh_from_db()
    u.mfa.last_used_step = 0
    u.mfa.save(update_fields=['last_used_step'])
    return data['secret']


@pytest.mark.django_db
class TestPasswordLogin:
    def test_opens_session(self, api_client, user):
        r = login(api_client, user.email, PW)
        assert r.status_code == 200 and set(r.data) == {'access', 'refresh'}
        s = LoginSession.objects.get(user=user)
        assert AccessToken(r.data['access'])[sessions.SID_CLAIM] == str(s.id)
        assert s.device.fingerprint_hash == sessions.hash_device_token('dev-1')
        assert LoginAttempt.objects.filter(user=user, success=True).count() == 1

    def test_without_device_token_still_works(self, api_client, user):
        r = api_client.post(reverse('token_obtain_pair'), {'email': user.email, 'password': PW},
                            format='json')
        assert r.status_code == 200
        assert LoginSession.objects.get(user=user).device is None

    def test_bad_password_recorded_and_counted(self, api_client, user):
        r = login(api_client, user.email, 'wrong')
        assert r.status_code == 401
        a = LoginAttempt.objects.get()
        assert a.user == user and not a.success and a.failure_reason == 'bad_credentials'
        user.refresh_from_db()
        assert user.failed_login_attempts == 1

    def test_unknown_email_stored_only_as_hash(self, api_client, db):
        login(api_client, 'nobody@x.test', 'wrong')
        a = LoginAttempt.objects.get()
        assert a.user is None and a.email_hash == sessions.hash_email('nobody@x.test')

    def test_lockout_after_five_and_no_oracle(self, api_client, user):
        for _ in range(5):
            wrong = login(api_client, user.email, 'wrong')
        user.refresh_from_db()
        assert user.is_locked
        right = login(api_client, user.email, PW)
        assert right.status_code == wrong.status_code == 401
        assert right.data['detail'] == wrong.data['detail']
        assert LoginAttempt.objects.filter(failure_reason='locked').count() == 1
        assert not LoginSession.objects.exists()

    def test_locked_attempt_still_pays_a_password_hash(self, api_client, user, monkeypatch):
        from django.contrib.auth.base_user import AbstractBaseUser
        for _ in range(5):
            login(api_client, user.email, 'wrong')
        calls = []
        real = AbstractBaseUser.set_password

        def spy(self, raw):
            calls.append(raw)
            return real(self, raw)

        monkeypatch.setattr(AbstractBaseUser, 'set_password', spy)
        assert login(api_client, user.email, PW).status_code == 401
        assert calls == [PW]

    def test_expired_lock_resets_counter(self, api_client, user):
        user.failed_login_attempts = 5
        user.locked_until = timezone.now() - timedelta(minutes=1)
        user.save(update_fields=['failed_login_attempts', 'locked_until'])
        login(api_client, user.email, 'wrong')
        user.refresh_from_db()
        assert user.failed_login_attempts == 1 and not user.is_locked

    def test_inactive_user_reason(self, api_client, user):
        user.is_active = False
        user.save(update_fields=['is_active'])
        assert login(api_client, user.email, PW).status_code == 401
        assert LoginAttempt.objects.get().failure_reason == 'inactive'

    def test_ip_from_trusted_proxy(self, api_client, user, settings):
        settings.TRUSTED_PROXY_COUNT = 1
        login(api_client, user.email, PW, HTTP_X_FORWARDED_FOR='6.6.6.6, 41.77.1.2')
        assert LoginSession.objects.get(user=user).ip_address == '41.77.1.2'

    def test_non_string_device_token_is_ignored(self, api_client, user):
        r = api_client.post(reverse('token_obtain_pair'),
                            {'email': user.email, 'password': PW, 'device_token': {'x': 1}},
                            format='json')
        assert r.status_code == 200


@pytest.mark.django_db
class TestMfaLogin:
    def test_verify_opens_session_on_the_challenged_device(self, api_client, user):
        secret = enroll(user)
        ch = login(api_client, user.email, PW)
        assert ch.data['mfa_required'] is True and not LoginSession.objects.exists()
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': ch.data['mfa_token'], 'otp': pyotp.TOTP(secret).now()},
                            format='json')
        assert r.status_code == 200
        s = LoginSession.objects.get(user=user)
        assert s.mfa_used is True
        assert s.device.fingerprint_hash == sessions.hash_device_token('dev-1')
        assert AccessToken(r.data['access'])[sessions.SID_CLAIM] == str(s.id)

    def test_wrong_code_recorded(self, api_client, user):
        enroll(user)
        ch = login(api_client, user.email, PW)
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': ch.data['mfa_token'], 'otp': '000000'}, format='json')
        assert r.status_code == 400
        assert LoginAttempt.objects.filter(user=user, failure_reason='mfa_failed').count() == 1


@pytest.mark.django_db
class TestRegister:
    def test_register_opens_session(self, api_client):
        r = api_client.post('/api/v1/auth/register/',
                            {'email': 'new@passmark.test', 'password': 'Sup3r-secret!',
                             'first_name': 'N', 'last_name': 'U', 'device_token': 'dev-9',
                             'accept_terms': True},
                            format='json')
        assert r.status_code == 201
        u = User.objects.get(email='new@passmark.test')
        s = LoginSession.objects.get(user=u)
        assert AccessToken(r.data['access'])[sessions.SID_CLAIM] == str(s.id)


@pytest.mark.django_db
class TestLockoutRace:
    def test_stale_copies_both_count(self, user):
        a = User.objects.get(pk=user.pk)
        b = User.objects.get(pk=user.pk)
        a.record_failed_login()
        b.record_failed_login()
        assert User.objects.get(pk=user.pk).failed_login_attempts == 2

    def test_five_stale_copies_lock(self, user):
        copies = [User.objects.get(pk=user.pk) for _ in range(5)]
        for c in copies:
            c.record_failed_login()
        fresh = User.objects.get(pk=user.pk)
        assert fresh.failed_login_attempts == 5
        assert fresh.is_locked
