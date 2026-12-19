# courses/tests_r22.py
import shutil
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from courses.models import Course, Video

MEDIA = tempfile.mkdtemp(prefix='r22-media-')
XHR = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
DELAY = 'courses.tasks.process_video_watermark.delay'


@override_settings(MEDIA_ROOT=MEDIA)
class VideoStateTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user(username='r22-owner', role='instructor')
        self.other = users.create_user(username='r22-other', role='instructor')
        self.course = Course.objects.create(
            title='R22', description='d', instructor=self.owner.username)
        self._order = 0


    # --- helpers ---------------------------------------------------------
    def _video(self, title, status=None, error='', with_source=True, processed=False, url=''):
        self._order += 1
        video = Video.objects.create(
            course=self.course, title=title, order=self._order, video_url=url)
        if with_source:
            video.source_file.save('%s.mp4' % title, ContentFile(b'x'), save=True)
        fields = {}
        if status:
            fields.update(processing_status=status, processing_error=error)
        if processed:
            fields.update(processed_file='course_videos/processed/%s.mp4' % title)
        if fields:
            Video.objects.filter(pk=video.pk).update(**fields)
        video.refresh_from_db()
        return video

    def _json_url(self):
        return reverse('courses:videos_json', args=[self.course.id])

    def _retry_url(self, video):
        return reverse('courses:video_retry', kwargs={
            'course_id': self.course.id, 'video_id': video.id})

    def _page(self):
        url = reverse('courses:course_videos', kwargs={
            'course_id': self.course.id, 'course_slug': 'r22'})
        return self.client.get(url, follow=True)

    # --- videos_json -----------------------------------------------------

    def test_videos_json_has_the_new_fields_and_hides_paths(self):
        self._video('ready-one', status='ready', with_source=False, processed=True)
        self._video('failed-one', status='failed', error='Bad codec.')
        self._video('url-only', with_source=False, url='https://example.test/v')

        self.client.force_login(self.owner)
        response = self.client.get(self._json_url())
        self.assertEqual(response.status_code, 200)
        rows = {row['title']: row for row in response.json()['videos']}

        self.assertTrue(rows['ready-one']['is_ready'])
        self.assertFalse(rows['ready-one']['has_source'])
        self.assertEqual(rows['failed-one']['processing_status'], 'failed')
        self.assertEqual(rows['failed-one']['processing_error'], 'Bad codec.')
        self.assertFalse(rows['failed-one']['is_ready'])
        self.assertTrue(rows['failed-one']['has_source'])
        self.assertFalse(rows['url-only']['has_source'])
        for row in rows.values():
            self.assertNotIn('source_file', row)
            self.assertNotIn('processed_file', row)

    def test_videos_json_refuses_a_non_owner(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self._json_url()).status_code, 403)

    # --- retry: refusals -------------------------------------------------
    def test_retry_refuses_get(self):
        video = self._video('f', status='failed', error='x')
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self._retry_url(video)).status_code, 405)

    def test_retry_refuses_a_non_owner(self):

        video = self._video('f', status='failed', error='x')
        before = video.processing_revision
        self.client.force_login(self.other)
        with patch(DELAY) as delay:
            xhr = self.client.post(self._retry_url(video), **XHR)
            plain = self.client.post(self._retry_url(video))
        self.assertEqual(xhr.status_code, 403)
        self.assertEqual(plain.status_code, 302)
        delay.assert_not_called()
        video.refresh_from_db()
        self.assertEqual(video.processing_status, 'failed')
        self.assertEqual(video.processing_revision, before)

    def test_retry_refuses_pending_processing_and_ready(self):
        self.client.force_login(self.owner)
        for status in ('pending', 'processing', 'ready'):
            with self.subTest(status=status):
                video = self._video(
                    'v-' + status, status=status, processed=(status == 'ready'))
                before = video.processing_revision
                with patch(DELAY) as delay:
                    response = self.client.post(self._retry_url(video), **XHR)
                self.assertEqual(response.status_code, 409)
                delay.assert_not_called()
                video.refresh_from_db()
                self.assertEqual(video.processing_status, status)
                self.assertEqual(video.processing_revision, before)

    def test_retry_refuses_a_failed_video_without_a_source_file(self):
        video = self._video('nosrc', status='failed', error='x', with_source=False)
        self.client.force_login(self.owner)
        with patch(DELAY) as delay:

            response = self.client.post(self._retry_url(video), **XHR)
        self.assertEqual(response.status_code, 409)
        delay.assert_not_called()

    # --- retry: success --------------------------------------------------
    def test_retry_on_a_failed_video_queues_exactly_once(self):
        video = self._video('f', status='failed', error='Old error.')
        before = video.processing_revision
        self.client.force_login(self.owner)

        with patch(DELAY) as delay, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self._retry_url(video), **XHR)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'ok': True, 'status': 'pending'})
        video.refresh_from_db()
        self.assertNotEqual(video.processing_revision, before)
        self.assertEqual(video.processing_status, 'pending')
        self.assertEqual(video.processing_error, '')
        delay.assert_called_once_with(video.pk, video.processing_revision)

    def test_retry_from_a_normal_form_post_redirects_back(self):
        video = self._video('f', status='failed', error='x')
        self.client.force_login(self.owner)
        with patch(DELAY), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self._retry_url(video))
        self.assertEqual(response.status_code, 302)
        video.refresh_from_db()
        self.assertEqual(video.processing_status, 'pending')

    # --- course videos page ----------------------------------------------
    def test_page_shows_preparing_for_a_pending_upload(self):

        self._video('p', status='pending')
        self.client.force_login(self.owner)
        response = self._page()
        self.assertContains(response, 'Preparing')
        self.assertNotContains(response, 'Retry processing')

    def test_page_shows_ready_for_a_processed_upload(self):
        self._video('r', status='ready', with_source=False, processed=True)
        self.client.force_login(self.owner)
        response = self._page()
        self.assertContains(response, 'Ready')
        self.assertNotContains(response, 'Retry processing')

    def test_page_shows_failure_reason_and_retry_form(self):
        video = self._video('f', status='failed', error='The video is too long.')
        self.client.force_login(self.owner)
        response = self._page()
        self.assertContains(response, 'Failed')
        self.assertContains(response, 'The video is too long.')
        self.assertContains(response, 'Retry processing')
        self.assertContains(response, 'action="%s"' % self._retry_url(video))

    def test_states_are_translated_in_arabic(self):
        from django.conf import settings as dj_settings

        self._video('p', status='pending')
        self._video('f', status='failed', error='x')
        self.client.force_login(self.owner)
        self.client.cookies[dj_settings.LANGUAGE_COOKIE_NAME] = 'ar'
        response = self._page()
        self.assertContains(response, 'بيتجهز')
        self.assertContains(response, 'فشل')
        self.assertContains(response, 'إعادة المحاولة')

    def test_url_only_video_has_no_state_badge(self):
        self._video('u', with_source=False, url='https://example.test/v')
        self.client.force_login(self.owner)
        response = self._page()
        self.assertNotContains(response, '<span class="e23-vl-tag e23-vl-state')
        self.assertNotContains(response, 'Preparing')
        self.assertNotContains(response, 'Retry processing')
