"""Study plan, exam countdown, daily goal, streaks and weekly leaderboards.

* A ``StudyPlan`` holds the target exam + date, subjects and a daily
  question goal. ``today_plan(user)`` turns it into the dashboard card:
  days left, questions answered today vs the goal, the current streak, a
  7-day strip, and up to four concrete tasks (due reviews, weakest topics in
  the plan's subjects, a timed paper when the exam is close).
* Activity is counted from what the server marked: answered questions in
  submitted sittings (ExamAttemptItem) plus answered questions in submitted
  quizzes, by local calendar day. Streak = consecutive active days ending
  today, or yesterday if today has no activity yet (a streak is not lost
  until the day is over).
* Leaderboards (weekly, Monday to Sunday local): points = DISTINCT bank or
  built-in questions answered right this week, so replaying one practice
  set earns nothing. Only students who opted in are listed; the viewer
  always sees their own points. Scopes: 'school' (same organisation) and
  'all' (every opted-in student, one exam type).
"""
from datetime import date as date_cls, datetime, time, timedelta
from typing import Dict, List, Optional

from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.translation import gettext as _

from ..models import EXAM_TYPES, ExamAttemptItem, ExamPracticeAttempt, StudyPlan

MIN_GOAL, MAX_GOAL = 5, 200
MAX_SUBJECTS = 9
CLOSE_EXAM_DAYS = 60
LEADERBOARD_SIZE = 20


class PlanError(Exception):
    def __init__(self, code, field=''):
        super().__init__(code)
        self.code = code
        self.field = field


def get_plan(user) -> Optional[StudyPlan]:
    return StudyPlan.objects.filter(user=user).first()


def save_plan(user, data) -> StudyPlan:
    from apps.accounts.levels import allowed_exam_types
    exam_type = str(data.get('exam_type') or '').upper()
    if exam_type not in EXAM_TYPES or exam_type not in allowed_exam_types(user):
        raise PlanError('invalid_exam_type', 'exam_type')
    raw_date = str(data.get('exam_date') or '').strip()
    exam_date = None
    if raw_date:
        try:
            exam_date = date_cls.fromisoformat(raw_date)
        except ValueError:
            raise PlanError('invalid_date', 'exam_date')
        today = timezone.localdate()
        if exam_date < today or exam_date > today + timedelta(days=3 * 366):
            raise PlanError('date_out_of_range', 'exam_date')
    subjects = data.getlist('subjects') if hasattr(data, 'getlist') else data.get('subjects') or []
    if isinstance(subjects, str):
        subjects = [subjects]
    clean = []
    for s in subjects:
        s = str(s).strip()[:100]
        if s and s.lower() not in {c.lower() for c in clean}:
            clean.append(s)
    if len(clean) > MAX_SUBJECTS:
        raise PlanError('too_many_subjects', 'subjects')
    try:
        goal = int(data.get('daily_goal') or 20)
    except (TypeError, ValueError):
        raise PlanError('invalid_goal', 'daily_goal')
    if not MIN_GOAL <= goal <= MAX_GOAL:
        raise PlanError('invalid_goal', 'daily_goal')
    opt_in = str(data.get('leaderboard_opt_in') or '').lower() in ('1', 'true', 'on', 'yes')
    alias = ' '.join(str(data.get('leaderboard_name') or '').split())[:40]
    plan, _created = StudyPlan.objects.update_or_create(user=user, defaults={
        'exam_type': exam_type, 'exam_date': exam_date, 'subjects': clean, 'daily_goal': goal,
        'leaderboard_opt_in': opt_in, 'leaderboard_name': alias,
    })
    return plan


# ── Activity & streaks ──────────────────────────────────────────────────

def _day_start(day: date_cls):
    return timezone.make_aware(datetime.combine(day, time.min), timezone.get_current_timezone())


def activity(user, days: int = 60, today: Optional[date_cls] = None) -> Dict[date_cls, int]:
    """{local date: questions answered} for the last `days` days (only days with activity)."""
    from apps.quizzes.models import QuizAttempt
    today = today or timezone.localdate()
    since = _day_start(today - timedelta(days=days - 1))
    tz = timezone.get_current_timezone()
    out: Dict[date_cls, int] = {}
    for row in (ExamAttemptItem.objects.filter(attempt__student=user, answered=True, attempt__submitted_at__gte=since)
                .annotate(d=TruncDate('attempt__submitted_at', tzinfo=tz)).values('d').annotate(n=Count('id'))):
        out[row['d']] = out.get(row['d'], 0) + row['n']
    for at, answers in (QuizAttempt.objects.filter(student=user, submitted_at__gte=since)
                        .values_list('submitted_at', 'answers')[:2000]):
        n = len(answers) if isinstance(answers, (dict, list)) else 0
        if n:
            d = timezone.localtime(at, tz).date()
            out[d] = out.get(d, 0) + n
    return out


