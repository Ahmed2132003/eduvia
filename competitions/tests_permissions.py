"""R12a: the certificate link on the leaderboard and competition edit ownership."""
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitions.models import Competition, Participant
from competitions.views import clean_text

User = get_user_model()


class CompetitionPermissionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username='comp_owner', password='pass12345', role='instructor',
        )
        self.other = User.objects.create_user(
            username='comp_other', password='pass12345', role='instructor',
        )
        self.student = User.objects.create_user(
            username='comp_student', password='pass12345', role='student',
        )
        now = timezone.now()
        self.competition = Competition.objects.create(
            title='Original Title',
            instructor=self.owner,
            start_time=now - timedelta(hours=1),
            end_time=now + timedelta(hours=1),
            question_time_limit=30,
        )
        self.title = clean_text(self.competition.title)

    def edit_url(self):
        return reverse('competitions:edit_competition', kwargs={
            'competition_id': self.competition.id,
            'competition_title': self.title,
        })

    def leaderboard_url(self):
        return reverse('competitions:leaderboard', kwargs={
            'competition_id': self.competition.id,
            'competition_title': self.title,
        })

    def test_owner_can_open_the_edit_page(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.edit_url()).status_code, 200)

    def test_another_instructor_cannot_edit_or_save(self):
        self.client.force_login(self.other)

        self.assertEqual(self.client.get(self.edit_url()).status_code, 302)

        response = self.client.post(self.edit_url(), {
            'title': 'Hijacked Title',
            'description': self.competition.description,
            'start_time': self.competition.start_time.strftime('%Y-%m-%d %H:%M:%S'),
            'end_time': self.competition.end_time.strftime('%Y-%m-%d %H:%M:%S'),
            'question_time_limit': 30,
            'is_active': 'on',
        })
        self.assertEqual(response.status_code, 302)
        self.competition.refresh_from_db()
        self.assertEqual(self.competition.title, 'Original Title')

    @patch('competitions.views.can_access_competitions', return_value=True)
    def test_leaderboard_renders_without_a_reverse_error(self, _access):
        Participant.objects.create(competition=self.competition, user=self.student)
        self.client.force_login(self.student)

        response = self.client.get(self.leaderboard_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Original Title')
