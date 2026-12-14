"""Start, stop or check this machine's helper services (ClamAV, Jitsi,
MediaMTX) — the same commands as the Security settings buttons
(apps/core/service_control.py). deploy/serve-lan-https.ps1 runs
`services start` before daphne. Works without SERVICE_CONTROL_ENABLED: whoever
runs manage.py already has a shell on the server.

    manage.py services status
    manage.py services start [clamav jitsi mediamtx]
    manage.py services stop  [clamav jitsi mediamtx]
    manage.py services start --wait 600   # also wait until ClamAV answers

Every run ends with a line saying whether uploads are being scanned
(scanning.effective_backend(): the Security-settings switch wins over env).
"""
import time

from django.core.management.base import BaseCommand, CommandError

from apps.core import scanning, service_control

MESSAGES = {
    service_control.DOCKER_UNAVAILABLE: 'Docker is not running and could not be started',
    service_control.NOT_SET_UP: 'not set up on this machine (see docs/service_control.md)',
    service_control.COMMAND_FAILED: 'docker command failed (details in the server log)',
    service_control.TIMEOUT: 'docker command timed out',
}


class Command(BaseCommand):
    help = 'Start, stop or show ClamAV / Jitsi / MediaMTX on this machine (Docker).'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=('status', *service_control.ACTIONS))
        parser.add_argument('services', nargs='*', choices=service_control.SERVICES,
                            help='default: all')
        parser.add_argument('--wait', type=int, default=0, metavar='SECONDS',
                            help='after start: wait up to SECONDS for ClamAV to answer '
                                 '(it loads its definitions for a few minutes); fail if it does not')

    def handle(self, *args, action, services, wait=0, **options):
        if service_control.in_container():
            raise CommandError('Refusing to control Docker from inside a container.')
        names = services or list(service_control.SERVICES)
        failed = False
        started = set()
        if action != 'status':
            if action == 'start':
                self.stdout.write('Checking Docker (starting Docker Desktop if needed)...')
            for key in names:
                error = service_control.run_action(key, action)
                if error:
                    failed = True
                    self.stdout.write(self.style.WARNING(f'  {key}: {MESSAGES.get(error, error)}'))
                    if error == service_control.DOCKER_UNAVAILABLE:
                        break
                else:
                    started.add(key)
                    self.stdout.write(self.style.SUCCESS(f'  {key}: {action} ok'))
        if action == 'start' and wait > 0 and 'clamav' in started:
            if not self._wait_for_clamav(wait):
                failed = True
        info = service_control.status()
        self.stdout.write(f"Docker: {'running' if info['docker'] else 'not running'}")
        for row in info['services']:
            if row['key'] in names:
                state = row['state']
                if state == 'stopped' and action == 'start' and row['key'] in started:
                    state = 'starting (still loading, can take a few minutes)'
                self.stdout.write(f"  {row['key']:<9} {state}")
        backend = scanning.effective_backend()
        if backend == 'clamd':
            self.stdout.write('Upload scanning: on (ClamAV)')
        else:
            self.stdout.write(self.style.WARNING(
                f'Upload scanning: OFF ({backend}) - turn it on in Security settings'))
        if failed:
            raise CommandError('Some services could not be changed.')

    def _wait_for_clamav(self, seconds):
        self.stdout.write(f'Waiting up to {seconds}s for ClamAV to load its definitions...')
        deadline = time.monotonic() + seconds
        while True:
            if scanning.probe_clamd()['reachable']:
                self.stdout.write(self.style.SUCCESS('  clamav: answering'))
                return True
            if time.monotonic() >= deadline:
                self.stdout.write(self.style.WARNING(f'  clamav: not answering after {seconds}s'))
                return False
            time.sleep(5)
