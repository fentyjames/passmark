"""Institutional administration API: campuses, institutional roles and grants,
escalation requests, and the parent portal's requests.

Every viewset here guards update and destroy with the same right as create
(``institution_access.ManagedWriteMixin``), and checks that the rows a request
names (campus, user, role) belong to the actor's own institution. Decisions
(approve / reject / review / respond) happen only through their actions; the
decision fields are read-only on the serializers.
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext as _
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from . import institution_access as ia
from .models import (
    AcademicConsultation, Campus, CampusMembership, CampusTransfer, GuardianLink,
    InstitutionalRole, OrganizationGroup, OrganizationGroupMembership,
    ParentAbsenceExplanation, ParentTransferRequest, PermissionEscalationRequest,
    RolePermission, TemporaryPermission, UserRoleAssignment,
)
from .serializers import (
    AcademicConsultationSerializer, CampusMembershipSerializer, CampusSerializer,
    CampusTransferSerializer, InstitutionalRoleSerializer, OrganizationGroupSerializer,
    ParentAbsenceExplanationSerializer, ParentTransferRequestSerializer,
    PermissionEscalationRequestSerializer, TemporaryPermissionSerializer,
    UserRoleAssignmentSerializer,
)

logger = logging.getLogger(__name__)

NOTES_MAX = 2000


def _notes(request, key='notes'):
    return str(request.data.get(key) or '')[:NOTES_MAX]


def _clean_scope(scope_type, scope_id, org_id):
    """-> the scope_id to store for a grant, or a 400.

    Institution scope stores no id. A campus or class scope must name a campus
    or class arm of ``org_id`` (the institution of the person who gets the
    right). Department scope has no model behind it yet, so it is refused
    rather than stored as a grant that silently never applies.
    """
    from apps.accounts.models import Campus, Group
    scope_type = scope_type or UserRoleAssignment.SCOPE_INSTITUTION
    if scope_type == UserRoleAssignment.SCOPE_INSTITUTION:
        return None
    if scope_type == UserRoleAssignment.SCOPE_DEPARTMENT:
        raise ValidationError({'scope_type': _("Department-level access is not available yet.")})
    if not scope_id:
        raise ValidationError({'scope_id': _("Choose the campus or cohort group this applies to.")})
    model = Campus if scope_type == UserRoleAssignment.SCOPE_CAMPUS else Group
    if not org_id or not model.objects.filter(pk=scope_id, organization_id=org_id).exists():
        raise ValidationError({'scope_id': _("That campus or group is not in this person's institution.")})
    return scope_id


def _grant_snapshot(row):
    """The audited fields of a role assignment or temporary permission."""
    data = {'user': str(row.user_id), 'scope_type': row.scope_type,
            'scope_id': str(row.scope_id) if row.scope_id else None}
    if isinstance(row, UserRoleAssignment):
        data.update(role=str(row.role_id), is_active=row.is_active,
                    effective_start=row.effective_start, effective_end=row.effective_end)
    else:
        data.update(permission=row.permission_codename, starts_at=row.starts_at,
                    expires_at=row.expires_at, is_revoked=row.is_revoked)
    return data


def _role_snapshot(role):
    return {'name': role.name, 'code': role.code, 'is_active': role.is_active,
            'organization': str(role.organization_id) if role.organization_id else None,
            'permissions': sorted(role.permissions.values_list('permission_codename', flat=True))}


def _audit(request, action, resource_type, resource_id, **kw):
    from .audit_chain import record_admin_action
    record_admin_action(request.user, action, resource_type, str(resource_id), request=request, **kw)


def _already_decided():
    return Response(
        {'error': _("This request has already been decided."), 'code': 'not_pending'},
        status=status.HTTP_409_CONFLICT)


# ------------------------------------------------------------------------------
# Multi-campus
# ------------------------------------------------------------------------------

class OrganizationGroupViewSet(viewsets.ModelViewSet):
    """Management of parent organizations and school networks."""
    serializer_class = OrganizationGroupSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if ia.is_superadmin(user):
            return OrganizationGroup.objects.all()
        # Group members or admins of member institutions
        user_org_group_id = getattr(getattr(user, 'organization', None), 'organization_group_id', None)
        return OrganizationGroup.objects.filter(
            Q(memberships__user=user) | Q(id=user_org_group_id)
        ).distinct()

    def _require_superadmin(self):
        if not ia.is_superadmin(self.request.user):
            raise PermissionDenied(_("Only platform superadmins can manage organization groups."))

    def perform_create(self, serializer):
        self._require_superadmin()
        group = serializer.save()
        OrganizationGroupMembership.objects.create(
            group=group,
            user=self.request.user,
            role=OrganizationGroupMembership.ROLE_GROUP_ADMIN,
            can_view_financials=True,
        )

    def perform_update(self, serializer):
        self._require_superadmin()
        serializer.save()

    def perform_destroy(self, instance):
        self._require_superadmin()
        instance.delete()


class CampusViewSet(ia.ManagedWriteMixin, viewsets.ModelViewSet):
    """Institutional campus and branch management."""
    serializer_class = CampusSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = Campus.objects.select_related('organization', 'campus_head').all()
        user = self.request.user
        if ia.is_superadmin(user):
            return qs
        org_id = getattr(user, 'organization_id', None)
        if not org_id:
            return qs.none()
        return qs.filter(organization_id=org_id)

    def _check_head(self, serializer, org):
        head = serializer.validated_data.get('campus_head')
        if head is not None and org is not None and head.organization_id != org.pk:
            raise ValidationError({'campus_head': _("The campus head must belong to this institution.")})

    def perform_create(self, serializer):
        user = self.request.user
        ia.require_manage(user, message=_("Only authorized administrators can create campuses."))
        org = ia.org_for_write(user, serializer.validated_data.get('organization'))
        if not org:
            raise ValidationError({'organization': _("Institution is required.")})
        self._check_head(serializer, org)
        serializer.save(organization=org)

    def perform_update(self, serializer):
        self.check_manage(serializer.instance)
        self._check_head(serializer, serializer.instance.organization)
        # A campus never moves to another institution.
        serializer.save(organization=serializer.instance.organization)


class CampusMembershipViewSet(ia.ManagedWriteMixin, viewsets.ModelViewSet):
    """Assigning users (students, staff, teachers) to campuses."""
    serializer_class = CampusMembershipSerializer
    permission_classes = [IsAuthenticated]

    def row_org_ids(self, instance):
        return [instance.campus.organization_id]

    def get_queryset(self):
        qs = CampusMembership.objects.select_related('campus', 'user').all()
        user = self.request.user
        if ia.is_superadmin(user):
            return qs
        org_id = getattr(user, 'organization_id', None)
        if not org_id:
            return qs.none()
        qs = qs.filter(campus__organization_id=org_id)
        if not (ia.can_manage(user) or user.has_role_or_above('teacher')):
            # Students and parents see their own campus placement, not the roster.
            qs = qs.filter(user=user)
        return qs

    def _check_targets(self, serializer):
        data = serializer.validated_data
        inst = serializer.instance
        campus = data.get('campus') or getattr(inst, 'campus', None)
        member = data.get('user') or getattr(inst, 'user', None)
        ia.require_scope(self.request.user, campus.organization_id)
        if member.organization_id != campus.organization_id:
            raise ValidationError({'user': _("That person does not belong to this campus's institution.")})

    def perform_create(self, serializer):
        ia.require_manage(self.request.user, message=_("Only administrators can assign campus memberships."))
        self._check_targets(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self.check_manage(serializer.instance)
        self._check_targets(serializer)
        serializer.save()


class CampusTransferViewSet(ia.ManagedWriteMixin, viewsets.ModelViewSet):
    """Student campus transfer requests, approval, and execution."""
    serializer_class = CampusTransferSerializer
    permission_classes = [IsAuthenticated]
    manage_permission = 'student.transfer'

    _OPEN = (CampusTransfer.STATUS_PENDING, CampusTransfer.STATUS_SOURCE_APPROVED,
             CampusTransfer.STATUS_DEST_APPROVED)

    def row_org_ids(self, instance):
        return [instance.source_campus.organization_id]

    def row_places(self, instance):
        # A campus-scoped holder manages transfers out of their own campus.
        return {'campus': instance.source_campus_id}

    def get_queryset(self):
        user = self.request.user
        qs = CampusTransfer.objects.select_related('student', 'source_campus', 'destination_campus').all()
        if ia.is_superadmin(user):
            return qs
        org_id = getattr(user, 'organization_id', None)
        if org_id and ia.can_manage(user, self.manage_permission):
            return qs.filter(source_campus__organization_id=org_id)
        # Students / guardians see their own transfers; campus-scoped holders
        # also see transfers out of their campuses.
        own = Q(student=user) | Q(requested_by=user)
        campus_ids, _arms = ia.scoped_places(user, self.manage_permission)
        if campus_ids:
            own |= Q(source_campus_id__in=campus_ids)
        return qs.filter(own)

    def perform_create(self, serializer):
        user = self.request.user
        student = serializer.validated_data.get('student')
        source_campus = serializer.validated_data.get('source_campus')
        ia.require_manage(user, self.manage_permission, campus=source_campus,
                          message=_("You do not have permission to request student transfers."))
        destination_campus = serializer.validated_data.get('destination_campus')
        if source_campus == destination_campus:
            raise ValidationError({'destination_campus': _("Destination campus must be different from source campus.")})
        if source_campus.organization_id != destination_campus.organization_id:
            raise ValidationError({'destination_campus': _("Both campuses must belong to the same institution.")})
        ia.require_scope(user, source_campus.organization_id)
        if student.organization_id != source_campus.organization_id:
            raise ValidationError({'student': _("That student does not belong to this institution.")})
        serializer.save(requested_by=user, status=CampusTransfer.STATUS_PENDING)

    def _decide(self, request, new_status, allowed_from):
        """Decide under a row lock so two reviewers cannot both act on one transfer."""
        self.check_manage(self.get_object())
        with transaction.atomic():
            transfer = CampusTransfer.objects.select_for_update().select_related(
                'student', 'source_campus', 'destination_campus').get(pk=self.kwargs['pk'])
            if transfer.status not in allowed_from:
                return _already_decided()
            if new_status == CampusTransfer.STATUS_COMPLETED:
                # Move the primary campus; the old membership row stays as history.
                CampusMembership.objects.filter(
                    user=transfer.student, campus=transfer.source_campus).update(is_primary=False)
                CampusMembership.objects.update_or_create(
                    user=transfer.student,
                    campus=transfer.destination_campus,
                    defaults={'role_in_campus': 'student', 'is_primary': True, 'is_active': True},
                )
            transfer.status = new_status
            transfer.approved_by = request.user
            if 'notes' in request.data:
                transfer.approval_notes = _notes(request)
            transfer.decision_date = timezone.now()
            transfer.save()
        return Response(CampusTransferSerializer(transfer).data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._decide(request, CampusTransfer.STATUS_APPROVED, self._OPEN)

    @action(detail=True, methods=['post'])
    def complete(self, request, pk=None):
        """Finalize the transfer: moves the primary membership to the destination campus."""
        return self._decide(
            request, CampusTransfer.STATUS_COMPLETED, self._OPEN + (CampusTransfer.STATUS_APPROVED,))

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._decide(
            request, CampusTransfer.STATUS_REJECTED, self._OPEN + (CampusTransfer.STATUS_APPROVED,))


# ------------------------------------------------------------------------------
# Institutional roles and grants
# ------------------------------------------------------------------------------

def _clean_codenames(raw):
    """A de-duplicated list of known permission codenames, or a 400."""
    if not isinstance(raw, (list, tuple)):
        raise ValidationError({'permissions': _("Send a list of permission codes.")})
    codes = []
    for code in raw:
        if not isinstance(code, str) or code not in ia.KNOWN_PERMISSION_CODENAMES:
            raise ValidationError({'permissions': _("Unknown permission: %(code)s") % {'code': str(code)[:60]}})
        if code not in codes:
            codes.append(code)
    return codes


def _role_usable_by(user, role):
    """A role someone may hold or hand out: a global template, or their own institution's."""
    if role is None or ia.is_platform_staff(user):
        return True
    return role.is_system_template or (
        role.organization_id is not None
        and role.organization_id == getattr(user, 'organization_id', None))


