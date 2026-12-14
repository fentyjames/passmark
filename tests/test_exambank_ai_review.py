"""Tests for Exam Bank AI Question Paper Review, Publish-All, and Human Reviewer Assignment (Session 43)."""
import json
from types import SimpleNamespace

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, User
from apps.notifications.models import Notification
from apps.exambank.models import ExamBankJob, ExamQuestion
from apps.exambank.services import ai_review, jobs
from .exambank_helpers import bank_question, org, user

API = '/api/v1/exam-bank/'


def client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def people(db):
    o = org('Review Academy')
    superadmin = user('super@review.test', 'superadmin', o)
    admin = user('admin@review.test', 'admin', o)
    reviewer = user('reviewer@review.test', User.ROLE_EXAM_REVIEWER, o)
    teacher = user('teacher@review.test', 'teacher', o)
    student = user('student@review.test', 'student', o)
    return SimpleNamespace(
        org=o, superadmin=superadmin, admin=admin, reviewer=reviewer,
        teacher=teacher, student=student
    )


class MockProviderResponse:
    def __init__(self, content):
        self.content = content
        self.model = 'mock-llm'


# ── Service tests: Prompt, Parsing, Review Execution ────────────────────

def test_build_review_prompt_and_clean_data(people):
    q = bank_question('What is photosynthesis?', organization=people.org)
    prompt = ai_review.build_review_prompt(q)
    user_content = prompt[1]['content']
    assert 'What is photosynthesis?' in user_content
    assert 'WASSCE' in user_content

    raw_ai_dict = {
        "verdict": "approved",
        "confidence": "high",
        "score": 95,
        "summary": "Flawless question stem and distinct distractors.",
        "stem_critique": "Clear phrasing.",
        "answer_correctness": {
            "agrees_with_key": True,
            "suggested_letter": "A",
            "option_index": 0,
            "explanation": "Photosynthesis is accurately framed."
        },
        "distractor_quality": "strong",
        "curriculum_fit": "high",
        "flags_suggested": [],
        "suggested_action": "publish"
    }
    cleaned = ai_review.clean_review_data(q, raw_ai_dict, model='mock-llm', provider='ollama')
    assert cleaned['verdict'] == 'approved'
    assert cleaned['confidence'] == 'high'
    assert cleaned['summary'] == 'Flawless question stem and distinct distractors.'
    assert cleaned['answer_correctness']['agrees_with_key'] is True


@pytest.mark.django_db
def test_review_question_service_stores_review_and_audits(people, monkeypatch):
    q = bank_question('Which organelle produces ATP?', organization=people.org, status=ExamQuestion.STATUS_DRAFT)

    mock_json = json.dumps({
        "verdict": "approved",
        "confidence": "high",
        "score": 95,
        "summary": "Mitochondria is correctly identified.",
        "stem_critique": "Clear biology stem.",
        "answer_correctness": {
            "agrees_with_key": True,
            "suggested_letter": "A",
            "option_index": 0,
            "explanation": "ATP production occurs in mitochondria."
        },
        "distractor_quality": "strong",
        "curriculum_fit": "high",
        "flags_suggested": [],
        "suggested_action": "publish"
    })

    fake_client = SimpleNamespace(chat=lambda messages, **kw: MockProviderResponse(mock_json))
    monkeypatch.setattr('apps.core.ai.ollama_client.get_ollama_client', lambda: fake_client)

    result = ai_review.review_question(q, provider='ollama', user=people.admin)
    q.refresh_from_db()

    assert result['ok'] is True
    assert result['review']['verdict'] == 'approved'
    assert q.ai_review['verdict'] == 'approved'
    assert q.ai_review['summary'] == 'Mitochondria is correctly identified.'
    assert q.ai_review['provider'] == 'ollama'

    # Review history check
    assert any(h.get('action') == 'ai_reviewed' for h in (q.review_history or []))


# ── API: Single Question AI Review ─────────────────────────────────────

@pytest.mark.django_db
def test_single_ai_review_endpoint(people, monkeypatch):
    q = bank_question('Simplify: 5x + 3x', organization=people.org, status=ExamQuestion.STATUS_DRAFT)

    mock_json = json.dumps({
        "verdict": "approved",
        "confidence": "high",
        "score": 95,
        "summary": "Algebraic simplification is accurate.",
        "stem_critique": "Clear math prompt.",
        "answer_correctness": {
            "agrees_with_key": True,
            "suggested_letter": "A",
            "option_index": 0,
            "explanation": "5x + 3x equals 8x."
        },
        "distractor_quality": "strong",
        "curriculum_fit": "high",
        "flags_suggested": [],
        "suggested_action": "publish"
    })
    fake_client = SimpleNamespace(chat=lambda messages, **kw: MockProviderResponse(mock_json))
    monkeypatch.setattr('apps.core.ai.ollama_client.get_ollama_client', lambda: fake_client)

    c = client(people.admin)
    res = c.post(f'{API}questions/{q.id}/ai-review-single/', {'provider': 'ollama'}, format='json')
    assert res.status_code == 200
    data = res.json()
    assert data['ai_review']['verdict'] == 'approved'
    assert data['ai_review']['summary'] == 'Algebraic simplification is accurate.'

    # Forbidden for student
    c_student = client(people.student)
    res_forbidden = c_student.post(f'{API}questions/{q.id}/ai-review-single/', {'provider': 'ollama'}, format='json')
    assert res_forbidden.status_code == 403


# ── API & Job: Batch AI Review ─────────────────────────────────────────

