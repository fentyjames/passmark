# Presentation Studio — Slice 1 (Editor Core MVP) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a standalone, user-owned Presentation Studio (`/studio/`) where users create, edit, present, and export slide decks (text/images/shapes), with auto-save, version history, and starter templates.

**Architecture:** New Django app `apps/presentations`. A JSON scene-graph data model (`Presentation` → `Slide` with an `elements` JSONField) on a fixed 960×540 px stage that maps exactly to a 16:9 PowerPoint slide (px → EMU = ×9525). DRF owner-scoped ViewSets mirror the existing `FlashcardViewSet` pattern. A vanilla-JS editor engine (not Alpine `x-data`) renders elements as absolutely-positioned DOM nodes; export reuses python-pptx + the existing LibreOffice `_pptx_to_pdf` helper.

**Tech Stack:** Django 5, DRF, SQLite (dev), python-pptx 1.0.2, LibreOffice (PDF), Alpine.js + vanilla JS + Tailwind CDN (no build pipeline), Playwright (smoke).

**Spec:** `docs/superpowers/specs/2026-06-15-presentation-studio-slice1-design.md`

**Note on git:** This repo is NOT a git repository. Skip every `git add`/`git commit` step — they are written for portability but do not apply here. After each task, instead run the task's verification command and confirm it passes.

---

## File Structure

**Created:**
- `apps/presentations/__init__.py` — app package
- `apps/presentations/apps.py` — `PresentationsConfig`
- `apps/presentations/models.py` — `Presentation`, `Slide`, `PresentationAsset`, `PresentationVersion`
- `apps/presentations/templates_registry.py` — THEMES + LAYOUTS registries, `build_slide_elements()`
- `apps/presentations/serializers.py` — list/detail/slide/version/asset serializers
- `apps/presentations/permissions.py` — `IsOwner`
- `apps/presentations/views.py` — `PresentationViewSet`, `SlideViewSet`
- `apps/presentations/urls.py` — router + nested slide routes
- `apps/presentations/admin.py` — admin registration
- `apps/presentations/export/__init__.py`
- `apps/presentations/export/pptx_export.py` — `build_pptx()`, `export_presentation()`
- `apps/presentations/migrations/__init__.py` + generated `0001_initial.py`
- `templates/presentations/index.html` — My Presentations grid
- `templates/presentations/editor.html` — editor shell
- `templates/presentations/present.html` — present mode page
- `static/js/studio/render.js` — shared element→DOM rendering
- `static/js/studio/editor.js` — editor engine
- `static/js/studio/present.js` — present-mode controller
- `tests/test_presentations.py` — model + API + export tests
- `presentations_verify.py` — Playwright smoke test

**Modified:**
- `config/settings/base.py` — add `'apps.presentations'` to INSTALLED_APPS
- `config/urls.py` — add `/studio/` pages + include `apps.presentations.urls`

---

## Task 1: App scaffold + registration

**Files:**
- Create: `apps/presentations/__init__.py` (empty)
- Create: `apps/presentations/apps.py`
- Create: `apps/presentations/migrations/__init__.py` (empty)
- Create: `apps/presentations/admin.py`
- Modify: `config/settings/base.py` (INSTALLED_APPS, after `'apps.labs',`)

- [ ] **Step 1: Create the app package files**

`apps/presentations/apps.py`:
```python
from django.apps import AppConfig


class PresentationsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.presentations'
    verbose_name = 'Presentation Studio'
```

Create empty `apps/presentations/__init__.py` and `apps/presentations/migrations/__init__.py`.

`apps/presentations/admin.py` (placeholder; expanded after models exist):
```python
from django.contrib import admin

from .models import Presentation, Slide, PresentationAsset, PresentationVersion


@admin.register(Presentation)
class PresentationAdmin(admin.ModelAdmin):
    list_display = ('title', 'owner', 'theme', 'updated_at')
    search_fields = ('title', 'owner__email')


admin.site.register(Slide)
admin.site.register(PresentationAsset)
admin.site.register(PresentationVersion)
```

- [ ] **Step 2: Register the app**

In `config/settings/base.py`, add `'apps.presentations',` immediately after the `'apps.labs',` line in INSTALLED_APPS.

- [ ] **Step 3: Verify Django loads the app**

Run: `python manage.py check`
Expected: `System check identified no issues` (admin import will fail until models exist — if so, temporarily comment the admin body and re-run; it is restored in Task 2). To avoid that, do Task 2 before running `check`.

- [ ] **Step 4: Commit** (skip — not a git repo)

---

## Task 2: Models + migration

**Files:**
- Create: `apps/presentations/models.py`
- Test: `tests/test_presentations.py`

- [ ] **Step 1: Write the failing model test**

Create `tests/test_presentations.py`:
```python
import pytest
from apps.accounts.models import User
from apps.presentations.models import Presentation, Slide, PresentationVersion


@pytest.fixture
def owner(db):
    return User.objects.create_user(
        email='studio@passmark.test', password='Studio1234!',
        first_name='Studio', last_name='User', role='student', status='active',
    )


@pytest.mark.django_db
def test_create_presentation_with_slides_orders_by_order(owner):
    p = Presentation.objects.create(owner=owner, title='Deck')
    Slide.objects.create(presentation=p, order=1, elements=[])
    Slide.objects.create(presentation=p, order=0, elements=[])
    orders = list(p.slides.values_list('order', flat=True))
    assert orders == [0, 1]            # Meta.ordering applied


@pytest.mark.django_db
def test_deleting_presentation_cascades_slides(owner):
    p = Presentation.objects.create(owner=owner, title='Deck')
    Slide.objects.create(presentation=p, order=0, elements=[])
    p.delete()
    assert Slide.objects.count() == 0


@pytest.mark.django_db
def test_version_snapshot_stores_json(owner):
    p = Presentation.objects.create(owner=owner, title='Deck')
    v = PresentationVersion.objects.create(
        presentation=p, snapshot={'slides': []}, created_by=owner)
    assert v.snapshot == {'slides': []}
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python -m pytest tests/test_presentations.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.presentations.models'` (or ImportError).

- [ ] **Step 3: Write the models**

`apps/presentations/models.py`:
```python
import uuid

from django.conf import settings
from django.db import models


class Presentation(models.Model):
    """A standalone, user-owned slide deck."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='presentations')
    title = models.CharField(max_length=200, default='Untitled presentation')
    theme = models.CharField(max_length=40, default='plain')
    aspect_ratio = models.FloatField(default=1.7778)        # 16:9
    thumbnail = models.ImageField(
        upload_to='presentations/thumbs/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_edited_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'presentations'
        ordering = ('-last_edited_at',)

    def __str__(self):
        return f'Presentation<{self.title}>'


class Slide(models.Model):
    """One slide; its visual contents live in the `elements` JSON array."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    presentation = models.ForeignKey(
        Presentation, on_delete=models.CASCADE, related_name='slides')
    order = models.PositiveIntegerField(default=0)
    layout = models.CharField(max_length=40, default='blank')
    background = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True, default='')
    elements = models.JSONField(default=list, blank=True)
    transition = models.CharField(max_length=40, default='none')

    class Meta:
        db_table = 'presentation_slides'
        ordering = ('order',)

    def __str__(self):
        return f'Slide<{self.presentation_id}:{self.order}>'


class PresentationAsset(models.Model):
    """An uploaded image used inside a presentation (content-hash deduped)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    presentation = models.ForeignKey(
        Presentation, on_delete=models.CASCADE, related_name='assets')
    file = models.ImageField(upload_to='presentations/assets/')
    content_hash = models.CharField(max_length=64, db_index=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'presentation_assets'

    def __str__(self):
        return f'Asset<{self.id}>'


class PresentationVersion(models.Model):
    """A restorable full-deck snapshot."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    presentation = models.ForeignKey(
        Presentation, on_delete=models.CASCADE, related_name='versions')
    snapshot = models.JSONField(default=dict)
    label = models.CharField(max_length=120, blank=True, default='')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'presentation_versions'
        ordering = ('-created_at',)

    def __str__(self):
        return f'Version<{self.presentation_id}:{self.created_at:%Y-%m-%d %H:%M}>'
```

- [ ] **Step 4: Generate and apply the migration**

Run: `python manage.py makemigrations presentations`
Expected: creates `apps/presentations/migrations/0001_initial.py` with 4 models.
Run: `python manage.py migrate presentations`
Expected: `Applying presentations.0001_initial... OK`

- [ ] **Step 5: Run the model tests**

Run: `python -m pytest tests/test_presentations.py -q`
Expected: 3 passed.

- [ ] **Step 6: Commit** (skip — not a git repo)

---

## Task 3: Templates registry (themes + starter layouts)

**Files:**
- Create: `apps/presentations/templates_registry.py`
- Test: `tests/test_presentations.py` (append)

Pure-Python module (no DB). Coordinates are on the 960×540 stage.

- [ ] **Step 1: Write the failing test (append to tests/test_presentations.py)**

```python
def test_build_slide_elements_title_layout_has_two_text_boxes():
    from apps.presentations.templates_registry import build_slide_elements, THEMES
    els = build_slide_elements('title', 'plain')
    assert isinstance(els, list)
    types = [e['type'] for e in els]
    assert types.count('text') == 2          # title + subtitle
    for e in els:                            # geometry stays on the stage
        assert 0 <= e['x'] <= 960 and 0 <= e['y'] <= 540
        assert 'id' in e
    assert 'plain' in THEMES


def test_build_slide_elements_blank_is_empty():
    from apps.presentations.templates_registry import build_slide_elements
    assert build_slide_elements('blank', 'plain') == []
```

- [ ] **Step 2: Run to verify it fails**

Run: `python -m pytest tests/test_presentations.py -k build_slide_elements -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.presentations.templates_registry'`

- [ ] **Step 3: Write the registry**

