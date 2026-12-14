# Code Labs — Sharing Scopes + Cell Comments (Slice D, part 2)

**Date:** 2026-07-02
**Status:** Approved for planning
**Predecessors:** Slice D part 1 (notebook version history) shipped and merged to
main earlier today (`2026-07-02-labs-notebook-version-history-design.md`).
This spec covers the rest of Slice D from the labs roadmap: "sharing scopes,
cell comments".

## 1. Goal

Notebooks become shareable and discussable. An owner can share a notebook to
one of their courses (visible to its members) or publicly; viewers open it as
an editable-but-unsaved sandbox and can fork it. Anyone who can view a
notebook can leave per-cell comment threads — the teacher-feedback loop.

## 2. Decisions (settled with the user)

- **Scopes:** `private` / `course` / `public`. Course scope targets ONE
  course per notebook (a shared shelf, not a broadcast system).
- **Course sharing policy:** any member of a course (active/completed
  enrollee, or its teacher/manager) can share into it; ALL members see it.
- **Comments:** anchored per cell id, one reply level (LessonDiscussion
  shape), resolvable. Any viewer can comment.
- **Discovery:** a new "Shared" activity-bar tab with two sections — "My
  courses" (grouped by course) and "Public".
- **Viewer mode:** shared notebooks open as an ephemeral **sandbox** —
  editable and runnable in memory (execution is client-side Pyodide), but
  Save is replaced by Fork and a banner chip says changes won't be saved.
- Assumptions carried: owner moderates (may delete any comment on their
  notebook); no notifications; no live collaboration; version history stays
  owner-only.

## 3. Architecture

Extend in place (rejected: a grants table — future-proofing without a
present need; a generic comments app — one consumer). One permission helper
(`user_can_view_notebook`) is the single source of truth; the queryset, the
comments API, and fork all derive from it. Comments live in their own
router-registered ViewSet (mirroring the existing `lesson-discussions`
endpoint) rather than more nested actions on `NotebookViewSet`.

## 4. Data model (`apps/labs/models.py`, migration 0005)

```python
class Notebook:                      # changes only
    VISIBILITY_CHOICES = [('private', 'Private'), ('course', 'Course'), ('public', 'Public')]
    shared_course = ForeignKey('courses.Course', on_delete=SET_NULL, null=True, blank=True,
                               related_name='shared_notebooks')

class NotebookComment(models.Model):
    id         = UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notebook   = ForeignKey(Notebook, on_delete=CASCADE, related_name='comments')
    cell_id    = CharField(max_length=64)          # anchors to content.cells[].id
    author     = ForeignKey(settings.AUTH_USER_MODEL, on_delete=CASCADE,
                            related_name='lab_comments')
    parent     = ForeignKey('self', on_delete=CASCADE, null=True, blank=True,
                            related_name='replies')   # one level: replies never nest
    body       = TextField()
    resolved   = BooleanField(default=False)        # meaningful on top-level only
    created_at / updated_at

    class Meta:
        ordering = ('created_at',)
        indexes = [models.Index(fields=['notebook', 'cell_id'])]
```

