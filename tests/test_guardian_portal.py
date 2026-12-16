"""Parent / guardian portal: consent-based linking, read-only child reports,
the "My children" dashboard card, and paying for a linked child's access.

The rules under test:
* only parent/guardian accounts may ask to link; a request never reveals
  whether the email or phone belongs to an account;
* only the child (or an admin in scope) approves, never the guardian;
* only an APPROVED link opens the child's results, and only read-only;
* an order paid "for" a child mints the grant on the child's account, and
  only for a child with an approved link at checkout time.
"""
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import GuardianLink
from apps.exambank.models import ExamAccessGrant
from apps.exambank.services import reports
from apps.exambank.services.simulator import get_simulator_questions

from .exambank_helpers import bank_question, exam_pack_plan, org, user

CFG = {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 10, 'paper': '0000beef', 'source': 'past'}


@pytest.fixture
def fam(db):
    a = org('School A')
    for i in range(12):
        bank_question(f'National past {i}', year=2018, topic='Trigonometry')
    return {
        'parent': user('mum@home.test', 'parent', None, first_name='Mariama'),
        'other_parent': user('dad@else.test', 'parent', None),
        'child': user('kid@a.test', 'student', a, first_name='Ibrahim'),
        'stranger': user('stranger@a.test', 'student', a, first_name='Zainab'),
        'admin': user('ad@a.test', 'admin', a),
        'platform': user('p@x.test', 'superadmin', None, is_superuser=True, is_staff=True),
    }


def _api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _web(u):
    c = Client()
    c.force_login(u)
    return c


def _link(guardian, student, status=GuardianLink.STATUS_APPROVED):
    return GuardianLink.objects.create(guardian=guardian, student=student, status=status)


def _sit(u, client_id='c-1'):
    paper = get_simulator_questions('WASSCE', 'Mathematics', count=10, seed=0xbeef, user=u, source='past')
    right = lambda q: next(o['text'] for o in q['options'] if o['is_correct'])  # noqa: E731
    answers = [{'id': q['id'], 'choice': right(q)} for q in paper[:3]]
    r = _api(u).post('/api/v1/exam-bank/attempts/',
                     dict(CFG, client_id=client_id, answers=answers, elapsed=120), format='json')
    assert r.status_code == 201, r.content
    from apps.exambank.models import ExamPracticeAttempt
    return ExamPracticeAttempt.objects.get(pk=r.json()['id'])


# ── Linking ──────────────────────────────────────────────────────────

def test_parent_request_creates_pending_link_and_notifies_child(fam):
    from apps.notifications.models import Notification

    r = _api(fam['parent']).post('/api/v1/guardian-links/', {'student_email': 'KID@a.test'}, format='json')
    assert r.status_code == 202
    link = GuardianLink.objects.get(guardian=fam['parent'])
    assert link.student == fam['child'] and link.status == GuardianLink.STATUS_PENDING
    assert link.requested_by == fam['parent']
    assert link.requested_hint and 'kid@a.test' not in link.requested_hint
    assert Notification.objects.filter(recipient=fam['child'], related_object_id=str(link.pk)).exists()

    # The guardian's list never says who (or whether anyone) matched until approved.
    rows = _api(fam['parent']).get('/api/v1/guardian-links/').json()
    rows = rows.get('results', rows)
    assert rows[0]['student'] is None and rows[0]['student_name'] == link.requested_hint

    pending = _api(fam['child']).get('/api/v1/guardian-links/pending_for_me/').json()
    assert [p['id'] for p in pending] == [str(link.pk)]


def test_request_for_unknown_child_looks_identical_and_is_not_duplicated(fam):
    c = _api(fam['parent'])
    r1 = c.post('/api/v1/guardian-links/', {'student_email': 'nobody@a.test'}, format='json')
    r2 = c.post('/api/v1/guardian-links/', {'student_email': 'nobody@a.test'}, format='json')
    assert r1.status_code == r2.status_code == 202
    assert r1.json() == r2.json()
    links = GuardianLink.objects.filter(guardian=fam['parent'])
    assert links.count() == 1 and links[0].student is None

    c.post('/api/v1/guardian-links/', {'student_email': 'kid@a.test'}, format='json')
    c.post('/api/v1/guardian-links/', {'student_email': 'kid@a.test'}, format='json')
    assert GuardianLink.objects.filter(guardian=fam['parent'], student=fam['child']).count() == 1


def test_only_parent_accounts_can_request_links(fam):
    r = _api(fam['stranger']).post('/api/v1/guardian-links/', {'student_email': 'kid@a.test'}, format='json')
    assert r.status_code == 403
    assert not GuardianLink.objects.exists()


