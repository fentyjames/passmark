"""Front end of the view-only original paper (templates/partials/paper_view.html,
static/js/paper_view.js) and where its links appear."""
from pathlib import Path

import pytest
from django.core.files.base import ContentFile

from apps.exambank.models import ExamAttemptItem, ExamPaper, ExamPracticeAttempt
from apps.exambank.services import reports

from .exambank_helpers import bank_question, exam_env, make_pdf, user  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def test_base_loads_paper_view_before_alpine():
    base = read('templates/base.html')
    assert 'partials/paper_view.html' in base
    assert -1 < base.index('/static/js/paper_view.js') < base.index('/static/vendor/alpinejs-')


def test_runner_has_view_paper_link():
    runner = read('templates/exams/_exam_runner.html')
    assert 'data-paper-view' in runner and 'it.paper_id' in runner


def test_heading_and_results_header_show_year():
    runner = read('templates/exams/_exam_runner.html')
    lines = runner.splitlines()
    assert 'st.year_label' in lines[9]                      # sitting heading
    year_span = next(line for line in lines if 'data-result-year' in line)
    assert 'st.year_label' in year_span                     # results card: WASSCE • Mathematics 2009


def test_viewer_blocks_print():
    partial = read('templates/partials/paper_view.html')
    assert '@media print' in partial and 'paper-view--blocked' in partial


def test_viewer_no_raw_file_url():
    js = read('static/js/paper_view.js')
    assert js.count('/file/') == 1 and js.count('download=1') == 1
    i = js.index('/file/')
    assert 'can_download' in js[max(0, i - 120):i]


def test_viewer_uses_tokens_only():
    partial = read('templates/partials/paper_view.html')
    style = partial[partial.index('<style>'):partial.index('</style>')]
    assert '#' not in style.replace('#paperview', '').replace('#pv-', '')
    assert 'rgba(' not in style


@pytest.mark.django_db
def test_attempt_items_paper_id(exam_env):
    p = ExamPaper.objects.create(exam_type='WASSCE', subject='Mathematics', year=2009, rights_confirmed=True,
                                 file_ext='pdf', page_count=1)
    p.file.save('p.pdf', ContentFile(make_pdf(['x'])), save=True)
    hidden = ExamPaper.objects.create(exam_type='WASSCE', subject='Mathematics', year=2010, file_ext='pdf')
    hidden.file.save('h.pdf', ContentFile(make_pdf(['y'])), save=True)
    q1, q2 = bank_question('Q one', year=2009), bank_question('Q two', year=2010)
    q1.paper, q2.paper = p, hidden
    q1.save(update_fields=['paper']); q2.save(update_fields=['paper'])
    s = user('rep@passmark.test')
    a = ExamPracticeAttempt.objects.create(student=s, client_id='c1', exam_type='WASSCE', subject='Mathematics',
                                           paper_seed='x', total=2)
    for q in (q1, q2):
        ExamAttemptItem.objects.create(attempt=a, question=q, topic='T')
    rows = reports.attempt_items(a)
    assert rows[0]['paper_id'] == str(p.pk) and rows[0]['year'] == 2009
    assert rows[1]['paper_id'] is None
    # A parent/other viewer who cannot open the paper gets no link.
    parent = user('par@passmark.test', role='parent')
    assert reports.attempt_items(a, viewer=parent)[0]['paper_id'] is None


def test_viewer_note_and_download_label():
    partial = read('templates/partials/paper_view.html')
    js = read('static/js/paper_view.js')
    assert 'Download PDF' not in partial and 'Download original' in partial
    assert 'data-pv-note' in partial and 'data-pv-staff-note' in partial
    assert 'meta.can_download' in js and '[data-pv-note]' in js


def test_viewer_shows_blur_hint_and_retries_pages():
    partial = read('templates/partials/paper_view.html')
    js = read('static/js/paper_view.js')
    assert 'pv-blurmsg' in partial and "t('Blurred')" in js
    assert 'onerror' in js and "t('Retry')" in js and 'data-t-retry' in partial


def test_question_prefix_translatable():
    runner = read('templates/exams/_exam_runner.html')
    report = read('templates/exams/attempt_report.html')
    scripts = read('templates/exams/_exam_scripts.html')
    assert "'Q' + it.number" not in runner and 'T.questionShort' in runner
    assert 'questionShort' in scripts
    assert ' · Q{{ r.question_number }}' not in report and 'blocktrans' in report
