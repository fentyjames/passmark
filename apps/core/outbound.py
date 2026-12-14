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


def _name_blocked(host):
    host = host.lower().rstrip('.')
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
