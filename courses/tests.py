from django.test import TestCase
from django.urls import reverse

from .models import Course


class CourseCatalogLayoutTests(TestCase):
    def test_catalog_uses_shared_layout_and_real_count(self):
        self.client.cookies['django_language'] = 'ar'
        url = reverse('courses:courses')
        empty = self.client.get(url)
        self.assertContains(empty, 'data-testid="course-count">0</div>')
        for index in range(2):
            Course.objects.create(title=f'Layout course {index}', description='Demo', instructor='Teacher')
        response = self.client.get(url)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        self.assertContains(response, "الكورسات المتاحة")
        self.assertContains(response, 'data-testid="course-count">2</div>')
        self.assertContains(response, 'data-enrolled="false"', count=2)
        self.assertContains(response, reverse('courses:search_courses'))
        self.assertContains(response, 'name="q"')
        self.assertContains(response, 'filterCards(')
        self.assertContains(response, '<main', count=1)
        self.assertContains(response, '<footer', count=1)

    def test_search_result_urls_include_the_course_slug(self):
        course = Course.objects.create(title='Layout target Django', description='Demo', instructor='Teacher')
        Course.objects.create(title='Not a match', description='Demo', instructor='Teacher')
        search = reverse('courses:search_courses')
        self.client.cookies['django_language'] = 'ar'
        response = self.client.get(search, {'q': 'target Django'})
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        self.assertContains(response, 'value="target Django"')
        self.assertContains(response, reverse('courses:course_details', args=[course.pk, course.slug]))
        self.assertNotContains(response, 'Not a match')
        self.assertContains(response, '<main', count=1)
        self.assertContains(response, '<footer', count=1)
        no_results = self.client.get(search, {'q': 'never matches anything'})
        self.assertContains(no_results, 'data-translate="no-results"')
        self.assertNotContains(no_results, reverse('courses:course_details', args=[course.pk, course.slug]))

    def test_details_owner_uses_shared_shell_and_visitor_redirect_is_unchanged(self):
        from django.contrib.auth import get_user_model
        owner = get_user_model().objects.create_user(username='details-owner', role='instructor')
        course = Course.objects.create(title='Seeded course', description='Demo', instructor=owner.username)
        url = reverse('courses:course_details', args=[course.pk, course.slug])
        from django.contrib.auth.views import redirect_to_login
        self.assertRedirects(self.client.get(url), redirect_to_login(url).url, fetch_redirect_response=False)
        self.client.force_login(owner)
        self.client.cookies['django_language'] = 'ar'
        response = self.client.get(url)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'التقدم في الكورس')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        self.assertContains(response, '<main', count=1)
        self.assertContains(response, '<footer', count=1)
        self.assertNotContains(response, 'bootstrap@')
        self.assertNotContains(response, 'coins-chip')
        profile_url = reverse('accounts:profile')
        self.assertContains(response, f'href="{profile_url}"')
        profile = self.client.get(profile_url)
        self.assertContains(profile, 'class="coins-pill"')
        self.assertContains(profile, f'<span>{owner.courses_profile.coins}</span>')
        self.assertNotContains(response, f'checkout/?course_id={course.id}')

    def test_curriculum_preserves_access_and_lesson_progress_in_shared_shell(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.views import redirect_to_login
        from .models import CourseEnrollment, Lesson, LessonProgress, Section

        users = get_user_model().objects
        teacher = users.create_user(username='curriculum-teacher', role='instructor')
        student = users.create_user(username='curriculum-student')
        course = Course.objects.create(title='Curriculum demo', description='Demo', instructor=teacher.username)
        section = Section.objects.create(course=course, title='Basics')
        lesson = Lesson.objects.create(section=section, title='First lesson', lesson_type='text')
        args = [course.pk, course.slug]
        url = reverse('courses:course_curriculum', args=args)
        self.assertRedirects(self.client.get(url), redirect_to_login(url).url, fetch_redirect_response=False)
        self.client.force_login(student)
        self.assertRedirects(self.client.get(url), reverse('courses:courses'), fetch_redirect_response=False)

        CourseEnrollment.objects.create(user=student, course=course)
        LessonProgress.objects.create(user=student, lesson=lesson, completed=True, progress_percentage=100)
        self.client.cookies['django_language'] = 'ar'
        response = self.client.get(url)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        self.assertContains(response, '<main', count=1)
        self.assertContains(response, '<footer', count=1)
        self.assertContains(response, 'aria-valuenow="100"')
        self.assertContains(response, 'aria-controls="section-lessons-1"')
        self.assertContains(response, reverse('courses:lesson_view', args=[*args, lesson.pk]))
        builder = reverse('courses:curriculum_builder', args=args)
        self.assertNotContains(response, builder)
        self.client.force_login(teacher)
        self.assertContains(self.client.get(url), builder)

    def test_lesson_video_uses_shared_rtl_and_keeps_player_and_progress_endpoint(self):
        from django.contrib.auth import get_user_model
        from .models import CourseEnrollment, Lesson, LessonProgress, Section

        student = get_user_model().objects.create_user(username='lesson-student')
        course = Course.objects.create(title='Video demo', description='Demo', instructor='Teacher')
        section = Section.objects.create(course=course, title='Intro')
        lesson = Lesson.objects.create(section=section, title='First video', lesson_type='video',
                                       video_url='https://www.youtube.com/watch?v=test', video_duration=2.5)
        CourseEnrollment.objects.create(user=student, course=course)
        LessonProgress.objects.create(user=student, lesson=lesson, current_time=25.5)
        self.client.force_login(student)
        self.client.cookies['django_language'] = 'ar'
        url = reverse('courses:lesson_view', args=[course.pk, course.slug, lesson.pk])
        response = self.client.get(url)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        self.assertContains(response, 'id="lesson-iframe"')
        # E34: الصفحة مبقتش تحمل لينك الفيديو الأصلي، بتحمل توكن مؤقت
        self.assertContains(response, '/courses/media/lesson/')
        self.assertNotContains(response, 'https://www.youtube.com/embed/test')
        progress_url = reverse('courses:lesson_progress_update', args=[lesson.pk])
        self.assertContains(response, progress_url)
        self.assertContains(response, 'id="topbar-ring-fill"')
        reply = self.client.post(progress_url, {'current_time': 75}, content_type='application/json')
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()['progress'], 50)

    def test_legacy_watch_video_keeps_player_rating_and_comment_posts(self):
        from django.contrib.auth import get_user_model
        from .models import Comment, CourseEnrollment, Video, VideoRating

        student = get_user_model().objects.create_user(username='legacy-watch-student')
        course = Course.objects.create(title='Legacy video course', description='Demo', instructor='Teacher')
        video = Video.objects.create(course=course, title='Legacy video', description='Sample', order=1,
                                     video_url='https://www.youtube.com/embed/test')
        CourseEnrollment.objects.create(user=student, course=course)
        self.client.force_login(student)
        self.client.cookies['django_language'] = 'ar'
        url = reverse('courses:watch_video', args=[course.pk, course.slug, video.pk, 'legacy-video'])
        rating = reverse('courses:rate_video', args=[video.pk, 'legacy-video'])
        comment = reverse('courses:add_comment', args=[video.pk, 'legacy-video'])
        response = self.client.get(url)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, '<html lang="ar" dir="rtl">')
        # E34: الصفحة مبقتش تحمل لينك الفيديو الأصلي، بتحمل توكن مؤقت
        self.assertContains(response, '/courses/media/lesson/')
        self.assertNotContains(response, 'https://www.youtube.com/embed/test')
        self.assertContains(response, f'action="{rating}"')
        self.assertContains(response, f'action="{comment}"')
        self.assertContains(response, '<main', count=1)
        self.assertNotContains(response, 'bootstrap@')
        self.assertEqual(self.client.post(rating, {'rating': 4}).status_code, 302)
        self.assertEqual(VideoRating.objects.get(video=video, user=student).rating, 4)
        self.assertEqual(self.client.post(comment, {'content': 'Useful material'}).status_code, 302)
        self.assertTrue(Comment.objects.filter(video=video, user=student, content='Useful material').exists())


