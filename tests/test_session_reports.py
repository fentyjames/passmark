"""session_reports: windows, the six reports, the suspicious rules."""
from datetime import datetime, timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts import session_reports as sr
from apps.accounts import sessions
from apps.accounts.models import LoginAttempt, LoginSession, Organization, User

pytestmark = pytest.mark.django_db
rf = RequestFactory()
NOW = timezone.now()


def mk(email, role='student', org=None):
    return User.objects.create_user(email=email, password='Str0ng!pass-x', first_name=email.split('@')[0],
                                    last_name='T', role=role, organization=org)


def fail(user=None, email='ghost@x.t', ip='41.77.1.2', at=NOW, success=False):
    return LoginAttempt.objects.create(
        user=user, email_hash=sessions.hash_email(user.email if user else email), ip_address=ip,
        success=success, failure_reason='' if success else 'bad_credentials', created_at=at)


def sign_in(user, device='d', ip='41.77.1.2', at=None, country=''):
    s = sessions.open_session(user, rf.post('/', REMOTE_ADDR=ip),
                              device_hash=sessions.hash_device_token(device))[1]
    fields = {'geo_country': country}
    if at:
        fields.update(created_at=at, last_activity_at=at)
    LoginSession.objects.filter(pk=s.pk).update(**fields)
    s.refresh_from_db()
    return s


def rules(viewer, start=None, end=None, sensitive=True):
    flags, _ = sr.suspicious_flags(viewer, start or NOW - timedelta(hours=24), end or timezone.now() + timedelta(minutes=1),
                                   sensitive=sensitive)
    return flags


@pytest.fixture
def root():
    return mk('root@x.t', 'superadmin')


class TestWindow:
    def test_defaults(self):
        s, e = sr.window('suspicious', {}, now=NOW)
        assert e == NOW and e - s == timedelta(hours=24)
        s, e = sr.window('new-devices', {}, now=NOW)
        assert e - s == timedelta(days=7)
        s, e = sr.window('history', {}, now=NOW)
        assert e - s == timedelta(days=30)

    def test_window_explicit_and_junk(self):
        d = (NOW - timedelta(days=3)).date().isoformat()
        s, e = sr.window('history', {'from': d, 'to': d}, now=NOW)
        assert s.date().isoformat() == d and s < e
        s2, e2 = sr.window('history', {'from': 'junk', 'to': 'also-junk'}, now=NOW)
        assert e2 == NOW and e2 - s2 == timedelta(days=30)

    def test_window_reversed_and_huge_are_bounded(self):
        s, e = sr.window('history', {'from': '2026-10-20', 'to': '2026-10-01'}, now=NOW)
        assert s < e
        s, e = sr.window('history', {'from': '1990-01-01'}, now=NOW)
        assert e - s == sr.MAX_SPAN
        s, e = sr.window('history', {'to': '2999-01-01'}, now=NOW)
        assert e == NOW

    def test_unknown_kind(self, root):
        with pytest.raises(sr.UnknownReport):
            sr.build('nope', root, {})


class TestFailedBursts:
    def test_failed_burst_account_threshold_exact(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, at=NOW - timedelta(minutes=15) + timedelta(minutes=15 * i / 4))
        flags = [f for f in rules(root) if f['rule'] == 'failed_burst_account']
        assert len(flags) == 1 and flags[0]['count'] == 5 and flags[0]['user']['email'] == 'amina@x.t'

    def test_failed_burst_account_threshold_below(self, root):
        u = mk('amina@x.t')
        for i in range(4):
            fail(u, at=NOW - timedelta(minutes=i))
        times = [NOW - timedelta(minutes=30), NOW - timedelta(minutes=14, seconds=59)]
        for t in times:
            fail(mk(f'x{t.minute}@x.t'), at=t)
        assert not [f for f in rules(root) if f['rule'] == 'failed_burst_account']

    def test_spread_over_more_than_15_minutes_is_not_a_burst(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, at=NOW - timedelta(minutes=4 * i, seconds=1))     # spans 16 min + 4 s
        assert not [f for f in rules(root) if f['rule'] == 'failed_burst_account']

    def test_failed_burst_ip_threshold_and_masking(self, root):
        for i in range(5):
            fail(email=f'ghost{i}@x.t', ip='41.77.9.9', at=NOW - timedelta(minutes=i))
        flags = [f for f in rules(root, sensitive=False) if f['rule'] == 'failed_burst_ip']
        assert len(flags) == 1 and flags[0]['ip'] == '41.77.x.x' and flags[0]['user'] is None

    def test_flags_mask_ip_and_reason_has_no_ip(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, ip='41.77.9.9', at=NOW - timedelta(minutes=i))
        for f in rules(root, sensitive=False):
            assert '41.77' not in f['reason'] and f['ip'] in (None, '41.77.x.x')


