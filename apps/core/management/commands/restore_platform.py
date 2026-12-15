"""Django management command: restore_platform.

Validates and restores a platform backup archive created by backup_platform.

Usage:
  # Preflight verification without modifying state:
  python manage.py restore_platform <path/to/archive.tar.gz> --verify-only

  # Verified destructive restoration (requires explicit confirmation):
  python manage.py restore_platform <path/to/archive.tar.gz> --confirm
"""
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from apps.core.backup import (
    PlatformRestoreEngine, BackupError, BackupVerificationError, BackupSecurityError
)


class Command(BaseCommand):
    help = "Verify or safely restore a platform backup archive."

    def add_arguments(self, parser):
        parser.add_argument(
            'archive',
            type=str,
            help="Path to the backup archive (.tar.gz)."
        )
        parser.add_argument(
            '--verify-only',
            action='store_true',
            help="Perform full integrity verification and output preflight summary without touching state."
        )
        parser.add_argument(
            '--confirm',
            action='store_true',
            help="Explicit confirmation required to execute a destructive restoration."
        )
        parser.add_argument(
            '--no-media',
            action='store_true',
            help="Restore database only; skip media files."
        )
        parser.add_argument(
            '--allow-unsigned',
            action='store_true',
            help="Accept a trusted archive created before backup manifests were signed "
                 "(file checksums are still verified)."
        )
        parser.add_argument(
            '--no-input',
            action='store_true',
            help="Skip interactive confirmation prompt when --confirm is present."
        )

    def handle(self, *args, **options):
        archive_path = Path(options['archive']).resolve()
        verify_only = options.get('verify_only', False)
        confirm = options.get('confirm', False)
        restore_media = not options.get('no_media', False)
        no_input = options.get('no_input', False)

        if not archive_path.exists():
            raise CommandError(f"Backup archive does not exist: {archive_path}")

        self.stdout.write(self.style.MIGRATE_HEADING("=== PassMark Online Restore Engine ==="))
        self.stdout.write(f"Archive: {archive_path}")

        engine = PlatformRestoreEngine(archive_path, allow_unsigned=options.get('allow_unsigned', False))

        # Always run verification first
        self.stdout.write("Running preflight validation and cryptographic checksum verification...")
        try:
            manifest = engine.verify_archive()
        except BackupSecurityError as se:
            raise CommandError(self.style.ERROR(f"SECURITY ALERT - Archive validation failed: {se}"))
        except BackupVerificationError as ve:
            raise CommandError(self.style.ERROR(f"VERIFICATION FAILURE - Archive is corrupted or tampered: {ve}"))
        except Exception as e:
            raise CommandError(f"Verification error: {e}")

        # Display preflight summary
        files = manifest.get('files', {})
        media_count = sum(1 for k in files if k.startswith('media/'))
        finance_count = sum(1 for k in files if k.startswith('private_finance/'))

        self.stdout.write(self.style.SUCCESS("[OK] Archive passed all integrity and security checks:"))
        self.stdout.write(f"  Platform:         {manifest.get('platform')}")
        self.stdout.write(f"  Created at:       {manifest.get('created_at')}")
        self.stdout.write(f"  Database Engine:  {manifest.get('database_engine')}")
        self.stdout.write(f"  Total Members:    {manifest.get('total_members')}")
        self.stdout.write(f"  Media Files:      {media_count} (Finance: {finance_count})")
        self.stdout.write(f"  Manifest Version: {manifest.get('manifest_version')}")

        if verify_only:
            self.stdout.write(self.style.SUCCESS(
                "\n[SUCCESS] Verify-only mode: No changes were made to the database, media, or running application."
            ))
            return

        if not confirm:
            self.stdout.write(self.style.WARNING(
                "\n[ATTENTION] Destructive restore mode was NOT requested.\n"
                "To restore this archive and overwrite current data, re-run with:\n"
                f"  python manage.py restore_platform \"{archive_path}\" --confirm"
            ))
            return

        # Explicit confirmation
        if not no_input:
            self.stdout.write(self.style.WARNING(
                "\nWARNING: This will replace the active database and overwrite media files with the archive contents."
            ))
            val = input("Type 'RESTORE' to continue with the restore operation: ")
            if val.strip() != 'RESTORE':
                self.stdout.write(self.style.NOTICE("Restore cancelled by user."))
                return

        self.stdout.write("\nProceeding with platform restoration...")
        try:
            result = engine.restore(confirm=True, restore_media=restore_media)
            self.stdout.write(self.style.SUCCESS(
                f"\n[OK] Platform successfully restored!\n"
                f"  Database engine:       {result['database_engine']}\n"
                f"  Media files restored:  {result['media_files_restored']}\n"
                f"  Status:                COMPLETED\n"
            ))
        except BackupError as be:
            raise CommandError(f"Restoration failed: {be}")
        except Exception as e:
            raise CommandError(f"Unexpected restoration error: {e}")
