# Labs Notebook Version History Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Auto-captured, restorable version history for `/labs/` notebooks — a `NotebookVersion` snapshot per save, a history rail panel with change badges and labels, and a preview-then-restore flow.

**Architecture:** Server-side snapshots mirroring the proven `PresentationVersion` pattern (`apps/presentations`). Capture lives in `NotebookViewSet.perform_create`/`perform_update` via a pure service helper `snapshot_notebook()`, so every save path is versioned. Four owner-only endpoints hang off the existing viewset. The front end adds a History activity-bar tab and a read-only preview modal to the Alpine `labsApp()` component.

**Tech Stack:** Django 5 + DRF (existing `apps/labs`), Alpine.js front end (`static/js/labs/labs-app.js`), pytest + Playwright verification.

**Spec:** `docs/superpowers/specs/2026-07-02-labs-notebook-version-history-design.md`

## Global Constraints

- Work on branch `labs-slice-d` (create from `main` in Task 1).
- Windows dev box: run Python via `venv/Scripts/python.exe`; if you start a dev server, use an UPPERCASE `E:\` working directory (drive-casing crash otherwise) and set `$env:PYTHONIOENCODING='utf-8'`.
- The dev server CACHES templates — restart it after any `.html` edit. Static JS is busted via `?v=` instead.
- Cache busts (Task 3, once): `labs-app.js ?v=23 → ?v=24` in `templates/labs/index.html`; `CACHE = 'passmark-v14' → 'passmark-v15'` in `templates/sw.js`.
- All four new endpoints are owner-only: the viewset queryset includes other users' PUBLIC notebooks, so every action must explicitly check `notebook.owner == request.user`.
- Retention: `MAX_UNLABELED_VERSIONS = 30`; labeled versions are NEVER pruned.
- A version stores the content AS SAVED (post-save state), never outputs. Dedupe: no new version when content equals the newest version's content.
- Playwright suites read `BASE`/`PASSMARK_BASE` env; login = fill email+password, press Enter on password, wait 2500ms. Test student: `uitest@passmark.test` / `UiTest1234!`.
- Commit messages end with:
  `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>` (see repo convention; use `git commit -F <file>` for multi-line messages — PowerShell mangles inline multi-line strings).

---

### Task 1: `NotebookVersion` model + capture service

**Files:**
- Modify: `apps/labs/models.py` (append model)
- Create: `apps/labs/services.py`
- Create: `apps/labs/migrations/0004_notebookversion.py` (via `makemigrations`)
- Modify: `apps/labs/admin.py` (register)
- Test: `tests/test_labs_versions.py` (new)

**Interfaces:**
- Consumes: `Notebook` model (existing; `content` JSON `{"cells":[{"id","type","source",("checkpoint"),("check")}]}`).
- Produces: `NotebookVersion` model (fields `id, notebook, content, title, environment, label, summary, created_at`; `related_name='versions'`, newest-first ordering) and `apps.labs.services.snapshot_notebook(notebook) -> NotebookVersion | None` (None = dedupe skip). Also `apps.labs.services.MAX_UNLABELED_VERSIONS = 30`. Task 2 imports both.

- [ ] **Step 1: Create the branch**

```bash
git checkout -b labs-slice-d main
```

- [ ] **Step 2: Write the failing tests**

Create `tests/test_labs_versions.py`:

```python
import pytest

from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.labs.models import Notebook, NotebookVersion
from apps.labs.services import snapshot_notebook, MAX_UNLABELED_VERSIONS


def _content(*cells):
    return {'cells': list(cells)}


C1 = {'id': 'c1', 'type': 'code', 'source': 'x = 1'}
C1_EDIT = {'id': 'c1', 'type': 'code', 'source': 'x = 2'}
C2 = {'id': 'c2', 'type': 'markdown', 'source': '# hi'}


@pytest.fixture
def student(db):
    return User.objects.create_user(
        email='ver-student@passmark.test', password='x', status='active', role='student',
    )


@pytest.fixture
def other(db):
    return User.objects.create_user(
        email='ver-other@passmark.test', password='x', status='active', role='student',
    )


@pytest.fixture
def nb(student):
    return Notebook.objects.create(
        title='Ver NB', owner=student, environment='plain', content=_content(C1),
    )


# ── snapshot_notebook ────────────────────────────────────────────────

def test_first_snapshot_counts_all_cells_as_added(nb):
    v = snapshot_notebook(nb)
    assert v is not None
    assert v.content == nb.content
    assert v.title == 'Ver NB'
    assert v.environment == 'plain'
    assert v.summary == {'added': 1, 'edited': 0, 'removed': 0}


def test_identical_content_is_deduped(nb):
    snapshot_notebook(nb)
    assert snapshot_notebook(nb) is None
    assert nb.versions.count() == 1


def test_summary_added_edited_removed(nb):
    snapshot_notebook(nb)
    nb.content = _content(C1_EDIT, C2)       # edit c1, add c2
    v = snapshot_notebook(nb)
    assert v.summary == {'added': 1, 'edited': 1, 'removed': 0}
    nb.content = _content(C2)                # remove c1
    v = snapshot_notebook(nb)
    assert v.summary == {'added': 0, 'edited': 0, 'removed': 1}


def test_checkpoint_change_counts_as_edited(nb):
    snapshot_notebook(nb)
    with_cp = dict(C1, checkpoint={'kind': 'assert', 'test': 'x == 1', 'expected': '',
                                   'match': 'exact', 'points': 1, 'hint': ''})
    nb.content = _content(with_cp)
    v = snapshot_notebook(nb)
    assert v.summary == {'added': 0, 'edited': 1, 'removed': 0}


