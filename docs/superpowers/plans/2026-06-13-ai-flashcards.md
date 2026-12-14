# AI Flashcards (SM-2 Spaced Repetition) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let learners build per-lesson spaced-repetition flashcards — created manually or AI-generated from the lesson's own content — scheduled by SM-2, with full offline review.

**Architecture:** A new owned `Flashcard` model holds inline SM-2 state. The scheduler lives in one place — a pure `apply_sm2` function in `apps/lessons/services.py`. A `FlashcardViewSet` exposes owner-scoped CRUD + a `review/` action (idempotent under offline replay via `last_review_client_id`) + a cheap `due_count/`. AI generation is a new `ai_tutor/services/flashcards.py` mirroring the existing `generate_quiz`. The frontend adds a Flashcards tab (an Alpine factory in `player.js`) whose review grading flows through the WS4 offline outbox (`Auth.apiFetchQueued`).

**Tech Stack:** Django 5 / DRF, SQLite (dev), vanilla JS + Alpine.js, the `ai_tutor` Ollama client, WS4 offline (`AlOffline`/`AlSync`/`apiFetchQueued`), Playwright + pytest.

---

## Conventions for this plan

- **This repo is NOT a git repository** (`git rev-parse` fails). The standard "Commit" step is replaced
  by a **Checkpoint** step: run the named verification and confirm green before moving on. Do not run `git`.
- **Use PowerShell for Python/Django** (`& venv\Scripts\python.exe ...`); the Bash tool's `tail`/`head`
  are unavailable here. Pipe long output to a file then read it, or use `Select-Object -Last N`.
- **Dev server caches templates** — after editing any template or JS, restart the server. Check for
  orphans first: `Get-NetTCPConnection -LocalPort <port> -State Listen`.
- Test account (student): `uitest@passmark.test` / `UiTest1234!`. Populated course slug:
  `ai-and-machine-learning-for-beginners`.
- `player.js` cache-buster is currently `?v=11` in THREE templates (`templates/lessons/player.html`,
  `templates/courses/detail.html`, `templates/dashboard/index.html`); this plan bumps all three to
  `?v=12` exactly once (Task 5).
- Run the suite: `& venv\Scripts\python.exe -m pytest -q`. Current baseline: **247 passed**.
- Migration numbers in `apps/lessons/migrations/` go up to `0005`; the Flashcard migration is **0006**.

## File structure

**New files**
- `apps/lessons/services.py` — `apply_sm2(state, grade, now=None) -> dict`. Pure, no DB. The ONLY home of the SM-2 algorithm.
- `ai_tutor/services/flashcards.py` — `generate_flashcards(lesson, model=None) -> list[dict]`. Wraps the Ollama client; raises on AI-down/parse-failure.
- `tests/test_flashcards.py` — pytest for SM-2, the API, review dedupe/scoping, and mocked generation.
- `flashcards_verify.py` (repo root) — Playwright end-to-end smoke test (honors `BASE` env).

**Modified files**
- `apps/lessons/models.py` — new `Flashcard` model + `from django.utils import timezone` import.
- `apps/lessons/migrations/0006_flashcard.py` — via makemigrations.
- `apps/lessons/serializers.py` — `FlashcardSerializer`.
- `apps/lessons/views.py` — `FlashcardViewSet`; `generate_flashcards` action on `FlatLessonViewSet`.
- `config/api_router.py` — register `flashcards` route.
- `static/js/lessons/player.js` — `flashcardsPanel()` factory; review-mode keyboard guard; `?v` bump consumers.
- `templates/lessons/_workspace_tabs.html` — Flashcards tab button + panel markup.
- `templates/lessons/player.html` — `?v=11`→`?v=12`.
- `templates/courses/detail.html` — "Review due cards (N)" button; `?v=11`→`?v=12`.
- `templates/dashboard/index.html` — "N cards due" chip; `?v=11`→`?v=12`.

---

## Task 1: `Flashcard` model + SM-2 pure function

**Files:**
- Create: `apps/lessons/services.py`
- Modify: `apps/lessons/models.py`
- Create: `apps/lessons/migrations/0006_flashcard.py` (via makemigrations)
- Test: `tests/test_flashcards.py`

- [ ] **Step 1: Write the failing SM-2 test**

Create `tests/test_flashcards.py`:

```python
import uuid
import pytest
from datetime import timedelta
from django.utils import timezone

from apps.lessons.services import apply_sm2


def test_sm2_first_good_sets_interval_1():
    state = {'easiness': 2.5, 'interval_days': 0, 'repetitions': 0}
    out = apply_sm2(state, 'good')
    assert out['repetitions'] == 1
    assert out['interval_days'] == 1
    assert out['easiness'] == 2.5          # q=4 leaves EF unchanged


def test_sm2_second_good_sets_interval_6():
    state = {'easiness': 2.5, 'interval_days': 1, 'repetitions': 1}
    out = apply_sm2(state, 'good')
    assert out['repetitions'] == 2
    assert out['interval_days'] == 6


def test_sm2_third_good_multiplies_by_easiness():
    state = {'easiness': 2.5, 'interval_days': 6, 'repetitions': 2}
    out = apply_sm2(state, 'good')
    assert out['repetitions'] == 3
    assert out['interval_days'] == 15      # round(6 * 2.5)


def test_sm2_easy_raises_easiness():
    state = {'easiness': 2.5, 'interval_days': 0, 'repetitions': 0}
    out = apply_sm2(state, 'easy')         # q=5
    assert round(out['easiness'], 2) == 2.6


def test_sm2_hard_lowers_easiness_and_shrinks_interval():
    state = {'easiness': 2.5, 'interval_days': 6, 'repetitions': 2}
    out = apply_sm2(state, 'hard')         # q=3
    assert round(out['easiness'], 2) == 2.36
    assert out['interval_days'] == round(round(6 * 2.36) * 0.8)  # hard *0.8, min 1


def test_sm2_easiness_floor_is_1_3():
    state = {'easiness': 1.3, 'interval_days': 1, 'repetitions': 1}
    out = apply_sm2(state, 'hard')
    assert out['easiness'] >= 1.3


def test_sm2_again_resets():
    now = timezone.now()
    state = {'easiness': 2.5, 'interval_days': 15, 'repetitions': 3}
    out = apply_sm2(state, 'again', now=now)
    assert out['repetitions'] == 0
    assert out['interval_days'] == 0
    assert out['easiness'] == 2.5          # unchanged
    assert abs((out['due_at'] - (now + timedelta(minutes=10))).total_seconds()) < 2


def test_sm2_invalid_grade_raises():
    with pytest.raises(ValueError):
        apply_sm2({'easiness': 2.5, 'interval_days': 0, 'repetitions': 0}, 'nope')
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `& venv\Scripts\python.exe -m pytest tests/test_flashcards.py -q`
Expected: FAIL — `apps.lessons.services` / `apply_sm2` does not exist (ImportError).

- [ ] **Step 3: Implement `apply_sm2`**

Create `apps/lessons/services.py`:

```python
"""Spaced-repetition scheduling for flashcards.

The SM-2 algorithm lives here and ONLY here (no DB access) so it is unit-testable
and there is exactly one implementation. Views load a card, call apply_sm2 with the
card's current state, and persist the returned fields.
"""
from datetime import timedelta
from django.utils import timezone

