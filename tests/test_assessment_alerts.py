"""Tests for exam, quiz, and practice alerts and syllabus recommendations."""
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.notifications.models import Notification, NotificationPreference, SmsMessage

User = get_user_model()


@pytest.mark.django_db
def test_notification_assessment_fields_and_preference_sms_sync():
    user = User.objects.create_user(
        username='cand1',
        email='cand1@passmark.test',
        password='Password123!',
        role='student',
        phone='+23276111222',
    )
    assert user.sms_notifications is False

    note = Notification.objects.create(
        recipient=user,
        notification_type=Notification.TYPE_STUDY_RECOMMENDATION,
        title='Topics to review',
        message='Review Quadratic Equations',
        idempotency_key='test-idem-1',
        metadata={'recommendations': [{'topic': 'Algebraic Processes'}]},
        delivered_via_sms=True,
    )
    assert note.notification_type == 'study_recommendation'
    assert note.delivered_via_sms is True
    assert note.metadata['recommendations'][0]['topic'] == 'Algebraic Processes'

    purpose_keys = dict(SmsMessage.PURPOSE_CHOICES)
    assert 'exam_alert' in purpose_keys
    assert 'study_nudge' in purpose_keys

    client = APIClient()
    client.force_authenticate(user=user)
    res = client.get('/api/v1/notification-preferences/')
    assert res.status_code == 200
    assert res.data['email_exam_alerts'] is True
    assert res.data['sms_exam_alerts'] is True
    assert res.data['inapp_study_recommendations'] is True

    patch_res = client.patch(
        '/api/v1/notification-preferences/',
        {'sms_exam_alerts': True, 'sms_study_recommendations': False, 'daily_digest': True},
        format='json',
    )
    assert patch_res.status_code == 200
    user.refresh_from_db()
    assert user.sms_notifications is True

    off_res = client.patch(
        '/api/v1/notification-preferences/',
        {'sms_exam_alerts': False, 'sms_study_recommendations': False},
        format='json',
    )
    assert off_res.status_code == 200
    user.refresh_from_db()
    assert user.sms_notifications is False


@pytest.mark.django_db
def test_analyze_exam_attempt_extracts_weak_topics_subtopics_and_links():
    from decimal import Decimal
    from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt
    from apps.exambank.services.recommendations import analyze_exam_attempt
    from apps.quizzes.models import Quiz

    student = User.objects.create_user(
        username='cand_rec', email='cand_rec@passmark.test', password='Password123!', role='student'
    )
    matching_quiz = Quiz.objects.create(
        title='WASSCE Algebra Mastery Quiz',
        exam_type='WASSCE',
        subject='Mathematics',
        topic='Algebraic Processes',
        is_active=True,
        is_published=True,
    )
    attempt = ExamPracticeAttempt.objects.create(
        student=student,
        client_id='rec-attempt-1',
        exam_type='WASSCE',
        subject='Mathematics',
        mode='exam',
        paper_seed='1234abcd',
        total=4,
        answered=4,
        correct=1,
        percentage=Decimal('25.0'),
        grade='F9',
    )
    ExamAttemptItem.objects.bulk_create([
        ExamAttemptItem(
            attempt=attempt, question_key='q1', topic='Algebraic Processes',
            answered=True, is_correct=False, position=0,
            question_text='Solve the quadratic equation x^2 - 5x + 6 = 0.',
            chosen_answer='x = 1, 6', correct_answer='x = 2, 3',
        ),
        ExamAttemptItem(
            attempt=attempt, question_key='q2', topic='Algebraic Processes',
            answered=True, is_correct=False, position=1,
            question_text='Solve the simultaneous equations 2x + y = 7 and x - y = 2.',
            chosen_answer='x = 1', correct_answer='x = 3, y = 1',
        ),
        ExamAttemptItem(
            attempt=attempt, question_key='q3', topic='Trigonometry',
            answered=True, is_correct=False, position=2,
            question_text='Find the bearing of B from A given sin theta = 0.5.',
            chosen_answer='030', correct_answer='060',
        ),
        ExamAttemptItem(
            attempt=attempt, question_key='q4', topic='Sets and Logic',
            answered=True, is_correct=True, position=3,
            question_text='Find the intersection of sets A and B.',
            chosen_answer='{2}', correct_answer='{2}',
        ),
    ])

    report = analyze_exam_attempt(attempt)
    assert report['needs_improvement'] is True
    topics = [r['topic'] for r in report['recommendations']]
    assert 'Algebraic Processes' in topics
    alg = next(r for r in report['recommendations'] if r['topic'] == 'Algebraic Processes')
    assert alg['accuracy_pct'] == 0.0
    assert 'Quadratic Equations' in alg['subtopics_to_read']
    assert 'Simultaneous Equations' in alg['subtopics_to_read']
    assert 'topic=Algebraic+Processes' in alg['practice_url']
    assert alg['quiz_url'] == f'/quizzes/{matching_quiz.pk}/'
    assert report['summary_line']