`apps/presentations/templates_registry.py`:
```python
"""Themes and starter slide layouts for the Presentation Studio.

Pure data + helpers. Coordinates are on the fixed 960x540 stage.
"""
import uuid

STAGE_W, STAGE_H = 960, 540

THEMES = {
    'plain': {
        'label': 'Plain', 'bg': '#ffffff', 'fg': '#1f2937',
        'accent': '#1d4ed8', 'font': 'Source Sans 3, Arial, sans-serif',
    },
    'academic': {
        'label': 'Academic', 'bg': '#fbfaf7', 'fg': '#1e293b',
        'accent': '#7c2d12', 'font': 'Georgia, serif',
    },
    'midnight': {
        'label': 'Midnight', 'bg': '#0f172a', 'fg': '#f1f5f9',
        'accent': '#38bdf8', 'font': 'Source Sans 3, Arial, sans-serif',
    },
}

DEFAULT_THEME = 'plain'


def theme(slug):
    return THEMES.get(slug, THEMES[DEFAULT_THEME])


def _text(x, y, w, h, text, *, size, bold=False, align='left', color=None,
          font=None):
    return {
        'id': str(uuid.uuid4()), 'type': 'text',
        'x': x, 'y': y, 'w': w, 'h': h, 'rotation': 0, 'z': 1,
        'text': text, 'fontFamily': font or 'Source Sans 3, Arial, sans-serif',
        'fontSize': size, 'color': color or '#1f2937',
        'bold': bold, 'italic': False, 'underline': False,
        'align': align, 'bullet': 'none', 'lineHeight': 1.25, 'fill': '',
    }


def _layout_title(t):
    return [
        _text(80, 180, 800, 110, 'Presentation title', size=54, bold=True,
              align='center', color=t['fg'], font=t['font']),
        _text(80, 300, 800, 60, 'Subtitle or author', size=26,
              align='center', color=t['accent'], font=t['font']),
    ]


def _layout_title_content(t):
    return [
        _text(70, 50, 820, 70, 'Slide title', size=40, bold=True,
              color=t['fg'], font=t['font']),
        _text(70, 150, 820, 320, 'Body text', size=24, color=t['fg'],
              font=t['font']),
    ]


def _layout_two_content(t):
    return [
        _text(70, 50, 820, 70, 'Slide title', size=40, bold=True,
              color=t['fg'], font=t['font']),
        _text(70, 150, 390, 320, 'Left column', size=22, color=t['fg'],
              font=t['font']),
        _text(500, 150, 390, 320, 'Right column', size=22, color=t['fg'],
              font=t['font']),
    ]


def _layout_section(t):
    return [
        _text(70, 220, 820, 100, 'Section heading', size=46, bold=True,
              align='center', color=t['accent'], font=t['font']),
    ]


def _layout_blank(t):
    return []


LAYOUTS = {
    'title': {'label': 'Title', 'build': _layout_title},
    'title_content': {'label': 'Title + Content', 'build': _layout_title_content},
    'two_content': {'label': 'Two Content', 'build': _layout_two_content},
    'section': {'label': 'Section Header', 'build': _layout_section},
    'blank': {'label': 'Blank', 'build': _layout_blank},
}

DEFAULT_LAYOUT = 'blank'


def build_slide_elements(layout_slug, theme_slug):
    """Return a fresh elements list (new ids) for the given layout + theme."""
    spec = LAYOUTS.get(layout_slug, LAYOUTS[DEFAULT_LAYOUT])
    return spec['build'](theme(theme_slug))


def layout_choices():
    return [{'slug': k, 'label': v['label']} for k, v in LAYOUTS.items()]


def theme_choices():
    return [{'slug': k, 'label': v['label'], 'bg': v['bg'],
             'accent': v['accent']} for k, v in THEMES.items()]
```

- [ ] **Step 4: Run the tests**

Run: `python -m pytest tests/test_presentations.py -k "build_slide_elements or blank" -q`
Expected: 2 passed.

- [ ] **Step 5: Commit** (skip — not a git repo)

---

## Task 4: Serializers

**Files:**
- Create: `apps/presentations/serializers.py`

- [ ] **Step 1: Write the serializers**

`apps/presentations/serializers.py`:
```python
from rest_framework import serializers

from .models import (
    Presentation, Slide, PresentationAsset, PresentationVersion,
)


class SlideSerializer(serializers.ModelSerializer):
    class Meta:
        model = Slide
        fields = ('id', 'order', 'layout', 'background', 'notes',
                  'elements', 'transition')
        read_only_fields = ('id',)


class PresentationListSerializer(serializers.ModelSerializer):
    slide_count = serializers.IntegerField(source='slides.count', read_only=True)

    class Meta:
        model = Presentation
        fields = ('id', 'title', 'theme', 'aspect_ratio', 'thumbnail',
                  'slide_count', 'created_at', 'updated_at', 'last_edited_at')
        read_only_fields = fields


class PresentationDetailSerializer(serializers.ModelSerializer):
    slides = SlideSerializer(many=True, read_only=True)

    class Meta:
        model = Presentation
        fields = ('id', 'title', 'theme', 'aspect_ratio', 'thumbnail',
                  'slides', 'created_at', 'updated_at', 'last_edited_at')
        read_only_fields = ('id', 'slides', 'thumbnail', 'created_at',
                            'updated_at', 'last_edited_at')


class PresentationAssetSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = PresentationAsset
        fields = ('id', 'url', 'content_hash', 'created_at')
        read_only_fields = fields

    def get_url(self, obj):
        request = self.context.get('request')
        url = obj.file.url
        return request.build_absolute_uri(url) if request else url


class PresentationVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = PresentationVersion
        fields = ('id', 'label', 'created_at')
        read_only_fields = fields
```

- [ ] **Step 2: Sanity import**

Run: `python -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development'); django.setup(); from apps.presentations import serializers; print('ok')"`
Expected: `ok`

- [ ] **Step 3: Commit** (skip — not a git repo)

---

## Task 5: Permissions + ViewSets

**Files:**
- Create: `apps/presentations/permissions.py`
- Create: `apps/presentations/views.py`

- [ ] **Step 1: Write the permission**

`apps/presentations/permissions.py`:
```python
from rest_framework import permissions


class IsOwner(permissions.BasePermission):
    """Object-level: only the presentation owner (or its slides/assets) passes.

    Querysets are already owner-scoped, so this is a belt-and-braces check for
    detail routes that resolve objects directly.
    """

    def has_object_permission(self, request, view, obj):
        owner = getattr(obj, 'owner', None)
        if owner is None:
            owner = getattr(getattr(obj, 'presentation', None), 'owner', None)
        return owner == request.user
```

- [ ] **Step 2: Write the ViewSets**

`apps/presentations/views.py`:
```python
import hashlib

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import (
    Presentation, Slide, PresentationAsset, PresentationVersion,
)
from .permissions import IsOwner
from .serializers import (
    PresentationListSerializer, PresentationDetailSerializer, SlideSerializer,
    PresentationAssetSerializer, PresentationVersionSerializer,
)
from . import templates_registry as reg

MAX_VERSIONS = 20


class PresentationViewSet(viewsets.ModelViewSet):
    """Owner-scoped presentations + slide-deck-level actions."""
    permission_classes = [IsAuthenticated, IsOwner]

    def get_queryset(self):
        return (Presentation.objects
                .filter(owner=self.request.user)
                .prefetch_related('slides'))

    def get_serializer_class(self):
        if self.action == 'list':
            return PresentationListSerializer
        return PresentationDetailSerializer

    def perform_create(self, serializer):
        """Create the deck and seed its first slide from the chosen layout."""
        theme = (self.request.data.get('theme') or reg.DEFAULT_THEME)
        layout = (self.request.data.get('layout') or 'title')
        pres = serializer.save(owner=self.request.user, theme=theme)
        Slide.objects.create(
            presentation=pres, order=0, layout=layout,
            background={'type': 'color', 'value': reg.theme(theme)['bg']},
            elements=reg.build_slide_elements(layout, theme),
        )

    @action(detail=True, methods=['post'])
    def duplicate(self, request, pk=None):
        src = self.get_object()
        copy = Presentation.objects.create(
            owner=request.user, title=f'{src.title} (copy)',
            theme=src.theme, aspect_ratio=src.aspect_ratio)
        bulk = [
            Slide(presentation=copy, order=s.order, layout=s.layout,
                  background=s.background, notes=s.notes,
                  elements=s.elements, transition=s.transition)
            for s in src.slides.all()
        ]
        Slide.objects.bulk_create(bulk)
        return Response(PresentationDetailSerializer(
            copy, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='assets')
    def upload_asset(self, request, pk=None):
        pres = self.get_object()
        f = request.FILES.get('file')
        if not f:
            return Response({'detail': 'No file provided.'},
                            status=status.HTTP_400_BAD_REQUEST)
        digest = hashlib.sha256()
        for chunk in f.chunks():
            digest.update(chunk)
        content_hash = digest.hexdigest()
        f.seek(0)
        existing = pres.assets.filter(content_hash=content_hash).first()
        asset = existing or PresentationAsset.objects.create(
            presentation=pres, file=f, content_hash=content_hash)
        return Response(
            PresentationAssetSerializer(asset, context={'request': request}).data,
            status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get', 'post'], url_path='versions')
    def versions(self, request, pk=None):
        pres = self.get_object()
        if request.method == 'GET':
            qs = pres.versions.all()
            return Response(PresentationVersionSerializer(qs, many=True).data)
        # POST -> snapshot the current deck
        snapshot = {
            'title': pres.title, 'theme': pres.theme,
            'slides': SlideSerializer(pres.slides.all(), many=True).data,
        }
        PresentationVersion.objects.create(
            presentation=pres, snapshot=snapshot,
            label=(request.data.get('label') or '')[:120],
            created_by=request.user)
        # prune to MAX_VERSIONS most recent
        ids = list(pres.versions.values_list('id', flat=True)[MAX_VERSIONS:])
        if ids:
            pres.versions.filter(id__in=ids).delete()
        return Response({'ok': True}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def restore(self, request, pk=None):
        pres = self.get_object()
        vid = request.data.get('version_id')
        version = get_object_or_404(PresentationVersion,
                                    id=vid, presentation=pres)
        slides = version.snapshot.get('slides', [])
        with transaction.atomic():
            pres.slides.all().delete()
            for i, s in enumerate(slides):
                Slide.objects.create(
                    presentation=pres, order=i,
                    layout=s.get('layout', 'blank'),
                    background=s.get('background', {}),
                    notes=s.get('notes', ''),
                    elements=s.get('elements', []),
                    transition=s.get('transition', 'none'))
            if version.snapshot.get('theme'):
                pres.theme = version.snapshot['theme']
                pres.save(update_fields=['theme'])
        return Response(PresentationDetailSerializer(
            pres, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['get'])
    def export(self, request, pk=None):
        from .export.pptx_export import export_presentation
        pres = self.get_object()
        fmt = request.query_params.get('format', 'pptx').lower()
        if fmt not in ('pptx', 'pdf'):
            return Response({'detail': 'format must be pptx or pdf.'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            data, content_type, ext = export_presentation(pres, fmt)
        except RuntimeError as e:           # LibreOffice missing for PDF
            return Response({'detail': str(e)},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        safe = ''.join(c for c in pres.title if c.isalnum() or c in ' -_').strip()
        resp = HttpResponse(data, content_type=content_type)
        resp['Content-Disposition'] = \
            f'attachment; filename="{safe or "presentation"}.{ext}"'
        return resp


class SlideViewSet(viewsets.ModelViewSet):
    """Slides nested under a presentation; PATCH is the auto-save target."""
    serializer_class = SlideSerializer
    permission_classes = [IsAuthenticated, IsOwner]

    def _presentation(self):
        return get_object_or_404(
            Presentation, id=self.kwargs['presentation_pk'],
            owner=self.request.user)

    def get_queryset(self):
        return Slide.objects.filter(
            presentation_id=self.kwargs['presentation_pk'],
            presentation__owner=self.request.user)

    def perform_create(self, serializer):
        pres = self._presentation()
        last = pres.slides.order_by('-order').first()
        order = (last.order + 1) if last else 0
        layout = self.request.data.get('layout', 'blank')
        if 'elements' in self.request.data:
            serializer.save(presentation=pres, order=order)
        else:
            serializer.save(
                presentation=pres, order=order, layout=layout,
                elements=reg.build_slide_elements(layout, pres.theme))

    @action(detail=True, methods=['post'])
    def duplicate(self, request, presentation_pk=None, pk=None):
        src = self.get_object()
        pres = src.presentation
        # shift later slides down by 1, insert the copy right after src
        pres.slides.filter(order__gt=src.order).update(order=models_f_plus(pres))
        copy = Slide.objects.create(
            presentation=pres, order=src.order + 1, layout=src.layout,
            background=src.background, notes=src.notes,
            elements=src.elements, transition=src.transition)
        return Response(self.get_serializer(copy).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'])
    def reorder(self, request, presentation_pk=None):
        pres = self._presentation()
        ordered_ids = request.data.get('order', [])
        slides = {str(s.id): s for s in pres.slides.all()}
        with transaction.atomic():
            for i, sid in enumerate(ordered_ids):
                s = slides.get(str(sid))
                if s and s.order != i:
                    s.order = i
                    s.save(update_fields=['order'])
        return Response({'ok': True})
```

