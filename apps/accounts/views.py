"""
User ViewSet with 15+ actions for PassMark Online
"""
import logging

from rest_framework import viewsets, status, filters
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from django_filters.rest_framework import DjangoFilterBackend
from django.db.models import Q, Count
from django.utils import timezone
from django.utils.translation import gettext as _
from datetime import timedelta
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model

from .models import (
    User, Organization, Group, GroupMember, Device, GuardianLink, AuditLog, UserPreference,
    OrganizationGroup, OrganizationGroupMembership, Campus, CampusMembership, CampusTransfer,
    InstitutionalRole, RolePermission, UserRoleAssignment, TemporaryPermission,
    PermissionEscalationRequest, RolePermissionDenial, ParentAbsenceExplanation, ParentTransferRequest,
    AcademicConsultation
)
from .permissions import (
    IsSuperAdmin, IsAdminOrAbove, IsTeacherOrAbove,
    IsSelfOrAdmin, IsActiveUser, IsOwnerOrAdmin, IsAuditorOrAdmin,
)
from .serializers import (
    UserSerializer, UserCreateSerializer, UserUpdateSerializer,
    UserListSerializer, ChangePasswordSerializer, DeleteAccountSerializer,
    BulkUserCreateSerializer, OrganizationSerializer,
    GroupSerializer, GroupMemberSerializer, DeviceSerializer,
    DashboardSerializer, RegisterSerializer,
    GuardianLinkSerializer, GuardianLinkRequestSerializer, AuditLogSerializer,
    UserPreferenceSerializer,
    OrganizationGroupSerializer, CampusSerializer, CampusMembershipSerializer,
    CampusTransferSerializer, InstitutionalRoleSerializer, UserRoleAssignmentSerializer,
    TemporaryPermissionSerializer, PermissionEscalationRequestSerializer,
    ParentAbsenceExplanationSerializer, ParentTransferRequestSerializer,
    AcademicConsultationSerializer,
)
from rest_framework.exceptions import APIException, PermissionDenied

from . import user_admin
from .org_scoping import scope_for_user
from .audit_chain import record_admin_action
from utils.csv_export import stream_csv

User = get_user_model()
logger = logging.getLogger(__name__)


class RegisterView(APIView):
    """Public registration endpoint — returns JWT tokens + user on success."""
    permission_classes = [AllowAny]

    def get_throttles(self):
        from utils.throttling import RegisterThrottle
        return [RegisterThrottle()]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        user = serializer.save()
        from . import sessions
        refresh, login_session = sessions.open_session(
            user, request, device_hash=sessions.hash_device_token(request.data.get('device_token')),
            remember_me=sessions.wants_remember(request.data))
        access  = refresh.access_token
        try:
            sessions.bind_django_session(
                request, user, login_session.id,
                browser_session=sessions.is_browser_session(refresh))
        except Exception:
            pass

        from .auth_cookies import set_auth_cookies, token_body
        resp = Response({
            **token_body(request, {'access': str(access), 'refresh': str(refresh)}),
            'expires_in': int(access.lifetime.total_seconds()),
            'user':       UserSerializer(user, context={'request': request}).data,
        }, status=status.HTTP_201_CREATED)
        return set_auth_cookies(resp, request, access, refresh)


