# competitions/tests_bugs.py
import time
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitions.models import Competition, Participant, Question, Answer
from competitions.views import clean_text

User = get_user_model()



def _served_key(competition_id, question_id):
    # Must match the key built in answer_question().
    return 'competition_{}_question_{}_served_at'.format(competition_id, question_id)


@patch('competitions.views.can_access_competitions', return_value=True)
class CompetitionBugTests(TestCase):
    def setUp(self):
        self.instructor = User.objects.create_user(username='inst_bug', role='instructor', password='pass12345')
        self.student = User.objects.create_user(username='student_bug', role='student', password='pass12345')

        now = timezone.now()
        self.competition = Competition.objects.create(
            title='Bug Competition',
            instructor=self.instructor,
            start_time=now - timedelta(hours=1),

            end_time=now + timedelta(hours=1),
            question_time_limit=30,
        )
        self.cleaned_title = clean_text(self.competition.title)

        # ASSUMPTION: Participant(competition, student) and Question fields below.
        self.participant = Participant.objects.create(
            competition=self.competition, user=self.student
        )
        self.question = Question.objects.create(
            competition=self.competition,
            text='2 + 2 ?',
            question_type='TEXT',
            correct_answer='4',
        )


    def _answer_url(self, question):
        # ASSUMPTION: URL name and kwargs of the answer view.
        return reverse(
            'competitions:answer_question',
            kwargs={
                'competition_id': self.competition.id,
                'competition_title': self.cleaned_title,
                'question_id': question.id,
            },
        )

    def _set_served_at(self, question, value):
        session = self.client.session
        session[_served_key(self.competition.id, question.id)] = value
        session.save()


    # --- Fix 1 -----------------------------------------------------------
    def test_existing_competition_stays_inactive_after_save(self, _mock_access):
        self.assertTrue(self.competition.is_active)
        self.competition.is_active = False
        self.competition.save()
        self.competition.refresh_from_db()
        self.assertFalse(self.competition.is_active)

    # --- Fix 2 -----------------------------------------------------------
    def test_zero_points_and_coins_pay_nothing(self, _mock_access):
        zero_q = Question.objects.create(
            competition=self.competition,
            text='Free question',
            question_type='TEXT',
            correct_answer='yes',
            points=0,

            coins=0,
        )
        self.participant.refresh_from_db()
        before = self.participant.total_coins

        Answer.objects.create(
            participant=self.participant, question=zero_q, answer_text='yes'
        )

        self.participant.refresh_from_db()
        self.assertEqual(self.participant.total_coins, before)

    def test_default_question_still_pays(self, _mock_access):
        self.participant.refresh_from_db()
        before = self.participant.total_coins


        Answer.objects.create(
            participant=self.participant, question=self.question, answer_text='4'
        )

        self.participant.refresh_from_db()
        self.assertGreater(self.participant.total_coins, before)

    # --- Fix 3 -----------------------------------------------------------
    def test_post_without_serving_time_is_refused(self, _mock_access):
        self.client.login(username='student_bug', role='student', password='pass12345')
        response = self.client.post(self._answer_url(self.question), {'answer': '4'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            Answer.objects.filter(participant=self.participant, question=self.question).exists()
        )


    def test_post_with_stale_serving_time_is_refused(self, _mock_access):
        self.client.login(username='student_bug', role='student', password='pass12345')
        stale = time.time() - (self.competition.question_time_limit + 60)
        self._set_served_at(self.question, stale)

        response = self.client.post(self._answer_url(self.question), {'answer': '4'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            Answer.objects.filter(participant=self.participant, question=self.question).exists()
        )

    def test_post_inside_window_is_accepted(self, _mock_access):
        self.client.login(username='student_bug', role='student', password='pass12345')
        self._set_served_at(self.question, time.time())

        response = self.client.post(self._answer_url(self.question), {'answer': '4'})

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Answer.objects.filter(participant=self.participant, question=self.question).exists()
        )
