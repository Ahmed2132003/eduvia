"""E44 tests: real models, no network. Run: manage.py test courses.tests_e44

Models whose required fields were not given to me (groups, plans, sessions,
invoices) are built through fill(), which supplies only required fields.
"""
import csv
import re
import io
import uuid
from datetime import datetime, timedelta, timezone as dt_tz
from decimal import Decimal
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection, models as m
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from courses import views_analytics as va
from courses.models import Course, CourseEnrollment, Lesson, LessonProgress, Section
from groups.access import is_group_content_accessible
from groups.models import GroupMembership, GroupSubscription, TeacherGroup
from marketplace.models import Enrollment as MarketEnrollment
from payments.models import Payment, PaymentEvent
from workshops.models import LiveSession

User = get_user_model()
Invoice = apps.get_model('payments', 'Invoice')

FIXED = datetime(2026, 12, 15, 12, 0, tzinfo=dt_tz.utc)          # December in Cairo
IN_MONTH = datetime(2026, 12, 10, 9, 0, tzinfo=dt_tz.utc)
START_EDGE = datetime(2026, 11, 30, 22, 0, tzinfo=dt_tz.utc)     # 00:00 on 1 Dec, Cairo
BEFORE_EDGE = START_EDGE - timedelta(minutes=1)
END_EDGE = datetime(2026, 12, 31, 22, 0, tzinfo=dt_tz.utc)       # 00:00 on 1 Jan, Cairo


def fill(model, **given):
    """Create a row, supplying only required fields the caller did not give."""
    values = dict(given)
    for f in model._meta.concrete_fields:
        if f.primary_key or f.name in values or f.has_default() or f.null:
            continue
        if getattr(f, 'auto_now', False) or getattr(f, 'auto_now_add', False):
            continue
        if f.blank and f.empty_strings_allowed:
            continue
        if f.choices:
            values[f.name] = f.choices[0][0]
        elif f.is_relation:
            values[f.name] = fill(f.related_model)
        elif isinstance(f, m.DecimalField):
            values[f.name] = Decimal('1')
        elif isinstance(f, (m.IntegerField, m.FloatField)):
            values[f.name] = 1
        elif isinstance(f, m.BooleanField):
            values[f.name] = False
        elif isinstance(f, m.DateTimeField):
            values[f.name] = timezone.now()
        elif isinstance(f, m.DateField):
            values[f.name] = timezone.localdate()
        elif isinstance(f, m.JSONField):
            values[f.name] = {}
        elif isinstance(f, m.UUIDField):
            values[f.name] = uuid.uuid4()
        elif isinstance(f, (m.CharField, m.TextField)):
            values[f.name] = ('x' + uuid.uuid4().hex)[:f.max_length or 12]
    return model.objects.create(**values)


class Base(TestCase):
    def setUp(self):
        patcher = mock.patch('courses.views_analytics._now', return_value=FIXED)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.teacher = self.user('e44-teacher', role='instructor')
        self.rival = self.user('e44-rival', role='instructor')
        self.payer = self.user('e44-payer')
        self.url = reverse('courses:instructor_analytics')
        self.csv_url = reverse('courses:instructor_analytics_csv')

    # helpers
    def user(self, name, role='student', **extra):
        u = User.objects.create_user(username=name, role=role)
        if extra:
            User.objects.filter(pk=u.pk).update(**extra)
            u.refresh_from_db()
        return u

    def course(self, title, owner=None, **kw):
        owner = owner or self.teacher
        data = dict(title=title, description='d', instructor=owner.username)
        data.update(kw)
        return Course.objects.create(**data)

    def lessons(self, course, n):
        section = Section.objects.create(course=course, title='S')
        return [Lesson.objects.create(section=section, title='%s-L%d' % (course.title, i),
                                      lesson_type='text', order=i) for i in range(n)]

    def done(self, student, lesson, completed=True):
        return LessonProgress.objects.create(user=student, lesson=lesson, completed=completed)

    def receipt(self, course, total, *, status='paid', purpose='course', currency='EGP',
                issued=IN_MONTH, object_id=None):
        p = Payment.objects.create(
            user=self.payer, amount=Decimal(total), currency=currency, purpose=purpose,
            object_id=object_id or str(course.pk), status=status)
        invoice = fill(Invoice, payment=p, total=Decimal(total), tax=Decimal('0.00'))
        Invoice.objects.filter(pk=invoice.pk).update(issued_at=issued)
        return p

    def refund(self, payment, payload, *, processed=True, received=IN_MONTH):
        event = PaymentEvent.objects.create(
            payment=payment, event_type='admin_refund', payload=payload, processed=processed)
        PaymentEvent.objects.filter(pk=event.pk).update(received_at=received)

    def group(self, owner=None):
        return fill(TeacherGroup, teacher=owner or self.teacher)

    def data(self, user=None):
        return va.build_analytics(user or self.teacher)

    def titles(self, a):
        return {c['title']: c for c in a['courses']}

    def rows(self, response):
        return list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))


