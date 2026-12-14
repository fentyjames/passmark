"""Send queued SMS now -- for deployments without Celery beat, or to flush
the queue after the server's internet connection comes back."""
from django.core.management.base import BaseCommand

from apps.notifications.sms import dispatch_due, is_enabled


class Command(BaseCommand):
    help = 'Send queued SMS messages that are due.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=500)

    def handle(self, *args, **opts):
        if not is_enabled():
            self.stdout.write('SMS is disabled (SMS_BACKEND=disabled); nothing sent.')
            return
        n = dispatch_due(limit=opts['limit'])
        self.stdout.write(f'Processed {n} message(s).')
