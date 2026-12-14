# PowerPoint-grade Slide Viewer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Repo note:** `E:\passmark` is **not** a git repository. Treat every "Commit"
> step as a **checkpoint**: run the verification command and confirm the expected
> output before moving on. If git is later initialized, the same `git add/commit`
> lines apply. Do not skip the verification — only the literal commit.

**Goal:** Replace the flaky client-side `pptx-preview` slide reader with a server pre-rendered image-deck viewer that feels like PowerPoint Online / Google Slides (large responsive stage, thumbnails, zoom, search, speaker notes, fullscreen presentation, keyboard + a11y), falling back to `pptx-preview` only when conversion is unavailable.

**Architecture:** On first view, `convert_deck()` runs LibreOffice (`.pptx`→PDF) + PyMuPDF (PDF→PNG/thumb) + python-pptx (text+notes) to produce per-lesson slide images and a `manifest.json`, tracked by a `SlideDeck` model. A new `GET /api/v1/lessons/<id>/slides/` action serves the manifest and lazily kicks off conversion in a background thread. The Alpine `slidesReader()` viewer renders the image deck.

**Tech Stack:** Django 5 + DRF, LibreOffice (headless), PyMuPDF (`fitz`), python-pptx, Pillow, Alpine.js, pytest, Playwright (`slides_verify.py`).

**Spec:** `docs/superpowers/specs/2026-06-15-powerpoint-slide-viewer-design.md`

---

## File Structure

- Create: `apps/lessons/services/__init__.py` — package marker (if `services/` is currently a module).
- Create: `apps/lessons/services/slides.py` — conversion pipeline (`convert_deck`, helpers).
- Create: `apps/lessons/signals.py` — `post_save` Lesson → mark deck stale.
- Create: `apps/lessons/management/commands/convert_slides.py` — batch/pre-warm command.
- Create: `tests/test_slides.py` — pytest for service + API.
- Create: `slides_verify.py` — Playwright smoke (root, matches existing `*_verify.py`).
- Modify: `apps/lessons/models.py` — add `SlideDeck` model.
- Modify: `apps/lessons/migrations/0007_slidedeck.py` — generated migration (verify name).
- Modify: `apps/lessons/views.py` — add `slides` action to `FlatLessonViewSet`.
- Modify: `apps/lessons/apps.py` — `ready()` to import signals.
- Modify: `config/settings/base.py` — `LIBREOFFICE_BIN` + slide-render settings.
- Modify: `static/js/lessons/player.js` — rewrite `slidesReader()`.
- Modify: `templates/lessons/_media_stage.html` — new slides block markup.
- Modify: `templates/lessons/player.html` — slides viewer CSS + bump `player.js?v=12`→`?v=13`.
- Modify: `templates/courses/detail.html`, `templates/dashboard/index.html` — bump `player.js?v=12`→`?v=13`.
- Modify: `requirements.txt` (and `requirements/*.txt` if split) — add `pymupdf`, `python-pptx`.

> **Heads-up (from prior sessions):** `templates/courses/detail.html` and
> `templates/dashboard/index.html` have **no** `{% load static %}` — they use
> literal `/static/js/lessons/player.js?v=N` paths. `player.html` uses
> `{% static %}`. Re-read each file before editing; counts may have drifted.

---

## Task 0: Install dependencies & settings

**Files:**
- Modify: `requirements.txt`
- Modify: `config/settings/base.py:181` (after MEDIA settings)

- [ ] **Step 1: Install LibreOffice (system)**

Run:
```bash
winget install --silent --accept-package-agreements --accept-source-agreements TheDocumentFoundation.LibreOffice
```
Expected: install completes; `C:\Program Files\LibreOffice\program\soffice.exe` exists.
Verify:
```bash
ls "/c/Program Files/LibreOffice/program/soffice.exe"
```
Expected: path listed (no error).

- [ ] **Step 2: Install pip packages**

Run:
```bash
E:/passmark/venv/Scripts/python.exe -m pip install pymupdf python-pptx
```
Expected: "Successfully installed pymupdf-… python-pptx-…".
Verify:
```bash
E:/passmark/venv/Scripts/python.exe -c "import fitz, pptx; print('fitz', fitz.__doc__ and 'ok', 'pptx ok')"
```
Expected: prints `fitz ok pptx ok` (no ImportError).

- [ ] **Step 3: Record deps in requirements.txt**

Append these two lines to `requirements.txt`:
```
pymupdf
python-pptx
```

- [ ] **Step 4: Add settings**

In `config/settings/base.py`, immediately after line 182 (`MEDIA_ROOT = BASE_DIR / 'media'`), add:
```python

# ── Slide rendering (PowerPoint viewer) ───────────────────────────────
def _detect_soffice():
    """Find the LibreOffice binary across common Windows/Linux locations."""
    import shutil
    candidates = [
        r'C:\Program Files\LibreOffice\program\soffice.exe',
        r'C:\Program Files (x86)\LibreOffice\program\soffice.exe',
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return shutil.which('soffice') or shutil.which('libreoffice') or ''


LIBREOFFICE_BIN = env('LIBREOFFICE_BIN', default=_detect_soffice())
SLIDES_RENDER_DIR = 'slides_render'        # under MEDIA_ROOT
SLIDES_RENDER_DPI = 150                     # PDF→PNG render density
SLIDES_MAX_EDGE = 1600                      # cap longest image edge (px)
SLIDES_THUMB_WIDTH = 240                    # thumbnail width (px)
SLIDES_CONVERT_TIMEOUT = 180               # seconds for the LibreOffice call
```

- [ ] **Step 5: Verify settings load**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -c "from django.conf import settings; import django; django.setup(); print('soffice=', settings.LIBREOFFICE_BIN); print('dpi=', settings.SLIDES_RENDER_DPI)"
```
Expected: prints a non-empty `soffice=` path ending in `soffice.exe` and `dpi= 150`.

- [ ] **Step 6: Commit (checkpoint)**

```bash
git add requirements.txt config/settings/base.py
git commit -m "chore: add slide-render deps (pymupdf, python-pptx, LibreOffice) and settings"
```

---

## Task 1: `SlideDeck` model + migration

**Files:**
- Modify: `apps/lessons/models.py` (end of file)
- Test: `tests/test_slides.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_slides.py`:
```python
import pytest
from django.contrib.auth import get_user_model

from apps.courses.models import Course, Module
from apps.lessons.models import Lesson, SlideDeck

User = get_user_model()


@pytest.fixture
def slides_lesson(db):
    teacher = User.objects.create_user(
        email='deck.teacher@passmark.test', password='x', role='teacher')
    course = Course.objects.create(title='Decks 101', slug='decks-101', instructor=teacher)
    module = Module.objects.create(course=course, title='M1', order=1)
    return Lesson.objects.create(
        module=module, title='Study Skills', slug='study-skills',
        content_type='slides', order=1,
    )


