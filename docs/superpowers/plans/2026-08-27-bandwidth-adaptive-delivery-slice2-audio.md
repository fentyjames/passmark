# Bandwidth-Adaptive Delivery — Slice 2: Audio Variant Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the bandwidth-adaptive video ladder to standalone audio lessons (`Lesson.content_type == 'audio'`, the `audio_file` field) — multiple bitrate variants get generated, and the player's existing quality selector, delivery API, and offline-download logic all apply to audio lessons exactly as they already do for video.

**Architecture:** No new models, no new Celery tasks, no new API endpoints. `ContentVariant` gets a second `source_field` value (`audio_file`); `variants_service.py` gets an audio-specific probe/transcode pair; `tasks.py`'s existing per-tier worker branches on `source_field` instead of duplicating; `signals.py` gets a second `post_save` receiver mirroring the video one; `views.py`'s `deliver()` fallback and ready-variant lookup both become source-field-aware; the player template's quality-selector gate widens by one content type.

**Tech Stack:** Django 5 / DRF / Celery / Alpine.js / ffmpeg. Same stack as Slice 1 and its hardening pass, no additions.

**Spec:** `docs/superpowers/specs/2026-08-27-bandwidth-adaptive-delivery-slice2-audio-design.md`

## Global Constraints

- No new Python or JS dependencies.
- Never use DRF's `?format=` query param for content negotiation — always `Accept: application/json` (unaffected by this plan, listed for completeness).
- No new user-facing copy is added by this plan, so gettext (`{% trans %}`) has no live task here.
- `@override_settings(CELERY_TASK_ALWAYS_EAGER=True)` per-test, not a global fixture — matches every existing test in `tests/test_content_variants.py`.
- Tests append to `tests/test_content_variants.py` via Edit, never overwrite — the file is shared, scattered-import convention (imports added right before first use, not consolidated at the top), matching its existing style exactly.
- Direct-to-`main` commits, no worktree/branch — this repo's established convention for this whole feature area, already consented to by the user across Slice 1 and its hardening pass.
- Restart the dev server after any template edit; use `venv/Scripts/python.exe`, not a bare `python`.
- This plan requires one Django migration (Task 1) — `ContentVariant.SOURCE_FIELD_CHOICES` gains a second choice value, which `makemigrations` detects as a field-state change even though neither SQLite nor this project's Postgres config enforces `choices` as a DB-level constraint.
- **Correction from the spec:** the spec's §2 audit named `media/lesson_audio/history-of-computing.m4a` as the test sample audio asset. Verified via `ffprobe` while writing this plan: that file actually contains a real 432×756 h264 **video** stream alongside its AAC audio (a video clip mislabeled with an `.m4a` extension, not genuine audio-only content) — using it would silently test the audio pipeline against a video-bearing container. Its sibling `media/lesson_audio/history-of-computing.wav` (single `pcm_s16le` stream, no video, 20s, 352kbps) is genuinely audio-only and is used as `SAMPLE_AUDIO` throughout this plan instead. This finding also motivated adding `-vn` to `transcode_audio_tier`'s ffmpeg command (Task 2) as a defensive measure — real-world audio uploads can carry an embedded video/cover-art stream, exactly as this repo's own sample data demonstrates.

---

### Task 1: Data model — `SOURCE_AUDIO` choice + migration + test fixtures

**Files:**
- Modify: `apps/lessons/models.py:265-268`
- Create: `apps/lessons/migrations/0009_*.py` (name assigned by `makemigrations`)
- Test: `tests/test_content_variants.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `ContentVariant.SOURCE_AUDIO = 'audio_file'` — consumed by every later task in this plan (`variants_service.py`, `tasks.py`, `signals.py`, `views.py`). `audio_lesson` pytest fixture and `SAMPLE_AUDIO` path constant — consumed by every test-writing task below.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_content_variants.py`, immediately after `test_content_variant_unique_per_lesson_source_tier` (currently ending around line 39, right before `test_content_variant_file_deleted_from_storage_on_row_delete`):

```python
def test_content_variant_source_audio_choice_exists():
    assert ContentVariant.SOURCE_AUDIO == 'audio_file'
    assert (ContentVariant.SOURCE_AUDIO, 'Audio') in ContentVariant.SOURCE_FIELD_CHOICES


def test_content_variant_unique_constraint_scoped_per_source_field(video_lesson):
    # A lesson could in principle hold rows for both source fields (even
    # though content_type exclusivity means this never happens in practice
    # today) — the unique constraint is (lesson, source_field, tier), not
    # (lesson, tier), so this must not raise.
    ContentVariant.objects.create(
        lesson=video_lesson, source_field=ContentVariant.SOURCE_VIDEO,
        tier=ContentVariant.TIER_SD)
    ContentVariant.objects.create(
        lesson=video_lesson, source_field=ContentVariant.SOURCE_AUDIO,
        tier=ContentVariant.TIER_SD)
    assert video_lesson.content_variants.count() == 2
```

Also add the `audio_lesson` fixture and `SAMPLE_AUDIO` constant. Add the fixture immediately after `video_lesson` (currently lines 11-22):

```python
@pytest.fixture
def audio_lesson(db):
    teacher = User.objects.create_user(
        email='ladder.audio.teacher@passmark.test', password='x', role='teacher',
        first_name='Ladder', last_name='AudioTeacher')
    course = Course.objects.create(
        title='Bandwidth Audio 101', slug='bandwidth-audio-101',
        description='A course about the audio content ladder.', instructor=teacher)
    module = Module.objects.create(course=course, title='M1', order=1)
    return Lesson.objects.create(
        module=module, title='Intro Audio', slug='intro-audio',
        content_type='audio', order=1)
```

Add `SAMPLE_AUDIO` immediately after the existing `SAMPLE_VIDEO` constant (currently line 64):

