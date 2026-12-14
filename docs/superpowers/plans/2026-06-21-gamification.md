# Gamification (XP, Badges, Leaderboard) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an XP/level/badge/leaderboard progression layer that rewards lesson completion, daily streaks, and course completion, surfaced on the student dashboard and course page.

**Architecture:** A new self-contained `apps/gamification` app owns a per-user `GamificationProfile`, an append-only idempotent `XPEvent` ledger, seeded `Badge` definitions, and `UserBadge` awards. A pure `services.py` engine awards XP/badges and tracks streaks; Django `post_save` signals on `LessonProgress` and `Enrollment` drive it (robust across all completion paths incl. offline sync). A DRF viewset exposes profile/leaderboard/badges; the student dashboard and course page render the state.

**Tech Stack:** Django 5, Django REST Framework, SQLite (dev), pytest + pytest-django, Alpine.js + Tailwind (templates), Playwright (smoke verify).

## Global Constraints

- Settings module: `config.settings.development` (already the pytest default).
- Run Python via the venv: `venv/Scripts/python.exe` (system Python lacks deps like `drf_yasg`).
- **This repo is NOT a git repository.** Ignore "commit" mechanics; each task ends with a **Checkpoint** = run the listed tests/commands and confirm they pass. Do not run `git`.
- Idempotency is mandatory: every XP award goes through a unique `idempotency_key`; awarding the same lesson/course/day twice must produce exactly one `XPEvent`.
- Engine calls from signals must never break the underlying save — wrap in `try/except` that logs and returns (mirror `apps/certificates/signals.py`).
- XP constants (verbatim): `LESSON_XP = 10`, `DAILY_XP = 5`, `COURSE_XP = 100`.
- Quizzes are **out of scope** for XP in v1. Do not add quiz hooks.
- Static asset cache-busting: when editing templates that load JS, bump the existing `?v=` query (repo convention). No new JS file is required by this plan.
- After any template edit, the dev server must be restarted to clear the template cache before smoke-testing (known repo gotcha).

---

### Task 1: Scaffold the app, models, and migration

**Files:**
- Create: `apps/gamification/__init__.py` (empty)
- Create: `apps/gamification/apps.py`
- Create: `apps/gamification/models.py`
- Create: `apps/gamification/admin.py`
- Modify: `config/settings/base.py` (add `'apps.gamification',` to the local apps block near line 73)
- Test: `tests/test_gamification.py`

**Interfaces:**
- Produces:
  - `GamificationProfile(user OneToOne, total_xp:int, level:int, current_streak:int, longest_streak:int, last_activity_date:date|None, leaderboard_opt_out:bool, created_at, updated_at)`, `related_name='gamification'`.
  - `XPEvent(id UUID, user FK related_name='xp_events', event_type:str, points:int, course FK→courses.Course null, ref:str, idempotency_key:str unique, created_at)`.
  - `Badge(slug unique, name, emoji, description, criteria_type:str, threshold:int, tier:int)`.
  - `UserBadge(user FK related_name='badges', badge FK, awarded_at)`, unique `(user, badge)`.
  - `EVENT_LESSON='lesson_complete'`, `EVENT_STREAK='daily_streak'`, `EVENT_COURSE='course_complete'` choice constants on `XPEvent`.
  - `CRITERIA_LESSONS='lessons_completed'`, `CRITERIA_STREAK='streak_days'`, `CRITERIA_COURSES='courses_completed'`, `CRITERIA_LEVEL='level'` choice constants on `Badge`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_gamification.py
import datetime
import pytest
from django.contrib.auth import get_user_model

User = get_user_model()


@pytest.fixture
def student(db):
    return User.objects.create_user(
        email='gam-student@passmark.test', password='Pw123456!',
        first_name='Gam', last_name='Student',
    )


@pytest.mark.django_db
def test_models_exist_and_defaults(student):
    from apps.gamification.models import GamificationProfile, XPEvent, Badge, UserBadge
    p = GamificationProfile.objects.create(user=student)
    assert p.total_xp == 0
    assert p.level == 1
    assert p.current_streak == 0
    assert p.leaderboard_opt_out is False

    ev = XPEvent.objects.create(
        user=student, event_type=XPEvent.EVENT_LESSON, points=10,
        idempotency_key='lesson:abc',
    )
    assert ev.points == 10

    b = Badge.objects.create(
        slug='first-steps', name='First Steps', emoji='🌱',
        description='Complete your first lesson',
        criteria_type=Badge.CRITERIA_LESSONS, threshold=1,
    )
    ub = UserBadge.objects.create(user=student, badge=b)
    assert ub.awarded_at is not None


@pytest.mark.django_db
def test_idempotency_key_is_unique(student):
    from django.db import IntegrityError
    from apps.gamification.models import XPEvent
    XPEvent.objects.create(user=student, event_type=XPEvent.EVENT_LESSON, points=10, idempotency_key='dup')
    with pytest.raises(IntegrityError):
        XPEvent.objects.create(user=student, event_type=XPEvent.EVENT_LESSON, points=10, idempotency_key='dup')
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.gamification'`.

- [ ] **Step 3: Create the app scaffold and models**

```python
# apps/gamification/__init__.py
```

```python
# apps/gamification/apps.py
from django.apps import AppConfig


class GamificationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.gamification'
    verbose_name = 'Gamification'

    def ready(self):
        from . import signals  # noqa: F401  (registers post_save handlers)
```

