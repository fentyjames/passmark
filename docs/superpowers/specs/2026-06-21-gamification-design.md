# Gamification (XP, Badges, Leaderboard) — Design

**Date:** 2026-06-21
**Status:** Approved, ready for implementation plan
**Scope:** Phase 1 of the gamification spec item. XP engine, levels, auto-awarded
badges, and per-course leaderboard with privacy opt-out.

## Goal

Turn the existing learning loop (lesson completion, daily activity, course
completion) into a motivating progression system: students earn XP, level up,
unlock badges, and see where they stand among course-mates — without
demotivating beginners or violating privacy.

Today the platform already tracks completion (`progress.LessonProgress`,
`courses.Enrollment.status`) and issues certificates, but there is no points,
level, or badge system. A `learning_streak` key exists in `user.metadata` but is
**read and never incremented** — this design finally implements it.

## Decisions (from brainstorming)

- **XP-earning events:** lesson completion, daily streak, course completion.
  Quizzes are **intentionally excluded** in v1 (easy future extension via one
  more signal).
- **Leaderboard:** per-course only, with a per-user **opt-out** privacy toggle.
- **Badges:** a curated **seeded set**, **auto-awarded** by the engine. No admin
  UI in v1.

## New app

`apps/gamification/`, registered at `/api/v1/gamification/`, following the
repo's per-app convention (`models.py`, `services.py`, `signals.py`,
`serializers.py`, `views.py`, `urls.py`, `admin.py`, `apps.py` with `ready()`
importing signals, `migrations/`, `management/commands/seed_badges.py`,
`tests/`). Added to `INSTALLED_APPS`; URL include added to `config/urls.py`.

## Data model (4 models, one initial migration)

### `GamificationProfile` (OneToOne → user)
| field | type | notes |
|-------|------|-------|
| `user` | OneToOne(User), PK or FK | `related_name='gamification'` |
| `total_xp` | PositiveIntegerField, default 0 | running total |
| `level` | PositiveIntegerField, default 1 | cached, derived from `total_xp` |
| `current_streak` | PositiveIntegerField, default 0 | consecutive active days |
| `longest_streak` | PositiveIntegerField, default 0 | best ever |
| `last_activity_date` | DateField, null | last day with activity |
| `leaderboard_opt_out` | BooleanField, default False | privacy toggle |
| `created_at` / `updated_at` | timestamps | |

Source of truth for the streak. The engine mirrors `current_streak` back into
`user.metadata['learning_streak']` so existing dashboard reads
(`accounts.models.User` stats, role dashboards) keep working unchanged.

Profiles are created lazily (`get_or_create`) by the engine, so no data
migration/backfill is required.

### `XPEvent` (append-only ledger)
| field | type | notes |
|-------|------|-------|
| `id` | UUID PK | |
| `user` | FK(User) | `related_name='xp_events'` |
| `event_type` | CharField choices | `lesson_complete` / `daily_streak` / `course_complete` |
| `points` | PositiveIntegerField | XP granted by this event |
| `course` | FK(courses.Course), null | for per-course leaderboard attribution |
| `ref` | CharField, blank | human-readable source (e.g. lesson title) |
| `idempotency_key` | CharField, **unique** | prevents double-award |
| `created_at` | DateTimeField auto_now_add | |

`idempotency_key` examples: `lesson:<lesson_id>`, `course:<course_id>`,
`streak:<user_id>:<YYYY-MM-DD>`. Uniqueness guarantees repeated signal fires
(re-saves, offline sync replays) never double-count. Indexed on
`(course, user)` and `(user, created_at)` for leaderboard/profile queries.

### `Badge` (definition, seeded)
| field | type | notes |
|-------|------|-------|
| `slug` | SlugField, unique | stable id used by seed + engine |
| `name` | CharField | |
| `emoji` | CharField | icon |
| `description` | CharField | |
| `criteria_type` | CharField choices | `lessons_completed` / `streak_days` / `courses_completed` / `level` |
| `threshold` | PositiveIntegerField | value to reach |
| `tier` | PositiveIntegerField, default 1 | ordering / visual weight |

### `UserBadge` (award)
| field | type | notes |
|-------|------|-------|
| `user` | FK(User) | `related_name='badges'` |
| `badge` | FK(Badge) | |
| `awarded_at` | DateTimeField auto_now_add | |

`unique_together = (user, badge)`.

## Engine — `services.py` (pure, idempotent)

- `level_for_xp(xp) -> (level:int, title:str, current_floor:int, next_floor:int|None)`
  — pure function over a `LEVELS` threshold/title table. ~10 named tiers
  (Novice, Apprentice, Learner, Scholar, … Luminary); beyond the table, a simple
  arithmetic step keeps leveling. No DB access.
- `get_profile(user) -> GamificationProfile` — `get_or_create`.
- `award_xp(user, event_type, points, *, course=None, ref='', key) -> AwardResult`
  — `XPEvent.objects.get_or_create(idempotency_key=key, defaults=...)`. On a
  newly created event: increment `profile.total_xp`, recompute `level`, run
  `check_badges`, save. Returns `AwardResult(created, xp_delta, leveled_up,
  old_level, new_level, new_badges)`. On an existing key: returns a no-op result.
