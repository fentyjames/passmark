"""Public policy pages (/privacy/, /terms/, /refund-policy/) and sign-up acceptance.

Bump POLICY_VERSION whenever the meaning of a policy changes; new accounts
record the version they accepted. Refund numbers come from apps.billing.refunds,
which also decides who may ask for a refund, so page and form cannot differ.
"""
from django.conf import settings
from django.shortcuts import render
from django.utils import timezone

POLICY_VERSION = '2026-12-23'


def acceptance_metadata() -> dict:
    """What User.metadata stores when someone accepts the terms at sign-up."""
    return {'terms_version': POLICY_VERSION, 'terms_accepted_at': timezone.now().isoformat()}


def _page(request, name):
    from datetime import date

    from apps.billing.refunds import REFUND_WINDOW_DAYS
    return render(request, f'policies/{name}.html', {
        'policy_updated': date.fromisoformat(POLICY_VERSION),
        'refund_days': REFUND_WINDOW_DAYS,
        'login_retention_days': settings.LOGIN_ATTEMPT_RETENTION_DAYS,
        'audit_retention_days': settings.AUDIT_LOG_RETENTION_DAYS,
    })


def privacy_page(request):
    return _page(request, 'privacy')


def terms_page(request):
    return _page(request, 'terms')


def refund_policy_page(request):
    return _page(request, 'refunds')
