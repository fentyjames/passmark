"""Standalone Exam Quiz & Question Bank Models for PassMark Online."""
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.accounts.levels import CLASS_LEVEL_CHOICES
from apps.exambank.models import COUNTRY_CHOICES, EXAM_TYPE_CHOICES


class Quiz(models.Model):
    """Standalone examination quiz or topic drill (decoupled from LMS courses/lessons)."""

    TYPE_PRACTICE = 'practice'
    TYPE_GRADED = 'graded'
    TYPE_SURVEY = 'survey'
    TYPE_CHOICES = [
        (TYPE_PRACTICE, 'Practice'),
        (TYPE_GRADED, 'Graded'),
        (TYPE_SURVEY, 'Survey'),
    ]

    TIER_FREE = 'free'
    TIER_PREMIUM = 'premium'
    ACCESS_TIER_CHOICES = [
        (TIER_FREE, 'Free'),
        (TIER_PREMIUM, 'Subscription / Access Code Required'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        'accounts.Organization',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='quizzes',
    )
    target_group = models.ForeignKey(
        'accounts.Group',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='quizzes',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='authored_exam_quizzes',
    )

    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    instructions = models.TextField(blank=True)

    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES, default='CUSTOM', db_index=True)
    country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    subject = models.CharField(max_length=100, blank=True, db_index=True)
    topic = models.CharField(max_length=150, blank=True)
    access_tier = models.CharField(max_length=12, choices=ACCESS_TIER_CHOICES, default=TIER_FREE)

    quiz_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_PRACTICE)

    time_limit_minutes = models.PositiveIntegerField(default=0, help_text='0 = no limit')
    max_attempts = models.PositiveIntegerField(default=0, help_text='0 = unlimited')
    passing_score = models.DecimalField(max_digits=5, decimal_places=2, default=70.00)
    shuffle_questions = models.BooleanField(default=False)
    show_correct_answers = models.BooleanField(default=True)

    min_level = models.CharField(max_length=8, blank=True, choices=CLASS_LEVEL_CHOICES)
    max_level = models.CharField(max_length=8, blank=True, choices=CLASS_LEVEL_CHOICES)

    is_active = models.BooleanField(default=True)
    is_published = models.BooleanField(default=False)
    available_from = models.DateTimeField(null=True, blank=True)
    available_until = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'quizzes'
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    @property
    def question_count(self):
        return self.questions.filter(is_active=True).count()

    @property
    def total_points(self):
        return self.questions.filter(is_active=True).aggregate(total=models.Sum('points'))['total'] or 0

    def is_available(self):
        now = timezone.now()
        if self.available_from and now < self.available_from:
            return False
        if self.available_until and now > self.available_until:
            return False
        return True


class QuestionTag(models.Model):
    """Tags for categorizing questions by topic, exam series, or skill."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64, unique=True)
    slug = models.SlugField(max_length=64, unique=True)

    class Meta:
        db_table = 'question_tags'
        ordering = ['name']

    def __str__(self):
        return self.name


class QuestionBank(models.Model):
    """Reusable repository of assessment items for dynamic quiz & exam generation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        'accounts.Organization',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='question_banks',
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES, default='CUSTOM', db_index=True)
    country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    subject = models.CharField(max_length=100, blank=True)
    topic = models.CharField(max_length=150, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_question_banks',
    )
    is_public = models.BooleanField(default=False, help_text='Available across entire school or platform')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'question_banks'
        ordering = ['-created_at']

    def __str__(self):
        return self.title