def streak(act: Dict[date_cls, int], today: date_cls) -> int:
    day = today if act.get(today) else today - timedelta(days=1)
    n = 0
    while act.get(day):
        n += 1
        day -= timedelta(days=1)
    return n


def best_streak(act: Dict[date_cls, int]) -> int:
    best = run = 0
    prev = None
    for d in sorted(k for k, v in act.items() if v):
        run = run + 1 if prev is not None and d - prev == timedelta(days=1) else 1
        best = max(best, run)
        prev = d
    return best


# ── Dashboard card ──────────────────────────────────────────────────────

def _tasks(user, plan: StudyPlan, days_left: Optional[int]) -> List[Dict]:
    from . import practice, review
    tasks = []
    due = review.due_qs(user).filter(exam_type=plan.exam_type).count()
    if due:
        tasks.append({'kind': 'review', 'url': '/exams/review/', 'count': due,
                      'label': _('Review %(n)s missed question(s)') % {'n': due}})
    subjects = {s.lower() for s in plan.subjects or []}
    recs = practice.progress(user)['recommendations']
    for r in recs:
        if r['exam_type'] != plan.exam_type or (subjects and r['subject'].lower() not in subjects):
            continue
        label = (_('Drill your weak topic: %(subject)s, %(topic)s') if r.get('kind') == 'weak'
                 else _('Try a new topic: %(subject)s, %(topic)s')) % {'subject': r['subject'], 'topic': r['topic']}
        tasks.append({'kind': r.get('kind') or 'weak', 'url': r['url'], 'label': label})
        if len(tasks) >= 3:
            break
    practised = {s.lower() for s in ExamPracticeAttempt.objects.filter(student=user, exam_type=plan.exam_type)
                 .values_list('subject', flat=True).distinct()[:50]}
    for s in plan.subjects or []:
        if len(tasks) >= 3:
            break
        if s.lower() not in practised:
            tasks.append({'kind': 'new', 'url': practice.practice_url(plan.exam_type, s),
                          'label': _('Start your first %(subject)s paper') % {'subject': s}})
    if days_left is not None and days_left <= CLOSE_EXAM_DAYS and plan.subjects:
        s = plan.subjects[(timezone.localdate().toordinal()) % len(plan.subjects)]
        tasks.append({'kind': 'mock', 'url': practice.practice_url(plan.exam_type, s, count=40, mode='exam'),
                      'label': _('Sit a timed %(subject)s paper under exam conditions') % {'subject': s}})
    return tasks[:4]


def today_plan(user) -> Optional[Dict]:
    plan = get_plan(user)
    today = timezone.localdate()
    act = activity(user, days=400, today=today)
    current = streak(act, today)
    if plan is None:
        return {'has_plan': False, 'streak': current, 'today_answered': act.get(today, 0)}
    days_left = (plan.exam_date - today).days if plan.exam_date else None
    answered = act.get(today, 0)
    goal = plan.daily_goal or 20
    week = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        n = act.get(d, 0)
        week.append({'date': d, 'answered': n, 'met': n >= goal, 'is_today': d == today})
    return {
        'has_plan': True, 'plan': plan, 'exam_type': plan.exam_type, 'exam_date': plan.exam_date,
        'days_left': days_left, 'weeks_left': days_left // 7 if days_left is not None else None,
        'daily_goal': goal, 'today_answered': answered,
        'goal_pct': min(100, round(answered * 100 / goal)) if goal else 0, 'goal_met': answered >= goal,
        'streak': current, 'best_streak': best_streak(act), 'week': week,
        'tasks': _tasks(user, plan, days_left),
    }


# ── Leaderboards ────────────────────────────────────────────────────────

def week_bounds(today: Optional[date_cls] = None):
    today = today or timezone.localdate()
    monday = today - timedelta(days=today.weekday())
    return _day_start(monday), _day_start(monday + timedelta(days=7))


def display_name(user, plan: Optional[StudyPlan]) -> str:
    if plan and plan.leaderboard_name:
        return plan.leaderboard_name
    first = (user.first_name or '').strip() or _('Student')
    last = (user.last_name or '').strip()
    return f'{first} {last[:1]}.' if last else first


