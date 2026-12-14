"""Client IP for audit rows, rate limits and login sessions.

`X-Forwarded-For` is client-controlled except for the hops our own reverse
proxies append. TRUSTED_PROXY_COUNT says how many of those there are (0 =
none, use REMOTE_ADDR; local_server = 1 for nginx), so we read that many
entries from the right and never trust what the client prepended.
"""
import ipaddress

from django.conf import settings


def _valid(value):
    try:
        addr = ipaddress.ip_address((value or '').strip())
    except ValueError:
        return None
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped          # dual-stack sockets report IPv4 clients this way
    return str(addr)


def client_ip(request):
    if request is None:
        return None
    remote = _valid(request.META.get('REMOTE_ADDR'))
    hops = int(getattr(settings, 'TRUSTED_PROXY_COUNT', 0) or 0)
    if hops <= 0:
        return remote
    chain = [p for p in (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',') if p.strip()]
    if len(chain) < hops:
        return remote
    return _valid(chain[-hops]) or remote