@pytest.mark.django_db
def test_analyze_quiz_attempt_and_high_scorer_next_topics():
    from apps.exambank.services.recommendations import analyze_quiz_attempt, student_study_plan
    from apps.quizzes.models import Question, QuestionTag, Quiz, QuizAttempt

    student = User.objects.create_user(
        username='cand_qrec', email='cand_qrec@passmark.test', password='Password123!', role='student'
    )
    quiz = Quiz.objects.create(
        title='Biology Cell & Genetics Quiz',
        exam_type='WASSCE',
        subject='Biology',
        is_active=True,
        is_published=True,
    )
    tag_gen = QuestionTag.objects.create(name='Genetics', slug='genetics')
    q1 = Question.objects.create(
        quiz=quiz,
        question_text='Which process explains osmosis across a cell membrane?',
        question_type=Question.TYPE_MULTIPLE_CHOICE,
        options=[{'text': 'Diffusion of water', 'is_correct': True}, {'text': 'Active pumping', 'is_correct': False}],
        points=1,
        order=1,
    )
    q2 = Question.objects.create(
        quiz=quiz,
        question_text='Define a dominant allele in DNA heredity.',
        question_type=Question.TYPE_SHORT_ANSWER,
        correct_answer='expressed allele',
        points=1,
        order=2,
    )
    q2.tags.add(tag_gen)

    qa = QuizAttempt.objects.create(
        quiz=quiz,
        student=student,
        answers={str(q1.id): {'answer': 'Active pumping'}, str(q2.id): {'answer': 'expressed allele'}},
        attempt_number=1,
    )
    qa.calculate_score()

    res = analyze_quiz_attempt(qa)
    assert res['needs_improvement'] is True
    assert any(r['topic'] == 'Cell Biology' for r in res['recommendations'])
    cell = next(r for r in res['recommendations'] if r['topic'] == 'Cell Biology')
    assert 'Transport Across Membranes' in cell['subtopics_to_read']

    plan = student_study_plan(student)
    assert any(r['topic'] == 'Cell Biology' for r in plan['recommendations'])

    qa2 = QuizAttempt.objects.create(
        quiz=quiz,
        student=student,
        answers={str(q1.id): {'answer': 'Diffusion of water'}, str(q2.id): {'answer': 'expressed allele'}},
        attempt_number=2,
    )
    qa2.calculate_score()
    res_high = analyze_quiz_attempt(qa2)
    assert res_high['needs_improvement'] is False
    assert len(res_high['recommendations']) >= 1
    assert res_high['recommendations'][0]['kind'] == 'next_topic'


@pytest.mark.django_db
def test_dispatch_alert_multichannel_preferences_and_idempotency(settings):
    from django.core import mail
    from django.utils import timezone
    from apps.notifications.services import dispatch_alert

    settings.SMS_BACKEND = 'console'
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    mail.outbox.clear()

    user = User.objects.create_user(
        username='cand_mc',
        email='cand_mc@passmark.test',
        password='Password123!',
        role='student',
        phone='+23276333444',
        phone_verified_at=timezone.now(),
        sms_notifications=True,
    )
    mail.outbox.clear()

    n1 = dispatch_alert(
        user,
        notification_type=Notification.TYPE_EXAM_RESULT,
        title='WASSCE Mathematics Result: 45% (D7)',
        message='Focus on Algebraic Processes. Topics to read: Quadratic Equations.',
        action_url='/exams/progress/',
        action_text='Review Report',
        idempotency_key='exam-mc-test-1',
        metadata={'percentage': 45.0, 'recommendations': [{'topic': 'Algebraic Processes'}]},
        category='exam',
        sms_text='PassMark: WASSCE Maths 45% (D7). Read Quadratic Equations.',
    )
    assert n1 is not None
    n1.refresh_from_db()
    assert n1.delivered_via_email is True
    assert n1.delivered_via_sms is True
    assert len(mail.outbox) == 1
    assert SmsMessage.objects.filter(recipient=user, purpose='exam_alert').count() == 1

    # Duplicate idempotency_key must NOT duplicate notification, email, or SMS
    n_dup = dispatch_alert(
        user,
        notification_type=Notification.TYPE_EXAM_RESULT,
        title='WASSCE Mathematics Result: 45% (D7)',
        message='Duplicate',
        idempotency_key='exam-mc-test-1',
        category='exam',
        sms_text='Duplicate',
    )
    assert n_dup is not None and n_dup.pk == n1.pk
    assert Notification.objects.filter(recipient=user).count() == 1
    assert len(mail.outbox) == 1
    assert SmsMessage.objects.filter(recipient=user).count() == 1

    # Disabling email & SMS preferences keeps In-App but suppresses email & SMS
    pref = NotificationPreference.objects.get(user=user)
    pref.email_exam_alerts = False
    pref.sms_exam_alerts = False
    pref.save()

    n2 = dispatch_alert(
        user,
        notification_type=Notification.TYPE_PRACTICE_RESULT,
        title='Practice Result',
        message='Practice summary',
        idempotency_key='exam-mc-test-2',
        category='exam',
        sms_text='PassMark practice',
    )
    assert n2 is not None
    n2.refresh_from_db()
    assert n2.delivered_via_email is False
    assert n2.delivered_via_sms is False
    assert len(mail.outbox) == 1
    assert SmsMessage.objects.filter(recipient=user).count() == 1


