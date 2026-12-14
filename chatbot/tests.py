from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from courses.models import Course
from .models import BotChat, BotMessage

User = get_user_model()

import sys

from django.test import override_settings

from courses.models import Lesson, LessonAttachment, Section

from . import services

CHAT_URL = '/chatbot/'
MESSAGE_FIELD = 'message'


def fake_genai_modules(text='رد تجريبي'):
    genai = MagicMock()
    genai.GenerativeModel.return_value.generate_content.return_value.text = text
    google = MagicMock()
    google.generativeai = genai
    return genai, {'google': google, 'google.generativeai': genai}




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
        with self._enrolled_only_in_course_a(), \
                patch('chatbot.services.answer', return_value='اهلا بيك'):
            response = self.client.post(
                reverse('chatbot:chatbot_course_page', args=[self.course.id]),
                {'user_message': 'ايه هو الدرس الاول؟'},
            )
        self.assertEqual(response.status_code, 200)
        chat = BotChat.objects.get(user=self.student)
        self.assertEqual(chat.course, self.course)
        message = BotMessage.objects.get(chat=chat)
        self.assertEqual(message.user_message, 'ايه هو الدرس الاول؟')


class ChatbotBaseTestCase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username='student1', email='student1@example.com', password='pass12345'
        )
        self.other_user = User.objects.create_user(
            username='student2', email='student2@example.com', password='pass12345'

        )
        self.course = Course.objects.create(
            title='كورس بايثون', description='أساسيات', instructor='أحمد'
        )
        self.other_course = Course.objects.create(
            title='كورس جافاسكريبت', description='أساسيات', instructor='منى'
        )
        section = Section.objects.create(course=self.course, title='البداية', order=1)
        other_section = Section.objects.create(
            course=self.other_course, title='المقدمة', order=1
        )
        self.lesson = Lesson.objects.create(
            section=section, title='المتغيرات في بايثون', order=1
        )
        Lesson.objects.create(section=other_section, title='الدوال في جافاسكريبت', order=1)


class CourseContextTests(ChatbotBaseTestCase):
    def test_contains_real_lesson_title(self):
        context = services.course_context(self.user, self.course)
        self.assertIn('المتغيرات في بايثون', context)

    def test_excludes_other_course_lessons(self):
        context = services.course_context(self.user, self.other_course)
        self.assertNotIn('المتغيرات في بايثون', context)

    def test_excludes_other_students_attachments(self):
        LessonAttachment.objects.create(
            lesson=self.lesson,
            user=self.other_user,
            file_url='https://example.com/PRIVATE-NOTE.pdf',
            description='PRIVATE-NOTE',

            is_instructor_upload=False,
        )
        context = services.course_context(self.user, self.course)
        self.assertNotIn('PRIVATE-NOTE', context)


class AnswerTests(ChatbotBaseTestCase):
    @override_settings(GEMINI_API_KEY='')
    def test_missing_key(self):
        genai, modules = fake_genai_modules()
        with patch.dict(sys.modules, modules):
            with self.assertRaises(services.ChatbotError) as caught:
                services.answer('سؤال', [], self.user, course=self.course)
        self.assertEqual(caught.exception.code, 'no_key')
        genai.configure.assert_not_called()

    @override_settings(GEMINI_API_KEY='test-key')
    def test_empty_response(self):
        genai, modules = fake_genai_modules(text='')
        with patch.dict(sys.modules, modules):
            with self.assertRaises(services.ChatbotError) as caught:
                services.answer('سؤال', [], self.user, course=self.course)
        self.assertEqual(caught.exception.code, 'empty')
        genai.GenerativeModel.return_value.generate_content.assert_called_once()

    @override_settings(GEMINI_API_KEY='test-key')
    def test_sends_course_context_without_real_http(self):
        genai, modules = fake_genai_modules()
        with patch.dict(sys.modules, modules), \
                patch('requests.sessions.Session.request') as http:
            result = services.answer('سؤال', [], self.user, course=self.course)
        self.assertEqual(result, 'رد تجريبي')

        instruction = genai.GenerativeModel.call_args.kwargs['system_instruction']
        self.assertIn('المتغيرات في بايثون', instruction)
        genai.GenerativeModel.return_value.generate_content.assert_called_once()
        http.assert_not_called()


