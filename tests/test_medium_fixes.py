"""Regression tests for the medium review batch (2026-12-15)."""
import http.server
import io
import threading
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, Organization
from apps.billing import services
from apps.billing.gateways import base as gw_base
from apps.billing.models import ExamOrder, ExamPlan, PaymentWebhookEvent
from apps.core import outbound
from apps.exambank.models import ExamAccessGrant, ExamPaper
from apps.exambank.services import entitlements
from apps.quizzes.models import Question, Quiz, QuizAttempt

from .exambank_helpers import SAMPLE_PAGE_1, exam_env, make_pdf  # noqa: F401

User = get_user_model()
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def buyer(db):
    return User.objects.create_user(email='m-buyer@passmark.test', password='pw-12345-secure', role='student')


def _plan(**kw):
    base = dict(code='m-pack', name='Pack', plan_kind=ExamPlan.KIND_PACK,
                billing_interval=ExamPlan.INTERVAL_ONE_TIME, valid_days=30, attempts_count=3,
                price=Decimal('20.00'), currency='SLE', exam_types=['WASSCE'])
    base.update(kw)
    return ExamPlan.objects.create(**base)


def _order(plan, user, **kw):
    base = dict(user=user, plan=plan, amount=plan.price, currency=plan.currency,
                gateway='monime', gateway_mode='live')
    base.update(kw)
    return ExamOrder.objects.create(**base)


def _gw(order, state, event_id='evt-m-1'):
    ev = SimpleNamespace(event_id=event_id, event_type='payment.update', checkout_id='',
                         reference=order.reference, transaction_ids=(), refetch=False,
                         payment=SimpleNamespace(state=state, amount=order.amount, currency=order.currency,
                                                 transaction_id='TX-M', subscription_id='', detail=''))
    return SimpleNamespace(verify_webhook=lambda *a, **k: {}, parse_event=lambda parsed: ev)


def _deliver(order, state, event_id='evt-m-1'):
    with patch('apps.billing.services.registry.get', return_value=_gw(order, state, event_id)), \
         patch('apps.billing.services.gateway_config.credentials', return_value={}):
        return services.process_webhook('monime', 'live', b'{}', {})


# ── Webhook retries ────────────────────────────────────────────────────────

def test_pending_then_paid_retry_of_same_event_settles_order(buyer):
    order = _order(_plan(), buyer)
    assert _deliver(order, gw_base.PENDING)['outcome'] == gw_base.PENDING
    out = _deliver(order, gw_base.PAID)  # provider retries the SAME event id once settled
    assert out.get('outcome') == 'paid', out
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_PAID and order.grant_id
    assert PaymentWebhookEvent.objects.filter(event_id='evt-m-1').count() == 1
    assert _deliver(order, gw_base.PAID).get('duplicate') is True  # terminal now


def test_refund_before_paid_blocks_later_paid_event(buyer):
    order = _order(_plan(), buyer)
    assert _deliver(order, gw_base.REFUNDED, 'evt-r')['outcome'] == 'ignored_refund_unpaid'
    order.refresh_from_db()
    assert order.status == ExamOrder.STATUS_REFUNDED
    assert _deliver(order, gw_base.PAID, 'evt-p')['outcome'] == 'ignored_refunded'
    order.refresh_from_db()
    assert order.grant_id is None


# ── Grant selection & stacking ─────────────────────────────────────────────

def test_subscription_is_used_before_pack(buyer):
    now = timezone.now()
    pack = ExamAccessGrant.objects.create(user=buyer, source='staff', attempts_allowed=5, exam_types=['WASSCE'],
                                          starts_at=now, expires_at=now + timedelta(days=10))
    sub = ExamAccessGrant.objects.create(user=buyer, source='staff', attempts_allowed=None, exam_types=['WASSCE'],
                                         starts_at=now, expires_at=now + timedelta(days=40))
    target = entitlements.target_of({'exam_type': 'WASSCE', 'subject': 'Mathematics'})
    assert entitlements.first_grant(target, user=buyer) == sub
    sub.revoked_at = now
    sub.save()
    assert entitlements.first_grant(target, user=buyer) == pack