@pytest.mark.django_db
def test_guardian_routing_only_notifies_approved_active_guardians(settings):
    from decimal import Decimal
    from django.utils import timezone
    from apps.accounts.models import GuardianLink
    from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt, ExamSession
    from apps.notifications.services import notify_exam_session_submitted

    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'

    student = User.objects.create_user(
        username='child_g', email='child_g@passmark.test', password='Password123!', role='student',
        first_name='Aminata', last_name='Kamara',
    )
    g_approved = User.objects.create_user(
        username='parent_ok', email='parent_ok@passmark.test', password='Password123!', role='parent'
    )
    g_pending = User.objects.create_user(
        username='parent_pend', email='parent_pend@passmark.test', password='Password123!', role='parent'
    )
    g_rejected = User.objects.create_user(
        username='parent_rej', email='parent_rej@passmark.test', password='Password123!', role='parent'
    )
    GuardianLink.objects.create(guardian=g_approved, student=student, status=GuardianLink.STATUS_APPROVED)
    GuardianLink.objects.create(guardian=g_pending, student=student, status=GuardianLink.STATUS_PENDING)
    GuardianLink.objects.create(guardian=g_rejected, student=student, status=GuardianLink.STATUS_REJECTED)

    attempt = ExamPracticeAttempt.objects.create(
        student=student, client_id='g-test-1', exam_type='WASSCE', subject='Mathematics',
        mode='exam', paper_seed='abcd1234', total=2, answered=2, correct=0,
        percentage=Decimal('0.0'), grade='F9',
    )
    ExamAttemptItem.objects.create(
        attempt=attempt, question_key='q1', topic='Algebraic Processes',
        answered=True, is_correct=False, position=0,
        question_text='Solve the quadratic equation x^2 - 4 = 0.',
        chosen_answer='1', correct_answer='2',
    )
    now = timezone.now()
    sess = ExamSession.objects.create(
        user=student, mode=ExamSession.MODE_EXAM, kind=ExamSession.KIND_SET,
        exam_type='WASSCE', subject='Mathematics', items=[], answers={},
        duration_seconds=600, started_at=now, submitted_at=now,
        status=ExamSession.STATUS_SUBMITTED, total=2, answered=2, correct=0,
        percentage=Decimal('0.0'), grade='F9', attempt=attempt,
    )

    notify_exam_session_submitted(str(sess.pk))

    assert Notification.objects.filter(recipient=student, notification_type=Notification.TYPE_EXAM_RESULT).count() == 1
    assert Notification.objects.filter(recipient=g_approved, notification_type=Notification.TYPE_EXAM_RESULT).count() == 1
    assert Notification.objects.filter(recipient=g_pending).count() == 0
    assert Notification.objects.filter(recipient=g_rejected).count() == 0


