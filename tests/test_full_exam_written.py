"""Written sittings of a full exam (theory / alternative to practical):
items without the marking scheme, autosave, section rules, drawing photos,
time-up and submit."""
import json
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from apps.exambank import tasks
from apps.exambank.models import ExamPracticeAttempt, ExamSession, WrittenAnswer
from apps.exambank.services import full_exams, sessions, written

from .exambank_helpers import make_png, org, user
from .full_exam_helpers import (biology_full_exam, code_grant, exam_env, reviewer, school_a,  # noqa: F401
                                school_student, solo_student, teacher_same_school)

pytestmark = pytest.mark.django_db

API = '/api/v1/exam-bank/'


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def clock(monkeypatch):
    c = SimpleNamespace(now=timezone.now())
    monkeypatch.setattr(sessions, '_now', lambda: c.now)
    return c


def _client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


def _written_sitting(student, fe, position=2):
    """Paper 1 started on a code and closed, then the written paper at `position`."""
    code_grant(student)
    attempt, s1, _resumed = full_exams.start(student, fe)
    sessions.submit(s1, ExamSession.REASON_TIME_UP)
    paper = fe.papers.get(position=position).paper
    return sessions.start_linked(student, paper, attempt=attempt, position=position,
                                 kind=ExamSession.KIND_WRITTEN)


def _jpeg(exif=None, size=(120, 80)) -> bytes:
    import io

    from PIL import Image
    buf = io.BytesIO()
    kw = {'exif': exif} if exif is not None else {}
    Image.new('RGB', size, (200, 180, 160)).save(buf, format='JPEG', **kw)
    return buf.getvalue()


def _keys(s):
    """{(question_number, part_label): key} of a written sitting."""
    return {(it['number'], it['part_label']): it['key'] for it in s.items}


def test_items_hide_scheme_and_model_answer_while_active(biology_full_exam, solo_student):
    s = _written_sitting(solo_student, biology_full_exam)
    assert s.kind == ExamSession.KIND_WRITTEN and s.mode == ExamSession.MODE_EXAM and s.position == 2
    assert s.deadline_at is not None
    paper = biology_full_exam.papers.get(position=2).paper
    items = written.items_for(paper)
    assert [(i['number'], i['part_label']) for i in items] == [
        (1, '(a)'), (1, '(b)(i)'), (2, '(a)'), (3, '(a)'), (4, '(a)'), (5, '(a)')]
    first = items[0]
    assert first['key'] == f"wa-{first['question_id']}" and first['marks'] == 2
    assert first['parent_stem'] == 'Question 1 lead-in' and first['answer_format'] == 'text'
    for it in items:
        assert not {'correct_answer', 'marking_scheme', 'model_answer'} & set(it)
    assert WrittenAnswer.objects.filter(session=s).count() == 6
    row = WrittenAnswer.objects.get(session=s, question_key=first['key'])
    assert row.max_marks == 2 and row.marking_scheme_snapshot == 'Two points.'
    assert row.model_answer_snapshot == 'Model answer.'

    r = _client(solo_student).get(f'{API}sessions/{s.pk}/')
    assert r.status_code == 200
    body = r.json()
    text = json.dumps(body)
    assert 'Model answer.' not in text and 'Two points.' not in text
    assert body['kind'] == 'written' and len(body['items']) == 6
    assert body['section_rules'][0]['answer'] == 2
    assert body['items'][0]['text'] == '' and body['items'][0]['has_photo'] is False

    sessions.submit(s, ExamSession.REASON_TIME_UP)
    body = _client(solo_student).get(f'{API}sessions/{s.pk}/').json()
    assert body['status'] == 'submitted'
    assert body['items'][0]['model_answer'] == 'Model answer.'
    assert body['items'][0]['marking_scheme'] == 'Two points.'


