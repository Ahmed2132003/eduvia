import json
import re
import urllib.error
import urllib.request

from django.conf import settings

GRAPH_URL = 'https://graph.facebook.com/{version}/{phone_number_id}/messages'
REQUEST_TIMEOUT = 10

_EG_MOBILE_RE = re.compile(r'^01[0125][0-9]{8}$')
_INTL_PHONE_RE = re.compile(r'^[1-9][0-9]{7,14}$')


def normalize_phone(phone):
    """بيحوّل الرقم لصيغة دولية بدون + (مثال: 01012345678 -> 201012345678)، أو None لو الرقم غلط."""
    digits = re.sub(r'[\s\-()]', '', str(phone or ''))
    if digits.startswith('+'):
        digits = digits[1:]
    elif digits.startswith('00'):
        digits = digits[2:]
    if not re.fullmatch(r'[0-9]+', digits):
        return None
    if _EG_MOBILE_RE.match(digits):
        digits = '2' + digits
    if not _INTL_PHONE_RE.match(digits):
        return None
    return digits


def send_template(phone, template_name, params, language_code='ar'):
    """بيبعت قالب واتساب عبر Cloud API. بيرجع (ok, error)."""

    to = normalize_phone(phone)
    if to is None:
        return False, 'invalid phone number'

    token = getattr(settings, 'WHATSAPP_TOKEN', '')
    phone_number_id = getattr(settings, 'WHATSAPP_PHONE_NUMBER_ID', '')
    if not token or not phone_number_id:
        return False, 'whatsapp credentials are not configured'

    version = getattr(settings, 'WHATSAPP_API_VERSION', 'v20.0')
    url = GRAPH_URL.format(version=version, phone_number_id=phone_number_id)
    payload = {
        'messaging_product': 'whatsapp',
        'to': to,
        'type': 'template',
        'template': {
            'name': template_name,
            'language': {'code': language_code},
            'components': [
                {
                    'type': 'body',
                    'parameters': [{'type': 'text', 'text': str(param)} for param in params],
                }
            ],
        },
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',

        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            if 200 <= response.status < 300:
                return True, ''
            return False, f'unexpected status {response.status}'
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', 'replace')[:500]
        return False, f'HTTP {exc.code}: {detail}'
    except (urllib.error.URLError, OSError) as exc:
        return False, str(exc)
