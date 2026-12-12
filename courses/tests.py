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
        self.assertContains(response, 'https://www.youtube.com/embed/test')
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
        self.assertContains(response, 'https://www.youtube.com/embed/test')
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