@pytest.mark.django_db
def test_sweep_closing_assessments_and_periodic_study_nudges(settings):
    from datetime import timedelta
    from decimal import Decimal
    from django.core.management import call_command
    from django.utils import timezone
    from apps.accounts.models import Group, GroupMember, Organization
    from apps.exambank.models import ExamAttemptItem, ExamMock, ExamPracticeAttempt, ExamSession
    from apps.quizzes.models import Quiz, QuizAttempt

    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    now = timezone.now()

    org = Organization.objects.create(name='Freetown Grammar', slug='fgs-test')
    grp = Group.objects.create(name='SSS 3 Science', slug='sss3-science', organization=org)
    s_todo = User.objects.create_user(
        username='s_todo', email='s_todo@passmark.test', password='Password123!',
        role='student', organization=org, class_level='SSS3',
    )
    s_done = User.objects.create_user(
        username='s_done', email='s_done@passmark.test', password='Password123!',
        role='student', organization=org, class_level='SSS3',
    )
    GroupMember.objects.create(group=grp, user=s_todo, is_active=True)
    GroupMember.objects.create(group=grp, user=s_done, is_active=True)

    mock = ExamMock.objects.create(
        title='WASSCE Physics Closing Mock',
        exam_type='WASSCE',
        subject='Physics',
        question_count=20,
        organization=org,
        target_group=grp,
        opens_at=now - timedelta(days=1),
        closes_at=now + timedelta(hours=6),
        is_active=True,
    )
    ExamSession.objects.create(
        user=s_done, mock=mock, mode=ExamSession.MODE_EXAM, kind=ExamSession.KIND_MOCK,
        exam_type='WASSCE', subject='Physics', items=[], answers={},
        duration_seconds=1200, started_at=now - timedelta(hours=2), submitted_at=now - timedelta(hours=1),
        status=ExamSession.STATUS_SUBMITTED, total=20, answered=20, correct=15,
        percentage=Decimal('75.0'), grade='B2',
    )

    quiz = Quiz.objects.create(
        title='WASSCE Chemistry Deadline Quiz',
        exam_type='WASSCE',
        subject='Chemistry',
        organization=org,
        target_group=grp,
        is_active=True,
        is_published=True,
        available_until=now + timedelta(hours=10),
    )
    QuizAttempt.objects.create(
        quiz=quiz, student=s_done, status=QuizAttempt.STATUS_COMPLETED,
        score=8, max_score=10, percentage=Decimal('80.0'), is_passed=True, attempt_number=1,
    )

    # Give s_todo a weak topic and enable daily_digest
    att = ExamPracticeAttempt.objects.create(
        student=s_todo, client_id='nudge-1', exam_type='WASSCE', subject='Chemistry',
        mode='practice', paper_seed='11223344', total=3, answered=3, correct=0,
        percentage=Decimal('0.0'), grade='F9',
    )
    ExamAttemptItem.objects.create(
        attempt=att, question_key='c1', topic='Stoichiometry',
        answered=True, is_correct=False, position=0,
        question_text='Calculate the molar mass and empirical formula of the compound.',
        chosen_answer='A', correct_answer='B',
    )
    pref, _ = NotificationPreference.objects.get_or_create(user=s_todo)
    pref.daily_digest = True
    pref.last_digest_sent_at = None
    pref.save()

    call_command('send_assessment_alerts')

    # s_todo gets 2 closing alerts (mock + quiz) and 1 study_recommendation nudge
    assert Notification.objects.filter(
        recipient=s_todo, notification_type=Notification.TYPE_ASSESSMENT_ALERT
    ).count() == 2
    nudges = Notification.objects.filter(
        recipient=s_todo, notification_type=Notification.TYPE_STUDY_RECOMMENDATION
    )
    assert nudges.count() == 1
    assert 'Stoichiometry' in nudges.first().message

    # s_done already completed both mock & quiz -> 0 closing alerts
    assert Notification.objects.filter(
        recipient=s_done, notification_type=Notification.TYPE_ASSESSMENT_ALERT
    ).count() == 0

    pref.refresh_from_db()
    assert pref.last_digest_sent_at is not None

    # Running command again immediately must NOT send duplicates
    call_command('send_assessment_alerts')
    assert Notification.objects.filter(
        recipient=s_todo, notification_type=Notification.TYPE_ASSESSMENT_ALERT
    ).count() == 2
    assert Notification.objects.filter(
        recipient=s_todo, notification_type=Notification.TYPE_STUDY_RECOMMENDATION
    ).count() == 1


@pytest.mark.django_db
def test_cbt_session_submit_and_visitor_session_safety(django_capture_on_commit_callbacks):
    from django.utils import timezone
    from apps.accounts.models import GuardianLink
    from apps.exambank.models import ExamSession, ExamVisitor
    from apps.exambank.services import sessions

    student = User.objects.create_user(
        username='cand_sess', email='cand_sess@passmark.test', password='Password123!', role='student'
    )
    parent = User.objects.create_user(
        username='par_sess', email='par_sess@passmark.test', password='Password123!', role='parent'
    )
    GuardianLink.objects.create(guardian=parent, student=student, status=GuardianLink.STATUS_APPROVED)

    now = timezone.now()
    items = [
        {
            'key': 'q-alg-1',
            'question_id': None,
            'question': 'Solve the quadratic equation x^2 - 9 = 0.',
            'options': ['x = 3 or -3', 'x = 9'],
            'correct_index': 0,
            'explanation': 'Difference of two squares.',
            'topic': 'Algebraic Processes',
            'origin': 'national',
        },
        {
            'key': 'q-alg-2',
            'question_id': None,
            'question': 'Solve simultaneous equations x + y = 4 and x - y = 2.',
            'options': ['x = 3, y = 1', 'x = 2, y = 2'],
            'correct_index': 0,
            'explanation': 'Add the two equations.',
            'topic': 'Algebraic Processes',
            'origin': 'national',
        },
    ]
    sess = ExamSession.objects.create(
        user=student,
        mode=ExamSession.MODE_EXAM,
        kind=ExamSession.KIND_SET,
        exam_type='WASSCE',
        subject='Mathematics',
        items=items,
        answers={'q-alg-1': 1, 'q-alg-2': 1},  # both wrong
        duration_seconds=600,
        started_at=now,
        deadline_at=now + timezone.timedelta(minutes=10),
        status=ExamSession.STATUS_ACTIVE,
        entitlement_source='free',
    )

    with django_capture_on_commit_callbacks(execute=True):
        sess, created = sessions.submit(sess)
    assert created is True

    st = sessions.state(sess)
    assert st['result'] is not None
    assert len(st['result']['recommendations']) >= 1
    assert st['result']['recommendations'][0]['topic'] == 'Algebraic Processes'
    assert st['result']['improvement_summary']

    assert Notification.objects.filter(recipient=student, notification_type=Notification.TYPE_EXAM_RESULT).count() == 1
    assert Notification.objects.filter(recipient=parent, notification_type=Notification.TYPE_EXAM_RESULT).count() == 1

    # Re-submitting an already closed session must not create duplicate alerts
    with django_capture_on_commit_callbacks(execute=True):
        _sess2, created2 = sessions.submit(sess)
    assert created2 is False
    assert Notification.objects.filter(recipient=student, notification_type=Notification.TYPE_EXAM_RESULT).count() == 1

    # Anonymous ExamVisitor sitting must submit and render state cleanly with 0 notifications
    visitor = ExamVisitor.objects.create(
        full_name='Guest Candidate',
        contact_kind=ExamVisitor.KIND_EMAIL,
        contact_hash='a' * 64,
        contact_masked='g***@test.com',
        verified_at=now,
    )
    v_sess = ExamSession.objects.create(
        user=None,
        visitor=visitor,
        mode=ExamSession.MODE_EXAM,
        kind=ExamSession.KIND_SET,
        exam_type='WASSCE',
        subject='Mathematics',
        items=items,
        answers={'q-alg-1': 0},
        duration_seconds=600,
        started_at=now,
        deadline_at=now + timezone.timedelta(minutes=10),
        status=ExamSession.STATUS_ACTIVE,
        entitlement_source='free',
    )
    before_total = Notification.objects.count()
    with django_capture_on_commit_callbacks(execute=True):
        v_sess, v_created = sessions.submit(v_sess)
    assert v_created is True
    assert Notification.objects.count() == before_total
    v_state = sessions.state(v_sess)
    assert v_state['result']['recommendations'] == []


