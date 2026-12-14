"""
Tests for QuestionBank, Question tagging/difficulty, and Dynamic Quiz Generator.
"""
import pytest
from apps.accounts.models import Organization, User
from apps.quizzes.models import Quiz, Question

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return Organization.objects.create(name="Freetown Academy", slug="freetown-acad")


@pytest.fixture
def teacher(org):
    return User.objects.create_user(
        email="examiner@freetown.edu.sl",
        password="ValidPassword123!",
        role="teacher",
        organization=org,
    )


def test_question_bank_and_bank_questions(org, teacher):
    from apps.quizzes.models import QuestionBank, QuestionTag

    tag_bece = QuestionTag.objects.create(name="BECE Past Questions", slug="bece-past-questions")

    bank = QuestionBank.objects.create(
        organization=org,
        title="BECE Mathematics 2020-2025 Bank",
        description="Comprehensive repository of WAEC/BECE past items",
        exam_type="BECE",
        country="SL",
        subject="Mathematics",
        topic="Algebra",
        created_by=teacher,
    )
    assert str(bank) == "BECE Mathematics 2020-2025 Bank"

    # Create questions belonging to the bank (without a quiz)
    q1 = Question.objects.create(
        bank=bank,
        quiz=None,
        question_text="Solve for x: 3x - 7 = 14",
        question_type=Question.TYPE_MULTIPLE_CHOICE,
        options=[
            {"text": "x = 7", "is_correct": True},
            {"text": "x = 5", "is_correct": False},
            {"text": "x = 9", "is_correct": False},
        ],
        difficulty="easy",
        points=2.00,
    )
    q1.tags.add(tag_bece)

    q2 = Question.objects.create(
        bank=bank,
        quiz=None,
        question_text="Factorize completely: 2x^2 + 5x - 3",
        question_type=Question.TYPE_MULTIPLE_CHOICE,
        options=[
            {"text": "(2x - 1)(x + 3)", "is_correct": True},
            {"text": "(2x + 1)(x - 3)", "is_correct": False},
        ],
        difficulty="medium",
        points=3.00,
    )
    q2.tags.add(tag_bece)

    assert bank.questions.count() == 2
    assert q1.tags.count() == 1
    assert q1.difficulty == "easy"


def test_dynamic_quiz_generator_service(org, teacher):
    from apps.quizzes.models import QuestionBank, QuestionTag
    from apps.quizzes.services.generator import generate_quiz_from_bank

    bank = QuestionBank.objects.create(
        organization=org,
        title="Science General Bank",
        created_by=teacher,
    )
    tag_bio = QuestionTag.objects.create(name="Biology", slug="biology")

    # Add 5 questions to the bank
    for i in range(1, 6):
        q = Question.objects.create(
            bank=bank,
            quiz=None,
            question_text=f"Sample Question {i}",
            question_type=Question.TYPE_MULTIPLE_CHOICE,
            options=[{"text": "A", "is_correct": True}, {"text": "B", "is_correct": False}],
            difficulty="medium" if i % 2 == 0 else "easy",
            points=1.00,
        )
        if i <= 3:
            q.tags.add(tag_bio)

    # Create an empty target quiz
    quiz = Quiz.objects.create(
        title="Mid-Term Practice Test",
        quiz_type=Quiz.TYPE_PRACTICE,
    )
    assert quiz.questions.count() == 0

    # Generate 3 questions tagged 'Biology'
    cloned_count = generate_quiz_from_bank(
        target_quiz=quiz,
        bank=bank,
        tags=[tag_bio],
        count=3,
        randomize=False,
    )
    assert cloned_count == 3
    assert quiz.questions.count() == 3

    # Cloned questions must have quiz=quiz and preserve text/options
    first_q = quiz.questions.first()
    assert first_q.quiz == quiz
    assert "Sample Question" in first_q.question_text


def test_question_bank_api_and_generate_action(org, teacher):
    from rest_framework.test import APIClient
    from apps.quizzes.models import QuestionBank

    client = APIClient()
    client.force_authenticate(user=teacher)

    # 1. Create a question bank via API
    create_resp = client.post('/api/v1/question-banks/', {
        'title': 'WASSCE Physics Core Bank',
        'description': 'Mechanics, optics, and thermodynamics past items',
        'is_public': True,
    })
    assert create_resp.status_code == 201, create_resp.data
    bank_id = create_resp.data['id']
    bank = QuestionBank.objects.get(id=bank_id)

    # Populate 3 questions in bank
    for i in range(1, 4):
        Question.objects.create(
            bank=bank,
            question_text=f"Physics item {i}",
            options=[{"text": "True", "is_correct": True}],
        )

    # Create target quiz
    target_quiz = Quiz.objects.create(title="Physics Practice Exam", created_by=teacher, organization=teacher.organization)

    # 2. Call generate-quiz action
    gen_resp = client.post(f'/api/v1/question-banks/{bank_id}/generate-quiz/', {
        'target_quiz_id': str(target_quiz.id),
        'count': 2,
        'randomize': False,
    })
    assert gen_resp.status_code == 200, gen_resp.data
    assert gen_resp.data['status'] == 'success'
    assert gen_resp.data['questions_added'] == 2
    assert target_quiz.questions.count() == 2

