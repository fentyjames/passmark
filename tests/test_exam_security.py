"""Security hardening of the exam feature (2026-11-13, docs/exam_bank.md
"Security hardening"). One test per review finding, each proving the hole is
closed. The first four are the reviewer's demonstrations, inverted."""
import random
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.test import Client
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.core import runtime_config
from apps.exambank import access_views
from apps.exambank.models import (ExamAccessCode, ExamAccessGrant, ExamMock, ExamPaper, ExamPracticeAttempt,
                                  ExamQuestion, ExamSession, ExamVisitor, ExamVisitorCode, InstitutionExamPolicy)
from apps.exambank.services import access_codes, entitlements, purchases, sessions, visitors
from apps.exambank.services.sessions import SessionSpec

from .exambank_helpers import bank_question, exam_pack_plan, org, pending_order, user

API = '/api/v1/exam-bank/'


@pytest.fixture(autouse=True)
def _c():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(visitors, 'channel_available', lambda kind: True)
    monkeypatch.setattr(visitors, '_deliver', lambda kind, contact, code: sent.append((kind, contact, code)))
    return sent


def api(u=None):
    c = APIClient()
    if u is not None:
        c.force_authenticate(u)
    return c


def mkpaper(year=2019, organization=None, n=5):
    p = ExamPaper.objects.create(exam_type='WASSCE', subject='Mathematics', year=year, paper_label='Paper 1',
                                 organization=organization)
    for i in range(1, n + 1):
        q = bank_question(f'Demo item {year} {i}', year=year, organization=organization)
        ExamQuestion.objects.filter(pk=q.pk).update(paper=p, question_number=i, paper_label='Paper 1')
    return p


def verified(email, role='student', organization=None, phone='+23276999000'):
    return user(email, role, organization, phone=phone, phone_verified_at=timezone.now())


# ── H1: practice keys can't be harvested and replayed in the exam ──────

def test_h1a_answered_practice_question_is_locked(db):
    p = mkpaper()
    s = user('lock@x.test', 'student', org('Lock School'))
    d = api(s).post(API + 'sessions/', {'mode': 'practice', 'kind': 'paper', 'exam_type': 'WASSCE',
                                        'subject': 'Mathematics', 'paper_id': str(p.pk)}, format='json').json()
    k = d['items'][0]['key']
    r = api(s).patch(API + f'sessions/{d["id"]}/answers/', {'answers': {k: 0}}, format='json')
    assert r.status_code == 200 and r.json()['items'][0]['correct_index'] is not None
    for change in (1, None):
        r = api(s).patch(API + f'sessions/{d["id"]}/answers/', {'answers': {k: change}}, format='json')
        assert r.status_code == 409 and r.json()['error_type'] == 'answer_locked'
        assert r.json()['session']['answers'][k] == 0
    # resending the same answer is harmless; other questions still save
    k2 = d['items'][1]['key']
    r = api(s).patch(API + f'sessions/{d["id"]}/answers/', {'answers': {k: 0, k2: 2}}, format='json')
    assert r.status_code == 200 and ExamSession.objects.get().answers == {k: 0, k2: 2}


