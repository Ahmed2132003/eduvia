
import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.utils.html import format_html
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from courses.models import Course

from . import paymob
from .models import Payment, PaymentEvent
from marketplace.models import Enrollment

logger = logging.getLogger(__name__)


def _details_url(course):
    slug = slugify(course.title, allow_unicode=True) or 'default-title'
    return f'/courses/details/{course.id}/{slug}/'


def _stringify(value):
    if value is True:
        return 'true'
    if value is False:
        return 'false'
    if value is None:

        return ''
    return str(value)


def _build_getter(request):
    """بترجّع (دالة لقراءة الحقل, dict للتخزين) للـ POST (obj JSON) أو الـ GET (query params)."""
    if request.method == 'POST':
        try:
            obj = json.loads(request.body or b'{}').get('obj') or {}
        except (ValueError, AttributeError):
            return None, None

        def get_value(field):
            current = obj
            for part in field.split('.'):
                if isinstance(current, dict) and part in current:
                    current = current[part]
                else:
                    return ''
            return current

        return get_value, obj

    flat = request.GET

    def get_value(field):
        key = 'order' if field == 'order.id' else field
        return flat.get(key, '')

    return get_value, dict(flat.items())



def _hmac_is_valid(get_value, received_hmac):
    secret = settings.PAYMOB_HMAC_SECRET
    if not secret or not received_hmac:
        return False
    message = ''.join(_stringify(get_value(field)) for field in paymob.HMAC_FIELDS)
    expected = hmac.new(
        secret.encode('utf-8'), message.encode('utf-8'), hashlib.sha512
    ).hexdigest()
    return hmac.compare_digest(expected, received_hmac)


def _credit_instructor(payment, course, transaction_id):
    # بيكتب WalletTransaction نوع earning للمدرس
    from marketplace.models import Wallet, WalletTransaction

    wallet, _ = Wallet.objects.get_or_create(user=course.instructor)
    WalletTransaction.objects.create(
        wallet=wallet,
        kind='earning',
        amount=payment.amount,
        reference=str(transaction_id),
    )


def fulfill_payment(payment):
    # التنفيذ المشترك بين الـ callback والـ webhook، لازم يتنادى جوه transaction.atomic
    course = Course.objects.filter(id=payment.object_id).first()
    if course is None:
        return False
    transaction_id = payment.paymob_transaction_id
    payment.status = Payment.Status.PAID
    payment.save()
    enrollment, created = Enrollment.objects.get_or_create(
        student=payment.user,
        course=course,
        defaults={
            'source': Enrollment.Source.PAYMOB,
            'payment_reference': transaction_id,
        },
    )
    if not created and not enrollment.is_active:
        enrollment.is_active = True
        enrollment.source = Enrollment.Source.PAYMOB
        enrollment.payment_reference = transaction_id
        enrollment.save()
    _credit_instructor(payment, course, transaction_id)
    return True


def _finish(request, template, payment=None, course=None):
    if request.method == 'POST':
        return HttpResponse(status=200)
    return render(request, template, {'payment': payment, 'course': course})


@login_required
def start_course_payment(request, course_id):

    course = get_object_or_404(Course, id=course_id)
    details_url = _details_url(course)

    if not course.price or course.price <= 0:
        return redirect(details_url)

    if Enrollment.objects.filter(student=request.user, course=course, is_active=True).exists():
        messages.info(request, 'You are already enrolled in this course.')
        return redirect(details_url)

    payment = Payment.objects.create(
        user=request.user,
        amount=course.price,
        purpose=Payment.Purpose.COURSE,
        object_id=str(course.id),
    )
    amount_cents = paymob.amount_to_cents(course.price)
    items = [{
        'name': course.title[:50],
        'amount_cents': amount_cents,
        'description': course.title[:100],
        'quantity': 1,
    }]
    billing_data = {
        'first_name': request.user.first_name,
        'last_name': request.user.last_name,
        'email': request.user.email,
        'phone_number': getattr(request.user, 'phone_number', ''),
    }

    try:
        order_id = paymob.create_order(amount_cents, items, payment.id)

        payment.paymob_order_id = str(order_id)
        payment.save(update_fields=['paymob_order_id', 'updated_at'])
        token = paymob.create_payment_key(order_id, amount_cents, billing_data)
    except paymob.PaymobError as exc:
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=['status', 'updated_at'])
        messages.error(request, str(exc))
        return redirect(details_url)

    iframe_url = (
        f'{settings.PAYMOB_API_BASE_URL}/acceptance/iframes/'
        f'{settings.PAYMOB_IFRAME_ID}?payment_token={token}'
    )
    return HttpResponse(format_html(
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Pay for {}</title></head>'
        '<body style="margin:0">'
        '<iframe src="{}" style="width:100%;height:100vh;border:0"></iframe>'
        '</body></html>',
        course.title,
        iframe_url,
    ))


