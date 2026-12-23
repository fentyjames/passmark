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

from apps.core import pdf_theme as theme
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


PDF_MAX_QUESTIONS = 1000


def export_questions_pdf(queryset: QuerySet[ExamQuestion], title: str = 'Examination Questions', actor=None) -> bytes:
    """The questions as a branded, numbered PDF with answers and explanations.

    Question text is escaped (theme.esc): geometry stems such as "find <PQR"
    are not markup, and used to stop the whole export."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, KeepTogether, Paragraph, Spacer, Table, TableStyle

    q_num = ParagraphStyle('QNum', parent=theme.BOLD, fontSize=9.5, leading=13, textColor=theme.BRAND)
    q_tag = ParagraphStyle('QTag', parent=theme.SMALL, alignment=2)
    stem = ParagraphStyle('QStem', parent=theme.BASE, fontSize=9.5, leading=14)
    option = ParagraphStyle('OptR', parent=theme.BASE, textColor=theme.TEXT, leading=12)
    correct = ParagraphStyle('OptC', parent=option, fontName=theme.FONT_BOLD, textColor=theme.OK)
    note = ParagraphStyle('Exp', parent=theme.BASE, fontSize=8, leading=11.5, textColor=theme.TEXT)
    width = theme.CONTENT_W

    count = queryset.count()
    who = (actor.get_full_name() or getattr(actor, 'username', '') or 'Superadmin') if actor else 'Superadmin'
    shown = f'{count:,} question(s)' if count <= PDF_MAX_QUESTIONS else (
        f'First {PDF_MAX_QUESTIONS:,} of {count:,} questions')
    elements = theme.report_header(getattr(actor, 'organization', None) if actor else None, title, [
        (_("Official Published Examination Bank Questions"), theme.BASE),
        f"Generated {timezone.localtime().strftime('%d %b %Y %H:%M')} by {who}  ·  {shown}"])

    for i, q in enumerate(queryset[:PDF_MAX_QUESTIONS], start=1):
        data = _serialize_question_row(q)
        tags = [data['exam_type'], data['subject'], str(data['year'] or ''), data['topic']]
        head = Table([[theme.para(f'Question {i} (Bank #{q.question_number or i})', q_num),
                       theme.para('  ·  '.join(x for x in tags if x), q_tag)]], colWidths=[48 * mm, width - 48 * mm])
        head.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                                  ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, 0), (-1, -1), 0),
                                  ('BOTTOMPADDING', (0, 0), (-1, -1), 2)]))
        block = [head, theme.para(data['question'], stem), Spacer(1, 1.5 * mm)]

        answer = str(data['correct_answer']).strip()
        options = [(x, data[f'option_{x.lower()}']) for x in 'ABCDE' if data[f'option_{x.lower()}']]
        if options:
            rows, marks = [], []
            for n, (letter, text) in enumerate(options):
                right = letter == answer.upper()
                style = correct if right else option
                rows.append([theme.para(letter, style), theme.para(f'{text}  ✓' if right else text, style)])
                if right:
                    marks.append(('BACKGROUND', (0, n), (-1, n), theme.OK_BG))
            table = Table(rows, colWidths=[8 * mm, width - 8 * mm])
            table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 6),
                                       ('TOPPADDING', (0, 0), (-1, -1), 1.5),
                                       ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5)] + marks))
            block.append(table)
        elif answer:
            block.append(Paragraph(f'<b>Model answer / marking key:</b> {theme.esc(answer)}', option))

        if data['explanation']:
            block += [Spacer(1, 1.5 * mm), Paragraph(
                f"<b>Explanation:</b> {theme.esc(data['explanation'])}",
                ParagraphStyle('ExpBox', parent=note, backColor=theme.ZEBRA, borderColor=theme.LINE, borderWidth=0.5,
                               borderPadding=5, leftIndent=5, rightIndent=5, spaceBefore=5, spaceAfter=5))]
        block.append(HRFlowable(width='100%', thickness=0.5, color=theme.LINE, spaceBefore=3 * mm, spaceAfter=3.5 * mm))
        elements.append(KeepTogether(block))

    return theme.build_report(elements, title=title)
