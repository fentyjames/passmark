"""Tests for the offline-first Forgot Password flow (Admin request + MFA self-service)."""
from datetime import timedelta
import pyotp
import pytest
from django.contrib.auth.models import Permission
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import mfa as mfa_service
from apps.accounts import sessions, user_admin
from apps.accounts.models import AuditLog, LoginSession, Organization, User
from apps.notifications.models import Notification

PW = 'InitPass!234'
NEW_PW = 'N3w!Passphrase99'


def grant(user, codename):
    perm = Permission.objects.get(content_type__app_label='accounts', codename=codename)
    user.user_permissions.add(perm)


def enroll_mfa(u, password=PW):
    data = mfa_service.start_setup(u, password=password)
    secret = data['secret']
    codes = mfa_service.activate(u, pyotp.TOTP(secret).now())
    u.mfa.refresh_from_db()
    u.mfa.last_used_step = 0
    u.mfa.save(update_fields=['last_used_step'])
    return secret, codes


@pytest.fixture
def org_a(db):
    return Organization.objects.create(name='Fourah Bay College', slug='fbc')


@pytest.fixture
def org_b(db):
    return Organization.objects.create(name='Njala University', slug='njala')


@pytest.fixture
def superadmin(db):
    return User.objects.create_user(
        email='sa@passmark.online', password=PW, first_name='Super', last_name='Admin',
        role=User.ROLE_SUPERADMIN, status=User.STATUS_ACTIVE, is_staff=True, is_superuser=True,
    )


@pytest.fixture
def admin_a_lifecycle(db, org_a):
    u = User.objects.create_user(
        email='admin-a@passmark.online', password=PW, first_name='Aminata', last_name='Kamara',
        role=User.ROLE_ADMIN, status=User.STATUS_ACTIVE, organization=org_a,
    )
    grant(u, 'useradmin_lifecycle')
    return u


@pytest.fixture
def admin_a_readonly(db, org_a):
    return User.objects.create_user(
        email='admin-ro@passmark.online', password=PW, first_name='Read', last_name='Only',
        role=User.ROLE_ADMIN, status=User.STATUS_ACTIVE, organization=org_a,
    )


@pytest.fixture
def admin_b_lifecycle(db, org_b):
    u = User.objects.create_user(
        email='admin-b@passmark.online', password=PW, first_name='Binta', last_name='Sesay',
        role=User.ROLE_ADMIN, status=User.STATUS_ACTIVE, organization=org_b,
    )
    grant(u, 'useradmin_lifecycle')
    return u


