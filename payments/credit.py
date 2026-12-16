"""E43B: the instructor ledger writer.

Writes one signed WalletTransaction (EARNING) of exactly payment.amount. The
withdrawable InstructorWallet.balance is deliberately never touched here.
Failures raise InstructorCreditError with a short, stable code; callers must
not show or store anything longer than that code.
"""
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction

from marketplace.models import InstructorWallet, WalletTransaction

MAX_REFERENCE_LENGTH = 128
MAX_ABS_AMOUNT = Decimal('10000000000')     # InstructorWallet/WalletTransaction: 12 digits, 2 dp


class InstructorCreditError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def resolve_payee(course):
    """The single instructor who is paid for this course, or an error.

    Course.instructor_user is the FK; Course.instructor is the legacy username.
    If both are present they must agree exactly. Nothing is guessed.
    """
    legacy = (course.instructor or '').strip()
    fk_user = course.instructor_user if course.instructor_user_id else None

    if fk_user is not None:
        if legacy and legacy != fk_user.get_username():
            raise InstructorCreditError('payee_ambiguous')
        payee = fk_user
    elif legacy:
        payee = get_user_model().objects.filter(username=legacy).first()
        if payee is None:
            raise InstructorCreditError('payee_missing')
    else:
        raise InstructorCreditError('payee_missing')

    if getattr(payee, 'role', None) != 'instructor':
        raise InstructorCreditError('payee_not_instructor')
    if not payee.is_active:
        raise InstructorCreditError('payee_inactive')
    return payee


def _insert_entry(wallet, amount, reference):
    return WalletTransaction.objects.create(
        wallet=wallet,
        tx_type=WalletTransaction.TxType.EARNING,
        amount=amount,
        reference=reference,
    )


def credit_instructor(payment, course, transaction_id):
    """Returns True if a ledger row was written, False for an exact replay."""
    reference = ('' if transaction_id is None else str(transaction_id)).strip()
    if not reference or len(reference) > MAX_REFERENCE_LENGTH:
        raise InstructorCreditError('bad_reference')

    amount = payment.amount
    if not isinstance(amount, Decimal):
        try:
            amount = Decimal(str(amount))
        except (InvalidOperation, ValueError):
            raise InstructorCreditError('bad_amount')
    if (not amount.is_finite() or abs(amount) >= MAX_ABS_AMOUNT
            or amount != amount.quantize(Decimal('0.01'))):
        raise InstructorCreditError('bad_amount')

    payee = resolve_payee(course)

    with transaction.atomic():
        wallet, _ = InstructorWallet.objects.get_or_create(instructor=payee)
        # Every writer path takes this lock before reading the reference, so a
        # concurrent duplicate waits here and then sees the first row.
        wallet = InstructorWallet.objects.select_for_update().get(pk=wallet.pk)
        existing = WalletTransaction.objects.filter(
            wallet=wallet, tx_type=WalletTransaction.TxType.EARNING, reference=reference)
        if existing.exists():
            if not existing.exclude(amount=amount).exists():
                return False
            raise InstructorCreditError('reference_conflict')
        _insert_entry(wallet, amount, reference)
    return True