class TestSuccessAfterFailures:
    def test_threshold_exact(self, root):
        u = mk('amina@x.t')
        for i in range(3):
            fail(u, at=NOW - timedelta(minutes=15) + timedelta(seconds=i))
        fail(u, at=NOW, success=True)
        assert [f['count'] for f in rules(root) if f['rule'] == 'success_after_failures'] == [3]

    def test_threshold_below_and_too_late(self, root):
        u = mk('amina@x.t')
        fail(u, at=NOW - timedelta(minutes=5))
        fail(u, at=NOW - timedelta(minutes=4))
        fail(u, at=NOW, success=True)
        v = mk('bob@x.t')
        for i in range(3):
            fail(v, at=NOW - timedelta(minutes=17, seconds=i))
        fail(v, at=NOW, success=True)
        assert not [f for f in rules(root) if f['rule'] == 'success_after_failures']


class TestNewCountry:
    def test_new_country_first_sign_in_is_not_flagged(self, root):
        u = mk('amina@x.t')
        sign_in(u, 'a', country='SL', at=NOW - timedelta(hours=1))
        assert not [f for f in rules(root) if f['rule'] == 'new_country']

    def test_new_country_later_different_country_is_flagged(self, root):
        u = mk('amina@x.t')
        sign_in(u, 'a', country='SL', at=NOW - timedelta(days=10))
        sign_in(u, 'b', country='SL', at=NOW - timedelta(hours=2))
        sign_in(u, 'c', country='GH', at=NOW - timedelta(hours=1))
        flags = [f for f in rules(root) if f['rule'] == 'new_country']
        assert len(flags) == 1 and 'GH' in flags[0]['reason']

    def test_new_country_ignores_blank_country_history(self, root):
        u = mk('amina@x.t')
        for i in range(4):
            sign_in(u, f'lan{i}', country='', at=NOW - timedelta(days=10 + i))
        sign_in(u, 'home', country='SL', at=NOW - timedelta(hours=1))
        assert not [f for f in rules(root) if f['rule'] == 'new_country']


class TestOverLimitAndManyIps:
    def test_over_limit(self, root, monkeypatch):
        base = sessions.policy()
        monkeypatch.setattr(sessions, 'policy', lambda: {**base, 'limit_student': 1})
        u = mk('amina@x.t')
        sign_in(u, 'a')
        sign_in(u, 'b')
        flags = [f for f in rules(root) if f['rule'] == 'over_limit']
        assert len(flags) == 1 and flags[0]['count'] == 1

    def test_many_ips_threshold(self, root):
        u = mk('amina@x.t')
        for i, ip in enumerate(['41.77.1.1', '41.77.1.2', '41.77.1.3']):
            sign_in(u, f'd{i}', ip=ip, at=NOW - timedelta(minutes=60) + timedelta(minutes=30 * i))
        v = mk('bob@x.t')
        for i, ip in enumerate(['10.0.0.1', '10.0.0.2', '10.0.0.1']):
            sign_in(v, f'e{i}', ip=ip, at=NOW - timedelta(minutes=10 * i))
        flags = [f for f in rules(root) if f['rule'] == 'many_ips']
        assert [f['user']['email'] for f in flags] == ['amina@x.t'] and flags[0]['count'] == 3


class TestScopeAndCaps:
    def test_suspicious_is_org_scoped(self, root):
        a, b = Organization.objects.create(name='A', slug='a'), Organization.objects.create(name='B', slug='b')
        sb = mk('s@b.t', org=b)
        for i in range(5):
            fail(sb, ip='41.77.9.9', at=NOW - timedelta(minutes=i))
        admin_a = mk('ad@a.t', 'admin', a)
        assert rules(admin_a) == []
        assert rules(mk('ad@b.t', 'admin', b))

    def test_truncation_is_reported(self, root, monkeypatch):
        monkeypatch.setattr(sr, 'SOURCE_CAP', 2)
        u = mk('amina@x.t')
        for i in range(3):
            fail(u, at=NOW - timedelta(minutes=i))
        _, truncated = sr.suspicious_flags(root, NOW - timedelta(hours=1), NOW + timedelta(minutes=1),
                                           sensitive=True)
        assert truncated is True

    def test_suspicious_count_24h(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, at=NOW - timedelta(minutes=i))
        assert sr.suspicious_count_24h(root) >= 1