@pytest.fixture
def student_a(db, org_a):
    return User.objects.create_user(
        email='student-a@passmark.online', password=PW, first_name='Sorie', last_name='Conteh',
        role=User.ROLE_STUDENT, status=User.STATUS_ACTIVE, organization=org_a,
    )


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
class TestPasswordResetRequest:
    URL = '/api/v1/auth/password-reset/request/'

    def test_request_marks_user_audits_and_notifies_scoped_lifecycle_admins(
        self, superadmin, admin_a_lifecycle, admin_a_readonly, admin_b_lifecycle, student_a
    ):
        anon = APIClient()
        res = anon.post(self.URL, {
            'email': '  STUDENT-A@passmark.online ',
            'note': 'Year 2 CS · ID FBC-204',
        }, format='json')
        assert res.status_code == 200
        assert 'detail' in res.json()

        student_a.refresh_from_db()
        assert student_a.metadata.get('password_reset_requested_at')
        assert student_a.metadata.get('password_reset_note') == 'Year 2 CS · ID FBC-204'

        log = AuditLog.objects.filter(
            action='USER_PASSWORD_RESET_REQUESTED', resource_id=str(student_a.pk)
        ).first()
        assert log is not None and log.chain_seq is not None

        recipients = set(
            Notification.objects.filter(related_object_type='password_reset_request')
            .values_list('recipient_id', flat=True)
        )
        assert recipients == {superadmin.id, admin_a_lifecycle.id}
        note = Notification.objects.get(recipient=admin_a_lifecycle)
        assert f'/admin-tools/users/{student_a.pk}/' in note.action_url

    def test_request_is_uniform_for_unknown_suspended_or_anonymised_accounts(
        self, superadmin, student_a
    ):
        anon = APIClient()
        ok_res = anon.post(self.URL, {'email': student_a.email}, format='json')
        unknown_res = anon.post(self.URL, {'email': 'nobody@passmark.online'}, format='json')
        assert ok_res.status_code == 200
        assert unknown_res.status_code == 200
        assert ok_res.json() == unknown_res.json()

        # Suspended account does not emit admin notifications or set metadata
        Notification.objects.all().delete()
        student_a.metadata = {}
        student_a.status = User.STATUS_SUSPENDED
        student_a.is_active = False
        student_a.save()
        susp_res = anon.post(self.URL, {'email': student_a.email}, format='json')
        assert susp_res.status_code == 200
        assert susp_res.json() == ok_res.json()
        student_a.refresh_from_db()
        assert not student_a.metadata.get('password_reset_requested_at')
        assert Notification.objects.count() == 0

    def test_request_sends_email_when_non_dummy_backend_configured(
        self, settings, student_a
    ):
        settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
        mail.outbox.clear()
        anon = APIClient()
        res = anon.post(self.URL, {'email': student_a.email}, format='json')
        assert res.status_code == 200
        assert len(mail.outbox) == 1
        assert student_a.email in mail.outbox[0].to
        assert '/reset-password/' in mail.outbox[0].body

    def test_admin_console_exposes_and_filters_reset_requested_and_clears_on_resolution(
        self, superadmin, student_a
    ):
        anon = APIClient()
        anon.post(self.URL, {'email': student_a.email, 'note': 'Forgot in lab'}, format='json')

        sa = client_for(superadmin)
        listed = sa.get('/api/v1/user-admin/?status=reset_requested').json()
        assert listed['count'] == 1
        assert listed['results'][0]['id'] == str(student_a.pk)
        assert listed['results'][0]['password_reset_requested_at'] is not None

        detail = sa.get(f'/api/v1/user-admin/{student_a.pk}/').json()
        assert detail['password_reset_requested_at'] is not None
        assert detail['password_reset_note'] == 'Forgot in lab'

        # Issuing a reset link clears the pending request flag
        sa.post(f'/api/v1/user-admin/{student_a.pk}/reset-password/')
        student_a.refresh_from_db()
        assert not student_a.metadata.get('password_reset_requested_at')
        assert not student_a.metadata.get('password_reset_note')
        assert sa.get('/api/v1/user-admin/?status=reset_requested').json()['count'] == 0

        # Request again, then sign in -> signing in also clears the pending flag
        anon.post(self.URL, {'email': student_a.email, 'note': 'Never mind, remembered'}, format='json')
        student_a.refresh_from_db()
        assert student_a.metadata.get('password_reset_requested_at')
        login_res = anon.post('/api/v1/auth/login/', {'email': student_a.email, 'password': PW}, format='json')
        assert login_res.status_code == 200
        student_a.refresh_from_db()
        assert not student_a.metadata.get('password_reset_requested_at')


