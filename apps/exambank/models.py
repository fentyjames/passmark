"""
Past examination question bank (WASSCE, BECE, NPSE).

ExamPaper      an uploaded or imported source document, kept privately.
ExamPaperAsset an image (diagram) pulled out of a paper's page.
ExamQuestion   one bank item; only `published` items reach students.
ExamPracticeAttempt / ExamAttemptItem
               a paper a student sat on /exams/practice/, graded on the
               server (never from a client-reported score).

`organization` NULL means national content, managed by platform staff and
visible to every school. Otherwise the row belongs to one organisation.
See docs/exam_bank.md.
"""
import uuid

from django.conf import settings
from django.db import models

from .storage import private_exam_storage

EXAM_WASSCE = 'WASSCE'
EXAM_BECE = 'BECE'
EXAM_NPSE = 'NPSE'
EXAM_JAMB = 'JAMB'
EXAM_NECO = 'NECO'
EXAM_CUSTOM = 'CUSTOM'
EXAM_TYPE_CHOICES = [
    (EXAM_WASSCE, 'WAEC / WASSCE'),
    (EXAM_BECE, 'BECE'),
    (EXAM_NPSE, 'NPSE (Sierra Leone)'),
    (EXAM_JAMB, 'JAMB / UTME (Nigeria)'),
    (EXAM_NECO, 'NECO SSCE (Nigeria)'),
    (EXAM_CUSTOM, 'Custom / Mock Assessment'),
]
EXAM_TYPES = [c[0] for c in EXAM_TYPE_CHOICES]

COUNTRY_CHOICES = [
    ('WA', 'West Africa (Regional WAEC)'),
    ('SL', 'Sierra Leone'),
    ('NG', 'Nigeria'),
    ('GH', 'Ghana'),
    ('INTL', 'International'),
]

DIFFICULTY_CHOICES = [('easy', 'Easy'), ('medium', 'Medium'), ('hard', 'Hard')]


def paper_upload_to(instance, filename):
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else 'bin'
    return f'papers/{instance.id}.{ext}'


class ExamPaper(models.Model):
    SOURCE_UPLOAD = 'upload'
    SOURCE_URL = 'url'
    SOURCE_JSON = 'json'
    SOURCE_MANUAL = 'manual'
    SOURCE_CHOICES = [
        (SOURCE_UPLOAD, 'Uploaded file'),
        (SOURCE_URL, 'Imported from a web address'),
        (SOURCE_JSON, 'Structured import'),
        (SOURCE_MANUAL, 'Typed in'),
    ]

    STATUS_QUEUED = 'queued'
    STATUS_PROCESSING = 'processing'
    STATUS_EXTRACTED = 'extracted'
    STATUS_NEEDS_OCR = 'needs_ocr'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_QUEUED, 'Queued'),
        (STATUS_PROCESSING, 'Processing'),
        (STATUS_EXTRACTED, 'Extracted'),
        (STATUS_NEEDS_OCR, 'Needs text (scanned pages)'),
        (STATUS_FAILED, 'Failed'),
    ]

    SITTING_CHOICES = [
        ('', 'Not stated'),
        ('may_june', 'May/June'),
        ('nov_dec', 'Nov/Dec'),
        ('private', 'Private candidates'),
        ('mock', 'Mock'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('accounts.Organization', on_delete=models.CASCADE, null=True,
                                     blank=True, related_name='exam_papers')
    title = models.CharField(max_length=255, blank=True)
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES, blank=True)
    country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    subject = models.CharField(max_length=100, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    paper_label = models.CharField(max_length=100, blank=True, help_text='e.g. Paper 1 (Objective)')
    sitting = models.CharField(max_length=16, choices=SITTING_CHOICES, blank=True)
    ROLE_OBJECTIVE = 'objective'
    ROLE_THEORY = 'theory'
    ROLE_PRACTICAL = 'practical'
    ROLE_CHOICES = [('', 'Unassigned'), (ROLE_OBJECTIVE, 'Objective'), (ROLE_THEORY, 'Essay / Theory'),
                    (ROLE_PRACTICAL, 'Alternative to Practical')]
    paper_role = models.CharField(max_length=10, choices=ROLE_CHOICES, blank=True)
    section_rules = models.JSONField(default=list, blank=True,
                                     help_text='[{label, questions, answer}] choice rules for written papers')

    source_kind = models.CharField(max_length=10, choices=SOURCE_CHOICES, default=SOURCE_UPLOAD)
    source_url = models.URLField(max_length=1000, blank=True)
    source_attribution = models.CharField(max_length=255, blank=True,
                                          help_text='Who published the original, e.g. "WAEC"')
    rights_note = models.TextField(blank=True, help_text='Why the school may use this paper')
    rights_confirmed = models.BooleanField(default=False)

    file = models.FileField(upload_to=paper_upload_to, storage=private_exam_storage, blank=True)
    original_filename = models.CharField(max_length=255, blank=True)
    file_ext = models.CharField(max_length=10, blank=True)
    file_size = models.PositiveIntegerField(default=0)
    file_sha256 = models.CharField(max_length=64, blank=True, db_index=True)

    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_QUEUED)
    error_code = models.CharField(max_length=64, blank=True)
    page_count = models.PositiveIntegerField(default=0)
    extracted_text = models.TextField(blank=True)
    stats = models.JSONField(default=dict, blank=True)

    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name='exam_papers_uploaded')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'exam_papers'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['organization', 'status'])]
        permissions = [
            ('manage_exambank', 'Can upload papers and edit exam bank questions'),
            ('publish_exambank', 'Can publish or reject exam bank questions'),
        ]

    def __str__(self):
        return self.title or f'{self.exam_type} {self.subject} {self.year or ""}'.strip()

    @property
    def source_label(self):
        parts = [self.exam_type, str(self.year) if self.year else '', self.paper_label]
        return ' '.join(p for p in parts if p)


class ExamPaperAsset(models.Model):
    # A scanned PDF stores each page as one full-page image; that is the
    # original page (provenance for reviewers), not a diagram to show students.
    KIND_DIAGRAM = 'diagram'
    KIND_PAGE_SCAN = 'page_scan'
    KIND_CHOICES = [(KIND_DIAGRAM, 'Diagram / figure'), (KIND_PAGE_SCAN, 'Whole scanned page')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey(ExamPaper, on_delete=models.CASCADE, related_name='assets')
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default=KIND_DIAGRAM)
    page = models.PositiveIntegerField(default=1)
    image = models.ImageField(upload_to='exambank/diagrams/')
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'exam_paper_assets'
        ordering = ['page', 'created_at']


