"""Process queued exam papers without a Celery worker."""
from django.core.management.base import BaseCommand

from apps.exambank.models import ExamPaper
from apps.exambank.services.pipeline import process_paper


class Command(BaseCommand):
    help = 'Extract questions from queued (or, with --all-failed, failed) exam papers.'

    def add_arguments(self, parser):
        parser.add_argument('--all-failed', action='store_true', help='Retry failed papers too.')
        parser.add_argument('--limit', type=int, default=50)

    def handle(self, *args, **opts):
        statuses = [ExamPaper.STATUS_QUEUED]
        if opts['all_failed']:
            statuses.append(ExamPaper.STATUS_FAILED)
        papers = ExamPaper.objects.filter(status__in=statuses).exclude(file='')[:opts['limit']]
        for paper in papers:
            process_paper(paper)
            self.stdout.write(f'{paper.pk} {paper.status} {paper.error_code} {paper.stats.get("created", 0)} created')
