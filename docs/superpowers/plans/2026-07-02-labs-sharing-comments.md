# Labs Sharing Scopes + Cell Comments Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Notebooks gain a `course` sharing scope with a Shared rail tab and sandbox-with-Fork viewer mode, plus per-cell resolvable comment threads.

**Architecture:** Extend `apps/labs` in place. One permission helper (`user_can_view_notebook`) drives the queryset `Q`, the comments API, and fork. `NotebookComment` mirrors `LessonDiscussion` (author + one-level parent replies) plus `cell_id`/`resolved`, served by its own router-registered ViewSet (like `lesson-discussions`). Front end: Share popover + scope chip, Shared activity tab, sandbox mode flag, comment thread modal.

**Tech Stack:** Django 5 + DRF, Alpine.js (`labs-app.js`), pytest + Playwright.

**Spec:** `docs/superpowers/specs/2026-07-02-labs-sharing-comments-design.md`

## Global Constraints

- Branch `labs-slice-d2` from `main` (Task 1).
- Windows dev box: `venv/Scripts/python.exe`; servers from an UPPERCASE `E:\` path; `$env:PYTHONIOENCODING='utf-8'`; dev server caches templates — restart after `.html` edits.
- Cache busts (Task 4, once): `labs-app.js ?v=24 → ?v=25`; sw `CACHE = 'passmark-v15' → 'passmark-v16'`.
- Course membership = active/completed `Enrollment` (fields: `student`, `course`, `status`) OR `course.instructor_id == user.id`. Admins get no special view path.
- Version history stays owner-only. Fork never copies comments and is always private (already true).
- Playwright: `BASE`/`PASSMARK_BASE` env; login = fill email+password, Enter on password, wait 2500ms. Accounts: `uitest@passmark.test`/`UiTest1234!`; second user `vshare@passmark.test`/`VShare1234!` created by the setup snippet; course slug `ai-and-machine-learning-for-beginners`.
- Multi-line commit messages via `git commit -F <file>` or a here-string; end with the repo's Co-Authored-By/Claude-Session trailer.

---

### Task 1: Model changes + permission helpers

**Files:**
- Modify: `apps/labs/models.py` (Notebook choices + FK; new `NotebookComment`)
- Modify: `apps/labs/services.py` (helpers)
- Create: `apps/labs/migrations/0005_*` (via makemigrations)
- Modify: `apps/labs/admin.py`
- Test: `tests/test_labs_sharing.py` (new — helper section)

**Interfaces:**
- Produces: `Notebook.VISIBILITY_CHOICES` += `('course', 'Course')`; `Notebook.shared_course` (nullable FK); `NotebookComment` (fields `id, notebook, cell_id, author, parent, body, resolved, created_at, updated_at`, related_name `comments`); services `user_member_course_ids(user) -> set`, `user_can_view_notebook(user, notebook) -> bool`. Tasks 2–3 import all of these.

- [ ] **Step 1: Branch**

```bash
git checkout -b labs-slice-d2 main
```

- [ ] **Step 2: Failing tests**

Create `tests/test_labs_sharing.py`:

```python
import pytest

from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.courses.models import Course, Enrollment
from apps.labs.models import Notebook
from apps.labs.services import user_can_view_notebook, user_member_course_ids


@pytest.fixture
def teacher(db):
    return User.objects.create_user(
        email='share-teacher@passmark.test', password='x', status='active', role='teacher')


@pytest.fixture
def member(db):
    return User.objects.create_user(
        email='share-member@passmark.test', password='x', status='active', role='student')


@pytest.fixture
def outsider(db):
    return User.objects.create_user(
        email='share-outsider@passmark.test', password='x', status='active', role='student')


@pytest.fixture
def course(teacher):
    return Course.objects.create(title='Share C', slug='share-c', instructor=teacher)


@pytest.fixture
def enrollment(member, course):
    return Enrollment.objects.create(student=member, course=course, status='active')


@pytest.fixture
def nb(member):
    return Notebook.objects.create(title='S NB', owner=member,
                                   content={'cells': [{'id': 'c1', 'type': 'code', 'source': 'x=1'}]})


def test_member_course_ids(member, teacher, outsider, course, enrollment):
    assert course.id in user_member_course_ids(member)      # enrollee
    assert course.id in user_member_course_ids(teacher)     # instructor
    assert course.id not in user_member_course_ids(outsider)


def test_completed_enrollment_still_member(member, course):
    Enrollment.objects.create(student=member, course=course, status='completed')
    assert course.id in user_member_course_ids(member)


def test_can_view_matrix(nb, member, teacher, outsider, course, enrollment):
    assert user_can_view_notebook(member, nb)                # owner
    assert not user_can_view_notebook(outsider, nb)          # private
    nb.visibility = 'public'
    assert user_can_view_notebook(outsider, nb)
    nb.visibility = 'course'
    nb.shared_course = course
    assert user_can_view_notebook(teacher, nb)               # instructor
    assert not user_can_view_notebook(outsider, nb)          # non-member


def test_course_scope_with_null_course_is_private(nb, outsider):
    nb.visibility = 'course'
    nb.shared_course = None                                  # deleted-course fallback
    assert not user_can_view_notebook(outsider, nb)
```

- [ ] **Step 3: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_labs_sharing.py -q`
Expected: ImportError (`user_can_view_notebook`).

- [ ] **Step 4: Model changes**

In `apps/labs/models.py`, `Notebook`:

```python
    VISIBILITY_CHOICES = [
        ('private', 'Private'),
        ('course', 'Course'),
        ('public', 'Public'),
    ]
```

and after the `owner` FK:

```python
    # Course-scope sharing target; only meaningful when visibility == 'course'.
    shared_course = models.ForeignKey(
        'courses.Course', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='shared_notebooks',
    )
```

Append after `NotebookVersion`:

```python
class NotebookComment(models.Model):
    """Per-cell comment thread; one reply level (design spec 2026-07-02 D2)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notebook = models.ForeignKey(Notebook, on_delete=models.CASCADE, related_name='comments')
    cell_id = models.CharField(max_length=64)   # anchors to content.cells[].id
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lab_comments')
    parent = models.ForeignKey(
        'self', on_delete=models.CASCADE, null=True, blank=True, related_name='replies')
    body = models.TextField()
    resolved = models.BooleanField(default=False)   # meaningful on top-level only
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('created_at',)
        indexes = [models.Index(fields=['notebook', 'cell_id'])]

    def __str__(self):
        return f"Comment<{self.notebook_id}:{self.cell_id}>"
```

- [ ] **Step 5: Helpers**

Append to `apps/labs/services.py` (add imports at top: `from django.db import models as dj_models` is NOT needed; import inside functions to avoid app-loading cycles):

```python
def user_member_course_ids(user):
    """Course ids the user belongs to: active/completed enrollee or instructor."""
    from apps.courses.models import Course, Enrollment
    enrolled = Enrollment.objects.filter(
        student=user, status__in=('active', 'completed'),
    ).values_list('course_id', flat=True)
    teaching = Course.objects.filter(instructor=user).values_list('id', flat=True)
    return set(enrolled) | set(teaching)


def user_can_view_notebook(user, notebook):
    """Single source of truth for read access (list/retrieve/fork/comment)."""
    if notebook.owner_id == user.id:
        return True
    if notebook.visibility == 'public':
        return True
    if notebook.visibility == 'course' and notebook.shared_course_id:
        return notebook.shared_course_id in user_member_course_ids(user)
    return False   # private, or course scope with a deleted course
```

- [ ] **Step 6: Admin + migration**

