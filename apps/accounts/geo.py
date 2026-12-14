"""Approximate location for a sign-in: country + city, nothing finer.

Offline-first: there is no lookup unless GEOIP_DB_PATH points at a local
GeoLite2-City database and the optional `geoip2` package is installed.
Private / loopback / CGNAT (Tailscale) addresses are the school network.
"""
import ipaddress
import logging
from functools import lru_cache

from django.conf import settings

logger = logging.getLogger(__name__)

SCHOOL_NETWORK = 'School network'
_CGNAT = ipaddress.ip_network('100.64.0.0/10')


def _is_local(addr):
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or (addr.version == 4 and addr in _CGNAT))


@lru_cache(maxsize=1)
def _reader():
    path = getattr(settings, 'GEOIP_DB_PATH', '')
    if not path:
        return None
    try:
        import geoip2.database
        return geoip2.database.Reader(path)
    except Exception:  # package missing or unreadable file: no location, never an error
        logger.warning('GeoIP database unavailable at GEOIP_DB_PATH; locations will be blank.')
        return None


def locate(ip):
    if not ip:
        return ('', '')
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ('', '')
    if _is_local(addr):
        return ('', SCHOOL_NETWORK)
    reader = _reader()
    if reader is None:
        return ('', '')
    try:
        rec = reader.city(str(addr))
        return ((rec.country.iso_code or '')[:2], (rec.city.name or '')[:100])
    except Exception:
        return ('', '')
