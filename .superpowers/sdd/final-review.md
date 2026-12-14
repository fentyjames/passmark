# Gamification Feature — Final Code Review

**Date:** 2026-06-21
**Reviewer:** Final code reviewer (Opus)
**Scope:** `apps/gamification` + lesson-complete enrichment + dashboard/course-page UI + tests + smoke script
**Verdict:** APPROVE_WITH_MINORS

The feature is well-built, matches the approved spec, and the earlier global-idempotency-key bug is fully resolved (keys are per-user everywhere: `lesson:{student_id}:{lesson_id}`, `course:{student_id}:{course_id}`, `streak:{user_id}:{date}`, and a regression test `test_shared_lesson_awards_every_student` locks it in). Constants are correct (`LESSON_XP=10`, `DAILY_XP=5`, `COURSE_XP=100`). Engine calls in signals are wrapped so a gamification failure cannot break the underlying save. No Critical issues found.

---

## Critical
None.

---

## Important
None that block v1. The closest candidates were investigated and judged Minor (see below) given the SQLite-dev / low-concurrency LMS context that is the stated deployment target.

---

## Minor

### M1 — Read-modify-write race on `profile.total_xp` increment
`apps/gamification/services.py:109-111`
```python
profile.total_xp += points
profile.level = level_for_xp(profile.total_xp)[0]
profile.save(update_fields=['total_xp', 'level', 'updated_at'])
```
The increment is a classic read-modify-write. The unique `idempotency_key` guard prevents *double-counting the same event*, but it does **not** serialize two *different* concurrent events for the same user (e.g. a lesson-complete and a streak award firing on overlapping requests): both can read the same `total_xp`, and the last `save()` wins, losing one increment. The whole thing runs inside `@transaction.atomic`, but on SQLite that does not provide row-level isolation for the read.
- **Severity rationale:** For a single-writer SQLite dev DB and an offline-first LMS with very low per-user concurrency, this is effectively unreachable; XP totals are also recoverable since `XPEvent` is an append-only ledger (you could re-derive `total_xp = Sum(points)`).
- **Recommendation (future / when moving to Postgres):** switch the increment to an atomic DB update, e.g.
  `GamificationProfile.objects.filter(pk=profile.pk).update(total_xp=F('total_xp') + points)` then re-read for the level recompute, or `select_for_update()` on the profile inside the transaction. Acceptable to defer for v1; worth a code comment noting the ledger is the source of truth.

### M2 — `recent_badges` 15-second wall-clock window is heuristic, not causal
`apps/lessons/views.py:197-199`
```python
recent = UserBadge.objects.filter(
    user=request.user, awarded_at__gte=_tz.now() - _td(seconds=15)
).select_related('badge')
```
This returns *any* badge awarded in the last 15s, not specifically the badges from *this* completion. It is correct in the common case but can: (a) miss a just-awarded badge under a slow request/clock skew, or (b) include a badge from a near-simultaneous separate award. Timezone-wise it is safe — `awarded_at` is `auto_now_add` (tz-aware UTC) compared against `timezone.now()` (also tz-aware), so no naive/aware or localdate pitfall.
- **Severity rationale:** Cosmetic (drives a toast); spec explicitly suggested sourcing `new_badges` from the `AwardResult`, which would be exact.
- **Recommendation (optional):** the cleaner design is to capture the `AwardResult.new_badges` from the signal/award path rather than re-querying by time window. Since the view runs *after* the signal has already awarded, the time-window approach is a pragmatic v1 compromise — fine to keep, but consider tightening or documenting it.

### M3 — `leaderboard` builds a full per-user dict before truncating to 20
`apps/gamification/views.py:62-89`
The query is efficient (one aggregate `values().annotate(Sum)` + one bulk `User.objects.filter(id__in=...)` map + one opted-out set — no N+1). However it materializes **every** scorer for the course into `rows`, resolves all of them, and only slices `results[:LEADERBOARD_LIMIT]` at the very end. For a course with thousands of enrolled scorers this loads more than needed.
- `avatar.url` cannot throw: `avatar` is a nullable `ImageField` and the code guards `u.avatar.url if u.avatar else None` (confirmed `apps/accounts/models.py:105`). Good.
- **Recommendation (optional):** the full scan is required to compute the requester's true `rank` (which counts all scorers, per spec) and to find `me` when the requester is outside the top 20, so the current approach is actually correct for the `me`-rank requirement. If course sizes grow, compute `me.rank` via a `COUNT(xp > my_xp)` query and slice `rows` server-side. Acceptable for v1.

### M4 — Two unused imports in `views.py`
`apps/gamification/views.py:9`
`XPEvent`, `Badge`, `UserBadge`, `GamificationProfile` are imported; `XPEvent`, `GamificationProfile`, `UserBadge`, `Badge` are all used **except** — verify: `services` and `ProfileSerializer` used; `Course`, `Enrollment` used; all four model names are referenced. Actually all imports are used. **No action.** (Recorded to show it was checked.)