class TestReports:
    def test_active_and_concurrent(self, root):
        u = mk('amina@x.t')
        sign_in(u, 'a')
        sign_in(u, 'b')
        sign_in(mk('bob@x.t'), 'c')
        active = sr.build('active', root, {})
        assert active.summary['count'] == 3 and len(list(active.rows)) == 3
        conc = sr.build('concurrent', root, {})
        rows = [conc.row(r) for r in conc.rows]
        assert [r['user']['email'] for r in rows] == ['amina@x.t']
        assert rows[0]['active_sessions'] == 2 and rows[0]['limit'] == 3
        assert len(conc.export_row(conc.rows[0])) == len(conc.header)

    def test_failed_groups_by_account_without_hashes(self, root):
        u = mk('amina@x.t')
        fail(u, at=NOW - timedelta(minutes=2))
        fail(u, at=NOW - timedelta(minutes=1))
        fail(email='ghost@x.t', at=NOW)
        rep = sr.build('failed', root, {})
        rows = [rep.row(r) for r in rep.rows]
        assert rep.summary == {'failures': 3, 'accounts': 2, 'truncated': False}
        assert sorted(r['failures'] for r in rows) == [1, 2]
        assert all('email_hash' not in r for r in rows)

    def test_new_devices_and_history_respect_window(self, root):
        u = mk('amina@x.t')
        old = sign_in(u, 'old', at=NOW - timedelta(days=40))
        from apps.accounts.models import Device
        Device.objects.filter(pk=old.device_id).update(first_seen_at=NOW - timedelta(days=40))
        sign_in(u, 'new')
        nd = sr.build('new-devices', root, {})
        assert nd.summary['count'] == 1
        hist = sr.build('history', root, {})
        assert hist.summary['count'] == 1
        hist_all = sr.build('history', root, {'from': (NOW - timedelta(days=60)).date().isoformat()})
        assert hist_all.summary['count'] == 2

    def test_failed_and_concurrent_report_truncation(self, root, monkeypatch):
        monkeypatch.setattr(sr, 'SOURCE_CAP', 1)
        for n in ('a', 'b'):
            u = mk(f'{n}@x.t')
            fail(u, at=NOW - timedelta(minutes=1))
            sign_in(u, f'{n}1')
            sign_in(u, f'{n}2')
        assert sr.build('failed', root, {}).summary['truncated'] is True
        assert sr.build('concurrent', root, {}).summary['truncated'] is True


class TestAddressKey:
    @pytest.mark.parametrize('ip,key', [
        ('', None), (None, None), ('junk', None), ('127.0.0.1', None), ('::1', None),
        ('::ffff:127.0.0.1', None),
        ('10.1.2.3', 'lan'), ('192.168.0.9', 'lan'), ('172.16.4.4', 'lan'), ('169.254.1.1', 'lan'),
        ('100.64.3.3', 'lan'), ('fd12:3456::1', 'lan'), ('fe80::1', 'lan'), ('::ffff:10.0.0.7', 'lan'),
        ('41.77.1.2', '41.77.1.2'), ('::ffff:41.77.1.2', '41.77.1.2'),
        ('2a00:1450:4001:81c::1', '2a00:1450:4001:81c::/64'),
    ])
    def test_address_key(self, ip, key):
        assert sr.address_key(ip) == key


