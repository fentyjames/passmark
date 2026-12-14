"""Exam bank: document extraction, parsing, categorisation, duplicate detection."""
import pytest

from apps.exambank.models import ExamPaper, ExamQuestion
from apps.exambank.services import categorize as cat
from apps.exambank.services import dedupe, extraction, pipeline
from apps.exambank.services.parser import parse_answer_key, parse_paper

from .exambank_helpers import (SAMPLE_PAGE_1, SAMPLE_PAGE_2, bank_question, exam_env, make_blank_pdf,  # noqa: F401
                               make_docx, make_pdf, make_png, org, user)


# ── Parser ─────────────────────────────────────────────────────────────

def test_parser_reads_numbered_items_option_styles_and_answer_key():
    r = parse_paper([SAMPLE_PAGE_1, SAMPLE_PAGE_2])
    qs = r['questions']
    assert [q.number for q in qs] == [1, 2, 3, 4]
    assert qs[0].stem == 'Simplify 2x + 3x.'
    assert [o['text'] for o in qs[0].options] == ['5x', '6x', '5x²', 'x']        # inline A. B. C. D.
    assert [o['text'] for o in qs[1].options] == ['2', '-2', '4', '0']           # (A) one per line
    assert qs[2].stem == 'Which of these is a prime number?'                     # options inside the stem line
    assert [o['is_correct'] for o in qs[2].options] == [False, False, True, False]
    assert qs[3].page == 2 and qs[3].answer_letter == 'B'
    assert 'Answer all questions' in qs[0].instructions
    assert r['answer_key'] == {1: 'A', 2: 'A', 3: 'C', 4: 'B'}


def test_parser_inline_answer_line_and_structured_subparts():
    text = ("1. Name the gas plants take in.\nA. Oxygen\nB. Carbon dioxide\nC. Nitrogen\nAnswer: B\n"
            "2. (a) Define photosynthesis.\n(b) State two conditions needed for it.\n")
    qs = parse_paper([text])['questions']
    assert qs[0].answer_letter == 'B' and qs[0].options[1]['is_correct']
    assert qs[1].options == [] and '(b) State two conditions' in qs[1].stem


def test_parser_never_guesses_an_answer():
    qs = parse_paper(['1. Pick one.\nA. x\nB. y\n'])['questions']
    assert not any(o['is_correct'] for o in qs[0].options)


def test_watermark_url_lines_do_not_count_as_page_text():
    page = 'https://www.myschoolgist.com\nwww.myschoolgist.com\n'
    assert extraction.strip_url_lines(page).strip() == ''
    kept = '1. Which word has the same vowel as seat?\nA. sit B. key\nwww.myschoolgist.com'
    assert extraction.strip_url_lines(kept) == '1. Which word has the same vowel as seat?\nA. sit B. key'


def test_answer_key_formats():
    assert parse_answer_key('1. C 2) a 3-B 4 – D 5:E') == {1: 'C', 2: 'A', 3: 'B', 4: 'D', 5: 'E'}


def test_numbers_inside_text_do_not_start_questions():
    qs = parse_paper(['1. A car travels\n60 km in 2 hours. Find its speed.\nA. 30 km/h\nB. 120 km/h\n'
                      '2010. is not a question number\n'])['questions']
    assert len(qs) == 1 and '60 km in 2 hours' in qs[0].stem


# ── Categorisation ─────────────────────────────────────────────────────

def test_paper_meta_detects_exam_subject_and_year():
    meta = cat.detect_paper_meta(SAMPLE_PAGE_1, 'paper.pdf')
    assert meta['exam_type'] == 'WASSCE' and meta['subject'] == 'Mathematics' and meta['year'] == 2019
    meta = cat.detect_paper_meta('BASIC EDUCATION CERTIFICATE EXAMINATION 2015\nINTEGRATED SCIENCE', '')
    assert meta['exam_type'] == 'BECE' and meta['subject'] == 'Integrated Science' and meta['year'] == 2015
    assert cat.detect_paper_meta('NPSE 2021 Quantitative Aptitude', '')['exam_type'] == 'NPSE'


