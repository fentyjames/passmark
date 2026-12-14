"""The community network's fixed name and this server's current address.

One module owns these so the DNS responder (`manage.py lan_dns`), the address
watcher (`manage.py lan_address`), the welcome pop-up middleware and the
diagnostics page all agree. See docs/lan_network.md.

Nothing here touches the database at import time (settings import it).
"""
import json
import os
import socket
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.cache import cache

NAME = 'passmark.internal'
# .local is answered too (older QR codes and bookmarks), but Apple devices only
# ask mDNS for it, so NAME is the one PassMark advertises.
NAMES = ('passmark.internal', 'passmark.local')

_APPLE_OK = '<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>'
_ANDROID = {'/generate_204': (204, 'text/plain', '')}

# The hosts phones and laptops probe to decide "is there internet / a sign-in
# page?" -> path -> the answer that means "online". www.apple.com is left out
# on purpose: answering it ourselves would break apple.com browsing.
CHECK_HOSTS = {
    'connectivitycheck.gstatic.com': dict(_ANDROID),
    'clients3.google.com': dict(_ANDROID),
    'connectivitycheck.android.com': dict(_ANDROID),
    'captive.apple.com': {'/hotspot-detect.html': (200, 'text/html', _APPLE_OK),
                          '/': (200, 'text/html', _APPLE_OK)},
    'www.msftconnecttest.com': {'/connecttest.txt': (200, 'text/plain', 'Microsoft Connect Test')},
    'www.msftncsi.com': {'/ncsi.txt': (200, 'text/plain', 'Microsoft NCSI')},
    'detectportal.firefox.com': {'/success.txt': (200, 'text/plain', 'success\n')},
    'nmcheck.gnome.org': {'/check_network_status.txt': (200, 'text/plain', 'NetworkManager is online\n')},
}

STATE_DIR = Path(settings.BASE_DIR) / 'deploy' / 'state'
_ADDR_KEY = 'lan:addr'
_ADDR_TTL = 10


def normalize_host(host):
    """'PassMark.INTERNAL.:80' -> 'passmark.internal' (IPv6 literals untouched)."""
    host = (host or '').strip().lower()
    if host.startswith('['):
        return host.split(']')[0] + ']'
    if host.count(':') == 1:
        host = host.split(':', 1)[0]
    return host.rstrip('.')


def _host_kind_private(ip):
    from . import runtime_config
    return runtime_config.host_kind(ip) == 'private' and not ip.startswith('169.254.')


def lan_ipv4s():
    """This machine's private IPv4 addresses, primary route first. The UDP
    connect sends nothing; it only asks the OS which interface it would use."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('10.255.255.255', 1))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    out = []
    for ip in found:
        if ip not in out and _host_kind_private(ip):
            out.append(ip)
    return out


def current_address():
    """The address the name points at: the fixed one while it still belongs to
    this machine, else the primary private address, else None."""
    cached = cache.get(_ADDR_KEY)
    if cached is not None:
        return cached or None
    from . import runtime_config
    ips = lan_ipv4s()
    cfg = runtime_config.network()
    if cfg['address_mode'] == 'fixed' and cfg['fixed_address'] in ips:
        addr = cfg['fixed_address']
    else:
        addr = ips[0] if ips else ''
    cache.set(_ADDR_KEY, addr, _ADDR_TTL)
    return addr or None


def read_state(name):
    try:
        data = json.loads((STATE_DIR / f'{name}.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(name, data):
    """Atomic write, so a reader never sees half a file."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE_DIR, prefix=f'.{name}.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, sort_keys=True)
        os.replace(tmp, STATE_DIR / f'{name}.json')
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


from .lan_hosts import trusted_origins  # noqa: E402,F401  (one definition, settings-safe)
