"""Landing page (PassMark Online): exam entry points and live question-bank figures."""
import re

import pytest
from django.core.cache import cache
from django.test import Client

from apps.exambank.models import ExamQuestion
from tests.exambank_helpers import bank_question

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


def home(client=None):
    r = (client or Client()).get('/')
    assert r.status_code == 200
    return r.content.decode()


def _verified_count(html):
    m = re.search(r'<div class="pm-stat-val">(\d+)</div>\s*<div class="pm-stat-lbl">Verified Exam Questions', html)
    assert m, 'question-bank figure missing'
    return int(m.group(1))


def test_entry_points_for_visitors():
    html = home()
    assert 'href="/exams/practice/"' in html and 'href="/exams/free/"' in html
    for code in ('WASSCE', 'BECE', 'NPSE', 'JAMB', 'NECO'):
        assert f'href="/exams/practice/?tier={code}' in html


def test_signed_in_home_still_renders():
    from apps.accounts.models import User
    c = Client()
    c.force_login(User.objects.create_user(email='hx@x.test', password='pw-123456!', role='student'))
    assert 'href="/exams/practice/"' in home(c)


def test_question_figure_counts_only_published_questions():
    assert _verified_count(home()) == 0                      # no fabricated figure on an empty bank
    bank_question('Home q', exam_type='BECE', subject='Integrated Science', year=2017)
    bank_question('Draft q', status=ExamQuestion.STATUS_DRAFT)
    assert _verified_count(home()) == 1