class ExamQuestion(models.Model):
    TYPE_MCQ = 'mcq'
    TYPE_TRUE_FALSE = 'true_false'
    TYPE_SHORT = 'short_answer'
    TYPE_STRUCTURED = 'structured'
    TYPE_CHOICES = [
        (TYPE_MCQ, 'Multiple choice'),
        (TYPE_TRUE_FALSE, 'True / false'),
        (TYPE_SHORT, 'Short answer'),
        (TYPE_STRUCTURED, 'Structured / theory'),
    ]
    AUTO_MARKED = (TYPE_MCQ, TYPE_TRUE_FALSE)

    ORIGIN_PAST = 'past_paper'
    ORIGIN_AI = 'ai_generated'
    ORIGIN_TEACHER = 'teacher'
    ORIGIN_IMPORTED = 'imported'
    ORIGIN_CHOICES = [
        (ORIGIN_PAST, 'Past examination paper'),
        (ORIGIN_AI, 'AI-generated practice'),
        (ORIGIN_TEACHER, 'Written by a teacher'),
        (ORIGIN_IMPORTED, 'Imported question set'),
    ]
    AUTHENTIC_ORIGINS = (ORIGIN_PAST, ORIGIN_IMPORTED)

    # Answer verification (docs/exam_bank.md "Answer keys"). An AI suggestion
    # lives only in `suggested_answer` and never marks an option correct by
    # itself: a reviewer accepts it (or picks another answer) to make it the key.
    ANSWER_NONE = 'none'
    ANSWER_SUGGESTED = 'suggested'
    ANSWER_UNVERIFIED = 'unverified'
    ANSWER_VERIFIED = 'verified'
    ANSWER_DISPUTED = 'disputed'
    ANSWER_STATUS_CHOICES = [
        (ANSWER_NONE, 'No answer yet'),
        (ANSWER_SUGGESTED, 'Suggested answer waiting for review'),
        (ANSWER_UNVERIFIED, 'Answer not yet checked'),
        (ANSWER_VERIFIED, 'Answer checked by a reviewer'),
        (ANSWER_DISPUTED, 'Answer disputed'),
    ]
    SOURCE_PAPER_KEY = 'paper_key'
    SOURCE_TEACHER = 'teacher'
    SOURCE_REVIEWER = 'reviewer'
    SOURCE_AI_SUGGESTED = 'ai_suggested'
    SOURCE_AI_GENERATED = 'ai_generated'
    ANSWER_SOURCE_CHOICES = [
        ('', 'Not set'),
        (SOURCE_PAPER_KEY, 'Key printed in the uploaded document'),
        (SOURCE_TEACHER, 'Written with the question by a teacher'),
        (SOURCE_REVIEWER, 'Set by a reviewer'),
        (SOURCE_AI_SUGGESTED, 'AI suggestion accepted by a reviewer'),
        (SOURCE_AI_GENERATED, 'Generated with an AI practice question'),
    ]

    DUP_NOT_DUPLICATE = 'not_duplicate'
    DUP_CONFIRMED = 'confirmed'
    DUPLICATE_REVIEW_CHOICES = [('', 'Not reviewed'), (DUP_NOT_DUPLICATE, 'Reviewed: not a duplicate'),
                                (DUP_CONFIRMED, 'Reviewed: duplicate')]

    STATUS_DRAFT = 'draft'
    STATUS_APPROVED = 'approved'
    STATUS_PUBLISHED = 'published'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Draft (needs review)'),
        (STATUS_APPROVED, 'Approved'),
        (STATUS_PUBLISHED, 'Published'),
        (STATUS_REJECTED, 'Rejected'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey('accounts.Organization', on_delete=models.CASCADE, null=True,
                                     blank=True, related_name='exam_questions')
    paper = models.ForeignKey(ExamPaper, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='questions')

    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    subject = models.CharField(max_length=100)
    topic = models.CharField(max_length=150, blank=True)
    subtopic = models.CharField(max_length=150, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    # Copied from the paper so the source survives the paper being deleted.
    source_label = models.CharField(max_length=255, blank=True)
    question_number = models.PositiveIntegerField(null=True, blank=True)
    page = models.PositiveIntegerField(null=True, blank=True)
    # Provenance snapshot (survives the paper row being deleted).
    sitting = models.CharField(max_length=16, blank=True)
    paper_label = models.CharField(max_length=100, blank=True)
    original_label = models.CharField(max_length=60, blank=True,
                                      help_text='Number as printed, e.g. "Paper 2 No. 3" when the bank number differs')
    source_paper_sha256 = models.CharField(max_length=64, blank=True)

    question_type = models.CharField(max_length=16, choices=TYPE_CHOICES, default=TYPE_MCQ)
    stem = models.TextField()
    options = models.JSONField(default=list, blank=True, help_text='[{text, is_correct}]')
    correct_answer = models.TextField(blank=True, help_text='Model answer for short/structured items')
    explanation = models.TextField(blank=True)
    FORMAT_TEXT = 'text'
    FORMAT_DRAWING = 'drawing'
    FORMAT_TABLE = 'table'
    FORMAT_CHOICES = [(FORMAT_TEXT, 'Text'), (FORMAT_DRAWING, 'Drawing'), (FORMAT_TABLE, 'Table')]
    marks = models.PositiveSmallIntegerField(null=True, blank=True)
    part_label = models.CharField(max_length=30, blank=True, help_text='e.g. (b)(i)')
    parent_stem = models.TextField(blank=True, help_text='Shared lead-in text for sub-parts')
    answer_format = models.CharField(max_length=8, choices=FORMAT_CHOICES, default=FORMAT_TEXT)
    instructions = models.TextField(blank=True, help_text='Section instructions printed above the item')
    diagram = models.ForeignKey(ExamPaperAsset, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='questions')
    difficulty = models.CharField(max_length=8, choices=DIFFICULTY_CHOICES, default='medium')

    origin = models.CharField(max_length=16, choices=ORIGIN_CHOICES, default=ORIGIN_PAST)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    content_hash = models.CharField(max_length=64, db_index=True)
    duplicate_of = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='near_duplicates')
    duplicate_review = models.CharField(max_length=16, choices=DUPLICATE_REVIEW_CHOICES, blank=True)
    duplicate_reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                              blank=True, related_name='+')
    duplicate_reviewed_at = models.DateTimeField(null=True, blank=True)
    category_confidence = models.FloatField(default=0.0)
    ai_model = models.CharField(max_length=100, blank=True)

    answer_status = models.CharField(max_length=12, choices=ANSWER_STATUS_CHOICES, default=ANSWER_NONE)
    answer_source = models.CharField(max_length=16, choices=ANSWER_SOURCE_CHOICES, blank=True)
    suggested_answer = models.JSONField(default=dict, blank=True,
                                        help_text='{option_index, letter, answer, explanation, marking_scheme, '
                                                  'confidence, model, generated_at}')
    marking_scheme = models.TextField(blank=True, help_text='Marking points for theory questions')
    answer_note = models.TextField(blank=True, help_text='Why an answer is disputed, or a reviewer note')
    answer_verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                           blank=True, related_name='+')
    answer_verified_at = models.DateTimeField(null=True, blank=True)
    # A second opinion on an already-checked key (services/answers.audit_answer):
    # {letter|answer, agrees, model, provider, confidence, explanation, checked_at}.
    # Advisory only: it never changes the key, the status or what students see.
    answer_audit = models.JSONField(default=dict, blank=True)

    # Review flags (services/answers.FLAG_*): reasons a person must look at the
    # item again. Blocking flags stop publishing and, for needs_diagram /
    # needs_transcription, accepting an answer.
    FLAG_NEEDS_DIAGRAM = 'needs_diagram'
    FLAG_NEEDS_TRANSCRIPTION = 'needs_transcription'
    FLAG_MISSING_MAP = 'missing_map'
    FLAG_UNCERTAIN_ANSWER = 'uncertain_answer'
    FLAG_AI_DISAGREES = 'ai_disagrees'
    FLAG_NEEDS_HUMAN_REVIEW = 'needs_human_review'
    FLAG_CHOICES = [
        (FLAG_NEEDS_DIAGRAM, 'Needs its diagram recovered'),
        (FLAG_NEEDS_TRANSCRIPTION, 'Needs the text checked against the paper'),
        (FLAG_MISSING_MAP, 'Map or figure missing from the source'),
        (FLAG_UNCERTAIN_ANSWER, 'Answer uncertain; needs a subject specialist'),
        (FLAG_AI_DISAGREES, 'AI second opinion disagrees with the key'),
        (FLAG_NEEDS_HUMAN_REVIEW, 'Flagged for human reviewer inspection'),
    ]
    review_flags = models.JSONField(default=list, blank=True)
    # Comprehensive AI question review results:
    # {verdict, model, provider, confidence, score, summary, answer_correctness, distractor_quality, curriculum_fit, flags_suggested, reviewed_at}
    ai_review = models.JSONField(default=dict, blank=True)
    # Human reviewer assignment workflow
    assigned_reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                          blank=True, related_name='exam_questions_assigned')
    assigned_at = models.DateTimeField(null=True, blank=True)
    # Who did what to the answer and review state, newest last (capped):
    # [{at, by, by_name, action, ...}]. The hash-chained AuditLog stays the
    # record of authority; this is the reviewer-facing trail on the row.
    review_history = models.JSONField(default=list, blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='exam_questions_created')
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    blank=True, related_name='exam_questions_reviewed')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_questions'
        ordering = ['exam_type', 'subject', '-year', 'question_number']
        indexes = [
            models.Index(fields=['status', 'exam_type', 'subject']),
            models.Index(fields=['organization', 'status']),
            models.Index(fields=['exam_type', 'subject', 'topic']),
        ]

    def __str__(self):
        return f'{self.exam_type} {self.subject} — {self.stem[:60]}'

    @property
    def is_authentic(self):
        return self.origin in self.AUTHENTIC_ORIGINS

    @property
    def student_diagram_url(self):
        """A real diagram only — a whole scanned page is never shown to students."""
        d = self.diagram if self.diagram_id else None
        if d is None or not d.image or d.kind != ExamPaperAsset.KIND_DIAGRAM:
            return ''
        return d.image.url

    @property
    def has_answer(self):
        if self.question_type in self.AUTO_MARKED:
            return any(o.get('is_correct') for o in (self.options or []))
        return bool((self.correct_answer or '').strip())


