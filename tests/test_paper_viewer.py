"""View-only original papers for students (services/paper_viewer.py and the
paper-view endpoints). Students get watermarked page images, never the file;
staff may download through the existing papers/<id>/file/ endpoint."""
import pytest
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.utils import timezone

from apps.exambank.models import ExamPaper
from apps.exambank.services import page_render, paper_viewer

from .exambank_helpers import exam_env, make_pdf, org, user  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


def sat(student, paper):
    """The student finished a sitting with a question from `paper`."""
    from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt

    from .exambank_helpers import bank_question
    q = bank_question(f'From {paper.pk}', organization=paper.organization, year=paper.year)
    q.paper = paper
    q.save(update_fields=['paper'])
    a = ExamPracticeAttempt.objects.create(student=student, client_id=f'c-{paper.pk}', exam_type='WASSCE',
                                           subject='Mathematics', paper_seed='s', total=1)
    ExamAttemptItem.objects.create(attempt=a, question=q, topic='T')


def stored_paper(*, organization=None, rights=True, ext='pdf', sat_by=None):
    p = ExamPaper.objects.create(organization=organization, exam_type='WASSCE', subject='Mathematics', year=2009,
                                 paper_label='Paper 1', rights_confirmed=rights, file_ext=ext, page_count=2)
    p.file.save(f'p.{ext}', ContentFile(make_pdf(['Question one text', 'Question two text'])), save=True)
    if sat_by is not None:
        sat(sat_by, p)
    return p


@pytest.fixture
def people(db, exam_env):
    a = org('School A')
    return {'student': user('stu@passmark.test', organization=a, first_name='Ada', last_name='Bah'),
            'admin': user('adm@passmark.test', role='admin'),
            'org_a': a}


# ── Task 1: service ────────────────────────────────────────────────────

def test_student_sees_rights_confirmed_paper(people):
    p = stored_paper(sat_by=people['student'])
    assert paper_viewer.get_viewable(people['student'], p.pk) == p


def test_unconfirmed_rights_hidden_from_student(people):
    p = stored_paper(rights=False, sat_by=people['student'])
    assert paper_viewer.get_viewable(people['student'], p.pk) is None
    assert paper_viewer.get_viewable(people['admin'], p.pk) == p


def test_other_org_hidden(people):
    p = stored_paper(organization=org('School B'), sat_by=people['student'])
    assert paper_viewer.get_viewable(people['student'], p.pk) is None


def test_own_org_visible(people):
    p = stored_paper(organization=people['org_a'], sat_by=people['student'])
    assert paper_viewer.get_viewable(people['student'], p.pk) == p


def test_missing_file_not_viewable(people):
    p = stored_paper(sat_by=people['student'])
    p.file.storage.delete(p.file.name)
    assert paper_viewer.get_viewable(people['student'], p.pk) is None


def test_docx_not_viewable(people):
    p = stored_paper(ext='docx', sat_by=people['student'])
    assert paper_viewer.get_viewable(people['student'], p.pk) is None


def test_viewable_ids_filters(people):
    good, bad = stored_paper(sat_by=people['student']), stored_paper(rights=False, sat_by=people['student'])
    assert paper_viewer.viewable_ids(people['student'], [str(good.pk), str(bad.pk)]) == {str(good.pk)}


def test_meta_can_download(people):
    p = stored_paper(sat_by=people['student'])
    m = paper_viewer.meta(people['student'], p)
    assert m['can_download'] is False and m['page_count'] == 2 and m['year'] == 2009
    assert paper_viewer.meta(people['admin'], p)['can_download'] is True


def test_watermark_changes_pixels(people):
    p = stored_paper(sat_by=people['student'])
    png = paper_viewer.watermarked_page(people['student'], p, 1)
    assert png and png.startswith(b'\x89PNG')
    assert png != page_render.render_page(p, 1)


def test_watermark_text_has_identity(people):
    text = paper_viewer.watermark_text(people['student'], timezone.now())
    assert 'stu@passmark.test' in text and 'Ada Bah' in text and 'UTC' in text


# ── Task 2: endpoints ──────────────────────────────────────────────────

