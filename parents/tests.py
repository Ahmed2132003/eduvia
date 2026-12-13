"""E46 tests: real models, no network. Run: manage.py test parents

Assumes the minimal constructors used through courses.tests_e44.fill for
TeacherGroup, GroupAssignment, GroupAssignmentSubmission and LiveSession.
"""
import re
from datetime import datetime, timedelta, timezone as dt_tz
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile
from courses.models import Course, CourseEnrollment, Lesson, LessonProgress, Section
from courses.tests_e44 import fill
from groups.models import GroupAssignment, GroupAssignmentSubmission, TeacherGroup
from notifications.models import Notification, NotificationDelivery
from parents import models as pm
from parents import summary, tasks, views
from parents.models import ParentLink
from workshops.models import LiveSession

User = get_user_model()
FIXED = datetime(2026, 12, 15, 12, 0, tzinfo=dt_tz.utc)      # Tuesday; Cairo 14:00; ISO week 51


class Base(TestCase):
    def setUp(self):
        p = mock.patch('parents.summary._now', return_value=FIXED)
        p.start()
        self.addCleanup(p.stop)
        self.kid = User.objects.create_user(username='kid-student', role='student')
        self.other = User.objects.create_user(username='other-student', role='student')
        self.mom = User.objects.create_user(username='mom', role='student', email='mom@example.com')
        self.dad = User.objects.create_user(username='dad', role='student', email='dad@example.com')

    def invite(self, student=None):
        c = Client()
        c.force_login(student or self.kid)
        self.assertEqual(c.post(reverse('parents:invite')).status_code, 302)
        return ParentLink.objects.filter(student=student or self.kid, status='pending').latest('id')

    def link(self, parent=None, student=None):
        return ParentLink.objects.create(
            parent=parent or self.mom, student=student or self.kid, code=pm.generate_code(),
            status='active', linked_at=timezone.now())

    def dash(self, parent=None, query=''):
        self.client.force_login(parent or self.mom)
        return self.client.get(reverse('parents:dashboard') + query)

    def session(self, student, when):
        s = fill(LiveSession, start_time=when, end_time=when + timedelta(hours=1))
        s.participants.add(student)
        return s


class LinkingTests(Base):
    def test_student_generates_a_code_and_a_parent_activates_it(self):
        pending = self.invite()
        self.assertEqual(len(pending.code), 8)
        self.assertTrue(set(pending.code) <= set(pm.CODE_ALPHABET))
        self.assertGreaterEqual(len(pm.CODE_ALPHABET), 30)
        self.assertIsNone(pending.parent_id)
        self.client.force_login(self.mom)
        response = self.client.post(reverse('parents:link'), {'code': pending.code.lower() + ' '})
        self.assertRedirects(response, reverse('parents:dashboard'), fetch_redirect_response=False)
        pending.refresh_from_db()
        self.assertEqual((pending.status, pending.parent_id), ('active', self.mom.pk))
        self.assertIsNotNone(pending.linked_at)

    def test_invite_is_reused_while_valid_and_students_only(self):
        first = self.invite()
        self.assertEqual(self.invite().pk, first.pk)
        teacher = User.objects.create_user(username='tt', role='instructor')
        self.client.force_login(teacher)
        self.assertEqual(self.client.post(reverse('parents:invite')).status_code, 403)

    def reject(self, user, code):
        self.client.force_login(user)
        response = self.client.post(reverse('parents:link'), {'code': code})
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'role="alert"', status_code=400)
        return response

    def test_wrong_expired_reused_and_self_codes_are_rejected(self):
        pending = self.invite()
        wrong = self.reject(self.mom, 'ZZZZZZZZ')
        self.assertContains(wrong, views.MSG_INVALID, status_code=400)
        self.reject(self.mom, 'abc')
        ParentLink.objects.filter(pk=pending.pk).update(
            created_at=timezone.now() - timedelta(days=8))
        expired = self.reject(self.mom, pending.code)
        # Same answer for a wrong code and an expired one; the CSRF token differs
        # per response, so compare with it normalised out.
        strip = lambda r: re.sub(rb'name="csrfmiddlewaretoken" value="[^"]+"', b'', r.content)
        self.assertEqual(strip(expired), strip(wrong))          # does not reveal existence
        pending.refresh_from_db()
        self.assertEqual((pending.status, pending.parent_id), ('pending', None))

        ParentLink.objects.filter(pk=pending.pk).update(created_at=timezone.now())
        self.reject(self.kid, pending.code)                      # self-link
        pending.refresh_from_db()
        self.assertEqual((pending.status, pending.parent_id), ('pending', None))

        self.client.force_login(self.mom)
        self.client.post(reverse('parents:link'), {'code': pending.code})
        self.reject(self.dad, pending.code)                      # reused
        pending.refresh_from_db()
        self.assertEqual(pending.parent_id, self.mom.pk)
        self.assertEqual(ParentLink.objects.filter(status='active').count(), 1)

    def test_a_parent_cannot_link_the_same_student_twice(self):
        self.link()
        second = self.invite()
        response = self.reject(self.mom, second.code)
        self.assertContains(response, views.MSG_ALREADY, status_code=400)
        second.refresh_from_db()
        self.assertEqual(second.status, 'pending')

    def test_unauthenticated_requests_redirect_to_login(self):
        for name in ('parents:dashboard', 'parents:link'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)
        self.assertEqual(self.client.post(reverse('parents:invite')).status_code, 302)

    def test_csrf_is_enforced_on_the_link_form(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.mom)
        self.assertEqual(c.post(reverse('parents:link'), {'code': 'AAAAAAAA'}).status_code, 403)


