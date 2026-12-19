from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from competitions.models import (
    BankQuestion, Competition, CompetitionSeries, Participant, Question, QuestionBank,
)
from competitions.tasks import close_finished_competitions, open_due_series_rounds
from notifications.models import Notification

User = get_user_model()


def make_user(name, instructor=False):
    kwargs = {}
    if instructor and any(f.name == 'role' for f in User._meta.get_fields()):
        kwargs['role'] = 'instructor'
    return User.objects.create_user(
        username=name, email=f'{name}@example.com', password='pass12345', **kwargs
    )


def make_bank(instructor, size=6):
    bank = QuestionBank.objects.create(name='Bank', instructor=instructor)
    for i in range(size):
        BankQuestion.objects.create(
            bank=bank, text=f'Question {i}', question_type='TEXT',
            correct_answer=f'a{i}', points=10 + i, coins=5 + i,
        )

    return bank


def make_series(instructor, bank=None, **kw):
    defaults = dict(
        title='Weekly', description='desc', kind='weekly', instructor=instructor,
        question_bank=bank, questions_per_round=3, question_time_limit=45,
        round_length_days=7, rounds_total=4,
        first_round_start=timezone.now() - timedelta(days=1),
    )
    defaults.update(kw)
    return CompetitionSeries.objects.create(**defaults)


def make_competition(instructor, start, end, is_active=True, **kw):
    comp = Competition.objects.create(
        title='Comp', description='d', instructor=instructor,
        start_time=start, end_time=end, question_time_limit=60, **kw,
    )
    # Competition.save() may force is_active on creation, so set it explicitly afterwards
    Competition.objects.filter(pk=comp.pk).update(is_active=is_active)
    comp.refresh_from_db()
    return comp


class EngineTestBase(TestCase):
    def setUp(self):
        self.instructor = make_user('inst', instructor=True)
        patcher = mock.patch('competitions.tasks.notify_many')
        self.notify = patcher.start()
        self.addCleanup(patcher.stop)


    def notified_ids(self, call):
        return {u.id for u in call.args[0]}


