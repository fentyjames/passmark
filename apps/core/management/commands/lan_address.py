"""manage.py lan_address show|watch — the community network's address watcher.

show   prints the last recorded address as JSON; exit code 0 when the network
       name is on (Security settings), 3 when it is off (the serve script uses it).
watch  re-checks every --interval seconds and makes Jitsi and the LAN
       certificate follow a new address (apps/core/lan_watch.py).
"""
import json
import time

from django.core.management.base import BaseCommand

from apps.core import lan_network, lan_watch, runtime_config


class Command(BaseCommand):
    help = "Show or watch this server's community-network address."

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['show', 'watch'])
        parser.add_argument('--interval', type=int, default=15)

    def handle(self, *args, action, interval, **opts):
        if action == 'show':
            state = lan_network.read_state(lan_watch.STATE)
            state['current'] = lan_network.current_address()
            state['enabled'] = runtime_config.network()['enabled']
            self.stdout.write(json.dumps(state, indent=2))
            if not state['enabled']:
                raise SystemExit(3)
            return
        interval = max(5, interval)
        self.stdout.write(f'Watching the server address every {interval} s (Ctrl+C stops).')
        while True:
            try:
                changed = lan_watch.check_once()
                if changed:
                    self.stdout.write(f"Address {changed['old']} -> {changed['new']}")
            except Exception as e:   # keep watching; one bad pass must not end it
                self.stderr.write(f'lan_address: {type(e).__name__}: {e}')
            time.sleep(interval)