class ExamBankJob(models.Model):
    """Background work for reviewers (services/jobs.py): reading a paper
    again, or asking an AI model for answers / a second opinion. The request
    that starts one returns at once with the job id; the page polls it."""
    KIND_READ_PAPER = 'read_paper'
    KIND_SUGGEST = 'suggest_answers'
    KIND_AUDIT = 'audit_answers'
    KIND_AI_REVIEW = 'ai_review'
    KIND_CHOICES = [
        (KIND_READ_PAPER, 'Read the paper again'),
        (KIND_SUGGEST, 'Suggest answers'),
        (KIND_AUDIT, 'Second opinion on checked answers'),
        (KIND_AI_REVIEW, 'AI Question Paper Review'),
    ]
    AI_KINDS = (KIND_SUGGEST, KIND_AUDIT, KIND_AI_REVIEW)

    STATUS_QUEUED = 'queued'
    STATUS_RUNNING = 'running'
    STATUS_SUCCEEDED = 'succeeded'
    STATUS_FAILED = 'failed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_QUEUED, 'Waiting'),
        (STATUS_RUNNING, 'Running'),
        (STATUS_SUCCEEDED, 'Finished'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_CANCELLED, 'Cancelled'),
    ]
    ACTIVE = (STATUS_QUEUED, STATUS_RUNNING)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    organization = models.ForeignKey('accounts.Organization', on_delete=models.CASCADE, null=True,
                                     blank=True, related_name='+')
    paper = models.ForeignKey(ExamPaper, on_delete=models.CASCADE, null=True, blank=True,
                              related_name='jobs')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='+')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_QUEUED)
    phase = models.CharField(max_length=20, blank=True)
    done = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    params = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    error_code = models.CharField(max_length=64, blank=True)
    attempt = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=3)
    cancel_requested = models.BooleanField(default=False)
    runner = models.CharField(max_length=10, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'exam_bank_jobs'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status', 'kind']), models.Index(fields=['paper', 'status'])]

    @property
    def is_active(self):
        return self.status in self.ACTIVE


class ExamPracticeAttempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='exam_practice_attempts')
    client_id = models.CharField(max_length=64)
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    subject = models.CharField(max_length=100)
    filters = models.JSONField(default=dict, blank=True)
    mode = models.CharField(max_length=10, default='exam')
    paper_seed = models.CharField(max_length=16)
    total = models.PositiveIntegerField(default=0)
    answered = models.PositiveIntegerField(default=0)
    correct = models.PositiveIntegerField(default=0)
    percentage = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    grade = models.CharField(max_length=4, blank=True)
    time_used_seconds = models.PositiveIntegerField(default=0)
    timed_out = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(auto_now_add=True)
    # Pending deletion of a timed (exam-mode) result: a teacher/admin asks,
    # only a superadmin approves (services/reports.request_or_delete/decide).
    delete_requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                            blank=True, related_name='+')
    delete_requested_at = models.DateTimeField(null=True, blank=True)
    delete_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = 'exam_practice_attempts'
        ordering = ['-submitted_at']
        constraints = [models.UniqueConstraint(fields=['student', 'client_id'],
                                               name='uniq_exam_attempt_client_id')]
        indexes = [models.Index(fields=['student', 'exam_type', 'subject'])]