@pytest.mark.parametrize('stem,subject,topic', [
    ('A fair die is rolled. What is the probability of a six?', 'Mathematics', 'Statistics and Probability'),
    ('Evaluate log₁₀ 1000.', 'Mathematics', 'Indices and Logarithms'),
    ('Which organelle is the site of aerobic respiration in the cell?', 'Biology', 'Cell Biology'),
    ('What is the pH of a neutral solution at 25 °C?', 'Chemistry', 'Acids, Bases and Salts'),
    ('Choose the word nearest in meaning to the underlined word.', 'English Language', 'Lexis and Structure'),
    ('Calculate the current through a 6 ohm resistor connected to 12 V.', 'Physics', 'Current Electricity'),
])
def test_topic_categorisation(stem, subject, topic):
    assert cat.categorize(stem, [], subject)['topic'] == topic


def test_unknown_topic_is_left_blank_for_the_reviewer():
    assert cat.categorize('Write your name clearly.', [], 'Mathematics') == \
        {'topic': '', 'subtopic': '', 'confidence': 0.0}


def test_subtopic_and_question_type_detection():
    g = cat.categorize('Solve the simultaneous equations x + y = 5 and x - y = 1.', [], 'Mathematics')
    assert g['topic'] == 'Algebraic Processes' and g['subtopic'] == 'Simultaneous Equations'
    assert cat.detect_question_type('x', [{'text': 'True'}, {'text': 'False'}]) == 'true_false'
    assert cat.detect_question_type('(a) Explain osmosis. (b) Give an example.', []) == 'structured'
    assert cat.detect_question_type('Name the capital of Sierra Leone.', []) == 'short_answer'
    assert cat.canonical_subject('maths') == 'Mathematics'


# ── Duplicate detection ────────────────────────────────────────────────

def test_content_hash_ignores_numbering_case_spacing_and_option_order():
    a = dedupe.content_hash('1. Simplify  2x + 3x.', [{'text': 'A. 5x'}, {'text': 'B. 6x'}])
    b = dedupe.content_hash('simplify 2x + 3x', [{'text': '6x'}, {'text': '5x'}])
    c = dedupe.content_hash('Simplify 2x + 4x.', [{'text': '5x'}, {'text': '6x'}])
    assert a == b != c


@pytest.mark.django_db
def test_add_question_skips_exact_and_flags_near_duplicates():
    school = org()
    first = pipeline.add_question(organization=None, exam_type='WASSCE', subject='Biology',
                                  stem='Which blood vessel carries blood away from the heart?',
                                  options=[{'text': 'Artery', 'is_correct': True}, {'text': 'Vein'}])
    assert first['status'] == 'created'
    # Same question filed by a school: still a duplicate of the national item.
    again = pipeline.add_question(organization=school, exam_type='WASSCE', subject='Biology',
                                  stem='which blood vessel carries blood away from the heart',
                                  options=[{'text': 'Vein'}, {'text': 'Artery', 'is_correct': True}])
    assert again['status'] == 'duplicate' and again['duplicate_of'] == first['question']
    near = pipeline.add_question(organization=school, exam_type='WASSCE', subject='Biology',
                                 stem='Which blood vessel carries the blood away from the heart?',
                                 options=[{'text': 'Artery', 'is_correct': True}, {'text': 'Capillary'}])
    assert near['status'] == 'created' and near['question'].duplicate_of == first['question']
    other = pipeline.add_question(organization=school, exam_type='WASSCE', subject='Biology',
                                  stem='Name the organ that pumps blood around the body.',
                                  options=[{'text': 'Heart', 'is_correct': True}, {'text': 'Lung'}])
    assert other['question'].duplicate_of is None


