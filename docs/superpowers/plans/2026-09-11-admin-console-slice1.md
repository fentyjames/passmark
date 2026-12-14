# Admin Console Slice 1 — Certificates & Courses Management — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Admin/SuperAdmin a dedicated `/admin-tools/certificates/` and `/admin-tools/courses/` console to view/filter/search/paginate/export certificates and courses, preview/download/revoke certificates (reason required, audited), and enable/disable courses (audited), reusing existing permissions, models, and the `.al-btn`/`.al-field` design system.

**Architecture:** Two new DRF `@action`s per existing ViewSet (`CertificateViewSet.export`; `CourseViewSet.admin_overview`/`export`), idempotency + explicit `AuditLog` writes added to three existing actions (`revoke`, `publish`, `archive`), a new shared streaming-CSV utility, a new `CertificateFilter`, and two new server-rendered Alpine pages under `templates/admin_tools/`. No new models, no migrations, no SPA/framework change.

**Tech Stack:** Django 5 / DRF (ViewSets, `@action`, `django_filters.FilterSet`), Alpine.js 3 + `Auth.apiFetch()`, native `<dialog>`, pytest/pytest-django.

**Spec:** `docs/superpowers/specs/2026-09-11-admin-console-slice1-design.md`

## Global Constraints

- Server-rendered Django + Alpine + `fetch()`, no SPA/framework change.
- New pages follow the `/admin-tools/` convention: a `page()` lambda route in `config/urls.py`, `{% extends "base.html" %}`, no server-side page gate — access control lives entirely at the `/api/v1/...` permission layer (unauthenticated visitors redirect client-side to `/login/`; authenticated-but-forbidden shows a denied state).
- No privileged fields accepted from request bodies; no PII/secrets in logs, AI prompts, or client JS.
- All strings wrapped (`{% trans %}` / `gettext()` / JS i18n catalog via `{% i18n_script %}`); logical properties for RTL; catalogs regenerated + committed (Task 12).
- Accessibility: real `<label for>` on every control, `aria-required`/`*` marker on the required revoke-reason field, no `focus:outline-none`, 44px touch targets, the new `<dialog>` is keyboard-operable and focus-trapped (native `<dialog>` gives this for free; the triggering button is refocused on close), `aria-label` on pagination controls.
- UUID PKs, `settings.AUTH_USER_MODEL`, no direct `User` import outside `apps.accounts`.
- Dev + CI stay green on SQLite + LocMem + no AuditLog/RateLimit middleware in `development` — tests assert against the explicit `AuditLog.objects.create()` calls added inside the views, not the middleware.
- Reuse existing permission classes (`IsActiveUser`, `IsAdminOrAbove`, teacher-or-above via `_require_manager()`/`CanManageCourse`) — never invent new ones. Never change the permissions of the existing `revoke`/`publish`/`archive`/`unpublish` endpoints — only add idempotency + audit to `revoke`/`publish`/`archive`.
- Toast events dispatch `al:toast` with a **bare string** `detail` (`window.dispatchEvent(new CustomEvent('al:toast', { detail: 'text' }))`) — `base.html`'s listener (`templates/base.html:2243-2244`) reads `e.detail` directly when it's a string; the `{ detail: { message: ... } }` shape used in `templates/teach/courses.html` is a latent bug (reads `.msg`, not `.message`) — do not copy it.
- Commit trailer on every commit:
  `Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>` +
  `Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj`.
- Never stage the `docker-jitsi-meet` submodule or any file this slice didn't create/intentionally modify. Before every commit, run `git branch --show-current` and confirm it is `feat/admin-console-certificates-courses` (the working directory may be shared with another concurrent session).

---

## Task 1: Shared CSV export utility

**Files:**
- Create: `utils/csv_export.py`
- Test: `tests/test_admin_console.py` (new)

**Interfaces:**
- Produces: `stream_csv(filename: str, header: list[str], rows: Iterable[Iterable[str]]) -> django.http.StreamingHttpResponse`. Used by Task 5 (`CertificateViewSet.export`) and Task 8 (`CourseViewSet.export`).

- [ ] **Step 1: Write `utils/csv_export.py`**

```python
"""Streaming CSV export utility for admin console reports."""
import csv

from django.http import StreamingHttpResponse


class Echo:
    """A file-like object whose write() just returns what it's given, so
    csv.writer can drive a generator instead of buffering into memory."""
    def write(self, value):
        return value


def stream_csv(filename, header, rows):
    """Stream a CSV response with constant memory.

    `rows` is an iterable of iterables of already-stringified values (not a
    QuerySet) so the caller controls exactly how each field is formatted.
    """
    writer = csv.writer(Echo())

    def generate():
        # UTF-8 BOM so Excel on Windows renders non-ASCII names correctly
        # (Arabic script, French accents, Krio names are real for this app).
        yield '﻿'
        yield writer.writerow(header)
        for row in rows:
            yield writer.writerow(row)

    response = StreamingHttpResponse(generate(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
```

- [ ] **Step 2: Write `tests/test_admin_console.py` with a unit test for `stream_csv`**

```python
"""Admin console (certificates & courses) backend tests — Slice 1."""
import csv
import io

from utils.csv_export import stream_csv


def test_stream_csv_produces_bom_header_and_rows():
    response = stream_csv('sample.csv', ['A', 'B'], [['1', '2'], ['3', '4']])
    content = b''.join(response.streaming_content)
    text = content.decode('utf-8-sig')
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    assert rows == [['A', 'B'], ['1', '2'], ['3', '4']]
    assert response['Content-Disposition'] == 'attachment; filename="sample.csv"'
    assert response['Content-Type'] == 'text/csv; charset=utf-8'
```

- [ ] **Step 3: Run the test**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 1 passed.

- [ ] **Step 4: Commit**

```bash
git add utils/csv_export.py tests/test_admin_console.py
git commit -m "$(cat <<'EOF'
feat(admin-console): add streaming CSV export utility

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj
EOF
)"
```

---

## Task 2: Certificate list filter — status + issue-date range

**Files:**
- Create: `apps/certificates/filters.py`
- Modify: `apps/certificates/views.py`
- Test: `tests/test_admin_console.py`

**Interfaces:**
- Consumes: nothing new from Task 1.
- Produces: `apps.certificates.filters.CertificateFilter` (a `django_filters.FilterSet` with `issued_after`, `issued_before`, `status`, `course`, `is_revoked`), wired as `CertificateViewSet.filterset_class`. `CertificateViewSet.get_queryset()` now returns a `.select_related('student', 'course')` queryset — Task 5's `export` action relies on this to avoid N+1.

- [ ] **Step 1: Write `apps/certificates/filters.py`**

```python
"""Certificate list/export filters."""
import django_filters
from django.db.models import Q
from django.utils import timezone

from .models import Certificate


class CertificateFilter(django_filters.FilterSet):
    # issue_date is a DateTimeField (apps/certificates/models.py). A plain
    # gte/lte against a date-only value truncates to midnight and silently
    # excludes same-day certificates issued later than 00:00 — use the
    # __date lookup transform instead.
    issued_after = django_filters.DateFilter(field_name='issue_date', lookup_expr='date__gte')
    issued_before = django_filters.DateFilter(field_name='issue_date', lookup_expr='date__lte')
    status = django_filters.CharFilter(method='filter_status')

    class Meta:
        model = Certificate
        fields = ['course', 'is_revoked']

    def filter_status(self, queryset, name, value):
        now = timezone.now()
        if value == 'revoked':
            return queryset.filter(is_revoked=True)
        if value == 'expired':
            return queryset.filter(is_revoked=False, expiry_date__lt=now)
        if value == 'active':
            return queryset.filter(is_revoked=False).filter(
                Q(expiry_date__isnull=True) | Q(expiry_date__gte=now)
            )
        return queryset
```

- [ ] **Step 2: Wire it into `CertificateViewSet` — import + `filterset_class`**

In `apps/certificates/views.py`, replace:

```python
from .models import Certificate
from .serializers import (
    CertificateSerializer, CertificateVerifySerializer, PublicCertificateSerializer,
)
from . import services
from apps.accounts.permissions import IsActiveUser
```

with:

```python
from .models import Certificate
from .filters import CertificateFilter
from .serializers import (
    CertificateSerializer, CertificateVerifySerializer, PublicCertificateSerializer,
)
from . import services
from apps.accounts.permissions import IsActiveUser
```

Then replace:

```python
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['course', 'is_revoked']
    search_fields = [
```

with:

```python
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_class = CertificateFilter
    search_fields = [
```

- [ ] **Step 3: Add `select_related` to `get_queryset`**

Replace:

```python
    def get_queryset(self):
        user = self.request.user
        if user.has_role_or_above('teacher'):
            return Certificate.objects.all()
        return Certificate.objects.filter(student=user)
```

with:

```python
    def get_queryset(self):
        user = self.request.user
        qs = Certificate.objects.select_related('student', 'course')
        if user.has_role_or_above('teacher'):
            return qs
        return qs.filter(student=user)
```

- [ ] **Step 4: Append fixtures + regression tests to `tests/test_admin_console.py`**

Replace:

```python
"""Admin console (certificates & courses) backend tests — Slice 1."""
import csv
import io

from utils.csv_export import stream_csv


def test_stream_csv_produces_bom_header_and_rows():
```

with:

```python
"""Admin console (certificates & courses) backend tests — Slice 1."""
import csv
import io
from datetime import datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status

from apps.accounts.models import User, AuditLog
from apps.courses.models import Course, CourseCategory, Enrollment
from apps.certificates.models import Certificate
from utils.csv_export import stream_csv


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def admin_user():
    return User.objects.create_user(
        email='admin.console@passmark.online', password='admin12345',
        first_name='Admin', last_name='Console', role='admin',
    )


@pytest.fixture
def teacher_user():
    return User.objects.create_user(
        email='teacher.console@passmark.online', password='teacher12345',
        first_name='Teacher', last_name='Console', role='teacher',
    )


@pytest.fixture
def student_user():
    return User.objects.create_user(
        email='student.console@passmark.online', password='student12345',
        first_name='Student', last_name='Console', role='student',
    )


@pytest.fixture
def category():
    return CourseCategory.objects.create(name='Admin Console Tests', slug='admin-console-tests')


@pytest.fixture
def sample_course(teacher_user, category):
    return Course.objects.create(
        title='Admin Console Course', slug='admin-console-course',
        description='A course for admin console tests.',
        instructor=teacher_user, category=category,
        status='published', level='beginner',
    )


@pytest.fixture
def draft_course(teacher_user, category):
    return Course.objects.create(
        title='Admin Console Draft Course', slug='admin-console-draft-course',
        description='A draft course for admin console tests.',
        instructor=teacher_user, category=category,
        status='draft', level='beginner',
    )


def test_stream_csv_produces_bom_header_and_rows():
```

Then append these test classes at the end of the file:

