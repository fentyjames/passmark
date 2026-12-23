"""The full-exam admin list and hall catalog must not query per exam or per paper."""
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.exambank.models import FullExam, FullExamPaper
from apps.exambank.services import full_exams

from .exambank_helpers import user
from .full_exam_helpers import biology_full_exam  # noqa: F401 (fixture)


def _copies(fe, n):
    """More exams on the same papers: only the number of rows changes."""
    for i in range(n):
        copy = FullExam.objects.create(exam_type=fe.exam_type, country=fe.country, subject=fe.subject, year=fe.year,
                                       sitting=fe.sitting, title=f'Copy {i}', is_published=True)
        for fp in fe.papers.all():
            FullExamPaper.objects.create(full_exam=copy, paper=fp.paper, position=fp.position, role=fp.role)


def _count(fn):
    with CaptureQueriesContext(connection, ) as ctx:
        out = fn()
    return len(ctx), out


@pytest.mark.django_db
def test_query_count_does_not_grow_with_the_list(biology_full_exam):  # noqa: F811
    c = APIClient()
    c.force_authenticate(user('boss@a.test', 'superadmin'))
    student = user('s@a.test', 'student')
    url = '/api/v1/exam-bank/full-exams/'

    def admin():
        r = c.get(url)
        assert r.status_code == 200, r.content
        return r.json()['results']

    admin()  # warm caches
    full_exams.catalog(student)
    admin_one, rows = _count(admin)
    hall_one, cards = _count(lambda: full_exams.catalog(student))
    _copies(biology_full_exam, 6)
    admin_many, many_rows = _count(admin)
    hall_many, many_cards = _count(lambda: full_exams.catalog(student))
    assert len(many_rows) == len(many_cards) == 7
    assert admin_many == admin_one, (admin_one, admin_many)
    assert hall_many == hall_one, (hall_one, hall_many)

    # Same answers as the one-exam path that loads nothing in advance.
    fresh = FullExam.objects.get(pk=biology_full_exam.pk)
    row = next(r for r in many_rows if r['id'] == str(fresh.pk))
    assert row['problem_count'] == len(full_exams.publish_problems(fresh))
    assert [p['max_marks'] for p in row['papers']] == [
        f'{full_exams.paper_max_marks(fp):.2f}' for fp in fresh.papers.order_by('position')]
    card = next(x for x in many_cards if x['id'] == str(fresh.pk))
    assert [p['minutes'] for p in card['papers']] == [60, 90, 60]
