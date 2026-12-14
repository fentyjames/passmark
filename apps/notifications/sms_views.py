"""SMS delivery-status console (platform staff) and the gateway's
delivery-report webhook. Numbers are masked and texts are previews only."""
import hmac

from django.db.models import Count, Q
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import IsPlatformStaff
from apps.accounts.phone import mask_phone
from utils.pagination import StandardPagination

from . import sms
from .models import SmsMessage


def _row(m):
    return {
        'id': str(m.id), 'phone': mask_phone(m.phone), 'purpose': m.purpose,
        'preview': m.body_preview if m.purpose != 'verification' else '',
        'status': m.status, 'attempts': m.attempts, 'last_error': m.last_error,
        'provider': m.provider, 'has_provider_reference': bool(m.provider_message_id),
        'created_at': m.created_at, 'submitted_at': m.submitted_at,
        'delivered_at': m.delivered_at, 'failed_at': m.failed_at,
        'next_attempt_at': m.next_attempt_at if m.status == SmsMessage.STATUS_QUEUED else None,
        'can_retry': m.status == SmsMessage.STATUS_FAILED and bool(m.body_enc),
        'can_cancel': m.status == SmsMessage.STATUS_QUEUED,
    }


class SmsMessageListView(APIView):
    permission_classes = [IsPlatformStaff]

    def get(self, request):
        qs = SmsMessage.objects.all()
        st = request.query_params.get('status')
        if st:
            qs = qs.filter(status=st)
        purpose = request.query_params.get('purpose')
        if purpose:
            qs = qs.filter(purpose=purpose)
        counts = dict(SmsMessage.objects.values_list('status').annotate(n=Count('id')))
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs.order_by('-created_at'), request, view=self)
        resp = paginator.get_paginated_response([_row(m) for m in page])
        resp.data['config'] = sms.configuration()
        resp.data['counts'] = counts
        return resp


class SmsMessageActionView(APIView):
    permission_classes = [IsPlatformStaff]

    def post(self, request, pk, op):
        msg = SmsMessage.objects.filter(pk=pk).first()
        if msg is None:
            return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        done = sms.retry(msg) if op == 'retry' else sms.cancel(msg) if op == 'cancel' else None
        if done is None:
            return Response({'detail': 'Unknown action.'}, status=status.HTTP_404_NOT_FOUND)
        if not done:
            return Response({'detail': 'This message cannot be changed now.'},
                            status=status.HTTP_409_CONFLICT)
        record_admin_action(request.user, f'SMS_{op.upper()}', 'SmsMessage', str(msg.pk),
                            after={'status': msg.status}, request=request)
        return Response(_row(msg))


class SmsDeliveryReportView(APIView):
    """POST {provider_message_id, status: delivered|failed, error?} with header
    X-SMS-Webhook-Secret. Fails closed when no secret is configured."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request):
        secret = sms.webhook_secret()
        given = request.headers.get('X-SMS-Webhook-Secret', '')
        if not secret or not hmac.compare_digest(secret.encode(), given.encode()):
            return Response({'detail': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)
        data = request.data if isinstance(request.data, dict) else {}
        ref = str(data.get('provider_message_id') or data.get('id') or '')[:120]
        state = str(data.get('status') or '').lower()
        error = str(data.get('error') or '')[:60]
        msg = sms.apply_delivery_report(ref, state, error)
        return Response({'matched': msg is not None})