def test_child_approves_and_guardian_cannot_self_approve(fam):
    link = _link(fam['parent'], fam['child'], GuardianLink.STATUS_PENDING)
    assert _api(fam['parent']).post(f'/api/v1/guardian-links/{link.pk}/approve/').status_code == 403
    assert _api(fam['stranger']).post(f'/api/v1/guardian-links/{link.pk}/approve/').status_code == 404

    r = _api(fam['child']).post(f'/api/v1/guardian-links/{link.pk}/approve/')
    assert r.status_code == 200
    link.refresh_from_db()
    assert link.status == GuardianLink.STATUS_APPROVED
    assert link.approved_by == fam['child'] and link.approved_at is not None

    # Already decided: a second decision is refused.
    assert _api(fam['child']).post(f'/api/v1/guardian-links/{link.pk}/reject/').status_code == 400


def test_either_side_can_remove_a_link(fam):
    link = _link(fam['parent'], fam['child'])
    assert _api(fam['child']).delete(f'/api/v1/guardian-links/{link.pk}/').status_code == 204
    assert not GuardianLink.objects.filter(pk=link.pk).exists()


# ── Report visibility ────────────────────────────────────────────────

def test_only_approved_links_open_a_childs_results(fam):
    assert not reports.can_view_student(fam['parent'], fam['child'])
    _link(fam['parent'], fam['child'], GuardianLink.STATUS_PENDING)
    assert not reports.can_view_student(fam['parent'], fam['child'])
    GuardianLink.objects.update(status=GuardianLink.STATUS_APPROVED)
    assert reports.can_view_student(fam['parent'], fam['child'])
    assert not reports.can_view_student(fam['parent'], fam['stranger'])
    assert not reports.can_view_student(fam['other_parent'], fam['child'])
    # A guardian is not staff: no class reports, no delete rights.
    assert not reports.can_view_class_reports(fam['parent'])


def test_reports_page_child_picker(fam):
    attempt = _sit(fam['child'])
    _sit(fam['stranger'], 'c-2')
    _link(fam['parent'], fam['child'])
    c = _web(fam['parent'])

    # A parent with a linked child lands on that child's report.
    r = c.get('/reports/')
    assert r.status_code == 200
    body = r.content.decode()
    assert 'Ibrahim' in body
    assert f'/exams/reports/students/{fam["child"].pk}/pdf/' in body
    assert f'/exams/progress/attempts/{attempt.pk}/' in body

    assert c.get(f'/reports/?student={fam["child"].pk}').status_code == 200
    assert c.get(f'/reports/?student={fam["stranger"].pk}').status_code == 404
    assert c.get('/reports/?student=not-a-uuid').status_code == 404


def test_pending_link_shows_nothing(fam):
    _sit(fam['child'])
    _link(fam['parent'], fam['child'], GuardianLink.STATUS_PENDING)
    c = _web(fam['parent'])
    assert c.get(f'/reports/?student={fam["child"].pk}').status_code == 404
    assert 'Ibrahim' not in c.get('/reports/').content.decode()


def test_guardian_can_open_child_attempt_and_exports_read_only(fam):
    attempt = _sit(fam['child'])
    other = _sit(fam['stranger'], 'c-2')
    _link(fam['parent'], fam['child'])
    c = _web(fam['parent'])

    page = c.get(f'/exams/progress/attempts/{attempt.pk}/')
    assert page.status_code == 200
    assert page.context['can_delete'] is False
    assert c.get(f'/exams/progress/attempts/{other.pk}/').status_code == 404
    assert c.get(f'/exams/reports/students/{fam["child"].pk}/pdf/').status_code == 200
    assert c.get(f'/exams/reports/students/{fam["stranger"].pk}/pdf/').status_code == 404
    assert c.get(f'/exams/progress/attempts/{attempt.pk}/pdf/').status_code == 200


# ── Dashboard & family page ──────────────────────────────────────────

def test_dashboard_my_children_card(fam):
    from django.utils import timezone
    from datetime import timedelta

    _sit(fam['child'])
    _link(fam['parent'], fam['child'])
    ExamAccessGrant.objects.create(user=fam['child'], source=ExamAccessGrant.SOURCE_PAYMENT,
                                   attempts_allowed=None, starts_at=timezone.now(),
                                   expires_at=timezone.now() + timedelta(days=10))
    body = _web(fam['parent']).get('/dashboard/').content.decode()
    assert 'data-my-children' in body
    assert 'Ibrahim' in body
    assert f'/reports/?student={fam["child"].pk}' in body
    assert f'/pricing/?for={fam["child"].pk}' in body


def test_dashboard_parent_without_children_gets_link_prompt(fam):
    body = _web(fam['parent']).get('/dashboard/').content.decode()
    assert 'data-my-children' in body and 'href="/family/"' in body