class ExamDuration(models.Model):
    """How long a sitting of one exam paper lasts (services/durations.py).

    A row takes effect only once it is approved (`approved_at` set) and
    active. `official` rows also need a `source` (where the time comes from,
    e.g. the instructions printed on the paper): official WAEC timings are
    never seeded or guessed. `question_count` is the number of questions in
    the real paper; a shorter sitting gets a pro-rated time."""
    BASIS_OFFICIAL = 'official'
    BASIS_RECOMMENDED = 'recommended'
    BASIS_CHOICES = [(BASIS_OFFICIAL, 'Official time'), (BASIS_RECOMMENDED, 'Recommended time')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    subject = models.CharField(max_length=100)
    paper_label = models.CharField(max_length=100, blank=True, help_text='Blank = any paper of the subject')
    minutes = models.PositiveIntegerField()
    question_count = models.PositiveIntegerField(null=True, blank=True)
    basis = models.CharField(max_length=12, choices=BASIS_CHOICES, default=BASIS_RECOMMENDED)
    source = models.TextField(blank=True, help_text='Where the time comes from (needed for an official time)')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_durations'
        ordering = ['exam_type', 'subject', 'paper_label']
        constraints = [
            models.UniqueConstraint(fields=['exam_type', 'subject', 'paper_label'],
                                    condition=models.Q(is_active=True), name='uniq_active_exam_duration'),
            models.CheckConstraint(condition=~models.Q(basis='official') | ~models.Q(source=''),
                                   name='exam_duration_official_needs_source'),
        ]

    def __str__(self):
        return f'{self.exam_type} {self.subject} {self.paper_label} {self.minutes} min'.strip()

    @property
    def is_approved(self):
        return self.is_active and self.approved_at is not None and (
            self.basis != self.BASIS_OFFICIAL or bool((self.source or '').strip()))


class ExamMock(models.Model):
    """A configured mock or assigned exam: a fixed past paper (`paper`) or a
    set drawn from the bank and practice sources (`question_count`). Admin
    screens come in a later slice; sessions.start already accepts one."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=200)
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    subject = models.CharField(max_length=100)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    paper = models.ForeignKey(ExamPaper, on_delete=models.SET_NULL, null=True, blank=True, related_name='mocks')
    paper_label = models.CharField(max_length=100, blank=True)
    question_count = models.PositiveSmallIntegerField(default=40)
    duration = models.ForeignKey(ExamDuration, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='mocks')
    organization = models.ForeignKey('accounts.Organization', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='exam_mocks')
    target_group = models.ForeignKey('accounts.Group', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='exam_mocks')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    opens_at = models.DateTimeField(null=True, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)
    public = models.BooleanField(default=False, help_text='Offered to visitors (platform staff only)')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_mocks'
        ordering = ['-created_at']
        indexes = [models.Index(fields=['organization', 'is_active'])]

    def __str__(self):
        return self.title


class ExamSession(models.Model):
    """One server-side sitting (services/sessions.py).

    The question list is frozen in `items` when the sitting starts, so a
    publish or edit in the bank never changes a paper half-way. Time is the
    server's: `deadline_at` is set at start and answers are refused after it
    (plus a short network grace). In exam mode the answer keys in `items`
    never leave the server while the sitting is active.

    Owner: `user` for signed-in candidates. Visitor sessions (and the
    visitor/grant links) arrive with the access slice in their own migration;
    `token_hash` is reserved for them."""
    MODE_PRACTICE = 'practice'
    MODE_EXAM = 'exam'
    MODE_CHOICES = [(MODE_PRACTICE, 'Practice'), (MODE_EXAM, 'Standard exam')]

    KIND_SET = 'set'
    KIND_PAPER = 'paper'
    KIND_MOCK = 'mock'
    KIND_REVIEW = 'review'
    KIND_WRITTEN = 'written'
    KIND_CHOICES = [(KIND_SET, 'Question set'), (KIND_PAPER, 'Past paper'), (KIND_MOCK, 'Configured mock'),
                    (KIND_REVIEW, 'Review of missed questions'), (KIND_WRITTEN, 'Written paper')]

    STATUS_ACTIVE = 'active'
    STATUS_SUBMITTED = 'submitted'
    STATUS_EXPIRED = 'expired'
    STATUS_ABANDONED = 'abandoned'
    STATUS_CHOICES = [(STATUS_ACTIVE, 'In progress'), (STATUS_SUBMITTED, 'Submitted'),
                      (STATUS_EXPIRED, 'Expired'), (STATUS_ABANDONED, 'Abandoned')]

    REASON_CANDIDATE = 'candidate'
    REASON_TIME_UP = 'time_up'
    REASON_CHOICES = [('', ''), (REASON_CANDIDATE, 'Submitted by the candidate'),
                      (REASON_TIME_UP, 'Time ran out')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token_hash = models.CharField(max_length=64, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                             related_name='exam_sessions')
    mode = models.CharField(max_length=10, choices=MODE_CHOICES)
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default=KIND_SET)
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    subject = models.CharField(max_length=100)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    paper_label = models.CharField(max_length=100, blank=True)
    paper = models.ForeignKey(ExamPaper, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    mock = models.ForeignKey(ExamMock, on_delete=models.SET_NULL, null=True, blank=True, related_name='sessions')
    filters = models.JSONField(default=dict, blank=True)
    seed = models.CharField(max_length=16, blank=True)
    items = models.JSONField(default=list, blank=True)
    answers = models.JSONField(default=dict, blank=True)
    is_complete_paper = models.BooleanField(default=False)
    duration_seconds = models.PositiveIntegerField(default=0)
    duration_basis = models.CharField(max_length=12, blank=True)
    duration_label = models.CharField(max_length=255, blank=True)
    started_at = models.DateTimeField()
    deadline_at = models.DateTimeField(null=True, blank=True)
    last_saved_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submit_reason = models.CharField(max_length=10, choices=REASON_CHOICES, blank=True)
    total = models.PositiveIntegerField(default=0)
    answered = models.PositiveIntegerField(default=0)
    correct = models.PositiveIntegerField(default=0)
    percentage = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    grade = models.CharField(max_length=4, blank=True)
    attempt = models.OneToOneField(ExamPracticeAttempt, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='session')
    entitlement_source = models.CharField(max_length=12, blank=True)
    # Access slice: a verified visitor owns the sitting instead of a user, and
    # the grant (code / payment) the sitting used, if any.
    visitor = models.ForeignKey('ExamVisitor', on_delete=models.CASCADE, null=True, blank=True,
                                related_name='sessions')
    grant = models.ForeignKey('ExamAccessGrant', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='sessions')
    organization = models.ForeignKey('accounts.Organization', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    # Full-exam link: a sitting of one paper inside a multi-paper attempt.
    full_exam_attempt = models.ForeignKey('FullExamAttempt', on_delete=models.CASCADE, null=True, blank=True,
                                          related_name='sittings')
    position = models.PositiveSmallIntegerField(default=0)
    client_ip_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_sessions'
        ordering = ['-started_at']
        indexes = [models.Index(fields=['user', 'status']), models.Index(fields=['status', 'deadline_at'])]
        constraints = [
            # One sitting of a standard exam at a time per signed-in candidate.
            models.UniqueConstraint(fields=['user'], condition=models.Q(status='active', mode='exam'),
                                    name='uniq_active_exam_session_per_user'),
            # ...and per verified visitor (access slice).
            models.UniqueConstraint(fields=['visitor'], condition=models.Q(status='active', mode='exam'),
                                    name='uniq_active_exam_session_per_visitor'),
            # Exactly one owner: a user or a visitor.
            models.CheckConstraint(condition=(models.Q(user__isnull=False, visitor__isnull=True)
                                              | models.Q(user__isnull=True, visitor__isnull=False)),
                                   name='exam_session_one_owner'),
        ]

    def __str__(self):
        return f'{self.exam_type} {self.subject} {self.mode} ({self.status})'


class ExamAttemptItem(models.Model):
    attempt = models.ForeignKey(ExamPracticeAttempt, on_delete=models.CASCADE, related_name='items')
    question = models.ForeignKey(ExamQuestion, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='attempt_items')
    question_key = models.CharField(max_length=100)
    topic = models.CharField(max_length=150, blank=True)
    origin = models.CharField(max_length=16, blank=True)
    answered = models.BooleanField(default=False)
    is_correct = models.BooleanField(default=False)
    # Snapshot of what the student saw, so the report still reads correctly
    # after a bank row is edited or deleted (and for built-in national items,
    # which have no bank row at all). Written by practice.record_attempt.
    position = models.PositiveSmallIntegerField(default=0)
    question_text = models.TextField(blank=True)
    chosen_answer = models.TextField(blank=True)
    correct_answer = models.TextField(blank=True)

    class Meta:
        db_table = 'exam_attempt_items'
        ordering = ['position', 'id']
        indexes = [models.Index(fields=['attempt', 'topic'])]


# ── Exam access (visitors, codes, grants, institution policy) ──────────
# docs/exam_bank.md "Exam access"; services/{visitors,access_codes,
# entitlements,purchases}.py. No national ID is ever collected: a visitor is
# known by one verified phone number or email, stored only as an HMAC.

class ExamVisitor(models.Model):
    """Someone not signed in who confirmed a phone number or email to sit a
    free exam. `contact_hash` is the identity: clearing cookies and verifying
    the same contact again lands on the same row (and its free allowance)."""
    KIND_PHONE = 'phone'
    KIND_EMAIL = 'email'
    KIND_CHOICES = [(KIND_PHONE, 'Phone'), (KIND_EMAIL, 'Email')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.CharField(max_length=150)
    contact_kind = models.CharField(max_length=5, choices=KIND_CHOICES)
    contact_hash = models.CharField(max_length=64, unique=True)
    contact_masked = models.CharField(max_length=64, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    consent_at = models.DateTimeField(null=True, blank=True)
    consent_version = models.CharField(max_length=20, blank=True)
    free_exams_used = models.PositiveSmallIntegerField(default=0)
    free_used_at = models.DateTimeField(null=True, blank=True)
    # Hash of the current browser token (cookie al_xv); rotated on each verification.
    token_hash = models.CharField(max_length=64, blank=True, db_index=True)
    token_issued_at = models.DateTimeField(null=True, blank=True)
    linked_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='exam_visitor_records')
    created_ip_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_visitors'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.full_name} ({self.contact_masked})'


class ExamVisitorCode(models.Model):
    """A one-time 6-digit code sent to a visitor's contact (HMAC only).
    The name and consent typed on the form wait here until the code is
    confirmed, so an unconfirmed request never changes a known visitor."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    contact_hash = models.CharField(max_length=64, db_index=True)
    contact_kind = models.CharField(max_length=5, choices=ExamVisitor.KIND_CHOICES)
    contact_masked = models.CharField(max_length=64, blank=True)
    full_name = models.CharField(max_length=150)
    consent_version = models.CharField(max_length=20, blank=True)
    code_hash = models.CharField(max_length=64)
    attempts = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True)

    class Meta:
        db_table = 'exam_visitor_codes'
        ordering = ['-sent_at']
        indexes = [models.Index(fields=['contact_hash', 'sent_at'])]


