"""Voucher stock printing, vendors, and the voucher finance overview."""
import json

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, User
from apps.billing.models import CodeVendor
from apps.exambank.models import ExamAccessCode
from apps.exambank.services import access_codes

pytestmark = pytest.mark.django_db
CODES = '/api/v1/exam-bank/codes/'
VENDORS = '/api/v1/billing/vendors/'


def _user(email, role, org=None):
    return User.objects.create_user(email=email, password='pass12345', role=role, organization=org)


def _api(user=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    return c


@pytest.fixture
def superadmin():
    return _user('super@x.test', 'superadmin')


@pytest.fixture
def vendor():
    return CodeVendor.objects.create(name='Bo Bookshop', contact_person='Aminata K', phone='+23276123456',
                                     address='12 Bojon St', city='Bo', commission_percent='10.00')


def _stock(api, n=2, **extra):
    res = api.post(CODES + 'bulk-create/', {'count': n, 'code_category': 'exam', 'code_type': 'limited',
                                            'label': 'Stock', 'sale_status': 'unsold', 'sale_price': '20.00',
                                            'sale_currency': 'SLE', **extra}, format='json')
    assert res.status_code == 201, res.content
    return res.data['codes']


def test_stock_codes_keep_an_encrypted_copy_never_the_plain_code(superadmin):
    made = _stock(_api(superadmin), 1)[0]
    row = ExamAccessCode.objects.get(pk=made['id'])
    assert row.code_ciphertext
    stored = json.dumps(list(ExamAccessCode.objects.filter(pk=row.pk).values()), default=str)
    assert made['code'] not in stored and made['code'].replace('-', '') not in stored
    listed = _api(superadmin).get(CODES, {'stock': '1'}).json()['results'][0]
    assert 'code_ciphertext' not in listed and made['code'] not in json.dumps(listed)
    assert listed['reprintable'] is True and listed['print_state'] == 'not_printed'


def test_complimentary_codes_keep_no_copy(superadmin):
    res = _api(superadmin).post(CODES, {'code_category': 'exam', 'code_type': 'limited'}, format='json')
    assert ExamAccessCode.objects.get(pk=res.data['id']).code_ciphertext == ''


def test_print_stock_marks_codes_printed_and_audits_without_code(superadmin):
    api = _api(superadmin)
    made = _stock(api, 2)
    ids = [m['id'] for m in made]
    summary = api.get(CODES + 'stock-summary/').json()
    assert summary['not_printed'] == 2 and summary['printed'] == 0
    res = api.post(CODES + 'print-stock/', {'code_ids': ids}, format='json')
    assert res.status_code == 200 and res['Content-Type'] == 'application/pdf'
    assert res['X-Printed-Count'] == '2'
    rows = ExamAccessCode.objects.filter(pk__in=ids)
    assert all(r.print_count == 1 and r.first_printed_at and r.last_printed_by_id == superadmin.pk for r in rows)
    assert api.get(CODES, {'stock': '1', 'printed': 'no'}).json()['count'] == 0
    assert api.get(CODES, {'stock': '1', 'printed': 'yes'}).json()['count'] == 2
    api.post(CODES + 'print-stock/', {'code_ids': ids}, format='json')
    assert set(ExamAccessCode.objects.filter(pk__in=ids).values_list('print_count', flat=True)) == {2}
    blob = json.dumps(list(AuditLog.objects.values('request_data')), default=str)
    for m in made:
        assert m['code'] not in blob and m['code'].replace('-', '') not in blob


def test_print_new_pdf_also_counts_as_printed(superadmin):
    api = _api(superadmin)
    made = _stock(api, 1)[0]
    api.post(CODES + 'print-new/', {'codes': [made['code']], 'format': 'pdf'}, format='json')
    assert ExamAccessCode.objects.get(pk=made['id']).print_count == 1


def test_sold_or_revoked_codes_cannot_be_printed_from_stock(superadmin):
    api = _api(superadmin)
    a, b = _stock(api, 2)
    api.post(f"{CODES}{a['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    api.post(f"{CODES}{b['id']}/revoke/", {'reason': 'lost card'}, format='json')
    assert ExamAccessCode.objects.get(pk=b['id']).code_ciphertext == ''
    res = api.post(CODES + 'print-stock/', {'code_ids': [a['id'], b['id']]}, format='json')
    assert res.status_code == 404


def test_used_up_code_forgets_its_copy(superadmin):
    api = _api(superadmin)
    made = _stock(api, 1)[0]
    api.post(f"{CODES}{made['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    student = _user('kid@x.test', 'student')
    assert _api(student).post('/api/v1/exam-bank/access/redeem/', {'code': made['code']},
                              format='json').status_code == 201
    assert ExamAccessCode.objects.get(pk=made['id']).code_ciphertext == ''


def test_sales_staff_cannot_print_stock_or_assign_vendors(superadmin, vendor):
    made = _stock(_api(superadmin), 1)
    sales = _user('sales@x.test', 'sales')
    api = _api(sales)
    assert api.post(CODES + 'print-stock/', {'code_ids': [made[0]['id']]}, format='json').status_code == 403
    assert api.post(CODES + 'assign-vendor/', {'code_ids': [made[0]['id']], 'vendor': str(vendor.pk)},
                    format='json').status_code == 403
    assert api.get(CODES + 'finance/').status_code == 403


def test_vendor_crud_is_platform_staff_only_and_validated(superadmin):
    payload = {'name': 'Kenema Stationers', 'contact_person': 'Musa B', 'phone': '+232 77 555 111',
               'email': 'shop@example.test', 'address': '4 Hangha Rd', 'city': 'Kenema',
               'payment_methods': ['cash', 'orange_money'], 'commission_percent': '7.50'}
    org_admin = _user('admin@x.test', 'admin')
    from apps.accounts.models import Organization
    org = Organization.objects.create(name='School A')
    org_admin.organization = org
    org_admin.save()
    assert _api(org_admin).post(VENDORS, payload, format='json').status_code == 403
    assert _api(org_admin).get(VENDORS).status_code == 200
    api = _api(superadmin)
    res = api.post(VENDORS, payload, format='json')
    assert res.status_code == 201, res.content
    assert api.post(VENDORS, dict(payload, phone='call me'), format='json').status_code == 400
    assert api.post(VENDORS, dict(payload, payment_methods=['bitcoin']), format='json').status_code == 400
    assert api.post(VENDORS, dict(payload, commission_percent='150'), format='json').status_code == 400
    vid = res.data['id']
    assert api.patch(f'{VENDORS}{vid}/', {'is_active': False}, format='json').status_code == 200
    assert AuditLog.objects.filter(action__in=['BILLING_VENDOR_CREATE', 'BILLING_VENDOR_UPDATE']).count() == 2


def test_public_vendor_list_hides_private_fields(vendor):
    CodeVendor.objects.create(name='Hidden', contact_person='X', phone='+23270000000', address='Y',
                              show_publicly=False)
    CodeVendor.objects.create(name='Closed', contact_person='X', phone='+23270000000', address='Y',
                              is_active=False)
    vendor.notes = 'secret note'
    vendor.id_document_number = 'SL-123'
    vendor.save()
    res = _api().get(VENDORS + 'public/')
    assert res.status_code == 200
    names = [v['name'] for v in res.json()['results']]
    assert names == ['Bo Bookshop']
    body = json.dumps(res.json())
    assert 'secret note' not in body and 'SL-123' not in body and 'commission' not in body
    assert 'Aminata' not in body
    assert _api().get('/vendors/').status_code == 200


def test_assign_vendor_sale_and_finance_overview(superadmin, vendor):
    api = _api(superadmin)
    made = _stock(api, 3)
    ids = [m['id'] for m in made]
    res = api.post(CODES + 'assign-vendor/', {'code_ids': ids, 'vendor': str(vendor.pk)}, format='json')
    assert res.json()['updated_count'] == 3
    # Sell two: one keeps the assigned vendor, one is recorded against it explicitly
    api.post(f'{CODES}{ids[0]}/record-sale/', {'payment_method': 'cash'}, format='json')
    api.post(f'{CODES}{ids[1]}/record-sale/', {'payment_method': 'orange_money', 'vendor': str(vendor.pk)},
             format='json')
    student = _user('kid@x.test', 'student')
    _api(student).post('/api/v1/exam-bank/access/redeem/', {'code': made[0]['code']}, format='json')

    fin = api.get(CODES + 'finance/').json()
    assert fin['sold'] == 2 and fin['in_stock'] == 1
    assert fin['sold_used'] == 1 and fin['sold_unused'] == 1
    assert fin['revenue_by_currency'] == [{'currency': 'SLE', 'revenue': '40.00', 'count': 2}]
    row = fin['by_vendor'][0]
    assert row['name'] == 'Bo Bookshop' and row['sold'] == 2 and row['in_stock'] == 1
    assert row['commission_due'] == [{'currency': 'SLE', 'amount': '4.00'}]
    listed = api.get(CODES, {'sale_status': 'sold', 'used': 'yes'}).json()
    assert [r['id'] for r in listed['results']] == [ids[0]]
    assert listed['results'][0]['vendor_name'] == 'Bo Bookshop'
    # vendor with sales cannot be deleted
    assert api.delete(f'{VENDORS}{vendor.pk}/').status_code == 400


def test_new_pages_render(superadmin):
    c = APIClient()
    c.force_login(superadmin)
    for url in ('/admin-tools/exam-access-codes/stock/', '/admin-tools/finance/vouchers/', '/admin-tools/vendors/'):
        res = c.get(url)
        assert res.status_code == 200, url
        assert b'afrilumen' not in res.content.lower()
    student = _user('kid2@x.test', 'student')
    c.force_login(student)
    assert c.get('/admin-tools/finance/vouchers/').status_code in (302, 403)


# ── Vendor accounts, remittances and statements ─────────────────────────────

def _vendor_with_account(superadmin, email='shop@vendor.test', pct='10.00'):
    seller = _user(email, 'sales')
    res = _api(superadmin).post(VENDORS, {
        'name': 'Makeni Mart', 'contact_person': 'Fatu S', 'phone': '+23278000111', 'address': '1 Azzolini Hwy',
        'commission_percent': pct, 'account_emails': [email]}, format='json')
    assert res.status_code == 201, res.content
    return CodeVendor.objects.get(pk=res.data['id']), seller


def test_vendor_accounts_must_be_sales_users(superadmin):
    _user('teacher@x.test', 'teacher')
    res = _api(superadmin).post(VENDORS, {
        'name': 'X', 'contact_person': 'Y', 'phone': '+23278000111', 'address': 'Z',
        'account_emails': ['teacher@x.test']}, format='json')
    assert res.status_code == 400


def test_vendor_account_sees_and_sells_only_its_own_stock(superadmin):
    vendor, seller = _vendor_with_account(superadmin)
    api = _api(superadmin)
    mine, other = _stock(api, 2), _stock(api, 1)
    api.post(CODES + 'assign-vendor/', {'code_ids': [m['id'] for m in mine], 'vendor': str(vendor.pk)},
             format='json')
    sapi = _api(seller)
    seen = {r['id'] for r in sapi.get(CODES).json()['results']}
    assert seen == {m['id'] for m in mine}
    # Selling another vendor's / unassigned card is refused (out of scope -> 404)
    assert sapi.post(f"{CODES}{other[0]['id']}/record-sale/", {'payment_method': 'cash'},
                     format='json').status_code == 404
    res = sapi.post(f"{CODES}{mine[0]['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    assert res.status_code == 200, res.content
    row = ExamAccessCode.objects.get(pk=mine[0]['id'])
    assert row.vendor_id == vendor.pk and row.sold_by_id == seller.pk and row.sale_status == 'sold'


def test_vendor_cannot_sell_card_moved_to_another_vendor(superadmin):
    vendor, seller = _vendor_with_account(superadmin)
    other = CodeVendor.objects.create(name='Other', contact_person='A', phone='+23270000000', address='B')
    api = _api(superadmin)
    made = _stock(api, 1)[0]
    api.post(CODES + 'assign-vendor/', {'code_ids': [made['id']], 'vendor': str(vendor.pk)}, format='json')
    row = ExamAccessCode.objects.get(pk=made['id'])
    with pytest.raises(access_codes.CodeError) as exc:
        ExamAccessCode.objects.filter(pk=row.pk).update(vendor=other)
        access_codes.record_sale(seller, row, payment_method='cash')
    assert exc.value.code == 'not_your_vendor_stock'


def test_statement_commission_remittance_and_balance(superadmin):
    vendor, seller = _vendor_with_account(superadmin, pct='10.00')
    api = _api(superadmin)
    made = _stock(api, 3)            # SLE 20.00 each
    api.post(CODES + 'assign-vendor/', {'code_ids': [m['id'] for m in made], 'vendor': str(vendor.pk)},
             format='json')
    for m in made[:2]:
        _api(seller).post(f"{CODES}{m['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    st = api.get(f'{VENDORS}{vendor.pk}/statement/').json()
    assert st['in_stock'] == 1
    assert st['all_time'] == [{'currency': 'SLE', 'sold': 2, 'used': 0, 'gross': '40.00', 'commission': '4.00',
                               'net_due': '36.00', 'remitted': '0.00', 'balance': '36.00'}]
    # Only platform staff record money in; the vendor itself cannot
    assert _api(seller).post(f'{VENDORS}{vendor.pk}/remittances/', {'amount': '30.00'},
                             format='json').status_code == 403
    res = api.post(f'{VENDORS}{vendor.pk}/remittances/', {'amount': '30.00', 'currency': 'SLE',
                                                          'method': 'orange_money', 'reference': 'OM-1'},
                   format='json')
    assert res.status_code == 201, res.content
    assert api.post(f'{VENDORS}{vendor.pk}/remittances/', {'amount': '-5'}, format='json').status_code == 400
    st = api.get(f'{VENDORS}{vendor.pk}/statement/').json()['all_time'][0]
    assert st['remitted'] == '30.00' and st['balance'] == '6.00'
    # Voiding needs a reason and restores the balance
    rid = res.data['id']
    assert api.post(f'{VENDORS}{vendor.pk}/remittances/{rid}/void/', {}, format='json').status_code == 400
    assert api.post(f'{VENDORS}{vendor.pk}/remittances/{rid}/void/', {'reason': 'typo'},
                    format='json').status_code == 200
    assert api.get(f'{VENDORS}{vendor.pk}/statement/').json()['all_time'][0]['balance'] == '36.00'
    assert AuditLog.objects.filter(action='BILLING_VENDOR_REMITTANCE_VOID').exists()
    # The vendor sees its own position
    mine = _api(seller).get(VENDORS + 'mine/').json()['results']
    assert mine[0]['all_time'][0]['commission'] == '4.00'
    # Finance overview carries the balance
    fin = api.get(CODES + 'finance/').json()
    assert fin['by_vendor'][0]['balance'][0]['amount'] == '36.00'
    # A vendor with payments on record cannot be deleted
    assert api.delete(f'{VENDORS}{vendor.pk}/').status_code == 400


def test_commission_is_saved_per_sale_and_rate_changes_do_not_rewrite_history(superadmin):
    vendor, seller = _vendor_with_account(superadmin, pct='10.00')
    api = _api(superadmin)
    made = _stock(api, 2)            # SLE 20.00 each
    api.post(CODES + 'assign-vendor/', {'code_ids': [m['id'] for m in made], 'vendor': str(vendor.pk)},
             format='json')
    _api(seller).post(f"{CODES}{made[0]['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    first = ExamAccessCode.objects.get(pk=made[0]['id'])
    assert str(first.commission_percent) == '10.00' and str(first.commission_amount) == '2.00'

    # The rate rises to 25%: only the next sale uses it
    api.patch(f'{VENDORS}{vendor.pk}/', {'commission_percent': '25.00'}, format='json')
    _api(seller).post(f"{CODES}{made[1]['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    second = ExamAccessCode.objects.get(pk=made[1]['id'])
    assert str(second.commission_percent) == '25.00' and str(second.commission_amount) == '5.00'
    assert str(ExamAccessCode.objects.get(pk=first.pk).commission_amount) == '2.00'

    st = api.get(f'{VENDORS}{vendor.pk}/statement/').json()['all_time'][0]
    assert st['gross'] == '40.00' and st['commission'] == '7.00' and st['net_due'] == '33.00'
    fin = api.get(CODES + 'finance/').json()['by_vendor'][0]
    assert fin['commission_due'] == [{'currency': 'SLE', 'amount': '7.00'}]
    assert fin['commission_percent'] == '25.00'        # current rate, shown for reference
    listed = {r['id']: r for r in api.get(CODES, {'sale_status': 'sold'}).json()['results']}
    assert listed[first.pk.__str__()]['commission_amount'] == '2.00'


def test_admin_sale_through_assigned_vendor_saves_commission(superadmin, vendor):
    api = _api(superadmin)
    made = _stock(api, 1)[0]
    api.post(CODES + 'assign-vendor/', {'code_ids': [made['id']], 'vendor': str(vendor.pk)}, format='json')
    api.post(f"{CODES}{made['id']}/record-sale/", {'payment_method': 'cash'}, format='json')   # no vendor param
    row = ExamAccessCode.objects.get(pk=made['id'])
    assert row.vendor_id == vendor.pk and str(row.commission_amount) == '2.00'
    direct = _stock(api, 1)[0]
    api.post(f"{CODES}{direct['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    assert ExamAccessCode.objects.get(pk=direct['id']).commission_amount is None


def test_key_rotation_reencrypts_stock_codes(superadmin, settings):
    from cryptography.fernet import Fernet
    from django.core.management import call_command
    from apps.exambank.services import code_vault
    old_key, new_key = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    settings.CONFIG_ENCRYPTION_KEY = old_key
    made = _stock(_api(superadmin), 1)[0]
    settings.CONFIG_ENCRYPTION_KEY = f'{new_key},{old_key}'
    call_command('reencrypt_config_secrets')
    settings.CONFIG_ENCRYPTION_KEY = new_key          # old key dropped
    row = ExamAccessCode.objects.get(pk=made['id'])
    plains, skipped = code_vault.reveal_for_print([row])
    assert plains[row.pk] == made['code'] and not skipped


# ── Receipts, sending codes to buyers, vendor sales page ───────────────────

@pytest.fixture
def mail_and_sms(settings):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.SMS_BACKEND = 'console'
    return settings


def test_every_sale_gets_a_receipt_number_and_pdf(superadmin):
    api = _api(superadmin)
    made = _stock(api, 1)[0]
    assert ExamAccessCode.objects.get(pk=made['id']).sale_receipt_number is None
    assert api.get(f"{CODES}{made['id']}/receipt/").status_code == 400          # not sold yet
    res = api.post(f"{CODES}{made['id']}/record-sale/", {'payment_method': 'cash', 'buyer_name': 'Isata',
                                                          'buyer_email': 'ISATA@Example.test'}, format='json')
    assert res.status_code == 200, res.content
    assert res.data['sale_receipt_number'].startswith('PMV-') and res.data['buyer_email'] == 'isata@example.test'
    pdf = api.get(f"{CODES}{made['id']}/receipt/", {'inline': '1'})
    assert pdf.status_code == 200 and pdf['Content-Type'] == 'application/pdf'
    assert pdf['Content-Disposition'].startswith('inline')
    assert made['code'].encode() not in pdf.content
    # directly sold codes get one too; receipt numbers are unique
    sold = api.post(CODES, {'code_category': 'exam', 'code_type': 'limited', 'sale_status': 'sold',
                            'sale_price': '20.00', 'payment_method': 'orange_money'}, format='json')
    assert sold.data['sale_receipt_number'] and sold.data['sale_receipt_number'] != res.data['sale_receipt_number']
    assert api.post(f"{CODES}{_stock(api, 1)[0]['id']}/record-sale/",
                    {'payment_method': 'cash', 'buyer_email': 'not-an-email'}, format='json').status_code == 400


def test_record_sale_can_send_code_by_sms_and_email(superadmin, mail_and_sms):
    from django.core import mail
    from apps.notifications.models import SmsMessage
    api = _api(superadmin)
    made = _stock(api, 1)[0]
    res = api.post(f"{CODES}{made['id']}/record-sale/", {
        'payment_method': 'orange_money', 'buyer_name': 'Isata', 'buyer_phone': '076123456',
        'buyer_email': 'isata@example.test', 'send_to_buyer': True}, format='json')
    assert res.status_code == 200, res.content
    assert res.data['delivery']['sms'] == 'sent' and res.data['delivery']['email'] == 'sent'
    sent = [m for m in mail.outbox if 'voucher code' in m.subject]
    assert len(sent) == 1 and made['code'] in sent[0].body
    assert sent[0].attachments[0][0].startswith('passmark-receipt-PMV-')
    msg = SmsMessage.objects.get(purpose='voucher')
    assert msg.phone == '+23276123456'
    assert made['code'] not in msg.body_preview                 # only the encrypted text holds it
    row = ExamAccessCode.objects.get(pk=made['id'])
    assert row.code_send_count == 1 and made['code'] not in row.code_last_sent_to
    blob = json.dumps(list(AuditLog.objects.values()), default=str)
    assert made['code'] not in blob and made['code'].replace('-', '') not in blob


def test_resend_uses_encrypted_copy_and_is_capped(superadmin, mail_and_sms):
    from django.core import mail
    api = _api(superadmin)
    # Sold straight away (paid by mobile money): the code can be sent again later
    sold = api.post(CODES, {'code_category': 'exam', 'code_type': 'limited', 'sale_status': 'sold',
                            'sale_price': '20.00', 'payment_method': 'orange_money',
                            'buyer_email': 'buyer@example.test', 'send_to_buyer': True}, format='json')
    assert sold.status_code == 201 and sold.data['delivery']['email'] == 'sent'
    assert sold.data['can_send'] is True
    for _ in range(4):
        assert api.post(f"{CODES}{sold.data['id']}/send/", {}, format='json').status_code == 200
    sent = [m for m in mail.outbox if 'voucher code' in m.subject]
    assert len(sent) == 5 and all(sold.data['code'] in m.body for m in sent)
    res = api.post(f"{CODES}{sold.data['id']}/send/", {}, format='json')
    assert res.status_code == 429 and res.json()['error_type'] == 'send_limit_reached'


def test_voucher_email_is_html_with_bold_code(superadmin):
    """The buyer gets a branded HTML email (code in bold, redeem button) with a
    plain-text copy and the receipt PDF attached."""
    from django.core import mail
    api = _api(superadmin)
    sold = api.post(CODES, {'code_category': 'exam', 'code_type': 'limited', 'sale_status': 'sold',
                            'sale_price': '20.00', 'payment_method': 'cash', 'buyer_name': 'Fenty James',
                            'buyer_email': 'buyer@example.test', 'send_to_buyer': True}, format='json')
    assert sold.data['delivery']['email'] == 'sent'
    msg = [m for m in mail.outbox if 'voucher code' in m.subject][-1]
    plain = sold.data['code']
    html = dict((mt, body) for body, mt in msg.alternatives)['text/html']
    assert f'<strong>{plain}</strong>' in html
    assert 'Hello Fenty James' in html and 'Redeem my code' in html
    assert sold.data['redeem_url'].replace('&', '&amp;') in html
    assert f'*{plain}*' in msg.body and '<' not in msg.body       # readable plain-text part
    assert any(a[0].endswith('.pdf') for a in msg.attachments)


def test_failed_email_says_which_channel_failed(superadmin, monkeypatch):
    """A sale whose email bounces at the mail server names the failing channel,
    both when sold-and-sent at once and on a later re-send."""
    from apps.core import mailer

    def refuse(*a, **k):
        raise ConnectionError('server closed the connection')
    monkeypatch.setattr(mailer, 'send_with_attachments', refuse)
    api = _api(superadmin)
    sold = api.post(CODES, {'code_category': 'exam', 'code_type': 'limited', 'sale_status': 'sold',
                            'sale_price': '20.00', 'payment_method': 'cash',
                            'buyer_email': 'buyer@example.test', 'send_to_buyer': True}, format='json')
    assert sold.status_code == 201
    d = sold.data['delivery']
    assert d['error'] == 'delivery_unavailable' and d['channels'] == {'sms': 'skipped', 'email': 'failed'}
    assert 'Email could not be sent' in d['detail'] and 'SMTP' in d['detail']
    assert 'No buyer phone number' in d['detail']
    res = api.post(f"{CODES}{sold.data['id']}/send/", {}, format='json')
    assert res.status_code == 503 and res.json()['channels']['email'] == 'failed'
    assert ExamAccessCode.objects.get(pk=sold.data['id']).code_send_count == 0


def test_send_needs_contact_and_working_channel(superadmin, settings):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.dummy.EmailBackend'
    api = _api(superadmin)
    sold = api.post(CODES, {'code_category': 'exam', 'code_type': 'limited', 'sale_status': 'sold',
                            'sale_price': '20.00', 'payment_method': 'cash'}, format='json')
    url = f"{CODES}{sold.data['id']}/send/"
    assert api.post(url, {}, format='json').json()['error_type'] == 'buyer_contact_required'
    assert api.post(url, {'phone': 'abc'}, format='json').json()['error_type'] == 'invalid_phone'
    res = api.post(url, {'email': 'b@example.test'}, format='json')
    assert res.status_code == 503 and res.json()['error_type'] == 'delivery_unavailable'
    assert res.json()['channels'] == {'sms': 'skipped', 'email': 'disabled'}
    assert 'Email is switched off' in res.json()['detail']
    assert ExamAccessCode.objects.get(pk=sold.data['id']).code_send_count == 0
    # complimentary codes keep no copy and cannot be sent
    comp = api.post(CODES, {'code_category': 'exam', 'code_type': 'limited'}, format='json')
    assert api.post(f"{CODES}{comp.data['id']}/send/", {'email': 'b@example.test'},
                    format='json').json()['error_type'] == 'code_not_sold'


def test_vendor_account_can_send_and_get_receipts_for_its_own_sales_only(superadmin, mail_and_sms):
    vendor, seller = _vendor_with_account(superadmin)
    api = _api(superadmin)
    mine, other = _stock(api, 1)[0], _stock(api, 1)[0]
    api.post(CODES + 'assign-vendor/', {'code_ids': [mine['id']], 'vendor': str(vendor.pk)}, format='json')
    api.post(f"{CODES}{other['id']}/record-sale/", {'payment_method': 'cash', 'buyer_email': 'x@example.test'},
             format='json')
    sapi = _api(seller)
    res = sapi.post(f"{CODES}{mine['id']}/record-sale/", {'payment_method': 'cash', 'buyer_phone': '+23276111222',
                                                          'send_to_buyer': True}, format='json')
    assert res.data['delivery']['sms'] == 'sent'
    assert sapi.get(f"{CODES}{mine['id']}/receipt/").status_code == 200
    assert sapi.get(f"{CODES}{other['id']}/receipt/").status_code == 404
    assert sapi.post(f"{CODES}{other['id']}/send/", {}, format='json').status_code == 404


def test_vendor_sales_page_lists_the_codes_it_sold(superadmin, vendor):
    api = _api(superadmin)
    made = _stock(api, 2)
    api.post(CODES + 'assign-vendor/', {'code_ids': [m['id'] for m in made], 'vendor': str(vendor.pk)},
             format='json')
    api.post(f"{CODES}{made[0]['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    c = APIClient()
    c.force_login(superadmin)
    page = c.get(f'/admin-tools/vendors/{vendor.pk}/')
    assert page.status_code == 200 and b'Bo Bookshop' in page.content and b'al-voucher-i18n' in page.content
    sold = api.get(CODES, {'vendor': str(vendor.pk), 'sale_status': 'sold'}).json()['results']
    assert [r['id'] for r in sold] == [made[0]['id']] and sold[0]['sale_receipt_number']
    stock = api.get(CODES, {'vendor': str(vendor.pk), 'stock': '1'}).json()['results']
    assert [r['id'] for r in stock] == [made[1]['id']]
    import uuid
    assert c.get(f'/admin-tools/vendors/{uuid.uuid4()}/').status_code == 404


# ── Vendor logos, home page vendor marquee, dashboard ──────────────────────

def _png(w=400, h=300, fmt='PNG'):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (w, h), (20, 90, 200)).save(buf, fmt)
    buf.seek(0)
    return buf.getvalue()


@pytest.fixture
def media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    return tmp_path


def test_vendor_logo_upload_is_reencoded_and_replaceable(superadmin, vendor, media):
    from django.core.files.uploadedfile import SimpleUploadedFile
    api = _api(superadmin)
    url = f'{VENDORS}{vendor.pk}/logo/'
    res = api.post(url, {'logo': SimpleUploadedFile('shop.png', _png(), 'image/png')}, format='multipart')
    assert res.status_code == 200, res.content
    vendor.refresh_from_db()
    first = vendor.logo.name
    assert first.endswith('.webp') and res.data['logo_url'].endswith('.webp')
    from PIL import Image
    with Image.open(vendor.logo.path) as im:
        assert im.format == 'WEBP' and im.size == (341, 256)    # 400x300 → short side 256, shape kept
    assert api.get(f'{VENDORS}{vendor.pk}/').data['logo_url'] == res.data['logo_url']
    # replacing removes the old file
    api.post(url, {'logo': SimpleUploadedFile('b.jpg', _png(fmt='JPEG'), 'image/jpeg')}, format='multipart')
    vendor.refresh_from_db()
    assert vendor.logo.name != first and not (media / first).exists()
    # renamed / non-image files are refused
    bad = api.post(url, {'logo': SimpleUploadedFile('x.png', b'<svg xmlns="http://www.w3.org/2000/svg"/>',
                                                    'image/png')}, format='multipart')
    assert bad.status_code == 400 and bad.json()['error_type'] == 'validation_error'
    assert api.delete(url).data['logo_url'] is None
    vendor.refresh_from_db()
    assert not vendor.logo
    assert AuditLog.objects.filter(action='BILLING_VENDOR_LOGO_UPLOAD').count() == 2


def test_sales_accounts_cannot_change_vendor_logo(superadmin, media):
    from django.core.files.uploadedfile import SimpleUploadedFile
    v, seller = _vendor_with_account(superadmin)
    res = _api(seller).post(f'{VENDORS}{v.pk}/logo/', {'logo': SimpleUploadedFile('a.png', _png(), 'image/png')},
                            format='multipart')
    assert res.status_code in (403, 404)


def test_home_page_shows_public_vendor_marquee(superadmin, vendor, media):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.test import Client
    vendor.show_publicly = True
    vendor.save()
    CodeVendor.objects.create(name='Hidden Kiosk', phone='+23276000000', address='x', show_publicly=False)
    page = Client().get('/')
    html = page.content.decode()
    assert page.status_code == 200 and 'id="vendors"' in html and 'Bo Bookshop' in html
    assert 'Hidden Kiosk' not in html
    assert html.index('id="vendors"') < html.index('id="pricing-preview"')
    assert 'pm-vendors-data' in html and 'aria-hidden="true"' in html
    _api(superadmin).post(f'{VENDORS}{vendor.pk}/logo/',
                          {'logo': SimpleUploadedFile('a.png', _png(), 'image/png')}, format='multipart')
    assert '/media/vendors/logos/' in Client().get('/').content.decode()
    CodeVendor.objects.update(show_publicly=False)
    assert 'id="vendors"' not in Client().get('/').content.decode()


def test_dashboard_shows_voucher_and_vendor_overview(superadmin, vendor):
    from django.test import Client
    api = _api(superadmin)
    made = _stock(api, 3)
    api.post(CODES + 'assign-vendor/', {'code_ids': [made[0]['id']], 'vendor': str(vendor.pk)}, format='json')
    api.post(f"{CODES}{made[0]['id']}/record-sale/", {'payment_method': 'cash'}, format='json')
    c = Client()
    c.force_login(superadmin)
    html = c.get('/dashboard/').content.decode()
    assert 'Voucher Cards, Sales & Vendors' in html and 'Bo Bookshop' in html
    assert f'/admin-tools/vendors/{vendor.pk}/' in html and 'SLE 18.00' in html   # 20 less 10% commission


def test_dashboard_shows_vendor_panel_to_its_sales_account(superadmin):
    from django.test import Client
    v, seller = _vendor_with_account(superadmin)
    c = Client()
    c.force_login(seller)
    html = c.get('/dashboard/').content.decode()
    assert 'Makeni Mart' in html and 'Voucher Cards, Sales & Vendors' not in html
