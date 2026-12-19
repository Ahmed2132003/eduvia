import base64
import binascii
import hashlib
import hmac
import secrets
import struct
import time

PERIOD = 30
DIGITS = 6
_ARABIC_DIGITS = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')


def generate_secret():
    """20 random bytes as base32 without padding (32 characters)."""
    return base64.b32encode(secrets.token_bytes(20)).decode('ascii').rstrip('=')


def _key(secret):
    cleaned = ''.join(str(secret).split()).upper()
    cleaned += '=' * (-len(cleaned) % 8)
    return base64.b32decode(cleaned)


def step_for(at=None):
    return int((time.time() if at is None else at) // PERIOD)


def _code_for_step(key, step):
    mac = hmac.new(key, struct.pack('>Q', step), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F

    number = struct.unpack('>I', mac[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def code_for(secret, at=None):
    """The 6-character code valid at unix time `at` (default: now)."""
    return _code_for_step(_key(secret), step_for(at))


def normalize_code(code):
    text = ''.join(ch for ch in str(code or '') if not ch.isspace() and ch != '-')
    text = text.translate(_ARABIC_DIGITS)
    if len(text) != DIGITS or any(ch not in '0123456789' for ch in text):
        return None
    return text


def verify(secret, code, at=None, window=1):
    """The matched step number, or None. Every candidate is compared, none
    short-circuits, and each comparison is constant-time."""
    submitted = normalize_code(code)
    if submitted is None:
        return None
    try:
        key = _key(secret)
    except (binascii.Error, ValueError, TypeError):
        return None
    current = step_for(at)
    matched = None
    for offset in range(-window, window + 1):
        step = current + offset
        if step < 0:

            continue
        if hmac.compare_digest(_code_for_step(key, step), submitted):
            matched = step
    return matched


def provisioning_uri(secret, account_name, issuer='Eduvia'):
    """otpauth:// URI that an authenticator app reads from a QR code."""
    from urllib.parse import quote

    raw = ''.join(secret.split()).upper()
    label = '{}:{}'.format(quote(issuer, safe=''), quote(account_name, safe=''))
    return (
        'otpauth://totp/{label}?secret={secret}&issuer={issuer}'
        '&algorithm=SHA1&digits=6&period=30'
    ).format(label=label, secret=raw, issuer=quote(issuer, safe=''))