class Question(models.Model):
    """Quiz questions with 7 assessment types."""

    TYPE_MULTIPLE_CHOICE = 'multiple_choice'
    TYPE_TRUE_FALSE = 'true_false'
    TYPE_SHORT_ANSWER = 'short_answer'
    TYPE_ESSAY = 'essay'
    TYPE_MATCHING = 'matching'
    TYPE_FILL_BLANK = 'fill_blank'
    TYPE_CODE = 'code'

    TYPE_CHOICES = [
        (TYPE_MULTIPLE_CHOICE, 'Multiple Choice'),
        (TYPE_TRUE_FALSE, 'True/False'),
        (TYPE_SHORT_ANSWER, 'Short Answer'),
        (TYPE_ESSAY, 'Essay'),
        (TYPE_MATCHING, 'Matching'),
        (TYPE_FILL_BLANK, 'Fill in the Blank'),
        (TYPE_CODE, 'Code'),
    ]

    DIFFICULTY_EASY = 'easy'
    DIFFICULTY_MEDIUM = 'medium'
    DIFFICULTY_HARD = 'hard'

    DIFFICULTY_CHOICES = [
        (DIFFICULTY_EASY, 'Easy'),
        (DIFFICULTY_MEDIUM, 'Medium'),
        (DIFFICULTY_HARD, 'Hard'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quiz = models.ForeignKey(
        Quiz,
        on_delete=models.CASCADE,
        related_name='questions',
        null=True,
        blank=True,
    )
    bank = models.ForeignKey(
        QuestionBank,
        on_delete=models.CASCADE,
        related_name='questions',
        null=True,
        blank=True,
    )
    tags = models.ManyToManyField(QuestionTag, blank=True, related_name='questions')
    difficulty = models.CharField(max_length=10, choices=DIFFICULTY_CHOICES, default=DIFFICULTY_MEDIUM)

    question_text = models.TextField()
    question_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_MULTIPLE_CHOICE)
    options = models.JSONField(default=list, blank=True)
    correct_answer = models.TextField(blank=True)
    rubric = models.JSONField(default=dict, blank=True)
    points = models.DecimalField(max_digits=5, decimal_places=2, default=1.00)
    order = models.PositiveIntegerField(default=0)
    explanation = models.TextField(blank=True)
    image = models.ImageField(upload_to='question_images/', blank=True, null=True)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'questions'
        ordering = ['quiz', 'order']

    def __str__(self):
        title = self.quiz.title if self.quiz else (self.bank.title if self.bank else 'Item')
        return f'{title} - Q{self.order}: {self.question_text[:30]}'


class QuizAttempt(models.Model):
    """Candidate quiz submissions."""

    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_COMPLETED = 'completed'
    STATUS_GRADED = 'graded'
    STATUS_ABANDONED = 'abandoned'

    STATUS_CHOICES = [
        (STATUS_IN_PROGRESS, 'In Progress'),
        (STATUS_COMPLETED, 'Completed'),
        (STATUS_GRADED, 'Graded'),
        (STATUS_ABANDONED, 'Abandoned'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name='attempts')
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='quiz_attempts')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_IN_PROGRESS)
    answers = models.JSONField(default=dict, blank=True)

    score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    max_score = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    percentage = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    is_passed = models.BooleanField(null=True, blank=True)

    started_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    time_spent_seconds = models.PositiveIntegerField(default=0)

    graded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='graded_attempts',
    )
    graded_at = models.DateTimeField(null=True, blank=True)
    feedback = models.TextField(blank=True)
    attempt_number = models.PositiveIntegerField(default=1)
    client_id = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        db_table = 'quiz_attempts'
        ordering = ['-started_at']
        unique_together = ['quiz', 'student', 'attempt_number']
        indexes = [
            models.Index(fields=['-submitted_at'], name='quiz_attempt_when'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['quiz', 'student', 'client_id'],
                condition=models.Q(client_id__gt=''),
                name='uniq_attempt_quiz_student_client_id',
            ),
        ]

    def __str__(self):
        return f'{self.student} - {self.quiz.title} (Attempt {self.attempt_number})'

    # Network-latency allowance past the deadline before a submit is refused.
    SUBMIT_GRACE_SECONDS = 60

    @property
    def deadline(self):
        """Server-authoritative cut-off for this attempt, or ``None`` if untimed.

        The earlier of ``started_at + time_limit_minutes`` and the quiz's
        ``available_until`` window close.
        """
        candidates = []
        if self.quiz.time_limit_minutes and self.started_at:
            candidates.append(self.started_at + timedelta(minutes=self.quiz.time_limit_minutes))
        if self.quiz.available_until:
            candidates.append(self.quiz.available_until)
        return min(candidates) if candidates else None

    def seconds_remaining(self, now=None):
        deadline = self.deadline
        if deadline is None:
            return None
        now = now or timezone.now()
        return max(0, int((deadline - now).total_seconds()))

    def is_past_deadline(self, now=None):
        deadline = self.deadline
        if deadline is None:
            return False
        now = now or timezone.now()
        return now > deadline + timedelta(seconds=self.SUBMIT_GRACE_SECONDS)

    @staticmethod
    def auto_points(question, answer_data) -> float:
        """Points the auto-grader awards for one question (0 for manual types)."""
        student_answer = str(answer_data.get('answer', '') if isinstance(answer_data, dict) else (answer_data or ''))
        points = float(question.points)

        if question.question_type in [Question.TYPE_MULTIPLE_CHOICE, Question.TYPE_TRUE_FALSE]:
            correct = any(
                opt.get('text') == student_answer and opt.get('is_correct')
                for opt in (question.options or [])
                if isinstance(opt, dict)
            )
            return points if correct else 0.0
        if question.question_type in [Question.TYPE_SHORT_ANSWER, Question.TYPE_FILL_BLANK]:
            # A blank key (common on short items imported from the exam
            # bank) must never match a blank answer: such items are left
            # for manual grading instead of awarding free marks.
            key = ' '.join((question.correct_answer or '').lower().split())
            given = ' '.join(student_answer.lower().split())
            return points if key and given == key else 0.0
        if question.question_type == Question.TYPE_MATCHING:
            expected_pairs = (question.rubric or {}).get('pairs') if isinstance(question.rubric, dict) else None
            given_pairs = answer_data.get('pairs') if isinstance(answer_data, dict) else None
            if isinstance(expected_pairs, dict) and expected_pairs and isinstance(given_pairs, dict):
                norm_exp = {str(k).strip().lower(): str(v).strip().lower() for k, v in expected_pairs.items()}
                norm_giv = {str(k).strip().lower(): str(v).strip().lower() for k, v in given_pairs.items()}
                if norm_exp == norm_giv:
                    return points
        return 0.0

    def calculate_score(self):
        total_points = 0
        earned_points = 0

        for question in self.quiz.questions.filter(is_active=True):
            total_points += float(question.points)
            earned_points += self.auto_points(question, self.answers.get(str(question.id), {}))

        self.score = earned_points
        self.max_score = total_points
        if total_points > 0:
            self.percentage = round((earned_points / total_points) * 100, 2)
            self.is_passed = self.percentage >= float(self.quiz.passing_score)
        else:
            self.percentage = 0
            self.is_passed = False

        self.status = self.STATUS_COMPLETED
        self.submitted_at = timezone.now()
        self.save()
        return self.score
