"""E39 — اشتراك الجروب: الاشتراك النشط بيفتح، والمنتهي بيقفل، والوظيفة هي اللي بتقفل.

الاختبار بيتأكد من النتيجة اللي الطالب بيشوفها (يفتح صفحة الجروب ولا لأ)، مش من
فلاج على الموديل.
"""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tests.factories import (make_group, make_membership, make_plan, make_student,
                             make_subscription)


class GroupSubscriptionTests(TestCase):
    def setUp(self):
        self.student = make_student()
        self.group = make_group()
        make_membership(self.student, self.group)

    def _open_group(self):
        self.client.force_login(self.student)
        return self.client.get(reverse('groups:group_detail', args=[self.group.id]))

    def test_an_active_subscription_lets_a_member_in(self):
        make_subscription(self.group, status='active', end_date='future')
        response = self._open_group()
        self.assertEqual(response.status_code, 200)

    def test_an_expired_subscription_blocks_a_member(self):
        make_subscription(self.group, status='active', end_date='past')
        response = self._open_group()
        self.assertEqual(response.status_code, 302, 'an expired subscription must send the member away')

    def test_no_subscription_at_all_blocks_a_member(self):
        self.assertEqual(self._open_group().status_code, 302)

    def test_the_access_function_and_the_page_agree(self):
        from groups.access import is_group_content_accessible
        cases = [
            ('active', 'future', True),
            ('active', 'past', False),
            ('expired', 'future', False),
            ('active', 'none', True),
        ]
        for status, end, expected in cases:
            self.group.subscriptions.all().delete()
            make_subscription(self.group, status=status, end_date=end)
            self.group.refresh_from_db()
            self.assertEqual(is_group_content_accessible(self.group), expected,
                             '%s / %s' % (status, end))
            allowed = self._open_group().status_code == 200
            self.assertEqual(allowed, expected, 'the page and the function disagree for %s / %s' % (status, end))

    def test_a_non_member_is_refused_even_with_an_active_subscription(self):
        outsider = make_student()
        make_subscription(self.group, status='active', end_date='future')
        self.client.force_login(outsider)
        response = self.client.get(reverse('groups:group_detail', args=[self.group.id]))
        self.assertEqual(response.status_code, 403)

    def test_the_expiry_task_freezes_a_finished_subscription(self):
        """بنادي المهمة نفسها بدل ما نستنى الجدولة."""
        subscription = make_subscription(self.group, status='active', end_date='future')
        # بنحرّك التاريخ لورا بدل ما ننتظر
        type(subscription).objects.filter(pk=subscription.pk).update(
            end_date=timezone.now() - timedelta(minutes=1))
        from groups.tasks import freeze_expired_group_subscriptions
        frozen = freeze_expired_group_subscriptions()
        self.assertEqual(frozen, 1, 'the task must find exactly one finished subscription')
        subscription.refresh_from_db()
        self.group.refresh_from_db()
        self.assertEqual(subscription.status, 'expired')
        self.assertFalse(self.group.is_active, 'the display flag must follow the task')
        from groups.access import is_group_content_accessible
        self.assertFalse(is_group_content_accessible(self.group),
                         'after the task runs, the group must be closed')
        # والطالب بيتقفل عنه فعلًا
        self.assertEqual(self._open_group().status_code, 302)
