from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.analytics.rollup import rollup_day, rollup_range


class Command(BaseCommand):
    help = 'Recompute DailyAnalytics KPI rows (idempotent). Default: yesterday.'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=1, help='Number of days ending yesterday (backfill).')
        parser.add_argument('--date', help='One specific day, YYYY-MM-DD.')

    def handle(self, *args, **opts):
        if opts.get('date'):
            try:
                rows = [rollup_day(date.fromisoformat(opts['date']))]
            except ValueError as exc:
                raise CommandError(f'Bad --date: {exc}')
        else:
            if opts['days'] < 1 or opts['days'] > 3660:
                raise CommandError('--days must be between 1 and 3660.')
            rows = rollup_range(opts['days'])
        for r in sorted(rows, key=lambda r: r.date):
            self.stdout.write(f'{r.date}: users={r.total_users} new={r.new_users} active={r.active_users} '
                              f'exams={r.exam_attempts} quizzes={r.quiz_attempts_submitted} '
                              f'paid={r.paid_orders} revenue={r.revenue_by_currency}')
        self.stdout.write(self.style.SUCCESS(f'Rolled up {len(rows)} day(s).'))
