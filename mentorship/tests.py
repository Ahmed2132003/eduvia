from django.test import TestCase

# Create your tests here.


from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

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
