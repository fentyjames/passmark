# Course Poster Images Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add uploadable course poster images with drag-and-drop upload, validation, auto-generated optimized thumbnails, and display across catalog, detail, search, dashboards, and enrollment — with a placeholder fallback for posterless courses.

**Architecture:** A new `course_poster` ImageField (source) plus an auto-generated `course_poster_thumbnail` (400px WEBP) on `Course`. Thumbnails are built synchronously with Pillow in a standalone service called from `Course.save()`. A reusable validator enforces format + size at model, serializer, and admin layers. The API exposes poster URLs (with placeholder fallback) so the fully API-driven Alpine.js frontend can render them. The instructor create/edit modal gains a drag-and-drop upload widget reusing the existing XHR multipart pattern.

**Tech Stack:** Django 5, Django REST Framework, Pillow, SQLite (dev), Alpine.js + Tailwind (CDN), pytest.

---

## Pre-flight Notes for the Engineer

- **This directory is NOT a git repo** (`git status` will fail). Treat every "Commit" step as **optional** — run it only if a repo has been initialized. Do not run `git init` unless asked. The real completion signal for each task is its passing tests.
- **Run tests from the project root** `E:\passmark` with the dev settings:
  `python -m pytest apps/courses/tests/test_course_poster.py -v`
  (The project's pytest is already configured; other suites pass at 267 tests.)
- **Settings:** `config/settings/base.py` uses `environ` — `env = environ.Env(...)`. Use `env.int('NAME', default=5)` for integer settings.
- **Static path caveat:** `templates/courses/detail.html` and `templates/dashboard/index.html` have **no** `{% load static %}`. Reference static assets with literal `/static/...` paths in those files.
- **Pillow** is already in `requirements.txt`. No new dependency is added by this plan.

---

## File Structure

**Create:**
- `apps/courses/validators.py` — `validate_course_poster` (format + size + real-image check).
- `apps/courses/services.py` — `build_poster_thumbnail(course)` Pillow thumbnailing.
- `apps/courses/migrations/0002_course_poster.py` — adds the two fields (generated, not hand-written).
- `apps/courses/tests/__init__.py` — if the tests package does not already exist.
- `apps/courses/tests/test_course_poster.py` — model, validator, and API tests.
- `static/img/course-poster-placeholder.svg` — default placeholder.
- `docs/course_posters.md` — feature documentation.

**Modify:**
- `config/settings/base.py` — add `COURSE_POSTER_MAX_SIZE_MB`.
- `apps/courses/models.py` — two fields, original-value tracking, `save()` hook, `poster_url` property.
- `apps/courses/serializers.py` — poster fields on list/detail/create-update serializers.
- `apps/courses/views.py` — add multipart parsers to `CourseViewSet`.
- `apps/courses/admin.py` — poster field + preview in Course admin.
- `templates/teach/courses.html` — drag-and-drop upload widget + multipart save; card poster.
- `templates/courses/list.html` — card poster image.
- `templates/courses/detail.html` — detail poster image.
- `templates/dashboard/index.html` — enrolled-course card poster.

---

## Task 1: Add the configurable max-size setting

**Files:**
- Modify: `config/settings/base.py`

- [ ] **Step 1: Add the setting**

In `config/settings/base.py`, immediately after the media files block (after the `MEDIA_ROOT = BASE_DIR / 'media'` line, around line 182), add:

```python

# Course poster uploads
COURSE_POSTER_MAX_SIZE_MB = env.int('COURSE_POSTER_MAX_SIZE_MB', default=5)
COURSE_POSTER_ALLOWED_EXTENSIONS = ['jpg', 'jpeg', 'png', 'webp']
COURSE_POSTER_THUMBNAIL_WIDTH = 400
COURSE_POSTER_PLACEHOLDER = '/static/img/course-poster-placeholder.svg'
```

- [ ] **Step 2: Verify settings load**

Run: `python -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development'); django.setup(); from django.conf import settings; print(settings.COURSE_POSTER_MAX_SIZE_MB, settings.COURSE_POSTER_PLACEHOLDER)"`
Expected: `5 /static/img/course-poster-placeholder.svg`

- [ ] **Step 3: Commit (optional — see pre-flight)**

```bash
git add config/settings/base.py
git commit -m "feat(courses): add course poster settings"
```

---

## Task 2: Poster validator (TDD)

**Files:**
- Create: `apps/courses/validators.py`
- Create/Test: `apps/courses/tests/test_course_poster.py`
- Create if missing: `apps/courses/tests/__init__.py`

- [ ] **Step 1: Ensure the tests package exists**

If `apps/courses/tests/__init__.py` does not exist, create it as an empty file. (If `apps/courses/tests.py` exists instead, the tests package takes precedence — create the directory form.)

- [ ] **Step 2: Write the failing validator tests**

Create `apps/courses/tests/test_course_poster.py`:

```python
"""Tests for the course poster feature: validator, thumbnail service, model, API."""
import io

import pytest
from PIL import Image
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.courses.validators import validate_course_poster


def _image_bytes(fmt="PNG", size=(800, 600), color=(80, 120, 200)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    buf.seek(0)
    return buf.getvalue()


def _uploaded(name="poster.png", fmt="PNG", size=(800, 600), content=None):
    data = content if content is not None else _image_bytes(fmt=fmt, size=size)
    content_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get(fmt, "application/octet-stream")
    return SimpleUploadedFile(name, data, content_type=content_type)


@pytest.mark.parametrize("name,fmt", [
    ("poster.png", "PNG"),
    ("poster.jpg", "JPEG"),
    ("poster.jpeg", "JPEG"),
    ("poster.webp", "WEBP"),
])
def test_validator_accepts_supported_formats(name, fmt):
    # Should not raise
    validate_course_poster(_uploaded(name=name, fmt=fmt))


def test_validator_rejects_unsupported_extension():
    f = _uploaded(name="poster.gif", fmt="PNG")  # PNG bytes, .gif name
    with pytest.raises(ValidationError):
        validate_course_poster(f)


def test_validator_rejects_oversized_file(settings):
    settings.COURSE_POSTER_MAX_SIZE_MB = 1
    big = b"\x89PNG\r\n\x1a\n" + b"0" * (2 * 1024 * 1024)
    f = SimpleUploadedFile("poster.png", big, content_type="image/png")
    with pytest.raises(ValidationError):
        validate_course_poster(f)


def test_validator_rejects_spoofed_non_image():
    f = SimpleUploadedFile("poster.png", b"this is not an image", content_type="image/png")
    with pytest.raises(ValidationError):
        validate_course_poster(f)
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `python -m pytest apps/courses/tests/test_course_poster.py -v`
Expected: FAIL / collection error — `ModuleNotFoundError: No module named 'apps.courses.validators'`.

- [ ] **Step 4: Write the validator**

Create `apps/courses/validators.py`:

```python
"""Validators for course media uploads."""
import os

from django.conf import settings
from django.core.exceptions import ValidationError


def validate_course_poster(file):
    """Validate an uploaded course poster: extension, size, and real-image decode.

    Raises django.core.exceptions.ValidationError on any failure.
    """
    allowed = [e.lower() for e in getattr(
        settings, "COURSE_POSTER_ALLOWED_EXTENSIONS", ["jpg", "jpeg", "png", "webp"]
    )]
    ext = os.path.splitext(file.name)[1].lower().lstrip(".")
    if ext not in allowed:
        raise ValidationError(
            "Unsupported image format. Allowed formats: %(formats)s.",
            params={"formats": ", ".join(allowed).upper()},
        )

    max_mb = getattr(settings, "COURSE_POSTER_MAX_SIZE_MB", 5)
    if file.size > max_mb * 1024 * 1024:
        raise ValidationError(
            "Image is too large (max %(max)s MB).", params={"max": max_mb}
        )

    # Verify the bytes actually decode as an image (rejects spoofed files).
    from PIL import Image, UnidentifiedImageError

    try:
        file.seek(0)
        Image.open(file).verify()
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValidationError("Uploaded file is not a valid image.")
    finally:
        file.seek(0)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest apps/courses/tests/test_course_poster.py -v`
Expected: all validator tests PASS.

- [ ] **Step 6: Commit (optional)**

```bash
git add apps/courses/validators.py apps/courses/tests/test_course_poster.py apps/courses/tests/__init__.py
git commit -m "feat(courses): add course poster validator with tests"
```

---

## Task 3: Thumbnail service (TDD)

**Files:**
- Create: `apps/courses/services.py`
- Test: `apps/courses/tests/test_course_poster.py` (append)

- [ ] **Step 1: Write the failing service test**

Append to `apps/courses/tests/test_course_poster.py`:

```python
from apps.courses.services import build_poster_thumbnail


@pytest.mark.django_db
def test_build_poster_thumbnail_creates_webp():
    from apps.courses.models import Course

    course = Course.objects.create(title="Thumb Course", slug="thumb-course", description="d")
    course.course_poster.save("poster.png", _uploaded(fmt="PNG", size=(1200, 900)), save=True)

    assert course.course_poster_thumbnail
    course.course_poster_thumbnail.open("rb")
    img = Image.open(course.course_poster_thumbnail)
    assert img.format == "WEBP"
    assert img.width <= 400


@pytest.mark.django_db
def test_thumbnail_not_regenerated_on_unrelated_save():
    from apps.courses.models import Course

    course = Course.objects.create(title="Stable", slug="stable", description="d")
    course.course_poster.save("poster.png", _uploaded(fmt="PNG"), save=True)
    first_name = course.course_poster_thumbnail.name

    course.title = "Stable Renamed"
    course.save()
    course.refresh_from_db()
    assert course.course_poster_thumbnail.name == first_name


@pytest.mark.django_db
def test_thumbnail_cleared_when_poster_removed():
    from apps.courses.models import Course

    course = Course.objects.create(title="Clearable", slug="clearable", description="d")
    course.course_poster.save("poster.png", _uploaded(fmt="PNG"), save=True)
    assert course.course_poster_thumbnail

    course.course_poster.delete(save=False)
    course.course_poster = None
    course.save()
    course.refresh_from_db()
    assert not course.course_poster_thumbnail
```

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest apps/courses/tests/test_course_poster.py -k thumbnail -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.courses.services'` (and later, missing fields).

- [ ] **Step 3: Write the service**

Create `apps/courses/services.py`:

```python
"""Service helpers for course media processing."""
import io
import logging

from django.conf import settings
from django.core.files.base import ContentFile

logger = logging.getLogger(__name__)


def build_poster_thumbnail(course):
    """Generate an optimized WEBP thumbnail from course.course_poster.

    Writes into course.course_poster_thumbnail (save=False — caller persists).
    Returns True on success, False otherwise. Never raises.
    """
    if not course.course_poster:
        if course.course_poster_thumbnail:
            course.course_poster_thumbnail.delete(save=False)
            course.course_poster_thumbnail = None
        return False

    width = getattr(settings, "COURSE_POSTER_THUMBNAIL_WIDTH", 400)
    try:
        from PIL import Image

        course.course_poster.open("rb")
        img = Image.open(course.course_poster)
        if img.mode in ("RGBA", "P", "LA"):
            img = img.convert("RGB")
        img.thumbnail((width, width * 10), Image.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=82, method=6)
        buf.seek(0)

        course.course_poster_thumbnail.save(
            "poster_thumb.webp", ContentFile(buf.read()), save=False
        )
        return True
    except Exception:  # noqa: BLE001 - thumbnailing must never block a save
        logger.exception("Failed to build poster thumbnail for course %s", course.pk)
        return False
```

- [ ] **Step 4: Run (still fails until model fields exist)**

Run: `python -m pytest apps/courses/tests/test_course_poster.py -k thumbnail -v`
Expected: FAIL — `AttributeError`/`FieldError` for `course_poster` (added in Task 4). This is expected; proceed to Task 4, then re-run.

---

## Task 4: Model fields, save hook, and migration

**Files:**
- Modify: `apps/courses/models.py`
- Create: `apps/courses/migrations/0002_course_poster.py` (via makemigrations)

- [ ] **Step 1: Import the validator and service at the top of models.py**

In `apps/courses/models.py`, the existing imports are at the top (lines 4-10). Add after the existing `from django.contrib.postgres.indexes import GinIndex` line:

```python
from .validators import validate_course_poster
```

(Do **not** import `services` at module top — import it lazily inside `save()` to avoid an import cycle.)

- [ ] **Step 2: Add the two fields**

In the `Course` model's `# Content` block (currently lines 87-90, the `thumbnail`/`cover_image`/`trailer_video_url` group), add immediately after the `cover_image` field:

```python
    course_poster = models.ImageField(
        upload_to='course_posters/', blank=True, null=True,
        validators=[validate_course_poster],
        help_text="Course poster (JPG, PNG, or WEBP).",
    )
    course_poster_thumbnail = models.ImageField(
        upload_to='course_poster_thumbs/', blank=True, null=True, editable=False,
    )
```

- [ ] **Step 3: Track the original poster value**

Add an `__init__` override to `Course` (place it directly above the existing `def __str__`):

```python
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._original_poster = self.course_poster.name if self.course_poster else None
```

- [ ] **Step 4: Regenerate the thumbnail in save() when the poster changes**

Replace the existing `Course.save` method (currently lines 147-152) with:

```python
    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)
        if self.status == self.STATUS_PUBLISHED and not self.published_at:
            self.published_at = timezone.now()

        current_poster = self.course_poster.name if self.course_poster else None
        poster_changed = current_poster != self._original_poster

        super().save(*args, **kwargs)

        if poster_changed:
            from .services import build_poster_thumbnail
            build_poster_thumbnail(self)
            self._original_poster = current_poster
            super().save(update_fields=['course_poster_thumbnail'])
```

- [ ] **Step 5: Add the poster_url property**

Add this property to `Course` (place it directly above the existing `@property def enrollment_count`):

```python
    @property
    def poster_url(self):
        """Poster URL, falling back to the static placeholder."""
        from django.conf import settings
        if self.course_poster:
            return self.course_poster.url
        return settings.COURSE_POSTER_PLACEHOLDER
```

- [ ] **Step 6: Generate the migration**

Run: `python manage.py makemigrations courses --settings=config.settings.development`
Expected: creates `apps/courses/migrations/0002_course_poster.py` adding `course_poster` and `course_poster_thumbnail`.

- [ ] **Step 7: Apply the migration**

Run: `python manage.py migrate courses --settings=config.settings.development`
Expected: `Applying courses.0002_course_poster... OK`

- [ ] **Step 8: Run the model + thumbnail tests**

Run: `python -m pytest apps/courses/tests/test_course_poster.py -v`
Expected: validator + thumbnail tests all PASS.

- [ ] **Step 9: Commit (optional)**

```bash
git add apps/courses/models.py apps/courses/services.py apps/courses/migrations/0002_course_poster.py
git commit -m "feat(courses): course_poster fields with auto thumbnail"
```

---

## Task 5: Serializers (TDD)

**Files:**
- Modify: `apps/courses/serializers.py`
- Test: `apps/courses/tests/test_course_poster.py` (append)

- [ ] **Step 1: Write the failing API tests**

Append to `apps/courses/tests/test_course_poster.py`:

```python
@pytest.fixture
def teacher(db):
    from apps.accounts.models import User
    return User.objects.create_user(
        email="poster.teacher@passmark.test", password="Teacher1234!",
        first_name="Poster", last_name="Teacher", role="teacher",
    )


@pytest.fixture
def api(teacher):
    from rest_framework.test import APIClient
    client = APIClient()
    client.force_authenticate(user=teacher)
    return client


@pytest.mark.django_db
def test_create_course_with_poster_returns_urls(api):
    resp = api.post(
        "/api/v1/courses/",
        {
            "title": "Posted Course", "description": "desc",
            "course_poster": _uploaded(fmt="PNG", size=(1000, 700)),
        },
        format="multipart",
    )
    assert resp.status_code == 201, resp.content
    slug = resp.data["slug"]

    detail = api.get(f"/api/v1/courses/{slug}/")
    assert detail.status_code == 200
    assert detail.data["course_poster"]
    assert detail.data["poster_thumbnail"]


@pytest.mark.django_db
def test_list_uses_placeholder_when_no_poster(api):
    from apps.courses.models import Course
    Course.objects.create(title="No Poster", slug="no-poster",
                          description="d", status="published")
    resp = api.get("/api/v1/courses/")
    assert resp.status_code == 200
    rows = resp.data["results"] if isinstance(resp.data, dict) else resp.data
    row = next(r for r in rows if r["slug"] == "no-poster")
    assert row["poster_thumbnail"].endswith("course-poster-placeholder.svg")


@pytest.mark.django_db
def test_create_course_rejects_bad_poster(api):
    bad = SimpleUploadedFile("poster.gif", _image_bytes(fmt="PNG"), content_type="image/gif")
    resp = api.post(
        "/api/v1/courses/",
        {"title": "Bad", "description": "d", "course_poster": bad},
        format="multipart",
    )
    assert resp.status_code == 400
    assert "course_poster" in resp.data
```

- [ ] **Step 2: Run to verify failure**

Run: `python -m pytest apps/courses/tests/test_course_poster.py -k "create_course or list_uses or rejects_bad" -v`
Expected: FAIL — `poster_thumbnail` KeyError (not yet in serializers) and/or 415/parse errors (parsers added in Task 6).

- [ ] **Step 3: Add a shared poster-URL helper + list fields**

In `apps/courses/serializers.py`, add this module-level helper near the top (after the imports):

```python
def _poster_thumb_url(obj, request):
    """Absolute thumbnail URL, falling back to poster then placeholder."""
    from django.conf import settings
    target = obj.course_poster_thumbnail or obj.course_poster
    if target:
        url = target.url
        return request.build_absolute_uri(url) if request else url
    return settings.COURSE_POSTER_PLACEHOLDER


def _poster_url(obj, request):
    if obj.course_poster:
        url = obj.course_poster.url
        return request.build_absolute_uri(url) if request else url
    from django.conf import settings
    return settings.COURSE_POSTER_PLACEHOLDER
```

In `CourseListSerializer`, add two method fields. Add the declarations after the existing `progress = serializers.SerializerMethodField()` line:

```python
    poster = serializers.SerializerMethodField()
    poster_thumbnail = serializers.SerializerMethodField()
```

Add `'poster'`, `'poster_thumbnail'` to its `Meta.fields` list (e.g. right after `'thumbnail',`). Then add the methods to the class:

```python
    def get_poster(self, obj):
        return _poster_url(obj, self.context.get('request'))

    def get_poster_thumbnail(self, obj):
        return _poster_thumb_url(obj, self.context.get('request'))
```

- [ ] **Step 4: Add detail fields**

In `CourseDetailSerializer`, add method-field declarations after `reviews = serializers.SerializerMethodField()`:

```python
    poster_thumbnail = serializers.SerializerMethodField()
    poster_url = serializers.SerializerMethodField()
```

Add `'course_poster'`, `'poster_thumbnail'`, `'poster_url'` to its `Meta.fields` (e.g. right after `'thumbnail', 'cover_image', 'trailer_video_url',`). Then add:

```python
    def get_poster_thumbnail(self, obj):
        return _poster_thumb_url(obj, self.context.get('request'))

    def get_poster_url(self, obj):
        return _poster_url(obj, self.context.get('request'))
```

- [ ] **Step 5: Make poster writable on create/update**

In `CourseCreateUpdateSerializer.Meta.fields`, add `'course_poster'` (e.g. right after `'category', 'thumbnail', 'cover_image',`). The model field's validator runs automatically. No other change needed.

- [ ] **Step 6: Run tests (still need Task 6 parsers)**

Run: `python -m pytest apps/courses/tests/test_course_poster.py -k "list_uses" -v`
Expected: `test_list_uses_placeholder_when_no_poster` PASS. The multipart create tests still fail until Task 6 adds parsers.

- [ ] **Step 7: Commit (optional)**

```bash
git add apps/courses/serializers.py
git commit -m "feat(courses): expose poster URLs in serializers"
```

---

## Task 6: Multipart parsers on the ViewSet

**Files:**
- Modify: `apps/courses/views.py`

- [ ] **Step 1: Import the parsers**

In `apps/courses/views.py`, after the existing `from rest_framework.permissions import ...` line (line 12), add:

```python
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
```

- [ ] **Step 2: Add parser_classes to CourseViewSet**

In `CourseViewSet`, add this attribute right after the `ordering = ['-created_at']` line (line 42):

```python
    parser_classes = [MultiPartParser, FormParser, JSONParser]
```

- [ ] **Step 3: Run the full poster API test set**

Run: `python -m pytest apps/courses/tests/test_course_poster.py -v`
Expected: ALL tests PASS (validator, thumbnail, model, serializer, multipart create/reject).

- [ ] **Step 4: Run the existing courses suite for regressions**

Run: `python -m pytest apps/courses/ -v`
Expected: no regressions — previously-passing course tests still PASS.

- [ ] **Step 5: Commit (optional)**

```bash
git add apps/courses/views.py
git commit -m "feat(courses): accept multipart poster uploads"
```

---

## Task 7: Default placeholder asset

**Files:**
- Create: `static/img/course-poster-placeholder.svg`

- [ ] **Step 1: Create the placeholder SVG**

Create `static/img/course-poster-placeholder.svg`:

```svg
<svg xmlns="http://www.w3.org/2000/svg" width="800" height="450" viewBox="0 0 800 450" role="img" aria-label="Course poster placeholder">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#1d4ed8" stop-opacity="0.18"/>
      <stop offset="1" stop-color="#1d4ed8" stop-opacity="0.04"/>
    </linearGradient>
  </defs>
  <rect width="800" height="450" fill="url(#g)"/>
  <g fill="none" stroke="#1d4ed8" stroke-opacity="0.35" stroke-width="6" stroke-linejoin="round" stroke-linecap="round">
    <path d="M300 250 L400 175 L500 250"/>
    <rect x="320" y="200" width="160" height="110" rx="8"/>
  </g>
  <text x="400" y="360" text-anchor="middle" font-family="Source Sans 3, sans-serif" font-size="28" fill="#1d4ed8" fill-opacity="0.55">PassMark Course</text>
</svg>
```

- [ ] **Step 2: Verify it is collectable/servable**

Run: `python manage.py findstatic img/course-poster-placeholder.svg --settings=config.settings.development`
Expected: prints the absolute path to the file (confirms it is on the static path).

- [ ] **Step 3: Commit (optional)**

```bash
git add static/img/course-poster-placeholder.svg
git commit -m "feat(courses): add default course poster placeholder"
```

---

## Task 8: Display posters on catalog cards

**Files:**
- Modify: `templates/courses/list.html`

- [ ] **Step 1: Replace the letter banner with a poster image**

In `templates/courses/list.html`, the card banner is the `<div class="h-36 relative overflow-hidden ...">` block (lines 70-81). Replace the inner first-letter `<div class="absolute inset-0 flex items-center justify-center">...</div>` (lines 72-74) with a poster image layered above the gradient:

```html
          <img :src="course.poster_thumbnail" loading="lazy"
               :alt="(course.title || 'Course') + ' poster'"
               class="absolute inset-0 w-full h-full object-cover"
               @error="$el.remove()">
          <div class="absolute inset-0 flex items-center justify-center" aria-hidden="true">
            <span class="font-display font-bold text-5xl opacity-10" x-text="course.title ? course.title[0] : '?'"></span>
          </div>
```

The gradient `:style` on the parent stays as the fallback behind the image; the level/free badges (lines 76-80) remain untouched and sit above the image.

- [ ] **Step 2: Manual verify in the browser**

Start the dev server if not running and open `/courses/`. Expected: cards with a poster show the image; cards without show the placeholder SVG; the level/free badges remain visible on top.

- [ ] **Step 3: Commit (optional)**

```bash
git add templates/courses/list.html
git commit -m "feat(courses): show poster on catalog cards"
```

---

## Task 9: Display poster on course detail

**Files:**
- Modify: `templates/courses/detail.html`

- [ ] **Step 1: Locate the detail hero/header**

Open `templates/courses/detail.html` and find the course hero/header region (the block that renders `course.title` and the level/category — search for `x-text="course.title"`). This page is API-driven via an Alpine `course` object.

- [ ] **Step 2: Add a poster image to the hero**

Insert a responsive poster image at the top of the hero card, bound to the detail payload's `poster_url` (full poster) with the thumbnail as a low-res hint is unnecessary — use `poster_url`:

```html
<img :src="course.poster_url || course.poster_thumbnail"
     :alt="(course.title || 'Course') + ' poster'"
     loading="lazy"
     class="w-full max-h-72 object-cover rounded-2xl border border-border mb-6"
     @error="$el.remove()">
```

Place it as the first child of the hero container so it appears above the title. If the hero already has a colored banner element, leave it as the fallback behind/around this image.

- [ ] **Step 3: Manual verify**

Open a course detail page for a course with a poster and one without. Expected: poster shows for the former, placeholder for the latter; layout is intact on mobile width.

- [ ] **Step 4: Commit (optional)**

```bash
git add templates/courses/detail.html
git commit -m "feat(courses): show poster on course detail"
```

---

## Task 10: Display poster on dashboards (student + instructor) and enrollment

**Files:**
- Modify: `templates/dashboard/index.html`
- Modify: `templates/teach/courses.html`

- [ ] **Step 1: Student dashboard enrolled-course cards**

In `templates/dashboard/index.html`, find the enrolled-course card loop (search for the course card markup that renders `course.title` or `c.title`). Add a poster image as the card's leading visual, using the list serializer's `poster_thumbnail`:

```html
<img :src="(c.course && c.course.poster_thumbnail) || c.poster_thumbnail || '/static/img/course-poster-placeholder.svg'"
     :alt="((c.title || (c.course && c.course.title)) || 'Course') + ' poster'"
     loading="lazy" class="w-full h-28 object-cover rounded-xl mb-3"
     @error="$el.src='/static/img/course-poster-placeholder.svg'">
```

Use the binding that matches the existing data shape on this page (inspect whether the card binds `c.title` directly or `c.course.title`, and mirror that for the poster field). Remember: **no `{% load static %}`** here — the literal `/static/...` path above is correct.

- [ ] **Step 2: Instructor course cards**

In `templates/teach/courses.html`, the course cards render around the `x-text="c.title"` at line ~39. Add a poster image as the leading visual of each card:

```html
<img :src="c.poster_thumbnail || '/static/img/course-poster-placeholder.svg'"
     :alt="(c.title || 'Course') + ' poster'"
     loading="lazy" class="w-full h-28 object-cover rounded-xl mb-3"
     @error="$el.src='/static/img/course-poster-placeholder.svg'">
```

Note: `/api/v1/courses/mine/` must include `poster_thumbnail`. Verify the `mine` action serializes with `CourseListSerializer` (it returns list rows). If `mine` builds dicts manually, add `'poster_thumbnail': _poster_thumb_url(c, request)` to each row in `apps/courses/views.py` `mine`/`teaching_summary` and import the helper. Check `views.py` lines ~210-235 for the row-building code and adapt.

- [ ] **Step 3: Manual verify both dashboards**

Open `/dashboard/` (as a student with enrollments) and `/teach/courses/` (as a teacher). Expected: posters/placeholders render on every card with no broken-image icons.

- [ ] **Step 4: Commit (optional)**

```bash
git add templates/dashboard/index.html templates/teach/courses.html
git commit -m "feat(courses): show posters on dashboards"
```

---

## Task 11: Drag-and-drop upload widget in the create/edit modal

**Files:**
- Modify: `templates/teach/courses.html`

- [ ] **Step 1: Add the upload UI to the modal form**

In `templates/teach/courses.html`, inside the create/edit `<form @submit.prevent="save()">` (after the Short description field, before Description — around line 89), insert the poster drop zone:

```html
        <div>
          <label class="block text-xs font-medium text-muted2 mb-1">Course poster</label>
          <div @dragover.prevent="dragOver = true"
               @dragleave.prevent="dragOver = false"
               @drop.prevent="dragOver = false; handlePosterFile($event.dataTransfer.files[0])"
               :class="dragOver ? 'border-sky bg-sky/5' : 'border-border'"
               class="relative border-2 border-dashed rounded-xl p-4 text-center transition-colors">
            <template x-if="posterPreview">
              <div class="relative">
                <img :src="posterPreview" alt="Poster preview" class="mx-auto max-h-40 rounded-lg object-cover">
                <button type="button" @click="clearPoster()"
                        class="absolute top-1 right-1 px-2 py-0.5 text-xs rounded-lg bg-black/60 text-white hover:bg-black/80">Remove</button>
              </div>
            </template>
            <template x-if="!posterPreview">
              <div class="py-4">
                <p class="text-sm text-muted2">Drag &amp; drop an image here, or
                  <button type="button" @click="$refs.posterInput.click()" class="text-sky hover:underline">browse</button>
                </p>
                <p class="text-xs text-muted mt-1">JPG, PNG or WEBP · up to <span x-text="posterMaxMb"></span> MB</p>
              </div>
            </template>
            <input x-ref="posterInput" type="file" accept=".jpg,.jpeg,.png,.webp" class="hidden"
                   @change="handlePosterFile($event.target.files[0])">
          </div>
          <p x-show="posterError" x-cloak class="text-xs text-red-500 mt-1" x-text="posterError" role="alert"></p>
          <div x-show="uploadPct !== null" class="h-1.5 mt-2 rounded-full bg-border overflow-hidden">
            <div class="h-full rounded-full bg-sky transition-all" :style="'width:' + uploadPct + '%'"></div>
          </div>
        </div>
```

- [ ] **Step 2: Add poster state + handlers to the Alpine component**

In the `courseManager()` object (starts line 140), add these state fields to the returned object (next to `form: {}`):

```javascript
      posterFile: null, posterPreview: '', posterError: '', dragOver: false,
      uploadPct: null, posterMaxMb: 5,
```

Add these methods to the component (e.g. after `openCreate()`):

```javascript
      handlePosterFile(file) {
        this.posterError = '';
        if (!file) return;
        const okTypes = ['image/jpeg', 'image/png', 'image/webp'];
        if (!okTypes.includes(file.type)) {
          this.posterError = 'Unsupported format. Use JPG, PNG, or WEBP.';
          return;
        }
        if (file.size > this.posterMaxMb * 1024 * 1024) {
          this.posterError = 'Image is too large (max ' + this.posterMaxMb + ' MB).';
          return;
        }
        this.posterFile = file;
        if (this.posterPreview && this.posterPreview.startsWith('blob:')) URL.revokeObjectURL(this.posterPreview);
        this.posterPreview = URL.createObjectURL(file);
      },

      clearPoster() {
        if (this.posterPreview && this.posterPreview.startsWith('blob:')) URL.revokeObjectURL(this.posterPreview);
        this.posterFile = null;
        this.posterPreview = '';
        this.removePoster = true;  // signal detach on save
      },

      uploadForm(url, method, fd) {
        return new Promise(resolve => {
          const xhr = new XMLHttpRequest();
          xhr.open(method, url);
          xhr.setRequestHeader('Authorization', 'Bearer ' + localStorage.getItem('access_token'));
          xhr.upload.onprogress = e => { if (e.lengthComputable) this.uploadPct = Math.round(e.loaded / e.total * 100); };
          xhr.onload = () => resolve({ ok: xhr.status >= 200 && xhr.status < 300, status: xhr.status, body: xhr.responseText });
          xhr.onerror = () => resolve({ ok: false, status: 0, body: '' });
          xhr.send(fd);
        });
      },
```

- [ ] **Step 3: Reset poster state in openCreate() and openEdit()**

In `openCreate()` (line ~182), after `this.form = {...}`, add:

```javascript
        this.posterFile = null; this.posterPreview = ''; this.posterError = '';
        this.removePoster = false; this.uploadPct = null;
```

In `openEdit()` (line ~190), inside the `if (res && res.ok)` block after setting `this.form`, add (uses the detail payload's `poster_url`):

```javascript
            this.posterFile = null; this.posterError = ''; this.removePoster = false;
            this.uploadPct = null;
            this.posterPreview = (d.course_poster ? d.poster_url : '') || '';
```

- [ ] **Step 4: Switch save() to multipart when a poster is involved**

Replace the body of `save()` (line ~209) so it uses FormData + `uploadForm` when a new poster file is selected (or an explicit removal is requested), otherwise keeps the JSON path:

```javascript
      async save() {
        this.saving = true;
        this.error = '';
        const payload = { ...this.form };
        if (!payload.category) delete payload.category;
        const url = this.editing ? '/api/v1/courses/' + this.editing.slug + '/' : '/api/v1/courses/';
        const method = this.editing ? 'PATCH' : 'POST';
        try {
          let ok, statusCode, bodyText = '';
          if (this.posterFile || this.removePoster) {
            const fd = new FormData();
            Object.entries(payload).forEach(([k, v]) => fd.append(k, v));
            if (this.posterFile) fd.append('course_poster', this.posterFile);
            else if (this.removePoster) fd.append('course_poster', '');
            const r = await this.uploadForm(url, method, fd);
            ok = r.ok; statusCode = r.status; bodyText = r.body;
          } else {
            const res = await Auth.apiFetch(url, {
              method, headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(payload),
            });
            ok = !!(res && res.ok); statusCode = res ? res.status : 0;
            bodyText = res ? await res.text() : '';
          }
          if (ok) {
            this.modal = false;
            window.dispatchEvent(new CustomEvent('al:toast', { detail: { message: this.editing ? 'Course updated' : 'Course created' } }));
            await this.load();
          } else {
            let d = {};
            try { d = JSON.parse(bodyText); } catch {}
            this.error = Object.entries(d).map(([k, v]) => k + ': ' + (Array.isArray(v) ? v.join(' ') : v)).join(' · ') || ('Save failed (' + statusCode + ')');
          }
        } catch { this.error = 'Network error'; }
        this.saving = false;
        this.uploadPct = null;
      },
```

- [ ] **Step 5: Set posterMaxMb from the server value (optional nicety)**

The widget shows `posterMaxMb` (default 5). This matches the `COURSE_POSTER_MAX_SIZE_MB` default; leave at 5 unless the deployment overrides it.

- [ ] **Step 6: Manual end-to-end verify**

As a teacher, open `/teach/courses/`, click **New course**, drag an image into the drop zone → preview appears. Save → card shows the poster. Edit the course → existing poster shows as preview; replace it, save → updated. Edit again → click **Remove**, save → card shows the placeholder. Try a `.gif` → inline client error; try a 12 MB file → inline size error.

- [ ] **Step 7: Commit (optional)**

```bash
git add templates/teach/courses.html
git commit -m "feat(courses): drag-and-drop poster upload in course editor"
```

---

## Task 12: Django admin poster field + preview

**Files:**
- Modify: `apps/courses/admin.py`

- [ ] **Step 1: Read the current admin**

Open `apps/courses/admin.py` and find the `Course` admin registration (the class decorated `@admin.register(Course)` or registered via `admin.site.register`).

- [ ] **Step 2: Add the poster field and a readonly preview**

Add a `readonly_fields` preview method and ensure `course_poster` is editable in the form. In the Course admin class add:

```python
    readonly_fields = ('poster_preview',)

    def poster_preview(self, obj):
        from django.utils.html import format_html
        target = obj.course_poster_thumbnail or obj.course_poster
        if target:
            return format_html('<img src="{}" style="max-height:120px;border-radius:8px">', target.url)
        return "—"
    poster_preview.short_description = "Poster preview"
```

If the admin uses `fields`/`fieldsets`, add `'course_poster'` and `'poster_preview'` to them. If it relies on the default (all fields), `course_poster` already appears; just keep the `readonly_fields` + method. Merge with any existing `readonly_fields` rather than overwriting.

- [ ] **Step 3: Verify admin loads**

Run: `python manage.py check --settings=config.settings.development`
Expected: `System check identified no issues`.

- [ ] **Step 4: Commit (optional)**

```bash
git add apps/courses/admin.py
git commit -m "feat(courses): poster field and preview in admin"
```

---

## Task 13: Documentation

**Files:**
- Create: `docs/course_posters.md`

- [ ] **Step 1: Write the docs**

Create `docs/course_posters.md`:

```markdown
# Course Poster Images

Courses can have a poster image shown on catalog cards, the course detail page,
search results, and student/instructor dashboards.

## Fields

- `Course.course_poster` — the uploaded source image (JPG, JPEG, PNG, or WEBP).
- `Course.course_poster_thumbnail` — an auto-generated, optimized 400px-wide WEBP,
  rebuilt only when the poster changes. Used by cards and listings.

## Uploading

Instructors and admins upload a poster from **Teach → Courses → New/Edit course**
using drag-and-drop or file selection, with a live preview before saving. Posters
can also be set in the Django admin.

## Validation

- Allowed formats: JPG, JPEG, PNG, WEBP.
- Maximum size: `COURSE_POSTER_MAX_SIZE_MB` (default **5** MB). Configure via the
  environment variable of the same name.
- Files are decoded to confirm they are real images (spoofed files are rejected).

Validation runs at the API serializer, the model field, and the admin form.

## Storage

Posters and thumbnails are written through the configured Django storage backend
(`STORAGES['default']`): local `FileSystemStorage` in development, or
S3/MinIO (`storages.backends.s3boto3.S3Boto3Storage`) when enabled in
`config/settings/local_server.py`. No code changes are needed to switch backends.

## Placeholder & backward compatibility

Courses without a poster render `static/img/course-poster-placeholder.svg`. All
poster fields are nullable, so existing courses keep working unchanged. The API
returns absolute poster/thumbnail URLs (or the placeholder) in:

- `CourseListSerializer`: `poster`, `poster_thumbnail`
- `CourseDetailSerializer`: `course_poster`, `poster_thumbnail`, `poster_url`

## Performance & accessibility

Poster `<img>` tags use `loading="lazy"`, `object-cover` responsive sizing, and
descriptive `alt` text. Cards fall back to the placeholder on image error.
```

- [ ] **Step 2: Commit (optional)**

```bash
git add docs/course_posters.md
git commit -m "docs(courses): document course poster feature"
```

---

## Task 14: Full regression sweep

- [ ] **Step 1: Run the full course test suite**

Run: `python -m pytest apps/courses/ -v`
Expected: all PASS, including the new `test_course_poster.py`.

- [ ] **Step 2: Run the whole test suite for regressions**

Run: `python -m pytest`
Expected: the previously-green suite (~267 tests) plus the new poster tests, all PASS. Investigate any new failure before considering the feature complete.

- [ ] **Step 3: System check**

Run: `python manage.py check --settings=config.settings.development`
Expected: no issues.

- [ ] **Step 4: Final commit (optional)**

```bash
git add -A
git commit -m "feat(courses): course poster images end-to-end"
```

---

## Self-Review Coverage Map

- Drag-and-drop + file select + preview → Task 11.
- Format/size validation (configurable) → Tasks 1, 2; client mirror in Task 11.
- Auto thumbnails → Tasks 3, 4.
- Display on cards/catalog/search/detail/dashboards/enrollment → Tasks 8, 9, 10 (search & enrollment reuse list/detail serializers).
- Default placeholder → Task 7; fallbacks in Tasks 8-11.
- Storage backend agnostic → Task 3 (ImageField.save + ContentFile); documented Task 13.
- Forms/serializers/templates/admin/API updated → Tasks 5, 6, 11, 12.
- Migrations/validation/tests/docs → Tasks 4, 2, 2/3/5, 13.
- Backward compatibility (nullable, placeholder) → Tasks 4, 5, 7.
