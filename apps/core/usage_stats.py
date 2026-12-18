"""Usage numbers for the public home page: how many students practise on
PassMark Online and how many exams and tests they have finished.

Counted live and cached for CACHE_SECONDS, so a busy landing page costs a
handful of queries every few minutes, not on every visit.

- students: distinct signed-in users with any exam sitting, practice attempt
  or quiz attempt, plus distinct free-trial guests (ExamVisitor) who sat one.
- tests_taken: submitted exam sittings + practice attempts + finished quizzes.
"""
from django.core.cache import cache

CACHE_KEY = 'home:usage_stats:v1'
CACHE_SECONDS = 600


def compact(n: int) -> str:
    """12345 -> '12k+', 1250 -> '1.2k+', 999 -> '999'. Always rounds down so
    the page never claims more than is true."""
    n = int(n or 0)
    for size, suffix in ((1_000_000, 'M'), (1_000, 'k')):
        if n >= size:
            whole = n // size
            if whole >= 10:
                return f'{whole}{suffix}+'
            tenth = (n * 10 // size) % 10
            return f'{whole}.{tenth}{suffix}+' if tenth else f'{whole}{suffix}+'
    return str(n)


def _count():
    from apps.exambank.models import ExamPracticeAttempt, ExamSession
    from apps.quizzes.models import QuizAttempt

    users = (ExamSession.objects.filter(user__isnull=False).order_by().values('user_id')
             .union(ExamPracticeAttempt.objects.order_by().values('student_id'),
                    QuizAttempt.objects.order_by().values('student_id')))
    guests = (ExamSession.objects.filter(user__isnull=True, visitor__isnull=False)
              .values('visitor_id').distinct())
    students = users.count() + guests.count()
    finished_quiz = (QuizAttempt.STATUS_COMPLETED, QuizAttempt.STATUS_GRADED)
    tests_taken = (ExamSession.objects.filter(status=ExamSession.STATUS_SUBMITTED).count()
                   + ExamPracticeAttempt.objects.count()
                   + QuizAttempt.objects.filter(status__in=finished_quiz).count())
    return students, tests_taken


def home_usage_stats() -> dict:
    stats = cache.get(CACHE_KEY)
    if stats is None:
        students, tests_taken = _count()
        stats = {'students': students, 'tests_taken': tests_taken,
                 'students_display': compact(students), 'tests_taken_display': compact(tests_taken)}
        cache.set(CACHE_KEY, stats, CACHE_SECONDS)
    return stats
