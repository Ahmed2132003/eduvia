"""R11: the online payment has to activate the group, not just the subscription."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from groups.models import (
    CurriculumCategory, GroupCapacityPlan, GroupSubscription, GroupUpgrade,
    PaymentProof, TeacherGroup,
)
from payments.models import Payment
from payments.views import _fulfill_group_subscription

User = get_user_model()


class GroupFulfilmentBase(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(
            username='group_teacher', email='teacher@example.com',
            password='pass12345', role='instructor',
        )
        self.category = CurriculumCategory.objects.create(
            country='EG', stage='secondary', grade='third',
        )
        self.small = GroupCapacityPlan.objects.create(max_students=20, monthly_price=100)
        self.big = GroupCapacityPlan.objects.create(max_students=50, monthly_price=200)
        self.group = TeacherGroup.objects.create(
            teacher=self.teacher, category=self.category, name='G', is_active=False,
        )

    def pending_subscription(self, plan, amount='100.00'):
        subscription = GroupSubscription.objects.create(
            group=self.group, plan=plan, status='pending_payment', amount_paid=amount,
        )
        payment = Payment.objects.create(
            user=self.teacher, amount=amount,
            purpose=Payment.Purpose.GROUP_SUBSCRIPTION,
            object_id=str(subscription.id),
        )
        return subscription, payment


class GroupFulfilmentTests(GroupFulfilmentBase):
    def test_payment_activates_the_group_and_sets_the_plan(self):
        subscription, payment = self.pending_subscription(self.small)

        self.assertTrue(_fulfill_group_subscription(payment))

        subscription.refresh_from_db()
        self.group.refresh_from_db()
        payment.refresh_from_db()

        self.assertEqual(subscription.status, 'active')
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertTrue(self.group.is_active)
        self.assertEqual(self.group.current_plan_id, self.small.id)
        self.assertTrue(PaymentProof.objects.filter(subscription=subscription).exists())
        days = (subscription.end_date - subscription.start_date).days
        self.assertGreaterEqual(days, 29)

    def test_upgrade_keep_end_date_carries_the_old_end_date_and_closes_it(self):
        old_end = timezone.now() + timedelta(days=10)
        old = GroupSubscription.objects.create(
            group=self.group, plan=self.small, status='active',
            start_date=timezone.now() - timedelta(days=20), end_date=old_end,
        )
        self.group.current_plan = self.small
        self.group.is_active = True
        self.group.save(update_fields=['current_plan', 'is_active'])

        subscription, payment = self.pending_subscription(self.big, amount='50.00')
        GroupUpgrade.objects.create(
            group=self.group, old_plan=self.small, new_plan=self.big,
            upgrade_mode='keep_end_date', price_difference='50.00',
            subscription=subscription,
        )

        self.assertTrue(_fulfill_group_subscription(payment))

        subscription.refresh_from_db()
        old.refresh_from_db()
        self.group.refresh_from_db()

        self.assertEqual(subscription.status, 'active')
        self.assertEqual(subscription.end_date, old_end)
        self.assertEqual(old.status, 'expired')
        self.assertEqual(self.group.current_plan_id, self.big.id)
        self.assertEqual(
            self.group.subscriptions.filter(status='active').count(), 1,
        )

    def test_upgrade_reset_cycle_starts_a_fresh_window(self):
        old = GroupSubscription.objects.create(
            group=self.group, plan=self.small, status='active',
            start_date=timezone.now() - timedelta(days=20),
            end_date=timezone.now() + timedelta(days=10),
        )
        subscription, payment = self.pending_subscription(self.big, amount='50.00')
        GroupUpgrade.objects.create(
            group=self.group, old_plan=self.small, new_plan=self.big,
            upgrade_mode='reset_cycle', price_difference='50.00',
            subscription=subscription,
        )

        self.assertTrue(_fulfill_group_subscription(payment))

        subscription.refresh_from_db()
        old.refresh_from_db()
        self.assertGreater(subscription.end_date, old.end_date)
        self.assertEqual(old.status, 'expired')
