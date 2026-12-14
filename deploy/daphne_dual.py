"""
Run daphne so ONE port answers both http:// and https://.

    python deploy/daphne_dual.py -e "dual:8001:privateKey=deploy/certs/lan.key:certKey=deploy/certs/lan.crt:interface=0.0.0.0" config.asgi:application

Every other daphne option works as usual. An endpoint string starting with
``dual:`` listens on plain TCP and looks at the first byte each client sends:
0x16 (a TLS handshake record) is handed to a TLS layer wrapping daphne's HTTP
factory, anything else goes to daphne's HTTP factory directly. The client's
real address stays on the socket, so ``client_ip`` / session security see the
real IP (a separate TCP proxy would make every client look like 127.0.0.1), and
daphne marks the TLS requests ``https`` because their transport is TLS.

``redirectHttp=1`` in the endpoint answers plain HTTP with a 308 redirect to the
same URL on https:// instead of serving the app (used with -Hardened, whose
cookies are Secure-only, so sign-in can't work over plain HTTP).

Other endpoint strings (``ssl:``, ``tcp:``...) go to daphne untouched.
"""
import os
import sys

# daphne.server installs the asyncio reactor on import: it must come before
# anything that could import twisted.internet.reactor.
import daphne.server as daphne_server  # noqa: E402

from twisted.internet import endpoints, ssl  # noqa: E402
from twisted.internet.protocol import Factory, Protocol  # noqa: E402
from twisted.protocols.tls import TLSMemoryBIOFactory  # noqa: E402

TLS_HANDSHAKE = b'\x16'
FIRST_BYTE_TIMEOUT = 30      # seconds a silent connection may stay open
MAX_REDIRECT_HEAD = 8192


class _HttpsRedirect(Protocol):
    """Reads one request head and answers with a 308 to https://."""

    def __init__(self, port):
        self._port = port
        self._buf = b''

    def dataReceived(self, data):
        self._buf += data
        if b'\r\n\r\n' not in self._buf and b'\n\n' not in self._buf:
            if len(self._buf) > MAX_REDIRECT_HEAD:
                self.transport.loseConnection()
            return
        head = self._buf.split(b'\r\n\r\n', 1)[0].split(b'\n\n', 1)[0].decode('latin-1')
        lines = head.splitlines()
        parts = lines[0].split(' ') if lines else []
        path = parts[1] if len(parts) >= 2 and parts[1].startswith('/') else '/'
        host = ''
        for line in lines[1:]:
            name, _, value = line.partition(':')
            if name.strip().lower() == 'host':
                host = value.strip()
                break
        hostname = host.rsplit(':', 1)[0] if host and not host.endswith(']') else host
        if not hostname or any(c in hostname for c in '\r\n /\\@'):
            hostname = 'localhost'
        location = f'https://{hostname}:{self._port}{path}'
        body = b'Use HTTPS.\n'
        self.transport.write(
            b'HTTP/1.1 308 Permanent Redirect\r\n'
            + b'Location: ' + location.encode('latin-1', 'replace') + b'\r\n'
            + b'Content-Type: text/plain\r\nContent-Length: '
            + str(len(body)).encode() + b'\r\nConnection: close\r\n\r\n' + body)
        self.transport.loseConnection()


class _RedirectFactory(Factory):
    def __init__(self, port):
        self._port = port

    def buildProtocol(self, addr):
        return _HttpsRedirect(self._port)