`apps/labs/admin.py`: add `NotebookComment` to the models import; append:

```python
@admin.register(NotebookComment)
class NotebookCommentAdmin(admin.ModelAdmin):
    list_display = ['notebook', 'cell_id', 'author', 'resolved', 'created_at']
    raw_id_fields = ['notebook', 'author', 'parent']
```

Run:

```powershell
venv/Scripts/python.exe manage.py makemigrations labs
venv/Scripts/python.exe manage.py migrate labs
venv/Scripts/python.exe manage.py check
```

- [ ] **Step 7: Run tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_labs_sharing.py -q`
Expected: 4 passed.

- [ ] **Step 8: Commit**

```bash
git add apps/labs/models.py apps/labs/services.py apps/labs/admin.py apps/labs/migrations/ tests/test_labs_sharing.py
git commit -m "feat(labs): course sharing scope + NotebookComment model + view-permission helpers"
```

---

### Task 2: Sharing API (queryset, serializer validation, ?shared=1, share_targets)

**Files:**
- Modify: `apps/labs/serializers.py` (Notebook serializers)
- Modify: `apps/labs/views.py` (queryset, share_targets, serializer context on fork/restore)
- Test: `tests/test_labs_sharing.py` (append API section)

**Interfaces:**
- Consumes: Task 1 helpers/models.
- Produces: list+detail serializers with `visibility, shared_course, shared_course_title, is_owner`; `GET /api/v1/labs/notebooks/?shared=1`; `GET /api/v1/labs/notebooks/share_targets/` → `[{id, title}]`. PATCH validation: course scope needs a member course; other scopes force `shared_course=None`.

- [ ] **Step 1: Failing tests** — append to `tests/test_labs_sharing.py`:

```python
# ── sharing API ──────────────────────────────────────────────────────

@pytest.fixture
def client_for():
    def make(user):
        c = APIClient()
        c.force_authenticate(user)
        return c
    return make


def _share(nb, course):
    nb.visibility = 'course'
    nb.shared_course = course
    nb.save(update_fields=['visibility', 'shared_course'])


def test_member_sees_course_share_in_list_and_detail(nb, course, enrollment, teacher, client_for):
    _share(nb, course)
    c = client_for(teacher)
    ids = [n['id'] for n in c.get('/api/v1/labs/notebooks/').data['results']]
    assert str(nb.id) in ids
    r = c.get(f'/api/v1/labs/notebooks/{nb.id}/')
    assert r.status_code == 200
    assert r.data['shared_course_title'] == 'Share C'
    assert r.data['is_owner'] is False


def test_non_member_cannot_see_course_share(nb, course, enrollment, outsider, client_for):
    _share(nb, course)
    c = client_for(outsider)
    ids = [n['id'] for n in c.get('/api/v1/labs/notebooks/').data['results']]
    assert str(nb.id) not in ids
    assert c.get(f'/api/v1/labs/notebooks/{nb.id}/').status_code == 404


def test_shared_param_excludes_own(nb, course, enrollment, member, teacher, client_for):
    _share(nb, course)
    assert [n['id'] for n in client_for(member).get('/api/v1/labs/notebooks/?shared=1').data['results']] == []
    assert str(nb.id) in [n['id'] for n in client_for(teacher).get('/api/v1/labs/notebooks/?shared=1').data['results']]


def test_member_can_fork_course_share(nb, course, enrollment, teacher, client_for):
    _share(nb, course)
    r = client_for(teacher).post(f'/api/v1/labs/notebooks/{nb.id}/fork/', {}, format='json')
    assert r.status_code == 201
    assert r.data['visibility'] == 'private'
    assert r.data['is_owner'] is True          # context must be passed in fork


def test_share_to_course_validates_membership(nb, course, member, outsider, client_for, enrollment):
    ok = client_for(member).patch(f'/api/v1/labs/notebooks/{nb.id}/',
                                  {'visibility': 'course', 'shared_course': str(course.id)}, format='json')
    assert ok.status_code == 200
    other_nb = Notebook.objects.create(title='O NB', owner=outsider)
    bad = client_for(outsider).patch(f'/api/v1/labs/notebooks/{other_nb.id}/',
                                     {'visibility': 'course', 'shared_course': str(course.id)}, format='json')
    assert bad.status_code == 400


def test_course_scope_requires_course_and_downgrade_clears_fk(nb, course, member, client_for, enrollment):
    c = client_for(member)
    assert c.patch(f'/api/v1/labs/notebooks/{nb.id}/', {'visibility': 'course'},
                   format='json').status_code == 400
    _share(nb, course)
    r = c.patch(f'/api/v1/labs/notebooks/{nb.id}/', {'visibility': 'private'}, format='json')
    assert r.status_code == 200
    nb.refresh_from_db()
    assert nb.shared_course is None


def test_share_targets(member, teacher, outsider, course, enrollment, client_for):
    for user, expected in ((member, True), (teacher, True), (outsider, False)):
        data = client_for(user).get('/api/v1/labs/notebooks/share_targets/').data
        assert (str(course.id) in [t['id'] for t in data]) is expected
```

- [ ] **Step 2: Run** — expect the 7 new tests to fail (missing fields/params/actions).

- [ ] **Step 3: Serializers** — in `apps/labs/serializers.py`, replace `NotebookSerializer`/`NotebookListSerializer`:

```python
class NotebookSerializer(serializers.ModelSerializer):
    owner_name = serializers.SerializerMethodField()
    shared_course_title = serializers.CharField(source='shared_course.title',
                                                read_only=True, default='')
    is_owner = serializers.SerializerMethodField()

    class Meta:
        model = Notebook
        fields = [
            'id', 'title', 'description', 'content', 'language', 'environment',
            'visibility', 'shared_course', 'shared_course_title', 'is_owner',
            'tags', 'execution_count', 'last_run_at',
            'owner_name', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'execution_count', 'last_run_at', 'created_at', 'updated_at']

    def get_owner_name(self, obj):
        return obj.owner.get_full_name() or obj.owner.email

    def get_is_owner(self, obj):
        request = self.context.get('request')
        return bool(request and obj.owner_id == request.user.id)

    def validate(self, attrs):
        from .services import user_member_course_ids
        visibility = attrs.get(
            'visibility', self.instance.visibility if self.instance else 'private')
        if visibility == 'course':
            course = attrs.get(
                'shared_course', self.instance.shared_course if self.instance else None)
            if course is None:
                raise serializers.ValidationError(
                    {'shared_course': 'Choose a course to share into.'})
            if course.id not in user_member_course_ids(self.context['request'].user):
                raise serializers.ValidationError(
                    {'shared_course': 'You are not a member of that course.'})
            attrs['shared_course'] = course
        else:
            attrs['shared_course'] = None
        return attrs


class NotebookListSerializer(NotebookSerializer):
    """Lighter list payload — omits cell content."""

    class Meta(NotebookSerializer.Meta):
        fields = [
            'id', 'title', 'description', 'language', 'environment',
            'visibility', 'shared_course', 'shared_course_title', 'is_owner',
            'execution_count', 'last_run_at', 'owner_name', 'updated_at',
        ]
```

- [ ] **Step 4: Views** — in `apps/labs/views.py`:

Imports: add `user_member_course_ids` to the services import; add `Course` is NOT needed (query via ids only — see share_targets below, which imports locally).

Replace `NotebookViewSet.get_queryset`:

```python
    def get_queryset(self):
        user = self.request.user
        qs = Notebook.objects.filter(
            models.Q(owner=user)
            | models.Q(visibility='public')
            | models.Q(visibility='course',
                       shared_course_id__in=user_member_course_ids(user))
        ).distinct()
        if self.request.query_params.get('mine') == '1':
            qs = qs.filter(owner=user)
        if self.request.query_params.get('shared') == '1':
            qs = qs.exclude(owner=user)
        return qs
