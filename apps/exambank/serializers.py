from rest_framework import serializers

from .models import EXAM_TYPES, ExamBankJob, ExamPaper, ExamPaperAsset, ExamQuestion
from .services import categorize as cat


class ExamPaperSerializer(serializers.ModelSerializer):
    scope = serializers.SerializerMethodField()
    uploaded_by_name = serializers.SerializerMethodField()
    question_counts = serializers.SerializerMethodField()

    class Meta:
        model = ExamPaper
        fields = ['id', 'title', 'exam_type', 'subject', 'year', 'paper_label', 'sitting', 'source_kind',
                  'source_url', 'source_attribution', 'rights_note', 'rights_confirmed', 'original_filename',
                  'file_ext', 'file_size', 'status', 'error_code', 'page_count', 'stats', 'scope',
                  'paper_role', 'section_rules', 'uploaded_by_name', 'question_counts', 'created_at', 'processed_at']
        read_only_fields = ['source_kind', 'source_url', 'original_filename', 'file_ext', 'file_size',
                            'status', 'error_code', 'page_count', 'stats', 'created_at', 'processed_at']

    def get_scope(self, obj):
        return 'national' if obj.organization_id is None else 'organization'

    def get_uploaded_by_name(self, obj):
        u = obj.uploaded_by
        return (u.get_full_name() or u.email) if u else ''

    def get_question_counts(self, obj):
        counts = getattr(obj, '_counts', None)
        if counts is None and obj.pk:   # a single paper (detail, job result): count it here
            from django.db.models import Count
            counts = {r['status']: r['n'] for r in obj.questions.values('status').annotate(n=Count('id'))}
        return counts or {}

    def validate_exam_type(self, v):
        if v and v not in EXAM_TYPES:
            raise serializers.ValidationError('Unknown exam type.')
        return v

    def validate_subject(self, v):
        return cat.canonical_subject(v)

    def validate_year(self, v):
        if v is not None and not 1980 <= v <= 2100:
            raise serializers.ValidationError('Enter a year between 1980 and 2100.')
        return v

    def validate_section_rules(self, v):
        from .services import section_rules
        nums = set()
        if self.instance is not None:
            nums = {n for n in self.instance.questions.values_list('question_number', flat=True) if n is not None}
        try:
            return section_rules.validate(v, nums)
        except ValueError as e:
            raise serializers.ValidationError(str(e))

    def validate(self, attrs):
        # Permission must be explained, not just ticked (docs/exam_bank.md
        # "Copyright and permission").
        if attrs.get('rights_confirmed'):
            note = attrs.get('rights_note', getattr(self.instance, 'rights_note', '') or '')
            if len((note or '').strip()) < 10:
                raise serializers.ValidationError({'rights_note': 'Say where the permission to use this paper comes from.'})
        return attrs


class AssetSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = ExamPaperAsset
        fields = ['id', 'page', 'url', 'width', 'height', 'kind']

    def get_url(self, obj):
        return obj.image.url if obj.image else ''