@pytest.mark.django_db
def test_practice_record_attempt_triggers_practice_recommendation_alert(django_capture_on_commit_callbacks):
    from apps.exambank.services.practice import record_attempt
    from apps.exambank.services.simulator import get_simulator_questions

    student = User.objects.create_user(
        username='cand_prac', email='cand_prac@passmark.test', password='Password123!', role='student'
    )
    seed = 0x1234ABCD
    paper = get_simulator_questions(exam_tier='WASSCE', subject='Mathematics', count=5, seed=seed, user=student)
    assert len(paper) >= 2
    wrong_answers = []
    for q in paper:
        wrong_opt = next(o['text'] for o in q['options'] if not o['is_correct'])
        wrong_answers.append({'id': q['id'], 'choice': wrong_opt})

    payload = {
        'client_id': 'prac-client-001',
        'tier': 'WASSCE',
        'subject': 'Mathematics',
        'paper': f'{seed:08x}',
        'count': 5,
        'answers': wrong_answers,
        'elapsed': 95,
    }
    with django_capture_on_commit_callbacks(execute=True):
        res = record_attempt(student, payload)
    assert res['created'] is True

    notes = Notification.objects.filter(recipient=student, notification_type=Notification.TYPE_PRACTICE_RESULT)
    assert notes.count() == 1
    assert len(notes.first().metadata.get('recommendations', [])) >= 1

    # Replay same client_id -> idempotent, still 1 notification
    with django_capture_on_commit_callbacks(execute=True):
        res2 = record_attempt(student, payload)
    assert res2['created'] is False
    assert Notification.objects.filter(recipient=student, notification_type=Notification.TYPE_PRACTICE_RESULT).count() == 1


@pytest.mark.django_db
def test_quiz_submit_manual_grading_teacher_alert_then_graded_alert(django_capture_on_commit_callbacks):
    from apps.accounts.models import GuardianLink
    from apps.quizzes.models import Question, Quiz

    teacher = User.objects.create_user(
        username='teach_q', email='teach_q@passmark.test', password='Password123!', role='teacher'
    )
    student = User.objects.create_user(
        username='stud_q', email='stud_q@passmark.test', password='Password123!', role='student'
    )
    parent = User.objects.create_user(
        username='par_q', email='par_q@passmark.test', password='Password123!', role='parent'
    )
    GuardianLink.objects.create(guardian=parent, student=student, status=GuardianLink.STATUS_APPROVED)

    quiz = Quiz.objects.create(
        title='WASSCE Physics Waves & Motion Quiz',
        exam_type='WASSCE',
        subject='Physics',
        quiz_type=Quiz.TYPE_GRADED,
        created_by=teacher,
        is_active=True,
        is_published=True,
    )
    q_mcq = Question.objects.create(
        quiz=quiz,
        question_text='What is the SI unit of velocity and acceleration in motion?',
        question_type=Question.TYPE_MULTIPLE_CHOICE,
        options=[{'text': 'm/s and m/s^2', 'is_correct': True}, {'text': 'kg and N', 'is_correct': False}],
        points=2,
        order=1,
    )
    q_essay = Question.objects.create(
        quiz=quiz,
        question_text='Explain wave frequency, wavelength, and resonance in sound waves.',
        question_type=Question.TYPE_ESSAY,
        points=8,
        order=2,
    )

    s_client = APIClient()
    s_client.force_authenticate(user=student)
    start_res = s_client.post(f'/api/v1/quizzes/{quiz.pk}/start/', {}, format='json')
    assert start_res.status_code == 201
    attempt_id = start_res.data['id']

    with django_capture_on_commit_callbacks(execute=True):
        sub_res = s_client.post(
            f'/api/v1/quizzes/{quiz.pk}/submit/',
            {
                'answers': {
                    str(q_mcq.pk): {'answer': 'kg and N'},
                    str(q_essay.pk): {'answer': 'Frequency is cycles per second.'},
                },
                'time_spent_seconds': 120,
            },
            format='json',
        )
    assert sub_res.status_code == 200
    assert sub_res.data['needs_manual_grading'] is True

    # Teacher notified of grading_needed; student got provisional submission notice; parent NOT yet notified
    assert Notification.objects.filter(recipient=teacher, notification_type=Notification.TYPE_GRADING_NEEDED).count() == 1
    assert Notification.objects.filter(recipient=student, notification_type=Notification.TYPE_QUIZ_RESULT).count() == 1
    assert Notification.objects.filter(recipient=parent, notification_type=Notification.TYPE_QUIZ_RESULT).count() == 0

    # Now teacher grades the essay (low score -> Waves & Motion weak topics!)
    t_client = APIClient()
    t_client.force_authenticate(user=teacher)
    with django_capture_on_commit_callbacks(execute=True):
        grade_res = t_client.post(
            f'/api/v1/quiz-attempts/{attempt_id}/grade/',
            {'question_scores': {str(q_essay.pk): '2.00'}, 'feedback': 'Review resonance definitions.'},
            format='json',
        )
    assert grade_res.status_code == 200
    assert grade_res.data['needs_manual_grading'] is False
    assert len(grade_res.data['recommendations']) >= 1

    # Both student and approved guardian now have the final graded quiz_result + recommendations
    assert Notification.objects.filter(recipient=student, notification_type=Notification.TYPE_QUIZ_RESULT).count() == 2
    assert Notification.objects.filter(recipient=parent, notification_type=Notification.TYPE_QUIZ_RESULT).count() == 1
    parent_note = Notification.objects.filter(recipient=parent, notification_type=Notification.TYPE_QUIZ_RESULT).first()
    assert len(parent_note.metadata.get('recommendations', [])) >= 1


