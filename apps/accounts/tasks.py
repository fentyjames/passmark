from celery import shared_task

from . import sessions


@shared_task
def purge_login_records_task():
    """Hourly: expire idle sessions, drop login history past retention."""
    return sessions.purge_old_records()


@shared_task
def purge_request_audit_rows_task():
    """Nightly: drop per-request audit rows past AUDIT_LOG_RETENTION_DAYS."""
    from .audit_retention import purge_request_audit_rows
    return purge_request_audit_rows()


@shared_task
def flush_expired_tokens_task():
    """Nightly: drop expired refresh tokens (and their blacklist rows). They
    can no longer sign anyone in, so keeping them only grows the tables."""
    from django.core.management import call_command
    call_command('flushexpiredtokens')


@shared_task
def purge_deleted_organizations():
    """Nightly: permanently delete institutions whose recycle-bin retention
    has expired (same path as `manage.py purge_deleted_organizations`)."""
    from django.core.management import call_command
    call_command('purge_deleted_organizations')
