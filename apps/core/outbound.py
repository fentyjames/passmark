"""Addresses System configuration may point the *server* at (SMS gateway,
OpenAI-compatible base URLs). The rule elsewhere in this repo is that such
addresses stay env-only, because a UI that can aim the server at any host is
an SSRF hole (the server would probe the LAN, cloud metadata, Ollama, Redis).
These are the exceptions, so they are fenced:

* HTTPS only, no user:password@, no query string or fragment;
* no loopback / private / link-local / reserved address, and no
  localhost / *.local / *.internal / *.lan name -- checked on save **and** on
  every use against what the name resolves to right now (DNS can change);
* a gateway on the school network is allowed only when its host is listed in
  CONFIG_ALLOWED_PRIVATE_HOSTS in the server .env (plain http too, then).

URLs that come from settings/.env are trusted as-is and never pass here.
"""
import ipaddress
import re
import socket
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError

_PRIVATE_SUFFIXES = ('.local', '.internal', '.lan', '.home.arpa', '.localhost', '.localdomain')


def _allowlisted(host):
    allowed = {h.strip().lower() for h in getattr(settings, 'CONFIG_ALLOWED_PRIVATE_HOSTS', []) if h.strip()}
    return host.lower() in allowed


def _ip_blocked(ip):
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified
            or ip in ipaddress.ip_network('100.64.0.0/10'))


_NUMERIC_LABEL = re.compile(r'^(0x[0-9a-f]*|[0-9]+)$')


def _name_blocked(host):
    host = host.lower().rstrip('.')
    # No real TLD is numeric/hex, so a "name" like 0x7f.1 or 127.1 is an IP in
    # disguise (inet_aton shorthand) that ipaddress.ip_address doesn't parse.
    if _NUMERIC_LABEL.match(host.rsplit('.', 1)[-1]):
        return True
    return host in ('localhost', 'metadata.google.internal') or '.' not in host \
        or host.endswith(_PRIVATE_SUFFIXES)


def validate_server_url(value):
    """Clean a URL the server will connect to, or raise ValidationError."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError('Enter a URL.')
    value = value.strip().rstrip('/')
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValidationError('Enter a valid URL.')
    host = (parts.hostname or '').lower()
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        raise ValidationError('Use an https:// address without a user name, password or query string.')
    if port is not None and not 1 <= port <= 65535:
        raise ValidationError('The port must be between 1 and 65535.')
    if _allowlisted(host):
        if parts.scheme not in ('https', 'http'):
            raise ValidationError('Use an https:// address.')
        return value
    if parts.scheme != 'https':
        raise ValidationError('Use an https:// address.')
    try:
        literal = ipaddress.ip_address(host.strip('[]'))
    except ValueError:
        literal = None
    if (literal is not None and _ip_blocked(literal)) or (literal is None and _name_blocked(host)):
        raise ValidationError('This address is on a private network. To use a gateway on the school '
                              'network, list its host in CONFIG_ALLOWED_PRIVATE_HOSTS in the server .env.')
    return value


class OutboundBlocked(Exception):
    """Raised by safe_request; `.code` is 'blocked_address' or 'dns_failed'."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _vetted_ips(host, port):
    """Resolve `host` once; return its addresses (IPv4 first) if *every* answer
    is public. All are returned so the connection can fall back like urllib3's
    own create_connection does (e.g. an AAAA answer on a host without IPv6)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise OutboundBlocked('dns_failed')
    ips = []
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split('%')[0])
        except ValueError:
            raise OutboundBlocked('blocked_address')
        if _ip_blocked(ip):
            raise OutboundBlocked('blocked_address')
        if str(ip) not in ips:
            ips.append(str(ip))
    if not ips:
        raise OutboundBlocked('dns_failed')
    return sorted(ips, key=lambda a: ipaddress.ip_address(a).version)


def _pinned_adapter(host, ips):
    """A requests adapter whose connections to `host` dial only `ips`
    (vetted addresses, tried in order until one connects).

    Only the TCP dial is redirected: urllib3 reads `_dns_host` in `_new_conn`
    to open the socket, and `host` (derived from `_dns_host`) everywhere else
    -- Host header, TLS SNI and certificate hostname verification. So the pin
    is applied for the duration of `_new_conn` only, and HTTPS stays fully
    verified against the configured name.
    """
    from requests.adapters import HTTPAdapter
    from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

    from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

    host = host.lower().rstrip('.')
    ips = [ips] if isinstance(ips, str) else list(ips)

    def pin(conn_cls):
        class Pinned(conn_cls):
            def _new_conn(self):
                if not hasattr(self, '_dns_host'):
                    # urllib3 internals changed: refuse rather than connect unpinned.
                    raise OutboundBlocked('blocked_address')
                if (self.host or '').lower() != host:
                    return super()._new_conn()
                original = self._dns_host
                last_error = None
                try:
                    for ip in ips:
                        self._dns_host = ip
                        try:
                            return super()._new_conn()
                        except (NewConnectionError, ConnectTimeoutError) as exc:
                            last_error = exc
                finally:
                    self._dns_host = original
                raise last_error
        return Pinned

    class HTTPPool(HTTPConnectionPool):
        ConnectionCls = pin(HTTPConnectionPool.ConnectionCls)

    class HTTPSPool(HTTPSConnectionPool):
        ConnectionCls = pin(HTTPSConnectionPool.ConnectionCls)

    class PinnedAdapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {'http': HTTPPool, 'https': HTTPSPool}

    return PinnedAdapter()


def safe_request(method, url, **kwargs):
    """requests.request for a URL that came from System configuration.

    Resolves the host once, refuses if any answer is a blocked address, then
    connects to that vetted address, so DNS can't be re-pointed (rebinding)
    between the check and the connection. Redirects stay off. Hosts listed in
    CONFIG_ALLOWED_PRIVATE_HOSTS skip the address check. Raises OutboundBlocked.
    """
    import requests

    parts = urlsplit(url)
    host = (parts.hostname or '').lower()
    kwargs.setdefault('allow_redirects', False)
    if _allowlisted(host):
        return requests.request(method, url, **kwargs)
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    ips = _vetted_ips(host, port)
    session = requests.Session()
    # An env proxy would resolve the name itself and defeat the pin.
    session.trust_env = False
    session.mount(f'{parts.scheme}://', _pinned_adapter(host, ips))
    try:
        resp = session.request(method, url, **kwargs)
    except Exception:
        session.close()
        raise
    if not kwargs.get('stream'):
        session.close()  # body already read; a streamed body releases on resp.close()
    return resp


def resolved_block_reason(url):
    """'' when `url` may be used right now, else a short code
    ('blocked_address' / 'dns_failed'). Call just before connecting to a URL
    that came from System configuration."""
    host = (urlsplit(url).hostname or '').lower()
    if _allowlisted(host):
        return ''
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, OSError):
        return 'dns_failed'
    for info in infos:
        try:
            if _ip_blocked(ipaddress.ip_address(info[4][0].split('%')[0])):
                return 'blocked_address'
        except ValueError:
            return 'blocked_address'
    return ''