@pytest.mark.django_db
def test_publishing_mock_and_quiz_notifies_target_cohort(django_capture_on_commit_callbacks):
    from apps.accounts.models import Group, GroupMember, Organization

    org = Organization.objects.create(name='Bo School', slug='bo-school-test')
    grp = Group.objects.create(name='BECE JSS 3', slug='bece-jss3', organization=org)
    admin_user = User.objects.create_user(
        username='adm_bo', email='adm_bo@passmark.test', password='Password123!',
        role='admin', organization=org,
    )
    s_in = User.objects.create_user(
        username='s_in_bo', email='s_in_bo@passmark.test', password='Password123!',
        role='student', organization=org, class_level='JSS3',
    )
    s_other = User.objects.create_user(
        username='s_other_bo', email='s_other_bo@passmark.test', password='Password123!',
        role='student',
    )
    GroupMember.objects.create(group=grp, user=s_in, is_active=True)

    client = APIClient()
    client.force_authenticate(user=admin_user)

    # 1. Create active ExamMock for target_group
    with django_capture_on_commit_callbacks(execute=True):
        m_res = client.post(
            '/api/v1/exam-bank/mocks/',
            {
                'title': 'BECE Integrated Science Mock 1',
                'exam_type': 'BECE',
                'subject': 'Integrated Science',
                'question_count': 20,
                'target_group': str(grp.pk),
                'is_active': True,
            },
            format='json',
        )
    assert m_res.status_code == 201, m_res.data
    assert Notification.objects.filter(
        recipient=s_in, notification_type=Notification.TYPE_ASSESSMENT_ALERT, related_object_type='exam_mock'
    ).count() == 1
    assert Notification.objects.filter(recipient=s_other).count() == 0

    # 2. Create draft Quiz (0 alerts), then PATCH is_published=True (1 alert to s_in)
    with django_capture_on_commit_callbacks(execute=True):
        q_res = client.post(
            '/api/v1/quizzes/',
            {
                'title': 'BECE Mathematics Drill',
                'exam_type': 'BECE',
                'subject': 'Mathematics',
                'target_group': str(grp.pk),
                'is_published': False,
            },
            format='json',
        )
    assert q_res.status_code == 201, q_res.data
    quiz_id = q_res.data['id']
    assert Notification.objects.filter(
        recipient=s_in, notification_type=Notification.TYPE_ASSESSMENT_ALERT, related_object_type='quiz'
    ).count() == 0

    with django_capture_on_commit_callbacks(execute=True):
        pub_res = client.patch(
            f'/api/v1/quizzes/{quiz_id}/',
            {'is_published': True},
            format='json',
        )
    assert pub_res.status_code == 200, pub_res.data
    assert Notification.objects.filter(
        recipient=s_in, notification_type=Notification.TYPE_ASSESSMENT_ALERT, related_object_type='quiz'
    ).count() == 1


