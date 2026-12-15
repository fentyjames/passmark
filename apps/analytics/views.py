"""PassMark Online Analytics & SystemConfig ViewSets."""
import os
import shutil
from datetime import timedelta

from django.db.models import Avg, Count, Sum
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from rest_framework.permissions import BasePermission

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.permissions import IsAdminOrAbove, IsTeacherOrAbove, can_manage_platform_config
from .models import DailyAnalytics, SystemConfig
from .serializers import DailyAnalyticsSerializer, SystemConfigSerializer


def _org_scope(user):
    from apps.accounts import institution_access as ia
    if ia.is_platform_staff(user):
        return True, None
    return False, getattr(user, 'organization_id', None)


def _scoped(qs, platform, org_id, field):
    if platform:
        return qs
    if not org_id:
        return qs.none()
    return qs.filter(**{field: org_id})


class AnalyticsViewSet(viewsets.ReadOnlyModelViewSet):
    """Analytics read-only ViewSet for PassMark Online."""
    queryset = DailyAnalytics.objects.all()
    serializer_class = DailyAnalyticsSerializer
    permission_classes = [IsTeacherOrAbove]
    filterset_fields = ['date']
    ordering_fields = ['date']
    ordering = ['-date']

    def get_queryset(self):
        if _org_scope(self.request.user)[0]:
            return DailyAnalytics.objects.all()
        return DailyAnalytics.objects.none()

    @action(detail=False, methods=['get'])
    def dashboard(self, request):
        from apps.accounts.models import User
        from apps.billing.models import ExamOrder
        from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt, ExamQuestion
        from apps.quizzes.models import Quiz, QuizAttempt

        platform, org_id = _org_scope(request.user)
        users = _scoped(User.objects.all(), platform, org_id, 'organization_id')
        exam_attempts = _scoped(ExamPracticeAttempt.objects.all(), platform, org_id, 'student__organization_id')
        quiz_attempts = _scoped(QuizAttempt.objects.all(), platform, org_id, 'student__organization_id')
        quizzes = _scoped(Quiz.objects.filter(is_active=True), platform, org_id, 'organization_id')

        today = timezone.now().date()
        week_ago = today - timedelta(days=7)

        published_questions = (
            ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED).count()
            if platform
            else ExamQuestion.objects.filter(
                status=ExamQuestion.STATUS_PUBLISHED, paper__organization_id=org_id
            ).count()
        )
        active_grants = (
            ExamAccessGrant.objects.filter(revoked_at__isnull=True).count()
            if platform
            else ExamAccessGrant.objects.filter(
                revoked_at__isnull=True, user__organization_id=org_id
            ).count()
        )
        paid_orders_week = (
            ExamOrder.objects.filter(status=ExamOrder.STATUS_PAID, paid_at__date__gte=week_ago).count()
            if platform
            else ExamOrder.objects.filter(
                status=ExamOrder.STATUS_PAID, paid_at__date__gte=week_ago, user__organization_id=org_id
            ).count()
        )

        daily_stats = self.get_queryset().filter(date__gte=week_ago).order_by('date')

        return Response({
            'overview': {
                'total_users': users.filter(is_active=True).count(),
                'new_users_today': users.filter(date_joined__date=today).count(),
                'new_users_week': users.filter(date_joined__date__gte=week_ago).count(),
                'published_questions': published_questions,
                'total_quizzes': quizzes.filter(is_published=True).count(),
                'exam_attempts_week': exam_attempts.filter(submitted_at__date__gte=week_ago).count(),
                'quiz_attempts_week': quiz_attempts.filter(started_at__date__gte=week_ago).count(),
                'active_grants': active_grants,
                'paid_orders_week': paid_orders_week,
            },
            'daily_breakdown': DailyAnalyticsSerializer(daily_stats, many=True).data,
        })

    @action(detail=False, methods=['get'], permission_classes=[IsAdminOrAbove])
    def admin_summary(self, request):
        from apps.accounts.models import User
        from apps.billing.models import ExamOrder
        from apps.exambank.models import ExamAccessGrant, ExamPracticeAttempt, ExamQuestion
        from apps.quizzes.models import Quiz, QuizAttempt

        platform, org_id = _org_scope(request.user)
        users = _scoped(User.objects.all(), platform, org_id, 'organization_id')
        exam_attempts = _scoped(ExamPracticeAttempt.objects.all(), platform, org_id, 'student__organization_id')
        quiz_attempts = _scoped(QuizAttempt.objects.all(), platform, org_id, 'student__organization_id')
        quizzes = _scoped(Quiz.objects.filter(is_active=True), platform, org_id, 'organization_id')

        today = timezone.now().date()
        week_ago = today - timedelta(days=7)
        month_ago = today - timedelta(days=30)

        role_counts = {role: 0 for role, _ in User.ROLE_CHOICES}
        for row in users.values('role').annotate(n=Count('id')).order_by():
            if row['role'] in role_counts:
                role_counts[row['role']] = row['n']

        signups = (
            users.filter(date_joined__date__gte=today - timedelta(days=13))
            .values('date_joined__date').annotate(n=Count('id'))
        )
        signup_map = {row['date_joined__date']: row['n'] for row in signups}
        sparkline = [
            {'date': (today - timedelta(days=i)).strftime('%Y-%m-%d'), 'count': signup_map.get(today - timedelta(days=i), 0)}
            for i in range(13, -1, -1)
        ]

        pending_manual_payments = (
            ExamOrder.objects.filter(status=ExamOrder.STATUS_AWAITING_VERIFICATION).count()
            if platform else 0
        )
        published_questions = (
            ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED).count()
            if platform
            else ExamQuestion.objects.filter(status=ExamQuestion.STATUS_PUBLISHED, paper__organization_id=org_id).count()
        )
        draft_questions = (
            ExamQuestion.objects.filter(status=ExamQuestion.STATUS_DRAFT).count()
            if platform
            else ExamQuestion.objects.filter(status=ExamQuestion.STATUS_DRAFT, paper__organization_id=org_id).count()
        )
        active_subscriptions = (
            ExamAccessGrant.objects.filter(revoked_at__isnull=True).count()
            if platform
            else ExamAccessGrant.objects.filter(revoked_at__isnull=True, user__organization_id=org_id).count()
        )

        return Response({
            'kpis': {
                'total_users': users.count(),
                'active_users': users.filter(status='active').count(),
                'roles': role_counts,
                'published_questions': published_questions,
                'draft_questions': draft_questions,
                'total_quizzes': quizzes.count(),
                'published_quizzes': quizzes.filter(is_published=True).count(),
                'exam_attempts': exam_attempts.count(),
                'quiz_attempts': quiz_attempts.count(),
                'active_subscriptions': active_subscriptions,
            },
            'growth': {
                'new_users_week': users.filter(date_joined__date__gte=week_ago).count(),
                'new_users_month': users.filter(date_joined__date__gte=month_ago).count(),
                'active_7': users.filter(last_login__date__gte=week_ago).count(),
                'active_30': users.filter(last_login__date__gte=month_ago).count(),
                'signups_sparkline': sparkline,
            },
            'moderation': {
                'pending_users': users.filter(status='pending').count(),
                'suspended_users': users.filter(status='suspended').count(),
                'pending_manual_payments': pending_manual_payments,
                'draft_questions': draft_questions,
            },
        })

    @action(detail=False, methods=['get'], permission_classes=[IsAdminOrAbove])
    def system_health(self, request):
        services = []
        db_ok = True
        try:
            from django.db import connection
            with connection.cursor() as cur:
                cur.execute('SELECT 1')
                cur.fetchone()
        except Exception:
            db_ok = False
        services.append({'key': 'database', 'label': 'Database', 'ok': db_ok})

        storage = {'key': 'storage', 'label': 'Storage', 'ok': True}
        try:
            from django.conf import settings
            path = getattr(settings, 'MEDIA_ROOT', None) or '.'
            usage = shutil.disk_usage(path)
            storage['used_bytes'] = usage.used
            storage['total_bytes'] = usage.total
            storage['ok'] = usage.free > 0
        except Exception:
            storage['ok'] = False
        services.append(storage)

        from django.utils.translation import gettext
        from apps.core import scanning
        scanner = scanning.scanner_status()
        if scanner['state'] != 'disabled':
            services.append({
                'key': 'scanner',
                'label': gettext('Virus scanner'),
                'ok': scanner['state'] in ('ok', 'stale_warning'),
            })

        return Response({
            'all_ok': all(s['ok'] for s in services),
            'services': services,
            'scanner': scanner,
            'checked_at': timezone.now(),
        })

    @action(detail=False, methods=['get'], permission_classes=[IsTeacherOrAbove])
    def institutional_decision_support(self, request):
        """Campus & cohort exam readiness analytics for PassMark Online organizations."""
        from apps.accounts import institution_access as ia
        from apps.accounts.models import Campus, CampusMembership
        from apps.exambank.models import ExamPracticeAttempt

        user = request.user
        org_id = getattr(user, 'organization_id', None)
        platform = ia.is_platform_staff(user)
        if not platform and not org_id:
            return Response({
                'campuses': [],
                'action_recommendations': [],
                'inter_school_group': None,
                'generated_at': timezone.now(),
            })

        campuses = Campus.objects.all() if platform else Campus.objects.filter(organization_id=org_id)
        campuses = list(campuses)
        campus_ids = [c.id for c in campuses]

        members = dict(
            CampusMembership.objects.filter(campus_id__in=campus_ids, user__is_active=True)
            .order_by().values_list('campus_id').annotate(n=Count('user_id', distinct=True))
        )
        averages = dict(
            ExamPracticeAttempt.objects
            .filter(student__campus_memberships__campus_id__in=campus_ids)
            .order_by().values_list('student__campus_memberships__campus_id')
            .annotate(a=Avg('percentage'))
        )

        campus_data = []
        for c in campuses:
            avg_score = round(float(averages.get(c.id) or 0), 1)
            campus_data.append({
                'id': str(c.id),
                'name': c.name,
                'code': c.code,
                'is_active': c.is_active,
                'students_count': members.get(c.id, 0),
                'exam_average': avg_score,
                'status': 'Optimal' if avg_score >= 60 else ('Review' if avg_score >= 45 else 'Needs Mock Drill'),
            })

        return Response({
            'campuses': campus_data,
            'action_recommendations': [],
            'inter_school_group': None,
            'generated_at': timezone.now(),
        })