class ExamAccessCode(models.Model):
    """A code that unlocks a PassMark Online subscription plan or exam attempt pack.
    Shown once on creation and stored only as salted HMAC (`code_hash`) + 3-char hint."""
    CATEGORY_EXAM = 'exam'
    CATEGORY_SUBSCRIPTION = 'subscription'
    CATEGORY_CHOICES = [
        (CATEGORY_EXAM, 'Exam Attempt Pack'),
        (CATEGORY_SUBSCRIPTION, 'Subscription Pass'),
    ]

    TYPE_UNLIMITED_SHARED = 'unlimited_shared'
    TYPE_UNLIMITED_SINGLE = 'unlimited_single'
    TYPE_LIMITED = 'limited'
    TYPE_CHOICES = [
        (TYPE_UNLIMITED_SHARED, 'Unlimited Shared'),
        (TYPE_UNLIMITED_SINGLE, 'Unlimited Single-User'),
        (TYPE_LIMITED, 'Limited Use'),
    ]

    SALE_COMPLIMENTARY = 'complimentary'
    SALE_UNSOLD = 'unsold'
    SALE_SOLD = 'sold'
    SALE_STATUS_CHOICES = [
        (SALE_COMPLIMENTARY, 'Complimentary / Scholarship'),
        (SALE_UNSOLD, 'Unsold Stock'),
        (SALE_SOLD, 'Sold'),
    ]

    PAYMENT_CASH = 'cash'
    PAYMENT_ORANGE_MONEY = 'orange_money'
    PAYMENT_AFRIMONEY = 'afrimoney'
    PAYMENT_BANK_TRANSFER = 'bank_transfer'
    PAYMENT_POS = 'pos'
    PAYMENT_METHOD_CHOICES = [
        ('', '—'),
        (PAYMENT_CASH, 'Cash'),
        (PAYMENT_ORANGE_MONEY, 'Orange Money'),
        (PAYMENT_AFRIMONEY, 'Afrimoney'),
        (PAYMENT_BANK_TRANSFER, 'Bank Transfer'),
        (PAYMENT_POS, 'POS / Card'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code_hash = models.CharField(max_length=64, unique=True)
    code_hint = models.CharField(max_length=8, blank=True)
    code_category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default=CATEGORY_EXAM)
    code_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_LIMITED)
    label = models.CharField(max_length=150, blank=True)
    plan = models.ForeignKey('billing.ExamPlan', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='access_codes')
    organization = models.ForeignKey('accounts.Organization', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='exam_access_codes')
    exam_types = models.JSONField(default=list, blank=True)
    subjects = models.JSONField(default=list, blank=True)
    max_redemptions = models.PositiveIntegerField(null=True, blank=True, default=1,
                                                  help_text='Null = unlimited redemptions')
    redemptions = models.PositiveIntegerField(default=0)
    attempts_per_redemption = models.PositiveSmallIntegerField(null=True, blank=True, default=1,
                                                               help_text='Empty = unlimited until it expires')
    valid_days = models.PositiveSmallIntegerField(null=True, blank=True)
    starts_at = models.DateTimeField(null=True, blank=True, help_text='Activation date/time')
    expires_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+')
    deactivate_reason = models.CharField(max_length=300, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    revoke_reason = models.CharField(max_length=300, blank=True)
    sale_status = models.CharField(
        max_length=16, choices=SALE_STATUS_CHOICES, default=SALE_COMPLIMENTARY, db_index=True
    )
    sale_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    sale_currency = models.CharField(max_length=3, default='SLE')
    payment_method = models.CharField(max_length=24, choices=PAYMENT_METHOD_CHOICES, blank=True, default='')
    buyer_name = models.CharField(max_length=150, blank=True, default='')
    buyer_phone = models.CharField(max_length=32, blank=True, default='')
    buyer_email = models.EmailField(blank=True, default='')
    # Issued with every sale (services/code_delivery.receipt_pdf); PMV-YYYYMMDD-XXXXXXXX.
    sale_receipt_number = models.CharField(max_length=40, unique=True, null=True, blank=True)
    # Code sent to the buyer by SMS / email (services/code_delivery.send_code).
    code_send_count = models.PositiveSmallIntegerField(default=0)
    code_last_sent_at = models.DateTimeField(null=True, blank=True)
    code_last_sent_to = models.CharField(max_length=200, blank=True, default='',
                                         help_text='Masked phone / email the code was last sent to')
    sale_reference = models.CharField(max_length=80, blank=True, default='')
    sold_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='sold_access_codes')
    sold_at = models.DateTimeField(null=True, blank=True, db_index=True)
    # Stock cards and cards sold to a buyer (sale_status 'unsold' / 'sold' at
    # creation) keep a Fernet-encrypted copy of the code so staff can print
    # stock later and send a buyer their code again; it is wiped when the
    # code is revoked or used up. Never
    # serialized, logged or audited (services/code_vault.py).
    code_ciphertext = models.TextField(blank=True, default='', editable=False)
    print_count = models.PositiveIntegerField(default=0)
    first_printed_at = models.DateTimeField(null=True, blank=True)
    last_printed_at = models.DateTimeField(null=True, blank=True)
    last_printed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='+')
    vendor = models.ForeignKey('billing.CodeVendor', on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='access_codes')
    vendor_assigned_at = models.DateTimeField(null=True, blank=True)
    # Fixed when the sale is recorded through a vendor, so a later change to
    # the vendor's rate never rewrites past sales (apps.billing.vendors.statement).
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    commission_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_access_codes'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.label or "Exam code"} ...{self.code_hint}'


