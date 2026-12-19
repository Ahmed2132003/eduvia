# groups/tests_group_renewal.py
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from groups.models import (
    CurriculumCategory, GroupCapacityPlan, GroupSubscription, TeacherGroup,
)
from groups.views import _calculate_upgrade_price
from payments.views import _group_subscription_amount


User = get_user_model()


def _make_instructor(user):
    # E37: accounts.User.role is the single source of the instructor decision.
    user.role = 'instructor'
    user.save(update_fields=['role'])


class GroupRenewalTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(username='renew_teacher', password='pass12345')
        self.other = User.objects.create_user(username='renew_other', password='pass12345')
        _make_instructor(self.teacher)
        _make_instructor(self.other)


        self.category = CurriculumCategory.objects.create(
            country='EG', stage='secondary', grade='renew-1'
        )
        self.plan = GroupCapacityPlan.objects.create(
            max_students=20, monthly_price=Decimal('500.00')
        )
        self.group = TeacherGroup.objects.create(
            teacher=self.teacher,
            category=self.category,
            current_plan=self.plan,
            monthly_price=Decimal('600.00'),
            name='Renewal group',
        )

    def _subscription(self, status, **extra):
        now = timezone.now()
        defaults = {

            'group': self.group,
            'plan': self.plan,
            'status': status,
            'start_date': now - timedelta(days=60),
            'end_date': now - timedelta(days=30),
            'amount_paid': Decimal('600.00'),
        }
        defaults.update(extra)
        return GroupSubscription.objects.create(**defaults)

    def _renew_url(self):
        return reverse('groups:renew_group', args=[self.group.id])

    def _dashboard_url(self):
        return reverse('groups:teacher_dashboard')


    # --- renewal ---------------------------------------------------------
    def test_expired_group_can_renew(self):
        self._subscription('expired')
        self.client.login(username='renew_teacher', password='pass12345')

        response = self.client.get(self._renew_url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['amount'], self.group.monthly_price_effective)

        before = GroupSubscription.objects.filter(group=self.group).count()
        response = self.client.post(self._renew_url())

        pending = GroupSubscription.objects.filter(group=self.group, status='pending_payment')
        self.assertEqual(pending.count(), 1)
        self.assertEqual(GroupSubscription.objects.filter(group=self.group).count(), before + 1)
        new = pending.get()

        self.assertEqual(new.amount_paid, self.group.monthly_price_effective)
        self.assertEqual(new.plan_id, self.plan.id)
        self.assertRedirects(
            response,
            reverse('groups:submit_payment_proof', kwargs={'subscription_id': new.id}),
            fetch_redirect_response=False,
        )

    def test_active_group_cannot_renew(self):
        now = timezone.now()
        self._subscription(
            'active', start_date=now - timedelta(days=5), end_date=now + timedelta(days=25)
        )
        self.client.login(username='renew_teacher', password='pass12345')
        before = GroupSubscription.objects.filter(group=self.group).count()


        for method in (self.client.get, self.client.post):
            with self.subTest(method=method.__name__):
                response = method(self._renew_url())
                self.assertRedirects(response, self._dashboard_url(), fetch_redirect_response=False)

        self.assertEqual(GroupSubscription.objects.filter(group=self.group).count(), before)

    def test_other_teacher_is_refused(self):
        self._subscription('expired')
        self.client.login(username='renew_other', password='pass12345')
        before = GroupSubscription.objects.filter(group=self.group).count()

        self.assertEqual(self.client.get(self._renew_url()).status_code, 403)
        self.assertEqual(self.client.post(self._renew_url()).status_code, 403)
        self.assertEqual(GroupSubscription.objects.filter(group=self.group).count(), before)


    def test_existing_pending_subscription_is_reused(self):
        self._subscription('expired')
        pending = self._subscription(
            'pending_payment', start_date=None, end_date=None, amount_paid=Decimal('600.00')
        )
        self.client.login(username='renew_teacher', password='pass12345')
        proof_url = reverse('groups:submit_payment_proof', kwargs={'subscription_id': pending.id})

        for method in (self.client.get, self.client.post):
            with self.subTest(method=method.__name__):
                response = method(self._renew_url())
                self.assertRedirects(response, proof_url, fetch_redirect_response=False)

        self.assertEqual(
            GroupSubscription.objects.filter(group=self.group, status='pending_payment').count(), 1
        )


    # --- proration -------------------------------------------------------
    @patch('groups.views._remaining_days', return_value=Decimal('15'))
    def test_keep_end_date_prorates_on_group_price(self, _mock_days):
        target = GroupCapacityPlan.objects.create(
            max_students=40, monthly_price=Decimal('900.00')
        )
        price = _calculate_upgrade_price(
            self.group.monthly_price_effective, target, 'keep_end_date', None
        )
        self.assertEqual(price, Decimal('150.00'))

    @patch('groups.views._remaining_days', return_value=Decimal('15'))
    def test_reset_cycle_charges_the_new_plan(self, _mock_days):
        target = GroupCapacityPlan.objects.create(
            max_students=40, monthly_price=Decimal('900.00')

        )
        price = _calculate_upgrade_price(
            self.group.monthly_price_effective, target, 'reset_cycle', None
        )
        self.assertEqual(price, Decimal('900.00'))

    @patch('groups.views._remaining_days', return_value=Decimal('15'))
    def test_plan_only_group_still_prorates_on_plan_price(self, _mock_days):
        plan_only = GroupCapacityPlan.objects.create(
            max_students=20, monthly_price=Decimal('450.00')
        )
        group = TeacherGroup.objects.create(
            teacher=self.teacher,
            category=CurriculumCategory.objects.create(
                country='EG', stage='secondary', grade='renew-2'
            ),
            current_plan=plan_only,
            name='Plan only',

        )
        self.assertIsNone(group.monthly_price)
        target = GroupCapacityPlan.objects.create(
            max_students=40, monthly_price=Decimal('750.00')
        )
        price = _calculate_upgrade_price(
            group.monthly_price_effective, target, 'keep_end_date', None
        )
        self.assertEqual(price, Decimal('150.00'))

    # --- payments/views.py amount ---------------------------------------
    def test_pending_upgrade_amount_uses_group_price(self):
        now = timezone.now()
        self._subscription(
            'active', start_date=now - timedelta(days=15), end_date=now + timedelta(days=15)
        )

        target = GroupCapacityPlan.objects.create(
            max_students=40, monthly_price=Decimal('900.00')
        )
        pending = GroupSubscription.objects.create(
            group=self.group, plan=target, status='pending_payment'
        )
        # Group pays 600 today (plan list price is 500), target plan is 900.
        self.assertEqual(_group_subscription_amount(pending), Decimal('300.00'))

    def test_renewal_amount_is_the_group_price(self):
        self._subscription('expired')
        pending = GroupSubscription.objects.create(
            group=self.group, plan=self.plan, status='pending_payment'
        )
        self.assertEqual(_group_subscription_amount(pending), Decimal('600.00'))
