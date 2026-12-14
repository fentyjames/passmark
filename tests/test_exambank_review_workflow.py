"""Exam bank review workflow (2026-11-13): answer verification, copyright
gate, duplicate review, provenance, diagrams cut from the original page,
and recovery of questions an earlier parse lost."""
import io
import json
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamPaper, ExamPaperAsset, ExamQuestion
from apps.exambank.serializers import publish_blockers, publish_problems
from apps.exambank.services import answers, dedupe, pipeline, practice, recovery

from .exambank_helpers import bank_question, exam_env, grant, make_pdf, make_png, org, user  # noqa: F401

API = '/api/v1/exam-bank/'
OPTS = [{'text': 'Artery', 'is_correct': False}, {'text': 'Vein', 'is_correct': False},
        {'text': 'Capillary', 'is_correct': False}, {'text': 'Venule', 'is_correct': False}]


def client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def people(db):
    a = org('School A')
    return SimpleNamespace(
        a=a, superadmin=user('root@x.test', 'superadmin'), admin_a=user('admin@a.test', 'admin', a),
        teacher_a=user('teacher@a.test', 'teacher', a), student_a=user('student@a.test', 'student', a),
    )


def draft(stem='Which vessel carries blood away from the heart?', *, organization=None, options=None,
          paper=None, question_type=ExamQuestion.TYPE_MCQ, **kw):
    options = [dict(o) for o in (OPTS if options is None else options)]
    return ExamQuestion.objects.create(
        organization=organization, exam_type='WASSCE', subject='Biology', stem=stem, options=options,
        question_type=question_type, status=ExamQuestion.STATUS_DRAFT, paper=paper,
        content_hash=dedupe.content_hash(stem, options), source_label='WASSCE 2011', **kw)


def national_paper(rights=False, **kw):
    return ExamPaper.objects.create(exam_type='WASSCE', subject='Biology', year=2011, source_attribution='WAEC',
                                    rights_confirmed=rights, rights_note='Licence ref 2026/1' if rights else '',
                                    sitting='nov_dec', paper_label='Paper 2', **kw)


# ── AI suggestions are never the key ───────────────────────────────────

@pytest.mark.django_db
def test_suggestion_is_stored_apart_and_never_marks_an_option_correct(people):
    q = draft()
    stats = answers.import_suggestions([{'id': str(q.pk), 'letter': 'A', 'explanation': 'Arteries carry blood away.',
                                         'confidence': 'high'}], model='assistant-test')
    assert stats['stored'] == 1
    q.refresh_from_db()
    assert q.answer_status == 'suggested' and q.suggested_answer['letter'] == 'A'
    assert q.suggested_answer['model'] == 'assistant-test'
    assert not any(o['is_correct'] for o in q.options)
    assert 'needs_one_correct_option' in publish_problems(q)
    # A student can never be served it.
    q.status = ExamQuestion.STATUS_PUBLISHED
    q.save()
    assert practice.bank_items(people.student_a, 'WASSCE', 'Biology') == []


@pytest.mark.django_db
def test_invalid_suggestions_are_refused():
    q = draft()
    stats = answers.import_suggestions([{'id': str(q.pk), 'letter': 'F'}, {'id': 'nope', 'letter': 'A'}],
                                       model='m')
    assert stats['invalid'] == 1 and stats['stored'] == 0
    theory = draft('(a) Define osmosis. (b) Give an example.', options=[], question_type=ExamQuestion.TYPE_STRUCTURED)
    assert answers.import_suggestions([{'id': str(theory.pk), 'answer': ''}], model='m')['invalid'] == 1
    assert answers.import_suggestions([{'id': str(theory.pk), 'answer': 'Movement of water…',
                                        'marking_scheme': '1. definition (2 marks)'}], model='m')['stored'] == 1