class TeacherTaskRouteTests(TestCase):
    def test_add_task_route_precedes_video_list_and_both_render(self):
        from django.contrib.auth import get_user_model
        from django.urls import resolve
        from .models import Video

        owner = get_user_model().objects.create_user(username='task-route-owner', role='instructor')
        course = Course.objects.create(title='أساسيات بايثون', description='Demo', instructor=owner.username)
        video = Video.objects.create(course=course, title='مقدمة', description='Demo', video_url='https://example.com/intro', order=1)
        self.client.force_login(owner)
        list_url = reverse('courses:course_videos', args=[course.pk, course.get_slug()])
        task_url = reverse('courses:add_task', args=[course.pk, course.get_slug(), video.pk, 'مقدمة'])
        for url, view_name, template in (
            (list_url, 'courses:course_videos', 'courses/course_videos.html'),
            (task_url, 'courses:add_task', 'courses/add_task_admin_style.html'),
        ):
            with self.subTest(view=view_name):
                from urllib.parse import unquote
                self.assertEqual(resolve(unquote(url)).view_name, view_name)
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, template)
        self.assertContains(response, f'href="{list_url}"')


class VideoTokenTests(TestCase):
    """E34 — تسليم الفيديو بتوكن مؤقت."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from courses.models import Course, CourseEnrollment, Section, Lesson, VideoAccessToken
        User = get_user_model()
        self.student = User.objects.create_user(username='vt-student', password='x')
        self.other = User.objects.create_user(username='vt-other', password='x')
        self.course = Course.objects.create(title='VT Course', description='d', instructor='inst')
        self.section = Section.objects.create(course=self.course, title='S1')
        self.lesson = Lesson.objects.create(
            section=self.section, title='L1', video_url='https://youtu.be/abc123',
        )
        CourseEnrollment.objects.create(user=self.student, course=self.course)

    def _issue(self, **kwargs):
        from courses.models import VideoAccessToken
        return VideoAccessToken.issue(self.student, lesson=self.lesson, **kwargs)

    def test_a_valid_token_serves_the_video_without_leaking_the_source_url(self):
        token = self._issue()
        self.client.force_login(self.student)
        response = self.client.get('/courses/media/lesson/%s/' % token.raw_token)
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('youtube.com/embed/abc123', body)
        # اللينك الأصلي بيتحوّل لصيغة embed جوه الصفحة المخدومة بالتوكن
        self.assertNotIn('youtu.be/abc123', body)

    def test_an_expired_token_is_refused(self):
        from datetime import timedelta
        from django.utils import timezone
        token = self._issue()
        token.expires_at = timezone.now() - timedelta(seconds=1)
        token.save(update_fields=['expires_at'])
        self.client.force_login(self.student)
        self.assertEqual(
            self.client.get('/courses/media/lesson/%s/' % token.raw_token).status_code, 410,
        )

    def test_another_user_cannot_use_someone_elses_token(self):
        token = self._issue()
        self.client.force_login(self.other)
        # نفس الرد للتوكن المجهول: مفيش تأكيد إن التوكن موجود
        self.assertEqual(
            self.client.get('/courses/media/lesson/%s/' % token.raw_token).status_code, 404,
        )

    def test_view_count_increments_once_and_seeking_does_not_burn_views(self):
        token = self._issue(max_views=3)
        self.client.force_login(self.student)
        url = '/courses/media/lesson/%s/' % token.raw_token
        self.client.get(url)
        token.refresh_from_db()
        self.assertEqual(token.views_used, 1)
        # سيك في النص: نفس جلسة التشغيل، مش مشاهدة جديدة
        self.client.get(url, HTTP_RANGE='bytes=500-1023')
        token.refresh_from_db()
        self.assertEqual(token.views_used, 1, 'seeking inside the file must not consume a view')
        # طلب جديد من أول الملف = تشغيل جديد (ده اللي Safari بيعمله)
        self.client.get(url, HTTP_RANGE='bytes=0-')
        token.refresh_from_db()
        self.assertEqual(token.views_used, 2, 'a fresh playback from byte 0 counts as a new view')

    def test_an_exhausted_token_is_refused(self):
        token = self._issue(max_views=1)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get('/courses/media/lesson/%s/' % token.raw_token).status_code, 200)
        refused = self.client.get('/courses/media/lesson/%s/' % token.raw_token)
        self.assertEqual(refused.status_code, 403)
        # الرفض صفحة مفهومة للطالب، مش نص خام جوه الـ iframe
        self.assertIn('text/html', refused['Content-Type'])
        self.assertIn('view limit', refused.content.decode())

    def test_an_unknown_token_is_a_404_and_anonymous_is_sent_to_login(self):
        self.assertEqual(self.client.get('/courses/media/lesson/nope/').status_code, 302)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get('/courses/media/lesson/nope/').status_code, 404)

    def test_a_student_without_access_gets_no_token(self):
        """الطالب اللي مش مسجل في الكورس مش بياخد توكن أصلاً."""
        from django.urls import reverse
        from courses.models import VideoAccessToken
        url = reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': 'vt-course',
            'lesson_id': self.lesson.id,
        })
        self.client.force_login(self.other)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302, 'a non-enrolled student is redirected away')
        self.assertFalse(
            VideoAccessToken.objects.filter(user=self.other).exists(),
            'no token should be minted for a student without access',
        )

    def test_an_enrolled_student_gets_a_token_on_the_lesson_page(self):
        from django.urls import reverse
        from courses.models import CourseEnrollment
        CourseEnrollment.objects.get_or_create(user=self.student, course=self.course)
        url = reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': 'vt-course',
            'lesson_id': self.lesson.id,
        })
        self.client.force_login(self.student)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        token = response.context['video_token']
        self.assertIsNotNone(token)
        body = response.content.decode()
        self.assertIn('/courses/media/lesson/%s/' % token.raw_token, body)
        self.assertNotIn('youtu.be/abc123', body)

    def test_a_revoked_token_is_refused(self):
        token = self._issue()
        self.client.force_login(self.student)
        self.assertEqual(self.client.get('/courses/media/lesson/%s/' % token.raw_token).status_code, 200)
        from django.utils import timezone
        token.revoked_at = timezone.now()
        token.save(update_fields=['revoked_at'])
        self.assertEqual(self.client.get('/courses/media/lesson/%s/' % token.raw_token).status_code, 403)

    def test_losing_enrollment_stops_playback_even_for_a_live_token(self):
        """إلغاء التسجيل بعد إصدار الاعتماد بيمنع التشغيل فورًا."""
        from courses.models import CourseEnrollment
        CourseEnrollment.objects.get_or_create(user=self.student, course=self.course)
        token = self._issue()
        self.client.force_login(self.student)
        self.assertEqual(self.client.get('/courses/media/lesson/%s/' % token.raw_token).status_code, 200)
        CourseEnrollment.objects.filter(user=self.student, course=self.course).delete()
        self.assertEqual(self.client.get('/courses/media/lesson/%s/' % token.raw_token).status_code, 403)

    def test_only_a_hash_of_the_token_is_stored(self):
        from courses.models import VideoAccessToken
        token = self._issue()
        stored = VideoAccessToken.objects.get(pk=token.pk).token_hash
        self.assertNotEqual(stored, token.raw_token)
        self.assertEqual(stored, VideoAccessToken.hash_token(token.raw_token))
        self.assertEqual(len(token.raw_token), 43)

    def test_a_head_request_does_not_consume_a_view(self):
        token = self._issue(max_views=1)
        self.client.force_login(self.student)
        self.client.head('/courses/media/lesson/%s/' % token.raw_token)
        token.refresh_from_db()
        self.assertEqual(token.views_used, 0)
        self.assertEqual(self.client.get('/courses/media/lesson/%s/' % token.raw_token).status_code, 200)

    def test_opening_the_lesson_again_revokes_the_previous_credential(self):
        from django.urls import reverse
        from courses.models import CourseEnrollment
        CourseEnrollment.objects.get_or_create(user=self.student, course=self.course)
        first = self._issue()
        url = reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': 'vt-course', 'lesson_id': self.lesson.id,
        })
        self.client.force_login(self.student)
        response = self.client.get(url)
        second = response.context['video_token']
        first.refresh_from_db()
        self.assertTrue(first.is_revoked)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(self.client.get('/courses/media/lesson/%s/' % first.raw_token).status_code, 403)
        self.assertEqual(self.client.get('/courses/media/lesson/%s/' % second.raw_token).status_code, 200)

    def test_a_local_file_is_served_with_real_byte_ranges(self):
        """الملفات المرفوعة عندنا: 206 + Content-Range، و416 للطلب الغلط."""
        import tempfile
        from django.core.files.base import ContentFile
        from django.test import override_settings
        from courses.models import Video, VideoFile

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.create(
                course=self.course, title='Local', description='d', order=2,
                video_url='https://example.com/local.mp4',
            )
            VideoFile.objects.create(
                video=video, user=self.student,
                file=ContentFile(b'0123456789' * 100, name='local.mp4'),
            )
            from courses.models import VideoAccessToken as VAT
            token = VAT.issue(self.student, video=video)
            self.client.force_login(self.student)
            url = '/courses/media/lesson/%s/' % token.raw_token

            full = self.client.get(url)
            self.assertEqual(full.status_code, 200)
            self.assertEqual(full['Accept-Ranges'], 'bytes')
            self.assertEqual(full['Content-Type'], 'video/mp4')

            part = self.client.get(url, HTTP_RANGE='bytes=100-199')
            self.assertEqual(part.status_code, 206)
            self.assertEqual(part['Content-Range'], 'bytes 100-199/1000')
            self.assertEqual(len(part.content), 100)
            self.assertEqual(part.content[:10], b'0123456789')

            bad = self.client.get(url, HTTP_RANGE='bytes=5000-6000')
            self.assertEqual(bad.status_code, 416)
            self.assertEqual(bad['Content-Range'], 'bytes */1000')

    def test_delivery_headers_are_set_not_just_the_status_code(self):
        """اللاعب كان بيطلع فاضي والاختبار عدي لأننا كنا بنتأكد من الكود بس."""
        token = self._issue()
        self.client.force_login(self.student)
        page = self.client.get('/courses/media/lesson/%s/' % token.raw_token)
        self.assertEqual(page['X-Frame-Options'], 'SAMEORIGIN')
        self.assertEqual(page['Referrer-Policy'], 'same-origin')
        self.assertIn('noindex', page.content.decode())

    def test_the_lesson_page_never_sends_the_token_as_a_referer(self):
        from django.urls import reverse
        from courses.models import CourseEnrollment
        CourseEnrollment.objects.get_or_create(user=self.student, course=self.course)
        url = reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': 'vt-course', 'lesson_id': self.lesson.id,
        })
        self.client.force_login(self.student)
        response = self.client.get(url)
        self.assertEqual(response['Referrer-Policy'], 'same-origin')

    def test_suffix_and_open_ended_ranges_are_handled(self):
        import tempfile
        from django.core.files.base import ContentFile
        from django.test import override_settings
        from courses.models import Video, VideoAccessToken as VAT, VideoFile

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.create(course=self.course, title='Ranges', description='d', order=3,
                                         video_url='https://example.com/r.mp4')
            VideoFile.objects.create(video=video, user=self.student,
                                     file=ContentFile(b'abcdefghij', name='r.mp4'))
            token = VAT.issue(self.student, video=video)
            self.client.force_login(self.student)
            url = '/courses/media/lesson/%s/' % token.raw_token

            suffix = self.client.get(url, HTTP_RANGE='bytes=-4')
            self.assertEqual(suffix.status_code, 206)
            self.assertEqual(suffix['Content-Range'], 'bytes 6-9/10')
            self.assertEqual(suffix.content, b'ghij')

            open_ended = self.client.get(url, HTTP_RANGE='bytes=7-')
            self.assertEqual(open_ended.status_code, 206)
            self.assertEqual(open_ended['Content-Range'], 'bytes 7-9/10')

            clamped = self.client.get(url, HTTP_RANGE='bytes=5-99')
            self.assertEqual(clamped['Content-Range'], 'bytes 5-9/10')

            multi = self.client.get(url, HTTP_RANGE='bytes=0-1,4-5')
            self.assertEqual(multi.status_code, 206)
            self.assertEqual(len(multi.content), 2)

            malformed = self.client.get(url, HTTP_RANGE='bytes=abc')
            self.assertEqual(malformed.status_code, 200)


class VideoUploadTests(TestCase):
    """E35 — رفع فيديو + معالجة + watermark، والحالة لازم تمنع التشغيل قبل الجاهزية."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from courses.models import Course, Video
        User = get_user_model()
        self.instructor = User.objects.create_user(username='e35-instructor', password='x')
        self.student = User.objects.create_user(username='e35-student', password='x')
        self.course = Course.objects.create(
            title='E35 Course', description='d', instructor='i', owner=self.instructor,
        ) if 'owner' in [f.name for f in Course._meta.get_fields()] else Course.objects.create(
            title='E35 Course', description='d', instructor='i',
        )
        self.video = Video.objects.create(
            course=self.course, title='Uploaded', description='d', order=1,
            video_url='https://youtu.be/abc123',
        )

    def _upload(self, name='clip.mp4', content=b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 64):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return SimpleUploadedFile(name, content, content_type='video/mp4')

    def test_a_new_upload_starts_pending_and_keeps_the_source_private(self):
        import tempfile
        from django.test import override_settings
        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            from courses.models import Video
            video = Video.objects.get(pk=self.video.pk)
            video.source_file.save('clip.mp4', self._upload(), save=True)
            revision = video.start_new_revision()
            video.refresh_from_db()
            self.assertEqual(video.processing_status, Video.STATUS_PENDING)
            self.assertEqual(video.processing_revision, revision)
            self.assertTrue(video.source_file.name.startswith('course_videos/source/'))
            self.assertFalse(video.processed_file)
            self.assertFalse(video.is_upload_ready)

    def test_processing_moves_pending_to_ready_and_publishes_the_processed_file(self):
        import tempfile
        from unittest import mock
        from django.test import override_settings
        from courses.models import Video

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.get(pk=self.video.pk)
            video.source_file.save('clip.mp4', self._upload(), save=True)
            revision = video.start_new_revision()

            probe = {'duration': 12.0, 'width': 640, 'height': 360, 'has_audio': False}
            with mock.patch('courses.tasks._tool_path', return_value='/usr/bin/ffmpeg'), \
                 mock.patch('courses.tasks._probe', return_value=probe), \
                 mock.patch('courses.tasks._run_ffmpeg') as run:
                def fake_run(ffmpeg, source, output, watermark, p):
                    with open(output, 'wb') as fh:
                        fh.write(b'processed-bytes' * 200)
                run.side_effect = fake_run
                from courses.tasks import process_video_watermark
                result = process_video_watermark(video.pk, revision)

            self.assertEqual(result, 'ready')
            video.refresh_from_db()
            self.assertEqual(video.processing_status, Video.STATUS_READY)
            self.assertTrue(video.processed_file.name.startswith('course_videos/processed/'))
            self.assertTrue(video.is_upload_ready)
            self.assertTrue(run.called)

    def test_missing_ffmpeg_marks_the_video_failed_with_a_clear_message(self):
        import tempfile
        from unittest import mock
        from django.test import override_settings
        from courses.models import Video

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.get(pk=self.video.pk)
            video.source_file.save('clip.mp4', self._upload(), save=True)
            revision = video.start_new_revision()
            with mock.patch('courses.tasks._tool_path',
                            side_effect=__import__('courses.tasks', fromlist=['x']).ProcessingError(
                                'Video processing tools are not available on this server.')):
                from courses.tasks import process_video_watermark
                result = process_video_watermark(video.pk, revision)
            video.refresh_from_db()
            self.assertIn('failed', result)
            self.assertEqual(video.processing_status, Video.STATUS_FAILED)
            self.assertIn('not available', video.processing_error)

    def test_a_stale_revision_cannot_publish_over_a_newer_upload(self):
        import tempfile
        from unittest import mock
        from django.test import override_settings
        from courses.models import Video

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.get(pk=self.video.pk)
            video.source_file.save('clip.mp4', self._upload(), save=True)
            old_revision = video.start_new_revision()
            new_revision = video.start_new_revision()  # رفع أحدث
            self.assertNotEqual(old_revision, new_revision)

            from courses.tasks import process_video_watermark
            self.assertEqual(process_video_watermark(video.pk, old_revision), 'stale')
            video.refresh_from_db()
            self.assertEqual(video.processing_revision, new_revision)
            self.assertEqual(video.processing_status, Video.STATUS_PENDING)
            self.assertFalse(video.processed_file)

    def test_a_processing_video_gets_no_playback_token_and_shows_preparing(self):
        import tempfile
        from django.test import override_settings
        from django.urls import reverse
        from courses.models import CourseEnrollment, VideoAccessToken

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = self.video
            video.source_file.save('clip.mp4', self._upload(), save=True)
            video.video_url = ''  # فيديو مرفوع عندنا بس، مفيش لينك خارجي
            video.processing_status = video.STATUS_PROCESSING
            video.save(update_fields=['processing_status', 'video_url'])
            CourseEnrollment.objects.create(user=self.student, course=self.course)
            self.client.force_login(self.student)
            url = reverse('courses:watch_video', args=[
                self.course.pk, self.course.slug, video.pk, 'uploaded',
            ])
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.context.get('video_token'))
            self.assertFalse(VideoAccessToken.objects.filter(user=self.student).exists())
            self.assertIn('being prepared', response.content.decode())

    def test_the_media_endpoint_never_serves_the_original_upload(self):
        import tempfile
        from django.test import override_settings
        from courses.models import CourseEnrollment, Video, VideoAccessToken

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.get(pk=self.video.pk)
            video.source_file.save('clip.mp4', self._upload(), save=True)
            video.processing_status = Video.STATUS_READY  # الحالة جاهزة بس الناتج لسه مش موجود
            video.save(update_fields=['processing_status'])
            CourseEnrollment.objects.create(user=self.student, course=self.course)
            token = VideoAccessToken.issue(self.student, video=video)
            self.client.force_login(self.student)
            response = self.client.get('/courses/media/lesson/%s/' % token.raw_token)
            body = response.content
            self.assertNotIn(b'ftypmp42', body, 'the original upload must never be served')
            self.assertIn('not available', body.decode().lower())

    def test_a_ready_processed_file_is_served_with_ranges(self):
        import tempfile
        from django.core.files.base import ContentFile
        from django.test import override_settings
        from courses.models import CourseEnrollment, Video, VideoAccessToken

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.get(pk=self.video.pk)
            video.processed_file.save('out.mp4', ContentFile(b'0123456789' * 50), save=True)
            video.processing_status = Video.STATUS_READY
            video.save(update_fields=['processing_status'])
            CourseEnrollment.objects.create(user=self.student, course=self.course)
            token = VideoAccessToken.issue(self.student, video=video)
            self.client.force_login(self.student)
            url = '/courses/media/lesson/%s/' % token.raw_token
            full = self.client.get(url)
            self.assertEqual(full.status_code, 200)
            self.assertEqual(full.content, b'0123456789' * 50)
            part = self.client.get(url, HTTP_RANGE='bytes=0-9')
            self.assertEqual(part.status_code, 206)
            self.assertEqual(part.content, b'0123456789')

    def test_a_new_revision_revokes_the_previous_tokens(self):
        import tempfile
        from django.test import override_settings
        from courses.models import Video, VideoAccessToken

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.get(pk=self.video.pk)
            token = VideoAccessToken.issue(self.student, video=video)
            from courses.views import _queue_video_processing
            _queue_video_processing(video, self._upload())
            token.refresh_from_db()
            self.assertTrue(token.is_revoked)

    def test_the_processing_task_is_queued_after_the_transaction_commits(self):
        """on_commit مش بيشتغل جوه TestCase عادي، فالاختبار بيثبت إنه بيتسجّل فعلًا."""
        import tempfile
        from unittest import mock
        from django.test import override_settings
        from courses.models import Video
        from courses.views import _queue_video_processing

        media = tempfile.mkdtemp()
        with override_settings(MEDIA_ROOT=media):
            video = Video.objects.get(pk=self.video.pk)
            # الـ mock بره الـ capture: الـ callbacks بتتنفّذ عند خروج الـ capture block
            with mock.patch('courses.tasks.process_video_watermark.delay') as delay:
                with self.captureOnCommitCallbacks(execute=True) as callbacks:
                    _queue_video_processing(video, self._upload())
            self.assertEqual(len(callbacks), 1, 'the enqueue must be deferred to on_commit')
            self.assertTrue(delay.called, 'the task must actually be queued')
            args = delay.call_args[0]
            self.assertEqual(args[0], video.pk)

    def test_a_video_cannot_have_a_link_and_an_upload_at_once(self):
        from django.core.exceptions import ValidationError
        from courses.models import Video
        video = Video.objects.get(pk=self.video.pk)
        video.source_file = 'course_videos/source/x.mp4'
        with self.assertRaises(ValidationError):
            video.full_clean(exclude=['course', 'title', 'description', 'order', 'duration',
                                      'processing_status', 'watermark_enabled',
                                      'processing_revision', 'source_duration_seconds'])

    def test_the_upload_form_renders_a_file_input_and_the_watermark_flag(self):
        """الحقول لازم تظهر للمدرس الحقيقي — كان فيه VideoForm تاني في views.py هو اللي بيتستخدم."""
        """الخانة موجودة في الفورم اللي المدرس بيشوفه، مش في الفورم بس."""
        from django.urls import reverse
        from courses.models import Course
        course = Course.objects.get(pk=self.course.pk)
        # الملكية بتتحسب من instructor (اسم المستخدم) أو instructor_user
        course.instructor = self.instructor.username
        course.save(update_fields=['instructor'])
        # مدرس حقيقي بالدور، مش سوبر يوزر
        self.instructor.role = 'instructor'
        self.instructor.save(update_fields=['role'])
        self.client.force_login(self.instructor)
        url = reverse('courses:add_video', args=[course.pk, course.slug])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('type="file"', body)
        self.assertIn('name="source_file"', body)
        self.assertIn('name="watermark_enabled"', body)
        self.assertIn('enctype="multipart/form-data"', body)


class FreeCourseEnrollmentTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from courses.models import Course

        User = get_user_model()
        self.student = User.objects.create_user(
            username='free_student',
            email='free_student@example.com',
            password='pass12345',
            role='student',
        )
        self.course = Course.objects.create(
            title='Free Intro Course',
            description='d',
            instructor='teacher-x',
            price=0,
        )
        self.client.force_login(self.student)

    def test_student_enrols_in_free_course_and_chat_opens(self):
        from courses.models import CourseEnrollment
        from courses.views import is_enrolled_in_course

        # Before enrolling: not enrolled, course chat redirects away.
        chat_url = reverse('chatbot:chatbot_course_page', args=[self.course.id])
        self.assertEqual(self.client.get(chat_url).status_code, 302)

        enroll_url = reverse(
            'courses:enroll_course', args=[self.course.id, 'free-intro-course']
        )
        response = self.client.post(enroll_url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(f'/courses/details/{self.course.id}/', response['Location'])

        # Enrollment record exists exactly once, even after a repeat click.
        self.client.post(enroll_url)
        self.assertEqual(
            CourseEnrollment.objects.filter(
                user=self.student, course=self.course
            ).count(),
            1,
        )

        # Course shows up in the my-courses data.
        self.assertTrue(is_enrolled_in_course(self.student, self.course))
        self.assertIn(
            self.course.id,
            list(
                CourseEnrollment.objects.filter(user=self.student)
                .values_list('course_id', flat=True)
            ),
        )

        # Course chat now opens instead of redirecting.
        self.assertEqual(self.client.get(chat_url).status_code, 200)