def test_h1b_mock_cannot_be_practised(db):
    school = org('Mock School')
    p = mkpaper(organization=school)
    teacher = user('t@m.test', 'teacher', school)
    s = user('s@m.test', 'student', school)
    mock = ExamMock.objects.create(title='Term mock', exam_type='WASSCE', subject='Mathematics', paper=p,
                                   question_count=5, organization=school, created_by=teacher, is_active=True)
    r = api(s).post(API + 'sessions/', {'mode': 'practice', 'kind': 'mock', 'mock_id': str(mock.pk)},
                    format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'mock_exam_only'
    assert not ExamSession.objects.exists()
    assert api(s).post(API + 'sessions/', {'mode': 'exam', 'kind': 'mock', 'mock_id': str(mock.pk)},
                       format='json').status_code == 201


def test_h1c_memorised_practice_indexes_do_not_score_in_the_exam(db, monkeypatch):
    """A paper can still be practised, but each sitting has its own option
    order, so the key indexes seen in practice are useless in the exam."""
    monkeypatch.setattr(sessions, '_sysrand', random.Random(20261113))
    school = org('Paper School')
    p = mkpaper(organization=school, n=8)
    s = user('p@x.test', 'student', school)
    body = {'kind': 'paper', 'exam_type': 'WASSCE', 'subject': 'Mathematics', 'paper_id': str(p.pk)}
    d = api(s).post(API + 'sessions/', dict(body, mode='practice'), format='json').json()
    r = api(s).patch(API + f'sessions/{d["id"]}/answers/', {'answers': {it['key']: 0 for it in d['items']}},
                     format='json')
    key = {it['key']: it['correct_index'] for it in r.json()['items']}
    assert len(key) == 8 and None not in key.values()
    e = api(s).post(API + 'sessions/', dict(body, mode='exam'), format='json').json()
    assert set(it['key'] for it in e['items']) == set(key)
    api(s).patch(API + f'sessions/{e["id"]}/answers/', {'answers': key}, format='json')
    result = api(s).post(API + f'sessions/{e["id"]}/submit/', {}, format='json').json()['result']
    assert result['percentage'] < 100.0
    # scoring still follows the right option: the frozen order maps back to the bank
    sess = ExamSession.objects.get(pk=e['id'])
    for it in sess.items:
        q = ExamQuestion.objects.get(pk=it['question_id'])
        original = [o['text'] for o in q.options]
        assert [original[i] for i in it['option_order']] == it['options']
        assert q.options[it['option_order'][it['correct_index']]]['is_correct']


def test_h1c_options_that_name_each_other_keep_their_order():
    items = [{'options': ['1', '2', 'All of the above', '4'], 'correct_index': 2},
             {'options': ['True', 'False'], 'correct_index': 1},
             {'options': ['w', 'x', 'y', 'z'], 'correct_index': 3}]
    sessions.shuffle_options(items, random.Random(1))
    assert items[0]['options'] == ['1', '2', 'All of the above', '4'] and items[0]['correct_index'] == 2
    assert items[1]['options'] == ['True', 'False'] and items[1]['correct_index'] == 1
    assert items[2]['options'][items[2]['correct_index']] == 'z' and sorted(items[2]['option_order']) == [0, 1, 2, 3]


# ── H2: the legacy attempts endpoint never writes an exam result ───────

def test_h2_legacy_attempts_endpoint_always_stores_practice(db):
    from apps.exambank.services.simulator import get_simulator_questions
    mkpaper()
    s = user('legacy@x.test', 'student')
    paper = get_simulator_questions('WASSCE', 'Mathematics', count=5, seed=0xbeef, user=s, source='past')
    answers = [{'id': q['id'], 'choice': next(o['text'] for o in q['options'] if o['is_correct'])} for q in paper]
    r = api(s).post(API + 'attempts/', {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 5, 'paper': '0000beef',
                                        'source': 'past', 'client_id': 'old-exam', 'mode': 'exam',
                                        'answers': answers, 'elapsed': 3}, format='json')
    assert r.status_code == 201, r.content
    assert ExamPracticeAttempt.objects.get().mode == 'practice'


# ── M1: a client seed can't replay a practice set as the exam ──────────

def test_m1_client_seed_is_ignored_in_exam_mode(db):
    s = verified('seed@x.test')
    body = {'kind': 'set', 'exam_type': 'WASSCE', 'subject': 'Mathematics', 'count': 10, 'seed': 'abc123'}
    p = api(s).post(API + 'sessions/', dict(body, mode='practice'), format='json')
    e = api(s).post(API + 'sessions/', dict(body, mode='exam'), format='json')
    assert p.status_code == 201 and e.status_code == 201, (p.content, e.content)
    assert ExamSession.objects.get(pk=p.json()['id']).seed == '00abc123'
    assert ExamSession.objects.get(pk=e.json()['id']).seed != '00abc123'


# ── M2: paper_id decides the year, not the request ─────────────────────

def test_m2_policy_years_follow_the_paper_not_the_request(db):
    school = org('Year School')
    old = mkpaper(year=2015)
    s = user('y@x.test', 'student', school)
    InstitutionExamPolicy.objects.create(organization=school, mode='unlimited', years=[2020])
    for fake in ({}, {'year': 2020}, {'year': 2020, 'exam_type': 'BECE', 'subject': 'English Language'}):
        r = api(s).post(API + 'sessions/', dict({'mode': 'exam', 'kind': 'paper', 'exam_type': 'WASSCE',
                                                 'subject': 'Mathematics', 'paper_id': str(old.pk)}, **fake),
                        format='json')
        assert r.status_code == 403 and r.json()['error_type'] == 'not_in_policy_scope', r.content
    assert not ExamSession.objects.exists()
    InstitutionExamPolicy.objects.filter(organization=school).update(years=[2015])
    r = api(s).post(API + 'sessions/', {'mode': 'exam', 'kind': 'paper', 'exam_type': 'WASSCE',
                                        'subject': 'Mathematics', 'paper_id': str(old.pk), 'year': 2020},
                    format='json')
    assert r.status_code == 201 and ExamSession.objects.get().year == 2015
    # a paper the viewer cannot see is not found
    other = mkpaper(year=2016, organization=org('Other School'))
    r = api(s).post(API + 'sessions/', {'mode': 'practice', 'kind': 'paper', 'exam_type': 'WASSCE',
                                        'subject': 'Mathematics', 'paper_id': str(other.pk)}, format='json')
    assert r.status_code == 404


# ── M3: reversed / refunded payments stop the grant ────────────────────

def test_m3_reversed_payment_revokes_the_grant(db):
    from apps.billing import services as billing_services
    runtime_config.set_overrides(None, 'exams', {'registered_free_exams': 0})
    mkpaper()
    student = user('rev@x.test', 'student')
    order = pending_order(student, exam_pack_plan(price='10.00'))
    v = user('v@x.test', 'superadmin')
    billing_services.fulfill_paid_order(order, transaction_id='OM-9', actor=v)
    spec = SessionSpec(exam_type='WASSCE', subject='Mathematics', kind='paper', year=2019, paper_label='Paper 1')
    assert entitlements.decide(student, None, spec, 'exam').source == 'payment'
    billing_services.refund_order(order, actor=v, reason='mobile money reversed')
    grant = ExamAccessGrant.objects.get()
    assert grant.revoked_at is not None and grant.attempts_left == 0
    d = entitlements.decide(student, None, spec, 'exam')
    assert not d.allowed and d.source != 'payment'
    assert AuditLog.objects.filter(action='EXAM_ACCESS_REVOKE', resource_id=str(grant.pk)).exists()


# ── M4: free-exam farming ──────────────────────────────────────────────

def test_m4a_one_mailbox_is_one_contact():
    variants = ['ada+1@gmail.com', 'A.D.A+2@googlemail.com', ' ada@GMAIL.com ', 'ａda@gmail.com']
    hashes = {visitors.contact_hash('email', visitors.parse_contact(v)[1]) for v in variants}
    assert len(hashes) == 1
    assert visitors.parse_contact('bob+shop@school.sl')[1] == 'bob@school.sl'
    assert visitors.parse_contact('b.o.b@school.sl')[1] == 'b.o.b@school.sl'      # dots matter outside Gmail
    assert visitors.parse_contact('A.D.A+2@googlemail.com')[2] == 'a•••@googlemail.com'   # masked as typed
    assert visitors.parse_contact('+232 76 123 456')[1] == '+23276123456'


def test_m4a_code_goes_to_the_typed_address(db, outbox):
    r = APIClient().post(API + 'visitors/start/', {'full_name': 'Ada', 'contact': 'Ada.B+x@gmail.com',
                                                   'consent': True}, format='json')
    assert r.status_code == 202 and outbox[-1][1] == 'ada.b+x@gmail.com'


def test_m4b_account_free_exam_needs_a_confirmed_contact(db, outbox):
    mkpaper()
    u = user('fresh@x.test', 'student')
    body = {'mode': 'exam', 'kind': 'paper', 'exam_type': 'WASSCE', 'subject': 'Mathematics', 'year': 2019,
            'paper_label': 'Paper 1'}
    r = api(u).post(API + 'sessions/', body, format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'verify_contact'
    st = api(u).get(API + 'access/status/?exam_type=WASSCE&subject=Mathematics').json()
    assert st['reason_code'] == 'verify_contact' and 'verify_contact' in st['unlock_options']
    r = api(u).post(API + 'access/verify-contact/start/', {'contact': '+232 76 555 111', 'consent': True},
                    format='json')
    assert r.status_code == 202, r.content
    bad = api(u).post(API + 'access/verify-contact/confirm/', {'contact': '+23276555111', 'code': '000000'},
                      format='json')
    assert bad.status_code == 400
    ExamVisitorCode.objects.update(attempts=0)
    r = api(u).post(API + 'access/verify-contact/confirm/', {'contact': '+23276555111', 'code': outbox[-1][2]},
                    format='json')
    assert r.status_code == 200, r.content
    v = ExamVisitor.objects.get()
    assert v.linked_user == u and not v.token_hash
    r = api(u).post(API + 'sessions/', body, format='json')
    assert r.status_code == 201 and r.json()['entitlement_source'] == 'free'
    # the same number can't open a second account's free exam
    other = user('second@x.test', 'student')
    ExamVisitorCode.objects.update(sent_at=timezone.now() - timedelta(minutes=2))
    r = api(other).post(API + 'access/verify-contact/confirm/', {'contact': '+23276555111', 'code': '123456'},
                        format='json')
    assert r.status_code == 409 and r.json()['error_type'] == 'contact_in_use'
    # ...and a visitor confirming it shares the used allowance
    c = APIClient()
    ExamVisitorCode.objects.update(sent_at=timezone.now() - timedelta(minutes=2))
    c.post(API + 'visitors/start/', {'full_name': 'Ada', 'contact': '+23276555111', 'consent': True},
           format='json')
    c.post(API + 'visitors/verify/', {'contact': '+23276555111', 'code': outbox[-1][2]}, format='json')
    assert c.post(API + 'sessions/', body, format='json').json()['error_type'] == 'free_used'


# ── L1: the signed-out study page holds no real past-paper keys ────────

def test_l1_anonymous_study_page_has_no_past_paper_questions(db):
    mkpaper()
    bank_question('AI practice stem visible', year=None, origin=ExamQuestion.ORIGIN_AI)
    c = Client()
    r = c.get('/exams/practice/?tier=WASSCE&subject=Mathematics&count=60&source=past&year=2019')
    assert r.status_code == 200
    assert 'Demo item' not in r.content.decode()
    assert 'Real past-paper questions are in the free exam' in r.content.decode()
    p = c.post('/exams/practice/paper/', {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 60,
                                          'source': 'past', 'year': 2019})
    assert p.status_code == 200
    stems = [q['question'] for q in p.json()['questions']]
    assert stems and not any(s.startswith('Demo item') for s in stems)
    # AI (and built-in / generated) practice questions stay available there
    from apps.exambank.services.practice import bank_items
    kept = [i['question'] for i in bank_items(None, 'WASSCE', 'Mathematics', exclude_authentic=True)]
    assert kept == ['AI practice stem visible']
    # signed-in sessions and the free exam still use the past papers
    assert len(bank_items(None, 'WASSCE', 'Mathematics')) == 6


# ── L2: phone linking survives spaces in stored numbers ────────────────

def test_l2_visitor_links_to_account_with_spaced_phone(db, outbox):
    u = verified('spaced@x.test', phone='+232 76 123 456')
    c = APIClient()
    c.post(API + 'visitors/start/', {'full_name': 'Ada', 'contact': '076123456', 'consent': True}, format='json')
    r = c.post(API + 'visitors/verify/', {'contact': '076123456', 'code': outbox[-1][2]}, format='json')
    assert r.status_code == 200, r.content
    assert ExamVisitor.objects.get().linked_user == u


# ── L3: counters can't pass their limit ────────────────────────────────

def test_l3_grant_and_code_counters_are_conditional(db, monkeypatch):
    mkpaper()
    s = verified('race@x.test')
    runtime_config.set_overrides(None, 'exams', {'registered_free_exams': 0})
    g = ExamAccessGrant.objects.create(user=s, source='staff', attempts_allowed=1, starts_at=timezone.now())
    spec = SessionSpec(exam_type='WASSCE', subject='Mathematics', kind='paper', year=2019, paper_label='Paper 1')
    ExamAccessGrant.objects.filter(pk=g.pk).update(attempts_used=1)      # used meanwhile
    monkeypatch.setattr(entitlements, 'first_grant', lambda *a, **k: g)  # stale decision
    monkeypatch.setattr(entitlements, 'grant_usable', lambda *a, **k: True)
    with pytest.raises(sessions.SessionError) as exc:
        sessions.start(s, spec, 'exam')
    assert exc.value.code == 'grant_used' and ExamAccessGrant.objects.get().attempts_used == 1
    assert not ExamSession.objects.exists()

    _row, plain = access_codes.create(None, max_redemptions=1)
    ExamAccessCode.objects.update(redemptions=1)
    monkeypatch.setattr(access_codes, 'status_of', lambda *a, **k: 'active')   # stale read
    r = api(user('late@x.test')).post(API + 'access/redeem/', {'code': plain}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'code_invalid'
    assert ExamAccessCode.objects.get().redemptions == 1 and not ExamAccessGrant.objects.filter(code__isnull=False)


# ── L4: preview cost, practice cap, honest privacy text ────────────────

def test_l4a_preview_is_cached_and_throttled_for_signed_in_users(db, monkeypatch):
    calls = []
    real = sessions.preview
    monkeypatch.setattr(sessions, 'preview', lambda u, spec: calls.append(1) or real(u, spec))
    q = {'exam_type': 'WASSCE', 'subject': 'Mathematics', 'count': 10, 'seed': 'aa'}
    s = user('prev@x.test')
    assert api(s).get(API + 'durations/preview/', q).status_code == 200
    assert api(s).get(API + 'durations/preview/', dict(q, seed='bb')).status_code == 200
    assert len(calls) == 1
    cache.clear()
    monkeypatch.setattr(access_views.ExamPreviewThrottle, 'THROTTLE_RATES', {'exam_preview': '2/min'})
    codes = [api(s).get(API + 'durations/preview/', q).status_code for _i in range(3)]
    assert codes == [200, 200, 429]


def test_l4b_active_practice_sittings_are_capped(db, monkeypatch):
    monkeypatch.setattr(sessions, 'MAX_ACTIVE_PRACTICE', 2)
    p = mkpaper()
    s = user('cap@x.test', 'student', org('Cap School'))
    ids = []
    for _i in range(3):
        r = api(s).post(API + 'sessions/', {'mode': 'practice', 'kind': 'paper', 'exam_type': 'WASSCE',
                                            'subject': 'Mathematics', 'paper_id': str(p.pk)}, format='json')
        ids.append(r.json()['id'])
    st = dict(ExamSession.objects.values_list('id', 'status'))
    assert sum(v == 'active' for v in st.values()) == 2
    assert st[ExamSession.objects.get(pk=ids[-1]).pk] == 'active'


def test_l4c_free_page_privacy_text_is_truthful(db):
    page = Client().get('/exams/free/').content.decode()
    assert 'outgoing text-message log' in page
    assert 'not your full phone number or email address in readable form' not in page


# ── Public mocks for the free page ─────────────────────────────────────

def test_public_mocks_endpoint_lists_only_open_platform_mocks(db):
    school = org('Private School')
    now = timezone.now()
    ok = ExamMock.objects.create(title='National mock', exam_type='WASSCE', subject='Mathematics', public=True)
    ExamMock.objects.create(title='Not public', exam_type='WASSCE', subject='Mathematics')
    ExamMock.objects.create(title='School mock', exam_type='WASSCE', subject='Mathematics', public=True,
                            organization=school)
    ExamMock.objects.create(title='Closed', exam_type='WASSCE', subject='Mathematics', public=True,
                            closes_at=now - timedelta(days=1))
    ExamMock.objects.create(title='Off', exam_type='WASSCE', subject='Mathematics', public=True, is_active=False)
    r = APIClient().get(API + 'mocks/public/')
    assert r.status_code == 200
    assert [m['id'] for m in r.json()['results']] == [str(ok.pk)]
    assert 'xf-mocks' in Client().get('/exams/free/').content.decode()