class AccessTests(Base):
    def test_anonymous_is_redirected_to_login(self):
        for url in (self.url, self.csv_url):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response['Location'].startswith(reverse('accounts:login')))

    def test_student_is_denied_on_both(self):
        self.client.force_login(self.user('e44-student'))
        for url in (self.url, self.csv_url):
            self.assertRedirects(self.client.get(url), reverse('courses:access_denied'),
                                 fetch_redirect_response=False)

    def test_instructor_is_get_only_and_responses_are_not_cached(self):
        self.client.force_login(self.teacher)
        for url in (self.url, self.csv_url):
            self.assertEqual(self.client.post(url).status_code, 405)
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertIn('no-store', response['Cache-Control'])
            self.assertIn('private', response['Cache-Control'])

    def test_csv_headers(self):
        self.client.force_login(self.teacher)
        response = self.client.get(self.csv_url)
        self.assertEqual(response['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('attachment; filename="eduvia-instructor-analytics-2026-12.csv"',
                      response['Content-Disposition'])


class IsolationTests(Base):
    def test_rival_sees_none_of_the_teachers_data_and_cannot_widen_scope(self):
        mine = self.course('T-secret-course')
        student = self.user('t-secret-student', email='secret@example.com')
        CourseEnrollment.objects.create(user=student, course=mine)
        refunded = self.receipt(mine, '987.65')
        self.refund(refunded, {'amount': '123.45'})
        self.course('R-course', owner=self.rival)

        self.client.force_login(self.rival)
        query = '?teacher=%d&owner=%d&course=%d&user=%d&all=1' % (
            self.teacher.pk, self.teacher.pk, mine.pk, student.pk)
        for suffix in ('', query):
            for url in (self.url, self.csv_url):
                body = self.client.get(url + suffix).content.decode('utf-8-sig')
                for secret in ('T-secret-course', 't-secret-student', '987.65',
                               '123.45', 'secret@example.com'):
                    self.assertNotIn(secret, body)
                self.assertIn('R-course', body)

    def test_superuser_gets_no_implicit_access(self):
        self.course('Someone-elses')
        root = User.objects.create_superuser(username='e44-root', password='x', email='r@example.com')
        a = self.data(root)
        self.assertEqual(a['courses'], [])
        self.client.force_login(root)
        response = self.client.get(self.url)
        self.assertNotContains(response, 'Someone-elses')
        self.assertContains(response, 'Scope: the courses your account is registered on as instructor')
        self.assertContains(response, 'This account is a superuser.')
        self.client.cookies['django_language'] = 'ar'
        self.assertContains(self.client.get(self.csv_url), 'عدد الكورسات,0')


class OwnershipTests(Base):
    def test_fk_only_legacy_only_included_conflicts_excluded(self):
        self.course('fk-only', instructor_user=self.teacher, instructor='')
        self.course('fk-and-matching-legacy', instructor_user=self.teacher)
        self.course('legacy-only')
        self.course('conflict-fk-teacher', instructor_user=self.teacher, instructor=self.rival.username)
        self.course('conflict-fk-rival', instructor_user=self.rival, instructor=self.teacher.username)
        self.assertEqual(set(self.titles(self.data())),
                         {'fk-only', 'fk-and-matching-legacy', 'legacy-only'})
        self.assertEqual(self.titles(self.data(self.rival)), {})


class RosterTests(Base):
    def test_dedupe_inactive_and_ineligible_users(self):
        course = self.course('A')
        both = self.user('both')
        CourseEnrollment.objects.create(user=both, course=course)
        MarketEnrollment.objects.create(student=both, course=course, source='admin', is_active=True)
        market_only = self.user('market-only')
        MarketEnrollment.objects.create(student=market_only, course=course, source='admin', is_active=True)
        inactive_row = self.user('inactive-row')
        MarketEnrollment.objects.create(student=inactive_row, course=course, source='admin', is_active=False)
        for ineligible in (self.user('an-instructor', role='instructor'),
                           self.user('a-staff-student', is_staff=True),
                           self.user('a-disabled-user', is_active=False)):
            CourseEnrollment.objects.create(user=ineligible, course=course)
        a = self.data()
        self.assertEqual(self.titles(a)['A']['roster'], 2)
        self.assertEqual(a['students']['course_source'], 2)


class StudentsAndGroupsTests(Base):
    def test_two_sources_are_separate_and_the_total_is_distinct(self):
        course = self.course('A')
        s1, s3, s5 = self.user('s1'), self.user('s3'), self.user('s5')
        CourseEnrollment.objects.create(user=s1, course=course)
        CourseEnrollment.objects.create(user=s3, course=course)
        g1, g2, g3 = self.group(), self.group(), self.group()
        rival_group = self.group(self.rival)
        fill(GroupSubscription, group=g1, status='active', end_date=None)
        fill(GroupSubscription, group=g2, status='expired', end_date=None)
        fill(GroupSubscription, group=g3, status='active',
             end_date=timezone.now() - timedelta(days=2))
        fill(GroupSubscription, group=rival_group, status='active', end_date=None)
        for student, group in ((s3, g1), (s5, g1), (s5, g2),
                               (self.user('staffer', is_staff=True), g1)):
            GroupMembership.objects.create(student=student, group=group)
        a = self.data()
        self.assertEqual((a['students']['course_source'], a['students']['group_source'],
                          a['students']['total']), (2, 2, 3))
        self.assertEqual(a['groups']['count'], 3)
        self.assertEqual(a['groups']['active'], 1)
        # the bulk predicate must agree with the project's own function
        self.assertEqual(a['groups']['active'],
                         sum(is_group_content_accessible(g) for g in (g1, g2, g3)))


class CompletionTests(Base):
    def test_per_course_completion_and_zero_denominator(self):
        a_course, b_course = self.course('A'), self.course('B')
        a_lessons, b_lessons = self.lessons(a_course, 2), self.lessons(b_course, 1)
        s1, s2, outsider = self.user('s1'), self.user('s2'), self.user('outsider')
        for s in (s1, s2):
            CourseEnrollment.objects.create(user=s, course=a_course)
        self.done(s1, a_lessons[0])
        self.done(s1, a_lessons[1])
        self.done(s2, a_lessons[0], completed=False)           # not completed: ignored
        self.done(s1, b_lessons[0])                            # not on B's roster: ignored
        self.done(outsider, a_lessons[0])                      # not on A's roster: ignored
        courses = self.titles(self.data())
        self.assertEqual((courses['A']['roster'], courses['A']['completers'], courses['A']['pct']),
                         (2, 1, 50))
        self.assertEqual((courses['B']['roster'], courses['B']['pct']), (0, None))
        self.client.force_login(self.teacher)
        html = self.client.get(self.url).content.decode()
        self.assertIn('No eligible students', html)
        self.assertIn('all-time total', html)


class LowestTests(Base):
    def test_ordering_tiebreak_denominator_and_privacy(self):
        a_course, b_course = self.course('A'), self.course('B')
        a_lessons, b_lessons = self.lessons(a_course, 3), self.lessons(b_course, 1)
        rival_course = self.course('R', owner=self.rival)
        self.lessons(rival_course, 5)

        def student(name, n_done, extra=()):
            s = User.objects.create_user(username=name, role='student', email=name + '@example.com')
            CourseEnrollment.objects.create(user=s, course=a_course)
            for lesson in a_lessons[:n_done]:
                self.done(s, lesson)
            for course in extra:
                CourseEnrollment.objects.create(user=s, course=course)
            return s

        student('bob', 0)
        student('amy', 0)
        student('dan', 1)
        student('cat', 1)
        carl = student('carl', 1, extra=(b_course, rival_course))
        for i in range(10):
            student('full%d' % i, 3)
        lowest = self.data()['lowest']
        self.assertEqual([r['username'] for r in lowest],
                         ['amy', 'bob', 'carl', 'cat', 'dan',
                          'full0', 'full1', 'full2', 'full3', 'full4'])
        carl_row = lowest[2]
        self.assertEqual((carl_row['done'], carl_row['available']), (1, 4))   # A(3)+B(1), not rival's
        self.assertEqual(lowest[0]['available'], 3)
        self.client.force_login(self.teacher)
        for url in (self.url, self.csv_url):
            body = self.client.get(url).content.decode('utf-8-sig')
            self.assertNotIn('example.com', body)
        self.assertContains(self.client.get(self.url), 'not a forecast')


class WorkshopTests(Base):
    def test_participant_rows_and_ownership(self):
        u1, u2 = self.user('p1'), self.user('p2')
        mine, theirs = self.group(), self.group(self.rival)
        s1 = fill(LiveSession, group=mine, instructor=None, start_time=IN_MONTH,
                  end_time=IN_MONTH + timedelta(hours=1))
        s1.participants.add(u1, u2)
        s2 = fill(LiveSession, group=None, instructor=self.teacher, start_time=IN_MONTH,
                  end_time=IN_MONTH + timedelta(hours=1))
        s2.participants.add(u1)
        excluded = [
            fill(LiveSession, group=theirs, instructor=None, start_time=IN_MONTH, end_time=IN_MONTH),
            fill(LiveSession, group=None, instructor=self.rival, start_time=IN_MONTH, end_time=IN_MONTH),
            fill(LiveSession, group=theirs, instructor=self.teacher, start_time=IN_MONTH, end_time=IN_MONTH),
            fill(LiveSession, group=mine, instructor=None, start_time=BEFORE_EDGE, end_time=BEFORE_EDGE),
        ]
        for s in excluded:
            s.participants.add(u1, u2)
        w = self.data()['workshops']
        self.assertEqual((w['sessions'], w['participant_rows'], w['distinct_participants']), (2, 3, 2))
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(self.url), 'not confirmed attendance')


