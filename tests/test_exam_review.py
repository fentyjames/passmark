"""Missed-question review list, spaced review sittings and bookmarks (services/review.py)."""
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.exambank.models import ExamQuestion, ExamSession, ReviewCard
from apps.exambank.services import review

from .test_exam_sessions import API, T0, _clean_cache, api, clock, shown_index, start, world  # noqa: F401


def _sit(student, world, wrong=(), blank=(), mode='exam', capture=None, **body):
    """Start a sitting on world's paper, answer it (right unless in `wrong`), submit."""
    d = start(student, mode=mode, **body).json()
    by_key = {f'xb-{q.pk}': q for q in world.qs}
    answers = {}
    for it in d['items']:
        q = by_key.get(it['key'])
        if q is None or q in blank:
            continue
        answers[it['key']] = shown_index(d, q, right=q not in wrong)
    c = api(student)
    if mode == 'practice':
        for k, v in answers.items():   # practice answers are final one at a time
            assert c.patch(API + f'sessions/{d["id"]}/answers/', {'answers': {k: v}}, format='json').status_code == 200
    else:
        assert c.patch(API + f'sessions/{d["id"]}/answers/', {'answers': answers}, format='json').status_code == 200
    with capture(execute=True):
        res = c.post(API + f'sessions/{d["id"]}/submit/')
    assert res.status_code == 200, res.json()
    return res.json()


def _card(student, q):
    return ReviewCard.objects.filter(user=student, question=q).first()


def test_wrong_and_blank_answers_in_an_exam_enter_review(world, clock, django_capture_on_commit_callbacks):
    q1, q2, q3, _q4, _q5 = world.qs
    _sit(world.student, world, wrong=[q1], blank=[q2], capture=django_capture_on_commit_callbacks)
    c1, c2 = _card(world.student, q1), _card(world.student, q2)
    assert c1.in_review and c1.box == 0 and c1.times_missed == 1 and c1.last_result == 'wrong'
    assert c2.in_review  # left blank in a timed exam counts as missed
    assert _card(world.student, q3) is None  # right first time: no card
    assert review.due_qs(world.student).count() == 2


def test_blank_in_practice_is_not_a_miss(world, clock, django_capture_on_commit_callbacks):
    q1, q2 = world.qs[0], world.qs[1]
    _sit(world.student, world, wrong=[q1], blank=[q2], mode='practice', kind='set', count=5,
         capture=django_capture_on_commit_callbacks)
    assert _card(world.student, q1).in_review
    assert _card(world.student, q2) is None


def test_review_sitting_promotes_right_answers_and_resets_wrong(world, clock, django_capture_on_commit_callbacks):
    q1, q2 = world.qs[0], world.qs[1]
    _sit(world.student, world, wrong=[q1, q2], capture=django_capture_on_commit_callbacks)
    d = api(world.student).post(API + 'sessions/', {'mode': 'practice', 'kind': 'review', 'exam_type': 'WASSCE',
                                                    'subject': 'Mathematics'}, format='json')
    assert d.status_code == 201, d.json()
    body = d.json()
    assert body['kind'] == 'review' and {i['key'] for i in body['items']} == {f'xb-{q1.pk}', f'xb-{q2.pk}'}
    assert body['title'].startswith('Review')
    # Answer q1 right, q2 wrong.
    c = api(world.student)
    c.patch(API + f'sessions/{body["id"]}/answers/', {'answers': {f'xb-{q1.pk}': shown_index(body, q1)}}, format='json')
    c.patch(API + f'sessions/{body["id"]}/answers/', {'answers': {f'xb-{q2.pk}': shown_index(body, q2, right=False)}},
            format='json')
    with django_capture_on_commit_callbacks(execute=True):
        assert c.post(API + f'sessions/{body["id"]}/submit/').status_code == 200
    c1, c2 = _card(world.student, q1), _card(world.student, q2)
    assert c1.box == 1 and c1.due_at > timezone.now() + timedelta(hours=23) and c1.times_correct == 1
    assert c2.box == 0 and c2.times_missed == 2
    assert review.due_qs(world.student).count() == 1