```python
# apps/gamification/models.py
"""Gamification models: per-user profile, XP ledger, badge definitions + awards."""
import uuid
from django.db import models
from django.conf import settings


class GamificationProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='gamification',
    )
    total_xp = models.PositiveIntegerField(default=0)
    level = models.PositiveIntegerField(default=1)
    current_streak = models.PositiveIntegerField(default=0)
    longest_streak = models.PositiveIntegerField(default=0)
    last_activity_date = models.DateField(null=True, blank=True)
    leaderboard_opt_out = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'gamification_profiles'

    def __str__(self):
        return f"{self.user} — L{self.level} ({self.total_xp} XP)"


class XPEvent(models.Model):
    EVENT_LESSON = 'lesson_complete'
    EVENT_STREAK = 'daily_streak'
    EVENT_COURSE = 'course_complete'
    EVENT_CHOICES = [
        (EVENT_LESSON, 'Lesson completed'),
        (EVENT_STREAK, 'Daily streak'),
        (EVENT_COURSE, 'Course completed'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='xp_events',
    )
    event_type = models.CharField(max_length=32, choices=EVENT_CHOICES)
    points = models.PositiveIntegerField(default=0)
    course = models.ForeignKey(
        'courses.Course', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='xp_events',
    )
    ref = models.CharField(max_length=255, blank=True)
    idempotency_key = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'gamification_xp_events'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['course', 'user']),
            models.Index(fields=['user', 'created_at']),
        ]

    def __str__(self):
        return f"{self.user} +{self.points} ({self.event_type})"


class Badge(models.Model):
    CRITERIA_LESSONS = 'lessons_completed'
    CRITERIA_STREAK = 'streak_days'
    CRITERIA_COURSES = 'courses_completed'
    CRITERIA_LEVEL = 'level'
    CRITERIA_CHOICES = [
        (CRITERIA_LESSONS, 'Lessons completed'),
        (CRITERIA_STREAK, 'Streak days'),
        (CRITERIA_COURSES, 'Courses completed'),
        (CRITERIA_LEVEL, 'Level reached'),
    ]

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=80)
    emoji = models.CharField(max_length=8)
    description = models.CharField(max_length=255)
    criteria_type = models.CharField(max_length=32, choices=CRITERIA_CHOICES)
    threshold = models.PositiveIntegerField()
    tier = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = 'gamification_badges'
        ordering = ['tier', 'threshold']

    def __str__(self):
        return f"{self.emoji} {self.name}"


class UserBadge(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='badges',
    )
    badge = models.ForeignKey(Badge, on_delete=models.CASCADE, related_name='awards')
    awarded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'gamification_user_badges'
        unique_together = ['user', 'badge']
        ordering = ['-awarded_at']

    def __str__(self):
        return f"{self.user} — {self.badge}"
```

```python
# apps/gamification/admin.py
from django.contrib import admin
from .models import GamificationProfile, XPEvent, Badge, UserBadge


@admin.register(GamificationProfile)
class GamificationProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'level', 'total_xp', 'current_streak', 'leaderboard_opt_out')
    search_fields = ('user__email',)


@admin.register(XPEvent)
class XPEventAdmin(admin.ModelAdmin):
    list_display = ('user', 'event_type', 'points', 'course', 'created_at')
    list_filter = ('event_type',)
    search_fields = ('user__email', 'idempotency_key')


@admin.register(Badge)
class BadgeAdmin(admin.ModelAdmin):
    list_display = ('emoji', 'name', 'criteria_type', 'threshold', 'tier')


@admin.register(UserBadge)
class UserBadgeAdmin(admin.ModelAdmin):
    list_display = ('user', 'badge', 'awarded_at')
    search_fields = ('user__email',)
```

Add the app to settings (place after `'apps.presentations',`):

```python
# config/settings/base.py  (local apps block)
    'apps.gamification',
```

Create a no-op signals module so `ready()` imports cleanly (real handlers land in Task 4):

```python
# apps/gamification/signals.py
"""post_save handlers wired in Task 4."""
```

- [ ] **Step 4: Make and run migrations**

Run:
```
venv/Scripts/python.exe manage.py makemigrations gamification
venv/Scripts/python.exe manage.py migrate
```
Expected: a `0001_initial` migration is created and applied with no errors.

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: PASS (2 tests).

- [ ] **Step 6: Checkpoint**

Run: `venv/Scripts/python.exe manage.py check`
Expected: `System check identified no issues`.

---

### Task 2: XP/level/streak/badge engine (`services.py`)

**Files:**
- Create: `apps/gamification/services.py`
- Test: `tests/test_gamification.py` (append)

**Interfaces:**
- Consumes: models + constants from Task 1.
- Produces:
  - `LESSON_XP = 10`, `DAILY_XP = 5`, `COURSE_XP = 100`.
  - `@dataclass AwardResult(created: bool, xp_delta: int, leveled_up: bool, old_level: int, new_level: int, new_badges: list[Badge])`.
  - `level_for_xp(xp: int) -> tuple[int, str, int, int | None]` — returns `(level, title, current_floor_xp, next_floor_xp_or_None)`. Pure, no DB.
  - `get_profile(user) -> GamificationProfile`.
  - `award_xp(user, event_type, points, *, course=None, ref='', key) -> AwardResult`.
  - `record_activity(user, today=None) -> AwardResult`.
  - `check_badges(user, profile) -> list[Badge]` (returns newly-awarded badges).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_gamification.py  (append)

@pytest.mark.django_db
def test_level_for_xp_boundaries():
    from apps.gamification.services import level_for_xp
    assert level_for_xp(0)[0] == 1
    assert level_for_xp(99)[0] == 1
    assert level_for_xp(100)[0] == 2          # 2nd tier starts at 100
    lvl, title, floor, nxt = level_for_xp(100)
    assert isinstance(title, str) and title
    assert floor == 100 and nxt is not None and nxt > 100


@pytest.mark.django_db
def test_award_xp_is_idempotent(student):
    from apps.gamification.services import award_xp, get_profile
    from apps.gamification.models import XPEvent
    r1 = award_xp(student, XPEvent.EVENT_LESSON, 10, key='lesson:x1')
    assert r1.created is True and r1.xp_delta == 10
    r2 = award_xp(student, XPEvent.EVENT_LESSON, 10, key='lesson:x1')
    assert r2.created is False and r2.xp_delta == 0
    assert get_profile(student).total_xp == 10
    assert XPEvent.objects.filter(user=student).count() == 1


@pytest.mark.django_db
def test_award_xp_levels_up(student):
    from apps.gamification.services import award_xp
    from apps.gamification.models import XPEvent
    r = award_xp(student, XPEvent.EVENT_COURSE, 100, key='course:c1')
    assert r.leveled_up is True
    assert r.old_level == 1 and r.new_level == 2


@pytest.mark.django_db
def test_record_activity_streak_transitions(student):
    import datetime
    from apps.gamification.services import record_activity, get_profile
    d0 = datetime.date(2026, 6, 1)
    record_activity(student, today=d0)
    assert get_profile(student).current_streak == 1
    # same day = no change
    record_activity(student, today=d0)
    assert get_profile(student).current_streak == 1
    # consecutive day = +1
    record_activity(student, today=d0 + datetime.timedelta(days=1))
    assert get_profile(student).current_streak == 2
    # gap = reset to 1, longest preserved
    record_activity(student, today=d0 + datetime.timedelta(days=5))
    p = get_profile(student)
    assert p.current_streak == 1 and p.longest_streak == 2
    # streak XP awarded once per day (3 distinct active days = 15 XP)
    assert p.total_xp == 15


@pytest.mark.django_db
def test_record_activity_mirrors_metadata(student):
    import datetime
    from apps.gamification.services import record_activity
    record_activity(student, today=datetime.date(2026, 6, 1))
    student.refresh_from_db()
    assert student.metadata.get('learning_streak') == 1


