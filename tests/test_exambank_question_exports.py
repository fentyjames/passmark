import io
import json
import zipfile
import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from apps.accounts.models import User
from apps.exambank.models import ExamPaper, ExamQuestion
from apps.exambank.services import question_exports


@pytest.fixture
def superadmin_user(db):
    return User.objects.create_superuser(
        username='super_export_tester',
        email='super_export@test.org',
        password='password123',
        role='superadmin'
    )


@pytest.fixture
def regular_teacher(db):
    return User.objects.create_user(
        username='teacher_export_tester',
        email='teacher_export@test.org',
        password='password123',
        role='teacher'
    )


@pytest.fixture
def sample_questions(db, superadmin_user):
    paper = ExamPaper.objects.create(
        exam_type='WASSCE',
        subject='Mathematics',
        year=2023,
        paper_label='Paper 1',
        original_filename='wassce_math_2023.pdf',
        status=ExamPaper.STATUS_EXTRACTED,
        uploaded_by=superadmin_user,
    )

    q1 = ExamQuestion.objects.create(
        paper=paper,
        exam_type='WASSCE',
        subject='Mathematics',
        year=2023,
        question_number=1,
        question_type=ExamQuestion.TYPE_MCQ,
        stem='Evaluate 2x + 5 when x = 3.',
        options=[
            {'text': '9', 'is_correct': False},
            {'text': '11', 'is_correct': True},
            {'text': '13', 'is_correct': False},
            {'text': '15', 'is_correct': False},
        ],
        correct_answer='B',
        explanation='Substitute x=3: 2(3) + 5 = 6 + 5 = 11.',
        topic='Algebra',
        subtopic='Substitution',
        status=ExamQuestion.STATUS_PUBLISHED,
        created_by=superadmin_user,
    )

    q2 = ExamQuestion.objects.create(
        paper=paper,
        exam_type='WASSCE',
        subject='Mathematics',
        year=2023,
        question_number=2,
        question_type=ExamQuestion.TYPE_STRUCTURED,
        stem='Prove that the sum of angles in a triangle is 180 degrees.',
        options=[],
        correct_answer='Draw a line parallel to the base through the opposite vertex...',
        explanation='Alternate interior angles are equal...',
        topic='Geometry',
        status=ExamQuestion.STATUS_PUBLISHED,
        created_by=superadmin_user,
    )

    # Draft question - must NEVER be exported
    q3_draft = ExamQuestion.objects.create(
        paper=paper,
        exam_type='WASSCE',
        subject='Mathematics',
        year=2023,
        question_number=3,
        stem='Draft question waiting for review',
        status=ExamQuestion.STATUS_DRAFT,
        created_by=superadmin_user,
    )

    # AI Practice published question
    q4_ai = ExamQuestion.objects.create(
        exam_type='BECE',
        subject='Integrated Science',
        year=2024,
        question_number=1,
        origin=ExamQuestion.ORIGIN_AI,
        stem='What is the primary function of chlorophyll?',
        options=[
            {'text': 'Absorb sunlight for photosynthesis', 'is_correct': True},
            {'text': 'Transport water', 'is_correct': False},
            {'text': 'Store starch', 'is_correct': False},
            {'text': 'Excrete waste', 'is_correct': False},
        ],
        correct_answer='A',
        explanation='Chlorophyll is the green pigment that absorbs light energy.',
        topic='Living Things',
        status=ExamQuestion.STATUS_PUBLISHED,
        created_by=superadmin_user,
    )

    return {'paper': paper, 'q1': q1, 'q2': q2, 'q3_draft': q3_draft, 'q4_ai': q4_ai}


def test_permission_denied_for_non_superadmin(db, regular_teacher):
    with pytest.raises(PermissionDenied):
        question_exports.build_export_queryset(regular_teacher, {})


def test_superadmin_published_only_filter(db, superadmin_user, sample_questions):
    qs = question_exports.build_export_queryset(superadmin_user, {})
    # Must only contain published questions (q1, q2, q4_ai), NOT q3_draft
    ids = set(qs.values_list('id', flat=True))
    assert sample_questions['q1'].id in ids
    assert sample_questions['q2'].id in ids
    assert sample_questions['q4_ai'].id in ids
    assert sample_questions['q3_draft'].id not in ids


def test_category_and_origin_filters(db, superadmin_user, sample_questions):
    # Filter by WASSCE
    qs_wassce = question_exports.build_export_queryset(superadmin_user, {'category': 'WASSCE'})
    assert qs_wassce.count() == 2

    # Filter by AI practice
    qs_ai = question_exports.build_export_queryset(superadmin_user, {'category': 'ai_generated'})
    assert qs_ai.count() == 1
    assert qs_ai.first().id == sample_questions['q4_ai'].id