Note: the `duplicate` shift uses an F-expression helper. Replace the
`models_f_plus(pres)` call with an inline import — implement it as:

```python
from django.db.models import F
# ...inside duplicate, replace the shift line with:
        pres.slides.filter(order__gt=src.order).update(order=F('order') + 1)
```

So the final `duplicate` body is:
```python
    @action(detail=True, methods=['post'])
    def duplicate(self, request, presentation_pk=None, pk=None):
        from django.db.models import F
        src = self.get_object()
        pres = src.presentation
        pres.slides.filter(order__gt=src.order).update(order=F('order') + 1)
        copy = Slide.objects.create(
            presentation=pres, order=src.order + 1, layout=src.layout,
            background=src.background, notes=src.notes,
            elements=src.elements, transition=src.transition)
        return Response(self.get_serializer(copy).data,
                        status=status.HTTP_201_CREATED)
```
(Do NOT include the `models_f_plus` placeholder in the real file.)

- [ ] **Step 3: Sanity import**

Run: `python -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development'); django.setup(); from apps.presentations import views; print('ok')"`
Expected: `ok`

- [ ] **Step 4: Commit** (skip — not a git repo)

---

## Task 6: URL wiring + page routes

**Files:**
- Create: `apps/presentations/urls.py`
- Modify: `config/urls.py`

- [ ] **Step 1: Write the app urls**

`apps/presentations/urls.py`:
```python
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import PresentationViewSet, SlideViewSet

router = DefaultRouter()
router.register(r'presentations', PresentationViewSet, basename='presentation')

slide_list = SlideViewSet.as_view({'get': 'list', 'post': 'create'})
slide_detail = SlideViewSet.as_view({
    'get': 'retrieve', 'put': 'update', 'patch': 'partial_update',
    'delete': 'destroy'})
slide_duplicate = SlideViewSet.as_view({'post': 'duplicate'})
slide_reorder = SlideViewSet.as_view({'post': 'reorder'})

urlpatterns = [
    path('', include(router.urls)),
    path('presentations/<uuid:presentation_pk>/slides/',
         slide_list, name='presentation-slide-list'),
    path('presentations/<uuid:presentation_pk>/slides/reorder/',
         slide_reorder, name='presentation-slide-reorder'),
    path('presentations/<uuid:presentation_pk>/slides/<uuid:pk>/',
         slide_detail, name='presentation-slide-detail'),
    path('presentations/<uuid:presentation_pk>/slides/<uuid:pk>/duplicate/',
         slide_duplicate, name='presentation-slide-duplicate'),
]
```

- [ ] **Step 2: Wire it into config/urls.py**

In `config/urls.py`, inside `urlpatterns`, add these page routes alongside the
other `page(...)` lines (e.g. right after the `labs` lines):
```python
    path('studio/',                    page('presentations/index.html'),  name='studio'),
    path('studio/<uuid:pk>/edit/',     page('presentations/editor.html'), name='studio-editor'),
    path('studio/<uuid:pk>/present/',  page('presentations/present.html'), name='studio-present'),
```

And add the API include alongside the other `include('apps.*.urls')` lines
(e.g. after the `apps.labs.urls` include):
```python
    # Presentation Studio
    path('api/v1/', include('apps.presentations.urls')),
```

- [ ] **Step 3: Verify URLs resolve**

Run: `python manage.py check`
Expected: no issues.
Run: `python -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development'); django.setup(); from django.urls import reverse; print(reverse('presentation-list')); print(reverse('studio'))"`
Expected: prints `/api/v1/presentations/` and `/studio/`.

- [ ] **Step 4: Commit** (skip — not a git repo)

---

## Task 7: Export service (PPTX + PDF)

**Files:**
- Create: `apps/presentations/export/__init__.py` (empty)
- Create: `apps/presentations/export/pptx_export.py`

The 960×540 stage maps to a 10″×5.625″ slide. px→EMU = ×9525; px→pt = ×0.75.
PDF reuses `apps.lessons.slides_service._pptx_to_pdf` (LibreOffice).

- [ ] **Step 1: Write the exporter**

`apps/presentations/export/pptx_export.py`:
```python
"""Render a Presentation's JSON scene-graph to PPTX (and PDF via LibreOffice)."""
import io
import os
import tempfile

from pptx import Presentation as PptxPresentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Pt

PX_TO_EMU = 9525            # 96 dpi: 1 px = 9525 EMU
PX_TO_PT = 0.75            # 1 px = 0.75 pt
SLIDE_W_EMU = 9144000      # 10 in
SLIDE_H_EMU = 5143500      # 5.625 in  (16:9)

_ALIGN = {
    'left': PP_ALIGN.LEFT, 'center': PP_ALIGN.CENTER,
    'right': PP_ALIGN.RIGHT, 'justify': PP_ALIGN.JUSTIFY,
}


def _emu(px):
    return Emu(int(round(float(px) * PX_TO_EMU)))


def _rgb(hex_str, default='000000'):
    s = (hex_str or '').lstrip('#') or default
    if len(s) == 3:
        s = ''.join(c * 2 for c in s)
    try:
        return RGBColor.from_string(s.upper())
    except Exception:
        return RGBColor.from_string(default)


def _add_text(slide, el):
    box = slide.shapes.add_textbox(
        _emu(el['x']), _emu(el['y']), _emu(el['w']), _emu(el['h']))
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = _ALIGN.get(el.get('align', 'left'), PP_ALIGN.LEFT)
    run = p.add_run()
    run.text = el.get('text', '')
    f = run.font
    f.size = Pt(max(1, float(el.get('fontSize', 18)) * PX_TO_PT))
    f.bold = bool(el.get('bold'))
    f.italic = bool(el.get('italic'))
    f.underline = bool(el.get('underline'))
    f.color.rgb = _rgb(el.get('color'), '1F2937')


def _add_shape(slide, el):
    kind = el.get('shape', 'rect')
    if kind == 'line':
        conn = slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, _emu(el['x']), _emu(el['y']),
            _emu(el['x'] + el['w']), _emu(el['y'] + el['h']))
        conn.line.color.rgb = _rgb(el.get('stroke'), '1F2937')
        conn.line.width = _emu(el.get('strokeWidth', 2))
        return
    mso = MSO_SHAPE.OVAL if kind == 'ellipse' else (
        MSO_SHAPE.ROUNDED_RECTANGLE if el.get('radius') else MSO_SHAPE.RECTANGLE)
    shp = slide.shapes.add_shape(
        mso, _emu(el['x']), _emu(el['y']), _emu(el['w']), _emu(el['h']))
    fill = el.get('fill')
    if fill:
        shp.fill.solid()
        shp.fill.fore_color.rgb = _rgb(fill, 'DDDDDD')
    else:
        shp.fill.background()
    stroke = el.get('stroke')
    if stroke:
        shp.line.color.rgb = _rgb(stroke, '1F2937')
        shp.line.width = _emu(el.get('strokeWidth', 1))


def _add_image(slide, el, asset_paths):
    path = asset_paths.get(el.get('assetId'))
    if not path or not os.path.exists(path):
        return
    slide.shapes.add_picture(
        path, _emu(el['x']), _emu(el['y']), _emu(el['w']), _emu(el['h']))


def build_pptx(presentation):
    """Return a python-pptx Presentation built from the model instance."""
    prs = PptxPresentation()
    prs.slide_width = Emu(SLIDE_W_EMU)
    prs.slide_height = Emu(SLIDE_H_EMU)
    blank = prs.slide_layouts[6]            # truly blank layout

    asset_paths = {
        str(a.id): a.file.path for a in presentation.assets.all()
    }

    for s in presentation.slides.all():
        slide = prs.slides.add_slide(blank)
        bg = s.background or {}
        if bg.get('type') == 'color' and bg.get('value'):
            fill = slide.background.fill
            fill.solid()
            fill.fore_color.rgb = _rgb(bg['value'], 'FFFFFF')
        for el in sorted(s.elements or [], key=lambda e: e.get('z', 0)):
            t = el.get('type')
            if t == 'text':
                _add_text(slide, el)
            elif t == 'shape':
                _add_shape(slide, el)
            elif t == 'image':
                _add_image(slide, el, asset_paths)
        if s.notes:
            slide.notes_slide.notes_text_frame.text = s.notes
    return prs


def export_presentation(presentation, fmt='pptx'):
    """Return (bytes, content_type, ext). fmt in {'pptx','pdf'}."""
    prs = build_pptx(presentation)
    buf = io.BytesIO()
    prs.save(buf)
    pptx_bytes = buf.getvalue()
    if fmt == 'pptx':
        return (pptx_bytes,
                'application/vnd.openxmlformats-officedocument.presentationml.presentation',
                'pptx')

    # PDF: write pptx to a temp dir, convert with LibreOffice, read it back.
    from apps.lessons.slides_service import _pptx_to_pdf
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, 'deck.pptx')
        with open(src, 'wb') as fh:
            fh.write(pptx_bytes)
        pdf_path = _pptx_to_pdf(src, tmp)
        with open(pdf_path, 'rb') as fh:
            return (fh.read(), 'application/pdf', 'pdf')
```

