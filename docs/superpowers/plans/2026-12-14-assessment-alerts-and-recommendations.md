# Assessment Alerts and Syllabus Recommendations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver multi-channel (In-App, Email, SMS) alerts and deterministic syllabus topic/subtopic reading & practice recommendations to PassMark Online test-takers, approved parents/guardians, and quiz teachers across CBT exams, practice tests, and standalone quizzes.

**Architecture:** Extend `apps.notifications` models (`Notification`, `NotificationPreference`, `SmsMessage`) with assessment notification types, structured `metadata`, `idempotency_key` deduplication, and channel toggles. Build a pure deterministic syllabus recommendation engine (`apps/exambank/services/recommendations.py`) backed by `exam_taxonomy.json` and `categorize.py`, then wire an isolated multi-channel alert service (`apps/notifications/services.py` + Celery tasks + management command) into real-time exam/practice/quiz transitions (`transaction.on_commit`) and hourly closing/digest sweeps, surfacing recommendations on result screens, `/notifications/`, and `/settings/`.

**Tech Stack:** Django 5.2, Django REST Framework, Celery + Beat, Alpine.js, Tailwind CSS v3 (`--t-*` design tokens), `pytest-django`.

**Spec:** `docs/superpowers/specs/2026-12-14-assessment-alerts-and-recommendations-design.md`

## Global Constraints

- Only the 7 `LOCAL_APPS` in `config/settings/base.py` exist (`apps.core`, `apps.accounts`, `apps.exambank`, `apps.quizzes`, `apps.billing`, `apps.notifications`, `apps.analytics`); zero imports to retired apps.
- Design tokens only (`--t-*` CSS custom properties) and logical RTL utilities (`ps-*`, `pe-*`, `ms-*`, `me-*`, `start-*`, `end-*`); no raw hex in component CSS.
- Component scripts registering `Alpine.data(...)` or `window.*` factories must load above Alpine.js in `templates/base.html`; page-local `x-data` functions inside `{% block extra_js %}` or inline page scripts follow existing template conventions.
- Zero legacy brand or retired-mode copy leaks (`PassMark Online` branding only, enforced by `tests/test_passmark_pages.py`).
- Every paginated DRF `QuerySet` must define deterministic ordering.
- Every alert hook must isolate DB writes in its own `transaction.atomic()` savepoint and run via `transaction.on_commit(...)` so notification/email/SMS errors never fail or roll back an exam, practice, or quiz submission.

## Review Focus

1. **Master SMS consent (`User.sms_notifications`) vs preference toggles:** `apps.notifications.sms.notify_user()` checks `user.sms_notifications` (`default=False` on `User`); if a user toggles `sms_exam_alerts` or `sms_study_recommendations` in `/settings/`, `NotificationPreferenceViewSet` must sync `user.sms_notifications = bool(pref.sms_exam_alerts or pref.sms_study_recommendations)` when SMS fields are explicitly updated so opting in via Settings actually enables SMS delivery (tested in Task 1).
2. **Anonymous visitor exam sittings (`ExamSession.user is None`):** Guest free-trial visitors (`ExamVisitor`) submit `ExamSession` rows with `user=None`; `sessions.submit()` and `sessions.state()` must skip account notification dispatch cleanly without `AttributeError` while still returning session state (tested in Task 4).
3. **Quiz manual-grading detection with mixed auto + essay questions:** A quiz containing both `multiple_choice` and `essay`/`code` questions sets `QuizAttempt.status = 'completed'` in `calculate_score()` before the teacher grades the essay; `notify_quiz_submitted()` must detect ungraded manual questions (`question_type in ('essay', 'code')`), alert `quiz.created_by` with `grading_needed`, and hold final guardian `quiz_result` alerts until `QuizAttemptViewSet.grade()` completes (tested in Task 4).
4. **Unapproved or rejected `GuardianLink` rows:** `GuardianLink` rows with `status='pending'` or `status='rejected'` (or `guardian.is_active=False`) must never receive child exam/quiz result notifications (tested in Task 3).
5. **Replayed submissions & repeated scheduled sweeps:** Submitting the same `client_id` / already-closed `ExamSession` / `QuizAttempt` twice, or running `sweep_assessment_alerts_task` twice within the same 24h closing window or digest period, must produce exactly one `Notification`, one email, and one `SmsMessage` per recipient (tested in Tasks 3 & 4).

---

## File Map

