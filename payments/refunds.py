import copy
import json
import logging
from decimal import Decimal, InvalidOperation
from urllib import error, request as urlrequest

from decouple import config
from django.db import connection, transaction
from django.db.models import Q

from .models import Payment, PaymentEvent

logger = logging.getLogger(__name__)

REFUND_EVENT = 'admin_refund'
PAYMOB_BASE_URL = 'https://accept.paymob.com/api'


class RefundError(Exception):
    pass


def _post(url, data, headers=None):
    req = urlrequest.Request(
        url,
        data=json.dumps(data).encode(),
        headers={'Content-Type': 'application/json', **(headers or {})},
        method='POST',
    )
    with urlrequest.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode())



def call_paymob_refund(transaction_id, amount_cents):
    body = {
        'transaction_id': int(transaction_id) if transaction_id.isdigit() else transaction_id,
        'amount_cents': amount_cents,
    }
    headers = {}
    secret_key = config('PAYMOB_SECRET_KEY', default='')
    if secret_key:
        headers['Authorization'] = f'Token {secret_key}'
    else:
        api_key = config('PAYMOB_API_KEY', default='')
        if not api_key:
            raise RefundError('مفاتيح Paymob غير مضبوطة')
        try:
            body['auth_token'] = _post(f'{PAYMOB_BASE_URL}/auth/tokens', {'api_key': api_key})['token']
        except (OSError, ValueError, KeyError) as exc:
            raise RefundError(f'فشل الدخول على Paymob: {exc}') from exc
    return _post(f'{PAYMOB_BASE_URL}/acceptance/void_refund/refund', body, headers)


def remaining_amount(payment):
    # المحجوز = الناجح + المعلّق اللي نتيجته لسه غير معروفة
    events = PaymentEvent.objects.filter(payment=payment, event_type=REFUND_EVENT).filter(
        Q(processed=True) | Q(error='')
    )
    return payment.amount - sum((Decimal(e.payload['amount']) for e in events), Decimal('0'))


def _debit_instructor(payment, amount, reference):
    # نفس دالة الإضافة بمبلغ سالب، عشان نفس نسبة المدرس تتطبق
    from . import views


    course = views.Course.objects.filter(id=payment.object_id).first()
    if course is None:
        raise RefundError('الكورس غير موجود')
    reversal = copy.copy(payment)
    reversal.amount = -amount
    writes = []

    def track(execute, sql, params, many, context):
        if sql.lstrip().upper().startswith(('INSERT', 'UPDATE')):
            writes.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(track):
        views._credit_instructor(reversal, course, reference)
    if not writes:
        raise RefundError('دالة المحفظة ما سجلتش أي خصم')


def _mark_failed(event, message):
    event.error = message
    event.save(update_fields=['error', 'payload'])


def refund_payment(payment, amount, reason):
    try:
        amount = Decimal(str(amount))
        valid = amount.is_finite() and amount > 0 and amount == amount.quantize(Decimal('0.01'))
    except InvalidOperation:
        valid = False
    if not valid:
        raise RefundError('مبلغ الاسترداد غير صالح')


    # 1) احجز المبلغ قبل ما تكلم Paymob عشان مفيش استرداد مزدوج
    with transaction.atomic():
        locked = Payment.objects.select_for_update().get(pk=payment.pk)
        if locked.status != Payment.Status.PAID:
            raise RefundError('الاسترداد متاح للدفعات المدفوعة فقط')
        if not locked.paymob_transaction_id:
            raise RefundError('الدفعة مفيهاش رقم معاملة Paymob')
        if amount > remaining_amount(locked):
            raise RefundError('المبلغ أكبر من المتاح للاسترداد')
        if locked.purpose == Payment.Purpose.COURSE:
            from .views import Course

            if Course.objects.filter(id=locked.object_id).first() is None:
                raise RefundError('الكورس غير موجود')
        event = PaymentEvent.objects.create(
            payment=locked,
            event_type=REFUND_EVENT,
            payload={'amount': str(amount), 'reason': reason},
            processed=False,
            error='',
        )

    # 2) نداء Paymob بره الـ transaction
    try:
        result = call_paymob_refund(locked.paymob_transaction_id, int(amount * 100))
    except RefundError as exc:
        _mark_failed(event, str(exc))
        raise
    except error.HTTPError as exc:
        if 400 <= exc.code < 500:
            _mark_failed(event, f'Paymob HTTP {exc.code}')

            raise RefundError(f'Paymob رفض الطلب (HTTP {exc.code})') from exc
        logger.exception('Unknown refund result, event %s', event.pk)
        raise RefundError('نتيجة الاسترداد غير معروفة، راجع لوحة Paymob') from exc
    except (OSError, ValueError) as exc:
        logger.exception('Unknown refund result, event %s', event.pk)
        raise RefundError('نتيجة الاسترداد غير معروفة، راجع لوحة Paymob') from exc

    event.payload = {**event.payload, 'response': result}
    success = str(result.get('success')).lower() == 'true'
    pending = str(result.get('pending')).lower() == 'true'
    if pending:
        event.save(update_fields=['payload'])
        raise RefundError('الاسترداد معلّق عند Paymob، راجع لوحة Paymob')
    if not success:
        _mark_failed(event, 'Paymob refund failed')
        raise RefundError('Paymob رفض الاسترداد')

    # 3) سجّل النجاح وعدّل الدفعة والمحفظة
    with transaction.atomic():
        locked = Payment.objects.select_for_update().get(pk=payment.pk)
        event.processed = True
        event.save(update_fields=['processed', 'payload'])

        done = PaymentEvent.objects.filter(payment=locked, event_type=REFUND_EVENT, processed=True)
        if sum((Decimal(e.payload['amount']) for e in done), Decimal('0')) >= locked.amount:
            locked.status = Payment.Status.REFUNDED
            locked.save(update_fields=['status', 'updated_at'])

        if locked.purpose == Payment.Purpose.COURSE:
            try:
                with transaction.atomic():
                    _debit_instructor(locked, amount, f'refund-{event.pk}')

            except Exception as exc:
                # الفلوس رجعت خلاص، فلازم الاسترداد يفضل متسجل
                logger.exception('Wallet debit failed, event %s', event.pk)
                event.error = f'الاسترداد تم لكن خصم المحفظة فشل: {exc}'
                event.save(update_fields=['error'])

    payment.status = locked.status
    return event