```

Fix serializer context (sandbox depends on `is_owner`): in `fork`, return
`Response(NotebookSerializer(copy, context=self.get_serializer_context()).data, status=...)`;
in `restore`, return `Response(NotebookSerializer(notebook, context=self.get_serializer_context()).data)`;
in `NotebookTemplateViewSet.use`, return
`Response(NotebookSerializer(notebook, context=self.get_serializer_context()).data, status=...)`.

Add the action (before the version-history section):

```python
    @action(detail=False, methods=['get'])
    def share_targets(self, request):
        """Courses the requester may share a notebook into."""
        from apps.courses.models import Course
        courses = Course.objects.filter(
            id__in=user_member_course_ids(request.user)).order_by('title')
        return Response([{'id': str(c.id), 'title': c.title} for c in courses])
```

- [ ] **Step 5: Run** — `venv/Scripts/python.exe -m pytest tests/test_labs_sharing.py -q` → 11 passed. Then guard: `venv/Scripts/python.exe -m pytest tests/test_labs_versions.py -q` → 15 passed (fork/restore context change must not break them).

- [ ] **Step 6: Commit**

```bash
git add apps/labs/serializers.py apps/labs/views.py tests/test_labs_sharing.py
git commit -m "feat(labs): sharing API - course-scope queryset, validation, ?shared=1, share_targets"
```

---

### Task 3: Comments API

**Files:**
- Modify: `apps/labs/serializers.py` (append comment serializer)
- Modify: `apps/labs/views.py` (append `NotebookCommentViewSet`)
- Modify: `apps/labs/urls.py` (register router)
- Test: `tests/test_labs_comments.py` (new)

**Interfaces:**
- Consumes: `NotebookComment`, `user_can_view_notebook`.
- Produces: `/api/v1/labs/comments/` — `GET ?notebook=<id>` (flat list, viewer-only), `POST {notebook, cell_id, body, parent?}`, `PATCH <id>/ {body}` (author), `POST <id>/resolve/ {resolved: bool}` (owner or thread author, top-level only), `DELETE <id>/` (author/owner/admin). Serializer fields `id, notebook, cell_id, author_name, is_own, body, parent, resolved, created_at, updated_at`.

- [ ] **Step 1: Failing tests** — create `tests/test_labs_comments.py`:

```python
import pytest

from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.courses.models import Course, Enrollment
from apps.labs.models import Notebook, NotebookComment


@pytest.fixture
def owner(db):
    return User.objects.create_user(
        email='cm-owner@passmark.test', password='x', status='active', role='student')


@pytest.fixture
def viewer(db):
    return User.objects.create_user(
        email='cm-viewer@passmark.test', password='x', status='active', role='student')


@pytest.fixture
def outsider(db):
    return User.objects.create_user(
        email='cm-outsider@passmark.test', password='x', status='active', role='student')


@pytest.fixture
def admin(db):
    return User.objects.create_user(
        email='cm-admin@passmark.test', password='x', status='active', role='admin')


@pytest.fixture
def course(db, owner):
    teacher = User.objects.create_user(
        email='cm-teacher@passmark.test', password='x', status='active', role='teacher')
    return Course.objects.create(title='CM C', slug='cm-c', instructor=teacher)


@pytest.fixture
def nb(owner, viewer, course):
    Enrollment.objects.create(student=owner, course=course, status='active')
    Enrollment.objects.create(student=viewer, course=course, status='active')
    return Notebook.objects.create(
        title='CM NB', owner=owner, visibility='course', shared_course=course,
        content={'cells': [{'id': 'c1', 'type': 'code', 'source': 'x=1'}]})


@pytest.fixture
def client_for():
    def make(user):
        c = APIClient()
        c.force_authenticate(user)
        return c
    return make


def _post(c, nb, **kw):
    payload = {'notebook': str(nb.id), 'cell_id': 'c1', 'body': 'hello'}
    payload.update(kw)
    return c.post('/api/v1/labs/comments/', payload, format='json')


def test_viewer_creates_and_lists(viewer, owner, nb, client_for):
    r = _post(client_for(viewer), nb)
    assert r.status_code == 201 and r.data['is_own'] is True
    data = client_for(owner).get(f'/api/v1/labs/comments/?notebook={nb.id}').data
    assert len(data) == 1 and data[0]['author_name']


def test_non_viewer_403_on_list_and_create(outsider, nb, client_for):
    c = client_for(outsider)
    assert c.get(f'/api/v1/labs/comments/?notebook={nb.id}').status_code == 403
    assert _post(c, nb).status_code == 403


def test_list_requires_notebook_param(viewer, client_for):
    assert client_for(viewer).get('/api/v1/labs/comments/').status_code == 400


def test_reply_inherits_cell_and_cannot_nest(viewer, owner, nb, client_for):
    top = _post(client_for(viewer), nb).data
    reply = _post(client_for(owner), nb, parent=top['id'], cell_id='WRONG')
    assert reply.status_code == 201 and reply.data['cell_id'] == 'c1'
    nested = _post(client_for(viewer), nb, parent=reply.data['id'])
    assert nested.status_code == 400


def test_resolve_matrix(viewer, owner, outsider, nb, client_for):
    top = _post(client_for(viewer), nb).data
    url = f"/api/v1/labs/comments/{top['id']}/resolve/"
    assert client_for(owner).post(url, {'resolved': True}, format='json').status_code == 200
    assert client_for(viewer).post(url, {'resolved': False}, format='json').status_code == 200
    # outsider is not even a viewer; a viewer who is neither owner nor author:
    third = User.objects.create_user(
        email='cm-third@passmark.test', password='x', status='active', role='student')
    Enrollment.objects.create(student=third, course=nb.shared_course, status='active')
    assert client_for(third).post(url, {'resolved': True}, format='json').status_code == 403


def test_resolve_rejected_on_reply(viewer, owner, nb, client_for):
    top = _post(client_for(viewer), nb).data
    reply = _post(client_for(owner), nb, parent=top['id']).data
    r = client_for(owner).post(f"/api/v1/labs/comments/{reply['id']}/resolve/",
                               {'resolved': True}, format='json')
    assert r.status_code == 400


def test_edit_author_only(viewer, owner, nb, client_for):
    top = _post(client_for(viewer), nb).data
    url = f"/api/v1/labs/comments/{top['id']}/"
    assert client_for(owner).patch(url, {'body': 'x'}, format='json').status_code == 403
    assert client_for(viewer).patch(url, {'body': 'edited'}, format='json').status_code == 200


def test_delete_matrix_and_cascade(viewer, owner, admin, nb, client_for):
    top = _post(client_for(viewer), nb).data
    _post(client_for(owner), nb, parent=top['id'])
    third = User.objects.create_user(
        email='cm-del3@passmark.test', password='x', status='active', role='student')
    Enrollment.objects.create(student=third, course=nb.shared_course, status='active')
    url = f"/api/v1/labs/comments/{top['id']}/"
    assert client_for(third).delete(url).status_code == 403       # random viewer
    assert client_for(owner).delete(url).status_code == 204       # owner moderates
    assert NotebookComment.objects.count() == 0                   # reply cascaded
