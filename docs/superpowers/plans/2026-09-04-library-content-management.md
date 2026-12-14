# Library Content Management + Readable Resources — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every Digital Library resource readable/openable in place, and add a SuperAdmin/Teacher workflow to upload, edit, publish, offline-flag, and archive resources — with tenant + role authorization and signed media serving.

**Architecture:** Keep the JS-optional server-rendered read pages; add an API-driven Alpine management page that calls the DRF `LibraryViewSet` with the existing Bearer token (same pattern as `/labs/`, `/studio/`). File access is mediated by short-lived signed URLs (`TimestampSigner.sign_object`) so premium / unpublished / cross-tenant files are gated without adding session auth. In-page reading reuses the app's global `AlPdf.open()` / `AlMedia.open()` viewers.

**Tech Stack:** Django 5.0.14, Django REST Framework, `rest_framework_simplejwt`, pytest + pytest-django, Alpine.js 3, Tailwind (static build), service worker + `AlOffline` (IndexedDB / Cache Storage). ffmpeg is available on the host.

**Spec:** `docs/superpowers/specs/2026-09-04-library-content-management-design.md` — read it alongside this plan.

## Global Constraints

- **Do not break JS-off reading.** `/library/` and `/library/<uuid>/` must still return 200 and be usable with JavaScript disabled (`method="get"`, `role="search"`, real `<a … download>` fallback).
- **URL route names:** server-rendered routes stay `library`, `library-item`, `library-item-download`; add `library-item-file`, `library-manage`. Never use `library-detail` / `library-download` for template routes — the DRF `DefaultRouter` (`basename='library'`, mounted in `config/api_router.py`) owns those names.
- **`is_active` keeps meaning "published".** Add `is_archived` for the archive state. Do not rename `is_active`.
- **`organization IS NULL` = global/shared library**, manageable only by SuperAdmin. Non-null = one institution.
- **Teacher management authorization:** `resource.organization_id == user.organization_id` AND (`resource.uploaded_by_id == user.id` OR `resource.courses.filter(instructor=user).exists()`). SuperAdmin = everything; Admin = own-org only.
- **Signed file tokens:** `django.core.signing.TimestampSigner(salt='library.file').sign_object({'id': str(pk), 'scope': 'view'|'offline', 'dl': bool})`. Serving view: `unsign_object(t, max_age=2_592_000)`, then 404 if payload `id` != pk, or `scope == 'view'` and token age > 900s. `offline` scope good for 30 days.
- **Media in tests:** point `settings.MEDIA_ROOT` at a `tmp_path` per test module — never write into the repo `media/` tree.
- **Commit after every task** with a `feat(library):` / `test(library):` / `fix(library):` prefix; end messages with the two trailer lines:
  ```
  Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix
  ```
- **Baseline to protect:** `pytest` (~396 pass on this branch) and `python library_verify.py` (56/56).

---

## File Structure

**Created**
- `apps/library/signing.py` — file-token sign/verify (one responsibility, no Django model imports).
- `apps/library/permissions.py` — `CanManageLibraryResource`.
- `apps/library/migrations/0003_library_content_management.py` — schema + data migration.
- `apps/library/management/commands/_seed_assets/` — `sample.mp3`, `sample.mp4` (tiny real media; other formats are generated in code).
- `templates/library/manage.html` — management page shell (Alpine).
- `static/js/library/manage.js` — management page logic.
- `static/js/library/reader.js` — wires Library "Read"/"Preview"/"Save offline" buttons to `AlPdf` / `AlMedia` / `AlOffline`.
- `tests/test_library_manage.py` — management + entitlement + signed-serving + offline tests.

**Modified**
- `apps/library/models.py` — new fields, `library_upload_path`, `save()` derivation, `status`, `can_manage()`, `signed_view_url()` / `signed_download_url()`.
- `apps/library/serializers.py` — extend detail + create/update serializers; add manage serializer.
- `apps/library/views.py` — parsers, `get_queryset` (tenancy + `?scope=manage`), `get_permissions`, `perform_create` / `perform_update`, actions `publish` / `unpublish` / `archive` / `restore` / `access`, redirect `download`.
- `apps/library/views_web.py` — `visible_resources` (add `is_archived=False`, anon `organization__isnull=True`), pass signed URLs into context, new `library_file` view, `library_download` → redirect.
- `apps/library/admin.py` — surface the new fields (list_display / list_filter / filter_horizontal).
- `apps/library/management/commands/seed_library.py` — valid files, `organization=None`, offline flags, `--prune-orphans`.
- `config/urls.py` — add `library-item-file` + `library-manage` routes.
- `templates/library/detail.html` — enhanced preview + offline button + signed download fallback.
- `templates/library/_resource_card.html` — open affordance via signed URL.
- `templates/library/index.html` — "Manage library" link (token-gated) + JS org-scoped injection.
- `static/js/al_media_viewer.js` — add `audio` and `image` kinds.
- `tests/test_library.py` — regression assertions for the read pages + new context.
- `DESIGN_SYSTEM.md` — note the `/library/manage/` surface (only if the doc enumerates pages).

---

## Task 1: Model fields, upload path, derived metadata, status, `can_manage`

**Files:**
- Modify: `apps/library/models.py`
- Create: `apps/library/migrations/0003_library_content_management.py`
- Test: `tests/test_library_manage.py` (new — model section only in this task)

**Interfaces:**
- Consumes: `apps.accounts.models.Organization`, `apps.courses.models.Course`, `settings.AUTH_USER_MODEL`.
- Produces:
  - `LibraryResource.organization` (FK, nullable), `.courses` (M2M `courses.Course`), `.is_offline_available` (bool), `.is_archived` (bool), `.updated_by` (FK, nullable).
  - `LibraryResource.status -> str`: `'draft'` | `'published'` | `'archived'`.
  - `LibraryResource.can_manage(user) -> bool`.
  - `library_upload_path(instance, filename) -> str` (module-level).
  - `LibraryResource.save()` auto-fills `file_type` + `file_size` from `self.file` unless explicitly set; forces `is_active=False` when `is_archived`.

- [ ] **Step 1: Write failing model tests** — create `tests/test_library_manage.py` with the fixtures + `TestModel` class shown in Appendix A.

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest tests/test_library_manage.py::TestModel -q`
Expected: FAIL — `ImportError: cannot import name 'library_upload_path'`.

- [ ] **Step 3: Implement model changes** in `apps/library/models.py`:

Add near the top-of-file imports:

```python
import os
import re
from django.utils.text import slugify

_EXT_TO_TYPE = {
    "pdf": "pdf", "epub": "epub", "mp4": "mp4", "m4v": "mp4", "webm": "mp4",
    "mov": "mp4", "mp3": "mp3", "m4a": "mp3", "wav": "mp3", "ogg": "mp3",
    "doc": "doc", "docx": "docx", "ipynb": "ipynb",
    "png": "image", "jpg": "image", "jpeg": "image", "gif": "image", "webp": "image",
}


def library_upload_path(instance, filename):
    """library/<org-slug|global>/<resource-uuid>/<sanitised-name>."""
    base, ext = os.path.splitext(filename)
    stem = slugify(base) or "file"
    ext = re.sub(r"[^a-z0-9.]", "", ext.lower())
    org = getattr(instance, "organization", None)
    bucket = org.slug if org and getattr(org, "slug", "") else "global"
    return f"library/{bucket}/{instance.id}/{stem}{ext}"
```

Change the field: `file = models.FileField(upload_to=library_upload_path)`.

Add fields (keep `is_active` exactly as-is, meaning "published"):

```python
    organization = models.ForeignKey(
        'accounts.Organization', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='library_resources',
        help_text='Blank = global/shared resource (SuperAdmin only).')
    courses = models.ManyToManyField(
        'courses.Course', blank=True, related_name='library_resources')
    is_archived = models.BooleanField(default=False)
    is_offline_available = models.BooleanField(default=False)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='updated_resources')
```

Add to `Meta.indexes`: `models.Index(fields=['organization'])`, `models.Index(fields=['is_active', 'is_archived'])`.

Add methods:

```python
    STATUS_DRAFT, STATUS_PUBLISHED, STATUS_ARCHIVED = 'draft', 'published', 'archived'

    @property
    def status(self):
        if self.is_archived:
            return self.STATUS_ARCHIVED
        return self.STATUS_PUBLISHED if self.is_active else self.STATUS_DRAFT

    def save(self, *args, **kwargs):
        if self.file:
            ext = os.path.splitext(self.file.name)[1].lower().lstrip('.')
            explicit = self.file_type and self.file_type != self.TYPE_PDF
            if not explicit:
                self.file_type = _EXT_TO_TYPE.get(ext, self.file_type or self.TYPE_OTHER)
            if not self.file_size:
                try:
                    self.file_size = self.file.size
                except (OSError, ValueError):
                    pass
        if self.is_archived:
            self.is_active = False
        super().save(*args, **kwargs)

    def can_manage(self, user):
        if not getattr(user, 'is_authenticated', False):
            return False
        if getattr(user, 'role', None) == 'superadmin':
            return True
        if not user.has_role_or_above('teacher'):
            return False
        if getattr(user, 'organization_id', None) is None:
            return False
        if self.organization_id != user.organization_id:
            return False
        if user.has_role_or_above('admin'):
            return True
        if self.uploaded_by_id == user.id:
            return True
        return self.courses.filter(instructor=user).exists()
```

- [ ] **Step 4: Create migration**

Run: `python manage.py makemigrations library --name library_content_management`
Verify `0003_library_content_management.py` adds the 5 fields + `file` `upload_to` change + 2 indexes. No data migration needed (defaults cover existing rows).

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_manage.py::TestModel -q`
Expected: PASS (11 tests).

- [ ] **Step 6: Regression baseline**

Run: `python -m pytest tests/test_library.py tests/test_pages.py -q && python library_verify.py`
Expected: all green; `library_verify.py` 56/56. If a `test_library.py` row now auto-derives a better `file_type`, update that assertion (it is an improvement).

- [ ] **Step 7: Commit**

