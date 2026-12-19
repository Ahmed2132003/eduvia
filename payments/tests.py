import hashlib
import hmac
from decimal import Decimal
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from . import paymob
from .models import Payment


def fake_response(data):
    response = Mock()
    response.json.return_value = data
    response.raise_for_status.return_value = None
    return response


@override_settings(
    PAYMOB_API_KEY='test-key',
    PAYMOB_API_BASE_URL='https://accept.paymob.com/api',
    PAYMOB_INTEGRATION_ID='123',
    PAYMOB_HMAC_SECRET='test-secret',
)
class PaymobClientTests(TestCase):
    def setUp(self):
        self.payload = {
            'obj': {
                'amount_cents': 10000,
                'created_at': '2026-01-01T10:00:00',

                'currency': 'EGP',
                'error_occured': False,
                'has_parent_transaction': False,
                'id': 555,
                'integration_id': 123,
                'is_3d_secure': True,
                'is_auth': False,
                'is_capture': False,
                'is_refunded': False,
                'is_standalone_payment': True,
                'is_voided': False,
                'order': {'id': 999},
                'owner': 7,
                'pending': False,
                'source_data': {'pan': '2346', 'sub_type': 'MasterCard', 'type': 'card'},
                'success': True,
            }
        }
        message = (
            '10000' '2026-01-01T10:00:00' 'EGP' 'false' 'false' '555' '123'
            'true' 'false' 'false' 'false' 'true' 'false' '999' '7' 'false'
            '2346' 'MasterCard' 'card' 'true'
        )
        self.signature = hmac.new(
            b'test-secret', message.encode(), hashlib.sha512
        ).hexdigest()

    @patch('payments.paymob.requests.post')
    def test_authenticate_success(self, mock_post):
        mock_post.return_value = fake_response({'token': 'abc'})

        self.assertEqual(paymob.authenticate(), 'abc')

        mock_post.assert_called_once_with(
            'https://accept.paymob.com/api/auth/tokens',
            json={'api_key': 'test-key'},
            timeout=paymob.REQUEST_TIMEOUT,
        )

    @patch('payments.paymob.requests.post')
    def test_authenticate_network_error(self, mock_post):
        mock_post.side_effect = requests.ConnectionError()

        with self.assertRaisesMessage(paymob.PaymobError, 'تعذر الاتصال'):
            paymob.authenticate()

    @patch('payments.paymob.requests.post')
    def test_authenticate_http_error(self, mock_post):
        response = fake_response({})
        response.raise_for_status.side_effect = requests.HTTPError()
        mock_post.return_value = response

        with self.assertRaises(paymob.PaymobError):
            paymob.authenticate()

    @patch('payments.paymob.requests.post')
    def test_authenticate_missing_token(self, mock_post):
        mock_post.return_value = fake_response({})

        with self.assertRaisesMessage(paymob.PaymobError, 'رد غير متوقع'):
            paymob.authenticate()

    @patch('payments.paymob.requests.post')
    def test_create_order(self, mock_post):
        mock_post.side_effect = [

            fake_response({'token': 'abc'}),
            fake_response({'id': 999}),
        ]

        self.assertEqual(paymob.create_order(10000, [], 'm-1'), 999)
        sent = mock_post.call_args.kwargs['json']
        self.assertEqual(sent['auth_token'], 'abc')
        self.assertEqual(sent['amount_cents'], 10000)
        self.assertEqual(sent['merchant_order_id'], 'm-1')

    @patch('payments.paymob.requests.post')
    def test_create_payment_key(self, mock_post):
        mock_post.side_effect = [
            fake_response({'token': 'abc'}),
            fake_response({'token': 'pay-key'}),
        ]

        key = paymob.create_payment_key(999, 10000, {'email': 'a@example.com'})

        self.assertEqual(key, 'pay-key')
        sent = mock_post.call_args.kwargs['json']
        self.assertEqual(sent['integration_id'], '123')
        self.assertEqual(sent['billing_data']['email'], 'a@example.com')
        self.assertEqual(sent['billing_data']['city'], 'NA')

    def test_verify_hmac_valid(self):
        self.assertTrue(paymob.verify_hmac(self.payload, self.signature))

    def test_verify_hmac_flat_payload(self):
        flat = dict(self.payload['obj'])
        flat['order'] = str(flat['order']['id'])
        for key, value in flat.pop('source_data').items():

            flat[f'source_data.{key}'] = value
        for key, value in flat.items():
            if isinstance(value, bool):
                flat[key] = 'true' if value else 'false'

        self.assertTrue(paymob.verify_hmac(flat, self.signature))

    def test_verify_hmac_invalid(self):
        self.assertFalse(paymob.verify_hmac(self.payload, 'wrong'))
        self.assertFalse(paymob.verify_hmac(self.payload, ''))
        self.payload['obj']['amount_cents'] = 1
        self.assertFalse(paymob.verify_hmac(self.payload, self.signature))

    def test_verify_hmac_missing_field(self):
        del self.payload['obj']['order']

        self.assertFalse(paymob.verify_hmac(self.payload, self.signature))

    def test_amount_to_cents(self):
        self.assertEqual(paymob.amount_to_cents(Decimal('150.00')), 15000)
        self.assertEqual(paymob.amount_to_cents('99.99'), 9999)
        self.assertEqual(paymob.amount_to_cents(19.99), 1999)


