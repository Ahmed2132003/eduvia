from django.test import TestCase

# Create your tests here.


from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounts.models import Profile
from competitions.models import Answer, Competition, Participant, Question
from courses.models import UserProfile

User = get_user_model()


class CompetitionCoinTests(TestCase):
    """A correct answer pays one wallet, once, however often it is submitted."""

    def setUp(self):
        self.student = User.objects.create_user(username='comp-coins', password='x', role='student')
        self.teacher = User.objects.create_user(username='comp-teacher', password='x', role='instructor')
        now = timezone.now()
        self.competition = Competition.objects.create(
            title='C', description='d', instructor=self.teacher,
            start_time=now - timedelta(hours=1), end_time=now + timedelta(hours=1),
            question_time_limit=60)
        self.question = Question.objects.create(
            competition=self.competition, text='2+2', question_type='MCQ',
            correct_answer='4', points=10, coins=25)
        self.participant = Participant.objects.create(user=self.student, competition=self.competition)
        self.starting_coins = UserProfile.objects.get(user=self.student).coins

    def answer(self):
        return Answer.objects.create(participant=self.participant, question=self.question,
                                     answer_text='4')

    def test_the_coins_land_in_one_wallet_only(self):
        self.answer()
        self.assertEqual(UserProfile.objects.get(user=self.student).coins, self.starting_coins + 25)
        self.assertEqual(Profile.objects.get(user=self.student).coins, 0)

    def test_a_deleted_and_resubmitted_answer_does_not_pay_again(self):
        self.answer().delete()
        self.answer()
        self.assertEqual(UserProfile.objects.get(user=self.student).coins, self.starting_coins + 25)
