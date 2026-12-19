from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from notifications.models import Notification
from workshops.models import LiveSeat, LiveSession, SessionAttendance
from workshops.tasks import send_live_session_reminders
from workshops.views import _slugify_title

User = get_user_model()


def make_user(name):
    return User.objects.create_user(username=name, email=f'{name}@example.com', password='pass12345')


def make_session(instructor, **kw):
    now = timezone.now()
    defaults = dict(
        title='Session R25',
        instructor=instructor,
        start_time=now + timedelta(minutes=20),
        end_time=now + timedelta(minutes=80),
    )
    defaults.update(kw)
    return LiveSession.objects.create(**defaults)



def make_group(owner):
    from groups.models import CurriculumCategory, TeacherGroup
    category = CurriculumCategory.objects.create(
        country='EG', stage='secondary', grade='grade-12',
    )
    return TeacherGroup.objects.create(
        name='Group R25', teacher=owner, category=category, max_students=25,
    )


def add_member(group, user):
    # Adapt to your GroupMembership required fields.
    from groups.models import GroupMembership
    return GroupMembership.objects.create(group=group, student=user)


def live_notifications(user):
    return Notification.objects.filter(user=user, kind=Notification.Kind.LIVE)


@mock.patch('workshops.views.can_access_workshops', return_value=True)
class AttendanceViewTests(TestCase):
    def setUp(self):
        self.instructor = make_user('inst')
        self.student = make_user('stu')
        self.session = make_session(self.instructor, is_active=True)
        self.url = reverse('workshops:watch_live', kwargs={
            'session_id': self.session.id,
            'slugified_title': _slugify_title(self.session.title),
        })

    def test_student_opening_page_creates_one_row(self, _access):
        self.client.force_login(self.student)
        self.client.get(self.url)
        rows = SessionAttendance.objects.filter(session=self.session, user=self.student)
        self.assertEqual(rows.count(), 1)

        row = rows.get()
        self.assertIsNotNone(row.joined_at)
        self.assertEqual(row.minutes_attended, 0)
        self.client.get(self.url)
        self.assertEqual(rows.count(), 1)
        self.assertTrue(self.session.participants.filter(pk=self.student.pk).exists())

    def test_instructor_creates_no_row(self, _access):
        self.client.force_login(self.instructor)
        self.client.get(self.url)
        self.assertFalse(SessionAttendance.objects.filter(session=self.session).exists())


class AttendanceModelTests(TestCase):
    def setUp(self):
        self.instructor = make_user('inst')
        self.student = make_user('stu')

    def attendance(self, session, joined_at, minutes=0):
        return SessionAttendance.objects.create(
            session=session, user=self.student,
            joined_at=joined_at, last_seen_at=joined_at, minutes_attended=minutes,
        )

    def test_touch_recomputes_minutes(self):
        now = timezone.now()
        a = self.attendance(make_session(self.instructor), now - timedelta(minutes=10))
        a.touch(now)
        self.assertEqual(a.minutes_attended, 10)
        self.assertEqual(a.last_seen_at, now)

    def test_touch_caps_at_session_duration(self):

        now = timezone.now()
        session = make_session(self.instructor)  # 60 minutes
        a = self.attendance(session, now - timedelta(hours=3))
        a.touch(now)
        self.assertEqual(a.minutes_attended, 60)

    def test_touch_never_negative(self):
        now = timezone.now()
        a = self.attendance(make_session(self.instructor), now + timedelta(minutes=5))
        a.touch(now)
        self.assertEqual(a.minutes_attended, 0)

    def test_is_attended_threshold(self):
        now = timezone.now()
        session = make_session(self.instructor)
        a = self.attendance(session, now, minutes=4)
        self.assertFalse(a.is_attended)
        a.minutes_attended = 5
        self.assertTrue(a.is_attended)

    def test_is_attended_short_session(self):
        now = timezone.now()
        short = make_session(self.instructor, start_time=now, end_time=now + timedelta(minutes=6))
        a = self.attendance(short, now, minutes=3)
        self.assertTrue(a.is_attended)
        a.minutes_attended = 2
        self.assertFalse(a.is_attended)


