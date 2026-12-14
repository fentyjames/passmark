"""Exam bank in /exams/practice/: question sourcing, filters, labels, tenant
isolation, server-side grading of submissions, and progress analytics."""
import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.exambank.services.simulator import available_subjects, get_simulator_questions
from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt, ExamQuestion
from apps.exambank.services import practice

from .exambank_helpers import bank_question, org, user

S = ExamQuestion


@pytest.fixture
def world(db):
    a, b = org('School A'), org('School B')
    return {
        'a': a, 'b': b,
        'student': user('s@a.test', 'student', a),
        'outsider': user('s@b.test', 'student', b),
        'nat_past': [bank_question(f'National past {i}', year=2018 + i % 2, topic='Trigonometry') for i in range(6)],
        'nat_ai': [bank_question(f'AI practice {i}', origin=S.ORIGIN_AI, year=None, topic='Trigonometry')
                   for i in range(3)],
        'draft': bank_question('Still a draft', status=S.STATUS_DRAFT),
        'rejected': bank_question('Rejected one', status=S.STATUS_REJECTED),
        'own': bank_question('School A only', organization=a, topic='Sets and Logic'),
        'other': bank_question('School B only', organization=b),
        'theory': bank_question('Structured theory', options=[], question_type=S.TYPE_STRUCTURED),
    }


def stems(paper):
    return {q['question'] for q in paper}


@pytest.mark.django_db
def test_only_published_auto_markable_rows_in_scope_reach_the_paper(world):
    got = stems(get_simulator_questions('WASSCE', 'Mathematics', count=60, seed=1, user=world['student']))
    assert {f'National past {i}' for i in range(6)} <= got
    assert 'School A only' in got
    assert not got & {'Still a draft', 'Rejected one', 'School B only', 'Structured theory'}
    anon = stems(get_simulator_questions('WASSCE', 'Mathematics', count=60, seed=1, user=None))
    assert 'School A only' not in anon and 'National past 0' in anon


@pytest.mark.django_db
def test_source_year_topic_filters(world):
    u = world['student']
    past = get_simulator_questions('WASSCE', 'Mathematics', count=60, seed=2, user=u, source='past')
    assert stems(past) == {f'National past {i}' for i in range(6)} | {'School A only'}
    assert {q['source'] for q in past} == {'past'} and all(q['year'] for q in past)
    ai = get_simulator_questions('WASSCE', 'Mathematics', count=60, seed=2, user=u, source='ai')
    assert stems(ai) == {f'AI practice {i}' for i in range(3)} and {q['source'] for q in ai} == {'ai'}
    y2019 = get_simulator_questions('WASSCE', 'Mathematics', count=60, seed=2, user=u, year=2019)
    assert stems(y2019) == {f'National past {i}' for i in (1, 3, 5)} | {'School A only'}
    trig = get_simulator_questions('WASSCE', 'Mathematics', count=60, seed=2, user=u, topic='Trigonometry')
    assert len(trig) == 60
    assert all(q['strand'] == 'Trigonometry' for q in trig)
    assert {f'National past {i}' for i in range(6)} <= stems(trig)        # plus national JSON trig items
    assert any(q['source'] == 'generated' for q in trig)                  # generators top up to 60


@pytest.mark.django_db
def test_bank_only_subject_appears_and_existing_papers_still_work(world):
    bank_question('Geo item', subject='Geography', topic='Map Reading')
    assert 'Geography' in available_subjects('WASSCE', world['student'])
    nat = get_simulator_questions('WASSCE', 'Physics', count=10, seed=5, user=None)
    assert len(nat) == 10 and {q['source'] for q in nat} == {'national'}


@pytest.mark.django_db
def test_practice_page_shows_filters_labels_and_hides_answers_of_other_schools(world):
    c = Client()
    c.force_login(world['student'])
    r = c.get('/exams/practice/', {'tier': 'WASSCE', 'subject': 'Mathematics', 'source': 'past', 'count': 10})
    html = r.content.decode()
    assert r.status_code == 200
    # Signed-in candidates get the session-based hall: no paper (and no answer
    # keys) in the page, filters come from the catalogue API.
    assert 'School B only' not in html and 'id="cbt-questions"' not in html and 'id="xh-config"' in html
    # Visitors keep the untracked client-side paper with the server-rendered filters.
    anon = Client().get('/exams/practice/', {'tier': 'WASSCE', 'subject': 'Mathematics', 'source': 'past', 'count': 10})
    ahtml = anon.content.decode()
    # Since 2026-11-13 that paper holds no real past-paper questions (it embeds
    # keys for any seed), so the past-only source and year filters fall away.
    assert 'name="topic"' in ahtml and 'value="past" selected' not in ahtml
    assert 'School B only' not in ahtml and '"source": "past"' not in ahtml
    r = c.get('/exams/practice/', {'tier': 'WASSCE', 'subject': 'Mathematics', 'year': '1999'})
    assert r.status_code == 200      # unknown year is dropped, not an error


def _submit(c, paper, cfg, answers, client_id='c-1', **extra):
    body = dict(cfg, client_id=client_id, answers=answers, elapsed=300)
    body.update(extra)
    return c.post('/api/v1/exam-bank/attempts/', body, format='json')