class InstitutionalRoleViewSet(viewsets.ModelViewSet):
    """Institutional custom role definitions and permission matrices."""
    serializer_class = InstitutionalRoleSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = InstitutionalRole.objects.prefetch_related('permissions')
        if ia.is_superadmin(user):
            return qs
        org_id = getattr(user, 'organization_id', None)
        return qs.filter(Q(is_system_template=True) | Q(organization_id=org_id)).distinct()

    def _check_can_edit(self, role):
        user = self.request.user
        ia.require_manage(user, message=_("Only administrators can modify roles."))
        if role.is_system_template or role.organization_id is None:
            if not ia.is_superadmin(user):
                raise PermissionDenied(
                    _("Global system role templates cannot be modified directly. Duplicate to customize."))
        else:
            ia.require_scope(user, role.organization_id)

    def perform_create(self, serializer):
        user = self.request.user
        ia.require_manage(user, message=_("Only institution administrators can create custom roles."))
        role = serializer.save(organization=user.organization, is_system_template=False)
        _audit(self.request, 'INSTITUTIONAL_ROLE_CREATE', 'institutional_role', role.pk,
               after=_role_snapshot(role))

    def perform_update(self, serializer):
        self._check_can_edit(serializer.instance)
        before = _role_snapshot(serializer.instance)
        role = serializer.save()
        _audit(self.request, 'INSTITUTIONAL_ROLE_UPDATE', 'institutional_role', role.pk,
               before=before, after=_role_snapshot(role))

    def perform_destroy(self, instance):
        self._check_can_edit(instance)
        before, pk = _role_snapshot(instance), instance.pk
        instance.delete()
        _audit(self.request, 'INSTITUTIONAL_ROLE_DELETE', 'institutional_role', pk, before=before)

    @action(detail=False, methods=['get'])
    def permission_catalog(self, request):
        """The permission codes a role or a temporary grant can carry, grouped."""
        return Response([
            {'code': code, 'name': group['name'],
             'permissions': [{'code': c, 'label': label} for c, label in group['permissions']]}
            for code, group in ia.STANDARD_PERMISSION_GROUPS.items()
        ])

    @action(detail=True, methods=['post'])
    def assign_permissions(self, request, pk=None):
        role = self.get_object()
        self._check_can_edit(role)
        perms = _clean_codenames(request.data.get('permissions', []))
        before = _role_snapshot(role)
        with transaction.atomic():
            RolePermission.objects.filter(role=role).delete()
            RolePermission.objects.bulk_create(
                [RolePermission(role=role, permission_codename=p) for p in perms])
            _audit(request, 'INSTITUTIONAL_ROLE_PERMISSIONS', 'institutional_role', role.pk,
                   before=before, after=_role_snapshot(role))
        return Response(InstitutionalRoleSerializer(self.get_queryset().get(pk=role.pk)).data)

    @action(detail=True, methods=['post'])
    def duplicate(self, request, pk=None):
        template_role = self.get_object()
        user = request.user
        ia.require_manage(user, message=_("Only institution administrators can create custom roles."))
        org = user.organization
        if not org:
            return Response({'error': _("User has no institution.")}, status=status.HTTP_400_BAD_REQUEST)
        new_name = str(request.data.get('name') or f"{template_role.name} (Custom)")[:100]
        base_code = slugify(str(request.data.get('code') or f"{template_role.code}_custom"))
        base_code = base_code.replace('-', '_')[:40] or 'custom'
        new_code, n = base_code, 1
        while InstitutionalRole.objects.filter(organization=org, code=new_code).exists():
            n += 1
            new_code = f"{base_code}_{n}"
        with transaction.atomic():
            new_role = InstitutionalRole.objects.create(
                organization=org,
                name=new_name,
                code=new_code,
                description=template_role.description,
                is_system_template=False,
                is_active=True,
            )
            RolePermission.objects.bulk_create([
                RolePermission(role=new_role, permission_codename=rp.permission_codename,
                               permission_group=rp.permission_group)
                for rp in template_role.permissions.all()
            ])
            _audit(request, 'INSTITUTIONAL_ROLE_CREATE', 'institutional_role', new_role.pk,
                   after=_role_snapshot(new_role), extra={'duplicated_from': str(template_role.pk)})
        return Response(InstitutionalRoleSerializer(new_role).data)


