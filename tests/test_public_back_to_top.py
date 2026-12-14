from django.test import TestCase, Client


class PublicBackToTopTest(TestCase):
    def setUp(self):
        self.client = Client()

    def test_back_to_top_present_on_home_page(self):
        res = self.client.get('/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'id="al-back-to-top"')
        self.assertContains(res, 'Back to top')

    def test_back_to_top_present_on_free_exam_page(self):
        res = self.client.get('/exams/free/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'id="al-back-to-top"')
