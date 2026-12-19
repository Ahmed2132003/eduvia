import hashlib
import hmac
import json
from decimal import Decimal, ROUND_HALF_UP

import requests
from django.conf import settings

REQUEST_TIMEOUT = 15


class XPayError(Exception):
    """Raised for every XPay failure; `code` is machine-readable."""

    def __init__(self, code, message=''):

        self.code = code
        self.message = message
        super().__init__('{}: {}'.format(code, message))


def _setting(name):
    # Read at call time so override_settings and late env loading both work.
    return getattr(settings, name, '') or ''


def is_configured():
    return bool(_setting('XPXAY_API_KEY') and _setting('XPXAY_BASE_URL'))


def _require_config():
    if not is_configured():

        raise XPayError(
            'not_configured',
            'XPay is not configured: XPXAY_API_KEY and XPXAY_BASE_URL are required.',
        )


def amount_to_cents(amount):
    """Same Decimal/ROUND_HALF_UP handling as the Paymob client."""
    _require_config()
    cents = (Decimal(str(amount)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    return int(cents)


def create_payment(amount, currency, merchant_order_id, description=''):
    _require_config()


    payload = {
        # ASSUMPTION: field names follow XPay's API; adjust when the docs are available.
        'amount': amount_to_cents(amount),
        'currency': currency,
        'merchant_order_id': str(merchant_order_id),
        'description': description,
    }
    merchant_id = _setting('XPXAY_MERCHANT_ID')
    if merchant_id:
        payload['merchant_id'] = merchant_id

    # ASSUMPTION: endpoint path and Bearer scheme.
    url = _setting('XPXAY_BASE_URL').rstrip('/') + '/payments/'
    headers = {
        'Authorization': 'Bearer {}'.format(_setting('XPXAY_API_KEY')),
        'Content-Type': 'application/json',

    }

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise XPayError('request_failed', str(exc)) from exc

    if not isinstance(data, dict):
        raise XPayError('request_failed', 'Unexpected response shape from XPay.')

    return {
        # ASSUMPTION: response keys.
        'provider_order_id': str(data.get('id') or data.get('order_id') or ''),
        'payment_link': data.get('payment_url') or data.get('payment_link') or '',

        'raw_response': data,
    }


def _canonical(payload_dict):
    return json.dumps(
        payload_dict, sort_keys=True, separators=(',', ':'), ensure_ascii=False
    ).encode('utf-8')


def verify_signature(payload_dict, received_signature):
    secret = _setting('XPXAY_WEBHOOK_SECRET')
    if not secret or not received_signature:
        return False
    expected = hmac.new(
        secret.encode('utf-8'), _canonical(payload_dict), hashlib.sha256

    ).hexdigest()
    return hmac.compare_digest(expected, str(received_signature))
