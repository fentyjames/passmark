"""Centralized Institutional Role and Permission Management (RBAC & ABAC).

Evaluates granular institutional permissions across scopes:
  Platform -> Organization -> Campus -> Department -> Class Arm

Rules:
1. SuperAdmin bypasses all checks.
2. Explicit denials (RolePermissionDenial) take precedence over any inherited grant.
3. Temporary permissions (TemporaryPermission) expire automatically by timestamp.
4. UserRoleAssignments respect scope inheritance (institution > campus > class_arm).
5. Built-in fallback maintains backward compatibility with User.role.
"""
from django.utils import timezone
from django.db.models import Q


# Granular permission definitions grouped by functional area
STANDARD_PERMISSION_GROUPS = {
    'student_management': {
        'name': 'Student Management',
        'permissions': [
            ('student.view', 'View student directory and academic summaries'),
            ('student.create', 'Enroll and register new students'),
            ('student.edit', 'Modify student personal information and enrollment'),
            ('student.archive', 'Deactivate or archive student accounts'),
            ('student.export', 'Export student rosters and data spreadsheets'),
            ('student.view_sensitive', 'Access national ID, birth certificates, and private documents'),
            ('student.transfer', 'Request and approve student campus transfers'),
            ('student.manage_guardians', 'Link, verify, and unlink parent/guardian accounts'),
            ('student.discipline', 'Record and manage disciplinary interventions'),
        ],
    },
    'academic_management': {
        'name': 'Curriculum & Academic Management',
        'permissions': [
            ('academic.view', 'View academic calendar, terms, and classes'),
            ('academic.manage_years', 'Configure academic years and terms'),
            ('academic.manage_classes', 'Create and modify class arms and grade levels'),
            ('academic.assign_teachers', 'Assign class teachers and subject instructors'),
            ('academic.issue_reports', 'Generate and publish official term report cards'),
            ('academic.transcripts', 'Issue and certify full academic transcripts'),
        ],
    },
    'attendance_management': {
        'name': 'Attendance Management',
        'permissions': [
            ('attendance.view', 'View daily and subject attendance records'),
            ('attendance.mark', 'Take and submit daily attendance registers'),
            ('attendance.correct', 'Request attendance corrections'),
            ('attendance.approve_correction', 'Approve or reject attendance correction requests'),
            ('attendance.staff', 'Track and manage staff/teacher attendance'),
            ('attendance.reports', 'Generate chronic absenteeism reports and analytics'),
        ],
    },
    'timetable_management': {
        'name': 'Timetable & Scheduling',
        'permissions': [
            ('timetable.view', 'View institutional timetables and schedules'),
            ('timetable.manage', 'Create, edit, and publish school timetables'),
            ('timetable.classrooms', 'Manage classrooms, labs, and capacities'),
            ('timetable.substitutes', 'Assign and approve substitute teachers'),
            ('timetable.generate', 'Run constraint-based automatic timetable generator'),
        ],
    },
    'financial_management': {
        'name': 'Financial & School Fee Management',
        'permissions': [
            ('finance.view', 'View fee schedules, balances, and collection reports'),
            ('finance.record_payment', 'Record cash, bank, and mobile money fee payments'),
            ('finance.verify_payment', 'Officially verify payments and clear holds'),
            ('finance.approve_waiver', 'Grant term discounts, waivers, and scholarships'),
            ('finance.reconcile', 'Run financial reconciliation and export day-books'),
            ('finance.export', 'Export collection and arrears financial reports'),
        ],
    },
    'parent_relations': {
        'name': 'Parent & Guardian Relations',
        'permissions': [
            ('parent.view', 'View guardian linkages and parent profiles'),
            ('parent.review_absence', 'Review and approve parent absence explanations'),
            ('parent.review_transfers', 'Review parent-initiated student transfer requests'),
            ('parent.message', 'Send direct official communications to guardians'),
        ],
    },
}

