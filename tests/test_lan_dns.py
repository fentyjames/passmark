"""Local DNS responder: passmark.internal -> this server, the phones' internet
checks -> this server while the welcome pop-up is on, everything else
forwarded. Counts per device only, never the names looked up."""
import socket

import pytest
from dnslib import QTYPE, RCODE, DNSRecord

from apps.core import lan_dns, lan_network

CFG = {'enabled': True, 'welcome_popup': True}
T0 = 1_000_000.0


def test_name_resolves_to_current_address():
    assert lan_dns.decide('PassMark.Internal.', 'A', CFG, '10.0.0.5') == ('local', '10.0.0.5')
    assert lan_dns.decide('passmark.local', 'A', CFG, '10.0.0.5') == ('local', '10.0.0.5')


def test_aaaa_for_name_is_empty():
    assert lan_dns.decide('passmark.internal', 'AAAA', CFG, '10.0.0.5') == ('empty', None)


def test_no_address_gives_empty_not_stale():
    assert lan_dns.decide('passmark.internal', 'A', CFG, None) == ('empty', None)


def test_check_hosts_only_while_popup_on():
    assert lan_dns.decide('captive.apple.com', 'A', CFG, '10.0.0.5') == ('local', '10.0.0.5')
    assert lan_dns.decide('captive.apple.com', 'A', {'enabled': True, 'welcome_popup': False}, '10.0.0.5')[0] == 'forward'


def test_other_names_forward():
    assert lan_dns.decide('example.org', 'A', CFG, '10.0.0.5') == ('forward', None)
    assert lan_dns.decide('notpassmark.internal', 'A', CFG, '10.0.0.5') == ('forward', None)


def test_upstream_loop_is_dropped(settings, monkeypatch):
    settings.LAN_DNS_UPSTREAM = ['192.168.111.3', '127.0.0.1', 'not-an-ip', '1.1.1.1']
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    assert lan_dns.upstreams() == ['1.1.1.1']


def test_stats_keep_counts_not_names():
    s = lan_dns.ClientStats()
    s.seen('10.0.0.7', T0)
    s.seen('10.0.0.7', T0 + 5)
    snap = s.snapshot(T0 + 10)
    assert snap[0]['queries_15m'] == 2
    assert set(snap[0]) == {'ip', 'first_seen', 'last_seen', 'queries_15m'}
    assert s.snapshot(T0 + 16 * 60) == []


def _free_port():
    # The responder binds TCP *and* UDP. Windows reserves port ranges for TCP
    # (Hyper-V/WSL) and they shift, so ask the OS for a TCP port (never a
    # reserved one) and then check UDP on it.
    for _ in range(50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as t:
            t.bind(('127.0.0.1', 0))
            port = t.getsockname()[1]
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
                    u.bind(('127.0.0.1', port))
            except OSError:
                continue
        return port
    raise RuntimeError('no port free for both TCP and UDP')


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(lan_dns, 'upstreams', lambda: [])
    port = _free_port()
    srv = lan_dns.LanDnsServer('127.0.0.1', port, address_fn=lambda: '10.0.0.5',
                               config_fn=lambda: CFG)
    srv.start()
    yield srv, port
    srv.stop()


def test_udp_round_trip_and_servfail(server):
    srv, port = server
    reply = DNSRecord.parse(DNSRecord.question('passmark.internal').send('127.0.0.1', port, timeout=3))
    assert str(reply.rr[0].rdata) == '10.0.0.5' and reply.rr[0].ttl == 30
    reply = DNSRecord.parse(DNSRecord.question('example.org').send('127.0.0.1', port, timeout=3))
    assert reply.header.rcode == RCODE.SERVFAIL
    reply = DNSRecord.parse(DNSRecord.question('passmark.internal', 'AAAA').send('127.0.0.1', port, timeout=3))
    assert reply.header.rcode == RCODE.NOERROR and not reply.rr
    status = srv.status()
    assert status['clients'][0]['ip'] == '127.0.0.1' and status['clients'][0]['queries_15m'] == 3
    assert 'example.org' not in repr(status)


def test_forward_returns_upstream_answer(monkeypatch):
    answer = DNSRecord.question('example.org').reply()
    answer.add_answer(*__import__('dnslib').RR.fromZone('example.org. 60 A 93.184.216.34'))
    monkeypatch.setattr(lan_dns, 'upstreams', lambda: ['1.1.1.1'])
    monkeypatch.setattr(DNSRecord, 'send', lambda self, *a, **k: answer.pack())
    req = DNSRecord.question('example.org')
    reply = lan_dns.forward(req)
    assert str(reply.rr[0].rdata) == '93.184.216.34' and reply.header.id == req.header.id
    assert QTYPE[reply.q.qtype] == 'A'


def test_feature_off_forwards_everything():
    # turned off while the responder still runs: phones must get real answers,
    # not this server (the middleware no longer answers the checks then)
    off = {'enabled': False, 'welcome_popup': True}
    assert lan_dns.decide('captive.apple.com', 'A', off, '10.0.0.5') == ('forward', None)
    assert lan_dns.decide('passmark.internal', 'A', off, '10.0.0.5') == ('forward', None)


def test_restart_on_same_address_still_answers():
    # dnslib's stop() leaves the socket open with address reuse on, so a new
    # server on the same address used to bind beside a dead socket that got
    # the queries (the PC's address went .3 -> .14 -> .3: lookups timed out)
    port = _free_port()
    cfg = lambda: {'enabled': True, 'welcome_popup': True}
    first = lan_dns.LanDnsServer('127.0.0.1', port, address_fn=lambda: '10.0.0.5', config_fn=cfg)
    first.start()
    first.stop()
    second = lan_dns.LanDnsServer('127.0.0.1', port, address_fn=lambda: '10.0.0.5', config_fn=cfg)
    second.start()
    try:
        reply = DNSRecord.parse(DNSRecord.question('passmark.internal').send('127.0.0.1', port, timeout=3))
        assert str(reply.rr[0].rdata) == '10.0.0.5'
    finally:
        second.stop()