class _GrantViewSetBase(ia.ManagedWriteMixin, viewsets.ModelViewSet):
    """Shared rules for role assignments and temporary permissions: only an
    admin grants, only to people of their own institution, and people who are
    not admins see only what was granted to themselves."""
    permission_classes = [IsAuthenticated]

    def row_org_ids(self, instance):
        return [instance.user.organization_id]

    def scoped(self, qs):
        user = self.request.user
        if ia.is_superadmin(user):
            return qs
        if ia.can_manage(user):
            return qs.filter(user__organization_id=getattr(user, 'organization_id', None))
        return qs.filter(user=user)

    def _check_grant(self, serializer):
        actor = self.request.user
        data = serializer.validated_data
        inst = serializer.instance
        target = data.get('user') or getattr(inst, 'user', None)
        ia.require_scope(actor, target.organization_id,
                         message=_("You can only grant access to people in your own institution."))
        role = data.get('role')
        if role is not None and not _role_usable_by(actor, role):
            raise ValidationError({'role': _("That role belongs to another institution.")})
        code = data.get('permission_codename')
        if code is not None and code not in ia.KNOWN_PERMISSION_CODENAMES:
            raise ValidationError({'permission_codename': _("Unknown permission.")})
        if inst is None or {'scope_type', 'scope_id', 'user'} & set(data):
            data['scope_id'] = _clean_scope(
                data.get('scope_type', getattr(inst, 'scope_type', None)),
                data.get('scope_id', getattr(inst, 'scope_id', None)),
                target.organization_id)
        ends = data.get('expires_at')
        if ends is not None:
            begin = data.get('starts_at') or getattr(inst, 'starts_at', None) or timezone.now()
            if ends <= begin:
                raise ValidationError({'expires_at': _("The end must be after the start.")})
            if ends - begin > timedelta(hours=ia.MAX_GRANT_HOURS):
                raise ValidationError({'expires_at': _("A temporary permission can last 30 days at most.")})

    def perform_update(self, serializer):
        self.check_manage(serializer.instance)
        self._check_grant(serializer)
        before = _grant_snapshot(serializer.instance)
        row = serializer.save()
        _audit(self.request, f'{self.audit_prefix}_UPDATE', self.audit_resource, row.pk,
               before=before, after=_grant_snapshot(row))

    def perform_destroy(self, instance):
        self.check_manage(instance)
        before, pk = _grant_snapshot(instance), instance.pk
        instance.delete()
        _audit(self.request, f'{self.audit_prefix}_DELETE', self.audit_resource, pk, before=before)

    def _save_new(self, serializer, **extra):
        row = serializer.save(**extra)
        _audit(self.request, f'{self.audit_prefix}_CREATE', self.audit_resource, row.pk,
               after=_grant_snapshot(row))

    @action(detail=False, methods=['get'], url_path='scope-options')
    def scope_options(self, request):
        from .models import Campus, Group
        from .serializers import UserRefField
        actor = request.user
        if not ia.can_manage(actor):
            raise PermissionDenied(_("Only administrators can grant access."))
        org_id = getattr(actor, 'organization_id', None)
        ident = (request.query_params.get('user') or '').strip()
        if ident:
            field = UserRefField()
            field.bind('user', self.get_serializer())
            target = field.to_internal_value(ident)
            org_id = target.organization_id
        if not org_id:
            return Response({'organization': None, 'campuses': [], 'class_arms': []})
        campuses = Campus.objects.filter(organization_id=org_id, is_active=True).order_by('-is_main', 'name')
        groups = Group.objects.filter(organization_id=org_id, is_active=True).order_by('name')
        return Response({
            'organization': str(org_id),
            'campuses': [{'id': str(c.pk), 'name': c.name} for c in campuses],
            'class_arms': [{'id': str(g.pk), 'name': g.name, 'year': '', 'campus': None} for g in groups],
        })


