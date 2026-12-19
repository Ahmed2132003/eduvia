# courses/tests_r23.py
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.template.defaultfilters import date as date_filter
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from courses.models import Course, CourseEnrollment, Lesson, Section
from courses.views_curriculum import _lesson_data
from marketplace.models import Enrollment as MarketEnrollment

JOIN = 'https://meet.example.test/join/abc'
RECORDING = 'https://video.example.test/rec/abc'
JOIN_LABEL = 'ادخل الجلسة دلوقتي'
RECORDING_LABEL = 'شاهد التسجيل'


def _find_lesson(payload):
    """Find the lesson dict in a JSON response, whatever its envelope."""
    if isinstance(payload, dict):
        if 'lesson_type' in payload and 'id' in payload:
            return payload
        for value in payload.values():
            found = _find_lesson(value)
            if found:
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = _find_lesson(value)

            if found:
                return found
    return None


class LiveLessonTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user(username='r23-owner', role='instructor')
        self.other = users.create_user(username='r23-other', role='instructor')
        self.student = users.create_user(username='r23-student')

        self.course = Course.objects.create(
            title='R23', description='d', instructor=self.owner.username)
        self.section = Section.objects.create(course=self.course, title='S')
        CourseEnrollment.objects.create(user=self.student, course=self.course)
        MarketEnrollment.objects.create(
            student=self.student, course=self.course, source='admin', is_active=True)

    # --- helpers ---------------------------------------------------------
    def _create_url(self):
        return reverse('courses:lesson_create', args=[self.course.id, self.section.id])

    def _update_url(self, lesson):
        return reverse(
            'courses:lesson_update', args=[self.course.id, self.section.id, lesson.id])

    def _recording_url(self, lesson):
        return reverse(
            'courses:lesson_live_recording',
            args=[self.course.id, self.section.id, lesson.id])


    def _lesson_page(self, lesson):
        return reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': 'r23', 'lesson_id': lesson.id})

    def _post(self, url, payload):
        return self.client.post(
            url, data=json.dumps(payload), content_type='application/json')

    def _live_payload(self, start, **extra):
        payload = {
            'title': 'Live demo',
            'lesson_type': 'live',
            'live_starts_at': start.isoformat(),
            'live_duration_minutes': 90,
            'live_join_url': JOIN,
            'live_recording_url': '',
            'is_preview': False,
            'description': '',
        }
        payload.update(extra)
        return payload

    def _live_lesson(self, start, **extra):
        return Lesson.objects.create(
            section=self.section, title='Live demo', lesson_type='live', content='',
            order=1, live_starts_at=start, live_duration_minutes=60,
            live_join_url=JOIN, **extra)

    def _live_count(self):
        return Lesson.objects.filter(section=self.section, lesson_type='live').count()


    # --- create ----------------------------------------------------------
    def test_create_live_lesson_stores_values_and_returns_them(self):
        self.client.force_login(self.owner)
        start = timezone.now() + timedelta(days=1)
        response = self._post(self._create_url(), self._live_payload(start))
        self.assertLess(response.status_code, 300)

        lesson = Lesson.objects.get(section=self.section, title='Live demo')
        self.assertEqual(lesson.lesson_type, 'live')
        self.assertAlmostEqual(lesson.live_starts_at, start, delta=timedelta(seconds=1))
        self.assertEqual(lesson.live_duration_minutes, 90)
        self.assertEqual(lesson.live_join_url, JOIN)
        self.assertEqual(lesson.content, '')  # live lessons need no content

        returned = _find_lesson(response.json())
        self.assertEqual(returned['lesson_type'], 'live')
        self.assertEqual(returned['live_join_url'], JOIN)
        self.assertEqual(returned['live_duration_minutes'], 90)
        self.assertEqual(returned['live_state'], 'scheduled')

    def test_live_state_scheduled_live_and_ended(self):
        now = timezone.now()
        lesson = self._live_lesson(now + timedelta(days=1))
        cases = [
            (now + timedelta(hours=2), 'scheduled'),
            (now - timedelta(minutes=10), 'live'),
            (now - timedelta(hours=3), 'ended'),
        ]
        for start, expected in cases:
            with self.subTest(expected=expected):
                lesson.live_starts_at = start

                lesson.save()
                self.assertEqual(lesson.live_state, expected)
                self.assertEqual(_lesson_data(lesson)['live_state'], expected)
                self.assertTrue(_lesson_data(lesson)['live_ends_at'])

        text = Lesson.objects.create(
            section=self.section, title='T', lesson_type='text', content='x', order=2)
        self.assertEqual(text.live_state, 'none')

    def test_create_refuses_missing_start_and_missing_join_link(self):
        self.client.force_login(self.owner)
        start = timezone.now() + timedelta(days=1)
        for field in ('live_starts_at', 'live_join_url'):
            with self.subTest(missing=field):
                response = self._post(
                    self._create_url(), self._live_payload(start, **{field: ''}))
                self.assertEqual(response.status_code, 400)
                self.assertIn(
                    'Live lessons need a start time and a join link.',
                    response.content.decode())
        self.assertEqual(self._live_count(), 0)

    def test_create_refuses_an_unparseable_start_time(self):
        self.client.force_login(self.owner)
        response = self._post(
            self._create_url(),
            self._live_payload(timezone.now(), live_starts_at='next tuesday'))
        self.assertEqual(response.status_code, 400)
        self.assertIn('The live start time is not valid.', response.content.decode())
        self.assertEqual(self._live_count(), 0)

    def test_create_refuses_a_non_http_join_link(self):

        self.client.force_login(self.owner)
        response = self._post(
            self._create_url(),
            self._live_payload(
                timezone.now() + timedelta(days=1), live_join_url='javascript:alert(1)'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self._live_count(), 0)

    # --- update ----------------------------------------------------------
    def test_update_turns_a_video_lesson_into_live_and_back(self):
        lesson = Lesson.objects.create(
            section=self.section, title='Vid', lesson_type='video',
            video_url='https://example.test/v', video_duration=5, content='', order=0)
        self.client.force_login(self.owner)
        start = timezone.now() + timedelta(days=1)

        response = self._post(
            self._update_url(lesson), self._live_payload(start, title='Vid'))
        self.assertLess(response.status_code, 300)
        lesson.refresh_from_db()
        self.assertEqual(lesson.lesson_type, 'live')
        self.assertEqual(lesson.live_join_url, JOIN)

        response = self._post(self._update_url(lesson), {
            'title': 'Vid', 'lesson_type': 'video',
            'video_url': 'https://example.test/v', 'video_duration': 5,
            'is_preview': False, 'description': '', 'content': '',
        })
        self.assertLess(response.status_code, 300)
        lesson.refresh_from_db()
        self.assertEqual(lesson.lesson_type, 'video')


    def test_update_clears_the_recording_when_an_empty_url_is_posted(self):
        lesson = self._live_lesson(timezone.now() - timedelta(hours=3))
        self.client.force_login(self.owner)
        start = timezone.now() - timedelta(hours=3)

        self._post(self._update_url(lesson), self._live_payload(
            start, live_recording_url=RECORDING))
        lesson.refresh_from_db()
        self.assertEqual(lesson.live_recording_url, RECORDING)

        self._post(self._update_url(lesson), self._live_payload(
            start, live_recording_url=''))
        lesson.refresh_from_db()
        self.assertEqual(lesson.live_recording_url, '')

    # --- recording view --------------------------------------------------
    def test_recording_view_refuses_get(self):
        lesson = self._live_lesson(timezone.now() - timedelta(hours=3))
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self._recording_url(lesson)).status_code, 405)

    def test_recording_view_refuses_a_non_owner(self):
        lesson = self._live_lesson(timezone.now() - timedelta(hours=3))
        self.client.force_login(self.other)
        response = self.client.post(self._recording_url(lesson), {'recording_url': RECORDING})
        self.assertEqual(response.status_code, 403)
        lesson.refresh_from_db()
        self.assertEqual(lesson.live_recording_url, '')

    def test_recording_view_refuses_a_non_live_lesson(self):
        lesson = Lesson.objects.create(
            section=self.section, title='T', lesson_type='text', content='x', order=3)

        self.client.force_login(self.owner)
        response = self.client.post(self._recording_url(lesson), {'recording_url': RECORDING})
        self.assertEqual(response.status_code, 409)
        lesson.refresh_from_db()
        self.assertEqual(lesson.live_recording_url, '')

    def test_recording_view_stores_the_url_and_redirects_to_the_lesson(self):
        lesson = self._live_lesson(timezone.now() - timedelta(hours=3))
        self.client.force_login(self.owner)
        response = self.client.post(self._recording_url(lesson), {'recording_url': RECORDING})

        self.assertEqual(response.status_code, 302)
        self.assertIn(str(lesson.id), response['Location'])
        lesson.refresh_from_db()
        self.assertEqual(lesson.live_recording_url, RECORDING)

    def test_recording_view_rejects_non_http_and_empty_urls(self):
        lesson = self._live_lesson(timezone.now() - timedelta(hours=3))
        self.client.force_login(self.owner)
        for bad in ('javascript:alert(1)', ''):
            with self.subTest(url=bad):
                response = self.client.post(self._recording_url(lesson), {'recording_url': bad})
                self.assertEqual(response.status_code, 302)
                lesson.refresh_from_db()
                self.assertEqual(lesson.live_recording_url, '')

    # --- student lesson page --------------------------------------------
    def test_scheduled_lesson_shows_the_time_and_no_join_button(self):
        lesson = self._live_lesson(timezone.now() + timedelta(days=1))
        self.client.force_login(self.student)
        response = self.client.get(self._lesson_page(lesson), follow=True)


        self.assertEqual(response.status_code, 200)
        expected = date_filter(timezone.localtime(lesson.live_starts_at), 'Y-m-d H:i')
        self.assertContains(response, expected)
        self.assertContains(response, 'الجلسة لسه ما بدأتش.')
        self.assertNotContains(response, JOIN)
        self.assertNotContains(response, JOIN_LABEL)
        self.assertNotContains(response, '<iframe')
        self.assertNotContains(response, 'class="video-shell')

    def test_running_lesson_shows_the_join_link_and_button(self):
        lesson = self._live_lesson(timezone.now() - timedelta(minutes=10))
        self.client.force_login(self.student)
        response = self.client.get(self._lesson_page(lesson), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, JOIN)
        self.assertContains(response, JOIN_LABEL)
        self.assertNotContains(response, '<iframe')
        self.assertNotContains(response, 'class="video-shell')

    def test_ended_lesson_with_a_recording_shows_the_recording(self):
        lesson = self._live_lesson(
            timezone.now() - timedelta(hours=3), live_recording_url=RECORDING)
        self.client.force_login(self.student)
        response = self.client.get(self._lesson_page(lesson), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, RECORDING)
        self.assertContains(response, RECORDING_LABEL)
        self.assertNotContains(response, JOIN)
        self.assertNotContains(response, '<iframe')
        self.assertNotContains(response, 'class="video-shell')


    def test_ended_lesson_without_a_recording_says_it_is_coming(self):
        lesson = self._live_lesson(timezone.now() - timedelta(hours=3))
        self.client.force_login(self.student)
        response = self.client.get(self._lesson_page(lesson), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'التسجيل هيظهر هنا')
        self.assertNotContains(response, RECORDING_LABEL)
        self.assertNotContains(response, JOIN)
