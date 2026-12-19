from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils.timezone import now

from accounts.models import Profile
from projects.models import (
    CONTRIBUTOR_THRESHOLD,
    ContributorCertificate,
    Project,
    Task,
    TaskSubmission,
    maybe_issue_contributor_certificate,
)

User = get_user_model()


def make_user(username, role='student', **extra):
    user = User.objects.create_user(username=username, password='pass12345', role=role, **extra)
    Profile.objects.get_or_create(user=user)
    return user


class Fixture(TestCase):
    def setUp(self):
        self.instructor = make_user('inst_r30', role='instructor')
        self.student = make_user('stud_r30')
        self.project = Project.objects.create(
            title='Open Source Tools', description='demo', instructor=self.instructor)
        self.counter = 0

    def make_submission(self, student=None, xp=10, status='accepted', title=None):
        student = student or self.student
        self.counter += 1
        task = Task.objects.create(
            project=self.project,
            title=title or 'Task number %d' % self.counter,
            description='demo',
            xp_reward=xp,
        )
        accepted = status == 'accepted'
        return TaskSubmission.objects.create(
            task=task, student=student, status=status, approved=accepted,
            approved_at=now() - timedelta(days=self.counter) if accepted else None,
        )


class IssuanceTests(Fixture):
    def test_not_issued_below_threshold(self):
        for _ in range(CONTRIBUTOR_THRESHOLD - 1):
            self.make_submission()
            self.assertIsNone(maybe_issue_contributor_certificate(self.student))
        self.assertEqual(ContributorCertificate.objects.count(), 0)

    def test_pending_submissions_do_not_count(self):
        self.make_submission(status='submitted')
        self.make_submission(status='changes_requested')
        self.assertIsNone(maybe_issue_contributor_certificate(self.student))

    def test_issued_once_at_the_threshold(self):
        for xp in (10, 20, 30):
            self.make_submission(xp=xp)
        first = maybe_issue_contributor_certificate(self.student)
        self.assertIsNotNone(first)
        self.assertEqual(first.accepted_count, 3)
        self.assertEqual(first.xp_total, 60)
        second = maybe_issue_contributor_certificate(self.student)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(ContributorCertificate.objects.count(), 1)

    def test_another_acceptance_keeps_the_same_row(self):
        for xp in (10, 20, 30):
            self.make_submission(xp=xp)
        cert = maybe_issue_contributor_certificate(self.student)
        self.make_submission(xp=40)
        again = maybe_issue_contributor_certificate(self.student)
        self.assertEqual(cert.pk, again.pk)
        self.assertEqual(ContributorCertificate.objects.count(), 1)


class CertificateDownloadTests(Fixture):
    def setUp(self):
        super().setUp()
        for xp in (10, 20, 30):
            self.make_submission(xp=xp)
        self.cert = maybe_issue_contributor_certificate(self.student)

    def url(self):
        return reverse('projects:contributor_certificate', args=[self.cert.certificate_number])

    def test_owner_gets_a_pdf(self):
        self.client.force_login(self.student)
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_another_user_is_refused(self):
        other = make_user('other_r30')
        self.client.force_login(other)
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 302)

    def test_staff_can_download(self):
        staff = make_user('staff_r30', role='instructor')
        staff.is_staff = True
        staff.save(update_fields=['is_staff'])
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url()).status_code, 200)


class ProfileContributionsTests(Fixture):
    def profile_url(self, user=None):
        return reverse('accounts:profile_view', args=[(user or self.student).username])

    def test_contributions_show_on_the_profile(self):
        self.make_submission(title='Fix the parser')
        self.client.force_login(self.instructor)
        response = self.client.get(self.profile_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Fix the parser')

    def test_empty_state_for_a_student_without_contributions(self):
        quiet = make_user('quiet_r30')
        self.client.force_login(self.instructor)
        response = self.client.get(self.profile_url(quiet))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No accepted contributions yet.')

    def test_certificate_link_appears(self):
        for xp in (10, 20, 30):
            self.make_submission(xp=xp)
        cert = maybe_issue_contributor_certificate(self.student)
        self.client.force_login(self.student)
        response = self.client.get(self.profile_url())
        self.assertContains(response, cert.certificate_number)
        self.assertContains(
            response,
            reverse('projects:contributor_certificate', args=[cert.certificate_number]))
