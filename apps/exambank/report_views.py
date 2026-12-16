"""Question problem reports: API under /api/v1/exam-bank/question-reports/
and the reviewer queue page /admin-tools/exam-question-reports/.
Rules live in services/question_reports.py."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import render
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions as drf_permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from . import permissions as perms
from .models import ExamQuestionReport
from .services import question_reports as qr

_MESSAGES = {
    'invalid_reason': _('Choose what is wrong with the question.'),
    'message_too_long': _('Keep the note under 1,000 characters.'),
    'not_found': _('That question was not found.'),
    'rate_limited': _('You have sent a lot of reports today. Please try again tomorrow.'),
    'invalid_outcome': _('Choose fixed, dismissed or unpublish.'),
    'publish_forbidden': _('You are not allowed to unpublish questions.'),
    'nothing_open': _('There are no open reports on this question.'),
    'forbidden': _('You are not allowed to review question reports.'),
}


def _err(code, status):
    return Response({'detail': str(_MESSAGES.get(code, code)), 'error_type': code,
                     'status_code': status, 'errors': {}}, status=status)


@api_view(['GET', 'POST'])
@permission_classes([drf_permissions.IsAuthenticated])
def question_reports(request):
    if request.method == 'POST':
        try:
            rep, created = qr.file_report(request.user, item_id=request.data.get('item_id'),
                                          reason=str(request.data.get('reason') or ''),
                                          message=str(request.data.get('message') or ''))
        except qr.ReportError as exc:
            return _err(exc.code, exc.status)
        except (ValueError, TypeError, ValidationError):
            return _err('not_found', 404)
        return Response({'id': str(rep.pk), 'status': rep.status, 'already_reported': not created},
                        status=201 if created else 200)

    if not perms.can_manage(request.user):
        return _err('forbidden', 403)
    status_filter = request.query_params.get('status', ExamQuestionReport.STATUS_OPEN)
    if status_filter not in dict(ExamQuestionReport.STATUS_CHOICES):
        status_filter = ExamQuestionReport.STATUS_OPEN
    return Response({'status': status_filter, 'results': qr.queue(request.user, status=status_filter)})


@api_view(['POST'])
@permission_classes([drf_permissions.IsAuthenticated])
def question_reports_resolve(request):
    if not perms.can_manage(request.user):
        return _err('forbidden', 403)
    try:
        result = qr.resolve(request.user, question_id=request.data.get('question_id'),
                            outcome=str(request.data.get('outcome') or ''),
                            note=str(request.data.get('note') or ''), request=request)
    except qr.ReportError as exc:
        return _err(exc.code, exc.status)
    except (ValueError, TypeError):
        return _err('not_found', 404)
    return Response(result)


@login_required
def question_reports_page(request):
    if not perms.can_manage(request.user):
        raise PermissionDenied
    return render(request, 'admin_tools/exam_question_reports.html', {
        'can_publish': perms.can_publish(request.user),
        'reasons': ExamQuestionReport.REASON_CHOICES,
    })