# grade → SM-2 quality (q). "again" is handled specially (reset), never via the EF formula.
GRADE_Q = {'again': 2, 'hard': 3, 'good': 4, 'easy': 5}


def apply_sm2(state, grade, now=None):
    """Return the new SM-2 state dict for a card graded `grade`.

    `state` needs: easiness (float), interval_days (int), repetitions (int).
    Returns: easiness, interval_days, repetitions, due_at, last_reviewed_at.
    """
    if grade not in GRADE_Q:
        raise ValueError(f"invalid grade: {grade!r}")
    now = now or timezone.now()
    easiness = float(state.get('easiness', 2.5))
    interval = int(state.get('interval_days', 0))
    reps = int(state.get('repetitions', 0))

    if grade == 'again':
        return {
            'easiness': easiness,            # unchanged
            'interval_days': 0,
            'repetitions': 0,
            'due_at': now + timedelta(minutes=10),
            'last_reviewed_at': now,
        }

    q = GRADE_Q[grade]
    easiness = easiness + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    easiness = max(1.3, round(easiness, 2))

    reps += 1
    if reps == 1:
        interval = 1
    elif reps == 2:
        interval = 6
    else:
        interval = round(interval * easiness)

    if grade == 'hard':
        interval = max(1, round(interval * 0.8))

    return {
        'easiness': easiness,
        'interval_days': interval,
        'repetitions': reps,
        'due_at': now + timedelta(days=interval),
        'last_reviewed_at': now,
    }
