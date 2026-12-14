# PassMark Online — Exam, Quiz & Practice Alerts and Syllabus Recommendations Specification

- **Date:** 2026-12-14
- **Product Name:** PassMark Online
- **Target Apps:** `apps.notifications`, `apps.exambank`, `apps.quizzes`, `apps.accounts`
- **Delivery Channels:** In-App (`Notification`), Transactional Email (SMTP / Celery), Queued SMS (`SmsMessage` via `apps.notifications.sms`)

---

## 1. Purpose & Goals

Deliver timely, actionable notifications and personalized syllabus improvement recommendations to PassMark Online test-takers, approved parents/guardians, and quiz teachers across **timed CBT exams**, **study practice tests**, and **standalone quizzes**.

### Success Criteria
1. **Immediate Post-Assessment Alerts & Improvement Recommendations:** Whenever a signed-in candidate finishes a timed CBT exam (`ExamSession` mode `exam`, including `time_up` auto-submit), a study practice paper (`ExamSession` mode `practice` or `practice.record_attempt`), or a standalone quiz (`QuizAttempt` auto-completed or manually graded by a teacher), they receive a multi-channel alert summarizing their performance and listing concrete weak topics, syllabus subtopics to read, and 1-click drill/quiz links.
2. **New & Closing Assessment Alerts:** Candidates are alerted when a new `ExamMock` or `Quiz` targeting their group, organization, or class level opens/publishes, and reminded within 24 hours before a scheduled mock (`closes_at`) or quiz (`available_until`) closes if they have not completed it yet.
3. **Periodic Weak-Topic Study Nudges:** Scheduled daily/weekly digest reminders (`daily_digest` / `weekly_digest`) nudge candidates who have weak topics (`< 60%` accuracy) with prioritized reading topics and 1-click practice links.
4. **Guardian & Teacher Loops:**
   - Approved guardians (`GuardianLink.STATUS_APPROVED`) receive result & weak-topic improvement alerts for timed CBT exams and graded quizzes.
   - Quiz teachers/authors (`quiz.created_by`) receive `grading_needed` alerts when a submitted quiz contains questions requiring manual grading (`essay`, `code`, or rubric-graded items), and the candidate (+ approved guardians) receives the final result + recommendations once graded.
5. **Multi-Channel Safety & Idempotency:** Every alert supports In-App, Email, and SMS according to user `NotificationPreference`, uses deterministic `idempotency_key` deduplication so retries or sweeps never double-notify, and isolates all alert side-effects inside savepoints + `transaction.on_commit` so notification failures never disrupt exam or quiz submissions.

---

## 2. Data Model & Preference Schema (`apps/notifications/models.py`)

### 2.1 `Notification` Model Extensions
- **New `TYPE_CHOICES`:**
  - `TYPE_EXAM_RESULT = 'exam_result'` (`Exam Result`)
  - `TYPE_QUIZ_RESULT = 'quiz_result'` (`Quiz Result`)
  - `TYPE_PRACTICE_RESULT = 'practice_result'` (`Practice Result`)
  - `TYPE_STUDY_RECOMMENDATION = 'study_recommendation'` (`Study Recommendation`)
  - `TYPE_ASSESSMENT_ALERT = 'assessment_alert'` (`Exam & Quiz Alert`)
  - `TYPE_GRADING_NEEDED = 'grading_needed'` (`Grading Needed`)
  - Existing choices (`course_update`, `assignment`, `grade`, `enrollment`, `certificate`, `announcement`, `reminder`, `system`) remain preserved for backward compatibility.
- **New Fields & Column Width:**
  - Widen `notification_type` `max_length` from `20` to `32` to comfortably accommodate all assessment type identifiers.
  - `idempotency_key = models.CharField(max_length=120, unique=True, null=True, blank=True)`
  - `metadata = models.JSONField(default=dict, blank=True)` — structured payload containing `score_pct`, `grade`, `exam_type`, `subject`, `assessment_kind`, and `recommendations` list.
  - `delivered_via_sms = models.BooleanField(default=False)`

### 2.2 `NotificationPreference` Model Extensions
- **Assessment Channel Toggles:**
  - `email_exam_alerts = models.BooleanField(default=True)` — Email for exam/quiz/practice results, new mocks/quizzes, and closing deadlines.
  - `email_study_recommendations = models.BooleanField(default=True)` — Email for weak-topic reading & study nudges.
  - `sms_exam_alerts = models.BooleanField(default=True)` — SMS for exam/quiz/practice results, new mocks/quizzes, and closing deadlines (delivered when SMS gateway is enabled and user has a usable contact phone via `sms.notify_user`).
  - `sms_study_recommendations = models.BooleanField(default=True)` — SMS for periodic weak-topic study nudges.
  - `inapp_study_recommendations = models.BooleanField(default=True)` — In-app periodic weak-topic study nudges.
  - `last_digest_sent_at = models.DateTimeField(null=True, blank=True)` — Tracks last daily/weekly study nudge timestamp to prevent duplicate sends.

