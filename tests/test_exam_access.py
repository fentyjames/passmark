"""Exam access (slice B): visitors, access codes, grants, institution policy,
entitlements, the finance hook for purchases, and the admin endpoints'
tenant rules. Delivery of visitor codes is captured (no SMS/email sent)."""
import io
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, Organization
from apps.core import runtime_config
from apps.exambank.models import (ExamAccessCode, ExamAccessGrant, ExamPaper, ExamQuestion, ExamSession,
                                  ExamVisitor, ExamVisitorCode, InstitutionExamPolicy)
from apps.exambank.services import access_codes, entitlements, purchases, sessions, visitors
from apps.exambank.services.sessions import SessionSpec
from apps.billing.models import ExamOrder, ExamPlan
from apps.billing import services as billing_services

from .exambank_helpers import bank_question, exam_pack_plan, org, pending_order, user

API = '/api/v1/exam-bank/'
PHONE = '+23276123456'
WASSCE_MATHS = SessionSpec(exam_type='WASSCE', subject='Mathematics', kind='paper', year=2019,
                           paper_label='Paper 1')


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(visitors, 'channel_available', lambda kind: True)
    monkeypatch.setattr(visitors, '_deliver', lambda kind, contact, code: sent.append((kind, contact, code)))
    return sent


@pytest.fixture
def paper(db):
    p = ExamPaper.objects.create(exam_type='WASSCE', subject='Mathematics', year=2019, paper_label='Paper 1')
    for n in range(1, 6):
        q = bank_question(f'Access paper item {n}', year=2019)
        ExamQuestion.objects.filter(pk=q.pk).update(paper=p, question_number=n, paper_label='Paper 1')
    return p


def api(u=None):
    c = APIClient()
    if u is not None:
        c.force_authenticate(u)
    return c


def exam_body(**kw):
    d = {'mode': 'exam', 'kind': 'paper', 'exam_type': 'WASSCE', 'subject': 'Mathematics', 'year': 2019,
         'paper_label': 'Paper 1'}
    d.update(kw)
    return d


def verify(client, outbox, contact=PHONE, name='Ada Visitor'):
    # earlier codes are older than the resend cooldown (no real waiting in tests)
    ExamVisitorCode.objects.update(sent_at=timezone.now() - timedelta(minutes=2))
    r = client.post(API + 'visitors/start/', {'full_name': name, 'contact': contact, 'consent': True}, format='json')
    assert r.status_code == 202, r.content
    code = outbox[-1][2]
    r = client.post(API + 'visitors/verify/', {'contact': contact, 'code': code}, format='json')
    assert r.status_code == 200, r.content
    return r


def answer_and_submit(client, d):
    first = d['items'][0]['key']
    r = client.patch(API + f'sessions/{d["id"]}/answers/', {'answers': {first: 0}}, format='json')
    assert r.status_code == 200, r.content
    r = client.post(API + f'sessions/{d["id"]}/submit/', {}, format='json')
    assert r.status_code == 200, r.content
    return r.json()


def set_exams(**values):
    runtime_config.set_overrides(None, 'exams', values)


def no_secret_in_audit(*secrets):
    for row in AuditLog.objects.all():
        blob = str(row.request_data)
        for s in secrets:
            assert s not in blob, f'{s!r} leaked into audit row {row.action}'


# ── Visitors ───────────────────────────────────────────────────────────

def test_visitor_start_verify_sets_httponly_cookie_and_stores_only_hashes(db, outbox):
    c = APIClient()
    r = verify(c, outbox)
    cookie = r.cookies[visitors.COOKIE_NAME]
    assert cookie['httponly'] and cookie['samesite'] == 'Lax' and cookie.value
    body = r.json()['visitor']
    assert body['name'] == 'Ada Visitor' and body['free_available'] == 1 and '•' in body['contact_masked']
    v = ExamVisitor.objects.get()
    assert PHONE not in (v.contact_hash + v.contact_masked) and v.token_hash != cookie.value
    assert v.token_hash == visitors.token_hash(cookie.value) and v.verified_at and v.consent_at
    row = ExamVisitorCode.objects.get()
    assert row.consumed_at and PHONE not in (row.contact_hash + row.contact_masked + row.code_hash)
    assert c.get(API + 'visitors/me/').json()['visitor']['name'] == 'Ada Visitor'
    assert AuditLog.objects.filter(action='EXAM_VISITOR_VERIFIED').count() == 1
    no_secret_in_audit(PHONE, outbox[-1][2], cookie.value)
    # sign-out clears the token server-side too
    c.post(API + 'visitors/sign-out/')
    assert ExamVisitor.objects.get().token_hash == ''