@pytest.mark.django_db
def test_batch_ai_review_enqueues_and_runs_job(people, monkeypatch):
    q1 = bank_question('Question 1', organization=people.org, status=ExamQuestion.STATUS_DRAFT)
    q2 = bank_question('Question 2', organization=people.org, status=ExamQuestion.STATUS_DRAFT)

    mock_json = json.dumps({
        "verdict": "approved",
        "confidence": "high",
        "score": 95,
        "summary": "Looks good.",
        "stem_critique": "Stem is sound.",
        "answer_correctness": {
            "agrees_with_key": True,
            "suggested_letter": "A",
            "option_index": 0,
            "explanation": "Correct option selected."
        },
        "distractor_quality": "strong",
        "curriculum_fit": "high",
        "flags_suggested": [],
        "suggested_action": "publish"
    })
    fake_client = SimpleNamespace(chat=lambda messages, **kw: MockProviderResponse(mock_json))
    monkeypatch.setattr('apps.core.ai.ollama_client.get_ollama_client', lambda: fake_client)

    c = client(people.admin)
    res = c.post(f'{API}questions/ai-review/', {
        'mode': 'selected',
        'ids': [str(q1.id), str(q2.id)],
        'provider': 'ollama'
    }, format='json')
    assert res.status_code == 202
    data = res.json()
    assert 'job' in data
    assert data['job']['total'] == 2
    job_id = data['job']['id']

    # Run the background job runner directly to simulate execution
    monkeypatch.setattr('apps.core.runtime_config.ai_enabled', lambda: True)
    jobs.run(str(job_id))
    job = ExamBankJob.objects.get(id=job_id)
    assert job.kind == ExamBankJob.KIND_AI_REVIEW
    assert job.status == ExamBankJob.STATUS_SUCCEEDED

    q1.refresh_from_db()
    q2.refresh_from_db()
    assert q1.ai_review.get('verdict') == 'approved'
    assert q2.ai_review.get('verdict') == 'approved'


# ── API: Publish All AI-Approved Questions ─────────────────────────────

@pytest.mark.django_db
def test_publish_ai_approved_endpoint(people):
    # Question 1: AI approved, valid options, 1 correct -> should be published
    q1 = bank_question('Valid Question 1', organization=people.org, status=ExamQuestion.STATUS_DRAFT,
                       options=[{'text': 'Opt A', 'is_correct': True}, {'text': 'Opt B', 'is_correct': False}])
    q1.ai_review = {'verdict': 'approved', 'confidence': 'high'}
    q1.save()

    # Question 2: Needs correction -> should NOT be published
    q2 = bank_question('Correction Question 2', organization=people.org, status=ExamQuestion.STATUS_DRAFT,
                       options=[{'text': 'Opt A', 'is_correct': True}, {'text': 'Opt B', 'is_correct': False}])
    q2.ai_review = {'verdict': 'needs_correction'}
    q2.save()

    # Question 3: AI approved, but missing correct answer -> blocked by publish_blockers
    q3 = bank_question('Broken Question 3', organization=people.org, status=ExamQuestion.STATUS_DRAFT,
                       options=[{'text': 'Opt A', 'is_correct': False}, {'text': 'Opt B', 'is_correct': False}])
    q3.ai_review = {'verdict': 'approved'}
    q3.save()

    c = client(people.superadmin)
    res = c.post(f'{API}questions/publish-ai-approved/', {}, format='json')
    assert res.status_code == 200
    data = res.json()
    assert data['published_count'] == 1
    assert data['skipped_count'] >= 1

    q1.refresh_from_db()
    assert q1.status == ExamQuestion.STATUS_PUBLISHED

    q2.refresh_from_db()
    assert q2.status == ExamQuestion.STATUS_DRAFT

    q3.refresh_from_db()
    assert q3.status == ExamQuestion.STATUS_DRAFT

    # Audit / review history check
    assert any(h.get('action') == 'published' for h in (q1.review_history or []))
    log = AuditLog.objects.filter(action='EXAMBANK_AI_BULK_PUBLISH').first()
    assert log is not None
    assert log.user == people.superadmin


# ── API: List Reviewers & Workloads ────────────────────────────────────

@pytest.mark.django_db
def test_list_reviewers_and_assign_human_reviewer(people):
    q = bank_question('Question needing human verification', organization=people.org, status=ExamQuestion.STATUS_DRAFT)

    c = client(people.admin)
    res = c.get(f'{API}reviewers/')
    assert res.status_code == 200
    data = res.json()
    assert 'results' in data
    reviewer_ids = [r['id'] for r in data['results']]
    assert str(people.reviewer.id) in reviewer_ids
    assert str(people.teacher.id) in reviewer_ids
    assert str(people.admin.id) in reviewer_ids
    # Students should not be reviewers
    assert str(people.student.id) not in reviewer_ids

    # Assign question to reviewer
    assign_res = c.post(f'{API}questions/assign-reviewer/', {
        'ids': [str(q.id)],
        'reviewer_id': str(people.reviewer.id),
        'reason': 'Please verify anatomical diagram.'
    }, format='json')
    assert assign_res.status_code == 200
    assign_data = assign_res.json()
    assert assign_data['assigned_count'] == 1

    q.refresh_from_db()
    assert q.assigned_reviewer == people.reviewer
    assert q.assigned_at is not None
    assert ExamQuestion.FLAG_NEEDS_HUMAN_REVIEW in q.review_flags

    # Verify notification sent to assigned reviewer
    notif = Notification.objects.filter(recipient=people.reviewer).first()
    assert notif is not None
    assert 'assigned' in notif.title.lower() or 'review' in notif.title.lower()
