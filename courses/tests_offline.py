"""E41 — offline lessons.

Server behaviour is tested end to end. Service worker and browser behaviour
cannot run in Django tests, so those contracts are pinned with source-level
assertions (brittle by nature, see the notes) and the manual browser checklist.
"""
import re
import shutil
import tempfile
import time
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from courses import offline
from courses.models import (
    Course, CourseEnrollment, Lesson, LessonAttachment, Section,
)
from marketplace.models import Enrollment as MarketEnrollment

STATIC_DIR = Path(settings.BASE_DIR) / 'static'


def read_static(relative):
    return (STATIC_DIR / relative).read_text(encoding='utf-8')


class OfflineBase(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        media = tempfile.mkdtemp(prefix='eduvia-offline-tests-')
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        cls.addClassCleanup(shutil.rmtree, media, True)
        cls.addClassCleanup(override.disable)

    def setUp(self):
        users = get_user_model().objects
        self.teacher = users.create_user(username='off-teacher', role='instructor')
        self.student = users.create_user(username='off-student')
        self.other = users.create_user(username='off-other')
        self.course = Course.objects.create(
            title='Offline course', description='Demo', instructor=self.teacher.username)
        self.section = Section.objects.create(course=self.course, title='S1')
        self.lesson = Lesson.objects.create(
            section=self.section, title='Text lesson', lesson_type='text',
            content='<p>Hello <b>World</b></p>', description='Short')
        CourseEnrollment.objects.create(user=self.student, course=self.course)
        self.client.force_login(self.student)

    def package_url(self, lesson=None):
        return reverse('courses:offline_package', args=[(lesson or self.lesson).pk])

    def attachment_url(self, att, lesson=None):
        return reverse('courses:offline_attachment', args=[(lesson or self.lesson).pk, att.pk])

    def attach(self, lesson=None, name='notes.pdf', data=b'%PDF-1.4 demo',
               user=None, instructor=True):
        return LessonAttachment.objects.create(
            lesson=lesson or self.lesson, user=user or self.teacher,
            file=SimpleUploadedFile(name, data), is_instructor_upload=instructor)


class AuthorizationTests(OfflineBase):
    def test_anonymous_is_denied(self):
        self.client.logout()
        response = self.client.get(self.package_url())
        self.assertEqual(response.status_code, 401)

    def test_unenrolled_student_is_denied(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.package_url()).status_code, 404)

    def test_missing_lesson_looks_identical_to_forbidden(self):
        self.client.force_login(self.other)
        denied = self.client.get(self.package_url())
        missing = self.client.get(reverse('courses:offline_package', args=[999999]))
        self.assertEqual(denied.status_code, missing.status_code)
        self.assertEqual(denied.content, missing.content)

    def test_inactive_marketplace_enrollment_is_denied(self):
        CourseEnrollment.objects.filter(user=self.student).delete()
        MarketEnrollment.objects.create(
            student=self.student, course=self.course,
            source=MarketEnrollment.Source.ENROLLMENT_CODE, is_active=False)
        self.assertEqual(self.client.get(self.package_url()).status_code, 404)

    def test_active_marketplace_enrollment_is_allowed(self):
        CourseEnrollment.objects.filter(user=self.student).delete()
        MarketEnrollment.objects.create(
            student=self.student, course=self.course,
            source=MarketEnrollment.Source.ENROLLMENT_CODE, is_active=True)
        self.assertEqual(self.client.get(self.package_url()).status_code, 200)

    def test_revoked_enrollment_is_denied_on_the_next_request(self):
        self.assertEqual(self.client.get(self.package_url()).status_code, 200)
        CourseEnrollment.objects.filter(user=self.student).delete()
        self.assertEqual(self.client.get(self.package_url()).status_code, 404)

    def test_different_students_account_is_denied(self):
        # student is enrolled, other is not: other cannot read student's lesson
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.package_url()).status_code, 404)

    def test_only_get_is_accepted(self):
        self.assertEqual(self.client.post(self.package_url()).status_code, 405)


