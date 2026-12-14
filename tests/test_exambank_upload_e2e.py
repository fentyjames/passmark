"""Comprehensive End-to-End Test Suite for Exam Bank Multi-Format Upload Workstation."""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamPaper, ExamQuestion
from tests.exambank_helpers import (SAMPLE_PAGE_1, bank_question, exam_env, grant, make_pdf,  # noqa: F401
                                    org, user)

User = get_user_model()
API = '/api/v1/exam-bank/'


def client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def people(db):
    a, b = org('Alpha Secondary'), org('Beta Academy')
    return SimpleNamespace(
        a=a,
        b=b,
        superadmin=user('root@e2e.test', 'superadmin'),
        admin_a=user('admin@alpha.test', 'admin', a),
        admin_b=user('admin@beta.test', 'admin', b),
        teacher_a=user('teacher@alpha.test', 'teacher', a),
        student_a=user('student@alpha.test', 'student', a),
    )


def make_zip(files_dict: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for name, data in files_dict.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.mark.django_db
def test_e2e_zip_multi_format_upload_and_extraction(people, exam_env):
    """E2E Scenario 1: Upload a multi-format ZIP archive (CSV, TXT, PDF) and verify extraction."""
    c = client(people.admin_a)

    csv_data = (
        b"question,a,b,c,d,answer,explanation\n"
        b"What is 5 + 7?,10,11,12,13,C,Simple addition\n"
        b"What is 9 * 9?,72,81,90,99,B,Multiplication\n"
    )
    txt_data = (
        b"1. What is the SI unit of force?\n"
        b"A. Joule\n"
        b"B. Newton\n"
        b"C. Watt\n"
        b"D. Pascal\n"
        b"Answer: B\n"
        b"Explanation: Force is measured in Newtons.\n"
    )
    pdf_bytes = make_pdf([SAMPLE_PAGE_1])

    zip_bytes = make_zip({
        'maths.csv': csv_data,
        'physics.txt': txt_data,
        'biology.pdf': pdf_bytes,
    })
    zip_file = SimpleUploadedFile('curriculum_archive.zip', zip_bytes, content_type='application/zip')

    resp = c.post(
        API + 'papers/upload-batch/',
        {
            'files': [zip_file],
            'exam_type': 'WASSCE',
            'subject': 'General Science',
            'year': 2024,
        },
        format='multipart',
    )
    assert resp.status_code == 201, resp.content
    data = resp.json()

    assert 'batch_id' in data
    assert data['total_submitted'] == 1
    assert len(data['papers']) == 3
    assert len(data['errors']) == 0

    unpacked_names = {p['filename'] for p in data['papers']}
    assert unpacked_names == {'maths.csv', 'physics.txt', 'biology.pdf'}

    paper_ids = [p['paper_id'] for p in data['papers']]
    papers = list(ExamPaper.objects.filter(pk__in=paper_ids))
    assert len(papers) == 3
    for p in papers:
        assert p.organization == people.a
        assert p.status in (ExamPaper.STATUS_EXTRACTED, ExamPaper.STATUS_PROCESSING, ExamPaper.STATUS_QUEUED)


@pytest.mark.django_db
def test_e2e_staging_preview_edit_and_commit(people, exam_env):
    """E2E Scenario 2: Staging document preview, in-memory modifications, discard, and commit flow."""
    c = client(people.admin_a)

    q_count_start = ExamQuestion.objects.count()
    paper_count_start = ExamPaper.objects.count()

    # 1. Stage-preview with 3 questions
    csv_content = (
        b"question,a,b,c,d,answer,explanation\n"
        b"What is the capital of Sierra Leone?,Freetown,Bo,Kenema,Makeni,A,Capital of Sierra Leone\n"
        b"What is 10 divided by 2?,2,3,4,5,D,Arithmetic\n"
        b"Garbage test question to discard,Opt1,Opt2,Opt3,Opt4,B,Remove this\n"
    )
    preview_file = SimpleUploadedFile('science_review.csv', csv_content, content_type='text/csv')

    resp = c.post(
        API + 'papers/stage-preview/',
        {
            'file': preview_file,
            'exam_type': 'WASSCE',
            'subject': 'General Science',
            'year': 2024,
        },
        format='multipart',
    )
    assert resp.status_code == 200, resp.content
    preview_data = resp.json()
    assert preview_data['questions_count'] == 3
    staged = preview_data['questions']
    assert len(staged) == 3

    # Assert preview is strictly in-memory (no database rows persisted yet)
    assert ExamQuestion.objects.count() == q_count_start
    assert ExamPaper.objects.count() == paper_count_start

    # 2. Modify question #1 stem
    staged[0]['stem'] = 'What is the sovereign capital city of Sierra Leone?'

    # 3. Modify question #2 option answer key
    # Originally D (option 3) is correct, switch to B (option 1)
    staged[1]['options'][3]['is_correct'] = False
    staged[1]['options'][1]['is_correct'] = True
    staged[1]['correct_answer'] = 'B'

    # 4. Discard question #3
    discarded = staged.pop(2)
    assert 'Garbage test question' in discarded['stem']
    assert len(staged) == 2

    # 5. Commit staged questions
    commit_payload = {
        'paper_meta': {
            'exam_type': 'WASSCE',
            'subject': 'General Science',
            'year': 2024,
            'paper_label': 'Paper 1',
            'title': 'WASSCE 2024 General Science Reviewed',
            'filename': 'science_review.csv',
            'file_ext': 'csv',
            'source_attribution': 'WAEC Examinations Board',
        },
        'questions': staged,
    }

    commit_resp = c.post(API + 'papers/commit-staged/', commit_payload, format='json')
    assert commit_resp.status_code == 201, commit_resp.content
    commit_data = commit_resp.json()
    assert commit_data['success'] is True
    assert commit_data['created_questions'] == 2

    # 6. Verify database state matches user edits
    paper = ExamPaper.objects.get(pk=commit_data['paper_id'])
    assert paper.organization == people.a
    assert paper.exam_type == 'WASSCE'
    assert paper.subject == 'General Science'

    saved_questions = list(paper.questions.order_by('question_number'))
    assert len(saved_questions) == 2

    # Question #1 has the corrected stem in DB
    assert saved_questions[0].stem == 'What is the sovereign capital city of Sierra Leone?'

    # Question #2 has option 1 marked is_correct=True and option 3 marked False
    q2 = saved_questions[1]
    assert q2.options[1]['is_correct'] is True
    assert q2.options[3]['is_correct'] is False

    # Discarded question #3 does not exist in DB
    assert not paper.questions.filter(stem__icontains='Garbage test question').exists()

    # 7. Verify AuditLog entry
    assert AuditLog.objects.filter(
        action='EXAMBANK_COMMIT_STAGED',
        resource_id=str(paper.pk),
    ).exists()


@pytest.mark.django_db
def test_e2e_duplicate_and_corrupt_file_handling(people, exam_env):
    """E2E Scenario 3: Graceful per-file duplicate reporting and corrupt file detection."""
    c = client(people.admin_a)

    # 1. Duplicate file handling:
    # Upload an initial file to set its SHA256 in DB
    initial_csv = b"question,a,b,c,d,answer\nWhat is 1+1?,1,2,3,4,B\n"
    f_init = SimpleUploadedFile('original_unique.csv', initial_csv, content_type='text/csv')
    resp_init = c.post(
        API + 'papers/upload-batch/',
        {'files': [f_init], 'exam_type': 'WASSCE', 'subject': 'Mathematics'},
        format='multipart',
    )
    assert resp_init.status_code == 201
    assert len(resp_init.json()['papers']) == 1

    # Upload duplicate file together with a fresh valid file
    dup_file = SimpleUploadedFile('dup_copy.csv', initial_csv, content_type='text/csv')
    fresh_csv = b"question,a,b,c,d,answer\nWhat is 3+3?,3,6,9,12,B\n"
    fresh_file = SimpleUploadedFile('fresh_unique.csv', fresh_csv, content_type='text/csv')

    resp_dup = c.post(
        API + 'papers/upload-batch/',
        {'files': [dup_file, fresh_file], 'exam_type': 'WASSCE', 'subject': 'Mathematics'},
        format='multipart',
    )
    assert resp_dup.status_code == 201, resp_dup.content
    dup_data = resp_dup.json()
    assert dup_data['total_submitted'] == 2

    # Fresh file succeeded
    assert len(dup_data['papers']) == 1
    assert dup_data['papers'][0]['filename'] == 'fresh_unique.csv'

    # Duplicate file reported gracefully with per-file error code
    assert len(dup_data['errors']) == 1
    assert dup_data['errors'][0]['filename'] == 'dup_copy.csv'
    assert dup_data['errors'][0]['error'] == 'duplicate_paper'

    # 2. Corrupt file handling:
    # Corrupt zip archive submitted in batch alongside valid standalone CSV
    corrupt_zip = SimpleUploadedFile('broken.zip', b'THIS_IS_NOT_A_ZIP_HEADER', content_type='application/zip')
    valid_csv = SimpleUploadedFile('valid_extra.csv', b"question,a,b,c,d,answer\nWhat is 4+4?,4,8,12,16,B\n", content_type='text/csv')

    resp_corrupt = c.post(
        API + 'papers/upload-batch/',
        {'files': [corrupt_zip, valid_csv], 'exam_type': 'WASSCE', 'subject': 'Mathematics'},
        format='multipart',
    )
    assert resp_corrupt.status_code == 201
    corrupt_data = resp_corrupt.json()
    assert len(corrupt_data['papers']) == 1
    assert corrupt_data['papers'][0]['filename'] == 'valid_extra.csv'
    assert len(corrupt_data['errors']) == 1
    assert corrupt_data['errors'][0]['filename'] == 'broken.zip'
    assert corrupt_data['errors'][0]['error'] == 'corrupt_zip'

    # Unsupported / corrupt file in stage-preview
    bad_preview = SimpleUploadedFile('unknown.xyz', b'random binary data', content_type='application/octet-stream')
    resp_bad_preview = c.post(
        API + 'papers/stage-preview/',
        {'file': bad_preview, 'exam_type': 'WASSCE', 'subject': 'Mathematics'},
        format='multipart',
    )
    assert resp_bad_preview.status_code == 400
    assert resp_bad_preview.json().get('error_type') == 'unsupported_type'


@pytest.mark.django_db
def test_e2e_history_and_authorization(people, exam_env):
    """E2E Scenario 4: Scoped history listing with question counts and role-based access control."""
    c_admin = client(people.admin_a)
    c_student = client(people.student_a)
    c_teacher = client(people.teacher_a)
    c_anon = APIClient()

    # 1. Setup papers and questions in School A and School B
    p_a1 = ExamPaper.objects.create(
        organization=people.a,
        uploaded_by=people.admin_a,
        original_filename='a1_maths.pdf',
        file_ext='pdf',
        file_size=2048,
        exam_type='WASSCE',
        subject='Mathematics',
        year=2023,
    )
    q1 = bank_question('Q1 for A1', organization=people.a, status=ExamQuestion.STATUS_DRAFT)
    q1.paper = p_a1
    q1.save(update_fields=['paper'])
    q2 = bank_question('Q2 for A1', organization=people.a, status=ExamQuestion.STATUS_PUBLISHED)
    q2.paper = p_a1
    q2.save(update_fields=['paper'])

    p_a2 = ExamPaper.objects.create(
        organization=people.a,
        uploaded_by=people.admin_a,
        original_filename='a2_science.csv',
        file_ext='csv',
        file_size=1024,
        exam_type='BECE',
        subject='Integrated Science',
        year=2024,
    )

    # Paper for School B (must be excluded from School A history)
    ExamPaper.objects.create(
        organization=people.b,
        uploaded_by=people.admin_b,
        original_filename='b1_secret.pdf',
        file_ext='pdf',
        file_size=5000,
        exam_type='NPSE',
        subject='General',
        year=2024,
    )

    # Query history as School A Admin
    resp_hist = c_admin.get(API + 'papers/history/')
    assert resp_hist.status_code == 200, resp_hist.content
    history = resp_hist.json()

    # Verify history scoping, order, and breakdown counts
    assert len(history) == 2
    filenames = [h['original_filename'] for h in history]
    assert 'b1_secret.pdf' not in filenames
    assert filenames[0] == 'a2_science.csv'
    assert filenames[1] == 'a1_maths.pdf'

    p_a1_entry = next(h for h in history if h['id'] == str(p_a1.pk))
    assert p_a1_entry['question_counts'] == {'draft': 1, 'published': 1}
    assert p_a1_entry['file_ext'] == 'pdf'
    assert p_a1_entry['file_size'] == 2048

    p_a2_entry = next(h for h in history if h['id'] == str(p_a2.pk))
    assert p_a2_entry['question_counts'] == {}

    # 2. Authorization checks:
    sample_file = SimpleUploadedFile('test.csv', b"question,a,b,c,d,answer\nQ,1,2,3,4,A\n", content_type='text/csv')

    # Plain student receives 403 Forbidden on management endpoints
    assert c_student.get(API + 'papers/history/').status_code == 403
    assert c_student.post(API + 'papers/upload-batch/', {'files': [sample_file]}, format='multipart').status_code == 403
    assert c_student.post(API + 'papers/stage-preview/', {'file': sample_file}, format='multipart').status_code == 403
    assert c_student.post(API + 'papers/commit-staged/', {'paper_meta': {}, 'questions': []}, format='json').status_code == 403

    # Teacher without manage_exambank permission receives 403 Forbidden
    assert c_teacher.get(API + 'papers/history/').status_code == 403
    assert c_teacher.post(API + 'papers/upload-batch/', {'files': [sample_file]}, format='multipart').status_code == 403
    assert c_teacher.post(API + 'papers/stage-preview/', {'file': sample_file}, format='multipart').status_code == 403
    assert c_teacher.post(API + 'papers/commit-staged/', {'paper_meta': {}, 'questions': []}, format='json').status_code == 403

    # Anonymous user is denied
    assert c_anon.get(API + 'papers/history/').status_code in (401, 403)
    assert c_anon.post(API + 'papers/upload-batch/', {'files': [sample_file]}, format='multipart').status_code in (401, 403)

    # Teacher WITH manage_exambank permission is granted access
    teacher_managed = grant(people.teacher_a, 'manage_exambank')
    c_teacher_managed = client(teacher_managed)
    assert c_teacher_managed.get(API + 'papers/history/').status_code == 200
