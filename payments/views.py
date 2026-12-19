
from decimal import Decimal

import hashlib
import hmac
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt
from django.utils.text import slugify
from django.utils.html import format_html
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST


from . import xpay
from courses.models import Course

from . import paymob
from .models import Coupon, CouponRedemption, Payment, PaymentEvent


def _billing_phone(user):
    """The phone on the account profile. accounts.User has no phone_number field."""
    from accounts.models import Profile
    return Profile.objects.filter(user=user).values_list('phone_number', flat=True).first() or ''


from .invoices import build_invoice_pdf, ensure_invoice, invoice_description
from django.template import engines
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
    # E43B: بيكتب قيد EARNING بمبلغ payment.amount بالظبط (سالب في الاسترداد).
    # الكاتب الفعلي في payments/credit.py. مش بيلمس InstructorWallet.balance.
    from .credit import credit_instructor

    return credit_instructor(payment, course, transaction_id)


def _credit_instructor_isolated(payment, course, transaction_id):
    # E43B: فشل القيد ما بيكسرش الدفع: savepoint لوحده، والـ except برّاه.
    try:
        with transaction.atomic():
            _credit_instructor(payment, course, transaction_id)
    except Exception as exc:
        from .credit import InstructorCreditError

        code = exc.code if isinstance(exc, InstructorCreditError) else type(exc).__name__
        # الـ log فيه رقم الدفعة واسم الكلاس بس، من غير رسالة أو traceback
        logger.error('instructor credit failed payment=%s error=%s', payment.pk, code)
        try:
            with transaction.atomic():
                PaymentEvent.objects.create(
                    payment=payment,
                    event_type='instructor_credit_failed',
                    processed=False,
                    error=code,
                )
        except Exception as event_exc:
            logger.error('instructor credit failure not recorded payment=%s error=%s',
                         payment.pk, type(event_exc).__name__)


def _fulfill_group_subscription(payment):
    # تفعيل اشتراك الجروب بعد الدفع الإلكتروني (لازم جوه transaction.atomic)
    from groups.models import GroupSubscription, PaymentProof

    subscription = (
        GroupSubscription.objects.select_for_update()
        .select_related('group', 'plan')
        .filter(id=payment.object_id)
        .first()
    )
    if subscription is None:
        return False
    transaction_id = payment.paymob_transaction_id
    now = timezone.now()
    duration_days = getattr(subscription.plan, 'duration_days', None) or 30
    group = subscription.group
    # Part 10: نفس منطق قبول الدفع من الأدمن — الترقية بتحترم upgrade_mode
    # بدل ما تفتح دورة شهرية جديدة دايمًا، والاشتراك القديم بيتقفل عشان
    # مايفضلش فيه اشتراكين active على نفس الجروب.
    upgrade = subscription.upgrade_source.select_related(None).first()
    old_active_subscription = (
        GroupSubscription.objects
        .filter(group=group, status='active')
        .exclude(pk=subscription.pk)
        .order_by('-end_date')
        .first()
    )
    if (
        upgrade
        and upgrade.upgrade_mode == 'keep_end_date'
        and old_active_subscription
        and old_active_subscription.end_date
    ):
        new_end_date = old_active_subscription.end_date
    else:
        new_end_date = now + timedelta(days=duration_days)
    payment.status = Payment.Status.PAID
    payment.save()
    subscription.status = 'active'
    subscription.start_date = now
    subscription.end_date = new_end_date
    subscription.amount_paid = payment.amount
    subscription.reminder_3days_sent = False
    subscription.reminder_1day_sent = False
    subscription.save()
    # R11: الدفع الإلكتروني بيفعّل الجروب نفسه، زي ما الأدمن بيعمل بالظبط.
    if old_active_subscription:
        old_active_subscription.status = 'expired'
        old_active_subscription.save(update_fields=['status'])
    group.is_active = True
    group.current_plan = subscription.plan
    group.save(update_fields=['is_active', 'current_plan'])
    # إيصال تلقائي بدون صورة عشان يفضل فيه أثر في سجل الاشتراك
    proof_fields = {f.name for f in PaymentProof._meta.get_fields()}
    proof_kwargs = {
        'subscription': subscription,
        'receipt_image': '',
        'transaction_reference': str(transaction_id or '')[:100],
    }
    note_field = next(

        (n for n in ('notes', 'note', 'admin_notes', 'admin_note') if n in proof_fields),
        None,
    )
    if note_field:
        proof_kwargs[note_field] = 'دفع إلكتروني'
    else:
        proof_kwargs['transaction_reference'] = f'دفع إلكتروني {transaction_id or ""}'.strip()[:100]
    PaymentProof.objects.create(**proof_kwargs)
    return True


