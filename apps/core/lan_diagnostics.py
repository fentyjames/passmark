"""Network diagnostics for super admins (`/admin-tools/network/`).

Everything the server checks is either on this machine (loopback, its own
address, files under deploy/) or an access point listed in LAN_ACCESS_POINTS
(env only, private IPv4 only). No address comes from a request.

"Devices" are the devices that used the network's name lookups in the last
15 minutes (the router's own device list isn't readable without per-brand
router access). Only counts per device are known, never the names looked up.
"""
import ipaddress
import re
import ssl
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from django.conf import settings
from django.utils import timezone as djtz

from . import lan_network, runtime_config

DNS_STALE_SECONDS = 90
PING_TIMEOUT = 3
CERT_WARN_DAYS = 30


# ── probes (monkeypatched in tests) ───────────────────────────────────────

def resolve_name(address):
    """Ask our own responder for the name; the address it answered, or None."""
    from dnslib import QTYPE, DNSRecord
    if not address:
        return None
    try:
        raw = DNSRecord.question(lan_network.NAME).send(address, settings.LAN_DNS_PORT, timeout=1)
        reply = DNSRecord.parse(raw)
    except Exception:
        return None
    for rr in reply.rr:
        if rr.rtype == QTYPE.A:
            return str(rr.rdata)
    return None