```
git add apps/library/models.py apps/library/migrations/0003_library_content_management.py tests/test_library_manage.py
git commit -m "feat(library): tenancy, offline + archive fields, derived metadata, can_manage" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 2: File-token signing module + model URL helpers

**Files:**
- Create: `apps/library/signing.py`
- Modify: `apps/library/models.py`, `config/urls.py` (placeholder route only)
- Test: `tests/test_library_manage.py` (`TestSigning`)

**Interfaces:**
- Consumes: Task 1 model.
- Produces:
  - `apps.library.signing.make_file_token(resource_id, *, scope='view', dl=False) -> str`
  - `apps.library.signing.read_file_token(token) -> {'id': str, 'scope': str, 'dl': bool}`; raises `apps.library.signing.InvalidFileToken` on bad sig / expiry / `view` token older than `_MAX_AGE_VIEW` (module constant, 900).
  - `LibraryResource.signed_view_url(scope='view') -> str`, `.signed_download_url() -> str` — `/library/<id>/file/?t=<token>`.

- [ ] **Step 1: Write failing tests** — append `TestSigning` (Appendix B) to `tests/test_library_manage.py`.

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest tests/test_library_manage.py::TestSigning -q`
Expected: FAIL — `ModuleNotFoundError: apps.library.signing`.

- [ ] **Step 3: Implement `apps/library/signing.py`**

```python
"""Short-lived signed tokens for Library file access. No model imports."""
import time
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner

_SALT = "library.file"
_MAX_AGE_VIEW = 900
_MAX_AGE_OFFLINE = 60 * 60 * 24 * 30


class InvalidFileToken(Exception):
    """Missing, malformed, tampered, or expired file token."""


def _signer():
    return TimestampSigner(salt=_SALT)


def make_file_token(resource_id, *, scope="view", dl=False):
    if scope not in ("view", "offline"):
        raise ValueError(f"bad scope: {scope!r}")
    payload = {"id": str(resource_id), "scope": scope, "dl": bool(dl), "t": int(time.time())}
    return _signer().sign_object(payload)


def read_file_token(token):
    if not token:
        raise InvalidFileToken("missing token")
    try:
        payload = _signer().unsign_object(token, max_age=_MAX_AGE_OFFLINE)
    except (BadSignature, SignatureExpired) as exc:
        raise InvalidFileToken(str(exc)) from exc
    scope = payload.get("scope", "view")
    if scope == "view":
        if int(time.time()) - int(payload.get("t", 0)) > _MAX_AGE_VIEW:
            raise InvalidFileToken("view token expired")
    return {"id": payload["id"], "scope": scope, "dl": bool(payload.get("dl"))}
```

- [ ] **Step 4: Add model helpers + placeholder route**

`apps/library/models.py` → `LibraryResource`:

```python
    def signed_view_url(self, scope='view'):
        from django.urls import reverse
        from .signing import make_file_token
        return reverse('library-item-file', args=[self.pk]) + \
            f'?t={make_file_token(self.pk, scope=scope, dl=False)}'

    def signed_download_url(self):
        from django.urls import reverse
        from .signing import make_file_token
        return reverse('library-item-file', args=[self.pk]) + \
            f'?t={make_file_token(self.pk, scope="view", dl=True)}'
```

`config/urls.py` — add a placeholder in `urlpatterns` next to the other `library/` routes (replaced in Task 3):

```python
    path('library/<uuid:pk>/file/', lambda r, pk: __import__('django.http', fromlist=['HttpResponse']).HttpResponse(), name='library-item-file'),
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_manage.py::TestSigning -q`
Expected: PASS (6 tests).

- [ ] **Step 6: Commit**

```
git add apps/library/signing.py apps/library/models.py config/urls.py tests/test_library_manage.py
git commit -m "feat(library): signed short-lived file-access tokens" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 3: Signed file-serving view + routes; redirect `library_download`

**Files:**
- Modify: `apps/library/views_web.py`, `config/urls.py`
- Test: `tests/test_library_manage.py` (`TestServing`)

**Interfaces:**
- Consumes: `apps.library.signing.read_file_token`, `LibraryResource`.
- Produces:
  - `apps.library.views_web.library_file(request, pk)` — GET, no auth lookup. Validates `?t=`; 404 on `InvalidFileToken`, id mismatch, or missing file. Streams via `FileResponse` (native `Range`). When token `dl` is true → `as_attachment=True` + atomic `download_count += 1`.
  - Route `library-item-file` = `library/<uuid:pk>/file/`.
  - `library_download(request, pk)` now issues `HttpResponseRedirect(resource.signed_download_url())` for a resource the anonymous `visible_resources` queryset allows (else 404) — one serving path.

- [ ] **Step 1: Write failing tests** — append `TestServing` (Appendix C).

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest tests/test_library_manage.py::TestServing -q`
Expected: FAIL — placeholder route returns empty 200, no bytes / no `Accept-Ranges`.

- [ ] **Step 3: Implement `library_file`** in `apps/library/views_web.py`:

```python
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.db.models import F
from .signing import InvalidFileToken, read_file_token


def library_file(request, pk):
    """Stream a Library file for a valid signed token. No user lookup."""
    try:
        data = read_file_token(request.GET.get('t', ''))
    except InvalidFileToken:
        raise Http404('bad or expired link')
    if data['id'] != str(pk):
        raise Http404('token/resource mismatch')
    resource = get_object_or_404(LibraryResource, pk=pk)
    if not resource.file:
        raise Http404('no file')
    if data['dl']:
        LibraryResource.objects.filter(pk=pk).update(download_count=F('download_count') + 1)
    resp = FileResponse(
        resource.file.open('rb'),
        as_attachment=bool(data['dl']),
        filename=os.path.basename(resource.file.name),
    )
    return resp
```

> `FileResponse` on Django 5 sets `Accept-Ranges: bytes` and honours `Range` (returns `206` with `Content-Range`). Do not hand-roll ranges. Confirm in Step 5; if a stream wrapper hides `.file_to_stream`, fall back to `config.ranged_media.serve_ranged`-style slicing (leave a code comment).

Rewrite `library_download`:

```python
def library_download(request, pk):
    """Back-compat: redirect to the one signed serving path (counts the download there)."""
    resource = get_object_or_404(visible_resources(request.user), pk=pk)
    if not resource.is_downloadable:
        raise Http404('No file is attached to this resource.')
    return HttpResponseRedirect(resource.signed_download_url())
```

- [ ] **Step 4: Wire the real route** — in `config/urls.py` replace the Task 2 placeholder line with:

```python
    path('library/<uuid:pk>/file/', library_file, name='library-item-file'),
```

and add `library_file` to the `from apps.library.views_web import (...)` block.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_manage.py::TestServing tests/test_library_manage.py::TestSigning -q`
Expected: PASS. Confirm `TestServing::test_range_request_returns_206` passes (proves native Range works).

- [ ] **Step 6: Regression**

Run: `python -m pytest tests/test_library.py -q`
Expected: green. `test_library.py` has a download test hitting `/library/<id>/download/` — it now gets a 302 to `…/file/?t=…`; update that test to follow the redirect (`Client().get(url, follow=True)`) and assert the final response streams the bytes + increments `download_count`.

- [ ] **Step 7: Commit**

```
git add apps/library/views_web.py config/urls.py tests/test_library_manage.py tests/test_library.py
git commit -m "feat(library): signed Range-aware file serving; download redirects to it" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 4: Management permission class + serializers

**Files:**
- Create: `apps/library/permissions.py`
- Modify: `apps/library/serializers.py`
- Test: `tests/test_library_manage.py` (`TestSerializers`)

**Interfaces:**
- Consumes: `LibraryResource.can_manage`, `apps.accounts.permissions.IsActiveUser`.
- Produces:
  - `apps.library.permissions.CanManageLibraryResource` — `has_permission`: read (`SAFE_METHODS`) → `IsActiveUser`-equivalent; `create` → `request.user.has_role_or_above('teacher')`; other writes → deferred to `has_object_permission`. `has_object_permission`: `DELETE` → superadmin OR (admin AND `obj.organization_id == user.organization_id`); else `obj.can_manage(user)`.
  - `LibraryResourceDetailSerializer` gains: `organization`, `organization_name` (read-only), `course_ids` (`PrimaryKeyRelatedField(source='courses', many=True)`), `is_offline_available`, `is_archived`, `status` (read-only), `can_manage` (`SerializerMethodField`, uses `context['request'].user`), `view_url` + `download_url` (`SerializerMethodField` → `obj.signed_view_url()` / `obj.signed_download_url()` when `obj.file` else `None`).
  - `LibraryResourceWriteSerializer` (rename of `LibraryResourceCreateSerializer`, used for create + update): fields `title, description, file, file_type, author, publisher, publication_year, isbn, tags, category, subject, language, access_level, organization, courses, is_offline_available`. `file` is `required=False` (metadata-only edits allowed; enforce "file required on create" in the view). `validate()`:
    - Non-superadmin: `organization` is forced to `self.context['request'].user.organization` and any different value (incl. `None`) raises `ValidationError`.
    - `courses`: every course must satisfy — superadmin: any; admin: `course.instructor.organization_id == user.organization_id` OR course has an enrollment/relation to the org (keep it simple: `course.instructor.organization_id == user.organization_id`); teacher: `course.instructor_id == user.id`. Violations → `ValidationError`.

- [ ] **Step 1: Write failing tests** — append `TestSerializers` (Appendix D): serializer output contains the new keys; `can_manage` reflects the request user; write serializer rejects a teacher setting a foreign `organization`; write serializer rejects a teacher linking a course they don't instruct.

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest tests/test_library_manage.py::TestSerializers -q`
Expected: FAIL — `ImportError` / missing serializer fields.

- [ ] **Step 3: Implement** `apps/library/permissions.py` and the serializer changes.

`apps/library/permissions.py`:

```python
from rest_framework.permissions import SAFE_METHODS, BasePermission
from apps.accounts.permissions import IsActiveUser


class CanManageLibraryResource(BasePermission):
    def has_permission(self, request, view):
        if not IsActiveUser().has_permission(request, view):
            return False
        if request.method in SAFE_METHODS:
            return True
        if view.action == 'create':
            return request.user.has_role_or_above('teacher')
        return True  # object-level check below for update/delete/@action

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        if request.method == 'DELETE' or view.action == 'destroy':
            if getattr(user, 'role', None) == 'superadmin':
                return True
            return (user.has_role_or_above('admin')
                    and obj.organization_id == getattr(user, 'organization_id', None))
        return obj.can_manage(user)
