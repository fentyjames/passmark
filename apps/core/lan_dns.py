"""Local DNS responder for the community network (`manage.py lan_dns serve`).

The main router hands this server out as the network's DNS server. It answers:

- passmark.internal / passmark.local (A) -> this server's current address;
- the phones' internet-check names -> this server, while the welcome pop-up is
  on (lan_network.CHECK_HOSTS), so they open the PassMark welcome page;
- everything else -> forwarded to LAN_DNS_UPSTREAM (env only), SERVFAIL when
  no upstream answers.

Privacy: only per-device counts are kept. The names people look up are never
stored or logged (dnslib's own request logging is switched off).
"""
import ipaddress
import logging
import threading
import time
from datetime import datetime, timezone

from dnslib import QTYPE, RCODE, RR, A, DNSRecord
from dnslib.server import BaseResolver, DNSServer
from django.conf import settings

from . import lan_network

logger = logging.getLogger(__name__)

TTL = 30
FORWARD_TIMEOUT = 2
WINDOW = 15 * 60
STATUS = 'lan_dns'


def decide(qname, qtype, cfg, address):
    """('local', ip) | ('empty', None) | ('forward', None) for one question."""
    name = lan_network.normalize_host(qname)
    if not cfg.get('enabled'):
        return ('forward', None)   # switched off: behave like a plain forwarder
    ours = name in lan_network.NAMES or (
        cfg.get('welcome_popup') and name in lan_network.CHECK_HOSTS)
    if not ours:
        return ('forward', None)
    if qtype in ('A', 'ANY') and address:
        return ('local', address)
    return ('empty', None)


def upstreams():
    """LAN_DNS_UPSTREAM without this machine's own or loopback addresses (a
    router set to forward back to us would otherwise loop)."""
    own = set(lan_network.lan_ipv4s())
    out = []
    for raw in getattr(settings, 'LAN_DNS_UPSTREAM', []):
        try:
            ip = ipaddress.ip_address(str(raw).strip())
        except ValueError:
            continue
        if ip.is_loopback or ip.is_unspecified or str(ip) in own or str(ip) in out:
            continue
        out.append(str(ip))
    return out


def forward(request):
    """Ask each upstream in turn; SERVFAIL if none answers."""
    for up in upstreams():
        try:
            reply = DNSRecord.parse(request.send(up, 53, timeout=FORWARD_TIMEOUT))
        except Exception:   # timeout, refused, garbage: try the next one
            continue
        reply.header.id = request.header.id
        return reply
    reply = request.reply()
    reply.header.rcode = RCODE.SERVFAIL
    return reply


class ClientStats:
    """Per-client query counts for the last 15 minutes. No names."""

    def __init__(self):
        self._lock = threading.Lock()
        self._clients = {}   # ip -> {'first': t, 'times': [t, ...]}

    def seen(self, ip, now=None):
        now = time.time() if now is None else now
        with self._lock:
            c = self._clients.setdefault(ip, {'first': now, 'times': []})
            c['times'].append(now)

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        cutoff = now - WINDOW
        out = []
        with self._lock:
            for ip in list(self._clients):
                c = self._clients[ip]
                c['times'] = [t for t in c['times'] if t >= cutoff]
                if not c['times']:
                    del self._clients[ip]
                    continue
                out.append({'ip': ip, 'first_seen': _iso(c['first']),
                            'last_seen': _iso(c['times'][-1]), 'queries_15m': len(c['times'])})
        return sorted(out, key=lambda r: r['last_seen'], reverse=True)


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec='seconds')


class _QuietLogger:
    """dnslib calls logger.log_request/log_reply/... with the query in hand;
    every one of them is a no-op here so no name is ever printed."""

    def __getattr__(self, name):
        return lambda *a, **k: None


class _Resolver(BaseResolver):
    def __init__(self, owner):
        self.owner = owner

    def resolve(self, request, handler):
        try:
            self.owner.stats.seen(handler.client_address[0])
        except Exception:
            pass
        qtype = QTYPE.get(request.q.qtype, str(request.q.qtype))
        kind, ip = decide(str(request.q.qname), qtype, self.owner.config_fn(), self.owner.address_fn())
        if kind == 'forward':
            reply = forward(request)
            self.owner.upstream_ok = reply.header.rcode != RCODE.SERVFAIL
            return reply
        reply = request.reply()
        if kind == 'local':
            reply.add_answer(RR(request.q.qname, QTYPE.A, rdata=A(ip), ttl=TTL))
        return reply


class LanDnsServer:
    """UDP + TCP responder on one address."""

    def __init__(self, bind, port, address_fn=None, config_fn=None):
        from . import runtime_config
        self.bind, self.port = bind, port
        self.address_fn = address_fn or lan_network.current_address
        self.config_fn = config_fn or runtime_config.network
        self.stats = ClientStats()
        self.upstream_ok = None
        resolver = _Resolver(self)
        self._servers = [DNSServer(resolver, port=port, address=bind, tcp=tcp, logger=_QuietLogger())
                         for tcp in (False, True)]

    def start(self):
        for s in self._servers:
            s.start_thread()

    def stop(self):
        # dnslib's stop() only ends the serve loop; close the socket too, or a
        # later server on the same address (reuse is on) binds beside it and
        # Windows hands the queries to the dead one
        for s in self._servers:
            try:
                s.stop()
            except Exception:
                pass
            try:
                s.server.server_close()
            except Exception:
                pass

    def status(self):
        clients = self.stats.snapshot()
        return {'running': True, 'bind': self.bind, 'port': self.port,
                'upstream_ok': self.upstream_ok,
                'updated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                'queries_15m': sum(c['queries_15m'] for c in clients),
                'clients': clients}
