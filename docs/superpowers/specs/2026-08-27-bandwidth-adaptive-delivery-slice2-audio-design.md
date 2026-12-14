# Bandwidth-Adaptive Delivery — Slice 2: Audio Variant Generation (Design)

> **Status:** Approved for planning.
> Scope: the first of Slice 2's independent sub-projects (per
> `bandwidth_adaptive_delivery_slice1.md`'s roadmap note: "audio/PDF/PPTX
> variant generation, the reconnect-upgrade consent prompt, a real
> pre-download size-selection dialog, simulated-2G/3G Playwright throttle
> matrix, tier-selection analytics"). Deliberately scoped to standalone
> audio lessons (`Lesson.content_type == 'audio'`, the `audio_file` field)
> only — PDF and PPTX/slides variant generation are separate sub-projects
> with their own tiering strategies (compression/rasterization and
> image-resolution ladders respectively, not a bitrate ladder), each to be
> spec'd and built on its own once this one ships. The reconnect-upgrade
> prompt, pre-download dialog, throttle matrix, and analytics items are
> unrelated to this sub-project and remain untouched here.
>
> Builds directly on Slice 1 (`docs/superpowers/specs/2026-08-24-bandwidth-adaptive-delivery-slice1-design.md`)
> and its hardening pass (`docs/superpowers/specs/2026-08-25-bandwidth-adaptive-delivery-slice1-hardening-design.md`,
> shipped 2026-08-27, `faf96c7`..`c6f5e85`) — this sub-project depends on
> the hardening pass's Celery retry/Beat-sweep/orphaned-file-cleanup work
> already being generic across `ContentVariant` rows regardless of
> `source_field`, which it is (verified below).

---

## 1. Goal

Extend the bandwidth-adaptive ladder Slice 1 built for video to standalone
audio lessons: a lesson whose `content_type == 'audio'` (its own `audio_file`
field — distinct from a *video* lesson's audio-only fallback tier, which
already exists and is unaffected by this work) gets multiple bitrate
variants generated, and the player's existing quality selector + adaptive
delivery + offline-download logic all apply to it, exactly as they already
do for video.

**Why now:** per the mission's low-bandwidth goal, this is the highest-value
remaining gap in the ladder — video already adapts; every standalone audio
lesson today streams/downloads at its original upload bitrate regardless of
network conditions.

## 2. Current state (audit)

- `ContentVariant.SOURCE_FIELD_CHOICES` has exactly one entry:
  `SOURCE_VIDEO = 'video_file'`. The model, migrations, and every query
  site already parameterize on `source_field` — no schema change is needed
  to add a second source, per the original design's own intent (Slice 1's
  memory note: "the architecture — `source_field`/`TIER_CHOICES` — is
  designed to extend without a model rewrite").
- `apps/lessons/tasks.py` (post-hardening) already separates *dispatch*
  (`generate_video_variants_task`, fans out one
  `generate_single_variant_task.delay()` per pending/processing row) from
  *work* (`generate_single_variant_task`, does one tier). Neither function
  branches on `source_field` today — the per-tier worker always calls
  `vs.transcode_video_tier()`/reads `vs.EXTENSION`/`vs.MIME_TYPE` (video-only
  dicts) unconditionally.
- `sweep_stale_processing_variants()` (Beat) and the `post_delete` orphaned-file
  signal both query/act on `ContentVariant` with no `source_field` filter at
  all — both already work correctly for any future source, no changes needed.
- `apps/lessons/signals.py::_plan_variants_on_video_change` is a `post_save`
  receiver keyed specifically to `Lesson.video_file` changes; there is no
  equivalent for `audio_file`.
