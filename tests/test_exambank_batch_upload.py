"""Tests for Exam Bank Batch Upload, Extraction Staging & History APIs."""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamPaper, ExamQuestion

from .exambank_helpers import (SAMPLE_PAGE_1, SAMPLE_PAGE_2, bank_question, exam_env, grant, make_pdf,  # noqa: F401
                               org, user)

API = '/api/v1/exam-bank/'

SAMPLE_CSV = b"""question,a,b,c,d,answer,explanation
What is 2 + 2?,1,2,3,4,D,Basic arithmetic
What is the capital of Sierra Leone?,Freetown,Bo,Kenema,Makeni,A,Capital city
"""

SAMPLE_TXT = b"""1. What is H2O?
A. Water
B. Hydrogen
C. Oxygen
D. Salt
Answer: A
Explanation: Chemical formula of water
"""


def client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def people(db):
    a, b = org('School A'), org('School B')
    return SimpleNamespace(
        a=a, b=b,
        superadmin=user('root@x.test', 'superadmin'),
        admin_a=user('admin@a.test', 'admin', a),
        admin_b=user('admin@b.test', 'admin', b),
        teacher_a=user('teacher@a.test', 'teacher', a),
        student_a=user('student@a.test', 'student', a),
    )


def make_zip(files_dict: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for name, data in files_dict.items():
            zf.writestr(name, data)
    return buf.getvalue()


# ── Batch Upload ────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_upload_batch_standalone_files(people, exam_env):
    """Test upload-batch with 2 standalone files (PDF + CSV)."""
    c = client(people.admin_a)
    pdf_bytes = make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])
    f1 = SimpleUploadedFile('test_paper.pdf', pdf_bytes, content_type='application/pdf')
    f2 = SimpleUploadedFile('test_questions.csv', SAMPLE_CSV, content_type='text/csv')

    resp = c.post(
        API + 'papers/upload-batch/',
        {
            'files': [f1, f2],
            'exam_type': 'WASSCE',
            'subject': 'Mathematics',
            'year': 2024,
        },
        format='multipart',
    )
    assert resp.status_code == 201, resp.content
    data = resp.json()
    assert 'batch_id' in data
    assert data['total_submitted'] == 2
    assert len(data['papers']) == 2
    assert len(data['errors']) == 0

    filenames = {p['filename'] for p in data['papers']}
    assert 'test_paper.pdf' in filenames
    assert 'test_questions.csv' in filenames

    # Verify both papers exist in DB and belong to School A
    paper_ids = [p['paper_id'] for p in data['papers']]
    papers_in_db = ExamPaper.objects.filter(pk__in=paper_ids)
    assert papers_in_db.count() == 2
    for p in papers_in_db:
        assert p.organization == people.a


@pytest.mark.django_db
def test_upload_batch_zip_archive(people, exam_env):
    """Test upload-batch with a ZIP containing multiple supported documents."""
    c = client(people.admin_a)
    pdf_bytes = make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])
    zip_bytes = make_zip({
        'exam1.pdf': pdf_bytes,
        'exam2.csv': SAMPLE_CSV,
        'exam3.txt': SAMPLE_TXT,
    })
    zip_file = SimpleUploadedFile('batch_archive.zip', zip_bytes, content_type='application/zip')

    resp = c.post(
        API + 'papers/upload-batch/',
        {
            'files': [zip_file],
            'exam_type': 'WASSCE',
            'subject': 'Mathematics',
            'year': 2023,
        },
        format='multipart',
    )
    assert resp.status_code == 201, resp.content
    data = resp.json()
    assert data['total_submitted'] == 1
    assert len(data['papers']) == 3
    assert len(data['errors']) == 0

    unpacked_names = {p['filename'] for p in data['papers']}
    assert unpacked_names == {'exam1.pdf', 'exam2.csv', 'exam3.txt'}


@pytest.mark.django_db
def test_upload_batch_duplicate_error_handling(people, exam_env):
    """Test error handling in upload-batch: one duplicate file reports error while valid file succeeds."""
    c = client(people.admin_a)
    pdf_bytes = make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])

    # Pre-upload the PDF to establish existing SHA256 in DB
    init_f = SimpleUploadedFile('original.pdf', pdf_bytes, content_type='application/pdf')
    init_resp = c.post(API + 'papers/', {'file': init_f, 'exam_type': 'WASSCE', 'subject': 'Mathematics'}, format='multipart')
    assert init_resp.status_code == 201

    # Now attempt a batch with the exact same PDF bytes and a fresh CSV
    dup_f = SimpleUploadedFile('duplicate.pdf', pdf_bytes, content_type='application/pdf')
    valid_f = SimpleUploadedFile('valid.csv', SAMPLE_CSV, content_type='text/csv')

    resp = c.post(
        API + 'papers/upload-batch/',
        {
            'files': [dup_f, valid_f],
            'exam_type': 'WASSCE',
            'subject': 'Mathematics',
            'year': 2024,
        },
        format='multipart',
    )
    assert resp.status_code == 201, resp.content
    data = resp.json()
    assert data['total_submitted'] == 2
    assert len(data['papers']) == 1
    assert data['papers'][0]['filename'] == 'valid.csv'
    assert len(data['errors']) == 1
    assert data['errors'][0]['filename'] == 'duplicate.pdf'
    assert data['errors'][0]['error'] == 'duplicate_paper'


# ── Stage Preview ───────────────────────────────────────────────────────


