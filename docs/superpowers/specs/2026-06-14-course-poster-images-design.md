# Course Poster Images — Design

**Date:** 2026-06-14
**Status:** Approved
**Area:** Course Management (`apps/courses`)

## Summary

Add uploadable **course poster images** to the Course Management module. Instructors
and administrators can upload a poster when creating or editing a course, with
drag-and-drop, file selection, and pre-save preview. The platform validates format
and size, auto-generates an optimized thumbnail, and displays the poster across
catalog cards, course detail, search results, student/instructor dashboards, and
enrollment pages. Courses without a poster fall back to a default placeholder, so
existing courses remain fully functional.

## Context

- `Course` (apps/courses/models.py) already has **unused** `thumbnail` and
  `cover_image` ImageFields. They are left untouched for backward compatibility.
- The catalog (`templates/courses/list.html`), dashboards, and detail page are
  **fully API-driven** — Alpine.js fetches `/api/v1/courses/` and renders cards
  client-side. Today each card shows a colored gradient banner with the title's
  first letter; there is no real image. The serializer is therefore the single
  source of truth for poster URLs.
- The course create/edit UI is a modal in `templates/teach/courses.html` that
  currently POSTs/PATCHes JSON. A working multipart upload pattern with an XHR
  progress bar already exists in `templates/teach/builder.html` (`uploadForm`).
- **Pillow** is installed (requirements.txt). Storage uses the Django 4.2+ STORAGES
  API: `FileSystemStorage` locally, with S3/MinIO (`storages.backends.s3boto3`)
  commented-but-ready in `config/settings/local_server.py`. All file writes go
  through the configured storage backend.
- `templates/courses/detail.html` and `templates/dashboard/index.html` have **no**
  `{% load static %}` — reference static assets with literal `/static/...` paths.

## Design Decisions

1. **Field model — poster as source + derived thumbnail.** Add `course_poster`
   (uploaded source) and `course_poster_thumbnail` (auto-generated). Existing
   `thumbnail`/`cover_image` untouched.
2. **Thumbnails — Pillow inline on save.** One optimized 400px-wide WEBP, generated
   synchronously in a service helper. No new dependency, no Celery.
3. **Max size — 5 MB, settings-configurable** via `COURSE_POSTER_MAX_SIZE_MB`.

## Components

### 1. Data model — `apps/courses/models.py`

Two new fields on `Course`:

```python
course_poster = models.ImageField(
    upload_to='course_posters/', blank=True, null=True,
    validators=[validate_course_poster],
)
course_poster_thumbnail = models.ImageField(
    upload_to='course_poster_thumbs/', blank=True, null=True, editable=False,
)
```

- Track the original poster value in `__init__` so `save()` only regenerates the
  thumbnail when the poster actually changed.
- `save()` calls `build_poster_thumbnail(self)` after the super().save() when the
  poster changed (or was cleared → also clear the thumbnail). Thumbnail-generation
  failures are caught and logged, never block the save.
- Property `poster_url` → `course_poster.url` if present, else the static
  placeholder path. Keeps templates/serializers branch-free.

Migration `courses/0002_course_poster.py`: both fields nullable → existing rows
unaffected (backward compatible).

### 2. Thumbnail service — `apps/courses/services.py` (new)

`build_poster_thumbnail(course) -> bool`:

- No-op if `course.course_poster` is empty (and clears any stale thumbnail).
- Opens the poster via Pillow, converts to RGB (handles RGBA/P), downscales to
  **max 400px wide** preserving aspect ratio (`Image.thumbnail`).
- Saves as **optimized WEBP** (`quality=82, method=6`) into
  `course_poster_thumbnail` using `ImageField.save(name, ContentFile(buf), save=False)`
  so it works on any storage backend (local/MinIO/S3).
- Returns True on success; catches+logs exceptions, returns False.

Kept as a standalone function (testable in isolation, single purpose).

### 3. Validation — `apps/courses/validators.py` (new)

`validate_course_poster(file)`:

- Extension in `{.jpg, .jpeg, .png, .webp}` (case-insensitive).
- Size ≤ `settings.COURSE_POSTER_MAX_SIZE_MB * 1024 * 1024`.
- Decodes as a real image via Pillow `Image.open(file).verify()` (rejects spoofed
  files), then resets the file pointer.
- Raises `django.core.exceptions.ValidationError` with a friendly message.

Used by the model field, the create/update serializer, and the admin form.

