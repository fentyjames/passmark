"""Server-side rendering of /exams/practice/ (the exam hall). The behaviour of the
runner itself lives in static/js/exams/exam-hall.js and is covered in a browser."""
import re

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

User = get_user_model()


def _user(email, role='student', **kw):
    return User.objects.create_user(email=email, password='pw-12345-xx', first_name='T', last_name='U',
                                    role=role, **kw)


@pytest.mark.django_db
def test_anonymous_keeps_study_paper_and_sees_free_exam_cta():
    html = Client().get('/exams/practice/').content.decode()
    # the questions are fetched on Start (guest allowance), never embedded
    assert 'id="cbt-questions"' not in html and 'cbtSimulator()' in html
    assert '/exams/practice/paper/' in html
    assert 'href="/exams/free/"' in html and 'data-testid="cbt-signin-cta"' in html
    assert '/login/?next=/exams/practice/' in html


@pytest.mark.django_db
def test_student_gets_two_mode_cards_and_runner_markup():
    c = Client()
    c.force_login(_user('hall@s.test'))
    r = c.get('/exams/practice/')
    html = r.content.decode()
    assert r.status_code == 200
    assert 'examHall()' in html and 'static/js/exams/exam-hall.js' in html
    assert 'data-testid="xh-card-practice"' in html and 'data-testid="xh-card-exam"' in html
    assert 'Practice mode' in html and 'Standard exam' in html
    assert 'Not the complete paper' in html
    assert 'role="timer"' in html and 'Question Palette' in html and 'Review before you submit' in html
    assert 'id="cbt-tier"' in html and 'id="xh-config"' in html
    # no paper, no answer keys in the page
    assert 'id="cbt-questions"' not in html and '"is_correct"' not in html and '"correct_index"' not in html
    assert 'cbtSimulator()' not in html and '/exams/free/' not in html.split('xh-config')[0]


@pytest.mark.django_db
def test_signed_in_page_has_no_x_init_init_and_loads_script_before_alpine():
    c = Client()
    c.force_login(_user('hall2@s.test'))
    html = c.get('/exams/practice/').content.decode()
    assert not re.search(r'x-init="[^"]*\binit\(\)', html)
    assert html.index('exam-hall.js') < html.rindex('alpine')


@pytest.mark.django_db
def test_teacher_page_renders_and_lists_all_exams():
    c = Client()
    c.force_login(_user('hall3@t.test', role='teacher'))
    html = c.get('/exams/practice/').content.decode()
    for t in ('WASSCE', 'BECE', 'NPSE'):
        assert f'<option value="{t}"' in html
