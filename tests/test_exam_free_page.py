"""Server-rendered markup of /exams/free/ (the wizard itself is static/js/exams/exam-free.js
and the shared runner exam-hall.js, covered in a browser). Server-side consent, code and
free-exam rules are tested in test_exam_access.py."""
import re

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

User = get_user_model()


@pytest.mark.django_db
def test_anonymous_gets_the_free_exam_page_with_the_privacy_notice():
    r = Client().get('/exams/free/')
    html = r.content.decode()
    assert r.status_code == 200
    assert 'examFree()' in html and 'static/js/exams/exam-free.js' in html and 'id="xh-config"' in html
    assert 'data-testid="xf-privacy"' in html
    for text in ('Why we ask', 'What we keep', 'What we do not keep', 'How long', 'one-time code', 'one free exam'):
        assert text in html
    # consent is a required checkbox; the code box takes a one-time code
    assert re.search(r'<input type="checkbox" x-model="form.consent" required', html)
    assert 'autocomplete="one-time-code"' in html and 'inputmode="numeric"' in html


@pytest.mark.django_db
def test_free_page_asks_for_no_national_id_and_keeps_the_contact_out_of_storage():
    html = Client().get('/exams/free/').content.decode()
    low = html.lower()
    assert 'national_id' not in low and 'national id number' not in low
    assert re.search(r'we do not ask for a national id', low)
    js = open('static/js/exams/exam-free.js', encoding='utf-8').read()
    assert 'localStorage' not in js and 'sessionStorage' not in js


@pytest.mark.django_db
def test_free_page_loads_scripts_before_alpine_and_has_no_x_init_init():
    html = Client().get('/exams/free/').content.decode()
    assert not re.search(r'x-init="[^"]*\binit\(\)', html)
    assert html.index('exam-hall.js') < html.index('exam-free.js') < html.rindex('alpine')
    # the shared runner (timer, palette, review) is present, with the visitor-only next steps
    assert 'role="timer"' in html and 'Question Palette' in html and 'data-testid="xf-next"' in html


@pytest.mark.django_db
def test_signed_in_user_is_sent_to_the_exam_hall():
    u = User.objects.create_user(email='free@s.test', password='pw-12345-xx', first_name='F', last_name='S',
                                 role='student')
    c = Client()
    c.force_login(u)
    r = c.get('/exams/free/')
    assert r.status_code == 302 and r['Location'] == '/exams/practice/'


@pytest.mark.django_db
def test_signed_in_hall_has_unlock_and_duration_ui_without_answer_keys():
    u = User.objects.create_user(email='hall@s.test', password='pw-12345-xx', first_name='H', last_name='S',
                                 role='student')
    c = Client()
    c.force_login(u)
    html = c.get('/exams/practice/').content.decode()
    assert 'data-testid="xh-unlock"' in html and 'data-testid="xh-duration"' in html
    assert 'redeemCode(' in html and 'buyAccess(' in html
    assert 'Official WAEC time' in html and 'Recommended time (not official)' in html and 'Estimated time' in html
    assert '"correct_index"' not in html