Invariant (enforced in the notebook serializer's `validate`, not the DB):
`visibility == 'course'` ⇔ `shared_course` is set. Setting course scope
requires the owner to be a member of that course; switching away clears the
FK. A comment whose `cell_id` no longer exists in the content is an
"orphan" — kept, shown only in the all-comments view under "removed cell".

## 5. Permissions (single helper in `apps/labs/services.py`)

```python
def user_can_view_notebook(user, notebook) -> bool
```

True when: owner; or `visibility == 'public'`; or `visibility == 'course'`
and the user has an active/completed `Enrollment` in `shared_course` OR
teaches/manages it (reuse the existing course-manager check from the teach
workspace). Derived rules:

| Action | Who |
|---|---|
| See in list / retrieve / fork | any viewer (per helper) |
| Edit, save, delete notebook, change scope | owner (existing checks) |
| Version history | owner only (already shipped, unchanged) |
| Create comment / reply | any viewer |
| Edit own comment body | comment author |
| Resolve / unresolve thread | notebook owner or thread author |
| Delete comment | comment author, notebook owner (moderation), or admin |

## 6. API

**Notebook endpoints (existing viewset):**
- Queryset gains: `Q(visibility='course', shared_course__in=<courses the
  user is a member of>)`. Detail/`fork`/`run` work for course viewers
  automatically.
- List + detail serializers gain `visibility`, `shared_course`,
  `shared_course_title`, `is_owner` (computed vs request user).
- `?shared=1` → viewable notebooks NOT owned by the user (feeds the Shared
  tab; `?mine=1` unchanged).
- PATCH validation: `visibility='course'` requires a `shared_course` from
  the owner's share targets (else 400); other scopes force
  `shared_course=None`. Owner-only via existing `perform_update`.
- `GET /api/v1/labs/notebooks/share_targets/` (detail=False) →
  `[{id, title}]` of courses the requester may share into.

**Comments (`/api/v1/labs/comments/`, new `NotebookCommentViewSet`):**
- `GET ?notebook=<id>` → all comments for a viewable notebook (403 if not a
  viewer, 400 without the param). Flat list; the client groups by `cell_id`
  and nests replies by `parent`.
- `POST {notebook, cell_id, body, parent?}` → viewer-only; replies inherit
  the parent's `cell_id`; replying to a reply is a 400 (one level).
- `PATCH <id>/ {body}` → author only. `POST <id>/resolve/ {resolved: bool}`
  → owner or thread author, top-level comments only (400 on replies).
- `DELETE <id>/` → author, notebook owner, or admin. Deleting a top-level
  comment cascades its replies.
- Serializer fields: `id, notebook, cell_id, author_name, is_own, body,
  parent, resolved, created_at, updated_at`.

## 7. UI (`templates/labs/index.html` + `static/js/labs/labs-app.js`)

- **Share control (owner only):** a Share button in the notebook topbar
  opens a popover: three scope radios; choosing Course reveals a dropdown
  fed by `share_targets`; Apply PATCHes and toasts. A scope chip
  (🔒 Private / 👥 course title / 🌍 Public) sits next to the title.
- **Shared rail tab:** users icon in `.labs-activity` → sections "My
  courses" (grouped by `shared_course_title`) and "Public", rows in the
  existing `.labs-filerow` style, loaded from `?shared=1`. Empty state when
  nothing is shared with you.
- **Sandbox mode:** `openLoaded` sets `sandbox = !nb.is_owner`. In sandbox:
  Save hidden, a banner chip "Shared notebook — changes won't be saved" +
  **Fork** button (existing fork endpoint, then opens the private copy and
  refreshes the rail), rename disabled, version-history tab shows "History
  is private to the owner". Run/edit stay enabled — execution is
  client-side and free.
- **Comments:** on notebook open (any viewer), one `GET comments?notebook=`
  fills a client-side map by `cell_id`. Each cell's toolbar gets a 💬
  button with a count badge (unresolved count); it opens a centered thread
  modal (pattern of the version-preview modal): threads for that cell,
  composer at the bottom, inline reply, ✓ resolve toggle (resolved threads
  collapsed under "Resolved (n)"), delete per rules. A toolbar-level 💬
  opens the same modal in "all comments" mode grouped by cell, including
  orphans labeled "removed cell". Comment markers render in both owner and
  sandbox modes.
- Cache busts: `labs-app.js ?v=25`, sw `CACHE` → `passmark-v16`.
  ⚠️ Restart runserver after template edits.

## 8. Edge cases

- **Offline:** sharing and comments need the server; actions degrade to the
  existing error toasts. The Shared tab shows a "needs a connection" state.
- **Scope downgrade:** making a notebook private again simply removes it
  from others' lists; existing comments are kept (visible again if
  re-shared). Comments are never exposed to non-viewers.
- **Fork:** copies content only — never comments; copy is always private
  with `shared_course=None` (existing fork already forces private).
- **Unsaved/offline notebooks (no server id):** no share button, no
  comments (same guard as version history).
- **Deleted course:** `SET_NULL` leaves `visibility='course'` with a null
  FK — treated as private by the helper (defensive) and shown as Private.

## 9. Testing

- **Pytest (`tests/test_labs_sharing.py`):** visibility matrix (member
  list/retrieve/fork OK; non-member list-absent + retrieve 404; public OK;
  private hidden); share validation (non-member course → 400, scope switch
  clears FK, non-owner PATCH already 403); `share_targets` contents;
  deleted-course fallback. (`tests/test_labs_comments.py`): viewer
  create/list, non-viewer 403, reply inheritance + nested-reply 400,
  resolve matrix, delete matrix (author/owner/admin/other), orphan kept.
- **Playwright (`labs_sharing_verify.py`, two browser contexts —
  uitest student + teacher `aminata.sesay@passmark.test`):** owner shares
  to course via popover → chip updates; second user sees it in Shared tab,
  opens sandbox (banner, no Save), forks → private copy in My notebooks;
  comment round-trip: viewer comments on a cell → badge count on owner's
  side after reload, reply, resolve collapses, owner deletes; public scope
  row appears under "Public".
- **Regressions:** labs_ui/kernel/uxwins/autograder/versions suites +
  page_sweep; full pytest; `manage.py check`.

## 10. Out of scope

- Per-user grants, link-sharing, notifications, live collaboration.
- Comment mentions, rich text (plain text bodies only), reactions.
- Retrofitting `LessonDiscussion` onto a generic comments app.
- Teacher-only student shares (single "shared shelf" policy shipped now).