def test_visitor_start_is_enumeration_safe_and_validates(db, outbox):
    verify(APIClient(), outbox, contact='known@example.org')
    known = APIClient().post(API + 'visitors/start/', {'full_name': 'Someone', 'contact': 'other@example.org',
                                                       'consent': True}, format='json')
    cache.clear()
    new = APIClient().post(API + 'visitors/start/', {'full_name': 'Someone', 'contact': 'brand-new@example.org',
                                                     'consent': True}, format='json')
    assert known.status_code == new.status_code == 202
    assert set(known.json()) == set(new.json())
    bad = APIClient().post(API + 'visitors/start/', {'full_name': 'X Y', 'contact': PHONE}, format='json')
    assert bad.status_code == 400 and bad.json()['error_type'] == 'consent_required'
    bad = APIClient().post(API + 'visitors/start/', {'full_name': 'X Y', 'contact': 'nope', 'consent': True},
                           format='json')
    assert bad.status_code == 400 and bad.json()['error_type'] == 'invalid_contact'
    # an unconfirmed request never renames a known visitor
    APIClient().post(API + 'visitors/start/', {'full_name': 'Impostor', 'contact': 'known@example.org',
                                               'consent': True}, format='json')
    assert ExamVisitor.objects.get(contact_kind='email').full_name == 'Ada Visitor'


def test_resend_cooldown_hourly_cap_and_wrong_code_lockout(db, outbox, monkeypatch):
    clock = {'now': timezone.now()}
    monkeypatch.setattr(visitors, '_now', lambda: clock['now'])
    c = APIClient()
    body = {'full_name': 'Ada Visitor', 'contact': PHONE, 'consent': True}
    assert c.post(API + 'visitors/start/', body, format='json').status_code == 202
    r = c.post(API + 'visitors/start/', body, format='json')
    assert r.status_code == 429 and r.json()['error_type'] == 'too_soon'
    for _i in range(2):
        clock['now'] += timedelta(seconds=61)
        assert c.post(API + 'visitors/start/', body, format='json').status_code == 202
    clock['now'] += timedelta(seconds=61)
    r = c.post(API + 'visitors/start/', body, format='json')
    assert r.status_code == 429 and r.json()['error_type'] == 'rate_limited'
    right = outbox[-1][2]
    wrong = '000000' if right != '000000' else '111111'
    for _i in range(visitors.MAX_WRONG_TRIES):
        r = c.post(API + 'visitors/verify/', {'contact': PHONE, 'code': wrong}, format='json')
        assert r.status_code == 400 and r.json()['error_type'] == 'code_invalid'
    r = c.post(API + 'visitors/verify/', {'contact': PHONE, 'code': right}, format='json')
    assert r.status_code == 429 and r.json()['error_type'] == 'code_locked'
    assert not ExamVisitor.objects.exists()