- **Modify:** `apps/notifications/models.py` — Add assessment `Notification` types, `idempotency_key`, `metadata`, `delivered_via_sms`, `NotificationPreference` assessment toggles + `last_digest_sent_at`, and `SmsMessage` purposes (`exam_alert`, `study_nudge`); widen `notification_type` to `max_length=32`.
- **Create:** `apps/notifications/migrations/0004_assessment_alerts_and_preferences.py` — Schema migration for `Notification`, `NotificationPreference`, and `SmsMessage`.
- **Modify:** `apps/notifications/serializers.py` — Expose `metadata`, `delivered_via_sms`, and new `NotificationPreference` fields + `sms_notifications` consent sync.
- **Modify:** `apps/notifications/views.py` — Support `PATCH`/`PUT` on `/api/v1/notification-preferences/` without requiring a PK URL (`put`/`patch` collection action or `detail=False` update) and sync `request.user.sms_notifications`.
- **Create:** `apps/exambank/services/recommendations.py` — Deterministic syllabus analysis (`analyze_exam_attempt`, `analyze_quiz_attempt`, `student_study_plan`).
- **Create:** `apps/notifications/services.py` — Fault-isolated multi-channel dispatcher (`dispatch_alert`) + domain builders (`notify_exam_session_submitted`, `notify_practice_attempt_recorded`, `notify_quiz_submitted`, `notify_quiz_graded`, `notify_assessment_published`, `sweep_closing_assessments`, `sweep_study_nudges`).
- **Modify:** `apps/notifications/tasks.py` — Add `send_notification_email_task`, `notify_published_assessment_task`, and `sweep_assessment_alerts_task`.
- **Create:** `apps/notifications/management/commands/send_assessment_alerts.py` — CLI management command running closing-soon & study-nudge sweeps.
- **Modify:** `config/settings/production.py` & `config/settings/local_server.py` — Register `sweep-assessment-alerts` in `CELERY_BEAT_SCHEDULE`.
- **Modify:** `apps/exambank/services/sessions.py` — Trigger `notify_exam_session_submitted` on `submit()` commit and attach `recommendations` + `improvement_summary` to closed `state()`.
- **Modify:** `apps/exambank/services/practice.py` — Trigger `notify_practice_attempt_recorded` on `record_attempt()` commit.
- **Modify:** `apps/exambank/access_views.py` — Trigger `notify_assessment_published('mock', row.pk)` in `MockViewSet` when an active mock opens.
- **Modify:** `apps/exambank/views.py` — Pass `recommendations` into `attempt_page` context.
- **Modify:** `apps/quizzes/views.py` & `apps/quizzes/serializers.py` — Trigger `notify_quiz_submitted`, `notify_quiz_graded`, and `notify_assessment_published('quiz', quiz.pk)`; expose `recommendations`, `improvement_summary`, and `needs_manual_grading` on `QuizAttemptSerializer`.
- **Modify:** `templates/notifications/index.html`, `templates/exams/_exam_runner.html`, `templates/exams/attempt_report.html`, `templates/quizzes/take.html`, `templates/accounts/settings.html` — Render recommendation cards, alert badges/icons, and notification preference toggles.
- **Create:** `tests/test_assessment_alerts.py` — Comprehensive unit, integration, multi-channel, idempotency, sweep, and UI tests.

---

### Task 1: Notification Models, Migration & Preferences API

**Files:**
- Modify: `apps/notifications/models.py`
- Create: `apps/notifications/migrations/0004_assessment_alerts_and_preferences.py`
- Modify: `apps/notifications/serializers.py`
- Modify: `apps/notifications/views.py`
- Test: `tests/test_assessment_alerts.py`

**Interfaces:**
- Produces:
  - `Notification.TYPE_EXAM_RESULT = 'exam_result'`, `TYPE_QUIZ_RESULT = 'quiz_result'`, `TYPE_PRACTICE_RESULT = 'practice_result'`, `TYPE_STUDY_RECOMMENDATION = 'study_recommendation'`, `TYPE_ASSESSMENT_ALERT = 'assessment_alert'`, `TYPE_GRADING_NEEDED = 'grading_needed'`
  - `Notification` fields: `idempotency_key: Optional[str]`, `metadata: dict`, `delivered_via_sms: bool`
  - `NotificationPreference` fields: `email_exam_alerts: bool`, `email_study_recommendations: bool`, `sms_exam_alerts: bool`, `sms_study_recommendations: bool`, `inapp_study_recommendations: bool`, `last_digest_sent_at: Optional[datetime]`
  - `SmsMessage.PURPOSE_CHOICES` entries: `'exam_alert'`, `'study_nudge'`
  - Endpoint `PATCH /api/v1/notification-preferences/` updating current user's `NotificationPreference` and syncing `user.sms_notifications`

- [ ] **Step 1: Write failing model & preference API tests in `tests/test_assessment_alerts.py`**