@pytest.mark.django_db
def test_attempt_report_page_renders_recommendations_and_read_subtopics(client):
    from decimal import Decimal
    from apps.exambank.models import ExamAttemptItem, ExamPracticeAttempt

    student = User.objects.create_user(
        username='cand_ui', email='cand_ui@passmark.test', password='Password123!', role='student'
    )
    attempt = ExamPracticeAttempt.objects.create(
        student=student,
        client_id='ui-attempt-1',
        exam_type='WASSCE',
        subject='Mathematics',
        mode='exam',
        paper_seed='1234abcd',
        total=2,
        answered=2,
        correct=0,
        percentage=Decimal('0.0'),
        grade='F9',
    )
    ExamAttemptItem.objects.create(
        attempt=attempt,
        question_key='q1',
        topic='Algebraic Processes',
        answered=True,
        is_correct=False,
        position=0,
        question_text='Solve the quadratic equation x^2 - 7x + 12 = 0.',
        chosen_answer='x = 1',
        correct_answer='x = 3, 4',
    )

    client.force_login(student)
    resp = client.get(f'/exams/progress/attempts/{attempt.pk}/')
    assert resp.status_code == 200
    html = resp.content.decode('utf-8')
    assert 'data-testid="improvement-recommendations"' in html
    assert 'Algebraic Processes' in html
    assert 'Quadratic Equations' in html
    assert '/exams/practice/?' in html


@pytest.mark.django_db
def test_settings_and_notifications_pages_render_alert_controls(client):
    student = User.objects.create_user(
        username='cand_set_ui', email='cand_set_ui@passmark.test', password='Password123!', role='student'
    )
    client.force_login(student)

    s_resp = client.get('/settings/')
    assert s_resp.status_code == 200
    s_html = s_resp.content.decode('utf-8')
    assert 'id="alert-preferences"' in s_html
    assert 'email_exam_alerts' in s_html
    assert 'sms_exam_alerts' in s_html

    n_resp = client.get('/notifications/')
    assert n_resp.status_code == 200
    n_html = n_resp.content.decode('utf-8')
    assert 'study_recommendation' in n_html
    assert 'exam_result' in n_html
    assert 'subtopics_to_read' in n_html


@pytest.mark.django_db
def test_national_mock_country_sl_publish_and_closing_sweep_filter_by_level():
    from datetime import timedelta
    from django.utils import timezone
    from apps.exambank.models import ExamMock
    from apps.notifications.services import notify_assessment_published, sweep_closing_assessments

    now = timezone.now()
    s_sss3 = User.objects.create_user(
        username='nat_sss3', email='nat_sss3@passmark.test', password='Password123!',
        role='student', class_level='SSS3',
    )
    s_p4 = User.objects.create_user(
        username='nat_p4', email='nat_p4@passmark.test', password='Password123!',
        role='student', class_level='P4',
    )
    mock = ExamMock.objects.create(
        title='Sierra Leone National WASSCE Maths Mock',
        exam_type='WASSCE',
        country='SL',
        subject='Mathematics',
        question_count=40,
        organization=None,
        target_group=None,
        public=True,
        is_active=True,
        opens_at=now - timedelta(hours=2),
        closes_at=now + timedelta(hours=4),
    )

    pub_count = notify_assessment_published('mock', str(mock.pk))
    assert pub_count >= 1
    assert Notification.objects.filter(recipient=s_sss3, related_object_id=str(mock.pk)).count() == 1
    assert Notification.objects.filter(recipient=s_p4, related_object_id=str(mock.pk)).count() == 0

    close_count = sweep_closing_assessments(hours=24)
    assert close_count >= 1
    assert Notification.objects.filter(recipient=s_sss3, related_object_id=str(mock.pk)).count() == 2
    assert Notification.objects.filter(recipient=s_p4, related_object_id=str(mock.pk)).count() == 0


@pytest.mark.django_db
def test_sms_preference_uncheck_does_not_opt_in_and_post_singleton_works():
    user = User.objects.create_user(
        username='sms_optout_u', email='sms_optout_u@passmark.test', password='Password123!',
        role='student', phone='+23276999000',
    )
    assert user.sms_notifications is False

    client = APIClient()
    client.force_authenticate(user=user)

    # Unchecking an SMS toggle while opted out must NEVER flip user.sms_notifications to True
    r1 = client.patch('/api/v1/notification-preferences/', {'sms_study_recommendations': False}, format='json')
    assert r1.status_code == 200
    user.refresh_from_db()
    assert user.sms_notifications is False

    # POST to singleton route must update cleanly (200) rather than 500 IntegrityError
    r_post = client.post('/api/v1/notification-preferences/', {'daily_digest': True}, format='json')
    assert r_post.status_code == 200
    assert r_post.data['daily_digest'] is True


