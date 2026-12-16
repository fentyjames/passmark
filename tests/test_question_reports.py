"""Candidates report a problem with a question they sat; reviewers triage the
reports (fixed / dismissed / unpublish back to draft) with an audit trail."""
import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt, ExamQuestion, ExamQuestionReport
from apps.exambank.services.simulator import get_simulator_questions
from apps.notifications.models import Notification

from .exambank_helpers import bank_question, org, user

CFG = {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 10, 'paper': '0000beef', 'source': 'past'}
URL = '/api/v1/exam-bank/question-reports/'


@pytest.fixture
def world(db):
    a, b = org('School A'), org('School B')
    for i in range(12):
        bank_question(f'National past {i}', year=2018, topic='Trigonometry')
    return {
        'student': user('s@a.test', 'student', a),
        'other': user('o@a.test', 'student', a),
        'reviewer': user('r@x.test', 'exam_reviewer', None),
        'teacher_b': user('t@b.test', 'teacher', b),
        'platform': user('p@x.test', 'superadmin', None, is_superuser=True, is_staff=True),
    }


def _api(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _sit(u, client_id='c-1'):
    paper = get_simulator_questions('WASSCE', 'Mathematics', count=10, seed=0xbeef, user=u, source='past')
    right = lambda q: next(o['text'] for o in q['options'] if o['is_correct'])  # noqa: E731
    answers = [{'id': q['id'], 'choice': right(q)} for q in paper[:3]]
    r = _api(u).post('/api/v1/exam-bank/attempts/', dict(CFG, client_id=client_id, answers=answers, elapsed=120),
                     format='json')
    assert r.status_code == 201, r.content
    attempt = ExamPracticeAttempt.objects.get(pk=r.json()['id'])
    return attempt, list(attempt.items.filter(question__isnull=False).order_by('position'))


def _report(u, item, reason='wrong_answer', message='Option B is right'):
    return _api(u).post(URL, {'item_id': item.pk, 'reason': reason, 'message': message}, format='json')


def test_candidate_reports_a_question_they_sat(world):
    _, items = _sit(world['student'])
    r = _report(world['student'], items[0])
    assert r.status_code == 201, r.content
    rep = ExamQuestionReport.objects.get()
    assert rep.question_id == items[0].question_id and rep.reporter == world['student']
    assert rep.status == ExamQuestionReport.STATUS_OPEN and rep.reason == 'wrong_answer'


def test_cannot_report_someone_elses_paper_or_bad_input(world):
    _, items = _sit(world['student'])
    assert _report(world['other'], items[0]).status_code == 404
    assert _report(world['student'], items[0], reason='nonsense').status_code == 400
    assert _report(world['student'], items[0], message='x' * 1001).status_code == 400
    assert not ExamQuestionReport.objects.exists()


def test_one_open_report_per_question_per_candidate(world):
    _, items = _sit(world['student'])
    assert _report(world['student'], items[0]).status_code == 201
    again = _report(world['student'], items[0])
    assert again.status_code == 200 and again.json()['already_reported'] is True
    assert ExamQuestionReport.objects.count() == 1


def test_attempt_page_offers_report_button_to_owner_only(world):
    attempt, items = _sit(world['student'])
    c = Client()
    c.force_login(world['student'])
    body = c.get(f'/exams/progress/attempts/{attempt.pk}/').content.decode()
    assert f'data-report-item="{items[0].pk}"' in body
    _report(world['student'], items[0])
    body = c.get(f'/exams/progress/attempts/{attempt.pk}/').content.decode()
    assert 'data-reported' in body


def test_reviewer_queue_groups_by_question_and_is_scoped(world):
    _, items = _sit(world['student'])
    _, items2 = _sit(world['other'], 'c-2')
    _report(world['student'], items[0])
    _report(world['other'], next(i for i in items2 if i.question_id == items[0].question_id))
    r = _api(world['reviewer']).get(URL)
    assert r.status_code == 200
    rows = r.json()['results']
    assert len(rows) == 1 and rows[0]['report_count'] == 2
    assert rows[0]['question']['stem']
    # Students cannot read the queue; a teacher from another school sees only
    # questions they could manage (national rows are visible to managers).
    assert _api(world['student']).get(URL).status_code == 403


def test_dismiss_closes_all_open_reports_and_notifies_reporters(world):
    _, items = _sit(world['student'])
    _report(world['student'], items[0])
    qid = items[0].question_id
    r = _api(world['reviewer']).post(f'{URL}resolve/', {'question_id': str(qid), 'outcome': 'dismissed',
                                                        'note': 'The key is correct.'}, format='json')
    assert r.status_code == 200, r.content
    rep = ExamQuestionReport.objects.get()
    assert rep.status == ExamQuestionReport.STATUS_DISMISSED and rep.resolved_by == world['reviewer']
    assert ExamQuestion.objects.get(pk=qid).status == ExamQuestion.STATUS_PUBLISHED
    assert Notification.objects.filter(recipient=world['student'], related_object_id=str(qid)).exists()
    assert AuditLog.objects.filter(action='EXAMBANK_QUESTION_REPORT_RESOLVE').exists()


def test_unpublish_sends_question_back_to_draft(world):
    _, items = _sit(world['student'])
    _report(world['student'], items[0])
    qid = items[0].question_id
    r = _api(world['reviewer']).post(f'{URL}resolve/', {'question_id': str(qid), 'outcome': 'unpublish'},
                                     format='json')
    assert r.status_code == 200, r.content
    q = ExamQuestion.objects.get(pk=qid)
    assert q.status == ExamQuestion.STATUS_DRAFT
    assert any(h.get('action') == 'draft' or h.get('source') == 'question_report' for h in q.review_history)
    assert ExamQuestionReport.objects.get().status == ExamQuestionReport.STATUS_FIXED


def test_students_cannot_resolve(world):
    _, items = _sit(world['student'])
    _report(world['student'], items[0])
    r = _api(world['student']).post(f'{URL}resolve/', {'question_id': str(items[0].question_id),
                                                       'outcome': 'dismissed'}, format='json')
    assert r.status_code == 403


def test_reviewer_page_renders_and_is_gated(world):
    c = Client()
    c.force_login(world['reviewer'])
    assert c.get('/admin-tools/exam-question-reports/').status_code == 200
    s = Client()
    s.force_login(world['student'])
    assert s.get('/admin-tools/exam-question-reports/').status_code in (302, 403)


def test_report_dialog_reasons_match_model_choices():
    import re
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / 'templates/exams/attempt_report.html').read_text(encoding='utf-8')
    offered = re.findall(r'name="qr_reason" value="([a-z_]+)"', html)
    assert offered == [v for v, _ in ExamQuestionReport.REASON_CHOICES]
