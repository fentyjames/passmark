"""Seed deterministic demo accounts -- one per role -- for manual testing.
Idempotent: re-running resets the passwords, roles and lockouts.

Run:  venv/Scripts/python.exe seed_role_accounts.py

Student, parent, teacher and auditor join the organization named by DEMO_ORG
(slug), else the organization student.demo already belongs to, else the first
organization by name, if any. Admin, superadmin and the
exam reviewer stay platform-wide (an admin WITH an organization becomes an
institution admin, scoped to it).
"""
import os
import sys

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')
django.setup()

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from apps.accounts.models import GuardianLink, Organization, User  # noqa: E402


def _demo_org():
    slug = os.environ.get('DEMO_ORG')
    if slug:
        return Organization.objects.get(slug=slug)
    current = (User.objects.filter(email='student.demo@passmark.test')
               .exclude(organization=None).values_list('organization', flat=True).first())
    if current:
        return Organization.objects.get(pk=current)
    return Organization.objects.order_by('name').first()


demo_org = _demo_org()
ORG_ROLES = {User.ROLE_STUDENT, User.ROLE_PARENT, User.ROLE_TEACHER, User.ROLE_AUDITOR}

# (email, password, role, first, last, is_staff, is_superuser)
# is_staff gates Django /admin/ access; only admin + superadmin get it.
ACCOUNTS = [
    ('student.demo@passmark.test',    'Student@12345',  User.ROLE_STUDENT,       'Sara',  'Student',    False, False),
    ('parent.demo@passmark.test',     'Parent@12345',   User.ROLE_PARENT,        'Paul',  'Parent',     False, False),
    ('teacher.demo@passmark.test',    'Teacher@12345',  User.ROLE_TEACHER,       'Tina',  'Teacher',    False, False),
    ('reviewer.demo@passmark.test',   'Reviewer@12345', User.ROLE_EXAM_REVIEWER, 'Reva',  'Reviewer',   False, False),
    ('auditor.demo@passmark.test',    'Auditor@12345',  User.ROLE_AUDITOR,       'Aisha', 'Auditor',    False, False),
    ('sales.demo@passmark.test',      'Sales@12345',    User.ROLE_SALES,         'Sorie', 'Sales',      False, False),
    ('admin.demo@passmark.test',      'Admin@12345',    User.ROLE_ADMIN,         'Adam',  'Admin',      True,  False),
    ('superadmin.demo@passmark.test', 'Super@12345',    User.ROLE_SUPERADMIN,    'Sam',   'Superadmin', True,  True),
]

made = {}
for email, password, role, first, last, is_staff, is_superuser in ACCOUNTS:
    user, created = User.objects.get_or_create(email=email, defaults={
        'first_name': first, 'last_name': last, 'role': role,
    })
    user.first_name, user.last_name, user.role = first, last, role
    user.status = User.STATUS_ACTIVE
    user.is_active = True
    user.is_staff = is_staff
    user.is_superuser = is_superuser
    user.failed_login_attempts = 0
    user.locked_until = None
    user.organization = demo_org if role in ORG_ROLES else None
    user.set_password(password)
    user.save()
    made[role] = user
    org_label = user.organization.name if user.organization else 'platform-wide'
    print(f"{'created' if created else 'updated'}: {email}  ({role})  org={org_label}")

# Approve a guardian link parent.demo -> student.demo so the parent view has a child.
student, parent = made[User.ROLE_STUDENT], made[User.ROLE_PARENT]
link, _ = GuardianLink.objects.get_or_create(
    guardian=parent, student=student,
    defaults={'relationship': 'parent', 'requested_by': parent},
)
link.approve(parent)
print(f"guardian link: {parent.email} -> {student.email} (approved)")

print("\nDone. Accounts:")
for email, password, role, *_ in ACCOUNTS:
    print(f"  {role:13} {email:32} {password}")
