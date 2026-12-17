"""Retake after a failed timed exam (services/retake.py).

Offered only when the closed sitting is the caller's own timed exam, graded
F9 (fail), and their access comes from a usable grant (subscription /
payment, redeemed code, school seat) — never the free trial. A retake is a
fresh set with the same settings and uses one attempt like any start."""
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.exambank.models import ExamAccessGrant, ExamSession
from apps.exambank.services import sessions

from .exambank_helpers import user
from .test_exam_sessions import API, api, clock, shown_index, start, world  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def solo(world):
    """Students with no school (no institution policy): access comes from
    their own grants or the free trial."""
    from apps.accounts.models import User

    def lone(email):
        u = user(email)
        User.objects.filter(pk=u.pk).update(organization=None)
        return User.objects.get(pk=u.pk)
    world.student, world.classmate = lone('solo@retake.test'), lone('other@retake.test')
    return world


def code_grant(u, attempts=3, **kw):
    return ExamAccessGrant.objects.create(user=u, source=ExamAccessGrant.SOURCE_CODE, attempts_allowed=attempts,
                                          starts_at=timezone.now() - timedelta(days=1), **kw)


def sit(w, *, right=False, mode='exam', **body):
    """Start a 5-question set, answer one question, submit."""
    c = api(w.student)
    d0 = start(w.student, kind='set', count=5, mode=mode, **body).json()
    q = next(q for q in w.qs if any(i['key'] == f'xb-{q.pk}' for i in d0['items']))
    c.patch(API + f"sessions/{d0['id']}/answers/", {'answers': {f'xb-{q.pk}': shown_index(d0, q, right=right)}},
            format='json')
    return c.post(API + f"sessions/{d0['id']}/submit/").json()


def test_offer_after_fail_with_code_grant(solo, clock):
    g = code_grant(solo.student, attempts=3)
    d = sit(solo)
    assert d['result']['grade'] == 'F9' and d['entitlement_source'] == 'code'
    assert d['result']['retake'] == {'attempts_left': 2, 'expires_at': None}
    g.refresh_from_db()
    assert g.attempts_used == 1


def test_no_offer_when_passed(solo, clock):
    code_grant(solo.student)
    c = api(solo.student)
    d0 = start(solo.student, kind='set', count=5).json()
    by_key = {f'xb-{q.pk}': shown_index(d0, q) for q in solo.qs}
    c.patch(API + f"sessions/{d0['id']}/answers/", {'answers': by_key}, format='json')
    d = c.post(API + f"sessions/{d0['id']}/submit/").json()
    assert d['result']['grade'] != 'F9' and d['result']['retake'] is None


def test_no_offer_on_free_trial(solo, clock):
    from apps.accounts.models import User
    User.objects.filter(pk=solo.student.pk).update(phone='+23270000001', phone_verified_at=timezone.now())
    solo.student = User.objects.get(pk=solo.student.pk)
    d = sit(solo)
    assert d['entitlement_source'] == 'free' and d['result']['grade'] == 'F9'
    assert d['result']['retake'] is None


def test_no_offer_when_attempts_used_up(solo, clock):
    code_grant(solo.student, attempts=1)
    d = sit(solo)
    assert d['result']['grade'] == 'F9' and d['result']['retake'] is None


def test_unlimited_subscription_offer(solo, clock):
    ends = timezone.now() + timedelta(days=30)
    ExamAccessGrant.objects.create(user=solo.student, source=ExamAccessGrant.SOURCE_PAYMENT, attempts_allowed=None,
                                   starts_at=timezone.now() - timedelta(days=1), expires_at=ends)
    d = sit(solo)
    assert d['result']['retake']['attempts_left'] is None
    assert d['result']['retake']['expires_at'] is not None


def test_no_offer_for_practice(solo, clock):
    code_grant(solo.student)
    d = sit(solo, mode='practice')
    assert d['result']['retake'] is None


def test_retake_starts_fresh_set_same_settings(solo, clock):
    g = code_grant(solo.student, attempts=3)
    d = sit(solo)
    r = api(solo.student).post(API + f"sessions/{d['id']}/retake/")
    assert r.status_code == 201
    n = r.json()
    assert n['id'] != d['id'] and n['status'] == 'active' and n['mode'] == 'exam'
    assert (n['exam_type'], n['subject'], n['kind'], n['total']) == ('WASSCE', 'Mathematics', 'set', 5)
    g.refresh_from_db()
    assert g.attempts_used == 2
    old, new = ExamSession.objects.get(pk=d['id']), ExamSession.objects.get(pk=n['id'])
    assert old.seed != new.seed        # a fresh draw, not the same paper replayed


def test_retake_refused_when_passed(solo, clock):
    code_grant(solo.student)
    c = api(solo.student)
    d0 = start(solo.student, kind='set', count=5).json()
    c.patch(API + f"sessions/{d0['id']}/answers/",
            {'answers': {f'xb-{q.pk}': shown_index(d0, q) for q in solo.qs}}, format='json')
    c.post(API + f"sessions/{d0['id']}/submit/")
    r = c.post(API + f"sessions/{d0['id']}/retake/")
    assert r.status_code == 403 and r.json()['error_type'] == 'retake_not_allowed'


def test_retake_refused_after_grant_expires(solo, clock):
    g = code_grant(solo.student)
    d = sit(solo)
    ExamAccessGrant.objects.filter(pk=g.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    assert sessions.state(ExamSession.objects.get(pk=d['id']))['result']['retake'] is None
    r = api(solo.student).post(API + f"sessions/{d['id']}/retake/")
    assert r.status_code == 403 and r.json()['error_type'] == 'retake_not_allowed'


def test_retake_of_active_session_refused(solo, clock):
    code_grant(solo.student)
    d0 = start(solo.student, kind='set', count=5).json()
    r = api(solo.student).post(API + f"sessions/{d0['id']}/retake/")
    assert r.status_code == 403 and r.json()['error_type'] == 'retake_not_allowed'


def test_retake_of_someone_elses_session_404(solo, clock):
    code_grant(solo.student)
    d = sit(solo)
    code_grant(solo.classmate)
    assert api(solo.classmate).post(API + f"sessions/{d['id']}/retake/").status_code == 404


def test_runner_has_retake_button():
    from pathlib import Path
    runner = (Path(__file__).resolve().parents[1] / 'templates' / 'exams' / '_exam_runner.html').read_text(
        encoding='utf-8')
    assert 'st.result.retake' in runner and 'retake(' in runner

