from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile
from competitions.models import Competition, Participant
from courses.models import Course, Lesson, Section
from gamification.models import XPEvent
from gamification.services import (
    LEVEL_TITLES, level_for_xp, level_progress_percent, level_title, xp_to_next_level,
)

User = get_user_model()


def make_user(name, role='student', xp=0, coins=0, active=True):
    user = User.objects.create(
        username=name, email=f'{name}@example.com', role=role, is_active=active,
    )
    Profile.objects.update_or_create(user=user, defaults={'xp': xp, 'coins': coins})
    return user


def make_course(title='Course A'):
    # Adapt to your Course required fields (instructor is a username-style field here)
    return Course.objects.create(title=title, instructor='teacher')


def add_lesson(course, title='Lesson'):

    section = Section.objects.filter(course=course).first() or Section.objects.create(
        course=course, title='Section')
    return Lesson.objects.create(section=section, title=title)


def lesson_xp(user, lesson, amount=20):
    return XPEvent.objects.create(
        user=user, amount=amount, reason='lesson', source_key=f'lesson:{lesson.id}')


class LevelHelperTests(TestCase):
    def test_level_for_xp_boundaries(self):
        self.assertEqual(level_for_xp(0), 1)
        self.assertEqual(level_for_xp(249), 1)
        self.assertEqual(level_for_xp(250), 2)
        self.assertEqual(level_for_xp(499), 2)
        self.assertEqual(level_for_xp(500), 3)
        self.assertEqual(level_for_xp(None), 1)
        self.assertEqual(level_for_xp(-10), 1)

    def test_level_title_clamps(self):
        self.assertEqual(level_title(1), LEVEL_TITLES[0])
        self.assertEqual(level_title(len(LEVEL_TITLES)), LEVEL_TITLES[-1])
        self.assertEqual(level_title(99), LEVEL_TITLES[-1])
        self.assertEqual(level_title(0), LEVEL_TITLES[0])

    def test_xp_to_next_level(self):
        self.assertEqual(xp_to_next_level(0), 250)
        self.assertEqual(xp_to_next_level(100), 150)
        self.assertEqual(xp_to_next_level(249), 1)
        self.assertEqual(xp_to_next_level(250), 250)
        self.assertEqual(xp_to_next_level(None), 250)


    def test_level_progress_percent(self):
        self.assertEqual(level_progress_percent(0), 0)
        self.assertEqual(level_progress_percent(125), 50)
        self.assertEqual(level_progress_percent(249), 99)
        self.assertEqual(level_progress_percent(250), 0)


class PublicLeaderboardTests(TestCase):
    def setUp(self):
        self.url = reverse('competitions:public_leaderboard')

    def test_requires_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_orders_by_xp_then_coins_with_rank_and_level(self):
        a = make_user('a', xp=100, coins=5)
        b = make_user('b', xp=100, coins=9)
        c = make_user('c', xp=600, coins=0)
        d = make_user('d', xp=50)
        make_user('teacher', role='instructor', xp=99999)
        self.client.force_login(a)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        entries = response.context['entries']
        self.assertEqual([e['user'].id for e in entries], [c.id, b.id, a.id, d.id])
        self.assertEqual([e['rank'] for e in entries], [1, 2, 3, 4])
        self.assertEqual(entries[0]['level'], 3)
        self.assertEqual(entries[0]['level_title'], LEVEL_TITLES[2])
        self.assertEqual(entries[3]['level'], 1)

        self.assertFalse(response.context['me_outside'])
        self.assertContains(response, '<bdi dir="ltr">600</bdi>')

    def test_inactive_students_are_left_out(self):
        viewer = make_user('viewer', xp=10)
        ghost = make_user('ghost', xp=500, active=False)
        self.client.force_login(viewer)
        entries = self.client.get(self.url).context['entries']
        self.assertNotIn(ghost.id, [e['user'].id for e in entries])

    def test_viewer_outside_top_50_still_gets_own_row(self):
        students = [make_user(f's{i}', xp=1000 - i) for i in range(51)]
        viewer = students[-1]  # lowest XP, rank 51
        self.client.force_login(viewer)
        response = self.client.get(self.url)
        self.assertEqual(len(response.context['entries']), 50)
        self.assertTrue(response.context['me_outside'])
        self.assertEqual(response.context['me']['rank'], 51)
        self.assertEqual(response.context['me']['user'].id, viewer.id)
        self.assertContains(response, '<bdi dir="ltr">51</bdi>')

    def test_empty_state(self):
        teacher = make_user('teacher', role='instructor')
        self.client.force_login(teacher)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['entries'], [])