class DashboardTests(Base):
    def test_unlinked_user_is_sent_to_the_link_page(self):
        self.assertRedirects(self.dash(), reverse('parents:link'), fetch_redirect_response=False)

    def test_shows_sessions_grades_progress_and_ten_notifications(self):
        self.link()
        self.session(self.kid, datetime(2026, 12, 10, 9, 0, tzinfo=dt_tz.utc))     # week of 7 Dec
        self.session(self.kid, datetime(2026, 12, 15, 9, 0, tzinfo=dt_tz.utc))     # current week
        self.session(self.other, datetime(2026, 12, 15, 9, 0, tzinfo=dt_tz.utc))   # not the kid
        self.session(self.kid, datetime(2026, 11, 1, 9, 0, tzinfo=dt_tz.utc))      # older than 4 weeks
        group = fill(TeacherGroup, teacher=User.objects.create_user(username='tt', role='instructor'))
        graded = fill(GroupAssignment, group=group, title='واجب الوحدة الأولى', max_grade=10)
        pending = fill(GroupAssignment, group=group, title='واجب غير مصحح', max_grade=10)
        fill(GroupAssignmentSubmission, assignment=graded, student=self.kid, content='t',
             grade=8, graded_at=FIXED - timedelta(days=1))
        fill(GroupAssignmentSubmission, assignment=pending, student=self.kid, content='t')
        course = Course.objects.create(title='كورس التجربة', description='d', instructor='x')
        section = Section.objects.create(course=course, title='S')
        lessons = [Lesson.objects.create(section=section, title='L%d' % i, lesson_type='text')
                   for i in range(2)]
        CourseEnrollment.objects.create(user=self.kid, course=course)
        LessonProgress.objects.create(user=self.kid, lesson=lessons[0], completed=True)
        LessonProgress.objects.create(user=self.other, lesson=lessons[1], completed=True)
        for i in range(12):
            Notification.objects.create(user=self.kid, kind='system', title='إشعار رقم %d' % i, body='b', url='')
        Notification.objects.create(user=self.other, kind='system', title='إشعار الغير', body='b', url='')

        response = self.dash()
        self.assertEqual(response.status_code, 200)
        data = response.context['data']
        self.assertContains(response, 'kid-student')
        self.assertEqual([(w['opens'], w['distinct']) for w in data['weeks']],
                         [(1, 1), (1, 1), (0, 0), (0, 0)])
        self.assertEqual([g['title'] for g in data['graded']], ['واجب الوحدة الأولى'])
        self.assertContains(response, '8 من 10')
        self.assertContains(response, '14 ديسمبر 2026')
        self.assertEqual([(c['title'], c['done'], c['total']) for c in data['courses']],
                         [('كورس التجربة', 1, 2)])
        self.assertContains(response, '1 من 2')
        self.assertEqual([n['title'] for n in data['notifications']],
                         ['إشعار رقم %d' % i for i in range(11, 1, -1)])
        self.assertNotContains(response, 'إشعار الغير')

    def test_page_opens_and_undated_progress_are_stated_and_no_attendance_percentage(self):
        self.link()
        self.session(self.kid, datetime(2026, 12, 15, 9, 0, tzinfo=dt_tz.utc))
        html = self.dash().content.decode()
        self.assertIn('عدد مرات فتح صفحة الجلسة وليست سجل حضور مؤكدًا', html)
        self.assertIn('التقدم المسجل لا يحمل تاريخًا', html)
        section = re.search(r'id="pd-sessions".*?</section>', html, re.S).group(0)
        self.assertNotIn('%', section)
        self.assertNotIn('نسبة', section)

    def test_zero_state(self):
        self.link()
        response = self.dash()
        self.assertEqual(response.status_code, 200)
        for text in ('لا توجد جلسات فُتحت', 'لا توجد واجبات مُصحَّحة', 'الطالب غير مسجل في أي كورس',
                     'لا توجد إشعارات'):
            self.assertContains(response, text)

    def test_a_parent_sees_only_linked_students_even_with_a_forged_id(self):
        self.link(self.mom, self.kid)
        self.link(self.dad, self.other)
        Notification.objects.create(user=self.other, kind='system', title='سر الطالب الآخر', body='b', url='')
        for query in ('', '?student=%d' % self.other.pk, '?student=999999', '?student=abc'):
            html = self.dash(self.mom, query).content.decode()
            self.assertIn('kid-student', html)
            self.assertNotIn('other-student', html)
            self.assertNotIn('سر الطالب الآخر', html)
        self.assertIn('other-student', self.dash(self.dad).content.decode())

    def test_second_linked_student_can_be_selected(self):
        self.link(self.mom, self.kid)
        self.link(self.mom, self.other)
        html = self.dash(self.mom, '?student=%d' % self.other.pk).content.decode()
        self.assertIn('other-student', html)


