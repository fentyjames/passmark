"""Home page usage statistics: students practising and exams/tests taken."""
import pytest
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from apps.core import usage_stats
from apps.exambank.models import ExamPracticeAttempt, ExamSession, ExamVisitor
from apps.quizzes.models import Quiz, QuizAttempt

from .exambank_helpers import user

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.delete(usage_stats.CACHE_KEY)
    yield
    cache.delete(usage_stats.CACHE_KEY)


@pytest.mark.parametrize('n,shown', [
    (0, '0'), (7, '7'), (999, '999'), (1000, '1k+'), (1250, '1.2k+'), (9999, '9.9k+'),
    (10_000, '10k+'), (10_999, '10k+'), (125_400, '125k+'), (1_000_000, '1M+'), (2_450_000, '2.4M+'),
])
def test_compact_count(n, shown):
    assert usage_stats.compact(n) == shown


def _session(u=None, visitor=None, status=ExamSession.STATUS_SUBMITTED):
    return ExamSession.objects.create(user=u, visitor=visitor, mode=ExamSession.MODE_EXAM, exam_type='WASSCE',
                                      subject='Mathematics', started_at=timezone.now(), status=status)


def test_counts_distinct_students_across_exams_practice_and_quizzes():
    a, b, c = user('a@x.test'), user('b@x.test'), user('c@x.test')
    _session(a)
    _session(a)                                   # same student twice: counted once
    _session(b, status=ExamSession.STATUS_ACTIVE)  # still sitting: a student, not yet a finished exam
    ExamPracticeAttempt.objects.create(student=a, client_id='p1', exam_type='WASSCE', subject='Maths',
                                       paper_seed='s')
    quiz = Quiz.objects.create(title='Q', exam_type='WASSCE', subject='Maths', is_active=True, is_published=True)
    QuizAttempt.objects.create(quiz=quiz, student=c, status=QuizAttempt.STATUS_COMPLETED)
    QuizAttempt.objects.create(quiz=quiz, student=c, status=QuizAttempt.STATUS_IN_PROGRESS, attempt_number=2)
    guest = ExamVisitor.objects.create(full_name='Guest', contact_kind=ExamVisitor.KIND_EMAIL,
                                       contact_hash='g' * 64, contact_masked='g***@x.test')
    _session(visitor=guest)
    stats = usage_stats.home_usage_stats()
    assert stats['students'] == 4          # a, b, c and one guest
    assert stats['tests_taken'] == 5       # 3 submitted sittings + 1 practice + 1 finished quiz
    assert stats['students_display'] == '4'


def test_stats_are_cached(django_assert_num_queries):
    usage_stats.home_usage_stats()
    with django_assert_num_queries(0):
        usage_stats.home_usage_stats()


def test_home_page_shows_the_numbers(monkeypatch):
    monkeypatch.setattr(usage_stats, 'home_usage_stats',
                        lambda: {'students': 12_345, 'tests_taken': 98_765,
                                 'students_display': '12k+', 'tests_taken_display': '98k+'})
    html = Client().get('/').content.decode()
    assert '12k+' in html and '98k+' in html
    assert 'Students Practising' in html and 'Exams &amp; Tests Taken' in html
