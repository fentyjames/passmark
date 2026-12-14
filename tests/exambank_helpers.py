"""Builders shared by the tests/test_exambank_*.py files."""
import io
import zipfile
from decimal import Decimal

import pytest

from apps.accounts.models import Organization, User
from apps.exambank.models import ExamQuestion
from apps.exambank.services import dedupe

SAMPLE_PAGE_1 = """WEST AFRICAN EXAMINATIONS COUNCIL
WASSCE 2019 MATHEMATICS Paper 1
SECTION A
Answer all questions. Each question is followed by four options.
1. Simplify 2x + 3x.
A. 5x   B. 6x   C. 5x²  D. x
2. Solve the equation 2x - 4 = 0.
(A) 2
(B) -2
(C) 4
(D) 0
3. Which of these is a prime number? A. 9 B. 15 C. 7 D. 21
"""
SAMPLE_PAGE_2 = """4. Find the mean of 2, 4 and 6.
A. 3
B. 4
C. 5
D. 6
ANSWERS
1. A  2. A 3-C 4) B
"""


@pytest.fixture
def exam_env(settings, tmp_path):
    settings.EXAMBANK_PRIVATE_ROOT = str(tmp_path / 'private_exambank')
    settings.UPLOAD_SCAN_BACKEND = 'eicar'
    settings.UPLOAD_SCAN_TEST_OUTAGE = False
    settings.EXAMBANK_INLINE_FALLBACK = True
    settings.CELERY_TASK_ALWAYS_EAGER = True
    return settings


def make_pdf(pages, with_image=False) -> bytes:
    import fitz
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        y = 50
        for line in text.splitlines():
            page.insert_text((50, y), line, fontsize=10, fontname='helv')
            y += 14
        if with_image:
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 120, 90), 0)
            pix.clear_with(200)
            page.insert_image(fitz.Rect(300, 400, 420, 490), pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


def make_blank_pdf() -> bytes:
    import fitz
    doc = fitz.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


def make_docx(paragraphs, page_break_after=None) -> bytes:
    w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    body = []
    for i, p in enumerate(paragraphs):
        esc = p.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        brk = '<w:r><w:br w:type="page"/></w:r>' if page_break_after == i else ''
        body.append(f'<w:p><w:r><w:t xml:space="preserve">{esc}</w:t></w:r>{brk}</w:p>')
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{w}"><w:body>{"".join(body)}</w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr('word/document.xml', doc)
    return buf.getvalue()


def make_png(w=200, h=150) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (w, h), (250, 250, 250)).save(buf, format='PNG')
    return buf.getvalue()


def org(name='School A'):
    return Organization.objects.create(name=name, slug=name.lower().replace(' ', '-'))


def user(email, role='student', organization=None, **kw):
    return User.objects.create_user(email=email, password='Pw-' + 'x' * 12, role=role,
                                    organization=organization, **kw)


def grant(u, codename):
    from django.contrib.auth.models import Permission
    u.user_permissions.add(Permission.objects.get(codename=codename, content_type__app_label='exambank'))
    return User.objects.get(pk=u.pk)  # drop the permission cache


def bank_question(stem, *, organization=None, exam_type='WASSCE', subject='Mathematics', topic='Algebraic Processes',
                  year=2019, status=ExamQuestion.STATUS_PUBLISHED, origin=ExamQuestion.ORIGIN_PAST,
                  options=None, difficulty='medium', question_type=ExamQuestion.TYPE_MCQ):
    options = options if options is not None else [{'text': f'{stem} right', 'is_correct': True},
                          {'text': f'{stem} wrong 1', 'is_correct': False},
                          {'text': f'{stem} wrong 2', 'is_correct': False},
                          {'text': f'{stem} wrong 3', 'is_correct': False}]
    return ExamQuestion.objects.create(
        organization=organization, exam_type=exam_type, subject=subject, topic=topic, year=year, stem=stem,
        options=options, status=status, origin=origin, difficulty=difficulty, question_type=question_type,
        content_hash=dedupe.content_hash(stem, options), source_label=f'{exam_type} {year}',
    )


def exam_pack_plan(price='50.00', currency='SLE', attempts=3, code='test-exam-pack'):
    """An active attempt-pack ExamPlan, as an admin would set one up on /admin-tools/billing/."""
    from apps.billing.models import ExamPlan
    return ExamPlan.objects.create(
        code=code, name='Exam pack', plan_kind=ExamPlan.KIND_PACK,
        billing_interval=ExamPlan.INTERVAL_ONE_TIME, valid_days=30, attempts_count=attempts,
        price=Decimal(price), currency=currency, country_focus='SL',
    )


def pending_order(student, plan, gateway='orange_money'):
    """A pending manual-payment order, the way billing.start_checkout makes one."""
    from apps.billing.models import ExamOrder
    return ExamOrder.objects.create(user=student, plan=plan, amount=plan.price,
                                    currency=plan.currency, gateway=gateway)