```

Serializers: rename `LibraryResourceCreateSerializer` → `LibraryResourceWriteSerializer` (keep the old name as an alias assignment for any importer: `LibraryResourceCreateSerializer = LibraryResourceWriteSerializer`). Add the read fields to `LibraryResourceDetailSerializer` and the `SerializerMethodField`s. Implement `validate()` exactly as the Interfaces block specifies.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_manage.py::TestSerializers -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```
git add apps/library/permissions.py apps/library/serializers.py tests/test_library_manage.py
git commit -m "feat(library): CanManageLibraryResource + tenant-scoped write serializer" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 5: ViewSet — entitlement/tenancy queryset, `?scope=manage`, uploads

**Files:**
- Modify: `apps/library/views.py`
- Test: `tests/test_library_manage.py` (`TestListAPI`, `TestCreateAPI`)

**Interfaces:**
- Consumes: `CanManageLibraryResource`, `LibraryResourceWriteSerializer`, `LibraryResourceDetailSerializer`.
- Produces (behaviour of `/api/v1/library/`):
  - `parser_classes = [MultiPartParser, FormParser, JSONParser]`.
  - `get_permissions()` → `[CanManageLibraryResource()]` for all actions (the class internally allows SAFE_METHODS for any active user).
  - `get_queryset()`:
    - `base = LibraryResource.objects.select_related('organization', 'uploaded_by').prefetch_related('courses')`
    - `?scope=manage` → resources the caller can manage: superadmin → `base`; admin → `base.filter(organization_id=user.organization_id)`; teacher → `base.filter(organization_id=user.organization_id).filter(Q(uploaded_by=user) | Q(courses__instructor=user)).distinct()`; anyone below teacher → `base.none()`.
    - default (reading): `base.filter(is_archived=False, is_active=True)` then access gate — anonymous → `access_level='public'`; authenticated below teacher → `access_level in ('public','registered')`; teacher+ → no access filter — then tenancy: `filter(Q(organization__isnull=True) | Q(organization_id=user.organization_id))` for authenticated users, `filter(organization__isnull=True)` for anonymous.
  - `perform_create(serializer)`: `serializer.save(uploaded_by=user, updated_by=user)`; the write serializer's `validate()` has already forced `organization` for non-superadmins. Reject with `ValidationError({'file': 'A file is required.'})` when `request.FILES` has no `file`.
  - `perform_update(serializer)`: `serializer.save(updated_by=user)`.
  - Keep `search` action; it inherits the new `get_queryset`.

- [ ] **Step 1: Write failing tests** — append `TestListAPI` + `TestCreateAPI` (Appendix E):
  - anonymous list → only global published `public`;
  - `student_a` list → global + org-A published `public`/`registered`, no `premium`, no drafts, no org-B;
  - `teacher_a1` list → includes `premium`;
  - `?scope=manage` as `teacher_a1` → own uploads + `course_a1`-linked drafts, excludes org-B and global; as `superadmin` → everything; as `student_a` → `[]`;
  - create multipart as `teacher_a1` → 201, `uploaded_by=teacher_a1`, `organization=org_a`, `file_type` derived, `status == 'draft'`;
  - create as `student_a` → 403;
  - create as `teacher_a1` with `organization=<org_b.id>` → 400.

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest tests/test_library_manage.py::TestListAPI tests/test_library_manage.py::TestCreateAPI -q`
Expected: FAIL (old queryset has no tenancy/scope logic).

- [ ] **Step 3: Implement** the `get_queryset` / `get_permissions` / `perform_*` / `parser_classes` changes in `apps/library/views.py`. Use `APIClient().force_authenticate(user)` semantics — `request.user.is_anonymous` for the unauthenticated branch.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_manage.py -q`
Expected: PASS (all classes so far).

- [ ] **Step 5: Regression**

Run: `python -m pytest tests/test_library.py tests/test_pages.py -q`
Expected: green (server-rendered pages use `views_web.visible_resources`, not the DRF queryset — unaffected).

- [ ] **Step 6: Commit**

```
git add apps/library/views.py tests/test_library_manage.py
git commit -m "feat(library): entitlement + tenant filtered API queryset, scope=manage, uploads" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 6: ViewSet actions — publish / unpublish / archive / restore / access

**Files:**
- Modify: `apps/library/views.py`
- Test: `tests/test_library_manage.py` (`TestLifecycleAPI`, `TestAccessAPI`)

**Interfaces:**
- Consumes: `CanManageLibraryResource` object checks, `LibraryResource.signed_view_url` / `signed_download_url`, `apps.library.signing`.
- Produces (all `@action(detail=True)`, permission `CanManageLibraryResource`, so object-perm runs via `self.get_object()`):
  - `POST /api/v1/library/<id>/publish/` → `is_active=True, is_archived=False`, `save()`, 200 with detail serializer.
  - `POST …/unpublish/` → `is_active=False`, `save()`.
  - `POST …/archive/` → `is_archived=True` (model `save()` also clears `is_active`).
  - `POST …/restore/` → `is_archived=False` (stays unpublished), `save()`.
  - `GET /api/v1/library/<id>/access/?ttl=<view|offline>` → `{'view_url': str, 'download_url': str}` when the caller may **access** the file: `obj.can_manage(user)` OR (`is_active and not is_archived` and the access-level/tenancy checks from Task 5's default queryset pass). Otherwise `403`. `ttl=offline` → `view_url` uses `scope='offline'`. This action overrides permission to *also* allow non-managers who are merely entitled: implement as a normal `IsActiveUser` gate on the action + an explicit entitlement check in the body returning `Response(status=403)`.
  - Rework the existing `download` action to `return redirect(resource.signed_download_url())` after the same entitlement check (keep it, some API clients call it).

- [ ] **Step 1: Write failing tests** — append `TestLifecycleAPI` + `TestAccessAPI` (Appendix F):
  - `teacher_a1` publishes own draft → 200, `status == 'published'`; `teacher_a2` publishing it → 403;
  - archive → `status == 'archived'` and `is_active False`; restore → `status == 'draft'`;
  - `access` as entitled `student_a` on a published public resource → 200, `view_url` resolvable through `library_file` (200 + bytes);
  - `access` as `student_a` on a `premium` resource → 403; as `teacher_a1` → 200;
  - `access` as non-manager on an unpublished resource → 403; as the managing `teacher_a1` → 200 and `library_file` serves it;
  - `access?ttl=offline` → `view_url` still valid after simulated +16 min (monkeypatch `signing._MAX_AGE_VIEW = -1`), while a `ttl=view` url is not.

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest tests/test_library_manage.py::TestLifecycleAPI tests/test_library_manage.py::TestAccessAPI -q`
Expected: FAIL — 404 on the new action routes.

- [ ] **Step 3: Implement** the five actions in `apps/library/views.py`. Factor the entitlement check into a helper `def _may_access(self, resource, user)` reused by `access` and `download`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_manage.py -q`
Expected: PASS (whole file).

- [ ] **Step 5: Commit**

```
git add apps/library/views.py tests/test_library_manage.py
git commit -m "feat(library): publish/unpublish/archive/restore + signed access endpoint" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 7: Read pages — in-place reading, offline save, signed fallbacks

