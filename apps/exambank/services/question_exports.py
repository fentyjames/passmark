"""Comprehensive question export engine for the Exam Bank.

Exports published examination questions in CSV, Excel (.xlsx), JSON, and PDF
formats with rich question stems, answer options, model answers, explanations,
and curriculum metadata.

Strictly gated to superadmin users (role=='superadmin' or is_superuser==True)
and published questions (status==ExamQuestion.STATUS_PUBLISHED).
"""
import csv
import io
import json
from typing import Any, Dict, List, Optional

from django.core.exceptions import PermissionDenied
from django.db.models import Q, QuerySet
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.pdf_branding import logo_header
from apps.exambank.models import ExamQuestion
from apps.exambank.services.template_specs import TEMPLATE_FIELDS
from utils.csv_export import _escape_formula
from utils.xlsx_export import build_xlsx


def build_export_queryset(user, params: Dict[str, Any]) -> QuerySet[ExamQuestion]:
    """Build and validate queryset for question exports.

    Enforces:
    1. Superadmin permission only.
    2. Published questions only.
    3. Multi-filter criteria.
    """
    if not user or not (getattr(user, 'is_superuser', False) or getattr(user, 'role', '') == 'superadmin'):
        raise PermissionDenied(_("Only superadmins can download examination questions."))

    qs = ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED).select_related('paper')

    # Category / Exam Type / AI Origin
    cat = (params.get('category') or params.get('exam_type') or '').strip()
    if cat.lower() in ('ai_generated', 'ai'):
        qs = qs.filter(origin=ExamQuestion.ORIGIN_AI)
    elif cat.upper() in ('WASSCE', 'BECE', 'NPSE'):
        qs = qs.filter(exam_type=cat.upper())

    # Subject
    if params.get('subject'):
        qs = qs.filter(subject__iexact=str(params['subject']).strip())

    # Year
    year_val = params.get('year')
    if year_val and str(year_val).isdigit():
        qs = qs.filter(year=int(year_val))

    # Topic & Subtopic
    if params.get('topic'):
        qs = qs.filter(topic__icontains=str(params['topic']).strip())
    if params.get('subtopic'):
        qs = qs.filter(subtopic__icontains=str(params['subtopic']).strip())

    # Batch ID or Paper reference
    batch_id = params.get('batch_id')
    if batch_id:
        bid = str(batch_id).strip()
        qs = qs.filter(
            Q(paper_id=bid) |
            Q(paper__original_filename__icontains=bid) |
            Q(source_paper_sha256__istartswith=bid)
        )

    # Date range
    if params.get('date_from'):
        qs = qs.filter(created_at__date__gte=params['date_from'])
    if params.get('date_to'):
        qs = qs.filter(created_at__date__lte=params['date_to'])

    # Recent upload presets
    recent = params.get('recent')
    now = timezone.now()
    if recent == '24h':
        qs = qs.filter(created_at__gte=now - timezone.timedelta(hours=24))
    elif recent == '7d':
        qs = qs.filter(created_at__gte=now - timezone.timedelta(days=7))
    elif recent == '30d':
        qs = qs.filter(created_at__gte=now - timezone.timedelta(days=30))

    # Explicit list of IDs
    ids = params.get('ids') or params.get('selected_ids')
    if ids and isinstance(ids, list):
        qs = qs.filter(id__in=ids)

    return qs.order_by('exam_type', 'subject', 'year', 'question_number')


def _serialize_question_row(q: ExamQuestion) -> Dict[str, Any]:
    """Serialize question model into standard template dictionary."""
    options = q.options or []
    opts_map = {}
    ans_letter = ''

    for idx, opt in enumerate(options[:5]):
        ltr = 'ABCDE'[idx]
        if isinstance(opt, dict):
            text = str(opt.get('text', '')).strip()
            opts_map[ltr] = text
            if opt.get('is_correct'):
                ans_letter = ltr
        else:
            opts_map[ltr] = str(opt).strip()

    correct = q.correct_answer or ans_letter
    # If correct_answer was stored as text matching one of the options
    if not ans_letter and correct:
        for ltr, text in opts_map.items():
            if text and correct.strip().lower() == text.lower():
                correct = ltr
                break

    paper_label = q.paper_label
    if not paper_label and q.paper:
        paper_label = q.paper.paper_label or f"Paper {q.paper.pk}"

    src = q.source_label or (q.paper.source_attribution if q.paper else '')

    return {
        'exam_type': q.exam_type,
        'year': q.year or '',
        'subject': q.subject,
        'paper_number': paper_label or '',
        'question_type': q.question_type or ('theory' if not options else 'objective'),
        'topic': q.topic or '',
        'subtopic': q.subtopic or '',
        'question': q.stem,
        'option_a': opts_map.get('A', ''),
        'option_b': opts_map.get('B', ''),
        'option_c': opts_map.get('C', ''),
        'option_d': opts_map.get('D', ''),
        'option_e': opts_map.get('E', ''),
        'correct_answer': correct or '',
        'explanation': q.explanation or '',
        'source': src or '',
        'batch_id': str(q.paper_id) if q.paper_id else '',
    }


