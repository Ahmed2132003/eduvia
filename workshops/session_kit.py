"""One shared summary of a live session, whether it is a workshop or a group session."""
from dataclasses import dataclass
from typing import Optional

SESSION_STATES = ('scheduled', 'live', 'ended', 'canceled')


@dataclass(frozen=True)
class SessionSummary:
    title: str
    starts_at: object
    ends_at: object
    duration_minutes: int
    capacity: Optional[int]
    seats_taken: int
    seats_left: Optional[int]
    is_full: bool
    price: object
    currency: str
    is_free: bool
    state: str
    source: str  # 'workshop' or 'group'


def _group_capacity(session):
    """Session capacity, falling back to the group's own limit, then its plan's."""
    if session.capacity is not None:
        return session.capacity
    group = session.group
    if group is None:
        return None
    if getattr(group, 'max_students', None) is not None:

        return group.max_students
    plan = getattr(group, 'current_plan', None)
    if callable(plan):
        plan = plan()
    if plan is not None:
        return getattr(plan, 'max_students', None)
    return None


def summarize(session, now=None):
    # Lazy import: groups.models must not be imported at module load (circular import).
    from groups.models import GroupLiveSession

    if isinstance(session, GroupLiveSession):
        capacity = _group_capacity(session)
        taken = session.seats_taken
        left = None if capacity is None else max(capacity - taken, 0)
        return SessionSummary(
            title=session.title,
            starts_at=session.scheduled_at,
            ends_at=session.ends_at,
            duration_minutes=session.duration_minutes,
            capacity=capacity,
            seats_taken=taken,
            seats_left=left,
            is_full=capacity is not None and left <= 0,
            price=session.price,
            currency=session.currency,
            is_free=session.is_free,
            state=session.status,
            source='group',
        )


    return SessionSummary(
        title=session.title,
        starts_at=session.start_time,
        ends_at=session.end_time,
        duration_minutes=session.duration_minutes,
        capacity=session.capacity,
        seats_taken=session.seats_taken,
        seats_left=session.seats_left,
        is_full=session.is_full,
        price=session.price,
        currency=session.currency,
        is_free=session.is_free,
        state=session.state,
        source='workshop',
    )


def seats_line(summary):
    if summary.capacity is None:
        return 'مقاعد مفتوحة'
    return f'{summary.seats_taken} / {summary.capacity} مقعد'


def price_line(summary):
    if summary.is_free:
        return 'مجاني'
    return f'{summary.price} {summary.currency}'
