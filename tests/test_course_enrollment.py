"""E39 — التسجيل في كورس: مرة واحدة، وتكراره مبيضاعفش، وغير المسجل بيترفض."""
from django.test import TestCase
from django.urls import reverse

from tests.factories import make_course, make_lesson, make_student


class CourseEnrollmentTests(TestCase):
    def setUp(self):
        self.student = make_student()
        self.outsider = make_student()
        self.course = make_course()
        self.lesson = make_lesson(self.course)

    def test_an_enrolled_student_opens_the_lesson(self):
        from courses.models import CourseEnrollment
        CourseEnrollment.objects.create(user=self.student, course=self.course)
        self.client.force_login(self.student)
        url = reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': self.course.slug,
            'lesson_id': self.lesson.id,
        })
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.lesson.title)

    def test_a_student_who_is_not_enrolled_is_sent_away(self):
        from courses.models import CourseEnrollment
        self.client.force_login(self.outsider)
        url = reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': self.course.slug,
            'lesson_id': self.lesson.id,
        })
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            CourseEnrollment.objects.filter(user=self.outsider, course=self.course).exists(),
        )

    def test_a_marketplace_enrollment_also_grants_access(self):
        from tests.factories import make_marketplace_enrollment
        make_marketplace_enrollment(self.student, self.course)
        self.client.force_login(self.student)
        url = reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': self.course.slug,
            'lesson_id': self.lesson.id,
        })
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_a_duplicate_enrollment_cannot_create_a_second_row(self):
        from django.db import IntegrityError, transaction
        from courses.models import CourseEnrollment
        CourseEnrollment.objects.create(user=self.student, course=self.course)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CourseEnrollment.objects.create(user=self.student, course=self.course)
        self.assertEqual(
            CourseEnrollment.objects.filter(user=self.student, course=self.course).count(), 1,
        )

    def test_a_deactivated_marketplace_enrollment_stops_access(self):
        from tests.factories import make_marketplace_enrollment
        enrollment = make_marketplace_enrollment(self.student, self.course, is_active=False)
        self.client.force_login(self.student)
        url = reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': self.course.slug,
            'lesson_id': self.lesson.id,
        })
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertFalse(enrollment.is_active)
