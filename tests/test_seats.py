"""School seat licences (apps/billing/seats.py)."""
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.billing import seats
from apps.billing.models import ExamPlan, SeatLicense
from apps.exambank.models import ExamAccessGrant

from .exambank_helpers import org, user

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    a, b = org('School A'), org('School B')
    plan = ExamPlan.objects.create(code='term', name='Term pass', plan_kind=ExamPlan.KIND_SUBSCRIPTION,
                                   billing_interval=ExamPlan.INTERVAL_MONTHLY, valid_days=90,
                                   price=Decimal('20.00'), currency='SLE', exam_types=['WASSCE'])
    return type('W', (), dict(
        a=a, b=b, plan=plan,
        admin=user('adm@a.test', 'admin', a), other_admin=user('adm@b.test', 'admin', b),
        students=[user(f's{i}@a.test', 'student', a) for i in range(3)],
        outsider=user('s@b.test', 'student', b),
        finance=user('fin@p.test', 'superadmin', None, is_superuser=True, is_staff=True)))


def _paid(world, n=2):
    lic = seats.request_license(world.admin, plan_id=world.plan.pk, seats=n, billing_contact='Bursar')
    return seats.mark_paid(lic, actor=world.finance, payment_reference='BANK-1')


def test_request_numbers_invoices_and_prices(world):
    lic = seats.request_license(world.admin, plan_id=world.plan.pk, seats=30)
    lic2 = seats.request_license(world.admin, plan_id=world.plan.pk, seats=1)
    year = timezone.now().year
    assert lic.invoice_number == f'INV-{year}-00001' and lic2.invoice_number == f'INV-{year}-00002'
    assert lic.amount == Decimal('600.00') and lic.status == SeatLicense.STATUS_INVOICED and lic.due_date
    assert AuditLog.objects.filter(action='BILLING_SEATS_REQUEST').count() == 2
    with pytest.raises(ValidationError):
        seats.request_license(world.admin, plan_id=world.plan.pk, seats=0)
    with pytest.raises(PermissionDenied):
        seats.request_license(world.students[0], plan_id=world.plan.pk, seats=5)
    with pytest.raises(PermissionDenied):
        seats.request_license(world.finance, plan_id=world.plan.pk, seats=5)   # no institution


def test_assign_requires_payment_and_respects_seat_count_and_scope(world):
    lic = seats.request_license(world.admin, plan_id=world.plan.pk, seats=2)
    with pytest.raises(ValidationError) as e:
        seats.assign(lic, [world.students[0].pk], actor=world.admin)
    assert e.value.code == 'not_paid'
    with pytest.raises(PermissionDenied):
        seats.mark_paid(lic, actor=world.admin, payment_reference='x')        # school cannot self-confirm
    lic = seats.mark_paid(lic, actor=world.finance, payment_reference='BANK-1')
    assert lic.expires_at and lic.status == SeatLicense.STATUS_PAID
    with pytest.raises(ValidationError) as e:
        seats.assign(lic, [s.pk for s in world.students], actor=world.admin)
    assert e.value.code == 'not_enough_seats'
    out = seats.assign(lic, [world.students[0].pk, world.outsider.pk], actor=world.admin)
    assert out == {'assigned': 1, 'skipped': 1, 'used': 1, 'seats': 2}       # outsider silently not eligible
    g = ExamAccessGrant.objects.get(user=world.students[0])
    assert g.source == 'seat' and g.attempts_allowed is None and g.exam_types == ['WASSCE'] and g.expires_at == lic.expires_at
    with pytest.raises(PermissionDenied):
        seats.assign(lic, [world.students[1].pk], actor=world.other_admin)


def test_seat_grant_unlocks_exams_and_unassign_revokes(world):
    lic = _paid(world)
    seats.assign(lic, [world.students[0].pk], actor=world.admin)
    a = lic.assignments.get()
    assert ExamAccessGrant.objects.filter(user=world.students[0], revoked_at__isnull=True).exists()
    seats.unassign(a, actor=world.admin)
    a.refresh_from_db()
    assert a.revoked_at and ExamAccessGrant.objects.get(pk=a.grant_id).revoked_at
    assert seats.used_seats(lic) == 0
    seats.assign(lic, [world.students[0].pk], actor=world.admin)           # the freed seat can be reused
    assert seats.used_seats(lic) == 1


def test_cancel_paid_licence_revokes_every_grant(world):
    lic = _paid(world)
    seats.assign(lic, [world.students[0].pk, world.students[1].pk], actor=world.admin)
    with pytest.raises(PermissionDenied):
        seats.cancel(lic, actor=world.admin)                                # paid: finance only
    seats.cancel(lic, actor=world.finance, reason='refund')
    assert not ExamAccessGrant.objects.filter(source='seat', revoked_at__isnull=True).exists()
    unpaid = seats.request_license(world.admin, plan_id=world.plan.pk, seats=1)
    assert seats.cancel(unpaid, actor=world.admin).status == SeatLicense.STATUS_CANCELLED


def test_invoice_pdf_renders_both_states(world):
    lic = seats.request_license(world.admin, plan_id=world.plan.pk, seats=3, purchase_order='PO-9')
    assert seats.invoice_pdf(lic).startswith(b'%PDF')
    lic = seats.mark_paid(lic, actor=world.finance, payment_reference='BANK-1')
    assert seats.invoice_pdf(lic).startswith(b'%PDF')


def test_api_scoping_and_page(world):
    c = APIClient()
    c.force_authenticate(world.admin)
    r = c.post('/api/v1/billing/seats/', {'plan_id': str(world.plan.pk), 'seats': 2}, format='json')
    assert r.status_code == 201
    lid = r.json()['id']
    assert c.get('/api/v1/billing/seats/').json()['can_buy'] is True
    pdf = c.get(f'/api/v1/billing/seats/{lid}/invoice.pdf?inline=1')
    assert pdf.status_code == 200 and pdf['Content-Disposition'].startswith('inline')
    other = APIClient()
    other.force_authenticate(world.other_admin)
    assert other.get(f'/api/v1/billing/seats/{lid}/').status_code == 404
    assert other.get('/api/v1/billing/seats/').json()['results'] == []
    stu = APIClient()
    stu.force_authenticate(world.students[0])
    assert stu.get('/api/v1/billing/seats/').status_code == 403
    assert c.post(f'/api/v1/billing/seats/{lid}/mark-paid/', {'payment_reference': 'x'}, format='json').status_code == 403
    fin = APIClient()
    fin.force_authenticate(world.finance)
    assert fin.post(f'/api/v1/billing/seats/{lid}/mark-paid/', {'payment_reference': 'B-7'}, format='json').status_code == 200
    d = c.get(f'/api/v1/billing/seats/{lid}/').json()
    assert {s['id'] for s in d['eligible']} == {str(s.pk) for s in world.students}
    r = c.post(f'/api/v1/billing/seats/{lid}/assign/', {'student_ids': [str(world.students[0].pk)]}, format='json')
    assert r.status_code == 200 and r.json()['assigned'] == 1
    page = Client()
    page.force_login(world.admin)
    assert page.get('/admin-tools/seats/').status_code == 200
    page.force_login(world.students[0])
    assert page.get('/admin-tools/seats/').status_code == 403
