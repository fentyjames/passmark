"""PassMark Online Organization / Institution Dashboard Service & Views."""
import uuid

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import SessionJWTAuthentication
from apps.accounts.models import (
    Campus,
    Group,
    InstitutionalRole,
    LoginSession,
    Organization,
    PermissionEscalationRequest,
    User,
)
from apps.accounts.permissions import is_platform_staff, organization_suspended
from apps.billing.models import ExamOrder
from apps.exambank.models import ExamAccessCode, ExamAccessGrant, ExamMock, ExamPaper, ExamQuestion, InstitutionExamPolicy
from apps.quizzes.models import Quiz


def is_superadmin(user) -> bool:
    return bool(
        user
        and getattr(user, 'is_authenticated', False)
        and user.is_active
        and (user.is_superuser or getattr(user, 'role', '') == 'superadmin')
    )


def _resolve_request_user(request):
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        return user
    try:
        auth = SessionJWTAuthentication().authenticate(request)
        if auth is not None:
            return auth[0]
    except Exception:
        pass
    return None


def resolve_dashboard_org(request):
    user = _resolve_request_user(request)
    if user is None:
        return None, 'unauthenticated'

    raw_org = (
        request.GET.get('org')
        or request.GET.get('school_id')
        or (request.query_params.get('org') if hasattr(request, 'query_params') else None)
        or (request.query_params.get('school_id') if hasattr(request, 'query_params') else None)
    )

    if is_superadmin(user) or is_platform_staff(user):
        if raw_org:
            try:
                org_uuid = uuid.UUID(str(raw_org).strip())
                org = Organization.objects.filter(pk=org_uuid).first()
                if not org:
                    raise Http404(_('Institution not found.'))
                return org, None
            except ValueError:
                raise Http404(_('Invalid institution identifier.'))
        if getattr(user, 'organization', None):
            return user.organization, None
        first_org = (
            Organization.objects.filter(is_active=True, is_deleted=False).first()
            or Organization.objects.filter(is_deleted=False).first()
        )
        return first_org, None

    if getattr(user, 'role', '') == 'admin' and getattr(user, 'organization_id', None):
        if organization_suspended(user):
            return None, 'suspended'
        own_org = getattr(user, 'organization', None)
        if raw_org:
            try:
                requested_uuid = uuid.UUID(str(raw_org).strip())
                if requested_uuid != user.organization_id:
                    raise PermissionDenied(_('You do not have permission to view other institutions.'))
            except ValueError:
                raise Http404(_('Invalid institution identifier.'))
        return own_org, None

    return None, 'forbidden'