@pytest.mark.django_db
def test_stage_preview_in_memory_only(people, exam_env):
    """Test stage-preview parses document and returns question candidate list without saving to DB."""
    c = client(people.admin_a)
    q_count_before = ExamQuestion.objects.count()
    paper_count_before = ExamPaper.objects.count()

    f = SimpleUploadedFile('preview.csv', SAMPLE_CSV, content_type='text/csv')
    resp = c.post(
        API + 'papers/stage-preview/',
        {'file': f, 'exam_type': 'WASSCE', 'subject': 'Mathematics', 'year': 2024},
        format='multipart',
    )
    assert resp.status_code == 200, resp.content
    data = resp.json()

    assert data['filename'] == 'preview.csv'
    assert data['paper_meta']['exam_type'] == 'WASSCE'
    assert data['paper_meta']['subject'] == 'Mathematics'
    assert data['questions_count'] == 2
    assert len(data['questions']) == 2

    q1 = data['questions'][0]
    assert 'temp_id' in q1
    assert q1['question_number'] == 1
    assert 'What is 2 + 2?' in q1['stem']
    assert len(q1['options']) == 4
    assert q1['correct_answer'] == 'D'
    assert 'Basic arithmetic' in q1['explanation']

    # CRITICAL: Verify DB was NOT touched
    assert ExamQuestion.objects.count() == q_count_before
    assert ExamPaper.objects.count() == paper_count_before


# ── Commit Staged ───────────────────────────────────────────────────────


@pytest.mark.django_db
def test_commit_staged_saves_paper_and_questions(people, exam_env):
    """Test commit-staged writes reviewed questions and paper to the database."""
    c = client(people.admin_a)
    payload = {
        'paper_meta': {
            'exam_type': 'WASSCE',
            'subject': 'Mathematics',
            'year': 2024,
            'paper_label': 'Paper 1',
            'title': 'WASSCE 2024 Mathematics Objective',
        },
        'questions': [
            {
                'stem': 'Solve for x: 3x - 9 = 0',
                'options': [
                    {'text': '1', 'is_correct': False},
                    {'text': '2', 'is_correct': False},
                    {'text': '3', 'is_correct': True},
                    {'text': '4', 'is_correct': False},
                ],
                'question_type': 'mcq',
                'correct_answer': '3',
                'explanation': 'Add 9 and divide by 3',
                'question_number': 1,
                'is_verified': True,
            },
            {
                'stem': 'State Pythagoras theorem.',
                'options': [],
                'question_type': 'structured',
                'correct_answer': 'a^2 + b^2 = c^2',
                'explanation': 'For a right-angled triangle',
                'question_number': 2,
                'is_verified': False,
            },
        ],
    }

    resp = c.post(API + 'papers/commit-staged/', payload, format='json')
    assert resp.status_code == 201, resp.content
    data = resp.json()
    assert data['success'] is True
    assert data['created_questions'] == 2

    paper = ExamPaper.objects.get(pk=data['paper_id'])
    assert paper.organization == people.a
    assert paper.exam_type == 'WASSCE'
    assert paper.subject == 'Mathematics'
    assert paper.year == 2024

    questions = list(paper.questions.order_by('question_number'))
    assert len(questions) == 2

    q1, q2 = questions[0], questions[1]
    assert q1.question_number == 1
    assert 'Solve for x' in q1.stem
    assert q1.answer_status == ExamQuestion.ANSWER_VERIFIED
    assert q1.answer_verified_by == people.admin_a

    assert q2.question_number == 2
    assert 'Pythagoras theorem' in q2.stem
    assert q2.answer_status == ExamQuestion.ANSWER_UNVERIFIED

    # Check audit log
    assert AuditLog.objects.filter(action='EXAMBANK_COMMIT_STAGED', resource_id=str(paper.pk)).exists()


# ── History ─────────────────────────────────────────────────────────────


@pytest.mark.django_db
def test_history_returns_recent_papers_scoped(people, exam_env):
    """Test history returns recent papers in caller's scope with question counts."""
    c = client(people.admin_a)

    # Create two papers for school A and one for school B
    p1 = ExamPaper.objects.create(
        organization=people.a,
        uploaded_by=people.admin_a,
        original_filename='p1.pdf',
        file_ext='pdf',
        file_size=1024,
        exam_type='WASSCE',
        subject='Mathematics',
        year=2023,
    )
    q1 = bank_question('Q1 for P1', organization=people.a, status=ExamQuestion.STATUS_DRAFT)
    q1.paper = p1
    q1.save(update_fields=['paper'])

    q2 = bank_question('Q2 for P1', organization=people.a, status=ExamQuestion.STATUS_PUBLISHED)
    q2.paper = p1
    q2.save(update_fields=['paper'])

    p2 = ExamPaper.objects.create(
        organization=people.a,
        uploaded_by=people.admin_a,
        original_filename='p2.csv',
        file_ext='csv',
        file_size=2048,
        exam_type='BECE',
        subject='Integrated Science',
        year=2022,
    )

    # School B paper (should NOT appear for admin_a)
    ExamPaper.objects.create(
        organization=people.b,
        uploaded_by=people.admin_b,
        original_filename='p_school_b.pdf',
        file_ext='pdf',
        file_size=5000,
        exam_type='NPSE',
        subject='Quantitative',
        year=2021,
    )

    resp = c.get(API + 'papers/history/')
    assert resp.status_code == 200, resp.content
    history = resp.json()

    assert len(history) == 2
    filenames = [h['original_filename'] for h in history]
    assert 'p_school_b.pdf' not in filenames
    assert set(filenames) == {'p2.csv', 'p1.pdf'}

    p1_entry = next(h for h in history if h['original_filename'] == 'p1.pdf')
    assert p1_entry['id'] == str(p1.pk)
    assert p1_entry['file_ext'] == 'pdf'
    assert p1_entry['file_size'] == 1024
    assert p1_entry['question_counts'] == {'draft': 1, 'published': 1}
