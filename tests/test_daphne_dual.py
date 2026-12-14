"""deploy/daphne_dual.py: one port answering both http:// and https://."""
import importlib.util
from pathlib import Path

import pytest
from twisted.internet.protocol import Factory, Protocol
from twisted.internet.testing import StringTransport

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location('daphne_dual', ROOT / 'deploy' / 'daphne_dual.py')
dual = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dual)


class _Rec(Protocol):
    def __init__(self, tag):
        self.tag = tag
        self.got = b''

    def dataReceived(self, data):
        self.got += data


class _RecFactory(Factory):
    def __init__(self, tag):
        self.tag = tag
        self.built = []

    def buildProtocol(self, addr):
        p = _Rec(self.tag)
        self.built.append(p)
        return p


def _sniff():
    plain, tls = _RecFactory('plain'), _RecFactory('tls')
    proto = dual.SniffFactory(plain, tls).buildProtocol(None)
    proto._timer = None                     # no reactor timer in unit tests
    t = StringTransport()
    t.protocol = proto
    proto.transport = t
    return proto, t, plain, tls


def test_tls_handshake_goes_to_tls_layer():
    proto, t, plain, tls = _sniff()
    proto.dataReceived(b'\x16\x03\x01\x02\x00hello')
    assert len(tls.built) == 1 and not plain.built
    assert tls.built[0].got == b'\x16\x03\x01\x02\x00hello'
    assert t.protocol is tls.built[0]       # later bytes go straight to it


def test_plain_http_goes_to_http_factory():
    proto, t, plain, tls = _sniff()
    proto.dataReceived(b'GET /dashboard/ HTTP/1.1\r\nHost: localhost:8001\r\n\r\n')
    assert len(plain.built) == 1 and not tls.built
    assert plain.built[0].got.startswith(b'GET /dashboard/')
    assert t.protocol is plain.built[0]


def test_redirect_mode_sends_308_to_https_same_path():
    p = dual._HttpsRedirect(8001)
    t = StringTransport()
    p.makeConnection(t)
    p.dataReceived(b'GET /dashboard/?x=1 HTTP/1.1\r\nHost: 192.168.111.4:8001\r\n\r\n')
    out = t.value()
    assert out.startswith(b'HTTP/1.1 308')
    assert b'Location: https://192.168.111.4:8001/dashboard/?x=1\r\n' in out


def test_redirect_ignores_hostile_host_header():
    p = dual._HttpsRedirect(8001)
    t = StringTransport()
    p.makeConnection(t)
    p.dataReceived(b'GET / HTTP/1.1\r\nHost: evil.com/@x\r\n\r\n')
    assert b'Location: https://localhost:8001/\r\n' in t.value()


def test_parse_dual_endpoint():
    conf = dual.parse_dual('dual:8001:privateKey=deploy/certs/lan.key:certKey=deploy/certs/lan.crt'
                           ':interface=0.0.0.0:redirectHttp=1')
    assert conf == {'port': 8001, 'interface': '0.0.0.0', 'key': 'deploy/certs/lan.key',
                    'cert': 'deploy/certs/lan.crt', 'redirect_http': True}
    with pytest.raises(ValueError):
        dual.parse_dual('dual:8001:certKey=x')


def test_other_endpoints_untouched(monkeypatch):
    seen = []
    monkeypatch.setattr(dual, '_original_server_from_string', lambda r, d: seen.append(d) or 'orig')
    assert dual._server_from_string(None, 'tcp:8000') == 'orig'
    assert seen == ['tcp:8000']
    assert isinstance(dual._server_from_string(None, 'dual:8001:privateKey=k:certKey=c'),
                      dual.DualEndpoint)


def test_serve_script_uses_dual_endpoint():
    ps1 = (ROOT / 'deploy' / 'serve-lan-https.ps1').read_text(encoding='utf-8')
    assert 'daphne_dual.py' in ps1
    assert '"dual:${Port}' in ps1
