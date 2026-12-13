"""E39 — المسار اللي بيدّي وصول مدفوع: كود تسجيل بيتفعّل، والنتيجة وصول فعلي.

ملاحظة مهمة: مفيش تكامل Paymob في الكود (القيمة موجودة في enum بس)، فالسلسلة
اللي البارت بيسميها "start → callback → enrollment" مش موجودة عشان تتختبر.
اللي موجود فعلًا هو تفعيل كود التسجيل، وده المسار المدفوع الحقيقي، وده اللي
بيتغطى هنا. الـ callback بيتغطى في بارت الدفع لما يتكتب.
"""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tests.factories import make_course, make_lesson, make_student, make_user


class EnrollmentCodeFlowTests(TestCase):
    def setUp(self):
        self.admin = make_user(role='student', is_superuser=True)
        self.student = make_student()
        self.course = make_course()
        self.lesson = make_lesson(self.course)
        self.code = 'EDUVIA-TEST-CODE'

    def _make_code(self, **kwargs):
        from marketplace.models import EnrollmentCode
        defaults = {
            'code_hash': EnrollmentCode.hash_code(self.code),
            'course': self.course,
            'created_by': self.admin,
            'max_uses': 1,
            'expires_at': timezone.now() + timedelta(days=30),
            'is_active': True,
        }
        defaults.update(kwargs)
        return EnrollmentCode.objects.create(**defaults)

    def _activate(self, code=None):
        self.client.force_login(self.student)
        return self.client.post(
            '/api/marketplace/courses/%d/activate-code/' % self.course.id,
            data={'code': code or self.code}, content_type='application/json',
        )

    def _can_open_lesson(self):
        self.client.force_login(self.student)
        return self.client.get(reverse('courses:lesson_view', kwargs={
            'course_id': self.course.id, 'course_slug': self.course.slug,
            'lesson_id': self.lesson.id,
        })).status_code

    def test_a_valid_code_creates_the_enrollment_and_grants_access(self):
        from marketplace.models import Enrollment
        self._make_code()
        self.assertNotEqual(self._can_open_lesson(), 200, 'no access before activation')
        response = self._activate()
        self.assertIn(response.status_code, (200, 201))
        enrollment = Enrollment.objects.get(student=self.student, course=self.course)
        self.assertTrue(enrollment.is_active)
        self.assertEqual(enrollment.source, Enrollment.Source.ENROLLMENT_CODE)
        self.assertEqual(self._can_open_lesson(), 200, 'a paid path must end in real access')

    def test_an_invalid_code_grants_nothing(self):
        from marketplace.models import Enrollment
        self._make_code()
        response = self._activate(code='WRONG-CODE')
        self.assertGreaterEqual(response.status_code, 400)
        self.assertFalse(Enrollment.objects.filter(student=self.student, course=self.course).exists())
        self.assertNotEqual(self._can_open_lesson(), 200)

    def test_an_expired_code_grants_nothing(self):
        from marketplace.models import Enrollment
        self._make_code(expires_at=timezone.now() - timedelta(days=1))
        response = self._activate()
        self.assertGreaterEqual(response.status_code, 400)
        self.assertFalse(Enrollment.objects.filter(student=self.student).exists())

    def test_a_code_past_its_use_limit_grants_nothing_to_the_second_student(self):
        from marketplace.models import Enrollment
        self._make_code(max_uses=1)
        self.assertIn(self._activate().status_code, (200, 201))
        second = make_student()
        self.client.force_login(second)
        response = self.client.post(
            '/api/marketplace/courses/%d/activate-code/' % self.course.id,
            data={'code': self.code}, content_type='application/json',
        )
        self.assertGreaterEqual(response.status_code, 400)
        self.assertFalse(Enrollment.objects.filter(student=second).exists())

    def test_activating_twice_does_not_create_a_second_enrollment(self):
        from marketplace.models import Enrollment
        self._make_code(max_uses=2)
        self._activate()
        self._activate()
        self.assertEqual(Enrollment.objects.filter(student=self.student, course=self.course).count(), 1)

    def test_a_non_superuser_cannot_create_enrollment_codes(self):
        from marketplace.services import MarketplaceService
        from rest_framework.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):
            MarketplaceService.ensure_superuser_for_code_creation(self.student)
