"""Outgoing SMS log (/admin-tools/sms/): every text the platform sent, and for
voucher texts the value of the code, its currency and the sale receipt."""
import csv
import io
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.notifications.models import SmsMessage

from .test_sms_smsgate import smsgate  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_api():
    admin = User.objects.create_user(email='log-sa@x.test', password='pass12345', role='superadmin')
    api = APIClient()
    api.force_authenticate(admin)
    return api


def _sell(api, price, currency='SLE', phone='+905449893788'):
    res = api.post('/api/v1/exam-bank/codes/', {
        'code_category': 'exam', 'code_type': 'limited', 'sale_status': 'sold', 'sale_price': price,
        'sale_currency': currency, 'payment_method': 'cash', 'buyer_phone': phone,
        'send_to_buyer': True}, format='json')
    assert res.status_code == 201, res.data
    return res.data


def test_voucher_sms_records_amount_currency_and_receipt(smsgate, admin_api):  # noqa: F811
    sold = _sell(admin_api, '45.00')
    msg = SmsMessage.objects.get(purpose='voucher')
    assert msg.amount == Decimal('45.00') and msg.currency == 'SLE'
    assert msg.reference == sold['sale_receipt_number'] and msg.reference


def test_log_lists_voucher_value_and_totals(smsgate, admin_api, settings):  # noqa: F811
    settings.SMS_PER_RECIPIENT_PER_HOUR = 50
    a = _sell(admin_api, '45.00')
    _sell(admin_api, '20.00', phone='+23276123456')
    # A resend of the same code is logged again but must not count twice.
    assert admin_api.post(f"/api/v1/exam-bank/codes/{a['id']}/send/", {}, format='json').status_code == 200
    SmsMessage.objects.create(phone='+23276000000', purpose='test', body_preview='hello',
                              status=SmsMessage.STATUS_ACCEPTED)

    data = admin_api.get('/api/v1/sms/messages/').json()
    assert data['count'] == 4
    vouchers = [r for r in data['results'] if r['purpose'] == 'voucher']
    assert {(r['amount'], r['currency']) for r in vouchers} == {('45.00', 'SLE'), ('20.00', 'SLE')}
    assert all(r['reference'].startswith('PMV-') for r in vouchers)
    test_row = next(r for r in data['results'] if r['purpose'] == 'test')
    assert test_row['amount'] is None and test_row['currency'] == ''
    assert '5449893788' not in str(data)        # numbers stay masked
    s = data['summary']
    assert s['messages'] == 4 and s['voucher_messages'] == 3 and s['voucher_codes'] == 2
    assert s['voucher_value'] == [{'currency': 'SLE', 'total': '65.00', 'codes': 2}]


def test_log_filters_by_date_and_phone(smsgate, admin_api):  # noqa: F811
    _sell(admin_api, '45.00')
    SmsMessage.objects.create(phone='+23276000000', purpose='test', body_preview='x',
                              status=SmsMessage.STATUS_ACCEPTED)
    assert admin_api.get('/api/v1/sms/messages/?phone=893788').json()['count'] == 1
    assert admin_api.get('/api/v1/sms/messages/?date_from=2099-01-01').json()['count'] == 0
    assert admin_api.get('/api/v1/sms/messages/?date_to=2000-01-01').json()['count'] == 0


def test_log_csv_export(smsgate, admin_api):  # noqa: F811
    _sell(admin_api, '45.00')
    res = admin_api.get('/api/v1/sms/messages/?export=csv')
    assert res.status_code == 200 and res['Content-Type'].startswith('text/csv')
    assert 'attachment' in res['Content-Disposition']
    rows = list(csv.reader(io.StringIO(res.content.decode('utf-8-sig'))))
    assert rows[0][:7] == ['Sent at (UTC)', 'To', 'Purpose', 'Status', 'Amount', 'Currency', 'Receipt']
    assert rows[1][2] == 'Voucher code' and rows[1][4] == '45.00' and rows[1][5] == 'SLE'
    assert '5449893788' not in res.content.decode('utf-8-sig')


def test_log_is_superadmin_only(smsgate):  # noqa: F811
    teacher = User.objects.create_user(email='t-log@x.test', password='pass12345', role='teacher')
    api = APIClient()
    api.force_authenticate(teacher)
    assert api.get('/api/v1/sms/messages/').status_code == 403
    assert api.get('/api/v1/sms/messages/?export=csv').status_code == 403