@pytest.mark.django_db
def test_server_grades_by_rebuilding_the_paper(world):
    u = world['student']
    cfg = {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 10, 'paper': '0000beef', 'source': 'past'}
    paper = get_simulator_questions('WASSCE', 'Mathematics', count=10, seed=0xbeef, user=u, source='past')
    right = [{'id': q['id'], 'choice': next(o['text'] for o in q['options'] if o['is_correct'])} for q in paper[:4]]
    wrong = [{'id': q['id'], 'choice': next(o['text'] for o in q['options'] if not o['is_correct'])} for q in paper[4:6]]
    forged = [{'id': 'nat-made-up', 'choice': 'x'}]
    c = APIClient()
    c.force_authenticate(u)
    r = _submit(c, paper, cfg, right + wrong + forged, percentage=100, correct=7)   # client score ignored
    assert r.status_code == 201, r.content
    d = r.json()
    assert (d['total'], d['answered'], d['correct']) == (len(paper), 6, 4)
    assert d['percentage'] == round(400 / len(paper), 1) and d['grade']
    a = ExamPracticeAttempt.objects.get()
    assert a.student == u and a.filters == {'source': 'past'} and a.time_used_seconds == 300
    assert ExamAttemptItem.objects.filter(attempt=a).count() == len(paper)
    assert ExamAttemptItem.objects.filter(attempt=a, question__isnull=False).count() == len(paper)

    replay = _submit(c, paper, cfg, right)               # outbox replays the same client_id
    assert replay.status_code == 200 and replay.json()['replayed'] and replay.json()['correct'] == 4
    assert ExamPracticeAttempt.objects.count() == 1


@pytest.mark.django_db
def test_submission_cannot_reach_another_schools_questions(world):
    u = world['outsider']   # School B
    cfg = {'tier': 'WASSCE', 'subject': 'Mathematics', 'count': 60, 'paper': '00000001'}
    own_a = world['own']
    c = APIClient()
    c.force_authenticate(u)
    # Enough real answers to pass the 20% minimum (a client `timed_out` no
    # longer skips it), plus a forged answer to School A's question.
    paper = get_simulator_questions('WASSCE', 'Mathematics', count=60, seed=1, user=u)
    real = [{'id': q['id'], 'choice': q['options'][0]['text']} for q in paper[:12]]
    r = _submit(c, [], cfg, real + [{'id': f'xb-{own_a.id}', 'choice': 'School A only right'}])
    assert r.status_code == 201, r.content
    assert not ExamAttemptItem.objects.filter(question=own_a).exists()


@pytest.mark.django_db
def test_attempt_validation(world):
    c = APIClient()
    c.force_authenticate(world['student'])
    assert c.post('/api/v1/exam-bank/attempts/', {}, format='json').json()['error_type'] == 'client_id_required'
    assert _submit(c, [], {'tier': 'SAT', 'subject': 'x', 'count': 10, 'paper': '1'}, []).json()['error_type'] == \
        'invalid_tier'
    assert APIClient().post('/api/v1/exam-bank/attempts/', {}, format='json').status_code in (401, 403)


@pytest.mark.django_db
def test_progress_finds_weak_topics_and_recommends_practice(world):
    u = world['student']
    attempt = ExamPracticeAttempt.objects.create(student=u, client_id='p1', exam_type='WASSCE', subject='Mathematics',
                                                 paper_seed='1', total=8, answered=8, correct=4, percentage=50,
                                                 grade='C6')
    later = ExamPracticeAttempt.objects.create(student=u, client_id='p2', exam_type='WASSCE', subject='Mathematics',
                                               paper_seed='2', total=8, answered=8, correct=6, percentage=75,
                                               grade='A1')
    from datetime import timedelta
    ExamPracticeAttempt.objects.filter(pk=later.pk).update(submitted_at=attempt.submitted_at + timedelta(hours=1))
    for i in range(4):
        ExamAttemptItem.objects.create(attempt=attempt, question_key=f't{i}', topic='Trigonometry', answered=True,
                                       is_correct=i == 0)
        ExamAttemptItem.objects.create(attempt=attempt, question_key=f's{i}', topic='Sets and Logic', answered=True,
                                       is_correct=True)
    p = practice.progress(u)
    assert p['total_attempts'] == 2 and p['overall_average'] == 62.5
    assert p['subjects'][0]['trend'] == [50.0, 75.0] and p['subjects'][0]['change'] == 25.0
    assert [t['topic'] for t in p['weak_topics']] == ['Trigonometry']
    rec = p['recommendations'][0]
    assert rec['kind'] == 'weak' and 'topic=Trigonometry' in rec['url'] and 'mode=practice' in rec['url']
    assert any(r['kind'] == 'new' for r in p['recommendations'])
    other = practice.progress(world['outsider'])
    assert other['total_attempts'] == 0

    c = Client()
    c.force_login(u)
    html = c.get('/exams/progress/').content.decode()
    assert 'Trigonometry' in html and 'topic=Trigonometry' in html
    api = APIClient()
    api.force_authenticate(u)
    assert api.get('/api/v1/exam-bank/progress/').json()['weak_topics'][0]['topic'] == 'Trigonometry'


@pytest.mark.django_db
def test_progress_page_requires_login_and_has_empty_state(world):
    assert Client().get('/exams/progress/').status_code == 302
    c = Client()
    c.force_login(world['outsider'])
    assert 'Start a practice paper' in c.get('/exams/progress/').content.decode()
