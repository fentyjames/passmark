"""Exam bank management API: permissions, tenant isolation, upload, review,
publishing, imports and AI generation."""
import json
from types import SimpleNamespace
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.exambank.models import ExamPaper, ExamQuestion
from apps.exambank.services import importer

from .exambank_helpers import (SAMPLE_PAGE_1, SAMPLE_PAGE_2, bank_question, exam_env, grant, make_pdf,  # noqa: F401
                               org, user)

API = '/api/v1/exam-bank/'


def client(u):
    c = APIClient()
    c.force_authenticate(u)
    return c


@pytest.fixture
def people(db):
    a, b = org('School A'), org('School B')
    return SimpleNamespace(
        a=a, b=b,
        superadmin=user('root@x.test', 'superadmin'),
        admin_a=user('admin@a.test', 'admin', a),
        admin_b=user('admin@b.test', 'admin', b),
        teacher_a=user('teacher@a.test', 'teacher', a),
        student_a=user('student@a.test', 'student', a),
    )


def _upload(c, data=None, name='paper.pdf', **fields):
    data = data or make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])
    return c.post(API + 'papers/', dict(fields, file=SimpleUploadedFile(name, data, 'application/pdf')),
                  format='multipart')


# ── Access ─────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_students_and_plain_teachers_cannot_manage(people):
    for u in (people.student_a, people.teacher_a):
        assert client(u).get(API + 'questions/').status_code == 403
        assert client(u).get(API + 'meta/').status_code == 403
    assert APIClient().get(API + 'questions/').status_code in (401, 403)


@pytest.mark.django_db
def test_teacher_with_grant_can_manage_but_not_publish(people, exam_env):
    t = grant(people.teacher_a, 'manage_exambank')
    c = client(t)
    assert c.get(API + 'meta/').json()['capabilities'] == {'publish': False, 'national': False, 'has_organization': True, 'is_superadmin': False}
    r = _upload(c)
    assert r.status_code == 201, r.content
    q = ExamQuestion.objects.first()
    assert q.organization == people.a
    r = c.post(API + f'questions/{q.id}/publish/')
    assert r.status_code == 403 and r.json()['error_type'] == 'publish_forbidden'
    t = grant(t, 'publish_exambank')
    assert client(t).post(API + f'questions/{q.id}/publish/').json()['updated'] == [str(q.id)]


@pytest.mark.django_db
def test_management_pages_require_permission(people):
    from django.test import Client
    c = Client()
    c.force_login(people.student_a)
    assert c.get('/admin-tools/exam-bank/').status_code == 403
    c.force_login(people.admin_a)
    assert c.get('/admin-tools/exam-bank/').status_code == 200


# ── Tenant isolation ───────────────────────────────────────────────────

@pytest.mark.django_db
def test_institutions_see_national_and_their_own_rows_only(people):
    nat = bank_question('National item')
    own = bank_question('School A item', organization=people.a)
    other = bank_question('School B item', organization=people.b)
    ids = {r['id'] for r in client(people.admin_a).get(API + 'questions/').json()['results']}
    assert ids == {str(nat.id), str(own.id)}
    assert client(people.admin_a).get(API + f'questions/{other.id}/').status_code == 404
    assert client(people.admin_a).patch(API + f'questions/{other.id}/', {'topic': 'x'}, format='json').status_code == 404
    all_ids = {r['id'] for r in client(people.superadmin).get(API + 'questions/').json()['results']}
    assert all_ids == {str(nat.id), str(own.id), str(other.id)}


@pytest.mark.django_db
def test_institution_admin_cannot_change_or_publish_national_rows(people):
    nat = bank_question('National draft', status=ExamQuestion.STATUS_DRAFT)
    c = client(people.admin_a)
    assert c.patch(API + f'questions/{nat.id}/', {'topic': 'Hacked'}, format='json').status_code == 403
    r = c.post(API + 'questions/bulk/', {'ids': [str(nat.id)], 'action': 'publish'}, format='json')
    assert r.json()['updated'] == [] and r.json()['skipped'][0]['reason'] == 'forbidden'
    assert c.delete(API + f'questions/{nat.id}/').status_code == 403
    nat.refresh_from_db()
    assert nat.status == ExamQuestion.STATUS_DRAFT and nat.topic == 'Algebraic Processes'
    r = _upload(c, national='1')
    assert r.status_code == 403 and r.json()['error_type'] == 'national_forbidden'


@pytest.mark.django_db
def test_superadmin_files_national_content(people, exam_env):
    r = _upload(client(people.superadmin), national='1')
    assert r.status_code == 201 and r.json()['scope'] == 'national'
    assert ExamQuestion.objects.filter(organization__isnull=True).count() == 4


