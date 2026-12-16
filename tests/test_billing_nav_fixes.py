"""School-admin billing nav + seats card, guardian voucher redemption for a child, daily trends page."""
from datetime import date

import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, GuardianLink
from apps.analytics.models import DailyAnalytics
from apps.exambank.models import ExamAccessGrant
from apps.exambank.services import access_codes
from apps.notifications.models import Notification

from .exambank_helpers import org, user

pytestmark = pytest.mark.django_db


@pytest.fixture
def people():
    school = org('School A')
    return type('P', (), dict(
        school=school,
        school_admin=user('adm@a.test', 'admin', school),
        platform=user('sa@p.test', 'superadmin', None, is_superuser=True, is_staff=True),
        parent=user('mum@x.test', 'parent', None, first_name='Mariama', last_name='Sesay'),
        child=user('kid@a.test', 'student', school, first_name='Ibrahim', last_name='Sesay'),
        stranger=user('other@a.test', 'student', school)))


def _html(u, url):
    c = Client()
    c.force_login(u)
    r = c.get(url)
    return r, r.content.decode()


# ── 1. school admins: seats link + card, no Plans & orders ──────────────

def test_school_admin_sidebar_shows_seats_not_plans(people):
    _r, html = _html(people.school_admin, '/dashboard/')
    assert 'href="/admin-tools/seats/"' in html
    assert 'href="/admin-tools/billing/"' not in html
    assert 'href="/admin-tools/analytics/daily/"' not in html
    assert 'data-seat-summary' in html and 'Request seats' in html
    _r, html = _html(people.platform, '/dashboard/')
    assert 'href="/admin-tools/billing/"' in html and 'href="/admin-tools/analytics/daily/"' in html
    assert 'data-seat-summary' not in html


def test_school_admin_opening_plans_page_lands_on_seats(people):
    r, _html_ = _html(people.school_admin, '/admin-tools/billing/')
    assert r.status_code == 302 and r.url == '/admin-tools/seats/'
    r, _html_ = _html(people.platform, '/admin-tools/billing/')
    assert r.status_code == 200


# ── 2. a parent redeems a voucher for their child ───────────────────────

def _code(actor):
    _row, plain = access_codes.create(actor, code_category='exam')
    return plain


def _link(parent, child, status=GuardianLink.STATUS_APPROVED):
    return GuardianLink.objects.create(guardian=parent, student=child, status=status)


def test_parent_redeems_code_for_linked_child(people, django_capture_on_commit_callbacks):
    _link(people.parent, people.child)
    c = APIClient()
    c.force_authenticate(people.parent)
    with django_capture_on_commit_callbacks(execute=True):
        r = c.post('/api/v1/exam-bank/access/redeem/',
                   {'code': _code(people.platform), 'beneficiary_id': str(people.child.pk)}, format='json')
    assert r.status_code == 201, r.content
    assert r.json()['for']['name'] == 'Ibrahim Sesay'
    assert ExamAccessGrant.objects.filter(user=people.child, source='code').exists()
    assert not ExamAccessGrant.objects.filter(user=people.parent).exists()
    audit = AuditLog.objects.filter(action='EXAM_CODE_REDEEM').latest('chain_seq')
    assert audit.user_id == people.parent.pk                     # the parent is the audited actor
    assert Notification.objects.filter(recipient=people.child, title__icontains='unlocked').exists()


@pytest.mark.parametrize('status', [None, GuardianLink.STATUS_PENDING])
def test_unlinked_or_pending_child_is_refused_and_code_kept(people, status):
    if status:
        _link(people.parent, people.stranger, status)
    plain = _code(people.platform)
    c = APIClient()
    c.force_authenticate(people.parent)
    r = c.post('/api/v1/exam-bank/access/redeem/', {'code': plain, 'beneficiary_id': str(people.stranger.pk)},
               format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'not_your_child'
    assert not ExamAccessGrant.objects.exists()
    # the code was not spent: the parent can still redeem it for themselves
    assert c.post('/api/v1/exam-bank/access/redeem/', {'code': plain}, format='json').status_code == 201


def test_pricing_shows_child_choice_in_voucher_box(people):
    _link(people.parent, people.child)
    _r, html = _html(people.parent, '/pricing/')
    assert 'data-redeem-for' in html and 'Ibrahim Sesay' in html
    assert '%%s' not in html


# ── 3. daily trends page ────────────────────────────────────────────────

def test_daily_trends_page_staff_only_with_totals(people):
    DailyAnalytics.objects.create(date=date(2026, 12, 15), new_users=3, exam_attempts=4,
                                  avg_exam_percentage=50, paid_orders=1, revenue_by_currency={'SLE': '20.00'})
    DailyAnalytics.objects.create(date=date(2026, 12, 16), new_users=2, exam_attempts=1,
                                  avg_exam_percentage=100, paid_orders=2, revenue_by_currency={'SLE': '5.50', 'USD': '3'})
    r, html = _html(people.platform, '/admin-tools/analytics/daily/?days=14')
    assert r.status_code == 200 and 'data-trend-totals' in html
    assert 'SLE 25.50' in html and 'USD 3.00' in html and 'Average score 60.0%' in html
    assert 'aria-current="page"' in html
    r, _ = _html(people.school_admin, '/admin-tools/analytics/daily/')
    assert r.status_code == 403
    r, _ = _html(people.platform, '/admin-tools/analytics/daily/?days=9999')
    assert r.status_code == 200                                   # bad range falls back to 30