def test_autosave_round_trip_and_text_cap(biology_full_exam, solo_student):
    s = _written_sitting(solo_student, biology_full_exam)
    key = _keys(s)[(1, '(a)')]
    c = _client(solo_student)
    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {key: {'text': 'Mitochondria'}}}, format='json')
    assert r.status_code == 200, r.content
    item = next(i for i in r.json()['items'] if i['key'] == key)
    assert item['text'] == 'Mitochondria'
    got = c.get(f'{API}sessions/{s.pk}/').json()
    assert next(i for i in got['items'] if i['key'] == key)['text'] == 'Mitochondria'
    assert got['answered'] == 1

    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {key: {'text': 'x' * 10000}}}, format='json')
    assert r.status_code == 200
    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {key: {'text': 'x' * 10001}}}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'text_too_long'
    assert WrittenAnswer.objects.get(session=s, question_key=key).text == 'x' * 10000

    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {'wa-nope': {'text': 'a'}}}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'invalid_answers'
    other = user('other@x.test', 'student')
    r = _client(other).post(f'{API}sessions/{s.pk}/written/', {'answers': {key: {'text': 'a'}}}, format='json')
    assert r.status_code == 404


def test_select_more_than_section_allows_is_400(biology_full_exam, solo_student):
    s = _written_sitting(solo_student, biology_full_exam)
    c = _client(solo_student)
    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {}, 'selected': [1, 2, 3]}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'section_limit'
    with pytest.raises(sessions.SessionError) as exc:
        written.save(s, {'answers': {}, 'selected': [1, 2, 3]})
    assert exc.value.code == 'section_limit' and exc.value.http == 400

    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {}, 'selected': [1, 2]}, format='json')
    assert r.status_code == 200
    sel = {(i['number'], i['part_label']): i['selected'] for i in r.json()['items']}
    assert sel[(1, '(a)')] and sel[(1, '(b)(i)')] and sel[(2, '(a)')]
    assert not sel[(3, '(a)')] and not sel[(4, '(a)')]
    assert sel[(5, '(a)')]   # "answer 1 of 1": always counts
    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {}, 'selected': [99]}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'invalid_answers'


def test_photo_only_on_drawing_parts_and_magic_bytes_checked(biology_full_exam, solo_student, exam_env):
    s = _written_sitting(solo_student, biology_full_exam, position=3)
    keys = _keys(s)
    c = _client(solo_student)
    url = f'{API}sessions/{s.pk}/written/photo/'
    png = SimpleUploadedFile('drawing.png', make_png(), content_type='image/png')
    r = c.post(url, {'key': keys[(1, '(a)')], 'photo': png}, format='multipart')
    assert r.status_code == 200, r.content
    row = WrittenAnswer.objects.get(session=s, question_key=keys[(1, '(a)')])
    assert row.photo and row.photo.name.endswith('.png') and row.saved_at is not None
    item = next(i for i in c.get(f'{API}sessions/{s.pk}/').json()['items'] if i['key'] == row.question_key)
    assert item['has_photo'] is True and 'photo_url' in item

    png = SimpleUploadedFile('drawing.png', make_png(), content_type='image/png')
    r = c.post(url, {'key': keys[(1, '(b)')], 'photo': png}, format='multipart')
    assert r.status_code == 400 and r.json()['error_type'] == 'not_a_drawing_part'

    fake = SimpleUploadedFile('drawing.png', b'just some text, not an image', content_type='image/png')
    r = c.post(url, {'key': keys[(1, '(a)')], 'photo': fake}, format='multipart')
    assert r.status_code == 400 and r.json()['error_type'] == 'bad_image'

    jpeg = SimpleUploadedFile('d.jpg', _jpeg(), content_type='image/jpeg')
    r = c.post(url, {'key': keys[(1, '(a)')], 'photo': jpeg}, format='multipart')
    assert r.status_code == 200
    row.refresh_from_db()
    assert row.photo.name.endswith('.jpg')

    r = c.post(url, {'key': keys[(1, '(a)')]}, format='multipart')
    assert r.status_code == 400 and r.json()['error_type'] == 'bad_image'


def test_photo_upload_too_large_is_bad_image(biology_full_exam, solo_student, exam_env, settings):
    settings.FULL_EXAM_PHOTO_MAX_MB = 0
    s = _written_sitting(solo_student, biology_full_exam, position=3)
    with pytest.raises(sessions.SessionError) as exc:
        written.save_photo(s, _keys(s)[(1, '(a)')], SimpleUploadedFile('d.png', make_png()))
    assert exc.value.code == 'bad_image'


