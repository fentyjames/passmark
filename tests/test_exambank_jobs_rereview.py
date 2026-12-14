"""Exam bank background jobs (services/jobs.py), re-review of checked and
published questions, review flags, and AI provider routing (2026-11-13)."""
import io
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamBankJob, ExamPaper, ExamQuestion
from apps.exambank.serializers import publish_blockers
from apps.exambank.services import answers, jobs, pipeline

from .exambank_helpers import (SAMPLE_PAGE_1, SAMPLE_PAGE_2, bank_question, exam_env, make_pdf, org,  # noqa: F401
                               user)

API = '/api/v1/exam-bank/'


def client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def people(db):
    a, b = org('School A'), org('School B')
    return SimpleNamespace(a=a, b=b, admin_a=user('admin@a.test', 'admin', a), admin_b=user('admin@b.test', 'admin', b))


class FakeOllama:
    """Answers every question with `letter`."""

    def __init__(self, letter='A'):
        self.letter, self.timeout, self.calls = letter, 30, 0

    def chat(self, messages, model=None, temperature=None):
        self.calls += 1
        return SimpleNamespace(content='{"letter": "%s", "explanation": "e", "confidence": "high"}' % self.letter,
                               model='qwen3:8b')


def use_ollama(monkeypatch, fake):
    monkeypatch.setattr('apps.core.ai.ollama_client.get_ollama_client', lambda: fake)
    return fake


def checked(stem, organization, *, status=ExamQuestion.STATUS_PUBLISHED):
    q = bank_question(stem, organization=organization, status=status)
    q.answer_status = ExamQuestion.ANSWER_VERIFIED
    q.save()
    return q


# ── Reading a paper again is a job with progress ───────────────────────

@pytest.mark.django_db
def test_read_again_returns_a_job_with_page_progress(exam_env, people):
    paper = pipeline.create_paper(fileobj=io.BytesIO(make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])), filename='p.pdf',
                                  user=people.admin_a, organization=people.a, meta={})
    pipeline.process_paper(paper)
    r = client(people.admin_a).post(API + f'papers/{paper.pk}/reprocess/')
    assert r.status_code == 202, r.content
    job = r.json()['job']
    assert job['kind'] == 'read_paper' and job['status'] == 'succeeded' and job['percent'] == 100
    assert job['total'] == 2 and job['done'] == 2 and job['phase'] == 'done'
    assert job['result']['found'] == 4 and job['result']['duplicates'] == 4   # nothing new the second time
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED
    got = client(people.admin_a).get(API + f'jobs/{job["id"]}/').json()
    assert got['status'] == 'succeeded'
    # Another school can't see it.
    assert client(people.admin_b).get(API + f'jobs/{job["id"]}/').status_code == 404


@pytest.mark.django_db
def test_second_click_joins_the_running_read(exam_env, people):
    paper = pipeline.create_paper(fileobj=io.BytesIO(make_pdf([SAMPLE_PAGE_1])), filename='p.pdf',
                                  user=people.admin_a, organization=people.a, meta={})
    running = ExamBankJob.objects.create(kind=ExamBankJob.KIND_READ_PAPER, paper=paper, organization=people.a,
                                         created_by=people.admin_a, status=ExamBankJob.STATUS_RUNNING,
                                         heartbeat_at=timezone.now())
    r = client(people.admin_a).post(API + f'papers/{paper.pk}/reprocess/')
    assert r.status_code == 200 and r.json()['job']['id'] == str(running.pk)
    assert ExamBankJob.objects.count() == 1


