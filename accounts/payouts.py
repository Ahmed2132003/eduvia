"""Shared payout computation used by the calculate_payouts command and the instructor page.

Windows: pass two datetimes for a half-open window [start, end), or two dates for an
inclusive day range (start 00:00 through the end of the end date).
"""
import datetime as _dt
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

from accounts.models import get_instructor_percent
from courses.models import Course
from payments.models import Invoice, PaymentEvent

REPORT_CURRENCY = 'EGP'
REFUND_EVENT = 'admin_refund'
CENT = Decimal('0.01')
ZERO = Decimal('0.00')


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def refund_amount(payload):
    """Refunded amount from an event payload, or None when it cannot be read."""
    if not isinstance(payload, dict):
        return None
    for key in ('amount', 'refunded_amount', 'amount_cents'):
        raw = payload.get(key)

        if raw is None or isinstance(raw, bool):
            continue
        try:
            value = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            continue
        if not value.is_finite() or value < 0:
            continue
        if key == 'amount_cents':
            value = value / Decimal('100')
        return money(value)
    return None


def split_net(net, instructor_percent):
    """(instructor_share, platform_share); the two always add up to net exactly."""
    instructor = money(Decimal(net) * Decimal(instructor_percent) / Decimal('100'))
    platform = Decimal(net) - instructor
    return instructor, platform


def window_bounds(start, end):
    """Inclusive date range -> half-open datetime window."""
    first = _dt.datetime.combine(start, _dt.time.min)
    after = _dt.datetime.combine(end + _dt.timedelta(days=1), _dt.time.min)
    if settings.USE_TZ:
        first = timezone.make_aware(first)
        after = timezone.make_aware(after)
    return first, after


def _bounds(start, end):

    if isinstance(start, _dt.datetime) and isinstance(end, _dt.datetime):
        return start, end
    return window_bounds(start, end)


def _load_courses(keys):
    if not keys:
        return {}
    try:
        found = list(Course.objects.filter(pk__in=keys).select_related('instructor_user'))
    except (ValueError, TypeError, ValidationError):
        found = list(Course.objects.filter(
            pk__in=[k for k in keys if k.isdigit()]).select_related('instructor_user'))
    return {str(c.pk): c for c in found}


def payout_rows(start, end, instructor_percent=None, instructor=None):
    """Per-instructor revenue rows keyed by user id. `instructor` optionally limits to one user."""
    if instructor_percent is None:
        instructor_percent = get_instructor_percent()
    first, after = _bounds(start, end)

    invoices = Invoice.objects.filter(
        issued_at__gte=first, issued_at__lt=after,
        payment__purpose='course',
        payment__status__in=('paid', 'refunded'),
        payment__currency=REPORT_CURRENCY,
    ).select_related('payment')
    events = PaymentEvent.objects.filter(
        event_type=REFUND_EVENT, processed=True,
        payment__purpose='course',
        payment__currency=REPORT_CURRENCY,

        received_at__gte=first, received_at__lt=after,
    ).select_related('payment')

    if instructor is not None:
        ids = list(Course.objects.filter(instructor_user=instructor).values_list('pk', flat=True))
        if not ids:
            return {}
        invoices = invoices.filter(payment__object_id__in=ids)
        events = events.filter(payment__object_id__in=ids)

    per_course = {}

    def blank():
        return {'payments': 0, 'gross': ZERO, 'refund_rows': 0, 'refunds': ZERO}

    for invoice in invoices:
        data = per_course.setdefault(str(invoice.payment.object_id), blank())
        data['payments'] += 1
        data['gross'] += invoice.total

    for event in events:
        amount = refund_amount(event.payload)
        if amount is None:
            continue
        data = per_course.setdefault(str(event.payment.object_id), blank())
        data['refund_rows'] += 1
        data['refunds'] += amount

    courses = _load_courses(list(per_course.keys()))
    rows = {}
    for key, data in per_course.items():
        course = courses.get(key)

        if course is None or course.instructor_user_id is None:
            continue
        row = rows.setdefault(course.instructor_user_id, {
            'instructor': course.instructor_user,
            'payments': 0, 'gross': ZERO, 'refund_rows': 0, 'refunds': ZERO,
            'courses': [],
        })
        net = money(data['gross'] - data['refunds'])
        row['payments'] += data['payments']
        row['gross'] += data['gross']
        row['refund_rows'] += data['refund_rows']
        row['refunds'] += data['refunds']
        row['courses'].append({
            'course_id': course.pk,
            'course_title': course.title,
            'payments': data['payments'],
            'gross': money(data['gross']),
            'refunds': money(data['refunds']),
            'net': net,
            # extra key: per-course share, rounded on its own, so the column
            # can differ from the overall share by a cent
            'instructor_share': split_net(net, instructor_percent)[0],
        })

    for row in rows.values():
        row['gross'] = money(row['gross'])
        row['refunds'] = money(row['refunds'])
        row['net'] = money(row['gross'] - row['refunds'])
        row['instructor_share'], row['platform_share'] = split_net(row['net'], instructor_percent)
        row['courses'].sort(key=lambda c: c['course_title'])
    return rows



def instructor_summary(instructor, start, end, instructor_percent=None):
    """The single row for one instructor; zeros and no courses when they have no revenue."""
    rows = payout_rows(start, end, instructor_percent, instructor=instructor)
    row = rows.get(instructor.pk)
    if row is not None:
        return row
    return {
        'instructor': instructor,
        'payments': 0, 'gross': ZERO, 'refund_rows': 0, 'refunds': ZERO,
        'net': ZERO, 'instructor_share': ZERO, 'platform_share': ZERO,
        'courses': [],
    }
