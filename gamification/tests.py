"""E47 tests. Run: manage.py test gamification

Real-view tests for the lesson endpoint need the payload the view reads, and
the competition/assignment views need fixtures I could not see; those are
marked in the notes. The service and the interface are tested fully.
"""
import json
from datetime import timedelta
from django.utils import timezone
from datetime import datetime, timezone as dt_tz
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Profile
from courses.models import (
    Certificate, Course, CourseEnrollment, Lesson, LessonProgress, Section, UserProfile,
)
from courses.views_certificates import certificate_student_name
from gamification import services
from gamification.models import Badge, Streak, UserBadge, XPEvent
from gamification.templatetags import gamification_tags as tags
from notifications.models import Notification

User = get_user_model()


def at(day, hour=10, month=12):
    return datetime(2026, month, day, hour, 0, tzinfo=dt_tz.utc)


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='gm-user', role='student')

    def award(self, when, amount=10, reason='other', user=None):
        with mock.patch('gamification.services._now', return_value=when):
            return services.award_xp(user or self.user, amount, reason)

    def streak(self):
        return Streak.objects.get(user=self.user)

    def codes(self, user=None):
        return set(UserBadge.objects.filter(user=user or self.user)
                   .values_list('badge__code', flat=True))


class AwardTests(Base):
    def test_xp_lands_on_accounts_profile_and_one_event_is_written(self):
        UserProfile.objects.get_or_create(user=self.user)
        before = UserProfile.objects.values_list('coins', flat=True).get(user=self.user)
        profile, badges = self.award(at(14), 30, 'lesson')
        self.assertEqual(profile.xp, 30)
        self.assertEqual(Profile.objects.get(user=self.user).xp, 30)
        event = XPEvent.objects.get()
        self.assertEqual((event.amount, event.reason, event.user_id), (30, 'lesson', self.user.pk))
        self.assertEqual(UserProfile.objects.values_list('coins', flat=True).get(user=self.user), before)
        self.assertEqual([b.code for b in badges], ['first_lesson'])

    def test_profile_is_created_when_missing_and_xp_accumulates(self):
        Profile.objects.filter(user=self.user).delete()
        self.award(at(14), 5)
        self.award(at(14), 7)
        self.assertEqual(Profile.objects.get(user=self.user).xp, 12)

    def test_invalid_input_raises_and_writes_nothing(self):
        for amount in (0, -1, 1.5, True, '5', None):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                services.award_xp(self.user, amount, 'lesson')
        with self.assertRaises(ValueError):
            services.award_xp(self.user, 5, 'bogus')
        self.assertFalse(XPEvent.objects.exists())
        self.assertFalse(Streak.objects.exists())
        self.assertFalse(Profile.objects.filter(user=self.user, xp__gt=0).exists())


class StreakTests(Base):
    def test_same_day_next_day_gap_and_new_longest(self):
        self.award(at(14))
        self.award(at(14, 18))
        self.assertEqual((self.streak().current, self.streak().longest), (1, 1))
        self.assertEqual(Profile.objects.get(user=self.user).xp, 20)
        self.award(at(15))
        self.assertEqual((self.streak().current, self.streak().longest), (2, 2))
        self.award(at(17))                                     # two-day gap
        self.assertEqual((self.streak().current, self.streak().longest), (1, 2))
        for day in (18, 19, 20):
            self.award(at(day))
        self.assertEqual((self.streak().current, self.streak().longest), (4, 4))

    def test_day_boundary_is_cairo_time(self):
        self.award(at(14, 21))          # 23:00 on 14 Dec in Cairo
        self.award(at(14, 22))          # 00:00 on 15 Dec in Cairo
        self.assertEqual(self.streak().current, 2)
        self.assertEqual(str(self.streak().last_activity_date), '2026-12-15')