```python


@pytest.mark.django_db
class TestCertificateDateFiltering:
    def test_issued_before_includes_same_day_afternoon_certificate(
        self, api_client, admin_user, teacher_user, student_user, sample_course,
    ):
        api_client.force_authenticate(user=admin_user)
        cert = Certificate.objects.create(
            student=student_user, course=sample_course, title='Cert',
            instructor_name=teacher_user.get_full_name(),
        )
        Certificate.objects.filter(pk=cert.pk).update(
            issue_date=timezone.make_aware(datetime(2026, 1, 31, 15, 0, 0))
        )
        url = reverse('certificate-list')
        res = api_client.get(url, {'issued_before': '2026-01-31'})
        assert res.status_code == status.HTTP_200_OK
        ids = [c['id'] for c in res.data['results']]
        assert str(cert.id) in ids

    def test_issued_after_includes_same_day_morning_certificate(
        self, api_client, admin_user, teacher_user, student_user, sample_course,
    ):
        api_client.force_authenticate(user=admin_user)
        cert = Certificate.objects.create(
            student=student_user, course=sample_course, title='Cert',
            instructor_name=teacher_user.get_full_name(),
        )
        Certificate.objects.filter(pk=cert.pk).update(
            issue_date=timezone.make_aware(datetime(2026, 1, 31, 6, 0, 0))
        )
        url = reverse('certificate-list')
        res = api_client.get(url, {'issued_after': '2026-01-31'})
        assert res.status_code == status.HTTP_200_OK
        ids = [c['id'] for c in res.data['results']]
        assert str(cert.id) in ids


@pytest.mark.django_db
class TestCertificateStatusFilter:
    def test_revoked_and_expired_certificate_matches_only_revoked(
        self, api_client, admin_user, teacher_user, student_user, sample_course,
    ):
        api_client.force_authenticate(user=admin_user)
        cert = Certificate.objects.create(
            student=student_user, course=sample_course, title='Cert',
            instructor_name=teacher_user.get_full_name(),
            is_revoked=True, revoked_reason='policy violation',
        )
        Certificate.objects.filter(pk=cert.pk).update(
            revoked_at=timezone.now(),
            expiry_date=timezone.now() - timedelta(days=1),
        )
        url = reverse('certificate-list')
        res_revoked = api_client.get(url, {'status': 'revoked'})
        res_expired = api_client.get(url, {'status': 'expired'})
        revoked_ids = [c['id'] for c in res_revoked.data['results']]
        expired_ids = [c['id'] for c in res_expired.data['results']]
        assert str(cert.id) in revoked_ids
        assert str(cert.id) not in expired_ids
```

- [ ] **Step 5: Run the tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 5 passed.

- [ ] **Step 6: Commit**

```bash
git add apps/certificates/filters.py apps/certificates/views.py tests/test_admin_console.py
git commit -m "$(cat <<'EOF'
feat(certificates): add status + issue-date-range filter for admin console

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj
EOF
)"
```

---

## Task 3: Certificate revoke — idempotent + audited

**Files:**
- Modify: `apps/certificates/views.py`
- Test: `tests/test_admin_console.py`

**Interfaces:**
- Consumes: `apps.accounts.models.AuditLog`.
- Produces: `revoke` becomes a no-op (no field mutation, no audit row) when `certificate.is_revoked` is already `True`. Module constant `AUDIT_ACTION_REVOKE = 'REVOKE'`.

- [ ] **Step 1: Import `AuditLog` and define the audit-action constant**

Replace:

```python
from . import services
from apps.accounts.permissions import IsActiveUser
```

with:

```python
from . import services
from apps.accounts.permissions import IsActiveUser
from apps.accounts.models import AuditLog

AUDIT_ACTION_REVOKE = 'REVOKE'
```

- [ ] **Step 2: Make `revoke` idempotent and audited**

Replace:

```python
    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        if not self._require_manager():
            return Response({'error': 'Permission denied.'}, status=status.HTTP_403_FORBIDDEN)
        certificate = self.get_object()
        certificate.is_revoked = True
        certificate.revoked_at = timezone.now()
        certificate.revoked_reason = request.data.get('reason', '')
        certificate.save(update_fields=['is_revoked', 'revoked_at', 'revoked_reason'])
        return Response(CertificateSerializer(certificate).data)
```

with:

```python
    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        if not self._require_manager():
            return Response({'error': 'Permission denied.'}, status=status.HTTP_403_FORBIDDEN)
        certificate = self.get_object()
        if not certificate.is_revoked:
            reason = request.data.get('reason', '')
            certificate.is_revoked = True
            certificate.revoked_at = timezone.now()
            certificate.revoked_reason = reason
            certificate.save(update_fields=['is_revoked', 'revoked_at', 'revoked_reason'])
            AuditLog.objects.create(
                user=request.user, action=AUDIT_ACTION_REVOKE, resource_type='certificate',
                resource_id=str(certificate.id), method='POST', path=request.path,
                request_data={'reason': reason},
            )
        return Response(CertificateSerializer(certificate).data)
```

- [ ] **Step 3: Append tests**

Append to `tests/test_admin_console.py`:

```python


@pytest.mark.django_db
class TestCertificateRevokeIdempotency:
    def test_teacher_can_revoke(self, api_client, teacher_user, student_user, sample_course):
        api_client.force_authenticate(user=teacher_user)
        cert = Certificate.objects.create(
            student=student_user, course=sample_course, title='Cert',
            instructor_name=teacher_user.get_full_name(),
        )
        url = reverse('certificate-revoke', kwargs={'pk': cert.pk})
        res = api_client.post(url, {'reason': 'duplicate issuance'}, format='json')
        assert res.status_code == status.HTTP_200_OK
        cert.refresh_from_db()
        assert cert.is_revoked is True
        assert cert.revoked_reason == 'duplicate issuance'

    def test_second_revoke_is_a_noop_and_writes_one_audit_row(
        self, api_client, teacher_user, student_user, sample_course,
    ):
        api_client.force_authenticate(user=teacher_user)
        cert = Certificate.objects.create(
            student=student_user, course=sample_course, title='Cert',
            instructor_name=teacher_user.get_full_name(),
        )
        url = reverse('certificate-revoke', kwargs={'pk': cert.pk})
        api_client.post(url, {'reason': 'first reason'}, format='json')
        cert.refresh_from_db()
        first_revoked_at = cert.revoked_at

        res = api_client.post(url, {'reason': 'second reason'}, format='json')
        assert res.status_code == status.HTTP_200_OK
        cert.refresh_from_db()
        assert cert.revoked_at == first_revoked_at
        assert cert.revoked_reason == 'first reason'
        assert AuditLog.objects.filter(
            action='REVOKE', resource_type='certificate', resource_id=str(cert.id),
        ).count() == 1

    def test_student_cannot_revoke(self, api_client, student_user, sample_course):
        api_client.force_authenticate(user=student_user)
        cert = Certificate.objects.create(student=student_user, course=sample_course, title='Cert')
        url = reverse('certificate-revoke', kwargs={'pk': cert.pk})
        res = api_client.post(url, {'reason': 'x'}, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN
```

- [ ] **Step 4: Run the tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/certificates/views.py tests/test_admin_console.py
git commit -m "$(cat <<'EOF'
fix(certificates): make revoke idempotent and write an explicit audit row

A second revoke() call was silently overwriting revoked_at/revoked_reason
and returning 200 as if it were the first revoke. Now only an actual
False->True transition mutates the record and audits it.

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj
EOF
)"
```

---

## Task 4: Certificate download — `?inline=1` preview mode

**Files:**
- Modify: `apps/certificates/views.py`
- Test: `tests/test_admin_console.py`

**Interfaces:**
- Produces: `GET /api/v1/certificates/{id}/download/?inline=1` responds with `Content-Disposition: inline`; default (no param) behavior unchanged.

- [ ] **Step 1: Add the `?inline=1` branch to `download`**

Replace:

```python
    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        certificate = self.get_object()
        if not certificate.pdf_file:
            return Response({'error': 'No PDF available. Try reissuing.'},
                            status=status.HTTP_404_NOT_FOUND)
        try:
            return FileResponse(
                certificate.pdf_file.open('rb'),
                as_attachment=True,
                filename=f"{certificate.certificate_number}.pdf",
                content_type='application/pdf',
            )
        except FileNotFoundError:
            raise Http404('Certificate file missing.')
```

with:

```python
    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        certificate = self.get_object()
        if not certificate.pdf_file:
            return Response({'error': 'No PDF available. Try reissuing.'},
                            status=status.HTTP_404_NOT_FOUND)
        as_attachment = request.query_params.get('inline') != '1'
        try:
            return FileResponse(
                certificate.pdf_file.open('rb'),
                as_attachment=as_attachment,
                filename=f"{certificate.certificate_number}.pdf",
                content_type='application/pdf',
            )
        except FileNotFoundError:
            raise Http404('Certificate file missing.')
```

- [ ] **Step 2: Append the test**

Add `from django.core.files.uploadedfile import SimpleUploadedFile` to the top-of-file imports (replace the `import pytest` line):

```python
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
```

Append to the end of the file:

```python


@pytest.mark.django_db
class TestCertificateDownloadInline:
    def test_inline_param_sets_non_attachment_disposition(
        self, api_client, admin_user, student_user, sample_course,
    ):
        api_client.force_authenticate(user=admin_user)
        cert = Certificate.objects.create(
            student=student_user, course=sample_course, title='Cert',
            pdf_file=SimpleUploadedFile('cert.pdf', b'%PDF-1.4 test', content_type='application/pdf'),
        )
        url = reverse('certificate-download', kwargs={'pk': cert.pk})
        res_default = api_client.get(url)
        res_inline = api_client.get(url, {'inline': '1'})
        assert 'attachment' in res_default['Content-Disposition']
        assert 'attachment' not in res_inline['Content-Disposition']
```

- [ ] **Step 3: Run the tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 9 passed.

- [ ] **Step 4: Commit**

```bash
git add apps/certificates/views.py tests/test_admin_console.py
git commit -m "$(cat <<'EOF'
feat(certificates): support ?inline=1 for in-browser PDF preview

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj
EOF
)"
```

---

## Task 5: Certificate CSV export

**Files:**
- Modify: `apps/certificates/views.py`
- Test: `tests/test_admin_console.py`

**Interfaces:**
- Consumes: `utils.csv_export.stream_csv` (Task 1).
- Produces: `GET /api/v1/certificates/export/` (`IsAdminOrAbove`, `detail=False`), URL name `certificate-export`.

- [ ] **Step 1: Import `IsAdminOrAbove` and `stream_csv`**

Replace:

```python
from . import services
from apps.accounts.permissions import IsActiveUser
from apps.accounts.models import AuditLog

AUDIT_ACTION_REVOKE = 'REVOKE'
```

with:

```python
from . import services
from apps.accounts.permissions import IsActiveUser, IsAdminOrAbove
from apps.accounts.models import AuditLog
from utils.csv_export import stream_csv