def fulfill_payment(payment):
    # التنفيذ المشترك بين الـ callback والـ webhook، لازم يتنادى جوه transaction.atomic
    # إشعار الاسترداد من Paymob ما يعيدش تفعيل الدفعة
    if (payment.status == Payment.Status.REFUNDED
            or PaymentEvent.objects.filter(payment=payment, event_type='admin_refund').exists()):
        return True
    from notifications.models import Notification
    from notifications.services import safe_notify

    already_paid = payment.status == Payment.Status.PAID
    if payment.purpose == Payment.Purpose.GROUP_SUBSCRIPTION:
        fulfilled = _fulfill_group_subscription(payment)
        if fulfilled:
            ensure_invoice(payment)
            if not already_paid:
                safe_notify(
                    payment.user,
                    Notification.Kind.PAYMENT,
                    'تم الدفع بنجاح',
                    'تم تأكيد دفع اشتراكك في الجروب.',
                    '',
                )
        return fulfilled
    if payment.purpose == Payment.Purpose.COMPETITION:
        from competitions.models import Competition, Participant
        competition = Competition.objects.filter(id=payment.object_id).first()
        if competition is None:
            return False
        payment.status = Payment.Status.PAID
        payment.save()
        Participant.objects.get_or_create(user=payment.user, competition=competition)
        ensure_invoice(payment)
        if not already_paid:
            safe_notify(
                payment.user,
                Notification.Kind.PAYMENT,
                'تم الدفع بنجاح',
                f'تم تأكيد دفعك ودخولك مسابقة "{competition.title}".',
                '',
            )
        return True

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
    if not already_paid:
        # E43B: مفيش إعادة محاولة تلقائية لو الدفعة اتدفعت قبل كده
        _credit_instructor_isolated(payment, course, transaction_id)
    ensure_invoice(payment)
    if not already_paid:
        safe_notify(
            payment.user,
            Notification.Kind.PAYMENT,
            'تم الدفع بنجاح',
            f'تم تأكيد دفعك وتفعيل اشتراكك في كورس "{course.title}".',
            '',
        )
    return True




def _finish(request, template, payment=None, course=None):
    if request.method == 'POST':
        return HttpResponse(status=200)
    return render(request, template, {'payment': payment, 'course': course})


def _resolve_coupon(code, amount, user):
    """Return (coupon, discount, error); error is Arabic text when the code can't be used."""
    code = (code or '').strip().upper()
    if not code:
        return None, Decimal('0.00'), None
    coupon = Coupon.objects.filter(code=code).first()
    if coupon is None:
        return None, Decimal('0.00'), 'كود الخصم مش صحيح.'
    if not coupon.is_active or not coupon.is_in_window:
        return None, Decimal('0.00'), 'كود الخصم منتهي أو غير مفعّل.'
    if coupon.is_used_up:
        return None, Decimal('0.00'), 'كود الخصم استُخدم بالكامل.'
    discount = coupon.discount_for(amount)
    if discount <= 0:
        return None, Decimal('0.00'), f'الكود ده بيشتغل على مشتريات من {coupon.min_amount:.2f} جنيه فأكتر.'
    return coupon, discount, None


def _reserve_coupon(coupon, user, amount_before, amount_after):
    """Lock the coupon, re-check it, count the use and log the redemption; None if it was just used up."""
    with transaction.atomic():
        locked = Coupon.objects.select_for_update().get(pk=coupon.pk)
        if not locked.is_valid_now:
            return None
        locked.uses_count += 1
        locked.save(update_fields=['uses_count'])
        return CouponRedemption.objects.create(
            coupon=locked, user=user, amount_before=amount_before, amount_after=amount_after,
        )