Settings: add `COURSE_POSTER_MAX_SIZE_MB = env.int('COURSE_POSTER_MAX_SIZE_MB', default=5)`
to `config/settings/base.py`.

### 4. API — `apps/courses/serializers.py`, `views.py`

- `CourseListSerializer`: add `poster` and `poster_thumbnail`
  (SerializerMethodField → absolute URL via `request.build_absolute_uri`, falling
  back to placeholder). Used by catalog + dashboard cards.
- `CourseDetailSerializer`: add `course_poster`, `poster_thumbnail`, `poster_url`.
- `CourseCreateUpdateSerializer`: add writable `course_poster` carrying the
  validator.
- `CourseViewSet`: add `MultiPartParser, FormParser` to `parser_classes` so
  multipart poster uploads work on create/update (JSON path still works for
  non-file edits).

### 5. Upload UI — `templates/teach/courses.html`

Add a drag-and-drop poster zone to the create/edit modal:

- Drop area + hidden file `<input accept=".jpg,.jpeg,.png,.webp">` + browse button;
  drag-over highlight via Alpine.
- Client-side preview using `URL.createObjectURL`, with a **Remove** button.
- Client-side size/type pre-check mirroring server limits (friendly inline error
  before upload).
- `save()` switches to **FormData + the existing XHR `uploadForm` progress pattern**
  when a poster file is selected; otherwise keeps the JSON path unchanged.
- On edit, the current poster (from detail fetch) shows as the initial preview.
- A clear/remove sends an explicit empty `course_poster` to detach.

### 6. Display — card banner swap

Replace the first-letter gradient banner with a responsive `<img>`:

```html
<img :src="course.poster_thumbnail" loading="lazy"
     :alt="course.title + ' course poster'"
     class="w-full h-full object-cover"
     @error="$el.style.display='none'">
```

The colored gradient remains behind the image as the empty/error fallback. The
serializer guarantees `poster_thumbnail` is always a usable URL (real thumb or
placeholder), so cards never render broken.

Touch points: catalog cards (`courses/list.html`), course detail
(`courses/detail.html`), search results, student dashboard
(`dashboard/index.html`), instructor dashboard cards (`teach/courses.html`),
enrollment page. Enrollment reuses the detail serializer payload — no new endpoint.

Default placeholder: `static/img/course-poster-placeholder.svg` (lightweight inline
SVG, served via literal `/static/...`). All poster images get `loading="lazy"`,
descriptive `alt`, and `object-cover` for responsiveness + performance.

### 7. Admin — `apps/courses/admin.py`

Add `course_poster` to the Course admin form (validated) with a small readonly
rendered `<img>` preview of the current poster/thumbnail.

### 8. Tests — `apps/courses/tests/test_course_poster.py` (new)

In-memory Pillow images via `SimpleUploadedFile` (no disk fixtures):

- Model: thumbnail auto-generated on poster save; **not** regenerated on an
  unrelated field save; cleared when poster removed.
- Validator: rejects oversized, rejects `.gif`/`.txt`, rejects spoofed non-image,
  accepts all four valid formats.
- API: multipart create + update with poster returns poster + thumbnail URLs;
  list/detail return the placeholder when no poster (backward-compat).

### 9. Docs — `docs/course_posters.md`

Feature overview, the `COURSE_POSTER_MAX_SIZE_MB` knob, storage-backend notes
(local/MinIO/S3), placeholder + backward-compat behavior, and the supported formats.

## Scope Boundaries (YAGNI)

- **One** derived thumbnail size (400px WEBP), not a multi-size responsive set —
  the full poster covers detail/hero use; cards/listings use the thumb.
- Thumbnailing is **synchronous** — small images, Pillow is fast; no Celery.
- No cropping/editing UI — upload, preview, save only.
- Existing `thumbnail`/`cover_image` fields are not migrated or removed.

## Error Handling

- Invalid upload → serializer/form `ValidationError` surfaced to the user (API
  field error + inline modal message; client-side pre-check for fast feedback).
- Thumbnail generation failure → logged, save still succeeds, card falls back to
  the full poster (`poster_thumbnail` serializer falls back to `poster` then
  placeholder).
- Missing poster → placeholder everywhere.

## Backward Compatibility

All new fields are nullable; existing courses keep working and render the
placeholder. No existing field, endpoint, or template behavior is removed — only
additive changes plus the card banner swap (which degrades to the prior gradient
when no image is present).
