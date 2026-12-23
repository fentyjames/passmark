"""A person's own copy of their data (GET /api/v1/users/my-data/, Settings).

Only the signed-in person's own rows. Left out on purpose: passwords, tokens
and keys, correct answers and marking schemes (they would leak the question
bank), and other people's details beyond the state of a family link.
"""
from django.utils import timezone


def _rows(qs, *fields):
    return list(qs.values(*fields))


def build(user) -> dict:
    from apps.billing.models import ExamOrder, RefundRequest
    from apps.exambank.models import (
        ExamAccessGrant, ExamAttemptItem, ExamPracticeAttempt, FullExamAttempt, ResultCertificate, ReviewCard,
        StudyPlan, WrittenAnswer,
    )
    from apps.notifications.models import Notification
    from apps.quizzes.models import QuizAttempt

    from .models import GuardianLink, LoginSession, User

    account = User.objects.filter(pk=user.pk).values(
        'id', 'email', 'username', 'first_name', 'last_name', 'certificate_name', 'phone', 'bio', 'address',
        'date_of_birth', 'class_level', 'national_id_number', 'guardian_phone', 'guardian_relationship',
        'preferred_contact', 'sms_notifications', 'role', 'status', 'organization__name', 'date_joined',
    ).get()
    meta = user.metadata or {}
    account['terms_version'] = meta.get('terms_version', '')
    account['terms_accepted_at'] = meta.get('terms_accepted_at', '')

    items = {}
    for row in ExamAttemptItem.objects.filter(attempt__student=user).order_by('attempt_id', 'position', 'id').values(
            'attempt_id', 'position', 'topic', 'question_text', 'chosen_answer', 'answered', 'is_correct'):
        items.setdefault(row.pop('attempt_id'), []).append(row)
    attempts = _rows(ExamPracticeAttempt.objects.filter(student=user), 'id', 'exam_type', 'subject', 'mode', 'total',
                     'answered', 'correct', 'percentage', 'grade', 'time_used_seconds', 'submitted_at')
    for a in attempts:
        a['answers'] = items.get(a['id'], [])

    links = [{'my_side': 'guardian' if g['guardian_id'] == user.pk else 'student',
              'relationship': g['relationship'], 'status': g['status'], 'created_at': g['created_at']}
             for g in (GuardianLink.objects.filter(guardian=user) | GuardianLink.objects.filter(student=user))
             .values('guardian_id', 'relationship', 'status', 'created_at')]

    return {
        'generated_at': timezone.now(),
        'account': account,
        'family_links': links,
        'social_sign_ins': _rows(user.social_identities.all(), 'provider', 'email', 'created_at'),
        'exam_attempts': attempts,
        'full_exams': _rows(FullExamAttempt.objects.filter(user=user), 'id', 'full_exam__title', 'status',
                            'started_at', 'finished_at', 'total_marks', 'max_marks', 'percentage', 'grade'),
        'written_answers': _rows(
            WrittenAnswer.objects.filter(session__user=user).order_by('saved_at', 'pk'),
            'session_id', 'question_number', 'part_label', 'text', 'saved_at', 'final_marks', 'marker_comment'),
        'quiz_attempts': _rows(QuizAttempt.objects.filter(student=user), 'id', 'quiz__title', 'status', 'score',
                               'max_score', 'percentage', 'started_at', 'submitted_at', 'feedback'),
        'certificates': _rows(ResultCertificate.objects.filter(student=user), 'code', 'candidate_name', 'exam_type',
                              'subject', 'percentage', 'grade', 'issued_at', 'revoked_at'),
        'study_plan': StudyPlan.objects.filter(user=user).values(
            'exam_type', 'exam_date', 'subjects', 'daily_goal', 'leaderboard_opt_in', 'leaderboard_name').first(),
        'review_cards': _rows(ReviewCard.objects.filter(user=user), 'exam_type', 'subject', 'topic', 'is_bookmarked',
                              'times_missed', 'times_correct', 'last_seen_at'),
        'access': _rows(ExamAccessGrant.objects.filter(user=user), 'source', 'attempts_allowed', 'attempts_used',
                        'starts_at', 'expires_at', 'revoked_at'),
        'orders': _rows(ExamOrder.objects.filter(user=user), 'reference', 'plan__name', 'amount', 'currency',
                        'gateway', 'status', 'payer_phone', 'payer_reference', 'paid_at', 'created_at'),
        'refund_requests': _rows(RefundRequest.objects.filter(order__user=user), 'order__reference', 'reason', 'note',
                                 'status', 'decision_note', 'created_at', 'decided_at'),
        'notifications': _rows(Notification.objects.filter(recipient=user), 'title', 'message', 'is_read',
                               'created_at'),
        'sign_ins': _rows(LoginSession.objects.filter(user=user), 'created_at', 'last_activity_at', 'ip_address',
                          'browser', 'os', 'device_type', 'geo_country', 'geo_city', 'status'),
    }
