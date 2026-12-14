"""
Accounts App URL Configuration
"""
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import UserViewSet, OrganizationViewSet, GroupViewSet, GroupMemberViewSet

router = DefaultRouter()
router.register(r'users', UserViewSet, basename='user')
router.register(r'organizations', OrganizationViewSet, basename='organization')
router.register(r'groups', GroupViewSet, basename='group')
router.register(r'group-members', GroupMemberViewSet, basename='group-member')

urlpatterns = [
    path('', include(router.urls)),
]