def _points_qs(start, end, exam_type: str):
    qs = ExamAttemptItem.objects.filter(is_correct=True, attempt__submitted_at__gte=start,
                                        attempt__submitted_at__lt=end)
    if exam_type:
        qs = qs.filter(attempt__exam_type=exam_type)
    return qs


def leaderboard(viewer, scope: str = 'school', exam_type: str = '', today: Optional[date_cls] = None) -> Dict:
    from apps.accounts.models import User
    start, end = week_bounds(today)
    scope = scope if scope in ('school', 'all') else 'school'
    org_id = getattr(viewer, 'organization_id', None)
    if scope == 'school' and not org_id:
        scope = 'all'
    exam_type = exam_type if exam_type in EXAM_TYPES else ''
    if scope == 'all' and not exam_type:
        plan = get_plan(viewer)
        exam_type = plan.exam_type if plan else 'WASSCE'

    base = _points_qs(start, end, exam_type)
    opted = StudyPlan.objects.filter(leaderboard_opt_in=True, user__is_active=True)
    if scope == 'school':
        opted = opted.filter(user__organization_id=org_id)
    ranked = (base.filter(attempt__student_id__in=opted.values('user_id'))
              .values('attempt__student_id')
              .annotate(points=Count('question_key', distinct=True))
              .order_by('-points', 'attempt__student_id'))
    rows = list(ranked[:LEADERBOARD_SIZE])
    users = {u.pk: u for u in User.objects.filter(pk__in=[r['attempt__student_id'] for r in rows])}
    plans = {p.user_id: p for p in StudyPlan.objects.filter(user_id__in=users)}
    board, rank, last_points = [], 0, None
    for i, r in enumerate(rows, start=1):
        if r['points'] != last_points:
            rank, last_points = i, r['points']
        uid = r['attempt__student_id']
        board.append({'rank': rank, 'name': display_name(users[uid], plans.get(uid)), 'points': r['points'],
                      'is_me': uid == viewer.pk})
    my_points = base.filter(attempt__student=viewer).values('question_key').distinct().count()
    my_plan = get_plan(viewer)
    my_rank = None
    if my_plan and my_plan.leaderboard_opt_in and my_points:
        my_rank = 1 + ranked.filter(points__gt=my_points).count()
    return {'scope': scope, 'exam_type': exam_type, 'week_start': start.date(),
            'week_end': (end - timedelta(days=1)).date(), 'rows': board, 'my_points': my_points,
            'my_rank': my_rank, 'opted_in': bool(my_plan and my_plan.leaderboard_opt_in),
            'has_school': bool(org_id)}


# ── Evening study reminders (in-app + web push only; never SMS or email) ──

def send_study_reminders(today: Optional[date_cls] = None, limit: int = 5000) -> int:
    """One nudge per student per day, for students who have a study plan, a device
    subscribed to push, the study-push preference on, and nothing answered today,
    and who either have a streak to protect or review cards due. Idempotent per day."""
    from django.db import IntegrityError, transaction
    from apps.notifications.models import Notification, NotificationPreference, PushSubscription
    from apps.notifications.push import queue_for_notification
    from .review import due_qs

    today = today or timezone.localdate()
    pushers = PushSubscription.objects.filter(is_active=True).values('user_id')
    muted = NotificationPreference.objects.filter(push_study_recommendations=False).values('user_id')
    plans = (StudyPlan.objects.filter(user_id__in=pushers, user__is_active=True, user__role='student')
             .exclude(user_id__in=muted).select_related('user').order_by('user_id')[:limit])
    sent = 0
    for plan in plans:
        user = plan.user
        act = activity(user, days=400, today=today)
        if act.get(today, 0):
            continue
        current = streak(act, today)
        due = due_qs(user).count()
        if not current and not due:
            continue
        if current:
            title = _('Keep your %(n)s-day streak going') % {'n': current}
            message = _('Answer a few %(exam)s questions before midnight.') % {'exam': plan.exam_type}
        else:
            title = _('%(n)s questions are ready to review') % {'n': due}
            message = _('A short review session now helps them stick for exam day.')
        try:
            with transaction.atomic():
                note = Notification.objects.create(
                    recipient=user, notification_type=Notification.TYPE_STUDY_RECOMMENDATION, title=title,
                    message=message, action_url='/exams/review/' if due and not current else '/exams/practice/',
                    idempotency_key=f'study-nudge:{user.pk}:{today.isoformat()}')
                queue_for_notification(note, 'study')
        except IntegrityError:
            continue
        sent += 1
    return sent
