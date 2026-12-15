"""Who may manage exam access settings, and which rows they see -- the one
place the admin endpoints (access_views.py) take their tenant rules from.

* platform staff (superadmin, or an admin with no organisation): every row,
  every organisation, platform-level rows (organization NULL), durations,
  public mocks and visitor reports.
* institution admin (role admin with an organisation): only their own
  organisation's policy, codes, mocks and reports. On create/update the
  organisation is forced to theirs; another organisation's row is a 404.
* everyone else: nothing (IsAdminOrAbove refuses first).
"""
from django.db.models import Q
from django.http import Http404
from rest_framework.exceptions import PermissionDenied

from apps.accounts.permissions import is_platform_staff, organization_suspended


def is_platform(user) -> bool:
    return is_platform_staff(user)


def is_sales(user) -> bool:
    return bool(
        user
        and getattr(user, 'is_authenticated', False)
        and user.is_active
        and getattr(user, 'role', '') == 'sales'
        and not organization_suspended(user)
    )


def can_manage_access_codes(user) -> bool:
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_active:
        return False
    if getattr(user, 'is_locked', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'role', '') == 'superadmin':
        return True
    if organization_suspended(user):
        return False
    return getattr(user, 'role', '') in ('admin', 'sales')


def org_id_of(user):
    return getattr(user, 'organization_id', None)


def scope(qs, user, field='organization'):
    """Rows the admin may see."""
    if is_platform(user):
        return qs
    org_id = org_id_of(user)
    if not org_id:
        return qs.none()
    return qs.filter(**{f'{field}_id': org_id})


def code_scope(qs, user):
    """Access-code rows an operator (`superadmin`, `admin`, `sales`) may see."""
    if is_platform(user):
        return qs
    role = getattr(user, 'role', '')
    org_id = org_id_of(user)
    if role == 'admin':
        return qs.filter(organization_id=org_id) if org_id else qs
    if role == 'sales':
        vendor_ids = vendor_ids_of(user)
        if vendor_ids:
            # A vendor's sales account sees its vendor's cards and its own sales only.
            return qs.filter(Q(vendor_id__in=vendor_ids) | Q(created_by=user) | Q(sold_by=user))
        base = qs.filter(organization_id=org_id) if org_id else qs.filter(organization__isnull=True)
        return base.filter(Q(created_by=user) | Q(sold_by=user) | Q(sale_status='unsold'))
    return qs.none()


def vendor_ids_of(user):
    """Active vendors a sales account sells for (``CodeVendor.users``)."""
    if not user or not getattr(user, 'is_authenticated', False) or getattr(user, 'role', '') != 'sales':
        return []
    from apps.billing.models import CodeVendor
    return list(CodeVendor.objects.filter(users=user, is_active=True).values_list('pk', flat=True))


def code_organization_for_write(user, requested):
    """Organization assigned to a newly created code (`sales`, `admin`, `superadmin`)."""
    if is_platform(user):
        return requested
    org_id = org_id_of(user)
    if getattr(user, 'role', '') == 'sales':
        if requested is not None and requested.pk != org_id:
            raise PermissionDenied('You cannot generate codes for another institution.')
        return user.organization if org_id else None
    if not org_id:
        raise PermissionDenied('Your account is not linked to an institution.')
    return user.organization


def require_platform(user):
    if not is_platform(user):
        raise PermissionDenied('Only platform administrators can change this.')


def require_row(user, row, field='organization'):
    """404 for a row of another organisation (or a platform row)."""
    if is_platform(user):
        return row
    if getattr(row, f'{field}_id', None) is None or getattr(row, f'{field}_id') != org_id_of(user):
        raise Http404
    return row


def organization_for_write(user, requested):
    """The organisation a new/updated row belongs to: forced to the
    institution admin's own; platform staff choose (None = platform)."""
    if is_platform(user):
        return requested
    org_id = org_id_of(user)
    if not org_id:
        raise PermissionDenied('Your account is not linked to an institution.')
    return user.organization