def jitsi_probe():
    """Fetch this machine's Jitsi config.js; reachable + its websocket host."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE   # loopback, our own cert: reachability only
    try:
        with urllib.request.urlopen('https://127.0.0.1:8443/config.js', timeout=3, context=ctx) as r:
            text = r.read(512 * 1024).decode('utf-8', 'replace')
    except Exception:
        return {'reachable': False, 'websocket_host': None}
    m = re.search(r"websocket\s*[:=]\s*['\"]wss://([^/'\"]+)", text)
    return {'reachable': True, 'websocket_host': m.group(1) if m else None}


def ping(ip):
    """Round-trip ms, or None. argv only, no shell."""
    if sys.platform == 'win32':
        argv = ['ping', '-n', '1', '-w', '1000', ip]
    else:
        argv = ['ping', '-c', '1', '-W', '1', ip]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=PING_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    m = re.search(r'time[=<]\s*([\d.]+)\s*ms', done.stdout or '')
    return float(m.group(1)) if m else 0.0


def mac_from_ipconfig(text, ip):
    """The 'Physical Address' of the adapter block holding this IPv4."""
    for block in re.split(r'\r?\n(?=\S)', text or ''):
        if re.search(rf'IPv4 Address[ .]*:\s*{re.escape(ip)}\b', block):
            m = re.search(r'Physical Address[ .]*:\s*([0-9A-Fa-f-]{17})', block)
            if m:
                return m.group(1).upper()
    return None


def server_mac(ip):
    if not ip:
        return None
    try:
        if sys.platform == 'win32':
            out = subprocess.run(['ipconfig', '/all'], capture_output=True, text=True, timeout=5).stdout
            return mac_from_ipconfig(out, ip)
        addrs = subprocess.run(['ip', '-o', '-4', 'addr'], capture_output=True, text=True, timeout=5).stdout
        m = re.search(rf'^\d+:\s+(\S+)\s+inet\s+{re.escape(ip)}/', addrs, re.M)
        if not m:
            return None
        link = subprocess.run(['ip', '-o', 'link', 'show', m.group(1)],
                              capture_output=True, text=True, timeout=5).stdout
        m = re.search(r'link/ether\s+([0-9a-f:]{17})', link)
        return m.group(1).upper() if m else None
    except (OSError, subprocess.SubprocessError):
        return None


def access_points():
    out = []
    for item in getattr(settings, 'LAN_ACCESS_POINTS', []) or []:
        name, sep, ip = str(item).partition('=')
        if not sep:
            continue
        try:
            addr = ipaddress.ip_address(ip.strip())
        except ValueError:
            continue
        if addr.version != 4 or not addr.is_private or addr.is_loopback:
            continue
        out.append((name.strip()[:40] or ip.strip(), str(addr)))
    return out


# ── certificate ────────────────────────────────────────────────────────────

def _certs_dir():
    return Path(settings.BASE_DIR) / 'deploy' / 'certs'


def _cert_info(address):
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    info = {'leaf_expires': None, 'covers_name': False, 'covers_address': False,
            'key_matches': None, 'jitsi_same': None, 'root_expires': None}
    try:
        leaf = x509.load_pem_x509_certificate((_certs_dir() / 'lan.crt').read_bytes())
    except (OSError, ValueError):
        return info
    info['leaf_expires'] = leaf.not_valid_after_utc.isoformat()
    try:
        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        info['covers_name'] = lan_network.NAME in san.get_values_for_type(x509.DNSName)
        info['covers_address'] = bool(address) and any(
            str(i) == address for i in san.get_values_for_type(x509.IPAddress))
    except x509.ExtensionNotFound:
        pass
    pub = leaf.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)
    try:
        key = serialization.load_pem_private_key((_certs_dir() / 'lan.key').read_bytes(), None)
        info['key_matches'] = key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) == pub
    except (OSError, ValueError, TypeError):
        info['key_matches'] = None
    from . import lan_watch
    jdir = lan_watch.jitsi_cert_dir()
    if jdir is not None:
        try:
            info['jitsi_same'] = (jdir / 'cert.crt').read_bytes() == (_certs_dir() / 'lan.crt').read_bytes()
        except OSError:
            info['jitsi_same'] = None
    try:
        root = x509.load_pem_x509_certificate((_certs_dir() / 'lan-root-ca.crt').read_bytes())
        info['root_expires'] = root.not_valid_after_utc.isoformat()
    except (OSError, ValueError):
        pass
    return info


# ── the report ─────────────────────────────────────────────────────────────

def _parse_time(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _jvb_address():
    from . import lan_watch
    try:
        for line in lan_watch.jitsi_env_path().read_text(encoding='utf-8').splitlines():
            if line.startswith('JVB_ADVERTISE_IPS='):
                return line.split('=', 1)[1].strip()
    except OSError:
        pass
    return None


def _signed_in(ips):
    from apps.accounts.models import LoginSession
    from apps.accounts.session_admin import live_q
    wanted = set(ips) | {'::ffff:' + ip for ip in ips}
    out = {}
    rows = (LoginSession.objects.filter(live_q(), ip_address__in=wanted)
            .select_related('user').order_by('-last_activity_at')[:500])
    for s in rows:
        ip = (s.ip_address or '').removeprefix('::ffff:')
        names = out.setdefault(ip, [])
        ident = s.user.display_identifier
        if ident not in names:
            names.append(ident)
    return out


def collect():
    cfg = runtime_config.network()
    ips = lan_network.lan_ipv4s()
    address = lan_network.current_address()
    checks = []

    def check(id_, ok, bad_level='bad'):
        checks.append({'id': id_, 'level': 'ok' if ok else bad_level})

    addr_state = lan_network.read_state('lan_address')
    check('address', bool(address))
    if cfg['address_mode'] == 'fixed' and cfg['fixed_address'] not in ips:
        checks.append({'id': 'fixed_address_missing', 'level': 'warn'})

    resolved = resolve_name(address)
    check('name', bool(address) and resolved == address)

    dns = lan_network.read_state('lan_dns')
    updated = _parse_time(dns.get('updated_at'))
    stale = updated is None or datetime.now(timezone.utc) - updated > timedelta(seconds=DNS_STALE_SECONDS)
    check('dns', bool(dns.get('running')) and not stale)
    check('upstream', dns.get('upstream_ok') is not False, 'warn')

    clients = dns.get('clients') or [] if not stale else []
    signed = _signed_in([c.get('ip', '') for c in clients])
    devices = [{'ip': c.get('ip'), 'first_seen': c.get('first_seen'), 'last_seen': c.get('last_seen'),
                'queries_15m': c.get('queries_15m', 0), 'signed_in': signed.get(c.get('ip'), [])}
               for c in clients]

    aps = []
    for name, ip in access_points():
        ms = ping(ip)
        aps.append({'name': name, 'ip': ip, 'ms': ms})
        check(f'access_point:{name}', ms is not None)

    jitsi = jitsi_probe()
    jvb = _jvb_address()
    check('jitsi', jitsi['reachable'])
    check('jitsi_name', jitsi['websocket_host'] == f'{lan_network.NAME}:8443'
          or jitsi['websocket_host'] == lan_network.NAME, 'warn')
    check('jvb', bool(address) and jvb == address, 'warn')

    cert = _cert_info(address)
    check('cert_name', cert['covers_name'])
    check('cert_address', cert['covers_address'], 'warn')
    check('cert_key', cert['key_matches'] is not False)
    expires = _parse_time(cert['leaf_expires'])
    check('cert_expiry', expires is not None and expires - djtz.now() > timedelta(days=CERT_WARN_DAYS), 'warn')
    check('jitsi_cert', cert['jitsi_same'] is not False, 'warn')

    return {
        'enabled': cfg['enabled'],
        'name': lan_network.NAME,
        'address': {'current': address, 'all': ips, 'mode': cfg['address_mode'],
                    'fixed_address': cfg['fixed_address'],
                    'changed_at': addr_state.get('changed_at'), 'previous': addr_state.get('previous')},
        'resolved': resolved,
        'dns': {'running': bool(dns.get('running')) and not stale, 'bind': dns.get('bind'),
                'upstream_ok': dns.get('upstream_ok'), 'queries_15m': dns.get('queries_15m', 0),
                'updated_at': dns.get('updated_at'), 'error': dns.get('error')},
        'popup': {'on': False,
                  'grace_hours': cfg.get('welcome_grace_hours', 0),
                  'continued': 0},
        'devices': devices,
        'access_points': aps,
        'jitsi': {**jitsi, 'jvb_address': jvb, 'jwt_enabled': runtime_config.meetings()['jwt_enabled']},
        'certificate': cert,
        'router_steps': {'address': address, 'mac': server_mac(address)},
        'checks': checks,
    }