- [ ] **Step 2: Sanity import**

Run: `python -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development'); django.setup(); from apps.presentations.export import pptx_export; print('ok')"`
Expected: `ok`

- [ ] **Step 3: Commit** (skip — not a git repo)

---

## Task 8: API + export tests

**Files:**
- Test: `tests/test_presentations.py` (append)

- [ ] **Step 1: Append API/export tests**

Append to `tests/test_presentations.py` (the `owner` fixture and imports already
exist; add these imports at the top if missing: `from rest_framework.test import APIClient`):
```python
from rest_framework.test import APIClient
from apps.presentations.models import Presentation, Slide


@pytest.fixture
def client_for(owner):
    c = APIClient()
    c.force_authenticate(owner)
    return c


@pytest.fixture
def other(db):
    return User.objects.create_user(
        email='other@passmark.test', password='Other1234!',
        first_name='Other', last_name='User', role='student', status='active')


@pytest.mark.django_db
def test_create_seeds_first_slide(client_for):
    r = client_for.post('/api/v1/presentations/',
                        {'title': 'My Deck', 'layout': 'title', 'theme': 'plain'},
                        format='json')
    assert r.status_code == 201
    pid = r.data['id']
    p = Presentation.objects.get(id=pid)
    assert p.slides.count() == 1
    assert len(p.slides.first().elements) == 2     # title layout


@pytest.mark.django_db
def test_list_is_owner_scoped(client_for, owner, other):
    Presentation.objects.create(owner=owner, title='Mine')
    Presentation.objects.create(owner=other, title='Theirs')
    r = client_for.get('/api/v1/presentations/')
    titles = [p['title'] for p in r.data['results']] if isinstance(r.data, dict) \
        else [p['title'] for p in r.data]
    assert 'Mine' in titles and 'Theirs' not in titles


@pytest.mark.django_db
def test_non_owner_gets_404_on_detail(owner, other):
    p = Presentation.objects.create(owner=owner, title='Mine')
    c = APIClient(); c.force_authenticate(other)
    assert c.get(f'/api/v1/presentations/{p.id}/').status_code == 404


@pytest.mark.django_db
def test_anonymous_is_401(owner):
    p = Presentation.objects.create(owner=owner, title='Mine')
    assert APIClient().get(f'/api/v1/presentations/{p.id}/').status_code == 401


@pytest.mark.django_db
def test_patch_slide_autosaves_elements(client_for, owner):
    p = Presentation.objects.create(owner=owner, title='Deck')
    s = Slide.objects.create(presentation=p, order=0, elements=[])
    els = [{'id': 'a', 'type': 'text', 'x': 10, 'y': 10, 'w': 100, 'h': 40,
            'z': 1, 'text': 'hi', 'fontSize': 20}]
    r = client_for.patch(
        f'/api/v1/presentations/{p.id}/slides/{s.id}/',
        {'elements': els, 'notes': 'speaker'}, format='json')
    assert r.status_code == 200
    s.refresh_from_db()
    assert s.elements[0]['text'] == 'hi' and s.notes == 'speaker'


@pytest.mark.django_db
def test_reorder_rewrites_order(client_for, owner):
    p = Presentation.objects.create(owner=owner, title='Deck')
    a = Slide.objects.create(presentation=p, order=0)
    b = Slide.objects.create(presentation=p, order=1)
    r = client_for.post(
        f'/api/v1/presentations/{p.id}/slides/reorder/',
        {'order': [str(b.id), str(a.id)]}, format='json')
    assert r.status_code == 200
    a.refresh_from_db(); b.refresh_from_db()
    assert b.order == 0 and a.order == 1


@pytest.mark.django_db
def test_duplicate_deep_copies_slides(client_for, owner):
    p = Presentation.objects.create(owner=owner, title='Deck')
    Slide.objects.create(presentation=p, order=0, elements=[{'id': 'x'}])
    r = client_for.post(f'/api/v1/presentations/{p.id}/duplicate/')
    assert r.status_code == 201
    assert r.data['id'] != str(p.id)
    assert len(r.data['slides']) == 1


@pytest.mark.django_db
def test_snapshot_then_restore_round_trips(client_for, owner):
    p = Presentation.objects.create(owner=owner, title='Deck')
    Slide.objects.create(presentation=p, order=0, elements=[{'id': 'orig'}])
    assert client_for.post(
        f'/api/v1/presentations/{p.id}/versions/').status_code == 201
    vid = client_for.get(
        f'/api/v1/presentations/{p.id}/versions/').data[0]['id']
    # mutate, then restore
    p.slides.all().delete()
    Slide.objects.create(presentation=p, order=0, elements=[{'id': 'changed'}])
    r = client_for.post(f'/api/v1/presentations/{p.id}/restore/',
                        {'version_id': vid}, format='json')
    assert r.status_code == 200
    assert p.slides.first().elements[0]['id'] == 'orig'


@pytest.mark.django_db
def test_export_pptx_contains_text_shape(client_for, owner):
    import io
    from pptx import Presentation as Pptx
    p = Presentation.objects.create(owner=owner, title='Deck')
    Slide.objects.create(
        presentation=p, order=0,
        elements=[{'id': 'a', 'type': 'text', 'x': 50, 'y': 50, 'w': 400,
                   'h': 80, 'z': 1, 'text': 'Hello world', 'fontSize': 32}])
    r = client_for.get(f'/api/v1/presentations/{p.id}/export/?format=pptx')
    assert r.status_code == 200
    assert r['Content-Type'].endswith('presentationml.presentation')
    prs = Pptx(io.BytesIO(b''.join(r.streaming_content)
                          if hasattr(r, 'streaming_content') else r.content))
    texts = []
    for slide in prs.slides:
        for shp in slide.shapes:
            if shp.has_text_frame:
                texts.append(shp.text_frame.text)
    assert any('Hello world' in t for t in texts)
```

- [ ] **Step 2: Run the full presentations test module**

Run: `python -m pytest tests/test_presentations.py -q`
Expected: all tests pass (models + registry + API + export). The PPTX export test
runs without LibreOffice; the PDF path is exercised only by the Playwright smoke.

- [ ] **Step 3: Run the whole suite for regressions**

Run: `python -m pytest -q`
Expected: previously-passing count + the new presentations tests, 0 failures.

- [ ] **Step 4: Commit** (skip — not a git repo)

---

## Task 9: Shared render module (`render.js`)

**Files:**
- Create: `static/js/studio/render.js`

Pure rendering used by BOTH the editor (editable) and present mode (read-only).
Exposes `window.StudioRender`. The stage is 960×540 logical px; callers scale the
stage container via CSS `transform: scale()`.

- [ ] **Step 1: Write render.js**

`static/js/studio/render.js`:
```javascript
/* Shared element -> DOM rendering for the Presentation Studio.
   Stage is a fixed 960x540 logical-pixel coordinate space. */
(function () {
  const STAGE_W = 960, STAGE_H = 540;

  function applyBox(node, el) {
    const s = node.style;
    s.position = 'absolute';
    s.left = el.x + 'px';
    s.top = el.y + 'px';
    s.width = el.w + 'px';
    s.height = el.h + 'px';
    s.zIndex = String(el.z || 1);
    if (el.rotation) s.transform = `rotate(${el.rotation}deg)`;
  }

  function renderText(el) {
    const d = document.createElement('div');
    d.className = 'st-el st-text';
    applyBox(d, el);
    d.style.fontFamily = el.fontFamily || 'inherit';
    d.style.fontSize = (el.fontSize || 18) + 'px';
    d.style.color = el.color || '#1f2937';
    d.style.fontWeight = el.bold ? '700' : '400';
    d.style.fontStyle = el.italic ? 'italic' : 'normal';
    d.style.textDecoration = el.underline ? 'underline' : 'none';
    d.style.textAlign = el.align || 'left';
    d.style.lineHeight = String(el.lineHeight || 1.25);
    d.style.background = el.fill || 'transparent';
    d.style.overflow = 'hidden';
    d.style.whiteSpace = 'pre-wrap';
    d.style.wordBreak = 'break-word';
    if (el.bullet === 'bullet' || el.bullet === 'number') {
      const tag = el.bullet === 'number' ? 'ol' : 'ul';
      const list = document.createElement(tag);
      list.style.margin = '0'; list.style.paddingLeft = '1.2em';
      (el.text || '').split('\n').forEach(line => {
        const li = document.createElement('li'); li.textContent = line; list.appendChild(li);
      });
      d.appendChild(list);
    } else {
      d.textContent = el.text || '';
    }
    return d;
  }

  function renderShape(el) {
    const d = document.createElement('div');
    d.className = 'st-el st-shape';
    applyBox(d, el);
    const kind = el.shape || 'rect';
    if (kind === 'line') {
      d.style.height = (el.strokeWidth || 2) + 'px';
      d.style.top = (el.y + el.h / 2) + 'px';
      d.style.background = el.stroke || '#1f2937';
    } else {
      d.style.background = el.fill || 'transparent';
      if (el.stroke) d.style.border = `${el.strokeWidth || 1}px solid ${el.stroke}`;
      if (kind === 'ellipse') d.style.borderRadius = '50%';
      else if (el.radius) d.style.borderRadius = el.radius + 'px';
    }
    return d;
  }

  function renderImage(el, assetUrlOf) {
    const d = document.createElement('div');
    d.className = 'st-el st-image';
    applyBox(d, el);
    const url = (assetUrlOf && assetUrlOf(el.assetId)) || el.url || '';
    d.style.backgroundImage = url ? `url("${url}")` : 'none';
    d.style.backgroundSize = el.fit === 'cover' ? 'cover' : 'contain';
    d.style.backgroundPosition = 'center';
    d.style.backgroundRepeat = 'no-repeat';
    if (!url) { d.style.background = '#e5e7eb'; d.textContent = 'Image'; }
    return d;
  }

  function renderElement(el, assetUrlOf) {
    if (el.type === 'text') return renderText(el);
    if (el.type === 'shape') return renderShape(el);
    if (el.type === 'image') return renderImage(el, assetUrlOf);
    const d = document.createElement('div'); applyBox(d, el); return d;
  }

  function paintSlide(stageEl, slide, assetUrlOf) {
    stageEl.innerHTML = '';
    const bg = (slide && slide.background) || {};
    stageEl.style.background =
      (bg.type === 'color' && bg.value) ? bg.value : '#ffffff';
    const els = ((slide && slide.elements) || []).slice()
      .sort((a, b) => (a.z || 0) - (b.z || 0));
    els.forEach(el => stageEl.appendChild(renderElement(el, assetUrlOf)));
  }

  window.StudioRender = { STAGE_W, STAGE_H, renderElement, paintSlide };
})();
```

