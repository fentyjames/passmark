# Digital Library — Content Management + Readable Resources

**Date:** 2026-09-04
**Branch:** `feat/library-content-management` (off `labs-slice-b`)
**Status:** Design approved; ready for implementation planning

---

## 1. Problem

`/library/` lists 26 seeded "offline resources" but none can actually be
opened or read, and there is no way for authorized staff to add, edit, or
manage the collection. Root causes, established by inspection:

1. **No in-app reader is wired up.** `templates/library/detail.html` renders
   a bare `<a href="{{ resource.file.url }}">` for "Preview". Video (`mp4`)
   and audio (`mp3`) resources have no preview control at all — only a
   Download button. The project already ships global `AlPdf.open()` and
   `AlMedia.open()` viewers (loaded on every page via
   `templates/partials/pdf_viewer.html` and `templates/partials/media_viewer.html`)
   but the Library does not call them.
2. **The seeded files are invalid.** `media/library/` contains ~591 files
   from repeated `seed_library` runs; the live rows mostly point at
   19-byte placeholder files that are not valid PDFs/media, so any viewer
   fails to render them.
3. **`request.user` is always anonymous on the server-rendered pages.** App
   auth is a client-side JWT in `localStorage` (no Django session), so
   `apps/library/views_web.py::_privileged()` is always `False`. Premium and
   inactive resources are therefore invisible to everyone through the web
   UI, including a SuperAdmin.
4. **No management workflow.** No upload / edit / publish / delete UI. The
   DRF `LibraryViewSet` has `create`/`update` but only a blanket
   `IsTeacherOrAbove` gate: any teacher can edit any resource in any
   institution, there is no tenant or course scoping, and nothing in the
   product calls these endpoints.
5. **No tenancy or offline model.** `LibraryResource` has no `organization`
   FK, no course-authorization link, and no offline-availability flag. The
   offline subsystem (`AlOffline`, `sw.js` `MEDIA_CACHE`) only knows about
   lessons.
6. **`is_active` is overloaded** as both "published" and "not archived".

## 2. Goals

- Every resource in the Library can be **read/opened in place** (PDF, image,
  video, audio, doc/sheet) and downloaded, subject to authorization.
- **SuperAdmin** can manage resources across **all** institutions.
- **Teacher** can manage resources **for their own institution** when they
  either uploaded the resource **or** are the instructor of a linked course.
- **Admin** can manage resources within their own institution.
- Authorized users can: upload new materials; edit title, description,
  subject/course, category, instructor/author, and metadata; upload or
  replace the file; publish/unpublish; mark for offline; preview/read/
  download; archive/restore; hard-delete (SuperAdmin / org Admin only).
- Uploaded files are stored through Django's configured media storage and
  served with authorization + tenant/role enforcement.
- Existing Library UI and offline behaviour keep working, including with
  JavaScript disabled.
- Tests cover create, upload, open/read, download, and offline access by
  authorized users, plus the denial cases.

## 3. Non-goals (YAGNI)

- Custom EPUB or `.ipynb` readers — those stay download-only (open in an
  ereader / the Code Labs).
- Service-worker precache manifest for the flagged offline set — offline is
  per-resource, learner-initiated, reusing `AlOffline.cacheMedia`.
- Any new session / cookie authentication mechanism — the management UI is
  API-driven with the existing Bearer token, like `/labs/` and `/studio/`.
- Bulk import, resource-file version history, multi-step approval beyond
  draft → published, and any change to `extracted_text` / `embedding_vector`.

## 4. Architecture overview

```
Reading path (JS-optional, unchanged surface)
  /library/                 server-rendered list  — global published only
  /library/<uuid>/          server-rendered detail — mints signed file URLs
  /library/<uuid>/file/?t=  signed streaming view  — Range-aware, no auth lookup
       ▲ opened by <a download> fallback, or AlPdf/AlMedia (JS)

Management path (API-driven, Bearer token)
  /library/manage/          static Alpine page (templates/library/manage.html)
       │  fetch(Authorization: Bearer <jwt>)
       ▼
  /api/v1/library/          DRF LibraryViewSet
       - list/retrieve      entitlement + tenant filtered; ?scope=manage
       - create/update      CanManageLibraryResource, multipart upload
       - publish/unpublish/archive/restore   @action
       - access             @action → { view_url, download_url } (signed)
       - destroy            SuperAdmin / org Admin only
```

