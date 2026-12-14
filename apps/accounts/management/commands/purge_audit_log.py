from django.core.management.base import BaseCommand

from apps.accounts.audit_retention import purge_request_audit_rows


class Command(BaseCommand):
    help = ('Delete per-request audit rows (AuditLogMiddleware) older than '
            'AUDIT_LOG_RETENTION_DAYS. Chained admin rows and explicit action '
            'rows are never removed.')

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=None,
                            help='Override AUDIT_LOG_RETENTION_DAYS for this run (0 = keep all).')

    def handle(self, *args, **opts):
        result = purge_request_audit_rows(days=opts['days'])
        self.stdout.write(f"Deleted {result['deleted']} request audit rows"
                          + (f" older than {result['cutoff']}." if result['cutoff'] else ' (retention off).'))