@override_settings(EMAIL_HOST_PASSWORD='secret', WHATSAPP_ENABLED=False)
class WeeklyTaskTests(Base):
    def setUp(self):
        super().setUp()
        self.link()

    def run_task(self):
        return tasks.send_weekly_parent_reports()

    def test_one_notification_per_parent_per_week_and_idempotent(self):
        first = self.run_task()
        self.assertEqual((first['notifications_created'], first['emails_sent'], first['errors']), (1, 1, 0))
        note = Notification.objects.get(user=self.mom)
        self.assertEqual(note.kind, 'system')
        self.assertIn('51', note.title)
        self.assertIn('2026', note.title)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(NotificationDelivery.objects.filter(
            notification=note, channel='email', ok=True).count(), 1)
        second = self.run_task()
        self.assertEqual((second['notifications_created'], second['emails_sent']), (0, 0))
        self.assertEqual(Notification.objects.filter(user=self.mom).count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(NotificationDelivery.objects.count(), 1)

    def test_email_body_is_arabic_and_has_no_attendance_claim(self):
        self.run_task()
        body = mail.outbox[0].body
        self.assertIn('kid-student', body)
        self.assertIn('وليس سجل حضور', body)
        self.assertEqual(mail.outbox[0].to, ['mom@example.com'])

    @override_settings(EMAIL_HOST_PASSWORD='')
    def test_email_is_skipped_without_a_password_and_nothing_raises(self):
        result = self.run_task()
        self.assertEqual((result['notifications_created'], result['emails_sent'], result['errors']), (1, 0, 0))
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(NotificationDelivery.objects.count(), 0)

    def test_one_failing_send_does_not_stop_the_other_parents(self):
        self.link(self.dad, self.other)
        with mock.patch('parents.tasks.send_mail', side_effect=[RuntimeError('boom'), 1]):
            result = self.run_task()
        self.assertEqual((result['links'], result['notifications_created'], result['emails_sent']), (2, 2, 1))
        failed = NotificationDelivery.objects.get(ok=False)
        self.assertEqual((failed.channel, failed.error), ('email', 'RuntimeError'))
        self.assertEqual(NotificationDelivery.objects.filter(ok=True).count(), 1)

    def test_a_crash_inside_one_link_is_counted_and_the_rest_continue(self):
        self.link(self.dad, self.other)
        real = summary.build_weekly
        with mock.patch('parents.tasks.summary.build_weekly', side_effect=[RuntimeError('x'), real(self.other)]):
            result = self.run_task()
        self.assertEqual((result['errors'], result['notifications_created']), (1, 1))

    @override_settings(WHATSAPP_ENABLED=False)
    def test_whatsapp_is_skipped_when_disabled(self):
        Profile.objects.update_or_create(user=self.mom, defaults={'phone_number': '01012345678'})
        with mock.patch('notifications.whatsapp.send_template') as send:
            self.run_task()
        send.assert_not_called()

    @override_settings(WHATSAPP_ENABLED=True)
    def test_whatsapp_is_skipped_without_a_valid_phone(self):
        ParentLink.objects.filter(parent=self.mom).update(weekly_whatsapp_enabled=True)
        with mock.patch('notifications.whatsapp.send_template') as send:
            self.run_task()
            Profile.objects.update_or_create(user=self.mom, defaults={'phone_number': 'abc'})
            self.run_task()
        send.assert_not_called()

    @override_settings(WHATSAPP_ENABLED=True)
    def test_phone_is_read_from_the_profile_phone_number_field_only(self):
        self.assertFalse(hasattr(self.mom, 'phone'))
        ParentLink.objects.filter(parent=self.mom).update(weekly_whatsapp_enabled=True)
        Profile.objects.update_or_create(user=self.mom, defaults={'phone_number': '010 1234 5678'})
        with mock.patch('notifications.whatsapp.send_template', return_value=(True, '')) as send:
            result = self.run_task()
            self.run_task()
        self.assertEqual(result['whatsapp_sent'], 1)
        send.assert_called_once()
        args, kwargs = send.call_args
        self.assertEqual(args[0], '201012345678')
        self.assertEqual(args[1], 'eduvia_parent_weekly_report')
        self.assertEqual(args[2][0], 'kid-student')
        self.assertEqual(kwargs, {'language_code': 'ar'})
        self.assertTrue(NotificationDelivery.objects.filter(channel='whatsapp', ok=True).exists())

    def test_a_new_link_gets_email_by_default_and_no_whatsapp(self):
        link = ParentLink.objects.create(parent=self.dad, student=self.other, status='active')
        self.assertTrue(link.weekly_email_enabled)
        self.assertFalse(link.weekly_whatsapp_enabled)

    def test_phone_normalisation(self):
        self.assertEqual(tasks.normalize_phone('+20 101-234-5678'), '201012345678')
        self.assertEqual(tasks.normalize_phone('0020101234567'), '20101234567')
        self.assertIsNone(tasks.normalize_phone('١٢٣'))
        self.assertIsNone(tasks.normalize_phone(''))


class ProfileBlockTests(Base):
    def test_student_sees_the_invite_block_and_instructor_does_not(self):
        self.link()
        self.client.force_login(self.kid)
        response = self.client.get(reverse('accounts:profile'))
        self.assertContains(response, 'data-testid="parent-invite"')
        self.assertContains(response, reverse('parents:invite'))
        self.assertContains(response, 'mom')
        teacher = User.objects.create_user(username='prof-teacher', role='instructor')
        self.client.force_login(teacher)
        self.assertNotContains(self.client.get(reverse('accounts:profile')), 'data-testid="parent-invite"')

    def test_generated_code_is_shown_to_its_student_only(self):
        pending = self.invite()
        self.client.force_login(self.kid)
        self.assertContains(self.client.get(reverse('accounts:profile')), pending.code)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reverse('accounts:profile')), pending.code)

