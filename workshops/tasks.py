"""Celery task: remind students about live sessions starting in about 30 minutes."""
import logging
from datetime import timedelta
from math import ceil

from celery import shared_task
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)

# The task runs every 5 minutes; a 30-minute window means a session is caught on the first
# tick inside the half hour, so the reminder lands between 30 and 25 minutes before the start
# and never earlier than 30.
REMINDER_WINDOW_MINUTES = 30


def _body(start, now):
    local_start = timezone.localtime(start)
    minutes_left = max(1, ceil((start - now).total_seconds() / 60))
    return f'يبدأ الساعة {local_start:%H:%M}، فاضل حوالي {minutes_left} دقيقة.'


def _notify(users, title, body, url):
    from notifications.models import Notification
    from notifications.services import notify_many
    notify_many(users, Notification.Kind.LIVE, title, body, url)


@shared_task
def send_live_session_reminders():
    from groups.models import GroupLiveSession
    from .models import LiveSeat, LiveSession

    from .views import _slugify_title

    User = get_user_model()
    now = timezone.now()
    window_end = now + timedelta(minutes=REMINDER_WINDOW_MINUTES)
    reminded = 0

    # Public workshop sessions
    workshop_sessions = LiveSession.objects.filter(
        reminder_sent=False,
        is_canceled=False,
        is_active=False,
        start_time__gte=now,
        start_time__lte=window_end,
    )
    for session in workshop_sessions:
        try:
            ids = set(
                LiveSeat.objects.filter(
                    session=session, status__in=LiveSeat.ACTIVE_STATUSES
                ).values_list('user_id', flat=True)
            )
            ids |= set(session.participants.values_list('id', flat=True))
            ids.discard(session.instructor_id)
            if not ids:
                continue
            url = reverse('workshops:watch_live', kwargs={
                'session_id': session.id,
                'slugified_title': _slugify_title(session.title),
            })
            _notify(
                User.objects.filter(id__in=ids),

                f'لايف قرب يبدأ: {session.title}',
                _body(session.start_time, now),
                url,
            )
            session.reminder_sent = True
            session.save(update_fields=['reminder_sent'])
            reminded += 1
        except Exception:
            logger.exception('Live reminder failed for workshop session %s', session.pk)

    # Group live sessions
    group_sessions = GroupLiveSession.objects.filter(
        reminder_sent=False,
        status='scheduled',
        scheduled_at__gte=now,
        scheduled_at__lte=window_end,
    ).select_related('group')
    for session in group_sessions:
        try:
            ids = set(session.group.memberships.values_list('student_id', flat=True))
            ids.discard(session.host_id)
            if not ids:
                continue
            url = reverse('groups:join_live_session', kwargs={'session_id': session.id})
            _notify(
                User.objects.filter(id__in=ids),
                f'لايف قرب يبدأ: {session.title}',
                _body(session.scheduled_at, now),
                url,
            )
            session.reminder_sent = True
            session.save(update_fields=['reminder_sent'])

            reminded += 1
        except Exception:
            logger.exception('Live reminder failed for group session %s', session.pk)

    return reminded
