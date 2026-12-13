from django.test import TestCase


class PublicPagesTests(TestCase):
    """الصفحات العامة تفتح لزائر غير مسجل"""

    def test_home_page_returns_200(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'pages/home.html')
        self.assertContains(response, '</html>')

    def test_about_page_returns_200(self):
        response = self.client.get('/about/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'data-i18n="nav_about"')
        self.assertContains(response, 'data-i18n="mission_title"')
        self.assertContains(response, '</html>')
        # الصفحة بترث base.html: مفيش <html> أو <footer> تاني جوه المحتوى
        self.assertNotContains(response, 'id="html-root"')
        self.assertEqual(response.content.count(b'<footer'), 1)

    def test_contact_us_page_returns_200(self):
        response = self.client.get('/contact_us/')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'data-i18n="nav_contact"')
        self.assertContains(response, 'data-i18n="support_title"')
        self.assertContains(response, 'wa.me/201029102507')
        self.assertEqual(response.content.count(b'<footer'), 1)


class HomeNumbersTests(TestCase):
    """كل رقم على الرئيسية محسوب من الداتابيز، ومفيش أرقام ثابتة ولا لينكات ميتة."""

    def test_home_counts_come_from_the_database(self):
        from django.contrib.auth import get_user_model
        from courses.models import Course
        for i in range(3):
            Course.objects.create(title='E32 Course %d' % i, description='d', instructor='inst')
        get_user_model().objects.create_user(username='e32-student', role='student')

        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['course_count'], Course.objects.count())
        self.assertEqual(
            response.context['student_count'],
            get_user_model().objects.filter(role='student').count(),
        )

    def test_home_has_no_hardcoded_marketing_numbers_or_dead_host(self):
        response = self.client.get('/')
        body = response.content.decode()
        for stale in ('500+', '12K', '98%', 'fly.dev'):
            self.assertNotIn(stale, body, 'hardcoded or dead value still on the page: %s' % stale)

    def test_adding_a_course_changes_the_published_count(self):
        from courses.models import Course
        before = self.client.get('/').context['course_count']
        Course.objects.create(title='E32 New Course', description='d', instructor='inst')
        after = self.client.get('/').context['course_count']
        self.assertEqual(after, before + 1)


class SiteUrlTests(TestCase):
    """canonical و JSON-LD بيستخدموا SITE_URL مش هوست ثابت."""

    def test_site_url_setting_is_used_in_jsonld(self):
        from django.conf import settings
        self.assertTrue(settings.SITE_URL.startswith('https://'))
        response = self.client.get('/projects/room/create/', follow=True)
        body = response.content.decode()
        self.assertNotIn('fly.dev', body)
        self.assertIn(settings.SITE_URL, body)
