# Labs Slice C2 — Lab Assignments & Server-Mediated Grading Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Teachers publish checkpointed notebooks as course assignments with sealed (server-only) hidden tests; students check/submit in Labs for a server-computed score that lands in the existing gradebook, with XP + lesson-progress roll-up on pass.

**Architecture:** Bridge models in `apps/labs` (`LabAssignment` 1:1 → `assignments.Assignment`, per-student `LabAssignmentAttempt` notebook, `LabSubmission` 1:1 → `AssignmentSubmission`). Hidden tests live only in `LabAssignment.sealed_content`; grading uses short-lived signed sessions (`django.core.signing`), the client executes in Pyodide, the server recomputes all points from sealed content. Pluggable `GradingBackend` seam for a future server runner.

**Tech Stack:** Django 5 + DRF, SQLite dev, Alpine.js + Pyodide client (`static/js/labs/labs-app.js`), pytest, live-Playwright `*_verify.py` convention.

**Spec:** `docs/superpowers/specs/2026-07-03-labs-c2-lab-assignments-design.md` — read it first.

## Global Constraints

- Python for ALL commands: `venv/Scripts/python.exe` (system Python lacks deps). Run from repo root `E:\passmark` (UPPERCASE `E:\` — lowercase drive path crashes the dev server).
- Tests: `venv/Scripts/python.exe -m pytest tests/ -x -q` must stay green (416 passing before this plan).
- `venv/Scripts/python.exe manage.py check` must stay clean; settings module is `config.settings.development` (default).
- The dev server CACHES templates — restart `runserver` after any `.html` edit. Static JS is fresh via `?v=` bumps.
- `sealed_content` must NEVER appear in any serializer payload — there is a dedicated leak test; keep it passing.
- No changes to `apps/assignments`, `apps/progress`, `apps/gamification` MODELS. Code-level additions allowed only where a task says so (XPEvent constant, grade-action hook, submission serializer field).
- Existing verify suites that must stay green at the end: `labs_sharing_verify.py`, `labs_autograder_verify.py`, `page_sweep.py` (all live-server scripts under repo root, honor `BASE`/`PASSMARK_BASE` env).
- Commit after every task (frequent commits); commit messages follow repo convention `feat(labs): ...` / `test(labs): ...`.

---

### Task 1: Bridge models + migration + admin

**Files:**
- Modify: `apps/labs/models.py` (append at end)
- Modify: `apps/labs/admin.py`
- Create: `apps/labs/migrations/0006_labassignment_labassignmentattempt_labsubmission.py` (generated)
- Test: `tests/test_lab_assignments.py` (new)

**Interfaces:**
- Produces: `LabAssignment(assignment, source_notebook, sealed_content, student_content, environment, total_points)`, `LabAssignmentAttempt(lab_assignment, student, notebook, latest_results, graded_at)` with `unique_together ['lab_assignment', 'student']`, `LabSubmission(submission, notebook_snapshot, check_results, backend='client-sealed')`. Related names: `assignment.lab`, `lab_assignment.attempts`, `submission.lab`.

- [ ] **Step 1: Write the failing test**

Create `tests/test_lab_assignments.py`:

```python
import pytest

from django.utils import timezone

from apps.accounts.models import User
from apps.assignments.models import Assignment, AssignmentSubmission
from apps.courses.models import Course, Enrollment
from apps.labs.models import (
    LabAssignment, LabAssignmentAttempt, LabSubmission, Notebook,
)

CKPT_CONTENT = {
    'cells': [
        {'id': 'c1', 'type': 'markdown', 'source': '# Task'},
        {'id': 'c2', 'type': 'code', 'source': 'def add(a,b):\n    return a+b',
         'checkpoint': {'kind': 'assert', 'test': 'assert add(2,3)==5', 'expected': '',
                        'match': 'exact', 'points': 2, 'hint': 'Check your +'}},
        {'id': 'c3', 'type': 'code', 'source': 'print(6)',
         'checkpoint': {'kind': 'output', 'test': '', 'expected': '6',
                        'match': 'exact', 'points': 1, 'hint': 'Print 6'}},
        {'id': 'c4', 'type': 'code', 'source': 'x=1',
         'checkpoint': {'kind': 'assert', 'test': '   ', 'expected': '', 'match': 'exact',
                        'points': 5, 'hint': ''}},   # INVALID (blank test) — dropped by seal
    ],
}


@pytest.fixture
def teacher(db):
    return User.objects.create_user(
        email='lab-teacher@passmark.test', password='x', status='active', role='teacher')


@pytest.fixture
def student(db):
    return User.objects.create_user(
        email='lab-student@passmark.test', password='x', status='active', role='student')


@pytest.fixture
def outsider(db):
    return User.objects.create_user(
        email='lab-outsider@passmark.test', password='x', status='active', role='student')


@pytest.fixture
def course(teacher):
    return Course.objects.create(title='Lab C', slug='lab-c', instructor=teacher)


@pytest.fixture
def enrollment(student, course):
    return Enrollment.objects.create(student=student, course=course, status='active')


@pytest.fixture
def source_nb(teacher):
    return Notebook.objects.create(title='Graded NB', owner=teacher, content=CKPT_CONTENT)


@pytest.fixture
def assignment(course, teacher):
    return Assignment.objects.create(
        course=course, title='Lab HW', description='d',
        due_date=timezone.now() + timezone.timedelta(days=7),
        max_score=100, passing_score=60, is_published=True)


@pytest.fixture
def lab_assignment(assignment, source_nb):
    from apps.labs.grading import seal_notebook
    sealed, student_content, total = seal_notebook(source_nb.content)
    return LabAssignment.objects.create(
        assignment=assignment, source_notebook=source_nb,
        sealed_content=sealed, student_content=student_content,
        environment='plain', total_points=total)


def test_models_roundtrip(lab_assignment, student, assignment):
    nb = Notebook.objects.create(title='Attempt', owner=student,
                                 content=lab_assignment.student_content)
    att = LabAssignmentAttempt.objects.create(
        lab_assignment=lab_assignment, student=student, notebook=nb)
    assert att.latest_results == {}
    assert att.graded_at is None
    assert lab_assignment.assignment.lab == lab_assignment
    sub = AssignmentSubmission.objects.create(assignment=assignment, student=student)
    ls = LabSubmission.objects.create(
        submission=sub, notebook_snapshot={'cells': []}, check_results={})
    assert ls.backend == 'client-sealed'
    assert sub.lab == ls


def test_attempt_unique_per_student(lab_assignment, student):
    nb = Notebook.objects.create(title='A', owner=student, content={})
    LabAssignmentAttempt.objects.create(
        lab_assignment=lab_assignment, student=student, notebook=nb)
    with pytest.raises(Exception):
        LabAssignmentAttempt.objects.create(
            lab_assignment=lab_assignment, student=student, notebook=nb)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py -x -q`
Expected: FAIL — `ImportError: cannot import name 'LabAssignment'`

- [ ] **Step 3: Add the models**

Append to `apps/labs/models.py`:

```python
class LabAssignment(models.Model):
    """Bridge: a checkpointed notebook published as a course assignment
    (design spec 2026-07-03 C2). Hidden tests live ONLY in sealed_content."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assignment = models.OneToOneField(
        'assignments.Assignment', on_delete=models.CASCADE, related_name='lab')
    # Provenance only — later edits to the source do NOT leak into the assignment.
    source_notebook = models.ForeignKey(
        Notebook, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='lab_assignments')
    sealed_content = models.JSONField(default=dict)    # full checkpoints; NEVER serialized
    student_content = models.JSONField(default=dict)   # checkpoints stripped to kind/points/hint
    environment = models.CharField(
        max_length=20, choices=Notebook.ENVIRONMENT_CHOICES, default='plain')
    total_points = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"LabAssignment<{self.assignment_id}>"


class LabAssignmentAttempt(models.Model):
    """One student's working notebook for a lab assignment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lab_assignment = models.ForeignKey(
        LabAssignment, on_delete=models.CASCADE, related_name='attempts')
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lab_attempts')
    notebook = models.ForeignKey(Notebook, on_delete=models.CASCADE, related_name='+')
    # Most recent server-recorded results: {cell_id: {status, points, max}}
    latest_results = models.JSONField(default=dict, blank=True)
    graded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ['lab_assignment', 'student']

    def __str__(self):
        return f"Attempt<{self.lab_assignment_id}:{self.student_id}>"


