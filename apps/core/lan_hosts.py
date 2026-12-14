"""Host lists for the settings modules. Imported while settings load, so it
must not touch django.conf.settings at import time (lan_network does)."""
import time

NAMES = ('passmark.internal', 'passmark.local')


def trusted_origins(hosts):
    """CSRF origins for each host: port 443 (no port), the app port and Jitsi."""
    out = []
    for h in dict.fromkeys(hosts):
        if h in ('*', '', '0.0.0.0'):
            continue
        out += [f'https://{h}', f'https://{h}:8001', f'https://{h}:8443']
    return out


class LanAllowedHosts(list):
    """ALLOWED_HOSTS that also holds this machine's current private addresses,
    re-read every 10 s, so a new address works without restarting daphne.
    Django's validate_host() iterates the setting on every request."""
    _cache = (0.0, [])
    _TTL = 10.0

    def _current(self):
        stamp, ips = LanAllowedHosts._cache
        now = time.monotonic()
        if now - stamp > self._TTL or stamp == 0.0:
            from . import lan_network
            try:
                ips = list(lan_network.lan_ipv4s())
            except Exception:   # never break host validation over a lookup
                ips = []
            LanAllowedHosts._cache = (now, ips)
        return ips

    def __iter__(self):
        static = list(super().__iter__())
        return iter(static + [ip for ip in self._current() if ip not in static])

    def __contains__(self, host):
        return super().__contains__(host) or host in self._current()

    def __len__(self):
        return len(list(iter(self)))