def test_save_after_grace_refused_and_submit_keeps_last_saved(biology_full_exam, solo_student, clock,
                                                              monkeypatch):
    queued = []
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', lambda sid: queued.append(sid))
    s = _written_sitting(solo_student, biology_full_exam)
    key = _keys(s)[(2, '(a)')]
    c = _client(solo_student)
    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {key: {'text': 'first'}}}, format='json')
    assert r.status_code == 200
    clock.now = s.deadline_at + timedelta(seconds=sessions._grace() + 1)
    r = c.post(f'{API}sessions/{s.pk}/written/', {'answers': {key: {'text': 'second'}}}, format='json')
    assert r.status_code == 409 and r.json()['error_type'] == 'deadline_passed'
    s.refresh_from_db()
    assert s.status == ExamSession.STATUS_SUBMITTED and s.submit_reason == ExamSession.REASON_TIME_UP
    row = WrittenAnswer.objects.get(session=s, question_key=key)
    assert row.text == 'first' and row.status == WrittenAnswer.STATUS_AWAITING_AI
    with pytest.raises(sessions.SessionError) as exc:
        written.save(s, {'answers': {key: {'text': 'third'}}})
    assert exc.value.code == 'deadline_passed' and exc.value.http == 409


def test_save_past_grace_while_still_active_is_refused(biology_full_exam, solo_student, clock):
    s = _written_sitting(solo_student, biology_full_exam)
    key = _keys(s)[(2, '(a)')]
    written.save(s, {'answers': {key: {'text': 'kept'}}})
    clock.now = s.deadline_at + timedelta(seconds=sessions._grace() + 1)
    with pytest.raises(sessions.SessionError) as exc:
        written.save(s, {'answers': {key: {'text': 'late'}}})
    assert exc.value.code == 'deadline_passed'
    assert WrittenAnswer.objects.get(session=s, question_key=key).text == 'kept'


def test_expire_due_submits_written_sitting(biology_full_exam, solo_student, clock):
    s = _written_sitting(solo_student, biology_full_exam)
    attempts_before = ExamPracticeAttempt.objects.count()
    clock.now = s.deadline_at + timedelta(seconds=sessions._grace() + 5)
    assert sessions.expire_due()['submitted'] == 1
    s.refresh_from_db()
    assert s.status == ExamSession.STATUS_SUBMITTED and s.submit_reason == ExamSession.REASON_TIME_UP
    assert s.attempt_id is None and ExamPracticeAttempt.objects.count() == attempts_before
    # Nothing written: every selected part is confirmed at 0, nothing for the AI.
    assert not WrittenAnswer.objects.filter(session=s, selected=True).exclude(
        status=WrittenAnswer.STATUS_CONFIRMED).exists()


