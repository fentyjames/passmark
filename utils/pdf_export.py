"""Shared PDF report generator (reportlab Platypus) for platform exports.

Supports single-table reports (`pdf_response`) and multi-section reports with
key-value summary blocks (`multi_section_pdf_response`). Automatically switches
to landscape A4 for wide tables (> 6 columns), wraps cell text safely, styles
`TOTAL (...)` rows, and sets `X-Frame-Options: SAMEORIGIN` plus inline vs
`?download=1` attachment headers per docs/pdf_preview.md.
"""
from decimal import Decimal
import html
import io

from django.http import HttpResponse
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PRIMARY = colors.HexColor('#1d4ed8')
NAVY = colors.HexColor('#0f172a')
BORDER = colors.HexColor('#cbd5e1')
HEADER_BG = colors.HexColor('#eef2f7')
ZEBRA_BG = colors.HexColor('#f8fafc')
TOTAL_BG = colors.HexColor('#e2e8f0')
MUTED = colors.HexColor('#64748b')

_BASE = ParagraphStyle('al_base', fontName='Helvetica', fontSize=8.5, leading=11, textColor=NAVY)
_BASE_COMPACT = ParagraphStyle('al_compact', parent=_BASE, fontSize=7, leading=9.2)
_BASE_TINY = ParagraphStyle('al_tiny', parent=_BASE, fontSize=6.2, leading=8)
_BOLD = ParagraphStyle('al_bold', parent=_BASE, fontName='Helvetica-Bold')
_BOLD_COMPACT = ParagraphStyle('al_bold_compact', parent=_BASE_COMPACT, fontName='Helvetica-Bold')
_BOLD_TINY = ParagraphStyle('al_bold_tiny', parent=_BASE_TINY, fontName='Helvetica-Bold')
_SMALL = ParagraphStyle('al_small', parent=_BASE, fontSize=7.5, leading=10, textColor=MUTED)
_H1 = ParagraphStyle('al_h1', parent=_BASE, fontName='Helvetica-Bold', fontSize=15, leading=19, textColor=PRIMARY)
_H2 = ParagraphStyle('al_h2', parent=_BASE, fontName='Helvetica-Bold', fontSize=11, leading=14, textColor=NAVY)


def _fmt_val(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, Decimal):
        return f'{value:,.2f}' if value == value.quantize(Decimal('0.01')) else str(value)
    return str(value)


def _cell_p(value, style=_BASE):
    text = _fmt_val(value).strip()
    if not text:
        return Paragraph('<font color="#94a3b8">-</font>', style)
    safe = html.escape(text).replace('\n', '<br/>')
    return Paragraph(safe, style)


def _styles_for_cols(num_cols):
    if num_cols > 13:
        return _BASE_TINY, _BOLD_TINY, 2.5
    if num_cols > 8:
        return _BASE_COMPACT, _BOLD_COMPACT, 3
    return _BASE, _BOLD, 4


def _col_widths(header, sample_rows, avail_width):
    n = len(header)
    if n == 0:
        return []
    weights = []
    for i, h in enumerate(header):
        max_len = max([len(str(h or ''))] + [min(42, len(_fmt_val(r[i]))) for r in sample_rows if i < len(r)])
        weights.append(max(6, min(42, max_len)))
    total_w = sum(weights) or 1
    return [avail_width * (w / total_w) for w in weights]


def _build_table(header, rows, avail_width):
    row_list = [list(r) for r in rows]
    num_cols = len(header)
    body_style, bold_style, pad = _styles_for_cols(num_cols)

    table_rows = [[_cell_p(h, bold_style) for h in header]]
    total_row_indices = []

    for idx, r in enumerate(row_list, start=1):
        first_cell = str(r[0] if r else '')
        is_total = first_cell.startswith('TOTAL')
        row_style = bold_style if is_total else body_style
        if is_total:
            total_row_indices.append(idx)
        padded = (r + [''] * num_cols)[:num_cols]
        table_rows.append([_cell_p(v, row_style) for v in padded])

    if len(table_rows) == 1:
        table_rows.append([_cell_p('No records found.', _SMALL)] + [_cell_p('', body_style) for _ in range(num_cols - 1)])

    widths = _col_widths(header, row_list[:60], avail_width)
    t = Table(table_rows, colWidths=widths, repeatRows=1)
    cmds = [
        ('BACKGROUND', (0, 0), (-1, 0), HEADER_BG),
        ('LINEBELOW', (0, 0), (-1, 0), 0.8, PRIMARY),
        ('GRID', (0, 0), (-1, -1), 0.35, BORDER),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), pad),
        ('RIGHTPADDING', (0, 0), (-1, -1), pad),
        ('TOPPADDING', (0, 0), (-1, -1), pad),
        ('BOTTOMPADDING', (0, 0), (-1, -1), pad),
    ]
    for idx in range(1, len(table_rows)):
        if idx in total_row_indices:
            cmds.append(('BACKGROUND', (0, idx), (-1, idx), TOTAL_BG))
            cmds.append(('LINEABOVE', (0, idx), (-1, idx), 0.7, NAVY))
        elif idx % 2 == 0:
            cmds.append(('BACKGROUND', (0, idx), (-1, idx), ZEBRA_BG))
    t.setStyle(TableStyle(cmds))
    return t


