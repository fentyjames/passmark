"""Tests for Exam Bank Final Review Pre-Commit Staging Modal & Correction Flow."""
import json
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamPaper, ExamQuestion
from tests.exambank_helpers import org, user

User = get_user_model()
API = '/api/v1/exam-bank/'


def client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def people(db):
    a = org('Final Review Academy')
    admin_u = user('admin@fra.test', 'admin', a, first_name='Admin', last_name='User')
    return SimpleNamespace(
        a=a,
        admin=admin_u,
    )


@pytest.fixture
def admin_client(db, people):
    c = Client()
    c.force_login(people.admin)
    return c


@pytest.mark.django_db
def test_final_review_modal_markup_and_accessibility(admin_client):
    """Test that /admin-tools/exam-bank/ renders the interactive final review modal."""
    resp = admin_client.get('/admin-tools/exam-bank/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')

    # Modal container with accessible attributes
    assert 'id="xb-final-review-modal"' in html
    assert 'role="dialog"' in html
    assert 'aria-modal="true"' in html
    assert 'aria-labelledby="xb-frm-title"' in html

    # Header and metrics summary
    assert 'id="xb-frm-title"' in html
    assert 'Total' in html or 'totalQuestionsCount' in html
    assert 'MCQ' in html or 'mcqCount' in html
    assert 'Theory' in html or 'theoryCount' in html
    assert 'optionErrorsCount' in html or 'Option errors' in html or 'Option error' in html

    # Filter tabs
    assert 'stagedFilter' in html
    assert 'Multiple Choice' in html or 'MCQ' in html

    # Question stem editable textarea
    assert 'x-model="q.stem"' in html

    # Options editor and correct answer toggles
    assert 'x-model="opt.text"' in html
    assert 'selectCorrectOption' in html or 'is_correct' in html
    assert 'addOption' in html
    assert 'removeOption' in html

    # Theory fields
    assert 'x-model="q.correct_answer"' in html or 'x-model="q.explanation"' in html

    # Discard actions
    assert 'discardQuestion' in html
    assert 'discardAllStaged' in html or 'Discard All' in html

    # Footer and commit button
    assert 'canCommit' in html
    assert 'commitStaged' in html


@pytest.mark.django_db
def test_staged_final_review_workflow_and_commit(people):
    """Simulate staging 5 questions, correcting #1, changing #2 key, discarding #3, and committing."""
    c = client(people.admin)

    # Simulated 5 candidate questions from extraction
    staged_questions = [
        {
            'question_number': 1,
            'stem': 'Original stem 1: What is velocity?',
            'question_type': 'mcq',
            'options': [
                {'text': 'Speed in a given direction', 'is_correct': True},
                {'text': 'Scalar speed', 'is_correct': False},
                {'text': 'Distance divided by time squared', 'is_correct': False},
                {'text': 'Acceleration per second', 'is_correct': False},
            ],
            'correct_answer': 'A',
            'explanation': 'Velocity is vector speed.',
        },
        {
            'question_number': 2,
            'stem': 'Question 2: What is the SI unit of electric current?',
            'question_type': 'mcq',
            'options': [
                {'text': 'Volt', 'is_correct': True},  # Originally wrong key at index 0
                {'text': 'Ohm', 'is_correct': False},
                {'text': 'Ampere', 'is_correct': False},  # Correct key at index 2
                {'text': 'Watt', 'is_correct': False},
            ],
            'correct_answer': 'A',
            'explanation': 'The SI unit of electric current is Ampere.',
        },
        {
            'question_number': 3,
            'stem': 'Corrupted question 3 that should be discarded',
            'question_type': 'mcq',
            'options': [
                {'text': 'Junk 1', 'is_correct': False},
                {'text': 'Junk 2', 'is_correct': False},
            ],
            'correct_answer': '',
            'explanation': '',
        },
        {
            'question_number': 4,
            'stem': 'Question 4: Describe the process of photosynthesis.',
            'question_type': 'essay',
            'options': [],
            'correct_answer': 'Light reactions and Calvin cycle producing glucose and oxygen.',
            'explanation': 'Occurs in the chloroplasts.',
        },
        {
            'question_number': 5,
            'stem': 'Question 5: Which organelle is known as the powerhouse of the cell?',
            'question_type': 'mcq',
            'options': [
                {'text': 'Ribosome', 'is_correct': False},
                {'text': 'Mitochondria', 'is_correct': True},
                {'text': 'Nucleus', 'is_correct': False},
                {'text': 'Endoplasmic Reticulum', 'is_correct': False},
            ],
            'correct_answer': 'B',
            'explanation': 'Mitochondria produce ATP through cellular respiration.',
        },
    ]

    # Reviewer edits:
    # 1. Modify question #1 stem to a corrected string
    staged_questions[0]['stem'] = 'Corrected Stem 1: What is velocity in physics?'

    # 2. Change question #2 correct option from index 0 to index 2
    staged_questions[1]['options'][0]['is_correct'] = False
    staged_questions[1]['options'][2]['is_correct'] = True
    staged_questions[1]['correct_answer'] = 'Ampere'

    # 3. Discard question #3 (index 2)
    staged_questions.pop(2)

    # Now staged_questions has 4 items
    assert len(staged_questions) == 4

    payload = {
        'paper_meta': {
            'exam_type': 'WASSCE',
            'subject': 'Physics',
            'year': 2024,
            'paper_label': 'Paper 2',
            'title': 'WASSCE 2024 Physics Core',
            'source_attribution': 'WAEC Sierra Leone',
            'filename': 'physics_2024_p2.pdf',
            'file_ext': 'pdf',
        },
        'questions': staged_questions,
    }

    resp = c.post(API + 'papers/commit-staged/', payload, format='json')
    assert resp.status_code == 201, resp.content
    data = resp.json()
    assert data['success'] is True
    assert data['created_questions'] == 4

    # Assert paper record created
    paper = ExamPaper.objects.get(pk=data['paper_id'])
    assert paper.organization == people.a
    assert paper.exam_type == 'WASSCE'
    assert paper.subject == 'Physics'
    assert paper.year == 2024
    assert paper.original_filename == 'physics_2024_p2.pdf'

    # Assert exactly 4 questions are created in ExamQuestion
    questions = list(paper.questions.order_by('question_number'))
    assert len(questions) == 4

    # Question #1 has the corrected stem in DB
    q1 = questions[0]
    assert q1.stem == 'Corrected Stem 1: What is velocity in physics?'

    # Question #2 has option 2 marked is_correct=True
    q2 = questions[1]
    assert 'electric current' in q2.stem
    assert len(q2.options) == 4
    assert q2.options[0]['is_correct'] is False
    assert q2.options[2]['is_correct'] is True
    assert q2.options[2]['text'] == 'Ampere'

    # Question #3 was discarded and not saved
    assert not paper.questions.filter(stem__icontains='Corrupted question 3').exists()

    # Question #4 (Theory) saved
    q4 = questions[2]
    assert 'photosynthesis' in q4.stem
    assert 'chloroplasts' in q4.explanation

    # Question #5 saved
    q5 = questions[3]
    assert 'powerhouse' in q5.stem

    # Assert AuditLog record created
    assert AuditLog.objects.filter(
        action='EXAMBANK_COMMIT_STAGED',
        resource_id=str(paper.pk),
    ).exists()
