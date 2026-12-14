"""
Analytics Models for PassMark Online
"""
import uuid
from django.db import models
from django.conf import settings


class DailyAnalytics(models.Model):
    """Aggregated daily metrics."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    date = models.DateField(unique=True)

    # Users
    total_users = models.PositiveIntegerField(default=0)
    new_users = models.PositiveIntegerField(default=0)
    active_users = models.PositiveIntegerField(default=0)

    # Courses
    total_courses = models.PositiveIntegerField(default=0)
    new_courses = models.PositiveIntegerField(default=0)
    total_enrollments = models.PositiveIntegerField(default=0)
    new_enrollments = models.PositiveIntegerField(default=0)

    # Content
    total_lessons_viewed = models.PositiveIntegerField(default=0)
    total_quiz_attempts = models.PositiveIntegerField(default=0)
    total_assignments_submitted = models.PositiveIntegerField(default=0)

    # Engagement
    avg_session_duration_seconds = models.PositiveIntegerField(default=0)
    total_logins = models.PositiveIntegerField(default=0)

    # Storage
    total_storage_used_mb = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'daily_analytics'
        ordering = ['-date']

    def __str__(self):
        return f"Analytics for {self.date}"


class SystemConfig(models.Model):
    """Runtime configuration."""
    key = models.CharField(max_length=255, unique=True)
    value = models.JSONField(default=dict)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'system_config'

    def __str__(self):
        return self.key


class SystemSecret(models.Model):
    """An API key or password saved from System configuration
    (apps.core.secrets_store). Only the Fernet ciphertext is stored; `hint`
    is the last four characters of long keys so admins can tell keys apart.
    Never serialise `ciphertext`."""
    key = models.CharField(max_length=64, unique=True)
    ciphertext = models.BinaryField(editable=False)
    hint = models.CharField(max_length=4, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')

    class Meta:
        db_table = 'system_secrets'
        # Superadmins hold it by role; grantable to platform-level admins
        # (no organisation) through Django user_permissions.
        permissions = [
            ('systemconfig_manage', 'Can change platform system configuration'),
        ]

    def __str__(self):
        return self.key