def test_submit_written_sets_statuses_and_no_practice_attempt(biology_full_exam, solo_student, monkeypatch,
                                                             django_capture_on_commit_callbacks):
    queued = []
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', lambda sid: queued.append(sid))
    s = _written_sitting(solo_student, biology_full_exam)
    k = _keys(s)
    c = _client(solo_student)
    r = c.post(f'{API}sessions/{s.pk}/submit/')
    assert r.status_code == 400 and r.json()['error_type'] == 'too_few_answers'

    c.post(f'{API}sessions/{s.pk}/written/', {'answers': {k[(1, '(a)')]: {'text': 'Nucleus'},
                                                          k[(2, '(a)')]: {'text': 'Osmosis'},
                                                          k[(3, '(a)')]: {'text': 'Not chosen'}},
                                              'selected': [1, 2]}, format='json')
    attempts_before = ExamPracticeAttempt.objects.count()
    with django_capture_on_commit_callbacks(execute=True):
        r = c.post(f'{API}sessions/{s.pk}/submit/')
    assert r.status_code == 200, r.content
    s.refresh_from_db()
    assert s.status == ExamSession.STATUS_SUBMITTED and s.submit_reason == ExamSession.REASON_CANDIDATE
    assert s.total == 2 + 3 + 5 + 5 and s.answered == 2 and s.grade == ''
    assert s.attempt_id is None and ExamPracticeAttempt.objects.count() == attempts_before
    rows = {(w.question_number, w.part_label): w for w in WrittenAnswer.objects.filter(session=s)}
    a = rows[(1, '(a)')]
    assert a.selected and a.status == WrittenAnswer.STATUS_AWAITING_AI and a.ai_status == WrittenAnswer.AI_PENDING
    empty = rows[(1, '(b)(i)')]
    assert empty.selected and empty.status == WrittenAnswer.STATUS_CONFIRMED and empty.final_marks == Decimal('0')
    unchosen = rows[(3, '(a)')]
    assert not unchosen.selected and unchosen.text == 'Not chosen' and unchosen.final_marks is None
    assert unchosen.ai_status == WrittenAnswer.AI_SKIPPED
    assert rows[(5, '(a)')].selected and rows[(5, '(a)')].final_marks == Decimal('0')
    assert queued == [str(s.pk)]
    body = r.json()
    assert body['result']['total'] == 15 and body['result']['answered'] == 2
    # Idempotent
    assert c.post(f'{API}sessions/{s.pk}/submit/').status_code == 200


def test_untouched_selection_is_filled_at_submit(biology_full_exam, solo_student, monkeypatch):
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', lambda sid: None)
    s = _written_sitting(solo_student, biology_full_exam)
    k = _keys(s)
    written.save(s, {'answers': {k[(3, '(a)')]: {'text': 'Answered without ticking'}}})
    s = written.submit_written(s, ExamSession.REASON_CANDIDATE)
    chosen = sorted({w.question_number for w in WrittenAnswer.objects.filter(session=s, selected=True)})
    assert chosen == [1, 3, 5]   # Q3 (answered) + lowest other in "2 of 4", and Section B
    assert s.total == 5 + 5 + 5
    assert WrittenAnswer.objects.get(session=s, question_key=k[(3, '(a)')]).status == \
        WrittenAnswer.STATUS_AWAITING_AI


def test_photo_only_answer_goes_to_human(biology_full_exam, solo_student, exam_env, monkeypatch):
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', lambda sid: None)
    s = _written_sitting(solo_student, biology_full_exam, position=3)
    k = _keys(s)
    written.save_photo(s, k[(1, '(a)')], SimpleUploadedFile('d.png', make_png()))
    s = written.submit_written(s, ExamSession.REASON_CANDIDATE)
    row = WrittenAnswer.objects.get(session=s, question_key=k[(1, '(a)')])
    assert row.status == WrittenAnswer.STATUS_AWAITING_HUMAN and row.ai_status == WrittenAnswer.AI_SKIPPED
    assert s.answered == 1 and s.total == 5


def test_photo_not_served_to_other_students(biology_full_exam, school_student, teacher_same_school, reviewer,
                                            exam_env, monkeypatch):
    monkeypatch.setattr(tasks.mark_written_session_task, 'delay', lambda sid: None)
    s = _written_sitting(school_student, biology_full_exam, position=3)
    key = _keys(s)[(1, '(a)')]
    row = written.save_photo(s, key, SimpleUploadedFile('d.png', make_png()))
    url = f'{API}written-answers/{row.pk}/photo/'
    r = _client(school_student).get(url)
    assert r.status_code == 200
    assert r['X-Content-Type-Options'] == 'nosniff' and r['Content-Disposition'].startswith('inline')
    assert r['Content-Type'] == 'image/png'
    assert b''.join(r.streaming_content).startswith(b'\x89PNG')
    # Markers see it only once the script is in their queue (submitted; test_full_exam_marking.py).
    assert _client(teacher_same_school).get(url).status_code == 404
    written.submit_written(s, ExamSession.REASON_CANDIDATE)
    assert _client(teacher_same_school).get(url).status_code == 200
    assert _client(reviewer).get(url).status_code == 404   # a school script, not overdue
    assert _client(user('root@x.test', 'superadmin')).get(url).status_code == 200
    assert _client(user('other@x.test', 'student')).get(url).status_code in (403, 404)
    assert _client(user('teacher@b.test', 'teacher', org('School B'))).get(url).status_code in (403, 404)
    assert _client(user('peer@a.test', 'student', school_student.organization)).get(url).status_code in (403, 404)
    assert APIClient().get(url).status_code in (401, 403)
    assert written.can_view_photo(teacher_same_school, row) is True