# ── Upload → review → publish ──────────────────────────────────────────

@pytest.mark.django_db
def test_upload_review_edit_publish_flow(people, exam_env):
    c = client(people.admin_a)
    pdf = make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])
    # A paper credited to WAEC needs recorded permission before its items can
    # be published (test_exambank_review_workflow covers the refusal).
    r = _upload(c, data=pdf, source_attribution='WAEC', paper_label='Paper 1', rights_confirmed='1',
                rights_note='Written licence from the exam body, ref. 2026/14')
    assert r.status_code == 201
    body = r.json()
    assert body['processing'] in ('inline', 'queued') and body['status'] == 'extracted'
    assert body['stats']['created'] == 4

    again = _upload(c, data=pdf, name='renamed copy.pdf')
    assert again.status_code == 409 and again.json()['paper'] == body['id']

    rows = c.get(API + 'questions/', {'status': 'draft', 'paper': body['id']}).json()['results']
    assert len(rows) == 4 and all(not r['problems'] for r in rows)
    q = rows[0]
    r = c.patch(API + f"questions/{q['id']}/", {'topic': 'Number and Numeration', 'difficulty': 'easy',
                                                'explanation': 'Collect like terms.'}, format='json')
    assert r.status_code == 200 and r.json()['topic'] == 'Number and Numeration'

    broken = c.patch(API + f"questions/{rows[1]['id']}/",
                     {'options': [{'text': 'a', 'is_correct': True}, {'text': 'b', 'is_correct': True}]}, format='json')
    assert broken.json()['problems'] == ['needs_one_correct_option']
    r = c.post(API + 'questions/bulk/', {'ids': [x['id'] for x in rows], 'action': 'publish'}, format='json')
    assert len(r.json()['updated']) == 3 and r.json()['skipped'][0]['reason'] == 'needs_one_correct_option'
    assert ExamQuestion.objects.filter(status='published').count() == 3
    audit = AuditLog.objects.filter(action='EXAMBANK_PUBLISHED').first()
    assert audit is not None and audit.request_data['count'] == 3

    overview = c.get(API + 'overview/').json()
    assert overview['questions']['by_status'] == {'published': 3, 'draft': 1}


@pytest.mark.django_db
def test_editing_a_published_question_into_an_invalid_state_unpublishes_it(people):
    q = bank_question('Published one', organization=people.a)
    r = client(people.admin_a).patch(API + f'questions/{q.id}/', {'options': [{'text': 'only', 'is_correct': True}]},
                                     format='json')
    assert r.json()['status'] == 'draft'


@pytest.mark.django_db
def test_manual_question_and_duplicate_refusal(people):
    c = client(people.admin_a)
    payload = {'exam_type': 'BECE', 'subject': 'maths', 'stem': 'What is 7 x 8?', 'question_type': 'mcq',
               'options': [{'text': '56', 'is_correct': True}, {'text': '54'}, {'text': '48'}]}
    r = c.post(API + 'questions/', payload, format='json')
    assert r.status_code == 201 and r.json()['origin'] == 'teacher' and r.json()['subject'] == 'Mathematics'
    assert c.post(API + 'questions/', payload, format='json').status_code == 409


@pytest.mark.django_db
def test_paper_reparse_and_delete_keeps_published_questions(people, exam_env):
    c = client(people.admin_a)
    pid = _upload(c).json()['id']
    published = ExamQuestion.objects.filter(question_number=1).get()
    published.status = ExamQuestion.STATUS_PUBLISHED
    published.save()
    r = c.post(API + f'papers/{pid}/reparse/', {'text': SAMPLE_PAGE_1 + '\n5. A new item?\nA. yes\nB. no\n'},
               format='json')
    assert r.status_code == 200 and r.json()['stats']['created'] == 1
    assert c.delete(API + f'papers/{pid}/?with_questions=1').status_code == 204
    assert not ExamPaper.objects.filter(pk=pid).exists()
    remaining = list(ExamQuestion.objects.all())
    assert remaining == [published]
    published.refresh_from_db()
    assert published.paper is None and published.year == 2019 and published.source_label
    assert AuditLog.objects.filter(action='EXAMBANK_PAPER_DELETE').exists()


@pytest.mark.django_db
def test_upload_refusals_have_readable_messages(people, exam_env):
    r = _upload(client(people.admin_a), data=b'not a pdf', name='x.pdf')
    assert r.status_code == 400 and r.json()['error_type'] == 'content_mismatch'
    assert 'match' in r.json()['detail']