@login_required
def start_course_payment(request, course_id):

    course = get_object_or_404(Course, id=course_id)
    details_url = _details_url(course)

    if not course.price or course.price <= 0:
        return redirect(details_url)

    if Enrollment.objects.filter(student=request.user, course=course, is_active=True).exists():
        messages.info(request, 'You are already enrolled in this course.')
        return redirect(details_url)

    # Optional coupon: a bad code never blocks the purchase, the full price is charged instead
    charge_amount = course.price
    redemption = None
    coupon_code = (request.GET.get('coupon') or '').strip()
    if coupon_code:
        coupon, discount, coupon_error = _resolve_coupon(coupon_code, course.price, request.user)
        if coupon is not None and discount >= course.price:
            # Paymob cannot charge zero
            coupon, coupon_error = None, 'كود الخصم ده بيغطي السعر كله ومش مدعوم في الدفع أونلاين.'
        if coupon is not None:
            redemption = _reserve_coupon(coupon, request.user, course.price, course.price - discount)
            if redemption is None:
                coupon_error = 'كود الخصم استُخدم بالكامل.'
            else:
                charge_amount = course.price - discount
        if coupon_error:
            messages.error(request, coupon_error)
    payment = Payment.objects.create(
        user=request.user,
        amount=charge_amount,
        purpose=Payment.Purpose.COURSE,
        object_id=str(course.id),
    )
    if redemption is not None:
        redemption.payment = payment
        redemption.save(update_fields=['payment'])
    amount_cents = paymob.amount_to_cents(charge_amount)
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
        'phone_number': _billing_phone(request.user),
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


def _group_subscription_amount(subscription):
    # السعر الشهري للخطة، أو الفرق فقط لو ترقية من خطة أقل وفيه اشتراك فعّال
    group = subscription.group
    # The group's own monthly price wins; the plan price is only the fallback.
    price = group.monthly_price if group.monthly_price is not None else subscription.plan.monthly_price
    current = getattr(group, 'current_plan', None)
    if (
        current is not None
        and current.pk != subscription.plan_id
        and group.subscriptions.filter(
            status='active', end_date__gt=timezone.now()
        ).exists()
    ):
        # Part R18: فرق الترقية = سعر الباقة الجديدة (في القايمة) ناقص اللي
        # الجروب بيدفعه فعلاً دلوقتي (سعره الخاص لو متسجّل، وإلا سعر باقته).
        target_price = subscription.plan.monthly_price
        current_price = group.monthly_price_effective
        if current_price < target_price:
            return target_price - current_price
    return price


@login_required
def start_group_payment(request, subscription_id):
    from groups.models import GroupSubscription

    subscription = get_object_or_404(
        GroupSubscription.objects.select_related('group', 'plan'),
        id=subscription_id,
    )
    if subscription.group.teacher_id != request.user.id:
        return HttpResponseForbidden()
    referer = request.META.get('HTTP_REFERER', '')

    back_url = (
        referer
        if referer and url_has_allowed_host_and_scheme(referer, allowed_hosts={request.get_host()})
        else '/'
    )
    if subscription.status != 'pending_payment':
        messages.info(request, 'This subscription is not awaiting payment.')
        return redirect(back_url)
    amount = _group_subscription_amount(subscription)
    if not amount or amount <= 0:
        return redirect(back_url)
    payment = Payment.objects.create(
        user=request.user,
        amount=amount,
        purpose=Payment.Purpose.GROUP_SUBSCRIPTION,
        object_id=str(subscription.id),
    )
    amount_cents = paymob.amount_to_cents(amount)
    title = f'Group subscription - {subscription.plan}'
    items = [{
        'name': title[:50],
        'amount_cents': amount_cents,
        'description': title[:100],
        'quantity': 1,
    }]
    billing_data = {
        'first_name': request.user.first_name,
        'last_name': request.user.last_name,
        'email': request.user.email,
        'phone_number': _billing_phone(request.user),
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
        return redirect(back_url)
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
        title,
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
            .filter(
                paymob_order_id=order_id,
                purpose__in=[Payment.Purpose.COURSE, Payment.Purpose.GROUP_SUBSCRIPTION],
            )
            .first()
        )
        if payment is None:
            return HttpResponseBadRequest()

        course = None
        if payment.purpose == Payment.Purpose.COURSE:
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
            .filter(
                paymob_order_id=order_id,
                purpose__in=[Payment.Purpose.COURSE, Payment.Purpose.GROUP_SUBSCRIPTION],
            )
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


