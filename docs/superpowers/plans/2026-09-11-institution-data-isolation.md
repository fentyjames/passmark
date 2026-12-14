# Institution-Level Authorization & Data Isolation (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `Organization` a real, enforced data boundary for `teacher`/`student`/`parent`/`auditor` roles on courses and certificates, while `admin`/`superadmin` keep today's platform-wide visibility unchanged.

**Architecture:** One small shared helper (`apps/accounts/org_scoping.py::scope_to_organization`) called from each scoped `get_queryset()`. A new nullable `Course.organization` FK (backfilled from `instructor.organization`) becomes the root of the isolation boundary; `Certificate` scopes through `course__organization`; enrollment isolation is a free consequence of `CourseViewSet.get_object()` already filtering through `get_queryset()`.

**Tech Stack:** Django 5 / DRF, existing `apps.accounts.Organization` model, pytest-django.

**Spec:** `docs/superpowers/specs/2026-09-11-institution-data-isolation-design.md`

## Global Constraints

- Must work identically on SQLite (dev/CI) and Postgres (local_server/production) — no Postgres-only mechanism.
- `admin`/`superadmin` visibility must be provably unchanged by every task (each task's tests assert this explicitly, not just by omission).
- No privileged field (`organization`) is ever accepted from a request body — it is set only by the creating user's own `organization` (server-side) or by the one-time backfill migration.
- Every new/changed test lives in `tests/test_org_scoping.py` (Task 1, isolated helper tests) or `tests/test_institution_isolation.py` (Tasks 3-4, HTTP-level cross-org tests) — do not scatter isolation tests into `tests/test_courses.py`/`tests/test_admin_console.py`.
- `pytest -q` full suite stays green; `manage.py makemigrations --check --dry-run` stays clean after Task 2.
- Commit messages: Conventional Commits with scope `feat(institution-isolation): …` / `test(institution-isolation): …` / `docs(institution-isolation): …`, ending with the session's attribution trailer.

---

### Task 1: `scope_to_organization` shared helper

**Files:**
- Create: `apps/accounts/org_scoping.py`
- Test: `tests/test_org_scoping.py`

**Interfaces:**
- Produces: `scope_to_organization(queryset, user, org_field='organization') -> QuerySet` — every later task calls this exact signature. `org_field` is a Django lookup path string (e.g. `'organization'` or `'course__organization'`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_org_scoping.py
import pytest

from apps.accounts.models import Organization, User
from apps.accounts.org_scoping import scope_to_organization


@pytest.mark.django_db
class TestScopeToOrganization:
    def test_viewer_sees_own_org_and_global_rows_not_other_orgs(self):
        org_a = Organization.objects.create(name='Org A', slug='org-a-scoping')
        org_b = Organization.objects.create(name='Org B', slug='org-b-scoping')
        member_a = User.objects.create_user(
            email='member.a@scoping.test', password='pw12345',
            first_name='Member', last_name='A', role='student', organization=org_a,
        )
        member_b = User.objects.create_user(
            email='member.b@scoping.test', password='pw12345',
            first_name='Member', last_name='B', role='student', organization=org_b,
        )
        global_member = User.objects.create_user(
            email='global@scoping.test', password='pw12345',
            first_name='Global', last_name='Member', role='student',
        )
        viewer = User.objects.create_user(
            email='viewer@scoping.test', password='pw12345',
            first_name='Viewer', last_name='A', role='student', organization=org_a,
        )

        result = scope_to_organization(User.objects.all(), viewer)

        result_ids = set(result.values_list('id', flat=True))
        assert member_a.id in result_ids
        assert global_member.id in result_ids
        assert viewer.id in result_ids
        assert member_b.id not in result_ids

    def test_viewer_with_no_organization_sees_only_global_rows(self):
        org_a = Organization.objects.create(name='Org A2', slug='org-a2-scoping')
        member_a = User.objects.create_user(
            email='member.a2@scoping.test', password='pw12345',
            first_name='Member', last_name='A2', role='student', organization=org_a,
        )
        global_member = User.objects.create_user(
            email='global2@scoping.test', password='pw12345',
            first_name='Global', last_name='Two', role='student',
        )
        viewer = User.objects.create_user(
            email='viewer2@scoping.test', password='pw12345',
            first_name='Viewer', last_name='NoOrg', role='student',
        )

        result = scope_to_organization(User.objects.all(), viewer)

        result_ids = set(result.values_list('id', flat=True))
        assert global_member.id in result_ids
        assert viewer.id in result_ids
        assert member_a.id not in result_ids

    def test_anonymous_user_sees_only_global_rows(self):
        from django.contrib.auth.models import AnonymousUser

        org_a = Organization.objects.create(name='Org A3', slug='org-a3-scoping')
        member_a = User.objects.create_user(
            email='member.a3@scoping.test', password='pw12345',
            first_name='Member', last_name='A3', role='student', organization=org_a,
        )
        global_member = User.objects.create_user(
            email='global3@scoping.test', password='pw12345',
            first_name='Global', last_name='Three', role='student',
        )

        result = scope_to_organization(User.objects.all(), AnonymousUser())

        result_ids = set(result.values_list('id', flat=True))
        assert global_member.id in result_ids
        assert member_a.id not in result_ids
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_org_scoping.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'apps.accounts.org_scoping'` (the module doesn't exist yet).

- [ ] **Step 3: Write the implementation**

```python
# apps/accounts/org_scoping.py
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_org_scoping.py -v`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/accounts/org_scoping.py tests/test_org_scoping.py
git commit -m "feat(institution-isolation): add scope_to_organization shared helper

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 2: `Course.organization` field + backfill migration

**Files:**
- Modify: `apps/courses/models.py:79-91` (insert new field after `instructor`, before `category`)
- Create: `apps/courses/migrations/0004_course_organization.py`
- Create: `apps/courses/migrations/0005_backfill_course_organization.py`

**Interfaces:**
- Consumes: nothing from Task 1.
- Produces: `Course.organization` (nullable FK to `accounts.Organization`, `related_name='courses'`) — Task 3 filters and sets this field.

**Note on testing this task:** the backfill in `0005` is a one-time data migration over rows created before this migration ran. Django's migration test rows use historical (frozen) model classes via `apps.get_model(...)`, which pytest-django's transactional test database does not meaningfully exercise for a *migration a test never runs from scratch* — a fresh test DB has zero pre-existing `Course` rows to backfill, so a pytest assertion here would only prove the migration doesn't crash on an empty table, not that it backfills correctly. This task is verified by manual inspection instead (Step 4 below), matching how this project's prior i18n catalog-regeneration task was verified by direct inspection rather than pytest TDD. Task 3's tests fully TDD-cover the forward-looking half of this same concern (new courses set `organization` at creation time).

- [ ] **Step 1: Add the field to the model**

In `apps/courses/models.py`, insert immediately after the `instructor` field block (currently lines 79-84) and before `category`:

```python
    organization = models.ForeignKey(
        'accounts.Organization',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='courses',
    )
```

- [ ] **Step 2: Generate the schema migration**

Run: `venv/Scripts/python.exe manage.py makemigrations courses`
Expected: creates `apps/courses/migrations/0004_course_organization.py` with a single `AddField` operation for `organization` on `course`. Open the generated file and confirm it matches this shape (field kwargs may render in a different order — that's fine, no behavior difference):

```python
# apps/courses/migrations/0004_course_organization.py
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_usermfa_mfarecoverycode'),
        ('courses', '0003_course_course_code'),
    ]

    operations = [
        migrations.AddField(
            model_name='course',
            name='organization',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='courses', to='accounts.organization',
            ),
        ),
    ]