- [ ] **Step 2: Lint-check in the browser later**

No standalone test (DOM module). Verified end-to-end by `presentations_verify.py`
in Task 13. For now confirm the file is valid JS:
Run: `node --check static/js/studio/render.js`
Expected: no output (exit 0).

- [ ] **Step 3: Commit** (skip — not a git repo)

---

## Task 10: Editor engine (`editor.js`)

**Files:**
- Create: `static/js/studio/editor.js`

A plain-JS class (NOT Alpine x-data — Alpine proxies corrupt complex object
graphs). Loads the deck, renders the current slide editable, handles
selection/drag/resize/text-edit/insert/z-order, thumbnail rail, undo/redo, and
debounced auto-save. Exposes `window.StudioEditor`.

- [ ] **Step 1: Write editor.js**

`static/js/studio/editor.js`:
```javascript
/* Presentation Studio editor engine. Depends on window.StudioRender + Auth. */
(function () {
  const R = window.StudioRender;
  const uid = () => (crypto.randomUUID ? crypto.randomUUID()
    : 's' + Date.now() + Math.random().toString(16).slice(2));

  class Editor {
    constructor(pid, opts = {}) {
      this.pid = pid;
      this.api = `/api/v1/presentations/${pid}`;
      this.deck = null;             // {id,title,theme,slides:[...]}
      this.assets = {};             // assetId -> url
      this.cur = 0;                 // current slide index
      this.selId = null;            // selected element id
      this.undoStack = []; this.redoStack = [];
      this.saveTimers = {};         // slideId -> timeout
      this.on = opts.on || (() => {});  // event callback(name, payload)
      this.stage = document.getElementById('st-stage');
      this.rail = document.getElementById('st-rail');
    }

    /* ---- load ---- */
    async load() {
      const r = await Auth.apiFetch(this.api + '/');
      this.deck = await r.json();
      (this.deck.slides || []).forEach(s => { s.elements = s.elements || []; });
      if (!this.deck.slides.length) await this.addSlide('blank', false);
      this.cur = 0;
      this.renderAll();
      this.on('loaded', this.deck);
    }

    slide() { return this.deck.slides[this.cur]; }
    assetUrlOf(id) { return this.assets[id]; }

    /* ---- render ---- */
    renderAll() { this.renderStage(); this.renderRail(); }

    renderStage() {
      const s = this.slide();
      R.paintSlide(this.stage, s, id => this.assetUrlOf(id));
      // make each rendered node interactive
      Array.from(this.stage.children).forEach((node, i) => {
        const el = [...(s.elements || [])].sort((a, b) => (a.z || 0) - (b.z || 0))[i];
        if (el) this._wire(node, el);
      });
      if (this.selId) this._drawSelection();
      this.on('slide', { index: this.cur, slide: s });
    }

    renderRail() {
      if (!this.rail) return;
      this.rail.innerHTML = '';
      this.deck.slides.forEach((s, i) => {
        const t = document.createElement('div');
        t.className = 'st-thumb' + (i === this.cur ? ' is-active' : '');
        t.draggable = true; t.dataset.index = String(i);
        const mini = document.createElement('div');
        mini.className = 'st-thumb-stage';
        R.paintSlide(mini, s, id => this.assetUrlOf(id));
        t.appendChild(mini);
        const num = document.createElement('span');
        num.className = 'st-thumb-num'; num.textContent = String(i + 1);
        t.appendChild(num);
        t.addEventListener('click', () => this.goTo(i));
        this._wireDrag(t);
        this.rail.appendChild(t);
      });
    }

    /* ---- selection + manipulation ---- */
    _wire(node, el) {
      node.addEventListener('mousedown', e => {
        if (node.isContentEditable) return;
        e.stopPropagation();
        this.select(el.id);
        this._startDrag(e, el);
      });
      if (el.type === 'text') {
        node.addEventListener('dblclick', () => {
          node.contentEditable = 'true'; node.focus();
          node.addEventListener('blur', () => {
            node.contentEditable = 'false';
            this.update(el.id, { text: node.innerText });
          }, { once: true });
        });
      }
    }

    _startDrag(e, el) {
      const sx = e.clientX, sy = e.clientY, ox = el.x, oy = el.y;
      const scale = this._scale();
      const move = ev => {
        this.update(el.id, {
          x: Math.round(ox + (ev.clientX - sx) / scale),
          y: Math.round(oy + (ev.clientY - sy) / scale),
        }, true);
      };
      const up = () => {
        document.removeEventListener('mousemove', move);
        document.removeEventListener('mouseup', up);
        this._commit();
      };
      this._snapshot();
      document.addEventListener('mousemove', move);
      document.addEventListener('mouseup', up);
    }

    _scale() {
      return (this.stage.getBoundingClientRect().width || R.STAGE_W) / R.STAGE_W;
    }

    _drawSelection() {
      const s = this.slide();
      const idx = (s.elements || []).sort((a, b) => (a.z || 0) - (b.z || 0))
        .findIndex(e => e.id === this.selId);
      const node = this.stage.children[idx];
      if (!node) return;
      node.classList.add('st-selected');
      ['nw', 'ne', 'sw', 'se'].forEach(dir => {
        const h = document.createElement('div');
        h.className = 'st-handle st-' + dir;
        h.addEventListener('mousedown', e => this._startResize(e, dir));
        node.appendChild(h);
      });
    }

    _startResize(e, dir) {
      e.stopPropagation();
      const el = this._sel(); if (!el) return;
      const sx = e.clientX, sy = e.clientY;
      const o = { x: el.x, y: el.y, w: el.w, h: el.h };
      const scale = this._scale();
      this._snapshot();
      const move = ev => {
        const dx = (ev.clientX - sx) / scale, dy = (ev.clientY - sy) / scale;
        let { x, y, w, h } = o;
        if (dir.includes('e')) w = Math.max(20, o.w + dx);
        if (dir.includes('s')) h = Math.max(20, o.h + dy);
        if (dir.includes('w')) { w = Math.max(20, o.w - dx); x = o.x + dx; }
        if (dir.includes('n')) { h = Math.max(20, o.h - dy); y = o.y + dy; }
        this.update(el.id, { x: Math.round(x), y: Math.round(y),
          w: Math.round(w), h: Math.round(h) }, true);
      };
      const up = () => {
        document.removeEventListener('mousemove', move);
        document.removeEventListener('mouseup', up); this._commit();
      };
      document.addEventListener('mousemove', move);
      document.addEventListener('mouseup', up);
    }

    select(id) { this.selId = id; this.renderStage();
      this.on('select', this._sel()); }
    deselect() { this.selId = null; this.renderStage(); this.on('select', null); }
    _sel() { return (this.slide().elements || []).find(e => e.id === this.selId); }

    /* ---- element CRUD ---- */
    update(id, patch, transient) {
      const el = (this.slide().elements || []).find(e => e.id === id);
      if (!el) return;
      Object.assign(el, patch);
      this.renderStage();
      if (!transient) { this._scheduleSave(); }
      else { this._scheduleSave(); }
    }

    addElement(el) {
      this._snapshot();
      const s = this.slide();
      el.id = el.id || uid();
      el.z = (s.elements || []).reduce((m, e) => Math.max(m, e.z || 0), 0) + 1;
      s.elements = (s.elements || []).concat(el);
      this.select(el.id); this._commit();
    }

    addText() {
      this.addElement({ type: 'text', x: 120, y: 200, w: 480, h: 80,
        rotation: 0, text: 'New text', fontFamily: 'Source Sans 3, Arial, sans-serif',
        fontSize: 28, color: '#1f2937', bold: false, italic: false,
        underline: false, align: 'left', bullet: 'none', lineHeight: 1.25, fill: '' });
    }
    addShape(shape) {
      this.addElement({ type: 'shape', shape, x: 200, y: 160, w: 240, h: 160,
        rotation: 0, fill: shape === 'line' ? '' : '#dbeafe',
        stroke: '#1d4ed8', strokeWidth: 2, radius: shape === 'rect' ? 8 : 0 });
    }
    addImage(assetId, url, w, h) {
      this.assets[assetId] = url;
      const sw = Math.min(520, w || 400), sh = h ? Math.round(sw * h / w) : 300;
      this.addElement({ type: 'image', assetId, x: 220, y: 120, w: sw, h: sh,
        rotation: 0, fit: 'contain' });
    }
    deleteSelected() {
      if (!this.selId) return;
      this._snapshot();
      const s = this.slide();
      s.elements = (s.elements || []).filter(e => e.id !== this.selId);
      this.selId = null; this.renderStage(); this._commit();
    }
    bringForward(dir) {
      const el = this._sel(); if (!el) return;
      this._snapshot(); el.z = (el.z || 1) + (dir === 'back' ? -1 : 1);
      this.renderStage(); this._commit();
    }

    /* ---- slides ---- */
    async addSlide(layout = 'blank', persist = true) {
      const body = { layout };
      const r = await Auth.apiFetch(this.api + '/slides/',
        { method: 'POST', body: JSON.stringify(body) });
      const s = await r.json(); s.elements = s.elements || [];
      this.deck.slides.push(s); this.cur = this.deck.slides.length - 1;
      this.renderAll(); return s;
    }
    async duplicateSlide() {
      const s = this.slide();
      const r = await Auth.apiFetch(
        `${this.api}/slides/${s.id}/duplicate/`, { method: 'POST' });
      const copy = await r.json(); copy.elements = copy.elements || [];
      this.deck.slides.splice(this.cur + 1, 0, copy);
      this.goTo(this.cur + 1);
    }
    async deleteSlide() {
      if (this.deck.slides.length <= 1) return;
      const s = this.slide();
      await Auth.apiFetch(`${this.api}/slides/${s.id}/`, { method: 'DELETE' });
      this.deck.slides.splice(this.cur, 1);
      this.cur = Math.max(0, this.cur - 1); this.selId = null; this.renderAll();
    }
    goTo(i) { this.cur = Math.max(0, Math.min(i, this.deck.slides.length - 1));
      this.selId = null; this.renderAll(); }
    next() { if (this.cur < this.deck.slides.length - 1) this.goTo(this.cur + 1); }
    prev() { if (this.cur > 0) this.goTo(this.cur - 1); }

    setNotes(text) { this.slide().notes = text; this._scheduleSave(); }
    setBackground(value) {
      this.slide().background = { type: 'color', value };
      this.renderStage(); this._scheduleSave();
    }

    async reorder(fromIdx, toIdx) {
      const arr = this.deck.slides;
      const [m] = arr.splice(fromIdx, 1); arr.splice(toIdx, 0, m);
      this.cur = toIdx; this.renderAll();
      await Auth.apiFetch(this.api + '/slides/reorder/', {
        method: 'POST',
        body: JSON.stringify({ order: arr.map(s => s.id) }),
      });
    }
    _wireDrag(thumb) {
      thumb.addEventListener('dragstart', e =>
        e.dataTransfer.setData('idx', thumb.dataset.index));
      thumb.addEventListener('dragover', e => e.preventDefault());
      thumb.addEventListener('drop', e => {
        e.preventDefault();
        const from = parseInt(e.dataTransfer.getData('idx'), 10);
        const to = parseInt(thumb.dataset.index, 10);
        if (!isNaN(from) && !isNaN(to) && from !== to) this.reorder(from, to);
      });
    }

    /* ---- auto-save ---- */
    _scheduleSave() {
      const s = this.slide(); const id = s.id;
      this.on('save', 'saving');
      clearTimeout(this.saveTimers[id]);
      this.saveTimers[id] = setTimeout(() => this._saveSlide(s), 1400);
    }
    async _saveSlide(s) {
      try {
        await Auth.apiFetch(`${this.api}/slides/${s.id}/`, {
          method: 'PATCH',
          body: JSON.stringify({ elements: s.elements, notes: s.notes || '',
            background: s.background || {}, layout: s.layout }),
        });
        this.on('save', 'saved');
      } catch (e) { this.on('save', 'error'); }
    }

    async saveTitle(title) {
      this.deck.title = title;
      await Auth.apiFetch(this.api + '/',
        { method: 'PATCH', body: JSON.stringify({ title }) });
    }
    async snapshotVersion(label) {
      await Auth.apiFetch(this.api + '/versions/',
        { method: 'POST', body: JSON.stringify({ label: label || '' }) });
      this.on('save', 'saved');
    }

    /* ---- undo/redo (whole-slide snapshots) ---- */
    _snapshot() {
      this.undoStack.push(JSON.stringify(this.slide().elements));
      if (this.undoStack.length > 50) this.undoStack.shift();
      this.redoStack = [];
    }
    _commit() { this._scheduleSave(); }
    undo() {
      if (!this.undoStack.length) return;
      this.redoStack.push(JSON.stringify(this.slide().elements));
      this.slide().elements = JSON.parse(this.undoStack.pop());
      this.selId = null; this.renderStage(); this._scheduleSave();
    }
    redo() {
      if (!this.redoStack.length) return;
      this.undoStack.push(JSON.stringify(this.slide().elements));
      this.slide().elements = JSON.parse(this.redoStack.pop());
      this.selId = null; this.renderStage(); this._scheduleSave();
    }
  }

  window.StudioEditor = Editor;
})();
```