MY_PAYMENTS_TEMPLATE = """<!DOCTYPE html>
<html lang="en" dir="ltr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>My Payments</title>
<style>
body{font-family:sans-serif;max-width:900px;margin:40px auto;padding:0 16px}
.wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse}
th,td{border-bottom:1px solid #ddd;padding:10px;text-align:left}
</style>
</head>
<body>
<h1>My Payments</h1>
{% if payments %}
<div class="wrap"><table>
<tr><th>Date</th><th>Description</th><th>Amount</th><th>Status</th><th>Invoice</th></tr>
{% for payment in payments %}
<tr>
<td>{{ payment.created_at|date:"Y-m-d" }}</td>
<td>{{ payment.description }}</td>
<td>{{ payment.amount }} {{ payment.currency }}</td>
<td>{{ payment.get_status_display }}</td>
<td>{% if payment.invoice_number %}<a href="{% url 'payments:invoice_download' payment.pk %}">{{ payment.invoice_number }}</a>{% else %}-{% endif %}</td>
</tr>
{% endfor %}
</table></div>
{% else %}
<p>No payments yet.</p>
{% endif %}
</body>

</html>"""


@login_required
def my_payments(request):
    payments = list(Payment.objects.filter(user=request.user))
    for payment in payments:
        invoice = ensure_invoice(payment)
        payment.invoice_number = invoice.number if invoice else ''
        payment.description = invoice_description(payment)
    template = engines['django'].from_string(MY_PAYMENTS_TEMPLATE)
    return HttpResponse(template.render({'payments': payments}, request))


@login_required
def invoice_download(request, payment_id):
    payment = get_object_or_404(Payment, pk=payment_id, user=request.user)
    invoice = ensure_invoice(payment)
    if invoice is None:
        return HttpResponse('Invoice not available.', status=404)
    response = HttpResponse(build_invoice_pdf(invoice), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{invoice.number}.pdf"'
    return response


xpay_logger = logging.getLogger(__name__)


def _process_xpay_event(event, obj):
    # Placeholders: confirm these payload field names against XPay's docs.
    order_id = str(obj.get('order_id', ''))
    transaction_id = str(obj.get('transaction_id', ''))
    amount_cents = str(obj.get('amount_cents', ''))
    status = obj.get('status')
    is_success = status == 'success'
    is_pending = status == 'pending'
    with transaction.atomic():
        payment = (
            Payment.objects.select_for_update()
            .filter(
                provider_order_id=order_id,
                purpose__in=[
                    Payment.Purpose.COURSE,
                    Payment.Purpose.GROUP_SUBSCRIPTION,
                    Payment.Purpose.COMPETITION,
                ],
            )
            .first()
        )
        if payment is None:
            raise ValueError(f'No course payment found for order {order_id}')
        PaymentEvent.objects.filter(pk=event.pk).update(payment=payment)
        if payment.status == Payment.Status.PAID:
            return
        if amount_cents != str(xpay.amount_to_cents(payment.amount)):
            raise ValueError(f'Amount mismatch for payment {payment.id}: got {amount_cents}')
        if is_pending:
            return
        payment.raw_response = obj
        payment.provider = 'xpay'
        payment.provider_txn_id = transaction_id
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
def xpay_webhook(request):
    if not xpay.is_configured():
        return JsonResponse({'status': 'error', 'detail': 'XPay is not configured.'}, status=503)

    try:
        body = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'status': 'error', 'detail': 'Invalid JSON.'}, status=400)

    if not isinstance(body, dict):
        return JsonResponse({'status': 'error', 'detail': 'Invalid payload.'}, status=400)

    signature = request.META.get('HTTP_X_XPAY_SIGNATURE', '')
    if not xpay.verify_signature(body, signature):
        return JsonResponse({'status': 'error', 'detail': 'Bad signature.'}, status=400)

    event = PaymentEvent.objects.create(event_type='xpay_webhook', payload=body)
    try:
        _process_xpay_event(event, body)
    except Exception as exc:
        xpay_logger.exception('XPay webhook processing failed for event %s', event.pk)
        PaymentEvent.objects.filter(pk=event.pk).update(error=str(exc))
    # Always answer 200 so the provider does not retry forever.
    return JsonResponse({'status': 'ok'})