### Key decision: signed short-lived URLs for file access

`request.user` cannot be trusted on plain page loads or on `<img>` /
`<video>` / `<a>` requests (no session, and a Bearer header cannot ride
those). So file access is mediated by a **signed URL**:

- `GET /api/v1/library/<id>/access/` (Bearer-authenticated) returns
  `{ view_url, download_url }`. Each is `/library/<id>/file/?t=<token>` where
  `<token>` is `django.core.signing.TimestampSigner(salt='library.file')
  .sign_object({'id': <pk>, 'scope': 'view'|'offline', 'dl': bool})`. The
  signed payload carries its own `scope`, so it cannot be forged into a
  longer-lived one. The endpoint returns the URLs **only** when the caller
  is entitled (published, non-archived, `access_level` allows them, and
  `organization ∈ {NULL, caller's org}`) **or** is a manager of the
  resource. `?ttl=offline` on the request produces an `offline`-scoped
  `view_url`.
- `GET /library/<id>/file/?t=…` validates the signature only — no DB user
  lookup: `unsign_object(t, max_age=2_592_000)` (30-day ceiling), then
  reject (404) if `scope == 'view'` and the token is older than 900s
  (recompute age from the payload timestamp) or if the resource has no
  file. Streams with Django 5's native `FileResponse` Range support. When
  the payload's `dl` is true it sets `as_attachment=True` and increments
  `download_count` (atomic `F()`); otherwise it is a plain inline response
  (view counting stays on the detail page).
- The **server-rendered** detail and list views mint signed `view_url` /
  `download_url` **inline at render time** for the anonymous-visible set, so
  the JS-off path keeps working with no API round-trip. Premium, unpublished,
  and org-scoped resources are never server-rendered; they are reachable
  only through the authenticated `/access/` path.

This adds no new auth mechanism, works uniformly for `<a>`, `<img>`,
`<video>`, `AlPdf`, `AlMedia`, and `AlOffline.cacheMedia`, and genuinely
gates premium / unpublished / cross-tenant files (the raw `/media/…` URL is
never referenced by the product any more).

## 5. Data model changes

`apps/library/models.py` — new migration `0003_library_content_management`.

New fields on `LibraryResource`:

| Field | Definition | Notes |
|---|---|---|
| `organization` | `FK('accounts.Organization', null=True, blank=True, on_delete=SET_NULL, related_name='library_resources')` | `NULL` = global / shared library (SuperAdmin-owned). Non-null = one institution. |
| `courses` | `ManyToManyField('courses.Course', blank=True, related_name='library_resources')` | Optional curriculum links. Drives teacher authorization and course-based surfacing. |
| `is_offline_available` | `BooleanField(default=False)` | Gates the learner "Save for offline" control. |
| `is_archived` | `BooleanField(default=False)` | Archive state, separate from publish. |
| `updated_by` | `FK(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=SET_NULL, related_name='updated_resources')` | Audit trail; set by the viewset on write. |

Status semantics (no rename, to avoid churning existing filters/tests):

- `is_active` continues to mean **published**. Publish → `is_active=True`;
  unpublish → `is_active=False`.
- `is_archived=True` is the archive flag; archiving also forces
  `is_active=False`. Restore → `is_archived=False` (stays unpublished until
  explicitly re-published).
- New read-only `status` property returns `'draft'` / `'published'` /
  `'archived'` for display.
- "Visible to a normal user" = `is_active=True, is_archived=False` +
  entitlement + tenancy.

File handling:

- `file` uses a callable `upload_to` → `library_upload_path(instance, name)`
  returning `library/<org-slug-or-"global">/<resource-uuid>/<sanitized-name>`.
  Ends the flat-directory collision problem.
- `file_type` and `file_size` are **derived on `save()`** from the uploaded
  file (extension → `TYPE_CHOICES`, `file.size` → bytes) unless explicitly
  provided. Uploaders no longer hand-enter them.