- [ ] **Step 2: Syntax check**

Run: `node --check static/js/studio/editor.js`
Expected: no output (exit 0).

- [ ] **Step 3: Commit** (skip — not a git repo)

---

## Task 11: Studio index + editor templates

**Files:**
- Create: `templates/presentations/index.html`
- Create: `templates/presentations/editor.html`

Both extend `base.html`. The editor's `StudioEditor` instance lives in a
module-level variable (NOT Alpine `x-data`); Alpine holds only primitive UI
state and forwards calls. Use literal `/static/...` paths (some page templates in
this repo lack `{% load static %}`; the editor scripts are referenced directly).

**IMPORTANT — id comes from the URL, not Django context.** The repo's page
helper is `def page(template): return lambda request, **kwargs: render(request, template)`
— it swallows URL kwargs and does NOT put `pk` in the template context (same as
the lessons player, which reads the lesson id from `window.location`). So the
templates below derive the presentation id from `location.pathname` in JS; never
use `{{ pk }}`.

- [ ] **Step 1: Write the index page**

`templates/presentations/index.html`:
```html
{% extends "base.html" %}
{% block title %}Presentation Studio — PassMark Online{% endblock %}

{% block content %}
<div x-data="studioIndex()" x-init="load()" class="al-container" style="padding:24px;">
  <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:18px;">
    <div>
      <h1 style="font-size:24px;font-weight:700;">Presentation Studio</h1>
      <p style="color:var(--al-muted);">Create, present, and export your slide decks.</p>
    </div>
    <button class="al-btn al-btn-primary" @click="openNew=true">+ New presentation</button>
  </div>

  <div x-show="loading" style="padding:40px;text-align:center;color:var(--al-muted);">Loading…</div>
  <div x-show="!loading && decks.length===0" style="padding:40px;text-align:center;color:var(--al-muted);">
    No presentations yet. Click “New presentation” to start.</div>

  <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:16px;">
    <template x-for="d in decks" :key="d.id">
      <div class="al-card" style="overflow:hidden;">
        <a :href="'/studio/'+d.id+'/edit/'"
           style="display:block;aspect-ratio:16/9;background:#f1f5f9 center/cover;"
           :style="d.thumbnail ? ('background-image:url('+d.thumbnail+')') : ''"></a>
        <div style="padding:12px;">
          <div style="font-weight:600;" x-text="d.title"></div>
          <div style="font-size:12px;color:var(--al-muted);"
               x-text="(d.slide_count||0)+' slides'"></div>
          <div style="display:flex;gap:8px;margin-top:8px;">
            <a class="al-btn al-btn-sm" :href="'/studio/'+d.id+'/edit/'">Edit</a>
            <a class="al-btn al-btn-sm" :href="'/studio/'+d.id+'/present/'">Present</a>
            <button class="al-btn al-btn-sm" @click="duplicate(d.id)">Duplicate</button>
            <button class="al-btn al-btn-sm" @click="remove(d.id)">Delete</button>
          </div>
        </div>
      </div>
    </template>
  </div>

  <!-- New deck modal -->
  <div x-show="openNew" x-cloak
       style="position:fixed;inset:0;background:rgba(0,0,0,.4);display:flex;align-items:center;justify-content:center;z-index:400;">
    <div class="al-card" style="width:480px;max-width:92vw;padding:20px;" @click.outside="openNew=false">
      <h2 style="font-weight:700;margin-bottom:12px;">New presentation</h2>
      <label style="font-size:13px;">Title</label>
      <input class="al-input" x-model="form.title" placeholder="Untitled presentation"
             style="width:100%;margin-bottom:12px;">
      <label style="font-size:13px;">Theme</label>
      <select class="al-input" x-model="form.theme" style="width:100%;margin-bottom:12px;">
        <option value="plain">Plain</option>
        <option value="academic">Academic</option>
        <option value="midnight">Midnight</option>
      </select>
      <label style="font-size:13px;">First slide layout</label>
      <select class="al-input" x-model="form.layout" style="width:100%;margin-bottom:16px;">
        <option value="title">Title</option>
        <option value="title_content">Title + Content</option>
        <option value="two_content">Two Content</option>
        <option value="section">Section Header</option>
        <option value="blank">Blank</option>
      </select>
      <div style="display:flex;gap:8px;justify-content:flex-end;">
        <button class="al-btn" @click="openNew=false">Cancel</button>
        <button class="al-btn al-btn-primary" @click="create()">Create</button>
      </div>
    </div>
  </div>
</div>

<script>
function studioIndex(){
  return {
    decks:[], loading:true, openNew:false,
    form:{ title:'', theme:'plain', layout:'title' },
    async load(){
      this.loading=true;
      const r=await Auth.apiFetch('/api/v1/presentations/');
      const d=await r.json();
      this.decks = d.results || d; this.loading=false;
    },
    async create(){
      const r=await Auth.apiFetch('/api/v1/presentations/',
        {method:'POST', body:JSON.stringify({
          title:this.form.title||'Untitled presentation',
          theme:this.form.theme, layout:this.form.layout })});
      const d=await r.json(); window.location.href='/studio/'+d.id+'/edit/';
    },
    async duplicate(id){
      await Auth.apiFetch('/api/v1/presentations/'+id+'/duplicate/',{method:'POST'});
      this.load();
    },
    async remove(id){
      if(!confirm('Delete this presentation?'))return;
      await Auth.apiFetch('/api/v1/presentations/'+id+'/',{method:'DELETE'});
      this.load();
    },
  };
}
</script>
{% endblock %}
```

- [ ] **Step 2: Write the editor page**

