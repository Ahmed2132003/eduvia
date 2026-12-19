"""E44: owner-only instructor analytics (HTML + one same-scope CSV).

Read-only. Scope is the requesting user's own courses/groups/sessions; nothing
in the request (query string included) can widen it, and a superuser gets no
implicit access. Every number comes from rows that exist: no attendance is
guessed and no period is applied to data that has no timestamp.
"""
import csv
import io
import unicodedata
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from django.views.decorators.http import require_GET

from accounts.access import is_instructor
from groups.models import GroupMembership, GroupSubscription, TeacherGroup
from marketplace.models import Enrollment as MarketEnrollment
from payments.models import PaymentEvent
from workshops.models import LiveSession

from .decorators import instructor_required
from .models import Course, CourseEnrollment, Lesson, LessonProgress

REFUND_EVENT = 'admin_refund'
CURRENCY = 'EGP'
LOWEST_LIMIT = 10
MAX_MONEY = Decimal('10000000000')
CENT = Decimal('0.01')

MONTHS = (gettext_lazy('January'), gettext_lazy('February'), gettext_lazy('March'),
          gettext_lazy('April'), gettext_lazy('May'), gettext_lazy('June'),
          gettext_lazy('July'), gettext_lazy('August'), gettext_lazy('September'),
          gettext_lazy('October'), gettext_lazy('November'), gettext_lazy('December'))

NOTES = [
    gettext_lazy('Recorded lesson completion, all-time total. Lesson progress has no recorded date, so it cannot be filtered by period.'),
    gettext_lazy('Students means active users with the student role who have an active course enrollment or group membership.'),
    gettext_lazy('Workshop figures count participants opening session pages, not confirmed attendance.'),
    gettext_lazy('Receipts are recorded invoices, not net income. A paid course with no issued invoice is not counted.'),
    gettext_lazy('Wallet balances, withdrawals, profit share and group subscription money are not included here.'),
    gettext_lazy('A refund may relate to an invoice from an earlier month.'),
]


def _now():
    return timezone.now()


def _month_bounds(local_now):
    tz = local_now.tzinfo
    start = datetime(local_now.year, local_now.month, 1, tzinfo=tz)
    if local_now.month == 12:
        end = datetime(local_now.year + 1, 1, 1, tzinfo=tz)
    else:
        end = datetime(local_now.year, local_now.month + 1, 1, tzinfo=tz)
    return start, end


def _valid(prefix):
    """Only real, active students: instructors, staff and superusers are not roster."""
    return {prefix + 'is_active': True, prefix + 'role': 'student',
            prefix + 'is_staff': False, prefix + 'is_superuser': False}


def owned_courses(user):
    name = user.username
    return Course.objects.filter(
        (Q(instructor_user_id=user.pk) & (Q(instructor='') | Q(instructor=name)))
        | (Q(instructor_user__isnull=True) & Q(instructor=name))
    ).order_by('title', 'id')


def _money(value):
    try:
        return value.quantize(CENT)
    except InvalidOperation:
        return Decimal('0.00')


