"""Exam practice simulator: bigger question pool, generators, seeded papers,
and organisation scoping of school question banks."""
import random

import pytest
from django.test import Client

from apps.accounts.models import Organization, User
from apps.exambank.services import generators as exam_generators
from apps.exambank.services.simulator import (
    BUILTIN_NATIONAL_QUESTIONS, available_subjects, get_simulator_questions,
)
from apps.quizzes.models import Question, QuestionBank, Quiz


def _assert_well_formed(q):
    texts = [o['text'] for o in q['options']]
    assert len(texts) >= 2 and len(set(texts)) == len(texts), q['question']
    assert sum(1 for o in q['options'] if o['is_correct']) == 1, q['question']
    assert q['question'] and 'strand' in q


def test_builtin_bank_is_large_and_well_formed():
    total = 0
    for tier, subjects in BUILTIN_NATIONAL_QUESTIONS.items():
        assert len(subjects) >= 3, tier
        for subject, items in subjects.items():
            assert len(items) >= 10, (tier, subject)
            stems = [q['question'] for q in items]
            assert len(set(stems)) == len(stems), (tier, subject)
            for q in items:
                _assert_well_formed(q)
                assert len(q['options']) == 4
                assert q['explanation']
            total += len(items)
    assert total >= 150


@pytest.mark.parametrize('tier', sorted(exam_generators.GENERATORS))
def test_every_generator_gives_one_correct_answer_and_distinct_options(tier):
    for fn in exam_generators.GENERATORS[tier]:
        for seed in range(300):
            q = fn(random.Random(seed))
            _assert_well_formed(q)
            assert len(q['options']) == 4, (fn.__name__, seed)


@pytest.mark.django_db
@pytest.mark.parametrize('tier', ['NPSE', 'BECE', 'WASSCE'])
def test_maths_papers_reach_sixty_unique_questions(tier):
    qs = get_simulator_questions(tier, 'Mathematics', count=60, seed=7)
    assert len(qs) == 60
    assert len({q['question'] for q in qs}) == 60
    assert {q['source'] for q in qs} >= {'national', 'generated'}
    for q in qs:
        _assert_well_formed(q)


@pytest.mark.django_db
def test_same_seed_same_paper_new_seed_new_paper():
    a = get_simulator_questions('WASSCE', 'Biology', count=10, seed=42)
    b = get_simulator_questions('WASSCE', 'Biology', count=10, seed=42)
    c = get_simulator_questions('WASSCE', 'Biology', count=10, seed=43)
    assert [q['question'] for q in a] == [q['question'] for q in b]
    assert [o['text'] for o in a[0]['options']] == [o['text'] for o in b[0]['options']]
    assert [q['question'] for q in a] != [q['question'] for q in c]


@pytest.mark.django_db
def test_non_maths_paper_never_repeats_when_count_exceeds_pool():
    # Physics is backed by national bank questions and generator topic banks.
    # Asking for 60 returns 60 distinct questions without repeating stems.
    qs = get_simulator_questions('WASSCE', 'Physics', count=60, seed=1)
    assert len(qs) == 60
    assert len({q['question'] for q in qs}) == 60
    assert {q['source'] for q in qs} >= {'national', 'generated'}


# ── School banks: scoping ──────────────────────────────────────────────

@pytest.fixture
def orgs(db):
    return (Organization.objects.create(name='School A', slug='school-a'),
            Organization.objects.create(name='School B', slug='school-b'))


def _bank(org, is_public, creator=None, title='Bank'):
    return QuestionBank.objects.create(
        organization=org,
        exam_type='WASSCE',
        subject='Agricultural Science',
        topic='Soil Science',
        title=title,
        is_public=is_public,
        created_by=creator,
    )


def _question(bank, text, quiz=None):
    return Question.objects.create(
        bank=bank, quiz=quiz, question_text=text, question_type=Question.TYPE_MULTIPLE_CHOICE,
        options=[{'text': 'Loam', 'is_correct': True}, {'text': 'Clay', 'is_correct': False},
                 {'text': 'Sand', 'is_correct': False}])


@pytest.mark.django_db
def test_school_bank_questions_are_scoped_to_the_viewers_organisation(orgs):
    org_a, org_b = orgs
    student = User.objects.create_user(email='s@a.test', password='x' * 12, role='student', organization=org_a)
    teacher_a = User.objects.create_user(email='t@a.test', password='x' * 12, role='teacher', organization=org_a)
    _question(_bank(org_a, True, teacher_a), 'OWN-ORG-PUBLIC')
    _question(_bank(org_a, False, teacher_a), 'OWN-ORG-PRIVATE')
    _question(_bank(org_b, True), 'OTHER-ORG-PUBLIC')
    quiz = Quiz.objects.create(organization=org_a, title='Graded quiz')
    _question(_bank(org_a, True, teacher_a), 'ATTACHED-TO-QUIZ', quiz=quiz)

    def stems(user):
        return {q['question'] for q in get_simulator_questions(
            'WASSCE', 'Agricultural Science', count=60, seed=3, user=user)}

    assert stems(student) == {'OWN-ORG-PUBLIC'}
    assert stems(teacher_a) == {'OWN-ORG-PUBLIC', 'OWN-ORG-PRIVATE'}
    assert stems(None) == set()
    assert 'Agricultural Science' in available_subjects('WASSCE', student)
    assert 'Agricultural Science' not in available_subjects('WASSCE', None)


@pytest.mark.django_db
def test_anonymous_page_never_contains_school_bank_questions(orgs):
    _question(_bank(orgs[0], True), 'SECRET-SCHOOL-QUESTION')
    c = Client()
    resp = c.get('/exams/practice/?tier=WASSCE&subject=Agricultural%20Science')
    assert resp.status_code == 200
    assert 'SECRET-SCHOOL-QUESTION' not in resp.content.decode()
    paper = c.post('/exams/practice/paper/', {'tier': 'WASSCE', 'subject': 'Agricultural Science'})
    assert 'SECRET-SCHOOL-QUESTION' not in paper.content.decode()


@pytest.mark.django_db
def test_view_honours_count_and_paper_id():
    client = Client()
    resp = client.get('/exams/practice/?tier=BECE&subject=Mathematics&count=40&paper=00c0ffee')
    assert resp.status_code == 200
    assert resp.context['paper_id'] == '00c0ffee'
    assert resp.context['time_limit_seconds'] == 40 * 60
    form = {'tier': 'BECE', 'subject': 'Mathematics', 'count': 40, 'paper': '00c0ffee'}
    first = client.post('/exams/practice/paper/', form).json()
    again = client.post('/exams/practice/paper/', form).json()
    assert len(first['questions']) == 40 and first['paper'] == '00c0ffee'
    assert first['time_limit_seconds'] == 40 * 60
    assert [q['question'] for q in again['questions']] == [q['question'] for q in first['questions']]
    assert again['quota']['used'] == 1   # the same paper again is not counted twice


@pytest.mark.django_db
def test_view_clamps_bad_input():
    resp = Client().get('/exams/practice/?tier=XYZ&subject=Nope&count=999&paper=zzz')
    assert resp.status_code == 200
    assert resp.context['current_tier'] == 'WASSCE'
    assert resp.context['current_subject'] in BUILTIN_NATIONAL_QUESTIONS['WASSCE']
    assert resp.context['current_count'] == 60