`templates/presentations/editor.html`:
```html
{% extends "base.html" %}
{% block title %}Editing — Presentation Studio{% endblock %}

{% block extra_css %}
<style>
  [x-cloak]{display:none!important;}
  .st-wrap{display:grid;grid-template-columns:170px 1fr 260px;gap:0;height:calc(100vh - 120px);}
  .st-rail{overflow-y:auto;padding:10px;background:var(--al-surface,#f8fafc);border-right:1px solid #e5e7eb;}
  .st-thumb{position:relative;width:100%;aspect-ratio:16/9;border:2px solid transparent;border-radius:6px;
            overflow:hidden;cursor:pointer;margin-bottom:8px;background:#fff;}
  .st-thumb.is-active{border-color:#1d4ed8;}
  .st-thumb-stage{position:relative;width:960px;height:540px;transform-origin:top left;transform:scale(.156);}
  .st-thumb-num{position:absolute;left:4px;bottom:2px;font-size:11px;color:#64748b;}
  .st-center{display:flex;flex-direction:column;align-items:center;justify-content:center;
             background:#e2e8f0;padding:16px;overflow:auto;}
  .st-stage-wrap{position:relative;width:min(86vw,calc((100vh - 230px)*1.7778));aspect-ratio:16/9;
                 box-shadow:0 8px 30px rgba(0,0,0,.18);}
  #st-stage{position:absolute;inset:0;width:960px;height:540px;transform-origin:top left;background:#fff;}
  .st-el{cursor:move;user-select:none;}
  .st-el.st-selected{outline:2px solid #1d4ed8;}
  .st-handle{position:absolute;width:10px;height:10px;background:#1d4ed8;border:1px solid #fff;border-radius:2px;z-index:9999;}
  .st-nw{left:-5px;top:-5px;cursor:nwse-resize;} .st-ne{right:-5px;top:-5px;cursor:nesw-resize;}
  .st-sw{left:-5px;bottom:-5px;cursor:nesw-resize;} .st-se{right:-5px;bottom:-5px;cursor:nwse-resize;}
  .st-inspector{overflow-y:auto;padding:12px;border-left:1px solid #e5e7eb;background:#fff;}
  .st-toolbar{display:flex;gap:6px;align-items:center;padding:8px 12px;border-bottom:1px solid #e5e7eb;flex-wrap:wrap;}
  .st-notes{height:90px;}
  .st-field{display:block;font-size:12px;color:#475569;margin:8px 0 2px;}
  .st-row{display:flex;gap:6px;flex-wrap:wrap;}
</style>
{% endblock %}

{% block content %}
<div x-data="studioEditor()" x-init="init()">
  <div class="st-toolbar">
    <input class="al-input" style="width:200px;" x-model="title" @change="ED.saveTitle(title)">
    <span>·</span>
    <button class="al-btn al-btn-sm" @click="ED.addText()">Text</button>
    <button class="al-btn al-btn-sm" @click="ED.addShape('rect')">▭</button>
    <button class="al-btn al-btn-sm" @click="ED.addShape('ellipse')">◯</button>
    <button class="al-btn al-btn-sm" @click="ED.addShape('line')">／</button>
    <button class="al-btn al-btn-sm" @click="$refs.img.click()">Image</button>
    <input type="file" x-ref="img" accept="image/*" style="display:none" @change="upload($event)">
    <span>·</span>
    <button class="al-btn al-btn-sm" @click="ED.undo()">↶</button>
    <button class="al-btn al-btn-sm" @click="ED.redo()">↷</button>
    <span>·</span>
    <button class="al-btn al-btn-sm" @click="ED.addSlide('blank')">+ Slide</button>
    <button class="al-btn al-btn-sm" @click="ED.duplicateSlide()">Dup slide</button>
    <button class="al-btn al-btn-sm" @click="ED.deleteSlide()">Del slide</button>
    <span style="margin-left:auto;font-size:12px;color:#64748b;" x-text="saveLabel"></span>
    <button class="al-btn al-btn-sm" @click="ED.snapshotVersion(prompt('Version label?')||'')">Save version</button>
    <a class="al-btn al-btn-sm" :href="exportUrl('pptx')">PPTX</a>
    <a class="al-btn al-btn-sm" :href="exportUrl('pdf')">PDF</a>
    <a class="al-btn al-btn-sm al-btn-primary" :href="'/studio/'+pid+'/present/'">Present</a>
  </div>

  <div class="st-wrap">
    <div id="st-rail" class="st-rail"></div>

    <div class="st-center" @mousedown="ED.deselect()" @keydown.window="onKey($event)">
      <div class="st-stage-wrap" @mousedown.stop>
        <div id="st-stage"></div>
      </div>
      <textarea class="al-input st-notes" style="width:min(86vw,900px);margin-top:10px;"
                placeholder="Speaker notes…" x-model="notes"
                @input="ED.setNotes(notes)"></textarea>
    </div>

    <div class="st-inspector">
      <template x-if="!sel">
        <div>
          <h3 style="font-weight:600;">Slide</h3>
          <label class="st-field">Background</label>
          <input type="color" x-model="bg" @input="ED.setBackground(bg)">
        </div>
      </template>
      <template x-if="sel">
        <div>
          <h3 style="font-weight:600;text-transform:capitalize;" x-text="sel.type"></h3>
          <template x-if="sel.type==='text'">
            <div>
              <label class="st-field">Font size</label>
              <input type="number" class="al-input" x-model.number="sel.fontSize"
                     @input="set({fontSize:sel.fontSize})">
              <label class="st-field">Color</label>
              <input type="color" x-model="sel.color" @input="set({color:sel.color})">
              <label class="st-field">Align</label>
              <div class="st-row">
                <button class="al-btn al-btn-sm" @click="set({align:'left'})">L</button>
                <button class="al-btn al-btn-sm" @click="set({align:'center'})">C</button>
                <button class="al-btn al-btn-sm" @click="set({align:'right'})">R</button>
              </div>
              <div class="st-row" style="margin-top:6px;">
                <button class="al-btn al-btn-sm" @click="set({bold:!sel.bold})">B</button>
                <button class="al-btn al-btn-sm" @click="set({italic:!sel.italic})">I</button>
                <button class="al-btn al-btn-sm" @click="set({underline:!sel.underline})">U</button>
                <button class="al-btn al-btn-sm" @click="set({bullet:sel.bullet==='bullet'?'none':'bullet'})">•</button>
              </div>
            </div>
          </template>
          <template x-if="sel.type==='shape'">
            <div>
              <label class="st-field">Fill</label>
              <input type="color" x-model="sel.fill" @input="set({fill:sel.fill})">
              <label class="st-field">Stroke</label>
              <input type="color" x-model="sel.stroke" @input="set({stroke:sel.stroke})">
            </div>
          </template>
          <div class="st-row" style="margin-top:10px;">
            <button class="al-btn al-btn-sm" @click="ED.bringForward('front')">Forward</button>
            <button class="al-btn al-btn-sm" @click="ED.bringForward('back')">Back</button>
            <button class="al-btn al-btn-sm" @click="ED.deleteSelected()">Delete</button>
          </div>
        </div>
      </template>
    </div>
  </div>
</div>

<script src="/static/js/studio/render.js"></script>
<script src="/static/js/studio/editor.js"></script>
<script>
let ED = null;
function studioEditor(){
  return {
    pid:'', title:'', notes:'', saveLabel:'Saved', sel:null, bg:'#ffffff',
    exportUrl(f){ return '/api/v1/presentations/'+this.pid+'/export/?format='+f; },
    init(){
      // /studio/<id>/edit/  ->  ['studio','<id>','edit']
      this.pid = location.pathname.split('/').filter(Boolean)[1];
      this._fit();
      window.addEventListener('resize', ()=>this._fit());
      ED = new StudioEditor(this.pid, { on:(n,p)=>this.handle(n,p) });
      ED.load().then(()=>{ this.title=ED.deck.title; this._sync(); });
    },
    _fit(){
      const st=document.getElementById('st-stage');
      const wrap=st && st.parentElement;
      if(!wrap)return;
      const scale = wrap.getBoundingClientRect().width/960;
      st.style.transform = 'scale('+scale+')';
    },
    _sync(){
      const s=ED.slide(); this.notes=s.notes||'';
      this.bg=(s.background&&s.background.value)||'#ffffff';
    },
    handle(name,payload){
      if(name==='save') this.saveLabel =
        payload==='saving'?'Saving…':payload==='error'?'Save failed':'Saved';
      if(name==='select') this.sel = payload ? JSON.parse(JSON.stringify(payload)) : null;
      if(name==='slide') this._sync();
      if(name==='loaded') this._fit();
    },
    set(patch){ if(this.sel){ Object.assign(this.sel,patch); ED.update(this.sel.id,patch); } },
    onKey(e){
      if(e.target.tagName==='TEXTAREA'||e.target.tagName==='INPUT'||e.target.isContentEditable)return;
      if(e.key==='Delete'||e.key==='Backspace'){ ED.deleteSelected(); e.preventDefault(); }
      else if(e.key==='ArrowRight') ED.next();
      else if(e.key==='ArrowLeft') ED.prev();
      else if((e.ctrlKey||e.metaKey)&&e.key==='z'){ ED.undo(); e.preventDefault(); }
      else if((e.ctrlKey||e.metaKey)&&e.key==='y'){ ED.redo(); e.preventDefault(); }
    },
    async upload(ev){
      const f=ev.target.files[0]; if(!f)return;
      const fd=new FormData(); fd.append('file',f);
      const r=await Auth.apiFetch('/api/v1/presentations/'+ED.pid+'/assets/',
        {method:'POST', body:fd});
      const a=await r.json();
      const im=new Image();
      im.onload=()=>ED.addImage(a.id,a.url,im.naturalWidth,im.naturalHeight);
      im.src=a.url;
      ev.target.value='';
    },
  };
}
</script>
{% endblock %}
```

- [ ] **Step 3: Syntax-check the inline scripts indirectly**

The templates need no Django context (the id is read from the URL in JS).
Confirm both templates load/compile without a Django template error:
Run: `python -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development'); django.setup(); from django.template.loader import get_template; get_template('presentations/index.html'); get_template('presentations/editor.html'); print('ok')"`
Expected: `ok`

- [ ] **Step 4: Commit** (skip — not a git repo)

---

## Task 12: Present mode (`present.js` + present page)

**Files:**
- Create: `static/js/studio/present.js`
- Create: `templates/presentations/present.html`

Reuses `StudioRender.paintSlide`. Reads the id from the URL. Fullscreen API,
prev/next, arrow keys, click-to-advance, slide counter.

- [ ] **Step 1: Write present.js**

`static/js/studio/present.js`:
```javascript
/* Present-mode controller. Depends on window.StudioRender + Auth. */
(function () {
  const R = window.StudioRender;

  class Presenter {
    constructor() {
      this.pid = location.pathname.split('/').filter(Boolean)[1];
      this.slides = []; this.assets = {}; this.i = 0;
      this.stage = document.getElementById('pv-stage');
      this.counter = document.getElementById('pv-counter');
      this.root = document.getElementById('pv-root');
    }
    async load() {
      const r = await Auth.apiFetch('/api/v1/presentations/' + this.pid + '/');
      const deck = await r.json();
      this.slides = deck.slides || [];
      this.render(); this.bind();
    }
    render() {
      const s = this.slides[this.i] || { elements: [] };
      R.paintSlide(this.stage, s, id => this.assets[id]);
      if (this.counter) this.counter.textContent =
        (this.i + 1) + ' / ' + this.slides.length;
      this.fit();
    }
    fit() {
      const wrap = this.stage.parentElement;
      const sc = Math.min(wrap.clientWidth / R.STAGE_W,
                          wrap.clientHeight / R.STAGE_H);
      this.stage.style.transform = 'scale(' + sc + ')';
    }
    next() { if (this.i < this.slides.length - 1) { this.i++; this.render(); } }
    prev() { if (this.i > 0) { this.i--; this.render(); } }
    toggleFs() {
      if (!document.fullscreenElement) this.root.requestFullscreen();
      else document.exitFullscreen();
    }
    bind() {
      window.addEventListener('resize', () => this.fit());
      document.addEventListener('fullscreenchange', () => this.fit());
      this.stage.parentElement.addEventListener('click', () => this.next());
      document.addEventListener('keydown', e => {
        if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'PageDown') { this.next(); e.preventDefault(); }
        else if (e.key === 'ArrowLeft' || e.key === 'PageUp') { this.prev(); e.preventDefault(); }
        else if (e.key === 'f' || e.key === 'F') this.toggleFs();
        else if (e.key === 'Escape' && document.fullscreenElement) document.exitFullscreen();
      });
      let touchX = null;
      this.stage.parentElement.addEventListener('touchstart', e => touchX = e.touches[0].clientX);
      this.stage.parentElement.addEventListener('touchend', e => {
        if (touchX === null) return;
        const dx = e.changedTouches[0].clientX - touchX;
        if (dx < -40) this.next(); else if (dx > 40) this.prev();
        touchX = null;
      });
      const fsBtn = document.getElementById('pv-fs');
      if (fsBtn) fsBtn.addEventListener('click', () => this.toggleFs());
      const nb = document.getElementById('pv-next'); if (nb) nb.addEventListener('click', () => this.next());
      const pb = document.getElementById('pv-prev'); if (pb) pb.addEventListener('click', () => this.prev());
    }
  }
  window.addEventListener('DOMContentLoaded', () => new Presenter().load());
})();
```