```python
SAMPLE_AUDIO = settings.BASE_DIR / 'media' / 'lesson_audio' / 'history-of-computing.wav'
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "source_audio_choice or unique_constraint_scoped_per_source_field"`
Expected: both FAIL — `ContentVariant.SOURCE_AUDIO` doesn't exist yet (`AttributeError`).

- [ ] **Step 3: Add the `SOURCE_AUDIO` choice**

In `apps/lessons/models.py`, change (currently lines 265-268):
```python
    SOURCE_VIDEO = 'video_file'
    SOURCE_FIELD_CHOICES = [
        (SOURCE_VIDEO, 'Video'),
    ]
```
to:
```python
    SOURCE_VIDEO = 'video_file'
    SOURCE_AUDIO = 'audio_file'
    SOURCE_FIELD_CHOICES = [
        (SOURCE_VIDEO, 'Video'),
        (SOURCE_AUDIO, 'Audio'),
    ]
```

- [ ] **Step 4: Generate the migration**

Run: `venv/Scripts/python.exe manage.py makemigrations lessons`
Expected: a new migration file created (e.g. `apps/lessons/migrations/0009_alter_contentvariant_source_field.py`), containing an `AlterField` on `ContentVariant.source_field` reflecting the new `choices=`.

- [ ] **Step 5: Apply the migration and run tests to verify they pass**

Run: `venv/Scripts/python.exe manage.py migrate lessons`
Expected: migration applies cleanly, no errors.

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "source_audio_choice or unique_constraint_scoped_per_source_field"`
Expected: both PASS.

- [ ] **Step 6: Run the full `test_content_variants.py` file**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v`
Expected: all PASS (no regressions in the existing 49 tests).

- [ ] **Step 7: Commit**

```bash
git add apps/lessons/models.py apps/lessons/migrations/ tests/test_content_variants.py
git commit -m "feat(lessons): add SOURCE_AUDIO ContentVariant source field for standalone audio lessons"
```

---

### Task 2: `variants_service.py` — audio probe/transcode pair

**Files:**
- Modify: `apps/lessons/variants_service.py`
- Test: `tests/test_content_variants.py`

**Interfaces:**
- Consumes: `ContentVariant.SOURCE_AUDIO`, `ContentVariant.TIER_HD/SD/LOW` (Task 1).
- Produces: `planned_audio_tiers(info: dict) -> list` and `transcode_audio_tier(src_path: str, tier: str, out_path: str) -> None` — both consumed by Task 3 (`tasks.py`) and Task 4 (`signals.py`). `AUDIO_EXTENSION`/`AUDIO_MIME_TYPE` dicts, keyed by tier — consumed by Task 3. These are **separate dicts from `EXTENSION`/`MIME_TYPE`**, not merged into them: `EXTENSION[TIER_HD]` already means `'mp4'` for video; audio's `TIER_HD` needs to mean `'m4a'` — the same tier constant means a different output format depending on `source_field`, so one shared dict can't hold both without a key collision. `AUDIO_TIER_BITRATE` dict, keyed by tier — internal to this module, not consumed elsewhere.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_content_variants.py`, immediately after `test_planned_tiers_unknown_height_tries_all` (currently ending around line 104, right before `test_transcode_video_tier_produces_smaller_file`):

```python
def test_planned_audio_tiers_skips_upscaling():
    tiers = vs.planned_audio_tiers({'bitrate_kbps': 128})
    assert ContentVariant.TIER_HD not in tiers   # 192k > 128k source
    assert ContentVariant.TIER_SD in tiers        # 128k == 128k source
    assert ContentVariant.TIER_LOW in tiers       # 64k < 128k source


def test_planned_audio_tiers_unknown_bitrate_tries_all():
    tiers = vs.planned_audio_tiers({'bitrate_kbps': None})
    assert set(tiers) == {ContentVariant.TIER_HD, ContentVariant.TIER_SD, ContentVariant.TIER_LOW}


def test_planned_audio_tiers_never_includes_audio_tier():
    # The 'audio' tier means "video stripped to audio-only" — meaningless
    # for a source that's already audio-only, so it must never appear here
    # regardless of bitrate.
    tiers = vs.planned_audio_tiers({'bitrate_kbps': 1_000_000})
    assert ContentVariant.TIER_AUDIO not in tiers
```

Append immediately after `test_transcode_video_tier_missing_ffmpeg_raises` (currently ending around line 121, right before the `# Task 3: post_save signal` comment block):

```python
@requires_ffmpeg
def test_probe_reads_real_audio():
    assert SAMPLE_AUDIO.exists(), f'missing sample audio: {SAMPLE_AUDIO}'
    info = vs.probe(str(SAMPLE_AUDIO))
    assert info['has_audio'] is True
    assert info['width'] is None and info['height'] is None
    assert info['bitrate_kbps'] and info['bitrate_kbps'] > 0


@requires_ffmpeg
def test_transcode_audio_tier_produces_smaller_file(tmp_path):
    out = tmp_path / 'sd.m4a'
    vs.transcode_audio_tier(str(SAMPLE_AUDIO), ContentVariant.TIER_SD, str(out))
    assert out.exists() and out.stat().st_size > 0
    info = vs.probe(str(out))
    assert info['has_audio'] is True
    assert info['width'] is None  # -vn strips any video stream from the source


def test_transcode_audio_tier_missing_ffmpeg_raises(tmp_path, settings):
    settings.FFMPEG_BIN = ''
    out = tmp_path / 'x.m4a'
    with pytest.raises(FileNotFoundError):
        vs.transcode_audio_tier(str(SAMPLE_AUDIO), ContentVariant.TIER_SD, str(out))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "planned_audio_tiers or probe_reads_real_audio or transcode_audio_tier"`
Expected: all FAIL — `vs.planned_audio_tiers`/`vs.transcode_audio_tier` don't exist yet (`AttributeError`).

- [ ] **Step 3: Add the audio functions and dicts to `variants_service.py`**