class PackageTests(OfflineBase):
    def test_authorized_text_lesson_returns_expected_json(self):
        response = self.client.get(self.package_url())
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        data = response.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['lesson']['id'], self.lesson.pk)
        self.assertEqual(data['lesson']['type'], 'text')
        self.assertEqual(data['lesson']['title'], 'Text lesson')
        self.assertEqual(data['lesson']['text'], 'Hello World')
        self.assertEqual(data['lesson']['description'], 'Short')
        self.assertRegex(data['revision'], r'^[0-9a-f]{64}$')
        self.assertEqual(data['partition'], offline.offline_partition(self.student))
        self.assertEqual(data['attachments'], [])
        self.assertEqual(data['limits']['max_lessons'], 20)
        self.assertEqual(data['limits']['max_package_bytes'], 50 * 1024 * 1024)
        self.assertEqual(data['limits']['max_library_bytes'], 200 * 1024 * 1024)

    def test_authorized_article_lesson(self):
        article = Lesson.objects.create(
            section=self.section, title='Article', lesson_type='article',
            content='<h2>Intro</h2><p>Body</p>')
        data = self.client.get(self.package_url(article)).json()
        self.assertEqual(data['lesson']['type'], 'article')
        self.assertEqual(data['lesson']['text'], 'Intro\n\nBody')

    def test_video_lesson_is_rejected(self):
        video = Lesson.objects.create(
            section=self.section, title='Video', lesson_type='video',
            video_url='https://example.com/v')
        response = self.client.get(self.package_url(video))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'unsupported_lesson_type')

    def test_rich_html_comes_back_as_non_executable_plain_text(self):
        self.lesson.content = (
            '<p>Hello <b>World</b></p><script>alert(1)</script>'
            '<img src=x onerror=alert(1)><style>p{}</style>'
            '<iframe src="https://evil.example"></iframe>')
        self.lesson.save()
        text = self.client.get(self.package_url()).json()['lesson']['text']
        self.assertEqual(text, 'Hello World')
        self.assertNotIn('<', text)
        self.assertNotIn('alert', text)

    def test_oversized_lesson_is_rejected(self):
        self.lesson.content = 'x' * 500
        self.lesson.save()
        with mock.patch.object(offline, 'MAX_PACKAGE_BYTES', 100):
            response = self.client.get(self.package_url())
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()['error'], 'package_too_large')

    def test_maximum_lesson_count_is_enforced(self):
        full = self.client.get(self.package_url(), {'library_count': offline.MAX_SAVED_LESSONS})
        self.assertEqual(full.status_code, 409)
        self.assertEqual(full.json()['error'], 'library_full')
        room = self.client.get(self.package_url(), {'library_count': offline.MAX_SAVED_LESSONS - 1})
        self.assertEqual(room.status_code, 200)

    def test_library_size_is_enforced(self):
        response = self.client.get(
            self.package_url(), {'library_bytes': offline.MAX_LIBRARY_BYTES})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()['error'], 'library_too_large')

    def test_bad_library_state_is_rejected(self):
        response = self.client.get(self.package_url(), {'library_count': '-1'})
        self.assertEqual(response.status_code, 400)

    def test_lease_is_seven_days(self):
        data = self.client.get(self.package_url()).json()
        expected = int(time.time()) + offline.LEASE_SECONDS
        self.assertLess(abs(data['lease_expires_at'] - expected), 5)
        self.assertEqual(offline.LEASE_SECONDS, 7 * 24 * 3600)

    def test_metadata_mode_has_no_body(self):
        self.attach()
        data = self.client.get(self.package_url(), {'meta': '1'}).json()
        self.assertNotIn('text', data['lesson'])
        self.assertNotIn('attachments', data)
        full = self.client.get(self.package_url()).json()
        self.assertEqual(data['revision'], full['revision'])


class RevisionTests(OfflineBase):
    def revision(self, **params):
        return self.client.get(self.package_url(), params).json()['revision']

    def test_unchanged_package_has_the_same_revision(self):
        self.attach()
        self.assertEqual(self.revision(), self.revision())
        self.assertEqual(self.revision(), self.revision(meta='1'))

    def test_changed_content_changes_the_revision(self):
        before = self.revision()
        self.lesson.content = '<p>Hello again</p>'
        self.lesson.save()
        self.assertNotEqual(before, self.revision())

    def test_changed_attachment_changes_the_revision(self):
        att = self.attach()
        before = self.revision()
        att.file = SimpleUploadedFile('notes2.pdf', b'different bytes')
        att.save()
        self.assertNotEqual(before, self.revision())

    def test_markup_only_changes_do_not_change_the_revision(self):
        before = self.revision()
        self.lesson.content = '<div><p>Hello   <i>World</i></p></div>'
        self.lesson.save()
        self.assertEqual(before, self.revision())