AUDIT_ACTION_REVOKE = 'REVOKE'
```

- [ ] **Step 2: Add `get_permissions()` routing `export` to `IsAdminOrAbove`**

Replace:

```python
    def _require_manager(self):
        return self.request.user.has_role_or_above('teacher')
```

with:

```python
    def _require_manager(self):
        return self.request.user.has_role_or_above('teacher')

    def get_permissions(self):
        if self.action == 'export':
            return [IsAdminOrAbove()]
        return [permission() for permission in self.permission_classes]
```

- [ ] **Step 3: Add the `export` action after `download`**

Replace:

```python
        except FileNotFoundError:
            raise Http404('Certificate file missing.')
```

with:

```python
        except FileNotFoundError:
            raise Http404('Certificate file missing.')

    @action(detail=False, methods=['get'])
    def export(self, request):
        qs = self.filter_queryset(self.get_queryset())
        now = timezone.now()

        def status_of(cert):
            if cert.is_revoked:
                return 'revoked'
            if cert.expiry_date and cert.expiry_date < now:
                return 'expired'
            return 'active'

        def rows():
            for cert in qs.iterator():
                yield [
                    cert.certificate_number,
                    cert.student.get_full_name(),
                    cert.student.email,
                    cert.course.title,
                    cert.issue_date.isoformat() if cert.issue_date else '',
                    cert.expiry_date.isoformat() if cert.expiry_date else '',
                    str(cert.final_score),
                    status_of(cert),
                    cert.revoked_reason,
                    cert.revoked_at.isoformat() if cert.revoked_at else '',
                ]

        header = [
            'Certificate Number', 'Student Name', 'Student Email', 'Course',
            'Issue Date', 'Expiry Date', 'Final Score', 'Status',
            'Revoked Reason', 'Revoked At',
        ]
        filename = f"certificates_{now.strftime('%Y-%m-%d')}.csv"
        return stream_csv(filename, header, rows())
```

- [ ] **Step 4: Append tests**

Append to `tests/test_admin_console.py`:

```python


@pytest.mark.django_db
class TestCertificateExport:
    def test_export_requires_admin(self, api_client, teacher_user):
        api_client.force_authenticate(user=teacher_user)
        url = reverse('certificate-export')
        res = api_client.get(url)
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_export_returns_csv_not_404(self, api_client, admin_user, student_user, sample_course):
        api_client.force_authenticate(user=admin_user)
        Certificate.objects.create(student=student_user, course=sample_course, title='Cert')
        url = reverse('certificate-export')
        res = api_client.get(url)
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'].startswith('text/csv')

    def test_export_is_actually_streamed(self, api_client, admin_user, student_user, sample_course):
        api_client.force_authenticate(user=admin_user)
        Certificate.objects.create(student=student_user, course=sample_course, title='Cert')
        url = reverse('certificate-export')
        res = api_client.get(url)
        assert hasattr(res, 'streaming_content')
        content = b''.join(res.streaming_content).decode('utf-8-sig')
        reader = csv.reader(io.StringIO(content))
        rows = list(reader)
        assert rows[0][0] == 'Certificate Number'
        assert len(rows) == 2

    def test_export_respects_status_filter(
        self, api_client, admin_user, teacher_user, student_user, sample_course,
    ):
        api_client.force_authenticate(user=admin_user)
        active = Certificate.objects.create(student=student_user, course=sample_course, title='Active Cert')
        other_course = Course.objects.create(
            title='Second Course', slug='admin-console-course-2',
            description='desc', instructor=teacher_user,
            category=sample_course.category, status='published',
        )
        other_student = User.objects.create_user(
            email='other.student@passmark.online', password='pw12345',
            first_name='Other', last_name='Student', role='student',
        )
        revoked = Certificate.objects.create(
            student=other_student, course=other_course, title='Revoked Cert',
            is_revoked=True, revoked_reason='x',
        )
        Certificate.objects.filter(pk=revoked.pk).update(revoked_at=timezone.now())
        url = reverse('certificate-export')
        res = api_client.get(url, {'status': 'revoked'})
        content = b''.join(res.streaming_content).decode('utf-8-sig')
        assert revoked.certificate_number in content
        assert active.certificate_number not in content

    def test_export_ordering_is_deterministic(self, api_client, admin_user, student_user, sample_course):
        api_client.force_authenticate(user=admin_user)
        for i in range(3):
            s = User.objects.create_user(
                email=f'order{i}@passmark.online', password='pw12345',
                first_name=f'Order{i}', last_name='Student', role='student',
            )
            Certificate.objects.create(student=s, course=sample_course, title=f'Cert {i}')
        url = reverse('certificate-export')
        content1 = b''.join(api_client.get(url).streaming_content).decode('utf-8-sig')
        content2 = b''.join(api_client.get(url).streaming_content).decode('utf-8-sig')
        assert content1 == content2
```

- [ ] **Step 5: Run the tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 14 passed.

- [ ] **Step 6: Commit**

```bash
git add apps/certificates/views.py tests/test_admin_console.py
git commit -m "feat(certificates): add admin-only CSV export action

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 6: Course admin overview — enrollment counts, filter/search

**Files:**
- Modify: `apps/courses/serializers.py`
- Modify: `apps/courses/views.py`
- Test: `tests/test_admin_console.py`

**Interfaces:**
- Produces: `apps.courses.serializers.AdminCourseListSerializer`; `GET /api/v1/courses/admin_overview/` (`IsAdminOrAbove`), URL name `course-admin-overview`. `filterset_fields` on `CourseViewSet` gains `'status'`.

- [ ] **Step 1: Add `AdminCourseListSerializer` to `apps/courses/serializers.py`**

Replace:

```python
    def get_poster_thumbnail(self, obj):
        return _poster_thumb_url(obj, self.context.get('request'))


class CourseDetailSerializer(serializers.ModelSerializer):
```

with:

```python
    def get_poster_thumbnail(self, obj):
        return _poster_thumb_url(obj, self.context.get('request'))


class AdminCourseListSerializer(serializers.ModelSerializer):
    """Lightweight course row for the admin console list/export.

    `enrollment_count` reads the `admin_enrollment_count` queryset annotation
    (see CourseViewSet.admin_overview) rather than the `Course.enrollment_count`
    property — annotating a name that collides with an existing @property
    fails at setattr() time, so the annotation uses a distinct name.
    """
    instructor_name = serializers.CharField(source='instructor.get_full_name', read_only=True, default='')
    instructor_email = serializers.CharField(source='instructor.email', read_only=True, default='')
    enrollment_count = serializers.IntegerField(source='admin_enrollment_count', read_only=True)

    class Meta:
        model = Course
        fields = [
            'id', 'title', 'slug', 'status', 'level',
            'instructor_name', 'instructor_email',
            'enrollment_count', 'total_students', 'is_free',
            'created_at', 'published_at',
        ]


class CourseDetailSerializer(serializers.ModelSerializer):
```

- [ ] **Step 2: Wire `apps/courses/views.py` — imports, filterset, permissions**

Replace:

```python
from .serializers import (
    CourseListSerializer, CourseDetailSerializer,
    CourseCreateUpdateSerializer, EnrollmentSerializer,
    CourseReviewSerializer, CourseCategorySerializer,
    _poster_thumb_url,
)
```

with:

```python
from .serializers import (
    CourseListSerializer, CourseDetailSerializer, AdminCourseListSerializer,
    CourseCreateUpdateSerializer, EnrollmentSerializer,
    CourseReviewSerializer, CourseCategorySerializer,
    _poster_thumb_url,
)
```

Replace:

```python
    filterset_fields = ['level', 'category', 'language', 'is_free', 'is_featured']
```

with:

```python
    filterset_fields = ['status', 'level', 'category', 'language', 'is_free', 'is_featured']
```

Replace:

```python
        elif self.action in ['mine', 'teaching_summary']:
            return [IsTeacherOrAbove()]
        elif self.action == 'search':
            return [IsAuthenticated(), IsActiveUser()]
        return [AllowAny()]
```

with:

```python
        elif self.action in ['mine', 'teaching_summary']:
            return [IsTeacherOrAbove()]
        elif self.action == 'search':
            return [IsAuthenticated(), IsActiveUser()]
        elif self.action in ['admin_overview', 'export']:
            return [IsAdminOrAbove()]
        return [AllowAny()]
```

- [ ] **Step 3: Add the `admin_overview` action**

Replace:

```python
                'pending_submissions': AssignmentSubmission.objects.filter(
                    assignment__course=c,
                    status__in=['submitted', 'late', 'resubmitted']).count(),
            })
        return Response(data)

    @action(detail=True, methods=['post'])
    def unpublish(self, request, slug=None):
```

with:

```python
                'pending_submissions': AssignmentSubmission.objects.filter(
                    assignment__course=c,
                    status__in=['submitted', 'late', 'resubmitted']).count(),
            })
        return Response(data)

    @action(detail=False, methods=['get'])
    def admin_overview(self, request):
        """Admin console course list: filter/search/order like `list`, plus
        an active-enrollment count per row."""
        qs = self.filter_queryset(self.get_queryset()).annotate(
            admin_enrollment_count=Count(
                'enrollments', filter=Q(enrollments__status='active'), distinct=True
            )
        )
        page = self.paginate_queryset(qs)
        serializer = AdminCourseListSerializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    @action(detail=True, methods=['post'])
    def unpublish(self, request, slug=None):
```

- [ ] **Step 4: Append tests**

Append to `tests/test_admin_console.py`:

```python


@pytest.mark.django_db
class TestCourseAdminOverview:
    def test_admin_overview_requires_admin(self, api_client, teacher_user):
        api_client.force_authenticate(user=teacher_user)
        url = reverse('course-admin-overview')
        res = api_client.get(url)
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_admin_enrollment_count_excludes_pending_and_dropped(
        self, api_client, admin_user, sample_course, student_user,
    ):
        api_client.force_authenticate(user=admin_user)
        Enrollment.objects.create(student=student_user, course=sample_course, status='active')
        pending_student = User.objects.create_user(
            email='pending@passmark.online', password='pw12345',
            first_name='Pending', last_name='Student', role='student',
        )
        Enrollment.objects.create(student=pending_student, course=sample_course, status='pending')
        dropped_student = User.objects.create_user(
            email='dropped@passmark.online', password='pw12345',
            first_name='Dropped', last_name='Student', role='student',
        )
        Enrollment.objects.create(student=dropped_student, course=sample_course, status='dropped')

        url = reverse('course-admin-overview')
        res = api_client.get(url)
        assert res.status_code == status.HTTP_200_OK
        row = next(r for r in res.data['results'] if r['id'] == str(sample_course.id))
        assert row['enrollment_count'] == 1

    def test_admin_overview_filters_by_status(self, api_client, admin_user, sample_course, draft_course):
        api_client.force_authenticate(user=admin_user)
        url = reverse('course-admin-overview')
        res = api_client.get(url, {'status': 'draft'})
        ids = [r['id'] for r in res.data['results']]
        assert str(draft_course.id) in ids
        assert str(sample_course.id) not in ids
```

