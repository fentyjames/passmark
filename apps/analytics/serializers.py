"""
Analytics Serializers for PassMark Online
"""
from rest_framework import serializers
from .models import DailyAnalytics, SystemConfig


class DailyAnalyticsSerializer(serializers.ModelSerializer):
    """Daily analytics serializer."""
    class Meta:
        model = DailyAnalytics
        fields = [
            'id', 'date', 'total_users', 'new_users', 'active_users',
            'total_courses', 'new_courses', 'total_enrollments', 'new_enrollments',
            'total_lessons_viewed', 'total_quiz_attempts', 'total_assignments_submitted',
            'avg_session_duration_seconds', 'total_logins',
            'total_storage_used_mb',
            'exam_attempts', 'timed_exam_attempts', 'questions_answered', 'avg_exam_percentage',
            'quiz_attempts_submitted', 'published_questions', 'guest_trials', 'paid_orders',
            'revenue_by_currency', 'grants_issued', 'vouchers_redeemed', 'active_grants', 'computed_at',
        ]


class SystemConfigSerializer(serializers.ModelSerializer):
    """System config serializer."""
    class Meta:
        model = SystemConfig
        fields = ['id', 'key', 'value', 'description', 'is_active', 'updated_at']
        read_only_fields = ['id', 'updated_at']

    def validate_key(self, value):
        if value.startswith('security.'):
            raise serializers.ValidationError('Security settings are changed from the Security settings page.')
        return value
