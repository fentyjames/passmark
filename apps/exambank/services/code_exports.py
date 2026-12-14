"""Export and PDF reporting service for Access Codes & Course Scholarships.

Generates:
- CSV (UTF-8 with BOM)
- Excel (.xlsx via utils.xlsx_export)
- ReportLab PDF reports and printable voucher cards with PassMark Online branding

Full codes are never stored (only a hash and the last three characters), so
every export shows ``•••••-••XYZ`` unless the caller passes ``plains`` -- a
``{code_pk: 'XXXXX-XXXXX'}`` map of codes it was just shown at creation and
sent back (``access_codes.rows_for_plain_codes``). Vouchers need ``plains``.
"""
import csv
import io
from datetime import datetime
from decimal import Decimal

from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.pdf_branding import logo_header
from apps.exambank.models import ExamAccessCode
from apps.exambank.services.access_codes import status_of
from utils.csv_export import _escape_formula
from utils.xlsx_export import build_xlsx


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


def _code_row(c, plains=None):
    st = status_of(c)
    exams = ', '.join(c.exam_types) if c.exam_types else 'All'
    subs = ', '.join(c.subjects) if c.subjects else 'All'
    max_r = 'Unlimited' if c.max_redemptions is None else str(c.max_redemptions)
    cat_label = 'Subscription Pass' if c.code_category == ExamAccessCode.CATEGORY_SUBSCRIPTION else 'Exam Attempt Pack'
    plan_label = c.plan.name if getattr(c, 'plan_id', None) else 'Custom'
    plain = _plain(c, plains)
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
    ]


HEADERS = [
    'Code', 'Category', 'Type', 'Label', 'Status', 'Redemptions',
    'Max Redemptions', 'Exams Covered', 'Subjects Covered',
    'Linked Plan', 'Activation Date', 'Expiration Date', 'Created At'
]


def codes_to_csv(queryset, plains=None) -> str:
    """Generate CSV string with UTF-8 BOM."""
    buf = io.StringIO()
    buf.write('\ufeff')  # BOM for Excel UTF-8 compatibility
    writer = csv.writer(buf)
    writer.writerow(HEADERS)
    for c in queryset.order_by('-created_at'):
        writer.writerow(_code_row(c, plains))
    return buf.getvalue()


def codes_to_xlsx(queryset, plains=None) -> bytes:
    """Generate Office Open XML spreadsheet bytes."""
    rows = [_code_row(c, plains) for c in queryset.order_by('-created_at')]
    return build_xlsx([('Access Codes', HEADERS, rows)])


def _styles():
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    base = getSampleStyleSheet()
    return {
        'title': ParagraphStyle('DocTitle', parent=base['Heading1'], fontSize=16, leading=20,
                                textColor=colors.HexColor('#0f172a'), fontName='Helvetica-Bold'),
        'subtitle': ParagraphStyle('DocSub', parent=base['Normal'], fontSize=9, leading=12,
                                   textColor=colors.HexColor('#475569'), fontName='Helvetica'),
        'h2': ParagraphStyle('H2', parent=base['Heading2'], fontSize=11, leading=14,
                             textColor=colors.HexColor('#1e293b'), fontName='Helvetica-Bold'),
        'cell': ParagraphStyle('Cell', parent=base['Normal'], fontSize=8, leading=10,
                               textColor=colors.HexColor('#334155'), fontName='Helvetica'),
        'cell_bold': ParagraphStyle('CellB', parent=base['Normal'], fontSize=8, leading=10,
                                    textColor=colors.HexColor('#0f172a'), fontName='Helvetica-Bold'),
        'cell_code': ParagraphStyle('CellC', parent=base['Normal'], fontSize=9, leading=11,
                                    textColor=colors.HexColor('#0369a1'), fontName='Helvetica-Bold'),
        'badge': ParagraphStyle('Badge', parent=base['Normal'], fontSize=7, leading=9,
                                textColor=colors.HexColor('#059669'), fontName='Helvetica-Bold'),
        'card_title': ParagraphStyle('CardT', parent=base['Normal'], fontSize=10, leading=12,
                                     textColor=colors.HexColor('#0f172a'), fontName='Helvetica-Bold', alignment=1),
        'card_code': ParagraphStyle('CardC', parent=base['Normal'], fontSize=14, leading=18,
                                    textColor=colors.HexColor('#1e40af'), fontName='Helvetica-Bold', alignment=1),
        'card_desc': ParagraphStyle('CardD', parent=base['Normal'], fontSize=7.5, leading=9.5,
                                    textColor=colors.HexColor('#475569'), alignment=1),
    }