class LabSubmission(models.Model):
    """Lab extension of a generic AssignmentSubmission."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.OneToOneField(
        'assignments.AssignmentSubmission', on_delete=models.CASCADE, related_name='lab')
    notebook_snapshot = models.JSONField(default=dict)  # what the teacher reviews
    check_results = models.JSONField(default=dict)      # per-checkpoint results the score used
    backend = models.CharField(max_length=32, default='client-sealed')  # audit + plugability
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"LabSubmission<{self.submission_id}>"
```

- [ ] **Step 4: Stub `apps/labs/grading.py` so the fixture imports** (full implementation is Task 2; stub keeps Task 1 committable):

```python
"""Sealing + grading backends for lab assignments (design spec 2026-07-03 C2)."""


def seal_notebook(content):
    raise NotImplementedError  # Task 2
```

- [ ] **Step 5: Make migration, register admin, run checks**

```bash
venv/Scripts/python.exe manage.py makemigrations labs
venv/Scripts/python.exe manage.py check
```

Expected: one new migration `apps/labs/migrations/0006_*.py`; check clean.

Append to `apps/labs/admin.py` (match its existing `admin.site.register` style — read the file first):

```python
from .models import LabAssignment, LabAssignmentAttempt, LabSubmission

admin.site.register(LabAssignment)
admin.site.register(LabAssignmentAttempt)
admin.site.register(LabSubmission)
```

- [ ] **Step 6: Run the two model tests** — `test_models_roundtrip` still fails on `seal_notebook` NotImplementedError. Temporarily verify only the model bits pass by running:

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py::test_attempt_unique_per_student -x -q`
Expected: PASS (the unique test builds no LabAssignment fixture… it does — via `lab_assignment`. Both tests need Task 2's `seal_notebook`; that is fine — Task 1's deliverable is models + migration + clean `manage.py check`. Run `venv/Scripts/python.exe manage.py migrate labs` and `manage.py check` as the gate.)

- [ ] **Step 7: Commit**

```bash
git add apps/labs/models.py apps/labs/admin.py apps/labs/migrations/ apps/labs/grading.py tests/test_lab_assignments.py
git commit -m "feat(labs): C2 bridge models - LabAssignment, LabAssignmentAttempt, LabSubmission"
```

---

### Task 2: Sealing + ClientSealedBackend (`apps/labs/grading.py`)

**Files:**
- Modify: `apps/labs/grading.py` (replace the stub)
- Test: `tests/test_lab_assignments.py` (append)

**Interfaces:**
- Produces (used by Tasks 4–5):
  - `is_valid_checkpoint(cp) -> bool` — server twin of `AlGrader.isValidCheckpoint`.
  - `checkpoint_points(cp) -> int` (>= 1).
  - `seal_notebook(content) -> (sealed, student, total_points)` — `sealed` keeps only VALID checkpoints verbatim; `student` strips each valid checkpoint to `{'kind','points','hint','sealed': True}`; invalid checkpoints removed from BOTH; stored `check` results stripped from both; all other cell fields pass through.
  - `compute_results(sealed_content, client_results) -> {'results': {cell_id: {status, points, max}}, 'earned': int, 'possible': int}` — unknown cell ids dropped, missing checkpoints scored 0, points come ONLY from sealed content; client `status` accepted as `'pass'` only when exactly `'pass'`.
  - `class GradingBackend` (interface: `name`, `make_session(attempt) -> dict`, `accept_results(attempt, token, results) -> dict`), `class ClientSealedBackend(GradingBackend)` with `name = 'client-sealed'`, `get_backend() -> GradingBackend` (returns `ClientSealedBackend()`; honors optional `settings.LABS_GRADING_BACKEND` name later — YAGNI now, just return the client backend).
  - `GradingTokenError(Exception)` raised by `accept_results` on expired/tampered/mismatched tokens.
  - Token: `django.core.signing.dumps({'u': str(user_id), 'a': str(attempt_id)}, salt='labs.grading')`, verified with `max_age=300`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_lab_assignments.py`):

```python
# ── sealing + backend ────────────────────────────────────────────────

def test_seal_strips_tests_keeps_kind_points_hint(db):
    from apps.labs.grading import seal_notebook
    sealed, student_c, total = seal_notebook(CKPT_CONTENT)
    assert total == 3                                    # 2 + 1; invalid c4 dropped
    s_by_id = {c['id']: c for c in sealed['cells']}
    st_by_id = {c['id']: c for c in student_c['cells']}
    assert s_by_id['c2']['checkpoint']['test'] == 'assert add(2,3)==5'
    assert st_by_id['c2']['checkpoint'] == {
        'kind': 'assert', 'points': 2, 'hint': 'Check your +', 'sealed': True}
    assert st_by_id['c3']['checkpoint'] == {
        'kind': 'output', 'points': 1, 'hint': 'Print 6', 'sealed': True}
    assert st_by_id['c4'].get('checkpoint') is None      # invalid → stripped everywhere
    assert s_by_id['c4'].get('checkpoint') is None
    assert 'test' not in str(student_c)                  # belt & braces: no leak
    assert st_by_id['c1']['source'] == '# Task'          # non-checkpoint cells pass through


def test_compute_results_ignores_client_points_and_unknown_cells(db):
    from apps.labs.grading import compute_results, seal_notebook
    sealed, _, _ = seal_notebook(CKPT_CONTENT)
    out = compute_results(sealed, {
        'c2': {'status': 'pass', 'points': 999},   # client points ignored
        'c3': {'status': 'fail'},
        'zz': {'status': 'pass'},                  # unknown id dropped
    })
    assert out['results']['c2'] == {'status': 'pass', 'points': 2, 'max': 2}
    assert out['results']['c3'] == {'status': 'fail', 'points': 0, 'max': 1}
    assert 'zz' not in out['results']
    assert out['earned'] == 2 and out['possible'] == 3


def test_compute_results_missing_checkpoint_scores_zero(db):
    from apps.labs.grading import compute_results, seal_notebook
    sealed, _, _ = seal_notebook(CKPT_CONTENT)
    out = compute_results(sealed, {})
    assert out['results']['c2']['status'] == 'error'
    assert out['earned'] == 0 and out['possible'] == 3


def test_backend_session_roundtrip(lab_assignment, student, enrollment):
    from apps.labs.grading import get_backend
    nb = Notebook.objects.create(title='A', owner=student,
                                 content=lab_assignment.student_content)
    att = LabAssignmentAttempt.objects.create(
        lab_assignment=lab_assignment, student=student, notebook=nb)
    backend = get_backend()
    session = backend.make_session(att)
    assert set(session) == {'token', 'tests'}
    assert session['tests']['c2'] == {'kind': 'assert', 'test': 'assert add(2,3)==5'}
    assert session['tests']['c3'] == {'kind': 'output', 'expected': '6', 'match': 'exact'}
    out = backend.accept_results(att, session['token'], {'c2': {'status': 'pass'}})
    assert out['earned'] == 2


def test_backend_rejects_bad_tokens(lab_assignment, student, outsider):
    from apps.labs.grading import GradingTokenError, get_backend
    nb = Notebook.objects.create(title='A', owner=student,
                                 content=lab_assignment.student_content)
    att = LabAssignmentAttempt.objects.create(
        lab_assignment=lab_assignment, student=student, notebook=nb)
    nb2 = Notebook.objects.create(title='B', owner=outsider,
                                  content=lab_assignment.student_content)
    att2 = LabAssignmentAttempt.objects.create(
        lab_assignment=lab_assignment, student=outsider, notebook=nb2)
    backend = get_backend()
    token = backend.make_session(att)['token']
    with pytest.raises(GradingTokenError):
        backend.accept_results(att2, token, {})          # token bound to att, not att2
    with pytest.raises(GradingTokenError):
        backend.accept_results(att, token + 'x', {})     # tampered
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py -x -q`
Expected: FAIL — `NotImplementedError` from the stub.

- [ ] **Step 3: Implement `apps/labs/grading.py`** (replace file):

```python
"""Sealing + grading backends for lab assignments (design spec 2026-07-03 C2).

Hidden tests live ONLY in LabAssignment.sealed_content. The client executes in
Pyodide, but every point is recomputed here from sealed content — client-supplied
points are never trusted.
"""

import copy

from django.core import signing

TOKEN_SALT = 'labs.grading'
TOKEN_MAX_AGE = 300   # seconds — 5-minute grading sessions


class GradingTokenError(Exception):
    """Expired, tampered, or wrong-attempt grading token."""


def is_valid_checkpoint(cp):
    """Server twin of AlGrader.isValidCheckpoint (static/js/labs/grader.js)."""
    if not isinstance(cp, dict) or cp.get('kind') not in ('assert', 'output'):
        return False
    if cp['kind'] == 'assert':
        return bool(str(cp.get('test') or '').strip())
    return bool(str(cp.get('expected') if cp.get('expected') is not None else '').strip())


def checkpoint_points(cp):
    try:
        n = int(cp.get('points'))
    except (TypeError, ValueError):
        return 1
    return n if n >= 1 else 1


def seal_notebook(content):
    """Split authored content into (sealed, student, total_points).

    sealed: valid checkpoints kept verbatim; student: each valid checkpoint
    stripped to {kind, points, hint, sealed: True}. Invalid checkpoints are
    removed from BOTH; stored grading results ('check') never travel."""
    sealed = copy.deepcopy(content or {})
    student = copy.deepcopy(content or {})
    total = 0
    for s_cell, st_cell in zip(sealed.get('cells') or [], student.get('cells') or []):
        s_cell.pop('check', None)
        st_cell.pop('check', None)
        cp = s_cell.get('checkpoint')
        if not is_valid_checkpoint(cp):
            s_cell.pop('checkpoint', None)
            st_cell.pop('checkpoint', None)
            continue
        pts = checkpoint_points(cp)
        total += pts
        st_cell['checkpoint'] = {
            'kind': cp['kind'], 'points': pts,
            'hint': str(cp.get('hint') or ''), 'sealed': True,
        }
    return sealed, student, total


def sealed_checkpoints(sealed_content):
    """{cell_id: checkpoint} for every valid checkpoint in sealed content."""
    out = {}
    for cell in (sealed_content or {}).get('cells') or []:
        cp = cell.get('checkpoint')
        if cell.get('id') and is_valid_checkpoint(cp):
            out[cell['id']] = cp
    return out


def compute_results(sealed_content, client_results):
    """Authoritative scoring. Unknown cell ids are dropped; a checkpoint the
    client did not report is status 'error' with 0 points; points come only
    from sealed content."""
    client_results = client_results if isinstance(client_results, dict) else {}
    results, earned, possible = {}, 0, 0
    for cell_id, cp in sealed_checkpoints(sealed_content).items():
        maxp = checkpoint_points(cp)
        possible += maxp
        reported = client_results.get(cell_id)
        status = (reported or {}).get('status') if isinstance(reported, dict) else None
        if status == 'pass':
            results[cell_id] = {'status': 'pass', 'points': maxp, 'max': maxp}
            earned += maxp
        elif status in ('fail', 'error'):
            results[cell_id] = {'status': status, 'points': 0, 'max': maxp}
        else:
            results[cell_id] = {'status': 'error', 'points': 0, 'max': maxp}
    return {'results': results, 'earned': earned, 'possible': possible}


class GradingBackend:
    """Interface. A future ServerRunnerBackend (Phase-2 Docker stack) executes
    notebooks server-side and never issues client sessions."""

    name = ''

    def make_session(self, attempt):
        raise NotImplementedError

    def accept_results(self, attempt, token, results):
        raise NotImplementedError


class ClientSealedBackend(GradingBackend):
    name = 'client-sealed'

    def make_session(self, attempt):
        token = signing.dumps(
            {'u': str(attempt.student_id), 'a': str(attempt.id)}, salt=TOKEN_SALT)
        tests = {}
        for cell_id, cp in sealed_checkpoints(
                attempt.lab_assignment.sealed_content).items():
            if cp['kind'] == 'assert':
                tests[cell_id] = {'kind': 'assert', 'test': cp['test']}
            else:
                tests[cell_id] = {'kind': 'output', 'expected': cp['expected'],
                                  'match': cp.get('match') or 'exact'}
        return {'token': token, 'tests': tests}

    def accept_results(self, attempt, token, results):
        try:
            payload = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
        except signing.BadSignature as exc:   # SignatureExpired subclasses BadSignature
            raise GradingTokenError('Grading session expired or invalid.') from exc
        if payload.get('u') != str(attempt.student_id) or payload.get('a') != str(attempt.id):
            raise GradingTokenError('Grading session does not match this attempt.')
        return compute_results(attempt.lab_assignment.sealed_content, results)


def get_backend():
    return ClientSealedBackend()
```

- [ ] **Step 4: Run all tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py -x -q`
Expected: PASS (all Task 1 + Task 2 tests).

- [ ] **Step 5: Commit**

```bash
git add apps/labs/grading.py tests/test_lab_assignments.py
git commit -m "feat(labs): C2 sealing + client-sealed grading backend with signed sessions"
```

---

### Task 3: XP event + roll-up service

**Files:**
- Modify: `apps/gamification/models.py:27-35` (add EVENT_LAB constant + choice)
- Modify: `apps/gamification/services.py:13-15` (add LAB_XP)
- Create: `apps/labs/rollup.py`
- Test: `tests/test_lab_assignments.py` (append)

**Interfaces:**
- Consumes: `award_xp(user, event_type, points, *, course=None, ref='', key)` and `record_activity(user)` from `apps/gamification/services.py`; `LessonProgress` from `apps/progress/models.py` (`mark_completed()` sets is_completed/100%/completed_at).
- Produces: `rollup_pass(submission)` — idempotent; awards XP once per submission id, marks lesson progress complete when `assignment.lesson` is set; no-op unless `submission.is_passed`. `XPEvent.EVENT_LAB = 'lab_assignment_pass'`, `LAB_XP = 25`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_lab_assignments.py`):

```python
# ── roll-up ──────────────────────────────────────────────────────────

def _passed_submission(assignment, student, score=100):
    sub = AssignmentSubmission.objects.create(assignment=assignment, student=student)
    sub.score = score
    sub.calculate_grade()          # sets percentage + is_passed, saves
    return sub


def test_rollup_awards_xp_once(lab_assignment, assignment, student, enrollment):
    from apps.gamification.models import XPEvent
    from apps.labs.rollup import rollup_pass
    sub = _passed_submission(assignment, student)
    assert sub.is_passed is True
    rollup_pass(sub)
    rollup_pass(sub)               # idempotent — second call awards nothing
    events = XPEvent.objects.filter(user=student, event_type=XPEvent.EVENT_LAB)
    assert events.count() == 1
    assert events.first().points == 25
    assert events.first().idempotency_key == f'lab:{sub.id}'


def test_rollup_noop_when_not_passed(lab_assignment, assignment, student, enrollment):
    from apps.gamification.models import XPEvent
    from apps.labs.rollup import rollup_pass
    sub = _passed_submission(assignment, student, score=10)   # 10% < 60% passing
    assert sub.is_passed is False
    rollup_pass(sub)
    assert not XPEvent.objects.filter(user=student, event_type=XPEvent.EVENT_LAB).exists()


def test_rollup_marks_lesson_complete(lab_assignment, assignment, student, enrollment, course):
    from apps.labs.rollup import rollup_pass
    from apps.lessons.models import Lesson
    from apps.modules.models import Module
    from apps.progress.models import LessonProgress
    module = Module.objects.create(course=course, title='M1', order=1)
    lesson = Lesson.objects.create(module=module, title='L1', order=1)
    assignment.lesson = lesson
    assignment.save(update_fields=['lesson'])
    sub = _passed_submission(assignment, student)
    rollup_pass(sub)
    lp = LessonProgress.objects.get(student=student, lesson=lesson)
    assert lp.is_completed is True
```

NOTE for the implementer: check `apps/lessons/models.py` / `apps/modules/models.py` for the ACTUAL required fields of `Lesson`/`Module` before running (e.g. slug/content_type defaults) and adjust the two `objects.create(...)` lines so they satisfy NOT NULL fields — copy the pattern from an existing test such as `tests/test_lesson_workspace.py`.

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py -x -q -k rollup`
Expected: FAIL — `ModuleNotFoundError: No module named 'apps.labs.rollup'`

- [ ] **Step 3: Add the XP constant** — in `apps/gamification/models.py` change the XPEvent constants block to:

```python
    EVENT_LESSON = 'lesson_complete'
    EVENT_STREAK = 'daily_streak'
    EVENT_COURSE = 'course_complete'
    EVENT_LAB = 'lab_assignment_pass'
    EVENT_CHOICES = [
        (EVENT_LESSON, 'Lesson completed'),
        (EVENT_STREAK, 'Daily streak'),
        (EVENT_COURSE, 'Course completed'),
        (EVENT_LAB, 'Lab assignment passed'),
    ]
```

`event_type` is CharField(max_length=32) — 'lab_assignment_pass' is 19 chars. Django tracks `choices` changes: run `venv/Scripts/python.exe manage.py makemigrations gamification`; if it generates an AlterField choices-only migration, commit it.

In `apps/gamification/services.py` after `COURSE_XP = 100` add:

```python
LAB_XP = 25
```

- [ ] **Step 4: Create `apps/labs/rollup.py`**:

```python
"""Progress + gamification roll-up for passed lab submissions.