class TestAddressKeyedRules:
    def test_many_ips_ignores_private_lan_addresses(self, root):
        u = mk('amina@x.t')
        for i, ip in enumerate(['192.168.1.10', '192.168.1.11', '10.0.0.5']):
            sign_in(u, f'd{i}', ip=ip, at=NOW - timedelta(minutes=10 * i))
        assert not [f for f in rules(root) if f['rule'] == 'many_ips']

    def test_many_ips_counts_one_ipv6_64_once(self, root):
        u = mk('amina@x.t')
        for i, ip in enumerate(['2a00:1450:4001:81c::1', '2a00:1450:4001:81c:aaaa::2',
                                '2a00:1450:4001:81c:bbbb:cccc:dddd:3']):
            sign_in(u, f'd{i}', ip=ip, at=NOW - timedelta(minutes=10 * i))
        assert not [f for f in rules(root) if f['rule'] == 'many_ips']

    def test_failed_burst_ip_skips_loopback(self, root):
        for i in range(5):
            fail(email=f'ghost{i}@x.t', ip='127.0.0.1', at=NOW - timedelta(minutes=i))
        assert not [f for f in rules(root) if f['rule'] == 'failed_burst_ip']

    def test_failed_burst_ip_groups_one_ipv6_64(self, root):
        for i in range(5):
            fail(email=f'ghost{i}@x.t', ip=f'2a00:1450:4001:81c::{i + 1}', at=NOW - timedelta(minutes=i))
        flags = [f for f in rules(root) if f['rule'] == 'failed_burst_ip']
        assert len(flags) == 1 and flags[0]['ip'].startswith('2a00:1450:4001:81c:')

    def test_school_network_failures_never_make_an_address_burst(self, root):
        for i in range(5):
            fail(email=f'ghost{i}@x.t', ip=f'192.168.1.{i + 1}', at=NOW - timedelta(minutes=i))
        assert not [f for f in rules(root) if f['rule'] == 'failed_burst_ip']

    def test_one_private_ip_one_account_is_an_account_burst_only(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, ip='192.168.1.20', at=NOW - timedelta(minutes=i))
        assert {f['rule'] for f in rules(root)} == {'failed_burst_account'}


class TestBurstDetails:
    def test_account_burst_reports_the_burst_ip(self, root):
        u = mk('amina@x.t')
        for i in range(5):
            fail(u, ip='41.77.9.9', at=NOW - timedelta(minutes=40 - i))
        fail(u, ip='196.1.2.3', at=NOW - timedelta(minutes=5))
        flags = [f for f in rules(root) if f['rule'] == 'failed_burst_account']
        assert len(flags) == 1 and flags[0]['ip'] == '41.77.9.9'
        masked = [f for f in rules(root, sensitive=False) if f['rule'] == 'failed_burst_account']
        assert masked[0]['ip'] == '41.77.x.x'

    def test_burst_starting_before_window_and_ending_inside_is_flagged(self, root):
        start = NOW - timedelta(hours=1)
        u = mk('amina@x.t')
        for m in (10, 8, 6, 4):
            fail(u, at=start - timedelta(minutes=m))
        fail(u, at=start + timedelta(minutes=2))
        flags = [f for f in rules(root, start=start) if f['rule'] == 'failed_burst_account']
        assert len(flags) == 1 and flags[0]['count'] == 5

    def test_burst_ending_before_window_is_not_flagged(self, root):
        start = NOW - timedelta(hours=1)
        u = mk('amina@x.t')
        for m in (10, 8, 6, 4, 2):
            fail(u, at=start - timedelta(minutes=m))
        assert not [f for f in rules(root, start=start) if f['rule'] == 'failed_burst_account']


class TestNewCountryQuery:
    def test_one_flag_per_user_and_country(self, root):
        u = mk('amina@x.t')
        sign_in(u, 'a', country='SL', at=NOW - timedelta(days=10))
        sign_in(u, 'b', country='GH', at=NOW - timedelta(hours=3))
        sign_in(u, 'c', country='GH', at=NOW - timedelta(hours=1))
        flags = [f for f in rules(root) if f['rule'] == 'new_country']
        assert len(flags) == 1 and flags[0]['at'] == (NOW - timedelta(hours=3)).isoformat()

    def test_new_country_never_aggregates_the_whole_history(self, root):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        u = mk('amina@x.t')
        sign_in(u, 'a', country='SL', at=NOW - timedelta(days=10))
        sign_in(u, 'c', country='GH', at=NOW - timedelta(hours=1))
        with CaptureQueriesContext(connection) as ctx:
            flags = rules(root)
        assert [f['rule'] for f in flags].count('new_country') == 1
        assert not [q['sql'] for q in ctx.captured_queries
                    if 'MIN(' in q['sql'].upper() and 'geo_country' in q['sql']]


class TestFlagCache:
    def test_same_params_compute_once_and_kpi_shares_it(self, root, monkeypatch):
        calls = []
        real = sr.suspicious_flags

        def counted(*a, **kw):
            calls.append(1)
            return real(*a, **kw)
        monkeypatch.setattr(sr, 'suspicious_flags', counted)
        sr.build('suspicious', root, {})
        sr.build('suspicious', root, {})
        sr.suspicious_count_24h(root)
        assert len(calls) == 1
        sr.build('suspicious', root, {'from': (NOW - timedelta(days=2)).date().isoformat()})
        assert len(calls) == 2
