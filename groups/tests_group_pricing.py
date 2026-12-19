from decimal import Decimal
from importlib import import_module

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import TestCase

# ASSUMPTION: model names and required fields; adjust to the real ones.
from groups.models import (
    CurriculumCategory, GroupCapacityPlan, GroupMembership, TeacherGroup,
)

User = get_user_model()


class GroupPricingTests(TestCase):
    def setUp(self):

        self.teacher = User.objects.create_user(username='gp_teacher', password='pass12345')

    def _category(self):
        return CurriculumCategory.objects.create(
            country='EG', stage='secondary',
            grade='g%d' % CurriculumCategory.objects.count(),
        )

    def _group(self, **extra):
        extra.setdefault('category', self._category())
        return TeacherGroup.objects.create(teacher=self.teacher, name='G', **extra)

    def _plan(self, max_students=20, monthly_price=Decimal('100.00')):
        # ASSUMPTION: GroupCapacityPlan needs only these fields (add `name` etc. if required).
        return GroupCapacityPlan.objects.create(
            max_students=max_students, monthly_price=monthly_price
        )

    def _add_members(self, group, count):
        # ASSUMPTION: GroupMembership(group, student) backs `group.memberships`.
        for i in range(count):
            student = User.objects.create_user(

                username='gp_student_{}_{}'.format(group.pk, i), password='pass12345'
            )
            GroupMembership.objects.create(group=group, student=student)

    def test_own_values_work_without_a_plan(self):
        group = self._group(monthly_price=Decimal('300.00'), max_students=40)
        self._add_members(group, 5)
        self.assertEqual(group.seats_available, 35)
        self.assertEqual(group.monthly_price_effective, Decimal('300.00'))

    def test_plan_is_the_fallback(self):
        group = self._group(current_plan=self._plan(max_students=20))
        self._add_members(group, 4)
        self.assertEqual(group.seats_available, 16)
        self.assertEqual(group.monthly_price_effective, Decimal('100.00'))


    def test_group_values_win_over_the_plan(self):
        group = self._group(
            current_plan=self._plan(max_students=20),
            monthly_price=Decimal('250.00'),
            max_students=30,
        )
        self.assertEqual(group.seats_available, 30)
        self.assertEqual(group.monthly_price_effective, Decimal('250.00'))

    def test_no_plan_and_no_values_gives_zero(self):
        group = self._group()
        self.assertEqual(group.seats_available, 0)
        self.assertEqual(group.monthly_price_effective, Decimal('0'))

    def test_seats_never_negative(self):
        group = self._group(max_students=2)

        self._add_members(group, 5)
        self.assertEqual(group.seats_available, 0)

    def test_migration_backfill_copies_plan_values(self):
        migration = import_module('groups.migrations.0018_teachergroup_pricing')
        plan = self._plan(max_students=25, monthly_price=Decimal('180.00'))
        with_plan = self._group(current_plan=plan)
        without_plan = self._group()

        migration.backfill_group_values(django_apps, None)

        with_plan.refresh_from_db()
        without_plan.refresh_from_db()
        self.assertEqual(with_plan.monthly_price, Decimal('180.00'))
        self.assertEqual(with_plan.max_students, 25)
        self.assertIsNone(without_plan.monthly_price)

        self.assertIsNone(without_plan.max_students)