def test_slidedeck_defaults(slides_lesson):
    deck = SlideDeck.objects.create(lesson=slides_lesson)
    assert deck.status == 'pending'
    assert deck.slide_count == 0
    assert deck.aspect_ratio == pytest.approx(1.7778, rel=1e-3)
    assert deck.source_hash == ''
    assert str(deck)  # __str__ does not raise
```

> Confirm `Course`/`Module` constructor kwargs match the real models before
> running — open `apps/courses/models.py`. Adjust the fixture (e.g. required
> fields like `description`) if creation fails; the *assertions* are the point.

- [ ] **Step 2: Run test to verify it fails**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py::test_slidedeck_defaults -v
```
Expected: FAIL — `ImportError: cannot import name 'SlideDeck'`.

- [ ] **Step 3: Add the model**

Append to `apps/lessons/models.py`:
```python
class SlideDeck(models.Model):
    """Server-rendered image deck + extracted notes for a slides lesson."""

    STATUS_PENDING = 'pending'
    STATUS_PROCESSING = 'processing'
    STATUS_READY = 'ready'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_PROCESSING, 'Processing'),
        (STATUS_READY, 'Ready'),
        (STATUS_FAILED, 'Failed'),
    ]

    lesson = models.OneToOneField(
        Lesson, on_delete=models.CASCADE, related_name='slide_deck')
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_PENDING)
    slide_count = models.PositiveIntegerField(default=0)
    aspect_ratio = models.FloatField(default=1.7778)   # 16:9
    source_hash = models.CharField(max_length=64, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'lesson_slide_decks'

    def __str__(self):
        return f'SlideDeck<{self.lesson_id}:{self.status}>'
```

- [ ] **Step 4: Make & run migration**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe manage.py makemigrations lessons && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe manage.py migrate lessons
```
Expected: creates `apps/lessons/migrations/0007_slidedeck.py` (verify the number is next after 0006) and applies it without error.

- [ ] **Step 5: Run test to verify it passes**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py::test_slidedeck_defaults -v
```
Expected: PASS.

- [ ] **Step 6: Commit (checkpoint)**

```bash
git add apps/lessons/models.py apps/lessons/migrations/0007_slidedeck.py tests/test_slides.py
git commit -m "feat: add SlideDeck model for server-rendered slide decks"
```

---

## Task 2: Conversion service — `convert_deck`

**Files:**
- Create: `apps/lessons/services/__init__.py` (only if `apps/lessons/services.py` does NOT already exist as a module — see Step 1)
- Create: `apps/lessons/services/slides.py`
- Test: `tests/test_slides.py`

> **IMPORTANT:** Prior work created `apps/lessons/services.py` (the SM-2 module).
> Python cannot have both `services.py` and a `services/` package. **Do NOT
> convert it.** Put the new code in a flat module `apps/lessons/slides_service.py`
> instead, and use that path everywhere below. (Rename in this plan: wherever it
> says `apps/lessons/services/slides.py`, create `apps/lessons/slides_service.py`.)

- [ ] **Step 1: Confirm the module path**

Run:
```bash
ls E:/passmark/apps/lessons/services.py
```
Expected: file exists → use `apps/lessons/slides_service.py` (flat module). Proceed.

- [ ] **Step 2: Write the failing test (real conversion against the seeded deck)**

Append to `tests/test_slides.py`:
```python
import os
import shutil
from django.conf import settings
from django.core.files import File

from apps.lessons.slides_service import convert_deck, deck_render_dir, manifest_path

SAMPLE_PPTX = settings.BASE_DIR / 'media' / 'lesson_slides' / 'study-skills-deck.pptx'


requires_soffice = pytest.mark.skipif(
    not settings.LIBREOFFICE_BIN or not os.path.exists(settings.LIBREOFFICE_BIN),
    reason='LibreOffice not installed',
)


@pytest.fixture
def lesson_with_pptx(slides_lesson):
    assert SAMPLE_PPTX.exists(), f'missing sample deck: {SAMPLE_PPTX}'
    with open(SAMPLE_PPTX, 'rb') as fh:
        slides_lesson.slides_file.save('study-skills-deck.pptx', File(fh), save=True)
    yield slides_lesson
    # cleanup rendered output
    d = deck_render_dir(slides_lesson)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)


@requires_soffice
def test_convert_deck_produces_images_and_manifest(lesson_with_pptx):
    import json
    from PIL import Image

    deck = convert_deck(lesson_with_pptx)
    assert deck.status == 'ready'
    assert deck.slide_count >= 1
    assert deck.aspect_ratio > 0

    mpath = manifest_path(lesson_with_pptx)
    assert os.path.exists(mpath)
    manifest = json.loads(open(mpath, encoding='utf-8').read())
    assert manifest['count'] == deck.slide_count
    assert len(manifest['slides']) == deck.slide_count

    first = manifest['slides'][0]
    # image file exists and is not blank (has light pixels)
    img_fs = settings.MEDIA_ROOT / first['image'].split('/media/', 1)[1]
    im = Image.open(img_fs).convert('L')
    px = list(im.getdata())
    assert max(px) > 200, 'rendered slide appears blank/dark'
    assert 'text' in first and 'notes' in first


@requires_soffice
def test_convert_deck_is_idempotent(lesson_with_pptx):
    deck1 = convert_deck(lesson_with_pptx)
    h1 = deck1.source_hash
    deck2 = convert_deck(lesson_with_pptx)   # same hash → no re-render
    assert deck2.source_hash == h1
    assert deck2.status == 'ready'
```

- [ ] **Step 3: Run test to verify it fails**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py -k convert_deck -v
```
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.lessons.slides_service'`.

- [ ] **Step 4: Implement the service**