def test_review_is_practice_only_and_nothing_due_is_a_clean_error(world, clock):
    c = api(world.student)
    r = c.post(API + 'sessions/', {'mode': 'exam', 'kind': 'review', 'exam_type': 'WASSCE',
                                   'subject': 'Mathematics'}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'review_practice_only'
    r = c.post(API + 'sessions/', {'mode': 'practice', 'kind': 'review', 'exam_type': 'WASSCE',
                                   'subject': 'Mathematics'}, format='json')
    assert r.status_code == 400 and r.json()['error_type'] == 'nothing_due'


def test_leitner_graduates_after_the_last_box(world):
    q = world.qs[0]
    card = ReviewCard.objects.create(user=world.student, question=q, exam_type='WASSCE', subject='Mathematics',
                                     in_review=True, box=0, due_at=timezone.now())
    now = timezone.now()
    for expected_days in review.REVIEW_INTERVAL_DAYS:
        review._promote(card, now)
        assert card.in_review and (card.due_at - now).days == expected_days
    review._promote(card, now)
    assert not card.in_review and card.mastered_at == now and card.due_at is None


def test_ingest_is_idempotent(world, clock, django_capture_on_commit_callbacks):
    _sit(world.student, world, wrong=[world.qs[0]], capture=django_capture_on_commit_callbacks)
    attempt_id = ExamSession.objects.get().attempt_id
    assert review.ingest_attempt(attempt_id) == 0
    assert _card(world.student, world.qs[0]).times_missed == 1


def test_bookmark_in_a_running_exam_never_reveals_the_answer(world, clock):
    d = start(world.student).json()
    key = d['items'][0]['key']
    c = api(world.student)
    r = c.post(API + 'review/bookmark/', {'key': key, 'bookmarked': True}, format='json')
    assert r.status_code == 200 and r.json()['bookmarked'] is True
    state = c.get(API + f'sessions/{d["id"]}/').json()
    assert next(i for i in state['items'] if i['key'] == key)['bookmarked'] is True
    rows = c.get(API + 'review/?tab=bookmarked').json()['results']
    assert len(rows) == 1 and rows[0]['correct_answer'] == '' and rows[0]['explanation'] == ''
    # Unbookmark
    c.post(API + 'review/bookmark/', {'key': key, 'bookmarked': False}, format='json')
    assert c.get(API + 'review/?tab=bookmarked').json()['results'] == []


def test_bookmark_refuses_questions_out_of_scope(world):
    other = ExamQuestion.objects.filter(organization=world.b).first()
    c = api(world.student)
    assert c.post(API + 'review/bookmark/', {'question_id': str(other.pk)}, format='json').status_code == 404
    assert c.post(API + 'review/bookmark/', {'question_id': 'nope'}, format='json').status_code == 400
    assert api().post(API + 'review/bookmark/', {'question_id': str(other.pk)}, format='json').status_code in (401, 403)


def test_list_summary_dismiss_and_unpublished_questions_drop_out(world, clock, django_capture_on_commit_callbacks):
    q1, q2 = world.qs[0], world.qs[1]
    _sit(world.student, world, wrong=[q1, q2], capture=django_capture_on_commit_callbacks)
    c = api(world.student)
    body = c.get(API + 'review/').json()
    assert body['summary']['due_total'] == 2
    assert body['summary']['groups'] == [{'exam_type': 'WASSCE', 'subject': 'Mathematics', 'in_review': 2, 'due': 2}]
    row = next(r for r in body['results'] if r['question_id'] == str(q1.pk))
    assert row['correct_answer'] == next(o['text'] for o in q1.options if o['is_correct'])
    assert c.post(API + 'review/dismiss/', {'question_id': str(q1.pk)}, format='json').status_code == 200
    assert c.get(API + 'review/').json()['summary']['due_total'] == 1
    ExamQuestion.objects.filter(pk=q2.pk).update(status=ExamQuestion.STATUS_DRAFT)
    assert c.get(API + 'review/').json()['summary']['due_total'] == 0
    # Another student's cards are never listed.
    assert api(world.classmate).get(API + 'review/').json()['summary']['in_review_total'] == 0


def test_review_page_and_dashboard_card(world, clock, client, django_capture_on_commit_callbacks):
    _sit(world.student, world, wrong=[world.qs[0]], capture=django_capture_on_commit_callbacks)
    client.force_login(world.student)
    page = client.get('/exams/review/')
    assert page.status_code == 200 and 'rv-summary' in page.content.decode()
    dash = client.get('/dashboard/').content.decode()
    assert 'data-review-due' in dash and '/exams/review/' in dash
