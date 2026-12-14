"""Guest daily practice allowance and the sidebar-free exam layout on /exams/practice/
(apps/exambank/services/guest_quota.py, curriculum/_exam_focus_*.html)."""
import re
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from apps.exambank.models import ExamSession
from apps.exambank.services import guest_quota

User = get_user_model()
PAPER_URL = '/exams/practice/paper/'
SESSIONS = '/api/v1/exam-bank/sessions/'


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


def _user(email, role):
    return User.objects.create_user(email=email, password='pw-12345-xx', first_name='T', last_name='U', role=role)


def _paper(c, paper):
    return c.post(PAPER_URL, {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 10, 'mode': 'practice',
                              'paper': paper})


@pytest.mark.django_db
def test_visitor_gets_five_papers_then_is_locked_until_tomorrow(monkeypatch):
    c = Client()
    c.get('/exams/practice/')                       # sets the al_xpg cookie
    assert guest_quota.COOKIE in c.cookies
    for i in range(5):
        r = _paper(c, f'0000000{i}')
        assert r.status_code == 200, r.content
        assert r.json()['quota']['remaining'] == 4 - i
        assert r.json()['questions']
    r = _paper(c, '000000ff')
    assert r.status_code == 429
    body = r.json()
    assert body['error_type'] == 'guest_daily_limit' and body['quota']['locked'] is True
    assert 'questions' not in body
    # a paper already started today still reopens (reload)
    assert _paper(c, '00000002').status_code == 200
    # the page renders locked
    page = c.get('/exams/practice/')
    assert page.context['guest_quota']['locked'] is True
    assert 'data-testid="exf-guest-lock"' in page.content.decode()
    # the next day it opens again
    tomorrow = timezone.localdate() + timedelta(days=1)
    monkeypatch.setattr(guest_quota.timezone, 'localdate', lambda: tomorrow)
    assert _paper(c, '000000ff').status_code == 200


@pytest.mark.django_db
def test_visitor_first_post_without_cookie_gets_one(db):
    c = Client()
    r = _paper(c, '0000abcd')
    assert r.status_code == 200
    assert guest_quota.COOKIE in r.cookies and r['Cache-Control'] == 'no-store'


@pytest.mark.django_db
def test_clearing_the_cookie_is_capped_by_the_address_backstop():
    cap = guest_quota.limit() * guest_quota.IP_BACKSTOP_FACTOR
    n = 0
    for _ in range(cap // guest_quota.limit()):
        c = Client()
        for _ in range(guest_quota.limit()):
            assert _paper(c, f'{n:08x}').status_code == 200
            n += 1
    assert _paper(Client(), f'{n:08x}').status_code == 429


@pytest.mark.django_db
def test_signed_in_users_cannot_use_the_visitor_paper():
    c = Client()
    c.force_login(_user('st@q.test', 'student'))
    assert _paper(c, '00000001').status_code == 400


def _start(c):
    return c.post(SESSIONS, {'mode': 'practice', 'kind': 'set', 'exam_type': 'WASSCE', 'subject': 'Mathematics',
                             'count': 5}, content_type='application/json')


@pytest.mark.django_db
def test_guest_account_gets_five_sittings_a_day():
    g = _user('guest@q.test', 'guest')
    c = Client()
    c.force_login(g)
    for i in range(5):
        r = _start(c)
        assert r.status_code == 201, r.content
        assert r.json()['guest_quota']['used'] == i + 1
    r = _start(c)
    assert r.status_code == 429
    assert r.json()['error_type'] == 'guest_daily_limit'
    assert r.json()['guest_quota']['locked'] is True
    page = c.get('/exams/practice/')
    assert page.context['guest_quota']['locked'] is True
    assert 'data-testid="xh-guest-note"' in page.content.decode()
    # yesterday's sittings don't count
    ExamSession.objects.filter(user=g).update(started_at=timezone.now() - timedelta(days=1))
    assert _start(c).status_code == 201


@pytest.mark.django_db
def test_students_have_no_daily_limit():
    c = Client()
    c.force_login(_user('st2@q.test', 'student'))
    for _ in range(6):
        r = _start(c)
        assert r.status_code == 201
        assert 'guest_quota' not in r.json()
    assert c.get('/exams/practice/').context['guest_quota'] == {'applies': False}


@pytest.mark.django_db
@pytest.mark.parametrize('role', [None, 'guest'])
def test_guests_get_no_main_sidebar(role):
    c = Client()
    if role:
        c.force_login(_user('side@q.test', role))
    html = c.get('/exams/practice/').content.decode()
    body_tag = re.search(r'<body class=[^>]*>', html).group(0)
    assert 'data-exam-focus' in body_tag
    assert 'class="exf-bar"' in html
    if role:
        assert 'Exit to dashboard' in html and 'href="/exams/progress/"' in html
    else:
        assert 'href="/exams/free/"' in html


@pytest.mark.django_db
@pytest.mark.parametrize('role', ['student', 'teacher'])
def test_registered_users_keep_the_main_sidebar(role):
    c = Client()
    c.force_login(_user('reg@q.test', role))
    html = c.get('/exams/practice/').content.decode()
    body_tag = re.search(r'<body class=[^>]*>', html).group(0)
    assert 'data-exam-focus' not in body_tag
    assert 'id="al-sidebar"' in html