# ── Imports ────────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_json_import(people):
    data = {'WASSCE': {'Chemistry': [
        {'q': 'What is the atomic number of carbon?', 'o': ['6', '12', '14', '8'], 'a': 0, 'e': 'Six protons.',
         's': 'Atomic Structure', 'y': 2016},
        {'q': 'Bad item', 'o': 'nope', 'a': 'x'},
    ]}, 'XYZ': {'Maths': []}}
    c = client(people.admin_a)
    up = SimpleUploadedFile('set.json', json.dumps(data).encode(), 'application/json')
    r = c.post(API + 'papers/import-json/', {'file': up, 'rights_confirmed': '1', 'source_attribution': 'Partner'},
               format='multipart')
    assert r.status_code == 201, r.content
    assert r.json()['stats']['created'] == 1
    q = ExamQuestion.objects.get()
    assert (q.origin, q.year, q.topic, q.organization) == ('imported', 2016, 'Atomic Structure', people.a)
    up = SimpleUploadedFile('set.json', json.dumps(data).encode(), 'application/json')
    assert c.post(API + 'papers/import-json/', {'file': up}, format='multipart').json()['error_type'] == \
        'rights_not_confirmed'


class _Resp:
    def __init__(self, status=200, body=b'', ctype='application/pdf', text=''):
        self.status_code, self._body, self.text = status, body, text
        self.headers = {'Content-Type': ctype, 'Content-Length': str(len(body))}

    def iter_content(self, n):
        yield self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.mark.django_db
def test_url_import_guards(people, exam_env):
    c = client(people.admin_a)
    base = {'source_attribution': 'Exam body', 'rights_note': 'Released for schools', 'rights_confirmed': '1'}
    assert c.post(API + 'papers/import-url/', dict(base, rights_confirmed=''), format='multipart').json()['error_type'] \
        == 'rights_not_confirmed'
    assert c.post(API + 'papers/import-url/', dict(base, rights_note=''), format='multipart').json()['error_type'] \
        == 'rights_note_required'
    for bad in ('http://example.com/a.pdf', 'https://192.168.1.5/a.pdf', 'https://localhost/a.pdf',
                'https://user:pw@example.com/a.pdf', 'file:///etc/passwd'):
        r = c.post(API + 'papers/import-url/', dict(base, url=bad), format='multipart')
        assert r.json()['error_type'] in ('invalid_url', 'blocked_address'), bad

    with mock.patch.object(importer, 'resolved_block_reason', return_value=''):
        with mock.patch.object(importer, 'safe_request') as get:
            get.side_effect = lambda method, url, **kw: (_Resp(200, ctype='text/plain', text='User-agent: *\nDisallow: /papers/')
                                                 if url.endswith('robots.txt') else _Resp(200, make_pdf([SAMPLE_PAGE_1])))
            r = c.post(API + 'papers/import-url/', dict(base, url='https://exams.example.org/papers/m.pdf'),
                       format='multipart')
            assert r.json()['error_type'] == 'robots_disallowed'

            get.side_effect = lambda method, url, **kw: (_Resp(404) if url.endswith('robots.txt') else _Resp(302))
            r = c.post(API + 'papers/import-url/', dict(base, url='https://exams.example.org/m.pdf'), format='multipart')
            assert r.json()['error_type'] == 'redirected'
            assert all(call.kwargs.get('allow_redirects') is False for call in get.call_args_list)

            get.side_effect = lambda method, url, **kw: (_Resp(404) if url.endswith('robots.txt')
                                                 else _Resp(200, b'<html>', ctype='text/html'))
            r = c.post(API + 'papers/import-url/', dict(base, url='https://exams.example.org/m.pdf'), format='multipart')
            assert r.json()['error_type'] == 'unsupported_type'

            pdf = make_pdf([SAMPLE_PAGE_1, SAMPLE_PAGE_2])
            get.side_effect = lambda method, url, **kw: (_Resp(404) if url.endswith('robots.txt') else _Resp(200, pdf))
            r = c.post(API + 'papers/import-url/', dict(base, url='https://exams.example.org/m.pdf'), format='multipart')
            assert r.status_code == 201, r.content
    paper = ExamPaper.objects.get(source_kind='url')
    assert paper.source_url == 'https://exams.example.org/m.pdf' and paper.rights_confirmed
    assert paper.source_attribution == 'Exam body' and paper.questions.count() == 4
    assert AuditLog.objects.filter(action='EXAMBANK_URL_IMPORT').exists()


# ── AI generation ──────────────────────────────────────────────────────

def _fake_client(content):
    fake = mock.Mock()
    fake.timeout = 280
    fake.chat.return_value = SimpleNamespace(content=content, model='llama3.1:8b')
    return fake