class MoneyTests(Base):
    def test_receipts_only_course_egp_paid_or_refunded_owned_in_the_cairo_month(self):
        a_course = self.course('A')
        rival_course = self.course('R', owner=self.rival)
        self.receipt(a_course, '100.00')
        self.receipt(a_course, '50.00', status='refunded')
        self.receipt(a_course, '5.00', issued=START_EDGE)                 # first instant of December
        self.receipt(a_course, '9.00', issued=BEFORE_EDGE)                # last minute of November
        self.receipt(a_course, '8.00', issued=END_EDGE)                   # first instant of January
        self.receipt(a_course, '70.00', purpose='group_subscription')
        self.receipt(a_course, '30.00', currency='USD')
        self.receipt(a_course, '20.00', status='pending')
        self.receipt(a_course, '11.00', object_id=str(rival_course.pk))
        self.receipt(a_course, '12.00', object_id=str(a_course.pk) + '0')  # text compare, not numeric
        r = self.data()['receipts']
        self.assertEqual((r['count'], r['total'], r['excluded']), (3, Decimal('155.00'), 1))
        self.assertEqual(self.titles(self.data())['A']['receipts_count'], 3)

    def test_refunds_counted_only_when_processed_owned_course_and_readable(self):
        a_course = self.course('A')
        rival_course = self.course('R', owner=self.rival)
        pay = self.receipt(a_course, '200.00')
        self.refund(pay, {'amount': '12.50', 'reason': 'x'})
        self.refund(pay, {'amount': '7.50'})
        self.refund(pay, {'amount': '99.00'}, processed=False)                # not counted, not skipped
        self.refund(pay, {'amount': '5.00'}, received=BEFORE_EDGE)            # other month
        for bad in ({'amount': 'abc'}, {'amount': 'NaN'}, {'amount': 'Infinity'},
                    {}, {'amount': '-5'}, {'amount': '1e999999999'}):
            self.refund(pay, bad)
        self.refund(self.receipt(rival_course, '10.00'), {'amount': '3.00'})
        self.refund(self.receipt(a_course, '10.00', purpose='group_subscription'), {'amount': '4.00'})
        r = self.data()['refunds']
        self.assertEqual((r['count'], r['total'], r['skipped']), (2, Decimal('20.00'), 6))
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url).status_code, 200)


