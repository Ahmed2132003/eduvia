from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from workshops.models import LiveSeat, LiveSession
from workshops.session_kit import price_line, seats_line, summarize

User = get_user_model()


def make_user(name, role='student'):
    user = User.objects.create_user(
        username=name, email=f'{name}@example.com', password='pass12345',
    )
    # E37: accounts.User.role is the single source of the instructor decision.
    user.role = role
    user.save(update_fields=['role'])
    return user


def make_session(instructor, **kw):
    now = timezone.now()
    defaults = dict(
        title='Session',
        instructor=instructor,
        start_time=now + timedelta(days=1),
        end_time=now + timedelta(days=1, hours=2),
    )
    defaults.update(kw)
    return LiveSession.objects.create(**defaults)



def make_group(owner):
    from groups.models import CurriculumCategory, TeacherGroup
    category = CurriculumCategory.objects.create(
        country='EG', stage='secondary', grade='grade-12',
    )
    return TeacherGroup.objects.create(
        name='Group R24', teacher=owner, category=category, max_students=25,
    )


class LiveSessionModelTests(TestCase):
    def setUp(self):
        self.instructor = make_user('inst')

    def test_is_free_and_paid(self):
        self.assertTrue(make_session(self.instructor).is_free)
        self.assertFalse(make_session(self.instructor, price=Decimal('150')).is_free)

    def test_unlimited_capacity(self):
        s = make_session(self.instructor)
        self.assertIsNone(s.seats_left)
        self.assertFalse(s.is_full)

    def test_seats_counter(self):
        s = make_session(self.instructor, capacity=3)
        LiveSeat.objects.create(session=s, user=make_user('a'), status='booked')
        LiveSeat.objects.create(session=s, user=make_user('b'), status='canceled')
        self.assertEqual(s.seats_taken, 1)
        self.assertEqual(s.seats_left, 2)

    def test_duration_minutes(self):
        now = timezone.now()
        s = make_session(self.instructor, start_time=now, end_time=now + timedelta(minutes=90))
        self.assertEqual(s.duration_minutes, 90)

    def test_states(self):

        now = timezone.now()
        self.assertEqual(make_session(self.instructor).state, 'scheduled')
        self.assertEqual(make_session(self.instructor, is_active=True).state, 'live')
        past = make_session(self.instructor, start_time=now - timedelta(hours=3), end_time=now - timedelta(hours=1))
        self.assertEqual(past.state, 'ended')
        self.assertEqual(make_session(self.instructor, is_canceled=True).state, 'canceled')


@mock.patch('workshops.views.can_access_workshops', return_value=True)
class SeatBookingTests(TestCase):
    def setUp(self):
        self.instructor = make_user('inst')
        self.student = make_user('stu')
        self.other = make_user('stu2')

    def book(self, session, user=None):
        self.client.force_login(user or self.student)
        return self.client.post(reverse('workshops:book_seat', args=[session.id]))

    def msgs(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)]

    def test_book_free_session_once(self, _access):
        s = make_session(self.instructor)
        self.book(s)
        seat = LiveSeat.objects.get(session=s, user=self.student)
        self.assertEqual(seat.status, 'booked')
        self.assertEqual(s.seats_taken, 1)
        self.book(s)
        self.assertEqual(LiveSeat.objects.filter(session=s, user=self.student).count(), 1)

    def test_capacity_refuses_second_student(self, _access):

        s = make_session(self.instructor, capacity=1)
        self.book(s, self.student)
        resp = self.book(s, self.other)
        self.assertFalse(LiveSeat.objects.filter(session=s, user=self.other).exists())
        self.assertIn('الجلسة كاملة، مفيش مقاعد فاضية.', self.msgs(resp))
        self.assertEqual(s.seats_left, 0)
        self.assertTrue(s.is_full)

    def test_cancel_then_rebook_reuses_row(self, _access):
        s = make_session(self.instructor)
        self.book(s)
        seat = LiveSeat.objects.get(session=s, user=self.student)
        self.client.post(reverse('workshops:cancel_seat', args=[s.id]))
        seat.refresh_from_db()
        self.assertEqual(seat.status, 'canceled')
        self.assertEqual(s.seats_taken, 0)
        self.book(s)
        seat.refresh_from_db()
        self.assertEqual(seat.status, 'booked')
        self.assertEqual(LiveSeat.objects.filter(session=s, user=self.student).count(), 1)

    @override_settings(XPAY_API_KEY='', XPAY_BASE_URL='')
    def test_paid_session_pending_payment_when_xpay_unconfigured(self, _access):
        s = make_session(self.instructor, price=Decimal('150'))
        with mock.patch('payments.xpay.is_configured', return_value=False):
            resp = self.book(s)
        seat = LiveSeat.objects.get(session=s, user=self.student)
        self.assertEqual(seat.status, 'pending_payment')
        self.assertEqual(s.seats_taken, 1)
        self.assertTrue(any('الدفع أونلاين لسه مش متفعل' in m for m in self.msgs(resp)))

    def test_instructor_cannot_book_own_session(self, _access):

        s = make_session(self.instructor)
        resp = self.book(s, self.instructor)
        self.assertFalse(LiveSeat.objects.filter(session=s).exists())
        self.assertIn('مش ممكن تحجز مقعد في جلسة إنت المدرّس بتاعها.', self.msgs(resp))

    def test_ended_and_canceled_refuse_booking(self, _access):
        now = timezone.now()
        ended = make_session(self.instructor, start_time=now - timedelta(hours=3), end_time=now - timedelta(hours=1))
        canceled = make_session(self.instructor, is_canceled=True)
        for s in (ended, canceled):
            resp = self.book(s)
            self.assertFalse(LiveSeat.objects.filter(session=s).exists())
            self.assertIn('الجلسة دي مش متاحة للحجز.', self.msgs(resp))

    def test_get_does_not_book(self, _access):
        s = make_session(self.instructor)
        self.client.force_login(self.student)
        resp = self.client.get(reverse('workshops:book_seat', args=[s.id]))
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(LiveSeat.objects.exists())


