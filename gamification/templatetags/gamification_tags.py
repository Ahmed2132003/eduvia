from datetime import datetime, time, timedelta

from django import template
from django.contrib.auth import get_user_model
from django.db.models import Sum

from accounts.models import Profile
from gamification import services
from gamification.models import Streak, UserBadge, XPEvent

register = template.Library()
LEADERBOARD_SIZE = 10


@register.simple_tag
def gamification_summary(user):
    empty = {'current': 0, 'longest': 0, 'xp': 0, 'badges': []}
    if not getattr(user, 'is_authenticated', False):
        return empty
    streak = Streak.objects.filter(user=user).first()
    xp = Profile.objects.filter(user=user).values_list('xp', flat=True).first() or 0
    current = 0
    if streak and streak.last_activity_date is not None:
        # a streak whose last activity is older than yesterday has lapsed
        if streak.last_activity_date >= services.local_today() - timedelta(days=1):
            current = streak.current
    badges = [ub.badge for ub in
              UserBadge.objects.filter(user=user).select_related('badge')
              .order_by('badge__sort_order', 'badge__id')]
    return {'current': current, 'longest': streak.longest if streak else 0,
            'xp': xp, 'badges': badges}


def week_start():
    now = services.local_now()
    monday = now.date() - timedelta(days=now.weekday())
    from django.utils import timezone
    return timezone.make_aware(datetime.combine(monday, time.min))


@register.simple_tag
def weekly_leaderboard(user):
    """Top 10 by XP recorded in XPEvent since Monday 00:00 Cairo time."""
    from courses.views_certificates import certificate_student_name

    rows = list(
        XPEvent.objects.filter(created_at__gte=week_start())
        .values('user_id').annotate(total=Sum('amount'))
        .order_by('-total', 'user_id')[:LEADERBOARD_SIZE])
    users = get_user_model().objects.in_bulk([r['user_id'] for r in rows])
    board = []
    for rank, row in enumerate(rows, start=1):
        person = users.get(row['user_id'])
        if person is None:
            continue
        board.append({
            'rank': rank,
            'name': certificate_student_name(person),
            'xp': row['total'],
            'is_me': bool(getattr(user, 'is_authenticated', False) and person.pk == user.pk),
        })
    return board
