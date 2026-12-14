"""session_admin: capabilities, guard, scoping, filters, masking, row shape."""
from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts import session_admin as sa
from apps.accounts import sessions
from apps.accounts.models import Device, LoginAttempt, LoginSession, Organization, User

pytestmark = pytest.mark.django_db
rf = RequestFactory()
FORBIDDEN = {'refresh_jtis', 'fingerprint_hash', 'email_hash', 'token', 'password', 'secret_enc'}


def mk(email, role, org=None):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name=email.split('@')[0],
                                    last_name='T', role=role, organization=org)


def grant(user):
    user.user_permissions.add(Permission.objects.get(codename='sessionadmin_revoke',
                                                     content_type__app_label='accounts'))
    return User.objects.get(pk=user.pk)          # fresh instance: has_perm caches


def sign_in(user, device='d', ip='192.168.1.20'):
    return sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip),
                                 device_hash=sessions.hash_device_token(device))[1]


@pytest.fixture
def org_a():
    return Organization.objects.create(name='Org A', slug='org-a')


@pytest.fixture
def org_b():
    return Organization.objects.create(name='Org B', slug='org-b')


class TestCapabilities:
    def test_matrix(self, org_a):
        assert sa.capabilities(mk('s@x.t', 'student')) == frozenset()
        assert sa.capabilities(mk('t@x.t', 'teacher')) == frozenset()
        assert sa.capabilities(mk('au@x.t', 'auditor', org_a)) == {'view', 'export'}
        assert sa.capabilities(mk('ad@x.t', 'admin', org_a)) == {'view', 'export'}
        assert sa.capabilities(grant(mk('ad2@x.t', 'admin', org_a))) == {'view', 'export', 'revoke'}
        assert sa.capabilities(grant(mk('au2@x.t', 'auditor', org_a))) == {'view', 'export', 'revoke'}
        assert sa.capabilities(grant(mk('t2@x.t', 'teacher'))) == frozenset()
        assert sa.capabilities(mk('root@x.t', 'superadmin')) == {'view', 'export', 'view_sensitive', 'revoke'}

    def test_suspended_viewer_has_nothing(self):
        boss = mk('root@x.t', 'superadmin')
        boss.status = 'suspended'
        boss.save(update_fields=['status'])
        assert sa.capabilities(boss) == frozenset()

    def test_can_revoke_matrix(self, org_a):
        root = mk('root@x.t', 'superadmin')
        root2 = mk('root2@x.t', 'superadmin')
        admin = grant(mk('ad@x.t', 'admin', org_a))
        admin2 = mk('ad2@x.t', 'admin', org_a)
        auditor = grant(mk('au@x.t', 'auditor', org_a))
        teacher = mk('t@x.t', 'teacher', org_a)
        student = mk('s@x.t', 'student', org_a)
        assert sa.can_act_on(root, admin) and sa.can_act_on(root, root2)
        assert not sa.can_act_on(root, root)
        assert sa.can_act_on(admin, student) and sa.can_act_on(admin, teacher)
        assert not sa.can_act_on(admin, admin2) and not sa.can_act_on(admin, root)
        assert not sa.can_act_on(admin, admin)
        assert sa.can_act_on(auditor, student) and not sa.can_act_on(auditor, teacher)
        assert not sa.can_act_on(mk('ad3@x.t', 'admin', org_a), student)    # no grant
        with pytest.raises(sa.user_admin.AdminActionDenied):
            sa.check_can_act(admin, admin2)


class TestReason:
    def test_clean_reason(self):
        assert sa.clean_reason({'reason': '  lost phone ', 'confirm': True}) == 'lost phone'
        for bad in ({'reason': 'x', 'confirm': True}, {'confirm': True}, {'reason': None, 'confirm': True},
                    {'reason': 'lost phone'}, {'reason': 'lost phone', 'confirm': 'yes'}):
            with pytest.raises(sa.ValidationError):
                sa.clean_reason(bad)
        assert len(sa.clean_reason({'reason': 'y' * 900, 'confirm': True})) == 500