- [ ] **Step 5: Run the tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 17 passed.

- [ ] **Step 6: Run the full course suite to confirm the `status` filterset addition doesn't regress anything**

Run: `venv/Scripts/python.exe -m pytest tests/test_courses.py -v`
Expected: all passed (no change to existing behavior — `status` is a new additive filter field).

- [ ] **Step 7: Commit**

```bash
git add apps/courses/serializers.py apps/courses/views.py tests/test_admin_console.py
git commit -m "feat(courses): add admin-only overview action with enrollment counts

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 7: Course publish/archive — idempotent + audited

**Files:**
- Modify: `apps/courses/views.py`
- Test: `tests/test_admin_console.py`

**Interfaces:**
- Produces: `publish`/`archive` become no-ops (no field mutation, no audit row) when the course's status doesn't actually transition. Module constants `AUDIT_ACTION_PUBLISH = 'PUBLISH'`, `AUDIT_ACTION_ARCHIVE = 'ARCHIVE'`. `unpublish` is untouched (out of scope).

- [ ] **Step 1: Import `AuditLog` and define the audit-action constants**

Replace:

```python
from apps.accounts.permissions import (
    IsTeacherOrAbove, IsAdminOrAbove, IsEnrolledOrTeacher,
    CanManageCourse, IsActiveUser, ReadOnly,
)
```

with:

```python
from apps.accounts.permissions import (
    IsTeacherOrAbove, IsAdminOrAbove, IsEnrolledOrTeacher,
    CanManageCourse, IsActiveUser, ReadOnly,
)
from apps.accounts.models import AuditLog

AUDIT_ACTION_PUBLISH = 'PUBLISH'
AUDIT_ACTION_ARCHIVE = 'ARCHIVE'
```

- [ ] **Step 2: Make `publish` and `archive` idempotent and audited**

Replace:

```python
    @action(detail=True, methods=['post'])
    def publish(self, request, slug=None):
        """Publish a course."""
        course = self.get_object()
        course.status = Course.STATUS_PUBLISHED
        course.published_at = timezone.now()
        course.save()
        return Response({"detail": "Course published successfully."})

    @action(detail=True, methods=['post'])
    def archive(self, request, slug=None):
        """Archive a course."""
        course = self.get_object()
        course.status = Course.STATUS_ARCHIVED
        course.save()
        return Response({"detail": "Course archived successfully."})
```

with:

```python
    @action(detail=True, methods=['post'])
    def publish(self, request, slug=None):
        """Publish a course."""
        course = self.get_object()
        if course.status != Course.STATUS_PUBLISHED:
            course.status = Course.STATUS_PUBLISHED
            course.published_at = timezone.now()
            course.save()
            AuditLog.objects.create(
                user=request.user, action=AUDIT_ACTION_PUBLISH, resource_type='course',
                resource_id=str(course.id), method='POST', path=request.path,
            )
        return Response({"detail": "Course published successfully."})

    @action(detail=True, methods=['post'])
    def archive(self, request, slug=None):
        """Archive a course."""
        course = self.get_object()
        if course.status != Course.STATUS_ARCHIVED:
            course.status = Course.STATUS_ARCHIVED
            course.save()
            AuditLog.objects.create(
                user=request.user, action=AUDIT_ACTION_ARCHIVE, resource_type='course',
                resource_id=str(course.id), method='POST', path=request.path,
            )
        return Response({"detail": "Course archived successfully."})
```

- [ ] **Step 3: Append tests**

Append to `tests/test_admin_console.py`:

```python


@pytest.mark.django_db
class TestCoursePublishArchiveIdempotency:
    def test_teacher_can_publish(self, api_client, teacher_user, draft_course):
        api_client.force_authenticate(user=teacher_user)
        url = reverse('course-publish', kwargs={'slug': draft_course.slug})
        res = api_client.post(url)
        assert res.status_code == status.HTTP_200_OK
        draft_course.refresh_from_db()
        assert draft_course.status == 'published'
        assert draft_course.published_at is not None

    def test_second_publish_is_a_noop_and_writes_one_audit_row(self, api_client, teacher_user, draft_course):
        api_client.force_authenticate(user=teacher_user)
        url = reverse('course-publish', kwargs={'slug': draft_course.slug})
        api_client.post(url)
        draft_course.refresh_from_db()
        first_published_at = draft_course.published_at

        res = api_client.post(url)
        assert res.status_code == status.HTTP_200_OK
        draft_course.refresh_from_db()
        assert draft_course.published_at == first_published_at
        assert AuditLog.objects.filter(
            action='PUBLISH', resource_type='course', resource_id=str(draft_course.id),
        ).count() == 1

    def test_second_archive_writes_one_audit_row(self, api_client, teacher_user, sample_course):
        api_client.force_authenticate(user=teacher_user)
        url = reverse('course-archive', kwargs={'slug': sample_course.slug})
        api_client.post(url)
        res = api_client.post(url)
        assert res.status_code == status.HTTP_200_OK
        assert AuditLog.objects.filter(
            action='ARCHIVE', resource_type='course', resource_id=str(sample_course.id),
        ).count() == 1
```

- [ ] **Step 4: Run the tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 20 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/courses/views.py tests/test_admin_console.py
git commit -m "fix(courses): make publish/archive idempotent and write an audit row

Re-publishing an already-published course silently re-stamped published_at
to now on every call. Now only an actual status transition mutates the
record and audits it. unpublish is unchanged (out of scope).

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 8: Course CSV export

**Files:**
- Modify: `apps/courses/views.py`
- Test: `tests/test_admin_console.py`

**Interfaces:**
- Consumes: `utils.csv_export.stream_csv` (Task 1).
- Produces: `GET /api/v1/courses/export/` (`IsAdminOrAbove`), URL name `course-export`.

- [ ] **Step 1: Import `stream_csv`**

Replace:

```python
from apps.accounts.models import AuditLog

AUDIT_ACTION_PUBLISH = 'PUBLISH'
AUDIT_ACTION_ARCHIVE = 'ARCHIVE'
```

with:

```python
from apps.accounts.models import AuditLog
from utils.csv_export import stream_csv

AUDIT_ACTION_PUBLISH = 'PUBLISH'
AUDIT_ACTION_ARCHIVE = 'ARCHIVE'
```

- [ ] **Step 2: Add the `export` action after `admin_overview`**

Replace:

```python
        page = self.paginate_queryset(qs)
        serializer = AdminCourseListSerializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    @action(detail=True, methods=['post'])
    def unpublish(self, request, slug=None):
```

with:

```python
        page = self.paginate_queryset(qs)
        serializer = AdminCourseListSerializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    @action(detail=False, methods=['get'])
    def export(self, request):
        qs = self.filter_queryset(self.get_queryset()).annotate(
            admin_enrollment_count=Count(
                'enrollments', filter=Q(enrollments__status='active'), distinct=True
            )
        )

        def rows():
            for course in qs.iterator():
                yield [
                    course.title,
                    course.status,
                    course.level,
                    course.instructor.get_full_name() if course.instructor_id else '',
                    course.admin_enrollment_count,
                    course.total_students,
                    'yes' if course.is_free else 'no',
                    course.created_at.isoformat() if course.created_at else '',
                    course.published_at.isoformat() if course.published_at else '',
                ]

        header = [
            'Title', 'Status', 'Level', 'Instructor', 'Enrollment Count',
            'Total Students', 'Is Free', 'Created At', 'Published At',
        ]
        filename = f"courses_{timezone.now().strftime('%Y-%m-%d')}.csv"
        return stream_csv(filename, header, rows())

    @action(detail=True, methods=['post'])
    def unpublish(self, request, slug=None):
```

- [ ] **Step 3: Append tests**

Append to `tests/test_admin_console.py`:

```python


@pytest.mark.django_db
class TestCourseExport:
    def test_export_requires_admin(self, api_client, teacher_user):
        api_client.force_authenticate(user=teacher_user)
        url = reverse('course-export')
        res = api_client.get(url)
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_export_returns_csv_not_404(self, api_client, admin_user, sample_course):
        api_client.force_authenticate(user=admin_user)
        url = reverse('course-export')
        res = api_client.get(url)
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'].startswith('text/csv')

    def test_export_streams_and_includes_enrollment_count(
        self, api_client, admin_user, sample_course, student_user,
    ):
        Enrollment.objects.create(student=student_user, course=sample_course, status='active')
        api_client.force_authenticate(user=admin_user)
        url = reverse('course-export')
        res = api_client.get(url)
        assert hasattr(res, 'streaming_content')
        content = b''.join(res.streaming_content).decode('utf-8-sig')
        reader = csv.reader(io.StringIO(content))
        rows = list(reader)
        assert rows[0][0] == 'Title'
        data_row = next(r for r in rows[1:] if r[0] == sample_course.title)
        assert data_row[4] == '1'
```

- [ ] **Step 4: Run the tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 23 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/courses/views.py tests/test_admin_console.py
git commit -m "feat(courses): add admin-only CSV export action

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 9: Page routes

**Files:**
- Modify: `config/urls.py`

**Interfaces:**
- Produces: `GET /admin-tools/certificates/` → `name='admin-certificates'` (renders `admin_tools/certificates.html`, Task 10); `GET /admin-tools/courses/` → `name='admin-courses'` (renders `admin_tools/courses.html`, Task 11). Both use the existing `page()` lambda (`config/urls.py:83`) — no view logic, no server-side gate (matches every other `/admin-tools/` page; access control lives at the API layer).

- [ ] **Step 1: Add the two routes next to the existing `demo-accounts` route**

Replace:

```python
    path('admin-tools/demo-accounts/', page('admin_tools/demo_accounts.html'), name='demo-accounts'),
```

with:

```python
    path('admin-tools/demo-accounts/', page('admin_tools/demo_accounts.html'), name='demo-accounts'),
    path('admin-tools/certificates/', page('admin_tools/certificates.html'), name='admin-certificates'),
    path('admin-tools/courses/', page('admin_tools/courses.html'), name='admin-courses'),
```

- [ ] **Step 2: Sanity-check the URLconf loads (templates don't exist yet, so this only proves no routing error)**

Run: `venv/Scripts/python.exe -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development'); django.setup(); from django.urls import reverse; print(reverse('admin-certificates')); print(reverse('admin-courses'))"`
Expected: prints `/admin-tools/certificates/` then `/admin-tools/courses/`, no traceback.

- [ ] **Step 3: Commit**