Change the top-of-file constants block (currently lines 13-26) from:
```python
TIER_SPECS = {
    ContentVariant.TIER_HD:  {'height': 720, 'video_bitrate': '2500k', 'audio_bitrate': '128k'},
    ContentVariant.TIER_SD:  {'height': 480, 'video_bitrate': '1200k', 'audio_bitrate': '128k'},
    ContentVariant.TIER_LOW: {'height': 360, 'video_bitrate': '600k',  'audio_bitrate': '96k'},
}
AUDIO_BITRATE = '96k'
EXTENSION = {
    ContentVariant.TIER_HD: 'mp4', ContentVariant.TIER_SD: 'mp4',
    ContentVariant.TIER_LOW: 'mp4', ContentVariant.TIER_AUDIO: 'm4a',
}
MIME_TYPE = {
    ContentVariant.TIER_HD: 'video/mp4', ContentVariant.TIER_SD: 'video/mp4',
    ContentVariant.TIER_LOW: 'video/mp4', ContentVariant.TIER_AUDIO: 'audio/mp4',
}
```
to:
```python
TIER_SPECS = {
    ContentVariant.TIER_HD:  {'height': 720, 'video_bitrate': '2500k', 'audio_bitrate': '128k'},
    ContentVariant.TIER_SD:  {'height': 480, 'video_bitrate': '1200k', 'audio_bitrate': '128k'},
    ContentVariant.TIER_LOW: {'height': 360, 'video_bitrate': '600k',  'audio_bitrate': '96k'},
}
AUDIO_BITRATE = '96k'
EXTENSION = {
    ContentVariant.TIER_HD: 'mp4', ContentVariant.TIER_SD: 'mp4',
    ContentVariant.TIER_LOW: 'mp4', ContentVariant.TIER_AUDIO: 'm4a',
}
MIME_TYPE = {
    ContentVariant.TIER_HD: 'video/mp4', ContentVariant.TIER_SD: 'video/mp4',
    ContentVariant.TIER_LOW: 'video/mp4', ContentVariant.TIER_AUDIO: 'audio/mp4',
}

# Standalone-audio-lesson tiers: hd/sd/low are reinterpreted as bitrate
# levels (not resolutions) for this source_field — see
# docs/superpowers/specs/2026-08-27-bandwidth-adaptive-delivery-slice2-audio-design.md §3.
# Separate dicts from EXTENSION/MIME_TYPE above: the same tier constant
# means a different output format depending on source_field, so one
# shared dict keyed only by tier can't hold both meanings.
AUDIO_TIER_BITRATE = {
    ContentVariant.TIER_HD: '192k',
    ContentVariant.TIER_SD: '128k',
    ContentVariant.TIER_LOW: '64k',
}
AUDIO_EXTENSION = {
    ContentVariant.TIER_HD: 'm4a', ContentVariant.TIER_SD: 'm4a', ContentVariant.TIER_LOW: 'm4a',
}
AUDIO_MIME_TYPE = {
    ContentVariant.TIER_HD: 'audio/mp4', ContentVariant.TIER_SD: 'audio/mp4', ContentVariant.TIER_LOW: 'audio/mp4',
}
```

Append at the end of the file, after `transcode_video_tier`:
```python


def planned_audio_tiers(info: dict) -> list:
    """Which tiers to generate for a probed standalone-audio source: every
    tier whose target bitrate is <= the source's probed bitrate (never
    upscale — mirrors planned_tiers()'s video logic exactly). If bitrate is
    unknown, plan every tier — a per-tier failure gets recorded rather than
    silently skipped, same convention as planned_tiers(). Never includes
    TIER_AUDIO — that tier means "video stripped to audio-only," which
    doesn't apply when the source is already audio-only."""
    bitrate_kbps = info.get('bitrate_kbps')
    target_kbps = {ContentVariant.TIER_HD: 192, ContentVariant.TIER_SD: 128,
                   ContentVariant.TIER_LOW: 64}
    return [tier for tier, kbps in target_kbps.items()
            if bitrate_kbps is None or kbps <= bitrate_kbps]


def transcode_audio_tier(src_path: str, tier: str, out_path: str) -> None:
    """Shell out to ffmpeg to produce a standalone-audio variant at `tier`'s
    target bitrate. Same failure contract as transcode_video_tier(): raises
    FileNotFoundError / subprocess.CalledProcessError / TimeoutExpired,
    caller decides transient-vs-permanent handling. -vn strips any video
    stream the source might carry (real-world audio uploads can include an
    embedded video/cover-art track — see this plan's Global Constraints)."""
    if not settings.FFMPEG_BIN:
        raise FileNotFoundError('ffmpeg not configured (FFMPEG_BIN)')
    cmd = [settings.FFMPEG_BIN, '-y', '-i', src_path, '-vn',
           '-c:a', 'aac', '-b:a', AUDIO_TIER_BITRATE[tier], out_path]
    subprocess.run(cmd, check=True, timeout=settings.VARIANT_TRANSCODE_TIMEOUT,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "planned_audio_tiers or probe_reads_real_audio or transcode_audio_tier"`
Expected: all PASS.

- [ ] **Step 5: Run the full `test_content_variants.py` file**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/variants_service.py tests/test_content_variants.py
git commit -m "feat(lessons): add audio-lesson tier planning + ffmpeg transcode functions"
```

---

### Task 3: `tasks.py` — branch `generate_single_variant_task` on `source_field`

**Files:**
- Modify: `apps/lessons/tasks.py:32-105`
- Test: `tests/test_content_variants.py`

**Interfaces:**
- Consumes: `vs.transcode_audio_tier`, `vs.AUDIO_EXTENSION`, `vs.AUDIO_MIME_TYPE` (Task 2).
- Produces: `generate_single_variant_task(self, variant_id)` — **signature unchanged**. Now handles both `source_field` values. No other task in this plan consumes this change directly, but Task 4's signal dispatches to it (via the unchanged `generate_video_variants_task` dispatcher) and depends on it working for audio rows.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_content_variants.py`, immediately after `test_generate_video_variants_task_missing_ffmpeg_marks_failed` (currently ending around line 187, right before the `# Slice 1 Hardening: per-tier task split + retry semantics` comment block):