@pytest.mark.django_db
def test_other_schools_rows_are_not_duplicates():
    a, b = org('School A'), org('School B')
    bank_question('Shared stem about indices', organization=a)
    r = pipeline.add_question(organization=b, exam_type='WASSCE', subject='Mathematics',
                              stem='Shared stem about indices',
                              options=[{'text': 'Shared stem about indices right', 'is_correct': True},
                                       {'text': 'Shared stem about indices wrong 1'},
                                       {'text': 'Shared stem about indices wrong 2'},
                                       {'text': 'Shared stem about indices wrong 3'}])
    assert r['status'] == 'created'


# ── Extraction + pipeline ──────────────────────────────────────────────

def _paper(fileobj_bytes, name, organization=None, uploader=None, **meta):
    import io
    return pipeline.create_paper(fileobj=io.BytesIO(fileobj_bytes), filename=name, user=uploader,
                                 organization=organization, meta=meta)


@pytest.mark.django_db
def test_pdf_upload_is_extracted_into_draft_questions_with_year_and_source(exam_env):
    paper = _paper(make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2], with_image=True), '2019_maths.pdf',
                   paper_label='Paper 1', source_attribution='WAEC')
    assert paper.status == ExamPaper.STATUS_QUEUED and paper.file_sha256
    pipeline.process_paper(paper)
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED, paper.error_code
    assert (paper.exam_type, paper.subject, paper.year) == ('WASSCE', 'Mathematics', 2019)
    assert paper.page_count == 2 and paper.stats['created'] == 4 and paper.stats['without_answer'] == 0
    assert paper.assets.count() == 2           # one diagram per page
    qs = list(ExamQuestion.objects.filter(paper=paper).order_by('question_number'))
    assert all(q.status == ExamQuestion.STATUS_DRAFT and q.origin == ExamQuestion.ORIGIN_PAST for q in qs)
    assert all(q.year == 2019 and q.source_label == 'WASSCE 2019 Paper 1' for q in qs)
    assert qs[3].options[1]['is_correct'] and qs[3].topic == 'Statistics and Probability'


@pytest.mark.django_db
def test_reprocessing_the_same_paper_creates_no_duplicates(exam_env):
    paper = _paper(make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2]), 'p.pdf')
    pipeline.process_paper(paper)
    paper.status = ExamPaper.STATUS_QUEUED
    pipeline.process_paper(paper)
    paper.refresh_from_db()
    assert paper.stats['created'] == 0 and paper.stats['duplicates'] == 4
    assert ExamQuestion.objects.count() == 4


@pytest.mark.django_db
def test_docx_extraction(exam_env):
    data = make_docx(['BECE 2018 INTEGRATED SCIENCE', 'Answer all questions.',
                      '1. Which of these is a magnet attracted to?', 'A. Iron', 'B. Wood', 'C. Glass',
                      '2. The process of separating a solid from a liquid using filter paper is',
                      'A. filtration B. distillation C. evaporation', 'ANSWERS', '1. A 2. A 3. B'],
                     page_break_after=5)
    paper = _paper(data, 'science.docx')
    pipeline.process_paper(paper)
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED and paper.page_count == 2
    assert (paper.exam_type, paper.subject, paper.year) == ('BECE', 'Integrated Science', 2018)
    topics = dict(ExamQuestion.objects.filter(paper=paper).values_list('question_number', 'topic'))
    assert topics == {1: 'Magnetism', 2: 'Separation of Mixtures'}


@pytest.mark.django_db
def test_scanned_pdf_without_ocr_needs_text_then_reparse(exam_env, monkeypatch):
    monkeypatch.setattr(extraction, 'tesseract_path', lambda: None)
    paper = _paper(make_blank_pdf(), 'scan.pdf', exam_type='WASSCE', subject='Mathematics', year=2017)
    pipeline.process_paper(paper)
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_NEEDS_OCR and paper.stats['needs_ocr_pages'] == [1]
    pipeline.reparse_paper(paper, SAMPLE_PAGE_1 + '\f' + SAMPLE_PAGE_2)
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED and paper.stats['created'] == 4
    assert set(ExamQuestion.objects.values_list('year', flat=True)) == {2017}