```

If the generated `dependencies` list names a different accounts migration (e.g. a newer one landed since this plan was written), keep whatever `makemigrations` actually generated — don't hand-edit the dependency to match this snippet.

- [ ] **Step 3: Write the backfill data migration**

```python
# apps/courses/migrations/0005_backfill_course_organization.py
from django.db import migrations


def backfill_course_organization(apps, schema_editor):
    """One-time backfill: every existing course with no organization inherits
    its instructor's organization, if the instructor has one. Courses whose
    instructor also has no organization stay organization=NULL (global) --
    the safe default, per the design spec's rollout note (§9)."""
    Course = apps.get_model('courses', 'Course')
    for course in Course.objects.filter(organization__isnull=True, instructor__isnull=False):
        instructor_org_id = course.instructor.organization_id
        if instructor_org_id is not None:
            course.organization_id = instructor_org_id
            course.save(update_fields=['organization'])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0004_course_organization'),
    ]

    operations = [
        migrations.RunPython(backfill_course_organization, noop),
    ]
```

- [ ] **Step 4: Apply and manually verify the backfill**

Run: `venv/Scripts/python.exe manage.py migrate courses`
Expected: exits 0, applies both `0004_course_organization` and `0005_backfill_course_organization`.

Run this verification against the real dev DB:

```bash
venv/Scripts/python.exe manage.py shell -c "
from apps.courses.models import Course
total = Course.objects.count()
with_org = Course.objects.filter(organization__isnull=False).count()
mismatched = Course.objects.filter(
    instructor__organization__isnull=False,
).exclude(organization=None).exclude(organization=None).count()
print('total courses:', total)
print('courses now with an organization:', with_org)
# Spot-check: every course whose instructor HAS an organization should now match it.
bad = [c.id for c in Course.objects.filter(instructor__organization__isnull=False)
       if c.organization_id != c.instructor.organization_id]
