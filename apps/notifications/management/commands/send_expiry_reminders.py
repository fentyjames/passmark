"""Send exam-access expiry reminders now (3 days and 1 day before a
subscription or pack ends) -- the hourly notifications sweep does the same.
Safe to repeat: each reminder is sent once per grant, window and recipient."""
from django.core.management.base import BaseCommand

from apps.notifications.expiry_reminders import pending_count, send_expiry_reminders


class Command(BaseCommand):
    help = 'Send exam access expiry reminders to students and their approved guardians.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only count the reminders that would be sent.')

    def handle(self, *args, **opts):
        if opts['dry_run']:
            self.stdout.write(f'{pending_count()} reminder(s) would be sent.')
            return
        self.stdout.write(f'Sent {send_expiry_reminders()} reminder(s).')
