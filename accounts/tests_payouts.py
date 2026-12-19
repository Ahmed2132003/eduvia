"""E52 tests: the payout report, on real models, no network.

Run: manage.py test accounts.tests_payouts --settings=Eduvia.settings_test
"""
import uuid
from datetime import datetime, timezone as dt_tz
from decimal import Decimal
from io import StringIO

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from accounts.models import InstructorPayout, PayoutPolicy
from courses.models import Course
from payments.models import Payment, PaymentEvent

User = get_user_model()
Invoice = apps.get_model('payments', 'Invoice')

IN_PERIOD = datetime(2026, 12, 10, 9, 0, tzinfo=dt_tz.utc)       # 11:00 in Cairo
OUT_OF_PERIOD = datetime(2026, 11, 10, 9, 0, tzinfo=dt_tz.utc)


class PayoutReportTests(TestCase):
    def setUp(self):
        # these tests pin the 70/30 basis, so the policy states it explicitly;
        # the shipped default is a 20 percent platform commission
        PayoutPolicy.objects.update_or_create(
            pk=1, defaults={'commission_percent': Decimal('30')})
        self.a = User.objects.create_user(username='pay-a', role='instructor')
        self.b = User.objects.create_user(username='pay-b', role='instructor')
        self.payer = User.objects.create_user(username='pay-payer')
        self.course_a = Course.objects.create(
            title='A', description='d', instructor='pay-a', instructor_user=self.a)
        # owned by username only, the way older courses are
        self.course_b = Course.objects.create(title='B', description='d', instructor='pay-b')
        # no instructor at all
        self.course_none = Course.objects.create(title='N', description='d', instructor='')

    # helpers
    def payment(self, course, total, *, status='paid', currency='EGP',
                issued=IN_PERIOD, purpose='course'):
        p = Payment.objects.create(
            user=self.payer, amount=Decimal(total), currency=currency,
            purpose=purpose, object_id=str(course.pk), status=status)
        invoice = Invoice.objects.create(
            payment=p, number='INV-%s' % uuid.uuid4().hex[:12],
            total=Decimal(total), tax=Decimal('0.00'))
        Invoice.objects.filter(pk=invoice.pk).update(issued_at=issued)
        return p

    def refund(self, payment, amount, *, received=IN_PERIOD, processed=True, raw=None):
        payload = {'amount': amount} if raw is None else raw
        event = PaymentEvent.objects.create(
            payment=payment, event_type='admin_refund', payload=payload,
            processed=processed)
        PaymentEvent.objects.filter(pk=event.pk).update(received_at=received)
        return event

    def run_report(self, *args):
        out = StringIO()
        call_command('calculate_payouts', *args, stdout=out)
        return out.getvalue()

    # gross and the split
    def test_paid_egp_invoice_is_gross_and_splits_70_30(self):
        self.payment(self.course_a, '1000.00')
        text = self.run_report('--month', '2026-12')
        row = [l for l in text.splitlines() if l.startswith('pay-a')][0]
        self.assertIn('1000.00', row)
        self.assertIn('700.00', row)      # instructor 70%
        self.assertIn('300.00', row)      # platform 30%
        total = [l for l in text.splitlines() if l.startswith('TOTAL')][0]
        self.assertIn('1000.00', total)
        self.assertIn('700.00', total)
        self.assertIn('300.00', total)

    def test_course_owned_by_username_only_is_attributed(self):
        self.payment(self.course_b, '500.00')
        text = self.run_report('--month', '2026-12')
        row = [l for l in text.splitlines() if l.startswith('pay-b')][0]
        self.assertIn('500.00', row)
        self.assertIn('350.00', row)
        self.assertIn('150.00', row)

    def test_pending_and_failed_payments_are_not_revenue(self):
        self.payment(self.course_a, '900.00', status='pending')
        self.payment(self.course_a, '900.00', status='failed')
        text = self.run_report('--month', '2026-12')
        self.assertNotIn('900.00', text)

    # refunds
    def test_refund_subtracts_from_net_before_the_split(self):
        p = self.payment(self.course_a, '1000.00')
        self.refund(p, '200.00')
        text = self.run_report('--month', '2026-12')
        row = [l for l in text.splitlines() if l.startswith('pay-a')][0]
        self.assertIn('800.00', row)      # net
        self.assertIn('560.00', row)      # 70% of net
        self.assertIn('240.00', row)      # 30% of net
        self.assertNotIn('700.00', row)

    def test_refund_dated_outside_the_period_is_not_counted(self):
        p = self.payment(self.course_a, '1000.00')
        self.refund(p, '200.00', received=OUT_OF_PERIOD)
        text = self.run_report('--month', '2026-12')
        row = [l for l in text.splitlines() if l.startswith('pay-a')][0]
        self.assertIn('700.00', row)
        self.assertIn('300.00', row)

    def test_refund_of_an_earlier_payment_counts_in_this_period(self):
        p = self.payment(self.course_a, '1000.00', issued=OUT_OF_PERIOD)
        self.refund(p, '200.00')
        text = self.run_report('--month', '2026-12')
        row = [l for l in text.splitlines() if l.startswith('pay-a')][0]
        self.assertIn('-200.00', row)
        self.assertIn('-140.00', row)     # the negative is reported, not hidden
        self.assertIn('-60.00', row)

    def test_unprocessed_refund_is_not_counted(self):
        p = self.payment(self.course_a, '1000.00')
        self.refund(p, '200.00', processed=False)
        text = self.run_report('--month', '2026-12')
        row = [l for l in text.splitlines() if l.startswith('pay-a')][0]
        self.assertIn('700.00', row)

    def test_malformed_refund_is_flagged_and_not_counted_as_zero(self):
        p = self.payment(self.course_a, '1000.00')
        self.refund(p, None, raw={'amount': 'abc'})
        text = self.run_report('--month', '2026-12')
        row = [l for l in text.splitlines() if l.startswith('pay-a')][0]
        self.assertIn('*', row)
        self.assertIn('Incomplete: 1 refund event', text)
        self.assertIn('too high', text)

    # what is left out, and said so
    def test_non_egp_invoice_is_excluded_and_reported(self):
        self.payment(self.course_a, '1000.00', currency='USD')
        text = self.run_report('--month', '2026-12')
        self.assertIn('Excluded: 1 invoice(s) not in EGP', text)
        total = [l for l in text.splitlines() if l.startswith('TOTAL')][0]
        self.assertNotIn('1000.00', total)

    def test_course_without_instructor_is_unattributed(self):
        self.payment(self.course_none, '400.00')
        text = self.run_report('--month', '2026-12')
        self.assertIn('Unattributed: 1 payment(s)', text)
        total = [l for l in text.splitlines() if l.startswith('TOTAL')][0]
        self.assertNotIn('400.00', total)

    # arithmetic and read-only
    def test_rounding_is_half_up_and_the_two_shares_add_to_net(self):
        self.payment(self.course_a, '100.01')
        text = self.run_report('--month', '2026-12')
        row = [l for l in text.splitlines() if l.startswith('pay-a')][0]
        self.assertIn('100.01', row)
        self.assertIn('70.01', row)       # 70.007 rounds half up
        self.assertIn('30.00', row)       # net minus the instructor share

    def test_the_command_writes_nothing(self):
        p = self.payment(self.course_a, '1000.00')
        self.refund(p, '200.00')
        before = InstructorPayout.objects.count()
        self.run_report('--month', '2026-12')
        self.assertEqual(InstructorPayout.objects.count(), before)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertEqual(PaymentEvent.objects.count(), 1)
        p.refresh_from_db()
        self.assertEqual(p.status, 'paid')

    def test_start_and_end_go_together(self):
        with self.assertRaises(CommandError):
            self.run_report('--start', '2026-12-01')

    def test_explicit_range_is_used(self):
        self.payment(self.course_a, '300.00',
                     issued=datetime(2026, 12, 20, 9, 0, tzinfo=dt_tz.utc))
        inside = self.run_report('--start', '2026-12-15', '--end', '2026-12-25')
        self.assertIn('300.00', [l for l in inside.splitlines() if l.startswith('pay-a')][0])
        outside = self.run_report('--start', '2026-12-01', '--end', '2026-12-10')
        self.assertNotIn('300.00', outside)

    def test_bad_month_is_a_command_error(self):
        with self.assertRaises(CommandError):
            self.run_report('--month', 'December')
