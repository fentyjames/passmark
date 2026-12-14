# Bandwidth-Adaptive Delivery — Slice 1 Hardening (Design)

> **Status:** Approved for planning.
> Scope: follow-up fixes deferred from Slice 1's final whole-branch review
> (`docs/superpowers/specs/2026-08-24-bandwidth-adaptive-delivery-slice1-design.md`,
> ledger at the time: `.superpowers/sdd/2026-08-24-bandwidth-adaptive-delivery-slice1/progress.md`,
> since deleted per that plan's completion). None of these are net-new
> features — every item here closes a gap the final review found but the
> controller deliberately did not fix in-line, to avoid scope creep in a
> late merge-gate fix loop. Item 11 from that review (variant URLs bypass
> the site's protected-media redirect) is explicitly **out of scope** here —
> see §7.

---

## 1. Goal

Close six correctness/reliability/UX gaps in the just-shipped video
bandwidth ladder before building Slice 2's new content types on top of it:
tier-resolution never silently prefers "read the transcript" over a
playable video, the Celery pipeline actually retries and recovers from
stuck rows, the two quality selectors agree with each other, the
transcript-fallback UX actually does something, orphaned transcode files
get cleaned up, and the player's touch targets meet WCAG 2.2 AA on mobile.

## 2. Audit findings (drove every decision below)

- `apps/lessons/delivery_policy.py::select_tier()`'s auto-resolution branch
  returns `'text'` whenever a transcript exists and no tier variant is
  ready — even though the caller (both `deliver/` and the JS mirror) always
  has the original video available as a fallback at that point. This is a
  behavior bug in the *shipped* logic, not a caller bug.
- `apps/lessons/views.py::deliver()`'s fallback-to-original branch checks
  `if not lesson.video_file` only — it does not accept `lesson.video_url`
  (an external URL, which is how **every** currently-seeded demo lesson's
  video is stored; see `apps/courses/management/commands/seed_media.py`).
  The JS mirror (`resolveDownloadVideoUrl` in `player.js`) already checks
  both fields correctly. Found while auditing item 11 below; unrelated to
  that item's auth question, folded in here since it's a one-line fix in
  code this bundle already touches.
- `apps/lessons/tasks.py::generate_video_variants_task` transcodes every
  planned tier for a lesson inside one task invocation, in a loop, with
  `max_retries=2` set on the decorator but `self.retry()` never actually
  called anywhere in the body — retries are decorative. `CELERY_TASK_TIME_LIMIT`
  (`config/settings/base.py`, 30 min) is tighter than `VARIANT_TRANSCODE_TIMEOUT`
  (10 min) × up to 4 tiers (40 min worst case), so a long source video can be
  hard-killed mid-task by Celery's own time limit, with no recovery.
- No code anywhere queries for `ContentVariant` rows stuck in `processing`
  past a reasonable timeout. A worker killed mid-transcode (OOM, deploy
  restart) leaves that row permanently unrecoverable without a manual
  admin action.
- `docker-compose.local.yml` already provisions a `celery-beat` service;
  `config/settings/*.py` has zero `CELERY_BEAT_SCHEDULE` entries anywhere in
  the repo. This will be the first real schedule entry, not new
  infrastructure — the container is already there and already started.
- Every task-dispatch call site (`apps/lessons/signals.py`,
  `apps/lessons/admin.py`, `apps/lessons/management/commands/generate_variants.py`)
  calls `generate_video_variants_task.delay(str(lesson.pk))` fire-and-forget
  — none inspect the return value. Safe to change the task's internal
  structure without touching any of these three call sites, as long as the
  name and single-argument signature are preserved.
- `static/js/network_store.js`'s `setManualOverride()`/`setDataSaver()`
  only update local state + `localStorage` — they never dispatch anything,
  so the video player (which listens for the `tier:changed` `CustomEvent`
  on `document`, added in Slice 1 Task 11) never learns about a change made
  via the floating `#al-network-indicator` pill. The reverse direction is
  also missing: the player's own quality menu writes only to its local
  Alpine `currentTier`, never to `AlNetwork.manualOverride`, so a choice
  made in the player doesn't persist into the global preference the pill
  displays.
- `switchTier()`'s `'text'` branch (`player.js`) dispatches
  `this.$dispatch('open-transcript-tab')` — grepped the whole repo, nothing
  listens for this event. `lessonPlayer()`'s tab state (`activeTab`) is
  otherwise only ever set by direct user clicks on tab buttons.
- `ContentVariant.objects...delete()` appears in three places
  (`apps/lessons/signals.py`'s re-plan-on-reupload path, `apps/lessons/admin.py`'s
  "Regenerate video variants" action, `generate_variants.py --force`) and
  none of them delete the underlying `FileField` file — Django has not done
  this automatically since 1.3. No `post_delete` receiver exists on
  `ContentVariant`.
- `templates/lessons/player.html`'s `.vc-btn` rule is `width:32px;
  height:30px` with no `@media` override — shared by every player control,
  including Slice 1's new quality-tier button. `bandwidth_ladder_verify.py`
  check #11 already asserts and documents this failure; fixing it flips
  that check green.
- `apps/lessons/tasks.py` currently imports `subprocess` only indirectly
  through `variants_service.transcode_video_tier`, which raises
  `subprocess.CalledProcessError` (ffmpeg non-zero exit) or
  `subprocess.TimeoutExpired` (the `timeout=settings.VARIANT_TRANSCODE_TIMEOUT`
  passed to `subprocess.run`) — both already distinguishable today without
  new plumbing.
- Tests use `@override_settings(CELERY_TASK_ALWAYS_EAGER=True)`, and Celery's
  eager mode by default re-raises a task's exception synchronously rather
  than truly retrying — `self.retry()` under eager mode raises `Retry`
  immediately unless the task also sets `throw=False` or the test asserts
  around it. The testing plan (§6) accounts for this explicitly.

## 3. Tier-resolution ordering fix

**File:** `apps/lessons/delivery_policy.py`

Current (`select_tier`'s tail, after the `TIER_ORDER` walk finds nothing
available):
```python
    return 'text' if has_transcript else None
```
New:
```python
    return None
```
The explicit-request branch (near the top of the function, `if want ==
'text': return 'text' if has_transcript else fallback(available,
has_transcript)`) is **unchanged** — a user who explicitly picks "Text"
from the quality menu still gets it when a transcript exists, regardless
of whether the original video is playable. Only the *auto-resolution*
fallback (nothing in `available` matches, tier walk exhausted) stops
preferring text over a playable original.

**File:** `static/js/lessons/delivery_policy.js` — identical change,
mirrored in `selectTier()`'s tail (`return hasTranscript ? 'text' :
null;` inside the `fallback()` helper → `return null;`; the explicit
`want === 'text'` branch at the top is unchanged for the same reason).

**File:** `apps/lessons/views.py`, `deliver()` action — the
fallback-to-original branch:
```python
        if tier is None:
            if not lesson.video_file:
                return Response({'detail': 'No video available for this lesson.'},
                                status=status.HTTP_404_NOT_FOUND)
            url = lesson.video_file.url
```
becomes:
```python
        if tier is None:
            if not lesson.video_file and not lesson.video_url:
                return Response({'detail': 'No video available for this lesson.'},
                                status=status.HTTP_404_NOT_FOUND)
            url = lesson.video_url or lesson.video_file.url
```
(`lesson.video_url` is a plain `URLField`, already an absolute/external
URL — no `.url` accessor needed on it, unlike the `FileField`.)

**No signature changes.** `select_tier(available, requested,
has_transcript=False)` keeps its exact interface; every existing caller
(`deliver()`, `resolveDownloadVideoUrl`, `_resolvedTier()`) is unaffected
beyond now receiving `None` in a case that previously received `'text'`,
which each already has correct handling for (fall back to source).

**Test impact:** `tests/test_content_variants.py::test_select_tier` has a
parametrized case `available4-hd-True-text` (auto-request, has_transcript,
nothing available → expects `'text'`) that must change its expected value
to `None`. `test_deliver_text_tier_with_transcript` (if it drives this
through an *auto*-requested tier rather than an explicit `tier=text` query
param) needs the same review — confirm which one it actually exercises
before changing it, since the explicit-request path must keep returning
`'text'`.

## 4. Celery pipeline hardening

**File:** `apps/lessons/tasks.py`

Split the current single "process every pending tier" task into a
lightweight dispatcher plus a per-tier worker task, keeping the
dispatcher's name and signature identical so every existing call site
(`signals.py`, `admin.py`, `generate_variants.py`) needs zero changes:

```python
@shared_task(bind=True)
def generate_video_variants_task(self, lesson_id):
    """Fan out one generate_single_variant_task per pending tier."""
    pending = ContentVariant.objects.filter(
        lesson_id=lesson_id, source_field=ContentVariant.SOURCE_VIDEO,
        status__in=[ContentVariant.STATUS_PENDING, ContentVariant.STATUS_PROCESSING],
    ).values_list('pk', flat=True)
    for variant_id in pending:
        generate_single_variant_task.delay(str(variant_id))
    return {'dispatched': len(pending)}


@shared_task(bind=True, max_retries=2)
def generate_single_variant_task(self, variant_id):
    try:
        variant = ContentVariant.objects.select_related('lesson').get(pk=variant_id)
    except ContentVariant.DoesNotExist:
        logger.warning('generate_single_variant_task: variant %s not found', variant_id)
        return {'error': 'variant not found'}

    lesson = variant.lesson
    if not lesson.video_file:
        variant.status = ContentVariant.STATUS_FAILED
        variant.error = 'source video_file missing'
        variant.save(update_fields=['status', 'error', 'updated_at'])
        return {'error': 'no video_file'}

    src_path = lesson.video_file.path
    variant.status = ContentVariant.STATUS_PROCESSING
    variant.save(update_fields=['status', 'updated_at'])

    try:
        src_hash = vs.hash_file(src_path)
    except Exception as exc:
        variant.status = ContentVariant.STATUS_FAILED
        variant.error = f'source unreadable: {exc}'
        variant.save(update_fields=['status', 'error', 'updated_at'])
        return {'error': 'source unreadable'}

    try:
        with tempfile.TemporaryDirectory() as tmp:
            out_name = f'{lesson.pk}_{variant.tier}.{vs.EXTENSION[variant.tier]}'
            out_path = os.path.join(tmp, out_name)
            vs.transcode_video_tier(src_path, variant.tier, out_path)
            meta = vs.probe(out_path)
            with open(out_path, 'rb') as fh:
                variant.file.save(out_name, File(fh), save=False)
            variant.file_size = os.path.getsize(out_path)
            variant.mime_type = vs.MIME_TYPE[variant.tier]
            variant.width = meta.get('width')
            variant.height = meta.get('height')
            variant.duration_seconds = meta.get('duration')
            variant.bitrate_kbps = meta.get('bitrate_kbps')
            variant.source_hash = src_hash
            variant.status = ContentVariant.STATUS_READY
            variant.error = ''
            variant.generated_at = timezone.now()
            variant.save()
        return {'status': 'ready'}
    except (subprocess.TimeoutExpired, OSError) as exc:
        # Transient — worker resource pressure, disk hiccup, a slow encode
        # that hit the per-tier timeout. Retry with backoff.
        variant.status = ContentVariant.STATUS_PENDING
        variant.error = f'{type(exc).__name__}: {exc}'[:2000]
        variant.save(update_fields=['status', 'error', 'updated_at'])
        raise self.retry(exc=exc, countdown=60 * (self.request.retries + 1))
    except Exception as exc:  # noqa: BLE001 — subprocess.CalledProcessError and
        # anything else unexpected: treat as permanent (corrupt/unsupported
        # source, ffmpeg rejected the input) — no retry.
        variant.status = ContentVariant.STATUS_FAILED
        variant.error = f'{type(exc).__name__}: {exc}'[:2000]
        variant.save(update_fields=['status', 'error', 'updated_at'])
        logger.warning('variant %s tier %s failed: %s', variant.pk, variant.tier, exc)
        return {'status': 'failed'}
```

Each per-tier task computes its own `src_hash` (a full read of the source
file, same as today) rather than sharing one computed by the dispatcher —
duplicated across up to 4 tasks, but hashing is I/O-bound and cheap next to
transcoding, and this keeps the two tasks fully decoupled (no shared state
to pass through Celery's argument-serialization boundary).

`self.retry()` under `CELERY_TASK_ALWAYS_EAGER` (used by tests) raises
`Retry` synchronously by default — the retry path's tests must catch that
explicitly (see §6) rather than expecting the task to silently loop.

**Stale-`processing` sweep** — new Beat-scheduled task in the same file:

```python
@shared_task
def sweep_stale_processing_variants():
    cutoff = timezone.now() - timedelta(seconds=2 * settings.VARIANT_TRANSCODE_TIMEOUT)
    stuck = ContentVariant.objects.filter(
        status=ContentVariant.STATUS_PROCESSING, updated_at__lt=cutoff)
    count = 0
    for variant in stuck:
        variant.status = ContentVariant.STATUS_PENDING
        variant.save(update_fields=['status', 'updated_at'])
        generate_single_variant_task.delay(str(variant.pk))
        count += 1
    return {'requeued': count}
```

**File:** `config/settings/local_server.py` (the only settings module that
already runs a `celery-beat` container) — add:
```python
from celery.schedules import crontab
CELERY_BEAT_SCHEDULE = {
    'sweep-stale-variant-transcodes': {
        'task': 'apps.lessons.tasks.sweep_stale_processing_variants',
        'schedule': crontab(minute='*/20'),
    },
}
```
Not added to `base.py`/`development.py` — this repo has no Beat process
running outside the edge-node deployment, and adding a schedule entry with
no Beat process consuming it would be silent dead configuration, not a
real fix, on every other settings module.

## 5. Quality-selector sync

**File:** `static/js/network_store.js` — `setManualOverride(tier)` and
`setDataSaver(enabled)` currently only mutate local state and
`localStorage`, then call `this._recompute()`. `_recompute()` already
dispatches `tier:changed` when the computed `quality`/`recommendedTier`
actually changes — but a manual override can change `effectiveTier()`'s
*result* without changing `quality`/`recommendedTier` themselves (since
those reflect network conditions, not the override), so no event fires
today for a pill-driven change. Add an explicit dispatch at the end of
both methods:
```javascript
document.dispatchEvent(new CustomEvent('tier:changed', { detail: { tier: this.effectiveTier() } }));
```

**File:** `static/js/lessons/player.js` — `videoCtl()`'s existing
`_onTierChanged` handler (Slice 1 Task 11) already short-circuits unless
`this.currentTier === 'auto'`, so a manual pill override while the player
is itself set to `'auto'` will now correctly re-resolve. Two additions:
1. In `setup()`, seed `currentTier` from the global preference on init —
   right after the existing state initialization, before the `el.src =
   this.mediaSrc()` line: if `window.AlNetwork &&
   window.AlNetwork.manualOverride !== 'auto'`, set `this.currentTier =
   window.AlNetwork.manualOverride` before the first `_resolvedTier()`
   call, so a lesson opened after a pill-driven override respects it
   immediately rather than defaulting to `'auto'`.
2. In `switchTier(tier)`, after `this.currentTier = tier;`, also call
   `window.AlNetwork && window.AlNetwork.setManualOverride(tier)` — so a
   choice made in the *player's* menu now persists into the global
   preference the pill displays, closing the loop in the other direction.
   `setManualOverride` is idempotent (just sets state + fires the event
   above) so this doesn't create an infinite dispatch loop: the player's
   own `_onTierChanged` handler only acts when `currentTier === 'auto'`,
   and `switchTier` always sets a concrete tier first.

## 6. Transcript-fallback listener

**File:** `static/js/lessons/player.js`, `lessonPlayer()`'s `setup()`
(the outer lesson-shell component, not `videoCtl()`) — add:
```javascript
      this._onOpenTranscript = () => { this.activeTab = 'transcript'; };
      window.addEventListener('open-transcript-tab', this._onOpenTranscript);
```
and remove it in the existing SPA lesson-swap cleanup (`_onSwap` or
equivalent teardown in this component), matching the pattern already used
for every other document/window listener in this file.

## 7. Orphaned variant file cleanup

**File:** `apps/lessons/signals.py` — add, alongside the existing
`Lesson` signal receivers:
```python
from django.db.models.signals import post_delete
from django.dispatch import receiver


@receiver(post_delete, sender=ContentVariant)
def _delete_variant_file_on_row_delete(sender, instance, **kwargs):
    if instance.file:
        instance.file.delete(save=False)
```
`ContentVariant` needs importing at the top of `signals.py` for this
receiver — unlike the existing `Lesson` signals (which deliberately use
function-local imports to avoid a circular import with `tasks.py`), this
is safe as a top-level import since `ContentVariant` doesn't import
`signals.py`. Applies uniformly to all three existing delete call sites
(re-upload replanning, admin regenerate action, `--force`) without
touching any of them.

## 8. Touch targets

**File:** `templates/lessons/player.html` — `.vc-btn`'s rule gains a
mobile override:
```css
@media (max-width: 767px) {
  .vc-btn { width: 44px; height: 44px; }
}
```
Desktop sizing (`32×30px`) is unchanged, per the earlier design
conversation's preference to avoid changing desktop visual density. Before
finalizing, the implementation task must manually verify the control bar's
flex layout doesn't wrap or overflow at common mobile widths (375px,
390px, 430px) with every button visible simultaneously (play/pause, skip
×2, volume, speed, audio-toggle, quality, captions, PiP, fullscreen) — if
it does, the fix may need `gap`/`padding` adjustments alongside the size
bump, decided during implementation rather than guessed here.

## 9. Error handling

| Failure | Handling |
|---|---|
| `select_tier` returns `None`, no video at all | Unchanged from Slice 1: `deliver()` 404s; JS callers already treat this correctly. |
| A per-tier transcode times out or hits a transient OS error | Row reset to `pending`, error text recorded, `self.retry()` with linear backoff, up to `max_retries=2`. |
| A per-tier transcode fails permanently (corrupt source, ffmpeg rejects input) | Row marked `failed`, no retry — matches Slice 1's existing behavior for `CalledProcessError`. |
| A worker dies mid-transcode, row stuck in `processing` | Beat sweep (every 20 min) resets to `pending` and re-dispatches after `2×VARIANT_TRANSCODE_TIMEOUT`. |
| `open-transcript-tab` dispatched but the lesson has no transcript tab in its UI (e.g. non-video content types never reach this code path) | Not reachable — `switchTier`'s `'text'` branch is only invoked from `videoCtl()`, which only mounts for video lessons. |
| `ContentVariant.file` already missing on disk when `post_delete` fires (e.g. manually removed) | `FieldFile.delete(save=False)` is a no-op-safe call on Django's default storage backends when the underlying file doesn't exist — no exception. |

## 10. Testing plan

- `tests/test_content_variants.py`:
  - Update `test_select_tier`'s `available4-hd-True-text` case to expect
    `None` instead of `'text'`.
  - Confirm/adjust `test_deliver_text_tier_with_transcript` distinguishes
    explicit (`tier=text` query param, still returns `'text'`) from
    implicit/auto resolution (now falls back to source).
  - New: `test_deliver_falls_back_to_video_url_when_no_variants_ready` —
    a lesson with `video_url` set and no `video_file`, no ready variants,
    confirms `deliver()` returns the `video_url` rather than 404ing.
  - New: task-split tests — `generate_video_variants_task` now only
    dispatches (assert `generate_single_variant_task.delay` called once
    per pending tier, via `monkeypatch`); `generate_single_variant_task`
    gets its own direct tests for the ready/permanent-fail/transient-retry
    paths (retry path: monkeypatch `variants_service.transcode_video_tier`
    to raise `subprocess.TimeoutExpired`, assert the row is reset to
    `pending` and `self.retry` was invoked — under
    `CELERY_TASK_ALWAYS_EAGER`, assert by catching the raised `Retry`
    exception or by monkeypatching `self.retry` itself to a no-op capturing
    call args, whichever proves more stable against Celery's eager-mode
    behavior; decide during implementation).
  - New: `test_sweep_stale_processing_variants_requeues_old_rows` — a
    `ContentVariant` with `status=processing` and a backdated `updated_at`
    (via `.update()` to bypass `auto_now`) gets reset and re-dispatched;
    a *recent* `processing` row is left alone.
  - New: `test_content_variant_file_deleted_on_row_delete` — create a
    variant with a real file (or a `SimpleUploadedFile`/`ContentFile`),
    delete the row, assert `storage.exists(path)` is `False` afterward.
- No new JS test tooling (matches Slice 1's constraint) — the
  quality-selector sync (§5) and transcript-tab listener (§6) get manual
  verification via `bandwidth_ladder_verify.py` additions:
  - New check: set `Alpine.store('network').setManualOverride('sd')` via
    the pill, confirm the player's quality badge updates to reflect it
    without a page reload.
  - New check: force `switchTier('text')` on a lesson with no ready
    variants and a transcript, confirm the transcript tab actually becomes
    active (not just that a toast appeared, which Slice 1's suite already
    covers).
  - Existing check #11 (`.vc-btn` 44px) should now PASS — this is the one
    check in the whole suite expected to flip from FAIL to PASS as a
    direct result of this plan; if it doesn't, that's a real regression to
    investigate, not something to loosen.
- Full regression: bare `pytest -q`, `manage.py check`, `page_sweep.py`,
  `i18n_verify.py`, `guardian_verify.py`, `bandwidth_ladder_verify.py` (now
  expected 22/22, not 21/22) — same convention as Slice 1's Task 15.

## 11. Documentation plan

- `docs/adaptive_delivery.md` — update the "Known issues found during
  Slice 1 verification" section: remove the `.vc-btn` touch-target entry
  (fixed here) or mark it resolved with a pointer to this plan; update §5
  (tier-resolution) to describe the corrected text-vs-source ordering;
  update §4 (Celery pipeline) to describe the per-tier task split, the
  retry policy, and the new Beat sweep.

## 12. Out of scope

- **Item 11 from Slice 1's final review** (variant/deliver URLs bypass the
  site's protected-media redirect) — explicitly descoped during this
  design conversation. Investigating it surfaced that the app has no
  existing solved pattern for authenticating native `<video>`/`<audio>`
  element requests (the existing `stream_video` action, which claims
  `X-Accel-Redirect` support, is dead code called from nowhere in the
  repo) — this is a real, separate design question about the app's auth
  model (signed/expiring URLs vs. also issuing a session cookie at login),
  not a copy-paste fix, and deserves its own dedicated design.
- Slice 2's actual new scope (audio/PDF/PPTX variant generation, the
  reconnect-upgrade consent prompt, a real pre-download size-selection
  dialog, simulated 2G/3G Playwright throttle matrix, tier-selection
  analytics) — this plan is hardening only.
- No change to `AlOffline`'s heterogeneous string/numeric lesson-id keying
  (noted in Slice 1's round-2 fix re-review as a sibling issue at other
  call sites) — the one call site Slice 1 actually depended on was already
  fixed there; normalizing the whole `AlOffline` module's key handling is
  a separate, self-contained cleanup, not bundled here since it touches
  unrelated download/delete/progress-merge code paths this plan doesn't
  otherwise need to open.

## Self-Review

- **Spec coverage:** every one of the 6 in-scope items (6, 7, 8, 9, 10, 12
  from the original numbered list) has its own section with exact
  file/code changes. Item 11 and the two other out-of-scope items are
  explicitly named with reasoning, not silently dropped.
- **Placeholder scan:** no TBD/TODO — the one genuinely open
  implementation-time decision (§10's retry-assertion strategy under
  Celery eager mode, §8's flex-layout adjustment if 44px causes wrapping)
  is flagged as a decision for the implementer to make and justify, not a
  gap in this design.
- **Consistency:** `generate_video_variants_task(lesson_id)`'s signature is
  preserved exactly for all three existing call sites; `select_tier`'s
  signature is unchanged; no interface any other part of the codebase
  depends on changes shape, only behavior in the specific cases described.
