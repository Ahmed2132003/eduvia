"""E11B tests: the Buy Course CTAs send a priced course to the payment flow.

Run: manage.py test courses.tests_e11b
"""
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse

from courses.models import Course, CourseEnrollment
from courses.templatetags.course_tags import course_checkout_url
from courses.views import enroll_course

User = get_user_model()


def make_course(title, price, **kw):
    data = dict(
        title=title,
        description='d',
        instructor='teacher-e11b',
        price=Decimal(price),
        category='programming',
        difficulty='beginner',
    )
    data.update(kw)
    return Course.objects.create(**data)


class CheckoutUrlTests(TestCase):
    """The tag is the single place that decides where a Buy Course button goes."""

    def setUp(self):
        self.paid = make_course('Paid course', '250')
        self.free = make_course('Free course', '0')

    def test_priced_course_goes_to_the_payment_flow(self):
        self.assertEqual(
            course_checkout_url(self.paid),
            reverse('payments:start_course_payment', args=[self.paid.id]),
        )

    def test_free_course_keeps_the_enrollment_code_page(self):
        self.assertEqual(
            course_checkout_url(self.free),
            f"{reverse('marketplace_checkout')}?course_id={self.free.id}",
        )

    def test_a_zero_price_set_as_decimal_stays_on_the_code_page(self):
        course = make_course('Zero course', '0.00')
        self.assertEqual(
            course_checkout_url(course),
            f"{reverse('marketplace_checkout')}?course_id={course.id}",
        )

    def test_priced_url_matches_the_target_of_the_legacy_enroll_route(self):
        student = User.objects.create_user(username='e11b-legacy', role='student')
        request = RequestFactory().get('/')
        request.user = student
        response = enroll_course(request, self.paid.id, 'paid-course')
        self.assertEqual(response.url, course_checkout_url(self.paid))


class CatalogCtaTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            username='e11b-student', role='student', password='pass12345'
        )
        self.paid = make_course('Catalog paid', '150')
        self.free = make_course('Catalog free', '0')

    def test_catalog_buy_button_sends_a_priced_course_to_payments(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse('courses:courses'))
        self.assertContains(
            response,
            f'href="{reverse("payments:start_course_payment", args=[self.paid.id])}"',
        )
        self.assertNotContains(
            response, f'/api/marketplace/checkout/?course_id={self.paid.id}'
        )

    def test_catalog_keeps_the_enrollment_code_page_for_a_free_course(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse('courses:courses'))
        self.assertContains(
            response, f'/api/marketplace/checkout/?course_id={self.free.id}'
        )

    def test_enrolled_student_still_gets_the_view_course_button(self):
        CourseEnrollment.objects.create(user=self.student, course=self.paid)
        self.client.force_login(self.student)
        response = self.client.get(reverse('courses:courses'))
        self.assertContains(
            response,
            reverse('courses:course_details', args=[self.paid.id, self.paid.get_slug()]),
        )
        self.assertNotContains(
            response,
            f'href="{reverse("payments:start_course_payment", args=[self.paid.id])}"',
        )

    @mock.patch('payments.views.paymob.create_payment_key', return_value='tok-e11b')
    @mock.patch('payments.views.paymob.create_order', return_value=4242)
    def test_the_target_of_the_catalog_button_opens_the_paymob_iframe(
        self, order_mock, key_mock
    ):
        self.client.force_login(self.student)
        url = reverse('payments:start_course_payment', args=[self.paid.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'payment_token=tok-e11b')


class CtaTemplateWiringTests(TestCase):
    """The three CTA templates must ask the tag, not hardcode the marketplace URL."""

    TEMPLATES = (
        'courses/templates/courses/courses.html',
        'courses/templates/courses/course_details.html',
        'courses/templates/courses/course_curriculum.html',
    )

    def read(self, relative):
        return (Path(settings.BASE_DIR) / relative).read_text(encoding='utf-8')

    def test_no_cta_template_hardcodes_the_checkout_url(self):
        for relative in self.TEMPLATES:
            text = self.read(relative)
            self.assertNotIn('/api/marketplace/checkout/?course_id=', text, relative)
            self.assertIn('{% course_checkout_url course %}', text, relative)

    def test_course_pages_keep_a_way_to_the_enrollment_code_page(self):
        for relative in (
            'courses/templates/courses/course_details.html',
            'courses/templates/courses/course_curriculum.html',
        ):
            self.assertIn(
                "{% url 'marketplace_checkout' %}?course_id=",
                self.read(relative),
                relative,
            )

    def test_curriculum_template_loads_the_tag_library(self):
        text = self.read('courses/templates/courses/course_curriculum.html')
        load_lines = [line for line in text.splitlines() if line.startswith('{% load')]
        self.assertTrue(any('course_tags' in line for line in load_lines), load_lines)
