"""E45 tests: real models, no network. Run: manage.py test courses.tests_certificates"""
import json
import re
from datetime import datetime, timezone as dt_tz
from unittest import mock
from xml.sax.saxutils import escape

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse
from reportlab.platypus import SimpleDocTemplate

from accounts.models import Profile
from courses.models import (
    Certificate, Course, CourseEnrollment, Lesson, LessonProgress, Section,
)
from courses.views_certificates import arabic_date, certificate_verify_url

User = get_user_model()
NAME = 'سلمى حسن'
EMAIL = 'student-private@example.com'
USERNAME = 'cert-private-user'
PHONE = '01012345678'
ISSUED = datetime(2026, 3, 5, 12, 0, tzinfo=dt_tz.utc)      # 14:00 in Cairo, same day


class CertBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username=USERNAME, email=EMAIL, role='student')
        # Written with update(): saving the User afterwards re-saves the cached
        # profile instance and would wipe full_name back to empty.
        self.profile, _ = Profile.objects.get_or_create(user=self.user)
        Profile.objects.filter(pk=self.profile.pk).update(full_name=NAME, phone_number=PHONE)
        self.profile.refresh_from_db()
        self.course = Course.objects.create(
            title='دورة الاختبار', description='d', instructor='teacher-x', is_finished=True)
        self.certificate = Certificate.objects.create(user=self.user, course=self.course)
        Certificate.objects.filter(pk=self.certificate.pk).update(issued_at=ISSUED)
        self.certificate.refresh_from_db()
        self.number = self.certificate.certificate_number
        self.url = reverse('courses:verify_certificate', args=[self.number])
        self.json_url = reverse('courses:verify_certificate_json', args=[self.number])

    def get_ar(self, path):
        """Request as an Arabic visitor: these assertions are about the Arabic copy."""
        self.client.cookies['django_language'] = 'ar'
        return self.client.get(path)

    def make_eligible(self):
        """Finished course, enrolled, every lesson completed (the lesson page's rule)."""
        section = Section.objects.create(course=self.course, title='S')
        lesson = Lesson.objects.create(section=section, title='L', lesson_type='text')
        CourseEnrollment.objects.create(user=self.user, course=self.course)
        LessonProgress.objects.create(user=self.user, lesson=lesson, completed=True)


class VerifyPageTests(CertBase):
    def test_public_page_shows_the_facts_without_login(self):
        response = self.get_ar(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'base.html')
        for text in (NAME, 'دورة الاختبار', '5 مارس 2026', self.number):
            self.assertContains(response, text)
        self.assertContains(response, 'مُعلَّم على أنه منتهٍ')
        self.assertContains(response, 'لا يحتوي نموذج الشهادة على حقل للإلغاء')
        self.assertContains(response, 'عامة ويمكن مشاركتها')

    def test_unfinished_course_is_stated_plainly(self):
        Course.objects.filter(pk=self.course.pk).update(is_finished=False)
        self.assertContains(self.get_ar(self.url), 'غير مُعلَّم على أنه منتهٍ')

    def test_date_uses_the_cairo_day(self):
        self.assertEqual(arabic_date(datetime(2026, 12, 31, 22, 30, tzinfo=dt_tz.utc)),
                         '1 يناير 2027')

    def test_unknown_and_malformed_numbers_are_404(self):
        for path in ('/courses/certificates/00000000-0000-4000-8000-000000000000/',
                     '/courses/certificates/not-a-uuid/',
                     '/courses/certificates/12345/json/',
                     '/courses/certificates/00000000-0000-4000-8000-000000000000/json/'):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_post_is_refused(self):
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_page_is_not_for_search_indexing(self):
        self.assertEqual(self.client.get(self.url)['X-Robots-Tag'], 'noindex')

    def test_headings_and_labels_contain_no_latin_letters(self):
        html = self.get_ar(self.url).content.decode()
        parts = re.findall(r'<(?:h1|h2|dt)[^>]*>(.*?)</(?:h1|h2|dt)>', html, re.S)
        parts += re.findall(r'<p class="cv-[^"]*">(.*?)</p>', html, re.S)
        self.assertGreaterEqual(len(parts), 8)
        for part in parts:
            self.assertIsNone(re.search(r'[A-Za-z]', re.sub(r'<[^>]+>', '', part)), part)


class JsonTests(CertBase):
    def test_json_ld_matches_the_page(self):
        response = self.client.get(self.json_url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('application/ld+json'))
        data = json.loads(response.content)
        self.assertEqual(data['@context'], 'https://schema.org')
        self.assertEqual(data['@type'], 'EducationalOccupationalCredential')
        self.assertEqual(data['identifier'], self.number)
        self.assertEqual(data['dateCreated'], '2026-03-05T14:00:00+02:00')
        self.assertEqual(data['url'], 'http://testserver' + self.url)
        self.assertEqual(data['credentialSubject'], {'@type': 'Person', 'name': NAME})
        self.assertEqual(data['about'], {'@type': 'Course', 'name': 'دورة الاختبار'})
        self.assertEqual(data['recognizedBy'], {'@type': 'Organization', 'name': 'Eduvia'})
        self.assertIn('دورة الاختبار', data['name'])
        page = self.client.get(self.url).content.decode()
        for value in (data['credentialSubject']['name'], data['about']['name'], data['identifier']):
            self.assertIn(value, page)

    def test_privacy_on_page_and_json(self):
        for url in (self.url, self.json_url):
            body = self.client.get(url).content.decode()
            for private in (EMAIL, USERNAME, PHONE, 'example.com'):
                self.assertNotIn(private, body, (url, private))

    def test_name_falls_back_to_the_username_without_a_full_name(self):
        Profile.objects.filter(pk=self.profile.pk).update(full_name='')
        data = json.loads(self.client.get(self.json_url).content)
        self.assertEqual(data['credentialSubject']['name'], USERNAME)


class HelperTests(CertBase):
    def test_verify_url_is_absolute_and_ends_with_the_number(self):
        url = certificate_verify_url(RequestFactory().get('/'), self.certificate)
        self.assertTrue(url.startswith('http://testserver/'))
        self.assertTrue(url.endswith(self.number + '/'))      # the route has a trailing slash


class IntegrationTests(CertBase):
    def details(self):
        self.client.force_login(self.user)
        return self.client.get(reverse('courses:course_details',
                                       args=[self.course.pk, self.course.slug]))

    def test_course_page_links_to_verification_only_with_a_certificate(self):
        self.make_eligible()
        self.assertContains(self.details(), 'href="%s"' % self.url)
        Certificate.objects.filter(pk=self.certificate.pk).delete()
        self.assertNotContains(self.details(), '/courses/certificates/')

    def test_pdf_still_downloads_and_prints_the_verification_url(self):
        self.make_eligible()
        self.client.force_login(self.user)
        captured = []
        original = SimpleDocTemplate.build

        def spy(doc, flowables, *args, **kwargs):
            captured.extend(list(flowables))
            return original(doc, flowables, *args, **kwargs)

        with mock.patch.object(SimpleDocTemplate, 'build', spy):
            response = self.client.get(reverse(
                'courses:download_certificate', args=[self.course.pk, self.course.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))
        number = Certificate.objects.get(user=self.user, course=self.course).certificate_number
        expected = 'http://testserver' + reverse('courses:verify_certificate', args=[number])
        texts = [str(getattr(item, 'text', '')) for item in captured]
        self.assertTrue(any(escape(expected) in t for t in texts), texts)
