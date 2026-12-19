"""E48 tests. Run: manage.py test courses.tests_e48"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from courses import catalog
from courses.models import (Course, CourseEnrollment, Lesson, LessonProgress, Section,
                            Video, VideoProgress)
from marketplace.models import Enrollment as ME

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.n = 0
        self.student = self.user('e48-student')

    def user(self, name, **kw):
        return User.objects.create_user(username=name, role='student', **kw)

    def course(self, title, age_days=0, **kw):
        data = dict(title=title, description='d', instructor='teacher-x', price=Decimal('0'),
                    category='programming', difficulty='beginner', average_rating=0)
        data.update(kw)
        course = Course.objects.create(**data)
        Course.objects.filter(pk=course.pk).update(created_at=timezone.now() - timedelta(days=age_days))

        return course

    def lesson(self, course):
        section, _ = Section.objects.get_or_create(course=course, title='S')
        return Lesson.objects.create(section=section, title='L-%s' % course.title, lesson_type='text')

    def titles(self, params, qs=None):
        result = catalog.apply_catalog(params, qs if qs is not None else Course.objects.all())
        return [c.title for c in result.queryset]

    def enroll(self, user, course):
        return CourseEnrollment.objects.create(user=user, course=course)

    def market(self, user, course, active=True):
        return ME.objects.create(student=user, course=course, source='admin', is_active=active)


class SearchFilterTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.course('Alpha', 3, difficulty='beginner', category='programming', price=Decimal('0'))
        self.b = self.course('Beta', 2, difficulty='advanced', category='math', price=Decimal('50'))
        self.c = self.course('Gamma', 1, difficulty='advanced', category='programming', price=Decimal('150'))

    def test_each_filter_and_a_combination(self):
        self.assertEqual(set(self.titles({'difficulty': 'advanced'})), {'Beta', 'Gamma'})
        self.assertEqual(set(self.titles({'category': 'math'})), {'Beta'})
        self.assertEqual(set(self.titles({'q': 'alp'})), {'Alpha'})
        self.assertEqual(self.titles({'difficulty': 'advanced', 'category': 'programming'}), ['Gamma'])

    def test_unknown_values_are_ignored(self):
        everything = {'Alpha', 'Beta', 'Gamma'}

        self.assertEqual(set(self.titles({'difficulty': 'expert'})), everything)
        self.assertEqual(set(self.titles({'category': 'cooking'})), everything)
        result = catalog.apply_catalog({'sort': 'bogus', 'difficulty': 'expert'}, Course.objects.all())
        self.assertEqual(result.applied['sort'], 'newest')
        self.assertEqual(result.applied['difficulty'], '')

    def test_price_modes_and_bounds(self):
        self.assertEqual(self.titles({'price': 'free'}), ['Alpha'])
        self.assertEqual(set(self.titles({'price': 'paid'})), {'Beta', 'Gamma'})
        self.assertEqual(set(self.titles({'min_price': '50'})), {'Beta', 'Gamma'})
        self.assertEqual(set(self.titles({'max_price': '100'})), {'Alpha', 'Beta'})
        self.assertEqual(self.titles({'min_price': '50', 'max_price': '100'}), ['Beta'])
        for bad in ('abc', 'NaN', 'Infinity', '-5', '1e999999', ''):
            self.assertEqual(len(self.titles({'min_price': bad, 'max_price': bad})), 3, bad)

    def test_instructor_matches_legacy_or_fk_username_exactly(self):
        owner = User.objects.create_user(username='teach-fk', role='instructor')
        legacy = self.course('Legacy', instructor='teach-legacy')
        fk = self.course('FK', instructor='Display Name', instructor_user=owner)
        self.assertEqual(self.titles({'instructor': 'teach-legacy'}), ['Legacy'])
        self.assertEqual(self.titles({'instructor': 'teach-fk'}), ['FK'])
        self.assertEqual(self.titles({'instructor': 'teach'}), [])
        self.assertEqual(self.titles({'instructor': 'nobody'}), [])

    def test_sort_newest_and_rating(self):
        Course.objects.filter(pk=self.a.pk).update(average_rating=4.9)
        Course.objects.filter(pk=self.b.pk).update(average_rating=3.0)
        self.assertEqual(self.titles({}), ['Gamma', 'Beta', 'Alpha'])
        self.assertEqual(self.titles({'sort': 'newest'}), ['Gamma', 'Beta', 'Alpha'])
        self.assertEqual(self.titles({'sort': 'rating'}), ['Alpha', 'Beta', 'Gamma'])

    def test_sort_students_uses_distinct_sums_over_both_tables(self):

        x, y, z = self.course('X', 5), self.course('Y', 4), self.course('Z', 2)
        people = [self.user('p%d' % i) for i in range(6)]
        for p in people[:3]:                       # X: 3 course enrolments only
            self.enroll(p, x)
        self.enroll(people[0], y)                  # Y: 1 + 3 active (+1 inactive) = 4
        for p in people[1:4]:
            self.market(p, y)
        self.market(people[4], y, active=False)
        for p in people[:2]:                       # Z: 2 + 1 = 3, newer than X
            self.enroll(p, z)
        self.market(people[5], z)
        order = [t for t in self.titles({'sort': 'students'}) if t in ('X', 'Y', 'Z')]
        self.assertEqual(order, ['Y', 'Z', 'X'])   # a single-table or inflated count would put X first


class PageTests(Base):
    def setUp(self):
        super().setUp()
        for i in range(3):
            self.course('M%d' % i, i, category='math')
        for i in range(2):
            self.course('P%d' % i, i, category='programming')

    def test_counter_matches_rendered_courses(self):
        self.client.cookies['django_language'] = 'ar'  # these assert the Arabic copy
        response = self.client.get(reverse('courses:courses'), {'category': 'math', 'sort': 'rating'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['catalog_count'], 3)
        self.assertContains(response, 'data-testid="catalog-count"')
        self.assertContains(response, 'عدد الكورسات المطابقة: <bdi>3</bdi>')
        self.assertEqual(response.content.decode().count('data-enrolled="'), 3)
        self.assertContains(response, '<option value="math" selected>')


    def test_search_keeps_the_text_query_and_applies_filters(self):
        response = self.client.get(reverse('courses:search_courses'), {'q': 'M', 'category': 'math'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['query'], 'M')
        self.assertEqual({c.title for c in response.context['courses']}, {'M0', 'M1', 'M2'})
        self.assertContains(response, 'data-testid="catalog-filters"')
        none = self.client.get(reverse('courses:search_courses'), {'q': 'M', 'instructor': 'ghost'})
        self.assertEqual(len(none.context['courses']), 0)


class ResumeTests(Base):
    def page(self, user=None):
        if user:
            self.client.force_login(user)
        return self.client.get(reverse('courses:courses'))

    def test_resume_points_at_the_newest_unfinished_record_and_states_the_caveat(self):
        self.client.cookies['django_language'] = 'ar'  # these assert the Arabic copy
        old, new = self.course('Old'), self.course('New')
        done = self.course('Done')
        for c in (old, new, done):
            self.enroll(self.student, c)
        LessonProgress.objects.create(user=self.student, lesson=self.lesson(old), completed=False)
        LessonProgress.objects.create(user=self.student, lesson=self.lesson(new), completed=False)
        LessonProgress.objects.create(user=self.student, lesson=self.lesson(done), completed=True)
        response = self.page(self.student)
        self.assertContains(response, 'data-testid="catalog-resume"')
        self.assertContains(response, 'آخر درس غير مكتمل في سجلك')
        self.assertContains(response, 'لا يحمل وقتًا')
        self.assertEqual(response.context['resume']['course_title'], 'New')
        self.assertContains(response, '/courses/lesson/%d/' % new.pk)

    def test_unenrolled_and_completed_records_do_not_count_but_owned_do(self):

        stranger = self.course('Stranger')
        LessonProgress.objects.create(user=self.student, lesson=self.lesson(stranger), completed=False)
        self.assertNotContains(self.page(self.student), 'data-testid="catalog-resume"')
        mine = self.course('Mine', instructor=self.student.username)
        LessonProgress.objects.create(user=self.student, lesson=self.lesson(mine), completed=False)
        self.assertEqual(self.page().context['resume']['course_title'], 'Mine')

    def test_absent_without_progress_and_for_anonymous(self):
        self.enroll(self.student, self.course('Solo'))
        self.assertNotContains(self.page(self.student), 'data-testid="catalog-resume"')
        other = self.user('e48-other')
        LessonProgress.objects.create(user=other, lesson=self.lesson(self.course('Else')), completed=False)
        self.client.logout()
        self.assertNotContains(self.page(), 'data-testid="catalog-resume"')


class ResumeVideoTests(Base):
    def video(self, course, title='V'):
        return Video.objects.create(course=course, title=title, video_url='https://example.com/v',
                                    description='d', order=1)

    def test_the_legacy_video_record_is_its_own_block(self):
        self.client.cookies['django_language'] = 'ar'  # these assert the Arabic copy
        course = self.course('WithVideo')
        self.enroll(self.student, course)
        VideoProgress.objects.create(user=self.student, video=self.video(course, 'Old'), completed=False)
        VideoProgress.objects.create(user=self.student, video=self.video(course, 'New'), completed=False)
        self.client.force_login(self.student)
        response = self.client.get(reverse('courses:courses'))
        self.assertContains(response, 'data-testid="catalog-resume-video"')
        self.assertContains(response, 'آخر فيديو غير مكتمل في سجلك')
        self.assertEqual(response.context['resume_video']['video_title'], 'New')
        self.assertContains(response, reverse('courses:course_details', args=[course.pk, course.slug]))

    def test_completed_or_unenrolled_video_records_do_not_show(self):
        course = self.course('Done')
        self.enroll(self.student, course)
        VideoProgress.objects.create(user=self.student, video=self.video(course), completed=True)
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(reverse('courses:courses')), 'data-testid="catalog-resume-video"')
        stranger = self.course('Stranger')
        VideoProgress.objects.create(user=self.student, video=self.video(stranger), completed=False)
        self.assertNotContains(self.client.get(reverse('courses:courses')), 'data-testid="catalog-resume-video"')


class RecommendationTests(Base):
    def test_same_categories_excluding_enrolled_and_owned_limited_to_four(self):
        self.client.cookies['django_language'] = 'ar'  # these assert the Arabic copy
        mine = self.course('Enrolled-P', category='programming')
        self.enroll(self.student, mine)
        self.market(self.student, self.course('Enrolled-M', category='programming'))
        self.course('Owned', category='programming', instructor=self.student.username)
        for i in range(5):
            self.course('Cand%d' % i, i, category='programming', average_rating=i)
        self.course('Other-Category', category='math', average_rating=5)
        self.client.force_login(self.student)
        response = self.client.get(reverse('courses:courses'))
        titles = [c['title'] for c in response.context['recommended']]
        self.assertEqual(titles, ['Cand4', 'Cand3', 'Cand2', 'Cand1'])
        self.assertContains(response, 'اقتراحات بحسب التصنيفات التي تدرسها حاليًا')
        for hidden in ('Enrolled-P', 'Enrolled-M', 'Owned', 'Other-Category', 'Cand0'):
            self.assertNotIn(hidden, titles)


    def test_absent_without_enrolments_and_for_anonymous(self):
        self.course('Some')
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(reverse('courses:courses')), 'data-testid="catalog-recommended"')
        self.client.logout()
        self.assertNotContains(self.client.get(reverse('courses:courses')), 'data-testid="catalog-recommended"')


class QueryBoundTests(Base):
    def count(self, url, params):
        self.client.get(url, params)
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.client.get(url, params).status_code, 200)
        return len(ctx)

    def grow(self, tag, n):
        for i in range(n):
            course = self.course('%s%d' % (tag, i), i, category='programming', average_rating=i)
            lesson = self.lesson(course)
            person = self.user('%s-u%d' % (tag, i))
            self.enroll(person, course)
            self.market(self.user('%s-m%d' % (tag, i)), course)
            LessonProgress.objects.create(user=self.student, lesson=lesson, completed=False)
            if i % 2 == 0:
                self.enroll(self.student, course)

    def test_query_count_does_not_grow_with_data(self):
        self.client.force_login(self.student)
        self.grow('small', 2)
        small = (self.count(reverse('courses:courses'), {}),
                 self.count(reverse('courses:search_courses'), {'q': 'small', 'sort': 'students'}))

        self.grow('large', 8)
        large = (self.count(reverse('courses:courses'), {}),
                 self.count(reverse('courses:search_courses'), {'q': 'large', 'sort': 'students'}))
        self.assertEqual(small, large)
        self.assertLessEqual(max(large), 40)