```python
@requires_ffmpeg
@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
def test_generate_single_variant_task_handles_audio_source(audio_lesson):
    with open(SAMPLE_AUDIO, 'rb') as fh:
        audio_lesson.audio_file.save('history.wav', File(fh), save=False)
    audio_lesson.save(update_fields=['audio_file'])
    variant = ContentVariant.objects.create(
        lesson=audio_lesson, source_field=ContentVariant.SOURCE_AUDIO,
        tier=ContentVariant.TIER_SD, status=ContentVariant.STATUS_PENDING)

    from apps.lessons.tasks import generate_single_variant_task
    result = generate_single_variant_task(str(variant.pk))
    assert result == {'status': 'ready'}
    variant.refresh_from_db()
    assert variant.status == ContentVariant.STATUS_READY
    assert variant.file
    assert variant.file.name.endswith('.m4a')
    assert variant.mime_type == 'audio/mp4'
    assert variant.source_hash


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
def test_generate_single_variant_task_audio_source_missing_file_marks_failed(audio_lesson):
    variant = ContentVariant.objects.create(
        lesson=audio_lesson, source_field=ContentVariant.SOURCE_AUDIO,
        tier=ContentVariant.TIER_SD, status=ContentVariant.STATUS_PENDING)

    from apps.lessons.tasks import generate_single_variant_task
    result = generate_single_variant_task(str(variant.pk))
    assert result == {'error': 'no source file'}
    variant.refresh_from_db()
    assert variant.status == ContentVariant.STATUS_FAILED
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "generate_single_variant_task_handles_audio_source or generate_single_variant_task_audio_source_missing_file"`
Expected: `test_generate_single_variant_task_handles_audio_source` FAILs (current code always reads `lesson.video_file`, which is empty for an audio lesson, so it 404s the "missing source" path instead of transcoding). `test_generate_single_variant_task_audio_source_missing_file_marks_failed` FAILs on the exact error string (`'no video_file'` instead of `'no source file'`).

- [ ] **Step 3: Update `generate_single_variant_task` in `apps/lessons/tasks.py`**

Change (currently lines 32-77):
```python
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
```
to:
```python
@shared_task(bind=True, max_retries=2)
def generate_single_variant_task(self, variant_id):
    try:
        variant = ContentVariant.objects.select_related('lesson').get(pk=variant_id)
    except ContentVariant.DoesNotExist:
        logger.warning('generate_single_variant_task: variant %s not found', variant_id)
        return {'error': 'variant not found'}

    lesson = variant.lesson
    is_audio_source = variant.source_field == ContentVariant.SOURCE_AUDIO
    source_field_obj = lesson.audio_file if is_audio_source else lesson.video_file
    if not source_field_obj:
        variant.status = ContentVariant.STATUS_FAILED
        variant.error = 'source file missing'
        variant.save(update_fields=['status', 'error', 'updated_at'])
        return {'error': 'no source file'}

    src_path = source_field_obj.path
    variant.status = ContentVariant.STATUS_PROCESSING
    variant.save(update_fields=['status', 'updated_at'])

    try:
        src_hash = vs.hash_file(src_path)
    except Exception as exc:
        variant.status = ContentVariant.STATUS_FAILED
        variant.error = f'source unreadable: {exc}'
        variant.save(update_fields=['status', 'error', 'updated_at'])
        return {'error': 'source unreadable'}

    extension = vs.AUDIO_EXTENSION if is_audio_source else vs.EXTENSION
    mime_type = vs.AUDIO_MIME_TYPE if is_audio_source else vs.MIME_TYPE
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out_name = f'{lesson.pk}_{variant.tier}.{extension[variant.tier]}'
            out_path = os.path.join(tmp, out_name)
            if is_audio_source:
                vs.transcode_audio_tier(src_path, variant.tier, out_path)
            else:
                vs.transcode_video_tier(src_path, variant.tier, out_path)
            meta = vs.probe(out_path)
            with open(out_path, 'rb') as fh:
                variant.file.save(out_name, File(fh), save=False)
            variant.file_size = os.path.getsize(out_path)
            variant.mime_type = mime_type[variant.tier]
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
```
The four `except` blocks below this (`FileNotFoundError`, `(subprocess.TimeoutExpired, OSError)`, `Exception`) are unchanged — they already operate generically on `variant`/`exc`, with no video-specific assumptions.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "generate_single_variant_task_handles_audio_source or generate_single_variant_task_audio_source_missing_file"`
Expected: both PASS.

- [ ] **Step 5: Run the full `test_content_variants.py` file**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v`
Expected: all PASS — in particular, confirm every existing video-source task test (`test_generate_single_variant_task_marks_ready`, the permanent/transient-failure tests, `test_generate_video_variants_task_missing_ffmpeg_marks_failed`) still passes, since `is_audio_source` is `False` for every `ContentVariant.SOURCE_VIDEO` row and the video branch's behavior is unchanged.

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/tasks.py tests/test_content_variants.py
git commit -m "feat(lessons): branch generate_single_variant_task on source_field for audio variants"
```

---

### Task 4: `signals.py` — `post_save` signal for `audio_file`

**Files:**
- Modify: `apps/lessons/signals.py`
- Test: `tests/test_content_variants.py`

**Interfaces:**
- Consumes: `vs.planned_audio_tiers` (Task 2), `generate_video_variants_task` (unchanged dispatcher).
- Produces: nothing consumed by any other task in this plan — a `post_save` receiver is invisible to callers, fires automatically whenever a `Lesson.audio_file` genuinely changes.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_content_variants.py`, immediately after `test_unrelated_save_does_not_replan` (currently ending around line 151, right before the `# Task 4: generate_video_variants_task` comment block):