def _build_summary_table(summary_rows, avail_width):
    """Render key-value summary pairs in a 2-pair (4-column) grid."""
    items = [(str(k), _fmt_val(v)) for k, v in summary_rows]
    if len(items) % 2 == 1:
        items.append(('', ''))
    grid = []
    for i in range(0, len(items), 2):
        k1, v1 = items[i]
        k2, v2 = items[i + 1]
        grid.append([
            _cell_p(k1, _BOLD) if k1 else Paragraph('', _BASE),
            _cell_p(v1, _BASE) if k1 else Paragraph('', _BASE),
            _cell_p(k2, _BOLD) if k2 else Paragraph('', _BASE),
            _cell_p(v2, _BASE) if k2 else Paragraph('', _BASE),
        ])
    w = avail_width
    t = Table(grid, colWidths=[w * 0.20, w * 0.30, w * 0.20, w * 0.30])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, -1), HEADER_BG),
        ('BACKGROUND', (2, 0), (2, -1), HEADER_BG),
        ('GRID', (0, 0), (-1, -1), 0.35, BORDER),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
    ]))
    return t


def _exporter_name(request, exported_by):
    if exported_by:
        return exported_by
    user = getattr(request, 'user', None)
    if user and getattr(user, 'is_authenticated', False):
        return user.get_full_name() or getattr(user, 'email', '') or str(user)
    return ''


def build_pdf(
    title,
    header=None,
    rows=None,
    *,
    subtitle='',
    exported_by='',
    filters=None,
    summary_rows=None,
    sections=None,
    organization=None,
):
    """Build and return PDF bytes for single-table or multi-section reports.

    The first page opens with the PassMark logo and, when `organization` has
    one, the institution's logo (apps/core/pdf_branding.py).
    """
    from apps.core.pdf_branding import logo_header

    all_sections = list(sections or [])
    if header is not None:
        all_sections.insert(0, (None, list(header), list(rows or [])))

    max_cols = max([len(h) for _, h, _ in all_sections] + [1])
    pagesize = landscape(A4) if max_cols > 6 else A4
    margin = 14 * mm if max_cols > 6 else 16 * mm
    avail_width = pagesize[0] - 2 * margin

    now_str = timezone.localtime(timezone.now()).strftime('%d %b %Y %H:%M')
    meta_parts = [f'Generated {now_str}']
    if exported_by:
        meta_parts.append(f'by {exported_by}')
    if filters:
        clean_filters = [f'{k}={v}' for k, v in filters.items() if v not in (None, '', [], ['']) and k not in ('file', 'fmt', 'download')]
        if clean_filters:
            meta_parts.append('Filters: ' + ', '.join(clean_filters[:8]))

    elements = [
        logo_header(organization, Paragraph(f'PassMark Online — {html.escape(str(title))}', _H1),
                    width=avail_width, height=14 * mm, logo_w=30 * mm),
        Spacer(1, 2.5 * mm),
    ]
    if subtitle:
        elements.append(_cell_p(subtitle, _BASE))
        elements.append(Spacer(1, 1 * mm))
    elements.append(_cell_p('  ·  '.join(meta_parts), _SMALL))
    elements.append(Spacer(1, 4 * mm))

    if summary_rows:
        elements.append(_build_summary_table(summary_rows, avail_width))
        elements.append(Spacer(1, 5 * mm))

    for sec_title, sec_header, sec_rows in all_sections:
        if sec_title:
            elements.append(Paragraph(html.escape(str(sec_title)), _H2))
            elements.append(Spacer(1, 2 * mm))
        elements.append(_build_table(sec_header, sec_rows, avail_width))
        elements.append(Spacer(1, 5 * mm))

    def _draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(margin, 9 * mm, f'PassMark Online — {title} · Generated {now_str}')
        canvas.drawRightString(pagesize[0] - margin, 9 * mm, f'Page {doc.page}')
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=pagesize,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=14 * mm,
        bottomMargin=15 * mm,
        title=str(title),
        pageCompression=0,
    )
    doc.build(elements, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    pdf_bytes = buf.getvalue()
    buf.close()
    return pdf_bytes


def _request_org(request, organization=None):
    """The institution whose logo heads the report: the one passed in, else
    the signed-in user's organisation (None for platform staff / visitors)."""
    if organization is not None:
        return organization
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        return getattr(user, 'organization', None)
    return None


def _make_http_response(pdf_bytes, filename, request=None):
    if not filename.lower().endswith('.pdf'):
        filename = f'{filename}.pdf'
    is_download = False
    if request is not None:
        params = getattr(request, 'query_params', None) or getattr(request, 'GET', {})
        is_download = params.get('download') == '1'
    disposition = 'attachment' if is_download else 'inline'
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    response['X-Frame-Options'] = 'SAMEORIGIN'
    response['Cache-Control'] = 'private, no-store'
    return response


def pdf_response(
    filename,
    title,
    header,
    rows,
    *,
    request=None,
    subtitle='',
    exported_by='',
    filters=None,
    summary_rows=None,
    organization=None,
):
    pdf_bytes = build_pdf(
        title=title,
        header=header,
        rows=rows,
        subtitle=subtitle,
        exported_by=_exporter_name(request, exported_by),
        filters=filters,
        summary_rows=summary_rows,
        organization=_request_org(request, organization),
    )
    return _make_http_response(pdf_bytes, filename, request=request)


def multi_section_pdf_response(
    filename,
    title,
    sections,
    *,
    summary_rows=None,
    request=None,
    subtitle='',
    exported_by='',
    filters=None,
    organization=None,
):
    pdf_bytes = build_pdf(
        title=title,
        sections=sections,
        summary_rows=summary_rows,
        subtitle=subtitle,
        exported_by=_exporter_name(request, exported_by),
        filters=filters,
        organization=_request_org(request, organization),
    )
    return _make_http_response(pdf_bytes, filename, request=request)
