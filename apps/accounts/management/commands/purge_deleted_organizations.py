from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.models import Organization


class Command(BaseCommand):
    help = (
        'Permanently delete soft-deleted institutions whose retention period has expired, '
        'including all associated cascading settings and records.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report which institutions would be purged without actually deleting them.'
        )

    def handle(self, *args, **options):
        now = timezone.now()
        expired_orgs = list(Organization.objects.filter(is_deleted=True, retention_until__lte=now))
        count = len(expired_orgs)

        if count == 0:
            self.stdout.write(self.style.SUCCESS("No expired soft-deleted institutions to purge."))
            return

        dry_run = options.get('dry_run', False)
        for org in expired_orgs:
            if dry_run:
                self.stdout.write(f"[Dry Run] Would permanently delete: {org.name} (ID: {org.id}, expired at {org.retention_until})")
                continue
            name, org_id = org.name, org.id
            record_admin_action(None, 'INSTITUTION_PURGE', 'Organization', str(org_id),
                                before={'name': name, 'retention_until': org.retention_until},
                                after=None, reason='Retention period expired')
            org.hard_delete()
            self.stdout.write(self.style.SUCCESS(f"Purged institution and settings: {name} ({org_id})"))

        if dry_run:
            self.stdout.write(self.style.WARNING(f"Dry run complete. {count} institution(s) eligible for permanent purge."))
        else:
            self.stdout.write(self.style.SUCCESS(f"Successfully purged {count} institution(s) and all associated settings."))