class PaymentModelTests(TestCase):
    def test_create_with_defaults(self):
        user = get_user_model().objects.create_user(
            username='payer', email='payer@example.com', password='pass12345'
        )
        payment = Payment.objects.create(
            user=user,
            amount=Decimal('100.00'),

            purpose=Payment.Purpose.COURSE,
            object_id='1',
        )

        self.assertEqual(payment.currency, 'EGP')
        self.assertEqual(payment.status, Payment.Status.PENDING)
        self.assertEqual(payment.provider, 'paymob')
        self.assertEqual(payment.raw_response, {})


import hashlib
import hmac
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings
from django.urls import NoReverseMatch, reverse

from courses.models import Course
from courses.views import enroll_course
from marketplace.models import Enrollment
from payments import paymob
from payments.models import Payment

User = get_user_model()
SECRET = 'test-secret'


def _make_course(instructor, price):
    return Course.objects.create(title='Test Course', price=price, instructor=instructor)


def _callback_params(order_id, amount_cents, success='true', secret=SECRET):
    params = {
        'amount_cents': str(amount_cents),
        'created_at': '2026-12-12T10:00:00.000000',
        'currency': 'EGP',
        'error_occured': 'false',
        'has_parent_transaction': 'false',
        'id': '987654',
        'integration_id': '111',
        'is_3d_secure': 'true',

        'is_auth': 'false',
        'is_capture': 'false',
        'is_refunded': 'false',
        'is_standalone_payment': 'true',
        'is_voided': 'false',
        'order': str(order_id),
        'owner': '222',
        'pending': 'false',
        'source_data.pan': '2346',
        'source_data.sub_type': 'MasterCard',
        'source_data.type': 'card',
        'success': success,
    }
    message = ''.join(
        params['order' if f == 'order.id' else f] for f in paymob.HMAC_FIELDS
    )
    params['hmac'] = hmac.new(
        secret.encode(), message.encode(), hashlib.sha512
    ).hexdigest()
    return params


@override_settings(PAYMOB_HMAC_SECRET=SECRET)
class CoursePaymentCallbackTests(TestCase):
    def setUp(self):
        self.instructor = User.objects.create_user(
            username='instructor1', email='i@example.com', password='pass12345'
        )
        self.student = User.objects.create_user(
            username='student1', email='s@example.com', password='pass12345'
        )
        self.course = _make_course(self.instructor, 150)

        self.payment = Payment.objects.create(
            user=self.student,
            amount=self.course.price,
            purpose=Payment.Purpose.COURSE,
            object_id=str(self.course.id),
            paymob_order_id='555',
        )
        self.url = reverse('payments:course_payment_callback')
        self.cents = paymob.amount_to_cents(self.course.price)

    @patch('payments.views._credit_instructor')
    def test_successful_payment_creates_single_enrollment(self, credit_mock):
        params = _callback_params('555', self.cents)
        self.client.get(self.url, params)
        self.client.get(self.url, params)  # callback متكرر

        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(
            Enrollment.objects.filter(student=self.student, course=self.course).count(), 1
        )
        enrollment = Enrollment.objects.get(student=self.student, course=self.course)
        self.assertEqual(enrollment.source, Enrollment.Source.PAYMOB)
        self.assertEqual(enrollment.payment_reference, '987654')
        credit_mock.assert_called_once()

    @patch('payments.views._credit_instructor')
    def test_invalid_hmac_changes_nothing(self, credit_mock):
        params = _callback_params('555', self.cents, secret='wrong-secret')
        response = self.client.get(self.url, params)

        self.assertEqual(response.status_code, 403)

        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PENDING)
        self.assertFalse(Enrollment.objects.exists())
        credit_mock.assert_not_called()

    @patch('payments.views._credit_instructor')
    def test_failed_payment_marks_failed_without_enrollment(self, credit_mock):
        params = _callback_params('555', self.cents, success='false')
        self.client.get(self.url, params)

        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.FAILED)
        self.assertFalse(Enrollment.objects.exists())
        credit_mock.assert_not_called()


class EnrollCourseRoutingTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.instructor = User.objects.create_user(
            username='instructor2', email='i2@example.com', password='pass12345'
        )
        self.student = User.objects.create_user(
            username='student2', email='s2@example.com', password='pass12345'
        )

    def _enroll(self, course):
        request = self.factory.get('/enroll/')
        request.user = self.student
        return enroll_course(request, course.id, 'test-course')

    def test_free_course_does_not_go_through_payments(self):

        course = _make_course(self.instructor, 0)
        response = self._enroll(course)
        self.assertNotIn('/payments/', response.url)
        self.assertNotEqual(
            response.url, reverse('payments:start_course_payment', args=[course.id])
        )

    def test_paid_course_redirects_to_payments(self):
        course = _make_course(self.instructor, 150)
        response = self._enroll(course)
        self.assertEqual(
            response.url, reverse('payments:start_course_payment', args=[course.id])
        )

    @patch('payments.views.paymob.create_payment_key', return_value='tok123')
    @patch('payments.views.paymob.create_order', return_value=777)
    def test_start_course_payment_creates_pending_payment(self, order_mock, key_mock):
        course = _make_course(self.instructor, 150)
        self.client.force_login(self.student)
        response = self.client.get(
            reverse('payments:start_course_payment', args=[course.id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'payment_token=tok123')
        payment = Payment.objects.get(user=self.student)
        self.assertEqual(payment.status, Payment.Status.PENDING)
        self.assertEqual(payment.paymob_order_id, '777')
        self.assertEqual(payment.object_id, str(course.id))


import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from payments import paymob
from payments.models import Payment, PaymentEvent


def _fake_fulfill(payment):
    payment.status = Payment.Status.PAID
    payment.save()
    return True


@override_settings(PAYMOB_HMAC_SECRET='test-webhook-secret')
class PaymobWebhookTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username='webhook_student',
            email='webhook_student@example.com',
            password='pass12345',
        )
        self.payment = Payment.objects.create(
            user=self.user,

            amount=Decimal('100.00'),
            purpose=Payment.Purpose.COURSE,
            object_id='1',
            paymob_order_id='9001',
        )
        self.url = reverse('payments:paymob_webhook')

    def _payload(self, transaction_id='555', success=True, pending=False):
        obj = {}
        for field in paymob.HMAC_FIELDS:
            if '.' in field:
                parent, child = field.split('.', 1)
                obj.setdefault(parent, {})[child] = 'x'
            else:
                obj[field] = 'x'
        obj['order'] = {'id': 9001}
        obj['id'] = int(transaction_id)
        obj['amount_cents'] = 10000
        obj['success'] = success
        obj['pending'] = pending
        return {'type': 'TRANSACTION', 'obj': obj}

    def _sign(self, payload):
        obj = payload['obj']
        message = ''.join(paymob._hmac_value(obj, f) for f in paymob.HMAC_FIELDS)
        return hmac.new(
            settings.PAYMOB_HMAC_SECRET.encode(),
            message.encode(),
            hashlib.sha512,
        ).hexdigest()

    def _post(self, payload, hmac_value):

        return self.client.post(
            f'{self.url}?hmac={hmac_value}',
            data=json.dumps(payload),
            content_type='application/json',
        )

    def test_invalid_hmac_returns_400_and_changes_nothing(self):
        with patch('payments.views.fulfill_payment') as fulfill:
            response = self._post(self._payload(), 'bad-hmac')
        self.assertEqual(response.status_code, 400)
        fulfill.assert_not_called()
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PENDING)
        self.assertEqual(PaymentEvent.objects.count(), 0)

    def test_valid_hmac_marks_payment_paid_and_event_processed(self):
        payload = self._payload()
        with patch('payments.views.fulfill_payment', side_effect=_fake_fulfill):
            response = self._post(payload, self._sign(payload))
        self.assertEqual(response.status_code, 200)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)
        self.assertEqual(self.payment.paymob_transaction_id, '555')
        event = PaymentEvent.objects.get()
        self.assertTrue(event.processed)
        self.assertEqual(event.payment_id, self.payment.id)
        self.assertEqual(event.error, '')

    def test_same_event_twice_fulfills_once(self):
        payload = self._payload()
        signature = self._sign(payload)
        with patch('payments.views.fulfill_payment', side_effect=_fake_fulfill) as fulfill:

            first = self._post(payload, signature)
            second = self._post(payload, signature)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(fulfill.call_count, 1)
        self.assertEqual(PaymentEvent.objects.count(), 2)
        self.assertEqual(PaymentEvent.objects.filter(processed=True).count(), 1)

    def test_processing_error_is_logged_and_returns_200(self):
        payload = self._payload()
        with patch(
            'payments.views.fulfill_payment', side_effect=RuntimeError('boom')
        ):
            response = self._post(payload, self._sign(payload))
        self.assertEqual(response.status_code, 200)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PENDING)
        event = PaymentEvent.objects.get()
        self.assertFalse(event.processed)
        self.assertIn('boom', event.error)

    def test_get_not_allowed(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)


