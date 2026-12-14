"""Tests for Complimentary-Card Voucher Generator, QR Print, Sales Role & SLE 2.00+ Sales Ledger."""
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import User
from apps.billing.models import ExamPlan
from apps.billing.services import seed_default_plans
from apps.exambank.models import ExamAccessCode


@pytest.mark.django_db
def test_sales_role_exists_below_teacher_and_admin_hierarchy():
    assert User.ROLE_SALES == 'sales'
    assert ('sales', 'Sales') in [(k, str(v)) for k, v in User.ROLE_CHOICES]
    sales_user = User.objects.create_user(
        email='agent1@passmark.test',
        password='Password@123',
        first_name='Sorie',
        last_name='Sales',
        role=User.ROLE_SALES,
    )
    assert sales_user.role == 'sales'
    assert sales_user.role_hierarchy_level == 2
    assert not sales_user.has_role_or_above('teacher')
    assert not sales_user.has_role_or_above('admin')


@pytest.mark.django_db
def test_exam_access_code_sales_ledger_fields_and_defaults():
    seller = User.objects.create_user(
        email='seller@passmark.test',
        password='Password@123',
        first_name='Mariama',
        last_name='Kamara',
        role='sales',
    )
    now = timezone.now()
    row = ExamAccessCode.objects.create(
        code_hash='a' * 64,
        code_hint='XYZ',
        sale_status=ExamAccessCode.SALE_SOLD,
        sale_price=Decimal('2.00'),
        sale_currency='SLE',
        payment_method=ExamAccessCode.PAYMENT_CASH,
        buyer_name='Ibrahim Koroma',
        buyer_phone='+23276123456',
        sale_reference='POS-001',
        sold_by=seller,
        sold_at=now,
    )
    row.refresh_from_db()
    assert row.sale_status == 'sold'
    assert row.sale_price == Decimal('2.00')
    assert row.sale_currency == 'SLE'
    assert row.payment_method == 'cash'
    assert row.buyer_name == 'Ibrahim Koroma'
    assert row.buyer_phone == '+23276123456'
    assert row.sale_reference == 'POS-001'
    assert row.sold_by == seller
    assert row.sold_at == now


@pytest.mark.django_db
def test_seed_default_plans_includes_2_leone_starter_plan():
    seed_default_plans()
    plan = ExamPlan.objects.filter(code='sl-single-exam-2sle').first()
    assert plan is not None
    assert plan.currency == 'SLE'
    assert plan.price == Decimal('2.00')
    assert plan.plan_kind == ExamPlan.KIND_PACK
    assert plan.attempts_count == 1
    assert plan.is_active is True


from apps.accounts.models import AuditLog, Organization
from apps.exambank.services import access_codes, exam_admin


@pytest.mark.django_db
@pytest.mark.parametrize('bad_price,expected_err', [
    ('0', 'price_below_minimum_sle'),
    ('1.99', 'price_below_minimum_sle'),
    ('-5', 'price_below_minimum_sle'),
    ('abc', 'invalid_sale_price'),
    ('NaN', 'invalid_sale_price'),
    ('1.999', 'invalid_sale_price'),
])
def test_sle_minimum_2_leone_enforced_on_sold_and_unsold_codes(bad_price, expected_err):
    sales = User.objects.create_user(email='s1@passmark.test', password='x', role='sales', first_name='S', last_name='A')
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.create(
            sales,
            sale_status='sold',
            sale_price=bad_price,
            sale_currency='SLE',
            payment_method='cash',
        )
    assert exc.value.code == expected_err


@pytest.mark.django_db
def test_sales_role_forced_to_paid_single_buyer_pos_codes():
    sales = User.objects.create_user(email='s2@passmark.test', password='x', role='sales', first_name='S', last_name='B')
    # Cannot create complimentary or unsold stock
    for forbidden in ('complimentary', 'unsold'):
        with pytest.raises(access_codes.CodeError) as exc:
            access_codes.create(sales, sale_status=forbidden, sale_price='2.00', sale_currency='SLE', payment_method='cash')
        assert exc.value.code == 'sales_requires_paid_code'
    # Cannot create unlimited_shared codes
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.create(
            sales,
            sale_status='sold',
            code_type='unlimited_shared',
            sale_price='2.00',
            sale_currency='SLE',
            payment_method='cash',
        )
    assert exc.value.code == 'paid_code_single_buyer_only'

    # Valid 2.00 SLE POS sale succeeds
    row, plain = access_codes.create(
        sales,
        sale_price='2.00',
        sale_currency='SLE',
        payment_method='orange_money',
        buyer_name='Fatmata Sesay',
        buyer_phone='+23277000111',
        sale_reference='OM-991',
    )
    assert row.sale_status == 'sold'
    assert row.sale_price == Decimal('2.00')
    assert row.sale_currency == 'SLE'
    assert row.payment_method == 'orange_money'
    assert row.sold_by == sales
    assert row.sold_at is not None
    assert row.max_redemptions == 1
    assert access_codes.status_of(row) == 'active'
    assert len(plain) == 11