Called explicitly (no signals) from the two places is_passed can become True:
the lab submit view (apps/labs/views.py) and the teacher grade action
(apps/assignments/views.py, lazy import to avoid a cycle)."""


def rollup_pass(submission):
    """Idempotent: XP keyed by submission id; lesson completion is a no-op
    when already complete. Safe to call on every grade change."""
    if not submission.is_passed:
        return
    from apps.gamification.models import XPEvent
    from apps.gamification.services import LAB_XP, award_xp
    assignment = submission.assignment
    award_xp(submission.student, XPEvent.EVENT_LAB, LAB_XP,
             course=assignment.course, ref=str(submission.id),
             key=f'lab:{submission.id}')
    if assignment.lesson_id:
        from apps.progress.models import LessonProgress
        lp, _ = LessonProgress.objects.get_or_create(
            student=submission.student, lesson=assignment.lesson)
        if not lp.is_completed:
            lp.mark_completed()
```

- [ ] **Step 5: Run tests**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py -x -q`
Expected: PASS. Also run `venv/Scripts/python.exe -m pytest tests/test_gamification.py -x -q` — must stay green.

- [ ] **Step 6: Commit**

```bash
git add apps/gamification/ apps/labs/rollup.py tests/test_lab_assignments.py
git commit -m "feat(labs): C2 roll-up - lab XP event + lesson progress on pass"
```

---

### Task 4: API — serializer, LabAssignmentViewSet, snapshot endpoint, routing

**Files:**
- Modify: `apps/labs/serializers.py` (append)
- Modify: `apps/labs/views.py` (append + imports)
- Modify: `apps/labs/urls.py`
- Test: `tests/test_lab_assignments.py` (append)

**Interfaces:**
- Consumes: Task 2 `seal_notebook`, `get_backend`, `GradingTokenError`; Task 3 `rollup_pass`; existing `user_member_course_ids`, `snapshot_notebook` (apps/labs/services.py), `IsTeacherOrAbove` (apps/accounts/permissions.py), `AssignmentSubmission.calculate_grade()`, `LabsPagination` (apps/labs/views.py).
- Produces endpoints (all `/api/v1/`):
  - `POST labs/lab-assignments/` body `{notebook, course, due_date, max_score?, passing_score?, late_submission_allowed?, late_penalty_percent?, title?, description?}` → 201.
  - `GET labs/lab-assignments/` / `<id>/` — teacher: own-course + member; student: published + enrolled. Payload NEVER includes `sealed_content` or `student_content`.
  - `POST <id>/start/` → `{attempt_id, notebook_id}` (idempotent: 201 first, 200 after).
  - `POST <id>/grading_session/` → `{token, tests}`.
  - `POST <id>/grade/` body `{token, results}` → `{results, earned, possible}`.
  - `POST <id>/submit/` body `{token, results, content}` → `{submission_id, score, percentage, is_passed, is_late, status, earned, possible}` (201 first submit, 200 resubmit).
  - `POST <id>/reseal/` → 200, or 400 once submissions exist.
  - `GET labs/lab-submissions/<submission_id>/snapshot/` → `{title, environment, notebook_snapshot, check_results, backend}` (course instructor, admin, or owning student).

- [ ] **Step 1: Write the failing API tests** (append to `tests/test_lab_assignments.py`):

```python
# ── API ──────────────────────────────────────────────────────────────

from rest_framework.test import APIClient


@pytest.fixture
def client_for():
    def make(user):
        c = APIClient()
        c.force_authenticate(user)
        return c
    return make


def _publish(client, source_nb, course, **extra):
    body = {'notebook': str(source_nb.id), 'course': str(course.id),
            'due_date': (timezone.now() + timezone.timedelta(days=7)).isoformat(),
            'max_score': 100}
    body.update(extra)
    return client.post('/api/v1/labs/lab-assignments/', body, format='json')


def test_publish_creates_assignment_and_seals(teacher, source_nb, course, client_for):
    r = _publish(client_for(teacher), source_nb, course)
    assert r.status_code == 201, r.data
    la = LabAssignment.objects.get(id=r.data['id'])
    assert la.assignment.course_id == course.id
    assert la.assignment.is_published is True
    assert la.total_points == 3
    assert 'sealed_content' not in r.data          # THE leak test (create payload)


def test_publish_permission_matrix(student, teacher, source_nb, course, client_for, db):
    assert _publish(client_for(student), source_nb, course).status_code == 403
    other_teacher = User.objects.create_user(
        email='lab-t2@passmark.test', password='x', status='active', role='teacher')
    # teacher who does not manage the course
    assert _publish(client_for(other_teacher), source_nb, course).status_code == 403
    # course manager who does not own the notebook
    nb2 = Notebook.objects.create(title='N2', owner=other_teacher, content=CKPT_CONTENT)
    assert _publish(client_for(teacher), nb2, course).status_code == 403


def test_publish_rejects_zero_checkpoints(teacher, course, client_for):
    nb = Notebook.objects.create(
        title='Plain', owner=teacher,
        content={'cells': [{'id': 'c1', 'type': 'code', 'source': 'x=1'}]})
    assert _publish(client_for(teacher), nb, course).status_code == 400


def test_student_list_never_leaks_sealed(lab_assignment, student, enrollment, client_for):
    c = client_for(student)
    r = c.get('/api/v1/labs/lab-assignments/')
    rows = r.data['results'] if isinstance(r.data, dict) and 'results' in r.data else r.data
    assert str(lab_assignment.id) in [x['id'] for x in rows]
    d = c.get(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/')
    assert d.status_code == 200
    assert 'sealed_content' not in d.data
    assert 'assert add(2,3)==5' not in str(d.data)   # nested leak guard


def test_outsider_gets_404(lab_assignment, outsider, client_for):
    r = client_for(outsider).get(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/')
    assert r.status_code == 404


def test_start_is_idempotent(lab_assignment, student, enrollment, client_for):
    c = client_for(student)
    r1 = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/start/')
    r2 = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/start/')
    assert r1.status_code == 201 and r2.status_code == 200
    assert r1.data['notebook_id'] == r2.data['notebook_id']
    nb = Notebook.objects.get(id=r1.data['notebook_id'])
    assert nb.owner == student
    cps = [x.get('checkpoint') for x in nb.content['cells'] if x.get('checkpoint')]
    assert cps and all(cp.get('sealed') and 'test' not in cp for cp in cps)


def test_grade_flow_records_results(lab_assignment, student, enrollment, client_for):
    c = client_for(student)
    c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/start/')
    s = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/grading_session/')
    assert s.status_code == 200 and 'token' in s.data
    assert s.data['tests']['c2']['test'] == 'assert add(2,3)==5'
    g = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/grade/',
               {'token': s.data['token'],
                'results': {'c2': {'status': 'pass'}, 'c3': {'status': 'fail'}}},
               format='json')
    assert g.status_code == 200
    assert g.data['earned'] == 2 and g.data['possible'] == 3
    att = LabAssignmentAttempt.objects.get(lab_assignment=lab_assignment, student=student)
    assert att.latest_results['c2']['points'] == 2
    assert att.graded_at is not None


def test_grade_rejects_bad_token(lab_assignment, student, enrollment, client_for):
    c = client_for(student)
    c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/start/')
    r = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/grade/',
               {'token': 'garbage', 'results': {}}, format='json')
    assert r.status_code == 403


def test_submit_computes_score_and_rolls_up(lab_assignment, assignment, student,
                                            enrollment, client_for):
    from apps.gamification.models import XPEvent
    c = client_for(student)
    c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/start/')
    s = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/grading_session/')
    body = {'token': s.data['token'],
            'results': {'c2': {'status': 'pass'}, 'c3': {'status': 'pass'}},
            'content': {'cells': [{'id': 'c2', 'type': 'code',
                                   'source': 'def add(a,b): return a+b'}]}}
    r = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/submit/',
               body, format='json')
    assert r.status_code == 201, r.data
    sub = AssignmentSubmission.objects.get(assignment=assignment, student=student)
    assert float(sub.score) == 100.0               # 3/3 × max 100
    assert sub.is_passed is True and sub.status == 'graded'
    assert sub.lab.check_results['c2']['status'] == 'pass'
    assert sub.lab.notebook_snapshot['cells'][0]['id'] == 'c2'
    assert XPEvent.objects.filter(user=student, event_type=XPEvent.EVENT_LAB).count() == 1
    # resubmit updates the same row
    s2 = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/grading_session/')
    body['token'] = s2.data['token']
    body['results'] = {'c2': {'status': 'pass'}, 'c3': {'status': 'fail'}}
    r2 = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/submit/',
                body, format='json')
    assert r2.status_code == 200
    sub.refresh_from_db()
    assert round(float(sub.score), 2) == 66.67 and sub.status == 'graded'
    assert AssignmentSubmission.objects.filter(
        assignment=assignment, student=student).count() == 1


def test_submit_blocked_after_deadline_when_late_not_allowed(
        lab_assignment, assignment, student, enrollment, client_for):
    c = client_for(student)
    c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/start/')
    s = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/grading_session/')
    assignment.due_date = timezone.now() - timezone.timedelta(hours=1)
    assignment.save(update_fields=['due_date'])
    r = c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/submit/',
               {'token': s.data['token'], 'results': {}, 'content': {'cells': []}},
               format='json')
    assert r.status_code == 400
    assert c.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}'
                  '/grading_session/').status_code == 400


def test_late_submit_applies_penalty(teacher, source_nb, course, student,
                                     enrollment, client_for):
    r = _publish(client_for(teacher), source_nb, course,
                 late_submission_allowed=True, late_penalty_percent=10)
    la = LabAssignment.objects.get(id=r.data['id'])
    la.assignment.due_date = timezone.now() - timezone.timedelta(hours=1)
    la.assignment.save(update_fields=['due_date'])
    c = client_for(student)
    c.post(f'/api/v1/labs/lab-assignments/{la.id}/start/')
    s = c.post(f'/api/v1/labs/lab-assignments/{la.id}/grading_session/')
    rr = c.post(f'/api/v1/labs/lab-assignments/{la.id}/submit/',
                {'token': s.data['token'],
                 'results': {'c2': {'status': 'pass'}, 'c3': {'status': 'pass'}},
                 'content': {'cells': []}}, format='json')
    assert rr.status_code == 201, rr.data
    sub = AssignmentSubmission.objects.get(assignment=la.assignment, student=student)
    assert sub.is_late is True
    assert float(sub.percentage) == 90.0           # 100 − 10% late penalty


def test_reseal_blocked_once_submissions_exist(lab_assignment, assignment, teacher,
                                               student, enrollment, client_for):
    tc = client_for(teacher)
    assert tc.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/reseal/'
                   ).status_code == 200
    AssignmentSubmission.objects.create(assignment=assignment, student=student)
    assert tc.post(f'/api/v1/labs/lab-assignments/{lab_assignment.id}/reseal/'
                   ).status_code == 400


def test_snapshot_endpoint_gating(lab_assignment, assignment, teacher, student,
                                  outsider, enrollment, client_for):
    sub = AssignmentSubmission.objects.create(assignment=assignment, student=student)
    LabSubmission.objects.create(
        submission=sub, notebook_snapshot={'cells': [{'id': 'c2'}]},
        check_results={'c2': {'status': 'pass', 'points': 2, 'max': 2}})
    url = f'/api/v1/labs/lab-submissions/{sub.id}/snapshot/'
    assert client_for(teacher).get(url).status_code == 200      # course instructor
    assert client_for(student).get(url).status_code == 200      # owning student
    assert client_for(outsider).get(url).status_code == 403
    body = client_for(teacher).get(url).data
    assert body['notebook_snapshot']['cells'][0]['id'] == 'c2'
    assert body['backend'] == 'client-sealed'
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py -x -q -k "publish or leak or outsider or start_is or grade_ or submit or reseal or snapshot"`
Expected: FAIL — 404s (routes don't exist yet).

- [ ] **Step 3: Add the serializer** (append to `apps/labs/serializers.py`; also add `LabAssignment` to its models import):

```python
class LabAssignmentSerializer(serializers.ModelSerializer):
    """Public payload. sealed_content/student_content are DELIBERATELY absent —
    tests/test_lab_assignments.py enforces this. Never add them."""

    title = serializers.CharField(source='assignment.title', read_only=True)
    description = serializers.CharField(source='assignment.description', read_only=True)
    course = serializers.SerializerMethodField()
    course_title = serializers.CharField(source='assignment.course.title', read_only=True)
    due_date = serializers.DateTimeField(source='assignment.due_date', read_only=True)
    max_score = serializers.DecimalField(source='assignment.max_score', max_digits=5,
                                         decimal_places=2, read_only=True)
    late_submission_allowed = serializers.BooleanField(
        source='assignment.late_submission_allowed', read_only=True)
    my_attempt = serializers.SerializerMethodField()
    my_submission = serializers.SerializerMethodField()

    class Meta:
        model = LabAssignment
        fields = ['id', 'title', 'description', 'course', 'course_title', 'due_date',
                  'max_score', 'late_submission_allowed', 'environment', 'total_points',
                  'my_attempt', 'my_submission', 'created_at']

    def get_course(self, obj):
        return str(obj.assignment.course_id)

    def get_my_attempt(self, obj):
        request = self.context.get('request')
        if not request:
            return None
        att = obj.attempts.filter(student=request.user).first()
        if not att:
            return None
        return {'id': str(att.id), 'notebook_id': str(att.notebook_id),
                'latest_results': att.latest_results, 'graded_at': att.graded_at}

    def get_my_submission(self, obj):
        request = self.context.get('request')
        if not request:
            return None
        sub = obj.assignment.submissions.filter(student=request.user).first()
        if not sub:
            return None
        return {'id': str(sub.id), 'status': sub.status,
                'score': float(sub.score) if sub.score is not None else None,
                'percentage': float(sub.percentage) if sub.percentage is not None else None,
                'is_passed': sub.is_passed, 'is_late': sub.is_late,
                'submitted_at': sub.submitted_at}
```

- [ ] **Step 4: Add the ViewSet + snapshot view** (append to `apps/labs/views.py`). Extend the existing imports: add `mixins`, `viewsets` to the rest_framework import, `transaction` to the django.db import, `LabAssignment, LabAssignmentAttempt, LabSubmission` to the models import, `LabAssignmentSerializer` to the serializers import, plus:

```python
from apps.accounts.permissions import IsTeacherOrAbove
from .grading import GradingTokenError, get_backend, seal_notebook
from .rollup import rollup_pass
```

Then append:

```python
class LabAssignmentViewSet(mixins.CreateModelMixin, mixins.ListModelMixin,
                           mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Lab assignments (design spec 2026-07-03 C2). sealed_content never leaves
    the server; all scoring happens in grading.compute_results."""

    serializer_class = LabAssignmentSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = LabsPagination

    def get_permissions(self):
        if self.action == 'create':
            return [IsTeacherOrAbove()]
        return [permissions.IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        qs = LabAssignment.objects.select_related('assignment', 'assignment__course')
        if user.has_role_or_above('admin'):
            return qs
        member = qs.filter(assignment__is_published=True, assignment__is_active=True,
                           assignment__course_id__in=user_member_course_ids(user))
        if user.has_role_or_above('teacher'):
            own = qs.filter(assignment__course__instructor=user)
            return (own | member).distinct()
        return member

    def create(self, request, *args, **kwargs):
        from apps.assignments.models import Assignment
        from apps.courses.models import Course
        notebook = get_object_or_404(Notebook, id=request.data.get('notebook'))
        course = get_object_or_404(Course, id=request.data.get('course'))
        user = request.user
        if notebook.owner_id != user.id:
            self.permission_denied(request, message='Not your notebook.')
        if course.instructor_id != user.id and not user.has_role_or_above('admin'):
            self.permission_denied(request, message='You do not manage this course.')
        sealed, student_content, total = seal_notebook(notebook.content)
        if total == 0:
            raise ValidationError({'notebook': 'Add at least one checkpoint.'})
        due_date = request.data.get('due_date')
        if not due_date:
            raise ValidationError({'due_date': 'A due date is required.'})
        assignment = Assignment.objects.create(
            course=course,
            title=request.data.get('title') or notebook.title,
            description=request.data.get('description') or notebook.description or '',
            due_date=due_date,
            max_score=request.data.get('max_score') or 100,
            passing_score=request.data.get('passing_score') or 60,
            late_submission_allowed=bool(request.data.get('late_submission_allowed')),
            late_penalty_percent=request.data.get('late_penalty_percent') or 10,
            is_published=True,
        )
        lab = LabAssignment.objects.create(
            assignment=assignment, source_notebook=notebook,
            sealed_content=sealed, student_content=student_content,
            environment=notebook.environment, total_points=total)
        return Response(self.get_serializer(lab).data, status=status.HTTP_201_CREATED)

    # ── attempt lifecycle ──────────────────────────────────────────

    def _attempt_or_400(self, lab):
        att = lab.attempts.filter(student=self.request.user).first()
        if att is None:
            raise ValidationError({'detail': 'Start the assignment first.'})
        return att

    def _deadline_open_or_400(self, lab):
        a = lab.assignment
        now = timezone.now()
        if now <= a.due_date:
            return
        if a.late_submission_allowed and (
                a.late_submission_deadline is None or now <= a.late_submission_deadline):
            return
        raise ValidationError({'detail': 'This assignment is closed.'})

    @action(detail=True, methods=['post'])
    def start(self, request, pk=None):
        lab = self.get_object()
        att = lab.attempts.filter(student=request.user).first()
        if att:
            return Response({'attempt_id': str(att.id),
                             'notebook_id': str(att.notebook_id)})
        nb = Notebook.objects.create(
            title=f"{lab.assignment.title} (Assignment)", owner=request.user,
            content=lab.student_content, environment=lab.environment,
            visibility='private')
        snapshot_notebook(nb)
        att = LabAssignmentAttempt.objects.create(
            lab_assignment=lab, student=request.user, notebook=nb)
        return Response({'attempt_id': str(att.id), 'notebook_id': str(nb.id)},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def grading_session(self, request, pk=None):
        lab = self.get_object()
        att = self._attempt_or_400(lab)
        self._deadline_open_or_400(lab)
        return Response(get_backend().make_session(att))

    @action(detail=True, methods=['post'])
    def grade(self, request, pk=None):
        lab = self.get_object()
        att = self._attempt_or_400(lab)
        try:
            out = get_backend().accept_results(
                att, str(request.data.get('token') or ''), request.data.get('results'))
        except GradingTokenError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_403_FORBIDDEN)
        att.latest_results = out['results']
        att.graded_at = timezone.now()
        att.save(update_fields=['latest_results', 'graded_at'])
        return Response(out)

    @action(detail=True, methods=['post'])
    def submit(self, request, pk=None):
        from apps.assignments.models import AssignmentSubmission
        lab = self.get_object()
        att = self._attempt_or_400(lab)
        self._deadline_open_or_400(lab)
        try:
            out = get_backend().accept_results(
                att, str(request.data.get('token') or ''), request.data.get('results'))
        except GradingTokenError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_403_FORBIDDEN)
        content = request.data.get('content')
        if not isinstance(content, dict) or 'cells' not in content:
            raise ValidationError({'content': 'Submit the notebook content.'})
        score = 0.0
        if lab.total_points:
            score = round(out['earned'] / lab.total_points
                          * float(lab.assignment.max_score), 2)
        with transaction.atomic():
            sub = AssignmentSubmission.objects.filter(
                assignment=lab.assignment, student=request.user).first()
            created = sub is None
            if created:
                sub = AssignmentSubmission(assignment=lab.assignment,
                                           student=request.user)
            sub.text_submission = 'Lab notebook submission'
            sub.score = score
            sub.graded_at = timezone.now()
            sub.save()                                 # stamps is_late on first insert
            sub.status = AssignmentSubmission.STATUS_GRADED
            sub.calculate_grade()                      # percentage, late penalty, is_passed; saves
            LabSubmission.objects.update_or_create(
                submission=sub,
                defaults={'notebook_snapshot': content,
                          'check_results': out['results'],
                          'backend': get_backend().name})
            att.latest_results = out['results']
            att.graded_at = timezone.now()
            att.save(update_fields=['latest_results', 'graded_at'])
            att.notebook.content = content
            att.notebook.save(update_fields=['content', 'updated_at'])
        rollup_pass(sub)
        from apps.gamification.services import record_activity
        record_activity(request.user)
        return Response(
            {'submission_id': str(sub.id), 'score': float(sub.score),
             'percentage': float(sub.percentage), 'is_passed': sub.is_passed,
             'is_late': sub.is_late, 'status': sub.status,
             'earned': out['earned'], 'possible': out['possible']},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    @action(detail=True, methods=['post'])
    def reseal(self, request, pk=None):
        lab = self.get_object()
        user = request.user
        if lab.assignment.course.instructor_id != user.id \
                and not user.has_role_or_above('admin'):
            self.permission_denied(request, message='You do not manage this course.')
        if lab.assignment.submissions.exists():
            raise ValidationError(
                {'detail': 'Submissions exist — duplicate the assignment instead.'})
        if lab.source_notebook is None:
            raise ValidationError({'detail': 'The source notebook no longer exists.'})
        sealed, student_content, total = seal_notebook(lab.source_notebook.content)
        if total == 0:
            raise ValidationError({'notebook': 'Add at least one checkpoint.'})
        lab.sealed_content, lab.student_content, lab.total_points = \
            sealed, student_content, total
        lab.environment = lab.source_notebook.environment
        lab.save(update_fields=['sealed_content', 'student_content',
                                'total_points', 'environment', 'updated_at'])
        return Response(self.get_serializer(lab).data)


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def lab_submission_snapshot(request, pk):
    """Read-only submitted notebook for the sandbox viewer. Course instructor,
    admin, or the owning student."""
    from apps.assignments.models import AssignmentSubmission
    sub = get_object_or_404(
        AssignmentSubmission.objects.select_related('assignment__course'), id=pk)
    lab_sub = getattr(sub, 'lab', None)   # reverse O2O miss raises AttributeError → None
    if lab_sub is None:
        raise Http404
    u = request.user
    if u.id not in (sub.student_id, sub.assignment.course.instructor_id) \
            and not u.has_role_or_above('admin'):
        return Response({'detail': 'Not allowed.'}, status=status.HTTP_403_FORBIDDEN)
    lab = getattr(sub.assignment, 'lab', None)
    return Response({
        'title': sub.assignment.title,
        'environment': lab.environment if lab else 'plain',
        'notebook_snapshot': lab_sub.notebook_snapshot,
        'check_results': lab_sub.check_results,
        'backend': lab_sub.backend,
    })
```

NOTE on the 403 in the permission-matrix test: `IsTeacherOrAbove` returns 403 for the student; for the two teacher cases `permission_denied` raises DRF `PermissionDenied` → 403. `get_object_or_404` on a notebook the user doesn't own still loads (Notebook has no queryset scoping here) — the explicit owner check produces the 403.

- [ ] **Step 5: Route it** — in `apps/labs/urls.py` add `LabAssignmentViewSet, lab_submission_snapshot` to the views import, then:

```python
router.register(r'labs/lab-assignments', LabAssignmentViewSet, basename='lab-assignment')
```

and in `urlpatterns` (before the router include):

```python
    path('labs/lab-submissions/<uuid:pk>/snapshot/', lab_submission_snapshot,
         name='lab-submission-snapshot'),
```

- [ ] **Step 6: Run the full test file + check**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py -x -q; venv/Scripts/python.exe manage.py check`
Expected: ALL PASS, check clean.

- [ ] **Step 7: Commit**

```bash
git add apps/labs/ tests/test_lab_assignments.py
git commit -m "feat(labs): C2 API - lab-assignments viewset, sealed grading sessions, submit, snapshot"
```

---

### Task 5: Teacher-grade hook + lab summary on submission payloads

**Files:**
- Modify: `apps/assignments/views.py:92-110` (grade action)
- Modify: `apps/assignments/serializers.py` (AssignmentSubmissionSerializer, AssignmentListSerializer, AssignmentDetailSerializer)
- Test: `tests/test_lab_assignments.py` (append)

**Interfaces:**
- Consumes: Task 3 `rollup_pass` (lazy import), Task 1 `LabSubmission` (via `submission.lab` reverse O2O), Task 1 `LabAssignment` (via `assignment.lab`).
- Produces: `AssignmentSubmissionSerializer.lab_summary` — `None` for non-lab submissions, else `{backend, passed, total, earned, possible, results}`; `AssignmentListSerializer.lab_id` / `AssignmentDetailSerializer.lab_id` — LabAssignment id string or `None` (lets any assignment surface render an "Open in Labs" link `/labs/?assignment=<lab_id>`).

- [ ] **Step 1: Write the failing tests** (append to `tests/test_lab_assignments.py`):

```python
# ── teacher grade hook + submission serializer ───────────────────────

def test_teacher_grade_override_triggers_rollup(lab_assignment, assignment, teacher,
                                                student, enrollment, client_for):
    from apps.gamification.models import XPEvent
    sub = AssignmentSubmission.objects.create(assignment=assignment, student=student)
    LabSubmission.objects.create(submission=sub, notebook_snapshot={'cells': []},
                                 check_results={})
    r = client_for(teacher).post(
        f'/api/v1/assignment-submissions/{sub.id}/grade/',
        {'score': 80, 'feedback': 'ok'}, format='json')
    assert r.status_code == 200
    sub.refresh_from_db()
    assert sub.is_passed is True
    assert XPEvent.objects.filter(user=student, event_type=XPEvent.EVENT_LAB,
                                  idempotency_key=f'lab:{sub.id}').count() == 1


def test_submission_serializer_lab_summary(lab_assignment, assignment, teacher,
                                           student, enrollment, client_for):
    sub = AssignmentSubmission.objects.create(assignment=assignment, student=student)
    LabSubmission.objects.create(
        submission=sub, notebook_snapshot={'cells': []},
        check_results={'c2': {'status': 'pass', 'points': 2, 'max': 2},
                       'c3': {'status': 'fail', 'points': 0, 'max': 1}})
    r = client_for(teacher).get(f'/api/v1/assignment-submissions/{sub.id}/')
    assert r.status_code == 200
    s = r.data['lab_summary']
    assert s['passed'] == 1 and s['total'] == 2
    assert s['earned'] == 2 and s['possible'] == 3
    assert s['results']['c3']['status'] == 'fail'
    # non-lab submissions read None
    plain = AssignmentSubmission.objects.create(
        assignment=Assignment.objects.create(
            course=assignment.course, title='Plain', description='d',
            due_date=timezone.now() + timezone.timedelta(days=1)),
        student=student)
    r2 = client_for(teacher).get(f'/api/v1/assignment-submissions/{plain.id}/')
    assert r2.data['lab_summary'] is None


def test_assignment_list_carries_lab_id(lab_assignment, student, enrollment, client_for):
    r = client_for(student).get('/api/v1/assignments/')
    rows = r.data['results'] if isinstance(r.data, dict) and 'results' in r.data else r.data
    row = next(x for x in rows if x['id'] == str(lab_assignment.assignment_id))
    assert row['lab_id'] == str(lab_assignment.id)
```

- [ ] **Step 2: Run to verify failure**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py -x -q -k "override or lab_summary or lab_id"`
Expected: FAIL — `KeyError: 'lab_summary'` / no XP event.

- [ ] **Step 3: Hook the grade action** — in `apps/assignments/views.py`, `grade()`, right after `submission.calculate_grade()` add:

```python
        # Lab assignments roll XP/progress up on pass (lazy import — no cycle).
        if submission.is_passed and getattr(submission, 'lab', None) is not None:
            from apps.labs.rollup import rollup_pass
            rollup_pass(submission)
```

- [ ] **Step 4: Serializer fields** — in `apps/assignments/serializers.py`:

To `AssignmentSubmissionSerializer` add the field + method, and add `'lab_summary'` to `Meta.fields`:

```python
    lab_summary = serializers.SerializerMethodField()

    def get_lab_summary(self, obj):
        lab = getattr(obj, 'lab', None)   # reverse O2O miss → AttributeError → None
        if lab is None:
            return None
        results = lab.check_results or {}
        return {
            'backend': lab.backend,
            'passed': sum(1 for r in results.values() if r.get('status') == 'pass'),
            'total': len(results),
            'earned': sum(r.get('points', 0) for r in results.values()),
            'possible': sum(r.get('max', 0) for r in results.values()),
            'results': results,
        }
```

To BOTH `AssignmentListSerializer` and `AssignmentDetailSerializer` add the field + method, and add `'lab_id'` to each `Meta.fields`:

```python
    lab_id = serializers.SerializerMethodField()

    def get_lab_id(self, obj):
        lab = getattr(obj, 'lab', None)
        return str(lab.id) if lab else None
```

- [ ] **Step 5: Run tests + full suite**

Run: `venv/Scripts/python.exe -m pytest tests/test_lab_assignments.py tests/test_teach_grading.py -x -q`
Expected: PASS (teach grading suite guards the untouched paths).

- [ ] **Step 6: Commit**

```bash
git add apps/assignments/ tests/test_lab_assignments.py
git commit -m "feat(assignments): lab_summary + lab_id on payloads; rollup hook in grade action"
```

---

### Task 6: Labs UI — teacher "Assign to course…" modal + chip

**Files:**
- Modify: `static/js/labs/labs-app.js` (state + methods; bump `templates/labs/index.html:1457` to `?v=26`)
- Modify: `templates/labs/index.html` (modal markup + toolbar button)

No pytest here — UI is covered by Task 9's live verify. Gate each step on `node --check static/js/labs/labs-app.js` and a manual `manage.py check`.

**Interfaces:**
- Consumes: Task 4 `POST /api/v1/labs/lab-assignments/`; existing `/api/v1/courses/mine/` (used by templates/teach/grading.html:188), Alpine state in `labsApp()` (`this.nb`, `this.showToast`, `this.hasCheckpoints`).
- Produces: Alpine state `assignOpen`, `assignForm`, `teachCourses`, `myLabAssignments`; methods `openAssignModal()`, `publishAssignment()`, `loadLabAssignments()`.

- [ ] **Step 1: Add state + methods to `labs-app.js`.** Near the other feature state blocks (after the sharing block around line 217) add:

```js
    /* ── lab assignments (Slice C2) ─────────────────── */
    assignment: null,        // LabAssignment payload when opened via ?assignment=
    assignBusy: false,       // a grading round-trip is in flight
    assignOpen: false,       // teacher publish modal
    assignForm: { course: '', due_date: '', max_score: 100, late: false, penalty: 10 },
    teachCourses: [],
    myLabAssignments: [],    // rail list (student + teacher)
    submittedView: null,     // read-only submitted snapshot (?submission=)
```

In the methods area (next to the sharing methods) add:

```js
    /* ── lab assignments: teacher publish (Slice C2) ── */
    async openAssignModal() {
      if (!this.nb || !this.nb.id) return;
      this.assignOpen = true;
      const res = await Auth.apiFetch('/api/v1/courses/mine/');
      if (res && res.ok) {
        const d = await res.json();
        this.teachCourses = d.results || d;
      }
    },
    async publishAssignment() {
      if (!this.assignForm.course || !this.assignForm.due_date) {
        this.showToast('Pick a course and a due date', 'error'); return;
      }
      await this.save();   // seal what is on screen, not a stale save
      const res = await Auth.apiFetch('/api/v1/labs/lab-assignments/', {
        method: 'POST',
        body: JSON.stringify({
          notebook: this.nb.id,
          course: this.assignForm.course,
          due_date: new Date(this.assignForm.due_date).toISOString(),
          max_score: this.assignForm.max_score,
          late_submission_allowed: this.assignForm.late,
          late_penalty_percent: this.assignForm.penalty,
        }),
      });
      if (res && res.ok) {
        this.assignOpen = false;
        this.showToast('Assignment published');
        this.loadLabAssignments();
      } else {
        let msg = 'Could not publish';
        try { msg = Object.values(await res.json())[0]; } catch {}
        this.showToast(String(msg), 'error');
      }
    },
    async loadLabAssignments() {
      const res = await Auth.apiFetch('/api/v1/labs/lab-assignments/');
      if (res && res.ok) {
        const d = await res.json();
        this.myLabAssignments = d.results || d;
      }
    },
```

- [ ] **Step 2: Toolbar button + modal markup in `templates/labs/index.html`.** Next to the sharing chip block (`templates/labs/index.html:898-926`, inside the notebook header) add the button — visible only for teachers on their own checkpointed notebook. The page has the user via `Auth.getUser()`; add a `canAssign` getter to `labs-app.js` alongside the other getters:

```js
    get canAssign() {
      const u = Auth.getUser();
      return !!(u && ['teacher', 'admin', 'superadmin'].includes(u.role)
                && this.nb && this.nb.id && !this.sandbox && this.hasCheckpoints);
    },
```

Template (place after the share popover `</div>` at `templates/labs/index.html:~921`):

```html
            <!-- C2: publish this checkpointed notebook as a course assignment -->
            <button x-show="canAssign" x-cloak @click="openAssignModal()"
                    class="labs-menu-btn" data-assign-open>🎯 Assign to course…</button>
```

Modal (place just before the closing tag of the root `labsApp()` element, alongside the other overlays):

```html
  <!-- C2 assign modal -->
  <div x-show="assignOpen" x-cloak data-assign-modal
       class="fixed inset-0 z-[460] flex items-center justify-center bg-black/40"
       @click.self="assignOpen = false" @keydown.escape.window="assignOpen = false">
    <div class="bg-surface border border-border rounded-xl shadow-xl w-[26rem] max-w-[92vw] p-5">
      <h3 class="font-semibold mb-3">Assign to course</h3>
      <label class="block text-sm mb-2">Course
        <select x-model="assignForm.course" class="w-full mt-1 rounded border-border bg-body">
          <option value="">Choose…</option>
          <template x-for="c in teachCourses" :key="c.id">
            <option :value="c.id" x-text="c.title"></option>
          </template>
        </select>
      </label>
      <label class="block text-sm mb-2">Due date
        <input type="datetime-local" x-model="assignForm.due_date"
               class="w-full mt-1 rounded border-border bg-body">
      </label>
      <label class="block text-sm mb-2">Max score
        <input type="number" min="1" x-model.number="assignForm.max_score"
               class="w-full mt-1 rounded border-border bg-body">
      </label>
      <label class="flex items-center gap-2 text-sm mb-2">
        <input type="checkbox" x-model="assignForm.late"> Allow late submissions
      </label>
      <label class="block text-sm mb-3" x-show="assignForm.late">Late penalty %
        <input type="number" min="0" max="100" x-model.number="assignForm.penalty"
               class="w-full mt-1 rounded border-border bg-body">
      </label>
      <div class="flex justify-end gap-2">
        <button class="labs-menu-btn" @click="assignOpen = false">Cancel</button>
        <button class="labs-menu-btn labs-menu-btn-primary" data-assign-publish
                @click="publishAssignment()">Publish</button>
      </div>
    </div>
  </div>
```

Match the modal's utility classes to what the file ACTUALLY uses for its existing modals (read the share popover / comment modal markup first and reuse those classes; the block above shows structure + required `data-*` hooks and Alpine wiring, which the verify script depends on: `data-assign-open`, `data-assign-modal`, `data-assign-publish`).

- [ ] **Step 3: Bump the cache buster** — `templates/labs/index.html:1457`: `labs-app.js` `?v=25` → `?v=26`.

- [ ] **Step 4: Syntax gate**

Run: `node --check static/js/labs/labs-app.js`
Expected: no output (clean). Restart `runserver` (template changed).

- [ ] **Step 5: Commit**

```bash
git add static/js/labs/labs-app.js templates/labs/index.html
git commit -m "feat(labs): C2 teacher assign-to-course modal"
```

---

### Task 7: Labs UI — student assignment banner, sealed check/submit, snapshot viewer

**Files:**
- Modify: `static/js/labs/labs-app.js`
- Modify: `templates/labs/index.html` (banner + rail tab + checkpoint-tag condition)

**Interfaces:**
- Consumes: Task 4 endpoints (`start`, `grading_session`, `grade`, `submit`, snapshot); existing `runCell(cell)`, `_flushEditors()`, `_grading`/`_activeCell` silent-run guard (labs-app.js:940-950), `AlGrader.gradeOutput`, `openLoaded(n)`, `swalConfirm`, `save()` content shape (labs-app.js:600-607).
- Produces: methods `openAssignment(id, nbId)`, `checkWork(submitting)`, `_runSealedChecks(tests)`, `_applyServerResults(results)`, `_contentPayload()`, `submitAssignment()`, `openSubmissionSnapshot(id)`; URL params `?assignment=`, `?submission=` handled in `init()`.

- [ ] **Step 1: URL param handling.** In `init()` (labs-app.js:120-175), right after `await Promise.all([...])` and before `this.loading = false`, add:

```js
      // C2: deep links — ?assignment=<lab-assignment-id> opens/starts an attempt;
      // ?submission=<submission-id> opens a read-only submitted snapshot (teacher review).
      const q = new URLSearchParams(location.search);
      try {
        if (q.get('submission')) await this.openSubmissionSnapshot(q.get('submission'));
        else if (q.get('assignment')) await this.openAssignment(q.get('assignment'), q.get('nb'));
      } catch {}
```

- [ ] **Step 2: Core methods.** Add next to the Task 6 block:

```js
    /* ── lab assignments: student attempt (Slice C2) ── */
    async openAssignment(id, nbId) {
      const res = await Auth.apiFetch(`/api/v1/labs/lab-assignments/${id}/`);
      if (!res || !res.ok) { this.showToast('Assignment not found', 'error'); return; }
      this.assignment = await res.json();
      let notebookId = nbId
        || (this.assignment.my_attempt && this.assignment.my_attempt.notebook_id);
      if (!notebookId) {
        const st = await Auth.apiFetch(
          `/api/v1/labs/lab-assignments/${id}/start/`, { method: 'POST', body: '{}' });
        if (st && st.ok) notebookId = (await st.json()).notebook_id;
      }
      if (notebookId) await this.openNotebook({ id: notebookId });
      this._applyServerResults(
        (this.assignment.my_attempt || {}).latest_results || {});
    },

    // Server results → per-cell badges (reuses the Slice C badge rendering).
    _applyServerResults(results) {
      for (const c of this.cells) {
        const r = results[c.id];
        if (r) c.out.check = { status: r.status, points: r.points, max: r.max, message: '' };
      }
    },

    _contentPayload() {
      this._flushEditors();
      return {
        cells: this.cells.map(c => {
          const o = { id: c.id, type: c.type, source: c.source };
          if (c.checkpoint) o.checkpoint = c.checkpoint;
          if (c.out && c.out.check) o.check = c.out.check;
          return o;
        }),
      };
    },

    // Run every code cell in order (builds the namespace), grading the sealed
    // checkpoints from the session's tests. Mirrors Slice C's silent-run guard.
    async _runSealedChecks(tests) {
      this._flushEditors();
      const results = {};
      for (const cell of this.cells) {
        if (cell.type !== 'code') continue;
        await this.runCell(cell);
        const t = tests[cell.id];
        if (!t) continue;
        if (cell.out.err) { results[cell.id] = { status: 'fail' }; continue; }
        if (t.kind === 'output') {
          const r = AlGrader.gradeOutput(
            cell, { kind: 'output', expected: t.expected, match: t.match, points: 1 });
          results[cell.id] = { status: r.status };
          continue;
        }
        this._grading = true;
        const prevActive = this._activeCell;
        this._activeCell = null;
        let res;
        try { res = await this.kernel.run(t.test, { timeoutMs: 30000 }); }
        finally { this._grading = false; this._activeCell = prevActive; }
        results[cell.id] =
          { status: res.interrupted ? 'error' : (res.error ? 'fail' : 'pass') };
      }
      return results;
    },

    async checkWork(submitting) {
      if (!this.assignment || this.assignBusy) return null;
      this.assignBusy = true;
      try {
        const sess = await Auth.apiFetch(
          `/api/v1/labs/lab-assignments/${this.assignment.id}/grading_session/`,
          { method: 'POST', body: '{}' });
        if (!sess || !sess.ok) {
          let msg = 'Could not start grading — try again';
          try { msg = (await sess.json()).detail || msg; } catch {}
          this.showToast(String(msg), 'error');
          return null;
        }
        const { token, tests } = await sess.json();
        const results = await this._runSealedChecks(tests);
        const body = submitting
          ? { token, results, content: this._contentPayload() }
          : { token, results };
        const res = await Auth.apiFetch(
          `/api/v1/labs/lab-assignments/${this.assignment.id}/${submitting ? 'submit' : 'grade'}/`,
          { method: 'POST', body: JSON.stringify(body) });
        if (!res || !res.ok) {
          let msg = 'Grading failed — try again';
          try { msg = (await res.json()).detail || msg; } catch {}
          this.showToast(String(msg), 'error');
          return null;
        }
        const out = await res.json();
        this._applyServerResults(out.results || {});
        return out;
      } finally {
        this.assignBusy = false;
      }
    },

    // Banner summary from the latest server-applied badges (sealed checkpoints
    // are invisible to AlGrader.summarize, so count via cells' server badges).
    get assignSummary() {
      let passed = 0, total = 0, earned = 0, possible = 0;
      for (const c of this.cells) {
        const cp = c.checkpoint;
        if (!cp || !cp.sealed) continue;
        total += 1; possible += (cp.points || 1);
        const chk = c.out && c.out.check;
        if (chk && chk.status === 'pass') { passed += 1; earned += chk.points || 0; }
      }
      return { passed, total, earned, possible };
    },

    async submitAssignment() {
      const ok = await this.swalConfirm({
        title: 'Submit assignment?',
        text: 'Your notebook and checkpoint results will be graded and recorded. '
            + 'You can resubmit while the assignment is open.',
        confirmText: 'Submit',
      });
      if (!ok) return;
      const out = await this.checkWork(true);
      if (out) {
        this.assignment.my_submission = {
          id: out.submission_id, status: out.status, score: out.score,
          percentage: out.percentage, is_passed: out.is_passed, is_late: out.is_late,
        };
        this.showToast('Submitted — score ' + out.score
                       + ' (' + out.earned + '/' + out.possible + ' pts)');
      }
    },

    /* ── read-only submitted snapshot (teacher review / own receipt) ── */
    async openSubmissionSnapshot(id) {
      const res = await Auth.apiFetch(`/api/v1/labs/lab-submissions/${id}/snapshot/`);
      if (!res || !res.ok) { this.showToast('Could not load submission', 'error'); return; }
      const d = await res.json();
      this.openLoaded({ id: null, title: d.title + ' (submission)',
                        content: d.notebook_snapshot, environment: d.environment });
      this.sandbox = true;          // openLoaded derives sandbox from id+is_owner; force read-only
      this.submittedView = d;
      this._applyServerResults(d.check_results || {});
    },
```

- [ ] **Step 3: Assignment banner markup.** In `templates/labs/index.html`, directly ABOVE the notebook header row (the block containing the title input at line ~895), insert:

```html
        <!-- C2 assignment banner -->
        <div x-show="assignment" x-cloak data-assign-banner
             class="flex flex-wrap items-center gap-3 px-4 py-2 border-b border-border bg-primary/5 text-sm">
          <span class="font-semibold" x-text="assignment && assignment.title"></span>
          <span class="text-muted">Due <span
                x-text="assignment && new Date(assignment.due_date).toLocaleString()"></span></span>
          <span class="labs-ckpt-chip" data-assign-progress
                x-text="assignSummary.passed + '/' + assignSummary.total + ' · '
                        + assignSummary.earned + '/' + assignSummary.possible + ' pts'"></span>
          <template x-if="assignment && assignment.my_submission">
            <span class="text-muted" data-assign-score>Last score:
              <b x-text="assignment.my_submission.score"></b>
              <span x-show="assignment.my_submission.is_late">(late)</span>
            </span>
          </template>
          <span class="flex-1"></span>
          <button class="labs-menu-btn" data-assign-check :disabled="assignBusy"
                  @click="checkWork(false)">
            <span x-show="!assignBusy">✔ Check my work</span>
            <span x-show="assignBusy">Checking…</span>
          </button>
          <button class="labs-menu-btn labs-menu-btn-primary" data-assign-submit
                  :disabled="assignBusy" @click="submitAssignment()">Submit</button>
        </div>
        <!-- C2 read-only submission banner -->
        <div x-show="submittedView" x-cloak data-submission-banner
             class="px-4 py-2 border-b border-border bg-warn/10 text-sm">
          📥 Viewing a submitted notebook (read-only)
        </div>
```

As in Task 6: reuse the file's real utility classes; keep the `data-*` hooks exactly (`data-assign-banner`, `data-assign-progress`, `data-assign-check`, `data-assign-submit`, `data-submission-banner` — Task 9 depends on them).

- [ ] **Step 4: Sealed checkpoint tag.** Find the per-cell checkpoint tag in `templates/labs/index.html` (search for `isCkptValid` / `🎯`). Its visibility condition treats a sealed checkpoint (no `test`/`expected`) as invalid. Extend the condition so sealed cells keep their tag:

from (whatever it currently is, e.g.):
```html
x-show="isCkptValid(cell)"
```
to:
```html
x-show="isCkptValid(cell) || (cell.checkpoint && cell.checkpoint.sealed)"
```

Also verify `runCell` cannot local-grade sealed cells: `AlGrader.isValidCheckpoint` returns false for `{kind:'assert', sealed:true}` (no `test`), so `labs-app.js:914` already skips them — no change needed, just confirm.

- [ ] **Step 5: Rail "Assignments" list (entry point).** Add a small section to the rail's notebooks tab (below the templates list in `templates/labs/index.html`, notebooks panel): call `loadLabAssignments()` from `init()` (add `this.loadLabAssignments();` after the deep-link block) and render:

```html
            <!-- C2: lab assignments I can attempt / that I published -->
            <div x-show="myLabAssignments.length" x-cloak class="mt-4">
              <div class="text-xs font-semibold text-muted uppercase mb-1">Assignments</div>
              <template x-for="a in myLabAssignments" :key="a.id">
                <button class="w-full text-left labs-file-row" data-assign-row
                        @click="openAssignment(a.id)">
                  <span>🎯 <span x-text="a.title"></span></span>
                  <span class="text-xs text-muted"
                        x-text="a.course_title + ' · due ' + new Date(a.due_date).toLocaleDateString()"></span>
                </button>
              </template>
            </div>
```

(Reuse the actual row classes used by the notebook list items in that panel.)

- [ ] **Step 6: Syntax gate + manual smoke**

Run: `node --check static/js/labs/labs-app.js`
Expected: clean. Restart `runserver`.

- [ ] **Step 7: Commit**

```bash
git add static/js/labs/labs-app.js templates/labs/index.html
git commit -m "feat(labs): C2 student assignment banner, sealed check/submit, snapshot viewer"
```

---

### Task 8: /teach/ grading — checkpoint table + "View notebook"

**Files:**
- Modify: `templates/teach/grading.html` (detail pane, near the `_kind === 'assignment'` block at line ~82)

**Interfaces:**
- Consumes: Task 5 `lab_summary` (already in the `/api/v1/assignment-submissions/` payload the page fetches at `templates/teach/grading.html:186`); Task 7 `/labs/?submission=<id>` deep link.

- [ ] **Step 1: Add the lab panel.** Inside the existing `<template x-if="active._kind === 'assignment'">` detail block (read the surrounding markup first and match its classes), add:

```html
            <!-- C2: lab-assignment submissions carry per-checkpoint results -->
            <template x-if="active.lab_summary">
              <div class="mt-3" data-lab-panel>
                <div class="text-sm font-semibold mb-1">
                  Lab checkpoints —
                  <span x-text="active.lab_summary.passed + '/' + active.lab_summary.total"></span> passed ·
                  <span x-text="active.lab_summary.earned + '/' + active.lab_summary.possible"></span> pts
                  <span class="text-xs text-muted" x-text="'(' + active.lab_summary.backend + ')'"></span>
                </div>
                <table class="w-full text-sm">
                  <template x-for="[cid, r] in Object.entries(active.lab_summary.results)" :key="cid">
                    <tr>
                      <td class="pr-2 text-muted font-mono" x-text="cid"></td>
                      <td>
                        <span x-show="r.status === 'pass'" class="text-success">✓ pass</span>
                        <span x-show="r.status !== 'pass'" class="text-danger" x-text="'✗ ' + r.status"></span>
                      </td>
                      <td class="text-right" x-text="r.points + '/' + r.max"></td>
                    </tr>
                  </template>
                </table>
                <a class="btn btn-sm mt-2" data-lab-view
                   :href="'/labs/?submission=' + active.id" target="_blank">📓 View notebook</a>
              </div>
            </template>
```

Keep `data-lab-panel` and `data-lab-view` (Task 9 selectors). Restart `runserver`.

- [ ] **Step 2: Commit**

```bash
git add templates/teach/grading.html
git commit -m "feat(teach): lab checkpoint results + notebook viewer link in grading pane"
```

---

### Task 9: Live verify suite + regressions + docs

**Files:**
- Create: `labs_assignment_verify.py` (repo root, next to the other `*_verify.py`)
- Modify: `README.md` (status note)

**Interfaces:**
- Consumes: everything above; the `data-*` hooks from Tasks 6–8; ORM setup in-process (`django.setup()`), Playwright UI against a live server.

- [ ] **Step 1: Write `labs_assignment_verify.py`.** Conventions: default base `http://127.0.0.1:8033`, honor `BASE`/`PASSMARK_BASE`; before running, START a fresh dev server from an UPPERCASE path:
`venv/Scripts/python.exe manage.py runserver 8033` (background). Read one existing suite (`labs_ui_verify.py`) first and copy its login/wait helpers verbatim where they exist. Structure:

```python
"""Slice C2 live verify — lab assignments end-to-end.
Run: venv/Scripts/python.exe labs_assignment_verify.py  (server on :8033)"""
import os
import sys

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.development')
import django  # noqa: E402
django.setup()

from django.utils import timezone  # noqa: E402
from apps.accounts.models import User  # noqa: E402
from apps.courses.models import Course, Enrollment  # noqa: E402
from apps.labs.models import LabAssignment, Notebook  # noqa: E402
from apps.labs.grading import seal_notebook  # noqa: E402
from apps.assignments.models import Assignment, AssignmentSubmission  # noqa: E402

BASE = os.environ.get('PASSMARK_BASE') or os.environ.get('BASE') or 'http://127.0.0.1:8033'
PASS_, FAIL_ = [], []


def check(name, ok, note=''):
    (PASS_ if ok else FAIL_).append(name)
    print(('  OK ' if ok else 'FAIL ') + name + (' — ' + note if note else ''))


# ── 1. ORM setup: teacher + course + enrolled student + checkpointed notebook ──
teacher = User.objects.filter(email='aminata.sesay@passmark.test').first()
student = User.objects.filter(email='uitest@passmark.test').first()
assert teacher and student, 'seed accounts missing — run seed_demo_accounts'
course, _ = Course.objects.get_or_create(
    slug='c2-verify', defaults=dict(title='C2 Verify Course', instructor=teacher))
Enrollment.objects.get_or_create(student=student, course=course,
                                 defaults=dict(status='active'))
content = {'cells': [
    {'id': 'v1', 'type': 'markdown', 'source': '# Write add(a, b)'},
    {'id': 'v2', 'type': 'code', 'source': 'def add(a, b):\n    return 0',
     'checkpoint': {'kind': 'assert', 'test': 'assert add(2, 3) == 5', 'expected': '',
                    'match': 'exact', 'points': 2, 'hint': 'Return the sum'}},
]}
nb, _ = Notebook.objects.get_or_create(title='C2 Verify NB', owner=teacher,
                                       defaults=dict(content=content))
nb.content = content
nb.save()
# clean re-runs: drop any previous assignment for this course
Assignment.objects.filter(course=course).delete()
sealed, student_content, total = seal_notebook(content)
assignment = Assignment.objects.create(
    course=course, title='C2 Verify Lab', description='verify',
    due_date=timezone.now() + timezone.timedelta(days=1),
    max_score=100, passing_score=60, is_published=True)
lab = LabAssignment.objects.create(
    assignment=assignment, source_notebook=nb, sealed_content=sealed,
    student_content=student_content, environment='plain', total_points=total)
check('setup: sealed strips test', 'test' not in str(student_content))

# ── 2. Playwright: student attempt → fail → fix → pass → submit ──
from playwright.sync_api import sync_playwright  # noqa: E402

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    # login helper — COPY the exact pattern from labs_ui_verify.py (token seed +
    # warm-up page load), sign in as uitest@passmark.test / UiTest1234!
    login(page, 'uitest@passmark.test', 'UiTest1234!')

    page.goto(f'{BASE}/labs/?assignment={lab.id}')
    page.wait_for_selector('[data-assign-banner]', timeout=30000)
    check('banner shows title', 'C2 Verify Lab' in page.inner_text('[data-assign-banner]'))
    page.wait_for_selector('.labs-cell', timeout=60000)   # notebook opened

    # Check my work with the WRONG solution → 0/1 pass
    page.click('[data-assign-check]')
    page.wait_for_function(
        "() => document.querySelector('[data-assign-progress]')"
        ".textContent.includes('0/1')", timeout=120000)   # first Pyodide boot is slow
    check('wrong solution fails', True)

    # Fix the solution through the live editor (CodeJar) — reuse the set_code
    # helper pattern from labs_ui_verify.py to replace cell v2's source with:
    #   def add(a, b):\n    return a + b
    set_code(page, 'v2', 'def add(a, b):\n    return a + b')
    page.click('[data-assign-check]')
    page.wait_for_function(
        "() => document.querySelector('[data-assign-progress]')"
        ".textContent.includes('1/1')", timeout=120000)
    check('fixed solution passes', True)

    # Submit
    page.click('[data-assign-submit]')
    page.click('.swal2-confirm')      # confirm dialog (match the app's confirm impl)
    page.wait_for_selector('[data-assign-score]', timeout=120000)
    check('score visible after submit', '100' in page.inner_text('[data-assign-score]'))
    browser.close()

# ── 3. ORM asserts: submission graded + rolled up ──
sub = AssignmentSubmission.objects.get(assignment=assignment, student=student)
check('score 100', float(sub.score) == 100.0)
check('graded + passed', sub.status == 'graded' and sub.is_passed is True)
check('lab snapshot stored', bool(sub.lab.notebook_snapshot.get('cells')))
from apps.gamification.models import XPEvent  # noqa: E402
check('XP awarded once', XPEvent.objects.filter(
    user=student, idempotency_key=f'lab:{sub.id}').count() == 1)

# ── 4. Playwright: teacher sees checkpoint table + snapshot viewer ──
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    login(page, 'aminata.sesay@passmark.test', 'Teacher1234!')
    page.goto(f'{BASE}/teach/grading/')
    # switch to the graded tab, open the C2 submission, assert data-lab-panel
    page.wait_for_selector('text=C2 Verify Lab', timeout=30000)
    page.click('text=C2 Verify Lab')
    page.wait_for_selector('[data-lab-panel]', timeout=15000)
    check('teacher sees checkpoint table', '1/1' in page.inner_text('[data-lab-panel]'))
    page.goto(f'{BASE}/labs/?submission={sub.id}')
    page.wait_for_selector('[data-submission-banner]', timeout=30000)
    check('snapshot opens read-only', True)
    browser.close()

print(f'\n{len(PASS_)} passed, {len(FAIL_)} failed')
sys.exit(1 if FAIL_ else 0)
```

The `login(...)` and `set_code(...)` helpers are PSEUDOCODE HOOKS: copy their real implementations from `labs_ui_verify.py` (login/token pattern, CodeJar set_code) before running — do not invent new ones. The graded-submission may land under the grading page's "graded" tab — click that tab first if the pending tab is empty (read the page's tab markup).