class ExamAccessGrant(models.Model):
    """The entitlement ledger: who may sit how many exams, from a code, a
    verified payment or staff. Holder is a user or a visitor."""
    SOURCE_CODE = 'code'
    SOURCE_PAYMENT = 'payment'
    SOURCE_STAFF = 'staff'
    SOURCE_REFERRAL = 'referral'
    SOURCE_SEAT = 'seat'
    SOURCE_CHOICES = [(SOURCE_CODE, 'Access code'), (SOURCE_PAYMENT, 'Payment'), (SOURCE_STAFF, 'Staff'),
                      (SOURCE_REFERRAL, 'Referral reward'), (SOURCE_SEAT, 'School seat')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True,
                             related_name='exam_access_grants')
    visitor = models.ForeignKey(ExamVisitor, on_delete=models.CASCADE, null=True, blank=True,
                                related_name='grants')
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES)
    code = models.ForeignKey(ExamAccessCode, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='grants')
    attempts_allowed = models.PositiveIntegerField(null=True, blank=True, help_text='Empty = unlimited')
    attempts_used = models.PositiveIntegerField(default=0)
    exam_types = models.JSONField(default=list, blank=True)
    subjects = models.JSONField(default=list, blank=True)
    starts_at = models.DateTimeField()
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_access_grants'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(condition=(models.Q(user__isnull=False, visitor__isnull=True)
                                              | models.Q(user__isnull=True, visitor__isnull=False)),
                                   name='exam_grant_one_holder'),
            models.UniqueConstraint(fields=['code', 'user'],
                                    condition=models.Q(code__isnull=False, user__isnull=False),
                                    name='uniq_exam_grant_code_user'),
            models.UniqueConstraint(fields=['code', 'visitor'],
                                    condition=models.Q(code__isnull=False, visitor__isnull=False),
                                    name='uniq_exam_grant_code_visitor'),
        ]
        indexes = [models.Index(fields=['user', 'revoked_at']), models.Index(fields=['visitor', 'revoked_at'])]

    @property
    def attempts_left(self):
        if self.attempts_allowed is None:
            return None
        return max(0, self.attempts_allowed - self.attempts_used)


