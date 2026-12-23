"""The shared PDF look (apps/core/pdf_theme.py): every character prints, text
stays inside the page, and long data does not break a document."""
import re
from decimal import Decimal
from pathlib import Path

import fitz
import pytest
from django.conf import settings
from django.utils import timezone

from apps.billing import seats
from apps.billing.models import ExamPlan
from apps.core import pdf_theme as theme
from apps.exambank.models import ExamPracticeAttempt, ExamQuestion
from apps.exambank.services import certificates, question_exports
from utils.pdf_export import build_pdf

from .exambank_helpers import org, user

LONG_SCHOOL = "St. Edward's Senior Secondary School for Science and Technology, Freetown"


def _open(pdf):
    return fitz.open(stream=pdf, filetype='pdf')


def _text(pdf):
    return ' '.join(' '.join(p.get_text() for p in _open(pdf)).split())


def _spans(page):
    return [s for b in page.get_text('dict')['blocks'] for ln in b.get('lines', []) for s in ln['spans']
            if s['text'].strip()]


def _inside(page, margin):
    assert all(s['bbox'][0] >= margin - 1 and s['bbox'][2] <= page.rect.width - margin + 1 for s in _spans(page))


def test_font_has_the_letters_and_signs_we_print():
    needed = '₦₵£€ɔɛŋƆƐŊ²³⁻⁺₀₂₄≤≥≠≈√π∠Δ∴→∞✓•·…—–×÷°'
    for name in (theme.FONT, theme.FONT_BOLD, theme.FONT_ITALIC):
        glyphs = theme.pdfmetrics.getFont(name).face.charToGlyph
        assert [c for c in needed if ord(c) not in glyphs] == []


def test_no_generator_uses_the_builtin_helvetica():
    root = Path(settings.BASE_DIR)
    files = [p for d in ('apps', 'utils') for p in (root / d).rglob('*.py') if 'tests' not in p.parts]
    assert files
    bad = [str(p.relative_to(root)) for p in files if re.search(r"['\"]Helvetica", p.read_text(encoding='utf8'))]
    assert bad == []


def test_fit_text_shrinks_then_shortens():
    assert theme.fit_text('Short', theme.FONT, 10, 200) == ('Short', 10)
    text, size = theme.fit_text('A fairly long candidate name', theme.FONT, 20, 150, min_size=8)
    assert text == 'A fairly long candidate name' and 8 <= size < 20
    text, size = theme.fit_text('x' * 400, theme.FONT, 20, 150, min_size=8)
    assert size == 8 and text.endswith('…')
    assert theme.pdfmetrics.stringWidth(text, theme.FONT, size) <= 150


def test_table_report_pages_letters_and_markup():
    rows = [['Fɔday Kɔrɔma', f'c{i}@school.test', 'a <b & ₦5'] for i in range(120)]
    pdf = build_pdf('Users', ['Name', 'Email', 'Note'], rows, exported_by='Staff')
    doc, text = _open(pdf), _text(pdf)
    assert len(doc) > 1 and f'Page 1 of {len(doc)}' in text and f'Page {len(doc)} of {len(doc)}' in text
    assert 'Fɔday Kɔrɔma' in text and 'a <b & ₦5' in text
    for page in doc:
        _inside(page, 16 * theme.mm)
        assert 'Email' in page.get_text()                       # heading repeats on every page


def test_a_cell_longer_than_a_page_still_builds():
    pdf = build_pdf('Audit', ['Event', 'Detail'], [['X', 'word ' * 4000]])
    assert len(_open(pdf)) > 1


@pytest.mark.django_db
def test_question_bank_keeps_angle_brackets_and_maths():
    boss = user('root@p.test', 'superadmin', None, is_superuser=True, is_staff=True)
    ExamQuestion.objects.create(
        exam_type='WASSCE', subject='Mathematics', year=2023, question_number=1, question_type=ExamQuestion.TYPE_MCQ,
        stem='Find <PQR if x <y and H₂SO₄ costs ₦50', status=ExamQuestion.STATUS_PUBLISHED, created_by=boss,
        options=[{'text': 'a <b', 'is_correct': True}, {'text': '√7', 'is_correct': False}], correct_answer='A',
        explanation='Since <PQR ≤ 90°')
    text = _text(question_exports.export_questions_pdf(ExamQuestion.objects.all(), actor=boss))
    for part in ('Find <PQR if x <y and H₂SO₄ costs ₦50', 'a <b ✓', '√7', 'Since <PQR ≤ 90°', 'Page 1 of 1'):
        assert part in text


@pytest.mark.django_db
def test_long_name_stays_inside_the_certificate():
    student = user('c@a.test', 'student', org('School A'), first_name='Aminata', last_name='Kamara')
    attempt = ExamPracticeAttempt.objects.create(
        student=student, client_id='c1', exam_type='WASSCE', subject='Mathematics', mode='exam', paper_seed='s',
        total=40, answered=40, correct=31, percentage=Decimal('77.5'), grade='B3')
    cert = certificates.issue(student, attempt.pk)
    cert.candidate_name = 'Aminata Oluwaseun Ŋadi Bangura-Williams Kɔrɔma-Macauley Thompson'
    pdf = certificates.certificate_pdf(cert, 'https://passmark.online')
    text = _text(pdf)
    assert cert.candidate_name in text and '77.5%' in text and 'B3' in text and '31 of 40' in text
    assert cert.code in text and len(_open(pdf)) == 1
    _inside(_open(pdf)[0], 13 * theme.mm)


@pytest.mark.django_db
def test_invoice_text_never_overlaps():
    school = org(LONG_SCHOOL)
    admin = user('adm@a.test', 'admin', school)
    plan = ExamPlan.objects.create(
        code='t', name='Sierra Leone Termly Unlimited Pass for WASSCE, BECE and NPSE Candidates',
        plan_kind=ExamPlan.KIND_SUBSCRIPTION, billing_interval=ExamPlan.INTERVAL_TERMLY, valid_days=90,
        price=Decimal('4500'), currency='SLE')
    lic = seats.request_license(admin, plan_id=plan.pk, seats=250, billing_contact='The Bursar')
    pdf = seats.invoice_pdf(lic)
    page, text = _open(pdf)[0], _text(pdf)
    assert LONG_SCHOOL in text and 'AWAITING PAYMENT' in text and 'How to pay' in text
    assert 'SLE 1,125,000.00' in text
    _inside(page, theme.LEFT)
    boxes = [fitz.Rect(s['bbox']) + (0.5, 2.5, -0.5, -2.5) for s in _spans(page)]
    assert not [1 for i, a in enumerate(boxes) for b in boxes[i + 1:] if a.intersects(b)]
    lic.status, lic.paid_at, lic.expires_at = lic.STATUS_PAID, timezone.now(), timezone.now()
    paid = _text(seats.invoice_pdf(lic))
    assert 'TOTAL PAID' in paid and 'How to pay' not in paid