def test_student_dashboard_shows_pending_guardian_request(fam):
    _link(fam['parent'], fam['child'], GuardianLink.STATUS_PENDING)
    body = _web(fam['child']).get('/dashboard/').content.decode()
    assert 'data-guardian-requests' in body and 'Mariama' in body
    assert 'data-guardian-requests' not in _web(fam['stranger']).get('/dashboard/').content.decode()


def test_family_page_renders_for_parent_and_student(fam):
    assert _web(fam['parent']).get('/family/').status_code == 200
    assert _web(fam['child']).get('/family/').status_code == 200
    assert Client().get('/family/').status_code == 302


# ── Paying for a child ───────────────────────────────────────────────

def _manual_gateway(platform):
    from apps.billing import gateway_config
    from apps.billing.models import PaymentGatewayConfig
    gateway_config.save(platform, 'orange_money', {'common': {
        'account_name': 'PassMark Online SL', 'merchant_code': '774411', 'ussd_code': '*144#'}})
    PaymentGatewayConfig.objects.filter(provider='orange_money').update(
        enabled=True, last_tests={'live': {'ok': True, 'stale': False}})


def test_order_for_linked_child_mints_grant_on_child(fam):
    from apps.billing import services
    _manual_gateway(fam['platform'])
    _link(fam['parent'], fam['child'])
    plan = exam_pack_plan(attempts=4)

    order, info = services.start_checkout(user=fam['parent'], plan=plan, gateway_key='orange_money',
                                          beneficiary=fam['child'], base_url='https://passmark.online')
    assert order.user == fam['parent'] and order.beneficiary == fam['child']
    assert order.recipient == fam['child']
    services.submit_manual_proof(order, user=fam['parent'], payer_reference='OM-1', payer_phone='+23276123456')
    grant = services.verify_manual_order(order, actor=fam['platform'])
    assert grant.user == fam['child'] and grant.attempts_allowed == 4
    assert not ExamAccessGrant.objects.filter(user=fam['parent']).exists()


@pytest.mark.parametrize('status', [None, GuardianLink.STATUS_PENDING, GuardianLink.STATUS_REJECTED])
def test_order_for_unlinked_child_is_refused(fam, status):
    from apps.billing import services
    from apps.billing.models import ExamOrder
    _manual_gateway(fam['platform'])
    if status:
        _link(fam['parent'], fam['child'], status)
    with pytest.raises(ValidationError):
        services.start_checkout(user=fam['parent'], plan=exam_pack_plan(), gateway_key='orange_money',
                                beneficiary=fam['child'], base_url='https://passmark.online')
    assert not ExamOrder.objects.exists()


def test_subscription_for_child_stacks_on_childs_subscription(fam):
    from datetime import timedelta
    from django.utils import timezone
    from apps.billing import services
    from apps.billing.models import ExamOrder, ExamPlan

    plan = ExamPlan.objects.create(code='m', name='Monthly', plan_kind=ExamPlan.KIND_SUBSCRIPTION,
                                   billing_interval=ExamPlan.INTERVAL_MONTHLY, valid_days=30,
                                   price=Decimal('10.00'), currency='SLE', country_focus='SL')
    now = timezone.now()
    first = services.fulfill_paid_order(ExamOrder.objects.create(
        user=fam['child'], plan=plan, amount=plan.price, currency='SLE', gateway='monime'), transaction_id='T1')
    gift = ExamOrder.objects.create(user=fam['parent'], beneficiary=fam['child'], plan=plan,
                                    amount=plan.price, currency='SLE', gateway='monime')
    second = services.fulfill_paid_order(gift, transaction_id='T2')
    assert second.user == fam['child']
    assert second.starts_at >= first.expires_at - timedelta(seconds=5)
    assert second.expires_at >= now + timedelta(days=59)


def test_checkout_api_accepts_beneficiary_and_reports_it(fam):
    _manual_gateway(fam['platform'])
    _link(fam['parent'], fam['child'])
    plan = exam_pack_plan()
    c = _api(fam['parent'])
    r = c.post('/api/v1/billing/checkout/', {'plan_id': str(plan.pk), 'gateway': 'orange_money',
                                             'beneficiary_id': str(fam['child'].pk)}, format='json')
    assert r.status_code == 201, r.content
    assert r.json()['order']['beneficiary'] == str(fam['child'].pk)
    assert r.json()['order']['beneficiary_name'] == 'Ibrahim'

    bad = c.post('/api/v1/billing/checkout/', {'plan_id': str(plan.pk), 'gateway': 'orange_money',
                                               'beneficiary_id': str(fam['stranger'].pk)}, format='json')
    assert bad.status_code == 400


def test_pricing_page_offers_linked_children(fam):
    _link(fam['parent'], fam['child'])
    body = _web(fam['parent']).get(f'/pricing/?for={fam["child"].pk}').content.decode()
    assert 'Ibrahim' in body and str(fam['child'].pk) in body
    assert 'Zainab' not in body
