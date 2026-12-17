"""User administration & audit console API — /api/v1/user-admin/.

Thin HTTP layer over apps/accounts/user_admin.py: every permission, scope and
lifecycle rule lives there. Exports use `?file=csv|xlsx` (not `?format=`,
which DRF reserves for renderer selection).
"""
from datetime import datetime, timedelta
import re

from django.contrib.auth.tokens import default_token_generator
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from utils.csv_export import stream_csv
from utils.pdf_export import multi_section_pdf_response, pdf_response
from utils.xlsx_export import xlsx_response

from . import user_admin as svc
from .audit_chain import record_admin_action, verify_chain
from .models import AuditLog, LoginSession, User
from .permissions import IsActiveUser
from .pin_accounts import is_placeholder_email
from .user_admin_serializers import (
    AdminUserDetailSerializer, AdminUserListSerializer, AdminUserUpdateSerializer,
    BulkActionSerializer, ConfirmedReasonSerializer, PasswordResetConfirmSerializer,
    PasswordResetMFASerializer, PasswordResetRequestSerializer,
    ReasonSerializer, RoleChangeSerializer,
)

ORDERING = {
    'date_joined', '-date_joined', 'last_login', '-last_login',
    'last_name', '-last_name', 'email', '-email',
}


class HasConsoleAccess(permissions.BasePermission):
    def has_permission(self, request, view):
        return svc.CAP_VIEW in svc.capabilities(request.user)


def _parse_date(value):
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _file_kind(request):
    kind = (request.query_params.get('file') or 'csv').lower()
    return kind if kind in ('csv', 'xlsx', 'pdf') else 'csv'


def _export(filename_stem, header, rows, kind, sheet_title='Export', request=None):
    stamp = timezone.now().strftime('%Y-%m-%d')
    if kind == 'pdf':
        return pdf_response(f'{filename_stem}_{stamp}.pdf', sheet_title, header, list(rows), request=request)
    if kind == 'xlsx':
        return xlsx_response(f'{filename_stem}_{stamp}.xlsx', [(sheet_title, header, list(rows))])
    return stream_csv(f'{filename_stem}_{stamp}.csv', header, rows)


