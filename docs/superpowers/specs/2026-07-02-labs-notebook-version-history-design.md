# Code Labs — Notebook Version History (Slice D, part 1)

**Date:** 2026-07-02
**Status:** Approved for planning
**Predecessors:** Slice A (kernel hardening/offline), Slice B (UX quick wins),
Slice C (autograder) — all shipped. Version history is the first Slice D item
(`2026-06-26-labs-kernel-hardening-offline-design.md` §out-of-scope).

## 1. Goal

Users can see past versions of a lab notebook and restore any of them. Versions
are captured automatically on every save — students get protection without
doing anything — and restore is always previewable and always undoable.

## 2. Decisions (settled with the user)

- **Capture:** automatic on every successful save (server-side). No manual
  "save version" button; users may *label* an existing version instead.
- **Restore:** preview first (read-only), then restore. The current saved
  state is auto-snapshotted before restore, so restore is undoable.
- **Retention:** the 30 newest unlabeled versions are kept; labeled versions
  are never pruned.
- **Diff:** compact change-summary badges per version (`+added ~edited
  −removed` vs its predecessor), computed server-side once at capture time.
  The preview highlights cells that differ from the *current editor state*
  ("what changes if I restore"). No line-level text diff (out of scope).

## 3. Architecture

Server-side snapshots mirroring the proven `PresentationVersion` pattern
(`apps/presentations`): a snapshot row per saved state, list/one/label/restore
actions folded into the existing `NotebookViewSet`, pruning at write time.
Capture lives in `perform_create`/`perform_update`, so **every** save path is
versioned (Save button, `.ipynb` import overwrite, any future autosave) with
no extra client request.

Rejected alternatives: client-side IndexedDB history (per-device, lost on
cache clear / shared school computers); delta storage (replay chains and a
diff dependency to save kilobytes — snapshots are small text-only JSON).

## 4. Data model (`apps/labs/models.py`, one new migration)

```python
class NotebookVersion(models.Model):
    id          = UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notebook    = ForeignKey(Notebook, on_delete=CASCADE, related_name='versions')
    content     = JSONField(default=dict)   # same shape as Notebook.content
    title       = CharField(max_length=255) # notebook title at snapshot time
    environment = CharField(max_length=20)
    label       = CharField(max_length=120, blank=True, default='')
    summary     = JSONField(default=dict)   # {"added": n, "edited": n, "removed": n}
    created_at  = DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [models.Index(fields=['notebook', '-created_at'])]
```

A version **is a saved state**: it stores the content as it was after that
save (not the pre-save state). After a normal save the newest version equals
the notebook's current saved content. (The one exception is right after a
restore, where the newest row is the pre-restore safety snapshot — the
restored content already exists as an older row, so no post-restore snapshot
is taken.)

### Capture rules (service helper `snapshot_notebook(notebook)` in `apps/labs/`)

1. Skip if `notebook.content` equals the newest version's `content` (dedupe —
   title-only or metadata-only saves don't create versions).
2. Compute `summary` vs the newest version by cell id: ids present only in the
   new content → `added`; only in the old → `removed`; same id, different
   `source`/`type`/`checkpoint` → `edited`. First version: `{"added": N}`.
3. Create the row, then prune: delete unlabeled versions beyond the 30 newest
   (labeled rows are excluded from both the count and the deletion).

Called from `perform_create` (initial state, so "restore to original" always
works) and `perform_update` (after `serializer.save()`), and by `restore`
(safety snapshot, step 5 below).

## 5. API (actions on the existing `NotebookViewSet`)

All owner-only. The viewset's queryset includes other users' *public*
notebooks, so each action explicitly checks `notebook.owner == request.user`
(403 otherwise) — history stays private even on public notebooks.