class ZeroStateTests(Base):
    def test_teacher_with_nothing_gets_a_complete_page_and_csv(self):
        self.client.force_login(self.teacher)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        for text in ('No courses are registered under your account.', 'No eligible students.',
                     'No sessions this month.', 'No receipts or refunds recorded this month.'):
            self.assertContains(response, text)
        self.assertContains(response, 'not counted')
        self.client.cookies['django_language'] = 'ar'
        rows = self.rows(self.client.get(self.csv_url))
        self.assertEqual(rows[0][0], 'تحليلات المدرس في Eduvia')
        self.assertIn(['عدد الكورسات', '0'], rows)
        self.assertIn(['إجمالي الإيصالات (جنيه)', '0.00'], rows)
        self.assertIn(['إجمالي الاستردادات (جنيه)', '0.00'], rows)
        self.assertTrue(any(r[:1] == ['ملاحظة'] and 'مش محسوب' in r[1] for r in rows))


class LanguageTests(Base):
    """The whole page and the CSV must be Arabic end to end, never half and half."""

    LATIN = re.compile('[A-Za-z]')

    def test_headers_and_month_are_arabic_in_the_page_and_the_csv(self):
        self.client.force_login(self.teacher)
        self.client.cookies['django_language'] = 'ar'
        self.course('كورس عربي')
        html = self.client.get(self.url).content.decode('utf-8')
        headers = re.findall(r'<th scope="col">([^<]*)</th>', html)
        self.assertTrue(headers)
        for header in headers:
            self.assertFalse(self.LATIN.search(header), header)
        self.assertIn('ديسمبر 2026', html)
        self.assertNotIn('2026-12', html)

        rows = self.rows(self.client.get(self.csv_url))
        self.assertEqual(rows[0][1], 'ديسمبر 2026')
        label_rows = [r for r in rows if r and r[0] in ('المؤشر', 'الكورس', 'اسم المستخدم')]
        self.assertEqual(len(label_rows), 3)
        for row in label_rows:
            for cell in row:
                self.assertFalse(self.LATIN.search(cell), cell)


