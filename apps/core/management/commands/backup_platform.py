"""Django management command: backup_platform.

Creates an atomic, checksum-verified, encrypted or compressed archive of:
1. The application database (SQLite / PostgreSQL).
2. Application media (MEDIA_ROOT) and private evidence (FINANCE_PRIVATE_ROOT,
   REGISTRATION_PRIVATE_ROOT).
3. Cryptographic manifest with SHA-256 integrity verification.

Usage:
  python manage.py backup_platform [--dest=<path>] [--no-finance] [--no-registrations] [--keep=N]
"""
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from apps.core.backup import PlatformBackupEngine, BackupError, prune_old_backups


class Command(BaseCommand):
    help = "Create an atomic, checksum-verified platform backup archive."

    def add_arguments(self, parser):
        parser.add_argument(
            '--dest',
            type=str,
            default=None,
            help="Destination directory for the backup archive (defaults to 'backups/')."
        )
        parser.add_argument(
            '--no-finance',
            action='store_true',
            help="Exclude private finance payment evidence from the backup archive."
        )
        parser.add_argument(
            '--no-registrations',
            action='store_true',
            help="Exclude registration supporting documents from the backup archive."
        )
        parser.add_argument(
            '--keep',
            type=int,
            default=0,
            help="After a successful backup, keep only the newest N archives in the destination."
        )

    def handle(self, *args, **options):
        dest_str = options.get('dest')
        dest_dir = Path(dest_str) if dest_str else None
        include_finance = not options.get('no_finance')

        self.stdout.write(self.style.MIGRATE_HEADING("=== PassMark Online Platform Backup ==="))
        if dest_dir:
            self.stdout.write(f"Destination: {dest_dir}")
        self.stdout.write(f"Include private finance files: {include_finance}")

        include_registrations = not options.get('no_registrations')
        self.stdout.write(f"Include registration documents: {include_registrations}")

        engine = PlatformBackupEngine(dest_dir=dest_dir, include_private_finance=include_finance,
                                      include_private_registrations=include_registrations)

        try:
            archive_path, manifest = engine.create_backup()
            size_mb = archive_path.stat().st_size / (1024 * 1024)

            self.stdout.write(self.style.SUCCESS(
                f"\n[OK] Platform backup created successfully!\n"
                f"  Archive:       {archive_path}\n"
                f"  Size:          {size_mb:.2f} MB\n"
                f"  Database:      {manifest['database_engine']} (database.dump)\n"
                f"  Total members: {manifest['total_members']}\n"
                f"  Created at:    {manifest['created_at']}\n"
            ))
            if options.get('keep'):
                for old in prune_old_backups(engine.dest_dir, options['keep']):
                    self.stdout.write(f"  Pruned old backup: {old.name}")
        except BackupError as e:
            raise CommandError(f"Backup failed: {e}")
        except Exception as e:
            raise CommandError(f"Unexpected backup error: {e}")