```

- [ ] **Step 4: Run the SM-2 test to verify it passes**

Run: `& venv\Scripts\python.exe -m pytest tests/test_flashcards.py -q`
Expected: 8 passed.

- [ ] **Step 5: Add the `Flashcard` model**

In `apps/lessons/models.py`, change the import block at the top:

```python
import uuid
from django.db import models
from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify
```

Append at the END of `apps/lessons/models.py`:

```python
class Flashcard(models.Model):
    """A per-student spaced-repetition card for a lesson (owned, not shared)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='flashcards'
    )
    lesson = models.ForeignKey(
        'lessons.Lesson', on_delete=models.CASCADE, related_name='flashcards'
    )

    front = models.TextField()
    back = models.TextField()
    ai_generated = models.BooleanField(default=False)

    # SM-2 state
    easiness = models.DecimalField(max_digits=4, decimal_places=2, default=2.50)
    interval_days = models.PositiveIntegerField(default=0)
    repetitions = models.PositiveIntegerField(default=0)
    due_at = models.DateTimeField(default=timezone.now)
    last_reviewed_at = models.DateTimeField(null=True, blank=True)

    # Offline-first dedupe: a replayed review carrying the same client_id is a no-op.
    last_review_client_id = models.CharField(max_length=64, blank=True, default='')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'lesson_flashcards'
        ordering = ['due_at']
        indexes = [models.Index(fields=['user', 'due_at'])]

    def __str__(self):
        return f"{self.user} · {self.front[:40]}"
```

- [ ] **Step 6: Make + apply the migration**

Run: `& venv\Scripts\python.exe manage.py makemigrations lessons` then `& venv\Scripts\python.exe manage.py migrate`
Expected: migration `0006_flashcard` created and applied cleanly.

- [ ] **Step 7: Checkpoint**

Run: `& venv\Scripts\python.exe -m pytest -q`
Expected: 255 passed (247 baseline + 8 new). No regressions.

---

## Task 2: `FlashcardViewSet` — CRUD, `review/`, `due_count/`

**Files:**
- Modify: `apps/lessons/serializers.py`
- Modify: `apps/lessons/views.py`
- Modify: `config/api_router.py`
- Test: `tests/test_flashcards.py`

- [ ] **Step 1: Write the failing API tests**

Append to `tests/test_flashcards.py`:

```python
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.courses.models import Course
from apps.modules.models import Module
from apps.lessons.models import Lesson, Flashcard


@pytest.fixture
def student(db):
    return User.objects.create_user(
        email='fc-student@passmark.test', password='x', status='active', role='student',
    )


@pytest.fixture
def other_student(db):
    return User.objects.create_user(
        email='fc-other@passmark.test', password='x', status='active', role='student',
    )


@pytest.fixture
def lesson(db):
    course = Course.objects.create(title='C', slug='c-fc', status='published', description='d')
    module = Module.objects.create(course=course, title='M', order=1)
    return Lesson.objects.create(
        module=module, title='L', slug='l-fc', content_type='text',
        content='Photosynthesis converts light to chemical energy.',
        is_active=True, is_published=True,
    )


@pytest.fixture
def auth(student):
    c = APIClient(); c.force_authenticate(student); return c


def test_create_manual_card_is_owned(auth, student, lesson):
    r = auth.post('/api/v1/flashcards/',
                  {'lesson': str(lesson.id), 'front': 'Q', 'back': 'A'}, format='json')
    assert r.status_code == 201, r.content
    card = Flashcard.objects.get(id=r.data['id'])
    assert card.user_id == student.id
    assert card.ai_generated is False


def test_list_is_owner_scoped(auth, student, other_student, lesson):
    Flashcard.objects.create(user=student, lesson=lesson, front='mine', back='a')
    Flashcard.objects.create(user=other_student, lesson=lesson, front='theirs', back='b')
    r = auth.get(f'/api/v1/flashcards/?lesson={lesson.id}')
    fronts = [c['front'] for c in (r.data['results'] if 'results' in r.data else r.data)]
    assert 'mine' in fronts and 'theirs' not in fronts


def test_review_applies_sm2_and_sets_due(auth, student, lesson):
    card = Flashcard.objects.create(user=student, lesson=lesson, front='Q', back='A')
    r = auth.post(f'/api/v1/flashcards/{card.id}/review/', {'grade': 'good'}, format='json')
    assert r.status_code == 200, r.content
    card.refresh_from_db()
    assert card.repetitions == 1
    assert card.interval_days == 1


def test_review_replay_same_client_id_is_noop(auth, student, lesson):
    card = Flashcard.objects.create(user=student, lesson=lesson, front='Q', back='A')
    body = {'grade': 'good', 'client_id': str(uuid.uuid4())}
    auth.post(f'/api/v1/flashcards/{card.id}/review/', body, format='json')
    card.refresh_from_db(); first_due = card.due_at; first_reps = card.repetitions
    auth.post(f'/api/v1/flashcards/{card.id}/review/', body, format='json')   # replay
    card.refresh_from_db()
    assert card.repetitions == first_reps == 1
    assert card.due_at == first_due


def test_review_invalid_grade_400(auth, student, lesson):
    card = Flashcard.objects.create(user=student, lesson=lesson, front='Q', back='A')
    r = auth.post(f'/api/v1/flashcards/{card.id}/review/', {'grade': 'nope'}, format='json')
    assert r.status_code == 400


def test_review_other_users_card_404(auth, other_student, lesson):
    card = Flashcard.objects.create(user=other_student, lesson=lesson, front='Q', back='A')
    r = auth.post(f'/api/v1/flashcards/{card.id}/review/', {'grade': 'good'}, format='json')
    assert r.status_code == 404


def test_due_count(auth, student, lesson):
    Flashcard.objects.create(user=student, lesson=lesson, front='due', back='a')  # due_at=now
    future = timezone.now() + timezone.timedelta(days=5)
    Flashcard.objects.create(user=student, lesson=lesson, front='later', back='b', due_at=future)
    r = auth.get('/api/v1/flashcards/due_count/')
    assert r.status_code == 200
    assert r.data['count'] == 1
```

- [ ] **Step 2: Run to verify it fails**

Run: `& venv\Scripts\python.exe -m pytest tests/test_flashcards.py -q`
Expected: FAIL — 404s (route `flashcards` not registered).

- [ ] **Step 3: Add the serializer**

In `apps/lessons/serializers.py`, append:

```python
from .models import Flashcard


class FlashcardSerializer(serializers.ModelSerializer):
    class Meta:
        model = Flashcard
        fields = [
            'id', 'lesson', 'front', 'back', 'ai_generated',
            'easiness', 'interval_days', 'repetitions',
            'due_at', 'last_reviewed_at', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'ai_generated', 'easiness', 'interval_days', 'repetitions',
            'due_at', 'last_reviewed_at', 'created_at', 'updated_at',
        ]
```

(If `apps/lessons/serializers.py` already imports `from .models import ...`, fold `Flashcard` into
that existing import instead of adding a second import line.)

- [ ] **Step 4: Add the `FlashcardViewSet`**

In `apps/lessons/views.py`, add `Flashcard` to the models import and `FlashcardSerializer` to the
serializers import, then append this viewset (after `LessonNoteViewSet`):

```python
from django.utils import timezone   # already imported at top; keep one import only

class FlashcardViewSet(viewsets.ModelViewSet):
    """Owner-scoped spaced-repetition flashcards."""
    serializer_class = FlashcardSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = Flashcard.objects.filter(user=self.request.user).select_related('lesson')
        lesson_id = self.request.query_params.get('lesson')
        course = self.request.query_params.get('course')
        if lesson_id:
            qs = qs.filter(lesson_id=lesson_id)
        if course:
            qs = qs.filter(lesson__module__course__slug=course)
        if self.request.query_params.get('due') == '1':
            qs = qs.filter(due_at__lte=timezone.now())
        return qs

    def perform_create(self, serializer):
        serializer.save(user=self.request.user, ai_generated=False)

    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        from apps.lessons.services import apply_sm2
        card = self.get_object()   # 404 for non-owner (queryset is user-scoped)
        cid = (request.data.get('client_id') or '')[:64]
        if cid and cid == card.last_review_client_id:
            return Response(self.get_serializer(card).data, status=status.HTTP_200_OK)
        grade = request.data.get('grade')
        try:
            new_state = apply_sm2(
                {'easiness': float(card.easiness), 'interval_days': card.interval_days,
                 'repetitions': card.repetitions},
                grade,
            )
        except ValueError:
            return Response({'detail': 'Invalid grade.'}, status=status.HTTP_400_BAD_REQUEST)
        card.easiness = new_state['easiness']
        card.interval_days = new_state['interval_days']
        card.repetitions = new_state['repetitions']
        card.due_at = new_state['due_at']
        card.last_reviewed_at = new_state['last_reviewed_at']
        if cid:
            card.last_review_client_id = cid
        card.save()
        return Response(self.get_serializer(card).data)

    @action(detail=False, methods=['get'])
    def due_count(self, request):
        qs = Flashcard.objects.filter(user=request.user, due_at__lte=timezone.now())
        course = request.query_params.get('course')
        if course:
            qs = qs.filter(lesson__module__course__slug=course)
        return Response({'count': qs.count()})
```

(Confirm `from django.utils import timezone` is imported once at the top of `views.py` — it is, at
line 9. Do not add a duplicate.)

- [ ] **Step 5: Register the route**

In `config/api_router.py`, add `FlashcardViewSet` to the lessons import (line 13) and register it
next to the other lesson routes (after the `lesson-discussions` line ~48):

```python
router.register(r'flashcards', FlashcardViewSet, basename='flashcard')
```

- [ ] **Step 6: Run to verify the API tests pass**

Run: `& venv\Scripts\python.exe -m pytest tests/test_flashcards.py -q`
Expected: all passing (8 SM-2 + 7 API = 15).

- [ ] **Step 7: Checkpoint**

Run: `& venv\Scripts\python.exe -m pytest -q`
Expected: 262 passed. No regressions.

---

## Task 3: AI generation — service + lesson action

**Files:**
- Create: `ai_tutor/services/flashcards.py`
- Modify: `apps/lessons/views.py` (`generate_flashcards` action on `FlatLessonViewSet`)
- Test: `tests/test_flashcards.py`

- [ ] **Step 1: Write the failing generation tests**

Append to `tests/test_flashcards.py`:

```python
from unittest.mock import patch, MagicMock


def _mock_ollama(content):
    client = MagicMock()
    client.default_model = 'test-model'
    client.generate.return_value = MagicMock(content=content)
    return client


def test_generate_happy_path(auth, student, lesson):
    payload = '[{"front":"What is photosynthesis?","back":"Light to chemical energy."}]'
    with patch('ai_tutor.services.flashcards.get_ollama_client', return_value=_mock_ollama(payload)):
        r = auth.post(f'/api/v1/lessons/{lesson.id}/generate_flashcards/', {}, format='json')
    assert r.status_code == 201, r.content
    assert len(r.data) == 1
    card = Flashcard.objects.get(user=student, lesson=lesson)
    assert card.ai_generated is True


def test_generate_parses_prose_wrapped_json(auth, student, lesson):
    content = 'Sure! Here are your cards:\n[{"front":"Q1","back":"A1"}]\nHope that helps.'
    with patch('ai_tutor.services.flashcards.get_ollama_client', return_value=_mock_ollama(content)):
        r = auth.post(f'/api/v1/lessons/{lesson.id}/generate_flashcards/', {}, format='json')
    assert r.status_code == 201
    assert Flashcard.objects.filter(user=student, lesson=lesson, front='Q1').exists()


def test_generate_dedupes_existing_front(auth, student, lesson):
    Flashcard.objects.create(user=student, lesson=lesson, front='Q1', back='old')
    content = '[{"front":"q1","back":"new"},{"front":"Q2","back":"A2"}]'  # q1 dup (case-insensitive)
    with patch('ai_tutor.services.flashcards.get_ollama_client', return_value=_mock_ollama(content)):
        r = auth.post(f'/api/v1/lessons/{lesson.id}/generate_flashcards/', {}, format='json')
    assert r.status_code == 201
    assert Flashcard.objects.filter(user=student, lesson=lesson).count() == 2  # 1 old + 1 new (Q2)


def test_generate_ai_down_returns_503(auth, student, lesson):
    client = MagicMock()
    client.default_model = 'test-model'
    client.generate.side_effect = Exception('connection refused')
    with patch('ai_tutor.services.flashcards.get_ollama_client', return_value=client):
        r = auth.post(f'/api/v1/lessons/{lesson.id}/generate_flashcards/', {}, format='json')
    assert r.status_code == 503


def test_generate_empty_content_returns_400(auth, student, db):
    course = Course.objects.create(title='E', slug='c-empty-fc', status='published', description='d')
    module = Module.objects.create(course=course, title='M', order=1)
    empty = Lesson.objects.create(module=module, title='L', slug='l-empty-fc',
                                  content_type='text', is_active=True, is_published=True)
    r = auth.post(f'/api/v1/lessons/{empty.id}/generate_flashcards/', {}, format='json')
    assert r.status_code == 400
```

- [ ] **Step 2: Run to verify it fails**

Run: `& venv\Scripts\python.exe -m pytest tests/test_flashcards.py -k generate -q`
Expected: FAIL — `generate_flashcards` action 404 and `ai_tutor.services.flashcards` missing.

- [ ] **Step 3: Implement the generation service**

Create `ai_tutor/services/flashcards.py`:

```python
"""AI flashcard generation from lesson content (mirrors generate_quiz)."""
import json
import logging
import re

from .ollama_client import get_ollama_client

logger = logging.getLogger(__name__)

MAX_CARDS = 12
SOURCE_CHAR_LIMIT = 6000


def _source_text(lesson):
    parts = [lesson.summary or '', lesson.content or '', lesson.transcript or '']
    text = '\n\n'.join(p for p in parts if p).strip()
    return text[:SOURCE_CHAR_LIMIT]


def _parse_cards(raw):
    """Return a list of {'front','back'} dicts from a model response, or raise ValueError."""
    def coerce(data):
        cards = []
        for item in data:
            if isinstance(item, dict) and item.get('front') and item.get('back'):
                cards.append({'front': str(item['front']).strip(),
                              'back': str(item['back']).strip()})
        return cards

    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            data = data.get('cards') or data.get('flashcards') or []
        cards = coerce(data)
        if cards:
            return cards[:MAX_CARDS]
    except (json.JSONDecodeError, TypeError):
        pass

    # Fallback: extract the first [...] block (LLMs wrap JSON in prose).
    m = re.search(r'\[.*\]', raw, re.DOTALL)
    if m:
        cards = coerce(json.loads(m.group(0)))
        if cards:
            return cards[:MAX_CARDS]
    raise ValueError('no flashcards parsed from model output')


def generate_flashcards(lesson, model=None):
    """Generate up to MAX_CARDS {'front','back'} dicts for a lesson.

    Raises ValueError on empty source. Propagates exceptions when the model is
    unreachable; the caller maps those to a 503.
    """
    source = _source_text(lesson)
    if not source:
        raise ValueError('empty lesson content')

    client = get_ollama_client()
    prompt = (
        "You are creating study flashcards from the lesson material below.\n"
        f"Create up to {MAX_CARDS} concise question/answer flashcards that test understanding.\n"
        'Return ONLY a JSON array, no prose: [{"front": "question", "back": "answer"}].\n\n'
        f"LESSON:\n{source}"
    )
    response = client.generate(prompt=prompt, model=model or None, temperature=0.3)
    return _parse_cards(response.content)
```

- [ ] **Step 4: Add the lesson action**

In `apps/lessons/views.py`, inside `FlatLessonViewSet`, add a `generate_flashcards` action (after
`track`):

```python
    @action(detail=True, methods=['post'])
    def generate_flashcards(self, request, pk=None):
        """Generate AI flashcards from this lesson's content (owner = request.user)."""
        lesson = self.get_object()
        from ai_tutor.services.flashcards import generate_flashcards as gen
        from .models import Flashcard

        model = request.data.get('model') or None
        try:
            cards = gen(lesson, model=model)
        except ValueError as e:
            # Empty content vs. unparseable output: both surface as 400/503 distinctly.
            if 'empty' in str(e):
                return Response({'detail': 'This lesson has no text to generate from.'},
                                status=status.HTTP_400_BAD_REQUEST)
            return Response({'detail': 'The AI could not produce flashcards. Try again.'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except Exception:
            return Response(
                {'detail': 'The AI tutor is unavailable right now (the local model may be offline).'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE)

        existing = {f.lower() for f in Flashcard.objects.filter(
            user=request.user, lesson=lesson).values_list('front', flat=True)}
        created = []
        for c in cards:
            if c['front'].lower() in existing:
                continue
            existing.add(c['front'].lower())
            created.append(Flashcard(user=request.user, lesson=lesson,
                                     front=c['front'], back=c['back'], ai_generated=True))
        Flashcard.objects.bulk_create(created)

        from .serializers import FlashcardSerializer
        saved = Flashcard.objects.filter(user=request.user, lesson=lesson,
                                         ai_generated=True).order_by('-created_at')[:len(created)]
        return Response(FlashcardSerializer(saved, many=True).data, status=status.HTTP_201_CREATED)
```

- [ ] **Step 5: Run to verify generation tests pass**

Run: `& venv\Scripts\python.exe -m pytest tests/test_flashcards.py -q`
Expected: all passing (20 total).

- [ ] **Step 6: Checkpoint**

Run: `& venv\Scripts\python.exe -m pytest -q`
Expected: 267 passed. No regressions.

---

## Task 4: Flashcards tab — list, manual add, generate (frontend)

**Files:**
- Modify: `static/js/lessons/player.js` (new `flashcardsPanel()` factory)
- Modify: `templates/lessons/_workspace_tabs.html` (tab button + panel)

- [ ] **Step 1: Add the Flashcards tab**

The tab bar is data-driven: `_workspace_tabs.html` renders `<template x-for="tab in tabs()">`, and
`tabs()` is a method on `lessonPlayer` in `static/js/lessons/player.js` (~line 492). Add the
Flashcards entry after `notes`:

```javascript
    tabs() {
      const t = [{ id: 'overview', label: 'Overview' }];
      if (this.cues || (this.lesson.transcript || '').trim()) t.push({ id: 'transcript', label: 'Transcript' });
      t.push({ id: 'notes', label: 'Notes' });
      t.push({ id: 'flashcards', label: 'Flashcards' });
      t.push({ id: 'discussion', label: 'Discussion' });
      t.push({ id: 'resources', label: 'Resources' });
      return t;
    },
```

No markup change is needed in the tab bar itself (it loops over `tabs()`). Then add the panel
(Step 2).

- [ ] **Step 2: Add the Flashcards panel markup**

In `templates/lessons/_workspace_tabs.html`, after the NOTES pane `</div>`, add:

```html
<!-- ── FLASHCARDS ────────────────────────────────────────── -->
<div x-show="activeTab === 'flashcards'" role="tabpanel" aria-label="Flashcards" class="ws-pane"
     x-data="flashcardsPanel()" x-init="init()">

  <!-- toolbar -->
  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
    <button class="ws-btn-sm" @click="generate()" :disabled="generating">
      <span x-text="generating ? 'Generating… (local AI, ~30s)' : '✨ Generate with AI'"></span>
    </button>
    <button class="ws-btn-sm" @click="adding = !adding" x-text="adding ? 'Cancel' : '＋ Add card'"></button>
    <button class="ws-btn-sm" x-show="dueCards().length" @click="startReview()"
            x-text="'Review (' + dueCards().length + ')'"></button>
    <span style="font-size:12px;color:var(--t-muted2);margin-left:auto;"
          x-text="cards.length + ' card' + (cards.length === 1 ? '' : 's')"></span>
  </div>

  <!-- manual add form -->
  <div x-show="adding" x-cloak style="margin-bottom:12px;display:flex;flex-direction:column;gap:6px;">
    <textarea x-model="newFront" rows="2" placeholder="Front (question)"
              style="width:100%;background:var(--t-surf2);border:1px solid var(--t-border);border-radius:6px;padding:8px;font-size:13px;color:var(--t-text);"></textarea>
    <textarea x-model="newBack" rows="2" placeholder="Back (answer)"
              style="width:100%;background:var(--t-surf2);border:1px solid var(--t-border);border-radius:6px;padding:8px;font-size:13px;color:var(--t-text);"></textarea>
    <button class="ws-btn-sm" @click="addCard()" :disabled="!newFront.trim() || !newBack.trim()"
            style="align-self:flex-start;">Save card</button>
  </div>

  <p x-show="loading" style="font-size:12px;color:var(--t-muted2);padding:8px;">Loading…</p>
  <p x-show="!loading && !cards.length && !adding" style="font-size:12.5px;color:var(--t-muted2);padding:14px;text-align:center;">
    No flashcards yet. Generate some with AI or add your own.
  </p>

  <!-- card list -->
  <div x-show="!review.active" class="space-y-2">
    <template x-for="c in cards" :key="c.id">
      <div style="border:1px solid var(--t-border);border-radius:10px;padding:10px 12px;">
        <div style="display:flex;align-items:flex-start;gap:8px;">
          <div style="flex:1;min-width:0;">
            <p style="font-size:13px;font-weight:600;color:var(--t-text);white-space:pre-wrap;" x-text="c.front"></p>
            <p style="font-size:12.5px;color:var(--t-muted2);white-space:pre-wrap;margin-top:4px;" x-text="c.back"></p>
          </div>
          <span x-show="c.ai_generated" title="AI generated"
                style="font-size:10px;color:#7c3aed;flex-shrink:0;">✨ AI</span>
          <button class="ws-btn-sm" style="flex-shrink:0;" @click="deleteCard(c)">✕</button>
        </div>
        <div style="font-size:10px;color:var(--t-muted2);margin-top:4px;"
             x-text="dueLabel(c)"></div>
      </div>
    </template>
  </div>

  <!-- review mode (Task 5) -->
  <div x-show="review.active" x-cloak data-flashcard-review>
    <!-- filled in Task 5 -->
  </div>

  <p x-show="fcError" x-cloak style="margin-top:8px;font-size:12px;color:#ef4444;" x-text="fcError"></p>
</div>
```

- [ ] **Step 3: Add the `flashcardsPanel` factory (list/add/generate)**

In `static/js/lessons/player.js`, add a new factory function (place it after `notesPanel()`):

```javascript
/* ════════════════════════════════════════════════════════════════
   Flashcards panel (per lesson; review grading flows through the
   WS4 offline outbox so it works offline)
════════════════════════════════════════════════════════════════ */
function flashcardsPanel() {
  return {
    cards: [], loading: true, adding: false, generating: false,
    newFront: '', newBack: '', fcError: '',
    review: { active: false, queue: [], idx: 0, flipped: false, done: false },

    init() {
      this.load();
      this._onSynced = () => this.load();
      document.addEventListener('al:synced', this._onSynced);
      this._onSwap = () => {
        document.removeEventListener('al:synced', this._onSynced);
        window.__flashcardReview = false;
      };
      window.addEventListener('lesson-swap', this._onSwap);
    },

    async load() {
      const L = window.__lesson || {};
      if (!L.id) { this.loading = false; return; }
      try {
        const r = await Auth.apiFetch('/api/v1/flashcards/?lesson=' + L.id);
        if (r && r.ok) { const d = await r.json(); this.cards = d.results || d; }
      } catch {}
      this.loading = false;
    },

    dueCards() {
      const now = Date.now();
      return this.cards.filter((c) => new Date(c.due_at).getTime() <= now);
    },
    dueLabel(c) {
      const due = new Date(c.due_at).getTime();
      if (due <= Date.now()) return 'Due now';
      const days = Math.ceil((due - Date.now()) / 86400000);
      return 'Due in ' + days + ' day' + (days === 1 ? '' : 's');
    },

    async addCard() {
      const front = this.newFront.trim(), back = this.newBack.trim();
      if (!front || !back) return;
      try {
        const r = await Auth.apiFetch('/api/v1/flashcards/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lesson: window.__lesson.id, front, back }),
        });
        if (r && r.ok) { this.cards.push(await r.json()); this.newFront = ''; this.newBack = ''; this.adding = false; }
        else this.fcError = 'Could not save card.';
      } catch { this.fcError = 'Network error.'; }
    },

    async deleteCard(c) {
      const idx = this.cards.indexOf(c);
      this.cards.splice(idx, 1);
      try {
        const r = await Auth.apiFetch('/api/v1/flashcards/' + c.id + '/', { method: 'DELETE' });
        if (!r || !r.ok) this.cards.splice(idx, 0, c);
      } catch { this.cards.splice(idx, 0, c); }
    },

    async generate() {
      if (this.generating) return;
      if (!navigator.onLine) { this.fcError = 'Generation needs a connection.'; return; }
      this.generating = true; this.fcError = '';
      const model = localStorage.getItem('al_ai_model') || undefined;
      try {
        const r = await Auth.apiFetch('/api/v1/lessons/' + window.__lesson.id + '/generate_flashcards/', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(model ? { model } : {}),
        });
        if (r && r.ok) {
          const made = await r.json();
          this.cards = this.cards.concat(made);
          this.$dispatch('al:toast', { message: 'Added ' + made.length + ' AI flashcards.' });
        } else {
          const d = r ? await r.json().catch(() => ({})) : {};
          this.fcError = d.detail || 'Could not generate flashcards.';
          this.$dispatch('al:toast', { message: this.fcError, type: 'error' });
        }
      } catch { this.fcError = 'The AI tutor is unavailable right now.'; }
      this.generating = false;
    },

    // Review methods are added in Task 5.
  };
}
```

- [ ] **Step 4: Manual verification**

Restart the dev server (free the port first). Open a **text** lesson → Flashcards tab. Add a manual
card → it appears with "Due now". Reload → it persists. Delete → it disappears. (Generate is wired
but exercised in Task 7 / manual-only if Ollama is up.)

- [ ] **Step 5: Checkpoint**

Run: `& venv\Scripts\python.exe -m pytest -q` (267 — no backend change). Confirm no console errors on
the lesson page.

---

## Task 5: Review mode + offline grading; bump `player.js` to v12

**Files:**
- Modify: `static/js/lessons/player.js` (review methods + keyboard guard)
- Modify: `templates/lessons/_workspace_tabs.html` (review markup)
- Modify: `templates/lessons/player.html`, `templates/courses/detail.html`,
  `templates/dashboard/index.html` (`?v=11` → `?v=12`)

- [ ] **Step 1: Add the review methods to `flashcardsPanel`**

In `static/js/lessons/player.js`, replace the `// Review methods are added in Task 5.` line with:

```javascript
    startReview(queue) {
      const q = queue || this.dueCards();
      if (!q.length) { this.$dispatch('al:toast', { message: 'No cards due — nothing to review.' }); return; }
      this.review = { active: true, queue: q.slice(), idx: 0, flipped: false, done: false };
      window.__flashcardReview = true;
      this._onKey = (e) => this.onReviewKey(e);
      document.addEventListener('keydown', this._onKey);
    },
    endReview() {
      this.review.active = false;
      window.__flashcardReview = false;
      if (this._onKey) document.removeEventListener('keydown', this._onKey);
    },
    currentCard() { return this.review.queue[this.review.idx] || null; },
    flip() { this.review.flipped = !this.review.flipped; },

    async grade(g) {
      const card = this.currentCard();
      if (!card) return;
      // Route through the offline outbox; the server applies SM-2 (idempotent via client_id).
      Auth.apiFetchQueued('/api/v1/flashcards/' + card.id + '/review/', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ grade: g }),
      }, { kind: 'flashcard_review' });
      // Advance the session WITHOUT recomputing SM-2 in JS (backend is authoritative).
      this.review.idx += 1;
      this.review.flipped = false;
      if (this.review.idx >= this.review.queue.length) {
        this.review.done = true;
        window.__flashcardReview = false;
        if (this._onKey) document.removeEventListener('keydown', this._onKey);
      }
    },

    onReviewKey(e) {
      if (!this.review.active || this.review.done) return;
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || e.target.isContentEditable) return;
      if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); this.flip(); return; }
      if (!this.review.flipped) return;
      const map = { '1': 'again', '2': 'hard', '3': 'good', '4': 'easy' };
      if (map[e.key]) { e.preventDefault(); this.grade(map[e.key]); }
    },
```

- [ ] **Step 2: Guard the player shortcuts during review**

In `static/js/lessons/player.js`, in `lessonPlayer.onNavKey` (line ~404), add the guard as the first
line of the method body:

```javascript
    onNavKey(e) {
      if (window.__flashcardReview) return;
      const tag = (e.target.tagName || '').toLowerCase();
```

In `videoCtl.onKey` (the media keyboard handler, ~line 976), add the same guard near the top, right
after the input/textarea check:

```javascript
      if (window.__flashcardReview) return;
```

- [ ] **Step 3: Fill in the review markup**

In `templates/lessons/_workspace_tabs.html`, replace the review placeholder block
(`<!-- filled in Task 5 -->`) with:

```html
    <template x-if="!review.done">
      <div>
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">
          <span style="font-size:12px;color:var(--t-muted2);"
                x-text="(review.idx + 1) + ' / ' + review.queue.length"></span>
          <button class="ws-btn-sm" @click="endReview()">Exit review</button>
        </div>
        <div @click="flip()" role="button" tabindex="0" @keydown.enter.prevent="flip()"
             style="border:1px solid var(--t-border);border-radius:14px;padding:32px 20px;min-height:140px;
                    display:flex;align-items:center;justify-content:center;text-align:center;cursor:pointer;
                    background:var(--t-surf2);">
          <p style="font-size:15px;font-weight:600;color:var(--t-text);white-space:pre-wrap;"
             x-show="!review.flipped" x-text="currentCard() && currentCard().front"></p>
          <p style="font-size:14px;color:var(--t-text);white-space:pre-wrap;"
             x-show="review.flipped" x-text="currentCard() && currentCard().back"></p>
        </div>
        <p style="font-size:11px;color:var(--t-muted2);text-align:center;margin-top:8px;"
           x-show="!review.flipped">Click the card or press Space to flip</p>
        <div x-show="review.flipped" style="display:flex;gap:8px;justify-content:center;margin-top:12px;flex-wrap:wrap;">
          <button class="ws-btn-sm" @click="grade('again')">Again <span style="opacity:.6;">1</span></button>
          <button class="ws-btn-sm" @click="grade('hard')">Hard <span style="opacity:.6;">2</span></button>
          <button class="ws-btn-sm" @click="grade('good')">Good <span style="opacity:.6;">3</span></button>
          <button class="ws-btn-sm" @click="grade('easy')">Easy <span style="opacity:.6;">4</span></button>
        </div>
      </div>
    </template>
    <template x-if="review.done">
      <div style="text-align:center;padding:28px;">
        <div style="font-size:36px;margin-bottom:8px;">🎉</div>
        <p style="font-weight:600;">Review complete</p>
        <button class="ws-btn-sm" style="margin-top:12px;" @click="endReview()">Done</button>
      </div>
    </template>
```

- [ ] **Step 4: Bump `player.js` cache-buster in all three templates**

- `templates/lessons/player.html`: `player.js?v=11` → `player.js?v=12`
- `templates/courses/detail.html`: `/static/js/lessons/player.js?v=11` → `?v=12`
- `templates/dashboard/index.html`: `/static/js/lessons/player.js?v=11` → `?v=12`

- [ ] **Step 5: Manual verification (online + offline)**

Restart the server. Open a text lesson with ≥2 cards → Review → flip (Space), grade with keys 1–4 →
progress advances → "Review complete". Confirm the video/arrow shortcuts do NOT fire during review.
Then DevTools → Network → Offline: start a review, grade a card → IndexedDB `al_offline` → `outbox`
has a `flashcard_review` entry. Toggle online → it drains (`outbox` empties) and the card's `due_at`
updates after the list reloads.

- [ ] **Step 6: Checkpoint**

Run: `& venv\Scripts\python.exe -m pytest -q` (267). No console errors online or offline.

---

## Task 6: Course "Review due" button + dashboard chip

**Files:**
- Modify: `templates/courses/detail.html`
- Modify: `templates/dashboard/index.html`

- [ ] **Step 1: Course detail — load due count + button**

In `templates/courses/detail.html`, in the `courseDetail()` component script, add state + a loader,
and call it from `init()` (find the existing `init()` and append the call):

```javascript
    fcDue: 0,
    async loadFcDue() {
      try {
        const r = await Auth.apiFetch('/api/v1/flashcards/due_count/?course=' + this.slug);
        if (r && r.ok) this.fcDue = (await r.json()).count || 0;
      } catch {}
    },
```

Add `this.loadFcDue();` inside `init()` (after the course load). Then add the button near the
curriculum header (after the "Download all" block added in WS4):

```html
<div x-show="fcDue > 0" class="mt-2">
  <a :href="firstDueCardHref()" class="text-xs px-3 py-1.5 border border-border rounded-lg hover:bg-surf2 inline-block"
     x-text="'🃏 Review due cards (' + fcDue + ')'"></a>
</div>
```

And add the helper to the component:

```javascript
    firstDueCardHref() {
      // Open the first lesson on the Flashcards tab with a course-review flag.
      for (const m of (this.course.modules || []))
        for (const l of (m.lessons || []))
          return '/lessons/' + l.id + '/?tab=flashcards&review=course';
      return '#';
    },
```

- [ ] **Step 2: Honor `?tab=` and `?review=course` in the lesson workspace**

In `static/js/lessons/player.js`, in `lessonPlayer.init()` (after the deep-link `?t=` handling),
add:

```javascript
      // Deep links from course/dashboard: open a specific tab, optionally course-wide review.
      const sp = new URLSearchParams(window.location.search);
      const tab0 = sp.get('tab');
      if (tab0) this.activeTab = tab0;
      if (sp.get('review') === 'course') window.__fcCourseReview = this.lesson.course_slug || true;
```

In `flashcardsPanel.init()`, after `this.load();`, add a course-review kickoff:

```javascript
      if (window.__fcCourseReview) {
        const slug = window.__fcCourseReview; window.__fcCourseReview = false;
        this.startCourseReview(slug);
      }
```

And add the method to `flashcardsPanel`:

```javascript
    async startCourseReview(slug) {
      try {
        const r = await Auth.apiFetch('/api/v1/flashcards/?course=' +
          (slug === true ? (window.__lesson.course_slug || '') : slug) + '&due=1');
        if (r && r.ok) { const d = await r.json(); this.startReview(d.results || d); }
      } catch {}
    },
```

- [ ] **Step 3: Dashboard chip**

In `templates/dashboard/index.html`, in the `dashboard()` component add state + loader and call it
from wherever the dashboard initializes (it uses `x-data="dashboard()"`; add an `init()` call or
fold into the existing load). Add:

```javascript
      fcDue: 0,
      async loadFcDue() {
        try {
          const r = await Auth.apiFetch('/api/v1/flashcards/due_count/');
          if (r && r.ok) this.fcDue = (await r.json()).count || 0;
        } catch {}
      },
```

If `dashboard()` has no `init()`, add `x-init="loadFcDue()"` to the root `x-data="dashboard()"`
element; if it already has an init, append `this.loadFcDue();` there. Add the chip in the dashboard
header area:

```html
<a x-show="fcDue > 0" x-cloak href="#" @click.prevent="goToFirstDue()"
   class="text-xs px-3 py-1.5 rounded-full bg-sky/10 text-sky border border-sky/20"
   x-text="fcDue + ' cards due'"></a>
```

And the navigation helper (loads the first due card's lesson):

```javascript
      async goToFirstDue() {
        try {
          const r = await Auth.apiFetch('/api/v1/flashcards/?due=1');
          if (r && r.ok) {
            const d = await r.json(); const list = d.results || d;
            if (list.length) window.location.href = '/lessons/' + list[0].lesson + '/?tab=flashcards';
          }
        } catch {}
      },
```

- [ ] **Step 4: Manual verification**

With ≥1 due card in a course: the course page shows "Review due cards (N)" → clicking opens a lesson
on the Flashcards tab and starts a course-wide review. The dashboard shows "N cards due" → clicking
opens the first due card's lesson on the Flashcards tab. Both hide when count is 0.

- [ ] **Step 5: Checkpoint**

Run: `& venv\Scripts\python.exe -m pytest -q` (267). No console errors on course/dashboard pages.

---

## Task 7: `flashcards_verify.py` smoke test + final regression

**Files:**
- Create: `flashcards_verify.py` (repo root)

- [ ] **Step 1: Write the Playwright smoke test**

Create `flashcards_verify.py`:

```python
"""End-to-end smoke test for AI flashcards.
Run against a server with:  BASE=http://127.0.0.1:8031 python flashcards_verify.py
Uses a TEXT lesson in the populated course. The live "Generate with AI" step is
attempted only if Ollama responds; otherwise it is reported as SKIP (not FAIL).
"""
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE = os.environ.get('BASE', 'http://127.0.0.1:8001')
COURSE = 'ai-and-machine-learning-for-beginners'

for _ in range(40):
    try:
        urllib.request.urlopen(BASE + '/login/', timeout=2); break
    except Exception:
        time.sleep(1)

req = urllib.request.Request(
    BASE + '/api/v1/auth/login/',
    data=json.dumps({'email': 'uitest@passmark.test', 'password': 'UiTest1234!'}).encode(),
    headers={'Content-Type': 'application/json'}, method='POST')
tokens = json.loads(urllib.request.urlopen(req).read())
access = tokens.get('access') or tokens.get('access_token')
refresh = tokens.get('refresh') or tokens.get('refresh_token')

creq = urllib.request.Request(BASE + f'/api/v1/courses/{COURSE}/',
                              headers={'Authorization': 'Bearer ' + access})
course = json.loads(urllib.request.urlopen(creq).read())
text_id = None
for m in course.get('modules', []):
    for l in m.get('lessons', []):
        if l.get('content_type') == 'text' and not text_id: text_id = l['id']
assert text_id, 'need a text lesson in the course'

results, errors = [], []
def check(name, ok): results.append((name, bool(ok))); print(('PASS' if ok else 'FAIL'), '-', name)
def skip(name): print('SKIP', '-', name)

with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(
        user_data_dir=os.path.abspath('.pw_flash'), headless=True,
        viewport={'width': 1440, 'height': 900}, service_workers='allow')
    page = ctx.new_page()
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
    page.on('pageerror', lambda e: errors.append(str(e)))

    page.goto(BASE + '/login/')
    page.evaluate(f"""() => {{
        localStorage.setItem('access_token', {access!r});
        localStorage.setItem('refresh_token', {refresh!r});
    }}""")

    page.goto(BASE + f'/lessons/{text_id}/')
    page.wait_for_function("navigator.serviceWorker && navigator.serviceWorker.ready")
    page.wait_for_timeout(1500)

    # Add a manual card via the API (fast, deterministic) then assert it loads in the tab.
    page.evaluate(f"""async () => {{
        await Auth.apiFetch('/api/v1/flashcards/', {{
            method: 'POST', headers: {{'Content-Type': 'application/json'}},
            body: JSON.stringify({{ lesson: {text_id!r}, front: 'verify front', back: 'verify back' }}),
        }});
    }}""")
    page.click("text=Flashcards")
    page.wait_for_timeout(800)
    has_card = page.evaluate("() => document.body.innerText.includes('verify front')")
    check('manual card shows in flashcards tab', has_card)

    # Review it: start review, flip, grade Good → due_at moves into the future.
    page.evaluate("""async () => {
        const cmp = document.querySelector('[x-data]');  // panel scope handled below
    }""")
    # Drive review through the API-equivalent UI: click Review, flip, grade.
    started = page.evaluate("""() => {
        const btn = [...document.querySelectorAll('button')].find(b => b.textContent.trim().startsWith('Review ('));
        if (btn) { btn.click(); return true; } return false;
    }""")
    if started:
        page.wait_for_timeout(400)
        page.evaluate("""() => {
            const card = document.querySelector('[data-flashcard-review] [role=button]');
            if (card) card.click();   // flip
        }""")
        page.wait_for_timeout(300)
        page.evaluate("""() => {
            const g = [...document.querySelectorAll('[data-flashcard-review] button')]
                .find(b => b.textContent.trim().startsWith('Good'));
            if (g) g.click();
        }""")
        page.wait_for_timeout(800)
        moved = page.evaluate(f"""async () => {{
            const r = await Auth.apiFetch('/api/v1/flashcards/?lesson={text_id}');
            const d = await r.json(); const list = d.results || d;
            const c = list.find(x => x.front === 'verify front');
            return c && c.repetitions >= 1;
        }}""")
        check('review grades the card (repetitions >= 1)', moved)
    else:
        check('review grades the card (repetitions >= 1)', False)

    # Offline grade replays: add a 2nd card, go offline, grade it, come back online.
    page.evaluate(f"""async () => {{
        await Auth.apiFetch('/api/v1/flashcards/', {{
            method: 'POST', headers: {{'Content-Type': 'application/json'}},
            body: JSON.stringify({{ lesson: {text_id!r}, front: 'offline front', back: 'b' }}),
        }});
    }}""")
    page.reload(); page.wait_for_timeout(800)
    ctx.set_offline(True)
    queued = page.evaluate(f"""async () => {{
        const r = await Auth.apiFetchQueued('/api/v1/flashcards/0/review/', {{
            method: 'POST', headers: {{'Content-Type': 'application/json'}},
            body: JSON.stringify({{ grade: 'good' }}),
        }}, {{ kind: 'flashcard_review' }});
        return (await window.AlOffline.outboxCount()) > 0;
    }}""")
    check('flashcard review queues offline', queued)
    ctx.set_offline(False)
    page.evaluate("() => window.AlSync.drain()")
    page.wait_for_function("async () => (await window.AlOffline.outboxCount()) === 0", timeout=20000)
    check('offline review outbox drains', True)

    # Generate with AI — only if Ollama is reachable.
    gen = page.evaluate(f"""async () => {{
        try {{
            const r = await Auth.apiFetch('/api/v1/lessons/{text_id}/generate_flashcards/', {{
                method: 'POST', headers: {{'Content-Type': 'application/json'}}, body: '{{}}'
            }});
            return r.status;
        }} catch (e) {{ return 0; }}
    }}""")
    if gen == 201:
        check('AI generate created cards', True)
    elif gen in (503, 0):
        skip('AI generate (Ollama offline)')
    else:
        check('AI generate created cards', False)

    ctx.close()

print('\nconsole errors:', len(errors))
for e in errors[:12]: print('  ', e[:200])
failed = [n for n, ok in results if not ok]
print(f'\n{len(results) - len(failed)}/{len(results)} checks passed')
sys.exit(1 if failed else 0)
```

- [ ] **Step 2: Run it against a fresh server**

Check orphans, then start a server on a free port:
`& venv\Scripts\python.exe manage.py runserver 127.0.0.1:8031 --noreload` (background).
Then: `$env:BASE='http://127.0.0.1:8031'; & venv\Scripts\python.exe flashcards_verify.py`
Expected: all checks PASS (AI-generate may SKIP if Ollama is down), `console errors: 0`
(tolerate only the known-benign pptx-preview UMD log if a slides lesson is ever involved — none here).

- [ ] **Step 3: Fix and re-run until green**

If a check fails, inspect console/screenshots, fix the relevant Task's code, restart the server
(templates + JS are cached), and re-run. Clean up `.pw_flash` and stop the server when done.

- [ ] **Step 4: Final regression set**

Run all, against a running server on the chosen port where noted:
- `& venv\Scripts\python.exe -m pytest -q` → 267 passed.
- `$env:BASE='http://127.0.0.1:8031'; & venv\Scripts\python.exe ws_sweep.py` → lessons ok
  (the slides/ebook flakes documented in the WS4 work are pre-existing — not introduced here).
- `$env:BASE='http://127.0.0.1:8031'; & venv\Scripts\python.exe page_sweep.py` → 24/24.
- `$env:BASE='http://127.0.0.1:8031'; & venv\Scripts\python.exe offline_verify.py` → 7/7 (no regression).
- `$env:BASE='http://127.0.0.1:8031'; & venv\Scripts\python.exe flashcards_verify.py` → green.

Stop all dev servers (free the ports) when finished.

---

## Self-review notes (coverage check)

- Spec "Model + last_review_client_id" → Task 1.
- Spec "SM-2 pure function in services.py" → Task 1 (`apply_sm2`).
- Spec "FlashcardViewSet CRUD + review/ dedupe + due_count" → Task 2.
- Spec "generate_flashcards service mirroring generate_quiz + lesson action (400/503/dedupe)" → Task 3.
- Spec "Flashcards tab: generate / manual add / list / AI badge / due chip" → Task 4.
- Spec "Review mode: flip, Again/Hard/Good/Easy keys 1–4, progress, suppress player shortcuts, offline grading" → Task 5.
- Spec "course Review-due button + dashboard chip + ?review=course flow" → Task 6.
- Spec "pytest (SM-2/review/scoping/mocked generation) + flashcards_verify.py" → Tasks 1–3, 7.
- `player.js ?v=11`→`?v=12` bumped once across the three templates (Task 5).
- Offline review uses the existing WS4 outbox/`apiFetchQueued`; `offline-sync.js` generic replay
  already injects `client_id` — no sync-driver change (confirmed in WS4 code).