from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from payments.invoices import ensure_invoice
from payments.models import Invoice, Payment, PaymentEvent
from payments.refunds import RefundError, refund_payment
from payments.views import fulfill_payment


def fake_wallet_entry(payment, course, reference):
    PaymentEvent.objects.create(event_type='test_wallet', payload={'amount': str(payment.amount)})


class InvoiceRefundBase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='buyer', email='buyer@example.com', password='pass12345'
        )

    def make_payment(self, status=Payment.Status.PAID):
        return Payment.objects.create(
            user=self.user,
            amount=Decimal('100.00'),
            purpose=Payment.Purpose.COURSE,
            object_id='1',
            status=status,
            paymob_transaction_id='555',
        )



class InvoiceTests(InvoiceRefundBase):
    @patch('payments.views._credit_instructor')
    @patch('payments.views.Enrollment')
    @patch('payments.views.Course')
    def test_fulfill_creates_invoice_once(self, course_model, enrollment_model, credit):
        enrollment_model.objects.get_or_create.return_value = (object(), True)
        payment = self.make_payment(status=Payment.Status.PENDING)
        fulfill_payment(payment)
        fulfill_payment(payment)
        self.assertEqual(Invoice.objects.filter(payment=payment).count(), 1)

    def test_unpaid_has_no_invoice_and_numbers_are_unique(self):
        self.assertIsNone(ensure_invoice(self.make_payment(status=Payment.Status.PENDING)))
        first = ensure_invoice(self.make_payment())
        second = ensure_invoice(self.make_payment())
        self.assertTrue(first.number.startswith('INV-'))
        self.assertLess(first.number, second.number)

    def test_my_payments_and_download(self):
        payment = self.make_payment()
        self.client.force_login(self.user)
        page = self.client.get(reverse('payments:my_payments'))
        self.assertContains(page, Invoice.objects.get(payment=payment).number)
        response = self.client.get(reverse('payments:invoice_download', args=[payment.pk]))
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_cannot_download_another_users_invoice(self):
        payment = self.make_payment()
        other = get_user_model().objects.create_user(

            username='other', email='other@example.com', password='pass12345'
        )
        self.client.force_login(other)
        response = self.client.get(reverse('payments:invoice_download', args=[payment.pk]))
        self.assertEqual(response.status_code, 404)


@patch('payments.views._credit_instructor', side_effect=fake_wallet_entry)
@patch('payments.views.Course')
@patch('payments.refunds.call_paymob_refund', return_value={'success': True, 'pending': False})
class RefundTests(InvoiceRefundBase):
    def wallet_amounts(self):
        events = PaymentEvent.objects.filter(event_type='test_wallet')
        return sorted(Decimal(e.payload['amount']) for e in events)

    def test_full_refund_changes_status_and_wallet(self, paymob, course_model, credit):
        payment = self.make_payment()
        refund_payment(payment, Decimal('100.00'), 'test')
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.REFUNDED)
        self.assertEqual(self.wallet_amounts(), [Decimal('-100.00')])
        paymob.assert_called_once_with('555', 10000)

    def test_partial_refunds_up_to_amount(self, paymob, course_model, credit):
        payment = self.make_payment()
        refund_payment(payment, '40.00', 'first')
        self.assertEqual(payment.status, Payment.Status.PAID)
        with self.assertRaises(RefundError):
            refund_payment(payment, '60.01', 'too much')
        refund_payment(payment, '60.00', 'rest')
        self.assertEqual(payment.status, Payment.Status.REFUNDED)
        self.assertEqual(paymob.call_count, 2)


    def test_failed_refund_changes_nothing(self, paymob, course_model, credit):
        paymob.return_value = {'success': False, 'pending': False}
        payment = self.make_payment()
        with self.assertRaises(RefundError):
            refund_payment(payment, '100.00', 'test')
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertEqual(self.wallet_amounts(), [])