@pytest.mark.django_db
def test_cancel_before_and_during_a_read_leaves_the_paper_as_it_was(exam_env, people):
    paper = pipeline.create_paper(fileobj=io.BytesIO(make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])), filename='p.pdf',
                                  user=people.admin_a, organization=people.a, meta={})
    pipeline.process_paper(paper)
    before = ExamQuestion.objects.filter(paper=paper).count()
    # Queued: cancelled at once.
    job = ExamBankJob.objects.create(kind=ExamBankJob.KIND_READ_PAPER, paper=paper, organization=people.a,
                                     created_by=people.admin_a, params={'paper_status_before': 'extracted'})
    ExamPaper.objects.filter(pk=paper.pk).update(status=ExamPaper.STATUS_QUEUED)
    body = client(people.admin_a).post(API + f'jobs/{job.pk}/cancel/').json()
    assert body['status'] == 'cancelled' and body['can_retry']
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED
    # Running: the runner stops at its next progress check.
    job2 = ExamBankJob.objects.create(kind=ExamBankJob.KIND_READ_PAPER, paper=paper, organization=people.a,
                                      created_by=people.admin_a, params={'paper_status_before': 'extracted'},
                                      cancel_requested=True)
    jobs.run(str(job2.pk))
    job2.refresh_from_db()
    paper.refresh_from_db()
    assert job2.status == 'cancelled' and paper.status == ExamPaper.STATUS_EXTRACTED
    assert ExamQuestion.objects.filter(paper=paper).count() == before


@pytest.mark.django_db
def test_a_run_whose_worker_died_is_marked_failed_and_can_be_retried(exam_env, people):
    paper = pipeline.create_paper(fileobj=io.BytesIO(make_pdf([SAMPLE_PAGE_1])), filename='p.pdf',
                                  user=people.admin_a, organization=people.a, meta={})
    ExamPaper.objects.filter(pk=paper.pk).update(status=ExamPaper.STATUS_PROCESSING)
    job = ExamBankJob.objects.create(kind=ExamBankJob.KIND_READ_PAPER, paper=paper, organization=people.a,
                                     created_by=people.admin_a, status=ExamBankJob.STATUS_RUNNING, attempt=1,
                                     heartbeat_at=timezone.now() - timezone.timedelta(hours=1),
                                     params={'paper_status_before': 'queued'})
    got = client(people.admin_a).get(API + f'jobs/{job.pk}/').json()
    assert got['status'] == 'failed' and got['error_code'] == 'worker_lost' and got['can_retry']
    r = client(people.admin_a).post(API + f'jobs/{job.pk}/retry/')
    assert r.status_code == 202 and r.json()['status'] == 'succeeded' and r.json()['attempt'] == 2
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED


# ── AI answer jobs ─────────────────────────────────────────────────────

@pytest.mark.django_db
def test_bulk_suggestions_retry_only_the_questions_left(people, monkeypatch):
    qs = [bank_question(f'Q{i}', organization=people.a, status=ExamQuestion.STATUS_DRAFT,
                        options=[{'text': f'o{i}{k}', 'is_correct': False} for k in range(4)]) for i in range(3)]

    class Flaky(FakeOllama):
        def chat(self, messages, model=None, temperature=None):
            if 'Q1' in messages[-1]['content'] and self.down:
                raise ConnectionError('down')
            return super().chat(messages, model, temperature)
    fake = use_ollama(monkeypatch, Flaky('B'))
    fake.down = True
    r = client(people.admin_a).post(API + 'questions/ai-answers/',
                                    {'ids': [str(q.pk) for q in qs], 'mode': 'suggest'}, format='json')
    job = r.json()['job']
    assert r.status_code == 202 and job['status'] == 'failed' and job['error_code'] == 'ai_unavailable'
    assert job['result']['counts']['stored'] == 2 and job['result']['counts']['failed'] == 1
    assert 'finished' not in job['result']
    fake.down, fake.calls = False, 0
    job = client(people.admin_a).post(API + f'jobs/{job["id"]}/retry/').json()
    assert job['status'] == 'succeeded' and job['result']['counts']['stored'] == 3 and fake.calls == 1
    for q in qs:
        q.refresh_from_db()
        assert q.suggested_answer['letter'] == 'B' and not any(o['is_correct'] for o in q.options)