class ConsentTests(TestCase):
    """Both sides can withdraw, and a withdrawn link stops everything."""

    def setUp(self):
        from parents.models import ParentLink
        self.ParentLink = ParentLink
        self.student = User.objects.create_user(username='cs-student', role='student')
        self.mom = User.objects.create_user(username='cs-mom', role='student', email='mom@example.com')
        self.other = User.objects.create_user(username='cs-other', role='student')
        self.link = ParentLink.objects.create(
            parent=self.mom, student=self.student, status='active',
            code='CS234567', linked_at=timezone.now())

    def test_the_student_can_revoke_and_the_dashboard_and_reports_stop(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(reverse('parents:revoke', args=[self.link.pk])).status_code, 302)
        self.link.refresh_from_db()
        self.assertEqual(self.link.status, 'revoked')
        self.client.force_login(self.mom)
        self.assertRedirects(self.client.get(reverse('parents:dashboard')),
                             reverse('parents:link'), fetch_redirect_response=False)
        with mock.patch('parents.tasks._send_email', return_value=True) as sent, \
                mock.patch('parents.tasks._send_whatsapp', return_value=True):
            counts = tasks.send_weekly_parent_reports()
        sent.assert_not_called()
        self.assertEqual(counts['links'], 0)

    def test_the_parent_can_unlink_themselves(self):
        self.client.force_login(self.mom)
        self.client.post(reverse('parents:revoke', args=[self.link.pk]))
        self.link.refresh_from_db()
        self.assertEqual(self.link.status, 'revoked')

    def test_a_stranger_cannot_revoke_someone_elses_link(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse('parents:revoke', args=[self.link.pk])).status_code, 404)
        self.link.refresh_from_db()
        self.assertEqual(self.link.status, 'active')

    def test_opt_out_stops_the_email_and_whatsapp(self):
        self.client.force_login(self.mom)
        self.client.post(reverse('parents:preferences', args=[self.student.pk]))
        self.link.refresh_from_db()
        self.assertFalse(self.link.weekly_email_enabled)
        self.assertFalse(self.link.weekly_whatsapp_enabled)
        with mock.patch('parents.tasks.whatsapp.send_template') as wa:
            counts = tasks.send_weekly_parent_reports()
        self.assertEqual(counts['emails_sent'], 0)
        self.assertEqual(counts['whatsapp_sent'], 0)
        self.assertEqual(len(mail.outbox), 0)
        wa.assert_not_called()

    def test_the_row_names_the_parent_and_falls_back_to_the_username(self):
        self.client.force_login(self.student)
        self.assertContains(self.client.get(reverse('accounts:profile')), 'cs-mom')
        Profile.objects.filter(user=self.mom).update(full_name='منى إبراهيم')
        page = self.client.get(reverse('accounts:profile'))
        self.assertContains(page, 'منى إبراهيم')
        self.assertNotContains(page, 'cs-mom')

    def test_one_parent_cannot_change_another_parents_link(self):
        self.client.force_login(self.other)
        self.assertEqual(
            self.client.post(reverse('parents:preferences', args=[self.student.pk])).status_code, 404)
        self.link.refresh_from_db()
        self.assertTrue(self.link.weekly_email_enabled)