class ReminderTaskTests(TestCase):
    def setUp(self):
        self.instructor = make_user('inst')

        self.a = make_user('a')
        self.b = make_user('b')
        self.c = make_user('c')

    def book(self, session, user, status='booked'):
        return LiveSeat.objects.create(session=session, user=user, status=status)

    def test_notifies_seat_holders_not_instructor(self):
        session = make_session(self.instructor)
        self.book(session, self.a)
        self.book(session, self.b, 'pending_payment')
        self.assertEqual(send_live_session_reminders(), 1)
        self.assertEqual(live_notifications(self.a).count(), 1)
        self.assertEqual(live_notifications(self.b).count(), 1)
        self.assertEqual(live_notifications(self.instructor).count(), 0)
        session.refresh_from_db()
        self.assertTrue(session.reminder_sent)

    def test_second_run_sends_nothing(self):
        session = make_session(self.instructor)
        self.book(session, self.a)
        send_live_session_reminders()
        self.assertEqual(send_live_session_reminders(), 0)
        self.assertEqual(live_notifications(self.a).count(), 1)

    def test_participants_are_included(self):
        session = make_session(self.instructor)
        session.participants.add(self.c)
        send_live_session_reminders()
        self.assertEqual(live_notifications(self.c).count(), 1)

    def test_canceled_seat_gets_no_reminder(self):

        session = make_session(self.instructor)
        self.book(session, self.a)
        self.book(session, self.b, 'canceled')
        send_live_session_reminders()
        self.assertEqual(live_notifications(self.b).count(), 0)
        self.assertEqual(live_notifications(self.a).count(), 1)

    def test_skips_canceled_started_and_far_sessions(self):
        now = timezone.now()
        canceled = make_session(self.instructor, is_canceled=True)
        started = make_session(
            self.instructor, start_time=now - timedelta(minutes=5), end_time=now + timedelta(minutes=55))
        far = make_session(
            self.instructor, start_time=now + timedelta(minutes=45), end_time=now + timedelta(minutes=105))
        for s in (canceled, started, far):
            self.book(s, self.a)
        self.assertEqual(send_live_session_reminders(), 0)
        self.assertEqual(live_notifications(self.a).count(), 0)
        for s in (canceled, started, far):
            s.refresh_from_db()
            self.assertFalse(s.reminder_sent)

    def test_boundary_exactly_thirty_minutes_is_reminded(self):
        now = timezone.now()
        s = make_session(
            self.instructor, start_time=now + timedelta(minutes=30), end_time=now + timedelta(minutes=90))
        self.book(s, self.a)
        self.assertEqual(send_live_session_reminders(), 1)
        self.assertEqual(live_notifications(self.a).count(), 1)

    def test_boundary_thirty_one_minutes_is_not_reminded(self):
        now = timezone.now()
        s = make_session(
            self.instructor, start_time=now + timedelta(minutes=31), end_time=now + timedelta(minutes=91))
        self.book(s, self.a)
        self.assertEqual(send_live_session_reminders(), 0)
        self.assertEqual(live_notifications(self.a).count(), 0)

    def test_group_session_members_notified(self):
        from groups.models import GroupLiveSession
        group = make_group(self.instructor)
        add_member(group, self.a)
        add_member(group, self.b)
        session = GroupLiveSession.objects.create(
            group=group, host=self.instructor, title='Group live',
            scheduled_at=timezone.now() + timedelta(minutes=20), status='scheduled',
        )
        self.assertEqual(send_live_session_reminders(), 1)

        self.assertEqual(live_notifications(self.a).count(), 1)
        self.assertEqual(live_notifications(self.b).count(), 1)
        self.assertEqual(live_notifications(self.instructor).count(), 0)
        session.refresh_from_db()
        self.assertTrue(session.reminder_sent)

    def test_group_session_live_or_ended_skipped(self):
        from groups.models import GroupLiveSession
        group = make_group(self.instructor)
        add_member(group, self.a)
        for status in ('live', 'ended'):
            GroupLiveSession.objects.create(
                group=group, host=self.instructor, title=f'Group {status}',
                scheduled_at=timezone.now() + timedelta(minutes=20), status=status,
                room_identifier=f'room-{status}',
            )
        self.assertEqual(send_live_session_reminders(), 0)
        self.assertEqual(live_notifications(self.a).count(), 0)

    def test_every_notification_is_live_kind(self):
        session = make_session(self.instructor)
        self.book(session, self.a)
        self.book(session, self.b)
        send_live_session_reminders()
        created = Notification.objects.filter(user__in=[self.a, self.b])
        self.assertEqual(created.count(), 2)
        self.assertTrue(all(n.kind == Notification.Kind.LIVE for n in created))