```

- [ ] **Step 2: Run** — expect failures (404 route).

- [ ] **Step 3: Serializer** — append to `apps/labs/serializers.py` (import `NotebookComment` at top):

```python
class NotebookCommentSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()
    is_own = serializers.SerializerMethodField()

    class Meta:
        model = NotebookComment
        fields = ['id', 'notebook', 'cell_id', 'author_name', 'is_own', 'body',
                  'parent', 'resolved', 'created_at', 'updated_at']
        read_only_fields = ['id', 'resolved', 'created_at', 'updated_at']
        extra_kwargs = {'cell_id': {'required': False, 'allow_blank': True}}

    def get_author_name(self, obj):
        return obj.author.get_full_name() or obj.author.email

    def get_is_own(self, obj):
        request = self.context.get('request')
        return bool(request and obj.author_id == request.user.id)
```

- [ ] **Step 4: ViewSet** — append to `apps/labs/views.py` (import `NotebookCommentSerializer`, `NotebookComment`, `user_can_view_notebook`; `ValidationError` already imported):

```python
class NotebookCommentViewSet(ModelViewSet):
    """Per-cell comment threads. Read/write gated on notebook viewability."""

    serializer_class = NotebookCommentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = NotebookComment.objects.select_related('author', 'notebook')
        if self.action == 'list':
            nb_id = self.request.query_params.get('notebook')
            if not nb_id:
                raise ValidationError({'notebook': 'This query parameter is required.'})
            notebook = get_object_or_404(Notebook, id=nb_id)
            if not user_can_view_notebook(self.request.user, notebook):
                self.permission_denied(self.request, message='Not a viewer of this notebook.')
            return qs.filter(notebook=notebook)
        return qs

    def perform_create(self, serializer):
        notebook = serializer.validated_data['notebook']
        if not user_can_view_notebook(self.request.user, notebook):
            self.permission_denied(self.request, message='Not a viewer of this notebook.')
        parent = serializer.validated_data.get('parent')
        cell_id = serializer.validated_data.get('cell_id', '')
        if parent is not None:
            if parent.parent_id is not None:
                raise ValidationError({'parent': 'Replies cannot be nested.'})
            if parent.notebook_id != notebook.id:
                raise ValidationError({'parent': 'Reply must target the same notebook.'})
            cell_id = parent.cell_id
        elif not cell_id:
            raise ValidationError({'cell_id': 'Required for top-level comments.'})
        serializer.save(author=self.request.user, cell_id=cell_id)

    def update(self, request, *args, **kwargs):
        comment = self.get_object()
        if comment.author_id != request.user.id:
            self.permission_denied(request, message='You can only edit your own comments.')
        return super().update(request, *args, **kwargs)

    def perform_destroy(self, instance):
        u = self.request.user
        if u.id not in (instance.author_id, instance.notebook.owner_id) \
                and not u.has_role_or_above('admin'):
            self.permission_denied(self.request, message='Not allowed to delete this comment.')
        instance.delete()

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        comment = self.get_object()
        if comment.parent_id is not None:
            raise ValidationError({'detail': 'Resolve applies to top-level comments only.'})
        if request.user.id not in (comment.author_id, comment.notebook.owner_id):
            self.permission_denied(request, message='Only the notebook owner or comment author can resolve.')
        comment.resolved = bool(request.data.get('resolved', True))
        comment.save(update_fields=['resolved', 'updated_at'])
        return Response(self.get_serializer(comment).data)
```

- [ ] **Step 5: Route** — in `apps/labs/urls.py` add `NotebookCommentViewSet` to the views import and register:

```python
router.register(r'labs/comments', NotebookCommentViewSet, basename='lab-comment')
```

- [ ] **Step 6: Run** — comments file 9 passed; then `venv/Scripts/python.exe -m pytest -q` full suite green + `manage.py check` clean.

- [ ] **Step 7: Commit**

```bash
git add apps/labs/serializers.py apps/labs/views.py apps/labs/urls.py tests/test_labs_comments.py
git commit -m "feat(labs): per-cell comment threads API - viewer-gated, one reply level, resolve/moderation"
```

---

### Task 4: UI — Share popover, Shared tab, sandbox mode

**Files:**
- Modify: `static/js/labs/labs-app.js` (state + methods + guards)
- Modify: `templates/labs/index.html` (share popover + chip in notebook toolbar ~line 828; users icon in `.labs-activity`; `shared` rail pane after the history pane; CSS; `?v=24 → ?v=25` on the labs-app script tag)
- Modify: `templates/sw.js` (`passmark-v15` → `v16`)
- Create: `tmp/setup_share_verify.py` (idempotent test-data snippet)
- Create: `labs_sharing_verify.py` (checks 1–5)

**Interfaces:**
- Consumes: Task 2 endpoints; existing `labsApp()` members `nb`, `tab`, `activityClick`, `openLoaded(n)`, `openNotebook(n)`, `save()`, `loadNotebooks()`, `showToast`, `loadVersions()`.
- Produces: `sandbox` (bool), `forkNotebook()`, `loadShared()`, `sharedNbs`, `openShare()/applyShare()`; Task 5 renders inside the same cell templates and reuses `sandbox`.

- [ ] **Step 1: labs-app.js state** (next to the version-history state):

```js
    /* ── sharing (Slice D2) ────────────────────────── */
    sandbox: false,          // true when the open notebook is someone else's share
    shareOpen: false,
    shareScope: 'private',
    shareCourse: '',
    shareTargets: [],
    sharedNbs: [],
    sharedError: false,
```

- [ ] **Step 2: labs-app.js methods** (after `saveVerLabel`):

```js
    /* ── sharing (Slice D2) ────────────────────────── */
    scopeChip() {
      if (!this.nb) return '';
      if (this.nb.visibility === 'public') return '🌍 Public';
      if (this.nb.visibility === 'course')
        return '👥 ' + (this.nb.shared_course_title || 'Course');
      return '🔒 Private';
    },
    async openShare() {
      this.shareScope = this.nb.visibility || 'private';
      this.shareCourse = this.nb.shared_course || '';
      this.shareOpen = true;
      if (!this.shareTargets.length) {
        let res = null;
        try { res = await Auth.apiFetch('/api/v1/labs/notebooks/share_targets/'); } catch {}
        if (res && res.ok) this.shareTargets = await res.json();
      }
    },
    async applyShare() {
      const body = { visibility: this.shareScope };
      if (this.shareScope === 'course') {
        if (!this.shareCourse) { this.showToast('Choose a course first', 'info'); return; }
        body.shared_course = this.shareCourse;
      }
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/`, {
          method: 'PATCH', body: JSON.stringify(body),
        });
      } catch {}
      if (res && res.ok) {
        const d = await res.json();
        this.nb.visibility = d.visibility;
        this.nb.shared_course = d.shared_course;
        this.nb.shared_course_title = d.shared_course_title;
        this.shareOpen = false;
        this.showToast('Sharing updated');
      } else this.showToast('Could not update sharing', 'error');
    },
    async loadShared() {
      this.sharedError = false;
      let res = null;
      try { res = await Auth.apiFetch('/api/v1/labs/notebooks/?shared=1'); } catch {}
      if (res && res.ok) { const d = await res.json(); this.sharedNbs = d.results || d; }
      else { this.sharedNbs = []; this.sharedError = true; }
    },
    get sharedByCourse() {
      const groups = {};
      for (const n of this.sharedNbs.filter(n => n.visibility === 'course')) {
        (groups[n.shared_course_title || 'Course'] ||= []).push(n);
      }
      return groups;
    },
    get sharedPublic() { return this.sharedNbs.filter(n => n.visibility === 'public'); },
    async forkNotebook() {
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/notebooks/${this.nb.id}/fork/`, {
          method: 'POST', body: JSON.stringify({}),
        });
      } catch {}
      if (res && res.ok) {
        this.openLoaded(await res.json());
        await this.loadNotebooks();
        this.showToast('Forked — this copy is yours');
      } else this.showToast('Could not fork notebook', 'error');
    },