def codes_to_pdf(queryset, actor=None, mode='report', plains=None) -> bytes:
    """Generate professionally formatted ReportLab PDF bytes.

    mode:
    - 'report': Detailed tabular summary report with KPI stats and PassMark logo
    - 'vouchers': Printable cut-out cards (6 per A4 sheet) for distribution
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    )

    buf = io.BytesIO()
    st = _styles()

    if mode == 'vouchers':
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=10 * mm, rightMargin=10 * mm,
                                topMargin=10 * mm, bottomMargin=10 * mm,
                                title='PassMark Online Access Vouchers')
        elements = []

        # Logos: PassMark | title | institution
        elements.append(logo_header(_export_org(queryset, actor), [
            Paragraph('<b>PASSMARK ONLINE</b>', st['title']),
            Paragraph(_('Official Access & Scholarship Vouchers'), st['subtitle']),
        ], width=190 * mm, height=14 * mm, logo_w=32 * mm))
        elements.append(Spacer(1, 6 * mm))

        # Build voucher cards grid (2 columns x 3 rows = 6 per page)
        cards = []
        card_w, card_h = 92 * mm, 70 * mm

        for c in queryset.order_by('-created_at'):
            plain = _plain(c, plains)
            cat_name = 'EXAM ACCESS VOUCHER' if c.code_category == ExamAccessCode.CATEGORY_EXAM else 'COURSE SCHOLARSHIP VOUCHER'
            type_desc = c.get_code_type_display()
            label_text = c.label or ('All Exams' if c.code_category == 'exam' else 'Free Course')
            exp_text = f"Valid until: {_format_dt(c.expires_at)}" if c.expires_at else "No expiration"

            card_content = [
                Paragraph(f"<b>PASSMARK ONLINE</b>", st['card_desc']),
                Spacer(1, 2 * mm),
                Paragraph(f"<b>{cat_name}</b>", st['card_title']),
                Spacer(1, 2 * mm),
                Paragraph(f"<code>{plain}</code>", st['card_code']),
                Spacer(1, 2 * mm),
                Paragraph(f"<b>{label_text}</b> ({type_desc})", st['card_desc']),
                Paragraph(exp_text, st['card_desc']),
                Paragraph(_("Redeem at: http://localhost:8001/exams/free/ or /courses/"), st['card_desc']),
            ]

            inner_table = Table([[Paragraph(c_item.text, c_item.style)] if isinstance(c_item, Paragraph) else [c_item]
                                 for c_item in card_content], colWidths=[card_w - 4 * mm])
            inner_table.setStyle(TableStyle([
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#94a3b8')),
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f8fafc')),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ]))
            cards.append(inner_table)

        # Chunk into pairs for 2-column layout
        grid_rows = []
        for i in range(0, len(cards), 2):
            row_items = [cards[i]]
            if i + 1 < len(cards):
                row_items.append(cards[i + 1])
            else:
                row_items.append(Paragraph('', st['cell']))
            grid_rows.append(row_items)

        if grid_rows:
            grid_table = Table(grid_rows, colWidths=[95 * mm, 95 * mm])
            grid_table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6 * mm),
            ]))
            elements.append(grid_table)

        doc.build(elements)
        return buf.getvalue()

    # mode == 'report'
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm,
                            title='PassMark Online Access Code Management Report')
    elements = []

    # Logos: PassMark | title | institution
    elements.append(logo_header(_export_org(queryset, actor), [
        Paragraph('<b>PASSMARK ONLINE</b>', st['title']),
        Paragraph(_('Free Examination Access & Course Scholarship Report'), st['subtitle']),
    ], width=186 * mm, height=14 * mm, logo_w=34 * mm))
    elements.append(Spacer(1, 4 * mm))

    # Meta banner
    who = actor.get_full_name() or getattr(actor, 'username', 'Superadmin') if actor else 'Superadmin'
    when = timezone.localtime().strftime('%d %B %Y at %H:%M')
    count = queryset.count()
    meta_p = Paragraph(f"Generated by: <b>{who}</b> &nbsp;|&nbsp; Timestamp: <b>{when}</b> &nbsp;|&nbsp; Total Records: <b>{count}</b>", st['subtitle'])
    elements.append(meta_p)
    elements.append(Spacer(1, 5 * mm))

    # Summary table
    table_data = [[
        Paragraph('<b>Code</b>', st['cell_bold']),
        Paragraph('<b>Category</b>', st['cell_bold']),
        Paragraph('<b>Type</b>', st['cell_bold']),
        Paragraph('<b>Label</b>', st['cell_bold']),
        Paragraph('<b>Used</b>', st['cell_bold']),
        Paragraph('<b>Expires</b>', st['cell_bold']),
        Paragraph('<b>Status</b>', st['cell_bold']),
    ]]

    for c in queryset.order_by('-created_at')[:300]:
        st_label = status_of(c).upper()
        plain = _plain(c, plains)
        cat_short = 'Exam' if c.code_category == ExamAccessCode.CATEGORY_EXAM else 'Scholarship'
        used_text = f"{c.redemptions}/{c.max_redemptions or '∞'}"
        exp_text = timezone.localtime(c.expires_at).strftime('%d/%m/%Y') if c.expires_at else 'Never'

        table_data.append([
            Paragraph(plain, st['cell_code']),
            Paragraph(cat_short, st['cell']),
            Paragraph(c.get_code_type_display(), st['cell']),
            Paragraph(c.label or '—', st['cell']),
            Paragraph(used_text, st['cell']),
            Paragraph(exp_text, st['cell']),
            Paragraph(st_label, st['badge'] if st_label == 'ACTIVE' else st['cell_bold']),
        ])

    table = Table(table_data, colWidths=[36 * mm, 24 * mm, 32 * mm, 38 * mm, 20 * mm, 20 * mm, 16 * mm])
    table.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cbd5e1')),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f1f5f9')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
    ]))
    elements.append(table)

    doc.build(elements)
    return buf.getvalue()