print('courses whose organization does NOT match their instructor (should be empty):', bad)
"
```

Expected: the last line prints an empty list `[]`. If it's non-empty, the backfill has a bug — stop and report BLOCKED with the printed course IDs rather than proceeding.

- [ ] **Step 5: Confirm no further migration drift**

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: exits 0, "No changes detected".

- [ ] **Step 6: Commit**

```bash
git add apps/courses/models.py apps/courses/migrations/0004_course_organization.py apps/courses/migrations/0005_backfill_course_organization.py
git commit -m "feat(institution-isolation): add Course.organization field with backfill migration

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 3: `CourseViewSet` — scope listing/detail, set organization on create

**Files:**
- Modify: `apps/courses/views.py:1-32` (add import), `apps/courses/views.py:84-104` (`get_queryset`, `perform_create`)
- Create: `tests/test_institution_isolation.py`

**Interfaces:**
- Consumes: `scope_to_organization` from Task 1 (`apps/accounts/org_scoping.py`); `Course.organization` from Task 2.
- Produces: `two_orgs` pytest fixture in `tests/test_institution_isolation.py` (`org_a`, `org_b`, `teacher_a`, `student_a`, `teacher_b`, `student_b`, `admin`, `category`) — Task 4 imports/extends this same fixture module, do not duplicate it.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_institution_isolation.py
from types import SimpleNamespace

import pytest
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework import status

from apps.accounts.models import Organization, User
from apps.courses.models import Course, CourseCategory


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def two_orgs(db):
    org_a = Organization.objects.create(name='Isolation Org A', slug='iso-org-a')
    org_b = Organization.objects.create(name='Isolation Org B', slug='iso-org-b')
    teacher_a = User.objects.create_user(
        email='teacher.a@iso.test', password='pw12345',
        first_name='Teacher', last_name='A', role='teacher', organization=org_a,
    )
    student_a = User.objects.create_user(
        email='student.a@iso.test', password='pw12345',
        first_name='Student', last_name='A', role='student', organization=org_a,
    )
    teacher_b = User.objects.create_user(
        email='teacher.b@iso.test', password='pw12345',
        first_name='Teacher', last_name='B', role='teacher', organization=org_b,
    )
    student_b = User.objects.create_user(
        email='student.b@iso.test', password='pw12345',
        first_name='Student', last_name='B', role='student', organization=org_b,
    )
    admin = User.objects.create_user(
        email='admin@iso.test', password='pw12345',
        first_name='Admin', last_name='Iso', role='admin',
    )
    category = CourseCategory.objects.create(name='Isolation Tests', slug='isolation-tests')
    return SimpleNamespace(
        org_a=org_a, org_b=org_b, teacher_a=teacher_a, student_a=student_a,
        teacher_b=teacher_b, student_b=student_b, admin=admin, category=category,
    )


class TestCourseOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_private_course(self, api_client, two_orgs):
        private_b = Course.objects.create(
            title='Org B Private Course', slug='org-b-private-course', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=two_orgs.org_b, status='published', level='beginner',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('course-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(private_b.id) not in ids

    def test_teacher_can_list_own_orgs_private_course(self, api_client, two_orgs):
        private_a = Course.objects.create(
            title='Org A Private Course', slug='org-a-private-course', description='x',
            instructor=two_orgs.teacher_a, category=two_orgs.category,
            organization=two_orgs.org_a, status='published', level='beginner',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('course-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(private_a.id) in ids

    def test_teacher_can_list_global_course_from_any_org(self, api_client, two_orgs):
        global_course = Course.objects.create(
            title='Global Course', slug='global-course', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=None, status='published', level='beginner',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('course-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(global_course.id) in ids

    def test_student_with_no_organization_sees_only_global_courses(self, api_client, two_orgs):
        no_org_student = User.objects.create_user(
            email='noorg.student@iso.test', password='pw12345',
            first_name='NoOrg', last_name='Student', role='student',
        )
        private_a = Course.objects.create(
            title='Org A Private Course 2', slug='org-a-private-course-2', description='x',
            instructor=two_orgs.teacher_a, category=two_orgs.category,
            organization=two_orgs.org_a, status='published', level='beginner',
        )
        global_course = Course.objects.create(
            title='Global Course 2', slug='global-course-2', description='x',
            instructor=two_orgs.teacher_a, category=two_orgs.category,
            organization=None, status='published', level='beginner',
        )
        api_client.force_authenticate(user=no_org_student)
        res = api_client.get(reverse('course-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(global_course.id) in ids
        assert str(private_a.id) not in ids

    def test_admin_lists_every_orgs_courses_unaffected(self, api_client, two_orgs):
        private_a = Course.objects.create(
            title='Org A Private Course 3', slug='org-a-private-course-3', description='x',
            instructor=two_orgs.teacher_a, category=two_orgs.category,
            organization=two_orgs.org_a, status='published', level='beginner',
        )
        private_b = Course.objects.create(
            title='Org B Private Course 3', slug='org-b-private-course-3', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=two_orgs.org_b, status='published', level='beginner',
        )
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('course-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(private_a.id) in ids
        assert str(private_b.id) in ids

    def test_teacher_cannot_fetch_another_orgs_private_course_by_slug(self, api_client, two_orgs):
        private_b = Course.objects.create(
            title='Org B Private Course 4', slug='org-b-private-course-4', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=two_orgs.org_b, status='published', level='beginner',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('course-detail', kwargs={'slug': private_b.slug}))
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_enrolling_in_another_orgs_private_course_404s(self, api_client, two_orgs):
        private_b = Course.objects.create(
            title='Org B Private Course 5', slug='org-b-private-course-5', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=two_orgs.org_b, status='published', level='beginner',
        )
        api_client.force_authenticate(user=two_orgs.student_a)
        res = api_client.post(reverse('course-enroll', kwargs={'slug': private_b.slug}))
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_course_created_by_teacher_inherits_teachers_organization(self, api_client, two_orgs):
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.post(reverse('course-list'), {
            'title': 'New Org A Course', 'slug': 'new-org-a-course',
            'description': 'x', 'category': str(two_orgs.category.id),
            'level': 'beginner',
        }, format='multipart')
        assert res.status_code == status.HTTP_201_CREATED
        created = Course.objects.get(slug='new-org-a-course')
        assert created.organization_id == two_orgs.org_a.id
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation.py -v`
Expected: `test_teacher_cannot_list_another_orgs_private_course`, `test_student_with_no_organization_sees_only_global_courses`, `test_teacher_cannot_fetch_another_orgs_private_course_by_slug`, `test_enrolling_in_another_orgs_private_course_404s`, and `test_course_created_by_teacher_inherits_teachers_organization` FAIL (the first four because `get_queryset()` doesn't scope yet; the last because `perform_create` doesn't set `organization` yet). The other three tests (own-org, global-course, admin-unaffected) already PASS, since they describe behavior the unscoped queryset already happens to satisfy — that's expected, not a problem.

- [ ] **Step 3: Implement the fix**

In `apps/courses/views.py`, add this import alongside the existing `apps.accounts` imports (after line 30's `from apps.accounts.permissions import (...)`):

```python
from apps.accounts.org_scoping import scope_to_organization
```

Replace the `get_queryset` method (currently lines 84-101) with:

```python
    def get_queryset(self):
        queryset = Course.objects.all()
        user = self.request.user

        # Filter by my_courses
        if self.request.query_params.get('my_courses') == 'true' and user.is_authenticated:
            queryset = queryset.filter(enrollments__student=user)

        # Filter by instructor
        instructor = self.request.query_params.get('instructor')
        if instructor:
            queryset = queryset.filter(instructor__id=instructor)

        # Show drafts only to instructors/admins
        if not user.is_authenticated or not user.has_role_or_above('teacher'):
            queryset = queryset.filter(status='published')

        # Institution-level data isolation: admin/superadmin see every organization's
        # courses, unchanged. Everyone else -- including anonymous visitors -- sees only
        # globally-visible courses (organization IS NULL) plus their own organization's.
        if not (user.is_authenticated and user.has_role_or_above('admin')):
            queryset = scope_to_organization(queryset, user)

        return queryset.select_related(
            'category', 'instructor', 'instructor__organization', 'organization',
        )
```

Replace `perform_create` (currently lines 103-104) with:

```python
    def perform_create(self, serializer):
        serializer.save(instructor=self.request.user, organization=self.request.user.organization)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation.py -v`
Expected: 8 passed.

- [ ] **Step 5: Run the existing course/admin-console suites to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest tests/test_courses.py tests/test_admin_console.py -v`
Expected: all pass, same counts as before this task (no course-listing test in either file asserted platform-wide visibility as a *feature* — if one does and now fails, read it: a failing assertion here is either a real regression to fix, or a test that was itself asserting the leak this plan closes, in which case update that test to use `organization=None` for its fixture course so it stays a global/public course and keeps passing for the right reason. Do not weaken this task's own new tests to make an old one pass.)

- [ ] **Step 6: Commit**

```bash
git add apps/courses/views.py tests/test_institution_isolation.py
git commit -m "feat(institution-isolation): scope CourseViewSet listing/detail to organization; set organization on create

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 4: `CertificateViewSet` — scope teacher visibility to organization

**Files:**
- Modify: `apps/certificates/views.py:1-59` (add import, rewrite `get_queryset`)
- Modify: `tests/test_institution_isolation.py` (append)

**Interfaces:**
- Consumes: `scope_to_organization` (Task 1); `Course.organization` (Task 2); `two_orgs` fixture (Task 3, same file — do not redefine it here).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_institution_isolation.py` (add this import near the top alongside the existing ones):

```python
from apps.certificates.models import Certificate
```

```python
class TestCertificateOrganizationIsolation:
    def test_teacher_cannot_list_another_orgs_certificate(self, api_client, two_orgs):
        private_b = Course.objects.create(
            title='Cert Org B Course', slug='cert-org-b-course', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=two_orgs.org_b, status='published', level='beginner',
        )
        cert_b = Certificate.objects.create(
            student=two_orgs.student_b, course=private_b, title='Org B Cert',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('certificate-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(cert_b.id) not in ids

    def test_teacher_can_list_own_orgs_certificate(self, api_client, two_orgs):
        private_a = Course.objects.create(
            title='Cert Org A Course', slug='cert-org-a-course', description='x',
            instructor=two_orgs.teacher_a, category=two_orgs.category,
            organization=two_orgs.org_a, status='published', level='beginner',
        )
        cert_a = Certificate.objects.create(
            student=two_orgs.student_a, course=private_a, title='Org A Cert',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('certificate-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(cert_a.id) in ids

    def test_teacher_can_list_global_courses_certificate(self, api_client, two_orgs):
        global_course = Course.objects.create(
            title='Cert Global Course', slug='cert-global-course', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=None, status='published', level='beginner',
        )
        cert_global = Certificate.objects.create(
            student=two_orgs.student_b, course=global_course, title='Global Cert',
        )
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('certificate-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(cert_global.id) in ids

    def test_admin_lists_every_orgs_certificates_unaffected(self, api_client, two_orgs):
        private_a = Course.objects.create(
            title='Cert Org A Course 2', slug='cert-org-a-course-2', description='x',
            instructor=two_orgs.teacher_a, category=two_orgs.category,
            organization=two_orgs.org_a, status='published', level='beginner',
        )
        private_b = Course.objects.create(
            title='Cert Org B Course 2', slug='cert-org-b-course-2', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=two_orgs.org_b, status='published', level='beginner',
        )
        cert_a = Certificate.objects.create(student=two_orgs.student_a, course=private_a, title='A')
        cert_b = Certificate.objects.create(student=two_orgs.student_b, course=private_b, title='B')
        api_client.force_authenticate(user=two_orgs.admin)
        res = api_client.get(reverse('certificate-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(cert_a.id) in ids
        assert str(cert_b.id) in ids

    def test_teacher_cannot_fetch_another_orgs_certificate_by_id(self, api_client, two_orgs):
        private_b = Course.objects.create(
            title='Cert Org B Course 3', slug='cert-org-b-course-3', description='x',
            instructor=two_orgs.teacher_b, category=two_orgs.category,
            organization=two_orgs.org_b, status='published', level='beginner',
        )
        cert_b = Certificate.objects.create(student=two_orgs.student_b, course=private_b, title='B3')
        api_client.force_authenticate(user=two_orgs.teacher_a)
        res = api_client.get(reverse('certificate-detail', kwargs={'pk': cert_b.pk}))
        assert res.status_code == status.HTTP_404_NOT_FOUND

    def test_student_still_only_sees_own_certificates_regardless_of_org(self, api_client, two_orgs):
        private_a = Course.objects.create(
            title='Cert Org A Course 3', slug='cert-org-a-course-3', description='x',
            instructor=two_orgs.teacher_a, category=two_orgs.category,
            organization=two_orgs.org_a, status='published', level='beginner',
        )
        own_cert = Certificate.objects.create(student=two_orgs.student_a, course=private_a, title='Own')
        other_cert = Certificate.objects.create(student=two_orgs.student_b, course=private_a, title='Other')
        api_client.force_authenticate(user=two_orgs.student_a)
        res = api_client.get(reverse('certificate-list'))
        ids = [c['id'] for c in res.data['results']]
        assert str(own_cert.id) in ids
        assert str(other_cert.id) not in ids
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation.py -v`
Expected: `test_teacher_cannot_list_another_orgs_certificate` and `test_teacher_cannot_fetch_another_orgs_certificate_by_id` FAIL (today's `get_queryset` returns everything to any teacher-or-above). The other four in this class already PASS against the unscoped code — expected.

- [ ] **Step 3: Implement the fix**

In `apps/certificates/views.py`, add this import alongside the existing `apps.accounts` import (after line 19's `from apps.accounts.models import AuditLog`):

```python
from apps.accounts.org_scoping import scope_to_organization
```

Replace the `get_queryset` method (currently lines 54-59) with:

```python
    def get_queryset(self):
        user = self.request.user
        qs = Certificate.objects.select_related('student', 'course')
        if user.has_role_or_above('admin'):
            return qs
        if user.role == 'teacher':
            return scope_to_organization(qs, user, org_field='course__organization')
        return qs.filter(student=user)
```

Note the check order: `has_role_or_above('admin')` is checked *before* the teacher branch, not reused from `has_role_or_above('teacher')` (which would also be `True` for admin/superadmin, since it's a `>=` hierarchy check, and would incorrectly route them into the scoped branch).

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_institution_isolation.py -v`
Expected: 14 passed (8 from Task 3 + 6 from this task).

- [ ] **Step 5: Run the existing certificate/admin-console suites to confirm no regression**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: all pass, same count as before this task. (Same note as Task 3 Step 5 applies if anything asserted platform-wide teacher visibility as a feature.)

- [ ] **Step 6: Commit**

```bash
git add apps/certificates/views.py tests/test_institution_isolation.py
git commit -m "feat(institution-isolation): scope CertificateViewSet teacher visibility to organization

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 5: Inheritance audit — do the other apps already isolate correctly?

**Files:**
- Create: `docs/institution_isolation_audit.md`

**Interfaces:** none — read-only investigation, no application code changes.

This task has no code to write and no tests to run against application behavior — its deliverable is a written audit document. The investigative findings are the actual work product; this plan cannot dictate them in advance, only the exact procedure and the required output shape for each app.

- [ ] **Step 1: For each app below, find and read its relevant permission/queryset code**

For each app in this table, run the listed grep and read the matched `get_queryset`/permission method in full:

| App | Grep to run |
|---|---|
| `apps/progress` | `grep -n "def get_queryset" apps/progress/views.py` |
| `apps/quizzes` | `grep -n "def get_queryset" apps/quizzes/views.py` |
| `apps/assignments` | `grep -n "def get_queryset" apps/assignments/views.py` |
| `apps/lessons` | `grep -n "def get_queryset" apps/lessons/views.py` |
| `apps/modules` | `grep -n "def get_queryset" apps/modules/views.py` |
| `apps/chat` | `grep -n "def get_queryset" apps/chat/views.py apps/chat/consumers.py` |
| `apps/schedule` | `grep -n "def get_queryset" apps/schedule/views.py` |
| `apps/attendance` | `grep -n "def get_queryset" apps/attendance/views.py` |
| `apps/polls` | `grep -n "def get_queryset" apps/polls/views.py` |
| `apps/gamification` | `grep -n "def get_queryset" apps/gamification/views.py` |
| `apps/labs` | `grep -n "def get_queryset" apps/labs/views.py` |

- [ ] **Step 2: Write `docs/institution_isolation_audit.md` with one section per app**

For each app, write a section in exactly this shape (this is the literal document structure required — the content of each answer is the real investigative work):

```markdown
## apps/<name>

**Relevant code:** `apps/<name>/views.py:<line>-<line>` (paste the exact method).

**Reachability:** does every queryset returned here trace back to a `Course`/`Enrollment`
the requesting user is already legitimately tied to (their own enrollment, their own
taught course), with no path that lists by a client-supplied ID/range without checking
ownership first? Answer yes/no with the specific line(s) that prove it.

**Verdict:** [Inherits correct isolation from Course/Enrollment scoping | GAP FOUND — <describe>]
```

A "GAP FOUND" verdict does not get fixed in this task — name it precisely (file:line, the
specific request shape that would leak, which organization's data it would expose) and move
to the next app. Do not fix anything found here; this task is audit-only, matching the
plan's Phase 1 scope (see spec §2/§7).

- [ ] **Step 3: Write a summary section**

At the top of the document, after the title, add:

```markdown
# Institution Isolation — Phase 1 Inheritance Audit (2026-09-11)

Investigated whether apps that scope by "my enrollment"/"my course" (rather than doing their
own platform-wide listing) already inherit correct organization isolation now that
`Course`/`Certificate` are scoped (Tasks 3-4 of
`docs/superpowers/plans/2026-09-11-institution-data-isolation.md`). Read-only investigation,
no code changes.

**Result:** <N> of 11 apps inherit correctly. <M> gaps found (listed below, carried to a
future Phase 2 per the design spec — not fixed here).
```

Fill in the real `<N>`/`<M>` and list any gap apps by name once you know them.

- [ ] **Step 4: Commit**

```bash
git add docs/institution_isolation_audit.md
git commit -m "docs(institution-isolation): Phase 1 inheritance audit across 11 apps

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_019tr9mpwz45ibsjqaTM6Hyw"
```

---

### Task 6: Final verification pass

**Files:** none (verification only, no commit).

- [ ] **Step 1: Full test suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: all pass except any test already confirmed pre-existing/unrelated to this plan (e.g. the known `test_content_variants` flake tracked in the Admin Console Slice 1 ledger — confirm via `git log` that this plan's commits don't touch `apps/lessons`, the same way that flake was confirmed unrelated last time).

- [ ] **Step 2: Migrations check**

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: exits 0, "No changes detected".

- [ ] **Step 3: Isolated re-run of the new test files**

Run: `venv/Scripts/python.exe -m pytest tests/test_org_scoping.py tests/test_institution_isolation.py -v`
Expected: 3 + 14 = 17 passed.

- [ ] **Step 4: `git log` sanity check**

Run: `git log --oneline feat/institution-data-isolation -8`
Expected: one commit per task above (the spec-doc commit already on the branch + 5 task commits = 6 total), all carrying the attribution trailer, none touching files outside `apps/accounts/org_scoping.py`, `apps/courses/`, `apps/certificates/views.py`, `tests/test_org_scoping.py`, `tests/test_institution_isolation.py`, `docs/institution_isolation_audit.md`, and this plan/spec doc.

No commit in this step — it's the final gate before the whole-branch review.