class ExamQuestionSerializer(serializers.ModelSerializer):
    scope = serializers.SerializerMethodField()
    paper_title = serializers.SerializerMethodField()
    diagram_url = serializers.SerializerMethodField()
    duplicate_of_stem = serializers.SerializerMethodField()
    duplicate_of_detail = serializers.SerializerMethodField()
    problems = serializers.SerializerMethodField()
    answer_verified_by_name = serializers.SerializerMethodField()
    assigned_reviewer_name = serializers.SerializerMethodField()
    diagram_kind = serializers.SerializerMethodField()
    page_image_url = serializers.SerializerMethodField()
    rights_confirmed = serializers.SerializerMethodField()

    class Meta:
        model = ExamQuestion
        fields = ['id', 'exam_type', 'subject', 'topic', 'subtopic', 'year', 'source_label', 'question_number',
                  'page', 'question_type', 'stem', 'options', 'correct_answer', 'explanation', 'instructions',
                  'marks', 'part_label', 'parent_stem', 'answer_format',
                  'diagram', 'diagram_url', 'difficulty', 'origin', 'status', 'duplicate_of', 'duplicate_of_stem',
                  'category_confidence', 'ai_model', 'paper', 'paper_title', 'scope', 'problems',
                  'reviewed_at', 'published_at', 'created_at', 'updated_at',
                  # provenance
                  'sitting', 'paper_label', 'original_label', 'source_paper_sha256', 'page_image_url',
                  'rights_confirmed', 'diagram_kind',
                  # duplicate review
                  'duplicate_review', 'duplicate_reviewed_at', 'duplicate_of_detail',
                  # answer verification
                  'answer_status', 'answer_source', 'suggested_answer', 'marking_scheme', 'answer_note',
                  'answer_verified_at', 'answer_verified_by_name',
                  # re-review: AI second opinion, review flags, reviewer trail
                  'answer_audit', 'review_flags', 'review_history',
                  # AI Comprehensive Review & Human Reviewer Assignment
                  'ai_review', 'assigned_reviewer', 'assigned_reviewer_name', 'assigned_at']
        # Decisions (status, duplicate review, answer verification) change only
        # through the review actions in views.py, never by PATCH.
        read_only_fields = ['source_label', 'question_number', 'page', 'origin', 'status', 'duplicate_of',
                            'category_confidence', 'ai_model', 'paper', 'reviewed_at', 'published_at',
                            'created_at', 'updated_at', 'sitting', 'paper_label', 'source_paper_sha256',
                            'duplicate_review', 'duplicate_reviewed_at', 'answer_status', 'answer_source',
                            'suggested_answer', 'answer_note', 'answer_verified_at',
                            'answer_audit', 'review_flags', 'review_history',
                            'ai_review', 'assigned_reviewer', 'assigned_at']

    def get_scope(self, obj):
        return 'national' if obj.organization_id is None else 'organization'

    def get_paper_title(self, obj):
        return str(obj.paper) if obj.paper_id else ''

    def get_diagram_url(self, obj):
        return obj.diagram.image.url if obj.diagram_id and obj.diagram and obj.diagram.image else ''

    def get_duplicate_of_stem(self, obj):
        return obj.duplicate_of.stem[:200] if obj.duplicate_of_id and obj.duplicate_of else ''

    def get_duplicate_of_detail(self, obj):
        d = obj.duplicate_of if obj.duplicate_of_id else None
        if d is None:
            return None
        return {'id': str(d.pk), 'stem': d.stem[:600], 'options': [str(o.get('text', ''))[:200] for o in d.options],
                'status': d.status, 'source_label': d.source_label, 'year': d.year,
                'question_number': d.question_number, 'same_paper': d.paper_id == obj.paper_id}

    def get_problems(self, obj):
        return publish_blockers(obj)

    def get_answer_verified_by_name(self, obj):
        u = obj.answer_verified_by if obj.answer_verified_by_id else None
        return (u.get_full_name() or u.email) if u else ''

    def get_assigned_reviewer_name(self, obj):
        u = obj.assigned_reviewer if obj.assigned_reviewer_id else None
        return (u.get_full_name() or u.email) if u else ''

    def get_diagram_kind(self, obj):
        return obj.diagram.kind if obj.diagram_id and obj.diagram else ''

    def get_page_image_url(self, obj):
        if obj.paper_id and obj.page and obj.paper and obj.paper.file:
            return f'/api/v1/exam-bank/papers/{obj.paper_id}/page/{obj.page}/'
        return ''

    def get_rights_confirmed(self, obj):
        """True/False when the source paper needs recorded permission, else None."""
        if not (obj.paper_id and obj.paper and needs_rights(obj.paper)):
            return None
        return bool(obj.paper.rights_confirmed)

    def validate_exam_type(self, v):
        if v not in EXAM_TYPES:
            raise serializers.ValidationError('Unknown exam type.')
        return v

    def validate_subject(self, v):
        v = cat.canonical_subject(v)
        if not v:
            raise serializers.ValidationError('Enter a subject.')
        return v

    def validate_year(self, v):
        if v is not None and not 1980 <= v <= 2100:
            raise serializers.ValidationError('Enter a year between 1980 and 2100.')
        return v

    def validate_options(self, v):
        if not isinstance(v, list) or len(v) > 6:
            raise serializers.ValidationError('Give up to six options.')
        clean = []
        for o in v:
            if not isinstance(o, dict):
                raise serializers.ValidationError('Each option needs text.')
            text = str(o.get('text', '')).strip()[:500]
            if text:
                clean.append({'text': text, 'is_correct': bool(o.get('is_correct'))})
        return clean

    def validate_stem(self, v):
        v = (v or '').strip()
        if not v:
            raise serializers.ValidationError('Enter the question.')
        return v[:5000]

    def validate_diagram(self, v):
        if v is not None and self.instance is not None and v.paper_id != self.instance.paper_id:
            raise serializers.ValidationError('That diagram belongs to another paper.')
        return v