def export_questions_csv(queryset: QuerySet[ExamQuestion]) -> bytes:
    """Export questions queryset to formula-escaped RFC 4180 CSV bytes."""
    buf = io.StringIO()
    field_keys = [f[0] for f in TEMPLATE_FIELDS]
    writer = csv.writer(buf, lineterminator='\n')
    writer.writerow(field_keys)

    for q in queryset:
        row_dict = _serialize_question_row(q)
        row = [_escape_formula(str(row_dict.get(k, ''))) for k in field_keys]
        writer.writerow(row)

    return ('\ufeff' + buf.getvalue()).encode('utf-8')


def export_questions_xlsx(queryset: QuerySet[ExamQuestion], title: str = 'Exam Questions Export') -> bytes:
    """Export questions queryset to multi-sheet OpenXML workbook bytes."""
    field_keys = [f[0] for f in TEMPLATE_FIELDS]
    rows = []
    for q in queryset:
        row_dict = _serialize_question_row(q)
        rows.append([row_dict.get(k, '') for k in field_keys])

    sheet1 = ('Questions_Export', field_keys, rows)

    meta_headers = ['Property', 'Value']
    meta_rows = [
        ['Export Title', title],
        ['Exported At', timezone.localtime().strftime('%Y-%m-%d %H:%M:%S')],
        ['Total Questions', len(rows)],
        ['Platform', 'PassMark Online - Examination Bank'],
        ['Format Standard', 'PassMark Exam Bank Template v1.0'],
    ]
    sheet2 = ('Export_Metadata', meta_headers, meta_rows)

    return build_xlsx([sheet1, sheet2])


def export_questions_json(queryset: QuerySet[ExamQuestion]) -> str:
    """Export questions queryset to formatted JSON string."""
    items = []
    for q in queryset:
        items.append(_serialize_question_row(q))

    data = {
        'metadata': {
            'exported_at': timezone.localtime().isoformat(),
            'total_records': len(items),
            'platform': 'PassMark Online',
            'offline_ready': True,
        },
        'questions': items,
    }
    return json.dumps(data, indent=2, ensure_ascii=False)