@pytest.mark.django_db
def test_badges_awarded_on_threshold(student):
    from apps.gamification.models import Badge, XPEvent, UserBadge
    from apps.gamification.services import award_xp
    Badge.objects.create(slug='first-steps', name='First Steps', emoji='🌱',
                         description='1 lesson', criteria_type=Badge.CRITERIA_LESSONS, threshold=1)
    r = award_xp(student, XPEvent.EVENT_LESSON, 10, key='lesson:y1')
    assert any(b.slug == 'first-steps' for b in r.new_badges)
    assert UserBadge.objects.filter(user=student, badge__slug='first-steps').count() == 1
    # re-checking does not double-award
    r2 = award_xp(student, XPEvent.EVENT_LESSON, 10, key='lesson:y2')
    assert all(b.slug != 'first-steps' for b in r2.new_badges)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.gamification.services'`.

- [ ] **Step 3: Implement the engine**

```python
# apps/gamification/services.py
"""Pure, idempotent gamification engine: XP, levels, streaks, badges."""
import datetime
import logging
from dataclasses import dataclass, field

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import GamificationProfile, XPEvent, Badge, UserBadge

logger = logging.getLogger(__name__)

LESSON_XP = 10
DAILY_XP = 5
COURSE_XP = 100

# (min_xp, level, title). Beyond the table, levels step every LEVEL_STEP XP.
LEVELS = [
    (0, 1, 'Novice'),
    (100, 2, 'Apprentice'),
    (250, 3, 'Learner'),
    (450, 4, 'Adept'),
    (700, 5, 'Scholar'),
    (1000, 6, 'Mentor'),
    (1400, 7, 'Expert'),
    (1900, 8, 'Master'),
    (2500, 9, 'Sage'),
    (3200, 10, 'Luminary'),
]
LEVEL_STEP = 1000  # XP per level past the table


@dataclass
class AwardResult:
    created: bool = False
    xp_delta: int = 0
    leveled_up: bool = False
    old_level: int = 1
    new_level: int = 1
    new_badges: list = field(default_factory=list)


def level_for_xp(xp):
    """Return (level, title, current_floor_xp, next_floor_xp_or_None)."""
    level, title, floor = 1, LEVELS[0][2], 0
    for min_xp, lvl, name in LEVELS:
        if xp >= min_xp:
            level, title, floor = lvl, name, min_xp
        else:
            return level, title, floor, min_xp
    # past the table
    top_xp, top_lvl, top_title = LEVELS[-1]
    extra = (xp - top_xp) // LEVEL_STEP
    level = top_lvl + extra
    floor = top_xp + extra * LEVEL_STEP
    return level, top_title, floor, floor + LEVEL_STEP


def get_profile(user):
    profile, _ = GamificationProfile.objects.get_or_create(user=user)
    return profile


def _completed_lessons(user):
    return XPEvent.objects.filter(user=user, event_type=XPEvent.EVENT_LESSON).count()


def _completed_courses(user):
    return XPEvent.objects.filter(user=user, event_type=XPEvent.EVENT_COURSE).count()


def check_badges(user, profile):
    """Award any seeded badges whose threshold is now met. Returns new Badges."""
    stats = {
        Badge.CRITERIA_LESSONS: _completed_lessons(user),
        Badge.CRITERIA_STREAK: profile.current_streak,
        Badge.CRITERIA_COURSES: _completed_courses(user),
        Badge.CRITERIA_LEVEL: profile.level,
    }
    held = set(UserBadge.objects.filter(user=user).values_list('badge_id', flat=True))
    new_badges = []
    for badge in Badge.objects.all():
        if badge.id in held:
            continue
        if stats.get(badge.criteria_type, 0) >= badge.threshold:
            _, created = UserBadge.objects.get_or_create(user=user, badge=badge)
            if created:
                new_badges.append(badge)
    return new_badges


@transaction.atomic
def award_xp(user, event_type, points, *, course=None, ref='', key):
    """Idempotent XP award keyed by `key`. Recomputes level + badges on a new event."""
    profile = get_profile(user)
    old_level = profile.level
    try:
        with transaction.atomic():
            event, created = XPEvent.objects.get_or_create(
                idempotency_key=key,
                defaults=dict(user=user, event_type=event_type, points=points,
                              course=course, ref=ref[:255]),
            )
    except IntegrityError:
        created = False
    if not created:
        return AwardResult(created=False, old_level=old_level, new_level=old_level)

    profile.total_xp += points
    profile.level = level_for_xp(profile.total_xp)[0]
    profile.save(update_fields=['total_xp', 'level', 'updated_at'])
    new_badges = check_badges(user, profile)
    return AwardResult(
        created=True, xp_delta=points,
        leveled_up=profile.level > old_level,
        old_level=old_level, new_level=profile.level,
        new_badges=new_badges,
    )


def record_activity(user, today=None):
    """Update the daily streak and award daily XP once per active day."""
    today = today or timezone.localdate()
    profile = get_profile(user)
    last = profile.last_activity_date
    if last == today:
        return AwardResult(old_level=profile.level, new_level=profile.level)
    if last == today - datetime.timedelta(days=1):
        profile.current_streak += 1
    else:
        profile.current_streak = 1
    profile.longest_streak = max(profile.longest_streak, profile.current_streak)
    profile.last_activity_date = today
    profile.save(update_fields=['current_streak', 'longest_streak',
                                'last_activity_date', 'updated_at'])
    # mirror to metadata so existing dashboard reads keep working
    try:
        meta = user.metadata or {}
        meta['learning_streak'] = profile.current_streak
        user.metadata = meta
        user.save(update_fields=['metadata'])
    except Exception:
        logger.warning('Could not mirror learning_streak for %s', user)
    return award_xp(user, XPEvent.EVENT_STREAK, DAILY_XP,
                    key=f'streak:{user.id}:{today.isoformat()}')
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: PASS (all engine tests green). Note: badges checked after streak update means streak-day badges are evaluated on the next award; that is acceptable.

- [ ] **Step 5: Checkpoint**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: all tests in the file pass.

---

### Task 3: Seeded badges + `seed_badges` command

**Files:**
- Create: `apps/gamification/management/__init__.py` (empty)
- Create: `apps/gamification/management/commands/__init__.py` (empty)
- Create: `apps/gamification/management/commands/seed_badges.py`
- Test: `tests/test_gamification.py` (append)

**Interfaces:**
- Consumes: `Badge` model.
- Produces: `manage.py seed_badges` — idempotent `update_or_create` of the 7 seeded badges; prints a count.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_gamification.py  (append)

@pytest.mark.django_db
def test_seed_badges_is_idempotent():
    from django.core.management import call_command
    from apps.gamification.models import Badge
    call_command('seed_badges')
    n = Badge.objects.count()
    assert n == 7
    assert Badge.objects.filter(slug='dedicated', threshold=7).exists()
    call_command('seed_badges')  # second run must not duplicate
    assert Badge.objects.count() == 7
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py::test_seed_badges_is_idempotent -q`
Expected: FAIL — `Unknown command: 'seed_badges'`.