- `record_activity(user, today=None) -> AwardResult` — streak transition:
  - `last_activity_date == today` → no change (noop).
  - `last_activity_date == today - 1 day` → `current_streak += 1`.
  - else → `current_streak = 1`.
  Update `longest_streak`, set `last_activity_date`, mirror to
  `metadata['learning_streak']`, then `award_xp(daily_streak, DAILY_XP,
  key=streak:<user>:<today>)`. The idempotency key makes it safe to call on every
  activity; only the first call per day awards.
- `check_badges(user, profile) -> list[UserBadge]` — computes the user's current
  stats (completed-lesson count = count of `lesson_complete` events;
  completed-course count = count of `course_complete` events; streak; level) and
  awards any seeded `Badge` whose `criteria_type`/`threshold` is met and not yet
  held (`UserBadge.get_or_create`).

`AwardResult` is a small dataclass so callers (the lesson-complete view) can
surface a toast.

## Hooks — `signals.py`

Signals (not inline view code) so awarding is robust across **all** completion
paths, including the offline `sync` app and `apps/sync` replays.

- `post_save` on `progress.LessonProgress` (`dispatch_uid='gam_lessonprogress'`):
  - always `record_activity(instance.student)`;
  - if `instance.is_completed`: `award_xp('lesson_complete', LESSON_XP,
    course=instance.lesson.module.course, ref=lesson.title,
    key=f'lesson:{instance.lesson_id}')`.
- `post_save` on `courses.Enrollment` (`dispatch_uid='gam_enrollment'`):
  - if `instance.status == 'completed'`: `award_xp('course_complete', COURSE_XP,
    course=instance.course, key=f'course:{instance.course_id}')`.

All engine calls are wrapped so a gamification failure never breaks the
underlying save (mirrors the certificate signal's `try/except` style).

## Constants (tunable, top of `services.py`)

```
LESSON_XP = 10
DAILY_XP  = 5
COURSE_XP = 100
```

Seeded badges (`seed_badges` management command, idempotent `update_or_create`):

| slug | name | emoji | criteria_type | threshold |
|------|------|-------|---------------|-----------|
| `first-steps` | First Steps | 🌱 | lessons_completed | 1 |
| `getting-going` | Getting Going | 📚 | lessons_completed | 10 |
| `dedicated` | Dedicated Learner | 🔥 | streak_days | 7 |
| `unstoppable` | Unstoppable | ⚡ | streak_days | 30 |
| `course-champion` | Course Champion | 🏆 | courses_completed | 1 |
| `scholar` | Scholar | 🎓 | level | 5 |
| `luminary` | Luminary | 🌟 | level | 10 |

## API — `/api/v1/gamification/`

DRF, `IsAuthenticated`. Routed via `apps/gamification/urls.py`.

- `GET me/` → profile summary: `total_xp`, `level`, `level_title`,
  `xp_into_level`, `xp_for_next_level`, `current_streak`, `longest_streak`,
  `leaderboard_opt_out`, `badges` (earned list with awarded_at).
- `PATCH me/` → body `{leaderboard_opt_out: bool}`; only that field is writable.
- `GET leaderboard/?course=<slug>` → ranked enrolled students by summed course
  XP, descending. Excludes opt-out users from the public list, **but the
  requesting user always receives their own rank** (`me` block) even when opted
  out. Returns `[{rank, user_id, display_name, avatar, xp, is_me}]` + `me`.
  Requires the requester be enrolled in (or teach) the course — reuse existing
  enrollment/role checks consistent with the course-search policy.
- `GET badges/` → all seeded badges with `earned` bool + `awarded_at` for the
  current user (the showcase, including locked badges).

## UI surfaces (no new routes/pages)

- **Student dashboard** (`templates/dashboard/_dash_student.html`): an XP/level
  card (level title + progress bar to next level), a streak flame with day count,
  a strip of recently-earned badges, and a "View leaderboard" affordance. Reads
  `GET me/`.
- **Course page** (`templates/courses/detail.html`): a compact per-course
  leaderboard panel showing the top N plus the student's own rank. Reads
  `GET leaderboard/?course=<slug>`.
- **Lesson-complete response** (`apps/lessons/views.py`): enrich the existing
  JSON with a small `gamification` block (current `total_xp`, `level`,
  `level_title`, `leveled_up`, `new_badges`) sourced from the `AwardResult`, so
  the player can show a "Level X · N XP" / "Badge unlocked" toast via the
  existing `al:toast` event. Low coupling; purely additive to the response.

Static assets bumped with a `?v=` query per the repo's cache convention.

## Offline behavior

No client-side awarding. Completions made offline sync through the existing
`apiFetchQueued`/sync pipeline; when they reach the server and create/update
`LessonProgress`, the signal awards XP then. Idempotency keys make replays safe.
Gamification displays are read-only on the client.

## Testing

- `apps/gamification/tests/` (pytest): engine idempotency (same key twice = one
  award), streak transitions (same day / consecutive / gap), `level_for_xp` math
  at boundaries, badge awarding at thresholds, leaderboard ordering + opt-out
  visibility (self still ranked), API permissions (anon 401, non-enrolled 403 on
  leaderboard, opt-out PATCH scoped).
- `gamification_verify.py` smoke script (repo convention) exercising the live
  endpoints end-to-end against a running server.

## Out of scope (v1)

- Quiz/assignment XP (one future signal).
- Admin-configurable badge criteria / badge CRUD UI.
- Global or org/class leaderboards.
- Blockchain/wallet rewards.
- Real-time websocket XP feed (toast via HTTP response is sufficient).
