# accounts/management/commands/calculate_payouts.py
"""Instructor payout report: it computes and prints, it never pays.

THE BASIS (agreed with the owner on 14 Dec 2026; change it here, in one place)
    Revenue for the period is course money actually received: issued
    payments.Invoice rows for EGP course payments whose payment status is
    paid or refunded. Refunds are processed `admin_refund` PaymentEvent rows,
    counted by their own received_at date, for those same course payments.
    The instructor's share is 70% of (gross - refunds); the platform keeps 30%.
    A refund is subtracted even when the payment it belongs to was received in
    an earlier period, because that money left in this one.

ROUNDING
    Every figure is Decimal. Gross and refunds are the sum of the stored
    amounts, already two decimals. Net, the instructor share and the platform
    share are each quantized to 0.01 EGP with ROUND_HALF_UP, and the platform
    share is net minus the instructor share, so the two add up to net exactly.
    No float is used anywhere, and no figure is rounded twice.

WHAT IT DOES NOT DO
    It writes nothing: no InstructorPayout row, no balance, no transfer, no
    percentage stored on a course. Where the data cannot support a figure the
    report says so instead of printing a zero.
"""
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Sum
from django.utils import timezone

CURRENCY = 'EGP'
REFUND_EVENT = 'admin_refund'
CENT = Decimal('0.01')
MAX_MONEY = Decimal('10000000000')
INSTRUCTOR_PERCENT = Decimal('70')  # the printed fallback; the split itself reads the policy
PLATFORM_PERCENT = Decimal('30')


def _money(value):
    try:
        return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        return Decimal('0.00')