- [ ] **Step 3: Implement the command**

```python
# apps/gamification/management/commands/seed_badges.py
from django.core.management.base import BaseCommand
from apps.gamification.models import Badge

BADGES = [
    ('first-steps',     'First Steps',       '🌱', 'Complete your first lesson',   Badge.CRITERIA_LESSONS, 1,  1),
    ('getting-going',   'Getting Going',     '📚', 'Complete 10 lessons',          Badge.CRITERIA_LESSONS, 10, 2),
    ('dedicated',       'Dedicated Learner', '🔥', 'Keep a 7-day streak',          Badge.CRITERIA_STREAK,  7,  2),
    ('unstoppable',     'Unstoppable',       '⚡', 'Keep a 30-day streak',         Badge.CRITERIA_STREAK,  30, 3),
    ('course-champion', 'Course Champion',   '🏆', 'Complete a whole course',      Badge.CRITERIA_COURSES, 1,  3),
    ('scholar',         'Scholar',           '🎓', 'Reach level 5',                Badge.CRITERIA_LEVEL,   5,  3),
    ('luminary',        'Luminary',          '🌟', 'Reach level 10',               Badge.CRITERIA_LEVEL,   10, 4),
]


class Command(BaseCommand):
    help = 'Seed the curated gamification badge set (idempotent).'

    def handle(self, *args, **opts):
        for slug, name, emoji, desc, crit, thr, tier in BADGES:
            Badge.objects.update_or_create(
                slug=slug,
                defaults=dict(name=name, emoji=emoji, description=desc,
                              criteria_type=crit, threshold=thr, tier=tier),
            )
        self.stdout.write(self.style.SUCCESS(f'Seeded {len(BADGES)} badges.'))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py::test_seed_badges_is_idempotent -q`
Expected: PASS.

- [ ] **Step 5: Seed the dev DB and Checkpoint**

Run: `venv/Scripts/python.exe manage.py seed_badges`
Expected: `Seeded 7 badges.`

---

### Task 4: Signal hooks (LessonProgress + Enrollment)

**Files:**
- Modify: `apps/gamification/signals.py` (replace placeholder)
- Test: `tests/test_gamification.py` (append)

**Interfaces:**
- Consumes: `services.award_xp`, `services.record_activity`, model constants, `progress.LessonProgress`, `courses.Enrollment`.
- Produces: side effects only — completing a lesson / completing an enrollment awards XP via the engine.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_gamification.py  (append)

@pytest.fixture
def course_with_lesson(db):
    from apps.courses.models import Course
    from apps.modules.models import Module
    from apps.lessons.models import Lesson
    c = Course.objects.create(title='Gam Course', slug='gam-course', status='published')
    m = Module.objects.create(course=c, title='M1', order=1)
    l = Lesson.objects.create(module=m, title='L1', content_type='text', order=1)
    return c, m, l


@pytest.mark.django_db
def test_lesson_completion_awards_xp(student, course_with_lesson):
    from apps.progress.models import LessonProgress
    from apps.gamification.services import get_profile
    from apps.gamification.models import XPEvent
    _, _, lesson = course_with_lesson
    LessonProgress.objects.create(student=student, lesson=lesson, is_completed=True)
    p = get_profile(student)
    # 10 (lesson) + 5 (daily activity from same save) = 15
    assert p.total_xp == 15
    assert XPEvent.objects.filter(user=student, event_type=XPEvent.EVENT_LESSON).count() == 1
    # re-save does not double-award the lesson
    lp = LessonProgress.objects.get(student=student, lesson=lesson)
    lp.save()
    assert XPEvent.objects.filter(user=student, event_type=XPEvent.EVENT_LESSON).count() == 1


@pytest.mark.django_db
def test_course_completion_awards_xp(student, course_with_lesson):
    from apps.courses.models import Enrollment
    from apps.gamification.models import XPEvent
    course, _, _ = course_with_lesson
    e = Enrollment.objects.create(student=student, course=course, status=Enrollment.STATUS_ACTIVE)
    assert not XPEvent.objects.filter(user=student, event_type=XPEvent.EVENT_COURSE).exists()
    e.status = Enrollment.STATUS_COMPLETED
    e.save()
    assert XPEvent.objects.filter(user=student, event_type=XPEvent.EVENT_COURSE, points=100).count() == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py::test_lesson_completion_awards_xp tests/test_gamification.py::test_course_completion_awards_xp -q`
Expected: FAIL (no XP awarded — signals are placeholders).

- [ ] **Step 3: Implement the signal handlers**

```python
# apps/gamification/signals.py
"""Award XP/streak/badges off the existing completion events.

Wrapped so a gamification failure never breaks the underlying save
(mirrors apps/certificates/signals.py).
"""
import logging
from django.db.models.signals import post_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)


@receiver(post_save, sender='progress.LessonProgress', dispatch_uid='gam_lessonprogress')
def on_lesson_progress(sender, instance, **kwargs):
    try:
        from . import services
        from .models import XPEvent
        services.record_activity(instance.student)
        if instance.is_completed:
            course = instance.lesson.module.course
            services.award_xp(
                instance.student, XPEvent.EVENT_LESSON, services.LESSON_XP,
                course=course, ref=instance.lesson.title,
                key=f'lesson:{instance.lesson_id}',
            )
    except Exception as e:
        logger.error('Gamification lesson hook failed: %s', e)


@receiver(post_save, sender='courses.Enrollment', dispatch_uid='gam_enrollment')
def on_enrollment(sender, instance, **kwargs):
    try:
        if instance.status != 'completed':
            return
        from . import services
        from .models import XPEvent
        services.award_xp(
            instance.student, XPEvent.EVENT_COURSE, services.COURSE_XP,
            course=instance.course, ref=instance.course.title,
            key=f'course:{instance.course_id}',
        )
    except Exception as e:
        logger.error('Gamification enrollment hook failed: %s', e)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: PASS (whole file).

- [ ] **Step 5: Checkpoint**

Run: `venv/Scripts/python.exe manage.py check`
Expected: no issues.

---

### Task 5: API — serializers, viewset, URLs