def test_visitor_gets_one_free_exam_tied_to_the_contact_not_the_cookie(db, outbox, paper):
    c = APIClient()
    verify(c, outbox)
    r = c.post(API + 'sessions/', exam_body(), format='json')
    assert r.status_code == 201, r.content
    d = r.json()
    assert d['entitlement_source'] == 'free'
    s = ExamSession.objects.get()
    assert s.visitor is not None and s.user is None and s.client_ip_hash
    # starting again while it runs resumes, it does not use a second exam
    again = c.post(API + 'sessions/', exam_body(), format='json')
    assert again.status_code == 200 and again.json()['resumed'] and again.json()['id'] == d['id']
    assert ExamVisitor.objects.get().free_exams_used == 1
    result = answer_and_submit(c, d)
    assert result['status'] == 'submitted' and result['result']['attempt_id'] is None
    r = c.post(API + 'sessions/', exam_body(), format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'free_used'
    # cleared cookies / another browser: verify the same contact again
    other = APIClient()
    verify(other, outbox)
    assert ExamVisitor.objects.count() == 1
    assert c.get(API + 'visitors/me/').json()['visitor'] is None          # old token rotated out
    r = other.post(API + 'sessions/', exam_body(), format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'free_used'
    st = other.get(API + 'access/status/?exam_type=WASSCE&subject=Mathematics').json()
    assert st['allowed'] is False and st['reason_code'] == 'free_used' and 'code' in st['unlock_options']


def test_visitor_needs_verification_and_gets_no_practice_sessions(db, outbox, paper):
    r = APIClient().post(API + 'sessions/', exam_body(), format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'visitor_not_verified'
    # Listing is harmless: an unverified visitor simply has nothing to resume.
    assert APIClient().get(API + 'sessions/').json() == {'results': []}
    c = APIClient()
    verify(c, outbox)
    r = c.post(API + 'sessions/', exam_body(mode='practice'), format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'practice_needs_sign_in'
    st = APIClient().get(API + 'access/status/').json()
    assert st['reason_code'] == 'visitor_not_verified' and 'free' in st['unlock_options']


def test_sessions_are_404_for_anyone_but_their_owner(db, outbox, paper):
    a, b = APIClient(), APIClient()
    verify(a, outbox, contact=PHONE)
    verify(b, outbox, contact='b@example.org')
    sid = a.post(API + 'sessions/', exam_body(), format='json').json()['id']
    student = user('lone@x.test', 'student', phone='+23276000111', phone_verified_at=timezone.now())
    mine = api(student).post(API + 'sessions/', exam_body(), format='json')
    assert mine.status_code == 201, mine.content
    for client, target in ((b, sid), (api(student), sid), (a, mine.json()['id']), (APIClient(), sid)):
        assert client.get(API + f'sessions/{target}/').status_code in (403, 404)
        assert client.patch(API + f'sessions/{target}/answers/', {'answers': {}}, format='json').status_code \
            in (403, 404)
        assert client.post(API + f'sessions/{target}/submit/', {}, format='json').status_code in (403, 404)
    assert b.get(API + f'sessions/{sid}/').status_code == 404
    assert b.get(API + 'sessions/').json()['results'] == []
    assert a.get(API + f'sessions/{sid}/').status_code == 200


def test_free_allowance_is_shared_between_a_user_and_their_visitor_record(db, outbox, paper):
    c = APIClient()
    verify(c, outbox, contact='shared@example.org')
    answer_and_submit(c, c.post(API + 'sessions/', exam_body(), format='json').json())
    u = user('Shared@example.org', 'student')          # org-less, same email
    d = entitlements.decide(u, None, WASSCE_MATHS, 'exam')
    assert not d.allowed and d.reason_code == 'free_used' and 'institution' in d.unlock_options
    # and the other way round: a user's free exam closes the visitor's
    # an account's free exam needs a confirmed contact (security hardening 2026-11-13)
    u2 = user('first@example.org', 'student', phone='+23276000222', phone_verified_at=timezone.now())
    r = api(u2).post(API + 'sessions/', exam_body(), format='json')
    assert r.status_code == 201 and r.json()['entitlement_source'] == 'free'
    c2 = APIClient()
    verify(c2, outbox, contact='first@example.org')
    assert ExamVisitor.objects.get(contact_kind='email', linked_user=u2)
    assert c2.post(API + 'sessions/', exam_body(), format='json').json()['error_type'] == 'free_used'


# ── Access codes ───────────────────────────────────────────────────────

def test_code_is_shown_once_single_use_and_never_logged(db, paper):
    staff = user('platform@x.test', 'admin')            # org-less admin = platform staff
    r = api(staff).post(API + 'codes/', {'label': 'Prize', 'max_redemptions': 1, 'attempts_per_redemption': 2},
                        format='json')
    assert r.status_code == 201, r.content
    plain = r.json()['code']
    assert len(plain) == 11 and r.json()['code_hint'] == plain[-3:]
    listed = api(staff).get(API + 'codes/').json()['results']
    assert 'code' not in listed[0] and listed[0]['code_hint'] == plain[-3:]
    assert ExamAccessCode.objects.get().code_hash != plain.replace('-', '')
    one, two = user('one@x.test', 'student'), user('two@x.test', 'student')
    r = api(one).post(API + 'access/redeem/', {'code': plain.lower()}, format='json')
    assert r.status_code == 201 and r.json()['grant']['attempts_allowed'] == 2
    r = api(one).post(API + 'access/redeem/', {'code': plain}, format='json')
    assert r.status_code == 409 and r.json()['error_type'] == 'code_already_used'
    r = api(two).post(API + 'access/redeem/', {'code': plain}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'code_invalid'
    refused = AuditLog.objects.get(action='EXAM_CODE_REDEEM_REFUSED')
    assert refused.request_data['reason'] == 'used_up'
    assert ExamAccessGrant.objects.count() == 1 and ExamAccessCode.objects.get().redemptions == 1
    no_secret_in_audit(plain, plain.replace('-', ''))


def test_code_expiry_revoke_organization_and_scope(db, outbox):
    a, b = org('Alpha School'), org('Beta School')
    admin_a = user('admin@a.test', 'admin', a)
    s_a, s_b = user('s@a.test', 'student', a), user('s@b.test', 'student', b)
    _row, org_code = access_codes.create(admin_a, organization=a, exam_types=['WASSCE'], subjects=['Mathematics'])
    assert api(s_b).post(API + 'access/redeem/', {'code': org_code}, format='json').json()['error_type'] == \
        'code_invalid'
    c = APIClient()
    verify(c, outbox)
    assert c.post(API + 'access/redeem/', {'code': org_code}, format='json').json()['error_type'] == 'code_invalid'
    assert api(s_a).post(API + 'access/redeem/', {'code': org_code}, format='json').status_code == 201
    # scope: the grant only covers WASSCE Mathematics
    InstitutionExamPolicy.objects.create(organization=a, mode='none')
    assert entitlements.decide(s_a, None, WASSCE_MATHS, 'exam').source == 'code'
    bece = SessionSpec(exam_type='BECE', subject='Mathematics')
    english = SessionSpec(exam_type='WASSCE', subject='English Language')
    assert not entitlements.decide(s_a, None, bece, 'exam').allowed
    assert entitlements.decide(s_a, None, english, 'exam').reason_code == 'policy_none'
    # expired and revoked codes
    exp, exp_plain = access_codes.create(admin_a, organization=None)
    ExamAccessCode.objects.filter(pk=exp.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    rev, rev_plain = access_codes.create(admin_a, organization=None)
    r = api(admin_a).post(API + f'codes/{rev.pk}/revoke/', {'reason': 'leaked'}, format='json')
    assert r.status_code == 404           # a platform code is not the institution admin's
    access_codes.revoke(user('root@x.test', 'superadmin'), rev, 'leaked')
    for plain in (exp_plain, rev_plain):
        r = api(s_b).post(API + 'access/redeem/', {'code': plain}, format='json')
        assert r.status_code == 400 and r.json()['error_type'] == 'code_invalid'
    reasons = set(AuditLog.objects.filter(action='EXAM_CODE_REDEEM_REFUSED')
                  .values_list('request_data__reason', flat=True))
    assert {'wrong_organization', 'expired', 'revoked'} <= reasons


def test_failed_code_lookups_are_throttled_per_ip(db):
    u = user('guess@x.test', 'student')
    for _i in range(access_codes.ATTEMPTS_PER_WINDOW):
        assert api(u).post(API + 'access/redeem/', {'code': 'ABCDE-FGHJK'}, format='json').status_code == 400
    r = api(u).post(API + 'access/redeem/', {'code': 'ABCDE-FGHJK'}, format='json')
    assert r.status_code == 429 and r.json()['error_type'] == 'code_throttled'


def test_grant_attempts_are_counted_at_start(db, paper):
    set_exams(registered_free_exams=0)
    u = user('coder@x.test', 'student')
    _row, plain = access_codes.create(None, attempts_per_redemption=1)
    assert api(u).post(API + 'sessions/', exam_body(), format='json').json()['error_type'] == 'free_used'
    assert api(u).post(API + 'access/redeem/', {'code': plain}, format='json').status_code == 201
    r = api(u).post(API + 'sessions/', exam_body(), format='json')
    assert r.status_code == 201 and r.json()['entitlement_source'] == 'code'
    grant = ExamAccessGrant.objects.get()
    assert grant.attempts_used == 1 and ExamSession.objects.get().grant == grant
    answer_and_submit(api(u), r.json())
    r = api(u).post(API + 'sessions/', exam_body(), format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'free_used'


# ── Purchases through PassMark billing ─────────────────────────────────

def test_payment_grant_only_after_second_person_verification(db, paper):
    set_exams(registered_free_exams=0)
    plan = exam_pack_plan(price='50.00', currency='SLE', attempts=3)
    student = user('buyer@x.test', 'student')
    r = api(student).post(API + 'access/purchase/', {}, format='json')
    assert r.status_code == 201, r.content
    body = r.json()
    # the buyer is sent to /pricing/ to choose how to pay; no order exists yet
    assert body['plan_id'] == str(plan.pk) and body['amount'] == '50.00' and body['currency'] == 'SLE'
    assert body['how_to_pay_url'] == '/pricing/' and not ExamOrder.objects.exists()
    order = pending_order(student, plan)
    again = api(student).post(API + 'access/purchase/', {}, format='json')
    assert again.status_code == 200 and again.json()['order_id'] == str(order.pk)
    billing_services.submit_manual_proof(order, user=student, payer_reference='OM-1', payer_phone='+23276111222')
    # pending verification: no access
    assert not entitlements.decide(student, None, WASSCE_MATHS, 'exam').allowed
    assert ExamAccessGrant.objects.count() == 0
    verifier = user('finance@x.test', 'superadmin')
    grant = billing_services.verify_manual_order(order, actor=verifier)
    assert grant.source == 'payment' and grant.billing_order == order and grant.user == student
    assert grant.attempts_allowed == 3
    call_command('exambank_repair_exam_grants', stdout=io.StringIO())
    assert ExamAccessGrant.objects.count() == 1
    assert AuditLog.objects.filter(action='EXAM_ACCESS_GRANT').count() == 1
    d = entitlements.decide(student, None, WASSCE_MATHS, 'exam')
    assert d.allowed and d.source == 'payment'
    # the paid order has its grant, so a later purchase starts afresh at /pricing/
    third = api(student).post(API + 'access/purchase/', {}, format='json')
    assert third.status_code == 201 and 'order_id' not in third.json()


def test_grant_is_recreated_if_the_billing_hook_failed(db):
    student = user('late@x.test', 'student')
    order = pending_order(student, exam_pack_plan(price='10.00'))
    ExamOrder.objects.filter(pk=order.pk).update(status=ExamOrder.STATUS_PAID, paid_at=timezone.now())
    assert not ExamAccessGrant.objects.exists()
    st = api(student).get(API + 'access/status/').json()    # repairs on read
    assert ExamAccessGrant.objects.filter(billing_order=order).count() == 1
    assert st['grants'] and st['grants'][0]['source'] == 'payment'


def test_purchase_is_off_while_no_plan_is_for_sale(db):
    exam_pack_plan(price='10.00').__class__.objects.update(is_active=False)
    r = api(user('p@x.test', 'student')).post(API + 'access/purchase/', {}, format='json')
    assert r.status_code == 409 and r.json()['error_type'] == 'purchase_off'
    assert APIClient().post(API + 'access/purchase/', {}, format='json').status_code in (401, 403)


# ── Institution policy ─────────────────────────────────────────────────

def test_institution_policy_rules(db, paper, monkeypatch):
    school = org('Delta School')
    s = user('d@x.test', 'student', school)
    teacher = user('t@x.test', 'teacher', school)
    assert entitlements.decide(teacher, None, WASSCE_MATHS, 'exam').source == 'staff'
    assert entitlements.decide(s, None, WASSCE_MATHS, 'practice').source == 'practice'
    assert entitlements.decide(s, None, WASSCE_MATHS, 'exam').source == 'institution'   # no row: default
    set_exams(institution_default='none')
    assert entitlements.decide(s, None, WASSCE_MATHS, 'exam').reason_code == 'policy_none'
    pol = InstitutionExamPolicy.objects.create(organization=school, mode='unlimited')
    assert entitlements.decide(s, None, WASSCE_MATHS, 'exam').source == 'institution'
    today = timezone.localdate()
    InstitutionExamPolicy.objects.filter(pk=pol.pk).update(valid_until=today - timedelta(days=1))
    assert entitlements.decide(s, None, WASSCE_MATHS, 'exam').reason_code == 'policy_expired'
    InstitutionExamPolicy.objects.filter(pk=pol.pk).update(valid_until=None, exam_types=['BECE'])
    assert entitlements.decide(s, None, WASSCE_MATHS, 'exam').reason_code == 'not_in_policy_scope'
    InstitutionExamPolicy.objects.filter(pk=pol.pk).update(exam_types=[], years=[2020])
    assert entitlements.decide(s, None, WASSCE_MATHS, 'exam').reason_code == 'not_in_policy_scope'
    InstitutionExamPolicy.objects.filter(pk=pol.pk).update(years=[2019], mode='limited', attempts_per_period=1,
                                                           period='month')
    session, resumed = sessions.start(s, WASSCE_MATHS, 'exam')
    assert not resumed and session.entitlement_source == 'institution'
    assert entitlements.decide(s, None, WASSCE_MATHS, 'exam').reason_code == 'policy_exhausted'
    # the running exam still resumes
    assert sessions.start(s, WASSCE_MATHS, 'exam') == (session, True)
    InstitutionExamPolicy.objects.filter(pk=pol.pk).update(mode='none')
    assert entitlements.decide(s, None, WASSCE_MATHS, 'exam').reason_code == 'policy_none'
    # a teacher's personal workspace without a row is not a school: free allowance
    ws = Organization.objects.create(name='Indie', slug='indie', institution_type='independent')
    solo = user('solo@x.test', 'student', ws, phone='+23276000333', phone_verified_at=timezone.now())
    assert entitlements.decide(solo, None, WASSCE_MATHS, 'exam').source == 'free'


def test_limited_policy_cannot_be_overspent_by_a_race(db, paper):
    school = org('Echo School')
    s = user('e@x.test', 'student', school)
    InstitutionExamPolicy.objects.create(organization=school, mode='limited', attempts_per_period=1, period='total')
    decision = entitlements.decide(s, None, WASSCE_MATHS, 'exam')
    first, _r = sessions.start(s, WASSCE_MATHS, 'exam')
    sessions.submit(first, ExamSession.REASON_TIME_UP)
    # a second start that decided before the first one was counted is refused in consume()
    from django.db import transaction
    with pytest.raises(sessions.SessionError) as exc:
        with transaction.atomic():
            extra = ExamSession.objects.create(user=s, mode='exam', exam_type='WASSCE', subject='Mathematics',
                                               started_at=timezone.now(), entitlement_source='institution',
                                               organization=school)
            entitlements.consume(decision, extra)
    assert exc.value.code == 'policy_exhausted'
    assert ExamSession.objects.filter(user=s).count() == 1


# ── Admin endpoints: tenant isolation ──────────────────────────────────

def test_admin_endpoints_are_tenant_scoped(db, outbox, paper):
    a, b = org('Foxtrot School'), org('Golf School')
    admin_a, admin_b = user('adm@a.test', 'admin', a), user('adm@b.test', 'admin', b)
    platform = user('root@x.test', 'superadmin')
    # policy: org forced to the admin's own
    r = api(admin_a).post(API + 'policies/', {'organization': str(b.pk), 'mode': 'limited',
                                              'attempts_per_period': 2, 'period': 'week'}, format='json')
    assert r.status_code == 201, r.content
    pol_a = InstitutionExamPolicy.objects.get()
    assert pol_a.organization == a
    pol_b = InstitutionExamPolicy.objects.create(organization=b, mode='none')
    assert [p['id'] for p in api(admin_a).get(API + 'policies/').json()['results']] == [str(pol_a.pk)]
    assert api(admin_a).get(API + f'policies/{pol_b.pk}/').status_code == 404
    assert api(admin_a).patch(API + f'policies/{pol_b.pk}/', {'mode': 'unlimited'}, format='json').status_code == 404
    assert api(admin_a).delete(API + f'policies/{pol_b.pk}/').status_code == 404
    assert api(platform).get(API + 'policies/').json()['count'] == 2
    assert AuditLog.objects.filter(action='EXAM_POLICY_CHANGE').count() == 1
    # codes
    r = api(admin_a).post(API + 'codes/', {'organization': str(b.pk), 'label': 'A'}, format='json')
    assert r.status_code == 201 and ExamAccessCode.objects.get(pk=r.json()['id']).organization == a
    code_b, _p = access_codes.create(admin_b, organization=b)
    assert [c['id'] for c in api(admin_a).get(API + 'codes/').json()['results']] == [r.json()['id']]
    assert api(admin_a).post(API + f'codes/{code_b.pk}/revoke/', {'reason': 'x'}, format='json').status_code == 404
    rv = api(admin_a).post(API + f'codes/{r.json()["id"]}/revoke/', {'reason': 'not needed'}, format='json')
    assert rv.status_code == 200 and rv.json()['status'] == 'revoked'
    # mocks: org forced, no public mocks for an institution
    m = api(admin_a).post(API + 'mocks/', {'title': 'Mock 1', 'exam_type': 'WASSCE', 'subject': 'Mathematics',
                                           'question_count': 5, 'organization': str(b.pk)}, format='json')
    assert m.status_code == 201 and m.json()['organization'] == str(a.pk)
    pub = api(admin_a).post(API + 'mocks/', {'title': 'Pub', 'exam_type': 'WASSCE', 'subject': 'Mathematics',
                                             'question_count': 5, 'public': True}, format='json')
    assert pub.status_code == 400
    assert api(admin_b).get(API + 'mocks/').json()['count'] == 0
    assert api(admin_b).get(API + f'mocks/{m.json()["id"]}/').status_code == 404
    # reports: own organisation only; visitors only for platform staff
    sa, sb = user('s@a.test', 'student', a), user('s@b.test', 'student', b)
    InstitutionExamPolicy.objects.filter(organization=b).update(mode='unlimited')
    sessions.start(sa, WASSCE_MATHS, 'exam')
    sessions.start(sb, WASSCE_MATHS, 'exam')
    c = APIClient()
    verify(c, outbox)
    c.post(API + 'sessions/', exam_body(), format='json')
    ra = api(admin_a).get(API + 'exam-reports/summary/').json()
    assert ra['total'] == 1 and ra['scope'] == 'institution' and 'visitors' not in ra
    rp = api(platform).get(API + 'exam-reports/summary/').json()
    assert rp['total'] == 3 and rp['visitors']['sessions'] == 1
    # students and teachers have no admin access
    assert api(sa).get(API + 'policies/').status_code == 403
    assert api(sa).get(API + 'exam-reports/summary/').status_code == 403


def test_durations_are_platform_managed_and_need_approval(db):
    inst_admin = user('adm@h.test', 'admin', org('Hotel School'))
    platform = user('root@x.test', 'superadmin')
    body = {'exam_type': 'WASSCE', 'subject': 'Mathematics', 'paper_label': 'Paper 1', 'minutes': 90,
            'basis': 'official'}
    assert api(inst_admin).post(API + 'durations/', dict(body, source='x'), format='json').status_code == 403
    r = api(platform).post(API + 'durations/', body, format='json')
    assert r.status_code == 400 and 'source' in r.json().get('field_errors', r.json())
    r = api(platform).post(API + 'durations/', dict(body, source='Printed on the WAEC paper'), format='json')
    assert r.status_code == 201 and r.json()['approved_at'] is None
    ok = api(platform).post(API + f'durations/{r.json()["id"]}/approve/')
    assert ok.status_code == 200 and ok.json()['is_approved'] and ok.json()['approved_by'] == str(platform.pk)
    edited = api(platform).patch(API + f'durations/{r.json()["id"]}/', {'minutes': 100}, format='json')
    assert edited.status_code == 200 and edited.json()['approved_at'] is None
