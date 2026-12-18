"""Mounted at /api/v1/exam-bank/ (config/urls.py)."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import access_views, certificate_views, full_exam_views, report_views, review_views, views

router = DefaultRouter()
router.register(r'papers', views.ExamPaperViewSet, basename='exambank-paper')
router.register(r'questions', views.ExamQuestionViewSet, basename='exambank-question')
router.register(r'jobs', views.ExamBankJobViewSet, basename='exambank-job')
# Exam access admin (access_views.py; tenant rules in services/exam_admin.py)
router.register(r'durations', access_views.DurationViewSet, basename='exambank-duration')
router.register(r'policies', access_views.PolicyViewSet, basename='exambank-policy')
router.register(r'codes', access_views.CodeViewSet, basename='exambank-code')
router.register(r'mocks', access_views.MockViewSet, basename='exambank-mock')
router.register(r'full-exams', full_exam_views.FullExamViewSet, basename='exambank-full-exam')

urlpatterns = [
    path('overview/', views.overview, name='exambank-overview'),
    path('templates/download/', views.download_template, name='exambank-template-download'),
    path('meta/', views.meta, name='exambank-meta'),
    path('reviewers/', views.list_reviewers, name='exambank-reviewers'),
    path('ai-generate/', views.ai_generate, name='exambank-ai-generate'),
    path('attempts/', views.attempts, name='exambank-attempts'),
    path('progress/', views.progress_api, name='exambank-progress'),
    path('certificates/', certificate_views.certificate_list, name='exambank-certificates'),
    path('certificates/<str:code>/revoke/', certificate_views.certificate_revoke, name='exambank-certificate-revoke'),
    path('review/', review_views.review_list, name='exambank-review'),
    path('review/bookmark/', review_views.review_bookmark, name='exambank-review-bookmark'),
    path('review/dismiss/', review_views.review_dismiss, name='exambank-review-dismiss'),
    path('catalog/', views.catalog_api, name='exambank-catalog'),
    path('sessions/', views.sessions_api, name='exambank-sessions'),
    path('sessions/<uuid:session_id>/', views.session_detail, name='exambank-session'),
    path('sessions/<uuid:session_id>/answers/', views.session_answers, name='exambank-session-answers'),
    path('sessions/<uuid:session_id>/submit/', views.session_submit, name='exambank-session-submit'),
    path('sessions/<uuid:session_id>/retake/', views.session_retake, name='exambank-session-retake'),
    path('sessions/<uuid:session_id>/written/', full_exam_views.written_autosave, name='exambank-session-written'),
    path('sessions/<uuid:session_id>/written/photo/', full_exam_views.written_photo,
         name='exambank-session-written-photo'),
    path('marking/', full_exam_views.marking_queue, name='exambank-marking'),
    path('marking/answers/<uuid:answer_id>/confirm/', full_exam_views.marking_confirm,
         name='exambank-marking-confirm'),
    path('marking/<uuid:session_id>/', full_exam_views.marking_script, name='exambank-marking-script'),
    path('marking/<uuid:session_id>/confirm-all/', full_exam_views.marking_confirm_all,
         name='exambank-marking-confirm-all'),
    path('written-answers/<uuid:answer_id>/photo/', full_exam_views.written_answer_photo,
         name='exambank-written-answer-photo'),
    # Exam access: visitors, entitlement status, codes, purchases, reports
    path('durations/preview/', access_views.duration_preview, name='exambank-duration-preview'),
    path('visitors/start/', access_views.visitor_start, name='exambank-visitor-start'),
    path('visitors/verify/', access_views.visitor_verify, name='exambank-visitor-verify'),
    path('visitors/sign-out/', access_views.visitor_sign_out, name='exambank-visitor-sign-out'),
    path('visitors/me/', access_views.visitor_me, name='exambank-visitor-me'),
    path('access/status/', access_views.access_status, name='exambank-access-status'),
    path('access/redeem/', access_views.access_redeem, name='exambank-access-redeem'),
    path('access/purchase/', access_views.access_purchase, name='exambank-access-purchase'),
    path('access/verify-contact/start/', access_views.access_verify_contact_start,
         name='exambank-access-verify-contact-start'),
    path('access/verify-contact/confirm/', access_views.access_verify_contact_confirm,
         name='exambank-access-verify-contact-confirm'),
    # before the router, so 'public' is never read as a mock id
    path('mocks/public/', access_views.public_mocks, name='exambank-mocks-public'),
    path('exam-reports/summary/', access_views.exam_reports_summary, name='exambank-exam-reports-summary'),
    path('question-reports/', report_views.question_reports, name='exambank-question-reports'),
    path('question-reports/resolve/', report_views.question_reports_resolve,
         name='exambank-question-reports-resolve'),
    path('paper-view/<uuid:paper_id>/', views.paper_view_meta, name='exambank-paper-view'),
    path('paper-view/<uuid:paper_id>/page/<int:number>/', views.paper_view_page,
         name='exambank-paper-view-page'),
    # before the router, so 'catalog' is never read as a full exam id
    path('full-exams/catalog/', full_exam_views.full_exam_catalog, name='exambank-full-exam-catalog'),
    path('full-exams/<uuid:full_exam_id>/start/', full_exam_views.full_exam_start,
         name='exambank-full-exam-start'),
    path('full-exam-attempts/<uuid:attempt_id>/', full_exam_views.full_exam_attempt_detail,
         name='exambank-full-exam-attempt'),
    path('full-exam-attempts/<uuid:attempt_id>/next/', full_exam_views.full_exam_attempt_next,
         name='exambank-full-exam-attempt-next'),
    path('full-exam-attempts/<uuid:attempt_id>/stop/', full_exam_views.full_exam_attempt_stop,
         name='exambank-full-exam-attempt-stop'),
    path('', include(router.urls)),
]