class InstitutionExamPolicy(models.Model):
    """How many standard exams an institution's students may sit. An
    organisation without a row follows `institution_default` (exams config)."""
    MODE_UNLIMITED = 'unlimited'
    MODE_LIMITED = 'limited'
    MODE_NONE = 'none'
    MODE_CHOICES = [(MODE_UNLIMITED, 'Unlimited'), (MODE_LIMITED, 'Limited'), (MODE_NONE, 'No exams')]

    PERIOD_WEEK = 'week'
    PERIOD_MONTH = 'month'
    PERIOD_TERM = 'term'
    PERIOD_TOTAL = 'total'
    PERIOD_CHOICES = [(PERIOD_WEEK, 'Per week'), (PERIOD_MONTH, 'Per month'), (PERIOD_TERM, 'Per term'),
                      (PERIOD_TOTAL, 'In total')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.OneToOneField('accounts.Organization', on_delete=models.CASCADE,
                                        related_name='exam_policy')
    mode = models.CharField(max_length=10, choices=MODE_CHOICES, default=MODE_UNLIMITED)
    attempts_per_period = models.PositiveIntegerField(default=0)
    period = models.CharField(max_length=6, choices=PERIOD_CHOICES, default=PERIOD_MONTH)
    exam_types = models.JSONField(default=list, blank=True)
    subjects = models.JSONField(default=list, blank=True)
    years = models.JSONField(default=list, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    sponsored = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_institution_policies'
        ordering = ['-updated_at']

    def __str__(self):
        return f'{self.organization_id} {self.mode}'


class ExamQuestionReport(models.Model):
    """A candidate's "there's a problem with this question" report, raised from
    a paper they sat (services/question_reports.py). Reviewers resolve all open
    reports on a question at once: fixed, dismissed, or unpublished back to draft."""

    REASON_WRONG_ANSWER = 'wrong_answer'
    REASON_TYPO = 'typo'
    REASON_UNCLEAR = 'unclear'
    REASON_MISSING_DIAGRAM = 'missing_diagram'
    REASON_OTHER = 'other'
    REASON_CHOICES = [
        (REASON_WRONG_ANSWER, 'The marked answer is wrong'),
        (REASON_TYPO, 'Typo or garbled text'),
        (REASON_UNCLEAR, 'Question is unclear or has no correct option'),
        (REASON_MISSING_DIAGRAM, 'A diagram or table is missing'),
        (REASON_OTHER, 'Something else'),
    ]

    STATUS_OPEN = 'open'
    STATUS_FIXED = 'fixed'
    STATUS_DISMISSED = 'dismissed'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'Open'),
        (STATUS_FIXED, 'Fixed'),
        (STATUS_DISMISSED, 'Dismissed'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    question = models.ForeignKey(ExamQuestion, on_delete=models.CASCADE, related_name='reports')
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                 related_name='exam_question_reports')
    attempt_item = models.ForeignKey(ExamAttemptItem, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='reports')
    reason = models.CharField(max_length=20, choices=REASON_CHOICES)
    message = models.CharField(max_length=1000, blank=True)
    # What the candidate saw and chose, kept even if the question is edited later.
    chosen_answer = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_OPEN, db_index=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='resolved_exam_question_reports')
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'exam_question_reports'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['question', 'reporter'], condition=models.Q(status='open'),
                                    name='uniq_open_question_report_per_reporter'),
        ]
        indexes = [models.Index(fields=['status', '-created_at'])]

    def __str__(self):
        return f'{self.question_id} {self.reason} ({self.status})'


class ReviewCard(models.Model):
    """One student's review state for one bank question (services/review.py).

    A question the student got wrong in any submitted sitting enters review
    (box 0, due now). Answering it right when it is due moves it up a Leitner
    box (due again after REVIEW_INTERVAL_DAYS[box]); past the last box it
    graduates (in_review=False). A wrong answer sends it back to box 0.
    Bookmarks live on the same row, independent of review."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='review_cards')
    question = models.ForeignKey(ExamQuestion, on_delete=models.CASCADE, related_name='review_cards')
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    subject = models.CharField(max_length=100)
    topic = models.CharField(max_length=150, blank=True)
    in_review = models.BooleanField(default=False)
    box = models.PositiveSmallIntegerField(default=0)
    due_at = models.DateTimeField(null=True, blank=True)
    is_bookmarked = models.BooleanField(default=False)
    bookmarked_at = models.DateTimeField(null=True, blank=True)
    times_missed = models.PositiveIntegerField(default=0)
    times_correct = models.PositiveIntegerField(default=0)
    last_chosen_answer = models.TextField(blank=True)
    last_result = models.CharField(max_length=8, blank=True)   # '' | 'wrong' | 'right'
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_attempt_id = models.UUIDField(null=True, blank=True)   # ingest idempotency
    mastered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_review_cards'
        ordering = ['due_at', 'id']
        constraints = [models.UniqueConstraint(fields=['user', 'question'], name='uniq_review_card_user_question')]
        indexes = [
            models.Index(fields=['user', 'in_review', 'due_at']),
            models.Index(fields=['user', 'is_bookmarked']),
        ]

    def __str__(self):
        return f'{self.user_id} {self.question_id} box={self.box}'


class StudyPlan(models.Model):
    """A student's target exam, its date, daily question goal and leaderboard
    choice (services/study.py). One row per user, created on first save."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='study_plan')
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    exam_date = models.DateField(null=True, blank=True)
    subjects = models.JSONField(default=list, blank=True)
    daily_goal = models.PositiveSmallIntegerField(default=20)
    # Leaderboards list only students who opted in (many are minors).
    leaderboard_opt_in = models.BooleanField(default=False)
    leaderboard_name = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_study_plans'

    def __str__(self):
        return f'{self.user_id} {self.exam_type} {self.exam_date}'


class ResultCertificate(models.Model):
    """A shareable, QR-verifiable certificate for one timed exam result
    (services/certificates.py). The figures are a snapshot taken at issue time;
    the public page /verify/result/<code>/ shows exactly these, nothing else
    about the student. Deleting the attempt deletes the certificate."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=16, unique=True)
    attempt = models.OneToOneField(ExamPracticeAttempt, on_delete=models.CASCADE, related_name='certificate',
                                   null=True, blank=True)
    full_attempt = models.OneToOneField('FullExamAttempt', on_delete=models.CASCADE, related_name='certificate',
                                        null=True, blank=True)
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='result_certificates')
    candidate_name = models.CharField(max_length=150)
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    subject = models.CharField(max_length=100)
    correct = models.PositiveIntegerField()
    total = models.PositiveIntegerField()
    percentage = models.DecimalField(max_digits=5, decimal_places=1)
    grade = models.CharField(max_length=4, blank=True)
    sat_at = models.DateTimeField()
    issued_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    revoke_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = 'exam_result_certificates'
        ordering = ['-issued_at']
        constraints = [
            # A certificate covers a single timed result or a full exam, never both or neither.
            models.CheckConstraint(condition=(models.Q(attempt__isnull=False, full_attempt__isnull=True)
                                              | models.Q(attempt__isnull=True, full_attempt__isnull=False)),
                                   name='exam_certificate_one_source'),
        ]

    def __str__(self):
        return f'{self.code} {self.exam_type} {self.subject}'


class FullExam(models.Model):
    """A whole examination made of ordered papers (objective, essay/theory,
    alternative to practical) sat under one access code or grant."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exam_type = models.CharField(max_length=12, choices=EXAM_TYPE_CHOICES)
    country = models.CharField(max_length=8, choices=COUNTRY_CHOICES, default='WA', db_index=True)
    subject = models.CharField(max_length=100)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    sitting = models.CharField(max_length=16, choices=ExamPaper.SITTING_CHOICES, blank=True)
    title = models.CharField(max_length=255)
    organization = models.ForeignKey('accounts.Organization', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='full_exams')
    is_published = models.BooleanField(default=False)
    attempt_window_days = models.PositiveSmallIntegerField(
        default=14, help_text='Days from starting paper 1 within which every paper must be started')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'exam_full_exams'
        ordering = ['-year', 'subject', 'title']
        indexes = [models.Index(fields=['exam_type', 'subject', 'is_published'])]

    def __str__(self):
        return self.title


