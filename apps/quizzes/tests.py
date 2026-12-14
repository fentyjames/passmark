"""Tests for standalone PassMark Online Exam Quizzes (apps.quizzes)."""
from django.contrib.auth import get_user_model
from django.http import Http404
from rest_framework.test import APITestCase

from apps.accounts.models import Group, Organization
from apps.quizzes.models import Question, Quiz

User = get_user_model()


class QuizCreatePermissionTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Quiz Perm Org', slug='quiz-perm-org')
        self.other_org = Organization.objects.create(name='Other Org', slug='quiz-other-org')
        self.foreign_group = Group.objects.create(name='Foreign Group', slug='foreign-grp', organization=self.other_org)
        self.owner = User.objects.create_user(
            email='quiz.owner@perm.test', password='pw12345!',
            role='teacher', organization=self.org)

    def test_teacher_cannot_target_group_in_another_organization(self):
        self.client.force_authenticate(user=self.owner)
        res = self.client.post('/api/v1/quizzes/', {
            'title': 'Nope', 'target_group': str(self.foreign_group.id),
        }, format='json')
        self.assertEqual(res.status_code, 400)

    def test_teacher_can_create_standalone_org_quiz(self):
        self.client.force_authenticate(user=self.owner)
        res = self.client.post('/api/v1/quizzes/', {
            'title': 'WASSCE Maths Quiz', 'exam_type': 'WASSCE', 'subject': 'Mathematics',
        }, format='json')
        self.assertEqual(res.status_code, 201)
        self.assertEqual(str(res.data['organization']), str(self.org.id))

    def test_create_quiz_response_includes_id(self):
        self.client.force_authenticate(user=self.owner)
        res = self.client.post('/api/v1/quizzes/', {'title': 'Has An Id'}, format='json')
        self.assertEqual(res.status_code, 201)
        self.assertIn('id', res.data)
        self.assertTrue(res.data['id'])

    def test_create_quiz_ignores_client_supplied_id(self):
        self.client.force_authenticate(user=self.owner)
        fake_id = '11111111-1111-1111-1111-111111111111'
        res = self.client.post('/api/v1/quizzes/', {
            'id': fake_id, 'title': 'Ignore My Id',
        }, format='json')
        self.assertEqual(res.status_code, 201)
        self.assertNotEqual(res.data['id'], fake_id)


