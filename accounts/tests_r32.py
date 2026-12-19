import datetime as dt
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import (
    PayoutPolicy, PayoutRequest, get_commission_percent, get_instructor_percent,
)
from accounts.payouts import instructor_summary, payout_rows, split_net, window_bounds
from courses.models import Course
from payments.models import Invoice, Payment, PaymentEvent

START = dt.date(2026, 12, 1)
END = dt.date(2026, 12, 31)
INSIDE = dt.date(2026, 12, 10)
OUTSIDE = dt.date(2027, 1, 5)


def noon(day):
    return window_bounds(day, day)[0] + dt.timedelta(hours=12)


class R32Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.inst = User.objects.create_user('inst_a', password='pw')
        self.inst2 = User.objects.create_user('inst_b', password='pw')
        self.student = User.objects.create_user('stud_a', password='pw')
        self.staff = User.objects.create_user('staff_a', password='pw', is_staff=True)

        self._n = 0
        # The only stub: how instructors are recognised is decided by the access layer,
        # so the view's is_instructor is keyed on the username prefix here.
        patcher = mock.patch(
            'accounts.views.is_instructor',
            side_effect=lambda user: user.username.startswith('inst_'))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.course = self.make_course('Course A', self.inst)
        self.course2 = self.make_course('Course B', self.inst2)

    def make_course(self, title, owner):
        return Course.objects.create(
            title=title, instructor=owner.username, instructor_user=owner)

    def paid_invoice(self, course, amount='100.00', day=INSIDE):
        self._n += 1
        payment = Payment.objects.create(
            user=self.student, amount=Decimal(amount), currency='EGP',
            purpose='course', object_id=str(course.pk), status='paid')
        invoice = Invoice.objects.create(
            payment=payment, number='R32-%d' % self._n,
            total=Decimal(amount), tax=Decimal('0.00'))
        Invoice.objects.filter(pk=invoice.pk).update(issued_at=noon(day))
        return payment

    def refund_event(self, payment, amount, day=INSIDE):
        event = PaymentEvent.objects.create(
            event_type='admin_refund', payload={'amount': amount},
            processed=True, payment=payment)
        PaymentEvent.objects.filter(pk=event.pk).update(received_at=noon(day))
        return event



class CommissionTests(TestCase):
    def test_default_is_20_without_a_policy_row(self):
        PayoutPolicy.objects.all().delete()
        self.assertEqual(get_commission_percent(), Decimal('20'))
        self.assertEqual(get_instructor_percent(), Decimal('80'))

    def test_stored_value_is_used(self):
        PayoutPolicy.objects.create(commission_percent=Decimal('25'))
        self.assertEqual(get_commission_percent(), Decimal('25'))
        self.assertEqual(get_instructor_percent(), Decimal('75'))

    def test_split_net_adds_up_exactly(self):
        net = Decimal('100.01')
        instructor, platform = split_net(net, Decimal('80'))
        self.assertEqual(instructor, Decimal('80.01'))
        self.assertEqual(platform, Decimal('20.00'))
        self.assertEqual(instructor + platform, net)


class PayoutRowsTests(R32Base):
    def test_invoice_goes_to_the_course_instructor_only(self):
        self.paid_invoice(self.course, '100.00')
        rows = payout_rows(START, END)
        self.assertIn(self.inst.pk, rows)
        self.assertNotIn(self.inst2.pk, rows)
        row = rows[self.inst.pk]
        self.assertEqual(row['gross'], Decimal('100.00'))
        self.assertEqual(row['payments'], 1)
        self.assertEqual(len(row['courses']), 1)
        self.assertEqual(row['courses'][0]['course_id'], self.course.pk)

        self.assertEqual(row['courses'][0]['course_title'], 'Course A')

    def test_report_uses_the_policy_percentage(self):
        self.paid_invoice(self.course, '100.00')
        PayoutPolicy.objects.create(commission_percent=Decimal('30'))
        row = payout_rows(START, END)[self.inst.pk]
        self.assertEqual(row['instructor_share'], Decimal('70.00'))
        self.assertEqual(row['platform_share'], Decimal('30.00'))

    def test_default_commission_gives_80_20(self):
        self.paid_invoice(self.course, '100.00')
        row = payout_rows(START, END)[self.inst.pk]
        self.assertEqual(row['instructor_share'], Decimal('80.00'))
        self.assertEqual(row['platform_share'], Decimal('20.00'))

    def test_refund_in_window_reduces_net_and_shares(self):
        payment = self.paid_invoice(self.course, '100.00')
        self.refund_event(payment, '30.00', INSIDE)
        self.refund_event(payment, '10.00', OUTSIDE)  # outside the window, ignored
        row = payout_rows(START, END)[self.inst.pk]
        self.assertEqual(row['refunds'], Decimal('30.00'))
        self.assertEqual(row['net'], Decimal('70.00'))
        self.assertEqual(row['instructor_share'], Decimal('56.00'))
        self.assertEqual(row['platform_share'], Decimal('14.00'))

    def test_summary_is_zero_without_revenue(self):
        summary = instructor_summary(self.inst2, START, END)
        self.assertEqual(summary['gross'], Decimal('0.00'))
        self.assertEqual(summary['net'], Decimal('0.00'))
        self.assertEqual(summary['instructor_share'], Decimal('0.00'))
        self.assertEqual(summary['courses'], [])



