"""Standalone Exam Quiz Serializers for PassMark Online."""
from rest_framework import serializers

from apps.accounts.levels import RANK
from .models import Question, QuestionBank, QuestionTag, Quiz, QuizAttempt


def student_options(options):
    return [
        {k: v for k, v in opt.items() if k != 'is_correct'} if isinstance(opt, dict) else opt
        for opt in (options or [])
    ]


class QuestionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Question
        fields = [
            'id', 'quiz', 'question_text', 'question_type',
            'options', 'points', 'order', 'difficulty',
            'image', 'is_active', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['options'] = student_options(data.get('options'))
        return data


class QuestionTeacherReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Question
        fields = [
            'id', 'quiz', 'question_text', 'question_type',
            'options', 'correct_answer', 'rubric', 'points', 'order', 'difficulty',
            'explanation', 'image', 'is_active', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class QuestionCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Question
        fields = [
            'id', 'question_text', 'question_type', 'options',
            'correct_answer', 'rubric', 'points', 'order', 'difficulty',
            'explanation', 'image',
        ]
        read_only_fields = ['id']
        extra_kwargs = {'question_type': {'required': True}}

    def to_internal_value(self, data):
        if isinstance(data, dict) and data.get('question_type') == 'mcq':
            data = {**data, 'question_type': Question.TYPE_MULTIPLE_CHOICE}
        elif hasattr(data, 'copy') and data.get('question_type') == 'mcq':
            data = data.copy()
            data['question_type'] = Question.TYPE_MULTIPLE_CHOICE
        return super().to_internal_value(data)

    def validate_points(self, value):
        if value <= 0:
            raise serializers.ValidationError('Points must be greater than zero.')
        return value

    def validate(self, attrs):
        instance = self.instance
        qtype = attrs.get('question_type', getattr(instance, 'question_type', None))
        options = attrs.get('options', getattr(instance, 'options', None) if instance else None) or []
        correct_answer = attrs.get('correct_answer', getattr(instance, 'correct_answer', '') if instance else '')

        if qtype in (Question.TYPE_MULTIPLE_CHOICE, Question.TYPE_TRUE_FALSE):
            if not isinstance(options, list) or len(options) < 2:
                raise serializers.ValidationError({'options': 'Provide at least two options.'})
            for opt in options:
                if not isinstance(opt, dict) or not str(opt.get('text', '')).strip():
                    raise serializers.ValidationError({'options': 'Each option needs non-empty text.'})
            if sum(1 for opt in options if opt.get('is_correct')) != 1:
                raise serializers.ValidationError({'options': 'Exactly one option must be marked correct.'})
            if qtype == Question.TYPE_TRUE_FALSE and len(options) != 2:
                raise serializers.ValidationError({'options': 'True/False questions need exactly two options.'})
        elif qtype in (Question.TYPE_SHORT_ANSWER, Question.TYPE_FILL_BLANK):
            if not str(correct_answer).strip():
                raise serializers.ValidationError({'correct_answer': 'Provide the correct answer.'})
        return attrs


class QuizListSerializer(serializers.ModelSerializer):
    question_count = serializers.IntegerField(read_only=True)
    total_points = serializers.DecimalField(max_digits=5, decimal_places=2, read_only=True)
    my_attempts = serializers.SerializerMethodField()
    best_score = serializers.SerializerMethodField()

    class Meta:
        model = Quiz
        fields = [
            'id', 'title', 'description', 'quiz_type',
            'exam_type', 'country', 'subject', 'topic', 'access_tier',
            'organization', 'target_group',
            'time_limit_minutes', 'max_attempts', 'passing_score',
            'question_count', 'total_points', 'is_active', 'is_published',
            'available_from', 'available_until',
            'min_level', 'max_level',
            'my_attempts', 'best_score', 'created_at',
        ]

    def get_my_attempts(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            return obj.attempts.filter(student=request.user).count()
        return 0

    def get_best_score(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            best = obj.attempts.filter(student=request.user, percentage__isnull=False).order_by('-percentage').first()
            return float(best.percentage) if best else None
        return None


class QuizDetailSerializer(serializers.ModelSerializer):
    questions = QuestionSerializer(many=True, read_only=True)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.access_tier == Quiz.TIER_PREMIUM and not self._may_read_premium(instance):
            # A paid question set is served only once an attempt has started (start checks payment).
            data['questions'] = []
        return data

    def _may_read_premium(self, quiz):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not (user and user.is_authenticated):
            return False
        from .views import can_manage_quiz
        if can_manage_quiz(user, quiz):
            return True
        return quiz.attempts.filter(student=user, status=QuizAttempt.STATUS_IN_PROGRESS).exists()

    class Meta:
        model = Quiz
        fields = [
            'id', 'title', 'description', 'instructions',
            'exam_type', 'country', 'subject', 'topic', 'access_tier',
            'organization', 'target_group', 'created_by',
            'quiz_type', 'time_limit_minutes', 'max_attempts',
            'passing_score', 'shuffle_questions',
            'show_correct_answers', 'questions',
            'is_active', 'is_published',
            'available_from', 'available_until',
            'min_level', 'max_level',
            'created_at', 'updated_at',
        ]


class QuizCreateUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Quiz
        fields = [
            'id', 'title', 'description', 'instructions',
            'exam_type', 'country', 'subject', 'topic', 'access_tier',
            'organization', 'target_group',
            'quiz_type', 'time_limit_minutes', 'max_attempts',
            'passing_score', 'shuffle_questions', 'show_correct_answers',
            'is_active', 'is_published',
            'available_from', 'available_until', 'updated_at',
            'min_level', 'max_level',
        ]
        read_only_fields = ['id', 'updated_at']

    def validate(self, attrs):
        instance = self.instance
        lo = attrs.get('min_level', getattr(instance, 'min_level', '') if instance else '')
        hi = attrs.get('max_level', getattr(instance, 'max_level', '') if instance else '')
        if lo and hi and RANK[lo] > RANK[hi]:
            raise serializers.ValidationError({'max_level': 'The highest class must not be below the lowest class.'})

        request = self.context.get('request')
        user = getattr(request, 'user', None)
        target_group = attrs.get('target_group', getattr(instance, 'target_group', None) if instance else None)
        org = attrs.get('organization', getattr(instance, 'organization', None) if instance else None)
        if user and user.is_authenticated:
            from apps.accounts.permissions import is_platform_staff
            if not is_platform_staff(user):
                org = user.organization
        if target_group is not None and org is not None and target_group.organization_id != org.id:
            raise serializers.ValidationError({'target_group': 'Target group must belong to the quiz organization.'})
        if target_group is not None and org is None and user and not getattr(user, 'is_superuser', False):
            from apps.accounts.permissions import is_platform_staff
            if not is_platform_staff(user):
                raise serializers.ValidationError({'target_group': 'Target group requires a matching organization.'})
        return attrs


class QuizAttemptSerializer(serializers.ModelSerializer):
    quiz_title = serializers.CharField(source='quiz.title', read_only=True)
    exam_type = serializers.CharField(source='quiz.exam_type', read_only=True)
    subject = serializers.CharField(source='quiz.subject', read_only=True)
    student_name = serializers.CharField(source='student.get_full_name', read_only=True)
    review = serializers.SerializerMethodField()
    recommendations = serializers.SerializerMethodField()
    improvement_summary = serializers.SerializerMethodField()
    needs_manual_grading = serializers.SerializerMethodField()
    seconds_remaining = serializers.SerializerMethodField()

    class Meta:
        model = QuizAttempt
        fields = [
            'id', 'quiz', 'quiz_title', 'exam_type', 'subject',
            'student', 'student_name',
            'status', 'answers', 'score', 'max_score',
            'percentage', 'is_passed',
            'started_at', 'submitted_at', 'time_spent_seconds',
            'graded_by', 'graded_at', 'feedback',
            'attempt_number', 'review',
            'recommendations', 'improvement_summary', 'needs_manual_grading',
            'seconds_remaining',
        ]
        read_only_fields = ['id', 'started_at']

    def get_seconds_remaining(self, obj):
        """Server-computed countdown so a reload/resume can't reset the timer."""
        if obj.status != QuizAttempt.STATUS_IN_PROGRESS:
            return None
        return obj.seconds_remaining()

    def _rec_payload(self, obj):
        if not self.context.get('with_review') or obj.status == QuizAttempt.STATUS_IN_PROGRESS:
            return None
        cache = getattr(obj, '_cached_rec_payload', None)
        if cache is None:
            from apps.exambank.services.recommendations import analyze_quiz_attempt
            cache = analyze_quiz_attempt(obj)
            obj._cached_rec_payload = cache
        return cache

    def get_recommendations(self, obj):
        payload = self._rec_payload(obj)
        return payload.get('recommendations', []) if payload else []

    def get_improvement_summary(self, obj):
        payload = self._rec_payload(obj)
        return payload.get('summary_line', '') if payload else ''

    def get_needs_manual_grading(self, obj):
        if obj.status == QuizAttempt.STATUS_IN_PROGRESS:
            return False
        from apps.notifications.services import quiz_needs_manual_grading
        return quiz_needs_manual_grading(obj)

    def get_review(self, obj):
        if not self.context.get('with_review'):
            return None
        if obj.status == QuizAttempt.STATUS_IN_PROGRESS or not obj.quiz.show_correct_answers:
            return None
        review = []
        for q in obj.quiz.questions.filter(is_active=True).order_by('order'):
            correct = [o.get('text') for o in (q.options or []) if isinstance(o, dict) and o.get('is_correct')]
            if not correct and q.correct_answer:
                correct = [q.correct_answer]
            review.append({
                'question': str(q.id),
                'correct_options': correct,
                'explanation': q.explanation or '',
            })
        return review


class QuizStartSerializer(serializers.Serializer):
    pass


class QuizSubmitSerializer(serializers.Serializer):
    answers = serializers.DictField(child=serializers.DictField())
    time_spent_seconds = serializers.IntegerField(default=0)


class QuizGradeSerializer(serializers.Serializer):
    question_scores = serializers.DictField(child=serializers.DecimalField(max_digits=5, decimal_places=2))
    feedback = serializers.CharField(required=False, allow_blank=True)


class QuestionTagSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuestionTag
        fields = ['id', 'name', 'slug']


class QuestionBankSerializer(serializers.ModelSerializer):
    question_count = serializers.IntegerField(source='questions.count', read_only=True)
    created_by_name = serializers.CharField(source='created_by.get_full_name', read_only=True)

    class Meta:
        model = QuestionBank
        fields = [
            'id', 'organization', 'title', 'description',
            'exam_type', 'country', 'subject', 'topic',
            'created_by', 'created_by_name', 'is_public',
            'question_count', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'organization', 'created_by', 'created_at', 'updated_at']


class QuizGenerateFromBankSerializer(serializers.Serializer):
    target_quiz_id = serializers.UUIDField(required=True)
    tag_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    difficulty = serializers.ChoiceField(choices=['easy', 'medium', 'hard'], required=False, allow_null=True)
    count = serializers.IntegerField(default=10, min_value=1, max_value=100)
    randomize = serializers.BooleanField(default=True)