```

- [ ] **Step 3: wire the flag + guards**

In `openLoaded(n)` (right after `this.nb = n;`): `this.sandbox = !!(n.id && n.is_owner === false);`
In `openImported(nbObj)` (after `this.nb = {...}`): `this.sandbox = false;`
Top of `save()`: `if (!this.nb || this.sandbox) return;` (replaces `if (!this.nb) return;`).
Top of `loadVersions()`: after the `!this.nb.id` guard add `if (this.sandbox) { this.versions = []; return; }`.
In `activityClick(t)` add: `if (t === 'shared') this.loadShared();` (after the history line).

- [ ] **Step 4: template — toolbar chip/popover/banner** (in the notebook toolbar div at ~line 828, right after the title `<input>`):

```html
            <!-- Sharing scope chip + popover (owner) / sandbox banner + Fork (viewer) -->
            <div x-show="nb.id && !sandbox" x-cloak class="relative"
                 @click.outside="shareOpen = false" @keydown.escape="shareOpen = false">
              <button @click="openShare()" data-share-btn
                      class="flex items-center gap-1 px-2 py-1 rounded-lg border border-border text-xs text-muted hover:text-text hover:border-sky/40 transition-all"
                      :aria-expanded="shareOpen" title="Sharing" aria-label="Sharing">
                <span x-text="scopeChip()"></span>
              </button>
              <div x-show="shareOpen" x-cloak x-transition class="labs-share-pop" data-share-pop>
                <p class="text-xs font-semibold text-text mb-2">Who can see this notebook?</p>
                <label class="labs-share-opt"><input type="radio" value="private" x-model="shareScope"> 🔒 Only me</label>
                <label class="labs-share-opt"><input type="radio" value="course" x-model="shareScope"> 👥 A course I belong to</label>
                <select x-show="shareScope === 'course'" x-cloak x-model="shareCourse"
                        class="w-full mt-1 mb-1 bg-surf2 border border-border rounded-lg px-2 py-1.5 text-xs text-text outline-none" aria-label="Course">
                  <option value="">Choose a course…</option>
                  <template x-for="t in shareTargets" :key="t.id">
                    <option :value="t.id" x-text="t.title"></option>
                  </template>
                </select>
                <label class="labs-share-opt"><input type="radio" value="public" x-model="shareScope"> 🌍 Everyone on this server</label>
                <button @click="applyShare()" data-share-apply
                        class="w-full mt-2 px-3 py-1.5 rounded-lg bg-sky text-white text-xs font-semibold hover:bg-sky/90">Apply</button>
              </div>
            </div>
            <div x-show="sandbox" x-cloak data-sandbox-banner
                 class="flex items-center gap-2 px-2 py-1 rounded-lg border border-amber-400/40 text-xs text-muted">
              <span>👁 Shared notebook — changes won't be saved</span>
              <button @click="forkNotebook()" data-fork-btn
                      class="px-2 py-0.5 rounded-md bg-sky text-white font-semibold hover:bg-sky/90">Fork</button>
            </div>
```

Also: title input gets `:readonly="sandbox"`, env `<select>` gets `:disabled="sandbox"`, and the Save button's outer `<button ...>` gets `x-show="!sandbox"`.

- [ ] **Step 5: template — activity icon + Shared pane**

Activity bar, before the history button:

```html
        <button @click="activityClick('shared')" title="Shared with me" aria-label="Shared with me"
                role="tab" :aria-selected="tab === 'shared'"
                class="labs-act-btn" :class="tab === 'shared' ? 'active' : ''">
          <svg fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7"><path d="M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 00-3-3.87M16 3.13a4 4 0 010 7.75"/></svg>
        </button>
```

Rail pane, after the history pane:

```html
        <!-- Shared with me -->
        <div x-show="tab === 'shared'" x-cloak class="p-3">
          <p x-show="sharedError" class="text-xs text-muted py-2" data-shared-empty>Shared notebooks need a connection.</p>
          <p x-show="!sharedError && !sharedNbs.length" class="text-xs text-muted py-2" data-shared-empty>Nothing shared with you yet.</p>
          <template x-for="(nbs, ctitle) in sharedByCourse" :key="ctitle">
            <div class="mb-2">
              <p class="labs-shared-head" x-text="'👥 ' + ctitle"></p>
              <template x-for="n in nbs" :key="n.id">
                <button class="labs-filerow w-full text-left" @click="openNotebook(n)">
                  <span class="labs-ico-nb">📓</span>
                  <span class="truncate" x-text="n.title"></span>
                  <span class="ml-auto text-[10px] text-muted truncate" x-text="n.owner_name"></span>
                </button>
              </template>
            </div>
          </template>
          <div x-show="sharedPublic.length">
            <p class="labs-shared-head">🌍 Public</p>
            <template x-for="n in sharedPublic" :key="n.id">
              <button class="labs-filerow w-full text-left" @click="openNotebook(n)">
                <span class="labs-ico-nb">📓</span>
                <span class="truncate" x-text="n.title"></span>
                <span class="ml-auto text-[10px] text-muted truncate" x-text="n.owner_name"></span>
              </button>
            </template>
          </div>
        </div>
```

Sandbox note in the History pane — change its first empty-state template to also cover sandbox:

```html
          <template x-if="nb && nb.id && sandbox">
            <p class="text-xs text-muted py-2" data-ver-empty>History is private to the owner.</p>
          </template>
```

(and guard the other two history templates with `&& !sandbox`.)

CSS (next to the version-history block):

```css
/* ── sharing ── */
.labs-share-pop { position:absolute; top:calc(100% + 6px); left:0; z-index:60; width:240px;
  background:var(--t-surface); border:1px solid var(--t-border); border-radius:12px;
  box-shadow:var(--elev-1); padding:10px 12px; }
.labs-share-opt { display:flex; align-items:center; gap:7px; font-size:12px; color:var(--t-text); padding:3px 0; cursor:pointer; }
.labs-shared-head { font-size:11px; font-weight:700; color:var(--t-muted); margin:6px 0 3px; }
```

Cache busts: `labs-app.js' %}?v=24` → `?v=25`; sw.js `passmark-v15` → `passmark-v16`.

- [ ] **Step 6: test-data snippet** — create `tmp/setup_share_verify.py`:

```python
from apps.accounts.models import User
from apps.courses.models import Course, Enrollment

course = Course.objects.get(slug='ai-and-machine-learning-for-beginners')
user, created = User.objects.get_or_create(
    email='vshare@passmark.test', defaults={'role': 'student', 'status': 'active'})
user.set_password('VShare1234!')
user.status = 'active'
user.save()
for email in ('vshare@passmark.test', 'uitest@passmark.test'):
    u = User.objects.get(email=email)
    e, _ = Enrollment.objects.get_or_create(student=u, course=course,
                                            defaults={'status': 'active'})
    if e.status != 'active':
        e.status = 'active'
        e.save(update_fields=['status'])
print('setup ok')
```

Run: `Get-Content tmp/setup_share_verify.py | venv/Scripts/python.exe manage.py shell`

- [ ] **Step 7: verify script (checks 1–5)** — create `labs_sharing_verify.py` (same helpers pattern as `labs_versions_verify.py`: `check/login/api/open_notebook`, plus a `login_as(pg, email, pw)` variant):