def _refund_amount(payload):
    """The refund amount in the event payload, or None when the row cannot
    support one. Same rule as E44: never turn a malformed amount into zero."""
    try:
        amount = Decimal(str(payload['amount']))
    except (TypeError, KeyError, InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount < 0 or amount >= MAX_MONEY:
        return None
    return amount


def _split(net):
    from accounts.models import get_instructor_percent
    from accounts.payouts import split_net
    return split_net(net, get_instructor_percent())


class Command(BaseCommand):
    help = (
        'Report instructor payouts for one period: gross course revenue received, '
        'refunds, net, the instructor 70% share and the platform 30% share, per '
        'instructor and in total, in EGP. Read-only: it pays nothing and writes '
        'nothing. Revenue is issued Invoices for EGP course payments with status '
        'paid or refunded; refunds are processed admin_refund events counted by '
        'their own date; the shares are of the net after refunds, rounded half up '
        'to 0.01 EGP.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--month', default=None, metavar='YYYY-MM',
            help='The month to report, in %s. Default: the current month.' % settings.TIME_ZONE)
        parser.add_argument('--start', default=None, metavar='YYYY-MM-DD',
                            help='First day of the period (overrides --month).')
        parser.add_argument('--end', default=None, metavar='YYYY-MM-DD',
                            help='Last day of the period, inclusive (overrides --month).')

    # ── period ───────────────────────────────────────────────────────────────
    def _period(self, options):
        tz = ZoneInfo(settings.TIME_ZONE)
        if options['start'] or options['end']:
            if not (options['start'] and options['end']):
                raise CommandError('--start and --end go together.')
            try:
                first = date.fromisoformat(options['start'])
                last = date.fromisoformat(options['end'])
            except ValueError:
                raise CommandError('--start and --end are dates as YYYY-MM-DD.')
            if last < first:
                raise CommandError('--end is before --start.')
            start = datetime.combine(first, time.min, tzinfo=tz)
            end = datetime.combine(last, time.max, tzinfo=tz)
            label = '%s to %s' % (first.isoformat(), last.isoformat())
            return start, end, label

        raw = options['month']
        now = timezone.now().astimezone(tz)
        if raw:
            try:
                year, month = (int(part) for part in raw.split('-'))
                first = date(year, month, 1)
            except (ValueError, TypeError):
                raise CommandError('--month looks like YYYY-MM.')
        else:
            first = date(now.year, now.month, 1)
        if first.month == 12:
            following = date(first.year + 1, 1, 1)
        else:
            following = date(first.year, first.month + 1, 1)
        start = datetime.combine(first, time.min, tzinfo=tz)
        end = datetime.combine(following, time.min, tzinfo=tz)
        return start, end, '%04d-%02d' % (first.year, first.month)

    # ── who owns which course ────────────────────────────────────────────────
    def _course_owners(self):
        """course id (as text, because payment.object_id is text) -> user id.
        A course with no instructor, or with an instructor name that matches no
        account, is absent on purpose: its money is reported as unattributed
        rather than credited to a guess."""
        User = get_user_model()
        courses = apps.get_model('courses', 'Course').objects.values(
            'id', 'instructor', 'instructor_user_id')
        by_name = dict(User.objects.values_list('username', 'pk'))
        owners, unowned = {}, set()
        for row in courses:
            key = str(row['id'])
            owner = row['instructor_user_id'] or by_name.get(row['instructor'] or '')
            if owner:
                owners[key] = owner
            else:
                unowned.add(key)
        return owners, unowned

    def handle(self, *args, **options):
        start, end, label = self._period(options)
        Invoice = apps.get_model('payments', 'Invoice')
        PaymentEvent = apps.get_model('payments', 'PaymentEvent')
        owners, unowned = self._course_owners()

        rows = {}

        def bucket(user_id):
            return rows.setdefault(user_id, {
                'payments': 0, 'gross': Decimal('0.00'),
                'refund_rows': 0, 'refunds': Decimal('0.00'),
                'bad_refunds': 0})

        # ── gross: issued invoices for EGP course payments in the period ──────
        invoices = Invoice.objects.filter(
            issued_at__gte=start, issued_at__lt=end,
            payment__purpose='course',
            payment__status__in=['paid', 'refunded'])
        other_currency = invoices.exclude(payment__currency=CURRENCY)
        unattributed = {'payments': 0, 'gross': Decimal('0.00'),
                        'refund_rows': 0, 'refunds': Decimal('0.00')}
        for row in (invoices.filter(payment__currency=CURRENCY)
                    .values('payment__object_id')
                    .annotate(n=Count('id'), amount=Sum('total')).order_by()):
            owner = owners.get(row['payment__object_id'])
            amount = _money(row['amount'] or 0)
            if owner is None:
                unattributed['payments'] += row['n']
                unattributed['gross'] += amount
                continue
            entry = bucket(owner)
            entry['payments'] += row['n']
            entry['gross'] += amount

        # ── refunds: processed admin_refund events, by their own date ─────────
        refunds = PaymentEvent.objects.filter(
            event_type=REFUND_EVENT, processed=True,
            payment__purpose='course', payment__currency=CURRENCY,
            received_at__gte=start, received_at__lt=end)
        for object_id, payload in refunds.values_list('payment__object_id', 'payload'):
            owner = owners.get(object_id)
            amount = _refund_amount(payload or {})
            if owner is None:
                if amount is not None:
                    unattributed['refund_rows'] += 1
                    unattributed['refunds'] += amount
                continue
            entry = bucket(owner)
            if amount is None:
                entry['bad_refunds'] += 1
                continue
            entry['refund_rows'] += 1
            entry['refunds'] += amount

        self._write_report(label, rows, unattributed, other_currency.count(),
                           unowned, start, end)

    # ── output ───────────────────────────────────────────────────────────────
    def _write_report(self, label, rows, unattributed, other_currency,
                      unowned, start, end):
        User = get_user_model()
        names = dict(User.objects.filter(pk__in=list(rows)).values_list('pk', 'username'))
        head = ('{:<24} {:>7} {:>12} {:>7} {:>12} {:>12} {:>12} {:>12}').format(
            'instructor', 'pays', 'gross EGP', 'refunds', 'refund EGP',
            'net EGP', '70% EGP', '30% EGP')
        self.stdout.write('Payout report for %s (%s), currency %s' % (label, settings.TIME_ZONE, CURRENCY))
        self.stdout.write('')
        self.stdout.write(head)
        self.stdout.write('-' * len(head))
        totals = {'payments': 0, 'gross': Decimal('0.00'), 'refund_rows': 0,
                  'refunds': Decimal('0.00')}
        for user_id in sorted(rows, key=lambda u: names.get(u, '')):
            entry = rows[user_id]
            gross = _money(entry['gross'])
            refunds = _money(entry['refunds'])
            net = _money(gross - refunds)
            instructor, platform = _split(net)
            flag = ' *' if entry['bad_refunds'] else ''
            self.stdout.write(('{:<24} {:>7} {:>12} {:>7} {:>12} {:>12} {:>12} {:>12}').format(
                (names.get(user_id, 'user-%s' % user_id))[:24] + flag,
                entry['payments'], gross, entry['refund_rows'], refunds,
                net, instructor, platform))
            for key in ('payments', 'refund_rows'):
                totals[key] += entry[key]
            totals['gross'] += gross
            totals['refunds'] += refunds
        net = _money(totals['gross'] - totals['refunds'])
        instructor, platform = _split(net)
        self.stdout.write('-' * len(head))
        self.stdout.write(('{:<24} {:>7} {:>12} {:>7} {:>12} {:>12} {:>12} {:>12}').format(
            'TOTAL', totals['payments'], _money(totals['gross']), totals['refund_rows'],
            _money(totals['refunds']), net, instructor, platform))
        self.stdout.write('')
        self.stdout.write('Basis: gross is issued invoices for EGP course payments with status '
                          'paid or refunded, issued in the period. Refunds are processed '
                          'admin_refund events for those payments, counted by their own date, '
                          'including a refund of a payment received earlier. Shares are of net '
                          'after refunds: instructor 70%, platform 30%, each rounded half up to '
                          '0.01 EGP with the platform share as net minus the instructor share.')
        self.stdout.write('Nothing was written: this command does not pay, record or transfer.')
        if unattributed['payments'] or unattributed['refund_rows']:
            self.stdout.write('')
            self.stdout.write('Unattributed: %d payment(s) and %d refund(s) on courses with no '
                              'instructor account, %s EGP gross and %s EGP refunded. Not '
                              'credited to anyone.'
                              % (unattributed['payments'], unattributed['refund_rows'],
                                 _money(unattributed['gross']),
                                 _money(unattributed['refunds'])))
        if unowned:
            self.stdout.write('%d course(s) in the catalogue have no instructor account and '
                              'cannot receive a payout.' % len(unowned))
        if other_currency:
            self.stdout.write('Excluded: %d invoice(s) not in %s.' % (other_currency, CURRENCY))
        bad = sum(entry['bad_refunds'] for entry in rows.values())
        if bad:
            self.stdout.write('Incomplete: %d refund event(s) carry no usable amount (* above). '
                              'Those refunds are not counted, so the net for that instructor is '
                              'too high until the events are checked.' % bad)
