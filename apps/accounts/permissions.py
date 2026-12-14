"""
Custom Permission Classes for PassMark Online
10+ permission classes for role-based access control
"""
from rest_framework import permissions
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.fields import DateTimeField


def check_row_manager(user, row):
    """Raise 403 unless user created `row` or is authorized admin+."""
    if user.is_superuser or getattr(user, 'role', '') == 'superadmin':
        return
    if user.has_role_or_above('admin'):
        user_org = getattr(user, 'organization_id', None)
        if not user_org:
            return
        row_org = getattr(row, 'organization_id', None)
        if row_org is None or row_org == user_org:
            return
        raise PermissionDenied('You do not manage rows for other institutions.')
    if getattr(row, 'created_by_id', None) and row.created_by_id == user.id:
        return
    if getattr(row, 'host_id', None) and row.host_id == user.id:
        return
    if getattr(row, 'instructor_id', None) and row.instructor_id == user.id:
        return
    raise PermissionDenied('You do not manage this row.')


class EditConflict(APIException):
    """Someone else saved this row since the caller last loaded it."""
    status_code = 409
    default_detail = (
        'This was changed by someone else since you loaded it. '
        'Reload to see their changes before saving.'
    )
    default_code = 'edit_conflict'


def check_not_modified_since(request, instance):
    """Optimistic-concurrency guard for a PATCH/PUT `perform_update`.

    The client echoes back `_expected_updated_at` — the `updated_at` it read
    on its last GET/save of this row — with every write. Comparing against
    the *rendered* representation (not parsed datetimes) avoids any
    precision/format round-trip mismatch: it's the exact string the client
    received, so it either matches byte-for-byte or the row changed.

    Advisory, not a hard invariant: a caller that omits the field (an older
    cached client, a script, a test) is let through unchanged — this exists
    to warn a teacher in the course builder about a concurrent edit, not to
    lock writes out entirely. Call with `instance` still holding the
    pre-update DB values, i.e. before `serializer.save()`.
    """
    expected = request.data.get('_expected_updated_at')
    if not expected:
        return
    current = DateTimeField().to_representation(instance.updated_at)
    if str(expected) != current:
        raise EditConflict()


class IsSuperAdmin(permissions.BasePermission):
    """Only superadmins can access."""
    def has_permission(self, request, view):
        return bool(
            request.user and 
            request.user.is_authenticated and 
            (request.user.role == 'superadmin' or getattr(request.user, 'is_superuser', False))
        )


def organization_suspended(user):
    """True when `user` belongs to an organisation that is not active (an
    institution suspended through apps/registrations). Its admins keep their
    account but lose admin-level API access until it is reinstated."""
    org_id = getattr(user, 'organization_id', None)
    if not org_id or getattr(user, 'role', '') == 'superadmin' or getattr(user, 'is_superuser', False):
        return False
    org = getattr(user, 'organization', None)
    return org is not None and not org.is_active


def is_platform_staff(user):
    """Superadmins and platform-level admins (an admin with no organisation),
    i.e. the people who review institutions and independent teachers."""
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_active:
        return False
    if user.is_superuser or getattr(user, 'role', '') == 'superadmin':
        return True
    return getattr(user, 'role', '') == 'admin' and not getattr(user, 'organization_id', None)


class IsPlatformStaff(permissions.BasePermission):
    """Superadmin, or an admin not tied to one organisation."""
    def has_permission(self, request, view):
        return is_platform_staff(request.user)


PLATFORM_CONFIG_PERM = 'analytics.systemconfig_manage'


def can_manage_platform_config(user):
    """System configuration (/admin-tools/system-config/) is platform-wide,
    so an institution's admin never gets it: superadmins by role, and
    platform-level admins only when granted `analytics.systemconfig_manage`."""
    if not is_platform_staff(user):
        return False
    if user.is_superuser or getattr(user, 'role', '') == 'superadmin':
        return True
    return user.has_perm(PLATFORM_CONFIG_PERM)


class CanManagePlatformConfig(permissions.BasePermission):
    def has_permission(self, request, view):
        return can_manage_platform_config(request.user)


class IsAdminOrAbove(permissions.BasePermission):
    """Admins and superadmins can access (not admins of a suspended organisation)."""
    def has_permission(self, request, view):
        return bool(
            request.user and 
            request.user.is_authenticated and 
            request.user.has_role_or_above('admin') and
            not organization_suspended(request.user)
        )


class IsTeacherOrAbove(permissions.BasePermission):
    """Teachers, admins, and superadmins can access."""
    def has_permission(self, request, view):
        return bool(
            request.user and 
            request.user.is_authenticated and 
            (getattr(request.user, 'is_superuser', False) or request.user.has_role_or_above('teacher'))
        )


