"""E43B tests: real models, synthetic fixtures, no Paymob network."""
import copy
from decimal import Decimal
from unittest import mock

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection
from django.test import TestCase, override_settings
from django.urls import reverse

from courses.models import Course
from marketplace.models import Enrollment, InstructorWallet, WalletTransaction
from payments import credit, views
from payments.invoices import Invoice
from payments.models import Payment, PaymentEvent
from payments.tests import SECRET, _callback_params

EVENT = 'instructor_credit_failed'


class CreditBase(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.teacher = users.create_user(username='cr-teacher', role='instructor')
        self.other = users.create_user(username='cr-other', role='instructor')
        self.student = users.create_user(username='cr-student', role='student')

    def course(self, **kw):
        data = dict(title='Paid course', description='d', instructor=self.teacher.username,
                    price=Decimal('100.00'))
        data.update(kw)
        return Course.objects.create(**data)

    def payment(self, course, amount='100.00', txid='555'):
        return Payment.objects.create(
            user=self.student, amount=Decimal(amount), purpose=Payment.Purpose.COURSE,
            object_id=str(course.pk), status=Payment.Status.PENDING,
            paymob_transaction_id=txid)

    def ledger(self):
        return WalletTransaction.objects.all()

    def failures(self):
        return PaymentEvent.objects.filter(event_type=EVENT)


class FulfillmentTests(CreditBase):
    def test_success_writes_one_exact_earning_and_leaves_balance_alone(self):
        course = self.course()
        payment = self.payment(course)
        self.assertTrue(views.fulfill_payment(payment))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertTrue(Enrollment.objects.get(student=self.student, course=course).is_active)
        self.assertTrue(Invoice.objects.filter(payment=payment).exists())
        row = self.ledger().get()
        self.assertEqual(row.amount, Decimal('100.00'))
        self.assertEqual(row.tx_type, WalletTransaction.TxType.EARNING)
        self.assertEqual(row.reference, '555')
        self.assertEqual(row.wallet.instructor, self.teacher)
        self.assertEqual(row.wallet.balance, Decimal('0.00'))
        self.assertFalse(self.failures().exists())

    def test_breaking_writer_keeps_receipt_enrollment_invoice_and_shows_failure(self):
        course = self.course()
        payment = self.payment(course)

        def partial_then_break(wallet, amount, reference):
            credit.WalletTransaction.objects.create(
                wallet=wallet, tx_type='earning', amount=amount, reference=reference)
            raise IntegrityError('secret-detail-42')

        with mock.patch('payments.credit._insert_entry', side_effect=partial_then_break):
            self.assertTrue(views.fulfill_payment(payment))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertTrue(Enrollment.objects.get(student=self.student, course=course).is_active)
        self.assertTrue(Invoice.objects.filter(payment=payment).exists())
        self.assertEqual(self.ledger().count(), 0)               # partial write rolled back
        event = self.failures().get()
        self.assertEqual((event.payment_id, event.error, event.processed, event.payload),
                         (payment.pk, 'IntegrityError', False, {}))
        self.assertNotIn('secret', event.error)

    def test_failure_record_never_stores_the_raw_message(self):
        payment = self.payment(self.course())
        with mock.patch('payments.credit.credit_instructor', side_effect=RuntimeError('token=abc')):
            views.fulfill_payment(payment)
        self.assertEqual(self.failures().get().error, 'RuntimeError')

    def test_a_failed_event_write_does_not_break_fulfillment(self):
        payment = self.payment(self.course())
        with mock.patch('payments.credit.credit_instructor', side_effect=RuntimeError('x')), \
                mock.patch.object(PaymentEvent.objects, 'create', side_effect=IntegrityError('db')):
            self.assertTrue(views.fulfill_payment(payment))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertTrue(Invoice.objects.filter(payment=payment).exists())

    def test_duplicate_delivery_neither_retries_a_failed_credit_nor_duplicates_a_good_one(self):
        failed = self.payment(self.course(), txid='601')
        with mock.patch('payments.credit.credit_instructor', side_effect=RuntimeError('x')):
            views.fulfill_payment(failed)
        views.fulfill_payment(failed)                       # already paid now: no retry
        self.assertEqual(self.ledger().count(), 0)
        self.assertEqual(self.failures().count(), 1)

        good = self.payment(self.course(title='Second'), txid='602')
        views.fulfill_payment(good)
        views.fulfill_payment(good)
        self.assertEqual(self.ledger().filter(reference='602').count(), 1)



@override_settings(PAYMOB_HMAC_SECRET=SECRET)
class CallbackLedgerTests(CreditBase):
    def test_valid_synthetic_callback_uses_the_real_writer_and_fulfills_once(self):
        course = self.course()
        payment = self.payment(course)
        payment.paymob_order_id = '4567'
        payment.save(update_fields=['paymob_order_id'])
        callback = reverse('payments:course_payment_callback')
        params = _callback_params(payment.paymob_order_id, 10000)
        for _ in range(2):
            self.assertEqual(self.client.get(callback, params).status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertTrue(Enrollment.objects.get(student=self.student, course=course).is_active)
        self.assertTrue(Invoice.objects.filter(payment=payment).exists())
        self.assertEqual(self.ledger().get().wallet.instructor, self.teacher)
        self.assertEqual(self.ledger().get().amount, payment.amount)
        self.assertFalse(self.failures().exists())


class PayeeTests(CreditBase):
    def run_case(self, course):
        payment = self.payment(course)
        views.fulfill_payment(payment)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)       # receipt always survives
        self.assertTrue(Enrollment.objects.filter(student=self.student, course=course).exists())
        return payment

    def test_disagreeing_fk_and_legacy_owner_skips_and_reports(self):
        payment = self.run_case(self.course(instructor_user=self.other))   # legacy = cr-teacher
        self.assertEqual(self.ledger().count(), 0)
        self.assertEqual(self.failures().get().error, 'payee_ambiguous')
        self.assertFalse(InstructorWallet.objects.exists())

    def test_fk_with_non_username_legacy_text_is_treated_as_disagreement(self):
        self.run_case(self.course(instructor_user=self.teacher, instructor='Display Name'))
        self.assertEqual(self.failures().get().error, 'payee_ambiguous')

    def test_fk_only_and_matching_fk_and_legacy_and_legacy_only_all_pay_the_right_wallet(self):
        for index, kw in enumerate((
            {'instructor_user': self.teacher, 'instructor': ''},
            {'instructor_user': self.teacher},
            {},
        )):
            course = self.course(title='C%d' % index, **kw)
            payment = self.payment(course, txid='70%d' % index)
            views.fulfill_payment(payment)
            self.assertEqual(self.ledger().get(reference='70%d' % index).wallet.instructor, self.teacher)
        self.assertFalse(self.failures().exists())

    def test_noninstructor_inactive_and_missing_payees_fail_only_the_ledger(self):
        inactive = get_user_model().objects.create_user(
            username='cr-inactive', role='instructor')
        get_user_model().objects.filter(pk=inactive.pk).update(is_active=False)
        cases = {
            'payee_not_instructor': self.course(instructor_user=self.student, instructor=''),
            'payee_inactive': self.course(instructor_user=inactive, instructor=''),
            'payee_missing': self.course(instructor='nobody-by-this-name'),
        }
        for code, course in cases.items():
            with self.subTest(code=code):
                PaymentEvent.objects.all().delete()
                self.run_case(course)
                self.assertEqual(self.failures().get().error, code)
        self.assertEqual(self.ledger().count(), 0)


class WriterTests(CreditBase):
    def test_negative_refund_entry_is_signed_exact_and_visible_to_the_refund_tracker(self):
        course = self.course()
        reversal = copy.copy(self.payment(course))
        reversal.amount = Decimal('-40.00')
        writes = []

        def track(execute, sql, params, many, context):
            if sql.lstrip().upper().startswith(('INSERT', 'UPDATE')):
                writes.append(sql)
            return execute(sql, params, many, context)

        with connection.execute_wrapper(track):
            views._credit_instructor(reversal, course, 'refund-9')
        self.assertTrue(writes)                               # fresh refund: a real write
        row = self.ledger().get()
        self.assertEqual((row.amount, row.tx_type, row.reference),
                         (Decimal('-40.00'), 'earning', 'refund-9'))
        self.assertEqual(row.wallet.balance, Decimal('0.00'))

        writes.clear()
        with connection.execute_wrapper(track):
            self.assertFalse(views._credit_instructor(reversal, course, 'refund-9'))
        # A replay writes nothing. refunds.py reads "no write" as a failure and
        # records it on the refund event; that existing behaviour is unchanged.
        self.assertEqual(writes, [])
        self.assertEqual(self.ledger().count(), 1)

    def test_matching_replay_is_a_no_op_with_one_row(self):
        course = self.course()
        payment = self.payment(course)
        self.assertTrue(credit.credit_instructor(payment, course, '555'))
        self.assertFalse(credit.credit_instructor(payment, course, '555'))
        self.assertEqual(self.ledger().count(), 1)

    def test_same_reference_with_a_different_amount_fails_closed(self):
        course = self.course()
        credit.credit_instructor(self.payment(course), course, '555')
        other = self.payment(course, amount='75.00', txid='555')
        with self.assertRaises(credit.InstructorCreditError) as ctx:
            credit.credit_instructor(other, course, '555')
        self.assertEqual(ctx.exception.code, 'reference_conflict')
        self.assertEqual(self.ledger().count(), 1)
        self.assertEqual(self.ledger().get().amount, Decimal('100.00'))

    def test_same_reference_in_a_different_wallet_is_independent(self):
        first, second = self.course(), self.course(title='B', instructor=self.other.username)
        payment = self.payment(first)
        credit.credit_instructor(payment, first, '555')
        credit.credit_instructor(payment, second, '555')
        self.assertEqual(self.ledger().count(), 2)

    def test_bad_references_are_refused_before_any_write(self):
        course = self.course()
        payment = self.payment(course)
        for bad in ('', '   ', None, 'x' * 129):
            with self.subTest(ref=str(bad)[:10]), self.assertRaises(credit.InstructorCreditError) as ctx:
                credit.credit_instructor(payment, course, bad)
            self.assertEqual(ctx.exception.code, 'bad_reference')
        self.assertEqual(self.ledger().count(), 0)
        self.assertFalse(InstructorWallet.objects.exists())
        credit.credit_instructor(payment, course, 'x' * 128)    # the maximum is allowed
        self.assertEqual(self.ledger().count(), 1)


class AdminVisibilityTests(TestCase):
    def test_payment_events_are_visible_read_only_and_hide_the_payload(self):
        model_admin = admin.site._registry[PaymentEvent]
        self.assertFalse(model_admin.has_add_permission(None))
        self.assertFalse(model_admin.has_change_permission(None))
        self.assertFalse(model_admin.has_delete_permission(None))
        self.assertIn('payload', model_admin.exclude)
        self.assertIn('event_type', model_admin.list_filter)
