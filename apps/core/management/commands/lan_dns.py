"""manage.py lan_dns serve — the community network's DNS responder
(apps/core/lan_dns.py). Binds this server's current address on LAN_DNS_PORT,
follows address changes, and writes deploy/state/lan_dns.json every 30 s for
the diagnostics page (counts per device only, never names)."""
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.core import lan_dns, lan_network


class Command(BaseCommand):
    help = 'Run the local DNS responder for passmark.internal and the welcome pop-up.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['serve'])

    def handle(self, *args, **opts):
        port = settings.LAN_DNS_PORT
        server, bound, error = None, None, ''
        stats = lan_dns.ClientStats()
        last_status = 0.0
        while True:
            addr = lan_network.current_address()
            if addr != bound:
                if server:
                    server.stop()
                    server = None
                bound, error = None, ''
                if addr:
                    try:
                        server = lan_dns.LanDnsServer(addr, port)
                        server.stats = stats
                        server.start()
                        bound = addr
                        self.stdout.write(f'DNS responder on {addr}:{port}')
                    except OSError as e:
                        server, error = None, 'bind_failed'
                        self.stderr.write(f'lan_dns: cannot listen on {addr}:{port}: {e}')
            now = time.monotonic()
            if now - last_status >= 30 or not last_status:
                if server:
                    status = server.status()
                else:
                    status = {'running': False, 'bind': addr, 'port': port, 'error': error or 'no_address',
                              'clients': stats.snapshot(), 'queries_15m': 0}
                    status['updated_at'] = lan_dns._iso(time.time())
                lan_network.write_state(lan_dns.STATUS, status)
                last_status = now
            time.sleep(10)
            if error:          # retry a failed bind on the next pass
                bound = None