```python
def test_setting_audio_file_plans_pending_variants(audio_lesson, monkeypatch):
    monkeypatch.setattr(
        'apps.lessons.tasks.generate_video_variants_task.delay', lambda *a, **k: None)
    with open(SAMPLE_AUDIO, 'rb') as fh:
        audio_lesson.audio_file.save('history.wav', File(fh), save=True)
    variants = list(audio_lesson.content_variants.all())
    assert variants, 'signal should have planned at least one pending row'
    for v in variants:
        assert v.source_field == ContentVariant.SOURCE_AUDIO
        assert v.status == ContentVariant.STATUS_PENDING


def test_unrelated_audio_lesson_save_does_not_replan(audio_lesson, monkeypatch):
    monkeypatch.setattr(
        'apps.lessons.tasks.generate_video_variants_task.delay', lambda *a, **k: None)
    with open(SAMPLE_AUDIO, 'rb') as fh:
        audio_lesson.audio_file.save('history.wav', File(fh), save=True)
    before = list(audio_lesson.content_variants.values_list('id', flat=True))
    audio_lesson.title = 'Intro Audio (updated)'
    audio_lesson.save()
    after = list(audio_lesson.content_variants.values_list('id', flat=True))
    assert before == after
```

(These use the real `SAMPLE_AUDIO` file, not a fake byte blob like `test_setting_video_file_plans_pending_variants` does — `history-of-computing.wav` is small and genuinely `ffprobe`-valid, so this exercises the real `vs.probe()`/`vs.planned_audio_tiers()` path rather than only the "ffprobe failed, zero rows planned" path.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "setting_audio_file_plans_pending_variants or unrelated_audio_lesson_save"`
Expected: both FAIL — `content_variants` stays empty after setting `audio_file` (no signal exists yet to plan rows).

- [ ] **Step 3: Add the signal receivers to `apps/lessons/signals.py`**

Append at the end of the file, after `_delete_variant_file_on_row_delete` (currently ending at line 77):

```python


@receiver(pre_save, sender=Lesson)
def _stash_old_audio_file(sender, instance, **kwargs):
    if not instance.pk:
        instance._old_audio_file = None
        return
    try:
        instance._old_audio_file = (
            Lesson.objects.filter(pk=instance.pk)
            .values_list('audio_file', flat=True).first())
    except Exception:
        instance._old_audio_file = None


@receiver(post_save, sender=Lesson)
def _plan_variants_on_audio_change(sender, instance, created, **kwargs):
    new_name = instance.audio_file.name if instance.audio_file else ''
    old_name = getattr(instance, '_old_audio_file', None)
    if not new_name:
        return
    if not created and old_name == new_name:
        return  # unrelated save (title edit etc.), not a real re-upload

    from . import variants_service as vs

    ContentVariant.objects.filter(
        lesson=instance, source_field=ContentVariant.SOURCE_AUDIO).delete()
    try:
        info = vs.probe(instance.audio_file.path)
    except Exception:
        return  # ffprobe unavailable/corrupt upload — original stays the sole fallback

    for tier in vs.planned_audio_tiers(info):
        ContentVariant.objects.create(
            lesson=instance, source_field=ContentVariant.SOURCE_AUDIO,
            tier=tier, status=ContentVariant.STATUS_PENDING)

    from .tasks import generate_video_variants_task
    generate_video_variants_task.delay(str(instance.pk))
```
`ContentVariant` is already imported at the top of this file (added in Slice 1 hardening's Task 6) — no new top-level import needed. This receiver coexists cleanly with `_plan_variants_on_video_change`: both are registered for `post_save` on `Lesson`, Django dispatches every matching receiver (not just the first), and each keys off a different file field and a different stashed-value attribute (`_old_audio_file` vs `_old_video_file`), so a save that touches only one field never triggers the other's replan logic.

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "setting_audio_file_plans_pending_variants or unrelated_audio_lesson_save"`
Expected: both PASS.

- [ ] **Step 5: Run the full `test_content_variants.py` file**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add apps/lessons/signals.py tests/test_content_variants.py
git commit -m "feat(lessons): plan audio ContentVariant rows on real audio_file re-upload"
```

---

### Task 5: `views.py` `deliver()` — source-field-aware fallback + lookup

**Files:**
- Modify: `apps/lessons/views.py:346-393`
- Test: `tests/test_content_variants.py`

**Interfaces:**
- Consumes: `ContentVariant.SOURCE_AUDIO` (Task 1).
- Produces: `variants()`/`deliver()` — **unchanged external signature/URLs**; both now correctly scope to the lesson's actual content source instead of implicitly assuming video.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_content_variants.py`, immediately after `test_deliver_text_tier_with_transcript` (currently the last test in the file, ending around line 513):

```python
def test_deliver_falls_back_to_audio_file_when_no_variants_ready(audio_lesson, student):
    audio_lesson.audio_file.save('history.wav', ContentFile(b'\x00' * 5), save=True)
    client = APIClient()
    client.force_authenticate(student)
    r = client.get(
        f'/api/v1/lessons/{audio_lesson.pk}/deliver/?tier=hd',
        HTTP_ACCEPT='application/json')
    assert r.status_code == 200
    body = r.json()
    assert body['tier'] == 'source'
    assert body['url']


def test_deliver_returns_video_variant_not_a_stray_same_tier_audio_row(video_lesson, student):
    # Regression guard: before this task, the ready-variant lookup filtered
    # only by (lesson, tier), not (lesson, source_field, tier). A single
    # lesson can legitimately hold rows for both source fields at once (see
    # test_content_variant_unique_constraint_scoped_per_source_field in
    # Task 1) — e.g. a stray SOURCE_AUDIO row left over from before an
    # admin changed this lesson's content_type, or a data-entry mistake.
    # ContentVariant.Meta.ordering is ['lesson', 'source_field', 'tier'];
    # 'audio_file' sorts alphabetically before 'video_file', so without the
    # source_field filter added in this task, .first() would silently
    # return the wrong (audio) row for a video lesson — the deterministic
    # direction this ordering quirk actually breaks, verified here rather
    # than the reverse (audio-lesson-with-a-stray-video-row) case, which
    # this same alphabetical ordering would incidentally still get right
    # even without the filter and so wouldn't actually catch a regression.
    ContentVariant.objects.create(
        lesson=video_lesson, source_field=ContentVariant.SOURCE_AUDIO,
        tier=ContentVariant.TIER_SD, status=ContentVariant.STATUS_READY,
        file=ContentFile(b'stray-audio-bytes', name='stray.m4a'))
    ContentVariant.objects.create(
        lesson=video_lesson, source_field=ContentVariant.SOURCE_VIDEO,
        tier=ContentVariant.TIER_SD, status=ContentVariant.STATUS_READY,
        file=ContentFile(b'video-bytes', name='v.mp4'))
    client = APIClient()
    client.force_authenticate(student)
    r = client.get(
        f'/api/v1/lessons/{video_lesson.pk}/deliver/?tier=sd',
        HTTP_ACCEPT='application/json')
    assert r.status_code == 200
    assert 'v.mp4' in r.json()['url']
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "deliver_falls_back_to_audio_file or deliver_returns_video_variant_not_a_stray"`
Expected: `test_deliver_falls_back_to_audio_file_when_no_variants_ready` FAILs with a 404 (current fallback branch only checks `video_file`/`video_url`). `test_deliver_returns_video_variant_not_a_stray_same_tier_audio_row` FAILs too — `deliver()`'s current unfiltered `.first()` returns the stray `SOURCE_AUDIO` row (`stray.m4a`) instead of the real video variant, since `'audio_file'` sorts alphabetically before `'video_file'` under `Meta.ordering`.

- [ ] **Step 3: Update `deliver()` in `apps/lessons/views.py`**

Change (currently lines 353-393):
```python
    @action(detail=True, methods=['get'])
    def deliver(self, request, pk=None):
        """Resolve a requested tier to an actual URL, with graceful fallback."""
        lesson = self.get_object()
        requested = request.query_params.get('tier', 'auto')
        valid_tiers = {c[0] for c in ContentVariant.TIER_CHOICES} | {'auto', 'text'}
        if requested not in valid_tiers:
            return Response(
                {'detail': f'Invalid tier. Choose one of: {sorted(valid_tiers)}'},
                status=status.HTTP_400_BAD_REQUEST)

        available = set(
            lesson.content_variants.filter(status=ContentVariant.STATUS_READY)
            .values_list('tier', flat=True))
        has_transcript = bool((lesson.transcript or '').strip())
        tier = dpz.select_tier(available, requested, has_transcript)
        wants_json = request.headers.get('Accept', '') == 'application/json'

        if tier == 'text':
            payload = {'url': None, 'tier': 'text', 'file_size': None, 'estimated_download_time': None}
            return Response(payload)

        if tier is None:
            if not lesson.video_file and not lesson.video_url:
                return Response({'detail': 'No video available for this lesson.'},
                                status=status.HTTP_404_NOT_FOUND)
            url = lesson.video_url or lesson.video_file.url
            file_size = lesson.video_file.size if lesson.video_file else None
            tier = 'source'
        else:
            variant = lesson.content_variants.filter(
                tier=tier, status=ContentVariant.STATUS_READY).first()
            url = variant.file.url
            file_size = variant.file_size

        if wants_json:
            return Response({
                'url': url, 'tier': tier, 'file_size': file_size,
                'estimated_download_time': dpz.estimate_download_seconds(file_size),
            })
        return HttpResponseRedirect(url)
```
to:
```python
    @action(detail=True, methods=['get'])
    def deliver(self, request, pk=None):
        """Resolve a requested tier to an actual URL, with graceful fallback."""
        lesson = self.get_object()
        requested = request.query_params.get('tier', 'auto')
        valid_tiers = {c[0] for c in ContentVariant.TIER_CHOICES} | {'auto', 'text'}
        if requested not in valid_tiers:
            return Response(
                {'detail': f'Invalid tier. Choose one of: {sorted(valid_tiers)}'},
                status=status.HTTP_400_BAD_REQUEST)

        source_field = (ContentVariant.SOURCE_AUDIO if lesson.content_type == 'audio'
                        else ContentVariant.SOURCE_VIDEO)
        available = set(
            lesson.content_variants.filter(
                source_field=source_field, status=ContentVariant.STATUS_READY)
            .values_list('tier', flat=True))
        has_transcript = bool((lesson.transcript or '').strip())
        tier = dpz.select_tier(available, requested, has_transcript)
        wants_json = request.headers.get('Accept', '') == 'application/json'

        if tier == 'text':
            payload = {'url': None, 'tier': 'text', 'file_size': None, 'estimated_download_time': None}
            return Response(payload)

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
        else:
            variant = lesson.content_variants.filter(
                source_field=source_field, tier=tier,
                status=ContentVariant.STATUS_READY).first()
            url = variant.file.url
            file_size = variant.file_size

        if wants_json:
            return Response({
                'url': url, 'tier': tier, 'file_size': file_size,
                'estimated_download_time': dpz.estimate_download_seconds(file_size),
            })
        return HttpResponseRedirect(url)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v -k "deliver_falls_back_to_audio_file or deliver_returns_video_variant_not_a_stray"`
Expected: both PASS.

- [ ] **Step 5: Run the full `test_content_variants.py` file**

Run: `venv/Scripts/python.exe -m pytest tests/test_content_variants.py -v`
Expected: all PASS — in particular confirm every existing video-lesson `deliver()`/`variants()` test still passes (`video_lesson.content_type` is `'video'`, so `source_field` resolves to `SOURCE_VIDEO`, identical to today's implicit behavior).

- [ ] **Step 6: Run the full bare suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: 491 (Slice 1 hardening's final count) + this plan's new tests so far (14: Task 1's 2, Task 2's 6, Task 3's 2, Task 4's 2, Task 5's 2) = 505, 0 failures.

- [ ] **Step 7: Commit**

```bash
git add apps/lessons/views.py tests/test_content_variants.py
git commit -m "feat(lessons): make deliver() source-field-aware for standalone audio lessons"
```

---

### Task 6: Client UI — widen the quality-selector gate to audio lessons

**Files:**
- Modify: `templates/lessons/_media_stage.html:99`

**Interfaces:** None — pure template change. `videoCtl()`/`switchTier()`/`_resolvedTier()`/`availableTierSet()`/`displayTier()` (all in `static/js/lessons/player.js`) are already source-field-agnostic (they read `this.variants`, populated from the already-source-field-aware `variants/` endpoint) — no JS change needed.

- [ ] **Step 1: Widen the gate**

In `templates/lessons/_media_stage.html`, change (currently line 99):
```html
        <div class="vc-quality" x-show="lesson.content_type === 'video'" @click.outside="qualityMenuOpen = false">
```
to:
```html
        <div class="vc-quality" x-show="lesson.content_type === 'video' || lesson.content_type === 'audio'" @click.outside="qualityMenuOpen = false">
```

- [ ] **Step 2: Manual smoke check**

Start the dev server (`CELERY_TASK_ALWAYS_EAGER=1 venv/Scripts/python.exe manage.py runserver`, uppercase `E:\` path). Open the seeded audio lesson created in Task 7 below (or any `content_type='audio'` lesson with at least one ready `ContentVariant` row) and confirm the quality-selector button now renders next to the audio-face UI, opens the same dropdown (`auto`/`hd`/`sd`/`low`/`audio`/`text`), and that picking `sd` or `low` actually swaps the playing audio (check the network tab for a `deliver/?tier=sd` request, or watch `Alpine.$data(document.querySelector('#vc-shell')).currentTier` in devtools).

- [ ] **Step 3: Commit**

```bash
git add templates/lessons/_media_stage.html
git commit -m "feat(lessons): show the quality selector on standalone audio lessons too"
```

---

### Task 7: Seed a real audio lesson + extend `bandwidth_ladder_verify.py`

**Files:**
- Modify: `bandwidth_ladder_verify.py`
- Modify: `docs/adaptive_delivery.md` (§9 testing section only — the seeding step's location; full doc update is Task 8)

**Interfaces:** None — verification only.

- [ ] **Step 1: Seed a real audio lesson with ready variants**

`Lesson.module` is a required (non-nullable) `ForeignKey` — this script must not
risk passing `module=None`, so it reuses the *existing* video demo lesson's
course/module (already confirmed real and already enrolling the demo
student, per `bandwidth_ladder_verify.py`'s own docstring) rather than
guessing at a course slug that may not exist. Run (mirrors Slice 1 Task
14's video-seeding approach, documented in `bandwidth_ladder_verify.py`'s
own module docstring):
```
CELERY_TASK_ALWAYS_EAGER=1 venv/Scripts/python.exe manage.py shell -c "
from apps.lessons.models import Lesson
from django.core.files import File

video_demo = Lesson.objects.get(pk='bf4ceadf-9a3e-4937-a4c2-c24af19cc047')
module = video_demo.module
lesson = Lesson.objects.filter(slug='bandwidth-ladder-audio-demo').first()
if not lesson:
    lesson = Lesson.objects.create(
        module=module, title='Bandwidth Ladder Audio Demo',
        slug='bandwidth-ladder-audio-demo', content_type='audio', order=99,
        transcript='This is a real transcript for the audio bandwidth ladder demo lesson.')
with open('media/lesson_audio/history-of-computing.wav', 'rb') as fh:
    lesson.audio_file.save('history-of-computing.wav', File(fh), save=True)
print('lesson id:', lesson.pk)
print('ready variants:', list(lesson.content_variants.filter(status='ready').values_list('tier', flat=True)))
"
```
Note the printed lesson id — it is used as `AUDIO_LESSON_ID` below. Because
this new lesson shares the video demo lesson's `module` (and therefore its
`course`), the demo student (`bockarie.kamara@passmark.test`, per
`bandwidth_ladder_verify.py`'s existing `STUDENT_EMAIL`) is already
enrolled and needs no separate enrollment step.

- [ ] **Step 2: Add the audio-lesson constant and checks**

In `bandwidth_ladder_verify.py`, add near the existing `LESSON_ID` constant (currently around line 70):
```python
AUDIO_LESSON_ID = '<paste the lesson id printed in Step 1>'
```
Add new checks after check #15 (the transcript-fallback check, immediately before `sync_ctx.close()`):
```python
    # ══ 16-17: Audio lesson quality selector (Slice 2) ══
    apage = new_page(sync_ctx, [])
    login_page(apage)
    apage.goto(BASE + f'/lessons/{AUDIO_LESSON_ID}/')
    apage.wait_for_selector('.vc-shell', timeout=15000)
    check('16. Quality control renders on a standalone audio lesson',
          apage.locator('.vc-quality').count() > 0)

    apage.click('.vc-quality button')
    apage.click('.vc-quality-opt:has-text("SD")')
    apage.wait_for_timeout(600)
    check('17. Manual SD selection on an audio lesson updates the label',
          apage.locator('.vc-quality button span').first.inner_text() == 'SD')
```
(Reuses `new_page`/`login_page`/`sync_ctx` already established for checks 14-15 in this same script — no new context needed, `apage` is a second page within the same browser context.)

- [ ] **Step 3: Run the live suite**

Start the dev server (`CELERY_TASK_ALWAYS_EAGER=1 venv/Scripts/python.exe manage.py runserver 8021`), then:
```
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe bandwidth_ladder_verify.py
```
Expected: **26/26** (this plan's Task 7 baseline of 24 + checks 16-17). If check 16 or 17 fails, inspect whether the seeded lesson in Step 1 actually produced ready variants (`ready variants:` printed output) before assuming a code defect — `CELERY_TASK_ALWAYS_EAGER=1` must be set in the *seeding* shell's environment, not just the *server's*, for variant generation to run synchronously during that one-off script.

- [ ] **Step 4: Commit**

```bash
git add bandwidth_ladder_verify.py
git commit -m "test(lessons): add live audio-lesson quality-selector verification"
```

---

### Task 8: Documentation update + full regression

**Files:**
- Modify: `docs/adaptive_delivery.md`

**Interfaces:** None — documentation and verification only.

- [ ] **Step 1: Update `docs/adaptive_delivery.md`**

- §2 (Tier table): add a row/note clarifying that for a `SOURCE_AUDIO` variant, `hd`/`sd`/`low` mean audio bitrate levels (192k/128k/64k AAC), not resolutions — the `audio` tier row stays video-only ("video stripped to audio-only," never planned for an already-audio source).
- §3 (`ContentVariant` model): note the second `source_field` value (`audio_file`) and that the unique constraint scopes per-source-field, not just per-lesson-per-tier.
- §4 (Celery pipeline): note `generate_single_variant_task` now branches on `variant.source_field` to pick the video or audio transcode function and extension/mime dicts.
- §6 (API table): note `deliver()`'s fallback and ready-variant lookup are now source-field-aware, and that a `content_type='audio'` lesson's `tier is None` fallback serves `audio_file` instead of `video_file`/`video_url`.
- §7 (Offline behavior): confirm (read the current text first) whether `resolveDownloadVideoUrl()`'s existing video-only naming/logic already generalizes correctly for an audio lesson calling the same `variants/`/`deliver/` endpoints, or whether it needs a follow-up note — since `resolveDownloadVideoUrl()` was not modified by this plan (§8 of the spec deliberately scoped client `mediaSrc()`/offline-download changes out as unnecessary), confirm this by reading `static/js/lessons/player.js`'s `resolveDownloadVideoUrl()` and `downloadLessonOffline()` for any `content_type === 'video'`-specific gating before writing the doc note — if such gating exists, add it as a known follow-up item in the "Known issues" section rather than silently documenting incorrect coverage.

- [ ] **Step 2: Full regression suite**

Run, in order:
```
venv/Scripts/python.exe manage.py check
venv/Scripts/python.exe -m pytest -q
venv/Scripts/python.exe page_sweep.py
```
Then, against the live dev server (`CELERY_TASK_ALWAYS_EAGER=1 venv/Scripts/python.exe manage.py runserver 8021`):
```
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe i18n_verify.py
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe guardian_verify.py
PASSMARK_BASE=http://127.0.0.1:8021 venv/Scripts/python.exe bandwidth_ladder_verify.py
```
Expected: `manage.py check` clean; bare `pytest -q` shows 505 (491, Slice 1 hardening's final count, + this plan's 14 new tests: Task 1's 2, Task 2's 6, Task 3's 2, Task 4's 2, Task 5's 2), 0 failures; `page_sweep.py` unchanged (25/25); `i18n_verify.py` and `guardian_verify.py` fully pass (9/9, 16/16); `bandwidth_ladder_verify.py` 26/26.

- [ ] **Step 3: Commit**

```bash
git add docs/adaptive_delivery.md
git commit -m "docs(lessons): document Slice 2 audio-variant generation; full regression clean"
```

---

## Self-Review

**Spec coverage:** every section of the spec maps to a task — §3 (data model) → Task 1; §4 (transcode function) → Task 2; §5 (Celery branch) → Task 3; §6 (signal) → Task 4; §7 (API) → Task 5; §8 (client UI) → Task 6; §10 (testing) → Tasks 1-5's own tests plus Task 7's live verification; §11 (docs) → Task 8. §9's YAGNI list (hiding the `'audio'` menu option, a distinct empty state, PDF/PPTX) is not implemented anywhere in this plan, matching the spec's explicit exclusion.

**Placeholder scan:** the one genuinely implementation-time decision the spec left open (Task 8 Step 1's §7 note) is resolved here with a concrete instruction — read the actual code and either confirm coverage or add a specific "Known issues" note, not a vague "check offline behavior."

**Type/interface consistency:** `planned_audio_tiers(info: dict) -> list` and `transcode_audio_tier(src_path, tier, out_path) -> None` (Task 2) keep the exact names Task 3 and Task 4 call. `AUDIO_EXTENSION`/`AUDIO_MIME_TYPE` (Task 2) are the exact names Task 3's dispatch uses. `ContentVariant.SOURCE_AUDIO` (Task 1) is the exact name every later task references. `generate_single_variant_task(self, variant_id)`'s signature is unchanged across Task 3's edit and every existing caller (the dispatcher, and Slice 1 hardening's Beat sweep). `audio_lesson`/`SAMPLE_AUDIO` (Task 1) are the exact fixture/constant names Tasks 3-5 and 7 use.

**Correction made during planning** (flagged, not silently diverged): the spec named `history-of-computing.m4a` as the sample audio asset; verified via `ffprobe` while writing this plan that it actually contains a real video stream (mislabeled extension) and is not suitable as a pure-audio test fixture. Substituted its genuinely-audio-only `.wav` sibling throughout, and added `-vn` to `transcode_audio_tier`'s ffmpeg command as a direct, concrete consequence of that finding (see Global Constraints). The spec's `EXTENSION`/`MIME_TYPE` dict description ("gain the same 3 tier keys") was also under-specified to the point of being wrong — those keys already exist for video with different values (`'mp4'`/`'video/mp4'`); Task 2 uses separate `AUDIO_EXTENSION`/`AUDIO_MIME_TYPE` dicts instead, with the reasoning spelled out in Task 2's Interfaces block.