@override_settings(PAYMOB_HMAC_SECRET=SECRET)
class PaymentAmountAndRedirectTests(TestCase):
    """E39: الفلوس لازم تتطابق، والـ redirect لوحده مش دليل دفع."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        self.instructor = User.objects.create_user(username='amt-instructor', password='pass12345')
        self.student = User.objects.create_user(username='amt-student', password='pass12345')
        self.course = _make_course(self.instructor, 150)
        self.payment = Payment.objects.create(
            user=self.student, amount=self.course.price,
            purpose=Payment.Purpose.COURSE, object_id=str(self.course.id),
            paymob_order_id='777',
        )
        self.url = reverse('payments:course_payment_callback')

    @patch('payments.views._credit_instructor')
    def test_a_callback_for_a_smaller_amount_grants_nothing(self, credit_mock):
        """دفعة أقل من المطلوب — HMAC سليم لكن المبلغ غلط."""
        params = _callback_params('777', paymob.amount_to_cents(self.course.price) - 100)
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 400)
        self.payment.refresh_from_db()
        self.assertNotEqual(self.payment.status, Payment.Status.PAID)
        self.assertFalse(Enrollment.objects.filter(student=self.student, course=self.course).exists())
        credit_mock.assert_not_called()

    @patch('payments.views._credit_instructor')
    def test_a_callback_for_a_larger_amount_grants_nothing_either(self, credit_mock):
        params = _callback_params('777', paymob.amount_to_cents(self.course.price) + 500)
        self.assertEqual(self.client.get(self.url, params).status_code, 400)
        self.assertFalse(Enrollment.objects.filter(student=self.student).exists())

    def test_there_is_no_standalone_success_route(self):
        """صفحة النجاح مالهاش URL لوحدها: بتتعرض من الـ callback بس بعد التحقق من الـ HMAC.

        يعني مفيش مسار "افتح لينك النجاح" يقدر حد يستخدمه عشان ياخد الكورس.
        """
        with self.assertRaises(NoReverseMatch):
            reverse('payments:course_payment_success', args=[self.payment.id])
        self.assertEqual(
            [u.name for u in __import__('payments.urls', fromlist=['urlpatterns']).urlpatterns
             if getattr(u, 'name', '')],
            ['start_course_payment', 'start_group_payment', 'course_payment_callback',
             'paymob_webhook', 'my_payments', 'invoice_download'],
        )

    @patch('payments.views._credit_instructor')
    def test_a_refunded_payment_does_not_reactivate_on_a_new_callback(self, credit_mock):
        """استرداد الفلوس ميرجعش يفعّل الوصول لو الـ callback وصل تاني."""
        params = _callback_params('777', paymob.amount_to_cents(self.course.price))
        self.client.get(self.url, params)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.PAID)

        Payment.objects.filter(pk=self.payment.pk).update(status=Payment.Status.REFUNDED)
        self.client.get(self.url, params)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.Status.REFUNDED)
        enrollment = Enrollment.objects.get(student=self.student, course=self.course)
        self.assertTrue(enrollment.is_active)


class BillingPhoneTests(TestCase):
    """The Paymob billing block asked the User for a phone_number field it does not have."""

    def test_the_billing_phone_is_the_profile_number(self):
        from accounts.models import Profile
        from payments.views import _billing_phone
        user = get_user_model().objects.create_user(username='bill-phone', password='x')
        self.assertEqual(_billing_phone(user), '')
        Profile.objects.update_or_create(user=user, defaults={'phone_number': '01099998888'})
        self.assertEqual(_billing_phone(user), '01099998888')

    def test_the_checkout_builds_billing_data_with_that_number(self):
        import inspect
        from payments import views
        source = inspect.getsource(views.start_course_payment)
        self.assertIn('_billing_phone(request.user)', source)
        self.assertNotIn("getattr(request.user, 'phone_number'", source)
