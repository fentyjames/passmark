from django.urls import path

from .sms_views import SmsBroadcastView, SmsDeliveryReportView, SmsMessageActionView, SmsMessageListView

urlpatterns = [
    path('messages/', SmsMessageListView.as_view(), name='sms-messages'),
    path('messages/<uuid:pk>/<str:op>/', SmsMessageActionView.as_view(), name='sms-message-action'),
    path('broadcast/', SmsBroadcastView.as_view(), name='sms-broadcast'),
    path('delivery-report/', SmsDeliveryReportView.as_view(), name='sms-delivery-report'),
]