class UserViewSet(viewsets.ModelViewSet):
    """
    User management ViewSet.
    Supports: list, create, retrieve, update, delete, 
    me, update_me, change_password, bulk_create, 
    activate, suspend, reset_password, dashboard, devices
    """
    queryset = User.objects.all()
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['role', 'status', 'organization', 'is_active']
    search_fields = ['email', 'first_name', 'last_name', 'phone']
    ordering_fields = ['date_joined', 'updated_at', 'first_name', 'last_name']
    ordering = ['-date_joined']

    def get_serializer_class(self):
        if self.action == 'create':
            return UserCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return UserUpdateSerializer
        elif self.action == 'list':
            return UserListSerializer
        elif self.action == 'bulk_create':
            return BulkUserCreateSerializer
        elif self.action == 'change_password':
            return ChangePasswordSerializer
        elif self.action == 'dashboard':
            return DashboardSerializer
        return UserSerializer

    @action(detail=True, methods=['post'], url_path='reset-pin')
    def reset_pin(self, request, pk=None):
        """New PIN for a child account within the actor's organisation."""
        from apps.accounts import pin_accounts
        from apps.accounts.user_admin import is_superadmin
        actor = request.user
        try:
            child = User.objects.get(pk=pk, pin_login=True)
        except (User.DoesNotExist, ValidationError, ValueError):
            return Response({'detail': _('Not found.')}, status=status.HTTP_404_NOT_FOUND)
        reaches = (is_superadmin(actor)
                   or (actor.has_role_or_above('admin') and not actor.organization_id)
                   or (actor.organization_id and actor.organization_id == child.organization_id))
        if not reaches:
            return Response({'detail': _('Not found.')}, status=status.HTTP_404_NOT_FOUND)
        if not (is_superadmin(actor) or actor.has_role_or_above('teacher')):
            return Response({'detail': _('You do not have permission to reset this PIN.')},
                            status=status.HTTP_403_FORBIDDEN)
        pin = pin_accounts.reset_pin(actor, child, request=request)
        return Response({'username': child.username, 'pin': pin})

    def get_permissions(self):
        if self.action == 'reset_pin':
            return [IsAuthenticated(), IsActiveUser()]
        if self.action == 'demo_accounts':
            # Temporary passwords of every demo account, platform-wide.
            return [IsSuperAdmin()]
        if self.action in ['create', 'list', 'bulk_create', 'destroy']:
            return [IsAdminOrAbove()]
        elif self.action in ['activate', 'suspend', 'reset_password']:
            return [IsAdminOrAbove()]
        elif self.action in ['update', 'partial_update', 'retrieve']:
            return [IsAuthenticated(), IsActiveUser()]
        elif self.action in ['me', 'update_me', 'change_password', 'delete_account', 'my_data', 'dashboard', 'devices', 'ai_tts_prefs', 'preferences']:
            return [IsAuthenticated(), IsActiveUser()]
        return [IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        if user.has_role_or_above('admin'):
            # Institution admins see their own organisation (plus themselves);
            # superadmins and organisation-less platform admins see everyone.
            return (user_admin.scoped_users(user) | User.objects.filter(id=user.id)).distinct()
        return User.objects.filter(id=user.id)

    def get_object(self):
        pk = self.kwargs.get('pk')
        if pk == 'me':
            return self.request.user
        return super().get_object()

    def _check_assignable_role(self, role):
        """Nobody but a superadmin may create an account at or above their own
        level, and `superadmin` is never assignable through the API."""
        actor = self.request.user
        if role == User.ROLE_SUPERADMIN or (
            not user_admin.is_superadmin(actor)
            and User(role=role).role_hierarchy_level >= actor.role_hierarchy_level
        ):
            raise PermissionDenied('You cannot create an account with this role.')

    def perform_create(self, serializer):
        self._check_assignable_role(serializer.validated_data.get('role', User.ROLE_STUDENT))
        actor = self.request.user
        extra = {}
        if not user_admin.is_superadmin(actor) and actor.organization_id:
            extra['organization'] = actor.organization  # institution admins create in-org only
        user = serializer.save(**extra)
        record_admin_action(actor, 'USER_CREATE', 'user', user.pk, request=self.request,
                            after={'email': user.email, 'role': user.role,
                                   'organization': str(user.organization_id or '')})

    def perform_update(self, serializer):
        target = serializer.instance
        if target.pk != self.request.user.pk:
            user_admin.check_can_mutate(self.request.user, target, user_admin.CAP_EDIT)
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        """Safeguarded delete — same rules as the admin console (anonymise
        instead when academic records exist; reason + typed email required)."""
        target = self.get_object()
        reason = request.data.get('reason', '') if hasattr(request.data, 'get') else ''
        confirm = request.data.get('confirm_email', '') if hasattr(request.data, 'get') else ''
        user_admin.delete_user(request.user, target, reason, confirm, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['get', 'put', 'patch', 'delete'])
    def me(self, request):
        """Get, update, or delete the current user profile."""
        if request.method == 'DELETE':
            return self.delete_account(request)
        if request.method in ('PUT', 'PATCH'):
            serializer = UserUpdateSerializer(
                request.user, data=request.data, partial=(request.method == 'PATCH')
            )
            serializer.is_valid(raise_exception=True)
            serializer.save()
            # Return the full representation so the client gets fresh media URLs.
            return Response(UserSerializer(request.user, context={'request': request}).data)
        serializer = self.get_serializer(request.user)
        return Response(serializer.data)

    @action(detail=False, methods=['post', 'delete'], url_path='delete-account')
    def delete_account(self, request):
        """Self-service account deletion for the current user."""
        serializer = DeleteAccountSerializer(data=request.data if isinstance(request.data, dict) else {})
        serializer.is_valid(raise_exception=True)
        res = user_admin.self_delete_user(
            request.user,
            password=serializer.validated_data.get('password', ''),
            confirm_username=serializer.validated_data.get('confirm_username', ''),
            reason=serializer.validated_data.get('reason', ''),
            request=request,
        )
        return Response(res, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='my-data')
    def my_data(self, request):
        """The signed-in person's own data as a JSON download."""
        from django.http import JsonResponse

        from . import data_export
        from .audit_chain import record_admin_action
        data = data_export.build(request.user)
        record_admin_action(request.user, 'USER_DATA_EXPORT', 'user', request.user.pk, request=request)
        resp = JsonResponse(data, json_dumps_params={'indent': 2, 'ensure_ascii': False})
        resp['Content-Disposition'] = 'attachment; filename="passmark-my-data.json"'
        resp['Cache-Control'] = 'private, no-store'
        return resp

    @action(detail=False, methods=['put', 'patch'])
    def update_me(self, request):
        """Update current user profile."""
        serializer = UserUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @action(detail=False, methods=['post'])
    def change_password(self, request):
        """Change current user password."""
        if request.user.pin_login:
            # A PIN is chosen at join or set by a teacher (class_access), never here.
            return Response({'detail': _('Ask your teacher to reset your PIN.')},
                            status=status.HTTP_400_BAD_REQUEST)
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data['new_password'])
        user_admin.clear_password_reset_request(request.user, save=False)
        request.user.save()
        from . import sessions
        from .models import LoginSession
        sessions.revoke_all_for_user(None, request.user, reason=LoginSession.REASON_PASSWORD,
                                     keep_sid=getattr(request, 'login_session_id', None),
                                     audit=False)
        return Response({"detail": "Password changed successfully."})

    @action(detail=False, methods=['post'])
    def bulk_create(self, request):
        """Bulk create users (admin only, max 100)."""
        serializer = BulkUserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        users_data = serializer.validated_data['users']
        default_password = serializer.validated_data['default_password']
        default_role = serializer.validated_data.get('default_role', 'student')
        self._check_assignable_role(default_role)

        # Same organisation rule as perform_create: institution admins create
        # in their own organisation only.
        actor = request.user
        org = actor.organization if (not user_admin.is_superadmin(actor)
                                     and actor.organization_id) else None

        created_users = []
        errors = []

        for idx, user_data in enumerate(users_data):
            email = str(user_data.get('email') or '').strip()
            role = user_data.get('role', default_role)
            if role not in dict(User.ROLE_CHOICES):
                errors.append({'index': idx, 'email': email, 'error': _('Unknown role.')})
                continue
            try:
                self._check_assignable_role(role)
            except PermissionDenied:
                errors.append({'index': idx, 'email': email,
                               'error': _('You cannot create an account with this role.')})
                continue
            if not email:
                errors.append({'index': idx, 'email': email, 'error': _('Email is required.')})
                continue
            if User.objects.filter(email__iexact=email).exists():
                errors.append({'index': idx, 'email': email,
                               'error': _('An account with this email already exists.')})
                continue
            try:
                user = User.objects.create_user(
                    email=email,
                    password=default_password,
                    first_name=str(user_data.get('first_name', ''))[:150],
                    last_name=str(user_data.get('last_name', ''))[:150],
                    role=role,
                    organization=org,
                )
            except Exception:
                logger.exception('bulk_create: could not create user at index %s', idx)
                errors.append({'index': idx, 'email': email,
                               'error': _('This account could not be created.')})
                continue
            record_admin_action(actor, 'USER_CREATE', 'user', user.pk, request=request,
                                after={'email': user.email, 'role': user.role,
                                       'organization': str(user.organization_id or ''),
                                       'bulk': True})
            created_users.append({
                'id': str(user.id),
                'email': user.email,
                'role': user.role,
            })

        return Response({
            'created': len(created_users),
            'users': created_users,
            'errors': errors,
        }, status=status.HTTP_201_CREATED)

    # Lifecycle actions delegate to apps/accounts/user_admin.py so the
    # hierarchy/organisation guards and audit trail match the admin console.
    @action(detail=True, methods=['post'])
    def activate(self, request, pk=None):
        """Activate (or restore a suspended) user account."""
        user = self.get_object()
        fn = (user_admin.restore_user if user.status == User.STATUS_SUSPENDED
              else user_admin.activate_user)
        fn(request.user, user, reason=request.data.get('reason', ''), request=request)
        return Response({"detail": f"User {user.email} activated."})

    @action(detail=True, methods=['post'])
    def suspend(self, request, pk=None):
        """Suspend a user account (reason required)."""
        user = self.get_object()
        user_admin.suspend_user(request.user, user, request.data.get('reason', ''), request=request)
        return Response({"detail": f"User {user.email} suspended."})

    @action(detail=True, methods=['post'])
    def reset_password(self, request, pk=None):
        """Issue a single-use password-reset link (no plaintext passwords)."""
        user = self.get_object()
        path = user_admin.issue_password_reset(request.user, user, request=request)
        return Response({
            "detail": f"Password reset link issued for {user.email}.",
            "reset_url": request.build_absolute_uri(path),
        })

    @action(detail=False, methods=['get'])
    def dashboard(self, request):
        """Get dashboard data for current user."""
        stats = request.user.get_dashboard_stats()

        # Add recent activities
        from apps.notifications.models import Notification
        recent_notifications = Notification.objects.filter(
            recipient=request.user
        ).order_by('-created_at')[:5]

        stats['recent_activities'] = [
            {
                'type': n.notification_type,
                'message': n.message,
                'created_at': n.created_at,
                'is_read': n.is_read,
            }
            for n in recent_notifications
        ]

        stats['notifications_count'] = Notification.objects.filter(
            recipient=request.user, is_read=False
        ).count()

        serializer = DashboardSerializer(stats)
        return Response(serializer.data)

    @action(detail=False, methods=['get', 'put', 'patch'], url_path='ai-tts-prefs')
    def ai_tts_prefs(self, request):
        """Get or save the current user's AI-Tutor text-to-speech preferences.

        Stored under metadata['ai_tts']; writes MERGE so other metadata keys
        (e.g. 'demo') are never clobbered.
        """
        user = request.user
        meta = dict(user.metadata or {})
        if request.method in ('PUT', 'PATCH'):
            incoming = request.data if isinstance(request.data, dict) else {}
            # Keep only the known, scalar settings — defends against arbitrary payloads.
            allowed = ('profileId', 'rate', 'pitch', 'volume')
            current = dict(meta.get('ai_tts') or {})
            for key in allowed:
                if key in incoming:
                    current[key] = incoming[key]
            meta['ai_tts'] = current
            user.metadata = meta
            user.save(update_fields=['metadata'])
            return Response(current)
        return Response(meta.get('ai_tts') or {})

    @action(detail=False, methods=['get', 'patch'], url_path='preferences')
    def preferences(self, request):
        """Get or update the current user's accessibility & display preferences."""
        pref, _ = UserPreference.objects.get_or_create(user=request.user)
        if request.method == 'PATCH':
            serializer = UserPreferenceSerializer(pref, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            changed = {k: v for k, v in serializer.validated_data.items() if getattr(pref, k) != v}
            if changed:
                serializer.save()
            return Response(UserPreferenceSerializer(pref).data)
        return Response(UserPreferenceSerializer(pref).data)

    @action(detail=False, methods=['get'])
    def devices(self, request):
        """List registered devices for current user."""
        devices = Device.objects.filter(user=request.user)
        serializer = DeviceSerializer(devices, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'], permission_classes=[IsSuperAdmin])
    def demo_accounts(self, request):
        """List seeded demo accounts with their temp credentials (superadmin only)."""
        demo_users = User.objects.filter(metadata__demo__is_demo=True)
        results = []
        for u in demo_users:
            demo = (u.metadata or {}).get('demo', {})
            results.append({
                'id': str(u.id),
                'name': u.get_full_name(),
                'email': u.email,
                'role': u.role,
                'status': u.status,
                'temp_password': demo.get('temp_password', ''),
                'generated_at': demo.get('generated_at'),
                'last_login': u.last_login,
            })
        results.sort(key=lambda r: (r['role'] != 'teacher', r['email']))
        return Response({'count': len(results), 'results': results})

    @action(detail=False, methods=['delete'])
    def remove_device(self, request):
        """Remove a device."""
        device_id = request.data.get('device_id')
        if not device_id:
            return Response(
                {"detail": "device_id is required."},
                status=status.HTTP_400_BAD_REQUEST
            )
        Device.objects.filter(user=request.user, device_id=device_id).delete()
        return Response({"detail": "Device removed."})


def _is_platform_staff(user):
    """Superadmin, or an admin with no organisation (platform-wide)."""
    return user_admin.is_superadmin(user) or (
        user.has_role_or_above('admin') and not user.organization_id)


# Fields only platform staff may change on an organisation: an institution
# admin must not lift its own quotas or (re)activate itself.
# is_active is read-only in the serializer: suspend/reinstate actions only.
_ORG_PLATFORM_FIELDS = ('max_users', 'max_storage_gb')


class OrganizationViewSet(viewsets.ModelViewSet):
    """Organization management ViewSet. Institution admins see and edit only
    their own organisation; creating/deleting organisations and changing
    quotas or activation is platform staff only."""
    serializer_class = OrganizationSerializer
    permission_classes = [IsAdminOrAbove]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    search_fields = ['name', 'code', 'email', 'country', 'city', 'district']
    filterset_fields = ['is_active', 'institution_type', 'district', 'is_deleted']
    lookup_field = 'slug'

    def get_object(self):
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        val = self.kwargs.get(lookup_url_kwarg)
        include_deleted = (
            self.action in ('restore', 'hard_delete', 'destroy')
            or self.request.query_params.get('include_deleted') == 'true'
            or self.request.query_params.get('status') == 'deleted'
        )
        base_qs = user_admin.scoped_organizations(self.request.user, include_deleted=include_deleted) if include_deleted else self.get_queryset()
        queryset = self.filter_queryset(base_qs)
        try:
            import uuid
            uuid_val = uuid.UUID(str(val))
            obj = queryset.filter(id=uuid_val).first()
            if obj:
                self.check_object_permissions(self.request, obj)
                return obj
        except (ValueError, TypeError):
            pass
        obj = queryset.filter(**{self.lookup_field: val}).first()
        if obj:
            self.check_object_permissions(self.request, obj)
            return obj
        from django.http import Http404
        raise Http404(_("No Organization matches the given query."))

    def get_queryset(self):
        is_staff = _is_platform_staff(self.request.user)
        status_param = self.request.query_params.get('status', '').strip().lower()
        is_deleted_param = self.request.query_params.get('is_deleted', '').strip().lower()

        if is_staff and (status_param == 'deleted' or is_deleted_param in ('true', '1')):
            return user_admin.scoped_organizations(self.request.user, include_deleted=True).filter(is_deleted=True)
        if is_staff and self.request.query_params.get('include_deleted') == 'true':
            return user_admin.scoped_organizations(self.request.user, include_deleted=True)

        return user_admin.scoped_organizations(self.request.user, include_deleted=False)

    def perform_create(self, serializer):
        if not _is_platform_staff(self.request.user):
            raise PermissionDenied(_('Only platform administrators can create organisations.'))
        name = serializer.validated_data.get('name', '')
        slug = serializer.validated_data.get('slug')
        if not slug and name:
            from django.utils.text import slugify
            base_slug = slugify(name) or 'org'
            slug = base_slug
            counter = 1
            while Organization.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            serializer.save(slug=slug)
        else:
            serializer.save()

    def perform_update(self, serializer):
        if not _is_platform_staff(self.request.user):
            changed = [f for f in _ORG_PLATFORM_FIELDS if f in serializer.validated_data
                       and serializer.validated_data[f] != getattr(serializer.instance, f)]
            if changed:
                raise PermissionDenied(_('Only platform administrators can change these settings.'))
        serializer.save()

    def perform_destroy(self, instance):
        if not _is_platform_staff(self.request.user):
            raise PermissionDenied(_('Only platform administrators can delete organisations.'))
        is_hard = (
            self.request.query_params.get('hard') == 'true'
            or self.request.data.get('hard') is True
            or self.request.query_params.get('mode') == 'hard'
        )
        if is_hard:
            if not user_admin.is_superadmin(self.request.user):
                raise PermissionDenied(_('Only superadmins can permanently delete institutions.'))
            record_admin_action(self.request.user, 'INSTITUTION_HARD_DELETE', 'Organization', str(instance.pk),
                                before={'name': instance.name}, after=None, reason='Permanent deletion', request=self.request)
            instance.hard_delete()
        else:
            if instance.is_deleted:
                # A second DELETE must not restart the 30-day retention clock.
                exc = APIException(_('Institution is already in the recycle bin.'))
                exc.status_code = status.HTTP_409_CONFLICT
                raise exc
            record_admin_action(self.request.user, 'INSTITUTION_SOFT_DELETE', 'Organization', str(instance.pk),
                                before={'is_deleted': False}, after={'is_deleted': True}, reason='Moved to recycle bin', request=self.request)
            instance.soft_delete(retention_days=30)

    @action(detail=True, methods=['post'])
    def suspend(self, request, slug=None):
        if not _is_platform_staff(request.user):
            raise PermissionDenied(_('Only platform administrators can suspend institutions.'))
        org = self.get_object()
        reason = request.data.get('reason', '').strip() or _('Suspended by platform administrator')
        org.is_active = False
        org.save(update_fields=['is_active', 'updated_at'])
        record_admin_action(request.user, 'INSTITUTION_SUSPEND', 'Organization', str(org.pk),
                            before={'is_active': True}, after={'is_active': False}, reason=reason, request=request)
        return Response(self.get_serializer(org).data)

    @action(detail=True, methods=['post'])
    def reinstate(self, request, slug=None):
        if not _is_platform_staff(request.user):
            raise PermissionDenied(_('Only platform administrators can reinstate institutions.'))
        org = self.get_object()
        reason = request.data.get('reason', '').strip() or _('Reinstated by platform administrator')
        org.is_active = True
        org.save(update_fields=['is_active', 'updated_at'])
        record_admin_action(request.user, 'INSTITUTION_REINSTATE', 'Organization', str(org.pk),
                            before={'is_active': False}, after={'is_active': True}, reason=reason, request=request)
        return Response(self.get_serializer(org).data)

    @action(detail=True, methods=['post'])
    def restore(self, request, slug=None):
        if not _is_platform_staff(request.user):
            raise PermissionDenied(_('Only platform administrators can restore deleted institutions.'))
        org = self.get_object()
        if not org.is_deleted:
            return Response({'detail': _('Institution is not in recycle bin.')}, status=status.HTTP_400_BAD_REQUEST)
        org.restore()
        record_admin_action(request.user, 'INSTITUTION_RESTORE', 'Organization', str(org.pk),
                            before={'is_deleted': True}, after={'is_deleted': False}, reason='Restored from recycle bin', request=request)
        return Response(self.get_serializer(org).data)

    @action(detail=True, methods=['post', 'delete'])
    def hard_delete(self, request, slug=None):
        if not user_admin.is_superadmin(request.user):
            raise PermissionDenied(_('Only superadmins can permanently delete institutions.'))
        org = self.get_object()
        name = org.name
        pk = str(org.pk)
        record_admin_action(request.user, 'INSTITUTION_HARD_DELETE', 'Organization', pk,
                            before={'name': name}, after=None, reason='Permanent deletion', request=request)
        org.hard_delete()
        return Response({'detail': _('Institution and all associated settings permanently deleted.')}, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def summary(self, request):
        if not _is_platform_staff(request.user):
            raise PermissionDenied(_('Only platform administrators can view this summary.'))
        qs = user_admin.scoped_organizations(request.user, include_deleted=False)
        total = qs.count()
        active = qs.filter(is_active=True).count()
        suspended = qs.filter(is_active=False).count()
        deleted = user_admin.scoped_organizations(request.user, include_deleted=True).filter(is_deleted=True).count()
        total_members = User.objects.filter(organization__in=qs, is_active=True).count()
        return Response({
            'total': total,
            'active': active,
            'suspended': suspended,
            'deleted': deleted,
            'total_members': total_members,
            'pending_applications': 0,
        })


def _scoped_groups(user):
    """Groups in the caller's organisation (plus org-less ones) and any group
    they teach. Superadmins and platform admins see all."""
    return scope_for_user(Group.objects.select_related('organization', 'teacher'), user,
                          org_field='organization', instructor_field='teacher')


def _can_manage_group(user, group):
    if _is_platform_staff(user) or group.teacher_id == user.id:
        return True
    return bool(user.has_role_or_above('admin') and user.organization_id
                and group.organization_id == user.organization_id)


class GroupViewSet(viewsets.ModelViewSet):
    """Group/Class management ViewSet. Teachers manage the groups they teach,
    institution admins the groups in their organisation."""
    serializer_class = GroupSerializer
    permission_classes = [IsTeacherOrAbove]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['organization', 'teacher', 'is_active']
    search_fields = ['name', 'description']
    lookup_field = 'slug'

    def get_queryset(self):
        return _scoped_groups(self.request.user)

    def _check_target(self, data):
        user = self.request.user
        if _is_platform_staff(user):
            return
        org = data.get('organization')
        if org is not None and org.id != user.organization_id:
            raise PermissionDenied(_('You can only manage groups in your own organisation.'))
        teacher = data.get('teacher')
        if teacher is not None and teacher.organization_id != user.organization_id:
            raise PermissionDenied(_('The teacher must belong to your organisation.'))

    def perform_create(self, serializer):
        self._check_target(serializer.validated_data)
        extra = {}
        if (not _is_platform_staff(self.request.user)
                and serializer.validated_data.get('organization') is None):
            extra['organization_id'] = self.request.user.organization_id
        serializer.save(**extra)

    def perform_update(self, serializer):
        if not _can_manage_group(self.request.user, serializer.instance):
            raise PermissionDenied(_('You do not manage this group.'))
        self._check_target(serializer.validated_data)
        serializer.save()

    def perform_destroy(self, instance):
        if not _can_manage_group(self.request.user, instance):
            raise PermissionDenied(_('You do not manage this group.'))
        instance.delete()


class GroupMemberViewSet(viewsets.ModelViewSet):
    """Group membership ViewSet, limited to groups the caller can see. Changes
    need the right to manage the group, and members must share its organisation."""
    serializer_class = GroupMemberSerializer
    permission_classes = [IsTeacherOrAbove]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['group', 'user', 'is_active']

    def get_queryset(self):
        return GroupMember.objects.select_related('group', 'user').filter(
            group__in=_scoped_groups(self.request.user))

    def _check(self, group, member):
        user = self.request.user
        if not _can_manage_group(user, group):
            raise PermissionDenied(_('You do not manage this group.'))
        if (member is not None and group.organization_id
                and member.organization_id != group.organization_id
                and not _is_platform_staff(user)):
            raise PermissionDenied(_("That user is not in this group's organisation."))

    def perform_create(self, serializer):
        d = serializer.validated_data
        self._check(d['group'], d.get('user'))
        serializer.save()

    def perform_update(self, serializer):
        inst = serializer.instance
        self._check(inst.group, inst.user)
        d = serializer.validated_data
        self._check(d.get('group', inst.group), d.get('user', inst.user))
        serializer.save()

    def perform_destroy(self, instance):
        self._check(instance.group, None)
        instance.delete()


class GuardianLinkViewSet(viewsets.ModelViewSet):
    """Consent-based parent↔student links + read-only child data for parents.

    - A parent (or admin) creates a PENDING request by the child's email.
    - The child (student) or an admin approves/rejects it.
    - Once approved, the parent can read that child's learning summary.
    """
    serializer_class = GuardianLinkSerializer
    permission_classes = [IsActiveUser]

    def get_serializer_context(self):
        return {**super().get_serializer_context(), 'request': self.request}

    def get_queryset(self):
        user = self.request.user
        qs = GuardianLink.objects.select_related('guardian', 'student')
        if _is_platform_staff(user):
            return qs
        own = Q(guardian=user) | Q(student=user)
        if user.has_role_or_above('admin'):
            # Institution admins: links for students of their own organisation.
            return qs.filter(own | Q(student__organization_id=user.organization_id)).distinct()
        return qs.filter(own)

    def create(self, request, *args, **kwargs):
        from . import guardians

        if not (guardians.is_guardian_role(request.user) or _is_platform_staff(request.user)):
            raise PermissionDenied(_('Only parent or guardian accounts can ask to link to a student.'))
        serializer = GuardianLinkRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        identifier = d.get('student_email') or d.get('student_phone')
        method = GuardianLink.METHOD_EMAIL if d.get('student_email') else GuardianLink.METHOD_PHONE
        students = User.objects.filter(role=User.ROLE_STUDENT, is_active=True)
        if d.get('student_email'):
            student = students.filter(email__iexact=d['student_email']).first()
        else:
            student = students.filter(phone=d['student_phone']).first()
        if student is not None and student.pk == request.user.pk:
            student = None
        digest = guardians.identifier_digest(identifier)
        fields = {
            'relationship': (d.get('relationship') or 'parent')[:50],
            'status': GuardianLink.STATUS_PENDING,
            'requested_by': request.user,
            'match_method': method,
            'requested_hint': guardians.mask_identifier(identifier),
            'identifier_digest': digest,
        }
        # Same reply, and at most one row, whether or not the identifier
        # matched a student: the response never confirms an account exists.
        if student is not None:
            link, created = GuardianLink.objects.get_or_create(
                guardian=request.user, student=student, defaults=fields)
        else:
            link, created = GuardianLink.objects.get_or_create(
                guardian=request.user, student=None, identifier_digest=digest, defaults=fields)
        if created and student is not None:
            self._notify_student(link)
        return Response({'detail': _('Guardian link request recorded.')}, status=status.HTTP_202_ACCEPTED)

    @staticmethod
    def _notify_student(link):
        from apps.notifications.models import Notification
        name = link.guardian.get_full_name() or link.guardian.display_identifier
        try:
            Notification.objects.create(
                recipient=link.student,
                notification_type=Notification.TYPE_SYSTEM,
                title=_('A parent asked to follow your progress'),
                message=_('%(name)s asked to see your exam and quiz results. '
                          'Approve only if you know them.') % {'name': name},
                action_url='/family/',
                action_text=_('Review request'),
                related_object_type='guardian_link',
                related_object_id=str(link.pk),
                is_important=True,
            )
        except Exception:
            logger.warning('Could not notify student of guardian request', exc_info=True)

    def _decide(self, request, pk, action):
        link = self.get_object()
        user = request.user
        is_child = user.pk == link.student_id
        if user.pk == link.guardian_id or not (is_child or user.has_role_or_above('admin')):
            raise PermissionDenied(_('Not permitted.'))
        if link.student_id is None or link.status != GuardianLink.STATUS_PENDING:
            from rest_framework.exceptions import ValidationError as DRFValidationError
            raise DRFValidationError(_('This request has already been decided.'))
        if action == 'approve':
            link.approve(user)
        else:
            link.reject(user)
        if not is_child:
            record_admin_action(user, f'GUARDIAN_LINK_{action.upper()}', 'guardian_link', str(link.pk),
                                after={'guardian_id': str(link.guardian_id), 'student_id': str(link.student_id)},
                                request=request)
        return Response(GuardianLinkSerializer(link, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._decide(request, pk, 'approve')

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._decide(request, pk, 'reject')

    @action(detail=False, methods=['get'])
    def pending_for_me(self, request):
        """Pending requests where the caller is the student (approval inbox)."""
        qs = GuardianLink.objects.filter(
            student=request.user, status=GuardianLink.STATUS_PENDING,
        ).select_related('guardian')
        return Response(GuardianLinkSerializer(qs, many=True).data)

    @action(detail=False, methods=['get'])
    def children(self, request):
        """Approved children for the calling guardian."""
        qs = GuardianLink.objects.filter(
            guardian=request.user, status=GuardianLink.STATUS_APPROVED,
        ).select_related('student')
        return Response([{
            'link_id': str(l.id),
            'id': str(l.student_id),
            'name': l.student.get_full_name() or l.student.display_identifier,
            'email': l.student.display_identifier,
        } for l in qs])

    @action(detail=False, methods=['get'], url_path='child-summary')
    def child_summary(self, request):
        """Read-only learning summary for one approved child. ?student=<uuid>."""
        student_id = request.query_params.get('student')
        if not student_id:
            return Response({'detail': 'student query param required.'},
                            status=status.HTTP_400_BAD_REQUEST)
        allowed = (
            (request.user.has_role_or_above('admin')
             and user_admin.scoped_users(request.user).filter(id=student_id).exists()) or
            GuardianLink.objects.filter(
                guardian=request.user, student_id=student_id,
                status=GuardianLink.STATUS_APPROVED,
            ).exists()
        )
        if not allowed:
            return Response({'detail': 'You do not have access to this student.'},
                            status=status.HTTP_403_FORBIDDEN)
        try:
            student = User.objects.get(id=student_id)
        except (User.DoesNotExist, ValueError, ValidationError):
            return Response({'detail': 'Student not found.'}, status=status.HTTP_404_NOT_FOUND)
        from apps.exambank.services import reports
        return Response(reports.student_summary(student))


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only audit trail + compliance summary for the auditor dashboard.

    Gated to auditors and admins. The feed is filterable; `summary` returns the
    aggregates (events, security, anomalies, platform KPIs) the dashboard shows.

    Scope (audit F-02): superadmins and org-less staff see every row; anyone tied
    to an organisation sees only rows whose actor belongs to that organisation
    (same rule as `user_admin.scoped_users`). AuditLog has no organisation
    column, so anonymous rows (failed sign-ins, public pages) are platform-only.
    List, detail, `summary` and `export` all read through `_scope_org_id()`.
    """
    serializer_class = AuditLogSerializer
    permission_classes = [IsAuditorOrAdmin]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['action', 'resource_type', 'status_code', 'user']
    search_fields = ['path', 'user__email', 'resource_type']
    ordering_fields = ['created_at', 'status_code', 'response_time_ms']
    ordering = ['-created_at']

    def _scope_org_id(self):
        """None = platform-wide; otherwise the only organisation this viewer may see."""
        viewer = self.request.user
        if user_admin.is_superadmin(viewer) or not viewer.organization_id:
            return None
        return viewer.organization_id

    def _scoped_logs(self):
        org_id = self._scope_org_id()
        qs = AuditLog.objects.all()
        if org_id is not None:
            qs = qs.filter(user__organization_id=org_id)
        return qs

    def get_queryset(self):
        qs = self._scoped_logs().select_related('user')
        params = self.request.query_params
        since = params.get('since')
        until = params.get('until')
        if since:
            qs = qs.filter(created_at__gte=since)
        if until:
            qs = qs.filter(created_at__lte=until)
        return qs

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Compliance/security/anomaly aggregates over the last `days` (default 7)."""
        try:
            days = int(request.query_params.get('days', 7))
        except (TypeError, ValueError):
            days = 7
        # An unbounded value overflows timedelta (500) or scans the whole table.
        days = max(1, min(days, 366))
        now = timezone.now()
        since = now - timedelta(days=days)
        day_ago = now - timedelta(days=1)
        org_id = self._scope_org_id()
        scoped = self._scoped_logs()
        users = User.objects.all() if org_id is None else User.objects.filter(organization_id=org_id)
        logs = scoped.filter(created_at__gte=since)

        # Events by action
        by_action = {a: 0 for a in ['READ', 'CREATE', 'UPDATE', 'DELETE', 'OTHER']}
        for row in logs.values('action').annotate(n=Count('id')):
            by_action[row['action']] = by_action.get(row['action'], 0) + row['n']
        writes = by_action.get('CREATE', 0) + by_action.get('UPDATE', 0) + by_action.get('DELETE', 0)
        total_7d = logs.count()
        total_24h = scoped.filter(created_at__gte=day_ago).count()
        active_users = logs.filter(user__isnull=False).values('user').distinct().count()

        # Data-change volume sparkline (writes/day, 14 days)
        spark_since = now - timedelta(days=13)
        write_rows = (
            scoped
            .filter(created_at__gte=spark_since, action__in=['CREATE', 'UPDATE', 'DELETE'])
            .values('created_at__date').annotate(n=Count('id'))
        )
        wmap = {r['created_at__date']: r['n'] for r in write_rows}
        sparkline = []
        for i in range(13, -1, -1):
            d = (now - timedelta(days=i)).date()
            sparkline.append({'date': d.strftime('%Y-%m-%d'), 'writes': wmap.get(d, 0)})

        # Security & access
        login_logs = logs.filter(
            Q(path__icontains='auth/login') | Q(path__icontains='auth/mfa/verify')
        )
        failed_logins = login_logs.filter(status_code__gte=400).count()
        successful_logins = login_logs.filter(status_code=200).count()
        denied_403 = logs.filter(status_code=403).count()
        locked_accounts = users.filter(locked_until__gt=now).count()
        recent_logins = [
            {'ip': str(l.ip_address or ''), 'status': l.status_code, 'at': l.created_at}
            for l in login_logs.order_by('-created_at')[:8]
        ]

        # Anomalies
        client_4xx = logs.filter(status_code__gte=400, status_code__lt=500).count()
        server_5xx = logs.filter(status_code__gte=500).count()
        error_rate = round(((client_4xx + server_5xx) / total_7d) * 100, 1) if total_7d else 0
        top_users = [
            {'email': r['user__email'], 'count': r['n']}
            for r in logs.filter(user__isnull=False).values('user__email')
                         .annotate(n=Count('id')).order_by('-n')[:5]
        ]

        # Platform KPIs (oversight)
        from apps.exambank.models import ExamPracticeAttempt, ExamQuestion
        from apps.quizzes.models import Quiz
        quizzes = Quiz.objects.all() if org_id is None else Quiz.objects.filter(organization_id=org_id)
        attempts = (
            ExamPracticeAttempt.objects.all()
            if org_id is None
            else ExamPracticeAttempt.objects.filter(student__organization_id=org_id)
        )
        platform = {
            'total_users': users.count(),
            'active_users': users.filter(status='active').count(),
            'published_questions': ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED).count(),
            'total_quizzes': quizzes.count(),
            'total_exam_attempts': attempts.count(),
        }

        return Response({
            'window_days': days,
            'events': {
                'total_24h': total_24h, 'total_7d': total_7d,
                'reads': by_action.get('READ', 0), 'writes': writes,
                'active_users': active_users, 'by_action': by_action,
            },
            'activity_sparkline': sparkline,
            'security': {
                'failed_logins': failed_logins, 'successful_logins': successful_logins,
                'denied_403': denied_403, 'locked_accounts': locked_accounts,
                'recent_logins': recent_logins,
            },
            'anomalies': {
                'client_4xx': client_4xx, 'server_5xx': server_5xx,
                'error_rate': error_rate, 'top_users': top_users,
            },
            'platform': platform,
        })

    @action(detail=False, methods=['get'])
    def export(self, request):
        """Stream the filtered audit trail as CSV (same filters as the list view)."""
        qs = self.filter_queryset(self.get_queryset())
        row_count = qs.count()

        from apps.accounts.net import client_ip
        ip_address = client_ip(request)
        AuditLog.objects.create(
            user=request.user, action='EXPORT', resource_type='audit_log',
            resource_id='', method='GET', path=request.path,
            request_data={'filters': dict(request.query_params), 'count': row_count},
            ip_address=ip_address,
            user_agent=request.META.get('HTTP_USER_AGENT', '')[:500],
            status_code=200,
        )

        def rows():
            for log in qs.select_related('user').iterator():
                yield [
                    log.created_at.isoformat() if log.created_at else '',
                    log.user.email if log.user_id else '',
                    log.action,
                    log.resource_type,
                    log.resource_id,
                    log.method,
                    log.path,
                    str(log.ip_address or ''),
                    log.status_code if log.status_code is not None else '',
                    log.response_time_ms if log.response_time_ms is not None else '',
                ]

        header = [
            'When', 'User', 'Action', 'Resource Type', 'Resource ID',
            'Method', 'Path', 'IP Address', 'Status Code', 'Response Time (ms)',
        ]
        if (request.query_params.get('file') or request.query_params.get('fmt') or '').lower() == 'pdf':
            from utils.pdf_export import pdf_response
            return pdf_response(
                f"audit_log_{timezone.now().strftime('%Y-%m-%d')}.pdf",
                'Platform Audit Trail Report',
                header,
                rows(),
                subtitle=f"Exported by {request.user.email} · {row_count} event(s)",
                request=request,
            )
        filename = f"audit_log_{timezone.now().strftime('%Y-%m-%d')}.csv"
        return stream_csv(filename, header, rows())


from django.shortcuts import render


def organizations_directory_view(request):
    """Publicly browsable directory of registered schools and examination centers on PassMark Online."""
    user = getattr(request, 'user', None)
    user_is_superadmin = bool(
        user and user.is_authenticated and (
            user.is_superuser or getattr(user, 'role', '') == 'superadmin' or user_admin.is_superadmin(user)
        )
    )

    status_filter = request.GET.get('status', '').strip().lower()
    query = request.GET.get('q', '').strip()
    base_qs = Organization.objects.exclude(institution_type=Organization.TYPE_INDEPENDENT)

    if user_is_superadmin and status_filter == 'deleted':
        qs = base_qs.filter(is_deleted=True)
    elif user_is_superadmin and status_filter == 'suspended':
        qs = base_qs.filter(is_active=False, is_deleted=False)
    elif user_is_superadmin and status_filter == 'all':
        qs = base_qs.filter(is_deleted=False)
    else:
        qs = base_qs.filter(is_active=True, is_deleted=False)

    qs = qs.annotate(
        members_count=Count('members', distinct=True),
        quizzes_count=Count('quizzes', distinct=True),
    ).order_by('name')

    if query:
        qs = qs.filter(
            Q(name__icontains=query)
            | Q(city__icontains=query)
            | Q(description__icontains=query)
        )

    total_institutions = Organization.objects.filter(is_active=True, is_deleted=False).exclude(
        institution_type=Organization.TYPE_INDEPENDENT).count()
    total_learners = User.objects.filter(is_active=True).count()
    suspended_count = Organization.objects.filter(is_active=False, is_deleted=False).exclude(
        institution_type=Organization.TYPE_INDEPENDENT).count() if user_is_superadmin else 0
    deleted_count = Organization.objects.filter(is_deleted=True).exclude(
        institution_type=Organization.TYPE_INDEPENDENT).count() if user_is_superadmin else 0

    return render(request, 'accounts/organizations_list.html', {
        'institutions': qs,
        'search_query': query,
        'status_filter': status_filter,
        'is_superadmin': user_is_superadmin,
        'total_institutions': total_institutions,
        'total_learners': total_learners,
        'suspended_count': suspended_count,
        'deleted_count': deleted_count,
    })


class IdDocumentView(APIView):
    """Stream a user's ID document from private storage."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        import mimetypes
        import os
        from django.http import FileResponse, Http404
        from .audit_chain import record_admin_action

        if str(request.user.pk) == str(pk):
            target = request.user
        else:
            if user_admin.CAP_VIEW_SENSITIVE not in user_admin.capabilities(request.user):
                raise Http404
            target = user_admin.scoped_users(request.user).filter(pk=pk).first()
            if target is None:
                raise Http404
            if target.id_document:
                record_admin_action(request.user, 'ID_DOCUMENT_VIEW', 'user', str(target.pk),
                                    request=request)
        if not target.id_document:
            raise Http404
        try:
            fh = target.id_document.open('rb')
        except (FileNotFoundError, OSError):
            raise Http404
        ext = os.path.splitext(target.id_document.name)[1].lower()
        ctype = mimetypes.guess_type(f'file{ext}')[0] or 'application/octet-stream'
        resp = FileResponse(fh, content_type=ctype)
        resp['Content-Disposition'] = f'inline; filename="id-document{ext}"'
        resp['Cache-Control'] = 'private, no-store'
        return resp


# The institutional-administration viewsets (campuses, institutional roles and
# grants, escalations, the parent portal requests) live in institution_views.py.
# Re-exported so existing imports from this module keep working.
from .institution_views import (  # noqa: E402,F401
    OrganizationGroupViewSet, CampusViewSet, CampusMembershipViewSet, CampusTransferViewSet,
    InstitutionalRoleViewSet, UserRoleAssignmentViewSet, TemporaryPermissionViewSet,
    PermissionEscalationViewSet, ParentAbsenceExplanationViewSet, ParentTransferRequestViewSet,
    AcademicConsultationViewSet,
)