**Files:**
- Create: `apps/gamification/serializers.py`
- Create: `apps/gamification/views.py`
- Create: `apps/gamification/urls.py`
- Modify: `config/urls.py` (add `path('api/v1/', include('apps.gamification.urls'))` alongside the other app includes, ~line 187 after presentations)
- Test: `tests/test_gamification.py` (append)

**Interfaces:**
- Consumes: models + `services` from earlier tasks; `courses.Course`, `courses.Enrollment`.
- Produces REST endpoints (all `IsAuthenticated`):
  - `GET  /api/v1/gamification/me/`
  - `PATCH /api/v1/gamification/me/`  (body `{"leaderboard_opt_out": bool}`)
  - `GET  /api/v1/gamification/leaderboard/?course=<slug>`
  - `GET  /api/v1/gamification/badges/`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_gamification.py  (append)
from rest_framework.test import APIClient


@pytest.fixture
def auth_client(student):
    c = APIClient()
    c.force_authenticate(user=student)
    return c


@pytest.mark.django_db
def test_me_endpoint_returns_profile(auth_client, student):
    from apps.gamification.services import award_xp
    from apps.gamification.models import XPEvent
    award_xp(student, XPEvent.EVENT_COURSE, 100, key='course:m1')
    r = auth_client.get('/api/v1/gamification/me/')
    assert r.status_code == 200
    assert r.data['total_xp'] == 100
    assert r.data['level'] == 2
    assert 'level_title' in r.data and 'xp_for_next_level' in r.data
    assert r.data['leaderboard_opt_out'] is False


@pytest.mark.django_db
def test_me_patch_toggles_opt_out(auth_client, student):
    r = auth_client.patch('/api/v1/gamification/me/', {'leaderboard_opt_out': True}, format='json')
    assert r.status_code == 200
    assert r.data['leaderboard_opt_out'] is True


@pytest.mark.django_db
def test_me_requires_auth():
    r = APIClient().get('/api/v1/gamification/me/')
    assert r.status_code in (401, 403)


@pytest.mark.django_db
def test_leaderboard_ranks_enrolled_and_respects_opt_out(course_with_lesson):
    from django.contrib.auth import get_user_model
    from apps.courses.models import Enrollment
    from apps.gamification.services import award_xp
    from apps.gamification.models import XPEvent, GamificationProfile
    User = get_user_model()
    course, _, lesson = course_with_lesson

    a = User.objects.create_user(email='a@t.test', password='Pw123456!', first_name='A', last_name='A')
    b = User.objects.create_user(email='b@t.test', password='Pw123456!', first_name='B', last_name='B')
    for u in (a, b):
        Enrollment.objects.create(student=u, course=course, status=Enrollment.STATUS_ACTIVE)
    award_xp(a, XPEvent.EVENT_LESSON, 30, course=course, key='lesson:la')
    award_xp(b, XPEvent.EVENT_LESSON, 10, course=course, key='lesson:lb')
    GamificationProfile.objects.filter(user=b).update(leaderboard_opt_out=True)

    client = APIClient(); client.force_authenticate(user=a)
    r = client.get(f'/api/v1/gamification/leaderboard/?course={course.slug}')
    assert r.status_code == 200
    rows = r.data['results']
    ids = [row['user_id'] for row in rows]
    assert str(a.id) in [str(i) for i in ids]          # a is listed
    assert str(b.id) not in [str(i) for i in ids]       # b opted out -> hidden
    assert r.data['me']['xp'] == 30                      # requester sees own rank

    # opted-out requester still sees their own rank in `me`
    client_b = APIClient(); client_b.force_authenticate(user=b)
    rb = client_b.get(f'/api/v1/gamification/leaderboard/?course={course.slug}')
    assert rb.data['me']['xp'] == 10


@pytest.mark.django_db
def test_badges_endpoint_lists_earned_and_locked(auth_client, student):
    from django.core.management import call_command
    from apps.gamification.services import award_xp
    from apps.gamification.models import XPEvent
    call_command('seed_badges')
    award_xp(student, XPEvent.EVENT_LESSON, 10, key='lesson:bdg')
    r = auth_client.get('/api/v1/gamification/badges/')
    assert r.status_code == 200
    by_slug = {b['slug']: b for b in r.data}
    assert by_slug['first-steps']['earned'] is True
    assert by_slug['luminary']['earned'] is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -k "me_ or leaderboard or badges_endpoint" -q`
Expected: FAIL — 404 / URL not found.

- [ ] **Step 3: Implement serializers**

```python
# apps/gamification/serializers.py
from rest_framework import serializers
from .models import GamificationProfile, Badge, UserBadge
from . import services


class BadgeStatusSerializer(serializers.Serializer):
    slug = serializers.CharField()
    name = serializers.CharField()
    emoji = serializers.CharField()
    description = serializers.CharField()
    tier = serializers.IntegerField()
    earned = serializers.BooleanField()
    awarded_at = serializers.DateTimeField(allow_null=True)


class ProfileSerializer(serializers.ModelSerializer):
    level_title = serializers.SerializerMethodField()
    xp_into_level = serializers.SerializerMethodField()
    xp_for_next_level = serializers.SerializerMethodField()
    badges = serializers.SerializerMethodField()

    class Meta:
        model = GamificationProfile
        fields = ['total_xp', 'level', 'level_title', 'xp_into_level',
                  'xp_for_next_level', 'current_streak', 'longest_streak',
                  'leaderboard_opt_out', 'badges']
        read_only_fields = [f for f in fields if f != 'leaderboard_opt_out']

    def _lvl(self, obj):
        return services.level_for_xp(obj.total_xp)

    def get_level_title(self, obj):
        return self._lvl(obj)[1]

    def get_xp_into_level(self, obj):
        return obj.total_xp - self._lvl(obj)[2]

    def get_xp_for_next_level(self, obj):
        _, _, floor, nxt = self._lvl(obj)
        return None if nxt is None else nxt - floor

    def get_badges(self, obj):
        awards = (UserBadge.objects.filter(user=obj.user)
                  .select_related('badge').order_by('-awarded_at'))
        return [{
            'slug': a.badge.slug, 'name': a.badge.name, 'emoji': a.badge.emoji,
            'description': a.badge.description, 'tier': a.badge.tier,
            'earned': True, 'awarded_at': a.awarded_at,
        } for a in awards]
```

- [ ] **Step 4: Implement the viewset**

```python
# apps/gamification/views.py
from django.db.models import Sum
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.courses.models import Course, Enrollment
from .models import GamificationProfile, XPEvent, Badge, UserBadge
from .serializers import ProfileSerializer
from . import services

