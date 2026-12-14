"""TDD tests for PassMark Online standalone Exam Quizzes, ExamQuestion bank import, premium quiz gating, and unified reporting."""
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import resolve, reverse
from django.utils import timezone
from rest_framework.test import APIClient

User = get_user_model()


@pytest.mark.django_db
def test_standalone_exam_quiz_bank_import_entitlement_and_unified_report():
    from apps.exambank.models import ExamAccessGrant, ExamQuestion
    from apps.exambank.services import reports
    from apps.quizzes.models import Quiz

    teacher = User.objects.create_user(
        email='quiz.teacher@passmark.test',
        password='Password@123',
        first_name='Kwame',
        last_name='Mensah',
        role='admin',
        is_staff=True,
    )
    student = User.objects.create_user(
        email='quiz.student@passmark.test',
        password='Password@123',
        first_name='Chinedu',
        last_name='Okafor',
        role='student',
    )

    # Seed 2 published JAMB Physics questions in ExamQuestion bank
    ExamQuestion.objects.create(
        exam_type='JAMB',
        country='NG',
        subject='Physics',
        topic='Mechanics',
        year=2025,
        stem='What is the SI unit of force?',
        options=[
            {'text': 'Joule', 'is_correct': False},
            {'text': 'Newton', 'is_correct': True},
            {'text': 'Watt', 'is_correct': False},
            {'text': 'Pascal', 'is_correct': False},
        ],
        answer_status=ExamQuestion.ANSWER_VERIFIED,
        status=ExamQuestion.STATUS_PUBLISHED,
        content_hash='jamb_phy_001',
    )
    ExamQuestion.objects.create(
        exam_type='JAMB',
        country='NG',
        subject='Physics',
        topic='Mechanics',
        year=2025,
        stem='Acceleration is the rate of change of:',
        options=[
            {'text': 'Velocity', 'is_correct': True},
            {'text': 'Displacement', 'is_correct': False},
        ],
        answer_status=ExamQuestion.ANSWER_VERIFIED,
        status=ExamQuestion.STATUS_PUBLISHED,
        content_hash='jamb_phy_002',
    )

    # 1. Create standalone premium Exam Quiz (zero course/module/lesson)
    client = APIClient()
    client.force_authenticate(user=teacher)
    create_resp = client.post(
        '/api/v1/quizzes/',
        {
            'title': 'JAMB Physics Mechanics Drill',
            'description': 'High-yield JAMB mechanics topic quiz',
            'quiz_type': Quiz.TYPE_GRADED,
            'exam_type': 'JAMB',
            'country': 'NG',
            'subject': 'Physics',
            'topic': 'Mechanics',
            'access_tier': 'premium',
            'time_limit_minutes': 15,
            'passing_score': '50.00',
            'is_published': True,
        },
        format='json',
    )
    assert create_resp.status_code == 201, create_resp.data
    quiz_id = create_resp.data['id']

    # 2. Import published questions from apps.exambank into this Quiz
    imp_resp = client.post(
        f'/api/v1/quizzes/{quiz_id}/import-from-exambank/',
        {'exam_type': 'JAMB', 'subject': 'Physics', 'topic': 'Mechanics', 'count': 2},
        format='json',
    )
    assert imp_resp.status_code == 200, imp_resp.data
    assert imp_resp.data['questions_added'] == 2

    # 3. Student without subscription/grant is blocked from premium quiz
    student_client = APIClient()
    student_client.force_authenticate(user=student)
    blocked = student_client.post(f'/api/v1/quizzes/{quiz_id}/start/', {}, format='json')
    assert blocked.status_code == 403
    assert blocked.data.get('error_type') == 'subscription_required'

    # 4. Grant an attempt pack (2 attempts) -> consumes 1 attempt on start, submits cleanly
    now = timezone.now()
    grant = ExamAccessGrant.objects.create(
        user=student,
        source=ExamAccessGrant.SOURCE_PAYMENT,
        attempts_allowed=2,
        attempts_used=0,
        exam_types=['JAMB'],
        starts_at=now,
        expires_at=now + timedelta(days=30),
    )

    started = student_client.post(f'/api/v1/quizzes/{quiz_id}/start/', {}, format='json')
    assert started.status_code == 201, started.data
    grant.refresh_from_db()
    assert grant.attempts_used == 1

    quiz_detail = student_client.get(f'/api/v1/quizzes/{quiz_id}/').data
    q_list = quiz_detail['questions']
    assert len(q_list) == 2
    answers = {}
    for q in q_list:
        if 'SI unit' in q['question_text']:
            answers[q['id']] = {'answer': 'Newton'}
        else:
            answers[q['id']] = {'answer': 'Velocity'}

    submitted = student_client.post(
        f'/api/v1/quizzes/{quiz_id}/submit/',
        {'answers': answers, 'time_spent_seconds': 95},
        format='json',
    )
    assert submitted.status_code == 200, submitted.data
    assert float(submitted.data['percentage']) == 100.0

    # 5. Unified student report includes standalone quiz performance and generates PassMark Online PDF & XLSX
    summary = reports.student_summary(student)
    assert summary['quiz_count'] == 1
    assert summary['quiz_average'] == 100.0

    pdf_bytes = reports.student_pdf(student, generated_by=student)
    assert pdf_bytes.startswith(b'%PDF-')
    assert b'/Author (PassMark Online)' in pdf_bytes

    sheets = reports.student_sheets(student)
    sheet_names = [s[0] for s in sheets]
    assert 'Quizzes' in sheet_names
    quiz_sheet_rows = next(s[2] for s in sheets if s[0] == 'Quizzes')
    assert len(quiz_sheet_rows) == 1
    assert quiz_sheet_rows[0][3] == 'JAMB Physics Mechanics Drill'