Create `apps/lessons/slides_service.py`:
```python
"""Server-side PowerPoint → image-deck conversion.

Pipeline: LibreOffice (.pptx → PDF) → PyMuPDF (PDF → PNG + thumb) →
python-pptx (text + speaker notes) → manifest.json. Tracked by SlideDeck.

Pure of HTTP/Alpine concerns: bytes/files in, images + manifest out.
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone

from django.conf import settings

from .models import Lesson, SlideDeck


def deck_render_dir(lesson) -> str:
    """Absolute filesystem dir holding rendered output for a lesson."""
    return os.path.join(settings.MEDIA_ROOT, settings.SLIDES_RENDER_DIR, str(lesson.pk))


def _media_url(rel_fs_path: str) -> str:
    """Map an absolute path under MEDIA_ROOT to its /media/ URL."""
    rel = os.path.relpath(rel_fs_path, settings.MEDIA_ROOT).replace(os.sep, '/')
    return settings.MEDIA_URL.rstrip('/') + '/' + rel


def manifest_path(lesson) -> str:
    return os.path.join(deck_render_dir(lesson), 'manifest.json')


def _file_hash(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _pptx_to_pdf(src_path: str, out_dir: str) -> str:
    """Convert with LibreOffice headless; return the produced PDF path."""
    soffice = settings.LIBREOFFICE_BIN
    if not soffice or not os.path.exists(soffice):
        raise RuntimeError('LibreOffice (soffice) not found; set LIBREOFFICE_BIN')
    # A throwaway user profile avoids "soffice already running" collisions.
    profile = os.path.join(out_dir, 'lo_profile')
    cmd = [
        soffice, '--headless', '--norestore', '--nologo', '--nofirststartwizard',
        f'-env:UserInstallation=file:///{profile.replace(os.sep, "/")}',
        '--convert-to', 'pdf', '--outdir', out_dir, src_path,
    ]
    subprocess.run(
        cmd, check=True, timeout=settings.SLIDES_CONVERT_TIMEOUT,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    base = os.path.splitext(os.path.basename(src_path))[0]
    pdf = os.path.join(out_dir, base + '.pdf')
    if not os.path.exists(pdf):
        raise RuntimeError('LibreOffice did not produce a PDF')
    return pdf


def _render_pdf_to_images(pdf_path: str, out_dir: str):
    """Render each PDF page to PNG + WEBP thumb. Returns (slides_meta, aspect)."""
    import fitz  # PyMuPDF

    doc = fitz.open(pdf_path)
    dpi = settings.SLIDES_RENDER_DPI
    max_edge = settings.SLIDES_MAX_EDGE
    thumb_w = settings.SLIDES_THUMB_WIDTH
    slides = []
    aspect = 1.7778
    for i, page in enumerate(doc, start=1):
        rect = page.rect
        if rect.height:
            aspect = float(rect.width) / float(rect.height)
        zoom = dpi / 72.0
        # cap longest edge
        longest_pt = max(rect.width, rect.height)
        if longest_pt * zoom > max_edge:
            zoom = max_edge / longest_pt
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        img_name = f'slide-{i:03d}.png'
        pix.save(os.path.join(out_dir, img_name))

        # thumbnail
        tzoom = thumb_w / rect.width if rect.width else 0.25
        tpix = page.get_pixmap(matrix=fitz.Matrix(tzoom, tzoom), alpha=False)
        thumb_name = f'thumb-{i:03d}.png'
        tpix.save(os.path.join(out_dir, thumb_name))

        slides.append({
            'index': i, 'image_name': img_name, 'thumb_name': thumb_name,
            'w': pix.width, 'h': pix.height,
        })
    doc.close()
    return slides, aspect


def _extract_text_and_notes(pptx_path: str):
    """Return list of {text, notes} per slide from the original .pptx."""
    from pptx import Presentation

    prs = Presentation(pptx_path)
    out = []
    for slide in prs.slides:
        texts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                texts.append(shape.text_frame.text)
        notes = ''
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text
        out.append({'text': '\n'.join(t for t in texts if t).strip(),
                    'notes': (notes or '').strip()})
    return out


def convert_deck(lesson, *, force: bool = False) -> SlideDeck:
    """Render `lesson.slides_file` to an image deck + manifest. Idempotent."""
    deck, _ = SlideDeck.objects.get_or_create(lesson=lesson)

    if not lesson.slides_file:
        deck.status = SlideDeck.STATUS_FAILED
        deck.error = 'No slides_file on lesson'
        deck.save(update_fields=['status', 'error', 'updated_at'])
        return deck

    src_path = lesson.slides_file.path
    src_hash = _file_hash(src_path)
    if (not force and deck.status == SlideDeck.STATUS_READY
            and deck.source_hash == src_hash and os.path.exists(manifest_path(lesson))):
        return deck

    deck.status = SlideDeck.STATUS_PROCESSING
    deck.error = ''
    deck.save(update_fields=['status', 'error', 'updated_at'])

    out_dir = deck_render_dir(lesson)
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)

    try:
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = _pptx_to_pdf(src_path, tmp)
            slides_meta, aspect = _render_pdf_to_images(pdf_path, out_dir)

        notes_meta = []
        try:
            notes_meta = _extract_text_and_notes(src_path)
        except Exception:  # text extraction is best-effort
            notes_meta = []

        slides = []
        for s in slides_meta:
            extra = notes_meta[s['index'] - 1] if s['index'] - 1 < len(notes_meta) else {}
            slides.append({
                'index': s['index'],
                'image': _media_url(os.path.join(out_dir, s['image_name'])),
                'thumb': _media_url(os.path.join(out_dir, s['thumb_name'])),
                'w': s['w'], 'h': s['h'],
                'text': extra.get('text', ''),
                'notes': extra.get('notes', ''),
            })

        manifest = {
            'version': 1,
            'lesson_id': str(lesson.pk),
            'count': len(slides),
            'aspect': aspect,
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'source_hash': src_hash,
            'slides': slides,
        }
        with open(manifest_path(lesson), 'w', encoding='utf-8') as fh:
            json.dump(manifest, fh)

        deck.status = SlideDeck.STATUS_READY
        deck.slide_count = len(slides)
        deck.aspect_ratio = aspect or 1.7778
        deck.source_hash = src_hash
        deck.error = ''
        deck.save()
    except Exception as exc:  # noqa: BLE001 — surface any failure to the client
        deck.status = SlideDeck.STATUS_FAILED
        deck.error = f'{type(exc).__name__}: {exc}'[:2000]
        deck.save(update_fields=['status', 'error', 'updated_at'])
    return deck
```

- [ ] **Step 5: Run tests to verify they pass**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py -k convert_deck -v
```
Expected: both `test_convert_deck_*` PASS (or SKIP if LibreOffice missing — re-run after Task 0 install).

- [ ] **Step 6: Commit (checkpoint)**

```bash
git add apps/lessons/slides_service.py tests/test_slides.py
git commit -m "feat: add convert_deck slide rendering pipeline"
```

---

## Task 3: Stale-on-change signal

**Files:**
- Create: `apps/lessons/signals.py`
- Modify: `apps/lessons/apps.py`
- Test: `tests/test_slides.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_slides.py`:
```python
def test_changing_slides_file_marks_deck_pending(db, slides_lesson):
    # Pretend a previous render finished.
    deck = SlideDeck.objects.create(
        lesson=slides_lesson, status='ready', slide_count=3, source_hash='oldhash')
    from django.core.files.base import ContentFile
    slides_lesson.slides_file.save('new.pptx', ContentFile(b'PK\x03\x04 new'), save=True)
    deck.refresh_from_db()
    assert deck.status == 'pending'
```

- [ ] **Step 2: Run test to verify it fails**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py::test_changing_slides_file_marks_deck_pending -v
```
Expected: FAIL — deck.status stays `ready`.

- [ ] **Step 3: Implement the signal**