Model helpers:

- `LibraryResource.can_manage(user) -> bool` — the single source of truth
  for management authorization (see §6), reused by the permission class,
  the serializer, and templates.
- `LibraryResource.signed_view_url()` / `signed_download_url()` — build the
  `/library/<id>/file/?t=…` URLs.

Data migration (in the same migration file or a follow-on `0004`):

- Existing rows → `organization = NULL` (global), `is_archived = False`.
  `is_active` left untouched. `courses` left empty.

## 6. Authorization

New `apps/library/permissions.py`:

```python
class CanManageLibraryResource(BasePermission):
    # list / retrieve  -> IsActiveUser (unchanged)
    # create           -> user.has_role_or_above('teacher')
    # update / partial_update / publish / unpublish / archive / restore
    #                  -> obj.can_manage(user)
    # destroy          -> user.role == 'superadmin'
    #                     OR (user.has_role_or_above('admin')
    #                         AND obj.organization_id == user.organization_id)
```

`LibraryResource.can_manage(user)`:

- Not authenticated / below teacher → `False`.
- `user.role == 'superadmin'` → `True` (all institutions, incl. global).
- `user.has_role_or_above('admin')` → `True` iff
  `resource.organization_id == user.organization_id`.
- Teacher → `True` iff **all** of:
  - `resource.organization_id == user.organization_id`
    (a teacher never manages global `organization IS NULL` resources), **and**
  - `resource.uploaded_by_id == user.id`
    **or** `resource.courses.filter(instructor=user).exists()`.

Create-time scoping (serializer + `perform_create`):

- `uploaded_by` = request user; `updated_by` = request user on every write.
- SuperAdmin may set `organization` to any org or leave it `NULL` (global).
- Admin / Teacher: `organization` is forced to `user.organization`; an
  attempt to set `NULL` or another org is a validation error.