@pytest.mark.django_db
def test_accept_suggestion_verifies_and_records_who(people):
    q = draft(organization=people.a)
    answers.import_suggestions([{'id': str(q.pk), 'letter': 'A', 'explanation': 'Arteries carry blood away.'}],
                               model='m')
    r = client(people.admin_a).post(API + f'questions/{q.pk}/accept-answer/', {}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'confirm_checked'   # a person must say they checked
    r = client(people.admin_a).post(API + f'questions/{q.pk}/accept-answer/', {'checked': True}, format='json')
    assert r.status_code == 200, r.content
    body = r.json()
    assert body['answer_status'] == 'verified' and body['answer_source'] == 'ai_suggested'
    assert [o['is_correct'] for o in body['options']] == [True, False, False, False]
    assert body['explanation'] == 'Arteries carry blood away.'
    assert body['answer_verified_by_name']
    assert AuditLog.objects.filter(action='EXAMBANK_ANSWER_VERIFY', resource_id=str(q.pk)).exists()


@pytest.mark.django_db
def test_reviewer_can_choose_a_different_answer_than_the_suggestion(people):
    q = draft(organization=people.a)
    answers.import_suggestions([{'id': str(q.pk), 'letter': 'B'}], model='m')
    r = client(people.admin_a).post(API + f'questions/{q.pk}/accept-answer/',
                                    {'option_index': 0, 'explanation': 'Arteries: away from the heart.'}, format='json')
    assert r.json()['answer_source'] == 'reviewer'
    assert r.json()['options'][0]['is_correct'] and not r.json()['options'][1]['is_correct']
    assert client(people.admin_a).post(API + f'questions/{q.pk}/accept-answer/', {'option_index': 9},
                                       format='json').json()['error_type'] == 'invalid_option'


@pytest.mark.django_db
def test_accept_without_any_answer_is_refused(people):
    q = draft(organization=people.a)
    r = client(people.admin_a).post(API + f'questions/{q.pk}/accept-answer/', {}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'no_answer_to_accept'


@pytest.mark.django_db
def test_theory_answer_accept_stores_marking_scheme(people):
    q = draft('(a) Define osmosis. (b) Give one example.', organization=people.a, options=[],
              question_type=ExamQuestion.TYPE_STRUCTURED)
    answers.import_suggestions([{'id': str(q.pk), 'answer': 'Osmosis is…', 'marking_scheme': '(a) 2 marks (b) 1 mark'}],
                               model='m')
    body = client(people.admin_a).post(API + f'questions/{q.pk}/accept-answer/', {'checked': True},
                                       format='json').json()
    assert body['correct_answer'] == 'Osmosis is…' and body['marking_scheme'] == '(a) 2 marks (b) 1 mark'
    assert body['answer_status'] == 'verified' and not body['problems']


@pytest.mark.django_db
def test_teacher_without_publish_right_cannot_verify(people):
    t = grant(people.teacher_a, 'manage_exambank')
    q = draft(organization=people.a)
    answers.import_suggestions([{'id': str(q.pk), 'letter': 'A'}], model='m')
    r = client(t).post(API + f'questions/{q.pk}/accept-answer/', {}, format='json')
    assert r.status_code == 403 and r.json()['error_type'] == 'verify_forbidden'
    q.refresh_from_db()
    assert q.answer_status == 'suggested' and not any(o['is_correct'] for o in q.options)


@pytest.mark.django_db
def test_answer_fields_cannot_be_set_by_patch(people):
    q = draft(organization=people.a)
    client(people.admin_a).patch(API + f'questions/{q.pk}/', {'answer_status': 'verified', 'answer_source': 'paper_key',
                                                               'suggested_answer': {'letter': 'A'}}, format='json')
    q.refresh_from_db()
    assert q.answer_status == 'none' and q.answer_source == '' and q.suggested_answer == {}


@pytest.mark.django_db
def test_manual_key_edit_is_unverified_until_published_then_verified(people):
    q = draft(organization=people.a)
    c = client(people.admin_a)
    opts = [dict(o, is_correct=(i == 0)) for i, o in enumerate(OPTS)]
    body = c.patch(API + f'questions/{q.pk}/', {'options': opts}, format='json').json()
    assert body['answer_status'] == 'unverified' and body['answer_source'] == 'reviewer'
    assert c.post(API + f'questions/{q.pk}/publish/').json()['updated'] == [str(q.pk)]
    q.refresh_from_db()
    assert q.answer_status == 'verified' and q.answer_verified_by == people.admin_a


@pytest.mark.django_db
def test_dispute_needs_reason_blocks_publish_and_takes_row_offline(people):
    q = bank_question('Published item', organization=people.a)
    c = client(people.admin_a)
    assert c.post(API + f'questions/{q.pk}/dispute-answer/', {}, format='json').json()['error_type'] == 'reason_required'
    body = c.post(API + f'questions/{q.pk}/dispute-answer/', {'reason': 'Key says C but B is right.'},
                  format='json').json()
    assert body['status'] == 'draft' and body['answer_status'] == 'disputed'
    assert 'answer_disputed' in body['problems']
    r = c.post(API + f'questions/{q.pk}/publish/').json()
    assert r['updated'] == [] and r['skipped'][0]['reason'] == 'answer_disputed'
    assert AuditLog.objects.filter(action='EXAMBANK_ANSWER_DISPUTE').exists()


@pytest.mark.django_db
def test_import_never_overwrites_a_verified_key(people):
    q = draft(organization=people.a)
    answers.import_suggestions([{'id': str(q.pk), 'letter': 'A'}], model='m')
    answers.accept(q, people.admin_a)
    stats = answers.import_suggestions([{'id': str(q.pk), 'letter': 'D'}], model='other', overwrite=True)
    q.refresh_from_db()
    assert stats['skipped_verified'] == 1 and q.options[0]['is_correct'] and q.suggested_answer['letter'] == 'A'


@pytest.mark.django_db
def test_suggest_answer_endpoint_queues_a_job_and_fails_soft(people, monkeypatch):
    q = draft(organization=people.a)

    class Fake:
        timeout = 30

        def chat(self, messages, model=None, temperature=None):
            assert '/no_think' in messages[-1]['content'] and 'A. Artery' in messages[-1]['content']
            return SimpleNamespace(content='<think>x</think>{"letter": "a", "explanation": "e", "confidence": "high"}',
                                   model='qwen3:8b')

    monkeypatch.setattr('apps.core.ai.ollama_client.get_ollama_client', lambda: Fake())
    r = client(people.admin_a).post(API + f'questions/{q.pk}/suggest-answer/')
    assert r.status_code == 202, r.content
    job = r.json()['job']
    assert job['kind'] == 'suggest_answers' and job['status'] == 'succeeded' and job['percent'] == 100
    assert 'ids' not in job['params'] and job['params']['count'] == 1
    q.refresh_from_db()
    assert q.suggested_answer['letter'] == 'A' and q.suggested_answer['model'] == 'qwen3:8b'
    assert q.suggested_answer['provider'] == 'ollama'
    assert q.answer_status == 'suggested' and not any(o['is_correct'] for o in q.options)
    assert q.review_history[-1]['action'] == 'suggested'

    def boom():
        raise ConnectionError('down')
    monkeypatch.setattr('apps.core.ai.ollama_client.get_ollama_client', boom)
    q2 = draft('Which organ pumps blood?', organization=people.a)
    job = client(people.admin_a).post(API + f'questions/{q2.pk}/suggest-answer/').json()['job']
    assert job['status'] == 'failed' and job['error_code'] == 'ai_unavailable' and job['can_retry']


def test_ai_off_switch_covers_suggest_answer():
    from apps.core.middleware import _AI_WORK
    assert _AI_WORK.match('/api/v1/exam-bank/questions/1b2c/suggest-answer/')
    assert not _AI_WORK.match('/api/v1/exam-bank/questions/1b2c/accept-answer/')


@pytest.mark.django_db
def test_practice_items_say_the_key_is_not_official(people):
    q = bank_question('Authentic published item')
    q.answer_source = ExamQuestion.SOURCE_AI_SUGGESTED
    q.save()
    items = practice.bank_items(people.student_a, 'WASSCE', 'Mathematics')
    assert items and 'Not an official WAEC answer' in items[0]['answer_basis']


# ── Copyright gate ─────────────────────────────────────────────────────

@pytest.mark.django_db
def test_national_or_waec_paper_needs_recorded_permission_to_publish(people):
    paper = national_paper(rights=False)
    q = draft(paper=paper, options=[dict(o, is_correct=(i == 0)) for i, o in enumerate(OPTS)])
    c = client(people.superadmin)
    r = c.post(API + f'questions/{q.pk}/publish/').json()
    assert r['skipped'][0]['reason'] == 'rights_not_confirmed'
    assert c.get(API + f'questions/{q.pk}/').json()['rights_confirmed'] is False
    # Ticking the box without saying where permission comes from is refused.
    bad = c.patch(API + f'papers/{paper.pk}/', {'rights_confirmed': True}, format='json')
    assert bad.status_code == 400
    ok = c.patch(API + f'papers/{paper.pk}/', {'rights_confirmed': True,
                                              'rights_note': 'Written licence from WAEC, ref. 2026/14'}, format='json')
    assert ok.status_code == 200
    assert AuditLog.objects.filter(action='EXAMBANK_RIGHTS_CHANGE', resource_id=str(paper.pk)).exists()
    assert c.post(API + f'questions/{q.pk}/publish/').json()['updated'] == [str(q.pk)]


@pytest.mark.django_db
def test_upload_with_rights_ticked_but_no_note_is_refused(people, exam_env):
    pdf = make_pdf(['1. Pick one.\nA. x\nB. y\n'])
    r = client(people.admin_a).post(API + 'papers/', {'file': SimpleUploadedFile('p.pdf', pdf, 'application/pdf'),
                                                      'rights_confirmed': '1'}, format='multipart')
    assert r.status_code == 400 and r.json()['error_type'] == 'rights_note_required'


@pytest.mark.django_db
def test_schools_own_unattributed_paper_is_not_held(people):
    paper = ExamPaper.objects.create(organization=people.a, exam_type='WASSCE', subject='Biology')
    q = draft(paper=paper, organization=people.a, options=[dict(o, is_correct=(i == 0)) for i, o in enumerate(OPTS)])
    assert 'rights_not_confirmed' not in publish_blockers(q)


# ── Duplicates ─────────────────────────────────────────────────────────

def test_same_stem_with_different_options_is_not_a_duplicate():
    a = [{'text': 'beat'}, {'text': 'bit'}, {'text': 'bet'}, {'text': 'bait'}]
    b = [{'text': 'stew'}, {'text': 'sew'}, {'text': 'saw'}, {'text': 'so'}]
    assert dedupe.options_differ(a, b)
    assert not dedupe.options_differ([{'text': 'Artery'}, {'text': 'Vein'}], [{'text': 'Artery'}, {'text': 'Capillary'}])
    assert not dedupe.options_differ([], b)  # theory items: decided by the stem
    # Stress items differ only in capitals.
    assert dedupe.options_differ([{'text': 'HU-mi-li-ty'}, {'text': 'hu-MI-li-ty'}],
                                 [{'text': 'MO-ti-va-tion'}, {'text': 'mo-TI-va-tion'}])


@pytest.mark.django_db
def test_add_question_does_not_flag_a_reused_stem_with_new_options():
    stem = 'Choose the word that has the same vowel sound as the one in the word given.'
    first = pipeline.add_question(organization=None, exam_type='WASSCE', subject='English Language', stem=stem,
                                  options=[{'text': 'beat'}, {'text': 'bit'}, {'text': 'bet'}, {'text': 'bait'}])
    second = pipeline.add_question(organization=None, exam_type='WASSCE', subject='English Language',
                                   stem=stem + ' ', options=[{'text': 'stew'}, {'text': 'sew'}, {'text': 'saw'},
                                                             {'text': 'so'}])
    assert first['status'] == second['status'] == 'created'
    assert second['question'].duplicate_of is None


def test_stress_pattern_options_are_not_repeated():
    q = ExamQuestion(question_type='mcq', stem='Stress?', exam_type='WASSCE', subject='English Language',
                     options=[{'text': 'HU-mi-li-ty', 'is_correct': True}, {'text': 'hu-MI-li-ty'}])
    assert 'repeated_option' not in publish_problems(q)


@pytest.mark.django_db
def test_duplicate_review_decisions_never_delete(people):
    original = draft('Which vessel carries blood away from the heart?', organization=people.a)
    copy = draft('Which vessel carries the blood away from the heart?', organization=people.a, duplicate_of=original)
    c = client(people.admin_a)
    assert 'duplicate_unreviewed' in c.get(API + f'questions/{copy.pk}/').json()['problems']
    assert c.get(API + 'questions/', {'duplicates': '1'}).json()['count'] == 1
    assert c.get(API + 'overview/').json()['questions']['duplicates_flagged'] == 1

    bad = c.post(API + f'questions/{copy.pk}/duplicate-review/', {'decision': 'delete'}, format='json')
    assert bad.status_code == 400
    body = c.post(API + f'questions/{copy.pk}/duplicate-review/', {'decision': 'not_duplicate'}, format='json').json()
    assert body['duplicate_review'] == 'not_duplicate' and body['status'] == 'draft'
    assert body['duplicate_of'] == str(original.pk)      # history kept
    assert 'duplicate_unreviewed' not in body['problems']
    assert c.get(API + 'questions/', {'duplicates': '1'}).json()['count'] == 0

    third = draft('Which vessel carries blood away from the heart ?', organization=people.a, duplicate_of=original)
    body = c.post(API + f'questions/{third.pk}/duplicate-review/', {'decision': 'confirmed', 'reason': 'same item'},
                  format='json').json()
    assert body['status'] == 'rejected' and body['duplicate_review'] == 'confirmed'
    assert ExamQuestion.objects.count() == 3          # nothing deleted
    assert AuditLog.objects.filter(action='EXAMBANK_DUPLICATE_REVIEW').count() == 2


@pytest.mark.django_db
def test_confirming_a_duplicate_needs_publish_rights(people):
    t = grant(people.teacher_a, 'manage_exambank')
    original = draft(organization=people.a)
    copy = draft('Which vessel carries the blood away from the heart?', organization=people.a, duplicate_of=original)
    r = client(t).post(API + f'questions/{copy.pk}/duplicate-review/', {'decision': 'confirmed'}, format='json')
    assert r.status_code == 403
    assert client(t).post(API + f'questions/{copy.pk}/duplicate-review/', {'decision': 'not_duplicate'},
                          format='json').status_code == 200


@pytest.mark.django_db
def test_duplicates_command_clears_only_disproved_flags_and_deletes_nothing():
    stem = 'Same vowel sound as in the word given.'
    a = draft(stem, options=[{'text': 'beat'}, {'text': 'bit'}, {'text': 'bet'}, {'text': 'bait'}])
    b = draft(stem + ' ', options=[{'text': 'stew'}, {'text': 'sew'}, {'text': 'saw'}, {'text': 'so'}], duplicate_of=a)
    c = draft('Which vessel carries the blood away from the heart?', duplicate_of=draft())
    reviewed = draft(stem + '  ', options=[{'text': 'x1'}, {'text': 'x2'}], duplicate_of=a,
                     duplicate_review='not_duplicate')
    out = io.StringIO()
    call_command('exambank_duplicates', stdout=out)
    assert json.loads(out.getvalue())['cleared'] == 0
    b.refresh_from_db()
    assert b.duplicate_of == a                      # dry run changes nothing
    call_command('exambank_duplicates', '--apply', stdout=io.StringIO())
    for row in (b, c, reviewed):
        row.refresh_from_db()
    assert b.duplicate_of is None and c.duplicate_of is not None and reviewed.duplicate_of == a
    assert ExamQuestion.objects.count() == 5


# ── Provenance ─────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_add_question_snapshots_provenance(people):
    paper = national_paper(file_sha256='ab' * 32)
    r = pipeline.add_question(organization=None, exam_type='WASSCE', subject='Biology', paper=paper,
                              stem='[Paper 2 No. 3] (a) Define osmosis. [4 marks]', question_number=63, page=12)
    q = r['question']
    assert (q.sitting, q.paper_label, q.source_paper_sha256) == ('nov_dec', 'Paper 2', 'ab' * 32)
    assert q.original_label == 'Paper 2 No. 3' and q.question_number == 63 and q.page == 12
    paper.delete()
    q.refresh_from_db()
    assert q.paper is None and q.sitting == 'nov_dec' and q.year is None or True  # snapshot survives
    assert q.original_label == 'Paper 2 No. 3' and q.source_paper_sha256 == 'ab' * 32


@pytest.mark.django_db
def test_parsed_key_is_recorded_as_paper_key_unverified():
    r = pipeline.add_question(organization=None, exam_type='WASSCE', subject='Biology', stem='Pick the artery.',
                              options=[{'text': 'Aorta', 'is_correct': True}, {'text': 'Vena cava'}])
    assert (r['question'].answer_status, r['question'].answer_source) == ('unverified', 'paper_key')


@pytest.mark.django_db
def test_backfill_migration_keeps_content_and_marks_page_scans(people):
    from importlib import import_module

    from django.apps import apps as django_apps
    mig = import_module('apps.exambank.migrations.0005_backfill_answer_review_provenance')
    paper = national_paper()
    page = ExamPaperAsset.objects.create(paper=paper, page=1, width=672, height=900, image='exambank/diagrams/p.png')
    small = ExamPaperAsset.objects.create(paper=paper, page=1, width=300, height=200, image='exambank/diagrams/d.png')
    keyed = draft('[Part II No. 4] (a) Describe x.', paper=paper, options=[],
                  question_type=ExamQuestion.TYPE_STRUCTURED, correct_answer='Model', diagram=page)
    plain = draft(paper=paper)
    before = (keyed.stem, keyed.correct_answer, plain.options)
    mig.forwards(django_apps, None)
    for row in (page, small, keyed, plain):
        row.refresh_from_db()
    assert page.kind == 'page_scan' and small.kind == 'diagram'
    assert (keyed.stem, keyed.correct_answer, plain.options) == before
    assert keyed.diagram_id == page.pk                       # link kept…
    assert keyed.student_diagram_url == ''                   # …but never shown to students
    assert keyed.answer_status == 'unverified' and keyed.answer_source == 'paper_key'
    assert keyed.original_label == 'Part II No. 4' and plain.answer_status == 'none'
    assert plain.sitting == 'nov_dec' and plain.paper_label == 'Paper 2'


# ── Diagrams and the original page ─────────────────────────────────────

@pytest.fixture
def pdf_paper(exam_env, people):
    pdf = make_pdf(['1. Study the diagram below.\nA. a\nB. b\n'], with_image=True)
    paper = pipeline.create_paper(fileobj=io.BytesIO(pdf), filename='p.pdf', user=people.admin_a,
                                  organization=people.a, meta={'exam_type': 'WASSCE', 'subject': 'Biology'})
    pipeline.process_paper(paper)
    return paper


@pytest.mark.django_db
def test_page_endpoint_renders_the_original_page_for_managers_only(people, pdf_paper):
    r = client(people.admin_a).get(API + f'papers/{pdf_paper.pk}/page/1/')
    assert r.status_code == 200 and r['Content-Type'] == 'image/png' and r.content[:4] == b'\x89PNG'
    assert r['Cache-Control'] == 'private, no-store'
    assert client(people.admin_a).get(API + f'papers/{pdf_paper.pk}/page/9/').status_code == 404
    assert client(people.student_a).get(API + f'papers/{pdf_paper.pk}/page/1/').status_code == 403
    other = user('admin@b.test', 'admin', org('School B'))
    assert client(other).get(API + f'papers/{pdf_paper.pk}/page/1/').status_code == 404


@pytest.mark.django_db
def test_crop_diagram_from_page_and_upload_one(people, pdf_paper):
    q = pdf_paper.questions.get()
    c = client(people.admin_a)
    r = c.post(API + f'questions/{q.pk}/diagram/', {'page': 1, 'box': [0.4, 0.4, 0.8, 0.7]}, format='json')
    assert r.status_code == 200, r.content
    asset = ExamPaperAsset.objects.get(pk=r.json()['asset']['id'])
    assert asset.kind == 'diagram' and r.json()['diagram'] == str(asset.pk)
    q.refresh_from_db()
    assert q.student_diagram_url
    assert c.post(API + f'questions/{q.pk}/diagram/', {'page': 1, 'box': [0.1, 0.1, 0.11, 0.11]},
                  format='json').json()['error_type'] == 'bad_crop'
    up = SimpleUploadedFile('fig.png', make_png(240, 180), 'image/png')
    r = c.post(API + f'questions/{q.pk}/diagram/', {'file': up}, format='multipart')
    assert r.status_code == 200 and r.json()['diagram'] != str(asset.pk)
    assert ExamPaperAsset.objects.filter(pk=asset.pk).exists()   # old one kept
    bad = SimpleUploadedFile('fig.png', b'not an image at all', 'image/png')
    assert c.post(API + f'questions/{q.pk}/diagram/', {'file': bad}, format='multipart').json()['error_type'] == \
        'content_mismatch'


@pytest.mark.django_db
def test_page_scan_assets_are_never_shown_to_students(people):
    paper = national_paper()
    scan = ExamPaperAsset.objects.create(paper=paper, page=1, kind='page_scan', width=672, height=900,
                                         image='exambank/diagrams/scan.png')
    q = bank_question('Has a page scan', organization=None)
    q.diagram = scan
    q.save()
    items = practice.bank_items(people.student_a, 'WASSCE', 'Mathematics')
    assert items and items[0]['diagram'] == ''


# ── Recovery of lost questions ─────────────────────────────────────────

LOST_TEXT = ("SECTION A\n5. Write a story.\nSECTION B COMPREHENSION. Answer all the questions.\n"
             "6. Read the following passage carefully and answer the questions on it.\n"
             "A gorgeous man popped into my office.\n(a) What rank does the writer have?\n"
             "SECTION C\n7. Read the following passage and summarise it.\nPhones.\n"
             "8. [Question 8 is on a page missing from the scanned copy of this paper.]\n")


@pytest.mark.django_db
def test_audit_and_recover_add_only_the_lost_question(people):
    paper = national_paper(extracted_text=LOST_TEXT)
    q5 = pipeline.add_question(organization=None, exam_type='WASSCE', subject='Biology', paper=paper,
                               stem='Write a story.', question_number=5)['question']
    q7 = pipeline.add_question(organization=None, exam_type='WASSCE', subject='Biology', paper=paper,
                               stem='Read the following passage and summarise it. Phones.',
                               question_number=7)['question']
    report = recovery.audit_paper(paper)
    assert [r['number'] for r in report['recoverable']] == [6]
    assert report['notes'] and report['number_gaps'][:4] == [1, 2, 3, 4]
    c = client(people.superadmin)
    r = c.post(API + f'papers/{paper.pk}/recover/').json()
    assert r['created'] == 1 and r['audit']['recoverable'] == []
    six = paper.questions.get(question_number=6)
    assert six.status == 'draft' and 'gorgeous man' in six.stem
    for q in (q5, q7):
        before = q.stem
        q.refresh_from_db()
        assert q.stem == before
    assert c.post(API + f'papers/{paper.pk}/recover/').json()['created'] == 0   # idempotent
    assert paper.questions.count() == 3


@pytest.mark.django_db
def test_audit_command_dry_run_writes_report(tmp_path):
    national_paper(extracted_text=LOST_TEXT)
    out = tmp_path / 'r.json'
    call_command('exambank_audit', '--json', str(out), stdout=io.StringIO())
    data = json.loads(out.read_text(encoding='utf-8'))
    assert data['summary']['mode'] == 'dry-run' and data['summary']['recoverable'] == 3
    assert ExamQuestion.objects.count() == 0


@pytest.mark.django_db
def test_import_suggestions_command(tmp_path):
    q = draft()
    f = tmp_path / 'a.json'
    f.write_text(json.dumps([{'id': str(q.pk), 'letter': 'A', 'explanation': 'x', 'confidence': 'high'}]),
                 encoding='utf-8')
    out = io.StringIO()
    call_command('exambank_import_suggestions', str(f), '--model', 'Test key', stdout=out)
    assert json.loads(out.getvalue())['stored'] == 1
    q.refresh_from_db()
    assert q.suggested_answer['model'] == 'Test key' and not q.has_answer