DEFAULT_ROLE_TEMPLATES = {
    'principal': {
        'name': 'Principal / Head Teacher',
        'description': 'Full academic and operational institutional oversight.',
        'permissions': [
            'student.view', 'student.create', 'student.edit', 'student.archive', 'student.export',
            'student.view_sensitive', 'student.transfer', 'student.manage_guardians', 'student.discipline',
            'academic.view', 'academic.manage_years', 'academic.manage_classes', 'academic.assign_teachers',
            'academic.issue_reports', 'academic.transcripts',
            'attendance.view', 'attendance.approve_correction', 'attendance.staff', 'attendance.reports',
            'timetable.view', 'timetable.manage', 'timetable.classrooms', 'timetable.substitutes', 'timetable.generate',
            'finance.view', 'finance.export',
            'parent.view', 'parent.review_absence', 'parent.review_transfers', 'parent.message',
        ],
    },
    'vice_principal': {
        'name': 'Vice Principal / Academic Director',
        'description': 'Academic and administrative operations and student welfare.',
        'permissions': [
            'student.view', 'student.edit', 'student.export', 'student.view_sensitive', 'student.discipline',
            'academic.view', 'academic.manage_classes', 'academic.assign_teachers', 'academic.issue_reports',
            'attendance.view', 'attendance.approve_correction', 'attendance.reports',
            'timetable.view', 'timetable.manage', 'timetable.substitutes',
            'parent.view', 'parent.review_absence', 'parent.message',
        ],
    },
    'registrar': {
        'name': 'Registrar / Admissions Officer',
        'description': 'Admissions, student records, enrollment transfers, and transcripts.',
        'permissions': [
            'student.view', 'student.create', 'student.edit', 'student.export', 'student.view_sensitive',
            'student.transfer', 'student.manage_guardians',
            'academic.view', 'academic.manage_classes', 'academic.transcripts',
            'parent.view', 'parent.review_transfers',
        ],
    },
    'bursar': {
        'name': 'Bursar / Financial Officer',
        'description': 'Student fee management, payment verification, and financial reconciliation.',
        'permissions': [
            'student.view',
            'finance.view', 'finance.record_payment', 'finance.verify_payment', 'finance.approve_waiver',
            'finance.reconcile', 'finance.export',
        ],
    },
    'head_of_department': {
        'name': 'Head of Department',
        'description': 'Departmental academic coordination and teacher supervision.',
        'permissions': [
            'student.view',
            'academic.view', 'academic.issue_reports',
            'attendance.view', 'attendance.approve_correction',
            'timetable.view', 'timetable.substitutes',
        ],
    },
    'class_teacher': {
        'name': 'Class Teacher',
        'description': 'Daily attendance registers, report card marks, and student pastoral care.',
        'permissions': [
            'student.view', 'student.discipline',
            'academic.view', 'academic.issue_reports',
            'attendance.view', 'attendance.mark', 'attendance.correct',
            'timetable.view',
            'parent.view', 'parent.message',
        ],
    },
}


def seed_permission_groups_and_roles(apps=None, schema_editor=None):
    """Seed or update built-in permission groups and role templates."""
    if apps is None:
        from apps.accounts.models import PermissionGroup, InstitutionalRole, RolePermission
    else:
        PermissionGroup = apps.get_model('accounts', 'PermissionGroup')
        InstitutionalRole = apps.get_model('accounts', 'InstitutionalRole')
        RolePermission = apps.get_model('accounts', 'RolePermission')

    group_objs = {}
    for code, data in STANDARD_PERMISSION_GROUPS.items():
        grp, _ = PermissionGroup.objects.get_or_create(
            code=code,
            defaults={'name': data['name'], 'description': f"Granular permissions for {data['name']}"}
        )
        group_objs[code] = grp

    for role_code, rdata in DEFAULT_ROLE_TEMPLATES.items():
        role, _ = InstitutionalRole.objects.get_or_create(
            organization=None,
            code=role_code,
            defaults={
                'name': rdata['name'],
                'description': rdata['description'],
                'is_system_template': True,
                'is_active': True,
            }
        )
        for perm in rdata['permissions']:
            grp_code = perm.split('.')[0] + '_management'
            grp = group_objs.get(grp_code)
            RolePermission.objects.get_or_create(
                role=role,
                permission_codename=perm,
                defaults={'permission_group': grp}
            )


def _as_id(obj):
    if not obj:
        return None
    return str(getattr(obj, 'pk', obj))


def _class_arm_campus_id(class_arm):
    """The campus id of a group / class arm (object or id), or None."""
    if hasattr(class_arm, 'campus_id'):
        return _as_id(class_arm.campus_id)
    return None