| Endpoint | Method | Behavior |
|---|---|---|
| `/api/v1/labs/notebooks/<id>/versions/` | GET | List, newest first — metadata only (`id, label, summary, title, environment, cell_count, created_at`), **no content** |
| `/api/v1/labs/notebooks/<id>/versions/<vid>/` | GET | One version including full `content` (feeds the preview) |
| `/api/v1/labs/notebooks/<id>/versions/<vid>/label/` | POST | `{label}` sets/renames (truncated to 120); empty string clears it (row becomes prunable again). 404 for a vid not belonging to this notebook |
| `/api/v1/labs/notebooks/<id>/restore/` | POST | `{version_id}`: snapshot current saved state (dedupe applies) → write the version's `content`/`title`/`environment` onto the notebook → return full `NotebookSerializer` payload |

`cell_count` is computed in the serializer from `content` (`len(cells)`), not
stored. Restore of a missing/foreign `version_id` → 404.

Implementation notes: nested routes use `url_path='versions/(?P<vid>[^/]+)'`
etc. on `@action` (regex url_path, established DRF usage). New
`NotebookVersionSerializer` (list) with `content` added by the detail action.

## 6. UI (`templates/labs/index.html` + `static/js/labs/labs-app.js`)

- **History rail panel:** new clock icon in the JupyterLab-style activity bar
  (`.labs-activity`), opening a `history` rail tab scoped to the open
  notebook. Each row: relative time (+ absolute on hover), label with inline
  ✎ edit (Enter saves, Esc cancels), badge chips rendered from `summary`
  (`+2 ~3 −1`; zero-count chips hidden), newest row marked "Current".
- **Preview modal:** clicking a row fetches the version detail and opens a
  read-only modal (same pattern as the existing dataset-preview modal):
  cells rendered as static source blocks (markdown cells rendered), cells
  whose id/source differ from the **current editor state** get a highlight
  border — "this is what changes if you restore".
- **Restore:** button in the modal → `swalConfirm`; if `dirty` is true the
  confirm text warns that *unsaved* edits will be lost (the safety snapshot
  only protects the last saved state). On success the response feeds the
  existing `openLoaded()` keyed-remount path, toast "Restored — previous
  state saved to history".
- **Refresh:** after a successful `save()`, the panel reloads its list if it
  is the active rail tab.
- Cache busts: `labs-app.js ?v` bump, sw `CACHE` → `passmark-v15`.
  ⚠️ Restart runserver after template edits (dev server caches templates).

## 7. Edge cases

- **Offline / unsaved notebook:** version endpoints need the server (saves
  already do). If offline, or the open notebook has no server id (offline
  `.ipynb` import), the history tab shows a "Version history needs a
  connection / a saved notebook" empty state. No service-worker involvement.
- **Outputs:** never versioned — the server has never stored cell outputs,
  and versions inherit that (`content` is source-only + checkpoint defs).
- **Checkpoints (autograder):** part of `content`, so restore also restores
  checkpoint definitions; `edited` detection includes checkpoint changes.
- **Fork/template copies:** get their own initial version via
  `perform_create`; history does not follow a fork.
- **Deleted notebook:** CASCADE removes its versions.

## 8. Testing

- **Pytest (`tests/test_labs_versions.py`):** capture on create + update;
  dedupe (content-identical and title-only saves add no version); summary
  math (added/edited/removed incl. checkpoint edits); prune keeps 30 newest
  unlabeled and never prunes labeled; label set + clear (clear → prunable);
  restore writes content/title/environment, returns notebook payload, and
  creates the safety snapshot; owner-only: non-owner gets 403 on all four
  endpoints for a *public* notebook; 404s for foreign `vid`/`version_id`.
- **Playwright one-off (`labs_versions_verify.py`, scratchpad-style at repo
  root like the other labs suites):** save twice → history lists both with
  badges; preview modal renders + highlights a changed cell; restore
  round-trips (old content back in editor, new version row appears); label
  survives reload; offline/unsaved empty state.
- **Regressions:** labs_ui 16, labs_kernel 8, labs_uxwins 7,
  labs_autograder 7, page_sweep; `manage.py check`.

## 9. Out of scope (later Slice D/E work)

- Line-level text diff / compare-two-versions picker.
- Sharing scopes, cell comments (rest of Slice D); teacher visibility into
  student history; learning paths, search (Slice E).
- Autosave (timed background saves) — capture is ready for it if added later.
