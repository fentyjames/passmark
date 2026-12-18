"""Result certificates (services/certificates.py).

GET/POST /api/v1/exam-bank/certificates/                 my certificates / issue {attempt_id} or {full_attempt_id}
POST     /api/v1/exam-bank/certificates/<code>/revoke/   platform staff {reason}
GET      /exams/certificates/<code>.pdf                  the student, or platform staff
GET      /verify/result/<code>/  and  /verify/result/?code=   public check
"""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.accounts.permissions import is_platform_staff
from .models import ResultCertificate
from .services import certificates


def _row(cert, request):
    base = request.build_absolute_uri('/') if not certificates.public_base() else None
    return {'code': cert.code, 'attempt_id': str(cert.attempt_id) if cert.attempt_id else None,
            'full_attempt_id': str(cert.full_attempt_id) if cert.full_attempt_id else None, 'exam_type': cert.exam_type,
            'subject': cert.subject, 'percentage': float(cert.percentage), 'grade': cert.grade,
            'sat_at': cert.sat_at, 'issued_at': cert.issued_at, 'revoked': cert.revoked_at is not None,
            'verify_url': certificates.verify_url(cert, base),
            'pdf_url': f'/exams/certificates/{cert.code}.pdf'}


@api_view(['GET', 'POST'])
@permission_classes([permissions.IsAuthenticated])
def certificate_list(request):
    if request.method == 'GET':
        rows = ResultCertificate.objects.filter(student=request.user).order_by('-issued_at')[:200]
        return Response({'results': [_row(c, request) for c in rows]})
    try:
        if request.data.get('full_attempt_id'):
            cert = certificates.issue_full(request.user, request.data.get('full_attempt_id'))
        else:
            cert = certificates.issue(request.user, request.data.get('attempt_id'))
    except PermissionDenied:
        return Response({'detail': _('Certificates come with a subscription, an access code or a school account.'),
                         'error_type': 'cert_requires_plan', 'status_code': 403, 'errors': {}}, status=403)
    except ValidationError as exc:
        code = getattr(exc, 'code', None) or 'validation_error'
        http = 404 if code == 'not_found' else 400
        return Response({'detail': _(' '.join(exc.messages)), 'error_type': code, 'status_code': http, 'errors': {}},
                        status=http)
    return Response(_row(cert, request), status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def certificate_revoke(request, code):
    cert = certificates.lookup(code)
    if cert is None:
        raise Http404
    try:
        certificates.revoke(cert, actor=request.user, reason=request.data.get('reason', ''), request=request)
    except PermissionDenied as exc:
        return Response({'detail': str(exc), 'error_type': 'permission_denied', 'status_code': 403}, status=403)
    except ValidationError as exc:
        return Response({'detail': ' '.join(exc.messages), 'error_type': exc.code, 'status_code': 400}, status=400)
    return Response(_row(cert, request))


@login_required
def certificate_pdf(request, code):
    cert = certificates.lookup(code)
    if cert is None or (cert.student_id != request.user.pk and not is_platform_staff(request.user)):
        raise Http404
    base = None if certificates.public_base() else request.build_absolute_uri('/')
    resp = HttpResponse(certificates.certificate_pdf(cert, base), content_type='application/pdf')
    disp = 'inline' if request.GET.get('inline') == '1' else 'attachment'
    resp['Content-Disposition'] = f'{disp}; filename="PassMark-Certificate-{cert.code}.pdf"'
    resp['Cache-Control'] = 'private, no-store'
    return resp


def verify_result(request, code=None):
    raw = code if code is not None else request.GET.get('code', '')
    normal = certificates.normalise_code(raw)
    if code is None and normal:
        return redirect(f'/verify/result/{normal}/')
    cert = certificates.lookup(normal) if normal else None
    resp = render(request, 'exams/verify_result.html', {
        'cert': cert, 'searched': bool(raw), 'code_input': (raw or '')[:20],
        'exam_label': certificates.exam_label(cert.exam_type) if cert else '',
        'full_papers': certificates.paper_count(cert) if cert else 0,
    }, status=200 if (cert or not raw) else 404)
    resp['Cache-Control'] = 'no-store'
    resp['X-Robots-Tag'] = 'noindex'
    return resp