@pytest.mark.django_db
def test_target_group_scoping_seven_question_types_and_cohort_quiz_reporting():
    from apps.accounts.models import Group, GroupMember, Organization
    from apps.exambank.models import ExamPracticeAttempt
    from apps.exambank.services import reports
    from apps.quizzes.models import Quiz

    school = Organization.objects.create(
        name='Bo Government Secondary School',
        slug='bgss',
        code='BGSS',
        institution_type='secondary',
    )
    cohort = Group.objects.create(name='SS3 Science Cohort', slug='ss3-science', organization=school)
    teacher = User.objects.create_user(
        email='teacher@bgss.edu.sl',
        password='Password@123',
        first_name='Mariatu',
        last_name='Sesay',
        role='teacher',
        organization=school,
    )
    in_cohort = User.objects.create_user(
        email='member@bgss.edu.sl',
        password='Password@123',
        first_name='Ibrahim',
        last_name='Koroma',
        role='student',
        organization=school,
    )
    outsider_same_org = User.objects.create_user(
        email='other@bgss.edu.sl',
        password='Password@123',
        first_name='Fatmata',
        last_name='Bangura',
        role='student',
        organization=school,
    )
    GroupMember.objects.create(group=cohort, user=in_cohort, is_active=True)

    t_client = APIClient()
    t_client.force_authenticate(user=teacher)

    # Teacher authors a group-scoped quiz
    q_resp = t_client.post(
        '/api/v1/quizzes/',
        {
            'title': 'WASSCE Chemistry Cohort Test',
            'quiz_type': Quiz.TYPE_GRADED,
            'exam_type': 'WASSCE',
            'country': 'SL',
            'subject': 'Chemistry',
            'topic': 'Stoichiometry',
            'target_group': str(cohort.id),
            'access_tier': 'free',
            'passing_score': '50.00',
            'is_published': True,
        },
        format='json',
    )
    assert q_resp.status_code == 201, q_resp.data
    quiz_id = q_resp.data['id']

    # Author all 7 question types (including 'mcq' alias -> multiple_choice)
    payloads = [
        {
            'question_text': 'Molar volume at STP is 22.4 dm3?',
            'question_type': 'true_false',
            'options': [{'text': 'True', 'is_correct': True}, {'text': 'False', 'is_correct': False}],
            'points': '1.00',
            'order': 1,
        },
        {
            'question_text': 'Avogadro constant symbol:',
            'question_type': 'mcq',
            'options': [{'text': 'NA', 'is_correct': True}, {'text': 'R', 'is_correct': False}],
            'points': '1.00',
            'order': 2,
        },
        {
            'question_text': 'Chemical symbol for Sodium:',
            'question_type': 'short_answer',
            'correct_answer': 'Na',
            'points': '1.00',
            'order': 3,
        },
        {
            'question_text': 'Water chemical formula is ____.',
            'question_type': 'fill_blank',
            'correct_answer': 'H2O',
            'points': '1.00',
            'order': 4,
        },
        {
            'question_text': 'Match element to group:',
            'question_type': 'matching',
            'rubric': {'pairs': {'Na': 'Group 1', 'Cl': 'Group 17'}},
            'points': '2.00',
            'order': 5,
        },
        {
            'question_text': 'Explain Gay-Lussac law of combining volumes.',
            'question_type': 'essay',
            'points': '2.00',
            'order': 6,
        },
        {
            'question_text': 'Write Python expression for moles = mass / molar_mass.',
            'question_type': 'code',
            'points': '2.00',
            'order': 7,
        },
    ]
    q_ids = []
    for p in payloads:
        r = t_client.post(f'/api/v1/quizzes/{quiz_id}/questions/', p, format='json')
        assert r.status_code == 201, r.data
        q_ids.append(r.data['id'] if 'id' in r.data else None)

    # Outsider student in same school but NOT in target_group cannot see quiz
    out_client = APIClient()
    out_client.force_authenticate(user=outsider_same_org)
    assert out_client.get(f'/api/v1/quizzes/{quiz_id}/').status_code == 404

    # Cohort member sees, takes, and submits quiz
    mem_client = APIClient()
    mem_client.force_authenticate(user=in_cohort)
    detail = mem_client.get(f'/api/v1/quizzes/{quiz_id}/')
    assert detail.status_code == 200
    questions = detail.data['questions']
    assert len(questions) == 7

    assert mem_client.post(f'/api/v1/quizzes/{quiz_id}/start/', {}, format='json').status_code == 201
    by_order = {q['order']: q['id'] for q in questions}
    sub = mem_client.post(
        f'/api/v1/quizzes/{quiz_id}/submit/',
        {
            'answers': {
                by_order[1]: {'answer': 'True'},
                by_order[2]: {'answer': 'NA'},
                by_order[3]: {'answer': 'Na'},
                by_order[4]: {'answer': 'H2O'},
                by_order[5]: {'pairs': {'Na': 'Group 1', 'Cl': 'Group 17'}},
                by_order[6]: {'answer': 'Gases react in simple whole number ratios by volume.'},
                by_order[7]: {'answer': 'moles = mass / molar_mass'},
            },
            'time_spent_seconds': 180,
        },
        format='json',
    )
    assert sub.status_code == 200, sub.data
    # Auto-graded 6/10 points before teacher grades essay & code
    assert float(sub.data['score']) == 6.0
    attempt_id = sub.data['id']

    # Teacher grades essay + code (+4 points -> 10/10 = 100%)
    graded = t_client.post(
        f'/api/v1/quiz-attempts/{attempt_id}/grade/',
        {
            'question_scores': {by_order[6]: '2.00', by_order[7]: '2.00'},
            'feedback': 'Excellent stoichiometry mastery.',
        },
        format='json',
    )
    assert graded.status_code == 200, graded.data
    assert float(graded.data['percentage']) == 100.0

    # Seed 1 CBT ExamPracticeAttempt for the same cohort student and verify unified class/cohort report
    ExamPracticeAttempt.objects.create(
        student=in_cohort,
        client_id='cbt-bgss-1',
        exam_type='WASSCE',
        subject='Chemistry',
        mode='exam',
        paper_seed='1',
        total=10,
        answered=10,
        correct=8,
        percentage=80,
        grade='B2',
    )

    cbt_qs = reports.class_rows(teacher, exam_type='WASSCE')
    quiz_qs = reports.class_quiz_rows(teacher, exam_type='WASSCE')
    assert cbt_qs.count() == 1
    assert quiz_qs.count() == 1

    class_sheets = reports.class_sheets(cbt_qs, quiz_qs=quiz_qs)
    assert 'Quizzes' in [s[0] for s in class_sheets]

    class_pdf = reports.class_pdf(cbt_qs, generated_by=teacher, quiz_qs=quiz_qs)
    assert class_pdf.startswith(b'%PDF-')
    assert b'/Author (PassMark Online)' in class_pdf


def test_standalone_quiz_and_reports_web_routes_registered():
    assert reverse('quizzes-list') == '/quizzes/'
    assert reverse('teach-quizzes') == '/teach/quizzes/'
    assert reverse('reports') == '/reports/'
    match = resolve('/quizzes/11111111-1111-1111-1111-111111111111/')
    assert match.url_name == 'quiz-take'