class IsAuditorOrAdmin(permissions.BasePermission):
    """Read-only oversight: auditors plus admins/superadmins.

    Auditor sits below teacher in the role hierarchy (so it never clears
    teacher/admin write-gates), which is why it needs its own permission for
    the audit/oversight endpoints rather than `has_role_or_above`.
    """
    def has_permission(self, request, view):
        return bool(
            request.user and
            request.user.is_authenticated and
            (request.user.role == 'auditor' or request.user.has_role_or_above('admin'))
        )


class IsOwnerOrAdmin(permissions.BasePermission):
    """Object owner or admin can access."""
    def has_object_permission(self, request, view, obj):
        if request.user.has_role_or_above('admin'):
            return True
        return hasattr(obj, 'user') and obj.user == request.user


class IsSelfOrAdmin(permissions.BasePermission):
    """Self only or admin can access."""
    def has_object_permission(self, request, view, obj):
        if request.user.has_role_or_above('admin'):
            return True
        return obj == request.user


class IsActiveUser(permissions.BasePermission):
    """Account must be active."""
    def has_permission(self, request, view):
        return bool(
            request.user and 
            request.user.is_authenticated and 
            request.user.is_active and 
            request.user.status == 'active' and
            not request.user.is_locked
        )


class IsStudent(permissions.BasePermission):
    """Only students can access."""
    def has_permission(self, request, view):
        return bool(
            request.user and 
            request.user.is_authenticated and 
            request.user.role == 'student'
        )


class ReadOnly(permissions.BasePermission):
    """Allow only safe methods."""
    def has_permission(self, request, view):
        return request.method in permissions.SAFE_METHODS


class IsAdminOrReadOnly(permissions.BasePermission):
    """Admin can do anything, others can only read."""
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.has_role_or_above('admin')



from functools import wraps
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied as PageDenied
from django.shortcuts import render
from django.utils.translation import gettext as _gettext


def resolve_request_user(request):
    """The signed-in user from the Django session, else from a Bearer JWT.

    A user found through the token is also set on ``request.user`` so the
    page renders as signed in. An invalid or ended token means anonymous.
    """
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        return user
    from rest_framework.exceptions import APIException as _ApiError
    from apps.accounts.authentication import SessionJWTAuthentication
    try:
        auth = SessionJWTAuthentication().authenticate(request)
    except _ApiError:
        return None
    if auth is None:
        return None
    request.user = auth[0]
    return auth[0]


def _is_superadmin(user):
    return bool(getattr(user, 'is_superuser', False) or getattr(user, 'role', '') == 'superadmin')


def page_gate(check):
    """View decorator for server-rendered page shells.

    Anonymous -> login redirect (full path kept, URL-encoded). Superadmins
    always pass. Otherwise ``check(user)`` must be true, and an admin of a
    suspended institution is refused (as ``IsAdminOrAbove`` does for the API).
    Pages whose API decides access by capability pass that same capability
    function here, so the page and its API never disagree.
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            user = resolve_request_user(request)
            if user is None or not getattr(user, 'is_authenticated', False):
                return redirect_to_login(request.get_full_path())
            if _is_superadmin(user):
                return view_func(request, *args, **kwargs)
            if not check(user):
                raise PageDenied(_gettext("You do not have permission to access this page."))
            if getattr(user, 'role', '') == 'admin' and organization_suspended(user):
                raise PageDenied(_gettext("This institution is currently suspended. Please contact platform support."))
            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorator


def role_required(allowed_roles=None):
    """Page gate by exact role name (``user.role in allowed_roles``).

    Deliberately not ``has_role_or_above``: ``exam_reviewer`` shares the
    teacher's hierarchy level but must not reach teaching pages, and
    ``is_staff`` (Django admin access) is not an application role.
    """
    roles = frozenset(allowed_roles or ())
    return page_gate(lambda user: not roles or getattr(user, 'role', '') in roles)


def role_page(template_name, allowed_roles=None):
    """A view rendering `template_name`, guarded by ``role_required(allowed_roles)``."""
    @role_required(allowed_roles=allowed_roles)
    def _view(request, **kwargs):
        return render(request, template_name, kwargs or None)
    return _view


def capability_page(template_name, check):
    """A view rendering `template_name`, guarded by ``page_gate(check)``."""
    @page_gate(check)
    def _view(request, **kwargs):
        return render(request, template_name, kwargs or None)
    return _view


# ── capability checks shared by page shells and their APIs ──────────────────
def can_open_session_console(user):
    from apps.accounts import session_admin
    return bool(session_admin.capabilities(user))
