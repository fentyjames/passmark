"""Policy pages, sign-up acceptance, refund requests and the personal data download."""
import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing.models import ExamOrder, ExamPlan, RefundRequest

pytestmark = pytest.mark.django_db
User = get_user_model()
PASSWORD = 'Password@123'


def user(email, role='student', **kw):
    return User.objects.create_user(email=email, password=PASSWORD, first_name='Isatu', last_name='Bangura',
                                    role=role, **kw)


def api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def payer():
    return user('payer@passmark.test')


@pytest.fixture
def staff():
    return user('finance@passmark.test', 'superadmin')


@pytest.fixture
def plan():
    return ExamPlan.objects.create(code='r-plan', name='Monthly', plan_kind='subscription', valid_days=30,
                                   price=Decimal('150.00'), currency='SLE')


def order(u, plan, **kw):
    return ExamOrder.objects.create(user=u, plan=plan, amount=plan.price, currency='SLE', gateway='orange_money', **kw)


def paid(u, plan, days_ago=0):
    from apps.billing.services import fulfill_paid_order
    o = order(u, plan)
    fulfill_paid_order(o)
    ExamOrder.objects.filter(pk=o.pk).update(paid_at=timezone.now() - timedelta(days=days_ago))
    o.refresh_from_db()
    return o


def ask(c, o, reason='changed_mind', note=''):
    return c.post(f'/api/v1/billing/orders/{o.pk}/refund-request/', {'reason': reason, 'note': note}, format='json')


# ── Policies & sign-up ──────────────────────────────────────────────────

def test_policy_pages_link_each_other_and_state_the_same_window_as_the_code():
    from apps.billing.refunds import REFUND_WINDOW_DAYS
    html = Client().get('/refund-policy/').content.decode()
    assert f'within {REFUND_WINDOW_DAYS} days' in html and REFUND_WINDOW_DAYS == 7
    for path in ('/privacy/', '/terms/', '/refund-policy/'):
        page = Client().get(path).content.decode()
        for link in ('/privacy/', '/terms/', '/refund-policy/'):
            assert f'href="{link}"' in page
    assert '180 days' in Client().get('/privacy/').content.decode()


def test_register_needs_acceptance_and_records_the_version():
    from apps.core.policies import POLICY_VERSION
    body = {'email': 'new@passmark.test', 'password': 'Sup3r-secret!', 'first_name': 'N', 'last_name': 'U'}
    for extra in ({}, {'accept_terms': False}):
        r = APIClient().post('/api/v1/auth/register/', {**body, **extra}, format='json')
        assert r.status_code == 400 and 'accept_terms' in json.dumps(r.json())
    assert not User.objects.filter(email='new@passmark.test').exists()
    assert APIClient().post('/api/v1/auth/register/', {**body, 'accept_terms': True}, format='json').status_code == 201
    meta = User.objects.get(email='new@passmark.test').metadata
    assert meta['terms_version'] == POLICY_VERSION and meta['terms_accepted_at']


# ── Refund rule ─────────────────────────────────────────────────────────

def test_change_of_mind_inside_the_window(payer, plan):
    o = paid(payer, plan, days_ago=6)
    assert ask(api(payer), o).status_code == 201
    assert ask(api(payer), o).status_code == 400          # one open request at a time
    assert RefundRequest.objects.count() == 1


def test_change_of_mind_refused_after_7_days_or_after_an_exam(payer, plan):
    late = paid(payer, plan, days_ago=8)
    assert ask(api(payer), late).status_code == 400
    used = paid(payer, plan)
    used.grant.attempts_used = 1
    used.grant.save()
    assert ask(api(payer), used).status_code == 400
    # A duplicate charge has no time or use limit.
    assert ask(api(payer), late, 'duplicate').status_code == 201
    assert ask(api(payer), used, 'duplicate').status_code == 201


def test_failed_charge_only_on_an_order_that_gave_no_access(payer, plan):
    assert ask(api(payer), paid(payer, plan), 'failed_charge').status_code == 400
    assert ask(api(payer), order(payer, plan, status='failed'), 'failed_charge').status_code == 201
    assert ask(api(payer), order(payer, plan, status='refunded'), 'failed_charge').status_code == 400


def test_only_the_payer_can_ask(payer, plan, staff):
    o = paid(payer, plan)
    assert ask(api(user('other@passmark.test')), o).status_code == 404
    assert ask(APIClient(), o).status_code in (401, 403)


# ── Staff decision ──────────────────────────────────────────────────────

def test_complete_needs_a_payout_reference_then_ends_access(payer, plan, staff, django_capture_on_commit_callbacks):
    from apps.notifications.models import Notification
    o = paid(payer, plan)
    with django_capture_on_commit_callbacks(execute=True):
        ask(api(payer), o)
    assert Notification.objects.filter(recipient=staff, title__contains=o.reference).exists()
    row = RefundRequest.objects.get()
    url = f'/api/v1/billing/admin/refund-requests/{row.pk}/complete/'
    assert api(staff).post(url, {}, format='json').status_code == 400
    o.refresh_from_db()
    assert o.status == 'paid'
    with django_capture_on_commit_callbacks(execute=True):
        assert api(staff).post(url, {'payout_reference': 'OM-778'}, format='json').status_code == 200
    o.refresh_from_db(), o.grant.refresh_from_db(), row.refresh_from_db()
    assert o.status == 'refunded' and o.grant.revoked_at
    assert row.status == 'completed' and row.payout_reference == 'OM-778' and row.decided_by == staff
    assert Notification.objects.filter(recipient=payer, title__contains='Refund sent').count() == 1
    assert api(staff).post(url, {'payout_reference': 'X'}, format='json').status_code == 400