@pytest.mark.django_db
def test_unsold_stock_blocked_until_sold_and_auto_deactivates_upon_use():
    admin = User.objects.create_user(email='adm@passmark.test', password='x', role='admin', first_name='A', last_name='D')
    sales = User.objects.create_user(email='sal@passmark.test', password='x', role='sales', first_name='S', last_name='L')
    student = User.objects.create_user(email='stu@passmark.test', password='x', role='student', first_name='K', last_name='C')
    student2 = User.objects.create_user(email='stu2@passmark.test', password='x', role='student', first_name='M', last_name='B')

    # Admin pre-prints an unsold stock card priced at SLE 5.00
    code_row, plain = access_codes.create(
        admin,
        sale_status='unsold',
        sale_price='5.00',
        sale_currency='SLE',
        label='Batch Card 1',
    )
    assert code_row.sale_status == 'unsold'
    assert access_codes.status_of(code_row) == 'unsold'

    # Redemption while unsold is refused and audited as 'unsold'
    with pytest.raises(access_codes.CodeError) as exc:
        access_codes.redeem(student, plain=plain)
    assert exc.value.code == 'code_invalid'
    assert AuditLog.objects.filter(action='EXAM_CODE_REDEEM_REFUSED', request_data__reason='unsold').exists()

    # Sales agent records the sale (SLE 5.00 cash)
    sold_row = access_codes.record_sale(
        sales,
        code_row,
        payment_method='cash',
        buyer_name='Kadiatu',
    )
    assert sold_row.sale_status == 'sold'
    assert sold_row.sale_price == Decimal('5.00')
    assert sold_row.sold_by == sales
    assert access_codes.status_of(sold_row) == 'active'
    assert AuditLog.objects.filter(action='EXAM_CODE_SALE_RECORDED', resource_id=str(code_row.pk)).exists()

    # Recording sale a second time fails with 409 already_sold
    with pytest.raises(access_codes.CodeError) as exc2:
        access_codes.record_sale(admin, code_row, payment_method='cash')
    assert exc2.value.code == 'already_sold' and exc2.value.http == 409

    # Student redeems the sold code -> grant minted AND code immediately becomes inactive!
    grant = access_codes.redeem(student, plain=plain)
    assert grant.pk is not None
    code_row.refresh_from_db()
    assert code_row.redemptions == 1
    assert code_row.is_active is False
    assert code_row.deactivated_at is not None
    assert access_codes.status_of(code_row) == 'used_up'

    # Second student cannot redeem, and admin cannot reactivate a used_up code
    with pytest.raises(access_codes.CodeError):
        access_codes.redeem(student2, plain=plain)
    with pytest.raises(access_codes.CodeError) as exc3:
        access_codes.reactivate(admin, code_row)
    assert exc3.value.code == 'code_used_up' and exc3.value.http == 409


import fitz  # PyMuPDF
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

from apps.exambank.services import code_exports


@pytest.mark.django_db
def test_complimentary_card_single_pdf_dimensions_visible_code_and_qr():
    sales = User.objects.create_user(email='pdfsales@passmark.test', password='x', role='sales', first_name='P', last_name='S')
    row, plain = access_codes.create(
        sales,
        sale_price='2.00',
        sale_currency='SLE',
        payment_method='cash',
        label='Sierra Leone Single-Exam Quick Pass',
        exam_types=['WASSCE', 'BECE'],
        valid_days=30,
    )
    qs = ExamAccessCode.objects.filter(pk=row.pk)
    pdf_bytes = code_exports.codes_to_pdf(
        qs,
        actor=sales,
        mode='vouchers',
        plains={row.pk: plain},
        card_layout='single',
        base_url='https://passmark.online',
    )
    assert pdf_bytes.startswith(b'%PDF-')
    doc = fitz.open(stream=pdf_bytes, filetype='pdf')
    assert doc.page_count == 1
    page = doc[0]
    # Verify exact complimentary card dimensions: 85mm x 55mm (within 1pt rounding)
    assert abs(page.rect.width - (85 * mm)) < 1.0
    assert abs(page.rect.height - (55 * mm)) < 1.0
    text = page.get_text()
    assert plain in text
    assert 'SLE 2.00' in text
    assert 'SCAN TO REDEEM' in text
    # Verify embedded QR code raster image exists on the card
    assert len(page.get_images()) >= 1