### 2.3 `SmsMessage` Purpose Extensions
- Extend `SmsMessage.PURPOSE_CHOICES` with:
  - `('exam_alert', 'Exam & quiz alert')`
  - `('study_nudge', 'Study recommendation')`

---

## 3. Deterministic Syllabus Recommendation Engine (`apps/exambank/services/recommendations.py`)

A pure, deterministic service with zero external AI dependencies that turns attempt results and historical performance into actionable reading & practice guidance.

### 3.1 Inputs & Analysis Functions
1. **`analyze_exam_attempt(attempt: ExamPracticeAttempt) -> dict`:**
   - Evaluates `attempt.items.all()`:
     - Groups answered & skipped items by `topic` (falling back to `categorize(item.question_text, [], attempt.subject)` when `topic` is blank or `'General'`).
     - For every missed or skipped item, calls `categorize(item.question_text, [], attempt.subject)` against `apps/exambank/data/exam_taxonomy.json` to extract matched syllabus **subtopics** (`sub` keys, e.g., *Quadratic Equations*, *Circle Theorems*, *Osmosis*). When a topic has no matched `sub` key in the taxonomy, falls back to the taxonomy topic's core concept terms (`kw[:4]`).
   - Computes per-topic accuracy on the current attempt and merges with cumulative weak topics (`< 60.0%` across `>= 3` historical answered items for that student).
2. **`analyze_quiz_attempt(quiz_attempt: QuizAttempt) -> dict`:**
   - Iterates active `Question` rows on `quiz_attempt.quiz`:
     - Determines each question's topic from: (a) first `QuestionTag.name`, (b) `categorize(question.question_text, question.options, quiz.subject)['topic']`, or (c) `quiz.topic` / `'General'`.
     - Extracts syllabus subtopics for missed/low-scoring questions via `categorize(...)`.
     - Evaluates correctness for auto-graded types (`multiple_choice`, `true_false`, `short_answer`, `fill_blank`, `matching`) and recorded `answers[qid]['score']` for manually graded questions (`essay`, `code`).
3. **`student_study_plan(student, limit: int = 3) -> dict`:**
   - Aggregates weak topics (`< 60.0%` accuracy) across both `ExamAttemptItem` and completed/graded `QuizAttempt` records over the student's history for periodic study nudges and dashboard/report cards.

### 3.2 Output Contract (`RecommendationPayload`)
Each analysis function returns a serializable dictionary:
```json
{
  "exam_type": "WASSCE",
  "subject": "Mathematics",
  "percentage": 52.0,
  "grade": "C6",
  "needs_improvement": true,
  "summary_line": "Focus on Algebraic Processes (33%) and Trigonometry (40%). Read: Quadratic Equations, Bearings.",
  "recommendations": [
    {
      "kind": "weak_topic",
      "exam_type": "WASSCE",
      "subject": "Mathematics",
      "topic": "Algebraic Processes",
      "accuracy_pct": 33.3,
      "correct": 1,
      "total": 3,
      "subtopics_to_read": ["Quadratic Equations", "Inequalities"],
      "practice_url": "/exams/practice/?tier=WASSCE&subject=Mathematics&count=10&mode=practice&topic=Algebraic+Processes",
      "quiz_url": "/quizzes/<uuid>/",
      "quiz_title": "WASSCE Algebraic Processes Drill"
    }
  ]
}
```
- **Matching Quiz Lookup:** Queries `scoped_quizzes_for(student)` for an active, published quiz matching `subject` and `topic` (case-insensitive); sets `quiz_url` / `quiz_title` when one exists, else `""`.
- **High-Performance Path (`percentage >= 85%` and zero `< 60%` topics):** Emits `kind: "next_topic"` recommendations pointing to untried syllabus topics from `exam_taxonomy.json` / `practice._untried_topics(...)`, or suggests a full timed exam sitting (`mode=exam`) if the completed sitting was study practice.

---

## 4. Multi-Channel Dispatcher & Trigger Architecture (`apps/notifications/services.py`)