class OpenRoundsTests(EngineTestBase):
    def test_creates_first_round_with_right_times(self):
        bank = make_bank(self.instructor)
        series = make_series(self.instructor, bank)
        self.assertEqual(open_due_series_rounds(), 1)
        comp = Competition.objects.get(series=series)
        self.assertEqual(comp.round_number, 1)
        self.assertTrue(comp.auto_generated)
        self.assertTrue(comp.is_active)
        self.assertEqual(comp.start_time, series.first_round_start)
        self.assertEqual(comp.end_time, series.first_round_start + timedelta(days=7))
        self.assertEqual(comp.question_time_limit, 45)
        self.assertEqual(comp.instructor, self.instructor)
        self.assertIn('الجولة 1', comp.title)

    def test_second_run_is_idempotent(self):
        series = make_series(self.instructor, make_bank(self.instructor))
        open_due_series_rounds()
        self.assertEqual(open_due_series_rounds(), 0)
        self.assertEqual(Competition.objects.filter(series=series).count(), 1)

    def test_future_series_creates_nothing(self):
        make_series(self.instructor, make_bank(self.instructor),
                    first_round_start=timezone.now() + timedelta(days=1))
        self.assertEqual(open_due_series_rounds(), 0)
        self.assertFalse(Competition.objects.exists())

    def test_finished_series_creates_nothing(self):

        make_series(self.instructor, make_bank(self.instructor),
                    first_round_start=timezone.now() - timedelta(days=40))
        self.assertEqual(open_due_series_rounds(), 0)
        self.assertFalse(Competition.objects.exists())

    def test_inactive_series_creates_nothing(self):
        make_series(self.instructor, make_bank(self.instructor), is_active=False)
        self.assertEqual(open_due_series_rounds(), 0)
        self.assertFalse(Competition.objects.exists())

    def test_questions_copied_from_bank(self):
        bank = make_bank(self.instructor)
        series = make_series(self.instructor, bank)
        open_due_series_rounds()
        comp = Competition.objects.get(series=series)
        questions = Question.objects.filter(competition=comp)
        self.assertEqual(questions.count(), 3)
        self.assertEqual({q.correct_answer for q in questions}, {'a0', 'a1', 'a2'})
        self.assertEqual({q.points for q in questions}, {10, 11, 12})
        self.assertEqual({q.coins for q in questions}, {5, 6, 7})

    def test_second_round_gets_a_different_slice(self):
        bank = make_bank(self.instructor)
        start = timezone.now() - timedelta(days=1)
        series = make_series(self.instructor, bank, first_round_start=start)
        with mock.patch('competitions.tasks.timezone.now', return_value=start + timedelta(hours=1)):
            open_due_series_rounds()
        with mock.patch('competitions.tasks.timezone.now', return_value=start + timedelta(days=8)):
            open_due_series_rounds()
        first = Competition.objects.get(series=series, round_number=1)
        second = Competition.objects.get(series=series, round_number=2)
        first_answers = {q.correct_answer for q in first.questions.all()}

        second_answers = {q.correct_answer for q in second.questions.all()}
        self.assertEqual(first_answers, {'a0', 'a1', 'a2'})
        self.assertEqual(second_answers, {'a3', 'a4', 'a5'})
        self.assertFalse(first_answers & second_answers)

    def test_returning_participants_notified_once(self):
        series = make_series(
            self.instructor, make_bank(self.instructor),
            first_round_start=timezone.now() - timedelta(days=8),
        )
        old = make_competition(
            self.instructor, series.round_start(1), series.round_end(1),
            is_active=False, series=series, round_number=1,
        )
        returning = make_user('returning')
        stranger = make_user('stranger')
        Participant.objects.create(user=returning, competition=old)
        other_comp = make_competition(
            self.instructor, timezone.now() - timedelta(days=3), timezone.now() + timedelta(days=3),
        )
        Participant.objects.create(user=stranger, competition=other_comp)

        self.assertEqual(open_due_series_rounds(), 1)
        self.assertEqual(self.notify.call_count, 1)
        call = self.notify.call_args
        self.assertEqual(self.notified_ids(call), {returning.id})
        self.assertEqual(call.args[1], Notification.Kind.SYSTEM)

    def test_no_notification_when_nobody_played_before(self):
        make_series(self.instructor, make_bank(self.instructor))
        open_due_series_rounds()
        self.notify.assert_not_called()



class CloseCompetitionsTests(EngineTestBase):
    def test_closes_only_finished_active_competitions(self):
        now = timezone.now()
        finished = make_competition(self.instructor, now - timedelta(days=3), now - timedelta(days=1))
        ongoing = make_competition(self.instructor, now - timedelta(hours=1), now + timedelta(days=1))
        already = make_competition(
            self.instructor, now - timedelta(days=3), now - timedelta(days=1), is_active=False,
        )
        self.assertEqual(close_finished_competitions(), 1)
        for comp in (finished, ongoing, already):
            comp.refresh_from_db()
        self.assertFalse(finished.is_active)
        self.assertTrue(ongoing.is_active)
        self.assertFalse(already.is_active)
        self.assertEqual(close_finished_competitions(), 0)

    def test_auto_generated_round_notifies_participants_once(self):
        now = timezone.now()
        comp = make_competition(
            self.instructor, now - timedelta(days=8), now - timedelta(days=1), auto_generated=True,
        )
        a, b = make_user('a'), make_user('b')
        Participant.objects.create(user=a, competition=comp)
        Participant.objects.create(user=b, competition=comp)
        close_finished_competitions()
        close_finished_competitions()
        self.assertEqual(self.notify.call_count, 1)
        call = self.notify.call_args
        self.assertEqual(self.notified_ids(call), {a.id, b.id})
        self.assertEqual(call.args[1], Notification.Kind.SYSTEM)


    def test_hand_made_competition_closes_silently(self):
        now = timezone.now()
        comp = make_competition(self.instructor, now - timedelta(days=3), now - timedelta(days=1))
        Participant.objects.create(user=make_user('a'), competition=comp)
        self.assertEqual(close_finished_competitions(), 1)
        self.notify.assert_not_called()
