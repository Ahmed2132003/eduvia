import hashlib
import hmac
from decimal import Decimal, ROUND_HALF_UP

import requests
from django.conf import settings

REQUEST_TIMEOUT = 15

# ترتيب الحقول الرسمي لحساب HMAC في callback المعاملات
HMAC_FIELDS = (
    'amount_cents',
    'created_at',
    'currency',
    'error_occured',
    'has_parent_transaction',
    'id',
    'integration_id',
    'is_3d_secure',
    'is_auth',
    'is_capture',
    'is_refunded',
    'is_standalone_payment',
    'is_voided',
    'order.id',
    'owner',
    'pending',
    'source_data.pan',
    'source_data.sub_type',
    'source_data.type',
    'success',
)


# Paymob بيرفض الطلب لو أي حقل من دول ناقص
BILLING_FIELDS = (
    'first_name', 'last_name', 'email', 'phone_number',
    'apartment', 'floor', 'street', 'building', 'shipping_method',
    'postal_code', 'city', 'country', 'state',
)


class PaymobError(Exception):
    pass


def amount_to_cents(amount):
    cents = Decimal(str(amount)) * 100
    return int(cents.quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _post(path, payload, result_key):
    url = f'{settings.PAYMOB_API_BASE_URL}{path}'
    try:
        response = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.json()[result_key]
    except requests.RequestException as exc:
        raise PaymobError('تعذر الاتصال ببوابة الدفع، حاول مرة أخرى.') from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise PaymobError('رد غير متوقع من بوابة الدفع.') from exc


def authenticate():
    return _post('/auth/tokens', {'api_key': settings.PAYMOB_API_KEY}, 'token')



def create_order(amount_cents, items, merchant_order_id):
    payload = {
        'auth_token': authenticate(),
        'delivery_needed': False,
        'amount_cents': amount_cents,
        'currency': 'EGP',
        'merchant_order_id': str(merchant_order_id),
        'items': items,
    }
    return _post('/ecommerce/orders', payload, 'id')


def create_payment_key(order_id, amount_cents, billing_data):
    billing = {field: billing_data.get(field) or 'NA' for field in BILLING_FIELDS}
    payload = {
        'auth_token': authenticate(),
        'amount_cents': amount_cents,
        'expiration': 3600,
        'order_id': order_id,
        'billing_data': billing,
        'currency': 'EGP',
        'integration_id': settings.PAYMOB_INTEGRATION_ID,
    }
    return _post('/acceptance/payment_keys', payload, 'token')


def _hmac_value(data, field):
    # الـ redirect (GET) بيبعت المفاتيح مسطحة، والـ webhook (POST) متداخلة
    if field == 'order.id':
        order = data.get('order.id', data.get('order', data.get('order_id')))

        value = order['id'] if isinstance(order, dict) else order
        if value is None:
            raise KeyError(field)
    elif field in data:
        value = data[field]
    else:
        parent, child = field.split('.')
        value = data[parent][child]

    if isinstance(value, bool):
        return 'true' if value else 'false'
    return '' if value is None else str(value)


def verify_hmac(payload_dict, received_hmac):
    if not received_hmac or not settings.PAYMOB_HMAC_SECRET:
        return False

    try:
        data = payload_dict.get('obj', payload_dict)
        message = ''.join(_hmac_value(data, field) for field in HMAC_FIELDS)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False

    expected = hmac.new(
        settings.PAYMOB_HMAC_SECRET.encode(),
        message.encode(),
        hashlib.sha512,
    ).hexdigest()
    return hmac.compare_digest(expected.encode(), str(received_hmac).lower().encode())
