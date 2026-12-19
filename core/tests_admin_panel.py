# core/tests_admin_panel.py
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

# ASSUMPTION: model locations and required fields; adjust to the real ones.
from groups.models import CurriculumCategory
from groups.models import GroupCapacityPlan, GroupSubscription, TeacherGroup

User = get_user_model()


class AdminPanelTests(TestCase):

    def setUp(self):
        self.superuser = User.objects.create_superuser(
            username='panel_root', password='pass12345', email='root@example.test'
        )
        self.regular = User.objects.create_user(username='panel_user', password='pass12345')
        self.teacher = User.objects.create_user(username='panel_teacher', password='pass12345')

        self.category = CurriculumCategory.objects.create(country='EG', stage='secondary', grade='third')
        self.other_category = CurriculumCategory.objects.create(country='EG', stage='secondary', grade='first')
        self.plan = GroupCapacityPlan.objects.create(
            max_students=20, monthly_price=Decimal('100.00')
        )
        self.group = TeacherGroup.objects.create(
            teacher=self.teacher, category=self.category, current_plan=self.plan, name='G1'
        )


    def _urls(self):
        return [
            reverse('admin_panel:group_list'),
            reverse('admin_panel:group_edit', args=[self.group.id]),
            reverse('admin_panel:subscription_list'),
        ]

    def _edit_url(self):
        return reverse('admin_panel:group_edit', args=[self.group.id])

    def test_anonymous_and_regular_users_are_redirected(self):
        for url in self._urls():
            with self.subTest(url=url, who='anonymous'):
                self.assertEqual(self.client.get(url).status_code, 302)

        self.client.login(username='panel_user', password='pass12345')

        for url in self._urls():
            with self.subTest(url=url, who='regular'):
                self.assertEqual(self.client.get(url).status_code, 302)

    def test_regular_user_cannot_post_an_edit(self):
        self.client.login(username='panel_user', password='pass12345')
        response = self.client.post(self._edit_url(), {'monthly_price': '1', 'max_students': '1'})
        self.assertEqual(response.status_code, 302)
        self.group.refresh_from_db()
        self.assertIsNone(self.group.monthly_price)

    def test_superuser_gets_200_everywhere(self):
        self.client.login(username='panel_root', password='pass12345')
        for url in self._urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)


    def test_edit_updates_group_and_list_shows_new_values(self):
        self.client.login(username='panel_root', password='pass12345')
        response = self.client.post(
            self._edit_url(), {'monthly_price': '300.00', 'max_students': '40'}
        )
        self.assertRedirects(response, reverse('admin_panel:group_list'))

        self.group.refresh_from_db()
        self.assertEqual(self.group.monthly_price, Decimal('300.00'))
        self.assertEqual(self.group.max_students, 40)

        listing = self.client.get(reverse('admin_panel:group_list'))
        row = [g for g in listing.context['page_obj'] if g.pk == self.group.pk][0]
        self.assertEqual(row.monthly_price_effective, Decimal('300.00'))
        self.assertEqual(row.capacity, 40)


    def test_blank_price_and_capacity_are_accepted_as_none(self):
        self.group.monthly_price = Decimal('250.00')
        self.group.max_students = 30
        self.group.save()

        self.client.login(username='panel_root', password='pass12345')
        response = self.client.post(self._edit_url(), {'monthly_price': '', 'max_students': ''})
        self.assertRedirects(response, reverse('admin_panel:group_list'))

        self.group.refresh_from_db()
        self.assertIsNone(self.group.monthly_price)
        self.assertIsNone(self.group.max_students)

    def test_invalid_capacity_is_refused_and_group_unchanged(self):
        self.client.login(username='panel_root', password='pass12345')

        for bad in ('0', 'abc'):
            with self.subTest(capacity=bad):
                response = self.client.post(
                    self._edit_url(), {'monthly_price': '50', 'max_students': bad}
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].errors)
                self.group.refresh_from_db()
                self.assertIsNone(self.group.monthly_price)
                self.assertIsNone(self.group.max_students)

    def test_negative_price_is_refused(self):
        self.client.login(username='panel_root', password='pass12345')
        response = self.client.post(self._edit_url(), {'monthly_price': '-5', 'max_students': '10'})
        self.assertEqual(response.status_code, 200)
        self.group.refresh_from_db()

        self.assertIsNone(self.group.monthly_price)

    def test_group_search_by_teacher_username(self):
        other_teacher = User.objects.create_user(username='someone_else', password='pass12345')
        TeacherGroup.objects.create(
            teacher=other_teacher, category=self.other_category, name='G2'
        )
        self.client.login(username='panel_root', password='pass12345')
        response = self.client.get(reverse('admin_panel:group_list'), {'q': 'panel_teacher'})
        teachers = {g.teacher.username for g in response.context['page_obj']}
        self.assertEqual(teachers, {'panel_teacher'})

    def test_subscription_list_filters_by_status(self):
        other_teacher = User.objects.create_user(username='sub_teacher', password='pass12345')
        other_group = TeacherGroup.objects.create(
            teacher=other_teacher, category=self.category, name='G3'

        )
        today = date.today()
        # ASSUMPTION: these are the only required GroupSubscription fields.
        active = GroupSubscription.objects.create(
            group=self.group, plan=self.plan, status='active',
            start_date=today, end_date=today + timedelta(days=30),
            amount_paid=Decimal('100.00'),
        )
        GroupSubscription.objects.create(
            group=other_group, plan=self.plan, status='expired',
            start_date=today - timedelta(days=60), end_date=today - timedelta(days=30),
            amount_paid=Decimal('100.00'),
        )

        self.client.login(username='panel_root', password='pass12345')
        response = self.client.get(reverse('admin_panel:subscription_list'), {'status': 'active'})

        self.assertEqual([s.pk for s in response.context['page_obj']], [active.pk])

        everything = self.client.get(reverse('admin_panel:subscription_list'))
        self.assertEqual(len(everything.context['page_obj']), 2)
