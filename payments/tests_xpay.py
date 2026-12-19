import hashlib
import hmac
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from payments import xpay
from payments.models import Payment, PaymentEvent

User = get_user_model()

EMPTY = dict(XPXAY_API_KEY='', XPXAY_BASE_URL='', XPXAY_WEBHOOK_SECRET='', XPXAY_MERCHANT_ID='')
FAKE = dict(
    XPXAY_API_KEY='key',
    XPXAY_BASE_URL='https://xpay.example.test/api',
    XPXAY_WEBHOOK_SECRET='shh',
    XPXAY_MERCHANT_ID='m1',
)


def _sign(payload, secret='shh'):
    canonical = json.dumps(
        payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False
    ).encode('utf-8')
    return hmac.new(secret.encode('utf-8'), canonical, hashlib.sha256).hexdigest()


class XPayClientTests(TestCase):
    @override_settings(**EMPTY)
    def test_unconfigured(self):
        self.assertFalse(xpay.is_configured())

        with self.assertRaises(xpay.XPayError) as ctx:
            xpay.create_payment(10, 'EGP', 'ORD-1', 'test')
        self.assertEqual(ctx.exception.code, 'not_configured')

    @override_settings(**FAKE)
    def test_configured(self):
        self.assertTrue(xpay.is_configured())

    @override_settings(**FAKE)
    def test_verify_signature_accepts_and_rejects(self):
        payload = {'b': 2, 'a': 'اختبار'}
        self.assertTrue(xpay.verify_signature(payload, _sign(payload)))
        self.assertFalse(xpay.verify_signature(payload, 'deadbeef'))

    @override_settings(**{**FAKE, 'XPXAY_WEBHOOK_SECRET': ''})
    def test_verify_signature_false_without_secret(self):
        payload = {'a': 1}
        self.assertFalse(xpay.verify_signature(payload, _sign(payload)))

    @override_settings(**FAKE)
    def test_amount_to_cents_rounds_half_up(self):
        self.assertEqual(xpay.amount_to_cents('10.005'), 1001)
        self.assertEqual(xpay.amount_to_cents('1.234'), 123)
        self.assertEqual(xpay.amount_to_cents(5), 500)

    @override_settings(**FAKE)
    def test_create_payment_wraps_request_errors(self):
        import requests
        with patch('payments.xpay.requests.post', side_effect=requests.ConnectionError('boom')):
            with self.assertRaises(xpay.XPayError) as ctx:
                xpay.create_payment(10, 'EGP', 'ORD-1', 'test')
        self.assertEqual(ctx.exception.code, 'request_failed')



class XPayWebhookTests(TestCase):
    def _url(self):
        # ASSUMPTION: payments urls use the 'payments' namespace.
        return reverse('payments:xpay_webhook')

    def _post(self, payload, signature):
        return self.client.post(
            self._url(),
            data=json.dumps(payload),
            content_type='application/json',
            HTTP_X_XPAY_SIGNATURE=signature,
        )

    @override_settings(**EMPTY)
    def test_503_when_unconfigured(self):
        response = self._post({'a': 1}, 'x')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(PaymentEvent.objects.filter(event_type='xpay_webhook').count(), 0)

    @override_settings(**FAKE)
    def test_400_on_bad_signature(self):
        response = self._post({'a': 1}, 'wrong')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(PaymentEvent.objects.filter(event_type='xpay_webhook').count(), 0)

    @override_settings(**FAKE)
    def test_200_on_good_signature_records_event(self):
        payload = {'order_id': 'X-1', 'status': 'paid'}
        response = self._post(payload, _sign(payload))
        self.assertEqual(response.status_code, 200)

        self.assertEqual(response.json(), {'status': 'ok'})
        event = PaymentEvent.objects.get(event_type='xpay_webhook')
        self.assertEqual(event.payload, payload)

    @override_settings(**FAKE)
    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(self._url()).status_code, 405)


@override_settings(**FAKE)
class XPayFulfilmentTests(TestCase):
    def setUp(self):
        from courses.models import Course
        self.student = User.objects.create_user(
            username='xpay_student', password='pass12345', role='student',
        )
        self.course = Course.objects.create(
            title='XPay Course', description='d', instructor='teacher-x', price=100,
        )
        self.payment = Payment.objects.create(
            user=self.student,
            amount='100.00',
            purpose=Payment.Purpose.COURSE,
            object_id=str(self.course.id),
            status=Payment.Status.PENDING,
            provider='xpay',
            provider_order_id='ORD-1',
        )

    def payload(self, **overrides):
        body = {
            'order_id': 'ORD-1',
            'transaction_id': 'TXN-9',
            'amount_cents': str(xpay.amount_to_cents(self.payment.amount)),
            'status': 'success',
        }
        body.update(overrides)
        return body

    def post_payload(self, body):
        return self.client.post(
            reverse('payments:xpay_webhook'),
            data=json.dumps(body),
            content_type='application/json',
            HTTP_X_XPAY_SIGNATURE=_sign(body),
        )

    def enrolments(self):
        from marketplace.models import Enrollment
        return Enrollment.objects.filter(
            student=self.student, course=self.course, is_active=True,
        ).count()

    def last_event(self):
        return PaymentEvent.objects.filter(event_type='xpay_webhook').order_by('-id').first()

    def test_paid_course_payment_is_fulfilled(self):
        response = self.post_payload(self.payload())

        self.assertEqual(response.status_code, 200)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(self.payment.provider_txn_id, 'TXN-9')
        self.assertEqual(self.payment.provider, 'xpay')
        self.assertTrue(self.last_event().processed)
        self.assertEqual(self.enrolments(), 1)

    def test_amount_mismatch_is_recorded_and_not_fulfilled(self):
        response = self.post_payload(self.payload(amount_cents='1'))

        self.assertEqual(response.status_code, 200)
        self.payment.refresh_from_db()
        self.assertNotEqual(self.payment.status, Payment.Status.PAID)
        self.assertTrue(self.last_event().error)
        self.assertEqual(self.enrolments(), 0)

    def test_repeat_success_is_a_no_op(self):
        self.post_payload(self.payload())
        self.post_payload(self.payload(transaction_id='TXN-10'))

        self.assertEqual(self.enrolments(), 1)
