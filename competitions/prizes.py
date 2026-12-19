"""Competition prizes: ranking helpers and the discount codes handed to the top three."""
import uuid
from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from notifications.models import Notification
from notifications.services import safe_notify

from .models import Participant

# Place -> percent off
PRIZE_PERCENT = {1: 20, 2: 15, 3: 10}
PRIZE_VALID_DAYS = 30
PLACE_NAMES = {1: 'الأول', 2: 'الثاني', 3: 'الثالث'}


def ranked_participants(competition):
    """Participants by XP, highest first; ties break by id so ranks are stable."""
    return list(
        Participant.objects.filter(competition=competition)
        .select_related('user').order_by('-total_xp', 'id')
    )


def competition_rank(competition, user):
    """1-based rank of the user in the competition, or None."""
    for position, participant in enumerate(ranked_participants(competition), start=1):
        if participant.user_id == user.pk:

            return position
    return None


def leaderboard_url(competition):
    # The leaderboard view redirects to the canonical slug, so any non-empty slug works here
    slug = slugify(competition.title, allow_unicode=True) or 'competition'
    return reverse('competitions:leaderboard', kwargs={
        'competition_id': competition.pk, 'competition_title': slug,
    })


def _marker(competition, user):
    # Closing bracket keeps "u1" from matching "u12"
    return f'[prize c{competition.pk} u{user.pk}]'


def _new_code():
    from payments.models import Coupon
    while True:
        code = f'WIN-{uuid.uuid4().hex[:8].upper()}'
        if not Coupon.objects.filter(code=code).exists():
            return code


def award_competition_prize(competition):
    """Create one single-use discount coupon per top-three finisher. Idempotent. Returns new coupons."""
    from payments.models import Coupon

    created = []
    winners = ranked_participants(competition)[:3]
    for place, participant in enumerate(winners, start=1):

        user = participant.user
        marker = _marker(competition, user)
        with transaction.atomic():
            if Coupon.objects.filter(note__contains=marker).exists():
                continue
            value = PRIZE_PERCENT[place]
            note = f'جائزة المركز {PLACE_NAMES[place]} - {competition.title[:90]} {marker}'
            coupon = Coupon.objects.create(
                code=_new_code(),
                kind=Coupon.Kind.PERCENT,
                value=value,
                valid_until=timezone.now() + timedelta(days=PRIZE_VALID_DAYS),
                max_uses=1,
                note=note[:200],
            )
        created.append(coupon)
        safe_notify(
            user,
            Notification.Kind.SYSTEM,
            f'مبروك! كسبت كود خصم {value}%',
            f'جبت المركز {PLACE_NAMES[place]} في مسابقة {competition.title}. '
            f'كود الخصم بتاعك {coupon.code} بخصم {value}% وبيشتغل مرة واحدة '
            f'لحد {coupon.valid_until:%Y-%m-%d}.',
            leaderboard_url(competition),
        )
    return created