def test_mark_session_placeholder_and_task(biology_full_exam, solo_student):
    from apps.exambank.services import written_marking
    s = _written_sitting(solo_student, biology_full_exam)
    assert written_marking.mark_session(str(s.pk)) == {'done': 0, 'skipped': 0, 'failed': 0}
    tasks.mark_written_session_task(str(s.pk))


def test_patch_objective_answers_on_written_sitting_is_400(biology_full_exam, solo_student):
    s = _written_sitting(solo_student, biology_full_exam)
    r = _client(solo_student).patch(f'{API}sessions/{s.pk}/answers/', {'answers': {'x': 0}}, format='json')
    assert r.status_code == 400, r.content
    assert r.json()['error_type'] == 'invalid_kind'


def test_photo_metadata_stripped(biology_full_exam, solo_student, exam_env):
    from PIL import Image
    exif = Image.Exif()
    exif[0x010F] = 'PhoneMaker'           # Make
    exif[0x0112] = 6                      # Orientation: rotate 90
    exif[0x8825] = {1: 'N', 2: (8.0, 29.0, 0.0), 3: 'W', 4: (13.0, 14.0, 0.0)}   # GPS IFD
    raw = _jpeg(exif=exif, size=(120, 80))
    assert Image.open(__import__('io').BytesIO(raw)).getexif().get(0x8825)
    s = _written_sitting(solo_student, biology_full_exam, position=3)
    key = _keys(s)[(1, '(a)')]
    row = written.save_photo(s, key, SimpleUploadedFile('d.jpg', raw, content_type='image/jpeg'))
    assert row.photo.name.endswith('.jpg') and written.photo_content_type(row) == 'image/jpeg'
    with row.photo.open('rb') as fh:
        stored = fh.read()
    assert b'Exif' not in stored and b'PhoneMaker' not in stored
    img = Image.open(__import__('io').BytesIO(stored))
    assert img.format == 'JPEG' and not img.getexif()
    assert img.size == (80, 120)          # orientation applied before the tag was dropped


def test_photo_png_reencoded_and_bomb_refused(biology_full_exam, solo_student, exam_env, monkeypatch):
    s = _written_sitting(solo_student, biology_full_exam, position=3)
    key = _keys(s)[(1, '(a)')]
    row = written.save_photo(s, key, SimpleUploadedFile('d.png', make_png(), content_type='image/png'))
    assert row.photo.name.endswith('.png')
    monkeypatch.setattr(written, 'PHOTO_MAX_PIXELS', 1000)
    with pytest.raises(sessions.SessionError) as exc:
        written.save_photo(s, key, SimpleUploadedFile('d.png', make_png(), content_type='image/png'))
    assert exc.value.code == 'bad_image'


def test_photo_file_deleted_with_answer_and_sitting(biology_full_exam, solo_student, exam_env,
                                                    django_capture_on_commit_callbacks):
    s = _written_sitting(solo_student, biology_full_exam, position=3)
    key = _keys(s)[(1, '(a)')]
    with django_capture_on_commit_callbacks(execute=True):
        row = written.save_photo(s, key, SimpleUploadedFile('d.png', make_png(), content_type='image/png'))
    name, storage = row.photo.name, row.photo.storage
    assert storage.exists(name)
    with django_capture_on_commit_callbacks(execute=True):
        row.delete()
    assert not storage.exists(name)

    from django.core.files.base import ContentFile
    other = WrittenAnswer.objects.filter(session=s).first()
    other.photo.save('x.png', ContentFile(make_png()))
    name = other.photo.name
    assert storage.exists(name)
    with django_capture_on_commit_callbacks(execute=True):
        ExamSession.objects.filter(pk=s.pk).delete()
    assert not storage.exists(name)
