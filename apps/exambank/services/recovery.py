"""Find and recover questions an earlier parse lost or left incomplete.

audit_paper(paper)          re-parses the paper's stored text with the current
                            parser (nothing is written) and compares it with
                            the questions already filed from that paper.
recover_paper(paper, user)  adds only the questions the audit lists as
                            `recoverable`. Existing questions are never edited,
                            replaced or deleted; every addition goes through
                            pipeline.add_question, so it is a draft and exact
                            duplicates are skipped.

A number can legitimately appear twice in one paper (combined "Papers 2 & 1"
files restart numbering), so the comparison counts occurrences per number
instead of assuming numbers are unique.
"""
from collections import Counter
from typing import Dict, List

from django.db import transaction

from ..models import ExamPaper, ExamQuestion
from . import dedupe
from .extraction import clean_text
from .parser import parse_paper

OBJECTIVE_OPTIONS = 4        # WAEC/BECE/NPSE objective items print A–D (sometimes E)
SHORT_STEM_CHARS = 12


def _pages(paper: ExamPaper) -> List[str]:
    return [p for p in clean_text(paper.extracted_text or '').split('\f')] or ['']


def _is_note(stem: str) -> bool:
    """The whole stem is one bracketed remark. '[Paper No. 1] (a) … [16 marks]'
    is a real theory question and is not a note."""
    s = (stem or '').strip()
    return s.startswith('[') and s.endswith(']') and s.find(']') == len(s) - 1


def _issues(q) -> List[str]:
    """Signs that one filed question is incomplete."""
    from ..serializers import option_key
    out = []
    stem = (q.stem or '').strip()
    opts = q.options or []
    if len(stem) < SHORT_STEM_CHARS and not opts:
        out.append('short_stem')
    if q.question_type in ExamQuestion.AUTO_MARKED:
        if 0 < len(opts) < OBJECTIVE_OPTIONS and q.question_type == ExamQuestion.TYPE_MCQ:
            out.append('fewer_than_4_options')
        if not opts:
            out.append('no_options')
        if len({option_key(o.get('text', '')) for o in opts}) != len(opts):
            out.append('repeated_option')
        if any(not str(o.get('text', '')).strip() for o in opts):
            out.append('empty_option')
    return out


def audit_paper(paper: ExamPaper) -> Dict:
    filed = list(ExamQuestion.objects.filter(paper=paper).order_by('question_number', 'created_at'))
    have_hash = {q.content_hash for q in filed}
    have_num = Counter(q.question_number for q in filed if q.question_number)
    parsed = parse_paper(_pages(paper))['questions'] if paper.extracted_text else []
    parsed_num = Counter(p.number for p in parsed)

    recoverable, changed, notes = [], [], []
    seen = Counter()
    for item in parsed:
        seen[item.number] += 1
        if _is_note(item.stem):
            # "[Questions 24 to 28 are on a page missing from the scan.]" — a
            # transcriber's note, not a question; reported, never filed.
            notes.append({'number': item.number, 'page': item.page, 'text': item.stem[:300]})
            continue
        if dedupe.content_hash(item.stem, item.options) in have_hash:
            continue
        entry = {'number': item.number, 'page': item.page, 'stem': item.stem[:300],
                 'options': len(item.options)}
        # More copies of this number in the text than in the bank → it was lost.
        if seen[item.number] > have_num.get(item.number, 0):
            recoverable.append(entry)
        else:
            changed.append(entry)   # same number already filed with other text: left for a person

    numbers = sorted(set(have_num) | set(parsed_num))
    gaps = [n for n in range(1, (max(numbers) if numbers else 0) + 1) if n not in numbers]
    incomplete = [{'id': str(q.pk), 'number': q.question_number, 'page': q.page, 'issues': iss,
                   'stem': q.stem[:160]} for q in filed for iss in [_issues(q)] if iss]
    return {
        'paper': str(paper.pk), 'title': str(paper), 'filed': len(filed), 'parsed_now': len(parsed),
        'recoverable': recoverable, 'changed_text': changed, 'number_gaps': gaps, 'notes': notes,
        'incomplete': incomplete, 'has_text': bool(paper.extracted_text),
    }


def recover_paper(paper: ExamPaper, user=None) -> Dict:
    """Add the audit's recoverable questions as drafts. Returns counts."""
    from .pipeline import add_question
    report = audit_paper(paper)
    wanted = Counter(r['number'] for r in report['recoverable'])
    if not wanted or not paper.exam_type or not paper.subject:
        return {'created': 0, 'duplicates': 0, 'report': report}
    created = dups = 0
    with transaction.atomic():
        for item in parse_paper(_pages(paper))['questions']:
            if not wanted.get(item.number) or _is_note(item.stem):
                continue
            if dedupe.content_hash(item.stem, item.options) in {
                    q.content_hash for q in ExamQuestion.objects.filter(paper=paper, question_number=item.number)}:
                continue
            wanted[item.number] -= 1
            r = add_question(
                organization=paper.organization, exam_type=paper.exam_type, subject=paper.subject,
                stem=item.stem, options=item.options, instructions=item.instructions, year=paper.year,
                origin=(ExamQuestion.ORIGIN_IMPORTED if paper.source_kind == ExamPaper.SOURCE_JSON
                        else ExamQuestion.ORIGIN_PAST),
                paper=paper, question_number=item.number, page=item.page, created_by=user)
            if r['status'] == 'created':
                created += 1
            elif r['status'] == 'duplicate':
                dups += 1
    return {'created': created, 'duplicates': dups, 'report': report}
