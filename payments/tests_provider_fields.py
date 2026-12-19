"""R13: provider-neutral columns on Payment, with the Paymob columns kept."""
from importlib import import_module

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import TestCase

from payments.models import Payment
from payments.refunds import RefundError, refund_payment

User = get_user_model()


class ProviderFieldTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='payer', password='pass12345', role='student',
        )

    def make_payment(self, **extra):
        fields = {
            'user': self.user,
            'amount': '100.00',
            'purpose': Payment.Purpose.COURSE,
            'object_id': '1',
            'status': Payment.Status.PAID,
        }
        fields.update(extra)
        return Payment.objects.create(**fields)

    def test_falls_back_to_the_paymob_transaction_id(self):
        payment = self.make_payment(paymob_transaction_id='PM-123')
        self.assertEqual(payment.provider_transaction_id, 'PM-123')

    def test_the_generic_value_wins(self):
        payment = self.make_payment(
            provider_txn_id='GEN-999', paymob_transaction_id='PM-123',
        )
        self.assertEqual(payment.provider_transaction_id, 'GEN-999')

    def test_backfill_fills_the_generic_columns(self):
        migration = import_module('payments.migrations.0004_payment_provider_fields')
        payment = self.make_payment(
            paymob_order_id='ORD-1', paymob_transaction_id='TXN-1',
        )
        self.assertEqual(payment.provider_order_id, '')
        self.assertEqual(payment.provider_txn_id, '')

        migration.backfill_provider_fields(django_apps, None)

        payment.refresh_from_db()
        self.assertEqual(payment.provider_order_id, 'ORD-1')
        self.assertEqual(payment.provider_txn_id, 'TXN-1')
        self.assertEqual(payment.paymob_order_id, 'ORD-1')
        self.assertEqual(payment.paymob_transaction_id, 'TXN-1')

    def test_refund_without_any_transaction_id_still_raises(self):
        payment = self.make_payment()
        with self.assertRaises(RefundError):
            refund_payment(payment, '10.00', 'test')