Create `apps/lessons/signals.py`:
```python
"""Invalidate a SlideDeck when its lesson's slides_file changes."""
from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver

from .models import Lesson, SlideDeck


@receiver(pre_save, sender=Lesson)
def _stash_old_slides_file(sender, instance, **kwargs):
    if not instance.pk:
        instance._old_slides_file = None
        return
    try:
        instance._old_slides_file = (
            Lesson.objects.filter(pk=instance.pk)
            .values_list('slides_file', flat=True).first())
    except Exception:
        instance._old_slides_file = None


@receiver(post_save, sender=Lesson)
def _invalidate_deck_on_file_change(sender, instance, created, **kwargs):
    if created:
        return
    new_name = instance.slides_file.name if instance.slides_file else ''
    old_name = getattr(instance, '_old_slides_file', None)
    if old_name is not None and new_name != old_name:
        SlideDeck.objects.filter(lesson=instance).update(
            status=SlideDeck.STATUS_PENDING, source_hash='')
```

- [ ] **Step 4: Register the signal**

In `apps/lessons/apps.py`, add a `ready()` to `LessonsConfig`:
```python
    def ready(self):
        from . import signals  # noqa: F401
```

- [ ] **Step 5: Run test to verify it passes**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py::test_changing_slides_file_marks_deck_pending -v
```
Expected: PASS.

- [ ] **Step 6: Commit (checkpoint)**

```bash
git add apps/lessons/signals.py apps/lessons/apps.py tests/test_slides.py
git commit -m "feat: invalidate slide deck when slides_file changes"
```

---

## Task 4: Management command `convert_slides`

**Files:**
- Create: `apps/lessons/management/commands/convert_slides.py`
- (Ensure `apps/lessons/management/__init__.py` and `.../commands/__init__.py` exist.)

- [ ] **Step 1: Ensure package files exist**

Run:
```bash
ls E:/passmark/apps/lessons/management/commands/__init__.py || (mkdir -p E:/passmark/apps/lessons/management/commands && touch E:/passmark/apps/lessons/management/__init__.py E:/passmark/apps/lessons/management/commands/__init__.py)
```
Expected: the `__init__.py` files exist (no error).

- [ ] **Step 2: Write the command**

Create `apps/lessons/management/commands/convert_slides.py`:
```python
from django.core.management.base import BaseCommand

from apps.lessons.models import Lesson
from apps.lessons.slides_service import convert_deck


class Command(BaseCommand):
    help = 'Render slide decks (.pptx) to image decks + manifests.'

    def add_arguments(self, parser):
        parser.add_argument('--lesson', help='Lesson pk to convert')
        parser.add_argument('--all', action='store_true', help='Convert all slides lessons')
        parser.add_argument('--force', action='store_true', help='Re-render even if cached')

    def handle(self, *args, **opts):
        qs = Lesson.objects.filter(content_type='slides').exclude(slides_file='')
        if opts.get('lesson'):
            qs = qs.filter(pk=opts['lesson'])
        elif not opts.get('all'):
            self.stderr.write('Pass --lesson <id> or --all')
            return
        for lesson in qs:
            self.stdout.write(f'Converting {lesson.pk} "{lesson.title}"…')
            deck = convert_deck(lesson, force=opts.get('force', False))
            msg = f'  → {deck.status} ({deck.slide_count} slides)'
            if deck.status == 'failed':
                self.stderr.write(msg + f' :: {deck.error}')
            else:
                self.stdout.write(self.style.SUCCESS(msg))
```

- [ ] **Step 3: Verify command is registered**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe manage.py convert_slides --help
```
Expected: usage text listing `--lesson`, `--all`, `--force`.

- [ ] **Step 4: Commit (checkpoint)**

```bash
git add apps/lessons/management/commands/convert_slides.py
git commit -m "feat: add convert_slides management command"
```

---

## Task 5: API action `GET /api/v1/lessons/<id>/slides/`

**Files:**
- Modify: `apps/lessons/views.py` (add action to `FlatLessonViewSet`, ~after line 228)
- Test: `tests/test_slides.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_slides.py`:
```python
from rest_framework.test import APIClient


@pytest.fixture
def student(db):
    return User.objects.create_user(
        email='deck.student@passmark.test', password='x', role='student')


def test_slides_endpoint_requires_auth(db, slides_lesson):
    client = APIClient()
    r = client.get(f'/api/v1/lessons/{slides_lesson.pk}/slides/')
    assert r.status_code in (401, 403)


def test_slides_endpoint_no_file_returns_failed(db, slides_lesson, student):
    client = APIClient()
    client.force_authenticate(student)
    r = client.get(f'/api/v1/lessons/{slides_lesson.pk}/slides/')
    assert r.status_code == 200
    assert r.json()['status'] == 'failed'


def test_slides_endpoint_ready_returns_manifest(db, lesson_with_pptx, student, settings):
    # Seed a ready deck + manifest by running conversion (skip if no soffice).
    if not settings.LIBREOFFICE_BIN or not os.path.exists(settings.LIBREOFFICE_BIN):
        pytest.skip('LibreOffice not installed')
    convert_deck(lesson_with_pptx)
    client = APIClient()
    client.force_authenticate(student)
    r = client.get(f'/api/v1/lessons/{lesson_with_pptx.pk}/slides/')
    assert r.status_code == 200
    body = r.json()
    assert body['status'] == 'ready'
    assert body['count'] >= 1
    assert len(body['slides']) == body['count']
```

- [ ] **Step 2: Run tests to verify they fail**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py -k endpoint -v
```
Expected: FAIL — 404 (no `slides` route).

- [ ] **Step 3: Implement the action**

In `apps/lessons/views.py`, add this action inside `FlatLessonViewSet` (after the `track` action, before the next `@action` at line 230). Add `import json, os, threading` and `from django.conf import settings` at the top if not present:
```python
    @action(detail=True, methods=['get'])
    def slides(self, request, pk=None):
        """Return the rendered slide manifest; lazily kick off conversion."""
        import json
        import os
        import threading
        from django.conf import settings
        from .models import SlideDeck
        from .slides_service import convert_deck, manifest_path

        lesson = self.get_object()
        if not lesson.slides_file:
            return Response({'status': 'failed', 'detail': 'No slides uploaded.'})

        deck, _ = SlideDeck.objects.get_or_create(lesson=lesson)

        if deck.status == SlideDeck.STATUS_READY and os.path.exists(manifest_path(lesson)):
            with open(manifest_path(lesson), encoding='utf-8') as fh:
                return Response(json.load(fh))

        if deck.status == SlideDeck.STATUS_FAILED:
            return Response({
                'status': 'failed', 'error': deck.error,
                'slides_file': lesson.slides_file.url,
            })

        if deck.status != SlideDeck.STATUS_PROCESSING:
            # Mark processing and convert off the request thread.
            deck.status = SlideDeck.STATUS_PROCESSING
            deck.save(update_fields=['status', 'updated_at'])
            lesson_id = lesson.pk

            def _run():
                try:
                    from django.db import connection
                    convert_deck(lesson)
                finally:
                    connection.close()

            threading.Thread(target=_run, daemon=True).start()

        return Response({'status': 'processing'}, status=202)