@csrf_exempt
def course_payment_callback(request):
    if request.method not in ('GET', 'POST'):
        return HttpResponseBadRequest()

    get_value, raw = _build_getter(request)
    if get_value is None:

        return HttpResponseBadRequest()

    if not _hmac_is_valid(get_value, request.GET.get('hmac', '')):
        return HttpResponseForbidden()

    order_id = _stringify(get_value('order.id'))
    transaction_id = _stringify(get_value('id'))
    is_success = _stringify(get_value('success')) == 'true'
    is_pending = _stringify(get_value('pending')) == 'true'

    with transaction.atomic():
        payment = (
            Payment.objects.select_for_update()
            .filter(paymob_order_id=order_id, purpose=Payment.Purpose.COURSE)
            .first()
        )
        if payment is None:
            return HttpResponseBadRequest()

        course = Course.objects.filter(id=payment.object_id).first()

        # callback متكرر على دفعة اتدفعت قبل كده: مفيش أي تغيير
        if payment.status == Payment.Status.PAID:
            return _finish(request, 'accounts/payment_success.html', payment, course)

        if _stringify(get_value('amount_cents')) != str(paymob.amount_to_cents(payment.amount)):
            return HttpResponseBadRequest()

        if is_pending:
            return _finish(request, 'accounts/payment_failure.html', payment, course)
        payment.raw_response = raw
        payment.paymob_transaction_id = transaction_id
        if is_success and fulfill_payment(payment):
            return _finish(request, 'accounts/payment_success.html', payment, course)
        payment.status = Payment.Status.FAILED
        payment.save()
        return _finish(request, 'accounts/payment_failure.html', payment, course)


def _process_paymob_event(event, obj):
    order = obj.get('order')
    order_id = str(order.get('id') if isinstance(order, dict) else order or '')
    transaction_id = str(obj.get('id', ''))
    amount_cents = str(obj.get('amount_cents', ''))
    is_success = obj.get('success') in (True, 'true')
    is_pending = obj.get('pending') in (True, 'true')
    with transaction.atomic():
        payment = (
            Payment.objects.select_for_update()
            .filter(paymob_order_id=order_id, purpose=Payment.Purpose.COURSE)
            .first()
        )
        if payment is None:
            raise ValueError(f'No course payment found for order {order_id}')
        PaymentEvent.objects.filter(pk=event.pk).update(payment=payment)
        # حدث متكرر على دفعة اتدفعت قبل كده: مفيش أي تنفيذ
        if payment.status == Payment.Status.PAID:
            return
        if amount_cents != str(paymob.amount_to_cents(payment.amount)):
            raise ValueError(

                f'Amount mismatch for payment {payment.id}: got {amount_cents}'
            )
        if is_pending:
            return
        payment.raw_response = obj
        payment.paymob_transaction_id = transaction_id
        if is_success and fulfill_payment(payment):
            PaymentEvent.objects.filter(pk=event.pk).update(processed=True)
            return
        payment.status = Payment.Status.FAILED
        payment.save()
        PaymentEvent.objects.filter(pk=event.pk).update(
            processed=True,
            error='' if not is_success else 'Course not found for a successful payment',
        )


@csrf_exempt
@require_POST
def paymob_webhook(request):
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return HttpResponseBadRequest()
    if not isinstance(payload, dict):
        return HttpResponseBadRequest()
    received_hmac = request.GET.get('hmac') or payload.get('hmac', '')
    if not paymob.verify_hmac(payload, received_hmac):
        logger.warning('Paymob webhook rejected: invalid HMAC')
        return HttpResponseBadRequest()
    obj = payload.get('obj') if isinstance(payload.get('obj'), dict) else {}
    event = None

    try:
        event = PaymentEvent.objects.create(
            event_type=str(payload.get('type') or 'UNKNOWN')[:50],
            payload=payload,
        )
        _process_paymob_event(event, obj)
    except Exception as exc:
        # بنرجع 200 عشان Paymob ميعملش retry لا نهائي، والخطأ متسجل في الحدث
        logger.exception(
            'Paymob webhook processing failed (event=%s)',
            event.pk if event else None,
        )
        if event is not None:
            PaymentEvent.objects.filter(pk=event.pk).update(error=str(exc))
    return HttpResponse(status=200)