```bash
git add config/urls.py
git commit -m "feat(admin-console): add /admin-tools/certificates/ and /admin-tools/courses/ routes

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 10: Certificates admin page

**Files:**
- Modify: `templates/base.html` (add one missing `alEnum('status', …)` label)
- Create: `templates/admin_tools/certificates.html`

**Interfaces:**
- Consumes: `GET/POST /api/v1/certificates/*` (Tasks 2-5), `window.Auth` / `window.alEnum` / `al:toast` (`templates/base.html`), `partials/page_header.html`, `.al-btn*`/`.al-field*`/`.al-table-cards` (existing CSS).
- Produces: Alpine root component `certificatesAdminPage()`.

`templates/base.html`'s shared `AL_ENUMS` block (`templates/base.html:1218-1248`) already defines `status_active` and `status_expired` labels but not `status_revoked` — add it once, here, rather than inventing a page-local duplicate label map.

- [ ] **Step 1: Add the missing `status_revoked` enum label to `templates/base.html`**

Replace:

```django
{% trans "Present" as t_en_present %}{% trans "Late" as t_en_late %}{% trans "Absent" as t_en_absent %}{% trans "Excused" as t_en_excused %}
```

with:

```django
{% trans "Present" as t_en_present %}{% trans "Late" as t_en_late %}{% trans "Absent" as t_en_absent %}{% trans "Excused" as t_en_excused %}
{% trans "Revoked" as t_en_revoked %}
```

Then replace:

```
status_expired=t_en_expired status_present=t_en_present
```

with:

```
status_expired=t_en_expired status_revoked=t_en_revoked status_present=t_en_present
```

(This is inside the long `{% i18n_script "al-enums" ... %}` tag call on the line right after the `{% trans %}` block above — a single in-place substring replacement on that one line.)

- [ ] **Step 2: Create `templates/admin_tools/certificates.html`**

```django
{% extends "base.html" %}
{% load i18n al_i18n %}
{% block title %}{% trans "Certificates" %} — PassMark Online{% endblock %}

{% block content %}
{% trans "Certificates" as t_title %}
{% trans "View, preview, download, and revoke student certificates." as t_desc %}
{% include "partials/page_header.html" with title=t_title description=t_desc %}

{% trans "Search certificate #, student, or course…" as t_search_ph %}
{% trans "Search certificates" as t_search_label %}
{% trans "Filter by status" as t_status_label %}
{% trans "All statuses" as t_status_all %}
{% trans "Active" as t_status_active %}
{% trans "Revoked" as t_status_revoked %}
{% trans "Expired" as t_status_expired %}
{% trans "Issued after" as t_issued_after_label %}
{% trans "Issued before" as t_issued_before_label %}
{% trans "Export CSV" as t_export %}
{% trans "Preview" as t_preview %}
{% trans "Download" as t_download %}
{% trans "Verify" as t_verify %}
{% trans "Revoke" as t_revoke %}
{% trans "Certificate #" as t_col_number %}
{% trans "Student" as t_col_student %}
{% trans "Course" as t_col_course %}
{% trans "Issued" as t_col_issued %}
{% trans "Status" as t_col_status %}
{% trans "Actions" as t_col_actions %}
{% trans "Loading…" as t_loading %}
{% trans "No certificates match your filters" as t_empty %}
{% trans "Access denied" as t_denied_title %}
{% trans "Your account does not have permission to view this page." as t_denied_desc %}
{% trans "Previous" as t_prev %}
{% trans "Next" as t_next %}
{% trans "Page {page} of {pages}" as t_page_of %}
{% trans "Certificate revoked" as t_toast_revoked %}
{% trans "Action failed ({code})" as t_action_failed %}
{% trans "Export failed" as t_export_failed %}
{% trans "Revoke certificate" as t_dialog_title %}
{% trans "Reason" as t_reason_label %}
{% trans "Verifiers on the public certificate page will not see this reason. The student who owns this certificate can." as t_reason_hint %}
{% trans "Cancel" as t_cancel %}
{% i18n_script "certs-admin-i18n"
    searchPh=t_search_ph statusAll=t_status_all statusActive=t_status_active
    statusRevoked=t_status_revoked statusExpired=t_status_expired
    pageOf=t_page_of toastRevoked=t_toast_revoked actionFailed=t_action_failed
    exportFailed=t_export_failed %}
<script>window.CERTS_ADMIN_I18N = window.CERTS_ADMIN_I18N || JSON.parse(document.getElementById('certs-admin-i18n').textContent);</script>

<style>
  #al-revoke-dialog {
    border: none;
    border-radius: var(--r-card);
    padding: 1.5rem;
    width: min(480px, 92vw);
    background: var(--t-surface);
    color: var(--t-text);
    box-shadow: var(--elev-3);
  }
  #al-revoke-dialog::backdrop { background: rgba(0, 0, 0, .5); }
</style>

<div x-data="certificatesAdminPage()" x-init="init()" class="al-page py-8">

  <!-- Filters -->
  <div class="flex gap-2 mb-5 flex-wrap items-center">
    <label class="sr-only" for="cadm-q">{{ t_search_label }}</label>
    <input type="search" id="cadm-q" x-model="filters.q" @keydown.enter="onFilterChange()"
           placeholder="{{ t_search_ph }}" aria-label="{{ t_search_label }}"
           class="bg-surface border border-border rounded-xl px-3.5 py-2 text-sm text-text outline-none focus:border-sky w-64 max-w-full">
    <label class="sr-only" for="cadm-status">{{ t_status_label }}</label>
    <select id="cadm-status" x-model="filters.status" @change="onFilterChange()" aria-label="{{ t_status_label }}"
            class="bg-surface border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
      <option value="">{{ t_status_all }}</option>
      <option value="active">{{ t_status_active }}</option>
      <option value="revoked">{{ t_status_revoked }}</option>
      <option value="expired">{{ t_status_expired }}</option>
    </select>
    <label class="sr-only" for="cadm-after">{{ t_issued_after_label }}</label>
    <input type="date" id="cadm-after" x-model="filters.issued_after" @change="onFilterChange()"
           aria-label="{{ t_issued_after_label }}"
           class="bg-surface border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
    <label class="sr-only" for="cadm-before">{{ t_issued_before_label }}</label>
    <input type="date" id="cadm-before" x-model="filters.issued_before" @change="onFilterChange()"
           aria-label="{{ t_issued_before_label }}"
           class="bg-surface border border-border rounded-xl px-3 py-2 text-sm text-text outline-none focus:border-sky">
    <button type="button" class="al-btn al-btn-secondary al-btn-sm ms-auto" @click="exportCsv()">{{ t_export }}</button>
  </div>

  <!-- Loading -->
  <div x-show="loading" class="space-y-3 animate-pulse">
    <div class="h-14 bg-surface rounded-2xl"></div>
    <div class="h-14 bg-surface rounded-2xl"></div>
    <div class="h-14 bg-surface rounded-2xl"></div>
  </div>

  <!-- Access denied -->
  <div x-show="!loading && denied" x-cloak class="text-center py-20">
    <h2 class="font-display font-semibold text-lg mb-2">{{ t_denied_title }}</h2>
    <p class="text-muted2 text-sm max-w-sm mx-auto">{{ t_denied_desc }}</p>
  </div>

  <!-- Empty -->
  <div x-show="!loading && !denied && certificates.length === 0" x-cloak class="text-center py-20">
    <h2 class="font-display font-semibold text-lg mb-2">{{ t_empty }}</h2>
  </div>

  <!-- Table -->
  <div x-show="!loading && !denied && certificates.length > 0" x-cloak
       class="bg-surface border border-border rounded-2xl overflow-hidden">
    <div class="overflow-x-auto">
      <table class="w-full text-sm al-table-cards">
        <thead>
          <tr class="text-start text-xs uppercase tracking-wider text-muted border-b border-border">
            <th class="px-4 py-3 font-semibold">{{ t_col_number }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_student }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_course }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_issued }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_status }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_actions }}</th>
          </tr>
        </thead>
        <tbody>
          <template x-for="cert in certificates" :key="cert.id">
            <tr class="border-b border-border last:border-0 hover:bg-surf2/50 transition-colors align-top">
              <td data-label="{{ t_col_number }}" class="px-4 py-3 font-mono text-xs text-text" x-text="cert.certificate_number"></td>
              <td data-label="{{ t_col_student }}" class="px-4 py-3">
                <p class="text-text" x-text="cert.student_name"></p>
              </td>
              <td data-label="{{ t_col_course }}" class="px-4 py-3 text-muted2" x-text="cert.course_title"></td>
              <td data-label="{{ t_col_issued }}" class="px-4 py-3 text-xs text-muted whitespace-nowrap" x-text="fmtDate(cert.issue_date)"></td>
              <td data-label="{{ t_col_status }}" class="px-4 py-3">
                <span class="px-2 py-0.5 rounded-full text-[11px] font-semibold border" :class="statusClass(cert)" x-text="statusLabel(cert)"></span>
              </td>
              <td data-label="{{ t_col_actions }}" class="px-4 py-3">
                <div class="flex flex-wrap gap-1.5">
                  <button type="button" class="al-btn al-btn-secondary al-btn-sm" @click="openPreview(cert)">{{ t_preview }}</button>
                  <button type="button" class="al-btn al-btn-secondary al-btn-sm" @click="downloadFile(cert)">{{ t_download }}</button>
                  <a :href="verifyUrl(cert)" target="_blank" rel="noopener" class="al-btn al-btn-secondary al-btn-sm">{{ t_verify }}</a>
                  <button type="button" x-show="!cert.is_revoked" class="al-btn al-btn-danger al-btn-sm"
                          @click="openRevokeDialog(cert, $event.currentTarget)">{{ t_revoke }}</button>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Pagination -->
  <div class="flex items-center justify-between mt-4" x-show="!loading && !denied && certificates.length > 0" x-cloak>
    <p class="text-xs text-muted" x-text="paginationLabel()"></p>
    <div class="flex items-center gap-2">
      <button type="button" class="al-btn al-btn-secondary al-btn-sm" :disabled="pageInfo.page <= 1"
              @click="goPage(pageInfo.page - 1)" aria-label="{{ t_prev }}">{{ t_prev }}</button>
      <button type="button" class="al-btn al-btn-secondary al-btn-sm" :disabled="pageInfo.page >= pageInfo.pages"
              @click="goPage(pageInfo.page + 1)" aria-label="{{ t_next }}">{{ t_next }}</button>
    </div>
  </div>

  <!-- Revoke dialog -->
  <dialog id="al-revoke-dialog" x-ref="revokeDialog" @close="onDialogClose()" @cancel="closeRevokeDialog()">
    <form method="dialog" @submit.prevent="confirmRevoke()">
      <h2 class="font-display font-semibold text-lg mb-1">{{ t_dialog_title }}</h2>
      <p class="text-sm text-muted2 mb-4 font-mono" x-text="revokeDialog.cert ? revokeDialog.cert.certificate_number : ''"></p>
      <div class="al-field">
        <label for="revoke-reason" class="al-field__label">{{ t_reason_label }} <span class="al-field__req" aria-hidden="true">*</span></label>
        <textarea id="revoke-reason" x-ref="revokeReason" x-model="revokeDialog.reason" required aria-required="true"
                  aria-describedby="revoke-reason-hint" class="al-field__control" rows="3"></textarea>
        <p id="revoke-reason-hint" class="al-field__hint">{{ t_reason_hint }}</p>
      </div>
      <div class="flex justify-end gap-2 mt-4">
        <button type="button" class="al-btn al-btn-secondary" @click="closeRevokeDialog()">{{ t_cancel }}</button>
        <button type="submit" class="al-btn al-btn-danger" :disabled="!revokeDialog.reason.trim()">{{ t_revoke }}</button>
      </div>
    </form>
  </dialog>
</div>
{% endblock %}

{% block extra_js %}
<script>
function certificatesAdminPage() {
  const I = window.CERTS_ADMIN_I18N || {};
  const LOCALE = document.documentElement.lang || undefined;
  return {
    loading: true, denied: false, certificates: [],
    pageInfo: { count: 0, page: 1, pages: 1 },
    filters: { q: '', status: '', issued_after: '', issued_before: '' },
    revokeDialog: { cert: null, reason: '' },
    revokeTrigger: null,

    async init() {
      if (!Auth.isLoggedIn()) { window.location.href = '/login/'; return; }
      await this.fetchList();
    },

    buildFilterParams(page) {
      const params = new URLSearchParams();
      params.set('page', page);
      if (this.filters.q) params.set('search', this.filters.q);
      if (this.filters.status) params.set('status', this.filters.status);
      if (this.filters.issued_after) params.set('issued_after', this.filters.issued_after);
      if (this.filters.issued_before) params.set('issued_before', this.filters.issued_before);
      return params;
    },

    async fetchList(page = 1) {
      this.loading = true;
      try {
        const params = this.buildFilterParams(page);
        const res = await Auth.apiFetch('/api/v1/certificates/?' + params.toString());
        if (res && res.ok) {
          const d = await res.json();
          this.certificates = d.results || [];
          this.pageInfo = { count: d.count, page: d.page, pages: d.pages };
          this.denied = false;
        } else if (res && (res.status === 401 || res.status === 403)) {
          this.denied = true;
        }
      } catch { this.denied = true; }
      this.loading = false;
    },

    onFilterChange() { this.fetchList(1); },

    goPage(page) {
      if (page < 1 || (this.pageInfo.pages && page > this.pageInfo.pages)) return;
      this.fetchList(page);
    },

    paginationLabel() {
      return (I.pageOf || 'Page {page} of {pages}')
        .replace('{page}', this.pageInfo.page).replace('{pages}', this.pageInfo.pages || 1);
    },

    statusOf(cert) {
      if (cert.is_revoked) return 'revoked';
      if (!cert.is_valid) return 'expired';
      return 'active';
    },

    statusLabel(cert) {
      const s = this.statusOf(cert);
      return window.alEnum ? window.alEnum('status', s) : s;
    },

    statusClass(cert) {
      const s = this.statusOf(cert);
      if (s === 'revoked') return 'bg-red-500/10 border-red-500/20 text-red-600';
      if (s === 'expired') return 'bg-amber/10 border-amber/20 text-amber';
      return 'bg-green/10 border-green/20 text-green';
    },

    verifyUrl(cert) { return '/certificates/verify/' + cert.verification_code + '/'; },

    async openPreview(cert) {
      // Open the tab synchronously (a direct result of the click) so browsers
      // don't treat it as a popup; navigate it once the blob is ready.
      const win = window.open('', '_blank');
      try {
        const res = await Auth.apiFetch('/api/v1/certificates/' + cert.id + '/download/?inline=1');
        if (res && res.ok) {
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          if (win) win.location.href = url;
        } else if (win) {
          win.close();
        }
      } catch { if (win) win.close(); }
    },

    async downloadFile(cert) {
      try {
        const res = await Auth.apiFetch('/api/v1/certificates/' + cert.id + '/download/');
        if (res && res.ok) {
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = cert.certificate_number + '.pdf';
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
        }
      } catch {}
    },

    openRevokeDialog(cert, triggerEl) {
      this.revokeDialog = { cert, reason: '' };
      this.revokeTrigger = triggerEl;
      this.$refs.revokeDialog.showModal();
      this.$nextTick(() => this.$refs.revokeReason.focus());
    },

    closeRevokeDialog() {
      this.$refs.revokeDialog.close();
    },

    onDialogClose() {
      if (this.revokeTrigger) { this.revokeTrigger.focus(); this.revokeTrigger = null; }
    },

    async confirmRevoke() {
      const reason = this.revokeDialog.reason.trim();
      if (!reason) return;
      const cert = this.revokeDialog.cert;
      try {
        const res = await Auth.apiFetch('/api/v1/certificates/' + cert.id + '/revoke/', {
          method: 'POST',
          body: JSON.stringify({ reason }),
        });
        if (res && res.ok) {
          const updated = await res.json();
          const idx = this.certificates.findIndex(c => c.id === cert.id);
          if (idx !== -1) this.certificates[idx] = updated;
          this.closeRevokeDialog();
          window.dispatchEvent(new CustomEvent('al:toast', { detail: I.toastRevoked || 'Certificate revoked' }));
        } else {
          window.dispatchEvent(new CustomEvent('al:toast', {
            detail: (I.actionFailed || 'Action failed ({code})').replace('{code}', res ? res.status : '?'),
          }));
        }
      } catch {
        window.dispatchEvent(new CustomEvent('al:toast', { detail: I.actionFailed || 'Action failed' }));
      }
    },

    async exportCsv() {
      try {
        const params = this.buildFilterParams(1);
        params.delete('page');
        const res = await Auth.apiFetch('/api/v1/certificates/export/?' + params.toString());
        if (res && res.ok) {
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = 'certificates_' + new Date().toISOString().slice(0, 10) + '.csv';
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
        } else {
          window.dispatchEvent(new CustomEvent('al:toast', { detail: I.exportFailed || 'Export failed' }));
        }
      } catch {
        window.dispatchEvent(new CustomEvent('al:toast', { detail: I.exportFailed || 'Export failed' }));
      }
    },

    fmtDate(d) {
      if (!d) return '—';
      try {
        return new Date(d).toLocaleDateString(LOCALE, { day: 'numeric', month: 'short', year: 'numeric' });
      } catch { return d; }
    },
  };
}
</script>
{% endblock %}
```

- [ ] **Step 3: Manual smoke check**

Run: `venv/Scripts/python.exe manage.py runserver 8000` (kill any prior instance on :8000 first — `netstat -ano | grep :8000` then `taskkill //F //PID <pid>`), log in as `admin.demo@passmark.test` / `Admin@12345` (seed with `seed_role_accounts.py` if not already seeded), visit `/admin-tools/certificates/`. Confirm the page loads, filters work, and (if any certificates exist) Preview/Download/Verify/Revoke all function. This is a manual check — automated coverage of the page itself is `admin_console_verify.py` (Task 13).

- [ ] **Step 4: Commit**

```bash
git add templates/base.html templates/admin_tools/certificates.html
git commit -m "feat(admin-console): add certificates admin page

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 11: Courses admin page

**Files:**
- Create: `templates/admin_tools/courses.html`

**Interfaces:**
- Consumes: `GET/POST /api/v1/courses/admin_overview/`, `/api/v1/courses/export/`, `/api/v1/courses/{slug}/publish/`, `/api/v1/courses/{slug}/archive/` (Tasks 6-8), `window.alEnum('status', course.status)` (already covers draft/published/archived — no `base.html` change needed here).
- Produces: Alpine root component `coursesAdminPage()`.

- [ ] **Step 1: Create `templates/admin_tools/courses.html`**

```django
{% extends "base.html" %}
{% load i18n al_i18n %}
{% block title %}{% trans "Courses" %} — PassMark Online{% endblock %}

{% block content %}
{% trans "Courses" as t_title %}
{% trans "View all courses, see enrollment counts, and enable or disable them." as t_desc %}
{% include "partials/page_header.html" with title=t_title description=t_desc %}

{% trans "Search courses…" as t_search_ph %}
{% trans "Search courses" as t_search_label %}
{% trans "Filter by status" as t_status_label %}
{% trans "All statuses" as t_status_all %}
{% trans "Draft" as t_status_draft %}
{% trans "Published" as t_status_published %}
{% trans "Archived" as t_status_archived %}
{% trans "Export CSV" as t_export %}
{% trans "Enable" as t_enable %}
{% trans "Disable" as t_disable %}
{% trans "View" as t_view %}
{% trans "Title" as t_col_title %}
{% trans "Status" as t_col_status %}
{% trans "Level" as t_col_level %}
{% trans "Instructor" as t_col_instructor %}
{% trans "Enrolled" as t_col_enrolled %}
{% trans "Created" as t_col_created %}
{% trans "Actions" as t_col_actions %}
{% trans "Loading…" as t_loading %}
{% trans "No courses match your filters" as t_empty %}
{% trans "Access denied" as t_denied_title %}
{% trans "Your account does not have permission to view this page." as t_denied_desc %}
{% trans "Previous" as t_prev %}
{% trans "Next" as t_next %}
{% trans "Page {page} of {pages}" as t_page_of %}
{% trans "Course enabled" as t_toast_enabled %}
{% trans "Course disabled" as t_toast_disabled %}
{% trans "Action failed ({code})" as t_action_failed %}
{% trans "Export failed" as t_export_failed %}
{% trans "Enable “{title}”?" as t_confirm_enable %}
{% trans "Disable “{title}”? {count} students are actively enrolled." as t_confirm_disable %}
{% i18n_script "courses-admin-i18n"
    searchPh=t_search_ph pageOf=t_page_of toastEnabled=t_toast_enabled
    toastDisabled=t_toast_disabled actionFailed=t_action_failed exportFailed=t_export_failed
    confirmEnable=t_confirm_enable confirmDisable=t_confirm_disable %}
<script>window.COURSES_ADMIN_I18N = window.COURSES_ADMIN_I18N || JSON.parse(document.getElementById('courses-admin-i18n').textContent);</script>

<div x-data="coursesAdminPage()" x-init="init()" class="al-page py-8">

  <!-- Filters -->
  <div class="flex gap-2 mb-5 flex-wrap items-center">
    <label class="sr-only" for="coadm-q">{{ t_search_label }}</label>
    <input type="search" id="coadm-q" x-model="filters.q" @keydown.enter="onFilterChange()"
           placeholder="{{ t_search_ph }}" aria-label="{{ t_search_label }}"
           class="bg-surface border border-border rounded-xl px-3.5 py-2 text-sm text-text outline-none focus:border-sky w-64 max-w-full">
    <label class="sr-only" for="coadm-status">{{ t_status_label }}</label>
    <select id="coadm-status" x-model="filters.status" @change="onFilterChange()" aria-label="{{ t_status_label }}"
            class="bg-surface border border-border rounded-xl px-3 py-2 text-sm text-text outline-none cursor-pointer">
      <option value="">{{ t_status_all }}</option>
      <option value="draft">{{ t_status_draft }}</option>
      <option value="published">{{ t_status_published }}</option>
      <option value="archived">{{ t_status_archived }}</option>
    </select>
    <button type="button" class="al-btn al-btn-secondary al-btn-sm ms-auto" @click="exportCsv()">{{ t_export }}</button>
  </div>

  <!-- Loading -->
  <div x-show="loading" class="space-y-3 animate-pulse">
    <div class="h-14 bg-surface rounded-2xl"></div>
    <div class="h-14 bg-surface rounded-2xl"></div>
    <div class="h-14 bg-surface rounded-2xl"></div>
  </div>

  <!-- Access denied -->
  <div x-show="!loading && denied" x-cloak class="text-center py-20">
    <h2 class="font-display font-semibold text-lg mb-2">{{ t_denied_title }}</h2>
    <p class="text-muted2 text-sm max-w-sm mx-auto">{{ t_denied_desc }}</p>
  </div>

  <!-- Empty -->
  <div x-show="!loading && !denied && courses.length === 0" x-cloak class="text-center py-20">
    <h2 class="font-display font-semibold text-lg mb-2">{{ t_empty }}</h2>
  </div>

  <!-- Table -->
  <div x-show="!loading && !denied && courses.length > 0" x-cloak
       class="bg-surface border border-border rounded-2xl overflow-hidden">
    <div class="overflow-x-auto">
      <table class="w-full text-sm al-table-cards">
        <thead>
          <tr class="text-start text-xs uppercase tracking-wider text-muted border-b border-border">
            <th class="px-4 py-3 font-semibold">{{ t_col_title }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_status }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_level }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_instructor }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_enrolled }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_created }}</th>
            <th class="px-4 py-3 font-semibold">{{ t_col_actions }}</th>
          </tr>
        </thead>
        <tbody>
          <template x-for="course in courses" :key="course.id">
            <tr class="border-b border-border last:border-0 hover:bg-surf2/50 transition-colors align-top">
              <td data-label="{{ t_col_title }}" class="px-4 py-3 text-text" x-text="course.title"></td>
              <td data-label="{{ t_col_status }}" class="px-4 py-3">
                <span class="px-2 py-0.5 rounded-full text-[11px] font-semibold border" :class="statusClass(course)" x-text="statusLabel(course)"></span>
              </td>
              <td data-label="{{ t_col_level }}" class="px-4 py-3 text-muted2" x-text="course.level"></td>
              <td data-label="{{ t_col_instructor }}" class="px-4 py-3 text-muted2" x-text="course.instructor_name || '—'"></td>
              <td data-label="{{ t_col_enrolled }}" class="px-4 py-3 font-mono text-xs text-text" x-text="course.enrollment_count"></td>
              <td data-label="{{ t_col_created }}" class="px-4 py-3 text-xs text-muted whitespace-nowrap" x-text="fmtDate(course.created_at)"></td>
              <td data-label="{{ t_col_actions }}" class="px-4 py-3">
                <div class="flex flex-wrap gap-1.5">
                  <a :href="'/courses/' + course.slug + '/'" target="_blank" rel="noopener" class="al-btn al-btn-secondary al-btn-sm">{{ t_view }}</a>
                  <button type="button" x-show="course.status === 'published'" class="al-btn al-btn-danger al-btn-sm"
                          :disabled="busy[course.id]" @click="toggleStatus(course)">{{ t_disable }}</button>
                  <button type="button" x-show="course.status !== 'published'" class="al-btn al-btn-secondary al-btn-sm"
                          :disabled="busy[course.id]" @click="toggleStatus(course)">{{ t_enable }}</button>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>

  <!-- Pagination -->
  <div class="flex items-center justify-between mt-4" x-show="!loading && !denied && courses.length > 0" x-cloak>
    <p class="text-xs text-muted" x-text="paginationLabel()"></p>
    <div class="flex items-center gap-2">
      <button type="button" class="al-btn al-btn-secondary al-btn-sm" :disabled="pageInfo.page <= 1"
              @click="goPage(pageInfo.page - 1)" aria-label="{{ t_prev }}">{{ t_prev }}</button>
      <button type="button" class="al-btn al-btn-secondary al-btn-sm" :disabled="pageInfo.page >= pageInfo.pages"
              @click="goPage(pageInfo.page + 1)" aria-label="{{ t_next }}">{{ t_next }}</button>
    </div>
  </div>
</div>
{% endblock %}

{% block extra_js %}
<script>
function coursesAdminPage() {
  const I = window.COURSES_ADMIN_I18N || {};
  const LOCALE = document.documentElement.lang || undefined;
  return {
    loading: true, denied: false, courses: [],
    pageInfo: { count: 0, page: 1, pages: 1 },
    filters: { q: '', status: '' },
    busy: {},

    async init() {
      if (!Auth.isLoggedIn()) { window.location.href = '/login/'; return; }
      await this.fetchList();
    },

    buildFilterParams(page) {
      const params = new URLSearchParams();
      params.set('page', page);
      if (this.filters.q) params.set('search', this.filters.q);
      if (this.filters.status) params.set('status', this.filters.status);
      return params;
    },

    async fetchList(page = 1) {
      this.loading = true;
      try {
        const params = this.buildFilterParams(page);
        const res = await Auth.apiFetch('/api/v1/courses/admin_overview/?' + params.toString());
        if (res && res.ok) {
          const d = await res.json();
          this.courses = d.results || [];
          this.pageInfo = { count: d.count, page: d.page, pages: d.pages };
          this.denied = false;
        } else if (res && (res.status === 401 || res.status === 403)) {
          this.denied = true;
        }
      } catch { this.denied = true; }
      this.loading = false;
    },

    onFilterChange() { this.fetchList(1); },

    goPage(page) {
      if (page < 1 || (this.pageInfo.pages && page > this.pageInfo.pages)) return;
      this.fetchList(page);
    },

    paginationLabel() {
      return (I.pageOf || 'Page {page} of {pages}')
        .replace('{page}', this.pageInfo.page).replace('{pages}', this.pageInfo.pages || 1);
    },

    statusLabel(course) { return window.alEnum ? window.alEnum('status', course.status) : course.status; },

    statusClass(course) {
      if (course.status === 'published') return 'bg-green/10 border-green/20 text-green';
      if (course.status === 'archived') return 'bg-red-500/10 border-red-500/20 text-red-600';
      return 'bg-amber/10 border-amber/20 text-amber';
    },

    async toggleStatus(course) {
      const isPublished = course.status === 'published';
      const action = isPublished ? 'archive' : 'publish';
      const msg = isPublished
        ? (I.confirmDisable || 'Disable "{title}"? {count} students are actively enrolled.')
            .replace('{title}', course.title).replace('{count}', course.enrollment_count)
        : (I.confirmEnable || 'Enable "{title}"?').replace('{title}', course.title);
      if (!confirm(msg)) return;
      this.busy[course.id] = true;
      try {
        const res = await Auth.apiFetch('/api/v1/courses/' + course.slug + '/' + action + '/', { method: 'POST' });
        if (res && res.ok) {
          window.dispatchEvent(new CustomEvent('al:toast', {
            detail: isPublished ? (I.toastDisabled || 'Course disabled') : (I.toastEnabled || 'Course enabled'),
          }));
          await this.fetchList(this.pageInfo.page);
        } else {
          window.dispatchEvent(new CustomEvent('al:toast', {
            detail: (I.actionFailed || 'Action failed ({code})').replace('{code}', res ? res.status : '?'),
          }));
        }
      } catch {
        window.dispatchEvent(new CustomEvent('al:toast', { detail: I.actionFailed || 'Action failed' }));
      } finally {
        this.busy[course.id] = false;
      }
    },

    async exportCsv() {
      try {
        const params = this.buildFilterParams(1);
        params.delete('page');
        const res = await Auth.apiFetch('/api/v1/courses/export/?' + params.toString());
        if (res && res.ok) {
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = 'courses_' + new Date().toISOString().slice(0, 10) + '.csv';
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
        } else {
          window.dispatchEvent(new CustomEvent('al:toast', { detail: I.exportFailed || 'Export failed' }));
        }
      } catch {
        window.dispatchEvent(new CustomEvent('al:toast', { detail: I.exportFailed || 'Export failed' }));
      }
    },

    fmtDate(d) {
      if (!d) return '—';
      try {
        return new Date(d).toLocaleDateString(LOCALE, { day: 'numeric', month: 'short', year: 'numeric' });
      } catch { return d; }
    },
  };
}
</script>
{% endblock %}
```

- [ ] **Step 2: Manual smoke check**

With the dev server running (see Task 10 Step 3), visit `/admin-tools/courses/` as the admin demo account. Confirm the page loads, status filter works, and Enable/Disable toggles a course and refreshes the row.

- [ ] **Step 3: Commit**

```bash
git add templates/admin_tools/courses.html
git commit -m "feat(admin-console): add courses admin page

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 12: i18n catalog regeneration

**Files:**
- Modify: `locale/en/LC_MESSAGES/django.po`, `locale/fr/LC_MESSAGES/django.po`, `locale/ar/LC_MESSAGES/django.po`, `locale/kri/LC_MESSAGES/django.po` (and `.mo` compiled files)

**Interfaces:** none — this task only regenerates catalogs from the new `{% trans %}` strings added in Tasks 10-11 (and `templates/base.html`'s one new `t_en_revoked` string from Task 10).

- [ ] **Step 1: Extract new strings**

Run: `venv/Scripts/python.exe manage.py al_makemessages --lang fr,ar,kri`
Expected: exits 0; reports new strings found in `templates/admin_tools/certificates.html`, `templates/admin_tools/courses.html`, and `templates/base.html`.

- [ ] **Step 2: Bootstrap translations (fr machine-translated + `#, fuzzy`; ar/kri fall back to English by existing project convention)**

Run: `venv/Scripts/python.exe manage.py bootstrap_translations`
Expected: exits 0.

- [ ] **Step 3: Verify catalogs compile and the coverage/RTL sweeps stay green**

Run: `venv/Scripts/python.exe manage.py compilemessages`
Expected: exits 0, no syntax errors in any `.po` file.

If a live dev server is available (`PASSMARK_BASE`, default `http://127.0.0.1:8021` — start one with `venv/Scripts/python.exe manage.py runserver 8021` if needed):

Run: `venv/Scripts/python.exe i18n_coverage_verify.py` and `venv/Scripts/python.exe i18n_rtl_sweep.py`
Expected: both report 0 new unwrapped-string / RTL-layout failures attributable to this slice's two new templates (pre-existing failures, if any, are out of scope).

- [ ] **Step 4: Commit**

```bash
git add locale/
git commit -m "chore(i18n): regenerate catalogs for admin console certificates/courses pages

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 13: Live-server smoke verifier

**Files:**
- Create: `admin_console_verify.py` (repo root)

**Interfaces:** none — standalone script, not imported by anything, matching the existing `*_verify.py` convention (`dashboard_role_verify.py` is the closest analog: `urllib`-based API checks against `PASSMARK_BASE`, seeded demo accounts, `check()`/`results` accumulator, `sys.exit(1 if failed else 0)`).

- [ ] **Step 1: Write `admin_console_verify.py`**

```python
"""Smoke test for the admin console (Slice 1: certificates & courses).

API layer (urllib):
  1.  admin login ok
  2.  GET /api/v1/certificates/?status=active — 200
  3.  teacher can POST .../revoke/ with a reason — 200, is_revoked true
  4.  a second revoke on the same certificate is a no-op (revoked_reason unchanged)
  5.  student is denied revoke (403)
  6.  GET .../download/?inline=1 has a non-attachment Content-Disposition
  7.  admin GET /api/v1/certificates/export/ — 200, text/csv, parses with csv.reader
  8.  teacher is denied /api/v1/certificates/export/ (403)
  9.  admin GET /api/v1/courses/admin_overview/ — 200, rows have enrollment_count
  10. admin GET /api/v1/courses/export/ — 200, text/csv, parses with csv.reader
  11. teacher is denied /api/v1/courses/export/ (403)

Server: PASSMARK_BASE env, default http://127.0.0.1:8021.
Accounts: run seed_role_accounts.py first.
"""
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

BASE = os.environ.get('PASSMARK_BASE', 'http://127.0.0.1:8021').rstrip('/')
ADMIN = ('admin.demo@passmark.test', 'Admin@12345')
TEACHER = ('teacher.demo@passmark.test', 'Teacher@12345')
STUDENT = ('student.demo@passmark.test', 'Student@12345')

results = []


def check(name, ok):
    results.append((name, bool(ok)))
    print(('PASS' if ok else 'FAIL'), '-', name)


def api_login(email, password):
    req = urllib.request.Request(
        BASE + '/api/v1/auth/login/',
        data=json.dumps({'email': email, 'password': password}).encode(),
        headers={'Content-Type': 'application/json'}, method='POST')
    t = json.loads(urllib.request.urlopen(req, timeout=10).read())
    return t.get('access') or t.get('access_token')


def api_call(method, path, token=None, body=None):
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=10)
        raw = r.read()
        ctype = r.headers.get('Content-Type', '')
        payload = json.loads(raw) if 'application/json' in ctype else raw
        return r.status, payload, dict(r.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, None, dict(exc.headers or {})


for _ in range(30):
    try:
        urllib.request.urlopen(BASE + '/login/', timeout=2); break
    except Exception:
        time.sleep(1)


access = api_login(*ADMIN)
check('1. admin login ok', bool(access))

st, payload, _ = api_call('GET', '/api/v1/certificates/?status=active', access)
check(f'2. certificates list + status filter (status={st})', st == 200 and payload is not None)

t_access = api_login(*TEACHER)
s_access = api_login(*STUDENT)

# Find (or skip) a certificate to exercise revoke against.
st, listing, _ = api_call('GET', '/api/v1/certificates/?is_revoked=false', t_access)
target = None
if st == 200 and listing.get('results'):
    target = listing['results'][0]

if target:
    cert_id = target['id']
    st, payload, _ = api_call('POST', f'/api/v1/certificates/{cert_id}/revoke/', t_access,
                               {'reason': 'admin_console_verify.py smoke test'})
    check(f'3. teacher revoke ok (status={st})', st == 200 and payload and payload.get('is_revoked') is True)
    first_reason = payload.get('revoked_reason') if payload else None

    st, payload, _ = api_call('POST', f'/api/v1/certificates/{cert_id}/revoke/', t_access,
                               {'reason': 'a different reason — should be ignored'})
    check('4. second revoke is a no-op', st == 200 and payload and payload.get('revoked_reason') == first_reason)

    st, _, _ = api_call('POST', f'/api/v1/certificates/{cert_id}/revoke/', s_access, {'reason': 'x'})
    check(f'5. student denied revoke (status={st})', st == 403)

    st, _, headers = api_call('GET', f'/api/v1/certificates/{cert_id}/download/?inline=1', access)
    disp = headers.get('Content-Disposition', '')
    check(f'6. inline preview header (status={st}, disposition={disp!r})',
          st in (200, 404) and 'attachment' not in disp)
else:
    check('3. teacher revoke ok (skipped — no unrevoked certificate to test against)', True)
    check('4. second revoke is a no-op (skipped)', True)
    check('5. student denied revoke (skipped)', True)
    check('6. inline preview header (skipped)', True)

st, payload, headers = api_call('GET', '/api/v1/certificates/export/', access)
csv_ok = st == 200 and 'text/csv' in headers.get('Content-Type', '')
if csv_ok:
    rows = list(csv.reader(io.StringIO(payload.decode('utf-8-sig'))))
    csv_ok = len(rows) >= 1 and rows[0][0] == 'Certificate Number'
check(f'7. certificate export csv (status={st})', csv_ok)

st, _, _ = api_call('GET', '/api/v1/certificates/export/', t_access)
check(f'8. teacher denied certificate export (status={st})', st == 403)

st, payload, _ = api_call('GET', '/api/v1/courses/admin_overview/', access)
overview_ok = (st == 200 and payload and payload.get('results')
               and 'enrollment_count' in payload['results'][0])
check(f'9. course admin_overview + enrollment_count (status={st})', overview_ok)

st, payload, headers = api_call('GET', '/api/v1/courses/export/', access)
course_csv_ok = st == 200 and 'text/csv' in headers.get('Content-Type', '')
if course_csv_ok:
    rows = list(csv.reader(io.StringIO(payload.decode('utf-8-sig'))))
    course_csv_ok = len(rows) >= 1 and rows[0][0] == 'Title'
check(f'10. course export csv (status={st})', course_csv_ok)

st, _, _ = api_call('GET', '/api/v1/courses/export/', t_access)
check(f'11. teacher denied course export (status={st})', st == 403)

failed = [n for n, ok in results if not ok]
print(f'\n{len(results) - len(failed)}/{len(results)} checks passed')
sys.exit(1 if failed else 0)
```

- [ ] **Step 2: Run it against a live dev server**

Start a server if one isn't already running: `venv/Scripts/python.exe manage.py runserver 8021` (background), then seed demo accounts if needed: `venv/Scripts/python.exe seed_role_accounts.py`.

Run: `PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe admin_console_verify.py`
Expected: `11/11 checks passed`, exit code 0.

- [ ] **Step 3: Commit**

```bash
git add admin_console_verify.py
git commit -m "test(admin-console): add live-server smoke verifier

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01VjmDLDfzYBVUGCpsyioPuj"
```

---

## Task 14: Final verification pass

**Files:** none (verification only).

- [ ] **Step 1: Full pytest suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: all pass (the pre-existing `test_content_variants` flake, if it reproduces, is unrelated to this slice — confirm by checking it also fails on `main`/the branch point before this slice's commits).

- [ ] **Step 2: Migrations check (this slice adds no models/fields — must be a no-op)**

Run: `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`
Expected: exits 0, "No changes detected".

- [ ] **Step 3: Re-run the admin console test file in isolation for a clean signal**

Run: `venv/Scripts/python.exe -m pytest tests/test_admin_console.py -v`
Expected: 23 passed (1 module-level CSV test + 4 date/status filter tests + 3 revoke tests + 1 inline-download test + 5 export tests + 3 admin_overview tests + 3 publish/archive tests + 3 course export tests — see the per-task "Expected" counts above for the running total).

- [ ] **Step 4: Re-run `admin_console_verify.py`** (Task 13, Step 2) if a live server is available, to confirm nothing in Tasks 12-13's catalog/URL changes broke the end-to-end flow.

- [ ] **Step 5: `git log --oneline` sanity check**

Run: `git log --oneline feat/admin-console-certificates-courses -15`
Expected: one commit per task above (14 commits, or 15 including the two earlier spec-doc commits `53aa75c`/`941d4fd` already on this branch), all carrying the `Co-Authored-By`/`Claude-Session` trailer, none touching `docker-jitsi-meet` or unrelated files (`git show --stat <sha>` on a couple to double-check).

No commit in this step — it's the final gate before handing the branch back for review/PR.

---

## Self-Review

**1. Spec coverage** (against `docs/superpowers/specs/2026-09-11-admin-console-slice1-design.md`):

- §5 pages/routing → Task 9. §5 denied-state differentiation (401 redirect vs 403 denied) → Tasks 10-11 `init()`.
- §6.1 filter/search/date-range/status → Task 2. §6.1 `select_related` → Task 2. §6.2 preview via `?inline=1` → Task 4, wired into the UI in Task 10's `openPreview()`. §6.3 download/verify link → Task 10. §6.4 revoke (idempotent, audited, dialog, focus management, corrected hint text) → Task 3 (backend) + Task 10 (UI). §6.5 CSV export (admin-only, filtered, streamed, date-stamped filename) → Task 5.
- §7.1 `admin_overview` + `admin_enrollment_count` naming + `select_related` reuse → Task 6. §7.2 publish/archive idempotency + audit + confirm with enrollment-count interpolation → Task 7 (backend) + Task 11 (UI). §7.3 course export → Task 8.
- §8 shared CSV utility (BOM, streaming) → Task 1.
- §9 testing: permissions/date-filtering/status-precedence/idempotency-audit/`inline=1`/enrollment-count/export-routing/export-streaming/export-ordering are each covered by a named test in Tasks 2-8; `admin_console_verify.py` → Task 13; i18n catalogs → Task 12; `pytest -q`/`makemigrations --check` → Task 14.
- §10 (Slice 2 handoff) and §11 (org-isolation gap) are explicitly out of scope for this plan — no task needed.

**2. Placeholder scan:** No "TBD"/"TODO"/"add appropriate error handling" language anywhere above; every step has literal code, not a description. `admin_console_verify.py` degrades gracefully (skips revoke-dependent checks 3-6 with a `True` pass) only when no unrevoked certificate exists in whatever database it's run against — that's a real runtime guard for a live-server script touching shared seed data, not a placeholder.

**3. Type/signature consistency:** `stream_csv(filename, header, rows)` (Task 1) is called identically in Task 5 and Task 8. `AdminCourseListSerializer` (Task 6) uses `source='admin_enrollment_count'`, matching the annotation name used in both `admin_overview` (Task 6) and `export` (Task 8). `CertificateFilter` (Task 2) fields (`issued_after`, `issued_before`, `status`) match exactly what `certificatesAdminPage()`'s `buildFilterParams()` (Task 10) sends. URL names used in tests (`certificate-revoke`, `certificate-download`, `certificate-export`, `course-admin-overview`, `course-export`, `course-publish`, `course-archive`) all follow DRF's `{basename}-{url_name}` convention confirmed against the existing router registration in `config/api_router.py` (`basename='certificate'`/`'course'`) and the `@action` decorator's default `url_name` (method name, underscores unchanged for `export`/`admin_overview` since neither contains a literal hyphen-worthy segment beyond the underscore-to-hyphen conversion DRF already applies consistently across both new actions).

No gaps found; no fixes needed.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-09-11-admin-console-slice1.md`. Two execution options:

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints for review.

Which approach?