def _refund_amount(payload):
    try:
        amount = Decimal(str(payload['amount']))
    except (TypeError, KeyError, InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount < 0 or amount >= MAX_MONEY:
        return None
    return amount


def _percent(done, total):
    return (200 * done + total) // (2 * total)      # integer, rounded half up


def build_analytics(user):
    tz = ZoneInfo(settings.TIME_ZONE)
    local_now = _now().astimezone(tz)
    start, end = _month_bounds(local_now)

    courses = list(owned_courses(user))
    ids = [c.pk for c in courses]
    str_ids = [str(i) for i in ids]          # object_id is text: never cast it

    # ── rosters ──────────────────────────────────────────────────────────────
    roster = {i: set() for i in ids}
    lessons_by_course = {}
    completed_rows = []
    if ids:
        for cid, uid in CourseEnrollment.objects.filter(
                course_id__in=ids, **_valid('user__')).values_list('course_id', 'user_id'):
            roster[cid].add(uid)
        for cid, uid in MarketEnrollment.objects.filter(
                course_id__in=ids, is_active=True, **_valid('student__')
        ).values_list('course_id', 'student_id'):
            roster[cid].add(uid)
        lessons_by_course = {
            row['section__course_id']: row['n']
            for row in Lesson.objects.filter(section__course_id__in=ids)
            .values('section__course_id').annotate(n=Count('id')).order_by()
        }
        completed_rows = list(
            LessonProgress.objects.filter(completed=True, lesson__section__course_id__in=ids)
            .values('lesson__section__course_id', 'user_id')
            .annotate(n=Count('id')).order_by()
        )

    completers = defaultdict(set)
    done = defaultdict(int)
    for row in completed_rows:
        cid, uid = row['lesson__section__course_id'], row['user_id']
        if uid in roster.get(cid, ()):
            completers[cid].add(uid)
            done[uid] += row['n']

    course_students = set().union(*roster.values()) if roster else set()

    # ── groups: same predicate as is_group_content_accessible, in bulk ──────
    group_ids = list(TeacherGroup.objects.filter(teacher=user).values_list('id', flat=True))
    active_groups, group_students = set(), set()
    if group_ids:
        active_groups = set(
            GroupSubscription.objects.filter(group_id__in=group_ids, status='active')
            .exclude(end_date__lt=timezone.now()).values_list('group_id', flat=True))
        group_students = set(
            GroupMembership.objects.filter(group_id__in=group_ids, **_valid('student__'))
            .values_list('student_id', flat=True))

    # ── lowest recorded completion ───────────────────────────────────────────
    names = {}
    if course_students:
        names = dict(get_user_model().objects.filter(pk__in=course_students)
                     .values_list('pk', 'username'))
    available = defaultdict(int)
    for cid, members in roster.items():
        for uid in members:
            available[uid] += lessons_by_course.get(cid, 0)
    lowest = [
        {'username': names[uid], 'done': done[uid], 'available': available[uid]}
        for uid in sorted(course_students, key=lambda u: (done[u], names[u]))[:LOWEST_LIMIT]
    ]

    # ── workshops (current Cairo month, by start_time) ──────────────────────
    sessions = LiveSession.objects.filter(
        start_time__gte=start, start_time__lt=end
    ).filter(
        Q(group__isnull=False, group__teacher=user) | Q(group__isnull=True, instructor=user))
    agg = sessions.aggregate(
        sessions=Count('id', distinct=True),
        rows=Count('participants'),
        distinct=Count('participants', distinct=True))

    # ── receipts and refunds ─────────────────────────────────────────────────
    per_course = {}
    receipts = {'count': 0, 'total': Decimal('0.00'), 'excluded': 0}
    refunds = {'count': 0, 'total': Decimal('0.00'), 'skipped': 0}
    if ids:
        from_invoices = apps.get_model('payments', 'Invoice').objects.filter(
            issued_at__gte=start, issued_at__lt=end,
            payment__purpose='course', payment__status__in=['paid', 'refunded'],
            payment__object_id__in=str_ids)
        for row in (from_invoices.filter(payment__currency=CURRENCY)
                    .values('payment__object_id')
                    .annotate(n=Count('id'), amount=Sum('total')).order_by()):
            per_course[row['payment__object_id']] = (row['n'], row['amount'] or Decimal('0'))
        receipts['count'] = sum(n for n, _t in per_course.values())
        receipts['total'] = _money(sum((t for _n, t in per_course.values()), Decimal('0')))
        receipts['excluded'] = from_invoices.exclude(payment__currency=CURRENCY).count()

        total = Decimal('0')
        for payload in PaymentEvent.objects.filter(
                event_type=REFUND_EVENT, processed=True,
                payment__purpose='course', payment__currency=CURRENCY,
                payment__object_id__in=str_ids,
                received_at__gte=start, received_at__lt=end,
        ).values_list('payload', flat=True):
            amount = _refund_amount(payload)
            if amount is None:
                refunds['skipped'] += 1
            else:
                refunds['count'] += 1
                total += amount
        refunds['total'] = _money(total)

    course_rows = []
    for c in courses:
        size = len(roster[c.pk])
        count, amount = per_course.get(str(c.pk), (0, Decimal('0')))
        course_rows.append({
            'id': c.pk, 'title': c.title, 'roster': size,
            'completers': len(completers[c.pk]),
            'pct': _percent(len(completers[c.pk]), size) if size else None,
            'receipts_count': count, 'receipts_total': _money(amount),
        })

    return {
        'month_label': '%s %d' % (MONTHS[local_now.month - 1], local_now.year),
        'month_key': local_now.strftime('%Y-%m'),
        'notes': NOTES,
        'courses': course_rows,
        'students': {
            'course_source': len(course_students),
            'group_source': len(group_students),
            'total': len(course_students | group_students),
        },
        'groups': {'count': len(group_ids), 'active': len(active_groups)},
        'lowest': lowest,
        'workshops': {'sessions': agg['sessions'], 'participant_rows': agg['rows'],
                      'distinct_participants': agg['distinct']},
        'receipts': receipts,
        'refunds': refunds,
    }


# ── CSV ──────────────────────────────────────────────────────────────────────

def _safe(text):
    """Neutralise spreadsheet formulas: look at the first character after
    stripping control characters and whitespace; if it is = + - @ prefix a quote."""
    text = '' if text is None else str(text)
    probe = ''.join(ch for ch in text if not unicodedata.category(ch).startswith('C')).lstrip()
    return "'" + text if probe[:1] in ('=', '+', '-', '@') else text


def _cell(value):
    if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        return str(value)           # numbers are ours; never user text
    return _safe(value)


def csv_rows(a):
    rows = [[_('Instructor analytics in Eduvia'), a['month_label']]]
    rows += [[_('Note'), str(n)] for n in a['notes']]
    rows += [[], [_('Metric'), _('Value')],
             [_('Number of courses'), len(a['courses'])],
             [_('Students from course rosters'), a['students']['course_source']],
             [_('Students from groups'), a['students']['group_source']],
             [_('Total students'), a['students']['total']],
             [_('Total groups'), a['groups']['count']],
             [_('Groups with an active subscription'), a['groups']['active']],
             [_('Workshop sessions'), a['workshops']['sessions']],
             [_('Participant rows'), a['workshops']['participant_rows']],
             [_('Distinct participants'), a['workshops']['distinct_participants']],
             [_('Number of receipts'), a['receipts']['count']],
             [_('Total receipts (EGP)'), '%.2f' % a['receipts']['total']],
             [_('Excluded receipts (other currency)'), a['receipts']['excluded']],
             [_('Number of refunds'), a['refunds']['count']],
             [_('Total refunds (EGP)'), '%.2f' % a['refunds']['total']],
             [_('Ignored refunds (unreadable amount)'), a['refunds']['skipped']],
             [], [_('Course'), _('Eligible students'), _('Completing students'),
                  _('Recorded completion rate'), _('Number of receipts'), _('Total receipts (EGP)')]]
    for c in a['courses']:
        rows.append([c['title'], c['roster'], c['completers'],
                     _('No eligible students') if c['pct'] is None else c['pct'],
                     c['receipts_count'], '%.2f' % c['receipts_total']])
    rows += [[], [_('Username'), _('Lessons completed'), _('Lessons available to them')]]
    rows += [[r['username'], r['done'], r['available']] for r in a['lowest']]
    return rows


# ── views ────────────────────────────────────────────────────────────────────

def _no_store(response):
    response['Cache-Control'] = 'private, no-store'
    return response


@instructor_required
@require_GET
def instructor_analytics(request):
    if not is_instructor(request.user):
        return _no_store(redirect('courses:access_denied'))
    return _no_store(render(request, 'courses/instructor_analytics.html', {
        'a': build_analytics(request.user),
        'scope_is_superuser': request.user.is_superuser,
    }))


@instructor_required
@require_GET
def instructor_analytics_csv(request):
    if not is_instructor(request.user):
        return _no_store(redirect('courses:access_denied'))
    a = build_analytics(request.user)
    buffer = io.StringIO()
    buffer.write('\ufeff')          # lets Excel read Arabic usernames/titles as UTF-8
    writer = csv.writer(buffer)
    for row in csv_rows(a):
        writer.writerow([_cell(v) for v in row])
    response = HttpResponse(buffer.getvalue(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = (
        'attachment; filename="eduvia-instructor-analytics-%s.csv"' % a['month_key'])
    return _no_store(response)