def test_subscription_stacking_matches_scope_including_subjects(buyer):
    now = timezone.now()
    ExamAccessGrant.objects.create(user=buyer, source='staff', attempts_allowed=None, exam_types=['WASSCE'],
                                   subjects=['Physics'], starts_at=now, expires_at=now + timedelta(days=20))
    same = ExamAccessGrant.objects.create(user=buyer, source='staff', attempts_allowed=None,
                                          exam_types=['BECE', 'WASSCE'], subjects=[], starts_at=now,
                                          expires_at=now + timedelta(days=10))
    plan = _plan(code='m-sub', plan_kind=ExamPlan.KIND_SUBSCRIPTION, billing_interval=ExamPlan.INTERVAL_MONTHLY,
                 attempts_count=None, exam_types=['WASSCE', 'BECE'])
    grant = services.fulfill_paid_order(_order(plan, buyer), transaction_id='TX-S')
    # Stacks onto the same-scope grant (order-insensitive), not the Physics-only one.
    assert abs((grant.starts_at - same.expires_at).total_seconds()) < 1


# ── Manual grading ─────────────────────────────────────────────────────────

@pytest.fixture
def graded_quiz(db):
    teacher = User.objects.create_user(email='m-t@passmark.test', password='pw-12345-secure', role='teacher')
    student = User.objects.create_user(email='m-s@passmark.test', password='pw-12345-secure', role='student')
    quiz = Quiz.objects.create(title='Grading', exam_type='WASSCE', subject='Chem', quiz_type=Quiz.TYPE_GRADED,
                               created_by=teacher, is_active=True, is_published=True)
    short = Question.objects.create(quiz=quiz, question_text='Symbol of gold?', question_type=Question.TYPE_SHORT_ANSWER,
                                    correct_answer='Au', points=2, order=1)
    essay = Question.objects.create(quiz=quiz, question_text='Explain.', question_type=Question.TYPE_ESSAY,
                                    points=8, order=2)
    s_api = APIClient()
    s_api.force_authenticate(student)
    t_api = APIClient()
    t_api.force_authenticate(teacher)
    return SimpleNamespace(quiz=quiz, short=short, essay=essay, s_api=s_api, t_api=t_api)


def _grade(g, attempt_id, scores):
    return g.t_api.post(f'/api/v1/quiz-attempts/{attempt_id}/grade/', {'question_scores': scores}, format='json')


def test_grading_does_not_double_count_and_is_idempotent(graded_quiz):
    g = graded_quiz
    start = g.s_api.post(f'/api/v1/quizzes/{g.quiz.pk}/start/', {}, format='json')
    g.s_api.post(f'/api/v1/quizzes/{g.quiz.pk}/submit/', {'answers': {
        str(g.short.pk): {'answer': 'Au'}, str(g.essay.pk): {'answer': 'Because.', 'score': 8}}}, format='json')
    attempt = QuizAttempt.objects.get(pk=start.data['id'])
    assert float(attempt.score) == 2  # client-sent essay "score" ignored
    assert 'score' not in attempt.answers[str(g.essay.pk)]

    r = _grade(g, attempt.pk, {str(g.short.pk): '2.00', str(g.essay.pk): '5.00'})
    assert r.status_code == 200, r.content
    assert float(r.data['score']) == 7  # not 2 (auto) + 2 (manual) + 5
    r2 = _grade(g, attempt.pk, {str(g.essay.pk): '6.00'})
    assert float(r2.data['score']) == 8  # regrade replaces, short keeps its manual 2


def test_grading_rejects_out_of_range_and_unsubmitted(graded_quiz):
    g = graded_quiz
    start = g.s_api.post(f'/api/v1/quizzes/{g.quiz.pk}/start/', {}, format='json')
    assert _grade(g, start.data['id'], {str(g.essay.pk): '5.00'}).status_code == 400  # still in progress
    g.s_api.post(f'/api/v1/quizzes/{g.quiz.pk}/submit/', {'answers': {}}, format='json')
    for bad in ('9.00', '-1.00'):
        r = _grade(g, start.data['id'], {str(g.essay.pk): bad})
        assert r.status_code == 400 and str(g.essay.pk) in r.data['errors']


# ── Paper processing claim ─────────────────────────────────────────────────

