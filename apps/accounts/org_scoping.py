"""Institution-level data isolation.

See docs/superpowers/specs/2026-09-11-institution-data-isolation-design.md.
Callers decide WHEN to scope (role branching stays in each ViewSet's
get_queryset(), matching every other role check in this codebase) -- this
module only decides HOW to scope once a caller has already made that call.
"""
from django.db.models import Q


def scope_to_organization(queryset, user, org_field='organization'):
    """Restrict `queryset` to rows where `org_field` is NULL (globally visible)
    or equals `user`'s own organization.

    A user with no organization assigned -- including an anonymous request,
    since AnonymousUser has no `organization_id` attribute -- sees only
    globally-visible rows, never every organization's rows.

    `org_field` is a lookup path reachable from `queryset`'s model, e.g.
    'organization' for a model with its own FK, or 'course__organization'
    for a model that only reaches an organization through a related course.
    """
    isnull_lookup = f'{org_field}__isnull'
    organization_id = getattr(user, 'organization_id', None)
    if organization_id is None:
        return queryset.filter(**{isnull_lookup: True})
    id_lookup = f'{org_field}_id'
    return queryset.filter(Q(**{isnull_lookup: True}) | Q(**{id_lookup: organization_id}))


def scope_for_user(queryset, user, org_field='organization', instructor_field=None):
    """Admin/superadmin bypass + org-scope + optional instructor carve-out, in
    one call. SuperAdmin and global platform admins (admin with no organization
    assigned) retain platform-wide visibility. An institution admin (admin with
    an organization assigned) is scoped to their institution. `instructor_field`
    is a lookup path to the row's instructor -- pass it to guarantee a teacher
    never loses a row they teach."""
    if user.is_authenticated:
        if user.is_superuser or getattr(user, 'role', '') == 'superadmin':
            return queryset
        if user.has_role_or_above('admin') and not getattr(user, 'organization_id', None):
            return queryset
    scoped = scope_to_organization(queryset, user, org_field=org_field)
    if instructor_field and user.is_authenticated:
        scoped = (scoped | queryset.filter(**{f'{instructor_field}': user})).distinct()
    return scoped


def scope_admin_records(queryset, user, student_field='student', course_field='course'):
    """The admin branch of a per-student record list (enrollments, submissions,
    attempts). Superadmins and platform admins (no organisation) see all; an
    institution admin sees records of their organisation's students or of
    their organisation's courses -- never another institution's."""
    if user.is_superuser or getattr(user, 'role', '') == 'superadmin':
        return queryset
    org_id = getattr(user, 'organization_id', None)
    if not org_id:
        return queryset
    return queryset.filter(
        Q(**{f'{student_field}__organization_id': org_id})
        | Q(**{f'{course_field}__organization_id': org_id})
        | Q(**{student_field: user})
    ).distinct()


def scope_to_campus(queryset, user, campus_field='campus'):
    """Restrict `queryset` to rows where `campus_field` is NULL (institution-wide)
    or belongs to the user's active/primary campus.

    Superadmins and institution admins with no campus restriction see all rows for their org.
    If the user has campus memberships, they are restricted to those campuses (or campus=None).
    """
    if not getattr(user, 'is_authenticated', False):
        return queryset.none()
    if user.is_superuser or getattr(user, 'role', '') == 'superadmin':
        return queryset
    if not hasattr(user, 'campus_memberships'):
        return queryset

    campus_ids = list(user.campus_memberships.filter(is_active=True).values_list('campus_id', flat=True))
    if not campus_ids:
        if hasattr(user, 'has_role_or_above') and user.has_role_or_above('teacher'):
            return queryset
        return queryset.filter(**{f'{campus_field}__isnull': True})

    isnull_lookup = f'{campus_field}__isnull'
    id_in_lookup = f'{campus_field}_id__in'
    return queryset.filter(Q(**{isnull_lookup: True}) | Q(**{id_in_lookup: campus_ids})).distinct()

