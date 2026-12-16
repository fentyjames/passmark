"""School seat licences API + page (apps/billing/seats.py).

GET/POST /api/v1/billing/seats/                         list (scoped) / request a licence
GET      /api/v1/billing/seats/<id>/                    detail: assignments + eligible students
POST     /api/v1/billing/seats/<id>/assign/             {student_ids: [...]}
POST     /api/v1/billing/seats/<id>/mark-paid/          {payment_reference}   (finance staff)
POST     /api/v1/billing/seats/<id>/cancel/             {reason}
POST     /api/v1/billing/seats/assignments/<id>/unassign/
GET      /api/v1/billing/seats/<id>/invoice.pdf
Page:    /admin-tools/seats/
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.accounts.permissions import page_gate
from . import seats, services
from .models import ExamPlan, SeatAssignment, SeatLicense


def _can_open(user):
    return seats.can_buy_seats(user) or services.can_verify_orders(user)


def _err(exc, http=400):
    if isinstance(exc, PermissionDenied):
        return Response({'detail': str(exc), 'error_type': 'permission_denied', 'status_code': 403, 'errors': {}},
                        status=403)
    return Response({'detail': ' '.join(exc.messages), 'error_type': getattr(exc, 'code', None) or 'validation_error',
                     'status_code': http, 'errors': {}}, status=http)


def _row(lic: SeatLicense):
    return {
        'id': str(lic.pk), 'invoice_number': lic.invoice_number, 'organization': lic.organization.name,
        'organization_id': str(lic.organization_id), 'plan': lic.plan.name, 'plan_id': str(lic.plan_id),
        'seats': lic.seats, 'used': seats.used_seats(lic), 'unit_price': str(lic.unit_price),
        'amount': str(lic.amount), 'currency': lic.currency, 'status': lic.status,
        'status_label': lic.get_status_display(), 'due_date': lic.due_date, 'paid_at': lic.paid_at,
        'expires_at': lic.expires_at, 'payment_reference': lic.payment_reference,
        'billing_contact': lic.billing_contact, 'purchase_order': lic.purchase_order, 'created_at': lic.created_at,
    }


def _get(request, license_id) -> SeatLicense:
    lic = get_object_or_404(SeatLicense.objects.select_related('organization', 'plan'), pk=license_id)
    if not seats.can_see_license(request.user, lic):
        raise Http404
    return lic


@api_view(['GET', 'POST'])
@permission_classes([permissions.IsAuthenticated])
def seat_licenses(request):
    if not _can_open(request.user):
        return Response({'detail': 'Not allowed.', 'error_type': 'permission_denied', 'status_code': 403}, status=403)
    if request.method == 'GET':
        rows = [_row(lic) for lic in seats.scoped_licenses(request.user)[:200]]
        plans = [{'id': str(p.pk), 'name': p.name, 'price': str(p.price), 'currency': p.currency,
                  'plan_kind': p.plan_kind, 'valid_days': p.valid_days, 'attempts_count': p.attempts_count}
                 for p in ExamPlan.objects.filter(is_active=True, price__gt=0).order_by('sort_order', 'price')]
        return Response({'results': rows, 'plans': plans, 'is_finance': services.can_verify_orders(request.user),
                         'can_buy': seats.can_buy_seats(request.user)})
    try:
        lic = seats.request_license(request.user, plan_id=request.data.get('plan_id'), seats=request.data.get('seats'),
                                    billing_contact=request.data.get('billing_contact', ''),
                                    purchase_order=request.data.get('purchase_order', ''), request=request)
    except (PermissionDenied, ValidationError) as exc:
        return _err(exc)
    return Response(_row(lic), status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def seat_license_detail(request, license_id):
    lic = _get(request, license_id)
    assigned = [{'id': str(a.pk), 'student_id': str(a.student_id),
                 'name': a.student.get_full_name() or a.student.display_identifier,
                 'identifier': a.student.display_identifier, 'assigned_at': a.assigned_at,
                 'attempts_used': a.grant.attempts_used if a.grant_id else 0}
                for a in lic.assignments.filter(revoked_at__isnull=True).select_related('student', 'grant')[:MAX_LIST]]
    eligible = [{'id': str(u.pk), 'name': u.get_full_name() or u.display_identifier, 'identifier': u.display_identifier}
                for u in seats.eligible_students(lic)[:MAX_LIST]]
    return Response({'license': _row(lic), 'assigned': assigned, 'eligible': eligible})


MAX_LIST = 1000


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def seat_assign(request, license_id):
    lic = _get(request, license_id)
    try:
        out = seats.assign(lic, request.data.get('student_ids') or [], actor=request.user, request=request)
    except (PermissionDenied, ValidationError) as exc:
        return _err(exc)
    return Response(out)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def seat_unassign(request, assignment_id):
    a = get_object_or_404(SeatAssignment.objects.select_related('license'), pk=assignment_id)
    if not seats.can_see_license(request.user, a.license):
        raise Http404
    try:
        seats.unassign(a, actor=request.user, request=request)
    except PermissionDenied as exc:
        return _err(exc)
    return Response({'ok': True})


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def seat_mark_paid(request, license_id):
    lic = _get(request, license_id)
    try:
        lic = seats.mark_paid(lic, actor=request.user, payment_reference=request.data.get('payment_reference'),
                              request=request)
    except (PermissionDenied, ValidationError) as exc:
        return _err(exc)
    return Response(_row(lic))


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def seat_cancel(request, license_id):
    lic = _get(request, license_id)
    try:
        lic = seats.cancel(lic, actor=request.user, reason=request.data.get('reason', ''), request=request)
    except (PermissionDenied, ValidationError) as exc:
        return _err(exc)
    return Response(_row(lic))


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def seat_invoice_pdf(request, license_id):
    lic = _get(request, license_id)
    resp = HttpResponse(seats.invoice_pdf(lic), content_type='application/pdf')
    disp = 'inline' if request.GET.get('inline') == '1' else 'attachment'
    resp['Content-Disposition'] = f'{disp}; filename="{lic.invoice_number}.pdf"'
    resp['X-Frame-Options'] = 'SAMEORIGIN'
    resp['Cache-Control'] = 'private, no-store'
    return resp


@page_gate(_can_open)
def seats_page(request):
    return render(request, 'admin_tools/seats.html')