```python
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.notifications.models import Notification, NotificationPreference, SmsMessage

User = get_user_model()


@pytest.mark.django_db
def test_notification_assessment_fields_and_preference_sms_sync():
    user = User.objects.create_user(
        username='cand1',
        email='cand1@passmark.test',
        password='Password123!',
        role='student',
        phone='+23276111222',
    )
    assert user.sms_notifications is False

    note = Notification.objects.create(
        recipient=user,
        notification_type=Notification.TYPE_STUDY_RECOMMENDATION,
        title='Topics to review',
        message='Review Quadratic Equations',
        idempotency_key='test-idem-1',
        metadata={'recommendations': [{'topic': 'Algebraic Processes'}]},
        delivered_via_sms=True,
    )
    assert note.notification_type == 'study_recommendation'
    assert note.delivered_via_sms is True
    assert note.metadata['recommendations'][0]['topic'] == 'Algebraic Processes'

    purpose_keys = dict(SmsMessage.PURPOSE_CHOICES)
    assert 'exam_alert' in purpose_keys
    assert 'study_nudge' in purpose_keys

    client = APIClient()
    client.force_authenticate(user=user)
    res = client.get('/api/v1/notification-preferences/')
    assert res.status_code == 200
    assert res.data['email_exam_alerts'] is True
    assert res.data['sms_exam_alerts'] is True
    assert res.data['inapp_study_recommendations'] is True

    patch_res = client.patch(
        '/api/v1/notification-preferences/',
        {'sms_exam_alerts': True, 'sms_study_recommendations': False, 'daily_digest': True},
        format='json',
    )
    assert patch_res.status_code == 200
    user.refresh_from_db()
    assert user.sms_notifications is True

    off_res = client.patch(
        '/api/v1/notification-preferences/',
        {'sms_exam_alerts': False, 'sms_study_recommendations': False},
        format='json',
    )
    assert off_res.status_code == 200
    user.refresh_from_db()
    assert user.sms_notifications is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py::test_notification_assessment_fields_and_preference_sms_sync -v`
Expected: FAIL with `AttributeError: type object 'Notification' has no attribute 'TYPE_STUDY_RECOMMENDATION'`.

- [ ] **Step 3: Update `apps/notifications/models.py`, `serializers.py`, `views.py`, and generate migration**

Update `apps/notifications/models.py`:
```python
    TYPE_COURSE_UPDATE = 'course_update'
    TYPE_ASSIGNMENT = 'assignment'
    TYPE_GRADE = 'grade'
    TYPE_ENROLLMENT = 'enrollment'
    TYPE_CERTIFICATE = 'certificate'
    TYPE_ANNOUNCEMENT = 'announcement'
    TYPE_REMINDER = 'reminder'
    TYPE_SYSTEM = 'system'
    TYPE_EXAM_RESULT = 'exam_result'
    TYPE_QUIZ_RESULT = 'quiz_result'
    TYPE_PRACTICE_RESULT = 'practice_result'
    TYPE_STUDY_RECOMMENDATION = 'study_recommendation'
    TYPE_ASSESSMENT_ALERT = 'assessment_alert'
    TYPE_GRADING_NEEDED = 'grading_needed'

    TYPE_CHOICES = [
        (TYPE_COURSE_UPDATE, 'Course Update'),
        (TYPE_ASSIGNMENT, 'Assignment'),
        (TYPE_GRADE, 'Grade'),
        (TYPE_ENROLLMENT, 'Enrollment'),
        (TYPE_CERTIFICATE, 'Certificate'),
        (TYPE_ANNOUNCEMENT, 'Announcement'),
        (TYPE_REMINDER, 'Reminder'),
        (TYPE_SYSTEM, 'System'),
        (TYPE_EXAM_RESULT, 'Exam Result'),
        (TYPE_QUIZ_RESULT, 'Quiz Result'),
        (TYPE_PRACTICE_RESULT, 'Practice Result'),
        (TYPE_STUDY_RECOMMENDATION, 'Study Recommendation'),
        (TYPE_ASSESSMENT_ALERT, 'Exam & Quiz Alert'),
        (TYPE_GRADING_NEEDED, 'Grading Needed'),
    ]
```
Set `notification_type = models.CharField(max_length=32, choices=TYPE_CHOICES, default=TYPE_SYSTEM)` and add to `Notification`:
```python
    idempotency_key = models.CharField(max_length=120, unique=True, null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    delivered_via_sms = models.BooleanField(default=False)
```
Add to `NotificationPreference`:
```python
    email_exam_alerts = models.BooleanField(default=True)
    email_study_recommendations = models.BooleanField(default=True)
    sms_exam_alerts = models.BooleanField(default=True)
    sms_study_recommendations = models.BooleanField(default=True)
    inapp_study_recommendations = models.BooleanField(default=True)
    last_digest_sent_at = models.DateTimeField(null=True, blank=True)
```
Add to `SmsMessage.PURPOSE_CHOICES`:
```python
        ('exam_alert', 'Exam & quiz alert'),
        ('study_nudge', 'Study recommendation'),
```

Update `apps/notifications/serializers.py`:
```python
class NotificationSerializer(serializers.ModelSerializer):
    """Notification serializer."""
    class Meta:
        model = Notification
        fields = [
            'id', 'notification_type', 'title', 'message',
            'action_url', 'action_text',
            'related_object_type', 'related_object_id',
            'metadata',
            'is_read', 'is_important',
            'delivered_via_push', 'delivered_via_email', 'delivered_via_sms',
            'created_at', 'read_at',
        ]
        read_only_fields = ['id', 'created_at']


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    """Notification preference serializer."""
    sms_consent = serializers.BooleanField(source='user.sms_notifications', read_only=True)

    class Meta:
        model = NotificationPreference
        fields = [
            'email_course_updates', 'email_assignments',
            'email_grades', 'email_announcements',
            'email_exam_alerts', 'email_study_recommendations',
            'push_course_updates', 'push_assignments',
            'push_grades', 'push_announcements',
            'sms_exam_alerts', 'sms_study_recommendations',
            'inapp_study_recommendations',
            'daily_digest', 'weekly_digest',
            'last_digest_sent_at', 'sms_consent',
        ]
        read_only_fields = ['last_digest_sent_at', 'sms_consent']
```