class CanManagePlatformConfig(BasePermission):
    """Same rule as the /admin-tools/system-config/ page: platform-wide config
    is never editable by an institution's own admin."""

    def has_permission(self, request, view):
        return can_manage_platform_config(request.user)


class SystemConfigViewSet(viewsets.ModelViewSet):
    queryset = SystemConfig.objects.filter(is_active=True).exclude(key__startswith='security.').order_by('key')
    serializer_class = SystemConfigSerializer
    permission_classes = [IsAdminOrAbove, CanManagePlatformConfig]
    lookup_field = 'key'
    # Keys are dotted ('accessibility.default_font_size'); DRF's default
    # lookup regex excludes '.', which made every detail URL a 404.
    lookup_value_regex = r'[^/]+'

    # Privileged platform mutations go on the tamper-evident audit chain (CLAUDE.md §0.8).
    def perform_create(self, serializer):
        row = serializer.save()
        record_admin_action(self.request.user, 'SYSTEM_CONFIG_CREATE', 'system_config', row.key,
                            after={'value': row.value}, request=self.request)

    def perform_update(self, serializer):
        before = {'value': serializer.instance.value}
        row = serializer.save()
        record_admin_action(self.request.user, 'SYSTEM_CONFIG_UPDATE', 'system_config', row.key,
                            before=before, after={'value': row.value}, request=self.request)

    def perform_destroy(self, instance):
        key, before = instance.key, {'value': instance.value}
        instance.delete()
        record_admin_action(self.request.user, 'SYSTEM_CONFIG_DELETE', 'system_config', key,
                            before=before, request=self.request)
