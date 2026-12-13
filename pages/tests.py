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


class SeoTests(TestCase):
    """robots.txt و sitemap.xml والميتا."""

    def test_robots_txt_returns_200_and_points_at_the_sitemap(self):
        from django.conf import settings
        response = self.client.get('/robots.txt')
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/plain', response['Content-Type'])
        body = response.content.decode()
        self.assertIn('Sitemap: %s/sitemap.xml' % settings.SITE_URL.rstrip('/'), body)
        # robots.txt مش حائط حماية، بس لازم يمنع المناطق الخاصة
        self.assertIn('Disallow: /accounts/', body)
        self.assertIn('Disallow: /notifications/', body)

    def test_sitemap_returns_200_with_site_url_hosts_only(self):
        from django.conf import settings
        response = self.client.get('/sitemap.xml')
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        locs = __import__('re').findall(r'<loc>([^<]+)</loc>', body)
        self.assertTrue(locs)
        for loc in locs:
            self.assertTrue(
                loc.startswith(settings.SITE_URL + '/'),
                'sitemap entry does not use SITE_URL: %s' % loc,
            )
        self.assertNotIn('testserver', body)

    def test_sitemap_lists_only_pages_a_crawler_can_reach(self):
        """صفحات الكورسات محمية بتسجيل الدخول، فمكانها مش في الـ sitemap."""
        from courses.models import Course
        Course.objects.create(title='SEO Course', description='d', instructor='inst')
        body = self.client.get('/sitemap.xml').content.decode()
        self.assertNotIn('/courses/details/', body)

    def test_sitemap_uses_the_real_course_route_when_courses_are_public(self):
        from courses.models import Course
        from pages import sitemaps as pages_sitemaps
        Course.objects.create(title='SEO Course', description='d', instructor='inst')
        original = pages_sitemaps.COURSE_PAGES_ARE_PUBLIC
        pages_sitemaps.COURSE_PAGES_ARE_PUBLIC = True
        try:
            body = self.client.get('/sitemap.xml').content.decode()
        finally:
            pages_sitemaps.COURSE_PAGES_ARE_PUBLIC = original
        self.assertIn('/courses/details/', body)

    def test_course_page_has_a_description_from_the_course_and_valid_jsonld(self):
        import json as _json
        from django.contrib.auth import get_user_model
        from courses.models import Course
        user = get_user_model().objects.create_user(username='e33-seo', role='student')
        user.is_superuser = True
        user.is_staff = True
        user.save()
        paid = Course.objects.create(title='Paid Course', description='كورس مدفوع بوصف حقيقي', instructor='inst', price=250)
        free = Course.objects.create(title='Free Course', description='كورس مجاني', instructor='inst', price=0)
        self.client.force_login(user)
        for course, expect_offers in ((paid, True), (free, False)):
            url = '/courses/details/%d/%s/' % (course.id, course.get_slug())
            body = self.client.get(url, follow=True).content.decode()
            self.assertIn('name="description"', body)
            import re as _re
            match = _re.search(r'<script type="application/ld\+json">(.*?)</script>', body, _re.S)
            self.assertIsNotNone(match, 'no JSON-LD on the course page')
            data = _json.loads(match.group(1))
            self.assertEqual(data['@type'], 'Course')
            self.assertEqual(data['name'], course.title)
            self.assertEqual('offers' in data, expect_offers)
            if expect_offers:
                # سعر JSON-LD لازم يكون بنقطة، مش بالفاصلة العربية
                self.assertRegex(data['offers']['price'], r'^\d+\.\d+$')

    def test_every_sitemap_url_answers_an_anonymous_client_with_200(self):
        """أي لينك في الخريطة لازم يفتح لزائر مجهول من غير تحويل — ده الاختبار اللي بيمسك الكورسات."""
        import re as _re
        body = self.client.get('/sitemap.xml').content.decode()
        locs = _re.findall(r'<loc>([^<]+)</loc>', body)
        self.assertTrue(locs)
        for loc in locs:
            path = loc.split('https://eduvia-learn.online', 1)[-1]
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, 'sitemap URL not publicly reachable: %s' % path)

    def test_sitemap_is_valid_xml_and_marks_itself_noindex(self):
        from xml.etree import ElementTree
        response = self.client.get('/sitemap.xml')
        self.assertEqual(response['Content-Type'], 'application/xml')
        self.assertEqual(response['X-Robots-Tag'], 'noindex')
        tree = ElementTree.fromstring(response.content)
        ns = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
        self.assertTrue(tree.findall(ns + 'url'))

    def test_course_pages_are_login_only_while_the_sitemap_flag_is_off(self):
        """الناحية التانية للحماية: طول ما العلم False، الزائر المجهول لازم يترحّل."""
        from courses.models import Course
        course = Course.objects.create(title='Gated Course', description='d', instructor='inst')
        url = '/courses/details/%d/%s/' % (course.id, course.get_slug())
        response = self.client.get(url)
        self.assertIn(response.status_code, (301, 302), 'course page is not login-gated any more')

    def test_jsonld_price_keeps_a_dot_with_tricky_prices(self):
        import json as _json
        import re as _re
        from django.contrib.auth import get_user_model
        from courses.models import Course
        user = get_user_model().objects.create_user(username='e33-price', role='student')
        user.is_superuser = True
        user.is_staff = True
        user.save()
        self.client.force_login(user)
        for price, expected in (('199.50', '199.50'), ('1250.00', '1250.00')):
            course = Course.objects.create(title='Priced %s' % price, description='d', instructor='inst', price=price)
            url = '/courses/details/%d/%s/' % (course.id, course.get_slug())
            body = self.client.get(url, follow=True).content.decode()
            match = _re.search(r'<script type="application/ld\+json">(.*?)</script>', body, _re.S)
            data = _json.loads(match.group(1))
            self.assertEqual(data['offers']['price'], expected)