class QuizSameOrgOwnershipTests(APITestCase):
    """A teacher in the same org must not edit/delete another teacher's quiz unless org admin."""

    def setUp(self):
        self.org = Organization.objects.create(name='Quiz Own Org', slug='quiz-own-org')
        self.owner = User.objects.create_user(
            email='quizown.owner@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.other = User.objects.create_user(
            email='quizown.other@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.org_admin = User.objects.create_user(
            email='quizown.admin@perm.test', password='pw12345!',
            role='admin', organization=self.org)
        self.quiz = Quiz.objects.create(organization=self.org, created_by=self.owner, title='Owned Quiz')
        self.global_quiz = Quiz.objects.create(organization=None, created_by=None, title='Global Quiz', is_published=True)

    def test_non_creator_teacher_cannot_update_quiz(self):
        self.client.force_authenticate(user=self.other)
        res = self.client.patch(
            f'/api/v1/quizzes/{self.quiz.id}/', {'title': 'Hijacked'}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_non_creator_teacher_cannot_delete_quiz(self):
        self.client.force_authenticate(user=self.other)
        res = self.client.delete(f'/api/v1/quizzes/{self.quiz.id}/')
        self.assertEqual(res.status_code, 403)

    def test_creator_teacher_can_update_quiz(self):
        self.client.force_authenticate(user=self.owner)
        res = self.client.patch(
            f'/api/v1/quizzes/{self.quiz.id}/', {'title': 'Updated'}, format='json')
        self.assertEqual(res.status_code, 200)

    def test_org_admin_can_update_org_quiz(self):
        self.client.force_authenticate(user=self.org_admin)
        res = self.client.patch(
            f'/api/v1/quizzes/{self.quiz.id}/', {'title': 'Admin Updated'}, format='json')
        self.assertEqual(res.status_code, 200)

    def test_non_platform_teacher_cannot_hijack_global_quiz(self):
        self.client.force_authenticate(user=self.other)
        res = self.client.patch(
            f'/api/v1/quizzes/{self.global_quiz.id}/', {'title': 'Hijacked Global'}, format='json')
        self.assertEqual(res.status_code, 403)


class QuestionViewSetScopingTests(APITestCase):
    def setUp(self):
        from rest_framework.test import APIRequestFactory, force_authenticate
        from apps.quizzes.views import QuestionViewSet

        self.factory = APIRequestFactory()
        self.force_authenticate = force_authenticate
        self.org_a = Organization.objects.create(name='Q Org A', slug='q-org-a')
        self.org_b = Organization.objects.create(name='Q Org B', slug='q-org-b')
        self.teacher_a = User.objects.create_user(
            email='q.teacher.a@test.test', password='pw12345!',
            role='teacher', organization=self.org_a)
        self.teacher_b = User.objects.create_user(
            email='q.teacher.b@test.test', password='pw12345!',
            role='teacher', organization=self.org_b)
        self.student_a = User.objects.create_user(
            email='q.student.a@test.test', password='pw12345!',
            role='student', organization=self.org_a)
        self.platform_admin = User.objects.create_user(
            email='q.platform.admin@test.test', password='pw12345!',
            role='admin', organization=None)
        self.quiz_b = Quiz.objects.create(
            title='Quiz B', organization=self.org_b, created_by=self.teacher_b,
            quiz_type='practice', is_published=True, is_active=True)
        self.question_b = Question.objects.create(
            quiz=self.quiz_b, question_text='Secret?', question_type='short_answer',
            correct_answer='42', points=1, order=1, is_active=True)
        self.QuestionViewSet = QuestionViewSet

    def test_student_in_another_org_cannot_list_questions(self):
        request = self.factory.get('/fake-questions-url/')
        self.force_authenticate(request, user=self.student_a)
        view = self.QuestionViewSet()
        view.action_map = {}
        view.request = view.initialize_request(request)
        view.kwargs = {'quiz_id': str(self.quiz_b.id)}
        view.action = 'list'
        with self.assertRaises(Http404):
            list(view.get_queryset())

    def test_teacher_in_same_org_can_resolve_quiz(self):
        request = self.factory.post('/fake-questions-url/', {}, format='json')
        self.force_authenticate(request, user=self.teacher_b)
        view = self.QuestionViewSet()
        view.action_map = {}
        view.request = view.initialize_request(request)
        view.kwargs = {'quiz_id': str(self.quiz_b.id)}
        quiz = view._get_scoped_quiz()
        self.assertEqual(quiz.id, self.quiz_b.id)

    def test_teacher_in_different_org_cannot_resolve_quiz(self):
        request = self.factory.get('/fake-questions-url/')
        self.force_authenticate(request, user=self.teacher_a)
        view = self.QuestionViewSet()
        view.action_map = {}
        view.request = view.initialize_request(request)
        view.kwargs = {'quiz_id': str(self.quiz_b.id)}
        with self.assertRaises(Http404):
            view._get_scoped_quiz()

    def test_platform_admin_can_create_question_on_global_quiz(self):
        from apps.quizzes.serializers import QuestionCreateSerializer

        quiz_global = Quiz.objects.create(
            title='Global Quiz', organization=None, quiz_type='practice',
            is_published=True, is_active=True)
        request = self.factory.post('/fake-questions-url/', {}, format='json')
        self.force_authenticate(request, user=self.platform_admin)
        view = self.QuestionViewSet()
        view.action_map = {}
        view.request = view.initialize_request(request)
        view.kwargs = {'quiz_id': str(quiz_global.id)}
        view.action = 'create'

        serializer = QuestionCreateSerializer(data={
            'question_text': 'Q?', 'question_type': 'multiple_choice',
            'options': [{'text': 'a', 'is_correct': False}, {'text': 'b', 'is_correct': True}],
            'points': 1, 'order': 1,
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)
        view.perform_create(serializer)
        self.assertEqual(serializer.instance.quiz_id, quiz_global.id)

    def test_non_creator_teacher_denied_on_global_quiz(self):
        from apps.quizzes.serializers import QuestionCreateSerializer
        from rest_framework.exceptions import PermissionDenied

        quiz_global = Quiz.objects.create(
            title='Global Quiz 2', organization=None, quiz_type='practice',
            is_published=True, is_active=True)
        request = self.factory.post('/fake-questions-url/', {}, format='json')
        self.force_authenticate(request, user=self.teacher_a)
        view = self.QuestionViewSet()
        view.action_map = {}
        view.request = view.initialize_request(request)
        view.kwargs = {'quiz_id': str(quiz_global.id)}
        view.action = 'create'

        serializer = QuestionCreateSerializer(data={
            'question_text': 'Q?', 'question_type': 'multiple_choice',
            'options': [{'text': 'a', 'is_correct': False}, {'text': 'b', 'is_correct': True}],
            'points': 1, 'order': 1,
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)
        with self.assertRaises(PermissionDenied):
            view.perform_create(serializer)


class QuestionNestedRouteAndValidationTests(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Q Valid Org', slug='q-valid-org')
        self.teacher = User.objects.create_user(
            email='qvalid.teacher@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.non_owner_teacher = User.objects.create_user(
            email='qvalid.other@perm.test', password='pw12345!',
            role='teacher', organization=self.org)
        self.student = User.objects.create_user(
            email='qvalid.student@perm.test', password='pw12345!',
            role='student', organization=self.org)
        self.quiz = Quiz.objects.create(
            organization=self.org, created_by=self.teacher, title='Valid Quiz', is_published=True)
        self.client.force_authenticate(user=self.teacher)

    def _post(self, payload):
        return self.client.post(
            f'/api/v1/quizzes/{self.quiz.id}/questions/', payload, format='json')

    def test_multiple_choice_needs_at_least_two_options(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'multiple_choice',
            'options': [{'text': 'only one', 'is_correct': True}],
            'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_multiple_choice_needs_exactly_one_correct_option(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'multiple_choice',
            'options': [{'text': 'a', 'is_correct': True}, {'text': 'b', 'is_correct': True}],
            'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_true_false_needs_exactly_two_options(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'true_false',
            'options': [{'text': 'True', 'is_correct': True}, {'text': 'False', 'is_correct': False},
                        {'text': 'Maybe', 'is_correct': False}],
            'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_short_answer_needs_a_correct_answer(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'short_answer',
            'correct_answer': '', 'points': 1, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_zero_points_rejected(self):
        res = self._post({
            'question_text': 'Q?', 'question_type': 'short_answer',
            'correct_answer': 'x', 'points': 0, 'order': 0,
        })
        self.assertEqual(res.status_code, 400)

    def test_answer_visibility_scoped_to_managing_staff(self):
        q = Question.objects.create(
            quiz=self.quiz, question_text='2+2?', question_type='short_answer',
            correct_answer='4', points=1, order=0)

        # Creator teacher sees correct_answer
        res_owner = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/questions/{q.id}/')
        self.assertEqual(res_owner.status_code, 200)
        self.assertEqual(res_owner.data['correct_answer'], '4')

        # Student does NOT see correct_answer
        self.client.force_authenticate(user=self.student)
        res_student = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/questions/{q.id}/')
        self.assertEqual(res_student.status_code, 200)
        self.assertNotIn('correct_answer', res_student.data)

        # Other teacher who doesn't manage quiz does NOT see correct_answer
        self.client.force_authenticate(user=self.non_owner_teacher)
        res_other = self.client.get(f'/api/v1/quizzes/{self.quiz.id}/questions/{q.id}/')
        self.assertEqual(res_other.status_code, 200)
        self.assertNotIn('correct_answer', res_other.data)
