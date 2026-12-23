"""Export and PDF reporting service for PassMark Online Access & Voucher Cards.

Generates:
- CSV (UTF-8 with BOM)
- Excel (.xlsx via utils.xlsx_export)
- ReportLab PDF tabular executive reports and ISO complimentary-card (`85 mm × 55 mm`)
  printable voucher cards (both `single` 85×55 mm card PDFs and `sheet` 2×4 A4 grids)
  with visible redeem code + scannable QR redemption URL.

Full codes are never stored (only a hash and the last three characters), so
every export shows ``•••••-••XYZ`` unless the caller passes ``plains`` -- a
``{code_pk: 'XXXXX-XXXXX'}`` map of codes it was just shown at creation and
sent back (``access_codes.rows_for_plain_codes``). Vouchers need ``plains``.
"""
import base64
import csv
import html
import io
from urllib.parse import quote, urlparse

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth

from apps.core import pdf_theme as theme
from apps.core.pdf_branding import (
    draw_logo,
    institution_logo_path,
    passmark_logo_path,
)
from apps.exambank.models import ExamAccessCode
from apps.exambank.services.access_codes import status_of
from utils.csv_export import _escape_formula
from utils.xlsx_export import build_xlsx

# Standard ISO complimentary / business card dimensions (85 mm × 55 mm)
CARD_W = 85 * mm
CARD_H = 55 * mm


def public_base_url(base_url: str = '') -> str:
    raw = (base_url or getattr(settings, 'PASSMARK_PUBLIC_BASE_URL', '') or 'https://passmark.online').strip()
    return raw.rstrip('/') or 'https://passmark.online'


def build_redeem_url(plain_code: str, base_url: str = '') -> str:
    base = public_base_url(base_url)
    clean = str(plain_code or '').strip()
    return f'{base}/pricing/?code={quote(clean)}'


def qr_png_bytes(data: str) -> bytes:
    import qrcode

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=1,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color='black', back_color='white')
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


def qr_data_uri(data: str) -> str:
    return 'data:image/png;base64,' + base64.b64encode(qr_png_bytes(data)).decode('ascii')


def _export_org(queryset, actor):
    """Institution whose logo goes on the export: the actor's, else the one
    organisation every exported code belongs to (None for mixed/national)."""
    org = getattr(actor, 'organization', None) if actor is not None else None
    if org is not None:
        return org
    try:
        org_ids = set(queryset.order_by().values_list('organization_id', flat=True).distinct()[:2])
    except Exception:
        return None
    if len(org_ids) == 1 and None not in org_ids:
        from apps.accounts.models import Organization
        return Organization.objects.filter(pk=org_ids.pop()).first()
    return None


def masked(c):
    return f"•••••-••{c.code_hint}"


def _plain(c, plains):
    return (plains or {}).get(c.pk) or masked(c)


def _format_dt(dt):
    if not dt:
        return '—'
    return timezone.localtime(dt).strftime('%Y-%m-%d %H:%M')


def _price_badge_text(c) -> str:
    if getattr(c, 'sale_price', None) is not None and getattr(c, 'sale_status', '') in (
        ExamAccessCode.SALE_SOLD,
        ExamAccessCode.SALE_UNSOLD,
    ):
        curr = (getattr(c, 'sale_currency', '') or 'SLE').upper()
        return f'{curr} {c.sale_price:,.2f}'
    return 'SCHOLARSHIP'


