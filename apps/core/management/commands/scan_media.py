"""Scan files already in MEDIA_ROOT and REPORT infections. Never deletes,
moves or modifies anything: an admin decides what to do with the report.

    manage.py scan_media [--path SUBDIR] [--dry-run]
"""
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.scanning import INFECTED, UNAVAILABLE, scan_file


class Command(BaseCommand):
    help = 'Report malware in existing uploaded files (read-only).'

    def add_arguments(self, parser):
        parser.add_argument('--path', default='', help='Subdirectory of MEDIA_ROOT to scan.')
        parser.add_argument('--dry-run', action='store_true', help='List files only; scan nothing.')

    def handle(self, *args, path='', dry_run=False, **options):
        root = Path(settings.MEDIA_ROOT).resolve()
        base = (root / path).resolve() if path else root
        if root != base and root not in base.parents:
            raise CommandError('--path must be inside MEDIA_ROOT.')
        if not base.is_dir():
            raise CommandError(f'No such directory: {base}')
        files = sorted(p for p in base.rglob('*') if p.is_file())
        if dry_run:
            for p in files:
                self.stdout.write(str(p.relative_to(root)))
            self.stdout.write(f'Summary (dry run): {len(files)} file(s) would be scanned')
            return
        scanned = infected = unavailable = 0
        for p in files:
            with open(p, 'rb') as fh:
                verdict = scan_file(fh)
            scanned += 1
            if verdict.status == INFECTED:
                infected += 1
                self.stdout.write(f'{p.relative_to(root)}: {verdict.signature}')
            elif verdict.status == UNAVAILABLE:
                unavailable += 1
                self.stderr.write(f'Scanner unavailable ({verdict.reason}); stopping.')
                self.stdout.write(f'Summary: scanned={scanned} infected={infected} unavailable={unavailable}')
                sys.exit(2)
        self.stdout.write(f'Summary: scanned={scanned} infected={infected} unavailable={unavailable}')
