from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile
from courses.models import UserProfile
from projects.models import GraduationProject
from projects.views import _gp_slug

User = get_user_model()
PASSWORD = 'pass12345'


def local_str(delta):
    """A datetime-local string for now + delta."""
    return (timezone.now() + delta).strftime('%Y-%m-%dT%H:%M')


def detail_url(project):
    return reverse('projects:graduation_team_detail', kwargs={
        'project_id': project.pk,
        'project_title': _gp_slug(project),
    })


def presentation_url(project):
    return reverse('projects:graduation_record_presentation', kwargs={
        'project_id': project.pk,

        'project_title': _gp_slug(project),
    })


class GraduationProjectTests(TestCase):
    def setUp(self):
        patcher = patch('projects.views.can_access', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.s1 = self.make_user('student1', 'student')
        self.s2 = self.make_user('student2', 'student')
        self.s3 = self.make_user('student3', 'student')
        self.s4 = self.make_user('student4', 'student')
        self.s5 = self.make_user('student5', 'student')
        self.s6 = self.make_user('student6', 'student')
        self.outsider = self.make_user('outsider', 'student')
        self.mentor = self.make_user('mentor1', 'instructor')

    def make_user(self, username, role):
        user = User.objects.create_user(username=username, password=PASSWORD, role=role)
        UserProfile.objects.update_or_create(user=user, defaults={'role': role})
        Profile.objects.get_or_create(user=user, defaults={'full_name': username})
        return user

    def make_team(self, members, title='Alpha Team', mentor=None):
        project = GraduationProject.objects.create(
            title=title,
            created_by=members[0],
            mentor=mentor,
            deadline=timezone.now() + timedelta(days=10),
        )

        project.members.set(members)
        return project

    def create_payload(self, **overrides):
        data = {
            'title': 'Smart Library',
            'description': 'A graduation project',
            'mentor_id': '',
            'deadline': local_str(timedelta(days=10)),
            'members': 'student2,student3',
        }
        data.update(overrides)
        return data

    # -- creation -----------------------------------------------------------

    def test_team_with_too_few_members_is_refused(self):
        self.client.force_login(self.s1)
        response = self.client.post(
            reverse('projects:graduation_team_create'),
            self.create_payload(members='student2'),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(GraduationProject.objects.count(), 0)

    def test_team_with_too_many_members_is_refused(self):
        self.client.force_login(self.s1)
        response = self.client.post(
            reverse('projects:graduation_team_create'),
            self.create_payload(members='student2,student3,student4,student5,student6'),
        )
        self.assertEqual(response.status_code, 200)

        self.assertEqual(GraduationProject.objects.count(), 0)

    def test_valid_team_is_created(self):
        self.client.force_login(self.s1)
        response = self.client.post(
            reverse('projects:graduation_team_create'),
            self.create_payload(),
        )
        self.assertEqual(GraduationProject.objects.count(), 1)
        project = GraduationProject.objects.get()
        self.assertEqual(project.status, 'forming')
        self.assertEqual(project.created_by, self.s1)
        self.assertEqual(project.team_size, 3)
        self.assertIn(self.s1, project.members.all())
        self.assertRedirects(response, detail_url(project), fetch_redirect_response=False)

    def test_deadline_in_the_past_is_refused(self):
        self.client.force_login(self.s1)
        response = self.client.post(
            reverse('projects:graduation_team_create'),
            self.create_payload(deadline=local_str(timedelta(days=-2))),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(GraduationProject.objects.count(), 0)

    def test_mentor_who_is_not_an_instructor_is_refused(self):
        self.client.force_login(self.s1)
        response = self.client.post(
            reverse('projects:graduation_team_create'),
            self.create_payload(mentor_id=str(self.s4.pk)),
        )
        self.assertEqual(response.status_code, 200)

        self.assertEqual(GraduationProject.objects.count(), 0)

    # -- visibility ---------------------------------------------------------

    def test_list_shows_team_to_member_and_hides_it_from_unrelated_student(self):
        self.make_team([self.s1, self.s2, self.s3], title='Alpha Team')

        self.client.force_login(self.s2)
        response = self.client.get(reverse('projects:graduation_team_list'))
        self.assertContains(response, 'Alpha Team')

        self.client.force_login(self.outsider)
        response = self.client.get(reverse('projects:graduation_team_list'))
        self.assertNotContains(response, 'Alpha Team')

    def test_unrelated_student_cannot_open_detail(self):
        project = self.make_team([self.s1, self.s2, self.s3])
        self.client.force_login(self.outsider)
        response = self.client.get(detail_url(project))
        self.assertRedirects(
            response, reverse('projects:graduation_team_list'),
            fetch_redirect_response=False,
        )

    # -- adding members -----------------------------------------------------

    def test_member_can_add_fourth_member_but_not_sixth(self):
        project = self.make_team([self.s1, self.s2, self.s3])
        self.client.force_login(self.s1)

        self.client.post(detail_url(project), {'username': 'student4'})
        self.assertEqual(project.members.count(), 4)


        self.client.post(detail_url(project), {'username': 'student5'})
        self.assertEqual(project.members.count(), 5)

        self.client.post(detail_url(project), {'username': 'student6'})
        self.assertEqual(project.members.count(), 5)
        self.assertNotIn(self.s6, project.members.all())

    # -- presentation -------------------------------------------------------

    def test_mentor_can_record_presentation(self):
        project = self.make_team([self.s1, self.s2, self.s3], mentor=self.mentor)
        self.client.force_login(self.mentor)
        response = self.client.post(presentation_url(project), {
            'presentation_at': local_str(timedelta(days=11)),
            'presentation_url': 'https://example.com/recording',
        })
        project.refresh_from_db()
        self.assertTrue(project.presentation_recorded)
        self.assertEqual(project.presentation_url, 'https://example.com/recording')
        self.assertEqual(project.status, 'submitted')
        self.assertRedirects(response, detail_url(project), fetch_redirect_response=False)

    def test_plain_student_cannot_record_presentation(self):
        project = self.make_team([self.s1, self.s2, self.s3], mentor=self.mentor)
        self.client.force_login(self.s1)
        self.client.post(presentation_url(project), {
            'presentation_at': local_str(timedelta(days=11)),
            'presentation_url': 'https://example.com/recording',
        })
        project.refresh_from_db()
        self.assertFalse(project.presentation_recorded)

        self.assertEqual(project.presentation_url, '')
        self.assertEqual(project.status, 'forming')