def _code_row(c, plains=None):
    st = status_of(c)
    exams = ', '.join(c.exam_types) if c.exam_types else 'All'
    subs = ', '.join(c.subjects) if c.subjects else 'All'
    max_r = 'Unlimited' if c.max_redemptions is None else str(c.max_redemptions)
    cat_label = 'Subscription Pass' if c.code_category == ExamAccessCode.CATEGORY_SUBSCRIPTION else 'Exam Attempt Pack'
    plan_label = c.plan.name if getattr(c, 'plan_id', None) and getattr(c, 'plan', None) else 'Custom'
    plain = _plain(c, plains)
    sale_st = getattr(c, 'sale_status', ExamAccessCode.SALE_COMPLIMENTARY) or ExamAccessCode.SALE_COMPLIMENTARY
    price_str = f'{c.sale_price:.2f}' if getattr(c, 'sale_price', None) is not None else '0.00'
    curr_str = getattr(c, 'sale_currency', 'SLE') or 'SLE'
    pm_str = c.get_payment_method_display() if getattr(c, 'payment_method', '') else '—'
    buyer_parts = [p for p in (getattr(c, 'buyer_name', ''), getattr(c, 'buyer_phone', '')) if p]
    buyer_str = _escape_formula(' / '.join(buyer_parts)) if buyer_parts else '—'
    seller = getattr(c, 'sold_by', None)
    seller_str = _escape_formula(seller.get_full_name() or getattr(seller, 'display_identifier', seller.email)) if seller else '—'
    ref_str = _escape_formula(getattr(c, 'sale_reference', '')) or '—'
    return [
        plain,
        cat_label,
        c.get_code_type_display(),
        _escape_formula(c.label) or '—',
        st.upper(),
        c.redemptions,
        max_r,
        exams,
        subs,
        plan_label,
        _format_dt(c.starts_at),
        _format_dt(c.expires_at),
        _format_dt(c.created_at),
        sale_st.upper(),
        price_str,
        curr_str,
        pm_str,
        buyer_str,
        ref_str,
        seller_str,
        _format_dt(getattr(c, 'sold_at', None)),
        _escape_formula(c.vendor.name) if getattr(c, 'vendor_id', None) and getattr(c, 'vendor', None) else '—',
        'PRINTED' if getattr(c, 'print_count', 0) else 'NOT PRINTED',
        getattr(c, 'print_count', 0),
        _format_dt(getattr(c, 'last_printed_at', None)),
        f'{c.commission_percent:.2f}' if getattr(c, 'commission_percent', None) is not None else '—',
        f'{c.commission_amount:.2f}' if getattr(c, 'commission_amount', None) is not None else '—',
    ]


HEADERS = [
    'Code', 'Category', 'Type', 'Label', 'Status', 'Redemptions',
    'Max Redemptions', 'Exams Covered', 'Subjects Covered',
    'Linked Plan', 'Activation Date', 'Expiration Date', 'Created At',
    'Sale Status', 'Sale Price', 'Currency', 'Payment Method',
    'Buyer', 'Sale Reference', 'Sold By', 'Sold At',
    'Vendor', 'Print Status', 'Times Printed', 'Last Printed',
    'Commission %', 'Commission Amount',
]


def codes_to_csv(queryset, plains=None) -> str:
    """Generate CSV string with UTF-8 BOM."""
    buf = io.StringIO()
    buf.write('\ufeff')  # BOM for Excel UTF-8 compatibility
    writer = csv.writer(buf)
    writer.writerow(HEADERS)
    for c in queryset.select_related('plan', 'sold_by', 'vendor').order_by('-created_at'):
        writer.writerow(_code_row(c, plains))
    return buf.getvalue()


def codes_to_xlsx(queryset, plains=None) -> bytes:
    """Generate Office Open XML spreadsheet bytes."""
    rows = [_code_row(c, plains) for c in queryset.select_related('plan', 'sold_by', 'vendor').order_by('-created_at')]
    return build_xlsx([('Access Codes', HEADERS, rows)])


def _draw_cut_marks(c, x: float, y: float, w: float, h: float):
    from reportlab.lib import colors

    c.saveState()
    c.setStrokeColor(colors.HexColor('#94a3b8'))
    c.setLineWidth(0.4)
    c.setDash(2, 2)
    tick = 2.5 * mm
    for cx, cy, dx, dy in (
        (x, y, -1, -1),
        (x + w, y, 1, -1),
        (x, y + h, -1, 1),
        (x + w, y + h, 1, 1),
    ):
        c.line(cx + dx * 0.6 * mm, cy, cx + dx * tick, cy)
        c.line(cx, cy + dy * 0.6 * mm, cx, cy + dy * tick)
    c.restoreState()