class UserRoleAssignmentViewSet(_GrantViewSetBase):
    """Scoped assignment of institutional roles to users."""
    serializer_class = UserRoleAssignmentSerializer
    audit_prefix, audit_resource = 'ROLE_ASSIGNMENT', 'user_role_assignment'

    def get_queryset(self):
        return self.scoped(UserRoleAssignment.objects.select_related('user', 'role'))

    def perform_create(self, serializer):
        ia.require_manage(self.request.user, message=_("Only administrators can assign institutional roles."))
        self._check_grant(serializer)
        self._save_new(serializer, assigned_by=self.request.user)


class TemporaryPermissionViewSet(_GrantViewSetBase):
    """Direct time-bounded permission assignment."""
    serializer_class = TemporaryPermissionSerializer
    audit_prefix, audit_resource = 'TEMP_PERMISSION', 'temporary_permission'

    def get_queryset(self):
        return self.scoped(TemporaryPermission.objects.select_related('user', 'granted_by'))

    def perform_create(self, serializer):
        ia.require_manage(self.request.user, message=_("Only administrators can grant temporary permissions."))
        self._check_grant(serializer)
        self._save_new(serializer, granted_by=self.request.user)

    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        tp = self.get_object()
        self.check_manage(tp)
        if not tp.is_revoked:
            tp.is_revoked = True
            tp.revoked_at = timezone.now()
            tp.save(update_fields=['is_revoked', 'revoked_at'])
            _audit(request, 'TEMP_PERMISSION_REVOKE', 'temporary_permission', tp.pk,
                   after=_grant_snapshot(tp))
        return Response(TemporaryPermissionSerializer(tp).data)


