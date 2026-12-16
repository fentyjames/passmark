"""Study plan, countdown, daily goal, streaks and weekly leaderboards (services/study.py)."""
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt, StudyPlan
from apps.exambank.services import study

from .exambank_helpers import org, user

pytestmark = pytest.mark.django_db


def _attempt(student, day, keys_right=(), keys_wrong=(), exam_type='WASSCE', subject='Mathematics', n=[0]):
    n[0] += 1
    a = ExamPracticeAttempt.objects.create(student=student, client_id=f'c{n[0]}', exam_type=exam_type,
                                           subject=subject, paper_seed='x', total=len(keys_right) + len(keys_wrong),
                                           answered=len(keys_right) + len(keys_wrong), correct=len(keys_right))
    at = timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time())) + timedelta(hours=12)
    ExamPracticeAttempt.objects.filter(pk=a.pk).update(submitted_at=at)
    for pos, k in enumerate(list(keys_right) + list(keys_wrong)):
        ExamAttemptItem.objects.create(attempt=a, question_key=k, answered=True, is_correct=k in keys_right,
                                       position=pos)
    return a


def test_streak_counts_consecutive_days_and_survives_until_the_day_ends():
    today = timezone.localdate()
    act = {today - timedelta(days=1): 3, today - timedelta(days=2): 1, today - timedelta(days=4): 9}
    assert study.streak(act, today) == 2           # nothing yet today: yesterday's streak still stands
    act[today] = 5
    assert study.streak(act, today) == 3
    assert study.best_streak(act) == 3
    assert study.streak({today - timedelta(days=2): 1}, today) == 0


def test_save_plan_validates():
    s = user('s@a.test', 'student', org('A'))
    with pytest.raises(study.PlanError) as e:
        study.save_plan(s, {'exam_type': 'NOPE'})
    assert e.value.code == 'invalid_exam_type'
    for bad_date in ('2020-01-01', 'garbage'):
        with pytest.raises(study.PlanError):
            study.save_plan(s, {'exam_type': 'WASSCE', 'exam_date': bad_date})
    with pytest.raises(study.PlanError):
        study.save_plan(s, {'exam_type': 'WASSCE', 'daily_goal': 1000})
    with pytest.raises(study.PlanError):
        study.save_plan(s, {'exam_type': 'WASSCE', 'subjects': [f'S{i}' for i in range(20)]})
    future = (timezone.localdate() + timedelta(days=100)).isoformat()
    plan = study.save_plan(s, {'exam_type': 'WASSCE', 'exam_date': future, 'subjects': ['Maths', 'maths', 'English'],
                               'daily_goal': '30', 'leaderboard_opt_in': 'on', 'leaderboard_name': '  Ace   K '})
    assert plan.subjects == ['Maths', 'English'] and plan.daily_goal == 30
    assert plan.leaderboard_opt_in and plan.leaderboard_name == 'Ace K'


def test_today_plan_countdown_goal_and_week():
    s = user('s@a.test', 'student', org('A'))
    today = timezone.localdate()
    study.save_plan(s, {'exam_type': 'WASSCE', 'exam_date': (today + timedelta(days=30)).isoformat(),
                        'subjects': ['Mathematics'], 'daily_goal': 5})
    _attempt(s, today, keys_right=['a', 'b', 'c'], keys_wrong=['d', 'e', 'f'])
    _attempt(s, today - timedelta(days=1), keys_right=['a'])
    tp = study.today_plan(s)
    assert tp['days_left'] == 30 and tp['today_answered'] == 6 and tp['goal_met'] and tp['goal_pct'] == 100
    assert tp['streak'] == 2
    assert len(tp['week']) == 7 and tp['week'][-1]['is_today'] and tp['week'][-1]['met']
    # Exam within 60 days: a timed paper is suggested.
    assert any(t['kind'] == 'mock' for t in tp['tasks'])


def test_leaderboard_counts_distinct_right_answers_and_lists_only_opted_in():
    school = org('A')
    me, rival, shy = (user(f'{n}@a.test', 'student', school) for n in ('me', 'rival', 'shy'))
    for u, opt in ((me, True), (rival, True), (shy, False)):
        StudyPlan.objects.create(user=u, exam_type='WASSCE', leaderboard_opt_in=opt)
    today = timezone.localdate()
    _attempt(me, today, keys_right=['q1', 'q2'])
    _attempt(me, today, keys_right=['q1', 'q2'])            # replaying earns nothing
    _attempt(rival, today, keys_right=['q1', 'q2', 'q3'])
    _attempt(shy, today, keys_right=['q1', 'q2', 'q3', 'q4', 'q5'])
    _attempt(me, today - timedelta(days=8), keys_right=['old1', 'old2', 'old3', 'old4'])   # last week
    b = study.leaderboard(me, scope='school')
    assert [(r['points'], r['is_me']) for r in b['rows']] == [(3, False), (2, True)]
    assert b['my_points'] == 2 and b['my_rank'] == 2
    assert all('shy' not in r['name'].lower() for r in b['rows'])
    # Another school sees nobody from this one.
    outsider = user('o@b.test', 'student', org('B'))
    assert study.leaderboard(outsider, scope='school')['rows'] == []


def test_display_name_uses_alias_or_first_name_and_initial():
    s = user('s@a.test', 'student', org('A'))
    s.first_name, s.last_name = 'Aminata', 'Kamara'
    assert study.display_name(s, None) == 'Aminata K.'
    assert study.display_name(s, StudyPlan(leaderboard_name='Ace')) == 'Ace'


def test_pages_and_dashboard_card():
    s = user('s@a.test', 'student', org('A'))
    c = Client()
    c.force_login(s)
    dash = c.get('/dashboard/').content.decode()
    assert 'data-study-plan-prompt' in dash
    future = (timezone.localdate() + timedelta(days=10)).isoformat()
    r = c.post('/exams/plan/', {'exam_type': 'WASSCE', 'exam_date': future, 'daily_goal': 20})
    assert r.status_code == 302 and r['Location'] == '/exams/plan/?saved=1'
    page = c.get('/exams/plan/?saved=1').content.decode()
    assert 'Your study plan is saved.' in page and 'data-study-plan' in page
    assert 'data-study-plan' in c.get('/dashboard/').content.decode()
    bad = c.post('/exams/plan/', {'exam_type': 'WASSCE', 'daily_goal': 1})
    assert bad.status_code == 400 and 'aria-invalid="true"' in bad.content.decode()
    lb = c.get('/exams/leaderboard/')
    assert lb.status_code == 200 and 'data-my-points' in lb.content.decode()
    assert Client().get('/exams/plan/').status_code == 302
