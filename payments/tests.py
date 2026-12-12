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