```python
"""Playwright verification for labs sharing scopes + cell comments (Slice D2)."""
import os
import sys

from playwright.sync_api import sync_playwright

BASE = os.environ.get('PASSMARK_BASE') or os.environ.get('BASE') or 'http://127.0.0.1:8000'
COURSE_TITLE_FRAGMENT = 'Machine Learning'   # ai-and-machine-learning-for-beginners
PASSED, FAILED = [], []


def check(name, ok):
    (PASSED if ok else FAILED).append(name)
    print(('PASS ' if ok else 'FAIL ') + name)


def login_as(pg, email, pw):
    pg.goto(f'{BASE}/login/')
    pg.fill('input[type="email"]', email)
    pg.fill('input[type="password"]', pw)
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


def goto_labs(pg):
    pg.goto(f'{BASE}/labs/')
    pg.wait_for_selector('.labs-activity', timeout=15000)
    pg.wait_for_timeout(1500)


def open_own_notebook(pg, title):
    goto_labs(pg)
    pg.click(f'.labs-filerow:has-text("{title}")')
    pg.wait_for_timeout(1200)


def main():
    with sync_playwright() as p:
        b = p.chromium.launch()
        owner_ctx = b.new_context(viewport={'width': 1440, 'height': 900})
        viewer_ctx = b.new_context(viewport={'width': 1440, 'height': 900})
        po = owner_ctx.new_page()
        pv = viewer_ctx.new_page()
        login_as(po, 'uitest@passmark.test', 'UiTest1234!')
        login_as(pv, 'vshare@passmark.test', 'VShare1234!')

        goto_labs(po)
        title = 'ShareVerify ' + str(os.getpid())
        made = api(po, 'POST', '/api/v1/labs/notebooks/',
                   {'title': title, 'content': {'cells': [
                       {'id': 's1', 'type': 'code', 'source': 'x = 41'}]},
                    'environment': 'plain'})
        assert made['ok'], made
        nbid = made['data']['id']

        # 1: owner shares to course via the popover; chip updates
        open_own_notebook(po, title)
        po.click('[data-share-btn]')
        po.wait_for_timeout(800)
        po.check('[data-share-pop] input[value="course"]')
        po.select_option('[data-share-pop] select', label=None, index=1)  # first real course
        po.click('[data-share-apply]')
        po.wait_for_timeout(1000)
        check('share popover sets course scope',
              '👥' in po.locator('[data-share-btn]').inner_text())

        # 2: viewer sees it in the Shared tab under the course
        goto_labs(pv)
        pv.click('.labs-act-btn[aria-label="Shared with me"]')
        pv.wait_for_timeout(1200)
        row = pv.locator(f'.labs-filerow:has-text("{title}")')
        check('viewer sees course share in Shared tab', row.count() == 1)

        # 3: opening it is sandbox mode - banner shown, Save hidden
        row.click()
        pv.wait_for_timeout(1500)
        check('sandbox banner + no Save',
              pv.locator('[data-sandbox-banner]').is_visible()
              and pv.locator('button[aria-label="Save notebook"]').count() == 0)

        # 4: fork produces an editable private copy
        pv.click('[data-fork-btn]')
        pv.wait_for_timeout(1800)
        check('fork opens an owned editable copy',
              not pv.locator('[data-sandbox-banner]').is_visible()
              and pv.locator('button[aria-label="Save notebook"]').count() == 1)

        # 5: public scope appears in the viewer's Public section
        api(po, 'PATCH', f'/api/v1/labs/notebooks/{nbid}/', {'visibility': 'public'})
        goto_labs(pv)
        pv.click('.labs-act-btn[aria-label="Shared with me"]')
        pv.wait_for_timeout(1200)
        check('public share listed under Public',
              pv.locator(f'.labs-filerow:has-text("{title}")').count() >= 1)

        api(po, 'DELETE', f'/api/v1/labs/notebooks/{nbid}/')
        b.close()

    print(f'\n{len(PASSED)}/{len(PASSED) + len(FAILED)} checks passed')
    sys.exit(1 if FAILED else 0)


if __name__ == '__main__':
    main()
```

Note on check 1's `select_option(..., index=1)`: index 0 is the "Choose a course…" placeholder. If uitest belongs to several courses, selecting by label fragment is safer:
`po.select_option('[data-share-pop] select', label=re.compile(COURSE_TITLE_FRAGMENT))` is not supported — instead pick the option whose text contains the fragment via `po.evaluate`. Keep `index=1` only if the AI/ML course is uitest's sole membership; otherwise resolve the option value first:

```python
        val = po.eval_on_selector(
            '[data-share-pop] select',
            """(el, frag) => [...el.options].find(o => o.text.includes(frag))?.value || ''""",
            COURSE_TITLE_FRAGMENT)
        po.select_option('[data-share-pop] select', value=val)
```

Use the fragment version.

- [ ] **Step 8: run** — restart the dev server (template edits), run the setup snippet, then:

```powershell
$env:PYTHONIOENCODING='utf-8'; $env:PASSMARK_BASE='http://127.0.0.1:8041'
Get-Content tmp/setup_share_verify.py | venv/Scripts/python.exe manage.py shell
venv/Scripts/python.exe labs_sharing_verify.py
```

Expected: `5/5 checks passed`.

- [ ] **Step 9: Commit**

```bash
git add templates/labs/index.html templates/sw.js static/js/labs/labs-app.js labs_sharing_verify.py tmp/setup_share_verify.py
git commit -m "feat(labs): share popover + scope chip, Shared rail tab, sandbox mode with Fork"
```

---

### Task 5: UI — comment threads

**Files:**
- Modify: `static/js/labs/labs-app.js` (comment state + methods; load hook in `openLoaded`)
- Modify: `templates/labs/index.html` (💬 in the in-cell toolbar ~line 1016 and notebook toolbar; thread modal after the version-preview modal; CSS)
- Modify: `labs_sharing_verify.py` (append checks 6–9)

**Interfaces:**
- Consumes: Task 3 comments API; Task 4 `sandbox`; existing `swalConfirm`, `renderMd` is NOT used (plain text bodies).
- Produces: `[data-cm-modal]`, per-cell `[data-cm-btn]` with `.labs-cm-badge`.

- [ ] **Step 1: labs-app.js state** (next to sharing state):

```js
    /* ── cell comments (Slice D2) ──────────────────── */
    comments: [],
    cmOpen: false,
    cmCellId: null,          // null in "all comments" mode
    cmDraft: '',
    cmReplyTo: null,
    cmReplyDraft: '',
    cmShowResolved: false,
```

- [ ] **Step 2: labs-app.js methods** (after `forkNotebook`):

