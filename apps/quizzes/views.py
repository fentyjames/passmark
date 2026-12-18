"""Standalone Exam Quiz API & Web Views for PassMark Online."""
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F, Max, Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied as DRFPermissionDenied
from rest_framework.response import Response

from apps.accounts.levels import quiz_level_q
from apps.accounts.permissions import IsActiveUser, IsTeacherOrAbove, check_not_modified_since, is_platform_staff, role_required
from .models import Question, QuestionBank, QuestionTag, Quiz, QuizAttempt
from .serializers import (
    QuestionBankSerializer,
    QuestionCreateSerializer,
    QuestionSerializer,
    QuestionTagSerializer,
    QuestionTeacherReadSerializer,
    QuizAttemptSerializer,
    QuizCreateUpdateSerializer,
    QuizDetailSerializer,
    QuizGenerateFromBankSerializer,
    QuizGradeSerializer,
    QuizListSerializer,
    QuizStartSerializer,
    QuizSubmitSerializer,
)


def can_manage_quiz(user, quiz: Quiz) -> bool:
    if not (user and user.is_authenticated and user.has_role_or_above('teacher')):
        return False
    if is_platform_staff(user):
        return True
    if quiz.created_by_id and quiz.created_by_id == user.pk:
        return True
    if quiz.organization_id is None:
        return False
    return quiz.organization_id == user.organization_id and user.has_role_or_above('admin')


def scoped_quizzes_for(user):
    qs = Quiz.objects.filter(is_active=True)
    if not (user and user.is_authenticated):
        return qs.filter(is_published=True, organization__isnull=True, target_group__isnull=True)
    if is_platform_staff(user):
        return qs
    if user.has_role_or_above('teacher'):
        org_q = Q(is_published=True, organization__isnull=True) | Q(created_by=user)
        if user.organization_id:
            org_q |= Q(organization_id=user.organization_id)
        return qs.filter(org_q)

    # Candidate / student scope
    vis = Q(organization__isnull=True)
    if user.organization_id:
        vis |= Q(organization_id=user.organization_id)
    qs = qs.filter(vis, is_published=True)
    qs = qs.filter(Q(target_group__isnull=True) | Q(target_group__memberships__user=user,
                                                     target_group__memberships__is_active=True)).distinct()
    level_q = quiz_level_q(user)
    if level_q is not None:
        qs = qs.filter(level_q)
    return qs