```

> The background thread re-fetches nothing fancy; it closes its DB connection to
> avoid leaking SQLite handles. A duplicate poll lands while status is
> `processing` and just returns 202 — the state flag is the guard.

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py -k endpoint -v
```
Expected: `requires_auth` and `no_file_returns_failed` PASS; `ready_returns_manifest` PASS (or SKIP without LibreOffice).

- [ ] **Step 5: Run the whole slides suite + full suite for regressions**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest tests/test_slides.py -v && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest -q
```
Expected: slides suite green; total count = prior 267 + new slides tests, no failures.

- [ ] **Step 6: Commit (checkpoint)**

```bash
git add apps/lessons/views.py tests/test_slides.py
git commit -m "feat: add /lessons/<id>/slides/ manifest endpoint with lazy conversion"
```

---

## Task 6: Viewer rewrite — `slidesReader()`

**Files:**
- Modify: `static/js/lessons/player.js:1830-1907` (replace `slidesReader()`; keep `loadPptxPreview`/`PPTX_PREVIEW_VER` for fallback)

- [ ] **Step 1: Replace `slidesReader()`**

In `static/js/lessons/player.js`, replace the entire `function slidesReader() { … }` (lines ~1830–1907) with:
```javascript
function slidesReader() {
  return {
    // status: 'loading' | 'processing' | 'ready' | 'failed' | 'fallback'
    status: 'loading',
    slides: [], aspect: 1.7778,
    cur: 1,                          // 1-based current slide
    zoomMode: 'fit',                 // 'fit' | 'custom'
    zoom: 1,                         // multiplier when zoomMode==='custom'
    showThumbs: true, showNotes: false, showSearch: false,
    searchQ: '', searchHits: [],
    presenting: false,
    _pollTimer: null, _pollDelay: 1200, _pollTries: 0,

    get total() { return this.slides.length; },
    get curSlide() { return this.slides[this.cur - 1] || {}; },

    async setupSlides() {
      const L = window.__lesson || {};
      this.lessonId = L.id || (document.querySelector('[data-lesson-id]') || {}).dataset?.lessonId;
      if (!this.lessonId) { this.status = 'failed'; return; }
      this._bindKeys();
      this._bindSwap();
      await this._poll();
    },

    async _poll() {
      try {
        const r = await Auth.apiFetch('/api/v1/lessons/' + this.lessonId + '/slides/');
        if (!r) throw new Error('no response');
        const d = await r.json();
        if (d.status === 'ready' || (d.slides && d.count)) {
          this.slides = d.slides || [];
          this.aspect = d.aspect || 1.7778;
          this.status = 'ready';
          this.cur = 1;
          this._cacheNear();
          return;
        }
        if (d.status === 'failed') { this._toFallback(); return; }
        // processing → keep polling with gentle backoff (cap ~60s total)
        this.status = 'processing';
        this._pollTries++;
        if (this._pollTries > 40) { this._toFallback(); return; }
        this._pollDelay = Math.min(3000, this._pollDelay + 200);
        this._pollTimer = setTimeout(() => this._poll(), this._pollDelay);
      } catch (e) {
        console.warn('slides poll failed', e);
        this._toFallback();
      }
    },

    _toFallback() {
      this.status = 'fallback';
      this.$nextTick(() => this.setupSlidesFallback());
    },

    // ── Legacy client-side render (kept as the failure path) ──────────
    async setupSlidesFallback() {
      const L = window.__lesson || {};
      if (!L.slides_file) { this.status = 'failed'; return; }
      try {
        await loadPptxPreview();
        const view = document.getElementById('slides-fallback-view');
        const scroll = document.getElementById('slides-fallback-scroll');
        if (!view || !scroll) return;
        const w = Math.max(480, (scroll.clientWidth || 720) - 24);
        _pptxPreviewer = window.pptxPreview.init(view, { width: w, height: Math.round(w * 0.5625) });
        const buf = await (await fetch(L.slides_file)).arrayBuffer();
        await _pptxPreviewer.preview(buf);
      } catch (e) {
        console.warn('pptx-preview fallback failed', e);
        this.status = 'failed';
      }
    },

    // ── Navigation ───────────────────────────────────────────────────
    go(i) {
      if (!this.total) return;
      this.cur = Math.min(this.total, Math.max(1, i));
      this._cacheNear();
      this._announce();
    },
    prev() { this.go(this.cur - 1); },
    next() { this.go(this.cur + 1); },
    first() { this.go(1); },
    last() { this.go(this.total); },

    _cacheNear() {
      // Pre-warm neighbour full images so next/prev feel instant.
      [this.cur - 1, this.cur, this.cur + 1].forEach(n => {
        const s = this.slides[n - 1];
        if (s && s.image) { const im = new Image(); im.src = s.image; }
      });
    },
    _announce() {
      const live = document.getElementById('slides-live');
      if (live) live.textContent = 'Slide ' + this.cur + ' of ' + this.total;
    },

    // ── Zoom ─────────────────────────────────────────────────────────
    fit() { this.zoomMode = 'fit'; this.zoom = 1; },
    zoom100() { this.zoomMode = 'custom'; this.zoom = 1; },
    zoomIn() { this.zoomMode = 'custom'; this.zoom = Math.min(4, this.zoom + 0.25); },
    zoomOut() { this.zoomMode = 'custom'; this.zoom = Math.max(0.5, this.zoom - 0.25); },
    get stageStyle() {
      if (this.zoomMode === 'fit') return 'width:100%;height:100%;';
      return 'width:' + (this.zoom * 100) + '%;height:auto;';
    },

    // ── Search ───────────────────────────────────────────────────────
    runSearch() {
      const q = (this.searchQ || '').trim().toLowerCase();
      if (!q) { this.searchHits = []; return; }
      this.searchHits = this.slides
        .filter(s => (s.text || '').toLowerCase().includes(q))
        .map(s => s.index);
      if (this.searchHits.length) this.go(this.searchHits[0]);
    },
    nextHit() {
      if (!this.searchHits.length) return;
      const after = this.searchHits.find(i => i > this.cur);
      this.go(after || this.searchHits[0]);
    },

    // ── Fullscreen presentation ──────────────────────────────────────
    togglePresent() {
      const el = document.getElementById('slides-present');
      if (document.fullscreenElement) { document.exitFullscreen(); return; }
      if (!el) return;
      el.requestFullscreen().then(() => {
        this.presenting = true;
        el.focus && el.focus();
      }).catch(() => {});
    },
    stageClick(e) {
      // Click-to-advance: right 60% → next, left 40% → prev.
      const r = e.currentTarget.getBoundingClientRect();
      if ((e.clientX - r.left) / r.width > 0.4) this.next(); else this.prev();
    },

    // ── Key + lifecycle plumbing ─────────────────────────────────────
    _bindKeys() {
      this._onKey = (e) => {
        const tag = (e.target && e.target.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select') {
          if (e.key === 'Escape') { this.showSearch = false; e.target.blur(); }
          return;
        }
        if (e.ctrlKey || e.metaKey) return;
        switch (e.key) {
          case 'ArrowRight': case 'PageDown': case ' ': e.preventDefault(); this.next(); break;
          case 'ArrowLeft': case 'PageUp': case 'Backspace': e.preventDefault(); this.prev(); break;
          case 'Home': this.first(); break;
          case 'End': this.last(); break;
          case 'f': case 'F': this.togglePresent(); break;
          case '/': e.preventDefault(); this.showSearch = true;
                    this.$nextTick(() => { const i = document.getElementById('slides-search-input'); i && i.focus(); }); break;
          case 'Escape': if (this.showSearch) this.showSearch = false; break;
        }
      };
      document.addEventListener('keydown', this._onKey);
      this._onFs = () => { this.presenting = !!document.fullscreenElement; };
      document.addEventListener('fullscreenchange', this._onFs);
    },
    _bindSwap() {
      this._onSwap = () => {
        document.removeEventListener('keydown', this._onKey);
        document.removeEventListener('fullscreenchange', this._onFs);
        if (this._pollTimer) clearTimeout(this._pollTimer);
        _pptxPreviewer = null;
        window.removeEventListener('lesson-swap', this._onSwap);
      };
      window.addEventListener('lesson-swap', this._onSwap);
    },
    startRz(e, mode) { _dragResize(e, e.target.closest('.pdf-frame'), mode); },
  };
}
```

> `window.__lesson.id` must hold the lesson UUID. Verify it does (search
> `__lesson` in `templates/lessons/player.html`). If `id` is absent, add
> `data-lesson-id="{{ lesson.id }}"` to the slides container in Step of Task 7
> and the code already falls back to it.

- [ ] **Step 2: Syntax check**

Run:
```bash
cd E:/passmark && node --check static/js/lessons/player.js
```
Expected: no output (valid JS). If `node` is unavailable, load the page in Task 8 and watch the console.

- [ ] **Step 3: Commit (checkpoint)**

```bash
git add static/js/lessons/player.js
git commit -m "feat: rewrite slidesReader as image-deck viewer"
```

---

## Task 7: Viewer markup — `_media_stage.html`

**Files:**
- Modify: `templates/lessons/_media_stage.html:275-320` (replace the slides block)

- [ ] **Step 1: Replace the slides `<template>` block**

In `templates/lessons/_media_stage.html`, replace lines 275–320 (the entire
`<!-- SLIDES … -->` template plus the "not uploaded" div) with:
```html
<!-- SLIDES — PowerPoint viewer (server-rendered image deck) -->
<template x-if="lesson.content_type === 'slides' && lesson.slides_file">
  <div x-data="slidesReader()" x-init="setupSlides()" :data-lesson-id="lesson.id">
    <div class="pdf-frame slides-frame">
      <!-- Toolbar -->
      <div class="pdf-toolbar">
        <div class="pdf-tools">
          <button @click="showThumbs = !showThumbs" class="pdf-btn" :class="showThumbs ? 'on' : ''"
                  title="Toggle thumbnails" aria-label="Toggle thumbnails">▤</button>
          <button @click="prev()" class="pdf-btn" aria-label="Previous slide" title="Previous (←)">‹</button>
          <button @click="next()" class="pdf-btn" aria-label="Next slide" title="Next (→)">›</button>
          <span class="pdf-meta" x-show="status === 'ready'">
            <span x-text="cur"></span> / <span x-text="total"></span>
          </span>
        </div>
        <div class="pdf-tools" x-show="status === 'ready'">
          <button @click="zoomOut()" class="pdf-btn" title="Zoom out" aria-label="Zoom out">−</button>
          <button @click="fit()" class="pdf-btn" :class="zoomMode === 'fit' ? 'on' : ''" title="Fit to screen">Fit</button>
          <button @click="zoom100()" class="pdf-btn" title="Actual size">100%</button>
          <button @click="zoomIn()" class="pdf-btn" title="Zoom in" aria-label="Zoom in">+</button>
        </div>
        <div class="pdf-tools">
          <button @click="showSearch = !showSearch" class="pdf-btn" :class="showSearch ? 'on' : ''"
                  title="Search slides (/)" aria-label="Search slides">⌕</button>
          <button @click="showNotes = !showNotes" class="pdf-btn" :class="showNotes ? 'on' : ''"
                  title="Speaker notes" aria-label="Speaker notes">🗒</button>
          <button @click="togglePresent()" class="pdf-btn" title="Present fullscreen (F)" aria-label="Present fullscreen">⛶</button>
          <button onclick="window.print()" class="pdf-btn" title="Print" aria-label="Print">🖨</button>
          <a :href="lesson.slides_file" download class="pdf-btn pdf-dl" style="text-decoration:none">Download</a>
        </div>
      </div>

      <!-- Search bar -->
      <div x-show="showSearch" x-cloak class="slides-searchbar">
        <input id="slides-search-input" type="search" x-model="searchQ" @keydown.enter="runSearch()"
               placeholder="Search slide text…" class="slides-search-input" aria-label="Search slide text">
        <button @click="runSearch()" class="pdf-btn">Search</button>
        <button @click="nextHit()" class="pdf-btn" x-show="searchHits.length">Next hit</button>
        <span class="pdf-meta" x-show="searchQ" x-text="searchHits.length + ' slide(s)'"></span>
      </div>

      <!-- Status: loading / processing -->
      <div x-show="status === 'loading' || status === 'processing'"
           style="padding:60px;text-align:center;color:var(--t-muted2);font-size:13px;">
        <div class="slides-spinner" aria-hidden="true"></div>
        <p x-text="status === 'processing' ? 'Preparing slides…' : 'Loading slides…'"></p>
      </div>

      <!-- READY: thumbnails + stage + notes -->
      <div x-show="status === 'ready'" class="slides-body">
        <!-- Thumbnail rail -->
        <div class="slides-thumbs" x-show="showThumbs" role="listbox" aria-label="Slide thumbnails">
          <template x-for="s in slides" :key="s.index">
            <button class="slides-thumb" :class="cur === s.index ? 'active' : ''"
                    @click="go(s.index)" :aria-label="'Go to slide ' + s.index"
                    :aria-selected="cur === s.index">
              <img :src="s.thumb" loading="lazy" :alt="'Slide ' + s.index">
              <span class="slides-thumb-no" x-text="s.index"></span>
            </button>
          </template>
        </div>

        <!-- Main stage -->
        <div id="slides-present" class="slides-stagewrap" tabindex="0" :class="presenting ? 'presenting' : ''">
          <div class="slides-stage" @click="presenting && stageClick($event)"
               :style="zoomMode === 'custom' ? 'overflow:auto' : ''">
            <img :src="curSlide.image" :style="stageStyle" class="slides-img"
                 :alt="'Slide ' + cur + (curSlide.text ? ': ' + curSlide.text.slice(0,80) : '')">
          </div>
          <!-- Presenting overlay controls -->
          <div class="slides-present-bar" x-show="presenting">
            <button @click.stop="prev()" class="pdf-btn">‹</button>
            <span class="pdf-meta"><span x-text="cur"></span> / <span x-text="total"></span></span>
            <button @click.stop="next()" class="pdf-btn">›</button>
          </div>
        </div>

        <!-- Speaker notes -->
        <div class="slides-notes" x-show="showNotes">
          <h4 class="slides-notes-h">Speaker notes — slide <span x-text="cur"></span></h4>
          <p class="slides-notes-body" x-text="curSlide.notes || 'No notes for this slide.'"></p>
        </div>
      </div>

      <!-- FALLBACK: client-side pptx-preview -->
      <div x-show="status === 'fallback'" x-cloak>
        <div id="slides-fallback-scroll" class="pdf-scroll">
          <div id="slides-fallback-view" class="slides-view"></div>
        </div>
      </div>

      <!-- FAILED -->
      <div x-show="status === 'failed'" x-cloak style="padding:48px;text-align:center;">
        <div style="font-size:40px;margin-bottom:8px;">📊</div>
        <p style="font-size:13px;color:var(--t-muted2);margin-bottom:12px;">Could not display these slides in the browser.</p>
        <a :href="lesson.slides_file" download
           class="px-4 py-2 bg-sky text-white text-xs font-semibold rounded-lg">Download slides</a>
      </div>

      <!-- a11y live region -->
      <div id="slides-live" class="sr-only" aria-live="polite"></div>

      <!-- Drag-resize handles -->
      <div class="rz rz-r" @pointerdown="startRz($event, 'w')" aria-hidden="true"></div>
      <div class="rz rz-b" @pointerdown="startRz($event, 'h')" aria-hidden="true"></div>
      <div class="rz rz-c" @pointerdown="startRz($event, 'wh')" aria-hidden="true"></div>
    </div>
  </div>