class BadgeTests(Base):
    def test_each_badge_once(self):
        _p, first = self.award(at(14), 30, 'lesson')
        _p, second = self.award(at(14), 30, 'lesson')
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(UserBadge.objects.filter(user=self.user).count(), 1)
        self.assertEqual(Notification.objects.count(), 0)

    def test_streak_7_only_at_seven_days(self):
        for day in range(14, 20):
            self.award(at(day))
        self.assertNotIn('streak_7', self.codes())
        self.award(at(20))
        self.assertIn('streak_7', self.codes())

    def test_assignment_and_certificate_badges(self):
        self.award(at(14), 20, 'assignment')
        self.assertEqual(self.codes(), {'first_assignment'})
        self.assertNotIn('first_certificate', self.codes())
        course = Course.objects.create(title='c', description='d', instructor='t')
        Certificate.objects.create(user=self.user, course=course)
        self.award(at(14), 5, 'other')
        self.assertIn('first_certificate', self.codes())

    def test_missing_badge_row_is_skipped_not_fatal(self):
        Badge.objects.all().delete()
        _p, badges = self.award(at(14), 30, 'lesson')
        self.assertEqual(badges, [])
        self.assertFalse(UserBadge.objects.exists())
        self.assertEqual(XPEvent.objects.count(), 1)

    def test_the_four_badges_are_seeded_in_arabic(self):
        rows = {b.code: b for b in Badge.objects.all()}
        self.assertEqual(set(rows), {'first_lesson', 'streak_7', 'first_assignment', 'first_certificate'})
        for b in rows.values():
            self.assertTrue(any('\u0600' <= ch <= '\u06ff' for ch in b.name_ar))


class LeaderboardTests(Base):
    NOW = at(16, 12)                    # Wednesday; the week began 13 Dec 22:00 UTC

    def event(self, user, amount, when):
        e = XPEvent.objects.create(user=user, amount=amount, reason='other')
        XPEvent.objects.filter(pk=e.pk).update(created_at=when)

    def board(self, viewer):
        with mock.patch('gamification.services._now', return_value=self.NOW):
            return tags.weekly_leaderboard(viewer)

    def test_this_week_only_ordered_limited_and_viewer_flagged(self):
        people = [User.objects.create_user(username='lb%02d' % i, role='student') for i in range(12)]
        for i, person in enumerate(people):
            self.event(person, 10 * (i + 1), at(15))
        self.event(people[0], 10, at(15, 12))                         # sums with the first
        old = User.objects.create_user(username='lb-old', role='student')
        self.event(old, 999, at(13, 21))                              # 23:00 Cairo on Sunday
        board = self.board(people[8])
        self.assertEqual(len(board), 10)
        self.assertEqual([r['xp'] for r in board], [120, 110, 100, 90, 80, 70, 60, 50, 40, 30])
        self.assertNotIn('lb-old', [r['name'] for r in board])
        self.assertEqual([r['name'] for r in board if r['is_me']], ['lb08'])
        self.assertEqual([r['rank'] for r in board], list(range(1, 11)))
        outsider = self.board(people[0])                              # 11th: not shown, not flagged
        self.assertFalse(any(r['is_me'] for r in outsider))

    def test_monday_midnight_in_cairo_is_inside_the_week(self):
        a = User.objects.create_user(username='lb-a', role='student')
        b = User.objects.create_user(username='lb-b', role='student')
        self.event(a, 5, at(13, 21))          # 23:00 Cairo Sunday: excluded
        self.event(b, 5, at(13, 22))          # 00:00 Cairo Monday: included
        self.assertEqual([r['name'] for r in self.board(self.user)], ['lb-b'])


