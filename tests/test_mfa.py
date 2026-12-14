"""MFA / TOTP tests for PassMark Online."""
import time
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.core.signing import TimestampSigner
from django.test import Client
from django.urls import reverse
from rest_framework.test import APIClient

User = get_user_model()
PW = 'Passw0rd!23'


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        email='u@passmark.test', password=PW,
        first_name='U', last_name='Ser', role='student',
    )


def totp_now(secret):
    import pyotp
    return pyotp.TOTP(secret).now()


def enroll(u):
    """Fully enable MFA for `u`; return (secret, [recovery_codes])."""
    from apps.accounts import mfa as mfa_service
    data = mfa_service.start_setup(u, password=PW)
    codes = mfa_service.activate(u, totp_now(data['secret']))
    u.mfa.refresh_from_db()
    u.mfa.last_used_step = 0          # let tests verify a code immediately
    u.mfa.save(update_fields=['last_used_step'])
    return data['secret'], codes


@pytest.mark.django_db
class TestMFAModels:
    def test_no_row_means_getattr_none(self, user):
        assert getattr(user, 'mfa', None) is None

    def test_usermfa_defaults_and_is_locked(self, user):
        from apps.accounts.models import UserMFA
        m = UserMFA.objects.create(user=user, secret_enc=b'x')
        assert m.is_enabled is False
        assert m.failure_count == 0
        assert m.last_used_step == 0
        assert m.is_locked is False
        assert user.mfa == m

    def test_recovery_code_model(self, user):
        from apps.accounts.models import MFARecoveryCode
        import uuid
        r = MFARecoveryCode.objects.create(user=user, code_hash='a' * 64, batch_id=uuid.uuid4())
        assert r.used_at is None
        assert user.mfa_recovery_codes.count() == 1