class UserAdminViewSet(viewsets.GenericViewSet):
    """Super Admin / Audit Admin user administration console."""
    permission_classes = [IsActiveUser, HasConsoleAccess]
    serializer_class = AdminUserListSerializer

    # ── helpers ────────────────────────────────────────────────────────────
    @property
    def caps(self):
        if not hasattr(self, '_caps'):
            self._caps = svc.capabilities(self.request.user)
        return self._caps

    def _sensitive(self):
        return svc.CAP_VIEW_SENSITIVE in self.caps

    def get_queryset(self):
        qs = svc.scoped_users(self.request.user)
        p = self.request.query_params
        q = (p.get('q') or p.get('search') or '').strip()
        if q:
            cond = Q(email__icontains=q) | Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q)
            if self._sensitive():
                cond |= Q(phone__icontains=q) | Q(national_id_number__iexact=q)
            parts = q.split()
            if len(parts) >= 2:
                cond |= Q(first_name__icontains=parts[0], last_name__icontains=parts[-1])
            qs = qs.filter(cond)
        role = p.get('role')
        if role in dict(User.ROLE_CHOICES):
            qs = qs.filter(role=role)
        if p.get('pin_login') in ('1', 'true'):
            qs = qs.filter(pin_login=True)
        st = p.get('status')
        if st in dict(User.STATUS_CHOICES):
            qs = qs.filter(status=st)
        elif st == 'locked':
            qs = qs.filter(locked_until__gt=timezone.now())
        elif st == 'anonymised':
            qs = qs.filter(metadata__has_key=svc.ANONYMISED_KEY)
        elif st == 'reset_requested':
            qs = qs.filter(metadata__has_key=svc.RESET_REQUESTED_KEY)
        org = p.get('organization')
        if org == 'none':
            qs = qs.filter(organization__isnull=True)
        elif org:
            qs = qs.filter(organization_id=org) if _valid_uuid(org) else qs.none()
        joined_from, joined_to = _parse_date(p.get('joined_from')), _parse_date(p.get('joined_to'))
        if joined_from:
            qs = qs.filter(date_joined__date__gte=joined_from)
        if joined_to:
            qs = qs.filter(date_joined__date__lte=joined_to)
        activity = p.get('activity')
        month_ago = timezone.now() - timedelta(days=30)
        if activity == 'never':
            qs = qs.filter(last_login__isnull=True)
        elif activity == 'active_30d':
            qs = qs.filter(last_login__gte=month_ago)
        elif activity == 'inactive_30d':
            qs = qs.filter(Q(last_login__lt=month_ago) | Q(last_login__isnull=True))
        ordering = p.get('ordering')
        return qs.order_by(ordering if ordering in ORDERING else '-date_joined', 'id')

    def _target(self, pk):
        """404 (not 403) for anything outside the viewer's scope."""
        if not _valid_uuid(pk):
            from django.http import Http404
            raise Http404
        return get_object_or_404(svc.scoped_users(self.request.user), pk=pk)

    def _detail(self, user):
        counts = svc.per_user_counts([user.id])
        return AdminUserDetailSerializer(
            user, context={'counts': counts, 'include_sensitive': self._sensitive(),
                     'actor': self.request.user}).data

    # ── read ───────────────────────────────────────────────────────────────
    def list(self, request):
        page = self.paginate_queryset(self.get_queryset())
        counts = svc.per_user_counts([u.id for u in page])
        data = AdminUserListSerializer(
            page, many=True, context={'counts': counts, 'actor': request.user}).data
        return self.get_paginated_response(data)

    def retrieve(self, request, pk=None):
        user = self._target(pk)
        if self._sensitive():
            record_admin_action(request.user, 'USER_VIEW_SENSITIVE', 'user', user.pk,
                                request=request, extra={'target_email': user.email})
        return Response(self._detail(user))

    @action(detail=False, methods=['get'])
    def me(self, request):
        """What the caller may do here — drives which controls the UI shows."""
        u = request.user
        return Response({
            'capabilities': sorted(self.caps),
            'role': u.role,
            'scope': 'platform' if (svc.is_superadmin(u) or not u.organization_id) else 'organization',
            'organization': ({'id': str(u.organization_id), 'name': u.organization.name}
                             if u.organization_id else None),
            'assignable_roles': list(svc.ASSIGNABLE_ROLES) if svc.CAP_MANAGE_ROLES in self.caps else [],
        })

    @action(detail=False, methods=['get'])
    def stats(self, request):
        return Response(svc.dashboard_stats(request.user))

    @action(detail=False, methods=['get'])
    def organizations(self, request):
        return Response({'results': svc.organization_summaries(request.user)})

    @action(detail=True, methods=['get'])
    def academic(self, request, pk=None):
        return Response(svc.academic_records(self._target(pk)))

    @action(detail=True, methods=['get'])
    def history(self, request, pk=None):
        user = self._target(pk)
        # Changes only: sensitive-data *views* are logged on every profile load
        # and stay in the full audit log (/audit/) rather than flooding this tab.
        qs = (AuditLog.objects.filter(resource_type='user', resource_id=str(user.pk))
              .exclude(action='USER_VIEW_SENSITIVE').select_related('user'))
        page = self.paginate_queryset(qs.order_by('-created_at'))
        rows = []
        for log in page:
            data = log.request_data or {}
            actor = data.get('actor') or {}
            rows.append({
                'id': str(log.id), 'at': log.created_at, 'action': log.action,
                'actor': actor.get('email') or (log.user.email if log.user_id else None),
                'before': data.get('before'), 'after': data.get('after'),
                'reason': data.get('reason', ''), 'ip': str(log.ip_address or ''),
                'chained': log.chain_seq is not None,
            })
        return self.get_paginated_response(rows)

    @action(detail=False, methods=['get'], url_path='audit-integrity')
    def audit_integrity(self, request):
        result = verify_chain()
        record_admin_action(request.user, 'AUDIT_VERIFY', 'audit_log', request=request,
                            extra={'ok': result['ok'], 'checked': result['checked']})
        return Response(result)

    # ── exports ────────────────────────────────────────────────────────────
    def _require(self, cap):
        svc.require(self.request.user, cap)

    @action(detail=False, methods=['get'])
    def export(self, request):
        self._require(svc.CAP_EXPORT)
        qs = self.get_queryset()
        kind = _file_kind(request)
        sensitive = self._sensitive()
        record_admin_action(request.user, 'USER_EXPORT', 'user', request=request,
                            extra={'filters': dict(request.query_params), 'count': qs.count(),
                                   'file': kind, 'sensitive': sensitive})
        header = ['ID', 'First Name', 'Last Name', 'Email', 'Role', 'Status', 'Organisation',
                  'Registered', 'Last Login', 'Locked', 'Enrolments', 'Completed', 'Certificates']
        if sensitive:
            header += ['Phone', 'National ID']

        def rows():
            # Chunked so per-user counts stay 2 queries per 500 users.
            ids = list(qs.values_list('id', flat=True))
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                counts = svc.per_user_counts(chunk)
                users = {u.id: u for u in User.objects.filter(id__in=chunk).select_related('organization')}
                for uid in chunk:
                    u, c = users[uid], counts[uid]
                    row = [str(u.id), u.first_name, u.last_name,
                           (u.username or '') if is_placeholder_email(u.email) else u.email, u.role, u.status,
                           u.organization.name if u.organization_id else '',
                           u.date_joined.isoformat(), u.last_login.isoformat() if u.last_login else '',
                           'yes' if u.is_locked else 'no', c['enrollments'], c['completed'], c['certificates']]
                    if sensitive:
                        row += [u.phone, u.national_id_number]
                    yield row
        target_school = None
        org_param = request.query_params.get('organization') or request.query_params.get('school_id')
        if org_param and org_param != 'all':
            from apps.accounts.models import Organization
            try:
                target_school = Organization.objects.filter(id=org_param).first()
            except Exception:
                pass
        if not target_school and getattr(request.user, 'organization', None) and not (request.user.role == User.ROLE_SUPERADMIN or request.user.is_superuser):
            target_school = request.user.organization

        school_prefix = ""
        if target_school:
            school_name_clean = re.sub(r'[^a-zA-Z0-9_-]+', '-', target_school.name).strip('-')
            school_prefix = f"{school_name_clean}_"
        elif request.user.role == User.ROLE_SUPERADMIN or request.user.is_superuser:
            school_prefix = "All-Schools_"

        is_student_roster = (request.query_params.get('role') == 'student')
        stem = f"{school_prefix}{'student_roster' if is_student_roster else 'users'}"
        title = f"{target_school.name} Student Roster" if (target_school and is_student_roster) else ('Student Roster' if is_student_roster else 'Users')
        return _export(stem, header, rows(), kind, title, request=request)

    @action(detail=False, methods=['get'], url_path='organizations/export')
    def organizations_export(self, request):
        self._require(svc.CAP_EXPORT)
        kind = _file_kind(request)
        data = svc.organization_summaries(request.user)
        record_admin_action(request.user, 'ORG_SUMMARY_EXPORT', 'organization', request=request,
                            extra={'count': len(data), 'file': kind})
        header = ['Organisation', 'Users', 'Students', 'Teachers', 'Active', 'Suspended',
                  'Enrolments', 'Completed', 'Completion Rate %', 'Avg Progress %', 'Certificates']
        rows = ([r['name'] or '(no organisation)', r['users'], r['students'], r['teachers'],
                 r['active'], r['suspended'], r['enrollments'], r['completed'],
                 r['completion_rate'] if r['completion_rate'] is not None else '',
                 r['avg_progress'] if r['avg_progress'] is not None else '', r['certificates']]
                for r in data)
        return _export('organisations', header, rows, kind, 'Organisations', request=request)

    @action(detail=True, methods=['get'])
    def report(self, request, pk=None):
        """Academic report (transcript) for one learner."""
        self._require(svc.CAP_EXPORT)
        user = self._target(pk)
        kind = _file_kind(request)
        rec = svc.academic_records(user, limit=10000)
        record_admin_action(request.user, 'USER_REPORT_EXPORT', 'user', user.pk, request=request,
                            extra={'target_email': user.email, 'file': kind})
        s = rec['summary']
        ident = (user.username or '') if is_placeholder_email(user.email) else user.email
        name = user.get_full_name() or ident
        summary_rows = [
            ['Learner', name], ['Email' if ident == user.email else 'Username', ident], ['Role', user.role], ['Status', user.status],
            ['Organisation', user.organization.name if user.organization_id else ''],
            ['Registered', user.date_joined.isoformat()],
            ['Enrolments', s['enrollments']], ['Completed courses', s['completed']],
            ['Average progress %', s['avg_progress'] or ''],
            ['Quiz attempts', s['quiz_attempts']], ['Average quiz %', s['avg_quiz_percentage'] or ''],
            ['Quiz pass rate %', s['quiz_pass_rate'] or ''],
            ['Assignment submissions', s['assignment_submissions']],
            ['Average assignment %', s['avg_assignment_percentage'] or ''],
            ['Attendance rate %', s['attendance']['rate'] or ''], ['Certificates', s['certificates']],
            ['Generated', timezone.now().isoformat()],
        ]
        sections = [
            ('Courses', ['Course', 'Status', 'Progress %', 'Enrolled', 'Completed'],
             [[e['course'], e['status'], e['progress'], e['enrolled_at'] or '', e['completed_at'] or '']
              for e in rec['enrollments']]),
            ('Quizzes', ['Quiz', 'Course', 'Status', 'Score', 'Max', 'Percentage', 'Passed', 'Submitted'],
             [[q['quiz'], q['course'], q['status'], q['score'], q['max_score'], q['percentage'],
               q['passed'], q['submitted_at'] or ''] for q in rec['quiz_attempts']]),
            ('Assignments', ['Assignment', 'Course', 'Status', 'Score', 'Percentage', 'Passed', 'Late', 'Submitted'],
             [[a['assignment'], a['course'], a['status'], a['score'], a['percentage'], a['passed'],
               a['late'], a['submitted_at'] or ''] for a in rec['assignments']]),
            ('Attendance', ['Session', 'Course', 'Status', 'Scheduled'],
             [[r['session'], r['course'], r['status'], r['scheduled_at'] or ''] for r in rec['attendance']]),
            ('Certificates', ['Number', 'Course', 'Issued', 'Expires', 'Final Score', 'State'],
             [[c['number'], c['course'], c['issue_date'] or '', c['expiry_date'] or '', c['final_score'],
               c['state']] for c in rec['certificates']]),
        ]
        stem = f'academic_report_{user.pk.hex[:8]}'
        stamp = timezone.now().strftime('%Y-%m-%d')
        if kind == 'pdf':
            return multi_section_pdf_response(
                f'{stem}_{stamp}.pdf',
                f'Learner Academic Report — {name}',
                sections,
                summary_rows=summary_rows,
                request=request,
                subtitle=f'{user.email} · {user.organization.name if user.organization_id else ""}'.strip(' ·'),
            )
        if kind == 'xlsx':
            return xlsx_response(f'{stem}_{stamp}.xlsx',
                                 [('Summary', ['Field', 'Value'], summary_rows)] + sections)

        def rows():
            for k, v in summary_rows:
                yield ['Summary', k, v]
            for title, header, body in sections:
                yield [title] + header
                for r in body:
                    yield [title] + ['' if x is None else x for x in r]
        return stream_csv(f'{stem}_{stamp}.csv', ['Section', 'Field', 'Value'], rows())

    # ── mutations ──────────────────────────────────────────────────────────
    def partial_update(self, request, pk=None):
        user = self._target(pk)
        ser = AdminUserUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        svc.update_profile(request.user, user, ser.validated_data, request=request)
        user.refresh_from_db()
        return Response(self._detail(user))

    def destroy(self, request, pk=None):
        user = self._target(pk)
        ser = ConfirmedReasonSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        svc.delete_user(request.user, user, ser.validated_data['reason'],
                        ser.validated_data['confirm_email'], request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _lifecycle(self, request, pk, fn):
        user = self._target(pk)
        ser = ReasonSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        fn(request.user, user, reason=ser.validated_data['reason'], request=request)
        user.refresh_from_db()
        return Response(self._detail(user))

    @action(detail=True, methods=['post'])
    def activate(self, request, pk=None):
        return self._lifecycle(request, pk, svc.activate_user)

    @action(detail=True, methods=['post'])
    def suspend(self, request, pk=None):
        return self._lifecycle(request, pk, svc.suspend_user)

    @action(detail=True, methods=['post'])
    def restore(self, request, pk=None):
        return self._lifecycle(request, pk, svc.restore_user)

    @action(detail=True, methods=['post'], url_path='reset-password')
    def reset_password(self, request, pk=None):
        user = self._target(pk)
        path = svc.issue_password_reset(request.user, user, request=request)
        return Response({'reset_url': request.build_absolute_uri(path), 'expires_in_seconds':
                         _reset_timeout()})

    @action(detail=True, methods=['post'])
    def anonymise(self, request, pk=None):
        user = self._target(pk)
        ser = ConfirmedReasonSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        svc.anonymise_user(request.user, user, ser.validated_data['reason'],
                           ser.validated_data['confirm_email'], request=request)
        user.refresh_from_db()
        return Response(self._detail(user))

    @action(detail=True, methods=['post'], url_path='change-role')
    def change_role(self, request, pk=None):
        user = self._target(pk)
        ser = RoleChangeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        kwargs = {}
        if 'role' in ser.validated_data:
            kwargs['role'] = ser.validated_data['role']
        if 'organization' in ser.validated_data:
            kwargs['organization'] = ser.validated_data['organization']
        svc.change_role_or_org(request.user, user, ser.validated_data['reason'],
                               request=request, **kwargs)
        user.refresh_from_db()
        return Response(self._detail(user))

    @action(detail=False, methods=['post'])
    def bulk(self, request):
        ser = BulkActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        action = ser.validated_data['action']
        if action == 'set_role':
            svc.require(request.user, svc.CAP_MANAGE_ROLES)
        else:
            svc.require(request.user, svc.CAP_LIFECYCLE)
        ids = ser.validated_data['ids']
        targets = {str(u.pk): u for u in svc.scoped_users(request.user).filter(pk__in=ids)}
        results = svc.run_bulk(request.user, action, targets,
                               [str(i) for i in ids], ser.validated_data['reason'],
                               request=request, role=ser.validated_data.get('role'))
        ok = sum(r['ok'] for r in results)
        return Response({'succeeded': ok, 'failed': len(results) - ok, 'results': results})


def _reset_timeout():
    from django.conf import settings
    return settings.PASSWORD_RESET_TIMEOUT


def _valid_uuid(value):
    import uuid
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


class PasswordResetConfirmView(APIView):
    """Consume an admin-issued reset link: POST {uid, token, new_password, new_password_confirm}."""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get_throttles(self):
        from .mfa_views import LoginThrottle
        return [LoginThrottle()]

    def post(self, request):
        ser = PasswordResetConfirmSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        invalid = Response({'detail': 'This reset link is invalid or has expired.'},
                           status=status.HTTP_400_BAD_REQUEST)
        try:
            uid = force_str(urlsafe_base64_decode(ser.validated_data['uid']))
            user = User.objects.get(pk=uid)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist, Exception):
            return invalid
        if svc.is_anonymised(user) or not default_token_generator.check_token(
                user, ser.validated_data['token']):
            return invalid
        ser.validate_password_for(user, ser.validated_data['new_password'])
        user.set_password(ser.validated_data['new_password'])
        user.failed_login_attempts = 0
        user.locked_until = None
        svc.clear_password_reset_request(user, save=False)
        user.save(update_fields=['password', 'failed_login_attempts', 'locked_until', 'metadata', 'updated_at'])
        svc.revoke_sessions(user, reason=LoginSession.REASON_PASSWORD)
        record_admin_action(user, 'USER_PASSWORD_RESET_COMPLETED', 'user', user.pk, request=request)
        return Response({'detail': 'Your password has been changed. You can now sign in.'})


