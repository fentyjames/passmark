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
from django.http import Http404
from rest_framework.exceptions import PermissionDenied

from apps.accounts.permissions import is_platform_staff


def is_platform(user) -> bool:
    return is_platform_staff(user)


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