class CourseLeaderboardTests(TestCase):
    def setUp(self):
        self.course = make_course()

        self.lesson1 = add_lesson(self.course, 'L1')
        self.lesson2 = add_lesson(self.course, 'L2')
        self.other_course = make_course('Course B')
        self.other_lesson = add_lesson(self.other_course, 'Other')
        self.url = reverse('competitions:course_leaderboard', kwargs={'course_id': self.course.id})

    def test_requires_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_counts_only_this_courses_lesson_xp(self):
        a = make_user('a', xp=300)
        b = make_user('b', xp=10)
        c = make_user('c', xp=10)
        lesson_xp(a, self.lesson1, 20)
        lesson_xp(a, self.lesson2, 15)
        lesson_xp(a, self.other_lesson, 50)  # other course: must not count
        lesson_xp(b, self.lesson1, 5)
        # Live and competition XP never count, even next to a lesson-looking key
        XPEvent.objects.create(user=c, amount=40, reason='live', source_key='live:1')
        XPEvent.objects.create(user=c, amount=40, reason='competition', source_key='competition:3')
        XPEvent.objects.create(
            user=c, amount=40, reason='live', source_key=f'lesson:{self.lesson1.id}')
        self.client.force_login(a)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        entries = response.context['entries']
        self.assertEqual([(e['user'].id, e['xp']) for e in entries], [(a.id, 35), (b.id, 5)])
        self.assertEqual([e['rank'] for e in entries], [1, 2])
        self.assertEqual(entries[0]['level'], 2)  # overall level from Profile.xp 300
        self.assertContains(response, self.course.title)

    def test_course_without_lessons_renders_empty_state(self):

        empty = make_course('Empty course')
        viewer = make_user('viewer')
        self.client.force_login(viewer)
        response = self.client.get(
            reverse('competitions:course_leaderboard', kwargs={'course_id': empty.id}))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['has_lessons'])
        self.assertEqual(response.context['entries'], [])

    def test_course_with_lessons_but_no_xp(self):
        viewer = make_user('viewer')
        self.client.force_login(viewer)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['has_lessons'])
        self.assertEqual(response.context['entries'], [])

    def test_unknown_course_is_404(self):
        viewer = make_user('viewer')
        self.client.force_login(viewer)
        response = self.client.get(
            reverse('competitions:course_leaderboard', kwargs={'course_id': 99999}))
        self.assertEqual(response.status_code, 404)


class CompetitionLeaderboardLevelTests(TestCase):
    def test_each_participant_gets_a_level(self):
        teacher = make_user('teacher', role='instructor')
        now = timezone.now()
        competition = Competition.objects.create(
            title='Quiz', description='d', instructor=teacher,
            start_time=now - timedelta(days=1), end_time=now + timedelta(days=1),

            question_time_limit=60,
        )
        veteran = make_user('veteran', xp=500)
        newbie = make_user('newbie', xp=0)
        Participant.objects.create(user=veteran, competition=competition, total_xp=80)
        Participant.objects.create(user=newbie, competition=competition, total_xp=10)
        self.client.force_login(newbie)
        url = reverse('competitions:leaderboard', kwargs={
            'competition_id': competition.id, 'competition_title': 'quiz'})
        response = self.client.get(url, follow=True)
        self.assertEqual(response.status_code, 200)
        participants = response.context['participants']
        self.assertEqual([p.level for p in participants], [3, 1])
        self.assertEqual(participants[0].level_title, LEVEL_TITLES[2])
        self.assertContains(response, LEVEL_TITLES[0])
        self.assertContains(response, LEVEL_TITLES[2])