def test_completing_a_failed_charge_blocks_late_fulfilment(payer, plan, staff):
    from django.core.exceptions import ValidationError

    from apps.billing.services import fulfill_paid_order
    o = order(payer, plan, status='pending')
    ask(api(payer), o, 'failed_charge')
    row = RefundRequest.objects.get()
    api(staff).post(f'/api/v1/billing/admin/refund-requests/{row.pk}/complete/', {'payout_reference': 'B1'}, format='json')
    o.refresh_from_db()
    assert o.status == 'refunded'
    with pytest.raises(ValidationError):
        fulfill_paid_order(o)


def test_decline_needs_a_reason_and_keeps_access(payer, plan, staff):
    o = paid(payer, plan)
    ask(api(payer), o)
    row = RefundRequest.objects.get()
    url = f'/api/v1/billing/admin/refund-requests/{row.pk}/decline/'
    assert api(staff).post(url, {}, format='json').status_code == 400
    assert api(staff).post(url, {'note': 'Not a duplicate'}, format='json').status_code == 200
    o.refresh_from_db()
    assert o.status == 'paid'
    row = api(payer).get('/api/v1/billing/me/').json()['orders'][0]
    assert row['plan_name'] == 'Monthly'  # the Plan column on /billing/ and the staff console
    mine = row['refund']
    assert mine['status'] == 'declined' and mine['decision_note'] == 'Not a duplicate'
    assert [r['value'] for r in mine['reasons']] == ['duplicate']


def test_refund_by_another_route_closes_the_open_request(payer, plan, staff):
    from apps.billing.services import refund_order
    o = paid(payer, plan)
    ask(api(payer), o)
    refund_order(o, actor=None, reason='Provider refund event')
    assert RefundRequest.objects.get().status == 'completed'


def test_queue_flags_an_exam_started_after_the_request(payer, plan, staff):
    o = paid(payer, plan)
    ask(api(payer), o)
    url = '/api/v1/billing/admin/refund-requests/'
    assert api(staff).get(url).json()['results'][0]['rule_met'] is True
    o.grant.attempts_used = 1
    o.grant.save()
    assert api(staff).get(url).json()['results'][0]['rule_met'] is False


@pytest.mark.parametrize('role', ['student', 'teacher', 'auditor'])
def test_only_finance_staff_see_or_decide(payer, plan, role):
    ask(api(payer), paid(payer, plan))
    c, row = api(user('x@passmark.test', role)), RefundRequest.objects.get()
    assert c.get('/api/v1/billing/admin/refund-requests/').status_code == 403
    assert c.post(f'/api/v1/billing/admin/refund-requests/{row.pk}/complete/', {'payout_reference': 'x'},
                  format='json').status_code == 403


def test_order_lists_do_not_query_per_row(payer, plan, staff, django_assert_max_num_queries):
    for _ in range(12):
        ask(api(payer), paid(payer, plan))
    for c, url in ((api(payer), '/api/v1/billing/me/'), (api(staff), '/api/v1/billing/admin/orders/'),
                   (api(staff), '/api/v1/billing/admin/refund-requests/')):
        with django_assert_max_num_queries(8):
            assert c.get(url).status_code == 200


# ── Personal data ───────────────────────────────────────────────────────

def test_my_data_holds_only_my_rows_and_no_answer_key(payer, plan):
    from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt
    other = user('other@passmark.test')
    for u, text in ((payer, 'MINE'), (other, 'THEIRS')):
        a = ExamPracticeAttempt.objects.create(student=u, client_id='c', exam_type='WASSCE', subject='Maths',
                                               paper_seed='s')
        ExamAttemptItem.objects.create(attempt=a, question_key='k', question_text=text, chosen_answer='B',
                                       correct_answer='SECRETKEY')
    paid(payer, plan)
    r = api(payer).get('/api/v1/users/my-data/')
    assert r.status_code == 200 and 'attachment' in r['Content-Disposition'] and 'no-store' in r['Cache-Control']
    text = r.content.decode()
    data = json.loads(text)
    assert data['account']['email'] == 'payer@passmark.test' and len(data['orders']) == 1
    assert data['exam_attempts'][0]['answers'][0]['question_text'] == 'MINE'
    for leak in ('THEIRS', 'other@passmark.test', 'SECRETKEY', payer.password):
        assert leak not in text
    assert APIClient().get('/api/v1/users/my-data/').status_code in (401, 403)


def test_deletion_erases_guardian_google_and_leaderboard_details(payer, plan):
    from apps.exambank.models import StudyPlan
    paid(payer, plan)
    payer.guardian_phone, payer.guardian_relationship = '+23276123456', 'mother'
    payer.metadata = {'google_sub': 'g-123'}
    payer.save()
    StudyPlan.objects.create(user=payer, exam_type='WASSCE', leaderboard_opt_in=True, leaderboard_name='Isatu B')
    assert api(payer).post('/api/v1/users/delete-account/', {'password': PASSWORD}, format='json').status_code == 200
    payer.refresh_from_db()
    assert payer.guardian_phone == payer.guardian_relationship == '' and 'google_sub' not in payer.metadata
    sp = StudyPlan.objects.get(user=payer)
    assert not sp.leaderboard_opt_in and sp.leaderboard_name == ''


def test_pages_carry_the_new_controls(payer, staff):
    c = Client()
    assert 'id="reg-terms"' in c.get('/register/').content.decode()
    c.force_login(payer)
    assert 'Request refund' in c.get('/billing/').content.decode()
    assert 'id="my-data"' in c.get('/settings/').content.decode()
    c.force_login(staff)
    assert 'id="refund-requests"' in c.get('/admin-tools/billing/').content.decode()