class FullExamPaper(models.Model):
    """One paper of a FullExam, in sitting order (position 1, 2, 3)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_exam = models.ForeignKey(FullExam, on_delete=models.CASCADE, related_name='papers')
    paper = models.ForeignKey(ExamPaper, on_delete=models.PROTECT, related_name='full_exam_links')
    position = models.PositiveSmallIntegerField()
    role = models.CharField(max_length=10, choices=ExamPaper.ROLE_CHOICES)
    weight = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True,
                                 help_text='Empty = the paper\'s total marks')

    class Meta:
        db_table = 'exam_full_exam_papers'
        ordering = ['position']
        constraints = [models.UniqueConstraint(fields=['full_exam', 'position'],
                                               name='uniq_full_exam_paper_position')]

    def __str__(self):
        return f'{self.full_exam_id} #{self.position} {self.role}'


class FullExamAttempt(models.Model):
    """One candidate's go at a FullExam: links the per-paper sittings and
    carries the combined result."""
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_AWAITING = 'awaiting_marking'
    STATUS_PROVISIONAL = 'provisional'
    STATUS_FINAL = 'final'
    STATUS_ABANDONED = 'abandoned'
    STATUS_CHOICES = [(STATUS_IN_PROGRESS, 'In progress'), (STATUS_AWAITING, 'Awaiting marking'),
                      (STATUS_PROVISIONAL, 'Provisional result'), (STATUS_FINAL, 'Final result'),
                      (STATUS_ABANDONED, 'Abandoned')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='full_exam_attempts')
    full_exam = models.ForeignKey(FullExam, on_delete=models.PROTECT, related_name='attempts')
    grant = models.ForeignKey('ExamAccessGrant', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='full_exam_attempts')
    entitlement_source = models.CharField(max_length=12, blank=True)
    organization = models.ForeignKey('accounts.Organization', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_IN_PROGRESS)
    current_position = models.PositiveSmallIntegerField(default=1)
    started_at = models.DateTimeField()
    window_ends_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    total_marks = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    max_marks = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    percentage = models.DecimalField(max_digits=5, decimal_places=1, default=0)
    grade = models.CharField(max_length=4, blank=True)
    papers_taken = models.PositiveSmallIntegerField(default=0)
    skipped_positions = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = 'exam_full_exam_attempts'
        ordering = ['-started_at']
        indexes = [models.Index(fields=['user', 'status'])]
        constraints = [models.UniqueConstraint(fields=['user', 'full_exam'],
                                               condition=models.Q(status='in_progress'),
                                               name='uniq_inprogress_full_exam_per_user')]

    def __str__(self):
        return f'{self.user_id} {self.full_exam_id} ({self.status})'


class WrittenAnswer(models.Model):
    """One structured part answered in one sitting. The question text, marks
    and marking scheme are snapshotted so marking survives bank edits."""
    AI_PENDING = 'pending'
    AI_DONE = 'done'
    AI_SKIPPED = 'skipped'
    AI_FAILED = 'failed'
    AI_CHOICES = [(AI_PENDING, 'Pending'), (AI_DONE, 'Done'), (AI_SKIPPED, 'Skipped'), (AI_FAILED, 'Failed')]
    STATUS_AWAITING_AI = 'awaiting_ai'
    STATUS_AWAITING_HUMAN = 'awaiting_human'
    STATUS_CONFIRMED = 'confirmed'
    STATUS_CHOICES = [(STATUS_AWAITING_AI, 'Waiting for AI marking'),
                      (STATUS_AWAITING_HUMAN, 'Waiting for a teacher or reviewer'),
                      (STATUS_CONFIRMED, 'Confirmed')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(ExamSession, on_delete=models.CASCADE, related_name='written_answers')
    question = models.ForeignKey(ExamQuestion, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='written_answers')
    question_key = models.CharField(max_length=100)
    question_number = models.PositiveIntegerField(null=True, blank=True)
    part_label = models.CharField(max_length=30, blank=True)
    stem_snapshot = models.TextField(blank=True)
    max_marks = models.PositiveSmallIntegerField(default=0)
    marking_scheme_snapshot = models.TextField(blank=True)
    model_answer_snapshot = models.TextField(blank=True)
    answer_format = models.CharField(max_length=8, choices=ExamQuestion.FORMAT_CHOICES,
                                     default=ExamQuestion.FORMAT_TEXT)
    text = models.TextField(blank=True)
    photo = models.FileField(upload_to='written/%Y/%m/', storage=private_exam_storage, null=True, blank=True)
    selected = models.BooleanField(default=True)
    saved_at = models.DateTimeField(null=True, blank=True)

    ai_marks = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    ai_feedback = models.TextField(blank=True)
    ai_model = models.CharField(max_length=100, blank=True)
    ai_status = models.CharField(max_length=8, choices=AI_CHOICES, default=AI_PENDING)
    ai_marked_at = models.DateTimeField(null=True, blank=True)

    final_marks = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    marker_comment = models.TextField(blank=True)
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+')
    marked_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=14, choices=STATUS_CHOICES, default=STATUS_AWAITING_AI)

    class Meta:
        db_table = 'exam_written_answers'
        ordering = ['question_number', 'part_label', 'question_key']
        constraints = [
            models.UniqueConstraint(fields=['session', 'question_key'], name='uniq_written_answer_per_question'),
            models.CheckConstraint(condition=models.Q(ai_marks__isnull=True)
                                   | (models.Q(ai_marks__gte=0) & models.Q(ai_marks__lte=models.F('max_marks'))),
                                   name='written_answer_ai_marks_in_range'),
            models.CheckConstraint(condition=models.Q(final_marks__isnull=True)
                                   | (models.Q(final_marks__gte=0) & models.Q(final_marks__lte=models.F('max_marks'))),
                                   name='written_answer_final_marks_in_range'),
            models.CheckConstraint(condition=models.Q(ai_status__in=['pending', 'done', 'skipped', 'failed']),
                                   name='written_answer_ai_status_valid'),
            models.CheckConstraint(condition=models.Q(status__in=['awaiting_ai', 'awaiting_human', 'confirmed']),
                                   name='written_answer_status_valid'),
        ]
        indexes = [models.Index(fields=['status', 'ai_status'])]

    def __str__(self):
        return f'{self.session_id} {self.question_key}'