class AttachmentTests(OfflineBase):
    def test_instructor_storage_attachment_is_listed_and_delivered(self):
        att = self.attach(data=b'%PDF-1.4 hello')
        data = self.client.get(self.package_url()).json()
        self.assertEqual([a['id'] for a in data['attachments']], [att.pk])
        listed = data['attachments'][0]
        self.assertEqual(listed['size'], len(b'%PDF-1.4 hello'))
        self.assertRegex(listed['sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual(listed['url'], self.attachment_url(att))

        response = self.client.get(self.attachment_url(att))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b''.join(response.streaming_content), b'%PDF-1.4 hello')
        self.assertEqual(response['Content-Type'], 'application/octet-stream')
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertIn('no-store', response['Cache-Control'])

    def test_external_attachment_is_excluded(self):
        LessonAttachment.objects.create(
            lesson=self.lesson, user=self.teacher,
            file_url='https://example.com/file.pdf', is_instructor_upload=True)
        self.assertEqual(self.client.get(self.package_url()).json()['attachments'], [])

    def test_student_uploaded_attachment_is_excluded(self):
        att = self.attach(user=self.student, instructor=False)
        self.assertEqual(self.client.get(self.package_url()).json()['attachments'], [])
        self.assertEqual(self.client.get(self.attachment_url(att)).status_code, 404)

    def test_instructor_flag_from_a_non_owner_is_excluded(self):
        att = self.attach(user=self.other, instructor=True)
        self.assertEqual(self.client.get(self.package_url()).json()['attachments'], [])
        self.assertEqual(self.client.get(self.attachment_url(att)).status_code, 404)

    def test_active_content_types_are_excluded(self):
        att = self.attach(name='page.html', data=b'<script>alert(1)</script>')
        self.assertEqual(self.client.get(self.package_url()).json()['attachments'], [])
        self.assertEqual(self.client.get(self.attachment_url(att)).status_code, 404)

    def test_attachment_from_another_lesson_is_denied(self):
        second = Lesson.objects.create(
            section=self.section, title='Second', lesson_type='text', content='x')
        att = self.attach(lesson=second)
        url = reverse('courses:offline_attachment', args=[self.lesson.pk, att.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_attachment_after_enrollment_revocation_is_denied(self):
        att = self.attach()
        self.assertEqual(self.client.get(self.attachment_url(att)).status_code, 200)
        CourseEnrollment.objects.filter(user=self.student).delete()
        self.assertEqual(self.client.get(self.attachment_url(att)).status_code, 404)

    def test_attachment_requires_a_login(self):
        att = self.attach()
        self.client.logout()
        self.assertEqual(self.client.get(self.attachment_url(att)).status_code, 401)


class SessionAndPartitionTests(OfflineBase):
    def test_anonymous_session_reports_not_authenticated(self):
        self.client.logout()
        data = self.client.get(reverse('courses:offline_session')).json()
        self.assertEqual(data, {'ok': True, 'authenticated': False})

    def test_authenticated_session_reports_the_partition(self):
        data = self.client.get(reverse('courses:offline_session')).json()
        self.assertTrue(data['authenticated'])
        self.assertEqual(data['partition'], offline.offline_partition(self.student))

    def test_session_cookie_marks_partition_without_authorizing_requests(self):
        response = self.client.get(reverse('courses:offline_session'), secure=True)
        marker = response.cookies['eduvia_offline_partition']
        self.assertEqual(marker.value, response.json()['partition'])
        self.assertEqual(marker['samesite'], 'Strict')
        self.assertTrue(marker['secure'])
        self.client.logout()
        self.client.cookies['eduvia_offline_partition'] = marker.value
        self.assertEqual(self.client.get(self.package_url()).status_code, 401)
        response = self.client.get(reverse('courses:offline_session'))
        self.assertEqual(response.cookies['eduvia_offline_partition']['max-age'], 0)

    def test_direct_logout_invalidates_the_local_partition(self):
        self.client.get(reverse('courses:offline_session'))
        response = self.client.get(reverse('accounts:logout'))
        self.assertEqual(response.cookies['eduvia_offline_partition']['max-age'], 0)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(self.client.get(self.package_url()).status_code, 401)

    def test_partitions_are_opaque_stable_and_per_account(self):
        a, b = offline.offline_partition(self.student), offline.offline_partition(self.other)
        self.assertRegex(a, r'^[0-9a-f]{32}$')
        self.assertNotEqual(a, b)
        self.assertEqual(a, offline.offline_partition(self.student))
        import hashlib
        self.assertNotEqual(a, hashlib.sha256(str(self.student.pk).encode()).hexdigest()[:32])
        with override_settings(SECRET_KEY='another-secret-key-' + 'x' * 40):
            self.assertNotEqual(a, offline.offline_partition(self.student))

    def test_partition_does_not_depend_on_the_session(self):
        before = offline.offline_partition(self.student)
        self.client.logout()
        self.client.force_login(self.student)
        self.assertEqual(before, offline.offline_partition(self.student))


class PagesTests(OfflineBase):
    def test_library_requires_login_and_exposes_only_the_partition(self):
        url = reverse('courses:offline_library')
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.student)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="offline-root"')
        self.assertContains(response, f'data-partition="{offline.offline_partition(self.student)}"')
        self.assertIn('no-store', response['Cache-Control'])

    def test_lesson_page_offers_saving_for_text_only(self):
        url = reverse('courses:lesson_view', args=[self.course.pk, self.course.slug, self.lesson.pk])
        self.assertContains(self.client.get(url, follow=True), 'id="offline-panel"')
        video = Lesson.objects.create(
            section=self.section, title='Video', lesson_type='video',
            video_url='https://example.com/v')
        vurl = reverse('courses:lesson_view', args=[self.course.pk, self.course.slug, video.pk])
        self.assertNotContains(self.client.get(vurl, follow=True), 'id="offline-panel"')

    def test_route_paths_match_what_the_scripts_hardcode(self):
        self.assertEqual(reverse('courses:offline_library'), '/courses/offline/')
        self.assertEqual(reverse('courses:offline_session'), '/courses/offline/session/')
        self.assertEqual(reverse('courses:offline_package', args=[7]), '/courses/offline/lesson/7/package/')
        self.assertEqual(
            reverse('courses:offline_attachment', args=[7, 9]),
            '/courses/offline/lesson/7/attachment/9/')


class ServiceWorkerContractTests(TestCase):
    """Source-level pins. They catch accidental edits, not runtime behaviour."""

    def setUp(self):
        self.sw = read_static('js/sw.js')

    def test_lesson_caching_is_message_driven_and_absent_from_the_fetch_handler(self):
        fetch_body = self.sw[self.sw.index("self.addEventListener('fetch'"):]
        for forbidden in ('LESSON_CACHE_PREFIX', '__offline__', 'offlineMetaKey'):
            self.assertNotIn(forbidden, fetch_body)
        self.assertIn("data.type === 'EDUVIA_OFFLINE_DOWNLOAD'", self.sw)

    def test_navigation_and_shell_caching_rules_from_e40_are_intact(self):
        self.assertIn("request.mode === 'navigate'", self.sw)
        self.assertIn('!response.redirected', self.sw)
        self.assertIn("'eduvia-shell-' + RELEASE", self.sw)
        self.assertEqual(self.sw.count('cache.put(request, copy)'), 1)

    def test_commit_writes_meta_last_and_always_cleans_the_stage(self):
        copy = self.sw.index('await live.put(request, staged);')
        meta = self.sw.rindex('await live.put(offlineMetaKey(lessonId), jsonResponse(JSON.stringify(meta)));')
        self.assertLess(copy, meta)
        self.assertIn('await caches.delete(stageName);', self.sw[meta:])

    def test_downloads_verify_hashes_and_the_partition(self):
        self.assertIn("crypto.subtle.digest('SHA-256'", self.sw)
        self.assertIn("'partition_mismatch'", self.sw)

    def test_every_precached_file_exists(self):
        names = re.findall(r"STATIC_BASE \+ '([^']+)'", self.sw)
        self.assertIn('offline-library.html', names)
        self.assertIn('js/offline-library.js', names)
        for name in names:
            self.assertTrue((STATIC_DIR / name).exists(), f'{name} is precached but missing')

    def test_offline_shell_is_static_and_self_contained(self):
        html = read_static('offline-library.html')
        self.assertIn('data-mode="static"', html)
        self.assertIn('dir="rtl"', html)
        self.assertIn('src="/static/js/offline-library.js"', html)
        self.assertNotIn('http://', html)
        self.assertNotIn('https://', html)
        self.assertNotIn('{%', html)


class ClientScriptContractTests(TestCase):
    def test_library_script_never_writes_markup(self):
        js = read_static('js/offline-library.js')
        for forbidden in ('innerHTML', 'outerHTML', 'insertAdjacentHTML',
                          'document.write', 'eval(', 'new Function'):
            self.assertNotIn(forbidden, js)

    def test_expired_packages_are_not_opened(self):
        js = read_static('js/offline-library.js')
        self.assertIn('meta.expiresAt > Date.now()', js)
        self.assertIn("say('lesson_expired'", js)

    def test_logout_and_account_switch_purge_lesson_caches(self):
        js = read_static('js/pwa.js')
        self.assertIn('/accounts/logout/', js)
        self.assertIn('/courses/offline/session/', js)
        self.assertIn('EDUVIA_OFFLINE_PURGE', js)
        self.assertIn('eduvia-lessons-', js)
        self.assertIn('eduvia-lstage-', js)

    def test_pwa_registration_still_has_no_retry_loop(self):
        js = read_static('js/pwa.js')
        self.assertIn("register('/sw.js', { scope: '/' })", js)
        self.assertIn('No retry loop', js)