def get_institution_dashboard_data(org: Organization, user=None) -> dict:
    if not org:
        return {}

    students_qs = User.objects.filter(organization=org, role=User.ROLE_STUDENT)
    students_total = students_qs.count()
    teachers_count = User.objects.filter(organization=org, role=User.ROLE_TEACHER).count()
    admins_count = User.objects.filter(organization=org, role=User.ROLE_ADMIN).count()
    staff_total = teachers_count + admins_count
    current_users = students_total + staff_total

    max_users = org.max_users or 500
    user_usage_pct = min(100, round((current_users / max_users) * 100, 1)) if max_users > 0 else 0

    groups_count = Group.objects.filter(organization=org).count()
    quizzes_count = Quiz.objects.filter(organization=org, is_active=True).count()
    mocks_count = ExamMock.objects.filter(organization=org, is_active=True).count()
    campuses = Campus.objects.filter(organization=org)
    campuses_count = campuses.count()
    primary_campus = campuses.filter(is_main=True).first() or campuses.first()

    custom_roles = InstitutionalRole.objects.filter(organization=org)
    pending_escalations_count = PermissionEscalationRequest.objects.filter(
        user__organization=org, status='pending'
    ).count()

    exam_policy = InstitutionExamPolicy.objects.filter(organization=org).first()
    exam_papers_count = ExamPaper.objects.filter(organization=org).count()
    exam_questions_count = ExamQuestion.objects.filter(paper__organization=org).count()
    access_codes_count = ExamAccessCode.objects.filter(organization=org).count()
    active_grants_count = ExamAccessGrant.objects.filter(user__organization=org, revoked_at__isnull=True).count()
    orders_count = ExamOrder.objects.filter(organization=org, status=ExamOrder.STATUS_PAID).count()

    active_sessions_count = LoginSession.objects.filter(
        user__organization=org, status='active'
    ).count()

    logo_url = ''
    if org.logo:
        try:
            logo_url = org.logo.url
        except Exception:
            logo_url = ''

    schools_list = []
    if user and (is_superadmin(user) or is_platform_staff(user)):
        schools_list = list(
            Organization.objects.filter(is_active=True, is_deleted=False)
            .values('id', 'name', 'code', 'institution_type', 'district')
            .order_by('name')
        )

    return {
        'org': {
            'id': str(org.id),
            'name': org.name,
            'slug': org.slug,
            'code': org.code or '—',
            'institution_type': org.institution_type or 'secondary',
            'institution_type_display': org.get_institution_type_display() if hasattr(org, 'get_institution_type_display') else (org.institution_type or '').title(),
            'is_active': org.is_active,
            'district': org.district or '—',
            'city': org.city or '—',
            'country': org.country or 'Sierra Leone',
            'address': org.address or '',
            'email': org.email or '',
            'phone': org.phone or '',
            'website': org.website or '',
            'description': org.description or '',
            'logo_url': logo_url,
            'max_users': max_users,
            'max_storage_gb': org.max_storage_gb or 50,
            'created_at': org.created_at.strftime('%B %d, %Y') if getattr(org, 'created_at', None) else '',
        },
        'quotas': {
            'max_users': max_users,
            'current_users': current_users,
            'user_usage_pct': user_usage_pct,
            'max_storage_gb': org.max_storage_gb or 50,
            'storage_usage_pct': 10.0,
        },
        'stats': {
            'students_total': students_total,
            'staff_total': staff_total,
            'teachers_count': teachers_count,
            'admins_count': admins_count,
            'groups_count': groups_count,
            'quizzes_count': quizzes_count,
            'mocks_count': mocks_count,
            'campuses_count': campuses_count,
            'active_grants': active_grants_count,
            'paid_orders': orders_count,
        },
        'configs': {
            'governance': {
                'campuses_count': campuses_count,
                'primary_campus_name': primary_campus.name if primary_campus else _('Main Campus'),
                'custom_roles_count': custom_roles.count(),
                'custom_roles': [r.name for r in custom_roles[:5]],
                'pending_escalations': pending_escalations_count,
            },
            'exams': {
                'configured': exam_policy is not None,
                'mode': getattr(exam_policy, 'mode', 'standard').title() if exam_policy else _('Standard Practice'),
                'attempts_per_period': getattr(exam_policy, 'attempts_per_period', 3) if exam_policy else _('Unlimited'),
                'sponsored': getattr(exam_policy, 'sponsored', False) if exam_policy else False,
                'papers_count': exam_papers_count,
                'questions_count': exam_questions_count,
                'access_codes_count': access_codes_count,
            },
            'security': {
                'active_sessions': active_sessions_count,
            },
        },
        'schools_list': schools_list,
    }


def institution_dashboard_view(request):
    user = _resolve_request_user(request)
    if user is None:
        return redirect(f'/login/?next={request.path}')
    org, err = resolve_dashboard_org(request)
    if err == 'forbidden':
        raise PermissionDenied(_('Only school administrators and platform staff can access the Institution Dashboard.'))
    if err == 'unauthenticated':
        return redirect(f'/login/?next={request.path}')
    if err == 'suspended':
        return HttpResponse(_('This institution is currently suspended. Please contact platform support.'), status=403)
    if not org:
        raise Http404(_('No institution found to display.'))

    dashboard_data = get_institution_dashboard_data(org, user=user)
    return render(request, 'admin_tools/institution_dashboard.html', {
        'data': dashboard_data,
        'org': dashboard_data.get('org', {}),
        'quotas': dashboard_data.get('quotas', {}),
        'stats': dashboard_data.get('stats', {}),
        'configs': dashboard_data.get('configs', {}),
        'schools_list': dashboard_data.get('schools_list', []),
        'is_superadmin': is_superadmin(user) or is_platform_staff(user),
        'user_role': getattr(user, 'role', ''),
    })


class InstitutionDashboardApiView(APIView):
    def get(self, request):
        user = _resolve_request_user(request)
        if user is None:
            return Response({'error': _('Authentication required.'), 'code': 'unauthenticated'}, status=status.HTTP_401_UNAUTHORIZED)
        org, err = resolve_dashboard_org(request)
        if err == 'forbidden':
            raise PermissionDenied(_('Only school administrators and platform staff can access the Institution Dashboard.'))
        if err == 'suspended':
            return Response({'error': _('Institution is currently suspended.'), 'code': 'suspended'}, status=status.HTTP_403_FORBIDDEN)
        if not org:
            raise Http404(_('No institution found.'))
        return Response(get_institution_dashboard_data(org, user=user), status=status.HTTP_200_OK)


def admin_institutions_page_view(request):
    user = _resolve_request_user(request)
    if user is None or not getattr(user, 'is_authenticated', False):
        return redirect(f'/login/?next={request.path}')
    if not (is_superadmin(user) or is_platform_staff(user)):
        raise PermissionDenied(_('Only superadmins and platform staff can access the Institution Management Portal.'))
    return render(request, 'admin_tools/institutions.html', {
        'is_superadmin': is_superadmin(user),
        'is_platform_staff': is_platform_staff(user),
    })
