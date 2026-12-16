import hashlib
import hmac
import secrets

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import RecoveryCode
from .totp import _ARABIC_DIGITS

ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
CODE_LENGTH = 10
CODE_COUNT = 10


def normalize_code(code):
    """Uppercase, spaces and dashes removed, Arabic-Indic digits translated.
    None unless the result is exactly CODE_LENGTH characters of ALPHABET."""
    text = ''.join(ch for ch in str(code or '') if not ch.isspace() and ch != '-')
    text = text.translate(_ARABIC_DIGITS).upper()
    if len(text) != CODE_LENGTH or any(ch not in ALPHABET for ch in text):
        return None
    return text


def hash_code(normalized):
    """HMAC-SHA256 keyed with SECRET_KEY, hex digest (64 characters)."""
    return hmac.new(settings.SECRET_KEY.encode('utf-8'),
                    normalized.encode('ascii'), hashlib.sha256).hexdigest()


def format_code(raw):
    return f'{raw[:5]}-{raw[5:]}'


def generate_raw_codes():
    raws = []
    while len(raws) < CODE_COUNT:
        raw = ''.join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        if raw not in raws:
            raws.append(raw)
    return raws


def issue_codes(user):
    """Replace every code of `user` with CODE_COUNT new ones and return the
    plaintext list (XXXXX-XXXXX). Only hashes are stored."""
    raws = generate_raw_codes()
    with transaction.atomic():
        RecoveryCode.objects.filter(user_id=user.pk).delete()
        RecoveryCode.objects.bulk_create([
            RecoveryCode(user_id=user.pk, code_hash=hash_code(raw)) for raw in raws
        ])
    return [format_code(raw) for raw in raws]


def clear_codes(user):
    RecoveryCode.objects.filter(user_id=user.pk).delete()


def remaining(user):
    return RecoveryCode.objects.filter(user_id=user.pk, used_at__isnull=True).count()


def consume_code(user, submitted):
    """True if `submitted` was one of the user's unused codes. One conditional
    UPDATE (used_at set only where it is NULL), so two simultaneous submissions
    of the same code cannot both succeed."""
    normalized = normalize_code(submitted)
    if normalized is None:
        return False
    return RecoveryCode.objects.filter(
        user_id=user.pk, code_hash=hash_code(normalized), used_at__isnull=True,
    ).update(used_at=timezone.now()) == 1
