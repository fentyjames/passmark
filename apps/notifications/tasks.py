from celery import shared_task


@shared_task
def dispatch_sms_queue_task():
    """Send queued SMS that are due (apps/notifications/sms.py)."""
    from .sms import dispatch_due
    return dispatch_due()


@shared_task(ignore_result=True)
def send_notification_email_task(notification_id: str, recipient_email: str, subject: str, body: str):
    """Send transactional email for a Notification row and flag delivered_via_email."""
    from .services import _deliver_email_now
    return _deliver_email_now(notification_id, recipient_email, subject, body)


@shared_task(ignore_result=True)
def notify_published_assessment_task(kind: str, object_id: str):
    """Alert target cohort when a new ExamMock or Quiz is published."""
    from .services import notify_assessment_published
    return notify_assessment_published(kind, object_id)


@shared_task
def sweep_assessment_alerts_task():
    """Hourly sweep: 24h closing reminders for mocks/quizzes, daily/weekly
    weak-topic study nudges, and exam access expiry reminders (3 days / 1 day)."""
    from .expiry_reminders import send_expiry_reminders
    from .services import _safe, sweep_closing_assessments, sweep_study_nudges
    return {
        'closing_alerts': sweep_closing_assessments(hours=24),
        'study_nudges': sweep_study_nudges(),
        'expiry_reminders': int(_safe(send_expiry_reminders) or 0),
    }


@shared_task(ignore_result=True)
def send_push_task(notification_id: str, category: str = 'exam'):
    """Web push for one Notification to the recipient's subscribed devices (push.py)."""
    from .push import send_for_notification
    return send_for_notification(notification_id, category)