### 4.1 Core Dispatcher (`dispatch_alert`)
- **Savepoint & Fault Isolation:** Every top-level notification builder runs through `_safe(fn, *args)` and wraps DB writes inside `with transaction.atomic():` savepoints so exceptions are logged and never propagate into exam/quiz workflows.
- **Recipient Filtering:** Skips inactive users (`not user.is_active`) and users belonging to suspended organizations (`organization_suspended(user)`).
- **Localization:** Formats `title`, `message`, `email_subject`, `email_body`, and `sms_text` inside `translation.override(user.language or settings.LANGUAGE_CODE)`.
- **Idempotency:** Checks `Notification.objects.filter(idempotency_key=key).first()` before creating; handles concurrent races via `IntegrityError` catch.
- **Channel Execution:**
  1. **In-App:** Creates `Notification` row (respecting `inapp_study_recommendations` when category is `'study'`).
  2. **Email:** When `user.email` is non-empty and preference (`email_exam_alerts` or `email_study_recommendations`) is `True`, queues `send_notification_email_task.delay(str(note.pk), subject, body)` via `transaction.on_commit` (falling back to inline `send_mail(..., fail_silently=True)` if Celery broker dispatch raises). Updates `Notification.delivered_via_email = True` once sent.
  3. **SMS:** When preference (`sms_exam_alerts` or `sms_study_recommendations`) is `True`, calls `sms.notify_user(user, sms_text[:160], purpose=purpose, idempotency_key=f"sms:{key}")`. If an `SmsMessage` is queued, updates `Notification.delivered_via_sms = True`.

### 4.2 Real-Time Domain Triggers (all scheduled via `transaction.on_commit`)

| # | Event | Call Site | Recipients | Notification Type & Idempotency Key |
|---|---|---|---|---|
| 1 | **CBT Exam or Practice Session Submitted** (`candidate` or `time_up`) | `apps/exambank/services/sessions.py` → `submit()` (when `created=True` and `s.user_id` is set) | Candidate (`exam_result` or `practice_result`); Approved Guardians when `s.mode == 'exam'` | `exam_result` / `practice_result`; `exam-session:{session.pk}:user:{uid}` |
| 2 | **Direct Study Practice Recorded** | `apps/exambank/services/practice.py` → `record_attempt()` (when `created=True`) | Candidate | `practice_result`; `practice-attempt:{attempt.pk}:user:{uid}` |
| 3 | **Standalone Quiz Submitted** | `apps/quizzes/views.py` → `QuizViewSet.submit()` | If manual grading needed (`essay` / `code`): `quiz.created_by` (`grading_needed`) + Candidate (`quiz_result` partial notice). If fully auto-graded: Candidate + Approved Guardians (when `quiz.quiz_type == 'graded'`) | `quiz_result` / `grading_needed`; `quiz-submit:{attempt.pk}:user:{uid}` |
| 4 | **Teacher Manual Quiz Grading Completed** | `apps/quizzes/views.py` → `QuizAttemptViewSet.grade()` | Candidate + Approved Guardians | `quiz_result`; `quiz-graded:{attempt.pk}:{graded_ts}:user:{uid}` |
| 5 | **New Mock Exam or Quiz Published** | `MockViewSet.perform_create/update` (`is_active=True` & open) and `QuizViewSet.perform_create/update` (`is_published` becomes `True`) | Active students in `target_group`, else `organization`, else platform cohort matching `exam_type` / `min_level`–`max_level` (via Celery task `notify_published_assessment_task` with inline fallback) | `assessment_alert`; `published:{kind}:{pk}:user:{uid}` |

### 4.3 Scheduled Sweep (`apps/notifications/tasks.py` & `manage.py send_assessment_alerts`)
- **`sweep_assessment_alerts_task`:** Registered in `CELERY_BEAT_SCHEDULE` (`config/settings/production.py` and `config/settings/local_server.py`, every 3600s) and callable manually via `python manage.py send_assessment_alerts`.
  1. **Closing-Soon Reminders (24h window):**
     - Finds active `ExamMock` rows with `now < closes_at <= now + 24h` and published `Quiz` rows with `now < available_until <= now + 24h`.
     - Alerts scoped candidates who do not yet have a submitted `ExamSession(mock=mock)` or completed `QuizAttempt(quiz=quiz)` using `idempotency_key=f"closing:{kind}:{pk}:user:{uid}"`.
  2. **Periodic Weak-Topic Study Nudges:**
     - Finds active `student` accounts whose `NotificationPreference` has `daily_digest=True` (`last_digest_sent_at` null or `<= now - 24h`) or `weekly_digest=True` (`last_digest_sent_at` null or `<= now - 7d`).
     - Calls `student_study_plan(student, limit=3)`. If weak topics (`< 60%`) exist, sends a `study_recommendation` alert with specific subtopics to read and 1-click drill/quiz links using a date-bucketed `idempotency_key` (`study-nudge:{uid}:{YYYY-MM-DD}`), and sets `last_digest_sent_at = now`.