def export_questions_pdf(queryset: QuerySet[ExamQuestion], title: str = 'Examination Questions', actor=None) -> bytes:
    """Generate publication-grade ReportLab PDF bytes of questions."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        HRFlowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    )

    base = getSampleStyleSheet()
    st = {
        'title': ParagraphStyle('DocTitle', parent=base['Heading1'], fontSize=15, leading=19,
                                textColor=colors.HexColor('#0f172a'), fontName='Helvetica-Bold'),
        'subtitle': ParagraphStyle('DocSub', parent=base['Normal'], fontSize=8.5, leading=11,
                                   textColor=colors.HexColor('#475569'), fontName='Helvetica'),
        'meta': ParagraphStyle('DocMeta', parent=base['Normal'], fontSize=8, leading=10,
                               textColor=colors.HexColor('#64748b'), fontName='Helvetica'),
        'q_num': ParagraphStyle('QNum', parent=base['Normal'], fontSize=9.5, leading=13,
                                textColor=colors.HexColor('#0284c7'), fontName='Helvetica-Bold'),
        'q_tag': ParagraphStyle('QTag', parent=base['Normal'], fontSize=8, leading=10,
                                textColor=colors.HexColor('#334155'), fontName='Helvetica-Bold', alignment=2),
        'stem': ParagraphStyle('QStem', parent=base['Normal'], fontSize=9, leading=13,
                               textColor=colors.HexColor('#0f172a'), fontName='Helvetica'),
        'opt_correct': ParagraphStyle('OptC', parent=base['Normal'], fontSize=8.5, leading=11,
                                      textColor=colors.HexColor('#047857'), fontName='Helvetica-Bold'),
        'opt_regular': ParagraphStyle('OptR', parent=base['Normal'], fontSize=8.5, leading=11,
                                      textColor=colors.HexColor('#334155'), fontName='Helvetica'),
        'explanation': ParagraphStyle('Exp', parent=base['Normal'], fontSize=8, leading=10.5,
                                      textColor=colors.HexColor('#475569'), fontName='Helvetica-Oblique'),
    }

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title=title,
    )

    elements = []

    # Logos: PassMark | title | institution (the exporting user's)
    header_text = [
        Paragraph(f"<b>PASSMARK ONLINE</b> &mdash; {title}", st['title']),
        Paragraph(_("Official Published Examination Bank Questions"), st['subtitle']),
    ]
    elements.append(logo_header(getattr(actor, 'organization', None) if actor else None, header_text,
                                width=186 * mm, height=14 * mm, logo_w=30 * mm))
    elements.append(Spacer(1, 3 * mm))

    # Meta banner
    who = actor.get_full_name() or getattr(actor, 'username', 'Superadmin') if actor else 'Superadmin'
    when = timezone.localtime().strftime('%d %B %Y at %H:%M')
    count = queryset.count()
    meta_p = Paragraph(
        f"Generated by: <b>{who}</b> &nbsp;|&nbsp; Timestamp: <b>{when}</b> &nbsp;|&nbsp; Total Questions: <b>{count}</b>",
        st['meta']
    )
    elements.append(meta_p)
    elements.append(Spacer(1, 2 * mm))
    elements.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#cbd5e1'), spaceBefore=2, spaceAfter=4))

    # Questions listing
    for i, q in enumerate(queryset[:1000], start=1):
        q_data = _serialize_question_row(q)
        q_elements = []

        # Question header bar: Left = Q number, Right = Exam / Subject / Year / Type
        q_num_text = f"Question {i} (Bank #{q.question_number or i})"
        tags = [q_data['exam_type'], q_data['subject']]
        if q_data['year']:
            tags.append(str(q_data['year']))
        if q_data['topic']:
            tags.append(q_data['topic'])
        tag_str = ' &bull; '.join(tags)

        q_head_tbl = Table(
            [[Paragraph(q_num_text, st['q_num']), Paragraph(tag_str, st['q_tag'])]],
            colWidths=[50 * mm, 136 * mm]
        )
        q_head_tbl.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]))
        q_elements.append(q_head_tbl)

        # Question stem
        q_elements.append(Paragraph(q_data['question'], st['stem']))
        q_elements.append(Spacer(1, 2 * mm))

        # Objective options if MCQ
        opts_available = [
            (ltr, q_data[f'option_{ltr.lower()}'])
            for ltr in ('A', 'B', 'C', 'D', 'E')
            if q_data[f'option_{ltr.lower()}']
        ]

        if opts_available:
            corr_key = str(q_data['correct_answer']).strip().upper()
            opt_rows = []
            for ltr, text in opts_available:
                is_corr = (ltr == corr_key)
                prefix = f"<b>[{ltr}]</b> " + ("&#10003; " if is_corr else "")
                style = st['opt_correct'] if is_corr else st['opt_regular']
                opt_rows.append([Paragraph(prefix + text, style)])
            opt_tbl = Table(opt_rows, colWidths=[186 * mm])
            opt_tbl.setStyle(TableStyle([
                ('LEFTPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 1.5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
            ]))
            q_elements.append(opt_tbl)
        else:
            # Theory / Structured model answer
            if q_data['correct_answer']:
                model_ans = f"<b>Model Answer / Marking Key:</b> {q_data['correct_answer']}"
                q_elements.append(Paragraph(model_ans, st['opt_correct']))

        # Explanation box if present
        if q_data['explanation']:
            exp_p = Paragraph(f"<b>Explanation:</b> {q_data['explanation']}", st['explanation'])
            exp_tbl = Table([[exp_p]], colWidths=[186 * mm])
            exp_tbl.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f8fafc')),
                ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
                ('LEFTPADDING', (0, 0), (-1, -1), 6),
                ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                ('TOPPADDING', (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ]))
            q_elements.append(Spacer(1, 1.5 * mm))
            q_elements.append(exp_tbl)

        q_elements.append(Spacer(1, 3 * mm))
        q_elements.append(HRFlowable(width="100%", thickness=0.4, color=colors.HexColor('#e2e8f0'), spaceBefore=1, spaceAfter=3))
        elements.append(KeepTogether(q_elements))

    doc.build(elements)
    return buf.getvalue()