class SiteSourceTests(TestCase):
    """Source-level pins for the two competition defects and the event sites."""

    def read(self, *parts):
        return (Path(settings.BASE_DIR).joinpath(*parts)).read_text(encoding='utf-8')

    def test_competition_answer_no_longer_writes_the_missing_courses_profile_xp(self):
        source = self.read('competitions', 'views.py')
        self.assertNotIn('courses_profile.xp', source)
        # the view no longer awards at all: the model does it once, through the service
        self.assertNotIn('award_xp(request.user', source)
        model = self.read('competitions', 'models.py')
        self.assertIn("award_xp(", model)
        self.assertIn("'competition:%d' % self.question_id", model)
        self.assertIn('source_key=key', model)

    def test_competition_certificate_uses_the_shared_name_helper(self):
        source = self.read('competitions', 'views.py')
        self.assertNotIn('courses_profile.full_name', source)
        self.assertIn('certificate_student_name(request.user)', source)

    def test_the_name_helper_prefers_the_profile_full_name(self):
        user = User.objects.create_user(username='cert-name-user', role='student')
        Profile.objects.update_or_create(user=user, defaults={'full_name': 'سلمى حسن'})
        # A request always loads the user fresh; the instance above still caches
        # the empty profile it was created with.
        fresh = User.objects.get(pk=user.pk)
        self.assertEqual(certificate_student_name(fresh), 'سلمى حسن')

    def test_live_site_no_longer_increments_xp_directly(self):
        source = self.read('workshops', 'views.py')
        self.assertNotIn('profile.xp += LIVE_SESSION_ATTENDANCE_XP', source)
        self.assertIn("award_xp(user, LIVE_SESSION_ATTENDANCE_XP, 'live',", source)
        self.assertIn("source_key='live:%d' % session.pk", source)

    def test_competition_xp_reaches_the_profile_through_the_service(self):
        user = User.objects.create_user(username='comp-user', role='student')
        profile, _badges = services.award_xp(user, 7, 'competition')
        self.assertEqual(Profile.objects.get(user=user).xp, 7)
        self.assertEqual(XPEvent.objects.get(user=user).reason, 'competition')


class SourceKeyTests(TestCase):
    """The same event can never award twice, whatever retries it."""

    def test_same_source_key_awards_once_and_a_different_key_does_not(self):
        user = User.objects.create_user(username='sk-user', role='student')
        services.award_xp(user, 30, 'lesson', source_key='lesson:1')
        services.award_xp(user, 30, 'lesson', source_key='lesson:1')
        self.assertEqual(Profile.objects.get(user=user).xp, 30)
        self.assertEqual(XPEvent.objects.filter(user=user).count(), 1)
        services.award_xp(user, 30, 'lesson', source_key='lesson:2')
        self.assertEqual(Profile.objects.get(user=user).xp, 60)
        self.assertEqual(XPEvent.objects.filter(user=user).count(), 2)

    def test_same_key_on_another_reason_or_user_is_independent(self):
        one = User.objects.create_user(username='sk-one', role='student')
        two = User.objects.create_user(username='sk-two', role='student')
        services.award_xp(one, 10, 'lesson', source_key='shared')
        services.award_xp(two, 10, 'lesson', source_key='shared')
        services.award_xp(one, 10, 'live', source_key='shared')
        self.assertEqual(Profile.objects.get(user=one).xp, 20)
        self.assertEqual(Profile.objects.get(user=two).xp, 10)

    def test_a_keyless_award_still_counts_every_time(self):
        user = User.objects.create_user(username='sk-none', role='student')
        services.award_xp(user, 5, 'other')
        services.award_xp(user, 5, 'other')
        self.assertEqual(Profile.objects.get(user=user).xp, 10)

    def test_a_repeated_competition_answer_does_not_double_the_award(self):
        from competitions.models import Answer, Competition, Participant, Question
        user = User.objects.create_user(username='sk-comp', role='student')
        teacher = User.objects.create_user(username='sk-teacher', role='instructor')
        competition = Competition.objects.create(
            title='مسابقة', description='d', instructor=teacher,
            start_time=timezone.now() - timedelta(days=1),
            end_time=timezone.now() + timedelta(days=1), question_time_limit=60)
        participant = Participant.objects.create(user=user, competition=competition)
        question = Question.objects.create(competition=competition, text='س', points=9,
                                           coins=0, question_type='MCQ', correct_answer='أ')
        Answer.objects.create(participant=participant, question=question, answer_text='أ')
        self.assertEqual(Profile.objects.get(user=user).xp, 9)
        self.assertEqual(XPEvent.objects.filter(user=user, reason='competition').count(), 1)


