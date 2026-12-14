"""Who may manage the exam bank, and which rows they see.

* superadmin / platform admin (admin with no organisation): everything,
  including national (organization NULL) content.
* institution admin: their own organisation's papers and questions; may
  publish. Reads national content.
* teacher: only with the `exambank.manage_exambank` grant (upload / edit /
  generate) and `exambank.publish_exambank` to publish; own organisation.
* everyone else: no management access. Students only ever see published
  questions, through apps/exambank/services/practice.py.
"""
from django.db.models import Q
from rest_framework import permissions

from apps.accounts.permissions import is_platform_staff, organization_suspended

MANAGE_PERM = 'exambank.manage_exambank'
PUBLISH_PERM = 'exambank.publish_exambank'


def _active(user):
    return bool(user and getattr(user, 'is_authenticated', False) and user.is_active
                and not organization_suspended(user))


def can_manage(user) -> bool:
    if not _active(user):
        return False
    if is_platform_staff(user) or getattr(user, 'role', '') in ('admin', 'exam_reviewer'):
        return True
    return getattr(user, 'role', '') == 'teacher' and user.has_perm(MANAGE_PERM)


def can_publish(user) -> bool:
    if not can_manage(user):
        return False
    if is_platform_staff(user) or getattr(user, 'role', '') in ('admin', 'exam_reviewer'):
        return True
    return user.has_perm(PUBLISH_PERM)


def can_manage_national(user) -> bool:
    return _active(user) and (is_platform_staff(user) or getattr(user, 'role', '') == 'exam_reviewer')


def visible_q(user) -> Q:
    """Rows a manager may list: national + own organisation (platform staff and exam reviewers: all)."""
    if is_platform_staff(user) or getattr(user, 'role', '') == 'exam_reviewer':
        return Q()
    q = Q(organization__isnull=True)
    if getattr(user, 'organization_id', None):
        q |= Q(organization_id=user.organization_id)
    return q


def can_edit_row(user, row) -> bool:
    """National rows by platform staff or exam reviewers; org rows by that org, platform staff, or exam reviewers."""
    if not can_manage(user):
        return False
    if getattr(user, 'role', '') == 'exam_reviewer':
        return True
    if row.organization_id is None:
        return can_manage_national(user)
    return is_platform_staff(user) or row.organization_id == getattr(user, 'organization_id', None)


def target_organization(user, national: bool):
    """Organisation new content is filed under, or raises PermissionError."""
    if national:
        if not can_manage_national(user):
            raise PermissionError('national_forbidden')
        return None
    org = getattr(user, 'organization', None)
    if org is None and not can_manage_national(user):
        raise PermissionError('no_organization')
    return org


class CanManageExamBank(permissions.BasePermission):
    def has_permission(self, request, view):
        return can_manage(request.user)