</template>
<div x-show="lesson.content_type === 'slides' && !lesson.slides_file"
     style="background:var(--t-surface);border:1px solid var(--t-border);border-radius:14px;padding:48px;text-align:center;">
  <div style="font-size:40px;margin-bottom:8px;">📊</div>
  <p style="font-size:13px;color:var(--t-muted2);">Slides not yet uploaded.</p>
</div>
```

> If `.sr-only` is not already a global class, the CSS in Task 8 defines it.

- [ ] **Step 2: Commit (checkpoint)**

```bash
git add templates/lessons/_media_stage.html
git commit -m "feat: PowerPoint viewer markup (thumbnails, stage, notes, search)"
```

---

## Task 8: Viewer CSS + cache-bust + verify in browser

**Files:**
- Modify: `templates/lessons/player.html` (add `<style>` block + bump `?v=12`→`?v=13` at line 942)
- Modify: `templates/courses/detail.html` (bump `player.js?v=12`→`?v=13`)
- Modify: `templates/dashboard/index.html` (bump `player.js?v=12`→`?v=13`)

- [ ] **Step 1: Add CSS**

In `templates/lessons/player.html`, inside the existing `{% block extra_head %}`/`<style>` area (near the other `.pdf-*` styles — search for `.pdf-frame`), add:
```css
/* ── PowerPoint viewer ─────────────────────────────────────────── */
.slides-frame { display:flex; flex-direction:column; }
.slides-searchbar { display:flex; gap:8px; align-items:center; padding:8px 12px;
  border-bottom:1px solid var(--t-border); background:var(--t-surface); }
