from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from courses.models import Course
from .models import BotChat, BotMessage

User = get_user_model()


def make_user(username):
    return User.objects.create_user(
        username=username,
        email=f'{username}@example.com',
        password='pass12345',
    )


def make_course(instructor, title):
    return Course.objects.create(title=title, instructor=instructor)


class ChatbotAccessTests(TestCase):
    def setUp(self):
        self.instructor = make_user('instructor1')
        self.student = make_user('student1')
        self.course = make_course(self.instructor, 'Course A')
        self.other_course = make_course(self.instructor, 'Course B')

    def _enrolled_only_in_course_a(self):
        return patch(
            'courses.views.is_enrolled_in_course',
            side_effect=lambda user, course: course.id == self.course.id,
        )

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse('chatbot:chatbot_page'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_user_with_access_sees_chatbot_page(self):
        self.client.login(username='student1', password='pass12345')
        with patch('chatbot.views.can_access_chatbot', return_value=True):
            response = self.client.get(reverse('chatbot:chatbot_page'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'chatbot/chatbot.html')
        self.assertFalse(response.context['access_denied'])
        self.assertContains(response, '/chatbot/')

    def test_user_without_access_gets_access_denied(self):
        self.client.login(username='student1', password='pass12345')
        with patch('chatbot.views.can_access_chatbot', return_value=False):
            response = self.client.get(reverse('chatbot:chatbot_page'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['access_denied'])

    def test_not_enrolled_user_redirected_from_course_chatbot(self):
        self.client.login(username='student1', password='pass12345')
        with self._enrolled_only_in_course_a():
            response = self.client.get(
                reverse('chatbot:chatbot_course_page', args=[self.other_course.id])
            )
        self.assertRedirects(
            response, reverse('courses:courses'), fetch_redirect_response=False
        )

    def test_enrolled_student_sees_course_chatbot(self):
        self.client.login(username='student1', password='pass12345')
        with self._enrolled_only_in_course_a():
            response = self.client.get(
                reverse('chatbot:chatbot_course_page', args=[self.course.id])
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['current_course'], self.course)

    def test_post_user_message_creates_course_chat(self):
        self.client.login(username='student1', password='pass12345')
        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.json.return_value = {'choices': [{'text': 'اهلا بيك'}]}
        with self._enrolled_only_in_course_a(), \
                patch('chatbot.views.requests.post', return_value=fake_response):
            response = self.client.post(
                reverse('chatbot:chatbot_course_page', args=[self.course.id]),
                {'user_message': 'ايه هو الدرس الاول؟'},
            )
        self.assertEqual(response.status_code, 200)
        chat = BotChat.objects.get(user=self.student)
        self.assertEqual(chat.course, self.course)
        message = BotMessage.objects.get(chat=chat)
        self.assertEqual(message.user_message, 'ايه هو الدرس الاول؟')
