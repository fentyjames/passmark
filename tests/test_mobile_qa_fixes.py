"""Phone / tablet defects fixed in the December 2026 device review (docs/mobile_qa_2026-12-23.md)."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


CSS = read('static/css/mobile.css')


def test_fields_are_16px_on_touch_so_ios_does_not_zoom():
    assert 'font-size: max(16px, 1rem) !important' in CSS


def test_closed_drawer_casts_no_shadow():
    closed = CSS.split('  #al-sidebar {', 1)[1].split('}', 1)[0]
    assert 'box-shadow: none !important' in closed
    assert 'rgba(0, 0, 0, 0.28)' in CSS.split('.mobile-sidebar-open #al-sidebar {', 1)[1].split('}', 1)[0]


def test_grid_items_cannot_push_cards_past_the_screen():
    assert '#al-main .grid > * { min-width: 0; }' in CSS


def test_topbar_dropdowns_are_pinned_on_phones():
    assert '#al-topnav .relative > .menu-pop' in CSS


@pytest.mark.parametrize('rel', ['templates/base.html', 'templates/accounts/auth_base.html',
                                 'templates/partials/public_head.html'])
def test_every_shell_loads_the_same_mobile_layer(rel):
    current = re.search(r'mobile\.css\?v=(\d+)', read('templates/base.html'))[1]
    assert set(re.findall(r'mobile\.css\?v=(\d+)', read(rel))) == {current}


def test_login_dock_and_help_do_not_float_over_the_form_on_phones():
    phone = read('templates/accounts/login.html').split('/* Phones: nothing floats.', 1)[1].split('/* Very narrow', 1)[0]
    assert '.lg-help-fab { position: static' in phone
    assert 'position: relative;' in phone


def test_about_body_keeps_the_container_gutter():
    assert '.pm-ab-body { padding-block:' in read('templates/about/index.html')


@pytest.mark.django_db
def test_session_console_tabs_have_labels(client):
    """{% trans as %} names from the content block are empty in extra_js."""
    from apps.accounts.models import User
    from rest_framework_simplejwt.tokens import RefreshToken
    user = User.objects.create_user(email='qa-tabs@passmark.test', password='x-Pass-12345', role=User.ROLE_SUPERADMIN)
    client.force_login(user)
    client.cookies['al_access'] = str(RefreshToken.for_user(user).access_token)
    html = client.get('/admin-tools/sessions/').content.decode()
    line = next(l for l in html.splitlines() if 'tabLabel(t) {' in l)
    assert "sessions: 'Sessions'" in line and "''" not in line
    assert "'revoke' ? '' : ''" not in html


def test_user_detail_survives_records_the_api_no_longer_sends():
    html = read('templates/admin_tools/user_detail.html')
    assert not re.search(r'rec\.(enrollments|assignments|attendance|certificates)\.length', html)
    assert 'summary.attendance.rate' not in html


@pytest.mark.django_db
def test_dashboard_and_reports_show_the_students_real_quiz_results(client):
    from django.utils import timezone

    from apps.accounts.models import User
    from apps.quizzes.models import Quiz, QuizAttempt

    student = User.objects.create_user(email='counts@passmark.test', password='Student@12345', role='student')
    quiz = Quiz.objects.create(title='Fractions warm-up')
    for n, pct in enumerate((80, None), start=1):
        QuizAttempt.objects.create(quiz=quiz, student=student, status=QuizAttempt.STATUS_COMPLETED, attempt_number=n,
                                   percentage=pct, is_passed=None if pct is None else True,
                                   submitted_at=timezone.now())
    client.force_login(student)

    dash = client.get('/dashboard/').content.decode()
    card = dash.split('Quizzes Completed', 1)[1].split('</div>', 1)[0]
    assert '>2<' in card

    page = client.get('/exams/progress/').content.decode()
    assert page.count('id="xp-qz"') == 1
    assert 'Standalone Exam Quizzes (2)' in page
    assert page.count('Fractions warm-up') == 2
    assert 'Awaiting marking' in page and 'None%' not in page