Update `NotificationPreferenceViewSet` in `apps/notifications/views.py` to support collection-level `PATCH`/`PUT` on `/api/v1/notification-preferences/` and sync `user.sms_notifications`:
```python
class NotificationPreferenceViewSet(viewsets.ModelViewSet):
    """Notification preference ViewSet."""
    serializer_class = NotificationPreferenceSerializer
    permission_classes = [IsActiveUser]
    ordering = ['-updated_at']

    def get_queryset(self):
        return NotificationPreference.objects.filter(user=self.request.user).order_by('-updated_at')

    def get_object(self):
        preference, _created = NotificationPreference.objects.get_or_create(
            user=self.request.user
        )
        return preference

    def _sync_sms_consent(self, pref, incoming_data):
        if 'sms_exam_alerts' in incoming_data or 'sms_study_recommendations' in incoming_data:
            want_sms = bool(pref.sms_exam_alerts or pref.sms_study_recommendations)
            if getattr(self.request.user, 'sms_notifications', None) != want_sms:
                self.request.user.sms_notifications = want_sms
                self.request.user.save(update_fields=['sms_notifications'])

    def perform_update(self, serializer):
        pref = serializer.save()
        self._sync_sms_consent(pref, self.request.data)

    def list(self, request, *args, **kwargs):
        if request.method in ('PATCH', 'PUT'):
            return self._update_singleton(request, partial=(request.method == 'PATCH'))
        serializer = self.get_serializer(self.get_object())
        return Response(serializer.data)

    def _update_singleton(self, request, partial=True):
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(serializer.data)
```
And wire `patch` and `put` on the collection route in `apps/notifications/urls.py` (or via `@action` / `http_method_names` + overriding `NotificationPreferenceViewSet` router mapping) by adding a clean router-compatible handler in `apps/notifications/urls.py`:
```python
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import NotificationViewSet, NotificationPreferenceViewSet

router = DefaultRouter()
router.register(r'notifications', NotificationViewSet, basename='notification')
router.register(r'notification-preferences', NotificationPreferenceViewSet, basename='notification-preference')

pref_singleton = NotificationPreferenceViewSet.as_view({
    'get': 'list',
    'post': 'create',
    'patch': 'partial_update_me',
    'put': 'update_me',
})

urlpatterns = [
    path('notification-preferences/', pref_singleton, name='notification-preference-me'),
    path('', include(router.urls)),
]
```
(With `partial_update_me` and `update_me` methods on `NotificationPreferenceViewSet` calling `_update_singleton(request, partial=True/False)`).

Generate migration:
Run: `.\venv\Scripts\python.exe manage.py makemigrations notifications --name assessment_alerts_and_preferences`

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py::test_notification_assessment_fields_and_preference_sms_sync -v`
Expected: PASS.

---

### Task 2: Deterministic Syllabus Recommendation Engine

**Files:**
- Create: `apps/exambank/services/recommendations.py`
- Test: `tests/test_assessment_alerts.py`

**Interfaces:**
- Consumes:
  - `apps.exambank.services.categorize.categorize(stem, options=None, subject='')` & `taxonomy()`, `canonical_subject()`
  - `apps.exambank.services.practice.practice_url(exam_type, subject, topic='', count=10, mode='practice')` & `_untried_topics()`
  - `apps.quizzes.views.scoped_quizzes_for(user)`
- Produces:
  - `analyze_exam_attempt(attempt: ExamPracticeAttempt, limit: int = 3) -> dict`
  - `analyze_quiz_attempt(quiz_attempt: QuizAttempt, limit: int = 3) -> dict`
  - `student_study_plan(student, limit: int = 3) -> dict`

- [ ] **Step 1: Write failing recommendation engine tests in `tests/test_assessment_alerts.py`**

```python
from decimal import Decimal
from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt
from apps.exambank.services.recommendations import (
    analyze_exam_attempt,
    analyze_quiz_attempt,
    student_study_plan,
)
from apps.quizzes.models import Question, QuestionTag, Quiz, QuizAttempt