- [ ] **Step 2: Run it**

```bash
venv/Scripts/python.exe manage.py runserver 8033   # background, UPPERCASE E:\ path
venv/Scripts/python.exe labs_assignment_verify.py
```

Expected: all checks OK, exit 0. Debug and fix any failures before proceeding (systematic-debugging skill; NEVER weaken a check to pass).

- [ ] **Step 3: Full regression sweep**

```bash
venv/Scripts/python.exe -m pytest tests/ -q
venv/Scripts/python.exe manage.py check
BASE=http://127.0.0.1:8033 venv/Scripts/python.exe labs_sharing_verify.py
BASE=http://127.0.0.1:8033 venv/Scripts/python.exe labs_autograder_verify.py
BASE=http://127.0.0.1:8033 venv/Scripts/python.exe page_sweep.py
```

Expected: pytest all pass (416 pre-existing + ~25 new), both labs suites green, page_sweep 25/25.

- [ ] **Step 4: Update README status + commit**

Append to the README status section (`README.md:417` area): one sentence — Slice C2 shipped: lab assignments with sealed server-side tests, signed grading sessions, server-computed scores/late penalties into the existing gradebook, teacher checkpoint view + snapshot viewer, XP/lesson-progress roll-up; next: Slice E.

```bash
git add labs_assignment_verify.py README.md
git commit -m "test(labs): C2 live verify suite; README status"
```

---

## Self-Review Notes (already applied)

- Spec §4 grade/submit both validate the token and recompute points server-side — Tasks 2 & 4 cover; `grade` does NOT check the deadline (feedback stays available after close for review) while `grading_session` and `submit` DO — matching spec §10 "banner shows closed state". A student can therefore hold a pre-deadline token for ≤5 min past close for `grade` (feedback only, not submit) — accepted.
- Spec §5 "re-publish blocked once submissions exist" → Task 4 `reseal`; "later edits don't leak" → provenance-only FK, sealed copies fixed at publish.
- Spec §7 streak (`record_activity`) fires on submit (Task 4), not on teacher override — matches "on submit".
- Spec §8 teacher UI = Task 8; student surfaces = Task 7 rail list + deep links; `lab_id` on assignment serializers (Task 5) lets existing assignment lists link later without another API change.
- Type consistency: `results` dict shape `{cell_id: {status, points, max}}` is identical in grading.py, attempt.latest_results, LabSubmission.check_results, lab_summary.results, and the client `_applyServerResults`.
