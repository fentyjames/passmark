"""
Notification Serializers for PassMark Online
"""
from urllib.parse import urlsplit

from django.urls import Resolver404, resolve
from rest_framework import serializers
from .models import Notification, NotificationPreference


def live_action_url(url):
    """`url`, or '' when it is a path on this site that no longer has a page.

    Old notifications keep links to retired pages (chat, courses, finance).
    """
    url = (url or '').strip()
    if url.startswith('/') and not url.startswith('//'):
        try:
            resolve(urlsplit(url).path)
        except Resolver404:
            return ''
    return url


class NotificationSerializer(serializers.ModelSerializer):
    """Notification serializer."""
    class Meta:
        model = Notification
        fields = [
            'id', 'notification_type', 'title', 'message',
            'action_url', 'action_text',
            'related_object_type', 'related_object_id',
            'metadata',
            'is_read', 'is_important',
            'delivered_via_push', 'delivered_via_email', 'delivered_via_sms',
            'created_at', 'read_at',
        ]
        read_only_fields = ['id', 'created_at']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['action_url'] = live_action_url(data['action_url'])
        return data


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    """Notification preference serializer."""
    sms_consent = serializers.BooleanField(source='user.sms_notifications', read_only=True)

    class Meta:
        model = NotificationPreference
        fields = [
            'email_course_updates', 'email_assignments',
            'email_grades', 'email_announcements',
            'email_exam_alerts', 'email_study_recommendations',
            'push_course_updates', 'push_assignments',
            'push_grades', 'push_announcements',
            'sms_exam_alerts', 'sms_study_recommendations',
            'inapp_study_recommendations',
            'push_exam_alerts', 'push_study_recommendations',
            'daily_digest', 'weekly_digest',
            'last_digest_sent_at', 'sms_consent',
        ]
        read_only_fields = ['last_digest_sent_at', 'sms_consent']
