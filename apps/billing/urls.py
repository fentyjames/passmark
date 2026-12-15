"""API routes for apps.billing mounted at /api/v1/billing/."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import vendors, views

router = DefaultRouter()
router.register(r'plans', views.ExamPlanViewSet, basename='billing-plan')
router.register(r'vendors', vendors.CodeVendorViewSet, basename='billing-vendor')

urlpatterns = [
    path('vendors/public/', vendors.public_vendors, name='billing-vendors-public'),
    path('vendors/mine/', vendors.my_vendor, name='billing-vendors-mine'),
    path('catalog/', views.catalog_and_methods, name='billing-catalog'),
    path('checkout/', views.checkout_start, name='billing-checkout'),
    path('me/', views.my_orders, name='billing-my-orders'),
    path('orders/<uuid:order_id>/proof/', views.submit_proof_api, name='billing-submit-proof'),
    path('orders/<uuid:order_id>/receipt.pdf', views.download_receipt, name='billing-order-receipt'),
    path('webhooks/<str:provider>/<str:mode>/', views.gateway_webhook, name='billing-webhook'),
    # Admin endpoints
    path('admin/orders/', views.admin_orders_list, name='billing-admin-orders'),
    path('admin/orders/<uuid:order_id>/verify/', views.admin_verify_order, name='billing-admin-verify'),
    path('admin/orders/<uuid:order_id>/reject/', views.admin_reject_order, name='billing-admin-reject'),
    path('admin/orders/<uuid:order_id>/refund/', views.admin_refund_order, name='billing-admin-refund'),
    path('admin/orders/<uuid:order_id>/evidence/', views.admin_order_evidence, name='billing-admin-evidence'),
    path('admin/gateways/', views.admin_gateways_api, name='billing-admin-gateways'),
    path('admin/gateways/<str:provider>/test/', views.admin_gateway_test_api, name='billing-admin-gateway-test'),
    path('', include(router.urls)),
]