---

## 5. API & UI Integration

### 5.1 API Serializer Enhancements
- **`NotificationSerializer` (`apps/notifications/serializers.py`):** Expose `metadata` and `delivered_via_sms`.
- **`NotificationPreferenceSerializer`:** Expose `email_exam_alerts`, `email_study_recommendations`, `sms_exam_alerts`, `sms_study_recommendations`, `inapp_study_recommendations`, alongside existing fields.
- **Session & Quiz Result Payloads:**
  - `sessions.state(s)` when `closed`: attach `'recommendations': analyze_exam_attempt(s.attempt)['recommendations']` and `'improvement_summary'` when `s.attempt_id` exists.
  - `QuizAttemptSerializer` (when `with_review` context is set and attempt is completed/graded): attach `'recommendations'` and `'improvement_summary'` from `analyze_quiz_attempt(attempt)`.

### 5.2 Templates & Frontend Surfaces
All templates strictly follow `CLAUDE.md` §0 invariants (`--t-*` CSS tokens only, RTL logical utilities `ps-*`/`pe-*`/`ms-*`/`me-*`, component scripts before Alpine.js, `PassMark Online` branding):
1. **`templates/notifications/index.html` & `templates/partials/notif_bell.html`:**
   - Map icons and badge styles for `exam_result`, `quiz_result`, `practice_result`, `study_recommendation`, `assessment_alert`, and `grading_needed`.
   - Render `n.metadata.recommendations` inside notification cards as compact **"Topics to Read & Practice"** rows showing topic accuracy (`%`), subtopics to read, and 1-click **"Practice Topic"** / **"Take Quiz"** links.
2. **`templates/exams/_done_banner.html`, `templates/exams/attempt_report.html`, & `templates/quizzes/take.html`:**
   - Display an immediate **"Where to Improve & Topics to Read"** panel upon exam/practice/quiz completion with subtopic reading chips and 1-click drill/quiz buttons.
3. **`templates/accounts/settings.html`:**
   - Add an **Exam, Quiz & Study Alerts** preference section allowing users to toggle Email alerts, SMS alerts, In-App study recommendations, and Daily/Weekly weak-topic digests via `Auth.apiFetch('/api/v1/notification-preferences/', ...)`.

---

## 6. Testing & Verification Plan

1. **Recommendation Engine Unit Tests (`tests/test_assessment_alerts.py`):**
   - CBT/Practice attempt with missed Mathematics/Science items extracts weak `< 60%` topics, exact syllabus subtopics from `exam_taxonomy.json`, and valid `/exams/practice/?...` + matching `/quizzes/<id>/` URLs.
   - Quiz attempt resolves topics from `QuestionTag`, `categorize(...)`, and `Quiz.topic` across auto-graded and manually graded question types.
   - High-scoring attempts (`>= 85%`) recommend untried syllabus topics.
2. **Real-Time Multi-Channel Trigger Tests (`tests/test_assessment_alerts.py`):**
   - `sessions.submit` (candidate & `time_up`), `practice.record_attempt`, `QuizViewSet.submit` (auto-graded vs manual-grading needed), `QuizAttemptViewSet.grade`, and `MockViewSet` / `QuizViewSet` publish hooks verify:
     - In-App `Notification` creation + `metadata.recommendations`
     - Email delivery (`django.core.mail.outbox`) honouring `NotificationPreference`
     - SMS queueing (`SmsMessage`) honouring `NotificationPreference` & `sms.is_enabled()`
     - Approved `GuardianLink` guardian alerts (and non-delivery to `pending`/`rejected` links)
     - Teacher `grading_needed` alerts
     - Strict idempotency on repeated/replayed submissions.
3. **Scheduled Sweep & Management Command Tests (`tests/test_assessment_alerts.py`):**
   - 24-hour closing reminders fire once for unsubmitted candidates and skip candidates who already submitted.
   - Daily and weekly weak-topic study nudges fire according to `daily_digest` / `weekly_digest` and update `last_digest_sent_at` without duplicating.
4. **Full Suite & Guardrail Checks:**
   - `python manage.py check`
   - `python manage.py makemigrations --check --dry-run`
   - `npm run build:css` (if new Tailwind classes are added)
   - `pytest -q` (verifying all existing 1,252+ tests and architecture/branding invariants pass).
