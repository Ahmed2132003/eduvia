from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from django.utils.text import slugify

from accounts.models import Profile
from courses.models import UserProfile
from gamification.models import XPEvent
from projects.models import Project, Task, TaskSubmission

User = get_user_model()


def make_user(name, role):
    user = User.objects.create(username=name, email=f'{name}@example.com', role=role)
    UserProfile.objects.update_or_create(user=user, defaults={'role': role})
    return user


def make_project(owner, title='Repo', status='open'):
    return Project.objects.create(
        title=title, description='d', instructor=owner, status=status)


def make_task(project, title='Fix it', **kw):
    defaults = dict(description='d', xp_reward=100, coins_reward=50)
    defaults.update(kw)
    return Task.objects.create(project=project, title=title, **defaults)


def messages_of(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


class ContributionCentreTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher', 'instructor')
        self.student = make_user('student', 'student')
        self.project = make_project(self.teacher)
        self.open_task = make_task(self.project, 'Open task')
        self.done_task = make_task(self.project, 'Done task', completed=True)
        self.closed_project = make_project(self.teacher, 'Closed repo', status='completed')
        self.closed_task = make_task(self.closed_project, 'Closed task')
        self.client.force_login(self.student)

    def get(self, query=''):
        with mock.patch('projects.views.can_access', return_value=True):
            return self.client.get(reverse('projects:contribution_centre') + query)

    def test_lists_only_open_tasks(self):
        with mock.patch('projects.views.can_access', return_value=True):
            response = self.client.get(reverse('projects:contribution_centre'))
        self.assertEqual(response.status_code, 200)
        ids = [t.id for t in response.context['tasks']]
        self.assertIn(self.open_task.id, ids)
        self.assertNotIn(self.done_task.id, ids)
        self.assertNotIn(self.closed_task.id, ids)

    def test_difficulty_filter(self):
        hard = make_task(self.project, 'Hard task', difficulty='hard')
        with mock.patch('projects.views.can_access', return_value=True):
            response = self.client.get(reverse('projects:contribution_centre') + '?difficulty=hard')
        ids = [t.id for t in response.context['tasks']]
        self.assertEqual(ids, [hard.id])

    def test_claim_adds_the_viewer_and_redirects_back(self):
        with mock.patch('projects.views.can_access', return_value=True):
            response = self.client.post(
                reverse('projects:contribution_centre'), {'task_id': self.open_task.id})
        self.assertRedirects(
            response, reverse('projects:contribution_centre'), fetch_redirect_response=False)
        self.assertTrue(self.open_task.assigned_to.filter(pk=self.student.pk).exists())

    def test_instructor_cannot_claim(self):
        self.client.force_login(self.teacher)
        with mock.patch('projects.views.can_access', return_value=True):
            response = self.client.post(
                reverse('projects:contribution_centre'), {'task_id': self.open_task.id})
        self.assertFalse(self.open_task.assigned_to.filter(pk=self.teacher.pk).exists())
        self.assertIn('الطلبة بس هما اللي يقدروا ياخدوا مهام.', messages_of(response))


class RequestChangesTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher', 'instructor')
        self.other = make_user('other', 'instructor')
        self.student = make_user('student', 'student')
        self.project = make_project(self.teacher)
        self.task = make_task(self.project)
        self.submission = TaskSubmission.objects.create(
            task=self.task, student=self.student, description='first try')

    def url(self, submission=None):
        return reverse('projects:request_changes', args=[(submission or self.submission).id])

    def test_stores_feedback_and_status(self):
        self.client.force_login(self.teacher)
        with mock.patch('projects.views.can_access', return_value=True):
            response = self.client.post(self.url(), {'feedback': 'Add tests please'})
        self.assertEqual(response.status_code, 302)
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.status, 'changes_requested')
        self.assertFalse(self.submission.approved)
        self.assertEqual(self.submission.feedback, 'Add tests please')

    def test_requires_feedback(self):
        self.client.force_login(self.teacher)
        with mock.patch('projects.views.can_access', return_value=True):
            response = self.client.post(self.url(), {'feedback': '   '})
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.status, 'submitted')
        self.assertEqual(response.status_code, 200)

    def test_other_instructor_is_refused(self):
        self.client.force_login(self.other)
        with mock.patch('projects.views.can_access', return_value=True):
            self.client.post(self.url(), {'feedback': 'nope'})
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.status, 'submitted')


class ApprovePaysOnceTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher', 'instructor')
        self.student = make_user('student', 'student')
        self.project = make_project(self.teacher)
        self.task = make_task(self.project, xp_reward=120, coins_reward=40)
        self.submission = TaskSubmission.objects.create(
            task=self.task, student=self.student, description='done')

    def approve(self):
        with mock.patch('projects.views.can_access', return_value=True):
            return self.client.post(
                reverse('projects:approve_submission', args=[self.submission.id]),
                {'feedback': 'nice'})

    def test_first_approval_pays_xp_and_coins(self):
        self.client.force_login(self.teacher)
        self.approve()
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.status, 'accepted')
        self.assertTrue(self.submission.approved)
        profile = Profile.objects.get(user=self.student)
        self.assertEqual(profile.xp, 120)
        self.assertEqual(profile.coins, 40)
        self.assertTrue(XPEvent.objects.filter(
            user=self.student, amount=120, reason=XPEvent.Reason.ASSIGNMENT).exists())

    def test_second_approval_pays_nothing_again(self):
        self.client.force_login(self.teacher)
        self.approve()
        self.approve()
        profile = Profile.objects.get(user=self.student)
        self.assertEqual(profile.xp, 120)
        self.assertEqual(profile.coins, 40)
        self.assertEqual(XPEvent.objects.filter(user=self.student).count(), 1)


class ResubmitTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher', 'instructor')
        self.student = make_user('student', 'student')
        self.project = make_project(self.teacher)
        self.task = make_task(self.project)
        self.task.assigned_to.add(self.student)
        self.submission = TaskSubmission.objects.create(
            task=self.task, student=self.student, description='first try',
            status='changes_requested', feedback='again')

    def test_resubmit_updates_the_same_row(self):
        self.client.force_login(self.student)
        url = reverse('projects:submit_task', args=[self.task.id, slugify(self.task.title)])
        with mock.patch('projects.views.can_access', return_value=True):
            self.client.post(url, {'description': 'second try'})
        self.assertEqual(
            TaskSubmission.objects.filter(task=self.task, student=self.student).count(), 1)
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.description, 'second try')
        self.assertEqual(self.submission.status, 'submitted')
        self.assertFalse(self.submission.approved)