.slides-search-input { flex:1; min-width:120px; padding:6px 10px; font-size:13px;
  border:1px solid var(--t-border); border-radius:8px; background:var(--t-bg); color:var(--t-text); }
.slides-body { display:flex; min-height:60vh; height:80vh; max-height:88vh; }
.slides-thumbs { width:140px; flex:0 0 140px; overflow-y:auto; padding:8px;
  border-right:1px solid var(--t-border); background:var(--t-surface); display:flex;
  flex-direction:column; gap:8px; }
.slides-thumb { position:relative; border:2px solid transparent; border-radius:6px;
  padding:0; cursor:pointer; background:none; line-height:0; }
.slides-thumb img { width:100%; border-radius:4px; box-shadow:0 1px 3px rgba(0,0,0,.15); }
.slides-thumb.active { border-color:var(--primary, #1d4ed8); }
.slides-thumb-no { position:absolute; bottom:2px; right:4px; font-size:10px; line-height:1;
  background:rgba(0,0,0,.6); color:#fff; padding:1px 4px; border-radius:3px; }
.slides-stagewrap { flex:1; display:flex; flex-direction:column; align-items:center;
  justify-content:center; background:#1f2430; padding:2%; position:relative; min-width:0; }
.slides-stage { width:90%; height:90%; display:flex; align-items:center; justify-content:center; }
.slides-img { max-width:100%; max-height:100%; object-fit:contain;
  box-shadow:0 6px 24px rgba(0,0,0,.4); background:#fff; }
.slides-notes { width:260px; flex:0 0 260px; overflow-y:auto; padding:14px;
  border-left:1px solid var(--t-border); background:var(--t-surface); }
.slides-notes-h { font-size:12px; font-weight:700; margin-bottom:8px; color:var(--t-muted2); }
.slides-notes-body { font-size:13px; white-space:pre-wrap; color:var(--t-text); }
.slides-spinner { width:28px; height:28px; margin:0 auto 12px; border:3px solid var(--t-border);
  border-top-color:var(--primary, #1d4ed8); border-radius:50%; animation:slides-spin .8s linear infinite; }
@keyframes slides-spin { to { transform:rotate(360deg); } }
/* Fullscreen presentation */
.slides-stagewrap.presenting, #slides-present:fullscreen { background:#000; padding:0;
  width:100vw; height:100vh; cursor:pointer; }
#slides-present:fullscreen .slides-stage { width:100%; height:100%; }
.slides-present-bar { position:absolute; bottom:16px; left:50%; transform:translateX(-50%);
  display:flex; gap:12px; align-items:center; background:rgba(0,0,0,.6); color:#fff;
  padding:6px 14px; border-radius:999px; opacity:0; transition:opacity .2s; }
#slides-present:fullscreen:hover .slides-present-bar { opacity:1; }
.sr-only { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden;
  clip:rect(0,0,0,0); white-space:nowrap; border:0; }
/* Responsive: stack rail/notes under the stage on small screens */
@media (max-width:768px) {
  .slides-body { flex-direction:column; height:auto; }
  .slides-thumbs { width:100%; flex:0 0 auto; flex-direction:row; overflow-x:auto; border-right:none;
    border-bottom:1px solid var(--t-border); }
  .slides-thumb { flex:0 0 90px; }
  .slides-stagewrap { min-height:50vh; }
  .slides-notes { width:100%; flex:0 0 auto; border-left:none; border-top:1px solid var(--t-border); }
}
```

- [ ] **Step 2: Bump the cache-bust in all three templates**

- `templates/lessons/player.html:942`: `player.js' %}?v=12` → `?v=13`.
- `templates/courses/detail.html`: literal `/static/js/lessons/player.js?v=12` → `?v=13`.
- `templates/dashboard/index.html`: literal `/static/js/lessons/player.js?v=12` → `?v=13`.

Verify none remain:
```bash
cd E:/passmark && grep -rn "player.js?v=12\|player.js' %}?v=12" templates/
```
Expected: no matches.

- [ ] **Step 3: Pre-warm the seeded deck & start the server**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe manage.py convert_slides --all
```
Expected: `→ ready (N slides)` for `study-skills-deck.pptx`.

Then ensure a dev server is running on a clean port (kill stale :8001 first if needed — prior sessions note orphan servers serve stale templates):
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe manage.py runserver 127.0.0.1:8001
```

- [ ] **Step 4: Visually verify the target lesson**

Open `http://127.0.0.1:8001/lessons/8dce0490-6a65-4d9a-af3c-d42bbae2bdb6/`.
Confirm: large slide stage (~80–90% width), thumbnail rail, `N/total` counter,
prev/next work, ←/→/Space change slides, Fit/100%/±, search jumps, notes panel
shows text, ⛶ enters fullscreen with one slide filling the screen + click-to-
advance, Download present.

- [ ] **Step 5: Commit (checkpoint)**

```bash
git add templates/lessons/player.html templates/courses/detail.html templates/dashboard/index.html
git commit -m "feat: PowerPoint viewer styles + cache-bust player.js v13"
```

---

## Task 9: Playwright smoke `slides_verify.py`

**Files:**
- Create: `slides_verify.py` (repo root, mirrors existing `*_verify.py`)

- [ ] **Step 1: Inspect an existing verify script for the auth/login pattern**

Run:
```bash
cd E:/passmark && sed -n '1,60p' flex_viewer_verify.py
```
Expected: shows how it reads `BASE`/`PASSMARK_BASE`, logs in (token in localStorage), and navigates. Reuse that exact login helper.

- [ ] **Step 2: Write the smoke script**

Create `slides_verify.py` following the same structure as `flex_viewer_verify.py`
(env-driven `BASE`, same login helper, sync Playwright). Core assertions after
navigating to the slides lesson `/lessons/8dce0490-6a65-4d9a-af3c-d42bbae2bdb6/`
and switching to the media stage:
```python
# (skeleton — adapt imports/login to match flex_viewer_verify.py)
page.wait_for_selector('.slides-stagewrap', timeout=30000)
total = int(page.inner_text('.pdf-meta >> nth=0').split('/')[1])
assert total >= 1, 'no slides counted'

# next via keyboard
page.keyboard.press('ArrowRight')
assert page.inner_text('.pdf-meta >> nth=0').strip().startswith('2')

# thumbnail jump
page.click('.slides-thumb >> nth=2')
assert page.inner_text('.pdf-meta >> nth=0').strip().startswith('3')

# zoom + search + notes toggles render
page.click('text=Fit')
page.click('[aria-label="Search slides"]')
page.fill('#slides-search-input', 'skill')
page.click('text=Search')
page.click('[aria-label="Speaker notes"]')
assert page.is_visible('.slides-notes')

# fullscreen present button exists & download present
assert page.is_visible('[aria-label="Present fullscreen"]')
assert page.is_visible('a.pdf-dl')
print('slides_verify: OK')
```

- [ ] **Step 3: Run the smoke**

Run:
```bash
cd E:/passmark && BASE=http://127.0.0.1:8001 venv/Scripts/python.exe slides_verify.py
```
Expected: `slides_verify: OK` with all assertions passing.

- [ ] **Step 4: Commit (checkpoint)**

```bash
git add slides_verify.py
git commit -m "test: add slides_verify Playwright smoke"
```

---

## Task 10: Full regression + final verification

- [ ] **Step 1: Full pytest**

Run:
```bash
cd E:/passmark && DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -m pytest -q
```
Expected: all pass (prior 267 + new slides tests). No failures.

- [ ] **Step 2: Page sweep (no regression)**

Run:
```bash
cd E:/passmark && BASE=http://127.0.0.1:8001 venv/Scripts/python.exe page_sweep.py
```
Expected: 24/24 (unchanged).

- [ ] **Step 3: Workspace sweep**

Run:
```bash
cd E:/passmark && BASE=http://127.0.0.1:8001 venv/Scripts/python.exe ws_sweep.py
```
Expected: same as baseline (the 2 known slides/ebook flakes may persist — the
slides flake should now be GONE since pptx-preview is no longer the primary
path; confirm the slides lesson passes).

- [ ] **Step 4: Confirm fallback path**

Temporarily set `LIBREOFFICE_BIN=` (empty) in env, delete the rendered dir for a
test lesson, reload — confirm the viewer shows the pptx-preview fallback (or the
Download card), not a hard error. Restore the env afterward.

Run:
```bash
cd E:/passmark && rm -rf media/slides_render/8dce0490-6a65-4d9a-af3c-d42bbae2bdb6 && LIBREOFFICE_BIN= DJANGO_SETTINGS_MODULE=config.settings.development venv/Scripts/python.exe -c "from apps.lessons.models import Lesson; from apps.lessons.slides_service import convert_deck; import django; django.setup()" 2>/dev/null; echo "manual reload check"
```
Expected: deck → `failed`; viewer shows fallback/download. Then re-run
`convert_slides --all` to restore `ready`.

- [ ] **Step 5: Final commit (checkpoint)**

```bash
git add -A
git commit -m "feat: PowerPoint-grade slide viewer (server-rendered deck)"
```

---

## Self-Review Notes (author)

- **Spec coverage:** large stage (Task 7/8 CSS 80–90%), responsive (Task 8 media query), fullscreen present (Task 6 `togglePresent` + Task 8 CSS), prev/next + keyboard (Task 6 `_bindKeys`), slide N/total (Task 7 toolbar), thumbnails (Task 7 rail), zoom controls (Task 6 + toolbar), presentation mode hides chrome (`#slides-present:fullscreen` CSS), click-to-advance (`stageClick`), search slide text (Task 5 manifest `text` + Task 6 `runSearch`), images/charts/tables (rendered as pixels — inherent), speaker notes (`notes` extraction + panel), download/print (toolbar), aspect ratio preserved (`aspect` from PDF + `object-fit:contain`), lazy load + caching (`loading="lazy"` thumbs + `_cacheNear`), a11y (alt text, `aria-live`, focus, real buttons). All covered.
- **Type/name consistency:** `convert_deck`, `deck_render_dir`, `manifest_path`, `slides_service` module, `SlideDeck.STATUS_*`, `slidesReader()` state names (`status`, `cur`, `total`, `go/prev/next`) used consistently across tasks.
- **Module-path correction:** `services.py` already exists → new code lives in flat `apps/lessons/slides_service.py` (Task 2 Step 1). Applied throughout.
- **Repo is not git** → commits are checkpoints; verification is mandatory.
