"""E36 — السياسة الواحدة: كل سطح بيدي نفس الإجابات اللي كان بيديها قبل التوحيد."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core.access import can_access, get_access_policy, access_denied_message

SURFACES = ['performance_analysis', 'projects', 'skills_market', 'workshops',
            'chatbot', 'competitions', 'mentorship']
CORE_SURFACES = ['performance_analysis', 'projects', 'skills_market', 'workshops']
LEGACY_SURFACES = ['chatbot', 'competitions']


class AccessPolicyTests(TestCase):
    def setUp(self):
        from courses.models import Course, CourseEnrollment
        User = get_user_model()
        self.User = User
        self.course = Course.objects.create(title='Policy Course', description='d', instructor='someone')
        self.superuser = User.objects.create_user(username='p-super', password='x', is_superuser=True)
        self.staff = User.objects.create_user(username='p-staff', password='x', is_staff=True)
        self.student = User.objects.create_user(username='p-student', password='x')
        self.outsider = User.objects.create_user(username='p-outsider', password='x')
        self.owner = User.objects.create_user(username='p-owner', password='x')
        Course.objects.create(title='Owned Course', description='d', instructor='p-owner')
        CourseEnrollment.objects.create(user=self.student, course=self.course)
        # طالب عنده تسجيل قديم جدًا (أكتر من 60 يوم) — مفيش أي نشاط حديث
        self.stale = User.objects.create_user(username='p-stale', password='x')
        old = CourseEnrollment.objects.create(user=self.stale, course=self.course)
        CourseEnrollment.objects.filter(pk=old.pk).update(
            enrolled_at=timezone.now() - timedelta(days=400))
        # طالب عنده نشاط مشاهدة بس (المسار اللي بيقرأ VideoProgress.last_watched)
        self.watcher = User.objects.create_user(username='p-watcher', password='x')

    def answers(self, user):
        return {s: can_access(user, s) for s in SURFACES}

    def test_superuser_gets_every_surface(self):
        self.assertEqual(set(self.answers(self.superuser).values()), {True})

    def test_staff_gets_the_core_surfaces_and_mentorship_but_not_chatbot_or_competitions(self):
        """الفروق دي موجودة في الكود النهاردة، ومقصود تثبيتها مش توحيدها."""
        a = self.answers(self.staff)
        for s in CORE_SURFACES + ['mentorship']:
            self.assertTrue(a[s], s)
        for s in LEGACY_SURFACES:
            self.assertFalse(a[s], s)

    def test_an_enrolled_student_gets_every_surface(self):
        # E52: mentorship used to refuse an enrolled student because its
        # requirement read UserProfile.enrolled_courses, a field that does not
        # exist. The owner asked for that to be fixed, so it now matches the
        # other surfaces.
        a = self.answers(self.student)
        for s in SURFACES:
            self.assertTrue(a[s], s)

    def test_a_stale_enrollment_gets_nothing(self):
        self.assertEqual(set(self.answers(self.stale).values()), {False})

    def test_the_video_progress_branch_grants_access_now_that_the_field_exists(self):
        """E52: VideoProgress gained last_watched, so this branch is live again."""
        from courses.models import Video, VideoProgress
        video = Video.objects.create(course=self.course, title="V", video_url="https://example.com/v",
                                     description="d", order=1)
        row = VideoProgress.objects.create(user=self.watcher, video=video)
        VideoProgress.objects.filter(pk=row.pk).update(last_watched=timezone.now())
        for s in CORE_SURFACES:
            self.assertTrue(can_access(self.watcher, s), s)
        VideoProgress.objects.filter(pk=row.pk).update(
            last_watched=timezone.now() - timedelta(days=200))
        self.assertEqual(set(self.answers(self.watcher).values()), {False})
    def test_an_instructor_owner_gets_the_feature_surfaces(self):
        a = self.answers(self.owner)
        for s in CORE_SURFACES + LEGACY_SURFACES:
            self.assertTrue(a[s], s)

    def test_a_user_with_nothing_gets_nothing(self):
        self.assertEqual(set(self.answers(self.outsider).values()), {False})

    def test_anonymous_and_none_are_refused_everywhere(self):
        from django.contrib.auth.models import AnonymousUser
        for user in (None, AnonymousUser()):
            for s in SURFACES:
                self.assertFalse(can_access(user, s), s)

    def test_an_unknown_feature_is_refused_not_granted(self):
        self.assertFalse(can_access(self.superuser, 'no_such_feature'))

    def test_the_legacy_wrappers_give_the_same_answers_as_the_policy(self):
        import access_control
        import mentorship.access_control as mentorship_access

        for user in (self.superuser, self.staff, self.student, self.stale,
                     self.watcher, self.outsider, self.owner):
            self.assertEqual(access_control.can_access_chatbot(user), can_access(user, 'chatbot'))
            self.assertEqual(access_control.can_access_competitions(user), can_access(user, 'competitions'))
            self.assertEqual(mentorship_access.can_access_mentorship(user), can_access(user, 'mentorship'))
            self.assertEqual(mentorship_access.can_access_protected_features(user),
                             can_access(user, 'mentorship'))

    def test_a_malformed_policy_setting_falls_back_to_the_default_window(self):
        from django.test import override_settings
        with override_settings(ACCESS_POLICY={'window_days': 'not-a-number', 'features': {}}):
            self.assertEqual(get_access_policy()['window_days'], 60)
        with override_settings(ACCESS_POLICY={'window_days': -5}):
            self.assertEqual(get_access_policy()['window_days'], 60)

    def test_a_policy_change_takes_effect_on_the_next_call(self):
        from django.test import override_settings
        self.assertTrue(can_access(self.student, 'projects'))
        with override_settings(ACCESS_POLICY={'features': {'projects': ['none_requirement']}}):
            self.assertFalse(can_access(self.student, 'projects'),
                             'a changed policy must apply immediately, not from a cached decision')

    def test_the_rejection_message_comes_from_the_same_source(self):
        from django.test import override_settings
        self.assertTrue(access_denied_message())
        with override_settings(ACCESS_POLICY={'message': 'رسالة تجريبية'}):
            self.assertEqual(access_denied_message(), 'رسالة تجريبية')

    def test_a_superuser_passes_even_if_the_policy_forgets_them(self):
        """السلوك المحفوظ: السوبر يوزر بيدخل كل سطح، حتى لو السياسة ما ذكرتهوش."""
        from django.test import override_settings
        with override_settings(ACCESS_POLICY={'features': {'projects': ['recent_course_enrollment']}}):
            self.assertTrue(can_access(self.superuser, 'projects'))

    def test_the_window_boundary_is_inclusive_at_59_and_excludes_at_61_days(self):
        from datetime import timedelta
        from django.utils import timezone
        from courses.models import CourseEnrollment
        User = self.User
        near = User.objects.create_user(username='p-59', password='x')
        row = CourseEnrollment.objects.create(user=near, course=self.course)
        CourseEnrollment.objects.filter(pk=row.pk).update(
            enrolled_at=timezone.now() - timedelta(days=59))
        self.assertTrue(can_access(near, 'projects'), '59 days old must still count')

        far = User.objects.create_user(username='p-61', password='x')
        row2 = CourseEnrollment.objects.create(user=far, course=self.course)
        CourseEnrollment.objects.filter(pk=row2.pk).update(
            enrolled_at=timezone.now() - timedelta(days=61))
        self.assertFalse(can_access(far, 'projects'), '61 days old must not count')

    def test_a_bad_policy_is_reported_by_the_system_check(self):
        from django.test import override_settings
        from core.access import check_access_policy
        with override_settings(ACCESS_POLICY={'window_days': 'sixty',
                                              'features': {'projects': ['not_a_requirement']}}):
            problems = check_access_policy()
        ids = {p.id for p in problems}
        self.assertIn('access.E002', ids)
        self.assertIn('access.E005', ids)

    def test_the_window_value_is_not_duplicated_outside_the_policy(self):
        """مفيش 60 مدفون في الموديولات القديمة — الرقم بيتقرأ من السياسة."""
        import pathlib
        for path in ('access_control.py', 'mentorship/access_control.py'):
            text = pathlib.Path(path).read_text(encoding='utf-8')
            self.assertNotIn('timedelta(days=60)', text, path)
            self.assertNotIn('= 60', text, path)

    def test_a_malformed_policy_can_never_grant_access_to_someone_with_nothing(self):
        """الرجوع للافتراضي = قاعدة اليوم بالحرف، ومش بيدّي وصول لحد مالوش حاجة."""
        from django.test import override_settings
        cases = [None, 'garbage', {'window_days': 30}, {'features': {'projects': ['nope']}},
                 {'features': {'projects': []}}, {'features': ['projects']},
                 {'window_days': -1}, {'window_days': True}]
        for value in cases:
            with override_settings(ACCESS_POLICY=value):
                for feature in SURFACES:
                    self.assertFalse(can_access(self.outsider, feature),
                                     '%r granted %s to a user with nothing' % (value, feature))

    def test_a_bool_window_falls_back_to_the_default_at_runtime(self):
        from django.test import override_settings
        with override_settings(ACCESS_POLICY={'window_days': True}):
            self.assertEqual(get_access_policy()['window_days'], 60)