```js
    /* ── cell comments (Slice D2) ──────────────────── */
    async loadComments() {
      if (!this.nb || !this.nb.id) { this.comments = []; return; }
      let res = null;
      try { res = await Auth.apiFetch(`/api/v1/labs/comments/?notebook=${this.nb.id}`); } catch {}
      this.comments = (res && res.ok) ? await res.json() : [];
    },
    cmTops(cellId) {
      return this.comments.filter(c => !c.parent && (cellId === null || c.cell_id === cellId));
    },
    cmReplies(topId) { return this.comments.filter(c => c.parent === topId); },
    cmCount(cellId) { return this.cmTops(cellId).filter(c => !c.resolved).length; },
    get cmTotal() { return this.cmTops(null).filter(c => !c.resolved).length; },
    cmCellLabel(cellId) {
      const i = this.cells.findIndex(c => c.id === cellId);
      return i >= 0 ? 'Cell ' + (i + 1) : 'removed cell';
    },
    openCellComments(cell) { this.cmCellId = cell.id; this.cmOpen = true; this.cmReplyTo = null; },
    openAllComments() { this.cmCellId = null; this.cmOpen = true; this.cmReplyTo = null; },
    closeComments() { this.cmOpen = false; this.cmDraft = ''; this.cmReplyDraft = ''; this.cmReplyTo = null; },
    async postComment() {
      const body = (this.cmDraft || '').trim();
      if (!body || this.cmCellId === null) return;
      let res = null;
      try {
        res = await Auth.apiFetch('/api/v1/labs/comments/', {
          method: 'POST',
          body: JSON.stringify({ notebook: this.nb.id, cell_id: this.cmCellId, body }),
        });
      } catch {}
      if (res && res.ok) { this.comments.push(await res.json()); this.cmDraft = ''; }
      else this.showToast('Could not post comment', 'error');
    },
    async postReply(top) {
      const body = (this.cmReplyDraft || '').trim();
      if (!body) return;
      let res = null;
      try {
        res = await Auth.apiFetch('/api/v1/labs/comments/', {
          method: 'POST',
          body: JSON.stringify({ notebook: this.nb.id, parent: top.id, body }),
        });
      } catch {}
      if (res && res.ok) { this.comments.push(await res.json()); this.cmReplyDraft = ''; this.cmReplyTo = null; }
      else this.showToast('Could not post reply', 'error');
    },
    async toggleResolve(c) {
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/comments/${c.id}/resolve/`, {
          method: 'POST', body: JSON.stringify({ resolved: !c.resolved }),
        });
      } catch {}
      if (res && res.ok) { const d = await res.json(); c.resolved = d.resolved; }
      else this.showToast('Could not update thread', 'error');
    },
    async deleteComment(c) {
      const ok = await this.swalConfirm({
        title: 'Delete this comment?', text: 'Replies are removed with it.', confirmText: 'Delete',
      });
      if (!ok) return;
      let res = null;
      try {
        res = await Auth.apiFetch(`/api/v1/labs/comments/${c.id}/`, { method: 'DELETE' });
      } catch {}
      if (res && (res.ok || res.status === 204)) {
        this.comments = this.comments.filter(x => x.id !== c.id && x.parent !== c.id);
      } else this.showToast('Could not delete comment', 'error');
    },
```

- [ ] **Step 3: load hook** — in `openLoaded`, after the version lines: `this.comments = []; this.loadComments();` (and the same two statements in `openImported`; `loadComments` no-ops without a server id).

- [ ] **Step 4: template — buttons**

In the in-cell toolbar (after the duplicate `⧉` button):

```html
                    <button @click.stop="openCellComments(cell)" class="labs-tbtn relative" data-cm-btn
                            aria-label="Cell comments" title="Comments">💬<span x-show="cmCount(cell.id)" x-cloak
                            class="labs-cm-badge" x-text="cmCount(cell.id)"></span></button>
```

In the notebook toolbar (after the Save button):

```html
            <button @click="openAllComments()" x-show="nb.id" x-cloak data-cm-all
                    class="relative p-1.5 rounded-lg border border-transparent text-muted hover:text-text hover:border-border/70 transition-all"
                    aria-label="All comments" title="All comments">
              <svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"/></svg>
              <span x-show="cmTotal" x-cloak class="labs-cm-badge" x-text="cmTotal"></span>
            </button>
```

- [ ] **Step 5: template — thread modal** (directly after the version-preview modal's closing `</div>`, inside the Alpine root):

```html
  <!-- Cell comments — per-cell threads or all-comments mode -->
  <div x-show="cmOpen" x-cloak data-cm-modal @keydown.escape.window="closeComments()"
       class="fixed inset-0 z-[486] flex items-center justify-center p-4 bg-black/40" @click.self="closeComments()">
    <div class="labs-verprev">
      <div class="labs-prev-bar">
        <span class="text-base">💬</span>
        <p class="text-sm font-semibold text-text truncate flex-1"
           x-text="cmCellId === null ? 'All comments' : 'Comments — ' + cmCellLabel(cmCellId)"></p>
        <button type="button" @click="closeComments()" class="labs-fr-btn shrink-0" aria-label="Close comments" title="Close">
          <svg class="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2"><path d="M6 6l12 12M18 6L6 18"/></svg>
        </button>
      </div>
      <div class="labs-verprev-body">
        <p x-show="!cmTops(cmCellId).length" class="text-xs text-muted">No comments yet.</p>
        <template x-for="t in cmTops(cmCellId).filter(c => !c.resolved)" :key="t.id">
          <div class="labs-cm-thread">
            <p class="labs-cm-meta">
              <span x-show="cmCellId === null" class="labs-cm-cell" x-text="cmCellLabel(t.cell_id)"></span>
              <strong x-text="t.author_name"></strong>
              <span class="labs-cm-actions">
                <button @click="toggleResolve(t)" title="Resolve thread" aria-label="Resolve thread">✓</button>
                <button x-show="t.is_own || (nb && nb.is_owner !== false)" @click="deleteComment(t)"
                        title="Delete" aria-label="Delete comment">🗑</button>
              </span>
            </p>
            <p class="labs-cm-body" x-text="t.body"></p>
            <template x-for="r in cmReplies(t.id)" :key="r.id">
              <div class="labs-cm-reply">
                <p class="labs-cm-meta"><strong x-text="r.author_name"></strong>
                  <span class="labs-cm-actions">
                    <button x-show="r.is_own || (nb && nb.is_owner !== false)" @click="deleteComment(r)"
                            title="Delete" aria-label="Delete reply">🗑</button>
                  </span></p>
                <p class="labs-cm-body" x-text="r.body"></p>
              </div>
            </template>
            <button x-show="cmReplyTo !== t.id" @click="cmReplyTo = t.id" class="labs-cm-replybtn">Reply</button>
            <div x-show="cmReplyTo === t.id" x-cloak class="flex gap-1 mt-1">
              <input x-model="cmReplyDraft" @keydown.enter.prevent="postReply(t)" data-cm-replyinput
                     class="labs-cm-input" placeholder="Reply…">
              <button @click="postReply(t)" class="labs-cm-send" data-cm-replysend>Send</button>
            </div>
          </div>
        </template>
        <div x-show="cmTops(cmCellId).some(c => c.resolved)" class="mt-2">
          <button @click="cmShowResolved = !cmShowResolved" class="labs-cm-replybtn"
                  x-text="(cmShowResolved ? '▾ ' : '▸ ') + 'Resolved (' + cmTops(cmCellId).filter(c => c.resolved).length + ')'"></button>
          <template x-if="cmShowResolved">
            <div>
              <template x-for="t in cmTops(cmCellId).filter(c => c.resolved)" :key="t.id">
                <div class="labs-cm-thread labs-cm-resolved">
                  <p class="labs-cm-meta"><strong x-text="t.author_name"></strong>
                    <span class="labs-cm-actions"><button @click="toggleResolve(t)" title="Reopen thread" aria-label="Reopen thread">↺</button></span></p>
                  <p class="labs-cm-body" x-text="t.body"></p>
                </div>
              </template>
            </div>
          </template>
        </div>
      </div>
      <div x-show="cmCellId !== null" x-cloak class="labs-cm-composer">
        <input x-model="cmDraft" @keydown.enter.prevent="postComment()" data-cm-input
               class="labs-cm-input" placeholder="Add a comment…">
        <button @click="postComment()" class="labs-cm-send" data-cm-send>Comment</button>
      </div>
    </div>
  </div>
