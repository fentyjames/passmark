"""DailyAnalytics KPI rollups (apps/analytics/rollup.py)."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone

from apps.analytics.models import DailyAnalytics
from apps.analytics.rollup import rollup_day, rollup_range
from apps.billing.models import ExamOrder, ExamPlan
from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt

User = get_user_model()
pytestmark = pytest.mark.django_db


def _plan():
    return ExamPlan.objects.create(code='p1', name='P1', plan_kind=ExamPlan.KIND_SUBSCRIPTION,
                                   billing_interval=ExamPlan.INTERVAL_MONTHLY, valid_days=30,
                                   price=Decimal('50.00'), currency='SLE')


def _student(n=1):
    return User.objects.create_user(email=f's{n}@passmark.test', password='Password@123',
                                    first_name='S', last_name=str(n), role='student')


def _at(day, hour=10):
    tz = timezone.get_current_timezone()
    return timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time()), tz) + timedelta(hours=hour)


def test_rollup_counts_attempts_orders_and_revenue_per_currency():
    day = timezone.localdate() - timedelta(days=1)
    s1, s2 = _student(1), _student(2)
    plan = _plan()
    for i, (student, mode, pct, answered) in enumerate([(s1, 'exam', 80, 40), (s2, 'practice', 60, 10)]):
        a = ExamPracticeAttempt.objects.create(student=student, client_id=f'c{i}', exam_type='WASSCE',
                                               subject='Maths', mode=mode, paper_seed='x', total=40,
                                               answered=answered, correct=1, percentage=pct)
        ExamPracticeAttempt.objects.filter(pk=a.pk).update(submitted_at=_at(day))
    # An attempt on another day is excluded.
    other = ExamPracticeAttempt.objects.create(student=s1, client_id='c9', exam_type='WASSCE', subject='Maths',
                                               paper_seed='x', total=1, answered=1, percentage=100)
    ExamPracticeAttempt.objects.filter(pk=other.pk).update(submitted_at=_at(day - timedelta(days=3)))

    for amount, cur, status in [('50.00', 'SLE', ExamOrder.STATUS_PAID), ('25.50', 'SLE', ExamOrder.STATUS_PAID),
                                ('5.00', 'USD', ExamOrder.STATUS_PAID), ('99.00', 'SLE', ExamOrder.STATUS_PENDING)]:
        ExamOrder.objects.create(user=s1, plan=plan, amount=Decimal(amount), currency=cur, gateway='monime',
                                 status=status, paid_at=_at(day) if status == ExamOrder.STATUS_PAID else None)

    g = ExamAccessGrant.objects.create(user=s1, source=ExamAccessGrant.SOURCE_CODE, starts_at=_at(day))
    ExamAccessGrant.objects.filter(pk=g.pk).update(created_at=_at(day))

    row = rollup_day(day)
    assert row.exam_attempts == 2
    assert row.timed_exam_attempts == 1
    assert row.questions_answered == 50
    assert row.avg_exam_percentage == Decimal('70.0')
    assert row.paid_orders == 3
    assert row.revenue_by_currency == {'SLE': '75.50', 'USD': '5.00'}
    assert row.grants_issued == 1 and row.vouchers_redeemed == 1
    assert row.active_grants == 1
    assert row.computed_at is not None


def test_rollup_is_idempotent_upsert():
    day = timezone.localdate() - timedelta(days=1)
    _student(1)
    rollup_day(day)
    rollup_day(day)
    assert DailyAnalytics.objects.filter(date=day).count() == 1


def test_revoked_and_expired_grants_are_not_active():
    day = timezone.localdate() - timedelta(days=1)
    s = _student(1)
    ExamAccessGrant.objects.create(user=s, source='staff', starts_at=_at(day, 1), revoked_at=_at(day, 5))
    ExamAccessGrant.objects.create(user=s, source='staff', starts_at=_at(day, 1), expires_at=_at(day, 6))
    ExamAccessGrant.objects.create(user=s, source='staff', starts_at=_at(day, 1), expires_at=_at(day, 48))
    assert rollup_day(day).active_grants == 1


def test_rollup_range_defaults_to_days_ending_yesterday():
    rows = rollup_range(3)
    yesterday = timezone.localdate() - timedelta(days=1)
    assert sorted(r.date for r in rows) == [yesterday - timedelta(days=2), yesterday - timedelta(days=1), yesterday]


def test_command_backfills_and_rejects_bad_input(capsys):
    call_command('rollup_daily_analytics', '--days', '2')
    assert DailyAnalytics.objects.count() == 2
    assert 'Rolled up 2 day(s)' in capsys.readouterr().out
    call_command('rollup_daily_analytics', '--date', '2026-01-05')
    assert DailyAnalytics.objects.filter(date='2026-01-05').exists()
    from django.core.management.base import CommandError
    with pytest.raises(CommandError):
        call_command('rollup_daily_analytics', '--date', 'nope')


def test_task_is_registered_on_the_beat_schedule_for_every_settings_module():
    from config.celery import PLATFORM_PERIODIC_TASKS, app

    task, _cron = PLATFORM_PERIODIC_TASKS['rollup-daily-analytics']
    assert task == 'apps.analytics.tasks.rollup_daily_analytics_task'
    app.loader.import_default_modules()
    assert task in app.tasks
    app.conf.beat_schedule  # touching conf fires on_after_configure
    assert 'rollup-daily-analytics' in app.conf.beat_schedule


def test_dashboard_daily_breakdown_carries_kpis(client):
    admin = User.objects.create_user(email='a@passmark.test', password='Password@123', first_name='A',
                                     last_name='B', role='superadmin', is_staff=True, is_superuser=True)
    rollup_day(timezone.localdate() - timedelta(days=1))
    client.force_login(admin)
    res = client.get('/api/v1/analytics/dashboard/')
    assert res.status_code == 200
    row = res.json()['daily_breakdown'][0]
    assert 'exam_attempts' in row and 'revenue_by_currency' in row


def test_dashboard_trends_panel_only_for_platform_staff(client):
    from apps.accounts.models import Organization
    rollup_day(timezone.localdate() - timedelta(days=1))
    platform = User.objects.create_user(email='p@passmark.test', password='Password@123', first_name='P',
                                        last_name='A', role='superadmin', is_superuser=True, is_staff=True)
    client.force_login(platform)
    body = client.get('/dashboard/').content.decode()
    assert 'data-daily-trends' in body and 'Daily Platform Trends' in body

    org = Organization.objects.create(name='School A', slug='school-a')
    inst = User.objects.create_user(email='i@passmark.test', password='Password@123', first_name='I',
                                    last_name='A', role='admin', organization=org)
    client.force_login(inst)
    assert 'data-daily-trends' not in client.get('/dashboard/').content.decode()
