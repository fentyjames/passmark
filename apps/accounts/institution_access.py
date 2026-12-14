"""Shared write/visibility guards for the institutional-administration API.

The campus, role, timetable, staff-attendance and pastoral viewsets all follow
the same rules, so they live here once instead of being re-derived per view:

* Platform staff = superadmin (role or ``is_superuser``) or an admin with no
  organisation. They may act in any institution.
* Everyone else acts only inside their own organisation, and only when they
  are an institution admin or hold the named institutional permission.
* A row that only its *create* path guarded is not guarded: ``ManagedWriteMixin``
  applies the same rule to update and destroy.
"""
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import PermissionDenied

from .institutional_permissions import STANDARD_PERMISSION_GROUPS

KNOWN_PERMISSION_CODENAMES = frozenset(
    code
    for group in STANDARD_PERMISSION_GROUPS.values()
    for code, _label in group['permissions']
)

# Longest window a temporary grant or an approved escalation may cover.
MAX_GRANT_HOURS = 24 * 30


def is_superadmin(user):
    return bool(
        getattr(user, 'is_authenticated', False)
        and (user.is_superuser or getattr(user, 'role', '') == 'superadmin')
    )


def is_platform_staff(user):
    """Superadmin, or an admin that belongs to no institution."""
    if is_superadmin(user):
        return True
    return bool(
        getattr(user, 'is_authenticated', False)
        and user.has_role_or_above('admin')
        and not getattr(user, 'organization_id', None)
    )


def can_manage(user, permission=None, *, campus=None, class_arm=None):
    """Institution admin (or above), or holder of ``permission``.

    Name the ``campus`` / ``class_arm`` the action is about so that a grant
    scoped to that campus or class counts. Without them the question is
    institution-wide and only an institution-level grant answers it.
    """
    if not getattr(user, 'is_authenticated', False):
        return False
    if is_superadmin(user) or user.has_role_or_above('admin'):
        return True
    return bool(permission and user.has_institutional_permission(
        permission, campus=campus, class_arm=class_arm))


def require_manage(user, permission=None, message=None, *, campus=None, class_arm=None):
    if not can_manage(user, permission, campus=campus, class_arm=class_arm):
        raise PermissionDenied(message or _("You do not have permission to change this."))


def scoped_places(user, permission):
    """-> (campus_ids, class_arm_ids) inside the user's own institution where
    ``user`` holds ``permission`` through a campus- or class-scoped grant.

    For list views: someone without the institution-wide right still sees the
    rows of the campuses and classes they were granted. Every candidate is
    re-checked through ``has_institutional_permission`` so denials still win.
    """
    from django.utils import timezone
    from apps.accounts.models import Campus, Group, TemporaryPermission, UserRoleAssignment

    org_id = getattr(user, 'organization_id', None)
    if not getattr(user, 'is_authenticated', False) or not org_id or not permission:
        return set(), set()
    now = timezone.now()
    rows = list(TemporaryPermission.objects.filter(
        user=user, permission_codename=permission, is_revoked=False,
        starts_at__lte=now, expires_at__gte=now,
        scope_type__in=('campus', 'class_arm')).values_list('scope_type', 'scope_id'))
    for a in UserRoleAssignment.objects.filter(
            user=user, is_active=True, role__is_active=True,
            role__permissions__permission_codename=permission,
            scope_type__in=('campus', 'class_arm')).select_related('role'):
        if a.is_valid_now():
            rows.append((a.scope_type, a.scope_id))
    campus_ids = {sid for kind, sid in rows if kind == 'campus' and sid}
    arm_ids = {sid for kind, sid in rows if kind == 'class_arm' and sid}
    campus_ids = set(Campus.objects.filter(pk__in=campus_ids, organization_id=org_id)
                     .values_list('pk', flat=True))
    arm_ids = set(Group.objects.filter(pk__in=arm_ids, organization_id=org_id)
                  .values_list('pk', flat=True))
    return ({c for c in campus_ids if user.has_institutional_permission(permission, campus=c)},
            {a for a in arm_ids if user.has_institutional_permission(permission, class_arm=a)})


def in_scope(user, *org_ids):
    """True when every given organisation id is one ``user`` may act in.

    ``None`` ids are refused for institution users: a row without an
    organisation is platform-level."""
    if is_platform_staff(user):
        return True
    own = getattr(user, 'organization_id', None)
    if not own:
        return False
    return all(org_id is not None and str(org_id) == str(own) for org_id in org_ids)


def require_scope(user, *org_ids, message=None):
    if not in_scope(user, *org_ids):
        raise PermissionDenied(message or _("That belongs to another institution."))


def org_for_write(user, requested=None):
    """The organisation a new row is saved under: platform staff may name one,
    everyone else always gets their own (a different one in the body is refused)."""
    if is_platform_staff(user):
        return requested or getattr(user, 'organization', None)
    own = getattr(user, 'organization', None)
    if requested is not None and (own is None or requested.pk != own.pk):
        raise PermissionDenied(_("That belongs to another institution."))
    return own


def can_view_student_record(viewer, student):
    if not getattr(viewer, 'is_authenticated', False):
        return False
    if is_platform_staff(viewer):
        return True
    from apps.accounts.models import GroupMember
    if GroupMember.objects.filter(user=student, group__teacher=viewer, is_active=True).exists():
        return True
    own = getattr(viewer, 'organization_id', None)
    if not own or str(getattr(student, 'organization_id', None)) != str(own):
        return False
    return viewer.has_role_or_above('teacher') or viewer.has_institutional_permission('student.view')


class ManagedWriteMixin:
    """Update and destroy need the same right as create.

    Set ``manage_permission`` to the institutional codename that also grants
    the right (admins and superadmins always have it). ``row_org_ids(instance)``
    returns the organisation ids the row belongs to, so a manager of one
    school cannot touch another's rows even if a queryset ever widens."""
    manage_permission = None

    def row_org_ids(self, instance):
        return [getattr(instance, 'organization_id', None)]

    def row_places(self, instance):
        """``{'campus': …, 'class_arm': …}`` the row belongs to, so a campus- or
        class-scoped grant of ``manage_permission`` counts for it."""
        return {}

    def check_manage(self, instance=None):
        user = self.request.user
        places = self.row_places(instance) if instance is not None else {}
        require_manage(user, self.manage_permission, **places)
        if instance is not None:
            require_scope(user, *self.row_org_ids(instance))

    def perform_update(self, serializer):
        self.check_manage(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self.check_manage(instance)
        instance.delete()