Real dead imports: `signals.py:3` imports `post_save` (used) and inside handlers re-imports `from .models import XPEvent` in `on_enrollment` (line 36) — `XPEvent` is imported there but the function references `XPEvent.EVENT_COURSE`, so it **is** used. No dead imports found. **No action.**

### M5 — `me` PATCH silently ignores invalid input
`apps/gamification/views.py:22-26`
A `PATCH` with a non-bool `leaderboard_opt_out` (or any other field) is silently dropped and returns 200 with the unchanged profile. This is the *correct* security posture (only `leaderboard_opt_out` is writable — confirmed; the serializer's `read_only_fields` also enforces this on the GET path), but a malformed request gets no 400.
- **Recommendation (optional):** return 400 on a present-but-non-bool value for clearer API semantics. Not required; current behavior is safe.

### M6 — Course-page leaderboard slug derivation is brittle
`templates/courses/detail.html:524-525`
```js
const parts = window.location.pathname.split('/').filter(Boolean);
this.slug = parts[parts.length - 1] || parts[parts.length - 2];
```
Re-deriving the slug from the URL (rather than reading the value `courseDetail()` already has) works for `/courses/<slug>` but would break if a trailing path segment (e.g. `?tab=` rewritten to a path, or `/courses/<slug>/something`) is ever added. The fallback `|| parts[length-2]` is a guess.
- **Recommendation (optional):** pass the slug from the server template context (e.g. a `data-slug` attribute or Django template var) instead of parsing the URL. Low risk today.

---

## Things scrutinized and found correct (no action)

1. **Per-user idempotency keys** — correct in `signals.py` (`lesson:{student_id}:{lesson_id}`, `course:{student_id}:{course_id}`) and `services.py` (`streak:{user.id}:{today.isoformat()}`). Spec table still shows the old global keys (`lesson:<lesson_id>`); the code is right and a regression test guards it. Optional: fix the stale spec doc to avoid future confusion.
2. **Signal robustness** — both handlers wrap the entire body in `try/except Exception` and log; `record_activity` also guards the metadata mirror in its own `try/except`. A gamification failure cannot propagate to the `LessonProgress`/`Enrollment` save. `dispatch_uid` set on both to prevent duplicate registration.
3. **`award_xp` double-guard** — `get_or_create(idempotency_key=...)` plus an `except IntegrityError` fallback handles the race where two requests create the same key concurrently; the loser returns a no-op `AwardResult`. Nested `transaction.atomic` is correct so the IntegrityError doesn't poison the outer transaction.
4. **`record_activity` → `award_xp` profile re-read** — `record_activity` saves streak fields with `update_fields`, then `award_xp` re-fetches the profile via `get_profile`; the two saves touch disjoint fields so there is no clobber of `total_xp` vs streak fields.
5. **Permissions** — all endpoints require `IsAuthenticated` (anon → 401/403, tested). `leaderboard` enforces enrolled-or-staff with a 403 for non-enrolled and 404 for unknown course (tested). Role check uses `getattr(request.user, 'role', '')` matching the existing course-search policy and the real role strings (`teacher`/`admin`/`superadmin`).
6. **Opt-out semantics** — opted-out users are excluded from `results` but the requester always gets their own `me` block even when opted out (tested both directions); `rank` is assigned before the opt-out filter so it counts all scorers, per spec.
7. **Alpine islands** — `gamificationCard()` and `courseLeaderboard()` are self-contained factory functions returning fresh objects (no shared singleton, no global leak), each on its own `x-data`/`x-init` island with `x-cloak`. No `_wired`-style guard collision risk because they hold no cross-component flags. Both fail silently on API error (`/* non-critical */`), which is appropriate for a non-essential surface.
8. **`avatar.url`** — guarded, cannot throw (see M3).
9. **Migration** — `0001_initial.py` matches the models exactly (unique `idempotency_key`, both indexes, `unique_together` on UserBadge, correct FK on_delete: `SET_NULL` for `XPEvent.course`, CASCADE for user/badge). Lazy profile creation means no backfill needed.
10. **`seed_badges`** — idempotent `update_or_create` keyed on `slug`; 7 badges matching the spec table; re-run does not duplicate (tested).

---

## Test & verification assessment
- 19 pytest tests cover: model defaults, unique-key constraint, `level_for_xp` boundaries, award idempotency, level-up, streak transitions (same-day/consecutive/gap with longest preserved), metadata mirror, badge thresholds + no-double-award, seed idempotency, lesson/course signal awarding, the per-user-key regression, all four API endpoints incl. opt-out visibility + self-rank, and the lesson-complete snapshot.
- Quiz XP correctly **not** tested (out of scope).
- `gamification_verify.py` exercises live endpoints + a Playwright dashboard check.
- Coverage is strong for v1. Not tested (acceptable gaps): the concurrent-increment race (M1, inherently hard to unit-test) and the `recent_badges` window edge (M2).

---

## Summary
Solid, spec-faithful v1. No Critical or blocking-Important findings. All Minor items are either optional polish or future-hardening for a Postgres/high-concurrency deployment. The append-only `XPEvent` ledger makes the one real correctness concern (M1) recoverable. Recommend shipping; optionally update the stale idempotency-key example in the spec doc.
