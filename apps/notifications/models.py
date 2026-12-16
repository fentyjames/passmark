"""
Notification Models for PassMark Online
"""
import uuid
from django.db import models
from django.conf import settings


class Notification(models.Model):
    """User notification system."""

    TYPE_COURSE_UPDATE = 'course_update'
    TYPE_ASSIGNMENT = 'assignment'
    TYPE_GRADE = 'grade'
    TYPE_ENROLLMENT = 'enrollment'
    TYPE_CERTIFICATE = 'certificate'
    TYPE_ANNOUNCEMENT = 'announcement'
    TYPE_REMINDER = 'reminder'
    TYPE_SYSTEM = 'system'
    TYPE_EXAM_RESULT = 'exam_result'
    TYPE_QUIZ_RESULT = 'quiz_result'
    TYPE_PRACTICE_RESULT = 'practice_result'
    TYPE_STUDY_RECOMMENDATION = 'study_recommendation'
    TYPE_ASSESSMENT_ALERT = 'assessment_alert'
    TYPE_GRADING_NEEDED = 'grading_needed'

    TYPE_CHOICES = [
        (TYPE_COURSE_UPDATE, 'Course Update'),
        (TYPE_ASSIGNMENT, 'Assignment'),
        (TYPE_GRADE, 'Grade'),
        (TYPE_ENROLLMENT, 'Enrollment'),
        (TYPE_CERTIFICATE, 'Certificate'),
        (TYPE_ANNOUNCEMENT, 'Announcement'),
        (TYPE_REMINDER, 'Reminder'),
        (TYPE_SYSTEM, 'System'),
        (TYPE_EXAM_RESULT, 'Exam Result'),
        (TYPE_QUIZ_RESULT, 'Quiz Result'),
        (TYPE_PRACTICE_RESULT, 'Practice Result'),
        (TYPE_STUDY_RECOMMENDATION, 'Study Recommendation'),
        (TYPE_ASSESSMENT_ALERT, 'Exam & Quiz Alert'),
        (TYPE_GRADING_NEEDED, 'Grading Needed'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications'
    )

    notification_type = models.CharField(max_length=32, choices=TYPE_CHOICES, default=TYPE_SYSTEM)
    title = models.CharField(max_length=255)
    message = models.TextField()

    # Link
    action_url = models.CharField(max_length=500, blank=True)
    action_text = models.CharField(max_length=100, blank=True)

    # Related object
    related_object_type = models.CharField(max_length=100, blank=True)
    related_object_id = models.CharField(max_length=255, blank=True)
    idempotency_key = models.CharField(max_length=120, unique=True, null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    # Status
    is_read = models.BooleanField(default=False)
    is_important = models.BooleanField(default=False)

    # Delivery
    delivered_via_push = models.BooleanField(default=False)
    delivered_via_email = models.BooleanField(default=False)
    delivered_via_sms = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'notifications'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'is_read', '-created_at']),
            models.Index(fields=['notification_type', '-created_at']),
        ]

    def __str__(self):
        return f"{self.recipient} - {self.title}"


class NotificationPreference(models.Model):
    """User notification preferences."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notification_preferences'
    )

    # Channel preferences
    email_course_updates = models.BooleanField(default=True)
    email_assignments = models.BooleanField(default=True)
    email_grades = models.BooleanField(default=True)
    email_announcements = models.BooleanField(default=True)

    push_course_updates = models.BooleanField(default=True)
    push_assignments = models.BooleanField(default=True)
    push_grades = models.BooleanField(default=True)
    push_announcements = models.BooleanField(default=True)

    # Assessment & study recommendation preferences
    email_exam_alerts = models.BooleanField(default=True)
    email_study_recommendations = models.BooleanField(default=True)
    sms_exam_alerts = models.BooleanField(default=True)
    sms_study_recommendations = models.BooleanField(default=True)
    inapp_study_recommendations = models.BooleanField(default=True)
    # Web push to this user's subscribed devices (apps/notifications/push.py)
    push_exam_alerts = models.BooleanField(default=True)
    push_study_recommendations = models.BooleanField(default=True)

    # Digest
    daily_digest = models.BooleanField(default=False)
    weekly_digest = models.BooleanField(default=True)
    last_digest_sent_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'notification_preferences'

    def __str__(self):
        return f"Preferences for {self.user}"


class SmsMessage(models.Model):
    """One outgoing SMS and its delivery state (apps/notifications/sms.py).

    States are what we actually know: `queued` (waiting -- e.g. the server is
    offline), `sending` (claimed by a worker), `submitted` (the gateway took
    the request but said nothing definite), `accepted` (the gateway accepted
    it and gave a reference), `delivered` / `failed` (only from a delivery
    report, or a permanent error), `cancelled`. Accepted is NOT delivered.

    The text is stored Fernet-encrypted (`body_enc`) only until a final
    state, then wiped; admins see `body_preview`, which never contains a
    verification code.
    """
    STATUS_QUEUED = 'queued'
    STATUS_SENDING = 'sending'
    STATUS_SUBMITTED = 'submitted'
    STATUS_ACCEPTED = 'accepted'
    STATUS_DELIVERED = 'delivered'
    STATUS_FAILED = 'failed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_QUEUED, 'Queued'),
        (STATUS_SENDING, 'Sending'),
        (STATUS_SUBMITTED, 'Submitted to gateway'),
        (STATUS_ACCEPTED, 'Accepted by provider'),
        (STATUS_DELIVERED, 'Delivered'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_CANCELLED, 'Cancelled'),
    ]
    FINAL_STATUSES = (STATUS_DELIVERED, STATUS_FAILED, STATUS_CANCELLED)

    PURPOSE_CHOICES = [
        ('verification', 'Phone verification'),
        ('registration', 'Registration'),
        ('institution', 'Institution application'),
        ('teacher', 'Teacher registration'),
        ('enrollment', 'Enrollment'),
        ('guardian', 'Guardian link'),
        ('announcement', 'Announcement'),
        ('exam_alert', 'Exam & quiz alert'),
        ('study_nudge', 'Study recommendation'),
        ('voucher', 'Voucher code'),
        ('test', 'Test message'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                  null=True, blank=True, related_name='sms_messages')
    phone = models.CharField(max_length=20)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    body_preview = models.CharField(max_length=320)
    body_enc = models.BinaryField(null=True, blank=True, editable=False)
    # Caller-chosen key so a retried request never queues the same SMS twice.
    idempotency_key = models.CharField(max_length=120, unique=True, null=True, blank=True)

    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=120, blank=True)
    provider = models.CharField(max_length=30, blank=True)
    provider_message_id = models.CharField(max_length=120, blank=True, db_index=True)
    # What the text carried, for the outgoing-SMS log: for a voucher, the
    # price of the code, its currency and the sale receipt number.
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    reference = models.CharField(max_length=40, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    failed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'sms_messages'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'next_attempt_at']),
            models.Index(fields=['phone', 'created_at']),
        ]

    def __str__(self):
        return f'SMS {self.purpose} ({self.status})'


class PushSubscription(models.Model):
    """One browser/device subscribed to Web Push for one user (apps/notifications/webpush.py).
    `endpoint` is a push-service URL; p256dh/auth are the browser's public key and secret.
    Never serialised back to a client beyond the endpoint the browser already has."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='push_subscriptions')
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=64)
    user_agent = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    failure_count = models.PositiveSmallIntegerField(default=0)
    last_success_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'notification_push_subscriptions'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['user', 'is_active'])]

    def __str__(self):
        return f'{self.user_id} push {self.endpoint[:40]}'
