"""Shared PDF report generator (reportlab Platypus) for platform exports.

Supports single-table reports (`pdf_response`) and multi-section reports with
key-value summary blocks (`multi_section_pdf_response`). Automatically switches
to landscape A4 for wide tables (> 6 columns), wraps cell text safely, styles
`TOTAL (...)` rows, and sets `X-Frame-Options: SAMEORIGIN` plus inline vs
`?download=1` attachment headers per docs/pdf_preview.md.
"""
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Spacer

from apps.core import pdf_theme as theme

_BASE, _BOLD = theme.BASE, theme.BOLD
_BASE_COMPACT = ParagraphStyle('al_compact', parent=_BASE, fontSize=7, leading=9.4)
_BASE_TINY = ParagraphStyle('al_tiny', parent=_BASE, fontSize=6.2, leading=8.2)
_BOLD_COMPACT = ParagraphStyle('al_bold_compact', parent=_BASE_COMPACT, fontName=theme.FONT_BOLD)
_BOLD_TINY = ParagraphStyle('al_bold_tiny', parent=_BASE_TINY, fontName=theme.FONT_BOLD)
_SMALL = theme.SMALL


def _fmt_val(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, Decimal):
        return f'{value:,.2f}' if value == value.quantize(Decimal('0.01')) else str(value)
    return str(value)


def _cell_p(value, style=_BASE):
    return theme.para(_fmt_val(value), style)


def _styles_for_cols(num_cols):
    if num_cols > 13:
        return _BASE_TINY, _BOLD_TINY, 2.5
    if num_cols > 8:
        return _BASE_COMPACT, _BOLD_COMPACT, 3
    return _BASE, _BOLD, 4


def _col_widths(header, sample_rows, avail_width, style, bold, pad):
    """Widths from the real text widths: every column gets room for its longest
    word first, then the rest goes to the columns that would otherwise wrap."""
    cap, word_cap = avail_width * 0.45, avail_width * 0.22
    natural, least = [], []
    for i, h in enumerate(header):
        cells = [(str(h or ''), bold)] + [(_fmt_val(r[i]), style) for r in sample_rows if i < len(r)]
        full = word = 0
        for text, st in cells:
            for line in text[:400].split('\n'):
                full = max(full, stringWidth(line, st.fontName, st.fontSize))
            for w in text[:400].split():
                word = max(word, stringWidth(w, st.fontName, st.fontSize))
        extra = 2 * pad + 1
        natural.append(max(14, min(cap, full)) + extra)
        least.append(max(14, min(word_cap, word)) + extra)
    if not natural:
        return []
    total, floor = sum(natural), sum(least)
    if total <= avail_width:
        return [w * avail_width / total for w in natural]
    if floor >= avail_width:
        return [w * avail_width / floor for w in least]
    share = (avail_width - floor) / (total - floor)
    return [lo + (hi - lo) * share for lo, hi in zip(least, natural)]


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

    widths = _col_widths(header, row_list[:60], avail_width, body_style, bold_style, pad)
    return theme.data_table(table_rows, widths, pad=pad, total_rows=total_row_indices)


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
        clean_filters = [f'{k}: {v}' for k, v in filters.items() if v not in (None, '', [], ['']) and k not in ('file', 'fmt', 'download')]
        if clean_filters:
            meta_parts.append('Filters: ' + ', '.join(clean_filters[:8]))

    elements = theme.report_header(organization, title, [(subtitle, _BASE) if subtitle else '',
                                                          '  ·  '.join(meta_parts)], width=avail_width)
    if summary_rows:
        elements.append(theme.stat_grid([(k, _fmt_val(v)) for k, v in summary_rows], width=avail_width))
    for i, (sec_title, sec_header, sec_rows) in enumerate(all_sections):
        if sec_title:
            elements += theme.section(sec_title)
        elif i or summary_rows:
            elements.append(Spacer(1, 5 * mm))
        elements.append(_build_table(sec_header, sec_rows, avail_width))
    return theme.build_report(elements, title=str(title), pagesize=pagesize, margin=margin)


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