@pytest.mark.django_db
def test_image_upload_uses_ocr_when_available(exam_env, monkeypatch):
    monkeypatch.setattr(extraction, 'ocr_image_bytes', lambda data: SAMPLE_PAGE_1)
    paper = _paper(make_png(), 'photo.png')
    pipeline.process_paper(paper)
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED and paper.stats['ocr_pages'] == [1]
    assert paper.stats['created'] == 3


@pytest.mark.django_db
def test_paper_without_exam_or_subject_waits_for_the_reviewer(exam_env):
    paper = _paper(make_pdf(['1. Pick one.\nA. x\nB. y\n']), 'unknown.pdf')
    pipeline.process_paper(paper)
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED and set(paper.stats['missing']) == {'exam_type', 'subject'}
    assert not ExamQuestion.objects.exists()


@pytest.mark.django_db
def test_intake_refusals(exam_env):
    from apps.core.scanning import eicar_bytes
    with pytest.raises(pipeline.IntakeError) as e:
        _paper(b'not a pdf at all', 'fake.pdf')
    assert e.value.code == 'content_mismatch'
    with pytest.raises(pipeline.IntakeError) as e:
        _paper(b'%PDF-1.4\n' + eicar_bytes(), 'virus.pdf')
    assert e.value.code == 'infected'
    with pytest.raises(pipeline.IntakeError) as e:
        _paper(b'MZ...', 'tool.exe')
    assert e.value.code == 'unsupported_type'
    data = make_pdf([SAMPLE_PAGE_1])
    _paper(data, 'a.pdf')
    with pytest.raises(pipeline.IntakeError) as e:
        _paper(data, 'b.pdf')
    assert e.value.code == 'duplicate_paper' and e.value.paper is not None
    _paper(data, 'c.pdf', organization=org())     # another scope may hold the same file
    exam_env.UPLOAD_SCAN_TEST_OUTAGE = True
    with pytest.raises(pipeline.IntakeError) as e:
        _paper(make_pdf(['other']), 'd.pdf')
    assert e.value.code == 'scanner_unavailable'


@pytest.mark.django_db
def test_corrupt_pdf_fails_with_a_code(exam_env):
    paper = _paper(b'%PDF-1.4 garbage that is not a pdf', 'broken.pdf')
    pipeline.process_paper(paper)
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_FAILED and paper.error_code == 'unreadable_pdf'


def test_uploaded_paper_is_not_under_media_root(settings, tmp_path):
    from apps.exambank.storage import private_exam_storage
    settings.EXAMBANK_PRIVATE_ROOT = str(tmp_path / 'priv')
    assert not private_exam_storage.location.startswith(str(settings.MEDIA_ROOT))


@pytest.mark.django_db
def test_background_task_dispatch_falls_back_inline(exam_env, monkeypatch):
    from apps.exambank import tasks
    paper = _paper(make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2]), 'bg.pdf')

    def broken(*a, **k):
        raise ConnectionError('no broker')
    monkeypatch.setattr(tasks.process_exam_paper_task, 'delay', broken)
    assert tasks.dispatch_processing(paper) == 'inline'
    paper.refresh_from_db()
    assert paper.status == ExamPaper.STATUS_EXTRACTED
    exam_env.EXAMBANK_INLINE_FALLBACK = False
    paper2 = _paper(make_pdf(['x' * 50]), 'bg2.pdf')
    assert tasks.dispatch_processing(paper2) == 'pending'
    paper2.refresh_from_db()
    assert paper2.status == ExamPaper.STATUS_QUEUED
    # The task itself processes a queued paper.
    tasks.process_exam_paper_task(str(paper2.pk))
    paper2.refresh_from_db()
    assert paper2.status != ExamPaper.STATUS_QUEUED


def test_storage_file_field_uses_private_storage():
    from apps.exambank.storage import private_exam_storage
    assert ExamPaper._meta.get_field('file').storage is private_exam_storage
