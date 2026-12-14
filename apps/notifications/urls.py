from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import NotificationViewSet, NotificationPreferenceViewSet

router = DefaultRouter()
router.register(r'notifications', NotificationViewSet, basename='notification')
router.register(r'notification-preferences', NotificationPreferenceViewSet, basename='notification-preference')

pref_singleton = NotificationPreferenceViewSet.as_view({
    'get': 'list',
    'post': 'partial_update_me',
    'patch': 'partial_update_me',
    'put': 'update_me',
})

urlpatterns = [
    path('notification-preferences/', pref_singleton, name='notification-preference-me'),
    path('', include(router.urls)),
]