class PasswordResetRequestView(APIView):
    """Offline-first forgot-password request: notifies scoped hub admins in-app
    (and sends email if a non-dummy email backend is configured). Uniform 200
    response regardless of whether the account exists."""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get_throttles(self):
        from .mfa_views import LoginThrottle
        return [LoginThrottle()]

    def post(self, request):
        from django.utils.translation import gettext as _
        ser = PasswordResetRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        svc.request_password_reset(
            ser.validated_data['email'],
            note=ser.validated_data.get('note', ''),
            request=request,
        )
        return Response({
            'detail': _(
                'If an account exists for that email, your school administrator '
                'has been notified on the hub (and a reset link has been sent if email is enabled).'
            )
        })


class PasswordResetMFAView(APIView):
    """Immediate offline self-service password reset for accounts with 2FA /
    recovery codes enabled."""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get_throttles(self):
        from .mfa_views import MFAVerifyThrottle
        return [MFAVerifyThrottle()]

    def post(self, request):
        from django.db import transaction
        from django.utils.translation import gettext as _
        from . import mfa as mfa_service

        ser = PasswordResetMFASerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        invalid = Response(
            {'detail': _('Invalid email or verification code.')},
            status=status.HTTP_400_BAD_REQUEST,
        )
        email = ser.validated_data['email'].strip()
        user = User.objects.filter(email__iexact=email).first()
        mfa = getattr(user, 'mfa', None) if user else None
        if not (user and user.is_active and user.status == User.STATUS_ACTIVE
                and not svc.is_anonymised(user) and mfa and mfa.is_enabled):
            User().set_password(ser.validated_data['new_password'])
            return invalid

        otp = ser.validated_data['otp']
        rec = ser.validated_data['recovery_code']
        with transaction.atomic():
            try:
                ok = mfa_service.verify_totp(mfa, otp) if otp \
                    else mfa_service.verify_recovery_code(user, rec)
            except mfa_service.MFALocked:
                return Response(
                    {'detail': _('Too many attempts. Please wait and try again.')},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            if not ok:
                return invalid

            ser.validate_password_for(user, ser.validated_data['new_password'])
            user.set_password(ser.validated_data['new_password'])
            user.failed_login_attempts = 0
            user.locked_until = None
            svc.clear_password_reset_request(user, save=False)
            user.save(update_fields=['password', 'failed_login_attempts', 'locked_until', 'metadata', 'updated_at'])
            svc.revoke_sessions(user, reason=LoginSession.REASON_PASSWORD)
            record_admin_action(
                user, 'USER_PASSWORD_RESET_COMPLETED', 'user', user.pk,
                request=request, extra={'method': 'mfa_totp' if otp else 'mfa_recovery'},
            )
        return Response({'detail': _('Your password has been changed. You can now sign in.')})