@pytest.mark.django_db
class TestPasswordResetMFA:
    URL = '/api/v1/auth/password-reset/mfa/'

    def test_reset_with_totp_updates_password_unlocks_and_revokes_sessions(
        self, rf, student_a
    ):
        secret, _ = enroll_mfa(student_a)
        req = rf.post('/api/v1/auth/login/')
        sessions.open_session(student_a, req, mfa_used=True)
        assert LoginSession.objects.filter(user=student_a, status=LoginSession.STATUS_ACTIVE).count() == 1

        # Simulate lockout + pending reset request
        student_a.failed_login_attempts = 5
        student_a.locked_until = timezone.now() + timedelta(minutes=25)
        student_a.metadata = {'password_reset_requested_at': timezone.now().isoformat()}
        student_a.save()

        anon = APIClient()
        res = anon.post(self.URL, {
            'email': student_a.email,
            'otp': pyotp.TOTP(secret).now(),
            'new_password': NEW_PW,
            'new_password_confirm': NEW_PW,
        }, format='json')
        assert res.status_code == 200

        student_a.refresh_from_db()
        assert student_a.check_password(NEW_PW)
        assert not student_a.is_locked and student_a.failed_login_attempts == 0
        assert not student_a.metadata.get('password_reset_requested_at')
        assert LoginSession.objects.filter(user=student_a, status=LoginSession.STATUS_ACTIVE).count() == 0
        assert AuditLog.objects.filter(
            action='USER_PASSWORD_RESET_COMPLETED', resource_id=str(student_a.pk)
        ).exists()

    def test_reset_with_recovery_code_is_single_use(self, student_a):
        _, codes = enroll_mfa(student_a)
        anon = APIClient()
        # A rejected weak password must NOT burn the single-use recovery code
        weak_res = anon.post(self.URL, {
            'email': student_a.email,
            'recovery_code': codes[0],
            'new_password': '12345678',
            'new_password_confirm': '12345678',
        }, format='json')
        assert weak_res.status_code == 400

        res = anon.post(self.URL, {
            'email': student_a.email,
            'recovery_code': codes[0],
            'new_password': NEW_PW,
            'new_password_confirm': NEW_PW,
        }, format='json')
        assert res.status_code == 200
        student_a.refresh_from_db()
        assert student_a.check_password(NEW_PW)

        # Reusing the same recovery code fails
        res2 = anon.post(self.URL, {
            'email': student_a.email,
            'recovery_code': codes[0],
            'new_password': 'An0ther!Pass99',
            'new_password_confirm': 'An0ther!Pass99',
        }, format='json')
        assert res2.status_code == 400

    def test_reset_mfa_uniform_rejection_and_lockout(self, student_a):
        anon = APIClient()
        # User without MFA vs unknown email -> identical 400 response
        r_no_mfa = anon.post(self.URL, {
            'email': student_a.email, 'otp': '123456',
            'new_password': NEW_PW, 'new_password_confirm': NEW_PW,
        }, format='json')
        r_unknown = anon.post(self.URL, {
            'email': 'unknown@passmark.online', 'otp': '123456',
            'new_password': NEW_PW, 'new_password_confirm': NEW_PW,
        }, format='json')
        assert r_no_mfa.status_code == 400
        assert r_unknown.status_code == 400
        assert r_no_mfa.json() == r_unknown.json()

        # Enroll MFA and test wrong OTP + weak password + MFA lockout
        secret, _ = enroll_mfa(student_a)
        r_bad_otp = anon.post(self.URL, {
            'email': student_a.email, 'otp': '000000',
            'new_password': NEW_PW, 'new_password_confirm': NEW_PW,
        }, format='json')
        assert r_bad_otp.status_code == 400
        assert r_bad_otp.json() == r_unknown.json()

        student_a.mfa.refresh_from_db()
        student_a.mfa.last_used_step = 0
        student_a.mfa.save(update_fields=['last_used_step'])
        r_weak = anon.post(self.URL, {
            'email': student_a.email, 'otp': pyotp.TOTP(secret).now(),
            'new_password': '12345678', 'new_password_confirm': '12345678',
        }, format='json')
        assert r_weak.status_code == 400

        # MFA locked -> 429
        student_a.mfa.refresh_from_db()
        student_a.mfa.locked_until = timezone.now() + timedelta(minutes=5)
        student_a.mfa.save(update_fields=['locked_until'])
        r_locked = anon.post(self.URL, {
            'email': student_a.email, 'otp': pyotp.TOTP(secret).now(),
            'new_password': NEW_PW, 'new_password_confirm': NEW_PW,
        }, format='json')
        assert r_locked.status_code == 429


@pytest.mark.django_db
class TestLoginForgotUI:
    def test_login_page_has_working_forgot_password_flow(self, client):
        res = client.get('/login/')
        assert res.status_code == 200
        html = res.content.decode('utf-8')
        assert 'href="#"' not in html
        assert '/api/v1/auth/password-reset/request/' in html
        assert '/api/v1/auth/password-reset/mfa/' in html
        assert "stage === 'forgot'" in html or 'openForgot' in html

    def test_login_page_has_remember_password_control(self, client):
        res = client.get('/login/')
        assert res.status_code == 200
        html = res.content.decode('utf-8')
        assert 'id="login-remember"' in html
        assert 'for="login-remember"' in html
        assert 'al-remember-email' in html
        assert 'PasswordCredential' in html
        assert 'remember_me' in html

    def test_login_remember_me_controls_session_lifetime(self, student_a):
        anon = APIClient()
        now = timezone.now()

        # remember_me=True -> full max_lifetime_days (default 30d)
        r_long = anon.post('/api/v1/auth/login/', {
            'email': student_a.email, 'password': PW, 'remember_me': True,
        }, format='json')
        assert r_long.status_code == 200
        s_long = LoginSession.objects.filter(user=student_a).latest('created_at')
        assert s_long.expires_at > now + timedelta(days=2)

        # remember_me=False -> clamped to idle_timeout_hours (default 12h)
        r_short = anon.post('/api/v1/auth/login/', {
            'email': student_a.email, 'password': PW, 'remember_me': False,
        }, format='json')
        assert r_short.status_code == 200
        s_short = LoginSession.objects.filter(user=student_a).exclude(pk=s_long.pk).latest('created_at')
        assert s_short.expires_at <= timezone.now() + timedelta(hours=25)
        assert s_short.expires_at < s_long.expires_at