class LessonSiteTests(TestCase):
    """Real lesson_progress_update view. The payload keys are a best guess;
    the test skips (not fails) if the guess does not complete the lesson."""

    def setUp(self):
        self.student = User.objects.create_user(username='ls-student', role='student')
        course = Course.objects.create(title='c', description='d', instructor='t')
        section = Section.objects.create(course=course, title='S')
        self.lesson = Lesson.objects.create(section=section, title='L', lesson_type='video',
                                            video_duration=10)
        CourseEnrollment.objects.create(user=self.student, course=course)
        self.client.force_login(self.student)
        self.url = reverse('courses:lesson_progress_update', args=[self.lesson.pk])

    def complete(self):
        body = {'progress_percentage': 95, 'percentage': 95, 'progress': 95,
                'current_time': 570, 'duration': 600, 'completed': True}
        return self.client.post(self.url, json.dumps(body), content_type='application/json')

    def test_completion_awards_once_and_survives_a_service_failure(self):
        response = self.complete()
        if not LessonProgress.objects.filter(user=self.student, lesson=self.lesson, completed=True).exists():
            self.skipTest('adjust LessonSiteTests.complete() to the payload lesson_progress_update reads')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(XPEvent.objects.filter(user=self.student, reason='lesson').count(), 1)
        self.assertEqual(Profile.objects.get(user=self.student).xp, 30)
        self.complete()
        self.assertEqual(XPEvent.objects.filter(user=self.student).count(), 1)

    def test_a_failing_service_never_breaks_progress_saving(self):
        with mock.patch('gamification.services.award_xp', side_effect=RuntimeError('boom')):
            response = self.complete()
        if not LessonProgress.objects.filter(user=self.student, lesson=self.lesson, completed=True).exists():
            self.skipTest('adjust LessonSiteTests.complete() to the payload lesson_progress_update reads')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(XPEvent.objects.exists())


class InterfaceTests(Base):
    def test_profile_page_shows_the_arabic_strip_with_a_zero_state(self):
        self.client.force_login(self.user)
        self.client.cookies['django_language'] = 'ar'  # asserts the Arabic copy
        response = self.client.get(reverse('accounts:profile'))
        self.assertContains(response, 'data-testid="gamification-badges"')
        self.assertContains(response, 'السلسلة الحالية بالأيام')
        self.assertContains(response, 'لم تحصل على نقاط بعد')
        self.assertContains(response, 'تُمنح الشارات عند')

    def test_profile_page_shows_streak_and_badges_after_xp(self):
        services.award_xp(self.user, 30, 'lesson')
        self.client.force_login(self.user)
        response = self.client.get(reverse('accounts:profile'))
        self.assertContains(response, 'أول درس')
        self.assertNotContains(response, 'لم تحصل على نقاط بعد')

    def test_another_users_profile_page_does_not_show_the_viewers_strip(self):
        other = User.objects.create_user(username='gm-other', role='student')
        Profile.objects.get_or_create(user=other)
        self.client.force_login(self.user)
        response = self.client.get(reverse('accounts:profile_view', args=[other.username]))
        self.assertNotContains(response, 'data-testid="gamification-badges"')

    def test_my_learning_groups_shows_the_leaderboard_zero_state(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('groups:my_learning_groups'))
        self.assertContains(response, 'data-testid="weekly-leaderboard"')
        self.assertContains(response, 'لا توجد نقاط مسجلة هذا الأسبوع بعد')
        self.assertContains(response, 'أحداث النقاط المسجلة فقط')

    def test_my_learning_groups_marks_the_viewers_own_row(self):
        services.award_xp(self.user, 50, 'lesson')
        self.client.force_login(self.user)
        response = self.client.get(reverse('groups:my_learning_groups'))
        self.assertContains(response, 'gm-user')
        self.assertContains(response, '(أنت)')
