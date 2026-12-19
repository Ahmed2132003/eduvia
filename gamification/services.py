"""E47: the one place XP is awarded.

Callers wrap this in try/except so a failure here can never break lesson
progress, a submission, a live-session join or a competition answer. The
transaction is a savepoint when nested, so a failure rolls back only itself.
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from accounts.models import Profile
from courses.models import Certificate

from .models import Badge, Streak, UserBadge, XPEvent

REASONS = {code for code, _label in XPEvent.Reason.choices}
STREAK_BADGE_DAYS = 7


def _now():
    return timezone.now()


def local_now():
    return timezone.localtime(_now())            # Africa/Cairo (TIME_ZONE)


def local_today():
    return local_now().date()


def _touch_streak(user, today):
    Streak.objects.get_or_create(user=user)
    streak = Streak.objects.select_for_update().get(user=user)
    last = streak.last_activity_date
    if last is None or (today - last).days > 1:
        streak.current = 1
        streak.last_activity_date = today
    elif (today - last).days == 1:
        streak.current += 1
        streak.last_activity_date = today
    # same day (or a clock that moved backwards): nothing changes
    streak.longest = max(streak.longest, streak.current)
    streak.save()
    return streak


def _award_badges(user, reason, streak):
    codes = []
    if reason == 'lesson':
        codes.append('first_lesson')
    if reason == 'assignment':
        codes.append('first_assignment')
    if streak.current >= STREAK_BADGE_DAYS:
        codes.append('streak_7')
    if Certificate.objects.filter(user=user).exists():
        codes.append('first_certificate')
    rows = {b.code: b for b in Badge.objects.filter(code__in=codes)}
    new = []
    for code in codes:
        badge = rows.get(code)
        if badge is None:                         # row missing: skip, never invent one
            continue
        _row, created = UserBadge.objects.get_or_create(user=user, badge=badge)
        if created:
            new.append(badge)
    return new


# One level scale shared by every leaderboard (XP needed per level)
LEVEL_STEP = 250
LEVEL_TITLES = ('مبتدئ', 'متعلّم', 'متقدّم', 'محترف', 'خبير', 'أسطورة')


def _clean_xp(xp):
    """Coerce None and negatives to 0."""
    return max(int(xp or 0), 0)


def level_for_xp(xp):
    """Level starting at 1: 0-249 is level 1, 250-499 is level 2, and so on."""
    return _clean_xp(xp) // LEVEL_STEP + 1


def level_title(level):
    """Arabic title for a level, clamped to the last title for anything beyond the tuple."""
    index = min(max(int(level or 1), 1), len(LEVEL_TITLES)) - 1
    return LEVEL_TITLES[index]


def xp_to_next_level(xp):
    """XP still needed for the next level; a full LEVEL_STEP right at a boundary."""
    return LEVEL_STEP - _clean_xp(xp) % LEVEL_STEP


def level_progress_percent(xp):
    """Progress inside the current level as an int from 0 to 99."""
    return (_clean_xp(xp) % LEVEL_STEP) * 100 // LEVEL_STEP


def award_xp(user, amount, reason, source_key=None):
    """Returns (profile, newly_awarded_badges). Raises ValueError on bad input,
    before anything is written.

    With a source_key the same key for the same user and reason awards once: a
    repeated call returns the current profile and no badges, so a duplicate
    request, a resubmission or a retried task can never double the balance.
    """
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ValueError('amount must be a positive integer')
    if reason not in REASONS:
        raise ValueError('unknown reason')
    key = (source_key or '').strip() or None
    if key is not None and len(key) > 120:
        raise ValueError('source_key too long')
    today = local_today()
    with transaction.atomic():
        profile, _created = Profile.objects.get_or_create(user=user)
        if key is not None and XPEvent.objects.filter(
                user=user, reason=reason, source_key=key).exists():
            return profile, []
        Profile.objects.filter(pk=profile.pk).update(xp=F('xp') + amount)
        profile.refresh_from_db(fields=['xp'])
        try:
            XPEvent.objects.create(user=user, amount=amount, reason=reason, source_key=key)
        except IntegrityError:              # lost a race on the same key
            return profile, []
        streak = _touch_streak(user, today)
        badges = _award_badges(user, reason, streak)
    return profile, badges