class TestMasking:
    def test_mask_ip(self):
        assert sa.mask_ip('41.77.12.9', False) == '41.77.x.x'
        assert sa.mask_ip('41.77.12.9', True) == '41.77.12.9'
        assert sa.mask_ip('2001:db8:1:2::5', False) == '2001:db8:1::/48'
        assert sa.mask_ip(None, False) is None and sa.mask_ip('junk', False) is None


class TestScoping:
    def test_org_admin_sees_only_own_org(self, org_a, org_b):
        a_student, b_student = mk('sa@x.t', 'student', org_a), mk('sb@x.t', 'student', org_b)
        sign_in(a_student)
        sign_in(b_student)
        admin = mk('ad@x.t', 'admin', org_a)
        assert set(sa.scoped_sessions(admin).values_list('user__email', flat=True)) == {'sa@x.t'}
        assert set(sa.scoped_devices(admin).values_list('user__email', flat=True)) == {'sa@x.t'}
        assert sa.scoped_sessions(mk('root@x.t', 'superadmin')).count() == 2

    def test_unknown_account_attempts_only_for_platform_viewers(self, org_a):
        sessions.record_attempt(rf.post('/', REMOTE_ADDR='1.2.3.4'), email='ghost@x.t',
                                success=False, reason='bad_credentials')
        assert sa.scoped_attempts(mk('ad@x.t', 'admin', org_a)).count() == 0
        assert sa.scoped_attempts(mk('ad0@x.t', 'admin')).count() == 1      # no organisation
        assert sa.scoped_attempts(mk('root@x.t', 'superadmin')).count() == 1


class TestFilters:
    def test_session_filters(self, org_a):
        s1 = sign_in(mk('amina@x.t', 'student', org_a), ip='41.77.1.2')
        sign_in(mk('bob@x.t', 'student'), ip='10.0.0.9')
        qs = sa.scoped_sessions(mk('root@x.t', 'superadmin'))
        assert list(sa.filter_sessions(qs, {'q': 'amina'}, sensitive=True)) == [s1]
        assert list(sa.filter_sessions(qs, {'q': str(s1.id)}, sensitive=True)) == [s1]
        assert list(sa.filter_sessions(qs, {'organization': str(org_a.id)}, sensitive=True)) == [s1]
        assert sa.filter_sessions(qs, {'organization': 'none'}, sensitive=True).count() == 1
        assert list(sa.filter_sessions(qs, {'ip': '41.77'}, sensitive=True)) == [s1]
        assert sa.filter_sessions(qs, {'ip': '41.77'}, sensitive=False).count() == 2   # ignored
        assert sa.filter_sessions(qs, {'status': 'revoked'}, sensitive=True).count() == 0
        today = timezone.localdate().isoformat()
        assert sa.filter_sessions(qs, {'from': today, 'to': today}, sensitive=True).count() == 2

    def test_junk_filters_are_ignored_or_empty(self):
        sign_in(mk('amina@x.t', 'student'))
        qs = sa.scoped_sessions(mk('root@x.t', 'superadmin'))
        assert sa.filter_sessions(qs, {'from': 'nope', 'status': 'bogus', 'new_device': 'maybe'},
                                  sensitive=True).count() == 1
        assert sa.filter_sessions(qs, {'organization': 'garbage'}, sensitive=True).count() == 0

    def test_attempt_filter_by_typed_email(self):
        sessions.record_attempt(rf.post('/'), email='ghost@x.t', success=False, reason='bad_credentials')
        qs = sa.scoped_attempts(mk('root@x.t', 'superadmin'))
        assert sa.filter_attempts(qs, {'q': 'GHOST@x.t'}, sensitive=True).count() == 1
        assert sa.filter_attempts(qs, {'success': 'true'}, sensitive=True).count() == 0