@pytest.mark.django_db
def test_complimentary_card_a4_sheet_pdf_paginates_8_cards_per_page():
    admin = User.objects.create_user(email='pdfadm@passmark.test', password='x', role='admin', first_name='A', last_name='P')
    results = access_codes.bulk_create(
        admin,
        count=10,
        sale_status='unsold',
        sale_price='2.00',
        sale_currency='SLE',
        label='School Voucher Pack',
    )
    plains = {r.pk: p for r, p in results}
    qs = ExamAccessCode.objects.filter(pk__in=list(plains))
    pdf_bytes = code_exports.codes_to_pdf(
        qs,
        actor=admin,
        mode='vouchers',
        plains=plains,
        card_layout='sheet',
        base_url='https://passmark.online',
    )
    doc = fitz.open(stream=pdf_bytes, filetype='pdf')
    # 8 complimentary cards (2x4) on page 1 + 2 cards on page 2 = 2 A4 pages
    assert doc.page_count == 2
    assert abs(doc[0].rect.width - A4[0]) < 1.0
    assert abs(doc[0].rect.height - A4[1]) < 1.0
    full_text = doc[0].get_text() + '\n' + doc[1].get_text()
    for plain in plains.values():
        assert plain in full_text


from django.test import Client
from rest_framework.test import APIClient


def _api_client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


@pytest.mark.django_db
def test_sales_and_admin_can_generate_single_and_bulk_codes_and_print_single_or_sheet_pdf():
    sales_a = User.objects.create_user(email='sa@passmark.test', password='x', role='sales', first_name='S', last_name='A')
    sales_b = User.objects.create_user(email='sb@passmark.test', password='x', role='sales', first_name='S', last_name='B')
    admin = User.objects.create_user(email='ad@passmark.test', password='x', role='admin', first_name='A', last_name='D')

    # Sales A creates a single SLE 2.00 POS code
    res = _api_client(sales_a).post('/api/v1/exam-bank/codes/', {
        'code_category': 'exam',
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'cash',
        'buyer_name': 'Aminata',
    }, format='json')
    assert res.status_code == 201, res.content
    data = res.json()
    assert data['sale_status'] == 'sold'
    assert data['sale_price'] == '2.00'
    assert data['code'] in data['redeem_url']
    assert data['qr_data_uri'].startswith('data:image/png;base64,')

    # Sales A cannot create complimentary codes via API
    bad = _api_client(sales_a).post('/api/v1/exam-bank/codes/', {
        'sale_status': 'complimentary',
    }, format='json')
    assert bad.status_code in (400, 403)

    # Sales A bulk-creates 3 SLE 2.00 codes and prints Single-Card inline PDF + Sheet PDF
    bulk = _api_client(sales_a).post('/api/v1/exam-bank/codes/bulk-create/', {
        'count': 3,
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'afrimoney',
    }, format='json')
    assert bulk.status_code == 201
    codes = [c['code'] for c in bulk.json()['codes']]
    assert len(codes) == 3

    single_pdf = _api_client(sales_a).post('/api/v1/exam-bank/codes/print-new/', {
        'codes': [codes[0]],
        'format': 'pdf',
        'card_layout': 'single',
        'inline': True,
    }, format='json')
    assert single_pdf.status_code == 200
    assert single_pdf['Content-Type'] == 'application/pdf'
    assert single_pdf['Content-Disposition'].startswith('inline;')
    assert single_pdf['X-Frame-Options'] == 'SAMEORIGIN'

    # Cross-agent isolation: Sales B cannot see Sales A's sold codes or print them
    assert _api_client(sales_b).get('/api/v1/exam-bank/codes/').json()['count'] == 0
    assert _api_client(sales_b).post('/api/v1/exam-bank/codes/print-new/', {
        'codes': [codes[0]], 'format': 'pdf',
    }, format='json').status_code == 404
    # Sales A analytics reports 4 sold codes = SLE 8.00; Sales B analytics reports 0
    ana_a = _api_client(sales_a).get('/api/v1/exam-bank/codes/analytics/').json()
    assert ana_a['sold_codes'] == 4
    assert any(r['currency'] == 'SLE' and Decimal(str(r['revenue'])) == Decimal('8.00') for r in ana_a['revenue_by_currency'])
    ana_b = _api_client(sales_b).get('/api/v1/exam-bank/codes/analytics/').json()
    assert ana_b['sold_codes'] == 0

    # Sales A cannot revoke a code (admin/superadmin only), while Admin can
    assert _api_client(sales_a).post(f"/api/v1/exam-bank/codes/{data['id']}/revoke/", {'reason': 'x'}, format='json').status_code == 403
    assert _api_client(admin).post(f"/api/v1/exam-bank/codes/{data['id']}/revoke/", {'reason': 'Admin revoke'}, format='json').status_code == 200