@pytest.mark.django_db
def test_analyze_exam_attempt_extracts_weak_topics_subtopics_and_links():
    student = User.objects.create_user(
        username='cand_rec', email='cand_rec@passmark.test', password='Password123!', role='student'
    )
    matching_quiz = Quiz.objects.create(
        title='WASSCE Algebra Mastery Quiz',
        exam_type='WASSCE',
        subject='Mathematics',
        topic='Algebraic Processes',
        is_active=True,
        is_published=True,
    )
    attempt = ExamPracticeAttempt.objects.create(
        student=student,
        client_id='rec-attempt-1',
        exam_type='WASSCE',
        subject='Mathematics',
        mode='exam',
        paper_seed='1234abcd',
        total=4,
        answered=4,
        correct=1,
        percentage=Decimal('25.0'),
        grade='F9',
    )
    ExamAttemptItem.objects.bulk_create([
        ExamAttemptItem(
            attempt=attempt, question_key='q1', topic='Algebraic Processes',
            answered=True, is_correct=False, position=0,
            question_text='Solve the quadratic equation x^2 - 5x + 6 = 0.',
            chosen_answer='x = 1, 6', correct_answer='x = 2, 3',
        ),
        ExamAttemptItem(
            attempt=attempt, question_key='q2', topic='Algebraic Processes',
            answered=True, is_correct=False, position=1,
            question_text='Solve the simultaneous equations 2x + y = 7 and x - y = 2.',
            chosen_answer='x = 1', correct_answer='x = 3, y = 1',
        ),
        ExamAttemptItem(
            attempt=attempt, question_key='q3', topic='Trigonometry',
            answered=True, is_correct=False, position=2,
            question_text='Find the bearing of B from A given sin theta = 0.5.',
            chosen_answer='030', correct_answer='060',
        ),
        ExamAttemptItem(
            attempt=attempt, question_key='q4', topic='Sets and Logic',
            answered=True, is_correct=True, position=3,
            question_text='Find the intersection of sets A and B.',
            chosen_answer='{2}', correct_answer='{2}',
        ),
    ])

    report = analyze_exam_attempt(attempt)
    assert report['needs_improvement'] is True
    topics = [r['topic'] for r in report['recommendations']]
    assert 'Algebraic Processes' in topics
    alg = next(r for r in report['recommendations'] if r['topic'] == 'Algebraic Processes')
    assert alg['accuracy_pct'] == 0.0
    assert 'Quadratic Equations' in alg['subtopics_to_read']
    assert 'Simultaneous Equations' in alg['subtopics_to_read']
    assert 'topic=Algebraic+Processes' in alg['practice_url']
    assert alg['quiz_url'] == f'/quizzes/{matching_quiz.pk}/'
    assert report['summary_line']


@pytest.mark.django_db
def test_analyze_quiz_attempt_and_high_scorer_next_topics():
    student = User.objects.create_user(
        username='cand_qrec', email='cand_qrec@passmark.test', password='Password123!', role='student'
    )
    quiz = Quiz.objects.create(
        title='Biology Cell & Genetics Quiz',
        exam_type='WASSCE',
        subject='Biology',
        is_active=True,
        is_published=True,
    )
    tag_gen = QuestionTag.objects.create(name='Genetics', slug='genetics')
    q1 = Question.objects.create(
        quiz=quiz,
        question_text='Which process explains osmosis across a cell membrane?',
        question_type=Question.TYPE_MULTIPLE_CHOICE,
        options=[{'text': 'Diffusion of water', 'is_correct': True}, {'text': 'Active pumping', 'is_correct': False}],
        points=1,
        order=1,
    )
    q2 = Question.objects.create(
        quiz=quiz,
        question_text='Define a dominant allele in DNA heredity.',
        question_type=Question.TYPE_SHORT_ANSWER,
        correct_answer='expressed allele',
        points=1,
        order=2,
    )
    q2.tags.add(tag_gen)

    qa = QuizAttempt.objects.create(
        quiz=quiz,
        student=student,
        answers={str(q1.id): {'answer': 'Active pumping'}, str(q2.id): {'answer': 'expressed allele'}},
        attempt_number=1,
    )
    qa.calculate_score()

    res = analyze_quiz_attempt(qa)
    assert res['needs_improvement'] is True
    assert any(r['topic'] == 'Cell Biology' for r in res['recommendations'])
    cell = next(r for r in res['recommendations'] if r['topic'] == 'Cell Biology')
    assert 'Transport Across Membranes' in cell['subtopics_to_read']

    plan = student_study_plan(student)
    assert any(r['topic'] == 'Cell Biology' for r in plan['recommendations'])

    # High-scorer path (>= 85%, no weak topics) -> next_topic suggestions
    qa2 = QuizAttempt.objects.create(
        quiz=quiz,
        student=student,
        answers={str(q1.id): {'answer': 'Diffusion of water'}, str(q2.id): {'answer': 'expressed allele'}},
        attempt_number=2,
    )
    qa2.calculate_score()
    res_high = analyze_quiz_attempt(qa2)
    assert res_high['needs_improvement'] is False
    assert len(res_high['recommendations']) >= 1
    assert res_high['recommendations'][0]['kind'] == 'next_topic'
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py -k "analyze_" -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'apps.exambank.services.recommendations'`.

- [ ] **Step 3: Implement `apps/exambank/services/recommendations.py`**

Create `apps/exambank/services/recommendations.py` implementing:
- `_extract_subtopics(subject, topic, texts)`: checks `taxonomy().get(canonical_subject(subject))['topics'].get(topic)`: matches `sub` keywords across all missed question texts using `categorize._hits` (or `categorize(txt, [], subject)['subtopic']`), and if no `sub` matches, returns up to 3 readable title-cased concept keywords from `tspec.get('kw', [])[:3]`.
- `_matching_quiz(student, exam_type, subject, topic)`: queries `scoped_quizzes_for(student)` (when `student` is authenticated) filtering `is_published=True, is_active=True` matching `subject__iexact=subject` and (`topic__iexact=topic` or `title__icontains=topic`), returning `('/quizzes/<pk>/', quiz.title)` or `('', '')`.
- `analyze_exam_attempt(attempt, limit=3)`: aggregates `attempt.items.all()`, identifies `< 60.0%` weak topics on this attempt (sorted by lowest accuracy, then highest total questions), supplements with historical weak topics if fewer than `limit`, or when `float(attempt.percentage) >= 85.0` and no weak topics exist, suggests untried syllabus topics (`kind='next_topic'`). Builds concise `summary_line` naming weak topics and subtopics to read.
- `analyze_quiz_attempt(quiz_attempt, limit=3)`: evaluates every active `Question` on `quiz_attempt.quiz` (handling `multiple_choice`, `true_false`, `short_answer`, `fill_blank`, `matching`, plus teacher-assigned `answers[qid].get('score')` on `essay`/`code`), resolves topic via `Question.tags.first()`, `categorize(...)['topic']`, or `quiz.topic` / `'General'`, and returns the same `RecommendationPayload` contract (plus `'ungraded_manual_count'` for pending essays/code).
- `student_study_plan(student, limit=3)`: combines weak topics (`< 60.0%`) across `ExamAttemptItem` and completed/graded `QuizAttempt` history for periodic study digests.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py -k "analyze_" -v`
Expected: PASS.