@pytest.mark.django_db
class TestMFACore:
    def test_generate_secret_is_base32(self):
        from apps.accounts import mfa as m
        s = m.generate_secret()
        assert len(s) >= 16
        assert set(s) <= set('ABCDEFGHIJKLMNOPQRSTUVWXYZ234567')

    def test_provisioning_uri_and_qr(self):
        from apps.accounts import mfa as m
        s = m.generate_secret()
        uri = m.provisioning_uri(s, 'a@b.test')
        assert uri.startswith('otpauth://totp/')
        assert 'issuer=PassMark Online' in uri.replace('%20', ' ').replace('+', ' ')
        assert m.qr_data_uri(uri).startswith('data:image/png;base64,')

    def test_secret_encryption_round_trip(self):
        from apps.accounts import mfa as m
        s = m.generate_secret()
        blob = m._encrypt_secret(s)
        assert isinstance(blob, (bytes, bytearray))
        assert s.encode() not in bytes(blob)
        assert m._decrypt_secret(blob) == s

    def test_start_setup_requires_password(self, user):
        from apps.accounts import mfa as m
        with pytest.raises(m.MFAError):
            m.start_setup(user, password='wrong')

    def test_start_setup_creates_pending_row(self, user):
        from apps.accounts import mfa as m
        data = m.start_setup(user, password=PW)
        assert set(data) == {'secret', 'otpauth_uri', 'qr_data_uri', 'manual_key'}
        user.refresh_from_db()
        assert user.mfa.is_enabled is False
        assert user.mfa.confirmed_at is None

    def test_activate_rejects_bad_code_and_stays_disabled(self, user):
        from apps.accounts import mfa as m
        m.start_setup(user, password=PW)
        with pytest.raises(m.MFAError):
            m.activate(user, '000000')
        user.refresh_from_db()
        assert user.mfa.is_enabled is False

    def test_activate_enables_and_returns_ten_codes(self, user):
        from apps.accounts import mfa as m
        data = m.start_setup(user, password=PW)
        codes = m.activate(user, totp_now(data['secret']))
        assert len(codes) == 10
        user.refresh_from_db()
        assert user.mfa.is_enabled is True
        assert user.mfa.confirmed_at is not None
        from apps.accounts.models import MFARecoveryCode
        assert MFARecoveryCode.objects.filter(user=user, used_at__isnull=True).count() == 10

    def test_start_setup_blocked_when_already_enabled(self, user):
        from apps.accounts import mfa as m
        data = m.start_setup(user, password=PW)
        m.activate(user, totp_now(data['secret']))
        with pytest.raises(m.MFAError):
            m.start_setup(user, password=PW)

    def test_verify_totp_accepts_valid_and_rejects_replay(self, user):
        from apps.accounts import mfa as m
        secret, _ = enroll(user)
        code = totp_now(secret)
        assert m.verify_totp(user.mfa, code) is True
        user.mfa.refresh_from_db()
        assert m.verify_totp(user.mfa, code) is False      # same timestep → replay

    def test_verify_totp_bad_code_counts_failure(self, user):
        from apps.accounts import mfa as m
        enroll(user)
        assert m.verify_totp(user.mfa, '000000') is False
        user.mfa.refresh_from_db()
        assert user.mfa.failure_count == 1

    def test_verify_totp_locks_after_max_attempts(self, user):
        from apps.accounts import mfa as m
        enroll(user)
        for _ in range(5):
            m.verify_totp(user.mfa, '000000')
            user.mfa.refresh_from_db()
        assert user.mfa.is_locked is True
        with pytest.raises(m.MFALocked):
            m.verify_totp(user.mfa, '000000')

    def test_verify_recovery_code_single_use(self, user):
        from apps.accounts import mfa as m
        _, codes = enroll(user)
        assert m.verify_recovery_code(user, codes[0]) is True
        assert m.verify_recovery_code(user, codes[0]) is False   # already used
        assert m.verify_recovery_code(user, 'zzzzz-zzzzz') is False

    def test_disable_wipes_state(self, user):
        from apps.accounts import mfa as m
        from apps.accounts.models import UserMFA, MFARecoveryCode
        enroll(user)
        m.disable(user)
        assert not UserMFA.objects.filter(user=user).exists()
        assert not MFARecoveryCode.objects.filter(user=user).exists()

    def test_regenerate_invalidates_old_batch(self, user):
        from apps.accounts import mfa as m
        _, old = enroll(user)
        new = m.regenerate_recovery_codes(user)
        assert set(old).isdisjoint(new)
        assert m.verify_recovery_code(user, old[0]) is False
        assert m.verify_recovery_code(user, new[0]) is True

    def test_verify_code_routes_6digit_shape_to_totp(self, user):
        from apps.accounts import mfa as m
        secret, _ = enroll(user)
        assert m.verify_code(user, user.mfa, totp_now(secret)) is True

    def test_verify_code_wrong_totp_shape_increments_once(self, user):
        from apps.accounts import mfa as m
        enroll(user)
        assert m.verify_code(user, user.mfa, '000000') is False
        user.mfa.refresh_from_db()
        assert user.mfa.failure_count == 1

    def test_verify_code_routes_recovery_shape_to_recovery(self, user):
        from apps.accounts import mfa as m
        _, codes = enroll(user)
        assert m.verify_code(user, user.mfa, codes[0]) is True
        assert m.verify_code(user, user.mfa, codes[0]) is False   # already used

    def test_status_shape(self, user):
        from apps.accounts import mfa as m
        assert m.status(user) == {'enabled': False, 'confirmed_at': None,
                                  'recovery_codes_remaining': 0}
        enroll(user)
        st = m.status(user)
        assert st['enabled'] is True and st['recovery_codes_remaining'] == 10


