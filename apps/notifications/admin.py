from django.contrib import admin
from .models import Notification, NotificationPreference, SmsMessage

@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ['recipient', 'notification_type', 'title', 'is_read', 'created_at']
    list_filter = ['notification_type', 'is_read', 'is_important', 'created_at']
    search_fields = ['recipient__email', 'title', 'message']

@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ['user', 'daily_digest', 'weekly_digest']
    search_fields = ['user__email']


@admin.register(SmsMessage)
class SmsMessageAdmin(admin.ModelAdmin):
    """Read-only: delivery is managed by apps/notifications/sms.py. The
    encrypted text is never shown."""
    list_display = ['created_at', 'purpose', 'status', 'attempts', 'provider', 'last_error']
    list_filter = ['status', 'purpose', 'provider']
    exclude = ['body_enc']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

