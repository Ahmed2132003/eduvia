from django.test import TestCase

# Create your tests here.


# ── E13: دفع اشتراك الجروب أونلاين ──
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from groups.models import GroupCapacityPlan, GroupSubscription, PaymentProof, TeacherGroup
from payments.models import Payment


class GroupOnlinePaymentTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.teacher = User.objects.create_user(username='e13_teacher', password='pass12345')
        category_model = TeacherGroup._meta.get_field('category').related_model
        self.category = category_model.objects.create(
            country='EG', stage='secondary', grade='grade-3',
        )
        self.plan = GroupCapacityPlan.objects.create(
            max_students=30, monthly_price=Decimal('200.00'),
        )
        self.group = TeacherGroup.objects.create(
            teacher=self.teacher, category=self.category, current_plan=self.plan,
        )
        self.subscription = GroupSubscription.objects.create(
            group=self.group, plan=self.plan, status='pending_payment',
        )
        self.client.login(username='e13_teacher', password='pass12345')

    def _start_payment(self):
        with patch('payments.views.paymob.create_order', return_value=555), \
             patch('payments.views.paymob.create_payment_key', return_value='tok'):

            return self.client.get(
                reverse('payments:start_group_payment', args=[self.subscription.id])
            )

    def _callback(self, success):
        values = {
            'order.id': '555',
            'id': '9001',
            'success': 'true' if success else 'false',
            'pending': 'false',
            'amount_cents': '20000',
        }
        with patch('payments.views._build_getter', return_value=(lambda key: values.get(key), {})), \
             patch('payments.views._hmac_is_valid', return_value=True):
            return self.client.post(reverse('payments:course_payment_callback') + '?hmac=x')

    def test_start_creates_group_payment_with_plan_price(self):
        response = self._start_payment()
        self.assertEqual(response.status_code, 200)
        payment = Payment.objects.get(object_id=str(self.subscription.id))
        self.assertEqual(payment.purpose, Payment.Purpose.GROUP_SUBSCRIPTION)
        self.assertEqual(payment.amount, Decimal('200.00'))
        self.assertEqual(payment.paymob_order_id, '555')

    def test_successful_payment_activates_subscription(self):
        self._start_payment()
        response = self._callback(success=True)
        self.assertEqual(response.status_code, 200)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, 'active')
        self.assertEqual(self.subscription.amount_paid, Decimal('200.00'))
        duration = getattr(self.plan, 'duration_days', None) or 30

        self.assertEqual(
            self.subscription.end_date - self.subscription.start_date,
            timedelta(days=duration),
        )
        self.assertEqual(PaymentProof.objects.filter(subscription=self.subscription).count(), 1)
        payment = Payment.objects.get(object_id=str(self.subscription.id))
        self.assertEqual(payment.status, Payment.Status.PAID)

    def test_failed_payment_keeps_subscription_pending(self):
        self._start_payment()
        self._callback(success=False)
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, 'pending_payment')
        self.assertIsNone(self.subscription.end_date)
        self.assertFalse(PaymentProof.objects.filter(subscription=self.subscription).exists())
        payment = Payment.objects.get(object_id=str(self.subscription.id))
        self.assertEqual(payment.status, Payment.Status.FAILED)

    def test_manual_receipt_upload_still_works(self):
        proof = PaymentProof.objects.create(
            subscription=self.subscription,
            receipt_image=SimpleUploadedFile('r.jpg', b'fake', content_type='image/jpeg'),
            transaction_reference='BANK-1',
        )
        self.subscription.refresh_from_db()
        self.assertEqual(self.subscription.status, 'pending_payment')
        self.assertEqual(proof.subscription_id, self.subscription.id)
