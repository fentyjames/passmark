"""Daily KPI rollups into ``DailyAnalytics``.

``rollup_day(date)`` recomputes one calendar day (in ``TIME_ZONE``) from the
source tables and upserts its row, so it is idempotent: run it again and the
row is rewritten, never double-counted. The nightly beat task rolls up
yesterday and re-checks the day before (late webhooks, manual slip approvals);
``manage.py rollup_daily_analytics --days N`` backfills.
"""
from datetime import date as date_cls, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone

from .models import DailyAnalytics


def _bounds(day: date_cls):
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(day, time.min), tz)
    return start, start + timedelta(days=1)


def rollup_day(day: date_cls) -> DailyAnalytics:
    from apps.accounts.models import LoginSession, User
    from apps.billing.models import ExamOrder
    from apps.exambank.models import (
        ExamAccessGrant, ExamPracticeAttempt, ExamQuestion, ExamVisitor,
    )
    from apps.quizzes.models import QuizAttempt

    start, end = _bounds(day)
    in_day = {'__gte': start, '__lt': end}

    def window(field):
        return {f'{field}{k}': v for k, v in in_day.items()}

    attempts = ExamPracticeAttempt.objects.filter(**window('submitted_at'))
    agg = attempts.aggregate(n=Count('id'), answered=Sum('answered'), avg=Avg('percentage'),
                             timed=Count('id', filter=Q(mode='exam')))

    sessions = LoginSession.objects.filter(**window('created_at'))
    paid = ExamOrder.objects.filter(status=ExamOrder.STATUS_PAID, **window('paid_at'))
    revenue = {
        row['currency']: str((row['total'] or Decimal('0')).quantize(Decimal('0.01')))
        for row in paid.values('currency').annotate(total=Sum('amount')).order_by('currency')
    }
    grants = ExamAccessGrant.objects.filter(**window('created_at'))
    # "Active" grants as of the end of the day: started, not revoked by then, not expired.
    active_grants = ExamAccessGrant.objects.filter(starts_at__lt=end).filter(
        Q(revoked_at__isnull=True) | Q(revoked_at__gte=end)
    ).filter(Q(expires_at__isnull=True) | Q(expires_at__gte=end)).count()

    values = {
        'total_users': User.objects.filter(date_joined__lt=end, is_active=True).count(),
        'new_users': User.objects.filter(**window('date_joined')).count(),
        'active_users': sessions.values('user_id').distinct().count(),
        'total_logins': sessions.count(),
        'total_quiz_attempts': QuizAttempt.objects.filter(**window('started_at')).count(),
        'quiz_attempts_submitted': QuizAttempt.objects.filter(**window('submitted_at')).count(),
        'exam_attempts': agg['n'] or 0,
        'timed_exam_attempts': agg['timed'] or 0,
        'questions_answered': agg['answered'] or 0,
        'avg_exam_percentage': Decimal(str(round(float(agg['avg'] or 0), 1))),
        # Published as of the day's end (a question later unpublished drops out, so a
        # backfill of an old day is a close approximation, exact going forward).
        'published_questions': ExamQuestion.objects.filter(
            status=ExamQuestion.STATUS_PUBLISHED).filter(
            Q(published_at__lt=end) | Q(published_at__isnull=True, created_at__lt=end)).count(),
        'guest_trials': ExamVisitor.objects.filter(**window('free_used_at')).count(),
        'paid_orders': paid.count(),
        'revenue_by_currency': revenue,
        'grants_issued': grants.count(),
        'vouchers_redeemed': grants.filter(source=ExamAccessGrant.SOURCE_CODE).count(),
        'active_grants': active_grants,
        'computed_at': timezone.now(),
    }
    row, _created = DailyAnalytics.objects.update_or_create(date=day, defaults=values)
    return row


def rollup_range(days: int = 1, *, until: date_cls = None):
    """Roll up the ``days`` calendar days ending at ``until`` (default: yesterday)."""
    until = until or (timezone.localdate() - timedelta(days=1))
    return [rollup_day(until - timedelta(days=i)) for i in range(max(1, days))]