class QuizViewSet(viewsets.ModelViewSet):
    queryset = Quiz.objects.filter(is_active=True)
    lookup_field = 'pk'
    filterset_fields = ['exam_type', 'country', 'subject', 'access_tier', 'quiz_type', 'is_published']
    search_fields = ['title', 'description', 'subject', 'topic']
    ordering_fields = ['created_at', 'title']
    ordering = ['-created_at']

    def get_serializer_class(self):
        if self.action == 'list':
            return QuizListSerializer
        if self.action in ['create', 'update', 'partial_update']:
            return QuizCreateUpdateSerializer
        if self.action == 'start':
            return QuizStartSerializer
        if self.action == 'submit':
            return QuizSubmitSerializer
        if self.action == 'results':
            return QuizAttemptSerializer
        return QuizDetailSerializer

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [permissions.AllowAny()]
        if self.action in ['create', 'update', 'partial_update', 'destroy', 'import_from_exambank']:
            return [IsActiveUser(), IsTeacherOrAbove()]
        return [IsActiveUser()]

    def get_queryset(self):
        return scoped_quizzes_for(self.request.user)

    def _schedule_quiz_published_alert(self, quiz_id: str):
        from django.conf import settings

        def _fire():
            if getattr(settings, 'TESTING', False) or getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
                from apps.notifications.services import notify_assessment_published
                notify_assessment_published('quiz', quiz_id)
                return
            try:
                from apps.notifications.tasks import notify_published_assessment_task
                from utils.task_queue import enqueue
                enqueue(notify_published_assessment_task, 'quiz', quiz_id)
            except Exception:
                from apps.notifications.services import notify_assessment_published
                notify_assessment_published('quiz', quiz_id)

        transaction.on_commit(_fire)

    def perform_create(self, serializer):
        user = self.request.user
        org = serializer.validated_data.get('organization')
        if not is_platform_staff(user):
            org = user.organization
        quiz = serializer.save(created_by=user, organization=org)
        if quiz.is_active and quiz.is_published:
            self._schedule_quiz_published_alert(str(quiz.pk))

    def perform_update(self, serializer):
        if not can_manage_quiz(self.request.user, serializer.instance):
            raise DRFPermissionDenied('You do not manage this quiz.')
        check_not_modified_since(self.request, serializer.instance)
        was_published = bool(serializer.instance.is_published and serializer.instance.is_active)
        if is_platform_staff(self.request.user):
            quiz = serializer.save()
        else:
            # Only platform staff may move a quiz between schools or make it platform-wide.
            quiz = serializer.save(organization=serializer.instance.organization)
        if quiz.is_active and quiz.is_published and not was_published:
            self._schedule_quiz_published_alert(str(quiz.pk))

    def perform_destroy(self, instance):
        if not can_manage_quiz(self.request.user, instance):
            raise DRFPermissionDenied('You do not manage this quiz.')
        instance.delete()

    @action(detail=True, methods=['post'], url_path='import-from-exambank')
    def import_from_exambank(self, request, pk=None):
        quiz = self.get_object()
        if not can_manage_quiz(request.user, quiz):
            raise DRFPermissionDenied('You do not manage this quiz.')
        from .services.generator import import_from_exambank as do_import

        added = do_import(
            quiz,
            user=request.user,
            exam_type=request.data.get('exam_type', ''),
            country=request.data.get('country', ''),
            subject=request.data.get('subject', ''),
            topic=request.data.get('topic', ''),
            difficulty=request.data.get('difficulty', ''),
            count=request.data.get('count', 10),
            randomize=bool(request.data.get('randomize', True)),
        )
        return Response({
            'status': 'success',
            'quiz_id': str(quiz.pk),
            'questions_added': added,
            'total_questions': quiz.questions.filter(is_active=True).count(),
        })

    @action(detail=True, methods=['post'])
    def start(self, request, pk=None):
        quiz = self.get_object()
        cid = (request.data.get('client_id') or '')[:64]
        if cid:
            existing = QuizAttempt.objects.filter(quiz=quiz, student=request.user, client_id=cid).first()
            if existing:
                return Response(QuizAttemptSerializer(existing).data, status=status.HTTP_200_OK)

        # Resume an already active in-progress attempt without burning another credit
        in_prog = QuizAttempt.objects.filter(
            quiz=quiz,
            student=request.user,
            status=QuizAttempt.STATUS_IN_PROGRESS,
        ).first()
        if in_prog:
            return Response(QuizAttemptSerializer(in_prog).data, status=status.HTTP_200_OK)

        if not quiz.is_available():
            return Response(
                {'detail': _('This quiz is not currently available.'), 'error_type': 'quiz_unavailable', 'status_code': 400},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if quiz.max_attempts > 0:
            attempt_count = QuizAttempt.objects.filter(quiz=quiz, student=request.user).count()
            if attempt_count >= quiz.max_attempts:
                return Response(
                    {'detail': f'Maximum attempts ({quiz.max_attempts}) reached.', 'error_type': 'max_attempts', 'status_code': 400},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Premium quizzes require an active subscription, attempt pack, access code, or school policy
        grant_to_consume = None
        if quiz.access_tier == Quiz.TIER_PREMIUM and not request.user.has_role_or_above('teacher'):
            from apps.exambank.models import ExamAccessGrant
            from apps.exambank.services import entitlements

            spec = {
                'exam_type': quiz.exam_type if quiz.exam_type != 'CUSTOM' else '',
                'subject': quiz.subject or '',
            }
            target = entitlements.target_of(spec)
            inst = entitlements.institution_check(request.user, target)
            if not (inst is not None and inst[0]):
                grant = entitlements.first_grant(target, user=request.user)
                if grant is None:
                    return Response(
                        {
                            'detail': _('An active PassMark subscription, exam pack, or access code is required for this premium quiz.'),
                            'error_type': 'subscription_required',
                            'status_code': 403,
                            'how_to_pay_url': '/pricing/',
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )
                if grant.attempts_allowed is not None:
                    grant_to_consume = grant

        with transaction.atomic():
            if grant_to_consume is not None:
                from apps.exambank.models import ExamAccessGrant
                updated = ExamAccessGrant.objects.filter(
                    pk=grant_to_consume.pk,
                    revoked_at__isnull=True,
                    attempts_used__lt=F('attempts_allowed'),
                ).update(attempts_used=F('attempts_used') + 1, updated_at=timezone.now())
                if not updated:
                    return Response(
                        {
                            'detail': _('Your exam pack credits are exhausted.'),
                            'error_type': 'subscription_required',
                            'status_code': 403,
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )

            last_attempt = QuizAttempt.objects.filter(quiz=quiz, student=request.user).aggregate(
                max_num=Max('attempt_number')
            )['max_num'] or 0

            attempt = QuizAttempt.objects.create(
                quiz=quiz,
                student=request.user,
                attempt_number=last_attempt + 1,
                max_score=quiz.total_points,
                client_id=cid,
            )

        return Response(QuizAttemptSerializer(attempt).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def submit(self, request, pk=None):
        quiz = self.get_object()
        serializer = QuizSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        cid = (request.data.get('client_id') or '')[:64]
        if cid:
            attempt = QuizAttempt.objects.filter(quiz=quiz, student=request.user, client_id=cid).order_by('-started_at').first()
        else:
            attempt = QuizAttempt.objects.filter(
                quiz=quiz,
                student=request.user,
                status=QuizAttempt.STATUS_IN_PROGRESS,
            ).order_by('-started_at').first()

        if not attempt:
            return Response({'detail': 'No active quiz attempt found.'}, status=status.HTTP_400_BAD_REQUEST)

        if attempt.status != QuizAttempt.STATUS_IN_PROGRESS:
            return Response(QuizAttemptSerializer(attempt, context={'with_review': True}).data)

        now = timezone.now()
        elapsed = max(0, int((now - attempt.started_at).total_seconds())) if attempt.started_at else 0
        client_spent = serializer.validated_data.get('time_spent_seconds', 0) or 0
        if attempt.is_past_deadline(now):
            # Time limit / availability window is enforced server-side: answers
            # arriving after deadline + grace earn nothing, and the attempt is
            # closed so it cannot be retried with the same clock.
            attempt.answers = {}
            attempt.time_spent_seconds = elapsed
            attempt.calculate_score()
            return Response(
                {
                    'detail': _('Time is up: this submission arrived after the quiz time limit and was not accepted.'),
                    'error_type': 'time_expired',
                    'status_code': 400,
                    'errors': {},
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Marks are server-owned: strip any client-supplied score/max_score so a
        # later manual-grading recompute can't pick them up.
        attempt.answers = {
            qid: ({k: v for k, v in entry.items() if k not in ('score', 'max_score')}
                  if isinstance(entry, dict) else entry)
            for qid, entry in (serializer.validated_data['answers'] or {}).items()
        }
        # Never trust the client clock beyond the server's own elapsed time.
        attempt.time_spent_seconds = min(int(client_spent), elapsed) if attempt.started_at else int(client_spent)
        attempt.calculate_score()

        from apps.notifications.services import notify_quiz_submitted
        qaid = str(attempt.pk)
        transaction.on_commit(lambda: notify_quiz_submitted(qaid))

        return Response(QuizAttemptSerializer(attempt, context={'with_review': True}).data)

    @action(detail=True, methods=['get'])
    def results(self, request, pk=None):
        quiz = self.get_object()
        attempts = QuizAttempt.objects.filter(quiz=quiz, student=request.user).order_by('-started_at')
        return Response(QuizAttemptSerializer(attempts, many=True, context={'with_review': True}).data)


class QuestionViewSet(viewsets.ModelViewSet):
    def get_permissions(self):
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            return [IsActiveUser(), IsTeacherOrAbove()]
        return [IsActiveUser()]

    def _get_scoped_quiz(self):
        quiz_id = self.kwargs.get('quiz_id')
        return get_object_or_404(scoped_quizzes_for(self.request.user), id=quiz_id)

    def _can_manage_current_quiz(self):
        return can_manage_quiz(self.request.user, self._get_scoped_quiz())

    def get_queryset(self):
        quiz = self._get_scoped_quiz()
        qs = Question.objects.filter(quiz=quiz, is_active=True)
        if quiz.access_tier == Quiz.TIER_PREMIUM and not can_manage_quiz(self.request.user, quiz):
            # Same rule as QuizDetailSerializer._may_read_premium: a paid
            # question set is readable only inside an attempt (start() checks
            # the entitlement), never by listing it directly.
            if not quiz.attempts.filter(
                student=self.request.user, status=QuizAttempt.STATUS_IN_PROGRESS,
            ).exists():
                return qs.none()
        return qs

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return QuestionCreateSerializer
        if self.action in ['list', 'retrieve'] and self._can_manage_current_quiz():
            return QuestionTeacherReadSerializer
        return QuestionSerializer

    def perform_create(self, serializer):
        quiz = self._get_scoped_quiz()
        if not can_manage_quiz(self.request.user, quiz):
            raise DRFPermissionDenied('You do not manage this quiz.')
        serializer.save(quiz=quiz)

    def perform_update(self, serializer):
        if not can_manage_quiz(self.request.user, serializer.instance.quiz):
            raise DRFPermissionDenied('You do not manage this quiz.')
        serializer.save()

    def perform_destroy(self, instance):
        if not can_manage_quiz(self.request.user, instance.quiz):
            raise DRFPermissionDenied('You do not manage this quiz.')
        instance.delete()


class QuizAttemptViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = QuizAttemptSerializer
    permission_classes = [IsActiveUser]
    filterset_fields = ['quiz', 'status', 'is_passed']
    ordering_fields = ['started_at', 'percentage']
    ordering = ['-started_at']

    def get_queryset(self):
        user = self.request.user
        qs = QuizAttempt.objects.select_related('quiz', 'student')
        if is_platform_staff(user):
            return qs
        if user.has_role_or_above('teacher'):
            q = Q(student=user) | Q(quiz__created_by=user)
            if user.organization_id:
                q |= Q(quiz__organization_id=user.organization_id) | Q(student__organization_id=user.organization_id)
            return qs.filter(q).distinct()
        return qs.filter(student=user)

    @action(detail=True, methods=['post'])
    def grade(self, request, pk=None):
        attempt = self.get_object()
        if not can_manage_quiz(request.user, attempt.quiz):
            return Response({'detail': 'You do not manage this quiz.'}, status=status.HTTP_403_FORBIDDEN)
        serializer = QuizGradeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if attempt.status not in (QuizAttempt.STATUS_COMPLETED, QuizAttempt.STATUS_GRADED):
            return Response(
                {'detail': _('Only submitted attempts can be graded.'), 'error_type': 'attempt_not_submitted',
                 'status_code': 400, 'errors': {}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        question_scores = serializer.validated_data.get('question_scores', {})
        questions = {str(q.id): q for q in attempt.quiz.questions.filter(is_active=True)}
        answers = dict(attempt.answers or {})
        errors = {}
        for qid, score in question_scores.items():
            question = questions.get(str(qid))
            if question is None:
                continue
            if not (0 <= float(score) <= float(question.points)):
                errors[str(qid)] = [_('Score must be between 0 and %(max)s.') % {'max': question.points}]
                continue
            entry = answers.get(str(qid))
            entry = dict(entry) if isinstance(entry, dict) else {'answer': '' if entry is None else str(entry)}
            entry['score'] = float(score)
            entry['max_score'] = float(question.points)
            answers[str(qid)] = entry
        if errors:
            return Response(
                {'detail': _('Some scores are out of range.'), 'error_type': 'validation_error',
                 'status_code': 400, 'errors': errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        attempt.answers = answers

        # Recompute from scratch: a manual mark replaces that question's
        # auto mark (never adds to it), so regrading is idempotent.
        current_score = 0.0
        for qid, question in questions.items():
            entry = answers.get(qid, {})
            if isinstance(entry, dict) and entry.get('score') is not None:
                current_score += float(entry['score'])
            else:
                current_score += QuizAttempt.auto_points(question, entry)

        attempt.score = current_score
        if attempt.max_score > 0:
            attempt.percentage = round((current_score / float(attempt.max_score)) * 100, 2)
            attempt.is_passed = attempt.percentage >= float(attempt.quiz.passing_score)
        attempt.status = QuizAttempt.STATUS_GRADED
        attempt.graded_by = request.user
        attempt.graded_at = timezone.now()
        attempt.feedback = serializer.validated_data.get('feedback', '')
        attempt.save()

        from apps.notifications.services import notify_quiz_graded
        qaid = str(attempt.pk)
        transaction.on_commit(lambda: notify_quiz_graded(qaid))

        return Response(QuizAttemptSerializer(attempt, context={'with_review': True}).data)


class QuestionBankViewSet(viewsets.ModelViewSet):
    serializer_class = QuestionBankSerializer
    permission_classes = [IsActiveUser, IsTeacherOrAbove]

    def get_queryset(self):
        user = self.request.user
        if not user.is_authenticated:
            return QuestionBank.objects.none()
        if is_platform_staff(user):
            return QuestionBank.objects.all()
        q = Q(created_by=user) | Q(is_public=True, organization__isnull=True)
        if user.organization_id:
            q |= Q(organization_id=user.organization_id)
        return QuestionBank.objects.filter(q).distinct()

    def perform_create(self, serializer):
        serializer.save(
            organization=self.request.user.organization if not is_platform_staff(self.request.user) else serializer.validated_data.get('organization'),
            created_by=self.request.user,
        )

    @action(detail=True, methods=['post'], url_path='generate-quiz')
    def generate_quiz(self, request, pk=None):
        bank = self.get_object()
        serializer = QuizGenerateFromBankSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target_quiz = get_object_or_404(Quiz, pk=serializer.validated_data['target_quiz_id'])
        if not can_manage_quiz(request.user, target_quiz):
            raise DRFPermissionDenied('You do not manage this quiz.')

        from .services.generator import generate_quiz_from_bank
        tags = list(QuestionTag.objects.filter(id__in=serializer.validated_data.get('tag_ids', []))) or None
        cloned_count = generate_quiz_from_bank(
            target_quiz=target_quiz,
            bank=bank,
            tags=tags,
            difficulty=serializer.validated_data.get('difficulty'),
            count=serializer.validated_data.get('count', 10),
            randomize=serializer.validated_data.get('randomize', True),
        )
        return Response({
            'status': 'success',
            'target_quiz_id': str(target_quiz.id),
            'questions_added': cloned_count,
            'total_questions': target_quiz.questions.count(),
        })


# ── Server-rendered Exam Quiz Web Pages ─────────────────────────────────────

def quiz_list_page(request):
    quizzes = scoped_quizzes_for(request.user)
    exam_type = (request.GET.get('exam_type') or '').strip().upper()
    country = (request.GET.get('country') or '').strip().upper()
    subject = (request.GET.get('subject') or '').strip()
    if exam_type:
        quizzes = quizzes.filter(exam_type=exam_type)
    if country:
        quizzes = quizzes.filter(country__in=[country, 'WA'])
    if subject:
        quizzes = quizzes.filter(subject__icontains=subject)
    return render(request, 'quizzes/list.html', {
        'quizzes': quizzes.order_by('-created_at')[:60],
        'current_exam_type': exam_type,
        'current_country': country,
        'current_subject': subject,
    })


@login_required
def quiz_take_page(request, quiz_id):
    quiz = get_object_or_404(scoped_quizzes_for(request.user), pk=quiz_id)
    return render(request, 'quizzes/take.html', {'quiz': quiz})


@role_required(allowed_roles=['teacher', 'admin', 'superadmin'])
def teach_quizzes_page(request):
    return render(request, 'teach/quizzes.html')
