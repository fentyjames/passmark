"""/admin-tools/analytics/daily/: the DailyAnalytics rollup (rollup.py) for platform staff."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.shortcuts import render

from apps.accounts.permissions import is_platform_staff, page_gate

from .models import DailyAnalytics

RANGES = (14, 30, 90)


def _totals(rows):
    revenue = defaultdict(Decimal)
    for d in rows:
        for cur, amt in (d.revenue_by_currency or {}).items():
            try:
                revenue[cur] += Decimal(str(amt))
            except (InvalidOperation, ValueError):
                pass
    attempts = sum(d.exam_attempts for d in rows)
    weighted = sum((d.avg_exam_percentage or 0) * d.exam_attempts for d in rows)
    return {
        'new_users': sum(d.new_users for d in rows),
        'exam_attempts': attempts,
        'avg_exam_percentage': round(weighted / attempts, 1) if attempts else None,
        'quiz_attempts_submitted': sum(d.quiz_attempts_submitted for d in rows),
        'paid_orders': sum(d.paid_orders for d in rows),
        'vouchers_redeemed': sum(d.vouchers_redeemed for d in rows),
        'grants_issued': sum(d.grants_issued for d in rows),
        'revenue': {cur: f'{amt:.2f}' for cur, amt in sorted(revenue.items())},
    }


@page_gate(is_platform_staff)
def daily_trends_page(request):
    try:
        days = int(request.GET.get('days', 30))
    except (TypeError, ValueError):
        days = 30
    if days not in RANGES:
        days = 30
    rows = list(DailyAnalytics.objects.order_by('-date')[:days])
    return render(request, 'admin_tools/daily_trends.html', {
        'rows': rows, 'days': days, 'ranges': RANGES, 'totals': _totals(rows),
        'latest': rows[0] if rows else None,
    })