@pytest.mark.django_db
def test_paper_task_claims_atomically(exam_env):
    from apps.exambank import tasks
    from apps.exambank.services import pipeline
    paper = pipeline.create_paper(fileobj=io.BytesIO(make_pdf([SAMPLE_PAGE_1])), filename='claim.pdf',
                                  user=None, organization=None, meta={})
    calls = []
    with patch('apps.exambank.services.pipeline.process_paper', side_effect=lambda p, **kw: calls.append(p.pk)):
        ExamPaper.objects.filter(pk=paper.pk).update(status=ExamPaper.STATUS_PROCESSING)
        tasks.process_exam_paper_task(str(paper.pk))  # someone else is running it
        assert calls == []
        ExamPaper.objects.filter(pk=paper.pk).update(status=ExamPaper.STATUS_QUEUED)
        tasks.process_exam_paper_task(str(paper.pk))
        tasks.process_exam_paper_task(str(paper.pk))  # duplicate delivery
    assert calls == [paper.pk]


# ── System config permission & audit ───────────────────────────────────────

def test_system_config_api_is_platform_only_and_audited(db):
    from apps.analytics.models import SystemConfig
    SystemConfig.objects.create(key='site_banner', value='old')
    org = Organization.objects.create(name='School Q', slug='school-q')
    org_admin = User.objects.create_user(email='m-oa@passmark.test', password='pw-12345-secure', role='admin',
                                         organization=org)
    root = User.objects.create_user(email='m-root@passmark.test', password='pw-12345-secure', role='superadmin',
                                    is_staff=True, is_superuser=True)
    api = APIClient()
    api.force_authenticate(org_admin)
    url = '/api/v1/system-config/site_banner/'
    assert api.patch(url, {'value': 'hijack'}, format='json').status_code == 403
    api.force_authenticate(root)
    r = api.patch(url, {'value': 'new'}, format='json')
    assert r.status_code == 200, r.content
    assert AuditLog.objects.filter(action='SYSTEM_CONFIG_UPDATE').exists()
    # Dotted keys are addressable.
    SystemConfig.objects.create(key='accessibility.default_font_size', value=16)
    assert api.get('/api/v1/system-config/accessibility.default_font_size/').status_code == 200


# ── Production channel layer ───────────────────────────────────────────────

def test_production_uses_redis_channel_layer():
    src = (ROOT / 'config' / 'settings' / 'production.py').read_text(encoding='utf-8')
    assert "'BACKEND': 'channels_redis.core.RedisChannelLayer'" in src


# ── SSRF: DNS pinning ──────────────────────────────────────────────────────

def _fake_dns(ip):
    return lambda host, port, *a, **k: [(2, 1, 6, '', (ip, port))]


def test_safe_request_refuses_names_resolving_to_private_addresses():
    with patch('apps.core.outbound.socket.getaddrinfo', _fake_dns('169.254.169.254')):
        with pytest.raises(outbound.OutboundBlocked) as exc:
            outbound.safe_request('GET', 'https://rebind.example.com/x')
    assert exc.value.code == 'blocked_address'


def test_safe_request_connects_to_the_vetted_address_not_a_fresh_lookup():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = self.headers.get('Host', '').encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        # 'pinned.invalid' has no DNS at all: the request can only succeed if the
        # adapter dials the pinned IP, while still sending the original Host.
        session = __import__('requests').Session()
        session.trust_env = False
        session.mount('http://', outbound._pinned_adapter('pinned.invalid', '127.0.0.1'))
        resp = session.get(f'http://pinned.invalid:{port}/', timeout=5)
        assert resp.status_code == 200
        assert resp.text == f'pinned.invalid:{port}'
    finally:
        srv.shutdown()


def test_safe_request_tls_still_verifies_the_configured_hostname():
    """The pin changes only the TCP dial; TLS SNI/cert checks use the real name."""
    import socket as socketlib

    import requests

    listener = socketlib.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    seen = {}

    class Stop(Exception):
        pass

    def fake_wrap(*a, **kw):
        seen['server_hostname'] = kw.get('server_hostname')
        seen['verify'] = kw.get('cert_reqs')
        raise Stop()

    session = requests.Session()
    session.trust_env = False
    session.mount('https://', outbound._pinned_adapter('gateway.example.com', '127.0.0.1'))
    try:
        with patch('urllib3.connection._ssl_wrap_socket_and_match_hostname', fake_wrap):
            with pytest.raises(Exception):
                session.get(f'https://gateway.example.com:{port}/', timeout=5)
    finally:
        listener.close()
    assert seen['server_hostname'] == 'gateway.example.com'
