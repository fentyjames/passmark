"""
Celery application for PassMark Online.
"""
import os
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local_server')

app = Celery('passmark')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()


# Periodic tasks shared by every settings module (production, local_server,
# development). Each settings file keeps its own CELERY_BEAT_SCHEDULE; these are
# added on top so a new feature's schedule is defined once, here.
PLATFORM_PERIODIC_TASKS = {
    # 00:20 local: roll yesterday (and the day before) into DailyAnalytics.
    'rollup-daily-analytics': ('apps.analytics.tasks.rollup_daily_analytics_task', {'hour': 0, 'minute': 20}),
    # 03:30 local: drop expired refresh tokens and their blacklist rows.
    'flush-expired-tokens': ('apps.accounts.tasks.flush_expired_tokens_task', {'hour': 3, 'minute': 30}),
    # 18:30 local: streak / review nudges by web push to students who haven't practised today.
    'study-reminders': ('apps.exambank.tasks.send_study_reminders_task', {'hour': 18, 'minute': 30}),
    # Every 15 minutes: end full exam attempts whose window has passed.
    'sweep-full-exams': ('apps.exambank.tasks.sweep_full_exams_task', {'minute': '*/15'}),
}


@app.on_after_configure.connect
def _register_platform_periodic_tasks(sender, **_kwargs):
    from celery.schedules import crontab

    for name, (task, cron) in PLATFORM_PERIODIC_TASKS.items():
        sender.add_periodic_task(crontab(**cron), sender.signature(task), name=name)
