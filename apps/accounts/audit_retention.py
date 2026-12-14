"""Retention for per-request audit rows.

AuditLogMiddleware writes one row per API request (production/local_server).
Those rows are never chained and grow without bound, so they are dropped
after AUDIT_LOG_RETENTION_DAYS (0 = keep forever). This is the only path
allowed to remove AuditLog rows, and it removes only rows that look exactly
like a middleware row:

- no chain_seq (hash-chained admin actions are never touched, so
  verify_audit_chain keeps passing);
- action is one the middleware writes (READ/CREATE/UPDATE/DELETE/OTHER);
- request_data is exactly {'body_preview': ...} and response_data is empty.

Explicit rows written by views (course DELETE/PUBLISH, certificate REVOKE,
EXPORT, UPLOAD_BLOCKED, ...) carry other request_data keys and are kept.
Each purge that removes something appends one chained AUDIT_PURGE row.
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import AuditLog

MIDDLEWARE_ACTIONS = ('READ', 'CREATE', 'UPDATE', 'DELETE', 'OTHER')
BATCH = 500


def _is_request_row(request_data, response_data):
    return (isinstance(request_data, dict) and set(request_data) == {'body_preview'}
            and not response_data)


def purge_request_audit_rows(now=None, days=None):
    """Delete middleware rows older than the retention window.

    Returns {'deleted': n, 'cutoff': iso or None}."""
    days = int(getattr(settings, 'AUDIT_LOG_RETENTION_DAYS', 365) if days is None else days)
    if days <= 0:
        return {'deleted': 0, 'cutoff': None}
    cutoff = (now or timezone.now()) - timedelta(days=days)
    candidates = (AuditLog.objects
                  .filter(chain_seq__isnull=True, action__in=MIDDLEWARE_ACTIONS,
                          created_at__lt=cutoff)
                  .values_list('id', 'request_data', 'response_data'))
    deleted = 0
    last_id = None
    while True:
        page = candidates.order_by('id')
        if last_id is not None:
            page = page.filter(id__gt=last_id)
        page = list(page[:BATCH])
        if not page:
            break
        last_id = page[-1][0]
        ids = [pk for pk, req, resp in page if _is_request_row(req, resp)]
        if ids:
            with transaction.atomic():
                # AuditLogQuerySet.delete() refuses on purpose; a raw delete of
                # rows matched above is the sanctioned exception.
                qs = AuditLog.objects.filter(pk__in=ids)
                deleted += qs._raw_delete(qs.db)
    if deleted:
        from .audit_chain import record_admin_action
        record_admin_action(None, 'AUDIT_PURGE', 'audit_log', extra={
            'deleted': deleted, 'older_than': cutoff.isoformat(), 'retention_days': days})
    return {'deleted': deleted, 'cutoff': cutoff.isoformat()}
