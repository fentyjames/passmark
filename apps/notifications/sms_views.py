"""SMS delivery-status console (platform staff) and the gateway's
delivery-report webhook. Numbers are masked and texts are previews only."""
import csv
import hmac
from datetime import date, timezone as dt_timezone

from django.db.models import Count, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import IsPlatformStaff, IsSuperAdmin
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
        'amount': f'{m.amount:.2f}' if m.amount is not None else None,
        'currency': m.currency, 'reference': m.reference,
    }


def _day(raw):
    try:
        return date.fromisoformat(str(raw or '').strip()[:10])
    except ValueError:
        return None


def _filtered(params):
    qs = SmsMessage.objects.all()
    if params.get('status'):
        qs = qs.filter(status=params['status'])
    if params.get('purpose'):
        qs = qs.filter(purpose=params['purpose'])
    digits = ''.join(c for c in str(params.get('phone') or '') if c.isdigit())
    if digits:
        qs = qs.filter(phone__contains=digits)
    ref = str(params.get('reference') or '').strip()
    if ref:
        qs = qs.filter(reference__icontains=ref)
    start, end = _day(params.get('date_from')), _day(params.get('date_to'))
    if start:
        qs = qs.filter(created_at__date__gte=start)
    if end:
        qs = qs.filter(created_at__date__lte=end)
    return qs


_NOT_SENT = (SmsMessage.STATUS_FAILED, SmsMessage.STATUS_CANCELLED)


def _summary(qs):
    """Totals for the filtered log. Voucher value counts each code once (a
    resend is a second text, not a second sale) and leaves out texts that
    never went out (failed or cancelled)."""
    vouchers = qs.filter(purpose='voucher')
    sent = vouchers.exclude(status__in=_NOT_SENT).exclude(amount=None)
    per_code = {}
    for ref, amount, currency in sent.values_list('reference', 'amount', 'currency'):
        per_code.setdefault(ref or object(), (amount, currency))
    totals = {}
    for amount, currency in per_code.values():
        t = totals.setdefault(currency, [0, 0])
        t[0] += amount
        t[1] += 1
    return {
        'messages': qs.count(),
        'voucher_messages': vouchers.count(),
        'voucher_codes': len(per_code),
        'voucher_value': [{'currency': c, 'total': f'{v[0]:.2f}', 'codes': v[1]}
                          for c, v in sorted(totals.items())],
    }


_PURPOSES = dict(SmsMessage.PURPOSE_CHOICES)
_STATUSES = dict(SmsMessage.STATUS_CHOICES)


def _csv(qs):
    from utils.csv_export import _escape_formula
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    stamp = timezone.localtime().strftime('%Y%m%d-%H%M')
    resp['Content-Disposition'] = f'attachment; filename="passmark-sms-log-{stamp}.csv"'
    resp.write('\ufeff')       # so Excel reads it as UTF-8
    w = csv.writer(resp)
    w.writerow(['Sent at (UTC)', 'To', 'Purpose', 'Status', 'Amount', 'Currency', 'Receipt',
                'Message', 'Error', 'Gateway', 'Attempts'])
    for m in qs.order_by('-created_at')[:20000]:
        w.writerow([
            m.created_at.astimezone(dt_timezone.utc).strftime('%Y-%m-%d %H:%M'), mask_phone(m.phone),
            _PURPOSES.get(m.purpose, m.purpose), _STATUSES.get(m.status, m.status),
            f'{m.amount:.2f}' if m.amount is not None else '', m.currency, _escape_formula(m.reference or ''),
            # A leading = + - @ (or tab/CR) would make a spreadsheet run the cell as a formula.
            _escape_formula('' if m.purpose == 'verification' else (m.body_preview or '')),
            _escape_formula(m.last_error or ''), m.provider, m.attempts,
        ])
    return resp


class SmsMessageListView(APIView):
    permission_classes = [IsPlatformStaff]

    def get(self, request):
        qs = _filtered(request.query_params)
        if request.query_params.get('export') == 'csv':
            return _csv(qs)
        counts = dict(SmsMessage.objects.values_list('status').annotate(n=Count('id')))
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs.order_by('-created_at'), request, view=self)
        resp = paginator.get_paginated_response([_row(m) for m in page])
        resp.data['config'] = sms.configuration()
        resp.data['counts'] = counts
        resp.data['summary'] = _summary(qs)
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


class SmsBroadcastView(APIView):
    """POST {audience, text, service_notice?, dry_run?, confirm_count?, request_id?}.
    dry_run returns who would get it; otherwise queues the alert."""
    permission_classes = [IsSuperAdmin]

    def post(self, request):
        from . import broadcast
        d = request.data if isinstance(request.data, dict) else {}
        audience = str(d.get('audience') or 'all')
        text = d.get('text') or ''
        service = d.get('service_notice') in (True, 'true', '1', 1)
        try:
            if d.get('dry_run') in (True, 'true', '1', 1):
                return Response(broadcast.preview(audience, text, service))
            out = broadcast.send(request.user, audience, text, service_notice=service,
                                 confirm_count=d.get('confirm_count'),
                                 request_id=d.get('request_id') or '', request=request)
        except broadcast.BroadcastError as exc:
            return Response({'detail': exc.detail or exc.code, 'error_type': exc.code},
                            status=exc.status)
        except (TypeError, ValueError):
            return Response({'detail': 'Check the preview and send again.', 'error_type': 'recipients_changed'},
                            status=status.HTTP_409_CONFLICT)
        return Response(out, status=status.HTTP_201_CREATED)