@pytest.mark.django_db
class TestMFALogin:
    def test_login_without_mfa_unchanged(self, api_client, user):
        r = api_client.post(reverse('token_obtain_pair'),
                            {'email': user.email, 'password': PW}, format='json')
        assert r.status_code == 200
        assert 'access' in r.data and 'refresh' in r.data
        assert 'mfa_required' not in r.data

    def test_login_with_mfa_returns_challenge_not_tokens(self, api_client, user):
        enroll(user)
        r = api_client.post(reverse('token_obtain_pair'),
                            {'email': user.email, 'password': PW}, format='json')
        assert r.status_code == 200
        assert r.data.get('mfa_required') is True
        assert r.data.get('mfa_token')
        assert 'access' not in r.data

    def test_verify_valid_otp_returns_tokens(self, api_client, user):
        secret, _ = enroll(user)
        ch = api_client.post(reverse('token_obtain_pair'),
                             {'email': user.email, 'password': PW}, format='json')
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': ch.data['mfa_token'], 'otp': totp_now(secret)},
                            format='json')
        assert r.status_code == 200
        assert 'access' in r.data and 'refresh' in r.data
        me = api_client.get(reverse('user-me'),
                            HTTP_AUTHORIZATION='Bearer ' + r.data['access'])
        assert me.status_code == 200

    def test_verify_with_recovery_code(self, api_client, user):
        _, codes = enroll(user)
        ch = api_client.post(reverse('token_obtain_pair'),
                             {'email': user.email, 'password': PW}, format='json')
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': ch.data['mfa_token'], 'recovery_code': codes[0]},
                            format='json')
        assert r.status_code == 200 and 'access' in r.data

    def test_verify_bad_otp(self, api_client, user):
        enroll(user)
        ch = api_client.post(reverse('token_obtain_pair'),
                             {'email': user.email, 'password': PW}, format='json')
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': ch.data['mfa_token'], 'otp': '000000'}, format='json')
        assert r.status_code == 400
        assert r.data['error_type'] == 'mfa_invalid'

    def test_verify_tampered_token(self, api_client, user):
        enroll(user)
        ch = api_client.post(reverse('token_obtain_pair'),
                             {'email': user.email, 'password': PW}, format='json')
        bad = ch.data['mfa_token'][:-2] + ('aa' if ch.data['mfa_token'][-2:] != 'aa' else 'bb')
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': bad, 'otp': '123456'}, format='json')
        assert r.status_code == 400 and r.data['error_type'] == 'mfa_challenge_invalid'

    def test_verify_expired_token(self, api_client, user):
        enroll(user)
        old = time.time() - (60 * 60)
        with mock.patch('time.time', return_value=old):
            stale = TimestampSigner(salt='accounts.mfa.login').sign_object(
                {'uid': str(user.id), 'purpose': 'mfa_login'})
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': stale, 'otp': '123456'}, format='json')
        assert r.status_code == 400 and r.data['error_type'] == 'mfa_challenge_invalid'

    def test_verify_requires_exactly_one_code(self, api_client, user):
        enroll(user)
        ch = api_client.post(reverse('token_obtain_pair'),
                             {'email': user.email, 'password': PW}, format='json')
        r = api_client.post(reverse('mfa-login-verify'),
                            {'mfa_token': ch.data['mfa_token']}, format='json')
        assert r.status_code == 400

    def test_direct_api_access_still_needs_token(self, api_client, user):
        enroll(user)
        assert api_client.get(reverse('user-me')).status_code == 401