class CsvSafetyTests(Base):
    def test_formula_cells_are_neutralised_and_quoting_is_valid(self):
        course = self.course('He said "hi"')
        names = ["=cmd|' /C calc'!A0", ' =1+1', '+1', '@x', '-2']
        for name in names:
            CourseEnrollment.objects.create(user=self.user(name), course=course)
        self.client.force_login(self.teacher)
        response = self.client.get(self.csv_url)
        text = response.content.decode('utf-8-sig')
        self.assertIn('"He said ""hi"""', text)
        cells = [c for row in self.rows(response) for c in row]
        self.assertIn('He said "hi"', cells)
        self.assertIn("'=cmd|' /C calc'!A0", cells)
        self.assertIn("' =1+1", cells)
        for cell in cells:
            probe = ''.join(ch for ch in cell if ch.isprintable()).lstrip()
            self.assertNotIn(probe[:1], ('=', '+', '-', '@'), cell)

    def test_safe_helper_ignores_leading_controls_and_whitespace(self):
        for raw in ('=1', '\t=1', '\x01+1', '\n@a', '\u00a0-1', '  =1'):
            self.assertTrue(va._safe(raw).startswith("'"), repr(raw))
        for raw in ('plain', 'a=b', "'=1", ''):
            self.assertEqual(va._safe(raw), raw)
        self.assertEqual(va._cell(5), '5')
        self.assertEqual(va._cell(Decimal('0.00')), '0.00')


class QueryBoundTests(Base):
    def count(self, url):
        self.client.get(url)                                    # warm caches
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return len(ctx)

    def grow(self, tag, courses, students):
        group = self.group()
        fill(GroupSubscription, group=group, status='active', end_date=None)
        for c in range(courses):
            course = self.course('%s-C%d' % (tag, c))
            lessons = self.lessons(course, 3)
            self.receipt(course, '10.00')
            pay = self.receipt(course, '20.00')
            self.refund(pay, {'amount': '1.00'})
            for s in range(students):
                student = self.user('%s-s%d-%d' % (tag, c, s))
                CourseEnrollment.objects.create(user=student, course=course)
                MarketEnrollment.objects.create(student=self.user('%s-m%d-%d' % (tag, c, s)),
                                                course=course, source='admin', is_active=True)
                GroupMembership.objects.create(student=student, group=group)
                self.done(student, lessons[0])
            fill(LiveSession, group=group, instructor=None, start_time=IN_MONTH,
                 end_time=IN_MONTH + timedelta(hours=1)).participants.add(self.payer)

    def test_query_count_does_not_grow_with_data(self):
        self.client.force_login(self.teacher)
        self.grow('small', 1, 1)
        small = (self.count(self.url), self.count(self.csv_url))
        self.grow('large', 5, 6)
        large = (self.count(self.url), self.count(self.csv_url))
        self.assertEqual(small, large)
        self.assertLessEqual(max(large), 40)