LEADERBOARD_LIMIT = 20


class GamificationViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['get', 'patch'])
    def me(self, request):
        profile = services.get_profile(request.user)
        if request.method == 'PATCH':
            opt = request.data.get('leaderboard_opt_out')
            if isinstance(opt, bool):
                profile.leaderboard_opt_out = opt
                profile.save(update_fields=['leaderboard_opt_out', 'updated_at'])
        return Response(ProfileSerializer(profile).data)

    @action(detail=False, methods=['get'])
    def badges(self, request):
        held = {
            a.badge_id: a.awarded_at
            for a in UserBadge.objects.filter(user=request.user)
        }
        out = []
        for b in Badge.objects.all():
            out.append({
                'slug': b.slug, 'name': b.name, 'emoji': b.emoji,
                'description': b.description, 'tier': b.tier,
                'earned': b.id in held, 'awarded_at': held.get(b.id),
            })
        return Response(out)

    @action(detail=False, methods=['get'])
    def leaderboard(self, request):
        slug = request.query_params.get('course')
        if not slug:
            return Response({'detail': 'course query param required.'},
                            status=status.HTTP_400_BAD_REQUEST)
        course = Course.objects.filter(slug=slug).first()
        if not course:
            return Response({'detail': 'Course not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Access policy mirrors course-search: enrolled students, or teachers+.
        is_staff = getattr(request.user, 'role', '') in ('teacher', 'admin', 'superadmin')
        enrolled = Enrollment.objects.filter(student=request.user, course=course).exists()
        if not (is_staff or enrolled):
            return Response({'detail': 'Not enrolled in this course.'},
                            status=status.HTTP_403_FORBIDDEN)

        # Sum course XP per user.
        rows = (XPEvent.objects.filter(course=course)
                .values('user_id').annotate(xp=Sum('points')).order_by('-xp'))
        opted_out = set(GamificationProfile.objects
                        .filter(leaderboard_opt_out=True)
                        .values_list('user_id', flat=True))

        from apps.accounts.models import User
        users = {u.id: u for u in User.objects.filter(
            id__in=[r['user_id'] for r in rows])}

        results, rank, me = [], 0, None
        for r in rows:
            uid = r['user_id']
            u = users.get(uid)
            if not u:
                continue
            rank += 1
            entry = {
                'rank': rank, 'user_id': str(uid),
                'display_name': u.get_full_name() or u.email,
                'avatar': u.avatar.url if u.avatar else None,
                'xp': r['xp'] or 0, 'is_me': uid == request.user.id,
            }
            if uid == request.user.id:
                me = entry
            if uid not in opted_out:
                results.append(entry)
        return Response({'results': results[:LEADERBOARD_LIMIT], 'me': me})
```

Note: `rank` counts every scorer (including opted-out users) so a visible rank is the user's true standing; opted-out users are simply omitted from `results` but the requester's own `me` entry is always returned.

- [ ] **Step 5: Wire URLs**

```python
# apps/gamification/urls.py
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from .views import GamificationViewSet

router = DefaultRouter()
router.register(r'gamification', GamificationViewSet, basename='gamification')

urlpatterns = [path('', include(router.urls))]
```

In `config/urls.py`, add alongside the other `api/v1/` app includes (e.g. right after the presentations include):

```python
    path('api/v1/', include('apps.gamification.urls')),
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: PASS (whole file, including API tests).

- [ ] **Step 7: Checkpoint**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q && venv/Scripts/python.exe manage.py check`
Expected: all gamification tests pass; no system check issues.

---

### Task 6: Enrich the lesson-complete response with a gamification snapshot

**Files:**
- Modify: `apps/lessons/views.py` (the flat `complete` action, around lines 169-191)
- Test: `tests/test_gamification.py` (append)

**Interfaces:**
- Consumes: `services.get_profile`, `services.level_for_xp`, `UserBadge`.
- Produces: the existing `POST /api/v1/lessons/<id>/complete/` JSON gains a `gamification` block: `{total_xp, level, level_title, current_streak, recent_badges:[{slug,name,emoji}]}`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_gamification.py  (append)

@pytest.mark.django_db
def test_complete_response_includes_gamification(course_with_lesson):
    from django.contrib.auth import get_user_model
    from apps.courses.models import Enrollment
    from django.core.management import call_command
    User = get_user_model()
    course, _, lesson = course_with_lesson
    call_command('seed_badges')
    u = User.objects.create_user(email='c@t.test', password='Pw123456!', first_name='C', last_name='C')
    Enrollment.objects.create(student=u, course=course, status=Enrollment.STATUS_ACTIVE)

    client = APIClient(); client.force_authenticate(user=u)
    r = client.post(f'/api/v1/lessons/{lesson.id}/complete/')
    assert r.status_code == 200
    g = r.data['gamification']
    assert g['total_xp'] >= 10
    assert g['level_title']
    assert any(b['slug'] == 'first-steps' for b in g['recent_badges'])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py::test_complete_response_includes_gamification -q`
Expected: FAIL — `KeyError: 'gamification'`.

- [ ] **Step 3: Implement the response enrichment**

In `apps/lessons/views.py`, locate the flat `complete` action that ends with
`return Response({'detail': 'Lesson marked complete.', 'is_completed': True})`
and replace that return with:

```python
        # Gamification snapshot (signals have already awarded XP/badges by now).
        from apps.gamification import services as gam
        from apps.gamification.models import UserBadge
        from django.utils import timezone as _tz
        from datetime import timedelta as _td
        gp = gam.get_profile(request.user)
        recent = (UserBadge.objects.filter(
                    user=request.user, awarded_at__gte=_tz.now() - _td(seconds=15))
                  .select_related('badge'))
        return Response({
            'detail': 'Lesson marked complete.',
            'is_completed': True,
            'gamification': {
                'total_xp': gp.total_xp,
                'level': gp.level,
                'level_title': gam.level_for_xp(gp.total_xp)[1],
                'current_streak': gp.current_streak,
                'recent_badges': [
                    {'slug': a.badge.slug, 'name': a.badge.name, 'emoji': a.badge.emoji}
                    for a in recent
                ],
            },
        })
```

(The 15-second window surfaces badges just unlocked by this completion for a toast; it is a display heuristic only — the canonical record is `UserBadge`.)

- [ ] **Step 4: Run test to verify it passes**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py::test_complete_response_includes_gamification -q`
Expected: PASS.

- [ ] **Step 5: Checkpoint**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: whole file passes.

---

### Task 7: Student dashboard UI (XP / level / streak / badges)

**Files:**
- Modify: `templates/dashboard/_dash_student.html`
- Test: covered by the smoke script in Task 9 (templates are not unit-tested here).

**Interfaces:**
- Consumes: `GET /api/v1/gamification/me/`.
- Produces: a "Your progress" card rendered from an Alpine component.

- [ ] **Step 1: Inspect the existing partial**

Run: `venv/Scripts/python.exe - <<'PY'`
```python
print(open('templates/dashboard/_dash_student.html', encoding='utf-8').read()[:1500])
PY
```
Confirm whether it already declares an `x-data` root and how it fetches via `Auth.apiFetch` (match the existing pattern in the file).

- [ ] **Step 2: Add the gamification card**

Insert near the top of the student dashboard content (after the welcome/heading block), an Alpine island. Use the repo's existing fetch helper (`Auth.apiFetch`, already used across dashboards):

```html
<!-- Gamification: XP / level / streak / badges -->
<section x-data="gamificationCard()" x-init="load()" x-cloak class="al-card" style="margin-bottom:1rem;">
  <template x-if="loaded">
    <div>
      <div style="display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap;">
        <div>
          <div style="font-size:.8rem;color:var(--t-muted);text-transform:uppercase;letter-spacing:.08em;">Level <span x-text="p.level"></span></div>
          <div style="font-size:1.25rem;font-weight:700;" x-text="p.level_title"></div>
        </div>
        <div style="text-align:right;">
          <div style="font-size:1.25rem;font-weight:700;" x-text="p.total_xp + ' XP'"></div>
          <div style="font-size:.85rem;color:var(--t-muted);">🔥 <span x-text="p.current_streak"></span>-day streak</div>
        </div>
      </div>
      <div style="height:8px;background:var(--t-border);border-radius:999px;margin:.6rem 0;overflow:hidden;">
        <div :style="'height:100%;border-radius:999px;background:var(--t-primary);width:' + pctToNext() + '%'"></div>
      </div>
      <div style="display:flex;gap:.4rem;flex-wrap:wrap;">
        <template x-for="b in p.badges.slice(0,8)" :key="b.slug">
          <span :title="b.name + ' — ' + b.description" style="font-size:1.4rem;" x-text="b.emoji"></span>
        </template>
        <span x-show="!p.badges.length" style="font-size:.85rem;color:var(--t-muted);">Complete a lesson to earn your first badge 🌱</span>
      </div>
    </div>
  </template>
</section>

<script>
function gamificationCard() {
  return {
    loaded: false,
    p: { level: 1, level_title: '', total_xp: 0, current_streak: 0, xp_into_level: 0, xp_for_next_level: null, badges: [] },
    async load() {
      try {
        const r = await Auth.apiFetch('/api/v1/gamification/me/');
        if (r && r.ok) { this.p = await r.json(); this.loaded = true; }
      } catch (e) { /* gamification is non-critical; fail silent */ }
    },
    pctToNext() {
      if (!this.p.xp_for_next_level) return 100;
      return Math.min(100, Math.round(this.p.xp_into_level / this.p.xp_for_next_level * 100));
    },
  };
}
</script>
```

If the file already loads `player.js` or has a `{% load static %}` quirk, follow the existing conventions in that file (note: `dashboard/index.html` uses literal `/static/...` paths — `Auth.apiFetch` is global from `base.html`, no import needed).

- [ ] **Step 3: Restart the dev server (template cache)**

Stop and restart the runserver process so the edited template is reloaded.

- [ ] **Step 4: Manual smoke**

Log in as a student, open `/dashboard/`, confirm the "Level / XP / streak / badges" card renders without console errors. (Automated in Task 9.)

- [ ] **Step 5: Checkpoint**

Run: `venv/Scripts/python.exe manage.py check`
Expected: no issues.

---

### Task 8: Per-course leaderboard panel on the course page

**Files:**
- Modify: `templates/courses/detail.html`
- Test: covered by Task 9 smoke script.

**Interfaces:**
- Consumes: `GET /api/v1/gamification/leaderboard/?course=<slug>`.
- Produces: a leaderboard panel showing top scorers + the student's own rank.

- [ ] **Step 1: Locate the course slug + a sidebar/aside insertion point**

Run: `venv/Scripts/python.exe - <<'PY'`
```python
s = open('templates/courses/detail.html', encoding='utf-8').read()
import re
for m in re.finditer(r'slug|course\.slug|x-data', s):
    print(m.start(), s[m.start():m.start()+60].replace('\n',' '))
PY
```
Identify how the course slug is exposed to JS (e.g. a `data-slug` attribute or a template variable `{{ course.slug }}`).

- [ ] **Step 2: Add the leaderboard panel**

Insert into the course detail sidebar/aside (near the existing course metadata):

```html
<!-- Per-course leaderboard -->
<section x-data="courseLeaderboard('{{ course.slug }}')" x-init="load()" x-cloak class="al-card" style="margin-top:1rem;">
  <h3 style="font-size:.95rem;font-weight:700;margin-bottom:.5rem;">🏆 Leaderboard</h3>
  <template x-if="loaded && rows.length">
    <ol style="list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:.35rem;">
      <template x-for="row in rows" :key="row.user_id">
        <li :style="'display:flex;align-items:center;gap:.5rem;padding:.3rem .4rem;border-radius:8px;' + (row.is_me ? 'background:var(--t-primary-soft,rgba(29,78,216,.08));font-weight:700;' : '')">
          <span style="width:1.4rem;text-align:right;color:var(--t-muted);" x-text="row.rank"></span>
          <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" x-text="row.display_name"></span>
          <span style="color:var(--t-primary);" x-text="row.xp + ' XP'"></span>
        </li>
      </template>
    </ol>
  </template>
  <div x-show="loaded && me && !rows.some(r => r.is_me)" style="margin-top:.5rem;font-size:.85rem;color:var(--t-muted);">
    Your rank: <strong x-text="'#' + me.rank"></strong> · <span x-text="me.xp + ' XP'"></span>
  </div>
  <div x-show="loaded && !rows.length && !me" style="font-size:.85rem;color:var(--t-muted);">No scores yet — be the first!</div>
</section>

<script>
function courseLeaderboard(slug) {
  return {
    slug, loaded: false, rows: [], me: null,
    async load() {
      try {
        const r = await Auth.apiFetch('/api/v1/gamification/leaderboard/?course=' + encodeURIComponent(this.slug));
        if (r && r.ok) { const d = await r.json(); this.rows = d.results || []; this.me = d.me; this.loaded = true; }
      } catch (e) { /* non-critical */ }
    },
  };
}
</script>
```

- [ ] **Step 3: Restart the dev server**

Stop/restart runserver to clear the template cache.

- [ ] **Step 4: Manual smoke**

As an enrolled student, open the course page and confirm the leaderboard panel renders (or shows the empty state) without console errors.

- [ ] **Step 5: Checkpoint**

Run: `venv/Scripts/python.exe manage.py check`
Expected: no issues.

---

### Task 9: End-to-end smoke verify + full-suite check

**Files:**
- Create: `gamification_verify.py` (repo root, mirrors `flashcards_verify.py`)

**Interfaces:**
- Consumes: a running dev server + seeded badges; the test student account.
- Produces: a pass/fail smoke report over the live endpoints + dashboard/course UI.

- [ ] **Step 1: Write the smoke script**

```python
# gamification_verify.py
"""End-to-end smoke test for gamification (XP / badges / leaderboard).

Run against a server:  BASE=http://127.0.0.1:8031 venv/Scripts/python.exe gamification_verify.py
Requires: seed_badges already run; a student account that is enrolled in the
populated test course (ai-and-machine-learning-for-beginners).
"""
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE = os.environ.get('BASE', 'http://127.0.0.1:8001')
COURSE = os.environ.get('COURSE', 'ai-and-machine-learning-for-beginners')
EMAIL = os.environ.get('EMAIL', 'uitest@passmark.test')
PASSWORD = os.environ.get('PASSWORD', 'UiTest1234!')

passed, failed = 0, 0
def ok(name, cond):
    global passed, failed
    print(('PASS ' if cond else 'FAIL ') + name)
    if cond: passed += 1
    else: failed += 1

def api(path, token, method='GET', body=None):
    h = {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token}
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    return json.loads(urllib.request.urlopen(req).read())

def token():
    req = urllib.request.Request(
        BASE + '/api/v1/auth/login/',
        data=json.dumps({'email': EMAIL, 'password': PASSWORD}).encode(),
        headers={'Content-Type': 'application/json'}, method='POST')
    return json.loads(urllib.request.urlopen(req).read())['access']

for _ in range(40):
    try:
        urllib.request.urlopen(BASE + '/login/', timeout=2); break
    except Exception:
        time.sleep(1)

t = token()
me = api('/api/v1/gamification/me/', t)
ok('me/ returns level+xp', 'level' in me and 'total_xp' in me)
ok('me/ has level_title', bool(me.get('level_title')))

badges = api('/api/v1/gamification/badges/', t)
ok('badges/ lists 7 seeded', len(badges) == 7)
ok('badges/ has earned flag', all('earned' in b for b in badges))

lb = api('/api/v1/gamification/leaderboard/?course=' + COURSE, t)
ok('leaderboard returns results+me', 'results' in lb and 'me' in lb)

patched = api('/api/v1/gamification/me/', t, method='PATCH', body={'leaderboard_opt_out': True})
ok('opt-out toggles', patched.get('leaderboard_opt_out') is True)
api('/api/v1/gamification/me/', t, method='PATCH', body={'leaderboard_opt_out': False})  # reset

with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page()
    pg.goto(BASE + '/login/')
    pg.fill('input[type=email]', EMAIL)
    pg.fill('input[type=password]', PASSWORD)
    pg.click('button[type=submit]')
    pg.wait_for_timeout(1500)
    pg.goto(BASE + '/dashboard/')
    pg.wait_for_timeout(1500)
    ok('dashboard shows XP card', pg.locator («text=XP»).first.is_visible() if False else ('XP' in pg.content()))
    b.close()

print(f'\n{passed} passed, {failed} failed')
sys.exit(1 if failed else 0)
```

(Replace the placeholder `«text=XP»` line with a real selector during implementation — the simplest robust check is `'XP' in pg.content()`, already used above; remove the dead `if False` expression and keep `ok('dashboard shows XP card', 'XP' in pg.content())`.)

- [ ] **Step 2: Start a fresh server, seed, and run the smoke script**

Run (in order):
```
venv/Scripts/python.exe manage.py seed_badges
venv/Scripts/python.exe manage.py runserver 8031   # background
BASE=http://127.0.0.1:8031 venv/Scripts/python.exe gamification_verify.py
```
Expected: `N passed, 0 failed`. If the test student isn't enrolled in `$COURSE`, enroll them first (or set `COURSE`/`EMAIL` env vars to a valid pair).

- [ ] **Step 3: Run the full gamification unit suite**

Run: `venv/Scripts/python.exe -m pytest tests/test_gamification.py -q`
Expected: all tests pass.

- [ ] **Step 4: Regression — run the broader suite**

Run: `venv/Scripts/python.exe -m pytest -q`
Expected: no NEW failures introduced by gamification (pre-existing flakes noted in memory — slides/ebook — are acceptable).

- [ ] **Step 5: Final Checkpoint**

Run: `venv/Scripts/python.exe manage.py check`
Expected: no issues. Update `PROGRESS.md` / `README.md` gamification lines from "in progress" to "Done (v1)".

---

## Self-Review

**Spec coverage:**
- XP events (lesson/streak/course) → Tasks 2, 4. ✓
- Per-course leaderboard + opt-out → Tasks 5 (API), 8 (UI). ✓
- Seeded auto-awarded badges → Tasks 2 (`check_badges`), 3 (seed). ✓
- Levels derived from XP → Task 2 (`level_for_xp`). ✓
- Streak implemented + metadata mirror → Task 2 (`record_activity`). ✓
- Signals robust across offline sync (idempotency) → Tasks 1 (unique key), 2, 4. ✓
- API endpoints (`me` GET/PATCH, `leaderboard`, `badges`) → Task 5. ✓
- UI surfaces (dashboard, course page, lesson-complete toast data) → Tasks 6, 7, 8. ✓
- Testing (pytest + verify script) → all tasks + Task 9. ✓
- Out-of-scope items (quiz XP, admin badge UI, global leaderboard) → not implemented. ✓

**Placeholder scan:** Task 9's smoke script contains an intentionally-flagged placeholder line with explicit replacement instructions; all other steps contain complete code. No `TBD`/`TODO` in implementation steps.

**Type consistency:** `AwardResult`, `level_for_xp` 4-tuple, `award_xp(..., key=)`, `record_activity(user, today=None)`, `XPEvent.EVENT_*`, `Badge.CRITERIA_*`, `get_profile`, `check_badges` — names are consistent across Tasks 2, 4, 5, 6. Leaderboard response shape `{results, me}` matches between Task 5 (tests + view) and Task 8 (UI consumer). Profile fields (`total_xp`, `level`, `level_title`, `xp_into_level`, `xp_for_next_level`, `current_streak`, `badges`) match between Task 5 serializer and Task 7 consumer.
