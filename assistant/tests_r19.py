# assistant/tests_r19.py
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from courses.models import Course, CourseEnrollment, Lesson, Section
from marketplace.models import Enrollment as MarketEnrollment

NOT_CONFIGURED = 'المساعد الذكي لسه مش متفعل'
AI_TITLE = 'ملخص من المساعد'
AI_ERROR = 'مقدرناش نعمل الملخص الذكي'
AI_QUOTA = 'رصيد المساعد الذكي لليوم خلص'

PLAN_PROVIDER = 'assistant.services.call_plan_provider'


@override_settings(
    GEMINI_API_KEY='test-key',
    ASSISTANT_PLAN_DAILY_LIMIT=50,
    ASSISTANT_DAILY_USER_LIMIT=50,
    ASSISTANT_DAILY_GLOBAL_LIMIT=500,
)
class StudyPlanAITests(TestCase):
    def course(self, title, lessons):
        course = Course.objects.create(
            title=title, description='d', instructor=self.teacher.username)
        section = Section.objects.create(course=course, title='S')
        for i, name in enumerate(lessons):
            Lesson.objects.create(
                section=section, title=name, lesson_type='text', content='x', order=i)

        return course

    def setUp(self):
        users = get_user_model().objects
        self.teacher = users.create_user(username='sp-teacher', role='instructor')
        self.student = users.create_user(username='sp-student')
        self.a = self.course('Alpha', ['Alpha-L1', 'Alpha-L2'])
        CourseEnrollment.objects.create(user=self.student, course=self.a)
        MarketEnrollment.objects.create(
            student=self.student, course=self.a, source='admin', is_active=True)
        self.client.force_login(self.student)

    def _url(self):
        return reverse('assistant:study_plan')

    def test_plain_post_never_calls_the_provider(self):
        with patch(PLAN_PROVIDER) as provider:
            response = self.client.post(self._url(), {})
        self.assertEqual(response.status_code, 200)
        provider.assert_not_called()
        self.assertNotContains(response, AI_TITLE)
        self.assertNotContains(response, NOT_CONFIGURED)
        self.assertNotContains(response, AI_ERROR)

    @override_settings(GEMINI_API_KEY=None)
    def test_without_a_key_shows_the_friendly_line(self):
        with patch(PLAN_PROVIDER) as provider:
            response = self.client.post(self._url(), {'with_ai': '1'})
        self.assertEqual(response.status_code, 200)
        provider.assert_not_called()
        self.assertContains(response, NOT_CONFIGURED)

        self.assertNotContains(response, AI_TITLE)

    def test_ai_text_is_rendered(self):
        text = 'ذاكر الدرس الأول النهاردة\nراجع التاني بكرة'
        with patch(PLAN_PROVIDER, return_value=text) as provider:
            response = self.client.post(self._url(), {'with_ai': '1'})
        self.assertEqual(response.status_code, 200)
        provider.assert_called_once()
        self.assertContains(response, AI_TITLE)
        self.assertContains(response, 'ذاكر الدرس الأول النهاردة')
        self.assertContains(response, 'راجع التاني بكرة')

    def test_payload_has_titles_but_no_identity(self):
        self.student.email = 'sp-student@example.test'
        self.student.save()
        with patch(PLAN_PROVIDER, return_value='خطة') as provider:
            self.client.post(self._url(), {'with_ai': '1'})
        provider.assert_called_once()
        system_text, user_text = provider.call_args[0]
        sent = system_text + user_text
        self.assertIn('Alpha-L1', user_text)
        self.assertNotIn('sp-student', sent)
        self.assertNotIn('sp-teacher', sent)
        self.assertNotIn('@', sent)

    def test_provider_failure_keeps_the_local_plan(self):
        with patch(PLAN_PROVIDER, side_effect=RuntimeError('boom')):
            response = self.client.post(self._url(), {'with_ai': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Alpha-L1')
        self.assertContains(response, AI_ERROR)
        self.assertNotContains(response, AI_TITLE)


    def test_raw_markup_from_the_provider_is_escaped(self):
        with patch(PLAN_PROVIDER, return_value='<script>alert(1)</script>'):
            response = self.client.post(self._url(), {'with_ai': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '<script>alert(1)</script>')
        self.assertContains(response, '&lt;script&gt;')

    @override_settings(ASSISTANT_DAILY_USER_LIMIT=0)
    def test_exhausted_budget_refuses_the_ai_call_but_keeps_the_plan(self):
        with patch(PLAN_PROVIDER) as provider:
            response = self.client.post(self._url(), {'with_ai': '1'})
        self.assertEqual(response.status_code, 200)
        provider.assert_not_called()
        self.assertContains(response, AI_QUOTA)
        self.assertContains(response, 'Alpha-L1')
        self.assertNotContains(response, AI_TITLE)