**Files:**
- Modify: `apps/library/views_web.py` (`visible_resources`, context), `templates/library/detail.html`, `templates/library/_resource_card.html`
- Create: `static/js/library/reader.js`
- Modify: `static/js/al_media_viewer.js` (add `audio` + `image` kinds), `templates/base.html` (load `reader.js` on library pages — via the page's `{% block extra_js %}`, not base)
- Test: `tests/test_library.py` (regression + new assertions)

**Interfaces:**
- Consumes: `LibraryResource.signed_view_url()` / `signed_download_url()`, `window.AlPdf`, `window.AlMedia`, `window.AlOffline`.
- Produces:
  - `visible_resources(user)`: add `.filter(is_archived=False)`. For an **unauthenticated** user also `.filter(organization__isnull=True)`; for an authenticated non-privileged user `.filter(Q(organization__isnull=True) | Q(organization_id=user.organization_id))`. Keep the existing `is_active` + `access_level` logic.
  - `LibraryDetailView.get_context_data`: `ctx['view_url'] = resource.signed_view_url() if resource.file else ''`; `ctx['download_url'] = resource.signed_download_url() if resource.file else ''`; widen `can_preview` to `file_type in {pdf, image, mp4, mp3, doc, docx}` and `resource.is_downloadable`.
  - `LibraryIndexView`: for each card, expose `card.signed_download_url` — simplest is a template method call `{{ resource.signed_download_url }}` directly in `_resource_card.html` (the model methods take no args). No view change needed for cards.
  - `window.alMediaViewer` renders `kind === 'audio'` → `<audio controls preload="metadata">` in `.alm-body`; `kind === 'image'` → `<img alt>` centred, `max-width:100%`. `ICONS.audio = '🎧'`, `ICONS.image = '🖼'`.
  - `static/js/library/reader.js` exposes `window.LibraryReader` with:
    - auto-binding: on `click` of `[data-lib-open]` (attrs `data-url`, `data-download`, `data-kind`, `data-title`) → dispatch to `AlPdf.open` (kind `pdf`) or `AlMedia.open(url, title, {kind, download})`.
    - `[data-lib-offline]` (attrs `data-url`, `data-access-url`) → on click, `fetch(accessUrl + '?ttl=offline', {headers:{Authorization:'Bearer '+Auth.getToken()}})`, then `AlOffline.cacheMedia([json.view_url])`; toggle button label to a "Saved — opens offline" state; a second click calls `AlOffline.deleteMedia([...])`. On load, reflect state via `caches.match(url, {cacheName: AlOffline.MEDIA_CACHE})`.

- [ ] **Step 1: Write failing/again-green regression tests** — in `tests/test_library.py` add:
  - `test_detail_has_signed_download_fallback`: detail HTML for a public PDF contains `href="/library/` + `/file/?t=` and the `download` attribute.
  - `test_detail_has_read_button`: contains `data-lib-open` with `data-kind="pdf"`.
  - `test_detail_offline_button_only_when_flagged`: a resource with `is_offline_available=True` renders `data-lib-offline`; one without does not.
  - `test_archived_hidden_from_read_pages`: an `is_archived=True` resource is absent from `/library/` and its detail returns 404.
  - `test_index_still_renders_without_js` (existing) still passes.

- [ ] **Step 2: Run to verify the new ones fail**

Run: `python -m pytest tests/test_library.py -q`
Expected: the 4 new tests FAIL; the rest still PASS.

- [ ] **Step 3: Implement** the `views_web.py` context/queryset changes, then edit the templates.

`templates/library/detail.html` — replace the preview `<a>` / download block. Key markup:

```django
{% if resource.is_downloadable %}
  <a href="{{ download_url }}" download
     class="inline-flex items-center gap-2 bg-sky text-white text-sm font-semibold rounded-xl px-5 py-2.5 hover:bg-sky/90">
    {% trans "Download" %}{% if resource.file_size %}<span class="text-white/80 font-normal">· {{ resource.file_size_formatted }}</span>{% endif %}
  </a>
  {% if can_preview %}
    <button type="button" data-lib-open
            data-url="{{ view_url }}" data-download="{{ download_url }}"
            data-kind="{{ resource.file_type }}" data-title="{{ resource.title|escapejs }}"
            class="inline-flex items-center gap-2 border border-border text-sm font-medium text-muted2 rounded-xl px-4 py-2.5 hover:border-border2 hover:text-text">
      {% trans "Read here" %}
    </button>
  {% endif %}
  {% if resource.is_offline_available %}
    <button type="button" data-lib-offline
            data-url="{{ view_url }}"
            data-access-url="{% url 'library-item' resource.pk %}"
            data-api-access="/api/v1/library/{{ resource.pk }}/access/"
            class="inline-flex items-center gap-2 border border-border text-sm text-muted2 rounded-xl px-4 py-2.5 hover:text-text js-only" hidden>
      {% trans "Save for offline" %}
    </button>
  {% endif %}
{% else %}
  <span class="inline-flex items-center gap-2 border border-dashed border-border2 text-sm text-muted rounded-xl px-4 py-2.5">{% trans "No file attached to this resource" %}</span>
{% endif %}
```

> `data-lib-open` is a `<button>` (not an `<a>` to the raw file) so JS-off users are steered to the real `<a … download>` above. The offline button starts `hidden`; `reader.js` reveals it (`el.hidden = false`) so it never shows without JS. `data-api-access` is the DRF `access` endpoint.

`detail.html` `{% block extra_js %}` (add if absent):

```django
{% block extra_js %}
<script src="{% static 'js/library/reader.js' %}?v=1"></script>
{% endblock %}
```

`templates/library/_resource_card.html` — turn the "Download" link into the signed URL and add a compact read button when previewable:

```django
{% if resource.is_downloadable %}
  <a href="{{ resource.signed_download_url }}" download class="text-xs font-semibold text-sky hover:underline">{% trans "Download" %}</a>
{% else %}
  <span class="text-xs text-muted/70">{% trans "No file" %}</span>
{% endif %}
```

(The card keeps linking to the detail page for full reading — no `data-lib-open` on cards to keep list pages light. This is intentional; note it in the task.)

`static/js/al_media_viewer.js` — in `render()` add branches; add the two render methods:

```js
      renderAudio(body) {
        body.innerHTML = '';
        const a = document.createElement('audio');
        a.controls = true; a.src = this.url; a.preload = 'metadata';
        a.style.width = '100%';
        body.appendChild(a);
      },
      renderImage(body) {
        body.innerHTML = '';
        const img = document.createElement('img');
        img.src = this.url; img.alt = this.title || this.name;
        img.style.maxWidth = '100%'; img.style.margin = '0 auto'; img.style.display = 'block';
        body.appendChild(img);
      },
```

and `ICONS` gets `audio: '🎧', image: '🖼'`; `render()` dispatch gets `else if (this.kind === 'audio') this.renderAudio(body);` and `else if (this.kind === 'image') this.renderImage(body);` **before** the `renderFallback` else. Bump the script tag in `base.html` to `al_media_viewer.js?v=2`.

`static/js/library/reader.js` — full file (~70 lines) per Appendix G.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_library.py -q`
Expected: all PASS.

- [ ] **Step 5: Manual/browser check** (subagent: note for the human reviewer)

Start the dev server, open `/library/<a-pdf>/`, click **Read here** → `AlPdf` opens; open an mp3 row → `AlMedia` audio player; toggle **Save for offline** → button flips state, `caches` has the entry. Confirm JS-off (`view-source` is enough for the reviewer): the `<a download>` points at `…/file/?t=…&`.

- [ ] **Step 6: Commit**

```
git add apps/library/views_web.py templates/library/detail.html templates/library/_resource_card.html static/js/library/reader.js static/js/al_media_viewer.js templates/base.html tests/test_library.py
git commit -m "feat(library): read resources in-place (AlPdf/AlMedia) + offline save + signed fallbacks" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 8: Management page — `/library/manage/`

**Files:**
- Create: `templates/library/manage.html`, `static/js/library/manage.js`
- Modify: `config/urls.py` (route), `templates/library/index.html` (token-gated "Manage library" link + optional org-scoped injection)
- Test: `tests/test_library_manage.py` (`TestManagePage`), `tests/test_pages.py`

**Interfaces:**
- Consumes: `/api/v1/library/` (list `?scope=manage`, create, `PATCH`, `DELETE`, `publish`/`unpublish`/`archive`/`restore`, `access`), `/api/v1/courses/`, `/api/v1/organizations/`, `window.Auth` (`getToken`), `AlPdf`/`AlMedia`.
- Produces:
  - Route: `path('library/manage/', page('library/manage.html'), name='library-manage')` — **placed before** `library/<uuid:pk>/` is irrelevant (different prefix) but keep it directly under the `library/` line for readability.
  - `templates/library/manage.html`: `{% extends "base.html" %}`, `{% block nav_library %}nav-active{% endblock %}`, a `<div x-data="libraryManage()">` with: a toolbar (search input, status `<select>`, "Upload resource" button), a `<table>` bound to `rows`, and a slide-over `<form>` drawer bound to `form`. All labels `{% trans %}`. `{% block extra_js %}<script src="{% static 'js/library/manage.js' %}?v=1"></script>{% endblock %}`.
  - `static/js/library/manage.js` → `window.libraryManage = () => ({...})` Alpine component per Appendix H. Uses `fetch` with `Authorization: Bearer ${Auth.getToken()}`; on `401` → `location.href = '/login/'`; renders DRF field errors inline.
  - `templates/library/index.html`: in the header, after the `<h1>`, add:
    ```django
    <a href="{% url 'library-manage' %}" x-data x-show="!!(window.Auth && Auth.getToken && Auth.getToken())" x-cloak
       class="text-xs font-semibold text-sky hover:underline">{% trans "Manage library" %} &rarr;</a>
    ```
  - Optional org injection (keep minimal): a `<div x-data="libraryOrgExtra()" x-init="load()">` after the server-rendered grid that, when logged in and on page 1 with no filters, `fetch`es `/api/v1/library/?ordering=-created_at` and appends cards for results whose `id` is not already on the page. If this proves fiddly, ship without it and leave a `{# TODO org-scoped client injection #}` — the global library remains fully functional (documented tradeoff, spec §14).

- [ ] **Step 1: Write failing tests** — `TestManagePage`: `Client().get('/library/manage/')` → 200 and contains `libraryManage(` and `id="lib-manage"`. Add `/library/manage/` to `tests/test_pages.py`'s page list (expects 200). No auth assertion here — the page shell renders for anyone; the API enforces authorization (mirrors `/studio/`, `/labs/`).

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest tests/test_library_manage.py::TestManagePage tests/test_pages.py -q`
Expected: FAIL — route 404.

- [ ] **Step 3: Implement** the route, `manage.html` (Appendix H markup), `manage.js` (Appendix H script), and the index link.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_manage.py tests/test_pages.py -q`
Expected: PASS.

- [ ] **Step 5: Manual/browser check** (for the reviewer): log in as a teacher, open `/library/manage/`, upload a small PDF, see it as a `draft` row, Publish it, confirm it appears on `/library/`; Edit metadata; Archive; Delete (should 403 for the teacher, succeed for a superadmin/admin).

- [ ] **Step 6: Commit**

```
git add templates/library/manage.html static/js/library/manage.js config/urls.py templates/library/index.html tests/test_library_manage.py tests/test_pages.py
git commit -m "feat(library): /library/manage/ content-management page (Alpine + DRF)" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 9: Valid seed files + `--prune-orphans` + admin surface

**Files:**
- Modify: `apps/library/management/commands/seed_library.py`, `apps/library/admin.py`
- Create: `apps/library/management/commands/_seed_assets/sample.mp3`, `_seed_assets/sample.mp4`
- Test: `tests/test_library_manage.py` (`TestSeed`)

**Interfaces:**
- Consumes: `LibraryResource`, `library_file` serving view.
- Produces:
  - `seed_library` builds a genuinely valid file per row:
    - `pdf` / `epub`(as pdf-content is wrong — use a real minimal EPUB zip) — build a valid multi-page PDF in code (proper `xref` table + `startxref`); build a minimal EPUB with `zipfile` (`mimetype` stored first + uncompressed, `META-INF/container.xml`, one XHTML).
    - `image` → a real PNG (e.g. 64×64 solid colour) built with `zlib` + PNG chunk framing, or `struct`-assembled; not 1×1.
    - `ipynb` → valid nbformat-4 JSON (existing approach is fine).
    - `doc` → an RTF document (`{\rtf1\ansi ... }`) saved with a `.doc` name (opens in Word/`AlMedia` doc kind acceptably) — or a real `.docx` (zip) if simpler.
    - `mp3` / `mp4` → read the checked-in `_seed_assets/sample.mp3` / `sample.mp4`.
  - Rows: `organization=None` (global), `is_active=True`, `is_archived=False`. Set `is_offline_available=True` on ~half. Seed at least one `access_level='registered'`, one `'premium'`, and one `is_active=False` (draft) to exercise gates end-to-end.
  - `--flush` unchanged (match by known titles). New `--prune-orphans`: walk `Path(settings.MEDIA_ROOT) / 'library'`, delete any file whose path is not equal to some `LibraryResource.objects.values_list('file', flat=True)` entry; print a count; require `--no-input` or an interactive `y` confirmation.
  - `apps/library/admin.py`: `list_display` += `('organization', 'is_active', 'is_archived', 'is_offline_available')`; `list_filter` += `('organization', 'is_active', 'is_archived', 'is_offline_available', 'language')`; add `filter_horizontal = ('courses',)`; `readonly_fields = ('file_size', 'download_count', 'view_count', 'created_at', 'updated_at')`; `autocomplete_fields`/`raw_id_fields = ('uploaded_by', 'updated_by', 'organization')` as available.

- [ ] **Step 1: Write failing tests** — `TestSeed`:
  - `call_command('seed_library', '--flush', '--no-input')` then for every `LibraryResource`: `res.file` opens, first bytes match the type signature (`%PDF` for pdf, `PK\x03\x04` for epub/docx, `\x89PNG` for image, JSON-parses for ipynb, non-empty for mp3/mp4), and a `Client().get(res.signed_view_url())` returns 200 with `Content-Length > 0`.
  - `--prune-orphans`: create a stray file under `MEDIA_ROOT/library/orphan.bin`, run `call_command('seed_library', '--prune-orphans', '--no-input')`, assert the stray is gone and a real row's file remains.
  - (`_media_root` autouse fixture already isolates `MEDIA_ROOT`.)

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest tests/test_library_manage.py::TestSeed -q`
Expected: FAIL — current seed writes 19-byte blobs / no `--prune-orphans`.

- [ ] **Step 3: Generate the media fixtures**

```bash
mkdir -p apps/library/management/commands/_seed_assets
ffmpeg -y -f lavfi -i anullsrc=r=44100:cl=mono -t 0.3 -q:a 9 apps/library/management/commands/_seed_assets/sample.mp3
ffmpeg -y -f lavfi -i color=c=black:s=64x64:d=0.3 -pix_fmt yuv420p apps/library/management/commands/_seed_assets/sample.mp4
```

Confirm both files are < 20 KB and non-empty.

- [ ] **Step 4: Implement** the seed + admin changes.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_manage.py -q`
Expected: PASS.

- [ ] **Step 6: Re-seed the dev database + prune** (not a test — the deliverable)

```bash
python manage.py migrate
python manage.py seed_library --flush --no-input
python manage.py seed_library --prune-orphans --no-input
```

Expected: 26ish rows, every file valid; the ~591 orphans in `media/library/` removed. (The worktree has no `media/` tree — run this against the main checkout's DB is out of scope; document that the command is ready and the human runs it in the main environment.)

- [ ] **Step 7: Commit**

```
git add apps/library/management/commands/seed_library.py apps/library/management/commands/_seed_assets apps/library/admin.py tests/test_library_manage.py
git commit -m "feat(library): valid seed files, --prune-orphans, richer admin" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

---

## Task 10: Full regression, verifier, docs

**Files:**
- Modify: `DESIGN_SYSTEM.md` (if it enumerates pages), `docs/superpowers/specs/2026-09-04-library-content-management-design.md` (tick a "delivered" note — optional)
- No new tests; this task is the integration gate.

- [ ] **Step 1: Full library test surface**

Run: `python -m pytest tests/test_library.py tests/test_library_manage.py tests/test_pages.py -q`
Expected: all PASS.

- [ ] **Step 2: Verifier**

Run: `python library_verify.py`
Expected: 56/56. If it dropped, fix the cause (likely `visible_resources` filter or a template var) before proceeding.

- [ ] **Step 3: Whole suite**

Run: `python -m pytest -q`
Expected: green apart from pre-existing, unrelated failures. If a media-pipeline suite fails only because the worktree lacks `media/` fixtures, record it as pre-existing/out-of-scope (per `ui_slice3_a11y_cwv_audit` memory) — do not "fix" it here.

- [ ] **Step 4: Migration check**

Run: `python manage.py makemigrations --check --dry-run`
Expected: "No changes detected" (0003 already covers everything).

- [ ] **Step 5: Docs**

If `DESIGN_SYSTEM.md` lists pages/surfaces, add a one-line entry for `/library/manage/` (SuperAdmin/Teacher content management; Alpine + DRF; signed media serving). Otherwise skip.

- [ ] **Step 6: Commit**

```
git add -A
git commit -m "chore(library): docs + regression pass for content-management slice" -m "Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>" -m "Claude-Session: https://claude.ai/code/session_016fgNA2VoEpvqhrXZu6Jwix"
```

- [ ] **Step 7: Update memory** (outside the repo) — refresh `library_page_server_rendered.md` (or a new `library_content_management.md`) with: the signed-URL serving model, `is_active`=published + `is_archived`, `can_manage` rule, `/library/manage/`, the seed rewrite, and that it was built in the `feat/library-content-management` worktree off `labs-slice-b`.

---

## Self-Review

**Spec coverage:** §1 root causes → Tasks 3/7 (reader wiring), 9 (valid files), 5/6 (privileged visibility via API), 8 (management UI), 1 (tenancy+offline model), 1 (`is_active`/`is_archived` split). §4 signed URLs → Tasks 2/3/6. §5 model → Task 1. §6 authz → Tasks 1/4. §7 viewset → Tasks 5/6. §8 serving → Task 3. §9 read pages → Task 7. §10 manage UI → Task 8. §11 seed → Task 9. §12 tests → every task + Task 10. §13 mechanics → worktree already created; script-loading in Tasks 7/8. §14 risks → documented, org-injection is optional in Task 8. **No gaps.**

**Placeholder scan:** the only deferred item is the optional org-scoped client injection in Task 8, explicitly allowed to ship as a documented tradeoff (spec §14). Everything else has concrete code or an appendix.

**Type consistency:** `make_file_token` / `read_file_token` signatures identical in Tasks 2/3/6. `can_manage(user)` used identically in Tasks 1/4/6. `signed_view_url()` / `signed_download_url()` (no args; `scope=` kw on the former) consistent in Tasks 2/3/6/7. `CanManageLibraryResource` consistent in Tasks 4/5/6. `?scope=manage` string consistent in Tasks 5/8. `data-lib-open` / `data-lib-offline` attributes consistent in Task 7 + Appendix G.

---

## Appendix A — `tests/test_library_manage.py` fixtures + `TestModel`

Use the fixtures and `TestModel` class exactly as drafted below (this is the file's opening content).

```python
"""Content-management, entitlement, signed-serving and offline tests for the Library."""
import json
import time
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import Organization, User
from apps.courses.models import Course
from apps.library.models import LibraryResource, library_upload_path


@pytest.fixture(autouse=True)
def _media_root(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path / "media")


@pytest.fixture
def org_a(db):
    return Organization.objects.create(name="Alpha School", slug="alpha")


@pytest.fixture
def org_b(db):
    return Organization.objects.create(name="Beta School", slug="beta")


@pytest.fixture
def superadmin(db):
    return User.objects.create_user(email="super@passmark.online", password="pw12345!",
                                    role="superadmin", first_name="Su", last_name="Per")


@pytest.fixture
def admin_a(db, org_a):
    return User.objects.create_user(email="admin_a@passmark.online", password="pw12345!",
                                    role="admin", organization=org_a, first_name="Ad", last_name="A")


@pytest.fixture
def teacher_a1(db, org_a):
    return User.objects.create_user(email="t_a1@passmark.online", password="pw12345!",
                                    role="teacher", organization=org_a, first_name="Tia", last_name="One")


@pytest.fixture
def teacher_a2(db, org_a):
    return User.objects.create_user(email="t_a2@passmark.online", password="pw12345!",
                                    role="teacher", organization=org_a, first_name="Tia", last_name="Two")


@pytest.fixture
def teacher_b(db, org_b):
    return User.objects.create_user(email="t_b@passmark.online", password="pw12345!",
                                    role="teacher", organization=org_b, first_name="Teo", last_name="Bee")


@pytest.fixture
def student_a(db, org_a):
    return User.objects.create_user(email="stud_a@passmark.online", password="pw12345!",
                                    role="student", organization=org_a, first_name="St", last_name="A")


@pytest.fixture
def course_a1(db, teacher_a1):
    return Course.objects.create(title="Course A1", slug="course-a1", description="d",
                                 instructor=teacher_a1, status="published", level="beginner")


def _pdf_bytes():
    return (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
            b"trailer<</Root 1 0 R>>\n%%EOF\n")


def make_resource(*, org=None, uploaded_by=None, courses=(), **kw):
    kw.setdefault("title", "Doc")
    kw.setdefault("access_level", LibraryResource.ACCESS_PUBLIC)
    res = LibraryResource(organization=org, uploaded_by=uploaded_by, **kw)
    res.file.save("doc.pdf", SimpleUploadedFile("doc.pdf", _pdf_bytes()), save=False)
    res.save()
    for c in courses:
        res.courses.add(c)
    return res


def api(user=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user=user)
    return c


@pytest.mark.django_db
class TestModel:
    def test_upload_path_scoped(self, org_a):
        res = LibraryResource(organization=org_a, title="X")
        p = library_upload_path(res, "My File.pdf")
        assert p.startswith(f"library/{org_a.slug}/{res.id}/") and p.endswith("my-file.pdf")

    def test_upload_path_global(self):
        res = LibraryResource(title="X")
        p = library_upload_path(res, "a b.PDF")
        assert p.startswith(f"library/global/{res.id}/") and p.endswith("a-b.pdf")

    def test_save_derives_type_and_size(self):
        res = make_resource(file_type="", file_size=0)
        res.refresh_from_db()
        assert res.file_type == "pdf" and res.file_size == len(_pdf_bytes())

    def test_save_keeps_explicit_type(self):
        make_resource(file_type="other").refresh_from_db()
        assert LibraryResource.objects.get().file_type == "other"

    def test_status_property(self):
        res = make_resource()
        assert res.status == "published"
        res.is_active = False
        assert res.status == "draft"
        res.is_archived = True
        assert res.status == "archived"

    def test_archive_forces_unpublish(self):
        res = make_resource(is_active=True, is_archived=True)
        res.refresh_from_db()
        assert res.is_active is False

    def test_can_manage_superadmin(self, superadmin, org_a):
        assert make_resource(org=org_a).can_manage(superadmin)
        assert make_resource(org=None).can_manage(superadmin)

    def test_can_manage_admin_same_org(self, admin_a, org_a, org_b):
        assert make_resource(org=org_a).can_manage(admin_a)
        assert not make_resource(org=org_b).can_manage(admin_a)
        assert not make_resource(org=None).can_manage(admin_a)

    def test_can_manage_teacher_own_upload(self, teacher_a1, teacher_a2, org_a):
        assert make_resource(org=org_a, uploaded_by=teacher_a1).can_manage(teacher_a1)
        assert not make_resource(org=org_a, uploaded_by=teacher_a2).can_manage(teacher_a1)

    def test_can_manage_teacher_course_linked(self, teacher_a1, teacher_a2, org_a, course_a1):
        res = make_resource(org=org_a, uploaded_by=teacher_a2, courses=[course_a1])
        assert res.can_manage(teacher_a1)

    def test_can_manage_denied(self, teacher_b, student_a, org_a):
        assert not make_resource(org=org_a, uploaded_by=teacher_b).can_manage(teacher_b)
        assert not make_resource(org=org_a, uploaded_by=student_a).can_manage(student_a)
```

## Appendix B — `TestSigning`

```python
from apps.library import signing


@pytest.mark.django_db
class TestSigning:
    def test_round_trip_view(self):
        tok = signing.make_file_token("abc123", scope="view", dl=False)
        assert signing.read_file_token(tok) == {"id": "abc123", "scope": "view", "dl": False}

    def test_round_trip_download_flag(self):
        tok = signing.make_file_token("abc123", dl=True)
        assert signing.read_file_token(tok)["dl"] is True

    def test_tampered_rejected(self):
        tok = signing.make_file_token("abc123")
        with pytest.raises(signing.InvalidFileToken):
            signing.read_file_token(tok[:-3] + "zzz")

    def test_view_token_expires(self, monkeypatch):
        tok = signing.make_file_token("abc123", scope="view")
        monkeypatch.setattr(signing, "_MAX_AGE_VIEW", -1)
        with pytest.raises(signing.InvalidFileToken):
            signing.read_file_token(tok)

    def test_offline_token_survives(self, monkeypatch):
        tok = signing.make_file_token("abc123", scope="offline")
        monkeypatch.setattr(signing, "_MAX_AGE_VIEW", -1)
        assert signing.read_file_token(tok)["scope"] == "offline"

    def test_model_signed_urls(self):
        res = make_resource()
        vu, du = res.signed_view_url(), res.signed_download_url()
        assert vu.startswith(f"/library/{res.id}/file/?t=")
        assert signing.read_file_token(du.split("t=", 1)[1])["dl"] is True
```

## Appendix C — `TestServing`

```python
@pytest.mark.django_db
class TestServing:
    def test_streams_bytes_and_accept_ranges(self):
        res = make_resource()
        r = Client().get(res.signed_view_url())
        assert r.status_code == 200
        assert b"".join(r.streaming_content) == _pdf_bytes()
        assert r["Accept-Ranges"] == "bytes"

    def test_range_request_returns_206(self):
        res = make_resource()
        r = Client().get(res.signed_view_url(), HTTP_RANGE="bytes=0-3")
        assert r.status_code == 206
        assert b"".join(r.streaming_content) == _pdf_bytes()[:4]

    def test_bad_token_404(self):
        res = make_resource()
        assert Client().get(f"/library/{res.id}/file/?t=nonsense").status_code == 404

    def test_token_resource_mismatch_404(self):
        a, b = make_resource(), make_resource()
        tok = a.signed_view_url().split("t=", 1)[1]
        assert Client().get(f"/library/{b.id}/file/?t={tok}").status_code == 404

    def test_download_flag_increments_count(self):
        res = make_resource()
        Client().get(res.signed_download_url())
        res.refresh_from_db()
        assert res.download_count == 1

    def test_legacy_download_redirects(self):
        res = make_resource()
        r = Client().get(f"/library/{res.id}/download/")
        assert r.status_code == 302 and "/file/?t=" in r["Location"]
```

## Appendix D — `TestSerializers`

```python
from apps.library.serializers import LibraryResourceDetailSerializer, LibraryResourceWriteSerializer
from rest_framework.test import APIRequestFactory


def _ctx(user):
    req = APIRequestFactory().get("/")
    req.user = user
    return {"request": req}


@pytest.mark.django_db
class TestSerializers:
    def test_detail_has_new_fields(self, student_a, org_a):
        res = make_resource(org=org_a, is_offline_available=True)
        data = LibraryResourceDetailSerializer(res, context=_ctx(student_a)).data
        for k in ("organization", "organization_name", "course_ids", "is_offline_available",
                  "is_archived", "status", "can_manage", "view_url", "download_url"):
            assert k in data
        assert data["status"] == "published"
        assert data["can_manage"] is False
        assert data["view_url"] and "/file/?t=" in data["view_url"]

    def test_can_manage_true_for_owner(self, teacher_a1, org_a):
        res = make_resource(org=org_a, uploaded_by=teacher_a1)
        assert LibraryResourceDetailSerializer(res, context=_ctx(teacher_a1)).data["can_manage"] is True

    def test_write_rejects_foreign_org(self, teacher_a1, org_b):
        s = LibraryResourceWriteSerializer(
            data={"title": "X", "organization": str(org_b.id), "access_level": "public"},
            context=_ctx(teacher_a1))
        assert not s.is_valid() and "organization" in s.errors

    def test_write_rejects_unowned_course(self, teacher_a1, teacher_a2):
        other = Course.objects.create(title="C2", slug="c2", description="d",
                                      instructor=teacher_a2, status="published", level="beginner")
        s = LibraryResourceWriteSerializer(
            data={"title": "X", "access_level": "public", "courses": [str(other.id)]},
            context=_ctx(teacher_a1))
        assert not s.is_valid() and "courses" in s.errors
```

## Appendix E — `TestListAPI` + `TestCreateAPI`

```python
@pytest.mark.django_db
class TestListAPI:
    def _seed(self, org_a, org_b):
        return {
            "global_pub": make_resource(org=None, title="G Pub"),
            "a_pub": make_resource(org=org_a, title="A Pub"),
            "a_reg": make_resource(org=org_a, title="A Reg", access_level="registered"),
            "a_prem": make_resource(org=org_a, title="A Prem", access_level="premium"),
            "a_draft": make_resource(org=org_a, title="A Draft", is_active=False),
            "b_pub": make_resource(org=org_b, title="B Pub"),
        }

    def _titles(self, resp):
        return {r["title"] for r in (resp.data["results"] if "results" in resp.data else resp.data)}

    def test_anonymous_sees_only_global_public(self, org_a, org_b):
        self._seed(org_a, org_b)
        assert self._titles(api().get("/api/v1/library/")) == {"G Pub"}

    def test_student_sees_org_public_and_registered(self, org_a, org_b, student_a):
        self._seed(org_a, org_b)
        got = self._titles(api(student_a).get("/api/v1/library/"))
        assert got == {"G Pub", "A Pub", "A Reg"}

    def test_teacher_sees_premium(self, org_a, org_b, teacher_a1):
        self._seed(org_a, org_b)
        assert "A Prem" in self._titles(api(teacher_a1).get("/api/v1/library/"))

    def test_scope_manage_teacher(self, org_a, org_b, teacher_a1, teacher_a2, course_a1):
        mine = make_resource(org=org_a, uploaded_by=teacher_a1, is_active=False, title="Mine")
        linked = make_resource(org=org_a, uploaded_by=teacher_a2, courses=[course_a1], title="Linked")
        make_resource(org=org_a, uploaded_by=teacher_a2, title="NotMine")
        make_resource(org=None, title="Global")
        got = self._titles(api(teacher_a1).get("/api/v1/library/?scope=manage"))
        assert got == {"Mine", "Linked"}

    def test_scope_manage_student_empty(self, org_a, student_a):
        make_resource(org=org_a, uploaded_by=student_a)
        r = api(student_a).get("/api/v1/library/?scope=manage")
        assert (r.data["results"] if "results" in r.data else r.data) == []


@pytest.mark.django_db
class TestCreateAPI:
    def _payload(self, **over):
        d = {"title": "Uploaded", "description": "d", "access_level": "public",
             "file": SimpleUploadedFile("x.pdf", _pdf_bytes(), content_type="application/pdf")}
        d.update(over)
        return d

    def test_teacher_creates(self, teacher_a1, org_a):
        r = api(teacher_a1).post("/api/v1/library/", self._payload(), format="multipart")
        assert r.status_code == 201
        res = LibraryResource.objects.get(title="Uploaded")
        assert res.uploaded_by_id == teacher_a1.id
        assert res.organization_id == org_a.id
        assert res.file_type == "pdf"
        assert res.status == "draft"

    def test_student_cannot_create(self, student_a):
        r = api(student_a).post("/api/v1/library/", self._payload(), format="multipart")
        assert r.status_code == 403

    def test_teacher_cannot_target_foreign_org(self, teacher_a1, org_b):
        r = api(teacher_a1).post("/api/v1/library/",
                                 self._payload(organization=str(org_b.id)), format="multipart")
        assert r.status_code == 400

    def test_create_requires_file(self, teacher_a1):
        p = self._payload()
        p.pop("file")
        r = api(teacher_a1).post("/api/v1/library/", p, format="multipart")
        assert r.status_code == 400 and "file" in r.data
```

## Appendix F — `TestLifecycleAPI` + `TestAccessAPI`

```python
@pytest.mark.django_db
class TestLifecycleAPI:
    def test_publish_unpublish_by_manager(self, teacher_a1, org_a):
        res = make_resource(org=org_a, uploaded_by=teacher_a1, is_active=False)
        r = api(teacher_a1).post(f"/api/v1/library/{res.id}/publish/")
        assert r.status_code == 200 and r.data["status"] == "published"
        r = api(teacher_a1).post(f"/api/v1/library/{res.id}/unpublish/")
        assert r.data["status"] == "draft"

    def test_publish_denied_for_non_manager(self, teacher_a1, teacher_a2, org_a):
        res = make_resource(org=org_a, uploaded_by=teacher_a1, is_active=False)
        assert api(teacher_a2).post(f"/api/v1/library/{res.id}/publish/").status_code == 403

    def test_archive_restore(self, teacher_a1, org_a):
        res = make_resource(org=org_a, uploaded_by=teacher_a1)
        r = api(teacher_a1).post(f"/api/v1/library/{res.id}/archive/")
        assert r.data["status"] == "archived"
        res.refresh_from_db()
        assert res.is_active is False
        r = api(teacher_a1).post(f"/api/v1/library/{res.id}/restore/")
        assert r.data["status"] == "draft"

    def test_delete_teacher_forbidden_admin_ok(self, teacher_a1, admin_a, org_a):
        res = make_resource(org=org_a, uploaded_by=teacher_a1)
        assert api(teacher_a1).delete(f"/api/v1/library/{res.id}/").status_code == 403
        assert api(admin_a).delete(f"/api/v1/library/{res.id}/").status_code == 204


@pytest.mark.django_db
class TestAccessAPI:
    def _get_and_fetch(self, user, res, ttl=None):
        url = f"/api/v1/library/{res.id}/access/" + (f"?ttl={ttl}" if ttl else "")
        r = api(user).get(url)
        return r

    def test_entitled_student_gets_working_urls(self, student_a, org_a):
        res = make_resource(org=org_a)
        r = self._get_and_fetch(student_a, res)
        assert r.status_code == 200
        f = Client().get(r.data["view_url"])
        assert f.status_code == 200 and b"".join(f.streaming_content) == _pdf_bytes()

    def test_premium_denied_for_student_ok_for_teacher(self, student_a, teacher_a1, org_a):
        res = make_resource(org=org_a, access_level="premium")
        assert self._get_and_fetch(student_a, res).status_code == 403
        assert self._get_and_fetch(teacher_a1, res).status_code == 200

    def test_unpublished_denied_for_non_manager_ok_for_manager(self, student_a, teacher_a1, org_a):
        res = make_resource(org=org_a, uploaded_by=teacher_a1, is_active=False)
        assert self._get_and_fetch(student_a, res).status_code == 403
        r = self._get_and_fetch(teacher_a1, res)
        assert r.status_code == 200
        assert Client().get(r.data["view_url"]).status_code == 200

    def test_offline_ttl_survives_view_expiry(self, student_a, org_a, monkeypatch):
        res = make_resource(org=org_a)
        r = self._get_and_fetch(student_a, res, ttl="offline")
        from apps.library import signing
        monkeypatch.setattr(signing, "_MAX_AGE_VIEW", -1)
        assert Client().get(r.data["view_url"]).status_code == 200
        # a plain view token would now be dead
        v = self._get_and_fetch(student_a, res)  # 403? no — still entitled, returns urls
        assert Client().get(v.data["view_url"]).status_code == 404
```

> `test_offline_ttl_survives_view_expiry` note: the second `access` call still returns 200 with URLs (the user stays entitled); it is the *view-scoped token* inside it that `library_file` now rejects. Keep the assertion on the fetched file response, not the `access` status.

---

## Appendix G — `static/js/library/reader.js`

```js
/* PassMark — Library reading + offline-save wiring.
   Progressive enhancement: with JS off the page's <a … download> links work. */
(function () {
  'use strict';

  function token() {
    return (window.Auth && Auth.getToken && Auth.getToken()) || '';
  }

  function openResource(el) {
    var url = el.getAttribute('data-url');
    var dl = el.getAttribute('data-download') || url;
    var kind = (el.getAttribute('data-kind') || '').toLowerCase();
    var title = el.getAttribute('data-title') || '';
    if (!url) return;
    if (kind === 'pdf' && window.AlPdf) {
      AlPdf.open(url, title, { download: dl });
      return;
    }
    var mediaKind = kind === 'mp4' ? 'video'
      : kind === 'mp3' ? 'audio'
      : kind === 'image' ? 'image'
      : (kind === 'doc' || kind === 'docx') ? 'doc'
      : '';
    if (mediaKind && window.AlMedia) {
      AlMedia.open(url, title, { kind: mediaKind, download: dl });
      return;
    }
    window.location.href = dl;            // last-resort
  }

  async function isCached(url) {
    try {
      if (!window.AlOffline || !('caches' in window)) return false;
      var hit = await caches.match(url, { cacheName: AlOffline.MEDIA_CACHE });
      return !!hit;
    } catch (e) { return false; }
  }

  function setOfflineLabel(el, saved) {
    el.dataset.saved = saved ? '1' : '';
    el.textContent = saved
      ? (window.gettext ? gettext('Saved — opens offline') : 'Saved — opens offline')
      : (window.gettext ? gettext('Save for offline') : 'Save for offline');
  }

  async function toggleOffline(el) {
    var apiAccess = el.getAttribute('data-api-access');
    var current = el.getAttribute('data-url');
    if (el.dataset.saved) {
      try { await AlOffline.deleteMedia([current]); } catch (e) {}
      setOfflineLabel(el, false);
      return;
    }
    el.disabled = true;
    try {
      var res = await fetch(apiAccess + '?ttl=offline', {
        headers: token() ? { Authorization: 'Bearer ' + token() } : {},
      });
      if (!res.ok) throw new Error('access ' + res.status);
      var data = await res.json();
      await AlOffline.cacheMedia([data.view_url]);
      el.setAttribute('data-url', data.view_url);   // point future opens at the cached copy
      setOfflineLabel(el, true);
    } catch (e) {
      console.warn('offline save failed', e);
      alert(window.gettext ? gettext('Could not save for offline.') : 'Could not save for offline.');
    } finally {
      el.disabled = false;
    }
  }

  function init() {
    document.querySelectorAll('[data-lib-open]').forEach(function (el) {
      el.addEventListener('click', function () { openResource(el); });
    });
    document.querySelectorAll('[data-lib-offline]').forEach(async function (el) {
      el.hidden = false;                       // reveal only when JS is present
      if (await isCached(el.getAttribute('data-url'))) setOfflineLabel(el, true);
      el.addEventListener('click', function () { toggleOffline(el); });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else { init(); }

  window.LibraryReader = { openResource: openResource };
})();
```

## Appendix H — `/library/manage/` page

### `templates/library/manage.html` (structure — fill Tailwind classes to match `templates/labs/index.html` conventions)

```django
{% extends "base.html" %}
{% load i18n static %}
{% block title %}{% trans "Manage Library" %} — PassMark Online{% endblock %}
{% block nav_library %}nav-active{% endblock %}

{% block content %}
<div id="lib-manage" class="al-page py-8" x-data="libraryManage()" x-init="init()">
  <header class="mb-6 flex items-start justify-between gap-4 flex-wrap">
    <div>
      <p class="text-xs font-mono text-green uppercase tracking-widest mb-1">{% trans "Digital Library" %}</p>
      <h1 class="font-display font-bold text-2xl text-text">{% trans "Manage resources" %}</h1>
      <p class="text-muted2 text-sm mt-1">{% trans "Upload, edit, publish and archive learning materials." %}</p>
    </div>
    <button type="button" @click="openCreate()"
      class="bg-sky text-white text-sm font-semibold rounded-xl px-4 py-2.5 hover:bg-sky/90">
      {% trans "Upload resource" %}
    </button>
  </header>

  <template x-if="forbidden">
    <div class="bg-surf2 border border-border rounded-2xl p-6 text-sm text-muted2">
      {% trans "You don't have permission to manage library resources." %}
    </div>
  </template>

  <div x-show="!forbidden">
    <div class="flex flex-wrap gap-3 mb-4">
      <input type="search" x-model="q" @input.debounce.300ms="reload()"
             placeholder="{% trans 'Search title, author…' %}"
             class="flex-1 min-w-[12rem] bg-surface border border-border rounded-xl px-3 py-2 text-sm" />
      <select x-model="status" @change="reload()" class="lib-select bg-surface border border-border rounded-xl px-3 py-2 text-sm">
        <option value="">{% trans "All statuses" %}</option>
        <option value="draft">{% trans "Draft" %}</option>
        <option value="published">{% trans "Published" %}</option>
        <option value="archived">{% trans "Archived" %}</option>
      </select>
    </div>

    <div class="overflow-x-auto border border-border rounded-2xl">
      <table class="w-full text-sm">
        <thead class="bg-surf2 text-muted text-xs uppercase tracking-wide">
          <tr>
            <th class="text-left px-3 py-2">{% trans "Title" %}</th>
            <th class="text-left px-3 py-2">{% trans "Type" %}</th>
            <th class="text-left px-3 py-2">{% trans "Scope" %}</th>
            <th class="text-left px-3 py-2">{% trans "Access" %}</th>
            <th class="text-left px-3 py-2">{% trans "Status" %}</th>
            <th class="text-left px-3 py-2">{% trans "Offline" %}</th>
            <th class="text-right px-3 py-2">{% trans "Downloads" %}</th>
            <th class="px-3 py-2"></th>
          </tr>
        </thead>
        <tbody>
          <template x-for="row in rows" :key="row.id">
            <tr class="border-t border-border">
              <td class="px-3 py-2" x-text="row.title"></td>
              <td class="px-3 py-2 uppercase text-xs" x-text="row.file_type"></td>
              <td class="px-3 py-2 text-xs" x-text="row.organization_name || '{% trans "Global" %}'"></td>
              <td class="px-3 py-2 text-xs" x-text="row.access_level"></td>
              <td class="px-3 py-2 text-xs" x-text="row.status"></td>
              <td class="px-3 py-2 text-xs" x-text="row.is_offline_available ? '✓' : ''"></td>
              <td class="px-3 py-2 text-right" x-text="row.download_count"></td>
              <td class="px-3 py-2 text-right whitespace-nowrap">
                <button class="text-xs text-sky hover:underline" @click="preview(row)">{% trans "Preview" %}</button>
                <button class="text-xs text-sky hover:underline ml-2" @click="openEdit(row)">{% trans "Edit" %}</button>
                <button class="text-xs text-muted2 hover:underline ml-2"
                        x-text="row.status === 'published' ? '{% trans "Unpublish" %}' : '{% trans "Publish" %}'"
                        @click="togglePublish(row)"></button>
                <button class="text-xs text-muted2 hover:underline ml-2"
                        x-text="row.status === 'archived' ? '{% trans "Restore" %}' : '{% trans "Archive" %}'"
                        @click="toggleArchive(row)"></button>
                <button x-show="row.can_delete" class="text-xs text-error hover:underline ml-2"
                        @click="destroy(row)">{% trans "Delete" %}</button>
              </td>
            </tr>
          </template>
          <template x-if="!loading && rows.length === 0">
            <tr><td colspan="8" class="px-3 py-6 text-center text-muted2">{% trans "No resources yet." %}</td></tr>
          </template>
        </tbody>
      </table>
    </div>
  </div>

  {# ── Drawer ─────────────────────────────────────────── #}
  <div x-show="drawer" x-cloak class="fixed inset-0 z-[470]">
    <div class="absolute inset-0 bg-black/40" @click="drawer=false"></div>
    <div class="absolute inset-y-0 right-0 w-full max-w-md bg-surface border-l border-border p-6 overflow-y-auto">
      <h2 class="font-display font-semibold text-lg mb-4"
          x-text="form.id ? '{% trans "Edit resource" %}' : '{% trans "Upload resource" %}'"></h2>
      <form @submit.prevent="submit()" class="space-y-3">
        <input type="file" x-ref="file" @change="form._file = $refs.file.files[0]"
               class="block w-full text-xs" :required="!form.id" />
        <template x-for="f in ['title','author','publisher','isbn','category','subject']" :key="f">
          <input x-model="form[f]" :placeholder="f" class="w-full bg-surf2 border border-border rounded-lg px-3 py-2 text-sm" />
        </template>
        <textarea x-model="form.description" placeholder="{% trans 'Description' %}"
                  class="w-full bg-surf2 border border-border rounded-lg px-3 py-2 text-sm" rows="3"></textarea>
        <input x-model.number="form.publication_year" type="number" placeholder="{% trans 'Year' %}"
               class="w-full bg-surf2 border border-border rounded-lg px-3 py-2 text-sm" />
        <input x-model="form._tags" placeholder="{% trans 'Tags (comma separated)' %}"
               class="w-full bg-surf2 border border-border rounded-lg px-3 py-2 text-sm" />
        <select x-model="form.language" class="lib-select w-full bg-surf2 border border-border rounded-lg px-3 py-2 text-sm">
          <template x-for="[code,label] in languages" :key="code"><option :value="code" x-text="label"></option></template>
        </select>
        <select x-model="form.access_level" class="lib-select w-full bg-surf2 border border-border rounded-lg px-3 py-2 text-sm">
          <option value="public">{% trans "Public" %}</option>
          <option value="registered">{% trans "Registered users" %}</option>
          <option value="premium">{% trans "Premium" %}</option>
        </select>
        <select x-show="isSuperadmin" x-model="form.organization"
                class="lib-select w-full bg-surf2 border border-border rounded-lg px-3 py-2 text-sm">
          <option value="">{% trans "Global (all institutions)" %}</option>
          <template x-for="o in organizations" :key="o.id"><option :value="o.id" x-text="o.name"></option></template>
        </select>
        <select multiple x-model="form.courses" class="w-full bg-surf2 border border-border rounded-lg px-3 py-2 text-sm">
          <template x-for="c in courses" :key="c.id"><option :value="c.id" x-text="c.title"></option></template>
        </select>
        <label class="flex items-center gap-2 text-sm">
          <input type="checkbox" x-model="form.is_offline_available" /> {% trans "Available for offline access" %}
        </label>
        <template x-if="error"><p class="text-xs text-error" x-text="error"></p></template>
        <div class="flex gap-2 pt-2">
          <button type="submit" class="bg-sky text-white text-sm font-semibold rounded-xl px-4 py-2">{% trans "Save" %}</button>
          <button type="button" @click="drawer=false" class="text-sm text-muted2 px-4 py-2">{% trans "Cancel" %}</button>
        </div>
      </form>
    </div>
  </div>
</div>
{% endblock %}

{% block extra_js %}
<script src="{% static 'js/library/reader.js' %}?v=1"></script>
<script src="{% static 'js/library/manage.js' %}?v=1"></script>
{% endblock %}
```

### `static/js/library/manage.js`

```js
/* PassMark — Library management page (Alpine + DRF, Bearer auth). */
window.libraryManage = function () {
  const LANGS = [
    ['en','English'],['fr','French'],['ar','Arabic'],['pt','Portuguese'],['sw','Swahili'],
    ['ha','Hausa'],['yo','Yoruba'],['ig','Igbo'],['am','Amharic'],['zu','Zulu'],['mul','Multilingual'],
  ];
  const blankForm = () => ({
    id: null, title: '', description: '', author: '', publisher: '', isbn: '',
    category: '', subject: '', publication_year: null, language: 'en',
    access_level: 'public', organization: '', courses: [],
    is_offline_available: false, _file: null, _tags: '',
  });
  const auth = () => (window.Auth && Auth.getToken && Auth.getToken()) || '';
  const hdrs = () => auth() ? { Authorization: 'Bearer ' + auth() } : {};

  return {
    rows: [], loading: true, forbidden: false, drawer: false, error: '',
    q: '', status: '',
    languages: LANGS, courses: [], organizations: [], isSuperadmin: false,
    form: blankForm(),

    async init() {
      if (!auth()) { location.href = '/login/'; return; }
      await Promise.all([this.reload(), this.loadAux()]);
    },

    async reload() {
      this.loading = true;
      const p = new URLSearchParams({ scope: 'manage' });
      if (this.q) p.set('search', this.q);
      const r = await fetch('/api/v1/library/?' + p.toString(), { headers: hdrs() });
      if (r.status === 401) { location.href = '/login/'; return; }
      if (r.status === 403) { this.forbidden = true; this.loading = false; return; }
      const data = await r.json();
      let rows = data.results || data;
      if (this.status) rows = rows.filter(x => x.status === this.status);
      rows.forEach(x => { x.can_delete = this.isSuperadmin || x._can_delete; });
      this.rows = rows;
      this.loading = false;
    },

    async loadAux() {
      try {
        const me = await (await fetch('/api/v1/users/me/', { headers: hdrs() })).json();
        this.isSuperadmin = me.role === 'superadmin';
        const c = await (await fetch('/api/v1/courses/?page_size=200', { headers: hdrs() })).json();
        this.courses = (c.results || c).map(x => ({ id: x.id, title: x.title }));
        if (this.isSuperadmin) {
          const o = await (await fetch('/api/v1/organizations/?page_size=200', { headers: hdrs() })).json();
          this.organizations = (o.results || o).map(x => ({ id: x.id, name: x.name }));
        }
      } catch (e) { console.warn('aux load failed', e); }
    },

    openCreate() { this.form = blankForm(); this.error = ''; this.drawer = true; },
    openEdit(row) {
      this.form = Object.assign(blankForm(), row, {
        _file: null, _tags: (row.tags || []).join(', '),
        organization: row.organization || '',
        courses: (row.course_ids || []).map(String),
      });
      this.error = ''; this.drawer = true;
    },

    _body() {
      const f = this.form;
      const fd = new FormData();
      ['title','description','author','publisher','isbn','category','subject',
       'language','access_level'].forEach(k => fd.append(k, f[k] ?? ''));
      if (f.publication_year) fd.append('publication_year', f.publication_year);
      fd.append('is_offline_available', f.is_offline_available ? 'true' : 'false');
      if (this.isSuperadmin) fd.append('organization', f.organization || '');
      (f.courses || []).forEach(c => fd.append('courses', c));
      const tags = f._tags.split(',').map(s => s.trim()).filter(Boolean);
      tags.forEach(t => fd.append('tags', t));           // DRF ListField-style
      if (f._file) fd.append('file', f._file);
      return fd;
    },

    async submit() {
      this.error = '';
      const editing = !!this.form.id;
      const url = editing ? `/api/v1/library/${this.form.id}/` : '/api/v1/library/';
      const r = await fetch(url, { method: editing ? 'PATCH' : 'POST', headers: hdrs(), body: this._body() });
      if (r.ok) { this.drawer = false; await this.reload(); return; }
      try {
        const e = await r.json();
        this.error = Object.entries(e).map(([k, v]) => `${k}: ${[].concat(v).join(' ')}`).join(' · ');
      } catch (_) { this.error = 'Save failed (' + r.status + ')'; }
    },

    async _act(row, action) {
      const r = await fetch(`/api/v1/library/${row.id}/${action}/`, { method: 'POST', headers: hdrs() });
      if (r.ok) await this.reload();
      else alert('Action failed (' + r.status + ')');
    },
    togglePublish(row) { this._act(row, row.status === 'published' ? 'unpublish' : 'publish'); },
    toggleArchive(row) { this._act(row, row.status === 'archived' ? 'restore' : 'archive'); },

    async destroy(row) {
      if (!confirm(gettext ? gettext('Delete this resource permanently?') : 'Delete this resource permanently?')) return;
      const r = await fetch(`/api/v1/library/${row.id}/`, { method: 'DELETE', headers: hdrs() });
      if (r.status === 204) await this.reload();
      else alert('Delete failed (' + r.status + ')');
    },

    async preview(row) {
      const r = await fetch(`/api/v1/library/${row.id}/access/`, { headers: hdrs() });
      if (!r.ok) { alert('Cannot preview (' + r.status + ')'); return; }
      const d = await r.json();
      const el = document.createElement('span');
      el.setAttribute('data-url', d.view_url);
      el.setAttribute('data-download', d.download_url);
      el.setAttribute('data-kind', row.file_type);
      el.setAttribute('data-title', row.title);
      window.LibraryReader.openResource(el);
    },
  };
};
```

> **`_can_delete` / `can_delete`:** if adding a per-row delete flag to the serializer is undesirable, keep it simple — `can_delete = this.isSuperadmin` only in `reload()`, and let the API 403 handle admins who try from another surface. The management table's Delete button is then SuperAdmin-only; org-Admins delete via Django admin. Pick one and note it. (Recommended: add `can_delete` to `LibraryResourceDetailSerializer` as `SerializerMethodField` mirroring `CanManageLibraryResource.has_object_permission` for `DELETE`, so admins get the button too.)

> **`/api/v1/users/me/`:** confirm this endpoint exists on `UserViewSet` (common DRF `@action`). If not, derive `isSuperadmin` from a `me` field the library list response can include, or from a small `/api/v1/auth/me/`-style call already used elsewhere in the app (grep `users/me` / `getMe` in `static/js`). Wire to whatever the app already uses.

---

## Execution notes

- The worktree `feat/library-content-management` is already created off `labs-slice-b` (`feba637`) — do not create another.
- Tasks are strictly ordered by dependency; do not parallelise (later tasks import earlier symbols).
- After Task 10, use `superpowers:finishing-a-development-branch` to decide integration (PR vs merge).


