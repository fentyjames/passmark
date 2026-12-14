"""Management command to run assessment closing-soon alerts and weak-topic study nudges."""
from django.core.management.base import BaseCommand

from apps.notifications.services import sweep_closing_assessments, sweep_study_nudges


class Command(BaseCommand):
    help = 'Send due 24-hour exam/quiz closing reminders and daily/weekly weak-topic study nudges.'

    def add_arguments(self, parser):
        parser.add_argument('--hours', type=int, default=24, help='Closing-soon horizon in hours (default: 24)')

    def handle(self, *args, **options):
        hours = max(1, int(options['hours']))
        closing = sweep_closing_assessments(hours=hours)
        nudges = sweep_study_nudges()
        self.stdout.write(
            self.style.SUCCESS(f'Sent {closing} closing-soon alert(s) and {nudges} study recommendation nudge(s).')
        )