def _grant_applies(grant, campus_id, class_arm_id):
    """Does a role assignment / temporary grant cover the place being checked?

    An institution grant covers everything. A campus grant covers only a check
    that names that campus (or one of its classes); a class grant only a check
    that names that class. A check that names no place is an institution-wide
    question, which a narrower grant does not answer. Department scope has no
    model behind it yet, so it never matches.
    """
    scope_id = _as_id(grant.scope_id)
    if grant.scope_type == 'institution':
        return True
    if grant.scope_type == 'campus':
        return bool(campus_id and scope_id == campus_id)
    if grant.scope_type == 'class_arm':
        return bool(class_arm_id and scope_id == class_arm_id)
    return False


def _denial_applies(denial, campus_id, class_arm_id):
    """Does an explicit denial cover the place being checked? Fails closed.

    An institution-wide check (no place named) is refused by any denial: the
    right does not hold across the whole institution if part of it is
    excluded. A campus check is refused by a denial of that campus or of a
    class in it; a class check by a denial of that class or its campus.
    Department denials (no model to narrow them) refuse every check.
    """
    scope_id = _as_id(denial.scope_id)
    if denial.scope_type == 'institution' or not (campus_id or class_arm_id):
        return True
    if denial.scope_type == 'campus':
        return scope_id == campus_id
    if denial.scope_type == 'class_arm':
        if class_arm_id:
            return scope_id == class_arm_id
        return _class_arm_campus_id(scope_id) == campus_id
    return True


def has_institutional_permission(user, permission_codename, org=None, campus=None, class_arm=None):
    """Core evaluation engine for institutional RBAC & ABAC permissions.

    Evaluates:
      1. SuperAdmin / is_superuser bypass
      2. Explicit Denial (RolePermissionDenial) check
      3. Active TemporaryPermission check
      4. Active UserRoleAssignment check with scope hierarchy
      5. Backward compatibility fallback to User.role
    """
    if not getattr(user, 'is_authenticated', False):
        return False

    # 1. Platform SuperAdmin
    if user.is_superuser or getattr(user, 'role', '') == 'superadmin':
        return True

    # Organization resolution
    user_org_id = getattr(user, 'organization_id', None)
    target_org_id = getattr(org, 'id', org) if org else user_org_id
    if user_org_id and target_org_id and str(user_org_id) != str(target_org_id):
        # Strict tenant isolation: cannot exercise institutional permissions in another organization
        return False

    campus_id = _as_id(campus)
    class_arm_id = _as_id(class_arm)
    if class_arm_id and not campus_id:
        # A class sits in a campus: a campus grant or denial covers its classes.
        campus_id = _class_arm_campus_id(class_arm)

    # 2. Check for explicit denials (Deny ALWAYS overrides Allow)
    from apps.accounts.models import RolePermissionDenial, TemporaryPermission, UserRoleAssignment
    denials = RolePermissionDenial.objects.filter(user=user, permission_codename=permission_codename)
    for denial in denials:
        if _denial_applies(denial, campus_id, class_arm_id):
            return False

    # 3. Check active temporary permissions
    now = timezone.now()
    temp_perms = TemporaryPermission.objects.filter(
        user=user,
        permission_codename=permission_codename,
        is_revoked=False,
        starts_at__lte=now,
        expires_at__gte=now
    )
    for tp in temp_perms:
        if _grant_applies(tp, campus_id, class_arm_id):
            return True

    # 4. Check assigned institutional roles
    assignments = UserRoleAssignment.objects.filter(
        user=user,
        is_active=True,
        role__is_active=True,
        role__permissions__permission_codename=permission_codename
    ).select_related('role')

    for a in assignments:
        if a.is_valid_now() and _grant_applies(a, campus_id, class_arm_id):
            return True

    # 5. Backward compatibility fallback for users with built-in User.role
    if hasattr(user, 'has_role_or_above'):
        if user.has_role_or_above('admin'):
            # Institution admin has all standard management permissions for their org
            return True
        if getattr(user, 'role', '') == 'teacher':
            # Teachers hold standard teacher permissions for assigned classes
            teacher_allowed = {
                'student.view', 'attendance.view', 'attendance.mark', 'attendance.correct',
                'timetable.view', 'academic.view', 'parent.view', 'parent.message',
            }
            if permission_codename in teacher_allowed:
                return True

    return False