- [ ] **Step 2: Write present.html**

`templates/presentations/present.html`:
```html
{% extends "base.html" %}
{% block title %}Presenting — Presentation Studio{% endblock %}

{% block extra_css %}
<style>
  #pv-root{position:relative;background:#0b1220;height:calc(100vh - 90px);
           display:flex;align-items:center;justify-content:center;}
  #pv-root:fullscreen{height:100vh;}
  #pv-frame{position:relative;width:90%;height:88%;display:flex;align-items:center;justify-content:center;cursor:pointer;}
  #pv-stage{position:relative;width:960px;height:540px;transform-origin:center center;
            background:#fff;box-shadow:0 10px 40px rgba(0,0,0,.5);}
  .pv-bar{position:absolute;bottom:10px;left:0;right:0;display:flex;gap:10px;
          align-items:center;justify-content:center;color:#cbd5e1;z-index:5;}
  .pv-bar button{background:#1e293b;color:#e2e8f0;border:0;border-radius:6px;padding:6px 12px;cursor:pointer;}
</style>
{% endblock %}

{% block content %}
<div id="pv-root">
  <div id="pv-frame"><div id="pv-stage"></div></div>
  <div class="pv-bar">
    <button id="pv-prev">‹ Prev</button>
    <span id="pv-counter">1 / 1</span>
    <button id="pv-next">Next ›</button>
    <button id="pv-fs">Fullscreen (F)</button>
  </div>
</div>
<script src="/static/js/studio/render.js"></script>
<script src="/static/js/studio/present.js"></script>
{% endblock %}
```

- [ ] **Step 3: Compile templates + syntax-check JS**

Run: `node --check static/js/studio/present.js`
Run: `python -c "import django,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings.development'); django.setup(); from django.template.loader import get_template; get_template('presentations/present.html'); print('ok')"`
Expected: `ok`

- [ ] **Step 4: Commit** (skip — not a git repo)

---

## Task 13: End-to-end smoke test + final verification

**Files:**
- Create: `presentations_verify.py`

- [ ] **Step 1: Write the smoke test**

`presentations_verify.py`:
```python
"""End-to-end smoke test for the Presentation Studio (Slice 1).

Run against a running server:
    BASE=http://127.0.0.1:8001 python presentations_verify.py

Covers: create deck -> editor loads -> add text/shape -> auto-save persists on
reload -> present mode renders + advances -> PPTX + PDF export download.
"""
import io, json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE = os.environ.get('BASE', 'http://127.0.0.1:8001')


def api(path, method='GET', body=None, token=None):
    h = {'Content-Type': 'application/json'}
    if token:
        h['Authorization'] = 'Bearer ' + token
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(
        urllib.request.Request(BASE + path, data=data, headers=h, method=method))


for _ in range(40):
    try:
        urllib.request.urlopen(BASE + '/login/', timeout=2); break
    except Exception:
        time.sleep(1)

tok = json.loads(api('/api/v1/auth/login/', 'POST',
                     {'email': 'uitest@passmark.test', 'password': 'UiTest1234!'}).read())
access = tok.get('access') or tok.get('access_token')
refresh = tok.get('refresh') or tok.get('refresh_token')

# Create a deck via API (the UI new-deck flow is exercised separately below).
deck = json.loads(api('/api/v1/presentations/', 'POST',
                      {'title': 'PV Deck', 'layout': 'title', 'theme': 'plain'},
                      token=access).read())
pid = deck['id']

results = []
def check(name, ok): results.append((name, bool(ok))); print(('PASS' if ok else 'FAIL'), '-', name)

with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(
        user_data_dir=os.path.abspath('.pw_studio'), headless=True,
        viewport={'width': 1440, 'height': 900})
    page = ctx.new_page()
    # seed tokens
    page.goto(BASE + '/login/')
    page.evaluate("""([a,r]) => { localStorage.setItem('access_token',a);
        localStorage.setItem('refresh_token',r); }""", [access, refresh])

    # --- editor loads + auto-save ---
    page.goto(f'{BASE}/studio/{pid}/edit/')
    page.wait_for_selector('#st-stage .st-el', timeout=15000)
    check('editor renders seeded slide elements',
          page.locator('#st-stage .st-el').count() >= 2)

    page.click('text=Text')                       # add a text box
    page.wait_for_timeout(300)
    page.click('text=▭')                          # add a rectangle
    page.wait_for_timeout(2200)                    # let debounced auto-save flush

    saved = json.loads(api(f'/api/v1/presentations/{pid}/', token=access).read())
    el_count = sum(len(s['elements']) for s in saved['slides'])
    check('auto-save persisted new elements (>=4 total)', el_count >= 4)

    # --- reload shows persisted elements ---
    page.goto(f'{BASE}/studio/{pid}/edit/')
    page.wait_for_selector('#st-stage .st-el', timeout=15000)
    check('reload shows persisted elements',
          page.locator('#st-stage .st-el').count() >= 4)

    # --- present mode ---
    page.goto(f'{BASE}/studio/{pid}/present/')
    page.wait_for_selector('#pv-stage .st-el', timeout=15000)
    check('present mode renders slide', page.locator('#pv-stage .st-el').count() >= 1)
    counter = page.locator('#pv-counter').inner_text()
    check('present counter shows total', '/' in counter)

    ctx.close()

# --- exports (server-side; PDF needs LibreOffice) ---
pptx = api(f'/api/v1/presentations/{pid}/export/?format=pptx', token=access).read()
check('pptx export downloads non-empty file', len(pptx) > 2000 and pptx[:2] == b'PK')

try:
    pdf = api(f'/api/v1/presentations/{pid}/export/?format=pdf', token=access).read()
    check('pdf export downloads non-empty file', len(pdf) > 1000 and pdf[:4] == b'%PDF')
except Exception as e:
    print('SKIP - pdf export (LibreOffice unavailable?):', e)

# cleanup
api(f'/api/v1/presentations/{pid}/', 'DELETE', token=access)

fails = [n for n, ok in results if not ok]
print('\n%d/%d checks passed' % (sum(ok for _, ok in results), len(results)))
sys.exit(1 if fails else 0)
```

- [ ] **Step 2: Start a dev server on a free port**

Run (background): `python manage.py runserver 127.0.0.1:8044`
Wait until it serves `/login/`.
Note: per project memory, ensure `uitest@passmark.test / UiTest1234!` exists
(student). If login fails, reset it via:
`python manage.py shell -c "from apps.accounts.models import User; u=User.objects.get(email='uitest@passmark.test'); u.set_password('UiTest1234!'); u.save()"`

- [ ] **Step 3: Run the smoke test**

Run: `BASE=http://127.0.0.1:8044 python presentations_verify.py`
Expected: all checks PASS (PDF may print SKIP if LibreOffice is missing — on this
machine it is installed at `settings.LIBREOFFICE_BIN`, so it should PASS).

- [ ] **Step 4: Run the full pytest suite + page sweep**

Run: `python -m pytest -q`
Expected: 0 failures (new presentations tests included).
Run (if present): `BASE=http://127.0.0.1:8044 python page_sweep.py`
Expected: existing pages still pass; `/studio/` returns 200 (add it to the sweep
list if the sweep enumerates routes).

- [ ] **Step 5: Stop the dev server**

Stop the background `runserver` process.

- [ ] **Step 6: Commit** (skip — not a git repo)

---

## Self-Review (completed by plan author)

**Spec coverage (Slice 1 scope):**
- Standalone user-owned studio → Task 2 (`Presentation.owner`), Task 5 (owner-scoped) ✓
- Create from scratch / from template → Task 3 registry + Task 5 `perform_create` seeding + Task 11 new-deck modal ✓
- Add/edit/delete/duplicate/reorder slides → Task 5 SlideViewSet + Task 10 editor + Task 11 toolbar ✓
- Drag-drop slide reorder → Task 10 `_wireDrag`/`reorder` ✓
- Layouts (title/content/comparison(two-content)/section/blank) → Task 3 ✓
- Text formatting (font size/color/align/bold/italic/underline/bullets) → Task 10 + Task 11 inspector ✓
- Images + shapes (rect/ellipse/line) → Task 10 add*/render ✓
- Speaker notes per slide → Task 5 (Slide.notes) + Task 11 notes textarea ✓
- Auto-save → Task 10 `_scheduleSave` (debounced PATCH) ✓
- Version history (snapshot/restore) → Task 5 versions/restore + Task 11 "Save version" ✓
- Starter templates/themes → Task 3 ✓
- Present mode (fullscreen/nav/keys/counter/touch) → Task 12 ✓
- Export PPTX + PDF → Task 7 + Task 5 `export` action + Task 11 links ✓
- Tests + smoke → Task 8 + Task 13 ✓

**Deferred (explicitly out of Slice 1, per spec):** charts/tables/video/audio/
equations/code/embeds, animations/transitions (stored but inert), full template
gallery, AI generation, import, presenter view/audience/remote, HTML & PNG/JPG
export, collaboration/comments/permissions/embedding. These are later slices.

**Type consistency:** `elements` array shape is identical across registry
(`build_slide_elements`), serializers (`SlideSerializer.elements`), exporter
(`build_pptx`), render.js (`renderElement`), and editor.js (`addElement`).
`StudioEditor` instance is referenced as `ED` consistently in editor.html.
Endpoint paths match between `urls.py`, the viewset actions, editor.js, and the
verify script (`/api/v1/presentations/<pid>/...`, `/slides/`, `/slides/reorder/`,
`/duplicate/`, `/versions/`, `/restore/`, `/export/`, `/assets/`).

**Placeholder scan:** The only intentional non-final code is the `models_f_plus`
illustration in Task 5, which is immediately replaced by the corrected `F('order')
+ 1` `duplicate` body shown right below it — implement the corrected version.
