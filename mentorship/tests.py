from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.access import can_access, get_access_policy
from courses.models import Course, CourseEnrollment
from marketplace.models import Enrollment as ME

from .models import GroupRequest, MentorshipGroup

User = get_user_model()


class GroupRequestAuthzTests(TestCase):
    """A group admin may only act on requests addressed to their own group.

    Both admins are staff here so the access gate, which is fixed separately,
    does not mask the authorization result.
    """

    def setUp(self):
        self.owner = User.objects.create_user(username='mz-owner', password='x', is_staff=True)
        self.other = User.objects.create_user(username='mz-other', password='x', is_staff=True)
        self.asker = User.objects.create_user(username='mz-asker', password='x')
        self.mine = MentorshipGroup.objects.create(name='Mine', admin=self.owner, is_public=False)
        self.theirs = MentorshipGroup.objects.create(name='Theirs', admin=self.other, is_public=False)
        self.foreign_request = GroupRequest.objects.create(group=self.theirs, user=self.asker)
        self.client.force_login(self.owner)

    def post(self, action, request_id):
        return self.client.post(
            reverse('mentorship:manage_group_requests', args=[self.mine.id]),
            {'request_id': request_id, 'action': action},
        )

    def test_another_groups_request_cannot_be_accepted(self):
        response = self.post('accept', self.foreign_request.id)
        self.assertEqual(response.status_code, 404)
        self.foreign_request.refresh_from_db()
        self.assertEqual(self.foreign_request.status, 'pending')
        self.assertNotIn(self.asker, self.mine.members.all())
        self.assertNotIn(self.asker, self.theirs.members.all())

    def test_another_groups_request_cannot_be_rejected_either(self):
        response = self.post('reject', self.foreign_request.id)
        self.assertEqual(response.status_code, 404)
        self.foreign_request.refresh_from_db()
        self.assertEqual(self.foreign_request.status, 'pending')

    def test_an_own_groups_request_still_works(self):
        own = GroupRequest.objects.create(group=self.mine, user=self.asker)
        response = self.post('accept', own.id)
        self.assertEqual(response.status_code, 302)
        own.refresh_from_db()
        self.assertEqual(own.status, 'accepted')
        self.assertIn(self.asker, self.mine.members.all())

class MentorshipAccessTests(TestCase):
    """Paying students reach mentorship; everyone else is still told to subscribe."""

    def setUp(self):
        self.student = User.objects.create_user(username='mz-pay', password='x')
        self.course = Course.objects.create(
            title='Paid', description='d', instructor='someone', price=Decimal('100'))
        self.url = reverse('mentorship:find_mentor')

    def test_a_student_with_a_recent_enrolment_gets_in(self):
        CourseEnrollment.objects.create(user=self.student, course=self.course)
        CourseEnrollment.objects.filter(user=self.student).update(
            enrolled_at=timezone.now() - timedelta(days=5))
        self.assertTrue(can_access(self.student, 'mentorship'))
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_a_student_with_an_active_marketplace_enrolment_gets_in(self):
        ME.objects.create(student=self.student, course=self.course, source='admin', is_active=True)
        self.assertTrue(can_access(self.student, 'mentorship'))
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_a_student_with_no_enrolment_is_sent_home(self):
        self.assertFalse(can_access(self.student, 'mentorship'))
        self.client.force_login(self.student)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('home'))

    def test_mentorship_matches_the_other_surfaces_for_the_same_user(self):
        CourseEnrollment.objects.create(user=self.student, course=self.course)
        for feature in ('mentorship', 'performance_analysis', 'projects', 'skills_market', 'workshops'):
            self.assertTrue(can_access(self.student, feature), feature)

    def test_the_phantom_requirement_is_gone_from_the_policy(self):
        self.assertNotIn('profile_enrollment', get_access_policy()['features']['mentorship'])