class SeatAccessTests(TestCase):
    def test_user_without_access_is_refused(self):
        instructor = make_user('inst')
        plain = make_user('plain')
        s = make_session(instructor)
        self.client.force_login(plain)
        with mock.patch('workshops.views.can_access_workshops', return_value=False):
            self.client.post(reverse('workshops:book_seat', args=[s.id]))
        self.assertFalse(LiveSeat.objects.filter(session=s).exists())



class SummarizeTests(TestCase):
    def setUp(self):
        self.instructor = make_user('inst')

    def test_workshop_summary(self):
        s = make_session(self.instructor, capacity=5, price=Decimal('99.00'), is_active=True)
        summary = summarize(s)
        self.assertEqual(summary.source, 'workshop')
        self.assertEqual(summary.capacity, 5)
        self.assertEqual(summary.price, Decimal('99.00'))
        self.assertEqual(summary.state, 'live')
        self.assertEqual(seats_line(summary), '0 / 5 مقعد')
        self.assertEqual(price_line(summary), '99.00 EGP')

    def test_group_summary_falls_back_to_group_max_students(self):
        from groups.models import GroupLiveSession
        group = make_group(self.instructor)
        session = GroupLiveSession.objects.create(
            group=group, host=self.instructor, title='Live',
            scheduled_at=timezone.now() + timedelta(days=1),
            duration_minutes=45, price=Decimal('0'),
        )
        summary = summarize(session)
        self.assertEqual(summary.source, 'group')
        self.assertEqual(summary.capacity, group.max_students)
        self.assertEqual(summary.duration_minutes, 45)
        self.assertEqual(summary.state, 'scheduled')
        self.assertTrue(summary.is_free)
        self.assertEqual(price_line(summary), 'مجاني')

    def test_group_summary_own_capacity_wins(self):

        from groups.models import GroupLiveSession
        group = make_group(self.instructor)
        session = GroupLiveSession.objects.create(
            group=group, host=self.instructor, title='Live', capacity=7, price=Decimal('20'),
        )
        summary = summarize(session)
        self.assertEqual(summary.capacity, 7)
        self.assertEqual(summary.price, Decimal('20'))

    def test_unlimited_seats_line(self):
        summary = summarize(make_session(self.instructor))
        self.assertEqual(seats_line(summary), 'مقاعد مفتوحة')


class GroupCreateLiveSessionTests(TestCase):
    def setUp(self):
        self.host = make_user('host', role='instructor')
        self.group = make_group(self.host)
        self.client.force_login(self.host)
        self.url = reverse('groups:create_live_session', args=[self.group.id])

    def post(self, **extra):
        from groups.models import GroupLiveSession  # noqa: F401
        data = {
            'title': 'Live R24', 'description': '', 'mode': 'camera',
            'start_choice': 'schedule',
            'scheduled_at': (timezone.now() + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'),
        }
        data.update(extra)
        with mock.patch('notifications.services.safe_notify_group'):
            return self.client.post(self.url, data)


    def test_stores_duration_capacity_price(self):
        from groups.models import GroupLiveSession
        self.post(duration_minutes='90', capacity='12', price='75.50')
        session = GroupLiveSession.objects.get(group=self.group)
        self.assertEqual(session.duration_minutes, 90)
        self.assertEqual(session.capacity, 12)
        self.assertEqual(session.price, Decimal('75.50'))

    def test_refuses_duration_of_five(self):
        from groups.models import GroupLiveSession
        resp = self.post(duration_minutes='5')
        self.assertFalse(GroupLiveSession.objects.filter(group=self.group).exists())
        self.assertIn(
            'مدة اللايف لازم تكون بين 15 و480 دقيقة.',
            [str(m) for m in get_messages(resp.wsgi_request)],
        )