@pytest.mark.django_db
def test_email_uses_core_mailer_skips_pin_invalid_and_email_opt_out(settings):
    from django.core import mail
    from apps.notifications.services import dispatch_alert

    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    pin_child = User.objects.create_user(
        username='kiddo1', email='kiddo1@pin.invalid', password='Password123!',
        role='student', pin_login=True,
    )
    opted_out = User.objects.create_user(
        username='noemail_u', email='noemail_u@passmark.test', password='Password123!',
        role='student',
    )
    opted_out.email_notifications = False
    opted_out.save(update_fields=['email_notifications'])
    mail.outbox.clear()

    n_pin = dispatch_alert(
        pin_child,
        notification_type=Notification.TYPE_PRACTICE_RESULT,
        title='NPSE Practice: 60%',
        message='Keep practising fractions.',
        idempotency_key='pin-child-email-1',
    )
    n_opt = dispatch_alert(
        opted_out,
        notification_type=Notification.TYPE_PRACTICE_RESULT,
        title='WASSCE Practice: 60%',
        message='Keep practising.',
        idempotency_key='optout-email-1',
    )
    assert n_pin is not None and n_pin.delivered_via_email is False
    assert n_opt is not None and n_opt.delivered_via_email is False
    assert len(mail.outbox) == 0


@pytest.mark.django_db
def test_blank_essay_grading_marks_complete_and_practice_quiz_skips_guardian(django_capture_on_commit_callbacks):
    from apps.accounts.models import GuardianLink
    from apps.quizzes.models import Question, Quiz

    teacher = User.objects.create_user(
        username='t_blank', email='t_blank@passmark.test', password='Password123!', role='teacher'
    )
    student = User.objects.create_user(
        username='s_blank', email='s_blank@passmark.test', password='Password123!', role='student'
    )
    parent = User.objects.create_user(
        username='p_blank', email='p_blank@passmark.test', password='Password123!', role='parent'
    )
    GuardianLink.objects.create(guardian=parent, student=student, status=GuardianLink.STATUS_APPROVED)

    quiz = Quiz.objects.create(
        title='Chemistry Electrolysis Practice Essay',
        exam_type='WASSCE',
        subject='Chemistry',
        quiz_type=Quiz.TYPE_PRACTICE,
        created_by=teacher,
        is_active=True,
        is_published=True,
    )
    q_essay = Question.objects.create(
        quiz=quiz,
        question_text='Explain electrolysis of acidified water at cathode and anode electrodes.',
        question_type=Question.TYPE_ESSAY,
        points=10,
        order=1,
    )

    s_client = APIClient()
    s_client.force_authenticate(user=student)
    start_res = s_client.post(f'/api/v1/quizzes/{quiz.pk}/start/', {}, format='json')
    attempt_id = start_res.data['id']

    # Student submits completely empty answers dict {} (left textarea blank)
    with django_capture_on_commit_callbacks(execute=True):
        sub_res = s_client.post(
            f'/api/v1/quizzes/{quiz.pk}/submit/',
            {'answers': {}, 'time_spent_seconds': 30},
            format='json',
        )
    assert sub_res.status_code == 200
    assert sub_res.data['needs_manual_grading'] is True

    # Teacher awards 0.00 to the blank essay
    t_client = APIClient()
    t_client.force_authenticate(user=teacher)
    with django_capture_on_commit_callbacks(execute=True):
        grade_res = t_client.post(
            f'/api/v1/quiz-attempts/{attempt_id}/grade/',
            {'question_scores': {str(q_essay.pk): '0.00'}, 'feedback': 'No answer written.'},
            format='json',
        )
    assert grade_res.status_code == 200
    assert grade_res.data['needs_manual_grading'] is False
    assert any(r['topic'] == 'Electrochemistry' for r in grade_res.data['recommendations'])
    # Practice quiz must NOT notify guardian even when teacher grades it
    assert Notification.objects.filter(recipient=parent, notification_type=Notification.TYPE_QUIZ_RESULT).count() == 0


@pytest.mark.django_db
def test_borderline_failing_score_does_not_claim_strong_performance():
    from apps.exambank.services.recommendations import analyze_quiz_attempt
    from apps.quizzes.models import Question, Quiz, QuizAttempt

    student = User.objects.create_user(
        username='s_border', email='s_border@passmark.test', password='Password123!', role='student'
    )
    quiz = Quiz.objects.create(
        title='Mathematics Trigonometry Pass-70 Quiz',
        exam_type='WASSCE',
        subject='Mathematics',
        topic='Trigonometry',
        passing_score=70,
        is_active=True,
        is_published=True,
    )
    questions = []
    for idx in range(3):
        questions.append(Question.objects.create(
            quiz=quiz,
            question_text=f'Find sin theta and bearing angle item {idx + 1}.',
            question_type=Question.TYPE_MULTIPLE_CHOICE,
            options=[{'text': 'Correct', 'is_correct': True}, {'text': 'Wrong', 'is_correct': False}],
            points=1,
            order=idx + 1,
        ))

    # 2/3 = 66.67% (< 70% passing_score, >= 60% topic accuracy)
    qa = QuizAttempt.objects.create(
        quiz=quiz,
        student=student,
        answers={
            str(questions[0].pk): {'answer': 'Correct'},
            str(questions[1].pk): {'answer': 'Correct'},
            str(questions[2].pk): {'answer': 'Wrong'},
        },
        attempt_number=1,
    )
    qa.calculate_score()
    assert qa.is_passed is False

    res = analyze_quiz_attempt(qa)
    assert res['needs_improvement'] is True
    assert all(r['kind'] != 'next_topic' for r in res['recommendations'])
    assert 'Strong performance' not in res['summary_line']
