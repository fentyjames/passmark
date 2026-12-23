"""PassMark Online Root URL Configuration."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.urls import include, path
from django.views.generic import RedirectView
from django.views.i18n import JavaScriptCatalog
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from apps.accounts.admin_mfa import admin_mfa_challenge
from apps.accounts.institution_dashboard import (
    InstitutionDashboardApiView,
    admin_institutions_page_view,
    institution_dashboard_view,
)
from apps.accounts.mfa_views import MFATokenObtainPairView
from apps.accounts.permissions import (
    can_manage_platform_config,
    can_open_session_console,
    capability_page,
    role_page,
)
from apps.accounts.session_views import SessionLogoutView, SessionTokenRefreshView
from apps.accounts.family_views import family_page
from apps.accounts.views import organizations_directory_view
from apps.billing import views as billing_views
from apps.billing import promo_views as billing_promo_views
from apps.billing import seat_views as billing_seat_views
from apps.analytics import page_views as analytics_page_views
from apps.notifications import push_views as notification_push_views
from apps.core import contact_box, faq as faq_views, guide_video, hero_views, policies
from apps.core import staff_views
from apps.core import views as core_views
from apps.core.config_views import (
    PlatformConfigSectionView,
    PlatformConfigTestView,
    PlatformConfigView,
    PlatformSecretView,
)
from apps.core.health import HealthView
from apps.core.views import (
    AITutorTestView,
    AITutorUnloadView,
    NetworkDiagnosticsView,
    NetworkStatusView,
    ServiceControlActionView,
    ServiceControlView,
    ServiceSettingsView,
    UploadScanningSettingsView,
    UploadScanningTestView,
    service_worker_view,
)
from apps.exambank import report_views as exambank_report_views
from apps.exambank import review_views as exambank_review_views
from apps.exambank import certificate_views as exambank_certificate_views
from apps.exambank import study_views as exambank_study_views
from apps.exambank import full_exam_views
from apps.exambank import views as exambank_views
from apps.exambank.views import manage_page as exambank_manage_page
from apps.exambank.views import progress_page as exambank_progress_page
from apps.quizzes import views as quiz_views


def page(template):
    return lambda request, **kwargs: render(request, template)


def auth_page(template):
    return login_required(lambda request, **kwargs: render(request, template))


urlpatterns = [
    # Public & Candidate Surfaces
    path('', core_views.home_view, name='home'),
    path('login/', page('accounts/login.html'), name='login'),
    path('accounts/login/', page('accounts/login.html'), name='accounts-login'),
    path('register/', page('accounts/register.html'), name='signup'),
    path('reset-password/<str:uidb64>/<str:token>/', page('accounts/reset_password.html'), name='reset-password'),
    path('join/waiting/', page('accounts/join_waiting.html'), name='join-waiting'),
    path('dashboard/', core_views.dashboard_view, name='dashboard'),
    path('profile/', auth_page('accounts/profile.html'), name='profile'),
    path('settings/', auth_page('accounts/settings.html'), name='settings'),
    path('notifications/', auth_page('notifications/index.html'), name='notifications'),
    path('organizations/', organizations_directory_view, name='organizations-list'),
    path('faq/', faq_views.public_faq_page, name='faq'),
    path('install/', core_views.install_page, name='install'),
    path('ca.crt', core_views.download_root_ca, name='root-ca'),
    path('install-cert/', core_views.install_cert_page, name='install-cert'),
    path('about/', staff_views.about_us_view, name='about'),
    path('privacy/', policies.privacy_page, name='privacy'),
    path('terms/', policies.terms_page, name='terms'),
    path('refund-policy/', policies.refund_policy_page, name='refund-policy'),
    path('verify/result/', exambank_certificate_views.verify_result, name='verify-result-form'),
    path('verify/result/<str:code>/', exambank_certificate_views.verify_result, name='verify-result'),
    path('exams/certificates/<str:code>.pdf', exambank_certificate_views.certificate_pdf, name='exam-certificate-pdf'),
    path('audit/', role_page('dashboard/audit.html', ['auditor', 'admin', 'superadmin']), name='audit'),
    path('contact/', RedirectView.as_view(url='/#help', permanent=False), name='contact-redirect'),

    # Examination Practice, CBT Simulator & Unified Reports
    path('exams/practice/', exambank_views.national_exam_simulator_view, name='national-exam-simulator'),
    path('exams/full/<uuid:attempt_id>/', full_exam_views.full_exam_attempt_page, name='exam-full-attempt'),
    path('exams/full/<uuid:attempt_id>/result.pdf', full_exam_views.full_exam_result_pdf, name='exam-full-result-pdf'),
    path('exams/marking/', full_exam_views.marking_page, name='exam-marking'),
    path('exams/practice/paper/', exambank_views.visitor_practice_paper, name='exam-practice-visitor-paper'),
    path('curriculum/exam-practice/', exambank_views.national_exam_simulator_view, name='curriculum-exam-practice-alias'),
    path('exams/free/', exambank_views.free_exam_page, name='exam-free'),
    path('reports/', exambank_progress_page, name='reports'),
    path('family/', family_page, name='family'),
    path('exams/progress/', exambank_progress_page, name='exam-progress'),
    path('exams/review/', exambank_review_views.review_page, name='exam-review'),
    path('exams/plan/', exambank_study_views.plan_page, name='exam-plan'),
    path('exams/leaderboard/', exambank_study_views.leaderboard_page, name='exam-leaderboard'),
    path('exams/progress/report.pdf', exambank_views.student_report_pdf, name='exam-progress-pdf'),
    path('exams/progress/report.xlsx', exambank_views.student_report_pdf, {'fmt': 'xlsx'}, name='exam-progress-xlsx'),
    path('exams/progress/attempts/<uuid:attempt_id>/', exambank_views.attempt_page, name='exam-attempt-report'),
    path('exams/progress/attempts/<uuid:attempt_id>/pdf/', exambank_views.attempt_pdf, name='exam-attempt-pdf'),
    path('exams/progress/attempts/<uuid:attempt_id>/xlsx/', exambank_views.attempt_pdf, {'fmt': 'xlsx'}, name='exam-attempt-xlsx'),
    path('exams/reports/', exambank_views.class_reports_page, name='exam-class-reports'),
    path('admin-tools/exam-question-reports/', exambank_report_views.question_reports_page, name='exam-question-reports'),
    path('exams/reports/export/', exambank_views.class_reports_export, name='exam-class-reports-export'),
    path('exams/reports/students/<uuid:student_id>/pdf/', exambank_views.student_report_pdf, name='exam-student-report-pdf'),
    path('exams/reports/students/<uuid:student_id>/xlsx/', exambank_views.student_report_pdf, {'fmt': 'xlsx'}, name='exam-student-report-xlsx'),
    path('exams/reports/attempts/<uuid:attempt_id>/delete/', exambank_views.attempt_delete, name='exam-attempt-delete'),
    path('exams/reports/attempts/<uuid:attempt_id>/decide/', exambank_views.attempt_delete_decide, name='exam-attempt-delete-decide'),

    # Standalone Exam Quizzes & Authoring
    path('quizzes/', quiz_views.quiz_list_page, name='quizzes-list'),
    path('quizzes/<uuid:quiz_id>/', quiz_views.quiz_take_page, name='quiz-take'),
    path('teach/quizzes/', quiz_views.teach_quizzes_page, name='teach-quizzes'),

    # Subscriptions, Attempt Packs, Code Redemption & Billing
    path('redeem/', exambank_views.redeem_code_redirect_view, name='redeem-code'),
    path('pricing/', billing_views.pricing_page, name='pricing'),
    path('vendors/', billing_views.public_vendors_page, name='public-vendors'),
    path('billing/', billing_views.my_billing_page, name='my-billing'),
    path('billing/refer/', billing_promo_views.refer_page, name='billing-refer'),
    path('billing/return/<str:reference>/', billing_views.checkout_return_page, name='billing-checkout-return'),

    # Admin & Reviewer Consoles
    path('admin-tools/exam-bank/', exambank_manage_page, name='admin-exam-bank'),
    path('admin-tools/exam-access-codes/', exambank_views.access_codes_admin_page, name='admin-exam-access-codes'),
    path('admin-tools/exam-access-codes/stock/', exambank_views.voucher_stock_page, name='admin-voucher-stock'),
    path('admin-tools/exam-settings/', exambank_views.exam_settings_page, name='admin-exam-settings'),
    path('admin-tools/full-exams/', full_exam_views.full_exams_page, name='admin-full-exams'),
    path('admin-tools/exam-results/', exambank_views.admin_exam_results_page, name='admin-exam-results'),
    path('admin-tools/exam-results/export/', exambank_views.admin_exam_results_export, name='admin-exam-results-export'),
    path('admin-tools/exam-results/<uuid:session_id>/', exambank_views.admin_exam_session_detail, name='admin-exam-session-detail'),
    path('admin-tools/billing/', billing_views.admin_billing_page, name='admin-billing'),
    path('admin-tools/seats/', billing_seat_views.seats_page, name='admin-seats'),
    path('admin-tools/analytics/daily/', analytics_page_views.daily_trends_page, name='admin-daily-trends'),
    path('admin-tools/billing/gateways/', billing_views.admin_gateways_page, name='admin-billing-gateways'),
    path('admin-tools/vendors/', billing_views.admin_vendors_page, name='admin-vendors'),
    path('admin-tools/vendors/<uuid:vendor_id>/', billing_views.admin_vendor_detail_page, name='admin-vendor-detail'),
    path('admin-tools/finance/vouchers/', billing_views.admin_voucher_finance_page, name='admin-voucher-finance'),
    path('admin-tools/users/', role_page('admin_tools/users.html', ['admin', 'superadmin', 'auditor']), name='admin-users'),
    path('admin-tools/users/<uuid:user_id>/', role_page('admin_tools/user_detail.html', ['admin', 'superadmin', 'auditor']), name='admin-user-detail'),
    path('admin-tools/sessions/', capability_page('admin_tools/sessions.html', can_open_session_console), name='admin-sessions'),
    path('admin-tools/security/', role_page('admin_tools/security.html', ['superadmin']), name='admin-security'),
    path('admin-tools/sms/', role_page('admin_tools/sms.html', ['superadmin']), name='admin-sms'),
    path('admin-tools/system-config/', capability_page('admin_tools/system_config.html', can_manage_platform_config), name='admin-system-config'),
    path('admin-tools/hero-images/', hero_views.hero_images_page, name='admin-hero-images'),
    path('admin-tools/hero-images/upload/', hero_views.hero_images_upload, name='admin-hero-images-upload'),
    path('admin-tools/hero-images/reorder/', hero_views.hero_images_reorder, name='admin-hero-images-reorder'),
    path('admin-tools/hero-images/settings/', hero_views.hero_carousel_settings, name='admin-hero-carousel-settings'),
    path('admin-tools/hero-images/logo/', hero_views.platform_logo_upload, name='admin-platform-logo-upload'),
    path('admin-tools/hero-images/logo/remove/', hero_views.platform_logo_remove, name='admin-platform-logo-remove'),
    path('admin-tools/hero-images/video/', guide_video.guide_video_upload, name='admin-guide-video-upload'),
    path('admin-tools/hero-images/video/settings/', guide_video.guide_video_settings, name='admin-guide-video-settings'),
    path('admin-tools/hero-images/video/remove/', guide_video.guide_video_remove, name='admin-guide-video-remove'),
    path('admin-tools/hero-images/<uuid:pk>/update/', hero_views.hero_image_update, name='admin-hero-image-update'),
    path('admin-tools/hero-images/<uuid:pk>/toggle/', hero_views.hero_image_toggle, name='admin-hero-image-toggle'),
    path('admin-tools/hero-images/<uuid:pk>/delete/', hero_views.hero_image_delete, name='admin-hero-image-delete'),
    path('admin-tools/contact-box/', contact_box.contact_box_settings, name='admin-contact-box'),
    path('admin-tools/faq/', faq_views.admin_faq_page, name='admin-faq'),
    path('admin-tools/about/', staff_views.admin_about_page, name='admin-about'),
    path('admin-tools/about/update/', staff_views.admin_about_update, name='admin-about-update'),
    path('admin-tools/about/team/add/', staff_views.admin_staff_create, name='admin-staff-create'),
    path('admin-tools/about/team/reorder/', staff_views.admin_staff_reorder, name='admin-staff-reorder'),
    path('admin-tools/about/team/<uuid:pk>/update/', staff_views.admin_staff_update, name='admin-staff-update'),
    path('admin-tools/about/team/<uuid:pk>/toggle/', staff_views.admin_staff_toggle, name='admin-staff-toggle'),
    path('admin-tools/about/team/<uuid:pk>/delete/', staff_views.admin_staff_delete, name='admin-staff-delete'),
    path('admin-tools/faq/save/', faq_views.admin_faq_save, name='admin-faq-save'),
    path('admin-tools/faq/<uuid:pk>/toggle/', faq_views.admin_faq_toggle, name='admin-faq-toggle'),
    path('admin-tools/faq/<uuid:pk>/delete/', faq_views.admin_faq_delete, name='admin-faq-delete'),
    path('admin-tools/institutions/', admin_institutions_page_view, name='admin-institutions'),
    path('admin-tools/institution/', institution_dashboard_view, name='admin-institution-dashboard'),
    path('institution/dashboard/', institution_dashboard_view, name='institution-dashboard'),
    path('admin-tools/campuses/', role_page('admin_tools/campuses.html', ['admin', 'superadmin']), name='admin-campuses'),
    path('admin-tools/roles/', role_page('admin_tools/roles.html', ['admin', 'superadmin']), name='admin-roles'),

    # i18n, Service Worker Cleanup & Favicon
    path('i18n/', include('django.conf.urls.i18n')),
    path('jsi18n/', JavaScriptCatalog.as_view(), name='javascript-catalog'),
    path('sw.js', service_worker_view, name='sw'),
    path('favicon.ico', RedirectView.as_view(url='/static/icons/icon-192.png', permanent=True)),

    # Django Admin & OpenAPI Schema
    path('admin/mfa-challenge/', admin_mfa_challenge, name='admin-mfa-challenge'),
    path('admin/', admin.site.urls),
    path('api/v1/health/', HealthView.as_view(), name='health'),
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),

    # Auth & Platform Security APIs
    path('api/v1/auth/login/', MFATokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/v1/auth/refresh/', SessionTokenRefreshView.as_view(), name='token_refresh'),
    path('api/v1/auth/logout/', SessionLogoutView.as_view(), name='token_blacklist'),
    path('api/v1/security/upload-scanning/', UploadScanningSettingsView.as_view(), name='security-upload-scanning'),
    path('api/v1/security/upload-scanning/test/', UploadScanningTestView.as_view(), name='security-upload-scanning-test'),
    path('api/v1/security/services/<str:section>/', ServiceSettingsView.as_view(), name='security-services'),
    path('api/v1/security/ai-tutor/test/', AITutorTestView.as_view(), name='security-ai-tutor-test'),
    path('api/v1/security/ai-tutor/unload/', AITutorUnloadView.as_view(), name='security-ai-tutor-unload'),
    path('api/v1/security/network/', NetworkStatusView.as_view(), name='security-network'),
    path('api/v1/security/network/diagnostics/', NetworkDiagnosticsView.as_view(), name='security-network-diagnostics'),
    path('api/v1/security/service-control/', ServiceControlView.as_view(), name='security-service-control'),
    path('api/v1/security/service-control/<str:service>/<str:action>/', ServiceControlActionView.as_view(), name='security-service-control-action'),
    path('api/v1/platform-config/', PlatformConfigView.as_view(), name='platform-config'),
    path('api/v1/platform-config/sections/<str:section>/', PlatformConfigSectionView.as_view(), name='platform-config-section'),
    path('api/v1/platform-config/secrets/<str:name>/', PlatformSecretView.as_view(), name='platform-config-secret'),
    path('api/v1/platform-config/test/<str:target>/', PlatformConfigTestView.as_view(), name='platform-config-test'),

    # Domain APIs
    path('api/v1/sms/', include('apps.notifications.sms_urls')),
    path('api/v1/push/key/', notification_push_views.push_key, name='push-key'),
    path('api/v1/push/subscribe/', notification_push_views.push_subscribe, name='push-subscribe'),
    path('api/v1/push/unsubscribe/', notification_push_views.push_unsubscribe, name='push-unsubscribe'),
    path('api/v1/push/test/', notification_push_views.push_test, name='push-test'),
    path('api/v1/exam-bank/', include('apps.exambank.urls')),
    path('api/v1/billing/', include('apps.billing.urls')),
    path('api/v1/institution/dashboard/', InstitutionDashboardApiView.as_view(), name='api-institution-dashboard'),
    path('api/v1/', include('config.api_router')),
]

if getattr(settings, 'PROMETHEUS_ENABLED', False):
    urlpatterns += [path('', include('django_prometheus.urls'))]

if settings.DEBUG or getattr(settings, 'SERVE_MEDIA', False):
    import re
    from django.urls import re_path
    from config.ranged_media import serve_ranged
    urlpatterns += [
        re_path(
            r'^%s(?P<path>.*)$' % re.escape(settings.MEDIA_URL.lstrip('/')),
            serve_ranged,
            {'document_root': settings.MEDIA_ROOT},
        )
    ]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    try:
        import debug_toolbar
        urlpatterns = [path('__debug__/', include(debug_toolbar.urls))] + urlpatterns
    except ImportError:
        pass