API = '/api/v1/exam-bank/'


def client_for(u):
    from rest_framework.test import APIClient
    c = APIClient()
    if u is not None:
        c.force_authenticate(u)
    return c


def test_meta_endpoint_student(people):
    p = stored_paper(sat_by=people['student'])
    r = client_for(people['student']).get(f'{API}paper-view/{p.pk}/')
    assert r.status_code == 200
    assert r.json()['can_download'] is False and r.json()['page_count'] == 2


def test_page_endpoint_png_no_store(people):
    p = stored_paper(sat_by=people['student'])
    r = client_for(people['student']).get(f'{API}paper-view/{p.pk}/page/1/')
    assert r.status_code == 200
    assert r['Content-Type'] == 'image/png'
    assert 'no-store' in r['Cache-Control']
    assert r['Content-Disposition'].startswith('inline')
    assert r['X-Content-Type-Options'] == 'nosniff'


def test_page_out_of_range_404(people):
    p = stored_paper(sat_by=people['student'])
    c = client_for(people['student'])
    assert c.get(f'{API}paper-view/{p.pk}/page/0/').status_code == 404
    assert c.get(f'{API}paper-view/{p.pk}/page/3/').status_code == 404


def test_other_org_paper_404(people):
    p = stored_paper(organization=org('School B'), sat_by=people['student'])
    c = client_for(people['student'])
    assert c.get(f'{API}paper-view/{p.pk}/').status_code == 404
    assert c.get(f'{API}paper-view/{p.pk}/page/1/').status_code == 404


def test_rights_revoked_404(people):
    p = stored_paper(sat_by=people['student'])
    c = client_for(people['student'])
    assert c.get(f'{API}paper-view/{p.pk}/page/1/').status_code == 200
    ExamPaper.objects.filter(pk=p.pk).update(rights_confirmed=False)
    assert c.get(f'{API}paper-view/{p.pk}/page/1/').status_code == 404


def test_malformed_id_404(people):
    assert client_for(people['student']).get(f'{API}paper-view/not-a-uuid/').status_code == 404


def test_student_cannot_fetch_original_file(people):
    p = stored_paper(sat_by=people['student'])
    assert client_for(people['student']).get(f'{API}papers/{p.pk}/file/').status_code == 403


def test_anonymous_refused(people):
    p = stored_paper(sat_by=people['student'])
    assert client_for(None).get(f'{API}paper-view/{p.pk}/').status_code in (401, 403)


def test_paper_view_throttle_registered():
    from pathlib import Path

    from apps.exambank import views
    from utils.throttling import PaperViewThrottle
    assert PaperViewThrottle in views.paper_view_meta.cls.throttle_classes
    assert PaperViewThrottle in views.paper_view_page.cls.throttle_classes
    # development.py empties DEFAULT_THROTTLE_RATES in place, so read the source.
    src = (Path(__file__).resolve().parents[1] / 'config' / 'settings' / 'base.py').read_text(encoding='utf-8')
    assert "'paper_view': '60/min'" in src


# ── Review fix: only papers the student has sat, never during a timed exam ──

def test_paper_not_sat_hidden_from_student(people):
    p = stored_paper()
    assert paper_viewer.get_viewable(people['student'], p.pk) is None
    assert client_for(people['student']).get(f'{API}paper-view/{p.pk}/').status_code == 404
    assert paper_viewer.get_viewable(people['admin'], p.pk) == p


def test_hidden_during_active_timed_exam(people):
    from datetime import timedelta

    from apps.exambank.models import ExamSession
    p = stored_paper(sat_by=people['student'])
    now = timezone.now()
    ExamSession.objects.create(user=people['student'], mode=ExamSession.MODE_EXAM, exam_type='WASSCE',
                               subject='Mathematics', started_at=now, deadline_at=now + timedelta(minutes=30),
                               status=ExamSession.STATUS_ACTIVE)
    assert paper_viewer.get_viewable(people['student'], p.pk) is None
    assert client_for(people['student']).get(f'{API}paper-view/{p.pk}/page/1/').status_code == 404
