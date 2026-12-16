"""Encryption at rest for TOTP secrets (Fernet: AES-128-CBC + HMAC-SHA256).

Stored form: the literal prefix 'fernet:' followed by the Fernet token.
A stored value without the prefix is a plaintext secret from before E51.
The key is read from settings on every call, never cached at import time.
"""
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

PREFIX = 'fernet:'


class TotpKeyMissing(Exception):
    """TOTP_ENCRYPTION_KEY is empty or is not a valid Fernet key."""


class SecretUnreadable(Exception):
    """The stored token does not decrypt with the configured key
    (wrong key, or a damaged value)."""


def _fernet():
    key = getattr(settings, 'TOTP_ENCRYPTION_KEY', '') or ''
    if isinstance(key, str):
        key = key.strip()
    if not key:
        raise TotpKeyMissing('TOTP_ENCRYPTION_KEY is empty')
    try:
        return Fernet(key)
    except (ValueError, TypeError) as exc:
        raise TotpKeyMissing('TOTP_ENCRYPTION_KEY is not a valid Fernet key') from exc


def key_configured():
    try:
        _fernet()
    except TotpKeyMissing:
        return False
    return True


def is_encrypted(stored):
    return str(stored or '').startswith(PREFIX)


def encrypt_secret(plain):
    """'fernet:<token>'. Raises TotpKeyMissing. Never falls back to plaintext."""
    if not plain:
        return ''
    token = _fernet().encrypt(plain.encode('utf-8'))
    return PREFIX + token.decode('ascii')


def decrypt_secret(stored):
    """The plaintext secret. A value without the prefix is legacy plaintext and
    is returned as is (no key needed). Raises TotpKeyMissing or SecretUnreadable."""
    if not stored:
        return ''
    if not stored.startswith(PREFIX):
        return stored
    fernet = _fernet()
    try:
        return fernet.decrypt(stored[len(PREFIX):].encode('ascii')).decode('utf-8')
    except (InvalidToken, UnicodeError) as exc:
        raise SecretUnreadable('stored secret does not decrypt with the configured key') from exc