def test_filter_by_subject_and_year(db, superadmin_user, sample_questions):
    qs = question_exports.build_export_queryset(superadmin_user, {
        'subject': 'mathematics',
        'year': '2023'
    })
    assert qs.count() == 2


def test_filter_by_batch_id(db, superadmin_user, sample_questions):
    paper = sample_questions['paper']
    qs = question_exports.build_export_queryset(superadmin_user, {
        'batch_id': str(paper.id)
    })
    assert qs.count() == 2


def test_export_questions_csv(db, superadmin_user, sample_questions):
    qs = question_exports.build_export_queryset(superadmin_user, {'category': 'WASSCE'})
    csv_bytes = question_exports.export_questions_csv(qs)
    assert isinstance(csv_bytes, (bytes, bytearray))
    text = csv_bytes.decode('utf-8-sig')
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    assert len(lines) == 3  # 1 header + 2 questions
    assert 'exam_type' in lines[0]
    assert 'Evaluate 2x + 5' in text


def test_export_questions_xlsx(db, superadmin_user, sample_questions):
    qs = question_exports.build_export_queryset(superadmin_user, {'category': 'WASSCE'})
    xlsx_bytes = question_exports.export_questions_xlsx(qs, title='WASSCE Math')
    assert isinstance(xlsx_bytes, (bytes, bytearray))
    zf = zipfile.ZipFile(io.BytesIO(xlsx_bytes))
    with zf:
        assert 'xl/workbook.xml' in zf.namelist()


def test_export_questions_json(db, superadmin_user, sample_questions):
    qs = question_exports.build_export_queryset(superadmin_user, {'category': 'WASSCE'})
    json_str = question_exports.export_questions_json(qs)
    data = json.loads(json_str)
    assert 'metadata' in data
    assert 'questions' in data
    assert len(data['questions']) == 2
    assert data['questions'][0]['exam_type'] == 'WASSCE'


def test_export_questions_pdf(db, superadmin_user, sample_questions):
    qs = question_exports.build_export_queryset(superadmin_user, {'category': 'WASSCE'})
    pdf_bytes = question_exports.export_questions_pdf(qs, title='Official WASSCE Questions', actor=superadmin_user)
    assert isinstance(pdf_bytes, (bytes, bytearray))
    assert pdf_bytes.startswith(b'%PDF')
    assert len(pdf_bytes) > 1000


def test_api_export_preview_permissions(db, client, superadmin_user, regular_teacher, sample_questions):
    url = '/api/v1/exam-bank/questions/export-preview/'

    # Teacher gets 403 Forbidden
    client.force_login(regular_teacher)
    resp = client.get(url)
    assert resp.status_code == 403

    # Superadmin gets 200 OK with total matching and preview
    client.force_login(superadmin_user)
    resp = client.get(url, {'category': 'WASSCE'})
    assert resp.status_code == 200
    data = resp.json()
    assert data['total_matching'] == 2
    assert len(data['preview']) == 2
    assert data['preview'][0]['exam_type'] == 'WASSCE'


def test_api_export_questions_all_formats(db, client, superadmin_user, sample_questions):
    client.force_login(superadmin_user)
    url = '/api/v1/exam-bank/questions/export/'

    for fmt in ('csv', 'xlsx', 'json', 'pdf'):
        resp = client.post(
            url,
            data=json.dumps({'format': fmt, 'filters': {'category': 'WASSCE'}}),
            content_type='application/json'
        )
        assert resp.status_code == 200
        assert resp.has_header('Content-Disposition')
        assert f'.{fmt}' in resp['Content-Disposition']
        assert len(resp.content) > 0


def test_api_download_template_endpoint(db, client, superadmin_user):
    client.force_login(superadmin_user)
    url = '/api/v1/exam-bank/templates/download/'

    for fmt in ('csv', 'xlsx', 'json'):
        resp = client.get(url, {'format': fmt})
        assert resp.status_code == 200
        assert resp.has_header('Content-Disposition')
        assert f'.{fmt}' in resp['Content-Disposition']
        assert len(resp.content) > 0


def test_round_trip_export_and_reimport(db, superadmin_user, sample_questions):
    from apps.exambank.services import extraction

    qs = question_exports.build_export_queryset(superadmin_user, {'category': 'WASSCE'})
    csv_bytes = question_exports.export_questions_csv(qs)

    # Re-extract the exported CSV
    ext_res = extraction.extract_csv(csv_bytes)
    assert len(ext_res.structured_items) == 2
    item1 = ext_res.structured_items[0]
    assert item1['exam_type'] == 'WASSCE'
    assert item1['subject'] == 'Mathematics'
    assert 'Evaluate 2x + 5' in item1['stem']
    assert item1['correct_answer'] == 'B'
    assert len(item1['options']) == 4