---

### Task 3: Multi-Channel Alert Dispatcher, Scheduled Sweep & Management Command

**Files:**
- Create: `apps/notifications/services.py`
- Modify: `apps/notifications/tasks.py`
- Create: `apps/notifications/management/commands/send_assessment_alerts.py`
- Modify: `config/settings/production.py`
- Modify: `config/settings/local_server.py`
- Test: `tests/test_assessment_alerts.py`

**Interfaces:**
- Consumes:
  - `apps.exambank.services.recommendations`: `analyze_exam_attempt`, `analyze_quiz_attempt`, `student_study_plan`
  - `apps.notifications.sms.notify_user(user, text, purpose, *, idempotency_key=None)`
  - `apps.accounts.models.GuardianLink` (`STATUS_APPROVED`)
- Produces:
  - `dispatch_alert(recipient, *, notification_type, title, message, action_url='', action_text='', related_object_type='', related_object_id='', idempotency_key=None, metadata=None, is_important=False, category='exam', email_subject='', email_body='', sms_text='') -> Optional[Notification]`
  - `notify_exam_session_submitted(session_id) -> list[Notification]`
  - `notify_practice_attempt_recorded(attempt_id) -> Optional[Notification]`
  - `notify_quiz_submitted(quiz_attempt_id) -> list[Notification]`
  - `notify_quiz_graded(quiz_attempt_id) -> list[Notification]`
  - `notify_assessment_published(kind: str, object_id: str) -> int`
  - `sweep_closing_assessments(hours: int = 24) -> int`
  - `sweep_study_nudges() -> int`

- [ ] **Step 1: Write failing multi-channel, guardian, idempotency & sweep tests in `tests/test_assessment_alerts.py`**