def _draw_complimentary_card(
    c,
    x: float,
    y: float,
    code_obj: ExamAccessCode,
    plain: str,
    *,
    org=None,
    base_url: str = '',
    show_cut_marks: bool = False,
):
    """Draw one 85mm × 55mm complimentary-card voucher at bottom-left (x, y)."""
    from reportlab.lib import colors
    from reportlab.lib.utils import ImageReader

    if show_cut_marks:
        _draw_cut_marks(c, x, y, CARD_W, CARD_H)

    c.saveState()

    # Card base
    c.setFillColor(colors.white)
    c.setStrokeColor(colors.HexColor('#cbd5e1'))
    c.setLineWidth(0.75)
    c.roundRect(x, y, CARD_W, CARD_H, 2.5 * mm, stroke=1, fill=1)

    # Top dark header strip (11 mm)
    header_h = 11 * mm
    header_y = y + CARD_H - header_h
    c.setFillColor(colors.HexColor('#0f172a'))
    c.roundRect(x, header_y, CARD_W, header_h, 2.5 * mm, stroke=0, fill=1)
    c.rect(x, header_y, CARD_W, 3 * mm, stroke=0, fill=1)

    # PassMark logo & brand text
    logo_w = draw_logo(c, passmark_logo_path(), x + 3 * mm, header_y + 2 * mm, 7 * mm, 7 * mm, 'left')
    brand_x = x + (11 * mm if logo_w else 3.5 * mm)
    c.setFillColor(colors.white)
    c.setFont(theme.FONT_BOLD, 8.2)
    c.drawString(brand_x, header_y + 6.1 * mm, 'PASSMARK ONLINE')
    cat_sub = (
        'SUBSCRIPTION PASS'
        if code_obj.code_category == ExamAccessCode.CATEGORY_SUBSCRIPTION
        else 'EXAM ACCESS CARD'
    )
    c.setFillColor(colors.HexColor('#94a3b8'))
    c.setFont(theme.FONT_BOLD, 5.3)
    c.drawString(brand_x, header_y + 2.4 * mm, cat_sub)

    # Optional institution logo + Price/Tier pill on header right
    badge_text = _price_badge_text(code_obj)
    is_paid = badge_text != 'SCHOLARSHIP'
    pill_bg = colors.HexColor('#059669') if is_paid else colors.HexColor('#2563eb')
    pill_w = max(17 * mm, stringWidth(badge_text, theme.FONT_BOLD, 6.5) + 5 * mm)
    pill_h = 5.6 * mm
    org_logo_path = institution_logo_path(org)
    right_cursor = x + CARD_W - 3 * mm
    if org_logo_path:
        draw_logo(c, org_logo_path, right_cursor - 6.5 * mm, header_y + 2.2 * mm, 6.5 * mm, 6.5 * mm, 'right')
        right_cursor -= 7.8 * mm
    pill_x = right_cursor - pill_w
    pill_y = header_y + (header_h - pill_h) / 2
    c.setFillColor(pill_bg)
    c.roundRect(pill_x, pill_y, pill_w, pill_h, 1.8 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont(theme.FONT_BOLD, 6.5)
    c.drawCentredString(pill_x + pill_w / 2, pill_y + 1.65 * mm, badge_text)

    # Bottom footer strip (5 mm)
    footer_h = 5 * mm
    c.setFillColor(colors.HexColor('#f1f5f9'))
    c.rect(x + 0.5 * mm, y + 0.5 * mm, CARD_W - 1 * mm, footer_h, stroke=0, fill=1)
    parsed = urlparse(public_base_url(base_url))
    host_display = parsed.netloc or 'passmark.online'
    c.setFillColor(colors.HexColor('#475569'))
    c.setFont(theme.FONT, 5.8)
    c.drawString(x + 3.5 * mm, y + 1.9 * mm, f'Redeem at {host_display}/pricing')
    c.setFillColor(colors.HexColor('#64748b'))
    c.setFont(theme.FONT_BOLD, 5.8)
    c.drawRightString(x + CARD_W - 3.5 * mm, y + 1.9 * mm, f'Ref #{code_obj.code_hint}')

    # Left column: Plan/Label title, Redeem Code Box, Entitlement & Validity
    left_x = x + 3.5 * mm
    left_w = 52 * mm
    plan_title = (
        code_obj.label
        or (code_obj.plan.name if getattr(code_obj, 'plan_id', None) and getattr(code_obj, 'plan', None) else '')
        or ('Unlimited Exam Subscription' if code_obj.code_category == ExamAccessCode.CATEGORY_SUBSCRIPTION else 'National Exam Access Pass')
    )
    c.setFillColor(colors.HexColor('#0f172a'))
    theme.draw_fit(c, left_x, header_y - 5.2 * mm, plan_title, theme.FONT_BOLD, 7.6, CARD_W - 7 * mm, min_size=6.2)

    # Visible Redeem Code Highlight Box
    box_y = header_y - 21.5 * mm
    box_h = 14 * mm
    c.setFillColor(colors.HexColor('#f8fafc'))
    c.setStrokeColor(colors.HexColor('#1e40af'))
    c.setLineWidth(0.8)
    c.setDash(3, 1.8)
    c.roundRect(left_x, box_y, left_w, box_h, 1.8 * mm, stroke=1, fill=1)
    c.setDash()

    c.setFillColor(colors.HexColor('#475569'))
    c.setFont(theme.FONT_BOLD, 5.2)
    c.drawCentredString(left_x + left_w / 2, box_y + box_h - 3.5 * mm, 'REDEEM CODE')

    c.setFillColor(colors.HexColor('#1e3a8a'))
    c.setFont('Courier-Bold', 13.2)
    c.drawCentredString(left_x + left_w / 2, box_y + 3.1 * mm, str(plain))

    # Entitlement & validity metadata lines
    exams_txt = ', '.join(code_obj.exam_types[:4]) if code_obj.exam_types else 'All Exams'
    att_txt = (
        'Unlimited Sittings'
        if code_obj.attempts_per_redemption is None
        else f'{code_obj.attempts_per_redemption} Timed Exam{"s" if code_obj.attempts_per_redemption != 1 else ""}'
    )
    if code_obj.expires_at:
        val_txt = f"Expires: {timezone.localtime(code_obj.expires_at).strftime('%Y-%m-%d')}"
    elif code_obj.valid_days:
        val_txt = f'Valid: {code_obj.valid_days} days from redemption'
    else:
        val_txt = 'Valid: Single redemption'

    c.setFillColor(colors.HexColor('#334155'))
    theme.draw_fit(c, left_x, box_y - 4.2 * mm, f'{exams_txt} · {att_txt}', theme.FONT_BOLD, 6.2, left_w, min_size=5)
    c.setFillColor(colors.HexColor('#64748b'))
    theme.draw_fit(c, left_x, box_y - 8.0 * mm, val_txt, theme.FONT, 6, left_w, min_size=5)

    # Right column: Scannable QR Code + "SCAN TO REDEEM"
    qr_size = 23 * mm
    qr_x = x + CARD_W - qr_size - 3.5 * mm
    qr_y = y + footer_h + 7.5 * mm
    redeem_url = build_redeem_url(plain, base_url=base_url)
    qr_reader = ImageReader(io.BytesIO(qr_png_bytes(redeem_url)))
    c.drawImage(qr_reader, qr_x, qr_y, width=qr_size, height=qr_size, preserveAspectRatio=True, mask='auto')

    c.setFillColor(colors.HexColor('#0f172a'))
    c.setFont(theme.FONT_BOLD, 5.5)
    c.drawCentredString(qr_x + qr_size / 2, qr_y - 3.3 * mm, 'SCAN TO REDEEM')

    # Re-stroke clean outer border over header/footer seams
    c.setStrokeColor(colors.HexColor('#94a3b8'))
    c.setLineWidth(0.75)
    c.roundRect(x, y, CARD_W, CARD_H, 2.5 * mm, stroke=1, fill=0)
    c.restoreState()


REPORT_MAX_ROWS = 300


def codes_to_pdf(queryset, actor=None, mode='report', plains=None, card_layout='sheet', base_url='') -> bytes:
    """Generate professionally formatted ReportLab PDF bytes.

    mode:
    - 'report': Detailed tabular summary report with KPI stats and PassMark logo
    - 'vouchers': Complimentary-card (`85 mm × 55 mm`) vouchers with visible code & QR:
        * card_layout='single': Exact 85×55 mm card pages (1 card per page)
        * card_layout='sheet':  A4 sheet laying out 2×4 = 8 cards per page with cut guides
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    org = _export_org(queryset, actor)

    if mode == 'vouchers':
        rows = list(queryset.select_related('plan', 'organization').order_by('-created_at'))
        layout = 'single' if str(card_layout or '').lower() == 'single' else 'sheet'

        if layout == 'single':
            c = canvas.Canvas(buf, pagesize=(CARD_W, CARD_H))
            c.setTitle('PassMark Online Complimentary Voucher Card')
            for code_obj in rows:
                plain = _plain(code_obj, plains)
                card_org = getattr(code_obj, 'organization', None) or org
                _draw_complimentary_card(
                    c, 0, 0, code_obj, plain,
                    org=card_org, base_url=base_url, show_cut_marks=False,
                )
                c.showPage()
            if not rows:
                c.showPage()
            c.save()
            return buf.getvalue()

        # layout == 'sheet' (A4: 2 columns × 4 rows = 8 complimentary cards per page)
        c = canvas.Canvas(buf, pagesize=A4)
        all_comp = all((getattr(r, 'sale_status', '') or 'complimentary') == 'complimentary' for r in rows)
        kind = 'COMPLIMENTARY VOUCHER CARDS' if all_comp else 'VOUCHER CARDS'
        c.setTitle('PassMark Online Printable ' + kind.title())
        page_w, page_h = A4
        margin_x = (page_w - 2 * CARD_W - 10 * mm) / 2  # 15 mm left/right, 10 mm col gap
        col_gap = 10 * mm
        row_gap = 6 * mm
        top_y = page_h - 24 * mm  # leaves 24 mm top banner space
        who = (actor.get_full_name() or getattr(actor, 'display_identifier', 'Staff')) if actor else 'PassMark Staff'
        when = timezone.localtime().strftime('%Y-%m-%d %H:%M')
        total_cards = len(rows)
        per_page = 8

        for idx, code_obj in enumerate(rows):
            slot = idx % per_page
            if slot == 0:
                if idx > 0:
                    c.showPage()
                page_no = (idx // per_page) + 1
                total_pages = max(1, (total_cards + per_page - 1) // per_page)
                draw_logo(c, passmark_logo_path(), margin_x, page_h - 17 * mm, 9 * mm, 9 * mm, 'left')
                c.setFillColor(colors.HexColor('#0f172a'))
                c.setFont(theme.FONT_BOLD, 11)
                c.drawString(margin_x + 11 * mm, page_h - 12 * mm, f'PASSMARK ONLINE — {kind} (85 × 55 mm)')
                c.setFillColor(colors.HexColor('#475569'))
                c.setFont(theme.FONT, 7.5)
                c.drawString(
                    margin_x + 11 * mm,
                    page_h - 16.5 * mm,
                    f'Generated by: {who}  |  {when}  |  Cards: {total_cards}  |  Page {page_no} of {total_pages}',
                )

            col = slot % 2
            row_idx = slot // 2
            cx = margin_x + col * (CARD_W + col_gap)
            cy = top_y - (row_idx + 1) * CARD_H - row_idx * row_gap
            plain = _plain(code_obj, plains)
            card_org = getattr(code_obj, 'organization', None) or org
            _draw_complimentary_card(
                c, cx, cy, code_obj, plain,
                org=card_org, base_url=base_url, show_cut_marks=True,
            )

        c.showPage()
        c.save()
        return buf.getvalue()

    # mode == 'report'
    title = _('Examination Access Code & Voucher Sales Report')
    who = (actor.get_full_name() or getattr(actor, 'display_identifier', 'Staff')) if actor else 'Staff'
    count = queryset.count()
    shown = f'{count:,} record(s)' if count <= REPORT_MAX_ROWS else f'First {REPORT_MAX_ROWS:,} of {count:,} records'
    elements = theme.report_header(org, title, [
        f"Generated {timezone.localtime().strftime('%d %b %Y %H:%M')} by {who}  ·  {shown}"])

    code_style = ParagraphStyle('CellC', parent=theme.BOLD, textColor=theme.BRAND)
    rows = [[theme.para(h, theme.HEAD) for h in ('Code', 'Category', 'Sale / Price', 'Label', 'Used', 'Expires',
                                                 'Status')]]
    for c in queryset.select_related('plan').order_by('-created_at')[:REPORT_MAX_ROWS]:
        status = status_of(c).upper()
        sale_st = getattr(c, 'sale_status', ExamAccessCode.SALE_COMPLIMENTARY)
        priced = sale_st in (ExamAccessCode.SALE_SOLD, ExamAccessCode.SALE_UNSOLD) and c.sale_price is not None
        rows.append([
            theme.para(_plain(c, plains), code_style),
            theme.para('Subscription' if c.code_category == ExamAccessCode.CATEGORY_SUBSCRIPTION else 'Exam Pack'),
            theme.para(f'{sale_st.upper()}\n{c.sale_currency} {c.sale_price:,.2f}' if priced else 'FREE'),
            theme.para(c.label or '—'),
            theme.para(f"{c.redemptions}/{c.max_redemptions or '∞'}"),
            theme.para(timezone.localtime(c.expires_at).strftime('%d %b %Y') if c.expires_at else 'Never'),
            theme.para(status, theme.GOOD if status == 'ACTIVE' else theme.POOR if status in ('REVOKED', 'EXPIRED')
                       else theme.BOLD),
        ])
    elements.append(theme.data_table(rows, [w * mm for w in (30, 23, 30, 41, 15, 21, 20)]))
    return theme.build_report(elements, title='PassMark Online — Access Code & Sales Report')
