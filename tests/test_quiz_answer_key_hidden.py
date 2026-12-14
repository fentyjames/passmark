"""Students must not receive the answer key before they submit.

QuestionSerializer used to ship every option's `is_correct` flag (and the
`explanation`) to students via GET /quizzes/<id>/ and /quizzes/<id>/questions/.
The key now comes back only after submit, in the attempt's `review`.
"""
import uuid

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.quizzes.models import Question, Quiz


@pytest.fixture
def setup(db):
    teacher = User.objects.create_user(
        email='key-t@passmark.test', password='x', status='active', role='teacher')
    student = User.objects.create_user(
        email='key-s@passmark.test', password='x', status='active', role='student')
    quiz = Quiz.objects.create(title='Q', created_by=teacher, exam_type='WASSCE', subject='Mathematics',
                               quiz_type='graded', is_active=True, is_published=True, passing_score=50)
    q = Question.objects.create(
        quiz=quiz, question_text='2+2?', question_type='multiple_choice', order=1, points=1,
        explanation='Two and two make four.',
        options=[{'text': '4', 'is_correct': True}, {'text': '5', 'is_correct': False}])
    return teacher, student, quiz, q


def _client(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def _no_key(question_payload):
    assert 'explanation' not in question_payload
    for opt in question_payload['options']:
        assert 'is_correct' not in opt
        assert 'text' in opt


def test_student_quiz_detail_has_no_answer_key(setup):
    _, student, quiz, _ = setup
    r = _client(student).get(f'/api/v1/quizzes/{quiz.id}/')
    assert r.status_code == 200
    assert r.data['questions']
    for q in r.data['questions']:
        _no_key(q)


def test_student_question_list_and_detail_have_no_answer_key(setup):
    _, student, quiz, q = setup
    c = _client(student)
    r = c.get(f'/api/v1/quizzes/{quiz.id}/questions/')
    assert r.status_code == 200
    rows = r.data.get('results', r.data)
    assert rows
    for row in rows:
        _no_key(row)
    r = c.get(f'/api/v1/quizzes/{quiz.id}/questions/{q.id}/')
    assert r.status_code == 200
    _no_key(r.data)


def test_managing_teacher_still_sees_answer_key(setup):
    teacher, _, quiz, _ = setup
    r = _client(teacher).get(f'/api/v1/quizzes/{quiz.id}/questions/')
    rows = r.data.get('results', r.data)
    assert any(o.get('is_correct') for o in rows[0]['options'])
    assert rows[0]['explanation'] == 'Two and two make four.'


def _take(client, quiz, q, answer):
    cid = str(uuid.uuid4())
    assert client.post(f'/api/v1/quizzes/{quiz.id}/start/', {'client_id': cid},
                       format='json').status_code in (200, 201)
    return client.post(f'/api/v1/quizzes/{quiz.id}/submit/',
                       {'answers': {str(q.id): {'answer': answer}}, 'client_id': cid},
                       format='json')


def test_review_returned_after_submit(setup):
    _, student, quiz, q = setup
    r = _take(_client(student), quiz, q, '5')
    assert r.status_code == 200
    assert r.data['review'] == [{
        'question': str(q.id), 'correct_options': ['4'],
        'explanation': 'Two and two make four.'}]


def test_no_review_when_quiz_hides_correct_answers(setup):
    _, student, quiz, q = setup
    quiz.show_correct_answers = False
    quiz.save()
    r = _take(_client(student), quiz, q, '5')
    assert r.status_code == 200
    assert r.data['review'] is None


def test_in_progress_start_response_has_no_review(setup):
    _, student, quiz, _ = setup
    r = _client(student).post(f'/api/v1/quizzes/{quiz.id}/start/',
                              {'client_id': str(uuid.uuid4())}, format='json')
    assert r.data.get('review') is None