Add tests covering:
1. `test_dispatch_alert_multichannel_preferences_and_idempotency` (verifies In-App `Notification`, `mail.outbox` email, and `SmsMessage` with `SMS_BACKEND='console'` via `override_settings` / `monkeypatch`, verifies duplicate `idempotency_key` does not send twice, and verifies disabling `email_exam_alerts` / `sms_exam_alerts` suppresses those channels).
2. `test_guardian_routing_only_notifies_approved_active_guardians` (creates one `STATUS_APPROVED` guardian, one `STATUS_PENDING` guardian, and one `STATUS_REJECTED` guardian; verifies only the approved guardian gets the child's timed exam result & weak-topic summary).
3. `test_sweep_closing_assessments_and_periodic_study_nudges` (creates an `ExamMock` closing in 6 hours and a published `Quiz` closing in 12 hours; verifies unsubmitted student receives closing alerts once, already-submitted student is skipped, and `sweep_study_nudges()` sends weak-topic reading digest once and updates `last_digest_sent_at`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py -k "dispatch_alert or guardian_routing or sweep_closing" -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'apps.notifications.services'`.

- [ ] **Step 3: Implement `apps/notifications/services.py`, `tasks.py`, `send_assessment_alerts.py`, and Beat schedule**

Implement `apps/notifications/services.py` with:
- Savepoint-protected `dispatch_alert(...)` checking `user.is_active` and `not organization_suspended(user)`, checking `NotificationPreference` (`email_exam_alerts` / `sms_exam_alerts` for `category='exam'`; `inapp_study_recommendations` / `email_study_recommendations` / `sms_study_recommendations` for `category='study'`), sending email via `send_notification_email_task` (with inline `django.core.mail.send_mail` fallback when broker is unavailable or eager), and queuing SMS via `sms.notify_user(...)`.
- `approved_guardians_for(student)` returning active `User` objects from `GuardianLink.objects.filter(student=student, status=GuardianLink.STATUS_APPROVED, guardian__is_active=True).select_related('guardian')`.
- `quiz_needs_manual_grading(quiz_attempt)` checking if any active question on `quiz_attempt.quiz` has `question_type in (Question.TYPE_ESSAY, Question.TYPE_CODE)` and lacks a `'score'` entry in `quiz_attempt.answers.get(str(q.id), {})`.
- All 5 domain notification builders + `sweep_closing_assessments(hours=24)` + `sweep_study_nudges()`.
- Update `apps/notifications/tasks.py` with `@shared_task` wrappers (`send_notification_email_task`, `notify_published_assessment_task`, `sweep_assessment_alerts_task`).
- Create `apps/notifications/management/commands/send_assessment_alerts.py` calling `sweep_closing_assessments()` and `sweep_study_nudges()`.
- Add `'sweep-assessment-alerts'` (`3600.0` seconds) to `CELERY_BEAT_SCHEDULE` in `config/settings/production.py` and `config/settings/local_server.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py -k "dispatch_alert or guardian_routing or sweep_closing" -v`
Expected: PASS.

---

### Task 4: Wire Real-Time Assessment Hooks & Result API Payloads

**Files:**
- Modify: `apps/exambank/services/sessions.py`
- Modify: `apps/exambank/services/practice.py`
- Modify: `apps/exambank/access_views.py`
- Modify: `apps/exambank/views.py`
- Modify: `apps/quizzes/views.py`
- Modify: `apps/quizzes/serializers.py`
- Test: `tests/test_assessment_alerts.py`

**Interfaces:**
- Consumes:
  - `apps.notifications.services`: `notify_exam_session_submitted`, `notify_practice_attempt_recorded`, `notify_quiz_submitted`, `notify_quiz_graded`, `notify_assessment_published`
  - `apps.exambank.services.recommendations`: `analyze_exam_attempt`, `analyze_quiz_attempt`
- Produces:
  - `sessions.state(s)['result']['recommendations']` & `['improvement_summary']`
  - `QuizAttemptSerializer` fields: `recommendations`, `improvement_summary`, `needs_manual_grading`
  - `attempt_page` template context: `recommendations`, `improvement_summary`

- [ ] **Step 1: Write failing end-to-end hook tests in `tests/test_assessment_alerts.py`**

Add tests verifying:
1. `test_cbt_session_submit_and_visitor_session_safety`: Signed-in CBT `ExamSession` `submit()` emits `exam_result` with weak-topic `metadata.recommendations` to student + approved guardian, populates `sessions.state(s)['result']['recommendations']`, and anonymous visitor `ExamSession(user=None, visitor=...)` submits cleanly with 0 `Notification` rows.
2. `test_practice_record_attempt_triggers_practice_recommendation_alert`: `practice.record_attempt()` creates a `practice_result` notification once and replays idempotently.
3. `test_quiz_submit_manual_grading_teacher_alert_then_graded_alert`: Submitting a quiz with an `essay` question sends `grading_needed` to `quiz.created_by` and holds guardian `quiz_result` until teacher posts `/api/v1/quiz-attempts/<id>/grade/`, which then delivers final `quiz_result` + recommendations to candidate and guardian.
4. `test_publishing_mock_and_quiz_notifies_target_cohort`: Creating an active `ExamMock` or publishing a `Quiz` targeting a `Group` / `Organization` sends `assessment_alert` notifications to group/org students.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py -k "cbt_session_submit or practice_record_attempt or quiz_submit_manual or publishing_mock" -v`
Expected: FAIL because hooks and serializer fields are not wired yet.

- [ ] **Step 3: Wire hooks and result serializer fields**

1. In `apps/exambank/services/sessions.py`:
   - In `state(s)`: when `closed` and `s.attempt_id`, attach `'recommendations'` and `'improvement_summary'` from `recommendations.analyze_exam_attempt(s.attempt)`.
   - At the end of `submit(s, ...)`: when `s.user_id`, register `transaction.on_commit(lambda sid=str(s.pk): notify_exam_session_submitted(sid))`.
2. In `apps/exambank/services/practice.py`:
   - In `record_attempt(user, payload)`: right before `return {'attempt': attempt, 'created': True}`, register `transaction.on_commit(lambda aid=str(attempt.pk): notify_practice_attempt_recorded(aid))`.
3. In `apps/exambank/access_views.py`:
   - In `MockViewSet.perform_create` (when `row.is_active`) and `perform_update` (when `row.is_active` and not `before.get('is_active')`), schedule `transaction.on_commit` to dispatch `notify_published_assessment_task` (with inline fallback to `notify_assessment_published('mock', str(row.pk))`).
4. In `apps/exambank/views.py`:
   - In `attempt_page`: compute `rec_data = recommendations.analyze_exam_attempt(a)` and pass `'recommendations': rec_data['recommendations']`, `'improvement_summary': rec_data['summary_line']` to `exams/attempt_report.html`.
5. In `apps/quizzes/serializers.py` & `apps/quizzes/views.py`:
   - Add `SerializerMethodField`s `recommendations`, `improvement_summary`, and `needs_manual_grading` on `QuizAttemptSerializer` (computed when `with_review` is set and attempt is completed/graded).
   - In `QuizViewSet.perform_create` / `perform_update`: when `is_published` becomes `True` on an active quiz, trigger `notify_published_assessment_task` / `notify_assessment_published('quiz', str(quiz.pk))` via `transaction.on_commit`.
   - In `QuizViewSet.submit`: schedule `transaction.on_commit(lambda qaid=str(attempt.pk): notify_quiz_submitted(qaid))`.
   - In `QuizAttemptViewSet.grade`: schedule `transaction.on_commit(lambda qaid=str(attempt.pk): notify_quiz_graded(qaid))`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py -v`
Expected: PASS.

---

### Task 5: Candidate UI Surfaces, Settings Alert Panel & Full Verification

**Files:**
- Modify: `templates/notifications/index.html`
- Modify: `templates/exams/_exam_runner.html`
- Modify: `templates/exams/attempt_report.html`
- Modify: `templates/quizzes/take.html`
- Modify: `templates/accounts/settings.html`
- Modify: `static/css/tailwind.css` & `templates/base.html` + `templates/accounts/auth_base.html` (only if CSS rebuild changes utilities)
- Test: `tests/test_assessment_alerts.py`

**Interfaces:**
- Consumes:
  - `/api/v1/notifications/` (`metadata.recommendations`, new `notification_type` values)
  - `/api/v1/notification-preferences/` (`GET` & `PATCH`)
  - `st.result.recommendations` in `_exam_runner.html`, `recommendations` in `attempt_report.html`, `result.recommendations` & `result.needs_manual_grading` in `quizzes/take.html`
- Produces:
  - Interactive UI cards for improvement recommendations and alert settings compliant with all `CLAUDE.md` §0 invariants.

- [ ] **Step 1: Write failing UI surface tests in `tests/test_assessment_alerts.py`**

Add tests verifying:
1. `test_attempt_report_page_renders_recommendations_and_read_subtopics`: `GET /exams/progress/attempts/<id>/` renders the "Where to Improve & Topics to Read" section, weak topic name, subtopics to read, and 1-click practice drill link.
2. `test_settings_and_notifications_pages_render_alert_controls`: Authenticated `GET /settings/` renders the Exam, Quiz & Study Alerts section (`id="alert-preferences"`), and `GET /notifications/` includes the assessment notification type labels and recommendation rendering template without any brand/token invariant violations.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py -k "renders_" -v`
Expected: FAIL because templates do not yet include the recommendation or alert-preferences sections.

- [ ] **Step 3: Update templates and rebuild CSS if needed**

1. `templates/notifications/index.html`:
   - Add `typeConfig` mappings & icons for `exam_result`, `quiz_result`, `practice_result`, `study_recommendation`, `assessment_alert`, and `grading_needed`; update empty-state copy to mention exams, quizzes, and study recommendations.
   - Render `n.metadata && n.metadata.recommendations && n.metadata.recommendations.length` inside each card showing each recommended topic, subtopics to read, and 1-click "Practice Topic" / "Take Quiz" links (`@click.stop`).
2. `templates/exams/_exam_runner.html`:
   - On the closed result card (`!cfg.visitor && st.result && st.result.recommendations && st.result.recommendations.length`), render a "Where to Improve & Topics to Read" panel with subtopics and 1-click practice/quiz links, plus dispatch `window.dispatchEvent(new CustomEvent('al:notif-refresh'))` when a sitting finishes so the topbar bell badge updates immediately.
3. `templates/exams/attempt_report.html`:
   - Above the "By topic" card, render the "Where to Improve & Topics to Read" card when `recommendations` is non-empty, with subtopics to read and 1-click drill/quiz buttons.
4. `templates/quizzes/take.html`:
   - On `phase === 'done' && result`, show a pending-grading notice if `result.needs_manual_grading`, render `result.recommendations` ("Where to Improve & Topics to Read" with subtopics + 1-click practice/quiz buttons), and fire `window.dispatchEvent(new CustomEvent('al:notif-refresh'))` after `submitQuiz()`.
5. `templates/accounts/settings.html`:
   - Add `<section class="bg-surface border border-border rounded-2xl p-6" id="alert-preferences" x-data="alertPreferences()">` with accessible switches/checkboxes for `email_exam_alerts`, `email_study_recommendations`, `sms_exam_alerts`, `sms_study_recommendations`, `inapp_study_recommendations`, `daily_digest`, and `weekly_digest`, backed by `Auth.apiFetch('/api/v1/notification-preferences/', ...)` and `al:toast` feedback.
6. Run `npm run build:css` so any Tailwind classes in modified templates are compiled into `static/css/tailwind.css`.

- [ ] **Step 4: Run full verification suite**

Run:
- `.\venv\Scripts\python.exe manage.py check`
- `.\venv\Scripts\python.exe manage.py makemigrations --check --dry-run`
- `.\venv\Scripts\python.exe -m pytest tests/test_assessment_alerts.py -v`
- `.\venv\Scripts\python.exe -m pytest -q`
Expected: 0 issues, all tests PASS.
