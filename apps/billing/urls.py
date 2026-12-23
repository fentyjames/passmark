"""API routes for apps.billing mounted at /api/v1/billing/."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import promo_views, seat_views, vendors, views

router = DefaultRouter()
router.register(r'plans', views.ExamPlanViewSet, basename='billing-plan')
router.register(r'vendors', vendors.CodeVendorViewSet, basename='billing-vendor')

urlpatterns = [
    path('vendors/public/', vendors.public_vendors, name='billing-vendors-public'),
    path('vendors/mine/', vendors.my_vendor, name='billing-vendors-mine'),
    path('catalog/', views.catalog_and_methods, name='billing-catalog'),
    path('checkout/', views.checkout_start, name='billing-checkout'),
    path('promo/quote/', promo_views.promo_quote, name='billing-promo-quote'),
    path('me/', views.my_orders, name='billing-my-orders'),
    path('orders/<uuid:order_id>/proof/', views.submit_proof_api, name='billing-submit-proof'),
    path('orders/<uuid:order_id>/refund-request/', views.refund_request_create, name='billing-refund-request'),
    path('orders/<uuid:order_id>/receipt.pdf', views.download_receipt, name='billing-order-receipt'),
    path('webhooks/<str:provider>/<str:mode>/', views.gateway_webhook, name='billing-webhook'),
    # Admin endpoints
    path('admin/orders/', views.admin_orders_list, name='billing-admin-orders'),
    path('admin/orders/<uuid:order_id>/verify/', views.admin_verify_order, name='billing-admin-verify'),
    path('admin/orders/<uuid:order_id>/reject/', views.admin_reject_order, name='billing-admin-reject'),
    path('admin/orders/<uuid:order_id>/refund/', views.admin_refund_order, name='billing-admin-refund'),
    path('admin/orders/<uuid:order_id>/evidence/', views.admin_order_evidence, name='billing-admin-evidence'),
    path('admin/refund-requests/', views.admin_refund_requests, name='billing-admin-refund-requests'),
    path('admin/refund-requests/<uuid:request_id>/complete/', views.admin_refund_decide, {'decision': 'complete'},
         name='billing-admin-refund-complete'),
    path('admin/refund-requests/<uuid:request_id>/decline/', views.admin_refund_decide, {'decision': 'decline'},
         name='billing-admin-refund-decline'),
    path('seats/', seat_views.seat_licenses, name='billing-seats'),
    path('seats/<uuid:license_id>/', seat_views.seat_license_detail, name='billing-seat-detail'),
    path('seats/<uuid:license_id>/assign/', seat_views.seat_assign, name='billing-seat-assign'),
    path('seats/<uuid:license_id>/mark-paid/', seat_views.seat_mark_paid, name='billing-seat-mark-paid'),
    path('seats/<uuid:license_id>/cancel/', seat_views.seat_cancel, name='billing-seat-cancel'),
    path('seats/<uuid:license_id>/invoice.pdf', seat_views.seat_invoice_pdf, name='billing-seat-invoice'),
    path('seats/assignments/<uuid:assignment_id>/unassign/', seat_views.seat_unassign, name='billing-seat-unassign'),
    path('admin/promos/', promo_views.admin_promos, name='billing-admin-promos'),
    path('admin/promos/<uuid:promo_id>/toggle/', promo_views.admin_promo_toggle, name='billing-admin-promo-toggle'),
    path('admin/gateways/', views.admin_gateways_api, name='billing-admin-gateways'),
    path('admin/gateways/<str:provider>/test/', views.admin_gateway_test_api, name='billing-admin-gateway-test'),
    path('', include(router.urls)),
]