def test_prune_keeps_30_newest_unlabeled_and_all_labeled(nb):
    first = snapshot_notebook(nb)
    first.label = 'milestone'
    first.save(update_fields=['label'])
    for i in range(MAX_UNLABELED_VERSIONS + 5):
        nb.content = _content({'id': 'c1', 'type': 'code', 'source': f'x = {i}'})
        snapshot_notebook(nb)
    unlabeled = nb.versions.filter(label='')
    assert unlabeled.count() == MAX_UNLABELED_VERSIONS
    assert nb.versions.filter(id=first.id).exists()     # labeled survives


def test_versions_are_newest_first(nb):
    snapshot_notebook(nb)
    nb.content = _content(C1_EDIT)
    v2 = snapshot_notebook(nb)
    assert list(nb.versions.all())[0].id == v2.id
```

- [ ] **Step 3: Run tests to verify they fail**

```powershell
venv/Scripts/python.exe -m pytest tests/test_labs_versions.py -q
```

Expected: collection ERROR — `ImportError: cannot import name 'NotebookVersion'`.

- [ ] **Step 4: Add the model**

Append to `apps/labs/models.py` (after `NotebookTemplate`):

```python
class NotebookVersion(models.Model):
    """A restorable snapshot of a notebook's saved state (design spec 2026-07-02)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notebook = models.ForeignKey(
        Notebook, on_delete=models.CASCADE, related_name='versions'
    )
    content = models.JSONField(default=dict)        # same shape as Notebook.content
    title = models.CharField(max_length=255)        # notebook title at snapshot time
    environment = models.CharField(max_length=20)
    label = models.CharField(max_length=120, blank=True, default='')
    # {"added": n, "edited": n, "removed": n} vs the previous version, fixed at capture.
    summary = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [models.Index(fields=['notebook', '-created_at'])]

    def __str__(self):
        return f"Version<{self.notebook_id}:{self.created_at:%Y-%m-%d %H:%M}>"
```

- [ ] **Step 5: Create the capture service**

Create `apps/labs/services.py`:

```python
"""
Version-history capture. A version is a SAVED STATE: it stores the notebook's
content as it is right now (post-save), so the caller runs this after
persisting a change. Dedupe means metadata-only saves create no version.
"""

from .models import NotebookVersion

MAX_UNLABELED_VERSIONS = 30


def _cell_map(content):
    cells = (content or {}).get('cells') or []
    return {c.get('id'): c for c in cells if c.get('id')}


def _summarize(old_content, new_content):
    old, new = _cell_map(old_content), _cell_map(new_content)
    edited = sum(
        1 for cid, c in new.items()
        if cid in old and (
            c.get('source') != old[cid].get('source')
            or c.get('type') != old[cid].get('type')
            or c.get('checkpoint') != old[cid].get('checkpoint')
        )
    )
    return {
        'added': sum(1 for cid in new if cid not in old),
        'edited': edited,
        'removed': sum(1 for cid in old if cid not in new),
    }


def snapshot_notebook(notebook):
    """Snapshot the notebook's current saved state.

    Returns the new NotebookVersion, or None when the content is identical to
    the newest version (dedupe). Prunes unlabeled versions beyond the
    MAX_UNLABELED_VERSIONS newest; labeled versions are never pruned.
    """
    latest = notebook.versions.first()          # Meta.ordering = newest first
    if latest is not None and latest.content == notebook.content:
        return None
    version = NotebookVersion.objects.create(
        notebook=notebook,
        content=notebook.content,
        title=notebook.title,
        environment=notebook.environment,
        summary=_summarize(latest.content if latest else None, notebook.content),
    )
    stale = list(
        notebook.versions.filter(label='')
        .values_list('id', flat=True)[MAX_UNLABELED_VERSIONS:]
    )
    if stale:
        notebook.versions.filter(id__in=stale).delete()
    return version
```

Known accepted behavior: cells may carry a `check` key (checkpoint run result). A save where only `check` changed defeats dedupe (content differs) and produces a version with an all-zero summary. Harmless; do not special-case it.

- [ ] **Step 6: Register in admin**

In `apps/labs/admin.py`, extend the import and append:

```python
from .models import LabDataset, Notebook, NotebookTemplate, NotebookVersion
```

```python
@admin.register(NotebookVersion)
class NotebookVersionAdmin(admin.ModelAdmin):
    list_display = ['notebook', 'label', 'created_at']
    raw_id_fields = ['notebook']
```

- [ ] **Step 7: Make the migration**

```powershell
venv/Scripts/python.exe manage.py makemigrations labs
venv/Scripts/python.exe manage.py migrate
venv/Scripts/python.exe manage.py check
```

Expected: `0004_notebookversion.py` created (name may include index suffix — fine), migrate OK, check clean.

- [ ] **Step 8: Run tests to verify they pass**

```powershell
venv/Scripts/python.exe -m pytest tests/test_labs_versions.py -q
```

Expected: 6 passed.

- [ ] **Step 9: Commit**

```bash
git add apps/labs/models.py apps/labs/services.py apps/labs/admin.py apps/labs/migrations/ tests/test_labs_versions.py
git commit -m "feat(labs): NotebookVersion model + snapshot_notebook capture service"
```

---

### Task 2: Version API on `NotebookViewSet`

**Files:**
- Modify: `apps/labs/serializers.py` (append serializer)
- Modify: `apps/labs/views.py` (capture hooks + 4 actions)
- Test: `tests/test_labs_versions.py` (append)

**Interfaces:**
- Consumes: `NotebookVersion`, `snapshot_notebook` from Task 1.
- Produces the endpoints the Task 3/4 front end calls:
  - `GET  /api/v1/labs/notebooks/<id>/versions/` → `[{id, label, summary, title, environment, cell_count, created_at}]` (newest first, NO content)
  - `GET  /api/v1/labs/notebooks/<id>/versions/<vid>/` → same fields + `content`
  - `POST /api/v1/labs/notebooks/<id>/versions/<vid>/label/` body `{"label": str}` → updated version row (empty label clears)
  - `POST /api/v1/labs/notebooks/<id>/restore/` body `{"version_id": str}` → full `NotebookSerializer` payload
  - All four: 403 for non-owner (even on public notebooks), 404 for a `vid`/`version_id` not belonging to the notebook (including malformed UUIDs).

- [ ] **Step 1: Append the failing API tests**

Append to `tests/test_labs_versions.py`:

```python
# ── REST API ─────────────────────────────────────────────────────────

@pytest.fixture
def client_for():
    def make(user):
        c = APIClient()
        c.force_authenticate(user)
        return c
    return make


def _url(nb, suffix=''):
    return f'/api/v1/labs/notebooks/{nb.id}/{suffix}'


def test_create_notebook_snapshots_initial_state(student, client_for):
    c = client_for(student)
    r = c.post('/api/v1/labs/notebooks/', {'title': 'API NB', 'content': _content(C1),
                                           'environment': 'plain'}, format='json')
    assert r.status_code == 201
    nb = Notebook.objects.get(id=r.data['id'])
    assert nb.versions.count() == 1


def test_save_captures_and_title_only_save_dedupes(student, client_for, nb):
    c = client_for(student)
    snapshot_notebook(nb)
    r = c.patch(_url(nb), {'title': 'Ver NB', 'content': _content(C1_EDIT)}, format='json')
    assert r.status_code == 200
    assert nb.versions.count() == 2
    r = c.patch(_url(nb), {'title': 'Renamed only'}, format='json')
    assert r.status_code == 200
    assert nb.versions.count() == 2          # content unchanged -> dedupe


def test_versions_list_meta_only_newest_first(student, client_for, nb):
    c = client_for(student)
    snapshot_notebook(nb)
    nb.content = _content(C1_EDIT, C2)
    snapshot_notebook(nb)
    r = c.get(_url(nb, 'versions/'))
    assert r.status_code == 200
    assert len(r.data) == 2
    assert 'content' not in r.data[0]
    assert r.data[0]['cell_count'] == 2      # newest first
    assert r.data[0]['summary'] == {'added': 1, 'edited': 1, 'removed': 0}


def test_version_detail_includes_content(student, client_for, nb):
    c = client_for(student)
    v = snapshot_notebook(nb)
    r = c.get(_url(nb, f'versions/{v.id}/'))
    assert r.status_code == 200
    assert r.data['content'] == nb.content


def test_label_set_and_clear(student, client_for, nb):
    c = client_for(student)
    v = snapshot_notebook(nb)
    r = c.post(_url(nb, f'versions/{v.id}/label/'), {'label': 'before exam'}, format='json')
    assert r.status_code == 200 and r.data['label'] == 'before exam'
    r = c.post(_url(nb, f'versions/{v.id}/label/'), {'label': ''}, format='json')
    assert r.status_code == 200
    v.refresh_from_db()
    assert v.label == ''


def test_restore_writes_back_and_safety_snapshots(student, client_for, nb):
    c = client_for(student)
    v1 = snapshot_notebook(nb)               # state A
    nb.content = _content(C1_EDIT, C2)       # state B (saved)
    nb.save(update_fields=['content'])
    snapshot_notebook(nb)
    r = c.post(_url(nb, 'restore/'), {'version_id': str(v1.id)}, format='json')
    assert r.status_code == 200
    nb.refresh_from_db()
    assert nb.content == _content(C1)        # back to A
    assert r.data['content'] == _content(C1)
    # safety snapshot of B exists; restore itself adds no post-restore row
    assert nb.versions.count() == 2


def test_history_is_private_even_on_public_notebooks(student, other, client_for, nb):
    nb.visibility = 'public'
    nb.save(update_fields=['visibility'])
    v = snapshot_notebook(nb)
    c = client_for(other)
    assert c.get(_url(nb, 'versions/')).status_code == 403
    assert c.get(_url(nb, f'versions/{v.id}/')).status_code == 403
    assert c.post(_url(nb, f'versions/{v.id}/label/'), {'label': 'x'}, format='json').status_code == 403
    assert c.post(_url(nb, 'restore/'), {'version_id': str(v.id)}, format='json').status_code == 403


def test_foreign_or_malformed_version_id_is_404(student, other, client_for, nb):
    c = client_for(student)
    snapshot_notebook(nb)
    other_nb = Notebook.objects.create(title='Other', owner=other, content=_content(C2))
    foreign = snapshot_notebook(other_nb)
    assert c.get(_url(nb, f'versions/{foreign.id}/')).status_code == 404
    assert c.post(_url(nb, 'restore/'), {'version_id': str(foreign.id)}, format='json').status_code == 404
    assert c.get(_url(nb, 'versions/not-a-uuid/')).status_code == 404
    assert c.post(_url(nb, 'restore/'), {'version_id': 'not-a-uuid'}, format='json').status_code == 404


def test_fork_and_template_use_get_initial_version(student, client_for, nb):
    c = client_for(student)
    r = c.post(_url(nb, 'fork/'), {}, format='json')
    assert r.status_code == 201
    assert Notebook.objects.get(id=r.data['id']).versions.count() == 1
```

- [ ] **Step 2: Run tests to verify the new ones fail**

```powershell
venv/Scripts/python.exe -m pytest tests/test_labs_versions.py -q
```

Expected: Task 1's 6 still pass; the 9 new ones fail (404s on `versions/`, missing capture).

- [ ] **Step 3: Add the serializer**

Append to `apps/labs/serializers.py` (and add `NotebookVersion` to the models import at the top):

```python
class NotebookVersionSerializer(serializers.ModelSerializer):
    """List payload — content is intentionally omitted (30 full snapshots
    would bloat the panel fetch); the detail action adds it explicitly."""

    cell_count = serializers.SerializerMethodField()

    class Meta:
        model = NotebookVersion
        fields = ['id', 'label', 'summary', 'title', 'environment', 'cell_count', 'created_at']

    def get_cell_count(self, obj):
        return len((obj.content or {}).get('cells') or [])
```

- [ ] **Step 4: Wire capture + actions into the viewset**

In `apps/labs/views.py`:

1. Extend imports:

```python
import uuid as uuid_lib

from django.shortcuts import get_object_or_404

from .models import LabDataset, Notebook, NotebookTemplate, NotebookVersion
from .serializers import (
    LabDatasetSerializer,
    NotebookListSerializer,
    NotebookSerializer,
    NotebookTemplateSerializer,
    NotebookVersionSerializer,
)
from .services import snapshot_notebook
```

2. Replace `NotebookViewSet.perform_create` / `perform_update`:

```python
    def perform_create(self, serializer):
        notebook = serializer.save(owner=self.request.user)
        snapshot_notebook(notebook)

    def perform_update(self, serializer):
        if serializer.instance.owner != self.request.user:
            self.permission_denied(self.request, message='Not your notebook.')
        notebook = serializer.save()
        snapshot_notebook(notebook)
```

3. In the existing `fork` action, after `copy = Notebook.objects.create(...)` add `snapshot_notebook(copy)`. In `NotebookTemplateViewSet.use`, after `notebook = Notebook.objects.create(...)` add `snapshot_notebook(notebook)` (import already module-level).

4. Add helpers + actions to `NotebookViewSet` (after `run`):

```python
    def _own_notebook_or_403(self):
        """History is private: the queryset serves other users' PUBLIC
        notebooks for reading, so every version action re-checks ownership."""
        notebook = self.get_object()
        if notebook.owner != self.request.user:
            self.permission_denied(self.request, message='Not your notebook.')
        return notebook

    def _version_or_404(self, notebook, vid):
        try:
            uuid_lib.UUID(str(vid))
        except (TypeError, ValueError):
            from django.http import Http404
            raise Http404
        return get_object_or_404(NotebookVersion, id=vid, notebook=notebook)

    @action(detail=True, methods=['get'], url_path='versions')
    def versions(self, request, pk=None):
        notebook = self._own_notebook_or_403()
        return Response(NotebookVersionSerializer(notebook.versions.all(), many=True).data)

    @action(detail=True, methods=['get'], url_path='versions/(?P<vid>[^/]+)')
    def version_detail(self, request, pk=None, vid=None):
        notebook = self._own_notebook_or_403()
        version = self._version_or_404(notebook, vid)
        data = dict(NotebookVersionSerializer(version).data)
        data['content'] = version.content
        return Response(data)

    @action(detail=True, methods=['post'], url_path='versions/(?P<vid>[^/]+)/label')
    def version_label(self, request, pk=None, vid=None):
        notebook = self._own_notebook_or_403()
        version = self._version_or_404(notebook, vid)
        version.label = str(request.data.get('label') or '')[:120]
        version.save(update_fields=['label'])
        return Response(NotebookVersionSerializer(version).data)

    @action(detail=True, methods=['post'])
    def restore(self, request, pk=None):
        notebook = self._own_notebook_or_403()
        version = self._version_or_404(notebook, request.data.get('version_id'))
        snapshot_notebook(notebook)   # safety snapshot: current saved state stays restorable
        notebook.content = version.content
        notebook.title = version.title
        notebook.environment = version.environment
        notebook.save()
        return Response(NotebookSerializer(notebook).data)
```

(Move the `from django.http import Http404` to the module imports rather than inline — shown inline above only for locality.)

- [ ] **Step 5: Run the full test file**

```powershell
venv/Scripts/python.exe -m pytest tests/test_labs_versions.py -q
```

Expected: 15 passed.

- [ ] **Step 6: Guard against collateral damage**

```powershell
venv/Scripts/python.exe -m pytest -q
venv/Scripts/python.exe manage.py check
```

Expected: full suite green (382+ tests), check clean. Note: `perform_create` now snapshots — existing notebook-creation tests must still pass unchanged.

- [ ] **Step 7: Commit**

```bash
git add apps/labs/serializers.py apps/labs/views.py tests/test_labs_versions.py
git commit -m "feat(labs): version history API - capture on save, list/detail/label/restore"
```

---

### Task 3: History rail panel (activity tab, badges, labels)

**Files:**
- Modify: `templates/labs/index.html` (activity button ~line 487, rail panel after the `variables` pane ~line 683, CSS in the labs `<style>` block, `?v=23 → ?v=24` at ~line 1181)
- Modify: `templates/sw.js` line 2 (`passmark-v14` → `passmark-v15`)
- Modify: `static/js/labs/labs-app.js` (state + methods + hooks)
- Test: `labs_versions_verify.py` (new, repo root — checks 1–4)

**Interfaces:**
- Consumes: Task 2 endpoints; existing `labsApp()` members `tab`, `activityClick(t)`, `openRailTab(t)`, `nb`, `save()`, `openLoaded(n)`, `showToast(msg, type)`, `Auth.apiFetch`.
- Produces: `labsApp` members Task 4 relies on: `versions` (array), `loadVersions()`, `relTime(iso)`, and the per-row click handler name `openVersionPreview(v)` (stubbed here, implemented in Task 4).

- [ ] **Step 1: Add state + methods to `labs-app.js`**

Near the other state declarations (after `nbSortAsc: false,` around line 208) add:

```js
    /* ── version history (Slice D) ─────────────────── */
    versions: [],
    versionsError: false,
    verLabelEditId: null,
    verLabelDraft: '',
```

After `nbSortBy(k) {...}` add the methods:

```js
    async loadVersions() {
      this.versionsError = false;
      if (!this.nb || !this.nb.id) { this.versions = []; return; }
      let res = null;
      try { res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/versions/`); } catch {}
      if (res && res.ok) this.versions = await res.json();
      else { this.versions = []; this.versionsError = true; }
    },
    relTime(iso) {
      const s = Math.max(0, (Date.now() - new Date(iso)) / 1000);
      if (s < 60) return 'just now';
      if (s < 3600) return Math.floor(s / 60) + ' min ago';
      if (s < 86400) return Math.floor(s / 3600) + ' h ago';
      return new Date(iso).toLocaleDateString();
    },
    startVerLabel(v) { this.verLabelEditId = v.id; this.verLabelDraft = v.label || ''; },
    async saveVerLabel(v) {
      const label = (this.verLabelDraft || '').trim().slice(0, 120);
      this.verLabelEditId = null;
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/versions/${v.id}/label/`, {
          method: 'POST', body: JSON.stringify({ label }),
        });
      } catch {}
      if (res && res.ok) { v.label = label; this.showToast(label ? 'Version labeled' : 'Label removed'); }
      else this.showToast('Could not save label', 'error');
    },
    openVersionPreview(v) {},   // Task 4
```

- [ ] **Step 2: Hook loading into tab switch, save, and notebook open**

1. `activityClick(t)` (line ~199) — add a final line so opening the tab loads data (the early `return` on collapse is fine, a collapsing panel needs no fetch):

```js
    activityClick(t) {
      const lg = window.matchMedia('(min-width: 1024px)').matches;
      if (lg && this.railOpen && this.tab === t) { this.toggleRail(); return; }
      if (t === 'search') this.openFind();
      else this.openRailTab(t);
      if (t === 'history') this.loadVersions();
    },
```

2. `save()` success branch (line ~369) becomes:

```js
      if (res && res.ok) {
        this.dirty = false; this.loadNotebooks();
        if (this.tab === 'history') this.loadVersions();
      }
```

3. `openLoaded(n)` — after `this.publishLabCtx();` (line ~312) add:

```js
      this.versions = [];
      if (this.tab === 'history') this.loadVersions();
```

- [ ] **Step 3: Add the activity-bar button and rail panel to `index.html`**

Activity bar (`role="tablist"`, ~line 471): insert after the `variables` button, before `search`:

```html
        <button @click="activityClick('history')" title="Version history" aria-label="Version history"
                role="tab" :aria-selected="tab === 'history'"
                class="labs-act-btn" :class="tab === 'history' ? 'active' : ''">
          <svg class="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/></svg>
        </button>
```

Rail panes (inside `.labs-rail-scroll`): insert after the `x-show="tab === 'variables'"` pane:

```html
        <div x-show="tab === 'history'" x-cloak class="p-3">
          {# History pane — versions auto-captured per save; labels stop pruning. #}
          <template x-if="!nb || !nb.id">
            <p class="text-xs text-muted py-2" data-ver-empty>Open and save a notebook to start collecting versions.</p>
          </template>
          <template x-if="nb && nb.id && versionsError">
            <p class="text-xs text-muted py-2" data-ver-empty>Version history needs a connection.</p>
          </template>
          <template x-if="nb && nb.id && !versionsError && !versions.length">
            <p class="text-xs text-muted py-2" data-ver-empty>No versions yet — one is saved automatically every time you save.</p>
          </template>
          <div class="flex flex-col gap-1">
            <template x-for="(v, vi) in versions" :key="v.id">
              <div class="labs-ver-row" :class="vi === 0 ? 'current' : ''">
                <button type="button" class="labs-ver-main" @click="openVersionPreview(v)"
                        :title="new Date(v.created_at).toLocaleString()">
                  <span class="labs-ver-time" x-text="relTime(v.created_at)"></span>
                  <span class="labs-ver-badges">
                    <span x-show="vi === 0" class="labs-ver-chip cur">Current</span>
                    <span x-show="(v.summary || {}).added" class="labs-ver-chip add" x-text="'+' + v.summary.added"></span>
                    <span x-show="(v.summary || {}).edited" class="labs-ver-chip edit" x-text="'~' + v.summary.edited"></span>
                    <span x-show="(v.summary || {}).removed" class="labs-ver-chip del" x-text="'−' + v.summary.removed"></span>
                  </span>
                </button>
                <div class="labs-ver-labelrow" x-show="verLabelEditId !== v.id">
                  <span class="labs-ver-label" x-show="v.label" x-text="v.label"></span>
                  <button type="button" class="labs-ver-editbtn" @click.stop="startVerLabel(v)"
                          :aria-label="v.label ? 'Rename label' : 'Add label'" title="Label this version (labels are kept forever)">&#9998;</button>
                </div>
                <input x-show="verLabelEditId === v.id" x-cloak class="labs-ver-labelinput"
                       x-model="verLabelDraft" maxlength="120" placeholder="Label (kept forever)"
                       @keydown.enter.prevent="saveVerLabel(v)" @keydown.escape.prevent="verLabelEditId = null"
                       @click.stop x-effect="if (verLabelEditId === v.id) $nextTick(() => $el.focus())">
              </div>
            </template>
          </div>
        </div>
```

⚠️ Django `{# #}` comments are SINGLE-LINE ONLY — a wrapped one renders as literal page text.

- [ ] **Step 4: Add the CSS**

In the labs `<style>` block (near the other `.labs-*` rules):

```css
/* ── version history rail ── */
.labs-ver-row { border:1px solid transparent; border-radius:8px; padding:6px 8px; }
.labs-ver-row:hover { background:color-mix(in srgb, var(--t-primary) 6%, transparent); }
.labs-ver-row.current { border-color:var(--t-border); }
.labs-ver-main { display:flex; align-items:center; justify-content:space-between; gap:6px; width:100%; text-align:left; cursor:pointer; }
.labs-ver-time { font-size:12px; font-weight:600; color:var(--t-text); }
.labs-ver-badges { display:flex; gap:4px; flex:none; }
.labs-ver-chip { font-size:10px; font-weight:700; padding:1px 6px; border-radius:999px; background:color-mix(in srgb, var(--t-muted) 12%, transparent); color:var(--t-muted); }
.labs-ver-chip.add { color:#059669; } .labs-ver-chip.edit { color:#d97706; } .labs-ver-chip.del { color:#dc2626; }
.labs-ver-chip.cur { background:var(--t-primary); color:#fff; }
.labs-ver-labelrow { display:flex; align-items:center; gap:6px; margin-top:2px; min-height:18px; }
.labs-ver-label { font-size:11px; color:var(--t-muted); font-style:italic; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.labs-ver-editbtn { font-size:11px; color:var(--t-muted); opacity:0; }
.labs-ver-row:hover .labs-ver-editbtn { opacity:1; }
.labs-ver-labelinput { width:100%; margin-top:2px; font-size:11px; padding:2px 6px; border:1px solid var(--t-border); border-radius:6px; background:transparent; color:var(--t-text); }
```

- [ ] **Step 5: Cache busts**

- `templates/labs/index.html` ~line 1181: `labs-app.js' %}?v=23` → `?v=24`
- `templates/sw.js` line 2: `const CACHE = 'passmark-v14';` → `'passmark-v15';`

- [ ] **Step 6: Write the verify script (checks 1–4)**

Create `labs_versions_verify.py` at the repo root:

```python
"""Playwright verification for labs notebook version history (Slice D part 1)."""
import json
import os
import sys

from playwright.sync_api import sync_playwright

BASE = os.environ.get('PASSMARK_BASE') or os.environ.get('BASE') or 'http://127.0.0.1:8000'
PASSED, FAILED = [], []


def check(name, ok):
    (PASSED if ok else FAILED).append(name)
    print(('PASS ' if ok else 'FAIL ') + name)


def login(pg):
    pg.goto(f'{BASE}/login/')
    pg.fill('input[type="email"]', 'uitest@passmark.test')
    pg.fill('input[type="password"]', 'UiTest1234!')
    pg.press('input[type="password"]', 'Enter')
    pg.wait_for_timeout(2500)


def api(pg, method, path, body=None):
    return pg.evaluate(
        """async ({method, path, body}) => {
             const opts = { method };
             if (body) opts.body = JSON.stringify(body);
             const res = await Auth.apiFetch(path, opts);
             let data = null; try { data = await res.json(); } catch {}
             return { ok: res.ok, status: res.status, data };
           }""",
        {'method': method, 'path': path, 'body': body})


def open_notebook(pg, title):
    pg.goto(f'{BASE}/labs/')
    pg.wait_for_selector('.labs-activity', timeout=15000)
    pg.wait_for_timeout(1200)
    pg.click(f'.labs-filerow:has-text("{title}")')
    pg.wait_for_timeout(1200)


def main():
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={'width': 1440, 'height': 900})
        login(pg)
        pg.goto(f'{BASE}/labs/')
        pg.wait_for_selector('.labs-activity', timeout=15000)
        pg.wait_for_timeout(1500)

        title = 'VerifyHist ' + str(os.getpid())
        c1 = {'id': 'v1', 'type': 'code', 'source': 'x = 1'}
        made = api(pg, 'POST', '/api/v1/labs/notebooks/',
                   {'title': title, 'content': {'cells': [c1]}, 'environment': 'plain'})
        assert made['ok'], made
        nbid = made['data']['id']
        api(pg, 'PATCH', f'/api/v1/labs/notebooks/{nbid}/',
            {'content': {'cells': [dict(c1, source='x = 2'),
                                   {'id': 'v2', 'type': 'markdown', 'source': '# note'}]}})

        # 1: history tab shows both versions, newest marked Current
        open_notebook(pg, title)
        pg.click('.labs-act-btn[aria-label="Version history"]')
        pg.wait_for_timeout(1000)
        rows = pg.locator('.labs-ver-row')
        check('history panel lists 2 versions', rows.count() == 2)

        # 2: newest row is Current; older row shows +1 ~1 badges
        cur = rows.nth(0).locator('.labs-ver-chip.cur').count() == 1
        badges = rows.nth(0).locator('.labs-ver-chip.add').inner_text() == '+1' and \
                 rows.nth(0).locator('.labs-ver-chip.edit').inner_text() == '~1'
        check('current marker + change badges', cur and badges)

        # 3: label a version inline, survives reload
        rows.nth(1).hover()
        rows.nth(1).locator('.labs-ver-editbtn').click()
        pg.fill('.labs-ver-labelinput', 'first draft')
        pg.press('.labs-ver-labelinput', 'Enter')
        pg.wait_for_timeout(800)
        open_notebook(pg, title)
        pg.click('.labs-act-btn[aria-label="Version history"]')
        pg.wait_for_timeout(1000)
        check('label persists across reload',
              pg.locator('.labs-ver-label', has_text='first draft').count() == 1)

        # 4: no open notebook -> empty state
        pg.goto(f'{BASE}/labs/')
        pg.wait_for_selector('.labs-activity', timeout=15000)
        pg.wait_for_timeout(1200)
        pg.click('.labs-act-btn[aria-label="Version history"]')
        pg.wait_for_timeout(600)
        check('empty state without an open notebook',
              pg.locator('[data-ver-empty]').first.is_visible())

        api(pg, 'DELETE', f'/api/v1/labs/notebooks/{nbid}/')
        b.close()

    print(f'\n{len(PASSED)}/{len(PASSED) + len(FAILED)} checks passed')
    sys.exit(1 if FAILED else 0)


if __name__ == '__main__':
    main()
```

- [ ] **Step 7: Run the verify script**

Restart the dev server first (template edits are cached):

```powershell
# from an UPPERCASE E:\passmark prompt; kill any stale server on the port first
$env:PYTHONIOENCODING='utf-8'
venv/Scripts/python.exe manage.py runserver 8040   # background
$env:PASSMARK_BASE='http://127.0.0.1:8040'
venv/Scripts/python.exe labs_versions_verify.py
```

Expected: `4/4 checks passed` (check 4's DELETE cleanup runs regardless).

- [ ] **Step 8: Commit**

```bash
git add templates/labs/index.html templates/sw.js static/js/labs/labs-app.js labs_versions_verify.py
git commit -m "feat(labs): version history rail panel - badges, inline labels, empty states"
```

---

### Task 4: Preview modal + restore flow

**Files:**
- Modify: `static/js/labs/labs-app.js` (replace the `openVersionPreview` stub; add preview/restore state + methods)
- Modify: `templates/labs/index.html` (modal markup after the dataset-preview window ~line 1140; CSS)
- Test: `labs_versions_verify.py` (append checks 5–8)

**Interfaces:**
- Consumes: Task 2 `versions/<vid>/` + `restore/` endpoints; Task 3 `versions`/`loadVersions()`/`relTime()`; existing `_flushEditors()`, `cells`, `dirty`, `swalConfirm({title,text,confirmText,icon})`, `openLoaded(n)`, `renderMd(src)`, `showToast`.
- Produces: user-facing preview modal (`[data-ver-modal]`) with Restore (`[data-ver-restore]`).

- [ ] **Step 1: Implement preview + restore in `labs-app.js`**

Add state next to the Task 3 block:

```js
    verPrevOpen: false,
    verPrev: null,           // full version incl. content
    verPrevChanged: {},      // cell id -> true when it differs from the editor now
```

Replace the `openVersionPreview(v) {}` stub with:

```js
    async openVersionPreview(v) {
      let res = null;
      try { res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/versions/${v.id}/`); } catch {}
      if (!res || !res.ok) { this.showToast('Could not load version', 'error'); return; }
      const full = await res.json();
      this._flushEditors();
      const cur = {};
      for (const c of this.cells) cur[c.id] = c;
      const changed = {};
      for (const c of ((full.content && full.content.cells) || [])) {
        const now = cur[c.id];
        if (!now || now.source !== (c.source || '') || now.type !== (c.type || 'code')) changed[c.id] = true;
      }
      this.verPrev = full;
      this.verPrevChanged = changed;
      this.verPrevOpen = true;
    },
    closeVersionPreview() { this.verPrevOpen = false; this.verPrev = null; },
    async restoreVersion() {
      if (!this.verPrev) return;
      const warn = this.dirty
        ? 'You have UNSAVED edits — they will be lost. Only the last saved state is kept in history.'
        : 'Your current saved state stays in history, so this can be undone.';
      const ok = await this.swalConfirm({
        title: 'Restore this version?', text: warn, confirmText: 'Restore', icon: 'question',
      });
      if (!ok) return;
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/restore/`, {
          method: 'POST', body: JSON.stringify({ version_id: this.verPrev.id }),
        });
      } catch {}
      if (res && res.ok) {
        this.closeVersionPreview();
        this.openLoaded(await res.json());
        this.showToast('Restored — previous state saved to history');
        this.loadNotebooks();
        if (this.tab === 'history') this.loadVersions();
      } else this.showToast('Could not restore version', 'error');
    },
```

- [ ] **Step 2: Add the modal markup**

In `templates/labs/index.html`, directly after the dataset-preview window `</div>` (the one closing the `x-show="previewOpen"` block, ~line 1140):

```html
  <!-- Version preview — read-only snapshot; highlighted cells differ from the editor -->
  <div x-show="verPrevOpen" x-cloak data-ver-modal @keydown.escape.window="closeVersionPreview()"
       class="fixed inset-0 z-[485] flex items-center justify-center p-4 bg-black/40" @click.self="closeVersionPreview()">
    <div class="labs-verprev">
      <div class="labs-prev-bar">
        <svg class="w-4 h-4 text-sky-500 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/></svg>
        <p class="text-sm font-semibold text-text truncate flex-1">
          <span x-text="verPrev ? (verPrev.label || 'Version') : ''"></span>
          <span class="text-xs font-normal text-muted" x-text="verPrev ? ' · ' + new Date(verPrev.created_at).toLocaleString() : ''"></span>
        </p>
        <button type="button" data-ver-restore @click="restoreVersion()"
                class="text-xs font-semibold px-3 py-1.5 rounded-lg text-white shrink-0"
                style="background:var(--t-primary)">Restore</button>
        <button type="button" @click="closeVersionPreview()" class="labs-fr-btn shrink-0" aria-label="Close preview" title="Close">
          <svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M6 6l12 12M18 6L6 18"/></svg>
        </button>
      </div>
      <div class="labs-verprev-body">
        <p class="text-xs text-muted mb-2">Read-only preview. Highlighted cells differ from what is in the editor now.</p>
        <template x-for="c in ((verPrev && verPrev.content && verPrev.content.cells) || [])" :key="c.id">
          <div class="labs-verprev-cell" :class="verPrevChanged[c.id] ? 'changed' : ''">
            <template x-if="c.type === 'markdown'">
              <div class="al-md" x-html="renderMd(c.source)"></div>
            </template>
            <template x-if="c.type !== 'markdown'">
              <pre class="labs-verprev-src" x-text="c.source"></pre>
            </template>
          </div>
        </template>
        <p x-show="verPrev && verPrev.content && !((verPrev.content.cells || []).length)"
           class="text-xs text-muted">This version is empty.</p>
      </div>
    </div>
  </div>
```

- [ ] **Step 3: Add the modal CSS**

Next to the Task 3 CSS block:

```css
/* ── version preview modal ── */
.labs-verprev { width:min(760px,94vw); max-height:84vh; display:flex; flex-direction:column;
  background:var(--t-surface); border:1px solid var(--t-border); border-radius:14px; overflow:hidden; }
.labs-verprev-body { overflow-y:auto; padding:12px 14px; }
.labs-verprev-cell { border:1px solid var(--t-border); border-radius:8px; padding:8px 10px; margin-bottom:8px; }
.labs-verprev-cell.changed { border-color:#d97706; background:color-mix(in srgb, #d97706 6%, transparent); }
.labs-verprev-src { font-family:ui-monospace,monospace; font-size:12px; white-space:pre-wrap; word-break:break-word; color:var(--t-text); margin:0; }
```

(`.labs-prev-bar` and `--t-surface`/`--t-border` already exist in this template — reuse, don't redefine. If `--t-surface` is not defined in the labs style block, use the same background token `.labs-prev-win` uses.)

- [ ] **Step 4: Append verify checks 5–8**

In `labs_versions_verify.py`, inside `main()` before the DELETE cleanup (reopen the notebook first — check 4 navigated away):

```python
        # 5: preview modal renders with a changed-cell highlight
        open_notebook(pg, title)
        pg.click('.labs-act-btn[aria-label="Version history"]')
        pg.wait_for_timeout(1000)
        pg.locator('.labs-ver-row').nth(1).locator('.labs-ver-main').click()
        pg.wait_for_timeout(800)
        modal = pg.locator('[data-ver-modal]')
        check('preview modal opens read-only', modal.is_visible()
              and modal.locator('.labs-verprev-cell').count() == 1)
        check('changed cell is highlighted', modal.locator('.labs-verprev-cell.changed').count() == 1)

        # 6: restore round-trips the old content into the editor
        pg.click('[data-ver-restore]')
        pg.wait_for_timeout(600)
        pg.click('.swal2-confirm')
        pg.wait_for_timeout(1500)
        src = pg.evaluate("() => (Alpine.$data(document.querySelector('[x-data]')).cells || []).map(c => c.source).join('|')")
        check('restore loads old content into editor', 'x = 1' in src and '# note' not in src)

        # 7: restore added a safety snapshot -> history now has 3 rows
        pg.click('.labs-act-btn[aria-label="Version history"]')
        pg.wait_for_timeout(1000)
        check('safety snapshot appears after restore', pg.locator('.labs-ver-row').count() == 3)

        # 8: escape closes the modal cleanly
        pg.locator('.labs-ver-row').nth(0).locator('.labs-ver-main').click()
        pg.wait_for_timeout(600)
        pg.keyboard.press('Escape')
        pg.wait_for_timeout(400)
        check('escape closes preview', not pg.locator('[data-ver-modal]').is_visible())
```

⚠️ If `Alpine.$data(document.querySelector('[x-data]'))` does not resolve `cells` (root `x-data` may be a different component), scope the selector to the labs component instead: `document.querySelector('[x-data^="labsApp"]')`.
⚠️ Check 5 assumes the history list still shows the pre-restore rows: after check 3's reload the notebook has 2 versions; row index 1 is the ORIGINAL `x = 1` state.

- [ ] **Step 5: Run the full verify script**

Restart the dev server (template edits!), then:

```powershell
$env:PASSMARK_BASE='http://127.0.0.1:8040'
venv/Scripts/python.exe labs_versions_verify.py
```

Expected: `8/8 checks passed`.

- [ ] **Step 6: Commit**

```bash
git add templates/labs/index.html static/js/labs/labs-app.js labs_versions_verify.py
git commit -m "feat(labs): version preview modal + preview-then-restore flow"
```

---

### Task 5: Full verification sweep

**Files:**
- No new files; run-only (fix regressions if any appear, in the file that caused them).

**Interfaces:**
- Consumes: everything above.
- Produces: green board for merge.

- [ ] **Step 1: Backend suite + checks**

```powershell
venv/Scripts/python.exe -m pytest -q
venv/Scripts/python.exe manage.py check
```

Expected: full pytest green (382 pre-existing + 15 new), check clean.

- [ ] **Step 2: Labs regression suites** (server on an UPPERCASE path, template cache restarted)

```powershell
$env:PYTHONIOENCODING='utf-8'; $env:BASE='http://127.0.0.1:8040'; $env:PASSMARK_BASE='http://127.0.0.1:8040'
venv/Scripts/python.exe labs_ui_verify.py        # expect 16/16
venv/Scripts/python.exe labs_kernel_verify.py    # expect 8/8
venv/Scripts/python.exe labs_uxwins_verify.py    # expect 7/7
venv/Scripts/python.exe labs_autograder_verify.py# expect 7/7
venv/Scripts/python.exe labs_versions_verify.py  # expect 8/8
venv/Scripts/python.exe page_sweep.py            # expect 24/25 (pre-existing gamification 403 on a non-enrolled course page is NOT a regression)
```

- [ ] **Step 3: Commit any fixes; final commit if the tree is dirty**

```bash
git status --short   # should be clean or contain only intentional fixes
```

---

## Self-Review (done at write time)

- **Spec coverage:** model+capture §4 → Task 1; API §5 → Task 2; rail panel §6 → Task 3; preview/restore §6 → Task 4; edge cases §7 → Task 1 (dedupe/check-key note), Task 2 (fork/template snapshot, 403/404), Task 3 (empty/offline states); testing §8 → Tasks 1/2 (pytest), 3/4 (Playwright), 5 (regressions). Spec's "fork/template get an initial version" is implemented via explicit `snapshot_notebook()` calls in `fork`/`use` (they bypass `perform_create`).
- **Type consistency:** `snapshot_notebook(notebook)` and `NotebookVersionSerializer` names match across Tasks 1–2; `versions`, `loadVersions()`, `relTime()`, `openVersionPreview(v)` match across Tasks 3–4.
- **Placeholders:** none — every code step carries the actual code.
