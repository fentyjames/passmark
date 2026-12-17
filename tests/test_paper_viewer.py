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


def stored_paper(*, organization=None, rights=True, ext='pdf'):
    p = ExamPaper.objects.create(organization=organization, exam_type='WASSCE', subject='Mathematics', year=2009,
                                 paper_label='Paper 1', rights_confirmed=rights, file_ext=ext, page_count=2)
    p.file.save(f'p.{ext}', ContentFile(make_pdf(['Question one text', 'Question two text'])), save=True)
    return p


@pytest.fixture
def people(db, exam_env):
    a = org('School A')
    return {'student': user('stu@passmark.test', organization=a, first_name='Ada', last_name='Bah'),
            'admin': user('adm@passmark.test', role='admin'),
            'org_a': a}


# ── Task 1: service ────────────────────────────────────────────────────

def test_student_sees_rights_confirmed_paper(people):
    p = stored_paper()
    assert paper_viewer.get_viewable(people['student'], p.pk) == p


def test_unconfirmed_rights_hidden_from_student(people):
    p = stored_paper(rights=False)
    assert paper_viewer.get_viewable(people['student'], p.pk) is None
    assert paper_viewer.get_viewable(people['admin'], p.pk) == p


def test_other_org_hidden(people):
    p = stored_paper(organization=org('School B'))
    assert paper_viewer.get_viewable(people['student'], p.pk) is None


def test_own_org_visible(people):
    p = stored_paper(organization=people['org_a'])
    assert paper_viewer.get_viewable(people['student'], p.pk) == p


def test_missing_file_not_viewable(people):
    p = stored_paper()
    p.file.storage.delete(p.file.name)
    assert paper_viewer.get_viewable(people['student'], p.pk) is None


def test_docx_not_viewable(people):
    p = stored_paper(ext='docx')
    assert paper_viewer.get_viewable(people['student'], p.pk) is None


def test_viewable_ids_filters(people):
    good, bad = stored_paper(), stored_paper(rights=False)
    assert paper_viewer.viewable_ids(people['student'], [str(good.pk), str(bad.pk)]) == {str(good.pk)}


def test_meta_can_download(people):
    p = stored_paper()
    m = paper_viewer.meta(people['student'], p)
    assert m['can_download'] is False and m['page_count'] == 2 and m['year'] == 2009
    assert paper_viewer.meta(people['admin'], p)['can_download'] is True


def test_watermark_changes_pixels(people):
    p = stored_paper()
    png = paper_viewer.watermarked_page(people['student'], p, 1)
    assert png and png.startswith(b'\x89PNG')
    assert png != page_render.render_page(p, 1)


def test_watermark_text_has_identity(people):
    text = paper_viewer.watermark_text(people['student'], timezone.now())
    assert 'stu@passmark.test' in text and 'Ada Bah' in text and 'UTC' in text
