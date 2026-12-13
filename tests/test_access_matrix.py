"""E39 — مصفوفة الصلاحيات: القرار بيجي من السياسة الواحدة، مش من فرع ميت.

الاختبار مش بيكرّر جدول السياسة؛ بيختبر النتيجة اللي المستخدم بيشوفها
(can_access) لسبعة أنواع مستخدمين على كل الأسطح، والثلاث حالات اللي اتصلحت
في E36 و E37 (تسجيل عام بدون دور، حفظ عادي مبيغيّرش is_staff، ومصفوفة السياسة).
"""
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from tests.factories import make_course, make_group, make_instructor, make_student

SURFACES = ['performance_analysis', 'projects', 'skills_market', 'workshops',
            'chatbot', 'competitions', 'mentorship']


class AccessMatrixTests(TestCase):
    def setUp(self):
        from courses.models import CourseEnrollment
        self.enrolled = make_student()
        self.stale = make_student()
        self.owner = make_instructor()
        make_course(instructor=self.owner)  # صاحب كورس فعلي، مش دور بس
        self.nobody = make_student()
        self.staff = make_student(is_staff=True)
        self.superuser = make_student(is_superuser=True)
        course = make_course()
        CourseEnrollment.objects.create(user=self.enrolled, course=course)
        old = CourseEnrollment.objects.create(user=self.stale, course=course)
        from django.utils import timezone
        from datetime import timedelta
        CourseEnrollment.objects.filter(pk=old.pk).update(
            enrolled_at=timezone.now() - timedelta(days=400))

    def answers(self, user):
        from core.access import can_access
        return {s: can_access(user, s) for s in SURFACES}

    def test_the_matrix_for_every_kind_of_user(self):
        from core.access import can_access
        expected = {
            'superuser': {s: True for s in SURFACES},
            'staff': {**{s: True for s in SURFACES[:4]}, 'mentorship': True,
                      'chatbot': False, 'competitions': False},
            'enrolled': {**{s: True for s in SURFACES if s != 'mentorship'}, 'mentorship': False},
            'stale': {s: False for s in SURFACES},
            'instructor_owner': {**{s: True for s in SURFACES if s != 'mentorship'}, 'mentorship': False},
            'nobody': {s: False for s in SURFACES},
        }
        users = {'superuser': self.superuser, 'staff': self.staff, 'enrolled': self.enrolled,
                 'stale': self.stale, 'instructor_owner': self.owner, 'nobody': self.nobody}
        for label, user in users.items():
            self.assertEqual(self.answers(user), expected[label], label)

    def test_anonymous_is_refused_everywhere(self):
        from core.access import can_access
        for s in SURFACES:
            self.assertFalse(can_access(AnonymousUser(), s), s)

    def test_an_unknown_feature_is_refused_even_for_a_superuser(self):
        from core.access import can_access
        self.assertFalse(can_access(self.superuser, 'not_a_feature'))

    def test_a_broken_policy_never_grants_to_someone_with_nothing(self):
        from django.test import override_settings
        from core.access import can_access
        for value in (None, 'garbage', {'window_days': 0}, {'features': {'projects': []}},
                      {'features': {'projects': ['nope']}}, {'window_days': True}):
            with override_settings(ACCESS_POLICY=value):
                for s in SURFACES:
                    self.assertFalse(can_access(self.nobody, s), '%r granted %s' % (value, s))

    def test_signup_cannot_produce_an_instructor_or_a_staff_account(self):
        """E37 regression: التسجيل العام مكان بياخد دور، وكان تصعيد صلاحيات."""
        from accounts.forms import RegistrationForm
        form = RegistrationForm(data={
            'username': 'e39-signup', 'email': 'e39@example.com', 'role': 'instructor',
            'password1': 'Zx9!passw0rd', 'password2': 'Zx9!passw0rd',
        })
        self.assertTrue(form.is_valid())
        user = form.save()
        user.refresh_from_db()
        self.assertEqual(user.role, 'student')
        self.assertFalse(user.is_staff)

    def test_a_plain_save_never_takes_staff_away(self):
        """E37 regression: الحفظ العادي مبيغيّرش is_staff."""
        user = make_student(is_staff=True)
        for _ in range(2):
            user.first_name = 'x'
            user.save()
            user.refresh_from_db()
            self.assertTrue(user.is_staff)
            self.assertEqual(user.role, 'student')

    def test_the_legacy_modules_still_answer_through_the_policy(self):
        import access_control
        import mentorship.access_control as mentorship_access
        from core.access import can_access
        for user in (self.enrolled, self.staff, self.nobody, self.owner):
            self.assertEqual(access_control.can_access_chatbot(user), can_access(user, 'chatbot'))
            self.assertEqual(access_control.can_access_competitions(user), can_access(user, 'competitions'))
            self.assertEqual(mentorship_access.can_access_mentorship(user), can_access(user, 'mentorship'))
