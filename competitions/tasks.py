"""Celery tasks: open the due round of each competition series and close finished competitions."""
import logging

from celery import shared_task
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from notifications.models import Notification
from notifications.services import notify_many

from .models import Competition, CompetitionSeries, Participant, Question
from .prizes import award_competition_prize, leaderboard_url

logger = logging.getLogger(__name__)


def _platform_owner():
    """A platform series (no instructor) is owned by the first superuser, since Competition.instructor is required."""
    User = get_user_model()
    return User.objects.filter(is_superuser=True).order_by('id').first()


def _copy_questions(series, competition, round_number):
    """Copy a rotated slice of the bank into the round; different rounds get different slices."""
    bank = series.question_bank
    if bank is None:
        logger.warning('Series %s has no question bank; round %s has no questions', series.pk, round_number)
        return 0
    pool = list(bank.questions.filter(is_active=True).order_by('id'))
    if not pool:
        logger.warning('Bank %s has no active questions; round %s has none', bank.pk, round_number)

        return 0
    count = min(series.questions_per_round, len(pool))
    offset = ((round_number - 1) * series.questions_per_round) % len(pool)
    for i in range(count):
        bq = pool[(offset + i) % len(pool)]
        Question.objects.create(
            competition=competition,
            text=bq.text,
            question_type=bq.question_type,
            choices=bq.choices,
            correct_answer=bq.correct_answer,
            points=bq.points,
            coins=bq.coins,
        )
    return count


def _notify_returning_participants(series, competition, round_number):
    """Tell everyone who played an earlier round of the same series that a new round is open."""
    User = get_user_model()
    user_ids = set(
        Participant.objects.filter(
            competition__series=series, competition__round_number__lt=round_number,
        ).values_list('user_id', flat=True)
    )
    if not user_ids:
        return
    ends = timezone.localtime(competition.end_time)
    notify_many(
        list(User.objects.filter(id__in=user_ids)),
        Notification.Kind.SYSTEM,
        f'جولة جديدة: {competition.title}',

        f'بدأت الجولة {round_number} من {series.rounds_total} في {series.title}، '
        f'وتنتهي يوم {ends:%Y-%m-%d} الساعة {ends:%H:%M}. شارك دلوقتي!',
        _leaderboard_url(competition),
    )


@shared_task
def open_due_series_rounds():
    now = timezone.now()
    created = 0
    series_qs = CompetitionSeries.objects.filter(
        is_active=True, first_round_start__lte=now,
    ).select_related('question_bank', 'instructor')
    for series in series_qs:
        try:
            number = series.current_round_number(now)
            if number is None:
                continue
            if Competition.objects.filter(series=series, round_number=number).exists():
                continue
            owner = series.instructor or _platform_owner()
            if owner is None:
                logger.error('Series %s has no instructor and there is no superuser to own its rounds', series.pk)
                continue
            # Round and its questions are created together, so a failure cannot leave a half-built round
            with transaction.atomic():
                competition = Competition.objects.create(
                    title=f'{series.title} - الجولة {number}',
                    description=series.description,
                    instructor=owner,
                    start_time=series.round_start(number),
                    end_time=series.round_end(number),

                    question_time_limit=series.question_time_limit,
                    is_active=True,
                    series=series,
                    round_number=number,
                    auto_generated=True,
                )
                _copy_questions(series, competition, number)
            created += 1
            try:
                _notify_returning_participants(series, competition, number)
            except Exception:
                logger.exception('Round notification failed for series %s round %s', series.pk, number)
        except Exception:
            logger.exception('Opening a round failed for series %s', series.pk)
    return created


def _leaderboard_url(competition):
    """Leaderboard link for a competition; the route needs both the id and the clean title."""
    from competitions.models import clean_text
    try:
        return reverse('competitions:leaderboard', args=[competition.pk, clean_text(competition.title)])
    except NoReverseMatch:
        return f'/competitions/{competition.pk}/'


@shared_task
def close_finished_competitions():
    now = timezone.now()
    closed = 0
    for competition in Competition.objects.filter(is_active=True, end_time__lt=now):
        try:
            # update() skips Competition.save()'s full_clean, which must never block closing
            Competition.objects.filter(pk=competition.pk).update(is_active=False)

            closed += 1
            # Prize coupons for the top three; a failure here must not skip the round-closed notice
            try:
                award_competition_prize(competition)
            except Exception:
                logger.exception('Awarding prizes failed for competition %s', competition.pk)
            if competition.auto_generated:
                User = get_user_model()
                user_ids = set(competition.participants.values_list('user_id', flat=True))
                if user_ids:
                    notify_many(
                        list(User.objects.filter(id__in=user_ids)),
                        Notification.Kind.SYSTEM,
                        f'انتهت الجولة: {competition.title}',
                        'اتقفلت الجولة والترتيب النهائي نزل، شوف مكانك على لوحة المتصدرين.',
                        _leaderboard_url(competition),
                    )
        except Exception:
            logger.exception('Closing competition %s failed', competition.pk)
    return closed