@pytest.mark.django_db
def test_ai_generation_saves_labelled_drafts(people):
    bank_question('Past example about quadratic equations', topic='Algebraic Processes')
    items = [
        {'question_type': 'multiple_choice', 'question_text': 'Solve x² - 9 = 0.',
         'options': [{'text': 'x = ±3', 'is_correct': True}, {'text': 'x = 9', 'is_correct': False},
                     {'text': 'x = 3 only', 'is_correct': False}, {'text': 'x = 0', 'is_correct': False}],
         'explanation': 'Difference of two squares.'},
        {'question_type': 'multiple_choice', 'question_text': 'Two answers marked',
         'options': [{'text': 'a', 'is_correct': True}, {'text': 'b', 'is_correct': True}]},
    ]
    fake = _fake_client(json.dumps(items))
    with mock.patch('apps.core.ai.ollama_client.get_ollama_client', return_value=fake):
        r = client(people.admin_a).post(API + 'ai-generate/', {'exam_type': 'WASSCE', 'subject': 'Mathematics',
                                                               'topic': 'Algebraic Processes', 'count': 2},
                                        format='json')
    assert r.status_code == 201, r.content
    body = r.json()
    assert len(body['created']) == 1 and body['rejected'] == 1
    q = ExamQuestion.objects.get(origin='ai_generated')
    assert (q.status, q.organization, q.ai_model, q.topic) == ('draft', people.a, 'llama3.1:8b', 'Algebraic Processes')
    prompt = fake.chat.call_args.kwargs['messages'][1]['content']
    assert 'Past example about quadratic equations' in prompt   # grounded on real past questions


@pytest.mark.django_db
def test_ai_generation_offline_saves_nothing(people):
    fake = mock.Mock()
    fake.timeout = 280
    fake.chat.side_effect = ConnectionError('down')
    with mock.patch('apps.core.ai.ollama_client.get_ollama_client', return_value=fake):
        r = client(people.admin_a).post(API + 'ai-generate/', {'exam_type': 'BECE', 'subject': 'Mathematics'},
                                        format='json')
    assert r.status_code == 503 and r.json()['error_type'] == 'ai_unavailable'
    assert not ExamQuestion.objects.exists()


@pytest.mark.django_db
def test_ai_off_switch_covers_exam_bank_generation(people):
    from apps.core import runtime_config
    with mock.patch.object(runtime_config, 'ai_enabled', return_value=False):
        c = APIClient()
        c.force_login(people.admin_a)
        r = c.post(API + 'ai-generate/', {'exam_type': 'BECE', 'subject': 'Mathematics'}, format='json')
    assert r.status_code == 503 and r.headers.get('X-AI-Disabled') == '1'


@pytest.mark.django_db
def test_paper_list_filters_by_subject_year_and_attention(people):
    mk = lambda **kw: ExamPaper.objects.create(**{'exam_type': 'WASSCE', 'status': ExamPaper.STATUS_EXTRACTED, **kw})
    bio = mk(subject='Biology', year=2011, rights_confirmed=True)
    eng = mk(subject='English Language', year=2011)
    phy = mk(subject='Physics', year=2013, rights_confirmed=True, status=ExamPaper.STATUS_NEEDS_OCR)
    mine_b = mk(subject='Biology', year=2012, organization=people.b)   # another school: never listed
    q = bank_question('Draft cell question', subject='Biology', year=2011, status=ExamQuestion.STATUS_DRAFT)
    q.paper = bio
    q.save(update_fields=['paper'])
    c = client(people.admin_a)

    def ids(**params):
        r = c.get(API + 'papers/', params)
        assert r.status_code == 200, r.content
        return {row['id'] for row in r.json()['results']}

    assert ids(subject='Biology') == {str(bio.pk)}
    assert ids(year='2011') == {str(bio.pk), str(eng.pk)}
    assert ids(year='abc') == set()
    assert ids(needs='rights') == {str(eng.pk)}
    assert ids(needs='problem') == {str(phy.pk)}
    assert ids(needs='empty') == {str(eng.pk), str(phy.pk)}
    assert ids(needs='drafts') == {str(bio.pk)}
    rows = c.get(API + 'papers/', {'ordering': 'subject'}).json()['results']
    assert [r['subject'] for r in rows] == ['Biology', 'English Language', 'Physics']
    assert rows[0]['question_counts'] == {'draft': 1}

    f = c.get(API + 'papers/facets/').json()
    assert f['subjects'] == ['Biology', 'English Language', 'Physics'] and f['years'] == [2013, 2011]
    assert str(mine_b.pk) not in ids()