- `courses` choices are validated against
  `Course.objects.filter(instructor=user)` for teachers (SuperAdmin/Admin:
  any course, Admin limited to their org's courses).

## 7. DRF `LibraryViewSet` changes (`apps/library/views.py`)

- Add `parser_classes = [MultiPartParser, FormParser, JSONParser]` for file
  upload.
- `permission_classes` / `get_permissions()` → `CanManageLibraryResource`
  for write actions, `IsActiveUser` for read.
- `get_queryset()`:
  - Base: `select_related('organization', 'uploaded_by').prefetch_related('courses')`.
  - `?scope=manage` → resources the caller `can_manage` (drafts + archived
    included). Implemented as: superadmin → all; admin → own org; teacher →
    `Q(organization=user.organization) & (Q(uploaded_by=user) | Q(courses__instructor=user))`, distinct.
  - Default (reading): `is_active=True, is_archived=False`, then
    `access_level` gate (anonymous → `public`; below teacher →
    `public`/`registered`; teacher+ → all), then
    `Q(organization__isnull=True) | Q(organization=user.organization)`.
- `get_serializer_class()`: `list` → list serializer; `retrieve` → detail
  serializer (adds `organization`, `organization_name`, `course_ids`,
  `is_offline_available`, `is_archived`, `status`, `can_manage`, `view_url`,
  `download_url`); `create`/`update`/`partial_update` → write serializer
  (adds `organization`, `courses`, `is_offline_available`; `file` optional
  on update so metadata-only edits are allowed).
- `perform_create` / `perform_update`: set `uploaded_by` / `updated_by`,
  apply org scoping, derive `file_type` / `file_size`.
- New `@action`s (all `detail=True`, `POST`, `CanManageLibraryResource`):
  `publish`, `unpublish`, `archive`, `restore`.
- New `@action(detail=True, methods=['get']) access` → `{ view_url,
  download_url }` (signed) when the caller may access the resource, else
  403.
- Keep the existing `download` action but route it through the signed
  download URL (302 redirect) so there is one serving path.
- Keep `search` unchanged apart from inheriting the new `get_queryset`.

## 8. Serving views (`apps/library/views_web.py`)

- `visible_resources(user)` gains `is_archived=False` and, for the
  anonymous/server-render case, `organization__isnull=True`. (Logged-in
  org-scoped browsing is layered on by JS — see §9.)
- `LibraryDetailView` / `LibraryIndexView`: pass `resource.signed_view_url()`
  and `signed_download_url()` into the template context / card context for
  each rendered resource.
- New `library_file(request, pk)`:
  - `TimestampSigner(salt='library.file').unsign_object(request.GET['t'],
    max_age=2_592_000)`; `Http404` on `BadSignature` / `SignatureExpired`.
  - `Http404` if the payload `id` != `pk`, or `scope == 'view'` and the
    payload timestamp is older than 900s.
  - Resolve the resource; `Http404` if no file.
  - `resp = FileResponse(resource.file.open('rb'),
    as_attachment=bool(request.GET.get('dl')),
    filename=os.path.basename(resource.file.name))`.
    `FileResponse` handles `Range` / `If-Range` natively on Django 5.
  - If `dl`: `LibraryResource.objects.filter(pk=pk).update(
    download_count=F('download_count') + 1)`.
- Route names in `config/urls.py`: add `library-item-file`
  (`<uuid:pk>/file/`). Keep the existing `library`, `library-item`,
  `library-item-download` names (the memo's DRF-router collision note still
  applies — do **not** use `library-detail` / `library-download`).
- `library_download` (existing) becomes a thin redirect to the signed
  `library-item-file?...&dl=1` URL so counting and Range behaviour live in
  one place.

## 9. Read-page changes (progressive enhancement, no breakage)

`templates/library/detail.html` and `templates/library/_resource_card.html`:

- Replace the bare preview `<a>` with a control that, when JS is on, opens:
  - `pdf` → `AlPdf.open(viewUrl, title, { download: downloadUrl })`
  - `mp4` → `AlMedia.open(viewUrl, title, { kind: 'video' })`
  - `mp3` → `AlMedia.open(viewUrl, title, { kind: 'audio' })` (add an
    `audio` kind to `al_media_viewer.js` — small `<audio>` body, mirrors
    the existing `video` branch)
  - `doc` / `docx` → `AlMedia.open(viewUrl, title, { kind: 'doc' })`
  - `image` → `AlMedia.open(viewUrl, title, { kind: 'image' })` (add an
    `image` kind — `<img>` body) or a lightbox
  - `epub` / `ipynb` → no preview control; Download only
- The JS-off fallback stays a real `<a href="{{ download_url }}" download>`
  (works with JS disabled; `pdf_viewer.js` link interception is bypassed by
  the `download` attribute, which is what we want for the fallback — the
  enhanced button calls `AlPdf.open` directly).
- `can_preview` in `LibraryDetailView` is widened to
  `{pdf, image, mp4, mp3, doc, docx}` and always requires `is_downloadable`.

Offline:

- When `resource.is_offline_available`, render a "Save for offline" button
  (JS-only). It calls `AlOffline.cacheMedia([viewUrl])` into the existing
  `MEDIA_CACHE`, then reflects "Saved — opens offline" by checking
  `caches.match(viewUrl, { cacheName: AlOffline.MEDIA_CACHE })`.
  A "Remove download" action calls `AlOffline.deleteMedia([viewUrl])`.
- Because the default token has a 15-minute TTL, the **offline** button
  first calls `/access/?ttl=offline`, which returns an `offline`-scoped
  `view_url` good for 30 days (see §4 — the serving view enforces 900s only
  for `view` scope). It caches that URL. A cached offline entry older than
  ~25 days is refreshed opportunistically on the next detail-page visit.

`templates/library/index.html`:

- Header gains a "Manage library" link, shown only when
  `Auth.getToken()` is present (the target page enforces real
  authorization and shows a Forbidden state otherwise).
- A small Alpine block (JS-only): if logged in, `fetch`
  `/api/v1/library/?organization=<mine>&...` and inject the user's
  org-scoped published resources beneath the server-rendered global list,
  de-duplview by id. With JS off, the global library is the whole view and
  remains fully usable.

## 10. Management UI — `templates/library/manage.html`

New static template, wired as `page('library/manage.html')` at
`library/manage/` (name `library-manage`). Alpine + `fetch`, following the
`/labs/` and `/studio/` pattern. No server-side context beyond the base
shell.

- On load: `fetch('/api/v1/library/?scope=manage')` with the Bearer token.
  On 401 → redirect to `/login/`. On empty + role below teacher → Forbidden
  panel.
- **Table:** title · type · organization · access · status (draft/
  published/archived pill) · offline · downloads · updated_at · actions.
  Client-side filter box + status filter.
- **Upload / Edit drawer** (slide-over):
  - File input with drag-and-drop; on create the file is required, on edit
    it is optional ("replace file").
  - Fields: title, description, author, publisher, publication_year, isbn,
    tags (chip input backed by a JSON array), category, subject, language
    (`LANGUAGE_CHOICES`), access_level (`ACCESS_CHOICES`), organization
    (SuperAdmin: `<select>` of orgs + "Global"; Teacher/Admin: read-only,
    shows their org), courses (multi-select from the courses API — the
    teacher's `instructor=` set, filtered client-side if the API has no
    scope param; SuperAdmin/Admin: all / org courses),
    is_offline_available (toggle).
  - Submit → `POST` (multipart) for create, `PATCH` for edit. Validation
    errors from DRF rendered inline per field.
- **Row actions:** Edit (drawer) · Publish / Unpublish · Archive / Restore ·
  Delete (only when the row's `can_manage_destroy` flag is set — SuperAdmin
  / org Admin) · Preview (calls `/access/`, then `AlPdf`/`AlMedia`).
- All destructive actions use a confirm step. Delete calls `DELETE
  /api/v1/library/<id>/`.

## 11. Seed + cleanup

`apps/library/management/commands/seed_library.py` rewrite:

- Replace the byte-blob placeholders with genuinely valid, small files so
  every seeded row opens:
  - PDF: a real multi-page PDF (hand-built, ~3 pages, valid xref) — reuse
    the minimal-PDF builder but with a proper cross-reference table, or
    ship a checked-in fixture under
    `apps/library/management/commands/_seed_assets/`.
  - image: a real PNG (small gradient, not 1×1).
  - mp3 / mp4: tiny but valid (a fraction of a second) — checked-in
    fixtures in `_seed_assets/`.
  - epub: a minimal valid EPUB zip (mimetype + container.xml + one XHTML).
  - ipynb: valid nbformat-4 JSON (already fine).
  - doc: an RTF payload with a `.doc` name, or a checked-in `.docx`.
- Rows seeded with `organization = NULL` (global), `is_active = True`
  (published), `is_archived = False`. A couple seeded as `registered` /
  `premium` and one as `is_active=False` (draft) to exercise the gates.
- Set `is_offline_available = True` on ~half the rows.
- `--flush` matches by known titles (unchanged approach).
- New `--prune-orphans` flag: delete every file under `MEDIA_ROOT/library/`
  not referenced by a `LibraryResource.file` (dev cleanup for the ~591
  orphans). Guarded by a confirmation prompt unless `--no-input`.

## 12. Tests

Extend `tests/test_library.py`; add `tests/test_library_manage.py`.
Fixtures: an Organization, a second Organization, a SuperAdmin, an Admin in
org A, a Teacher T1 in org A (instructor of Course C1), a Teacher T2 in
org A (no courses), a Teacher T3 in org B, a Student in org A. Files via
`ContentFile` / `SimpleUploadedFile`; `settings.MEDIA_ROOT` pointed at
`tmp_path`.

**Model**
- `library_upload_path` shape; `file_type` / `file_size` auto-derived on
  save; explicit values respected.
- `status` property across the `is_active` × `is_archived` matrix; archive
  forces unpublish.
- `can_manage`: superadmin→any (incl. global); admin→own-org only;
  T1→own upload; T1→course-linked resource uploaded by someone else;
  T2→own upload only, denied on C1 resource; T3→denied on org-A resource;
  student→always denied.

**API — management**
- Create via multipart as T1 → 201, `uploaded_by=T1`,
  `organization=orgA`, `file_type` derived, status `draft`.
- Create as student → 403.
- Teacher create attempting `organization=<orgB>` or `null` → 400.
- `PATCH` metadata-only (no file) as manager → 200; as non-manager → 403.
- `POST .../publish`, `.../unpublish`, `.../archive`, `.../restore`
  transitions + permission denial.
- `GET /api/v1/library/?scope=manage` as T1 returns own + C1 drafts,
  excludes T3's org-B rows and global rows; as superadmin returns all.
- `DELETE` as org Admin (same org) → 204; as T1 → 403; as superadmin on
  global row → 204.

**API — reading / entitlement**
- Anonymous `list` → only global published `public`.
- Student `list` → global + orgA published `public`/`registered`, no
  `premium`, no drafts, no orgB.
- Teacher `list` → includes `premium`.

**Signed access + serving**
- `GET .../access/` as entitled user → `view_url` + `download_url`
  resolve; `library_file` streams the exact bytes; response has
  `Accept-Ranges: bytes`; a `Range` request returns `206` with the slice.
- Tampered `t` → 404; expired `t` (monkeypatch signer time / `max_age`)
  → 404.
- `dl=1` increments `download_count`; inline does not.
- Premium resource: `access` for non-entitled student → 403; for teacher
  → 200.
- Unpublished resource: `access` for non-manager → 403; for the managing
  teacher → 200 and `library_file` serves it.
- `?ttl=offline` token still valid after simulated +16 minutes; `view`
  token is not.

**Read pages (regression)**
- `/library/` returns 200 with JS-off markup unchanged (`role="search"`,
  `method="get"`), lists global published, excludes drafts/archived/orgB/
  premium.
- Detail page for a public resource contains the enhanced preview control
  **and** a real `<a ... download>` fallback pointing at a
  `/library/<id>/file/?t=...&dl=1` URL.
- Detail page for an offline-flagged resource contains the "Save for
  offline" control; a non-flagged one does not.
- `library_verify.py` passes unchanged (56/56).

**Offline**
- The `view_url` a logged-in user obtains for an offline-flagged resource
  returns `200` with the file body and `Accept-Ranges` (this is exactly
  what `AlOffline.cacheMedia` performs), proving the resource is
  retrievable for offline caching.

**Suite gate**
- Full `pytest` green against this branch's last recorded baseline
  (~396/0 per the library-page merge note); media-pipeline suites that
  need a populated `media/` tree are out of scope for this change and
  handled per the worktree note below.

## 13. Rollout / mechanics

- Work in the git worktree `feat/library-content-management` off
  `labs-slice-b`; the user's `feat/slice-3c-cleanup-component-primary`
  checkout is untouched.
- The worktree has no `media/` tree; library tests use `tmp_path` media so
  they are unaffected. If the full-suite run needs `media/` fixtures for
  unrelated pipelines, copy the sample fixtures in (per the
  `ui_slice3_a11y_cwv_audit` memory note) or scope the regression run to
  the suites this change can affect plus a broad smoke.
- New JS: extend `static/js/al_media_viewer.js` with `audio` + `image`
  kinds; new `static/js/library/manage.js` for the management page; small
  enhancement block in `templates/library/index.html` /
  `detail.html`. Register any new `.js` in the base template's script
  set and (if applicable) `sw.js` `APP_SHELL` — matching how existing
  page scripts are wired.
- `sw.js` `CACHE` bump only if `APP_SHELL` changes.
- `DESIGN_SYSTEM.md`: note the new `/library/manage/` surface if the doc
  enumerates pages.

## 14. Open risks

- **Raw `/media/library/` URLs remain reachable in `DEBUG`** via the dev
  static server regardless of signing. Production restricts `/media/`
  behind the app server; documenting this is enough for now — the product
  itself no longer emits raw media URLs.
- **`FileResponse` Range support** is assumed from Django 5. Confirm the
  installed version in `perform` and fall back to the `config/ranged_media`
  helper if needed.
- **Org-scoped resources are invisible to JS-off users** of a specific
  institution. Accepted: the global library stays fully functional without
  JS; org-scoped browsing is a JS-enhanced layer. Revisit if a
  cookie/session auth story lands later.