class TestRows:
    def test_rows_never_expose_secrets_and_flag_actions(self, org_a):
        root = mk('root@x.t', 'superadmin')
        s = sign_in(mk('amina@x.t', 'student', org_a), ip='41.77.1.2')
        caps = sa.capabilities(root)
        row = sa.session_row(s, root, caps)
        assert FORBIDDEN.isdisjoint(row) and row['actions'] == {'revoke': True}
        assert row['ip'] == '41.77.1.2' and row['user']['email'] == 'amina@x.t'
        d = sa.scoped_devices(root).get()
        drow = sa.device_row(d, root, caps)
        assert FORBIDDEN.isdisjoint(drow) and drow['actions'] == {'deactivate': True}
        assert drow['kind'] == 'sign_in' and drow['active_sessions'] == 1
        a = LoginAttempt.objects.get()
        assert FORBIDDEN.isdisjoint(sa.attempt_row(a, caps))
        assert FORBIDDEN.isdisjoint(sa.SESSION_HEADER + sa.DEVICE_HEADER + sa.ATTEMPT_HEADER)

    def test_ended_session_has_no_revoke_action(self):
        root = mk('root@x.t', 'superadmin')
        s = sign_in(mk('amina@x.t', 'student'))
        sessions.logout(s.id)
        s.refresh_from_db()
        assert sa.session_row(s, root, sa.capabilities(root))['actions'] == {'revoke': False}


class TestStats:
    def test_counts(self, org_a):
        student = mk('amina@x.t', 'student', org_a)
        sign_in(student, 'a')
        sign_in(student, 'b')
        sign_in(mk('bob@x.t', 'student', org_a), 'c')
        sessions.record_attempt(rf.post('/'), email='amina@x.t', user=student,
                                success=False, reason='bad_credentials')
        User.objects.filter(pk=student.pk).update(locked_until=timezone.now() + timedelta(minutes=5))
        out = sa.stats(mk('ad@x.t', 'admin', org_a))
        assert out == {'active_sessions': 3, 'users_with_concurrent_sessions': 1,
                       'failed_logins_24h': 1, 'new_devices_7d': 3, 'locked_accounts': 1}


class TestSliceCDetails:
    def test_ipv4_mapped_addresses_mask_and_filter_like_ipv4(self):
        assert sa.mask_ip('::ffff:41.77.12.9', False) == '41.77.x.x'
        assert sa.mask_ip('::ffff:41.77.12.9', True) == '41.77.12.9'
        s = sign_in(mk('amina@x.t', 'student'), ip='::ffff:41.77.1.2')
        qs = sa.scoped_sessions(mk('root@x.t', 'superadmin'))
        assert list(sa.filter_sessions(qs, {'ip': '41.77'}, sensitive=True)) == [s]

    def test_stale_active_rows_count_as_expired_everywhere(self):
        root = mk('root@x.t', 'superadmin')
        student = mk('amina@x.t', 'student')
        live = sign_in(student, 'a')
        stale = sign_in(student, 'b')
        LoginSession.objects.filter(pk=stale.pk).update(
            last_activity_at=timezone.now() - timedelta(days=8))
        stale.refresh_from_db()
        caps = sa.capabilities(root)
        assert sa.effective_status(stale) == 'expired'
        row = sa.session_row(stale, root, caps)
        assert row['status'] == 'expired' and row['actions'] == {'revoke': False}
        qs = sa.scoped_sessions(root)
        assert list(sa.filter_sessions(qs, {'status': 'active'}, sensitive=True)) == [live]
        assert list(sa.filter_sessions(qs, {'status': 'expired'}, sensitive=True)) == [stale]
        assert sa.stats(root)['active_sessions'] == 1
        assert sa.stats(root)['users_with_concurrent_sessions'] == 0
        dev = sa.scoped_devices(root).get(pk=stale.device_id)
        assert dev.active_sessions == 0

    def test_user_ref_has_avatar_key(self):
        u = mk('amina@x.t', 'student')
        assert sa.user_ref(u)['avatar'] is None