- `apps/lessons/views.py::deliver()`'s `tier is None` fallback branch
  (Slice 1 hardening's Task 1 fix) checks `lesson.video_file`/`lesson.video_url`
  only — an audio-source lesson with no ready variants would 404 instead of
  falling back to `lesson.audio_file`.
- `templates/lessons/_media_stage.html`'s `videoCtl()` Alpine component
  (`#vc-shell`) already renders for `content_type === 'audio'` lessons —
  the audio-face UI (`vc-audio-face`, 🎵 icon) already branches on it. The
  only gate keeping the quality-selector `<div class="vc-quality">` off
  audio lessons is its own `x-show="lesson.content_type === 'video'"`.
  `mediaSrc()` currently returns `L.audio_file` directly for
  `content_type === 'audio'` with no tier resolution involved.
- `variants_service.py` has one audio-encode code path today
  (`transcode_video_tier()`'s `tier == ContentVariant.TIER_AUDIO` branch,
  `-vn -c:a aac -b:a {AUDIO_BITRATE}` where `AUDIO_BITRATE = '96k'`) — used
  only to strip video and keep audio from a *video* source. This is a
  different operation from transcoding a standalone audio file to a lower
  bitrate (no `-vn` needed, source has no video stream to begin with; the
  target bitrates differ — see §4), so it needs its own function, not reuse
  of this one.
- No test fixture exists for a standalone audio lesson (`video_lesson` is
  the only lesson fixture in `tests/test_content_variants.py`). A sample
  audio asset already exists on disk:
  `media/lesson_audio/history-of-computing.m4a` (real seeded content,
  ffprobe-valid, small enough for fast test runs — same role `SAMPLE_VIDEO`
  plays for the video tests).

## 3. Data model

Add one choice, no migration-breaking change:

```python
class ContentVariant(models.Model):
    SOURCE_VIDEO = 'video_file'
    SOURCE_AUDIO = 'audio_file'
    SOURCE_FIELD_CHOICES = [
        (SOURCE_VIDEO, 'Video'),
        (SOURCE_AUDIO, 'Audio'),
    ]
```

`TIER_CHOICES` (`hd`/`sd`/`low`/`audio`) is **unchanged** — no new tier
constant. For an audio-source variant, `hd`/`sd`/`low` mean audio bitrate
levels (192k/128k/64k AAC), not resolutions. The `audio` tier is never used
for `source_field == SOURCE_AUDIO` rows — it exists specifically to mean
"video stripped to audio-only," a concept that doesn't apply when the
source is already audio. `planned_audio_tiers()` (§4) never plans it.

This requires a migration (new choice value on an existing `CharField` with
`choices=`) — Django migrations track `choices` only informationally
(no DB constraint from `choices` alone on SQLite/Postgres here), so this is
a no-op migration for schema purposes but still generated via
`makemigrations` per this repo's convention of never hand-skipping a
migration for a model field change.

## 4. `variants_service.py` — new audio transcode function

```python
AUDIO_TIER_BITRATE = {
    ContentVariant.TIER_HD: '192k',
    ContentVariant.TIER_SD: '128k',
    ContentVariant.TIER_LOW: '64k',
}


def planned_audio_tiers(info: dict) -> list:
    """Which tiers to generate for a probed standalone-audio source: every
    tier whose target bitrate is <= the source's probed bitrate (never
    upscale — mirrors planned_tiers()'s video logic exactly). If bitrate is
    unknown, plan every tier — a per-tier failure gets recorded rather than
    silently skipped, same convention as planned_tiers()."""
    bitrate_kbps = info.get('bitrate_kbps')
    return [tier for tier, kbps in
            {ContentVariant.TIER_HD: 192, ContentVariant.TIER_SD: 128,
             ContentVariant.TIER_LOW: 64}.items()
            if bitrate_kbps is None or kbps <= bitrate_kbps]


def transcode_audio_tier(src_path: str, tier: str, out_path: str) -> None:
    """Shell out to ffmpeg to produce a standalone-audio variant. Same
    failure contract as transcode_video_tier(): raises FileNotFoundError /
    subprocess.CalledProcessError / subprocess.TimeoutExpired, caller
    decides transient-vs-permanent handling (tasks.py, unchanged from the
    hardening pass)."""
    if not settings.FFMPEG_BIN:
        raise FileNotFoundError('ffmpeg not configured (FFMPEG_BIN)')
    cmd = [settings.FFMPEG_BIN, '-y', '-i', src_path,
           '-c:a', 'aac', '-b:a', AUDIO_TIER_BITRATE[tier], out_path]
    subprocess.run(cmd, check=True, timeout=settings.VARIANT_TRANSCODE_TIMEOUT,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
```

`EXTENSION`/`MIME_TYPE` dicts gain the same 3 tier keys mapped to
`'m4a'`/`'audio/mp4'` (identical values to the existing `TIER_AUDIO` entry
— all AAC/m4a output either way).

`probe()` is reused unchanged — it already returns `bitrate_kbps` from
ffprobe's container-level `format.bit_rate`, which is exactly as valid for
an audio-only file as a video file's overall bitrate.

## 5. Celery pipeline — branch on `source_field`, don't duplicate tasks

`generate_single_variant_task` (the per-tier worker) gets one new branch,
right where it currently calls `vs.transcode_video_tier()` unconditionally:

```python
if variant.source_field == ContentVariant.SOURCE_AUDIO:
    vs.transcode_audio_tier(src_path, variant.tier, out_path)
else:
    vs.transcode_video_tier(src_path, variant.tier, out_path)
```

`src_path` resolution also branches (`lesson.video_file.path` vs
`lesson.audio_file.path`), and the `if not lesson.video_file:` guard
earlier in the function becomes source-field-aware the same way. Everything
else in the function — the `processing`→`ready`/`failed` state machine, the
transient/permanent exception split, retry-with-backoff, `source_hash`,
`generated_at` — is completely unchanged and applies identically.

**Why not a parallel `generate_single_audio_variant_task`:** the hardening
pass's `sweep_stale_processing_variants()` and the `post_delete`
orphaned-file signal both already operate on any `ContentVariant` row with
no `source_field` filter — duplicating the task would still get that
infrastructure for free, but would duplicate the state-machine/retry logic
itself for no benefit, and risk the two copies drifting out of sync over
time (exactly the kind of duplication Slice 1's hardening pass just spent
effort consolidating away from, in the dispatcher/worker split).

`generate_video_variants_task` (the dispatcher) is renamed nowhere and
changes nowhere — it already just fans out `ContentVariant` rows by
`lesson_id` and `status`, with no `source_field` filter, so it dispatches
audio rows exactly as it does video rows today. (Its name stays
video-specific for now since every existing call site already names it
that way — `signals.py`, `admin.py`, `generate_variants.py` — and renaming
it is a larger, unrelated refactor. A doc comment above it will note it now
also dispatches audio-source rows.)

## 6. Trigger — new `post_save` signal for `audio_file`

`apps/lessons/signals.py` gains `_plan_variants_on_audio_change`, structured
identically to `_plan_variants_on_video_change` (stash-old-value via a
paired `pre_save` receiver, compare on `post_save`, skip unrelated saves,
plan `ContentVariant` rows via `vs.planned_audio_tiers(vs.probe(...))`,
dispatch `generate_video_variants_task.delay()`). Both receivers coexist on
the same `Lesson` model without conflict — each keys off a different file
field and a different stashed-value attribute name
(`_old_audio_file` vs `_old_video_file`), and Django dispatches every
matching receiver for a signal, not just the first.

## 7. API — `deliver()`'s fallback branch

Extend the `tier is None` branch (Slice 1 hardening's Task 1 fix) to also
accept an audio source:

```python
if tier is None:
    if lesson.video_file or lesson.video_url:
        url = lesson.video_url or lesson.video_file.url
        file_size = lesson.video_file.size if lesson.video_file else None
    elif lesson.audio_file:
        url = lesson.audio_file.url
        file_size = lesson.audio_file.size
    else:
        return Response({'detail': 'No media available for this lesson.'},
                        status=status.HTTP_404_NOT_FOUND)
    tier = 'source'
```

The ready-variant branch (`else:` — `lesson.content_variants.filter(tier=tier,
status=READY).first()`) needs a `source_field` filter added
(`source_field=SOURCE_AUDIO if lesson.content_type == 'audio' else SOURCE_VIDEO`)
— not a behavior change today (a lesson's `content_type` already gates
which file field is populated, so only one `source_field`'s rows exist per
lesson in practice), but it removes a latent ambiguity now that a second
`source_field` genuinely exists, and costs nothing.

`static/js/lessons/delivery_policy.js`'s `selectTier()` mirror needs no
change — it already operates on a bare `availableTiers` list with no
concept of `source_field`; the *server* is the one deciding which
`ContentVariant` rows are visible to a given lesson via `variants/`, so the
client never sees tiers from the "wrong" source.

## 8. Client UI

`templates/lessons/_media_stage.html`: the quality-selector `<div>`'s
`x-show` gate changes from `lesson.content_type === 'video'` to
`lesson.content_type === 'video' || lesson.content_type === 'audio'`. No
other template change — the same dropdown, same `switchTier(opt)` calls,
same `['auto','hd','sd','low','audio','text']` option list (the `'audio'`
menu *option* stripping video-to-audio-only is meaningless for an
already-audio lesson but harmless to leave selectable — see §9 below for
why it's not worth hiding).

`static/js/lessons/player.js`: `mediaSrc()`'s `content_type === 'audio'`
branch currently returns `L.audio_file` directly; this becomes the same
kind of initial-fallback-then-`switchTier`-driven-swap pattern video
already uses — no code change needed there specifically (mediaSrc() is
only ever the *initial* `el.src`, exactly as it is for video today, and
`switchTier()` already handles the tier-resolved swap for any content type
once the quality menu can call it). `_resolvedTier()`/`availableTierSet()`/
`displayTier()` are all already source-field-agnostic (they read
`this.variants`, populated by `loadVariants()` hitting `variants/`, which
is itself already source-field-agnostic per §7).

## 9. Deliberately not handled here (YAGNI, not oversight)

- **Hiding the `'audio'` tier option from the quality menu for audio
  lessons.** Selecting it for an audio-source lesson would resolve via the
  existing cascade to `'source'` (since no `tier='audio'` row is ever
  planned for `SOURCE_AUDIO`) — a harmless no-op, not a broken state.
  Conditionally filtering the option list adds template complexity for a
  cosmetic edge case; revisit only if real usage shows it's confusing.
- **A distinct "no audio ladder" empty state.** The existing "Audio not yet
  uploaded" empty state (`_media_stage.html`) is unaffected and unchanged.
- **PDF and PPTX/slides variants.** Separate sub-projects, per this doc's
  header.

## 10. Testing plan

`tests/test_content_variants.py` gains an `audio_lesson` fixture
(identical shape to `video_lesson`, `content_type='audio'`) and a
`SAMPLE_AUDIO = settings.BASE_DIR / 'media' / 'lesson_audio' / 'history-of-computing.m4a'`
constant, mirroring `SAMPLE_VIDEO`'s existing pattern exactly. Coverage,
matching the existing video test shapes one-for-one:

- `planned_audio_tiers()`: never-upscale behavior (parametrized, mirrors
  the existing `planned_tiers()` test), unknown-bitrate plans-everything.
- `transcode_audio_tier()` (`@requires_ffmpeg`): produces a valid m4a at
  roughly the target bitrate, probeable.
- `_plan_variants_on_audio_change` signal: uploading `audio_file` to an
  `audio_lesson` plans the right `ContentVariant` rows and dispatches the
  task; an unrelated save (title edit) does not re-plan; re-saving the
  same file does not re-plan (mirrors the video signal's existing tests).
- `generate_single_variant_task` with an audio-source variant: reaches
  `STATUS_READY`, produces a real file, `source_hash` set (reuses the
  existing task tests' shape, parametrized or duplicated across
  `source_field`).
- `deliver()` fallback: an `audio_lesson` with no ready variants falls back
  to `lesson.audio_file` with `tier: 'source'` (mirrors
  `test_deliver_falls_back_to_original_file_when_no_variants_ready`).
- `deliver()` ready-variant path: requesting a tier that has a ready
  `SOURCE_AUDIO` variant returns that variant's file, not a same-tier
  `SOURCE_VIDEO` row from a different lesson (regression guard for the
  §7 `source_field` filter).

No new live-verification script — `bandwidth_ladder_verify.py`'s existing
Playwright checks are structured around the video-lesson fixture lesson;
extending it to a second seeded audio lesson is worth doing but is a
verify-script task for the implementation plan to schedule, not a design
decision.

## 11. Documentation

`docs/adaptive_delivery.md` gains: a new row in §2's tier table clarifying
hd/sd/low's dual meaning (resolution for video, bitrate for audio); §3's
model section notes the second `source_field`; §4's Celery pipeline section
notes the `source_field` branch in `generate_single_variant_task`; §6's API
table notes `deliver()`'s fallback now covers `audio_file` too.

## Self-review

**Placeholder scan:** no TBD/TODO — the two implementation-time judgment
calls (exact bitrate numbers, mirroring the never-upscale planning
function's shape) are both resolved with concrete values/code above, not
left open.

**Consistency:** `SOURCE_AUDIO`/`TIER_HD`/`TIER_SD`/`TIER_LOW` reuse
existing constants with a reinterpreted meaning per `source_field`,
documented in both §3 and the new docs section — no naming collision, no
new tier constant introduced. `generate_single_variant_task`'s signature is
unchanged (`(self, variant_id)`); `generate_video_variants_task`'s
signature and every existing call site are unchanged.

**Scope:** this spec covers audio-source variant generation only, matching
its header's explicit boundary — PDF/PPTX/slides, the reconnect prompt, the
pre-download dialog, the throttle matrix, and analytics are all out of
scope here by design, each planned as its own future sub-project.