@pytest.mark.django_db
def test_other_schools_questions_are_left_out_of_a_job(people, monkeypatch):
    use_ollama(monkeypatch, FakeOllama())
    theirs = bank_question('Theirs', organization=people.b, status=ExamQuestion.STATUS_DRAFT)
    r = client(people.admin_a).post(API + 'questions/ai-answers/', {'ids': [str(theirs.pk)], 'mode': 'suggest'},
                                    format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'nothing_selected'


@pytest.mark.django_db
def test_second_opinion_on_a_published_question_never_changes_it(people, monkeypatch):
    q = checked('Published one', people.a)          # option 0 is the key
    use_ollama(monkeypatch, FakeOllama('C'))
    job = client(people.admin_a).post(API + 'questions/ai-answers/', {'ids': [str(q.pk)], 'mode': 'audit'},
                                      format='json').json()['job']
    assert job['kind'] == 'audit_answers' and job['result']['counts']['disagree'] == 1
    q.refresh_from_db()
    assert q.status == 'published' and q.answer_status == 'verified' and q.options[0]['is_correct']
    assert q.answer_audit['letter'] == 'C' and q.answer_audit['agrees'] is False
    assert q.review_flags == ['ai_disagrees'] and q.review_history[-1]['action'] == 'audited'
    assert 'ai_disagrees' not in publish_blockers(q)          # advisory, a person decides
    # Agreeing clears it.
    use_ollama(monkeypatch, FakeOllama('A'))
    client(people.admin_a).post(API + 'questions/ai-answers/', {'ids': [str(q.pk)], 'mode': 'audit'}, format='json')
    q.refresh_from_db()
    assert q.answer_audit['agrees'] is True and q.review_flags == []


@pytest.mark.django_db
def test_online_provider_is_tried_first_and_the_local_model_is_the_fallback(people, monkeypatch):
    q = bank_question('Routed', organization=people.a, status=ExamQuestion.STATUS_DRAFT,
                      options=[{'text': f'r{k}', 'is_correct': False} for k in range(4)])
    monkeypatch.setattr(answers, 'available_providers', lambda: ['anthropic', 'ollama'])
    sent = []

    class Online:
        model = 'claude-test'

        def chat(self, messages, temperature=0.7, max_tokens=1024, stream=False):
            sent.append(messages)
            return '{"letter": "D", "confidence": "medium"}'
    monkeypatch.setattr('apps.core.ai.providers.get_provider', lambda name, cfg=None: Online())
    fake = use_ollama(monkeypatch, FakeOllama('A'))
    assert answers.suggest(q)['ok']
    q.refresh_from_db()
    assert q.suggested_answer['letter'] == 'D' and q.suggested_answer['model'] == 'anthropic:claude-test'
    assert q.suggested_answer['provider'] == 'anthropic' and fake.calls == 0
    assert '/no_think' not in sent[0][-1]['content'] and 'admin@a.test' not in str(sent)

    from apps.core.ai.providers import ProviderError

    class Down(Online):
        def chat(self, *a, **k):
            raise ProviderError('rate_limited')
    monkeypatch.setattr('apps.core.ai.providers.get_provider', lambda name, cfg=None: Down())
    assert answers.suggest(q)['ok']
    q.refresh_from_db()
    assert q.suggested_answer['provider'] == 'ollama' and fake.calls == 1


@pytest.mark.django_db
def test_unknown_or_switched_off_provider_is_refused(people):
    q = bank_question('X', organization=people.a, status=ExamQuestion.STATUS_DRAFT)
    r = client(people.admin_a).post(API + 'questions/ai-answers/',
                                    {'ids': [str(q.pk)], 'mode': 'suggest', 'provider': 'openai'}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'provider_unavailable'
    assert client(people.admin_a).get(API + 'meta/').json()['ai_providers'] == ['ollama']


def test_ai_off_switch_covers_bulk_ai_answers():
    from apps.core.middleware import _AI_WORK
    assert _AI_WORK.match('/api/v1/exam-bank/questions/ai-answers/')


# ── Re-review ──────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_reopen_sends_a_published_question_back_to_review(people):
    q = checked('Reopen me', people.a)
    c = client(people.admin_a)
    assert c.post(API + f'questions/{q.pk}/reopen-review/', {}, format='json').json()['error_type'] == 'reason_required'
    body = c.post(API + f'questions/{q.pk}/reopen-review/', {'reason': 'Marking scheme says B'}, format='json').json()
    assert body['status'] == 'draft' and body['answer_status'] == 'unverified'
    assert body['options'][0]['is_correct']                        # key kept
    assert body['review_history'][-1]['action'] == 'reopened' and body['review_history'][-1]['from_status'] == 'published'
    assert AuditLog.objects.filter(action='EXAMBANK_REREVIEW', resource_id=str(q.pk)).exists()
    # Publishing again verifies it again, by the publisher.
    assert c.post(API + f'questions/{q.pk}/publish/').json()['updated'] == [str(q.pk)]
    q.refresh_from_db()
    assert q.status == 'published' and q.answer_status == 'verified' and q.review_history[-1]['action'] == 'published'


@pytest.mark.django_db
def test_bulk_reopen(people):
    a, b = checked('One', people.a), checked('Two', people.a)
    theirs = checked('Theirs', people.b)
    r = client(people.admin_a).post(API + 'questions/bulk/', {'ids': [str(a.pk), str(b.pk), str(theirs.pk)],
                                                              'action': 'reopen', 'reason': 'Recheck'}, format='json')
    assert sorted(r.json()['updated']) == sorted([str(a.pk), str(b.pk)])
    theirs.refresh_from_db()
    assert theirs.status == 'published'


# ── Review flags ───────────────────────────────────────────────────────

@pytest.mark.django_db
def test_needs_diagram_blocks_accept_publish_and_ai_until_cleared(people, monkeypatch):
    q = bank_question('Graph one', organization=people.a, status=ExamQuestion.STATUS_PUBLISHED)
    c = client(people.admin_a)
    body = c.post(API + f'questions/{q.pk}/flags/', {'add': ['needs_diagram']}, format='json').json()
    assert body['review_flags'] == ['needs_diagram'] and body['status'] == 'draft'   # off the student pool
    assert 'needs_diagram' in body['problems']
    assert c.post(API + f'questions/{q.pk}/accept-answer/', {'option_index': 0},
                  format='json').json()['error_type'] == 'needs_diagram'
    assert c.post(API + f'questions/{q.pk}/suggest-answer/').json()['error_type'] == 'needs_diagram'
    assert c.post(API + f'questions/{q.pk}/flags/', {'remove': ['needs_diagram']},
                  format='json').json()['error_type'] == 'reason_required'
    body = c.post(API + f'questions/{q.pk}/flags/', {'remove': ['needs_diagram'], 'note': 'Cut from page 4'},
                  format='json').json()
    assert body['review_flags'] == [] and body['review_history'][-1]['removed'] == ['needs_diagram']
    assert c.get(API + 'questions/?flag=any&status=').json()['count'] == 0


@pytest.mark.django_db
def test_flag_filter(people):
    q = bank_question('Map one', organization=people.a, status=ExamQuestion.STATUS_DRAFT)
    answers.set_flags(q, None, add=['missing_map'])
    bank_question('Plain', organization=people.a, status=ExamQuestion.STATUS_DRAFT)
    c = client(people.admin_a)
    assert c.get(API + 'questions/?flag=missing_map').json()['count'] == 1
    assert c.get(API + 'questions/?flag=needs_diagram').json()['count'] == 0
    assert c.get(API + 'questions/?flag=any').json()['count'] == 1


@pytest.mark.django_db
def test_quality_flags_command(people):
    geo = bank_question('[Map: a district] What is the scale?', organization=people.a, subject='Geography',
                        status=ExamQuestion.STATUS_DRAFT)
    lit = bank_question('Lit', organization=people.a, subject='Literature in English', status=ExamQuestion.STATUS_DRAFT)
    lit.suggested_answer = {'letter': 'A', 'confidence': 'low', 'model': 'm'}
    lit.save()
    out = io.StringIO()
    call_command('exambank_quality_flags', stdout=out)
    geo.refresh_from_db()
    assert geo.review_flags == [] and 'Would flag' in out.getvalue()
    call_command('exambank_quality_flags', '--apply', stdout=io.StringIO())
    geo.refresh_from_db()
    lit.refresh_from_db()
    assert geo.review_flags == ['missing_map'] and lit.review_flags == ['uncertain_answer']
    assert 'uncertain_answer' in publish_blockers(lit)