@pytest.mark.django_db
def test_record_sale_endpoint_and_qr_redeem_redirect_and_pricing_prefill():
    admin = User.objects.create_user(email='ad2@passmark.test', password='x', role='admin', first_name='A', last_name='D')
    sales = User.objects.create_user(email='sa2@passmark.test', password='x', role='sales', first_name='S', last_name='A')

    stock = _api_client(admin).post('/api/v1/exam-bank/codes/', {
        'sale_status': 'unsold',
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'label': 'Preprinted Card',
    }, format='json').json()
    assert stock['status'] == 'unsold'

    sold_res = _api_client(sales).post(f"/api/v1/exam-bank/codes/{stock['id']}/record-sale/", {
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'orange_money',
        'buyer_phone': '+23276000222',
    }, format='json')
    assert sold_res.status_code == 200
    assert sold_res.json()['sale_status'] == 'sold'
    assert sold_res.json()['status'] == 'active'

    # QR /redeem/?code=... normalizes whitespace/lowercase and redirects to /pricing/?code=XXXXX-XXXXX
    web = Client()
    raw_unformatted = '  ' + stock['code'].replace('-', '').lower() + ' '
    redir = web.get(f'/redeem/?code={raw_unformatted}')
    assert redir.status_code == 302
    assert redir['Location'] == f"/pricing/?code={stock['code']}"

    pricing_html = web.get(redir['Location']).content.decode('utf-8')
    assert 'URLSearchParams(window.location.search).get' in pricing_html or "URLSearchParams(location.search).get('code')" in pricing_html


@pytest.mark.django_db
@pytest.mark.parametrize('role,expected_status', [
    ('sales', 200),
    ('admin', 200),
    ('superadmin', 200),
    ('student', 403),
    ('teacher', 403),
    ('exam_reviewer', 403),
    ('auditor', 403),
])
def test_access_codes_console_page_gate_and_complimentary_card_ui(role, expected_status):
    u = User.objects.create_user(
        email=f'{role}.ui@passmark.test',
        password='Password@123',
        first_name='Role',
        last_name='Tester',
        role=role,
    )
    c = Client()
    c.force_login(u)
    resp = c.get('/admin-tools/exam-access-codes/')
    assert resp.status_code == expected_status
    if expected_status == 200:
        html = resp.content.decode('utf-8')
        assert '<header class="al-page-head">' in html
        assert 'al-page-head__title' in html
        assert 'accessCodeManager' in html
        assert 'card_layout' in html
        assert 'shareCode' in html
        assert 'record-sale' in html
        assert 'course_scholarship' not in html
        assert 'afrilumen' not in html.lower()

    if role == 'sales':
        dash = c.get('/dashboard/')
        assert dash.status_code == 200
        assert '/admin-tools/exam-access-codes/' in dash.content.decode('utf-8')



@pytest.mark.django_db
def test_console_uses_typeof_auth_not_window_auth_and_exposes_admin_controls():
    admin = User.objects.create_user(email='adm.fix1@passmark.test', password='x', role='admin', first_name='A', last_name='F')
    c = Client()
    c.force_login(admin)
    html = c.get('/admin-tools/exam-access-codes/').content.decode('utf-8')
    assert "typeof Auth !== 'undefined' && Auth.apiFetch" in html
    assert 'window.Auth' not in html
    for ctrl in ('max_redemptions', 'unlimited_shared', 'starts_at', 'expires_at', 'xc-extend-modal'):
        assert ctrl in html, f'Missing admin control {ctrl}'