class SniffProtocol(Protocol):
    """Picks plain or TLS from the first bytes, then gets out of the way."""

    def __init__(self, factory, addr):
        self._factory = factory
        self._addr = addr
        self._buf = b''
        self._timer = None

    def connectionMade(self):
        from twisted.internet import reactor
        self._timer = reactor.callLater(FIRST_BYTE_TIMEOUT, self.transport.loseConnection)

    def _cancel_timer(self):
        if self._timer is not None and self._timer.active():
            self._timer.cancel()
        self._timer = None

    def dataReceived(self, data):
        self._buf += data
        if not self._buf:
            return
        self._cancel_timer()
        is_tls = self._buf[:1] == TLS_HANDSHAKE
        target = self._factory.tls if is_tls else self._factory.plain
        proto = target.buildProtocol(self._addr)
        if proto is None:
            self.transport.loseConnection()
            return
        transport = self.transport
        # Twisted's TCP transport delivers bytes and connectionLost to
        # transport.protocol, so swapping it hands the connection over.
        transport.protocol = proto
        proto.makeConnection(transport)
        proto.dataReceived(self._buf)
        self._buf = b''

    def connectionLost(self, reason):
        # only reached when the client left before sending anything
        self._cancel_timer()


class SniffFactory(Factory):
    def __init__(self, plain, tls):
        self.plain = plain
        self.tls = tls

    def doStart(self):
        self.plain.doStart()
        self.tls.doStart()

    def doStop(self):
        self.plain.doStop()
        self.tls.doStop()

    def buildProtocol(self, addr):
        return SniffProtocol(self, addr)


def load_tls_options(cert_path, key_path):
    with open(cert_path, 'rb') as fh:
        cert_pem = fh.read()
    with open(key_path, 'rb') as fh:
        key_pem = fh.read()
    blocks = [b'-----BEGIN CERTIFICATE-----' + part
              for part in cert_pem.split(b'-----BEGIN CERTIFICATE-----')[1:]]
    leaf = ssl.PrivateCertificate.loadPEM(blocks[0] + key_pem)
    chain = [ssl.Certificate.loadPEM(b).original for b in blocks[1:]]
    return ssl.CertificateOptions(
        privateKey=leaf.privateKey.original,
        certificate=leaf.original,
        extraCertChain=chain or None,
    )


def parse_dual(description):
    """'dual:<port>:privateKey=..:certKey=..[:interface=..][:redirectHttp=1]'"""
    parts = description.split(':')[1:]
    if not parts or not parts[0].isdigit():
        raise ValueError('dual endpoint needs a port: dual:<port>:privateKey=...:certKey=...')
    port = int(parts[0])
    opts = {}
    for item in parts[1:]:
        key, sep, value = item.partition('=')
        if not sep:
            raise ValueError(f'bad dual endpoint option: {item!r}')
        opts[key] = value
    for key in ('privateKey', 'certKey'):
        if not opts.get(key):
            raise ValueError(f'dual endpoint needs {key}=')
    return {
        'port': port,
        'interface': opts.get('interface', '0.0.0.0'),
        'key': opts['privateKey'],
        'cert': opts['certKey'],
        'redirect_http': opts.get('redirectHttp', '0').lower() in ('1', 'true', 'yes'),
    }


class DualEndpoint:
    """Endpoint-like object daphne calls .listen(factory) on."""

    def __init__(self, reactor, conf):
        self._reactor = reactor
        self._conf = conf

    def listen(self, http_factory):
        conf = self._conf
        tls = TLSMemoryBIOFactory(load_tls_options(conf['cert'], conf['key']),
                                  False, http_factory)
        plain = _RedirectFactory(conf['port']) if conf['redirect_http'] else http_factory
        inner = endpoints.TCP4ServerEndpoint(self._reactor, conf['port'],
                                             interface=conf['interface'])
        return inner.listen(SniffFactory(plain, tls))


_original_server_from_string = daphne_server.serverFromString


def _server_from_string(reactor, description):
    if str(description).startswith('dual:'):
        return DualEndpoint(reactor, parse_dual(str(description)))
    return _original_server_from_string(reactor, description)


def main(argv=None):
    daphne_server.serverFromString = _server_from_string
    from daphne.cli import CommandLineInterface
    CommandLineInterface().run(sys.argv[1:] if argv is None else argv)


if __name__ == '__main__':
    # run from the repo root so config.asgi imports like `python -m daphne`
    sys.path.insert(0, os.getcwd())
    main()