@pytest.mark.django_db
class TestMFAManagement:
    def auth(self, api_client, user):
        api_client.force_authenticate(user=user)
        return api_client

    def test_status_starts_disabled(self, api_client, user):
        c = self.auth(api_client, user)
        r = c.get(reverse('mfa-status'))
        assert r.status_code == 200 and r.data['enabled'] is False

    def test_setup_requires_password(self, api_client, user):
        c = self.auth(api_client, user)
        assert c.post(reverse('mfa-setup'), {'password': 'nope'}, format='json').status_code == 400

    def test_setup_returns_qr_and_secret_then_activate(self, api_client, user):
        c = self.auth(api_client, user)
        s = c.post(reverse('mfa-setup'), {'password': PW}, format='json')
        assert s.status_code == 200
        assert s.data['otpauth_uri'].startswith('otpauth://totp/')
        assert s.data['qr_data_uri'].startswith('data:image/png;base64,')
        user.refresh_from_db()
        assert user.mfa.is_enabled is False
        bad = c.post(reverse('mfa-activate'), {'otp': '000000'}, format='json')
        assert bad.status_code == 400
        a = c.post(reverse('mfa-activate'), {'otp': totp_now(s.data['secret'])}, format='json')
        assert a.status_code == 200 and len(a.data['recovery_codes']) == 10
        user.refresh_from_db()
        assert user.mfa.is_enabled is True

    def test_setup_blocked_when_enabled(self, api_client, user):
        enroll(user)
        c = self.auth(api_client, user)
        assert c.post(reverse('mfa-setup'), {'password': PW}, format='json').status_code == 400

    def test_status_never_leaks_secret(self, api_client, user):
        secret, _ = enroll(user)
        c = self.auth(api_client, user)
        assert secret not in str(c.get(reverse('mfa-status')).data)

    def test_disable_requires_password_and_code(self, api_client, user):
        secret, _ = enroll(user)
        c = self.auth(api_client, user)
        assert c.post(reverse('mfa-disable'),
                      {'password': 'nope', 'otp': totp_now(secret)}, format='json').status_code == 400
        user.mfa.refresh_from_db(); user.mfa.last_used_step = 0
        user.mfa.save(update_fields=['last_used_step'])
        assert c.post(reverse('mfa-disable'),
                      {'password': PW, 'otp': '000000'}, format='json').status_code == 400
        user.mfa.refresh_from_db(); user.mfa.last_used_step = 0
        user.mfa.save(update_fields=['last_used_step'])
        ok = c.post(reverse('mfa-disable'),
                    {'password': PW, 'otp': totp_now(secret)}, format='json')
        assert ok.status_code == 200 and ok.data['enabled'] is False
        user.refresh_from_db()
        assert getattr(user, 'mfa', None) is None

    def test_disable_accepts_recovery_code(self, api_client, user):
        _, codes = enroll(user)
        c = self.auth(api_client, user)
        r = c.post(reverse('mfa-disable'), {'password': PW, 'otp': codes[0]}, format='json')
        assert r.status_code == 200

    def test_disable_three_wrong_totp_attempts_count_once_each(self, api_client, user):
        secret, _ = enroll(user)
        c = self.auth(api_client, user)
        for _ in range(3):
            r = c.post(reverse('mfa-disable'),
                      {'password': PW, 'otp': '000000'}, format='json')
            assert r.status_code == 400
        user.mfa.refresh_from_db()
        assert user.mfa.failure_count == 3
        assert user.mfa.is_locked is False   # MFA_MAX_ATTEMPTS is 5

    def test_regenerate_requires_password_and_rotates(self, api_client, user):
        _, old = enroll(user)
        c = self.auth(api_client, user)
        assert c.post(reverse('mfa-recovery-regenerate'),
                      {'password': 'nope'}, format='json').status_code == 400
        r = c.post(reverse('mfa-recovery-regenerate'), {'password': PW}, format='json')
        assert r.status_code == 200 and len(r.data['recovery_codes']) == 10
        assert set(old).isdisjoint(r.data['recovery_codes'])

    def test_other_user_cannot_touch_my_mfa(self, api_client, user):
        other = User.objects.create_user(email='o@passmark.test', password=PW,
                                         first_name='O', last_name='X', role='student')
        enroll(user)
        api_client.force_authenticate(user=other)
        r = api_client.post(reverse('mfa-setup'), {'password': PW}, format='json')
        # acts on `other`, never `user`
        user.refresh_from_db()
        assert user.mfa.is_enabled is True
        other.refresh_from_db()
        assert getattr(other, 'mfa', None) is not None and other.mfa.is_enabled is False