# ------------------------------------------------------------------------------
# Requests someone files and staff decide
# ------------------------------------------------------------------------------

class _RequestViewSetBase(viewsets.ModelViewSet):
    """The person who filed a request may edit or withdraw it only while it is
    still open. Decisions change only through the decision actions."""
    permission_classes = [IsAuthenticated]
    owner_field = 'guardian'
    open_statuses = ('pending',)

    def _check_owner_open(self, instance):
        if getattr(instance, f'{self.owner_field}_id') != self.request.user.pk:
            raise PermissionDenied(_("Only the person who made this request can change it."))
        if instance.status not in self.open_statuses:
            raise PermissionDenied(_("This request has already been decided."))

    def perform_update(self, serializer):
        self._check_owner_open(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._check_owner_open(instance)
        instance.delete()

    def _require_linked_child(self, student, message):
        user = self.request.user
        if ia.is_superadmin(user):
            return
        if not GuardianLink.objects.filter(guardian=user, student=student, status='approved').exists():
            raise PermissionDenied(message)


class PermissionEscalationViewSet(_RequestViewSetBase):
    """Permission escalation requests with separation of duties."""
    serializer_class = PermissionEscalationRequestSerializer
    owner_field = 'user'

    def get_queryset(self):
        user = self.request.user
        qs = PermissionEscalationRequest.objects.select_related('user', 'requested_role').all()
        if ia.is_superadmin(user):
            return qs
        org_id = getattr(user, 'organization_id', None)
        if user.has_role_or_above('admin'):
            return qs.filter(Q(user__organization_id=org_id) | Q(user=user))
        return qs.filter(user=user)

    def _check_request(self, serializer):
        data = serializer.validated_data
        role = data.get('requested_role')
        if role is not None and not _role_usable_by(self.request.user, role):
            raise ValidationError({'requested_role': _("That role belongs to another institution.")})
        code = data.get('requested_permission')
        if code and code not in ia.KNOWN_PERMISSION_CODENAMES:
            raise ValidationError({'requested_permission': _("Unknown permission.")})
        hours = data.get('duration_hours')
        if hours is not None and not (1 <= hours <= ia.MAX_GRANT_HOURS):
            raise ValidationError({'duration_hours': _("Choose between 1 hour and 30 days.")})
        inst = serializer.instance
        data['scope_id'] = _clean_scope(
            data.get('scope_type', getattr(inst, 'scope_type', None)),
            data.get('scope_id', getattr(inst, 'scope_id', None)),
            getattr(self.request.user, 'organization_id', None))

    def perform_create(self, serializer):
        self._check_request(serializer)
        serializer.save(user=self.request.user, status=PermissionEscalationRequest.STATUS_PENDING)

    def perform_update(self, serializer):
        self._check_owner_open(serializer.instance)
        self._check_request(serializer)
        serializer.save()

    def _decide(self, request, new_status):
        esc = self.get_object()
        user = request.user
        if esc.user_id == user.id and not ia.is_superadmin(user):
            raise PermissionDenied(_("Users cannot approve their own permission escalation requests."))
        ia.require_manage(user, message=_("Only administrators can decide escalation requests."))
        ia.require_scope(user, esc.user.organization_id)
        with transaction.atomic():
            esc = PermissionEscalationRequest.objects.select_for_update().get(pk=esc.pk)
            if esc.status != PermissionEscalationRequest.STATUS_PENDING:
                return _already_decided()
            now = timezone.now()
            esc.status = new_status
            esc.reviewed_by = user
            esc.review_notes = _notes(request)
            esc.decision_at = now
            esc.save()
            if new_status == PermissionEscalationRequest.STATUS_APPROVED:
                self._grant(esc, user, now)
            approved = new_status == PermissionEscalationRequest.STATUS_APPROVED
            _audit(request, 'PERMISSION_ESCALATION_' + ('APPROVE' if approved else 'REJECT'),
                   'permission_escalation', esc.pk,
                   after={'user': str(esc.user_id), 'status': esc.status,
                          'permission': esc.requested_permission or None,
                          'role': str(esc.requested_role_id) if esc.requested_role_id else None,
                          'scope_type': esc.scope_type,
                          'scope_id': str(esc.scope_id) if esc.scope_id else None,
                          'duration_hours': esc.duration_hours})
        return Response(PermissionEscalationRequestSerializer(esc).data)

    @staticmethod
    def _grant(esc, reviewer, now):
        until = now + timedelta(hours=min(max(esc.duration_hours or 1, 1), ia.MAX_GRANT_HOURS))
        # The scope may have been valid when filed; re-check it at grant time.
        esc.scope_id = _clean_scope(esc.scope_type, esc.scope_id, esc.user.organization_id)
        if esc.requested_permission:
            if esc.requested_permission not in ia.KNOWN_PERMISSION_CODENAMES:
                raise ValidationError({'requested_permission': _("Unknown permission.")})
            TemporaryPermission.objects.create(
                user=esc.user,
                permission_codename=esc.requested_permission,
                scope_type=esc.scope_type,
                scope_id=esc.scope_id,
                justification=f"Approved Escalation #{esc.id}: {esc.justification}",
                granted_by=reviewer,
                starts_at=now,
                expires_at=until,
            )
        elif esc.requested_role:
            if not _role_usable_by(esc.user, esc.requested_role):
                raise ValidationError({'requested_role': _("That role belongs to another institution.")})
            UserRoleAssignment.objects.create(
                user=esc.user,
                role=esc.requested_role,
                scope_type=esc.scope_type,
                scope_id=esc.scope_id,
                effective_start=now,
                effective_end=until,
                assigned_by=reviewer,
            )

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._decide(request, PermissionEscalationRequest.STATUS_APPROVED)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._decide(request, PermissionEscalationRequest.STATUS_REJECTED)


class ParentAbsenceExplanationViewSet(_RequestViewSetBase):
    """Parent-submitted absence explanations and evidence."""
    serializer_class = ParentAbsenceExplanationSerializer
    open_statuses = (ParentAbsenceExplanation.STATUS_SUBMITTED,)

    def _can_review(self):
        user = self.request.user
        return (ia.is_superadmin(user) or user.has_role_or_above('teacher')
                or user.has_institutional_permission('parent.review_absence'))

    def get_queryset(self):
        user = self.request.user
        qs = ParentAbsenceExplanation.objects.select_related('guardian', 'student').all()
        if ia.is_superadmin(user):
            return qs
        org_id = getattr(user, 'organization_id', None)
        if org_id and self._can_review():
            return qs.filter(Q(student__organization_id=org_id) | Q(guardian=user))
        return qs.filter(guardian=user)

    def perform_create(self, serializer):
        self._require_linked_child(
            serializer.validated_data.get('student'),
            _("You can only submit absence explanations for your linked students."))
        serializer.save(guardian=self.request.user, status=ParentAbsenceExplanation.STATUS_SUBMITTED)

    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        absence = self.get_object()
        user = request.user
        if not self._can_review() or absence.guardian_id == user.pk:
            raise PermissionDenied(_("You do not have permission to review absence explanations."))
        ia.require_scope(user, absence.student.organization_id)
        action_type = request.data.get('action')
        if action_type not in ('approve', 'reject'):
            raise ValidationError({'action': _("Choose approve or reject.")})
        absence.status = (ParentAbsenceExplanation.STATUS_APPROVED if action_type == 'approve'
                          else ParentAbsenceExplanation.STATUS_REJECTED)
        absence.reviewed_by = user
        absence.review_notes = _notes(request)
        absence.save()
        return Response(ParentAbsenceExplanationSerializer(absence).data)


class ParentTransferRequestViewSet(_RequestViewSetBase):
    """Parent-initiated campus/school transfer requests."""
    serializer_class = ParentTransferRequestSerializer
    open_statuses = (ParentTransferRequest.STATUS_PENDING,)

    def _can_review(self):
        return ia.can_manage(self.request.user, 'parent.review_transfers')

    def get_queryset(self):
        user = self.request.user
        qs = ParentTransferRequest.objects.select_related(
            'guardian', 'student', 'source_campus', 'target_campus').all()
        if ia.is_superadmin(user):
            return qs
        org_id = getattr(user, 'organization_id', None)
        if org_id and self._can_review():
            return qs.filter(
                Q(student__organization_id=org_id) | Q(target_institution_id=org_id) | Q(guardian=user))
        return qs.filter(guardian=user)

    def perform_create(self, serializer):
        self._require_linked_child(
            serializer.validated_data.get('student'),
            _("You can only initiate transfers for your linked students."))
        serializer.save(guardian=self.request.user, status=ParentTransferRequest.STATUS_PENDING)

    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        ptr = self.get_object()
        user = request.user
        if not self._can_review() or ptr.guardian_id == user.pk:
            raise PermissionDenied(_("You do not have permission to review transfer requests."))
        decision = request.data.get('decision')
        if decision not in (ParentTransferRequest.STATUS_APPROVED, ParentTransferRequest.STATUS_REJECTED,
                            ParentTransferRequest.STATUS_UNDER_REVIEW):
            raise ValidationError({'decision': _("Choose approved, rejected or under_review.")})
        ptr.status = decision
        ptr.reviewed_by = user
        ptr.review_notes = _notes(request)
        ptr.save()
        return Response(ParentTransferRequestSerializer(ptr).data)


class AcademicConsultationViewSet(_RequestViewSetBase):
    """Parent/Guardian academic consultation bookings and scheduling."""
    serializer_class = AcademicConsultationSerializer
    open_statuses = (AcademicConsultation.STATUS_PENDING,)

    def get_queryset(self):
        user = self.request.user
        qs = AcademicConsultation.objects.select_related('guardian', 'student', 'teacher').all()
        if ia.is_superadmin(user):
            return qs
        mine = Q(teacher=user) | Q(guardian=user)
        org_id = getattr(user, 'organization_id', None)
        if org_id and user.has_role_or_above('admin'):
            return qs.filter(mine | Q(student__organization_id=org_id))
        return qs.filter(mine)

    def perform_create(self, serializer):
        student = serializer.validated_data.get('student')
        self._require_linked_child(
            student, _("You can only book academic consultations for your linked students."))
        teacher = serializer.validated_data.get('teacher')
        if teacher is not None and not (
                teacher.has_role_or_above('teacher')
                and teacher.organization_id == student.organization_id):
            raise ValidationError({'teacher': _("Choose a teacher from your child's school.")})
        consultation = serializer.save(guardian=self.request.user, status=AcademicConsultation.STATUS_PENDING)
        return consultation

    @action(detail=True, methods=['post'])
    def respond(self, request, pk=None):
        consultation = self.get_object()
        user = request.user
        is_admin = (user.has_role_or_above('admin')
                    and ia.in_scope(user, consultation.student.organization_id))
        if not (ia.is_superadmin(user) or consultation.teacher_id == user.pk or is_admin):
            raise PermissionDenied(_("Only the requested instructor or administrator can respond."))
        status_choice = request.data.get('status')
        if status_choice not in (AcademicConsultation.STATUS_CONFIRMED, AcademicConsultation.STATUS_COMPLETED,
                                 AcademicConsultation.STATUS_DECLINED):
            raise ValidationError({'status': _("Choose confirmed, completed or declined.")})
        consultation.status = status_choice
        consultation.teacher_notes = _notes(request)
        consultation.save()
        return Response(AcademicConsultationSerializer(consultation).data)
