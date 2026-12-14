"""Scheduled platform maintenance tasks."""
import logging

from celery import shared_task
from django.conf import settings

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def nightly_platform_backup_task():
    """Back up the database, media and private evidence, then prune old archives.

    A failed backup is logged as an error and leaves the existing archives
    alone -- pruning only runs after a new archive was written."""
    from .backup import BackupError, PlatformBackupEngine, prune_old_backups
    engine = PlatformBackupEngine()
    try:
        archive, manifest = engine.create_backup()
    except BackupError:
        logger.exception('Nightly platform backup failed')
        return
    removed = prune_old_backups(engine.dest_dir, getattr(settings, 'BACKUP_KEEP', 7))
    logger.info('Platform backup %s written (%d members); pruned %d old archive(s).',
                archive.name, manifest['total_members'], len(removed))