def option_key(text) -> str:
    """Two options are 'the same' only when their text is identical apart from
    spacing. Case is kept: stress-pattern items ('HU-mi-li-ty' vs
    'hu-MI-li-ty') differ only in capitals."""
    return ' '.join(str(text or '').split())


def publish_problems(q):
    """Reasons a question can't be published yet ([] when it can)."""
    problems = []
    if not q.stem.strip():
        problems.append('no_question')
    if not q.exam_type or not q.subject:
        problems.append('no_category')
    if q.question_type in ExamQuestion.AUTO_MARKED:
        opts = q.options or []
        if len(opts) < 2:
            problems.append('too_few_options')
        if sum(1 for o in opts if o.get('is_correct')) != 1:
            problems.append('needs_one_correct_option')
        if len({option_key(o.get('text', '')) for o in opts}) != len(opts):
            problems.append('repeated_option')
    elif not q.correct_answer.strip():
        problems.append('needs_model_answer')
    if q.answer_status == ExamQuestion.ANSWER_DISPUTED:
        problems.append('answer_disputed')
    return problems


def needs_rights(paper) -> bool:
    """National content, or a paper credited to someone other than the school."""
    return paper.organization_id is None or bool((paper.source_attribution or '').strip())


def publish_blockers(q):
    """Everything that stops a *publish*: publish_problems (which also decides
    whether an edit takes a published row offline) plus

    * rights_not_confirmed: a past-paper item from a national paper or a
      paper attributed to an outside publisher (e.g. "WAEC") with no
      recorded permission. Choosing "national" or naming WAEC as publisher
      is not permission (docs/exam_bank.md "Copyright and permission").
      A school's own unattributed papers are not held.
    * duplicate_unreviewed: flagged as a possible duplicate and nobody has
      decided yet.
    """
    problems = publish_problems(q)
    if q.is_authentic and q.paper_id and q.paper and needs_rights(q.paper) and not q.paper.rights_confirmed:
        problems.append('rights_not_confirmed')
    if q.duplicate_of_id and not q.duplicate_review:
        problems.append('duplicate_unreviewed')
    from .services.answers import blocking_flags
    problems += blocking_flags(q)   # needs_diagram, needs_transcription, missing_map, uncertain_answer
    return problems


class ExamBankJobSerializer(serializers.ModelSerializer):
    """Progress for the page. `result.finished` (question ids) stays on the
    server: the page only needs the counts."""
    percent = serializers.SerializerMethodField()
    result = serializers.SerializerMethodField()
    can_retry = serializers.SerializerMethodField()

    class Meta:
        model = ExamBankJob
        fields = ['id', 'kind', 'status', 'phase', 'done', 'total', 'percent', 'result', 'error_code',
                  'attempt', 'max_attempts', 'cancel_requested', 'runner', 'paper', 'params',
                  'can_retry', 'created_at', 'started_at', 'heartbeat_at', 'finished_at']

    def get_percent(self, obj):
        if obj.status == ExamBankJob.STATUS_SUCCEEDED:
            return 100
        return int(100 * obj.done / obj.total) if obj.total else None

    def get_result(self, obj):
        return {k: v for k, v in (obj.result or {}).items() if k != 'finished'}

    def get_can_retry(self, obj):
        return obj.status in (ExamBankJob.STATUS_FAILED, ExamBankJob.STATUS_CANCELLED)             and obj.attempt < obj.max_attempts

    def to_representation(self, obj):
        data = super().to_representation(obj)
        p = dict(data.get('params') or {})
        if 'ids' in p:
            p['count'] = len(p.pop('ids') or [])
        p.pop('paper_status_before', None)
        data['params'] = p
        return data