@pytest.mark.django_db
class TestAdminMFA:
    @pytest.fixture
    def staff(self):
        return User.objects.create_user(
            email='staff@passmark.test', password=PW, first_name='S', last_name='T',
            role='admin', is_staff=True,
        )

    def test_staff_without_mfa_reaches_admin(self, staff):
        c = Client()
        c.force_login(staff)
        assert c.get('/admin/').status_code == 200

    def test_staff_with_mfa_is_redirected_then_allowed(self, staff):
        secret, _ = enroll(staff)
        c = Client()
        c.force_login(staff)
        r = c.get('/admin/')
        assert r.status_code == 302 and '/admin/mfa-challenge/' in r['Location']
        staff.mfa.refresh_from_db(); staff.mfa.last_used_step = 0
        staff.mfa.save(update_fields=['last_used_step'])
        p = c.post('/admin/mfa-challenge/', {'code': totp_now(secret), 'next': '/admin/'})
        assert p.status_code == 302 and p['Location'] == '/admin/'
        assert c.get('/admin/').status_code == 200

    def test_challenge_rejects_bad_code(self, staff):
        enroll(staff)
        c = Client()
        c.force_login(staff)
        p = c.post('/admin/mfa-challenge/', {'code': '000000', 'next': '/admin/'})
        assert p.status_code == 200
        assert c.get('/admin/').status_code == 302

    def test_challenge_three_wrong_attempts_do_not_lock(self, staff):
        enroll(staff)
        c = Client()
        c.force_login(staff)
        for _ in range(3):
            p = c.post('/admin/mfa-challenge/', {'code': '000000', 'next': '/admin/'})
            assert p.status_code == 200
        staff.mfa.refresh_from_db()
        assert staff.mfa.failure_count == 3
        assert staff.mfa.is_locked is False   # MFA_MAX_ATTEMPTS is 5

    def test_challenge_next_is_sanitised(self, staff):
        secret, _ = enroll(staff)
        c = Client()
        c.force_login(staff)
        staff.mfa.refresh_from_db(); staff.mfa.last_used_step = 0
        staff.mfa.save(update_fields=['last_used_step'])
        p = c.post('/admin/mfa-challenge/',
                   {'code': totp_now(secret), 'next': 'https://evil.example/'})
        assert p['Location'] == '/admin/'


@pytest.mark.django_db
class TestMFASessionAuthentication:
    """C2: SessionAuthentication (the /admin/login/ cookie) must not be a
    back door around the MFA gate for the DRF API."""

    @pytest.fixture
    def staff(self):
        return User.objects.create_user(
            email='staffsess@passmark.test', password=PW, first_name='S', last_name='T',
            role='admin', is_staff=True,
        )

    def test_fresh_session_mfa_can_use_session_auth(self, staff):
        enroll(staff)
        c = Client()
        c.force_login(staff)
        session = c.session
        session['mfa_verified_at'] = str(time.time())
        session.save()
        r = c.get(reverse('user-me'))
        assert r.status_code == 200

    def test_missing_session_mfa_is_rejected(self, staff):
        enroll(staff)
        c = Client()
        c.force_login(staff)
        r = c.get(reverse('user-me'))
        assert r.status_code in (401, 403)

    def test_stale_session_mfa_is_rejected(self, staff):
        from django.conf import settings as dj_settings
        enroll(staff)
        c = Client()
        c.force_login(staff)
        session = c.session
        stale = time.time() - dj_settings.MFA_ADMIN_SESSION_SECONDS - 1
        session['mfa_verified_at'] = str(stale)
        session.save()
        r = c.get(reverse('user-me'))
        assert r.status_code in (401, 403)

    def test_user_without_mfa_unaffected_by_session_auth(self, user):
        c = Client()
        c.force_login(user)
        r = c.get(reverse('user-me'))
        assert r.status_code == 200