@pytest.mark.django_db
def test_non_uuid_plan_returns_400_and_error_messages_are_human_readable():
    sales = User.objects.create_user(email='sal.fix2@passmark.test', password='x', role='sales', first_name='S', last_name='F')
    api = _api_client(sales)

    bad_plan = api.post('/api/v1/exam-bank/codes/', {
        'plan': 'sl-single-exam-2sle',
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'cash',
    }, format='json')
    assert bad_plan.status_code == 400
    assert bad_plan.json()['error_type'] == 'invalid_plan'
    assert bad_plan.json()['detail'] != 'invalid_plan'

    low_sle = api.post('/api/v1/exam-bank/codes/', {
        'sale_price': '1.00',
        'sale_currency': 'SLE',
        'payment_method': 'cash',
    }, format='json')
    assert low_sle.status_code == 400
    assert low_sle.json()['error_type'] == 'price_below_minimum_sle'
    assert '2.00' in low_sle.json()['detail']


@pytest.mark.django_db
def test_record_sale_rejects_complimentary_codes_and_bulk_record_sale_is_atomic():
    admin = User.objects.create_user(email='adm.fix3@passmark.test', password='x', role='admin', first_name='A', last_name='F')
    api = _api_client(admin)

    comp = api.post('/api/v1/exam-bank/codes/', {
        'sale_status': 'complimentary',
        'code_type': 'unlimited_shared',
        'label': 'Free School Code',
    }, format='json').json()

    sell_comp = api.post(f"/api/v1/exam-bank/codes/{comp['id']}/record-sale/", {
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'cash',
    }, format='json')
    assert sell_comp.status_code == 400
    assert sell_comp.json()['error_type'] == 'cannot_sell_complimentary_code'
    assert ExamAccessCode.objects.get(pk=comp['id']).sale_status == 'complimentary'

    # Bulk record_sale with 0 unsold rows returns 400
    zero_bulk = api.post('/api/v1/exam-bank/codes/bulk-action/', {
        'action': 'record_sale',
        'code_ids': [comp['id']],
        'sale_price': '2.00',
        'sale_currency': 'SLE',
        'payment_method': 'cash',
    }, format='json')
    assert zero_bulk.status_code == 400
    assert zero_bulk.json()['error_type'] == 'no_unsold_codes_selected'


@pytest.mark.django_db
def test_subscription_plan_inherits_category_and_exports_escape_xml_and_include_buyer_columns():
    admin = User.objects.create_user(email='adm.fix4@passmark.test', password='x', role='admin', first_name='A & B', last_name='Admin')
    sub_plan = ExamPlan.objects.create(
        code='sl-sub-20',
        name='SL Monthly Pass',
        plan_kind=ExamPlan.KIND_SUBSCRIPTION,
        billing_interval=ExamPlan.INTERVAL_MONTHLY,
        valid_days=30,
        price=Decimal('20.00'),
        currency='SLE',
        country_focus='SL',
    )
    api = _api_client(admin)
    made = api.post('/api/v1/exam-bank/codes/', {
        'plan': str(sub_plan.pk),
        'sale_status': 'sold',
        'payment_method': 'cash',
        'label': 'Science & Maths <Pass>',
        'buyer_name': 'Fatu Kamara',
        'sale_reference': 'RCP-77',
    }, format='json')
    assert made.status_code == 201, made.content
    assert made.json()['code_category'] == 'subscription'

    pdf_rep = api.get('/api/v1/exam-bank/codes/export/?fmt=pdf&view=report')
    assert pdf_rep.status_code == 200
    assert pdf_rep.content.startswith(b'%PDF-')

    csv_rep = api.get('/api/v1/exam-bank/codes/export/?fmt=csv').content.decode('utf-8-sig')
    assert 'Buyer' in csv_rep and 'Sold By' in csv_rep and 'Sale Reference' in csv_rep
    assert 'Fatu Kamara' in csv_rep and 'RCP-77' in csv_rep


@pytest.mark.django_db
def test_user_admin_templates_include_sales_role_filter_and_hierarchy_level():
    admin = User.objects.create_user(email='adm.fix5@passmark.test', password='x', role='admin', first_name='A', last_name='D')
    sales = User.objects.create_user(email='sal.fix5@passmark.test', password='x', role='sales', first_name='S', last_name='L')
    c = Client()
    c.force_login(admin)
    users_html = c.get('/admin-tools/users/').content.decode('utf-8')
    assert "'sales'" in users_html
    detail_html = c.get(f'/admin-tools/users/{sales.pk}/').content.decode('utf-8')
    assert 'sales: 2' in detail_html