@patch('chatbot.views.can_access_chatbot', return_value=True)
class ChatbotViewTests(ChatbotBaseTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def _send(self):
        return self.client.post(
            CHAT_URL,
            {MESSAGE_FIELD: 'سؤال'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

    def test_chatbot_error_returns_200_with_arabic_message(self, _access):
        with patch(
            'chatbot.services.answer',
            side_effect=services.ChatbotError('network'),
        ) as mocked:
            response = self._send()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()['error'], services.ChatbotError.MESSAGES['network']
        )
        mocked.assert_called_once()

    @override_settings(CHATBOT_DAILY_LIMIT=20)

    def test_message_21_is_rejected(self, _access):
        with patch('chatbot.services.answer', return_value='رد') as mocked:
            for _ in range(20):
                self.assertEqual(self._send().status_code, 200)
            response = self._send()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(mocked.call_count, 20)


from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from chatbot.services import answer, build_context, platform_context
from competitions.models import Competition
from groups.models import TeacherGroup
from mentorship.models import MentorshipGroup
from skills_market.models import Service, Skill
from workshops.models import LiveSession


@override_settings(CHATBOT_CONTEXT_MAX_CHARS=10000)
class PlatformContextTests(TestCase):
    ACTIVE_NAMES = (
        'Django Workshop',
        'Code Contest',
        'Physics Group',
        'Logo Design',
        'Career Mentors',
    )
    HIDDEN_NAMES = (
        'Hidden Workshop',
        'Hidden Contest',
        'Hidden Group',
        'Hidden Service',
        'Private Mentors',
    )


    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.teacher = User.objects.create_user(
            username='platform_teacher', email='platform_teacher@example.com', password='pass12345',
            role='instructor',
        )
        other_teacher = User.objects.create_user(
            username='platform_other', email='platform_other@example.com', password='pass12345',
            role='instructor',
        )

        start = timezone.now() + timedelta(days=1)
        end = start + timedelta(hours=2)

        for title, active in (('Django Workshop', True), ('Hidden Workshop', False)):
            LiveSession.objects.create(
                title=title,
                description='x' * 500,
                instructor=cls.teacher,
                start_time=start,
                end_time=end,
                is_active=active,
            )

        # Competition.save() بيحسب is_active من end_time، فالمسابقة المنتهية بتتحول inactive لوحدها
        for title, (starts, ends) in (
            ('Code Contest', (start, end)),
            ('Hidden Contest', (start - timedelta(days=3), end - timedelta(days=3))),
        ):
            Competition.objects.create(
                title=title,
                instructor=cls.teacher,
                start_time=starts,
                end_time=ends,
                question_time_limit=30,
            )


        Category = TeacherGroup._meta.get_field('category').related_model
        category = Category.objects.create(country='EG', stage='secondary', grade='grade 3')
        for name, teacher, active in (
            ('Physics Group', cls.teacher, True),
            ('Hidden Group', other_teacher, False),
        ):
            TeacherGroup.objects.create(
                name=name, teacher=teacher, category=category, is_active=active
            )

        skill = Skill.objects.create(name='Design', user=cls.teacher)
        for title, active in (('Logo Design', True), ('Hidden Service', False)):
            Service.objects.create(
                title=title,
                description='Service description',
                provider=cls.teacher,
                skill=skill,
                price_coins=75,
                is_active=active,
            )

        for name, public in (('Career Mentors', True), ('Private Mentors', False)):
            MentorshipGroup.objects.create(name=name, admin=cls.teacher, is_public=public)

    def test_includes_item_from_every_app(self):
        context = platform_context()
        for name in self.ACTIVE_NAMES:
            self.assertIn(name, context)
        self.assertIn('السعر: 75 كوين', context)
        self.assertIn('الموعد:', context)


    def test_excludes_inactive_and_private_items(self):
        context = platform_context()
        for name in self.HIDDEN_NAMES:
            self.assertNotIn(name, context)

    def test_description_is_clipped_to_150_chars(self):
        context = platform_context()
        self.assertIn('x' * 150, context)
        self.assertNotIn('x' * 151, context)

    @override_settings(CHATBOT_CONTEXT_MAX_CHARS=300)
    def test_index_survives_the_size_limit(self):
        context = platform_context()
        self.assertLessEqual(len(context), 300)
        for name in self.ACTIVE_NAMES:
            self.assertIn(name, context)

    def test_build_context_without_course_uses_platform_index(self):
        self.assertEqual(build_context(self.teacher), platform_context())

    @override_settings(GEMINI_API_KEY='test-key')
    @patch('google.generativeai.configure')
    @patch('google.generativeai.GenerativeModel')
    def test_answer_without_course_sends_platform_index(self, model_cls, configure):
        model_cls.return_value.generate_content.return_value.text = 'تمام'

        self.assertEqual(answer('فيه ورش إيه؟', [], self.teacher), 'تمام')

        instruction = model_cls.call_args.kwargs['system_instruction']
        self.assertIn('فهرس المنصة:', instruction)
        self.assertIn('Django Workshop', instruction)


class PrivacyBoundaryTests(ChatbotBaseTestCase):
    """اللي بيطلع لـ Gemini: محتوى الكورس بس، مش بيانات الطالب (docs/progress/CHATBOT_PRIVACY.md)."""

    def test_course_context_has_no_student_identity(self):
        context = services.course_context(self.user, self.course)
        self.assertNotIn(self.user.username, context)
        self.assertNotIn(self.user.email, context)

    def test_course_context_has_no_student_progress(self):
        from courses.models import LessonProgress

        LessonProgress.objects.create(user=self.user, lesson=self.lesson, completed=True)
        context = services.course_context(self.user, self.course)
        self.assertNotIn('مكتملة', context)
        self.assertNotIn('الدرس الحالي', context)

    def test_course_context_skips_student_own_attachments(self):
        LessonAttachment.objects.create(
            lesson=self.lesson,
            user=self.user,
            file_url='https://example.com/MY-PRIVATE-NOTE.pdf',
            description='MY-PRIVATE-NOTE',
            is_instructor_upload=False,
        )
        context = services.course_context(self.user, self.course)
        self.assertNotIn('MY-PRIVATE-NOTE', context)

    def test_platform_context_has_no_account_data(self):
        context = services.platform_context()
        self.assertNotIn(self.user.username, context)
        self.assertNotIn(self.user.email, context)

    def test_unenrolled_viewer_gets_no_course_context(self):
        context = services.course_context(self.user, self.other_course)
        self.assertNotIn(self.lesson.title, context)


class DailyLimitTimezoneTests(TestCase):
    """The cap compared the UTC date with rows filtered in Cairo, so it was open
    from 00:00 to 02:00 Cairo every night."""

    def test_the_cap_holds_just_after_local_midnight(self):
        from datetime import datetime, timezone as dt_timezone
        from unittest.mock import patch
        from django.contrib.auth import get_user_model
        from django.test import override_settings
        from chatbot.models import BotChat, BotMessage

        User = get_user_model()
        user = User.objects.create_user(username='cap-user', password='x')
        from courses.models import Course
        Course.objects.create(title='Cap course', description='d', instructor='cap-user')
        self.client.force_login(user)
        chat = BotChat.objects.create(user=user, title='t')
        # 22:30 UTC on the 13th is 00:30 on the 14th in Cairo
        instant = datetime(2026, 12, 13, 22, 30, tzinfo=dt_timezone.utc)
        for _ in range(20):
            row = BotMessage.objects.create(chat=chat, user_message='q', bot_response='a')
            BotMessage.objects.filter(pk=row.pk).update(sent_at=instant)
        with override_settings(CHATBOT_DAILY_LIMIT=20), \
                patch('django.utils.timezone.now', return_value=instant):
            response = self.client.post(
                '/chatbot/', {'user_message': 'سؤال'},
                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 429)
