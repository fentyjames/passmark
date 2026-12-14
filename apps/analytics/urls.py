from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import AnalyticsViewSet, SystemConfigViewSet

router = DefaultRouter()
router.register(r'analytics', AnalyticsViewSet, basename='analytics')
router.register(r'system-config', SystemConfigViewSet, basename='system-config')

app_name = 'analytics'   # ← Add this if missing

urlpatterns = [
    path('', include(router.urls)),
]
