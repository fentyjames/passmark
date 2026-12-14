"""
Notification ViewSets for PassMark Online
"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.utils import timezone

from .models import Notification, NotificationPreference
from .serializers import NotificationSerializer, NotificationPreferenceSerializer
from apps.accounts.permissions import IsActiveUser

UNREAD_DEFAULT_LIMIT = 50
UNREAD_MAX_LIMIT = 100


class NotificationViewSet(viewsets.ModelViewSet):
    """Notification ViewSet."""
    serializer_class = NotificationSerializer
    permission_classes = [IsActiveUser]
    filterset_fields = ['notification_type', 'is_read', 'is_important']
    ordering_fields = ['created_at']
    ordering = ['-created_at']

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user)

    @action(detail=False, methods=['get'])
    def unread(self, request):
        """Unread notifications: the full count, but only the newest
        ``limit`` rows (default 50, at most 100) -- a user with thousands of
        unread notices used to get every one serialised on each bell poll."""
        notifications = self.get_queryset().filter(is_read=False)
        try:
            limit = int(request.query_params.get('limit', UNREAD_DEFAULT_LIMIT))
        except (TypeError, ValueError):
            limit = UNREAD_DEFAULT_LIMIT
        limit = max(1, min(limit, UNREAD_MAX_LIMIT))
        newest = notifications.order_by('-created_at')[:limit]
        serializer = self.get_serializer(newest, many=True)
        return Response({
            'count': notifications.count(),
            'notifications': serializer.data,
        })

    @action(detail=True, methods=['post'], url_path='mark_read')
    def read(self, request, pk=None):
        """Mark notification as read."""
        notification = self.get_object()
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save()
        return Response({"detail": "Notification marked as read."})

    @action(detail=True, methods=['post'], url_path='mark_unread')
    def mark_unread(self, request, pk=None):
        """Mark notification as unread."""
        notification = self.get_object()
        notification.is_read = False
        notification.read_at = None
        notification.save()
        return Response({"detail": "Notification marked as unread."})

    @action(detail=False, methods=['post'])
    def mark_all_read(self, request):
        """Mark all notifications as read."""
        self.get_queryset().filter(is_read=False).update(
            is_read=True, read_at=timezone.now()
        )
        return Response({"detail": "All notifications marked as read."})


class NotificationPreferenceViewSet(viewsets.ModelViewSet):
    """Notification preference ViewSet."""
    serializer_class = NotificationPreferenceSerializer
    permission_classes = [IsActiveUser]
    ordering = ['-updated_at']

    def get_queryset(self):
        return NotificationPreference.objects.filter(user=self.request.user).order_by('-updated_at')

    def get_object(self):
        preference, _created = NotificationPreference.objects.get_or_create(
            user=self.request.user
        )
        return preference

    def _sync_sms_consent(self, pref, incoming_data):
        has_exam = 'sms_exam_alerts' in incoming_data
        has_study = 'sms_study_recommendations' in incoming_data
        if not (has_exam or has_study):
            return
        was_consented = bool(getattr(self.request.user, 'sms_notifications', False))
        if not was_consented:
            exam_on = has_exam and bool(pref.sms_exam_alerts)
            study_on = has_study and bool(pref.sms_study_recommendations)
            if not (exam_on or study_on):
                return
            update_pref = []
            if not has_exam and pref.sms_exam_alerts:
                pref.sms_exam_alerts = False
                update_pref.append('sms_exam_alerts')
            if not has_study and pref.sms_study_recommendations:
                pref.sms_study_recommendations = False
                update_pref.append('sms_study_recommendations')
            if update_pref:
                pref.save(update_fields=update_pref + ['updated_at'])
            self.request.user.sms_notifications = True
            self.request.user.save(update_fields=['sms_notifications'])
            return

        want_sms = bool(pref.sms_exam_alerts or pref.sms_study_recommendations)
        if was_consented != want_sms:
            self.request.user.sms_notifications = want_sms
            self.request.user.save(update_fields=['sms_notifications'])

    def perform_update(self, serializer):
        pref = serializer.save()
        self._sync_sms_consent(pref, self.request.data)

    def _update_singleton(self, request, partial=True):
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(serializer.data)

    def partial_update_me(self, request, *args, **kwargs):
        return self._update_singleton(request, partial=True)

    def update_me(self, request, *args, **kwargs):
        return self._update_singleton(request, partial=False)

    def list(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_object())
        return Response(serializer.data)