@pytest.mark.django_db
class TestMFAAudit:
    def test_setup_body_is_redacted_in_auditlog(self, settings, client, user):
        # Re-enable the audit middleware for this test (dev strips it).
        settings.MIDDLEWARE = settings.MIDDLEWARE + [
            'apps.accounts.middleware.AuditLogMiddleware']
        from apps.accounts.middleware import AuditLogMiddleware
        assert '/mfa/setup/' in AuditLogMiddleware.SENSITIVE_MFA_PATHS
        # unit-level: the classifier redacts
        m = AuditLogMiddleware(lambda r: None)
        assert m._body_preview_for('/api/v1/users/me/mfa/setup/', b'{"password":"x"}') \
            == '[redacted: MFA secret material]'
        assert 'redacted' not in m._body_preview_for('/api/v1/courses/', b'{"a":1}')

    def test_login_verify_body_is_redacted_in_auditlog(self):
        from apps.accounts.middleware import AuditLogMiddleware
        assert '/mfa/verify/' in AuditLogMiddleware.SENSITIVE_MFA_PATHS
        m = AuditLogMiddleware(lambda r: None)
        assert m._body_preview_for(
            '/api/v1/auth/mfa/verify/',
            b'{"mfa_token":"x","otp":"123456"}',
        ) == '[redacted: MFA secret material]'

    def test_disable_body_is_redacted_in_auditlog(self):
        from apps.accounts.middleware import AuditLogMiddleware
        assert '/mfa/disable/' in AuditLogMiddleware.SENSITIVE_MFA_PATHS
        m = AuditLogMiddleware(lambda r: None)
        assert m._body_preview_for(
            '/api/v1/users/me/mfa/disable/',
            b'{"password":"x","otp":"123456"}',
        ) == '[redacted: MFA secret material]'

    def test_summary_counts_mfa_verify_failures(self, db):
        from apps.accounts.models import AuditLog
        AuditLog.objects.create(action='CREATE', resource_type='auth',
                                path='/api/v1/auth/mfa/verify/', status_code=400)
        from apps.accounts.views import AuditLogViewSet
        # smoke: the filter Q includes the mfa path
        import inspect
        src = inspect.getsource(AuditLogViewSet.summary)
        assert 'auth/mfa/verify' in src


@pytest.mark.django_db
class TestMFAPanelRender:
    def test_profile_page_includes_mfa_panel(self, client, user):
        client.force_login(user)
        html = client.get('/profile/').content.decode()
        assert 'mfaPanel()' in html
        assert 'id="mfa-panel-i18n"' in html
        # no secret-bearing markup, and the panel doesn't add its own extra
        # tailwind stylesheet link (just the one shared <link> + <noscript> pair)
        assert html.count('tailwind.css?v=') == 2

    def test_panel_uses_design_primitives(self):
        from pathlib import Path
        t = Path('templates/accounts/_mfa_panel.html').read_text(encoding='utf-8')
        assert 'al-btn al-btn-primary' in t
        assert 'al-field__control' in t
        assert 'focus:outline-none' not in t


@pytest.mark.django_db
class TestLoginChallengeRender:
    def test_login_page_has_challenge_stage(self, client):
        html = client.get('/login/').content.decode()
        assert "stage === 'challenge'" in html or 'stage===\'challenge\'' in html
        assert '/api/v1/auth/mfa/verify/' in html

    def test_challenge_partial_uses_primitives(self):
        from pathlib import Path
        t = Path('templates/accounts/_mfa_challenge.html').read_text(encoding='utf-8')
        assert 'al-btn al-btn-primary al-btn-block' in t
        assert 'al-field__control' in t
        assert 'focus:outline-none' not in t

    def test_login_page_has_mfa_challenge_i18n_island(self, client):
        import json
        html = client.get('/login/').content.decode()
        assert 'id="mfa-challenge-i18n"' in html
        start = html.index('id="mfa-challenge-i18n"')
        script_start = html.index('>', start) + 1
        script_end = html.index('</script>', script_start)
        payload = json.loads(html[script_start:script_end])
        assert set(payload) == {'verifying', 'verify', 'useApp', 'useRecovery', 'invalidCode'}
        # the raw gettext() calls for these must be gone from the challenge partial
        t = __import__('pathlib').Path('templates/accounts/_mfa_challenge.html').read_text(encoding='utf-8')
        assert 'gettext(' not in t
