"""PassMark Online Main DRF API Router."""
from django.http import JsonResponse
from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.accounts.mfa_views import (
    MFAActivateView,
    MFADisableView,
    MFALoginVerifyView,
    MFARegenerateRecoveryCodesView,
    MFASetupView,
    MFAStatusView,
)
from apps.accounts.my_sessions_views import MySessionsViewSet
from apps.accounts.session_admin_views import (
    SessionAdminAttemptViewSet,
    SessionAdminDeviceViewSet,
    SessionAdminMetaViewSet,
    SessionAdminReportViewSet,
    SessionAdminSessionViewSet,
    SessionAdminUserViewSet,
)
from apps.accounts.user_admin_views import (
    PasswordResetConfirmView,
    PasswordResetMFAView,
    PasswordResetRequestView,
    UserAdminViewSet,
)
from apps.accounts.views import (
    AcademicConsultationViewSet,
    AuditLogViewSet,
    CampusMembershipViewSet,
    CampusTransferViewSet,
    CampusViewSet,
    GroupMemberViewSet,
    GroupViewSet,
    GuardianLinkViewSet,
    IdDocumentView,
    InstitutionalRoleViewSet,
    OrganizationGroupViewSet,
    OrganizationViewSet,
    ParentAbsenceExplanationViewSet,
    ParentTransferRequestViewSet,
    PermissionEscalationViewSet,
    RegisterView,
    TemporaryPermissionViewSet,
    UserRoleAssignmentViewSet,
    UserViewSet,
)
from apps.analytics.views import AnalyticsViewSet, SystemConfigViewSet
from apps.notifications.views import NotificationPreferenceViewSet, NotificationViewSet
from apps.quizzes.views import QuestionBankViewSet, QuestionViewSet, QuizAttemptViewSet, QuizViewSet

router = DefaultRouter()

router.register(r'users', UserViewSet, basename='user')
router.register(r'organizations', OrganizationViewSet, basename='organization')
router.register(r'organization-groups', OrganizationGroupViewSet, basename='organization-group')
router.register(r'campuses', CampusViewSet, basename='campus')
router.register(r'campus-memberships', CampusMembershipViewSet, basename='campus-membership')
router.register(r'campus-transfers', CampusTransferViewSet, basename='campus-transfer')
router.register(r'institutional-roles', InstitutionalRoleViewSet, basename='institutional-role')
router.register(r'role-assignments', UserRoleAssignmentViewSet, basename='role-assignment')
router.register(r'temporary-permissions', TemporaryPermissionViewSet, basename='temporary-permission')
router.register(r'permission-escalations', PermissionEscalationViewSet, basename='permission-escalation')
router.register(r'parent-absences', ParentAbsenceExplanationViewSet, basename='parent-absence')
router.register(r'parent-transfers', ParentTransferRequestViewSet, basename='parent-transfer')
router.register(r'academic-consultations', AcademicConsultationViewSet, basename='academic-consultation')
router.register(r'groups', GroupViewSet, basename='group')
router.register(r'group-members', GroupMemberViewSet, basename='group-member')
router.register(r'guardian-links', GuardianLinkViewSet, basename='guardian-link')
router.register(r'audit-logs', AuditLogViewSet, basename='audit-log')
router.register(r'user-admin', UserAdminViewSet, basename='user-admin')
router.register(r'session-admin/sessions', SessionAdminSessionViewSet, basename='session-admin-session')
router.register(r'session-admin/devices', SessionAdminDeviceViewSet, basename='session-admin-device')
router.register(r'session-admin/attempts', SessionAdminAttemptViewSet, basename='session-admin-attempt')
router.register(r'session-admin/users', SessionAdminUserViewSet, basename='session-admin-user')
router.register(r'session-admin/reports', SessionAdminReportViewSet, basename='session-admin-report')
router.register(r'session-admin', SessionAdminMetaViewSet, basename='session-admin')
router.register(r'sessions/mine', MySessionsViewSet, basename='my-session')

router.register(r'quizzes', QuizViewSet, basename='quiz')
router.register(r'question-banks', QuestionBankViewSet, basename='question-bank')
router.register(r'quiz-attempts', QuizAttemptViewSet, basename='quiz-attempt')

router.register(r'notifications', NotificationViewSet, basename='notification')
router.register(r'notification-preferences', NotificationPreferenceViewSet, basename='notification-preference')

router.register(r'analytics', AnalyticsViewSet, basename='analytics')
router.register(r'system-config', SystemConfigViewSet, basename='system-config')

question_list = QuestionViewSet.as_view({'get': 'list', 'post': 'create'})
question_detail = QuestionViewSet.as_view({
    'get': 'retrieve', 'put': 'update', 'patch': 'partial_update', 'delete': 'destroy'
})


def ping_view(request):
    return JsonResponse({'status': 'ok', 'platform': 'PassMark Online'})


pref_singleton = NotificationPreferenceViewSet.as_view({
    'get': 'list',
    'post': 'partial_update_me',
    'patch': 'partial_update_me',
    'put': 'update_me',
})

from apps.accounts.social_views import (  # noqa: E402
    SocialIdentityView, SocialLinkView, SocialNonceView, SocialSignInView,
)

urlpatterns = [
    path('notification-preferences/', pref_singleton, name='notification-preference-me'),
] + router.urls + [
    path('auth/register/', RegisterView.as_view(), name='register'),
    path('auth/password-reset/request/', PasswordResetRequestView.as_view(), name='password-reset-request'),
    path('auth/password-reset/mfa/', PasswordResetMFAView.as_view(), name='password-reset-mfa'),
    path('auth/password-reset/confirm/', PasswordResetConfirmView.as_view(), name='password-reset-confirm'),
    path('auth/mfa/verify/', MFALoginVerifyView.as_view(), name='mfa-login-verify'),
    path('auth/social/nonce/', SocialNonceView.as_view(), name='social-nonce'),
    path('auth/social/link/', SocialLinkView.as_view(), name='social-link'),
    path('auth/google/', SocialSignInView.as_view(provider='google'), name='google-sign-in'),
    path('auth/apple/', SocialSignInView.as_view(provider='apple'), name='apple-sign-in'),
    path('users/me/sign-in-methods/<str:provider>/', SocialIdentityView.as_view(), name='social-identity'),
    path('users/<uuid:pk>/id-document/', IdDocumentView.as_view(), name='user-id-document'),
    path('users/me/mfa/', MFAStatusView.as_view(), name='mfa-status'),
    path('users/me/mfa/setup/', MFASetupView.as_view(), name='mfa-setup'),
    path('users/me/mfa/activate/', MFAActivateView.as_view(), name='mfa-activate'),
    path('users/me/mfa/disable/', MFADisableView.as_view(), name='mfa-disable'),
    path('users/me/mfa/recovery-codes/regenerate/', MFARegenerateRecoveryCodesView.as_view(), name='mfa-recovery-regenerate'),
    path('ping/', ping_view, name='ping'),
    path('quizzes/<uuid:quiz_id>/questions/', question_list, name='quiz-question-list'),
    path('quizzes/<uuid:quiz_id>/questions/<uuid:pk>/', question_detail, name='quiz-question-detail'),
]