class PayoutPageTests(R32Base):
    def test_student_is_refused(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse('accounts:instructor_payouts'))
        self.assertEqual(response.status_code, 403)

    def test_instructor_can_open(self):
        self.paid_invoice(self.course, '100.00')
        self.client.force_login(self.inst)
        response = self.client.get(
            reverse('accounts:instructor_payouts'), {'start': '2026-12-01', 'end': '2026-12-31'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['summary']['instructor_share'], Decimal('80.00'))

    def test_request_creates_pending_and_blocks_a_second(self):
        self.paid_invoice(self.course, '100.00')
        self.client.force_login(self.inst)
        url = reverse('accounts:request_payout')
        data = {'start': '2026-12-01', 'end': '2026-12-31'}
        self.client.post(url, data)
        self.assertEqual(PayoutRequest.objects.count(), 1)
        payout = PayoutRequest.objects.get()
        self.assertEqual(payout.status, PayoutRequest.Status.PENDING)
        self.assertEqual(payout.amount, Decimal('80.00'))
        self.assertEqual(payout.instructor, self.inst)
        self.client.post(url, data)
        self.assertEqual(PayoutRequest.objects.count(), 1)

    def test_overlapping_window_inside_an_earlier_request_is_refused(self):
        self.paid_invoice(self.course, '100.00')
        self.client.force_login(self.inst)
        PayoutRequest.objects.create(
            instructor=self.inst, amount=Decimal('80.00'),
            period_start=START, period_end=END, status=PayoutRequest.Status.APPROVED)
        self.client.post(reverse('accounts:request_payout'),
                         {'start': '2026-12-10', 'end': '2026-12-20'})
        self.assertEqual(PayoutRequest.objects.count(), 1)

    def test_partly_overlapping_window_is_refused(self):
        self.paid_invoice(self.course, '100.00')
        self.client.force_login(self.inst)
        PayoutRequest.objects.create(
            instructor=self.inst, amount=Decimal('80.00'),
            period_start=START, period_end=END, status=PayoutRequest.Status.PAID)
        self.client.post(reverse('accounts:request_payout'),
                         {'start': '2026-12-20', 'end': '2027-01-10'})
        self.assertEqual(PayoutRequest.objects.count(), 1)

    def test_a_rejected_request_does_not_block_the_window(self):
        self.paid_invoice(self.course, '100.00')
        self.client.force_login(self.inst)
        PayoutRequest.objects.create(
            instructor=self.inst, amount=Decimal('80.00'),
            period_start=START, period_end=END, status=PayoutRequest.Status.REJECTED)
        self.client.post(reverse('accounts:request_payout'),
                         {'start': '2026-12-01', 'end': '2026-12-31'})
        self.assertEqual(PayoutRequest.objects.count(), 2)

    def test_request_refused_when_nothing_is_owed(self):
        self.client.force_login(self.inst2)
        self.client.post(reverse('accounts:request_payout'),

                         {'start': '2026-12-01', 'end': '2026-12-31'})
        self.assertEqual(PayoutRequest.objects.count(), 0)


class StaffDecisionTests(R32Base):
    def make_request(self):
        return PayoutRequest.objects.create(
            instructor=self.inst, amount=Decimal('80.00'),
            period_start=START, period_end=END)

    def test_staff_decision_sets_status_and_records_who(self):
        payout = self.make_request()
        self.client.force_login(self.staff)
        self.client.post(reverse('accounts:staff_payout_requests'),
                         {'request_id': payout.pk, 'decision': 'paid'})
        payout.refresh_from_db()
        self.assertEqual(payout.status, PayoutRequest.Status.PAID)
        self.assertEqual(payout.decided_by, self.staff)
        self.assertIsNotNone(payout.decided_at)

    def test_non_staff_is_refused(self):
        payout = self.make_request()
        self.client.force_login(self.inst)
        response = self.client.post(reverse('accounts:staff_payout_requests'),
                                    {'request_id': payout.pk, 'decision': 'paid'})
        self.assertEqual(response.status_code, 403)
        payout.refresh_from_db()
        self.assertEqual(payout.status, PayoutRequest.Status.PENDING)