```

- [ ] **Step 6: CSS** (next to the sharing block):

```css
/* ── cell comments ── */
.labs-cm-badge { position:absolute; top:-5px; right:-5px; min-width:14px; height:14px; padding:0 3px;
  border-radius:999px; background:var(--t-primary); color:#fff; font-size:9px; font-weight:700;
  display:flex; align-items:center; justify-content:center; }
.labs-cm-thread { border:1px solid var(--t-border); border-radius:8px; padding:8px 10px; margin-bottom:8px; }
.labs-cm-thread.labs-cm-resolved { opacity:.65; }
.labs-cm-reply { border-left:2px solid var(--t-border); margin:6px 0 0 10px; padding-left:8px; }
.labs-cm-meta { display:flex; align-items:center; gap:6px; font-size:11px; color:var(--t-muted); }
.labs-cm-meta strong { color:var(--t-text); font-weight:600; }
.labs-cm-cell { font-size:10px; font-weight:700; padding:1px 6px; border-radius:999px;
  background:color-mix(in srgb, var(--t-muted) 12%, transparent); }
.labs-cm-actions { margin-left:auto; display:flex; gap:6px; }
.labs-cm-actions button { font-size:12px; color:var(--t-muted); }
.labs-cm-actions button:hover { color:var(--t-text); }
.labs-cm-body { font-size:12.5px; color:var(--t-text); margin-top:2px; white-space:pre-wrap; word-break:break-word; }
.labs-cm-replybtn { font-size:11px; color:var(--t-muted); margin-top:4px; }
.labs-cm-replybtn:hover { color:var(--t-text); }
.labs-cm-composer { flex:none; display:flex; gap:6px; padding:10px 14px; border-top:1px solid var(--t-border); }
.labs-cm-input { flex:1; font-size:12px; padding:6px 9px; border:1px solid var(--t-border);
  border-radius:8px; background:transparent; color:var(--t-text); outline:none; }
.labs-cm-send { font-size:12px; font-weight:600; padding:6px 12px; border-radius:8px;
  background:var(--t-primary); color:#fff; }
```

- [ ] **Step 7: verify checks 6–9** — append to `labs_sharing_verify.py` before the DELETE cleanup. Reuse the SAME course-shared notebook: re-share it first (`api(po, 'PATCH', ..., {'visibility': 'course', 'shared_course': <id from share_targets>})` — fetch `share_targets` via `api(po, 'GET', ...)` and use the entry whose title contains `COURSE_TITLE_FRAGMENT`):

```python
        # re-share to course for the comment flow
        targets = api(po, 'GET', '/api/v1/labs/notebooks/share_targets/')['data']
        cid = next(t['id'] for t in targets if COURSE_TITLE_FRAGMENT in t['title'])
        api(po, 'PATCH', f'/api/v1/labs/notebooks/{nbid}/',
            {'visibility': 'course', 'shared_course': cid})

        # 6: viewer comments on a cell via the modal
        goto_labs(pv)
        pv.click('.labs-act-btn[aria-label="Shared with me"]')
        pv.wait_for_timeout(1200)
        pv.locator(f'.labs-filerow:has-text("{title}")').first.click()
        pv.wait_for_timeout(1500)
        pv.locator('.labs-cell').first.hover()
        pv.locator('[data-cm-btn]').first.click()
        pv.wait_for_timeout(600)
        pv.fill('[data-cm-input]', 'Nice work — check line 1')
        pv.click('[data-cm-send]')
        pv.wait_for_timeout(1000)
        check('viewer posts a cell comment',
              pv.locator('[data-cm-modal] .labs-cm-thread').count() == 1)

        # 7: owner sees the badge and the thread; replies
        open_own_notebook(po, title)
        po.locator('.labs-cell').first.hover()
        check('owner sees unresolved badge', po.locator('.labs-cm-badge').first.inner_text() == '1')
        po.locator('[data-cm-btn]').first.click()
        po.wait_for_timeout(600)
        po.locator('.labs-cm-thread .labs-cm-replybtn', has_text='Reply').first.click()
        po.fill('[data-cm-replyinput]', 'Thanks!')
        po.click('[data-cm-replysend]')
        po.wait_for_timeout(1000)
        check('owner replies in thread', po.locator('.labs-cm-reply').count() == 1)

        # 8: owner resolves - thread collapses out of the unresolved list
        po.locator('.labs-cm-thread button[aria-label="Resolve thread"]').first.click()
        po.wait_for_timeout(800)
        check('resolve collapses the thread',
              po.locator('[data-cm-modal] .labs-cm-thread:not(.labs-cm-resolved)').count() == 0)

        # 9: all-comments mode reachable from the toolbar
        po.keyboard.press('Escape')
        po.wait_for_timeout(400)
        po.click('[data-cm-all]')
        po.wait_for_timeout(600)
        check('all-comments modal opens',
              'All comments' in po.locator('[data-cm-modal] .labs-prev-bar').inner_text())
```

Note: `.labs-cell` is the cell wrapper class used by the notebook cell template — confirm the exact class in `index.html` at implementation time (the in-cell toolbar sits inside `.labs-body`; hovering the gutter row also reveals it via `group-hover/cell`). If `.labs-cell` does not exist, hover `.labs-gutter` instead.

- [ ] **Step 8: run** — restart server, `venv/Scripts/python.exe labs_sharing_verify.py` → `9/9 checks passed`.

- [ ] **Step 9: Commit**

```bash
git add templates/labs/index.html static/js/labs/labs-app.js labs_sharing_verify.py
git commit -m "feat(labs): per-cell comment threads UI - badges, thread modal, reply/resolve/delete"
```

---

### Task 6: Full verification sweep

**Files:** run-only.

- [ ] **Step 1:** `venv/Scripts/python.exe -m pytest -q` (expect 397 + 11 sharing + 9 comments = 417 passed) and `venv/Scripts/python.exe manage.py check`.
- [ ] **Step 2:** labs regressions on a fresh UPPERCASE-path server: `labs_ui_verify.py` 16/16, `labs_kernel_verify.py` 8/8, `labs_uxwins_verify.py` 7/7, `labs_autograder_verify.py` 7/7, `labs_versions_verify.py` 9/9, `labs_sharing_verify.py` 9/9, `page_sweep.py` 24/25 (known pre-existing gamification 403).
- [ ] **Step 3:** `git status --short` clean; fix and commit any regressions in the file that caused them.

---

## Self-Review (done at write time)

- **Spec coverage:** model+helpers §4–5 → Task 1; queryset/serializer/PATCH validation/`?shared=1`/`share_targets` §6 → Task 2; comments API §6 → Task 3; share popover/chip/Shared tab/sandbox §7 → Task 4; comment UI §7 → Task 5; edge cases §8 → Task 1 (null-course fallback test), Task 2 (downgrade clears FK), Task 4 (sandbox history message, `openImported` reset), Task 5 (orphans via `cmCellLabel` → "removed cell"); testing §9 → Tasks 1–5 + Task 6 sweep. Fork-context fix (fork/restore/use now pass serializer context) is required by sandbox and covered by `test_member_can_fork_course_share`.
- **Type consistency:** `user_member_course_ids` (Tasks 1/2), `user_can_view_notebook` (Tasks 1/3), `sandbox`/`forkNotebook`/`openNotebook` (Tasks 4/5), `cmTops/cmReplies/cmCount` used only within Task 5. Data attributes `data-share-btn/pop/apply`, `data-sandbox-banner`, `data-fork-btn`, `data-cm-btn/all/modal/input/send/replyinput/replysend`, `data-shared-empty` match between templates and verify script.
- **Placeholders:** none; the one deliberate implementation-time check (exact cell wrapper class for hover) is flagged with a concrete fallback.
