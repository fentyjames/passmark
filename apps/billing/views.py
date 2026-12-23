"""API and web views for PassMark Online plans, checkout, webhooks, receipts, and admin billing."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import csrf_exempt
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.response import Response

from apps.accounts.permissions import role_required
from . import gateway_config, refunds, services
from .gateways.base import GatewayError
from .models import ExamOrder, ExamPlan, RefundRequest
from .serializers import ExamOrderSerializer, ExamPlanSerializer, RefundRequestSerializer
from utils.ids import parse_uuid
from utils.throttling import CheckoutThrottle


class IsBillingAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return services.can_verify_orders(request.user)


class ExamPlanViewSet(viewsets.ModelViewSet):
    serializer_class = ExamPlanSerializer

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [permissions.AllowAny()]
        return [permissions.IsAuthenticated(), IsBillingAdmin()]

    def get_queryset(self):
        qs = ExamPlan.objects.all()
        if not services.can_verify_orders(self.request.user):
            qs = qs.filter(is_active=True)
        country = self.request.query_params.get('country')
        currency = self.request.query_params.get('currency')
        kind = self.request.query_params.get('kind')
        if country:
            qs = qs.filter(country_focus__in=[country.upper(), 'WA'])
        if currency:
            qs = qs.filter(currency=currency.upper())
        if kind in (ExamPlan.KIND_SUBSCRIPTION, ExamPlan.KIND_PACK):
            qs = qs.filter(plan_kind=kind)
        return qs


@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def catalog_and_methods(request):
    """Public pricing catalog + active payment methods for the viewer."""
    if not ExamPlan.objects.exists():
        services.seed_default_plans()
    is_super = bool(
        request.user
        and request.user.is_authenticated
        and (getattr(request.user, 'role', '') == 'superadmin' or request.user.is_superuser)
    )
    currency = request.query_params.get('currency')
    plans = ExamPlan.objects.filter(is_active=True)
    if currency:
        plans = plans.filter(currency=currency.upper())
    return Response({
        'plans': ExamPlanSerializer(plans, many=True).data,
        'payment_methods': gateway_config.public_methods(currency=currency, superadmin=is_super),
    })


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([CheckoutThrottle])
def checkout_start(request):
    plan_id = parse_uuid(request.data.get('plan_id') or request.data.get('plan'))
    gateway_key = str(request.data.get('gateway') or '').strip().lower()[:40]
    if plan_id is None:
        raise Http404
    plan = get_object_or_404(ExamPlan, pk=plan_id, is_active=True)
    beneficiary = None
    beneficiary_id = str(request.data.get('beneficiary_id') or '').strip()
    if beneficiary_id:
        from apps.accounts import guardians
        beneficiary = next((c for c in guardians.children_of(request.user) if str(c.pk) == beneficiary_id), None)
        if beneficiary is None:
            return Response({'detail': 'You can only pay for a child whose account is linked to yours and approved.',
                             'error_type': 'invalid_beneficiary', 'status_code': 400}, status=400)
    try:
        order, info = services.start_checkout(
            user=request.user,
            plan=plan,
            gateway_key=gateway_key,
            request=request,
            beneficiary=beneficiary,
            promo_code=request.data.get('promo_code') or '',
        )
    except GatewayError as exc:
        return Response({'detail': exc.message, 'error_type': exc.code, 'status_code': 502}, status=502)
    except ValidationError as exc:
        code = getattr(exc, 'code', None)
        error_type = code if isinstance(code, str) and code.startswith(('promo_', 'referrals_')) else 'invalid_checkout'
        return Response({'detail': ' '.join(exc.messages), 'error_type': error_type, 'status_code': 400}, status=400)
    return Response({'order': ExamOrderSerializer(order).data, 'checkout': info}, status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def my_orders(request):
    from apps.exambank.models import ExamAccessGrant
    from django.utils import timezone

    now = timezone.now()
    orders = ExamOrder.objects.filter(user=request.user).select_related(
        'user', 'plan', 'receipt', 'grant', 'beneficiary').prefetch_related('refund_requests')[:50]
    grants = ExamAccessGrant.objects.filter(user=request.user, revoked_at__isnull=True).order_by('-created_at')[:20]
    active_grants = [
        {
            'id': str(g.pk),
            'source': g.source,
            'attempts_allowed': g.attempts_allowed,
            'attempts_used': g.attempts_used,
            'attempts_left': g.attempts_left,
            'exam_types': g.exam_types,
            'subjects': g.subjects,
            'starts_at': g.starts_at,
            'expires_at': g.expires_at,
            'is_active': (g.starts_at <= now and (g.expires_at is None or g.expires_at > now) and (g.attempts_left is None or g.attempts_left > 0)),
        }
        for g in grants
    ]
    return Response({
        'orders': ExamOrderSerializer(orders, many=True).data,
        'grants': active_grants,
    })


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def submit_proof_api(request, order_id):
    order = get_object_or_404(ExamOrder, pk=order_id, user=request.user)
    try:
        order = services.submit_manual_proof(
            order,
            user=request.user,
            payer_reference=request.data.get('payer_reference', ''),
            payer_phone=request.data.get('payer_phone', ''),
            evidence_file=request.FILES.get('evidence_file'),
        )
    except ValidationError as exc:
        return Response({'detail': ' '.join(exc.messages), 'error_type': 'invalid_proof', 'status_code': 400}, status=400)
    return Response(ExamOrderSerializer(order).data)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def download_receipt(request, order_id):
    order = get_object_or_404(ExamOrder.objects.select_related('plan', 'user', 'beneficiary', 'grant'), pk=order_id)
    if order.user_id != request.user.pk and not services.can_verify_orders(request.user):
        raise Http404
    if order.status != ExamOrder.STATUS_PAID:
        return Response({'detail': 'Receipt is available only after payment is confirmed.'}, status=409)
    pdf_bytes = services.generate_receipt_pdf(order)
    resp = HttpResponse(pdf_bytes, content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="PassMark-Receipt-{order.reference}.pdf"'
    return resp


@csrf_exempt
@api_view(['POST'])
@permission_classes([permissions.AllowAny])
def gateway_webhook(request, provider, mode):
    headers = {k[5:].replace('_', '-').title(): v for k, v in request.META.items() if k.startswith('HTTP_')}
    try:
        result = services.process_webhook(provider, mode, request.body, headers, request=request)
    except GatewayError as exc:
        code_status = 400 if exc.code in ('bad_signature', 'bad_payload', 'mode_mismatch', 'unknown_gateway') else 503
        return Response({'detail': exc.message, 'error_type': exc.code, 'status_code': code_status}, status=code_status)
    return Response(result, status=200)


# ── Admin billing & gateway management APIs ─────────────────────────────────

@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_orders_list(request):
    qs = ExamOrder.objects.select_related('user', 'beneficiary', 'plan', 'receipt', 'grant').prefetch_related(
        'refund_requests')
    st = request.query_params.get('status')
    gw = request.query_params.get('gateway')
    q = (request.query_params.get('q') or '').strip()
    if st:
        qs = qs.filter(status=st)
    if gw:
        qs = qs.filter(gateway=gw)
    if q:
        from django.db.models import Q
        qs = qs.filter(
            Q(reference__icontains=q)
            | Q(user__email__icontains=q)
            | Q(payer_reference__icontains=q)
            | Q(provider_transaction_id__icontains=q)
        )
    totals_by_currency = list(
        ExamOrder.objects.filter(status=ExamOrder.STATUS_PAID, is_test=False)
        .values('currency')
        .annotate(revenue=Sum('amount'), count=Count('id'))
        .order_by('currency')
    )
    pending_count = ExamOrder.objects.filter(status=ExamOrder.STATUS_AWAITING_VERIFICATION).count()
    return Response({
        'orders': ExamOrderSerializer(qs[:100], many=True).data,
        'revenue_by_currency': totals_by_currency,
        'awaiting_verification_count': pending_count,
    })


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_verify_order(request, order_id):
    order = get_object_or_404(ExamOrder, pk=order_id)
    try:
        services.verify_manual_order(order, actor=request.user, request=request)
    except (PermissionDenied, ValidationError) as exc:
        msg = ' '.join(exc.messages) if hasattr(exc, 'messages') else str(exc)
        return Response({'detail': msg, 'error_type': 'verify_refused', 'status_code': 400}, status=400)
    order.refresh_from_db()
    return Response(ExamOrderSerializer(order).data)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_reject_order(request, order_id):
    order = get_object_or_404(ExamOrder, pk=order_id)
    try:
        services.reject_manual_order(order, actor=request.user, reason=request.data.get('reason', ''), request=request)
    except ValidationError as exc:
        return Response({'detail': ' '.join(exc.messages), 'error_type': 'reject_refused', 'status_code': 400}, status=400)
    order.refresh_from_db()
    return Response(ExamOrderSerializer(order).data)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_refund_order(request, order_id):
    order = get_object_or_404(ExamOrder, pk=order_id)
    try:
        services.refund_order(order, actor=request.user, reason=request.data.get('reason', ''), request=request)
    except ValidationError as exc:
        return Response({'detail': ' '.join(exc.messages), 'error_type': 'refund_refused', 'status_code': 400}, status=400)
    order.refresh_from_db()
    return Response(ExamOrderSerializer(order).data)


def _refund_error(exc):
    return Response({'detail': ' '.join(exc.messages), 'error_type': 'refund_refused', 'status_code': 400}, status=400)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([CheckoutThrottle])
def refund_request_create(request, order_id):
    """The payer asks for a refund; staff decide (rules: refunds.allowed_reasons)."""
    order = get_object_or_404(ExamOrder, pk=order_id, user=request.user)
    try:
        refunds.request_refund(order, user=request.user, reason=str(request.data.get('reason') or ''),
                               note=request.data.get('note') or '', request=request)
    except ValidationError as exc:
        return _refund_error(exc)
    return Response(ExamOrderSerializer(ExamOrder.objects.get(pk=order.pk)).data, status=201)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_refund_requests(request):
    """Open requests, oldest first (?status=completed|declined for decided ones)."""
    wanted = request.query_params.get('status') or RefundRequest.STATUS_OPEN
    qs = RefundRequest.objects.select_related('order__user', 'order__grant').filter(status=wanted)
    qs = qs.order_by('created_at' if wanted == RefundRequest.STATUS_OPEN else '-decided_at', 'pk')
    return Response({'results': RefundRequestSerializer(qs[:100], many=True).data,
                     'open_count': RefundRequest.objects.filter(status=RefundRequest.STATUS_OPEN).count()})


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_refund_decide(request, request_id, decision):
    get_object_or_404(RefundRequest, pk=request_id)
    note = request.data.get('note') or ''
    try:
        if decision == 'complete':
            row = refunds.complete(request_id, actor=request.user, note=note, request=request,
                                   payout_reference=request.data.get('payout_reference'))
        else:
            row = refunds.decline(request_id, actor=request.user, note=note, request=request)
    except ValidationError as exc:
        return _refund_error(exc)
    return Response(RefundRequestSerializer(row).data)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated, IsBillingAdmin])
def admin_order_evidence(request, order_id):
    order = get_object_or_404(ExamOrder, pk=order_id)
    if not order.evidence_file:
        raise Http404
    fh = order.evidence_file.open('rb')
    kind = services.evidence_kind(fh.read(16))
    fh.seek(0)
    if not kind:
        fh.close()
        raise Http404
    # Type from the file's bytes, never its name; always a download, sandboxed if opened.
    resp = FileResponse(fh, content_type=services.EVIDENCE_CONTENT_TYPES[kind],
                        as_attachment=True, filename=f'{order.reference}.{kind}')
    resp['Content-Security-Policy'] = "sandbox; default-src 'none'"
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Cache-Control'] = 'private, no-store'
    return resp


@api_view(['GET', 'POST'])
@permission_classes([permissions.IsAuthenticated])
def admin_gateways_api(request):
    if not gateway_config.can_manage_secrets(request.user):
        return Response({'detail': 'Superadmin access required.'}, status=403)
    if request.method == 'GET':
        return Response(gateway_config.describe_all(request))
    provider = (request.data.get('provider') or '').strip()
    try:
        if provider == '_site':
            return Response({'site': gateway_config.save_site(request.user, request.data, request=request)})
        return Response(gateway_config.save(request.user, provider, request.data, request=request))
    except (GatewayError, ValidationError) as exc:
        msg = ' '.join(exc.messages) if hasattr(exc, 'messages') else getattr(exc, 'message', str(exc))
        return Response({'detail': msg, 'error_type': 'invalid_gateway_config', 'status_code': 400}, status=400)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def admin_gateway_test_api(request, provider):
    if not gateway_config.can_manage_secrets(request.user):
        return Response({'detail': 'Superadmin access required.'}, status=403)
    mode = request.data.get('mode', 'live')
    try:
        res = gateway_config.run_test(request.user, provider, mode, request=request)
    except (GatewayError, ValidationError) as exc:
        msg = ' '.join(exc.messages) if hasattr(exc, 'messages') else getattr(exc, 'message', str(exc))
        return Response({'detail': msg, 'ok': False}, status=400)
    return Response(res)


# ── Server-rendered web pages ───────────────────────────────────────────────

def pricing_page(request):
    from apps.accounts import guardians

    if not ExamPlan.objects.exists():
        services.seed_default_plans()
    children = guardians.children_of(request.user) if guardians.is_guardian_role(request.user) else []
    preselect = request.GET.get('for', '')
    return render(request, 'billing/pricing.html', {
        'plans': ExamPlan.objects.filter(is_active=True),
        'pay_for_options': [
            {'id': str(c.pk), 'name': c.get_full_name() or c.display_identifier} for c in children
        ],
        'pay_for_default': preselect if any(str(c.pk) == preselect for c in children) else '',
    })


@login_required
def my_billing_page(request):
    if not ExamPlan.objects.exists():
        services.seed_default_plans()
    return render(request, 'billing/my_billing.html')


def checkout_return_page(request, reference):
    order = get_object_or_404(ExamOrder.objects.select_related('plan', 'grant'), reference=reference)
    token = request.GET.get('t', '')
    if gateway_config.check_return_token(reference, token):
        try:
            order = services.refresh_order_from_provider(order, params=request.GET, request=request)
        except GatewayError:
            pass
    elif not (request.user.is_authenticated and request.user.pk == order.user_id):
        raise Http404
    return render(request, 'billing/checkout_status.html', {
        'order': order,
        'cancelled': request.GET.get('cancel') == '1',
    })


@role_required(allowed_roles=['admin', 'superadmin'])
def admin_billing_page(request):
    if not services.can_verify_orders(request.user):
        # Institution admins: plans & order verification are platform-only; their billing is seats.
        from django.shortcuts import redirect
        return redirect('/admin-tools/seats/')
    if not ExamPlan.objects.exists():
        services.seed_default_plans()
    return render(request, 'admin_tools/billing.html')


@role_required(allowed_roles=['superadmin'])
def admin_gateways_page(request):
    return render(request, 'admin_tools/billing_gateways.html')


@role_required(allowed_roles=['admin', 'superadmin'])
def admin_vendors_page(request):
    """/admin-tools/vendors/: voucher vendors (shops & agents selling codes)."""
    from apps.accounts.permissions import is_platform_staff
    return render(request, 'admin_tools/vendors.html', {'can_edit': is_platform_staff(request.user)})


@role_required(allowed_roles=['admin', 'superadmin'])
def admin_vendor_detail_page(request, vendor_id):
    """/admin-tools/vendors/<id>/: one vendor's sales, the codes it sold, its stock and payments."""
    from apps.accounts.permissions import is_platform_staff
    from .models import CodeVendor
    vendor = get_object_or_404(CodeVendor, pk=vendor_id)
    return render(request, 'admin_tools/vendor_detail.html', {
        'vendor': vendor, 'can_edit': is_platform_staff(request.user)})


@role_required(allowed_roles=['admin', 'superadmin'])
def admin_voucher_finance_page(request):
    """/admin-tools/finance/vouchers/: what has been sold, used, and is still in stock."""
    return render(request, 'admin_tools/voucher_finance.html')


def public_vendors_page(request):
    """/vendors/: where candidates can buy a voucher code."""
    return render(request, 'billing/vendors.html')
