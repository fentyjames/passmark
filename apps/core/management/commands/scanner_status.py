"""Print the upload virus scanner's status (same dict as the admin
system_health 'scanner' key). Exits 1 when uploads are paused."""
import json
import sys

from django.core.management.base import BaseCommand

from apps.core.scanning import scanner_status


class Command(BaseCommand):
    help = 'Show ClamAV upload-scanner status; exit 1 if uploads are paused.'

    def handle(self, *args, **options):
        status = scanner_status()
        self.stdout.write(json.dumps(status, indent=2, sort_keys=True))
        if status['state'] in ('outdated', 'unavailable'):
            sys.exit(1)
