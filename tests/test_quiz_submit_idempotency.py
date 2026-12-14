"""POST /quizzes/<id>/submit/ with a client_id must be idempotent, not a re-grade hole.

client_id exists so the offline outbox can replay start+submit safely. Once that attempt
is finished, a repeat submit returns the stored result: it must not apply new answers
(re-scoring after seeing results) or overwrite a teacher's manual grade.
"""
import uuid

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.quizzes.models import Question, Quiz, QuizAttempt


@pytest.fixture
def setup(db):
    student = User.objects.create_user(
        email='regrade@passmark.test', password='x', status='active', role='student')
    quiz = Quiz.objects.create(
        title='Q', exam_type='WASSCE', subject='Mathematics', quiz_type='graded',
        is_active=True, is_published=True, passing_score=50)
    question = Question.objects.create(
        quiz=quiz, question_text='2+2?', question_type='multiple_choice', order=1, points=1,
        options=[{'text': '4', 'is_correct': True}, {'text': '5', 'is_correct': False}])
    client = APIClient()
    client.force_authenticate(student)
    return student, quiz, question, client


def _start(client, quiz, cid):
    r = client.post(f'/api/v1/quizzes/{quiz.id}/start/', {'client_id': cid}, format='json')
    assert r.status_code in (200, 201), r.content
    return r


def _submit(client, quiz, cid, question, answer):
    return client.post(
        f'/api/v1/quizzes/{quiz.id}/submit/',
        {'answers': {str(question.id): {'answer': answer}}, 'client_id': cid}, format='json')


def test_in_progress_client_id_attempt_is_graded(setup):
    student, quiz, question, client = setup
    cid = str(uuid.uuid4())
    _start(client, quiz, cid)
    r = _submit(client, quiz, cid, question, '5')
    assert r.status_code == 200
    assert float(r.data['percentage']) == 0.0
    assert r.data['status'] == QuizAttempt.STATUS_COMPLETED


def test_changed_answers_after_submit_do_not_regrade(setup):
    student, quiz, question, client = setup
    cid = str(uuid.uuid4())
    _start(client, quiz, cid)
    first = _submit(client, quiz, cid, question, '5')            # wrong answer, 0%
    second = _submit(client, quiz, cid, question, '4')           # tries the right one
    assert second.status_code == 200
    assert second.data['id'] == first.data['id']
    assert float(second.data['percentage']) == 0.0
    attempt = QuizAttempt.objects.get(id=first.data['id'])
    assert attempt.answers == {str(question.id): {'answer': '5'}}
    assert float(attempt.percentage) == 0.0


def test_replaying_the_same_submit_returns_the_same_result(setup):
    student, quiz, question, client = setup
    cid = str(uuid.uuid4())
    _start(client, quiz, cid)
    first = _submit(client, quiz, cid, question, '4')
    submitted_at = QuizAttempt.objects.get(id=first.data['id']).submitted_at
    _start(client, quiz, cid)                                    # outbox replays start too
    second = _submit(client, quiz, cid, question, '4')
    assert second.data['id'] == first.data['id']
    assert float(second.data['percentage']) == 100.0
    assert QuizAttempt.objects.get(id=first.data['id']).submitted_at == submitted_at
    assert QuizAttempt.objects.filter(quiz=quiz, student=student).count() == 1


def test_teacher_grade_is_not_overwritten_by_a_resubmit(setup):
    student, quiz, question, client = setup
    cid = str(uuid.uuid4())
    _start(client, quiz, cid)
    first = _submit(client, quiz, cid, question, '5')
    QuizAttempt.objects.filter(id=first.data['id']).update(
        status=QuizAttempt.STATUS_GRADED, percentage=75, score=0.75)
    r = _submit(client, quiz, cid, question, '5')
    assert r.status_code == 200
    attempt = QuizAttempt.objects.get(id=first.data['id'])
    assert attempt.status == QuizAttempt.STATUS_GRADED
    assert float(attempt.percentage) == 75.0
